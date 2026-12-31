"""The FAAB value pipeline, end to end: downloads -> features -> walk-forward base -> formula on every grid date ->
the rule layer's committed inputs (data/faab_value/inputs.csv, evidence.json) and the build's dated values
(data/faab_value/history.csv, pick_prices.csv: lotg_support.faab_history).

  rebuild(full=False)   everything; a finished quarterly snapshot's block is reused from the cache unless full=True
                        (blocks of finished snapshots never change: their models were fit on data before them)

Stages cache to .cache/faab/ (git-ignored). The rules' strengths (params.json) are NOT refit here: a refit is a
deliberate `scripts/faab_value.py fit` reviewed in a PR. The new inputs move values only through the stats.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import faab_data as D
from . import faab_features as X
from . import faab_frame as kp
from . import faab_inputs as I
from . import faab_value as V
from . import faab_votes as FV
from . import faab_calls as LC

ROOT = Path(__file__).resolve().parents[2]
WORK = D.CACHE / "pipeline"
ROUTE_TRADES = False      # route values / anchors through trade prices (off: see build(), Oliver's 2026-11-09 rule)
FREE_PRICES = False       # a $0 waiver or free-agent pickup counts as a league price of $0
KEEP = ["sid", "date", "gsis", "name", "pos", "age", "exp", "injury", "V_raw", "un_x", "d_rank"]


def line_n(dates):
    """league replacement line = roster spots x 8 teams (less 8 from 2025): 184 (2021-23), 208 (2024), 200 (2025+)"""
    d = pd.to_datetime(dates); s_ = np.where(d.month >= 3, d.year, d.year - 1)
    return np.select([s_ <= 2023, s_ == 2024], [184, 208], 200)


def excused_fallback(R):
    """a player out for non-performance reasons (exempt / personal leave) this season is valued at his preseason
    level, like an injury"""
    if "e_x_cur_exempt" not in R: return R
    d = pd.to_datetime(R.date); s_ = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
    ko = pd.to_datetime([str(kp.KO.get(int(y), f"{int(y)}-09-08")) for y in s_])
    pre = R[d.values < ko.values].assign(season=s_[d.values < ko.values]).sort_values("date").groupby(["sid", "season"]).V_raw.last()
    pv = pre.reindex(pd.MultiIndex.from_arrays([R.sid.values, s_])).values
    m = (np.nan_to_num(R.e_x_cur_exempt.values.astype(float)) >= 2) & ~np.isnan(pv)
    R.loc[m, "V_raw"] = np.fmax(R.V_raw.values[m], pv[m]).astype("float32")
    return R


# hurt_hold: going on injured reserve never makes a player worth more. The base reads a player with an injury tag as his preseason self, so the games he had played
# this season were forgotten the day he was ruled out: JuJu Smith-Schuster's base went from $402 to $1,040, and his price from $451 to $688, on the news of
# season-ending surgery (2021-10-19). While on IR / PUP, the base is held toward HURT_HOLD_UP times its highest level of the 8 days up to his last day without a tag
# (the game he left hurt does not set it; the margin leaves the injury cuts, which come on top, to decide how far he falls). HURT_HOLD = the share of the way there; at most
# HURT_HOLD_MAX of the base goes; full after HURT_HOLD_G games played this season (one game says nothing) and for a base of HURT_HOLD_V dollars. Not for a player who
# is out a week or two: Oliver prices him on who he was (Ladd McConkey, DJ Moore, October 2026), and the cut for being out already takes about 30%.
HURT_HOLD, HURT_HOLD_MAX, HURT_HOLD_UP = 1.0, 0.5, 1.15
HURT_HOLD_G, HURT_HOLD_V = (1.0, 4.0), (150.0, 300.0)


def hurt_hold(R):
    """the base of a player on injured reserve, held toward what it was before he was hurt (see HURT_HOLD)"""
    if not HURT_HOLD or "e_x_gp_cur" not in R or "injury" not in R: return R
    d = pd.to_datetime(R.date); V = R.V_raw.values.astype(float); tag = R.injury.fillna("").astype(str).values != ""; gp = np.nan_to_num(pd.to_numeric(R.e_x_gp_cur, errors="coerce").values.astype(float))
    o = pd.DataFrame(dict(sid=R.sid.astype(str).values, s=np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1), d=d.values, v=np.where(~tag & (gp > 0), V, np.nan), i=np.arange(len(R)))).sort_values(["sid", "s", "d"], kind="stable")
    top = o.set_index("d").groupby(["sid", "s"]).v.rolling("8D", min_periods=1).max().values          # same order: o is sorted by the same keys
    o["p"] = pd.Series(np.where(o.v.notna(), top, np.nan), index=o.index).groupby([o.sid, o.s]).ffill()
    was = np.full(len(R), np.nan); was[o.i.values] = o.p.values
    was = np.where(np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP")), was * HURT_HOLD_UP, np.nan)
    ramp = lambda x, ab: np.clip((x - ab[0]) / (ab[1] - ab[0]), 0, 1)
    w = HURT_HOLD * tag * ~np.isnan(was) * ramp(gp, HURT_HOLD_G) * ramp(np.nan_to_num(V), HURT_HOLD_V)
    to = np.fmin(V, np.maximum(np.nan_to_num(was, nan=np.inf), (1 - HURT_HOLD_MAX) * V))
    m = (w > 0) & (to < V)
    R.loc[m, "V_raw"] = np.exp((1 - w[m]) * np.log(np.maximum(V[m], 1)) + w[m] * np.log(np.maximum(to[m], 1))).astype("float32")
    return R


def add_rank(R):
    R = hurt_hold(excused_fallback(R))
    R["rank_raw"] = R.groupby("date").V_raw.rank(ascending=False, method="first").astype("float32")
    R["line_n"] = line_n(R.date.values).astype("float32")
    return R


def latest_status(R, players):
    """the latest date reads Sleeper's current injury status (the weekly tracker runs a week behind)"""
    now = R.date.max(); m = (R.date == now).values
    st = R.loc[m, "sid"].astype(str).map(lambda s_: (players.get(s_, {}) or {}).get("injury_status") or "")
    R.loc[m, "injury"] = np.where(st.isin(["IR", "PUP", "Out", "Doubtful"]), st, "")
    return R


# Same-day events a board reads by DATE only, so a trade earlier that day could see them before they happened: the
# NFL draft's rounds (rounds 1-2 rookies count from the Thursday, e_x_draft_comp; day-3 picks price rookies) and the
# league's own rookie draft (draft prices count from the day of the pick, faab_formula). Anything else a
# board reads was known before its day: league prices strictly before it (smooth_route), KTC the day before
# (add_anchor), weekly stats from the Tuesday after the games (add_x).
NFL_DRAFT_ROUNDS_ET = {0: 20, 1: 19, 2: 12}       # hour (US Eastern) each NFL draft day starts: Thu 8pm, Fri 7pm, Sat noon


def league_draft_days(pa):
    """every day the league made a rookie-draft pick (player_additions 'Draft' rows)"""
    d = pa[pa["Addition type"] == "Draft"].Date.astype(str).str[:10]
    return {pd.Timestamp(x) for x in d.unique()}


def board_day(ts, draft_days=frozenset()):
    """the board a trade or cut at `ts` is valued on: its own day's board (every board reads only what was known
    before its day, see above), else the day before when a same-day event the board counts by date could have come
    after it. `ts`: 'YYYY-MM-DD HH:MM:SS' in US Eastern (exports' trade times; a bare date = time unknown). The NFL
    draft: before that day's round starts (NFL_DRAFT_ROUNDS_ET); the league's rookie-draft days: always the day before
    (the picks have no time)."""
    t = pd.Timestamp(str(ts)); day = t.normalize(); timed = len(str(ts)) > 10
    nd = X.NFL_DRAFT.get(day.year)
    if nd is not None:
        k = (day - pd.Timestamp(nd)).days
        if k in NFL_DRAFT_ROUNDS_ET and (not timed or t.hour < NFL_DRAFT_ROUNDS_ET[k]):
            return day - pd.Timedelta(days=1)
    if day in draft_days: return day - pd.Timedelta(days=1)
    return day


EVIDENCE_SLACK = 7         # a player missing from the chosen board is read from the latest board up to 7 days before it


def evidence_rows(R, TR, pa, picks, drops, draft_days=None):
    """trades (both sides' players on the trade's own board, `board_day`: the trade day's unless a same-day event
    could post-date it; FAAB + picks at their price that day) and cuts (same rule, by day), as row positions in R.
    Before 2026-11-09 every row was the latest board strictly before the day: up to 7 days stale in the offseason."""
    dates = np.array(sorted(R.date.unique()), dtype="datetime64[ns]")
    key = {(s, d): i for i, (s, d) in enumerate(zip(R.sid.values, R.date.values.astype("datetime64[ns]")))}
    dd = league_draft_days(pa) if draft_days is None else draft_days

    def row(sid, day):
        g = dates[dates <= np.datetime64(day)]
        for x in g[::-1]:
            if x < np.datetime64(day) - np.timedelta64(EVIDENCE_SLACK, "D"): break
            i = key.get((sid, x))
            if i is not None: return i
        return None
    tr = []
    for k, sides in TR.items():
        if len(sides) != 2: continue
        day = board_day(k, dd)
        if not len(dates[dates <= np.datetime64(day)]): continue
        ok, S_ = True, []
        for tm, side in sides.items():
            if not side: ok = False
            pk, idx = 0.0, []
            for kind, x, lab in side:
                if kind == "faab": pk += x
                elif kind == "pick":
                    v = picks.value(lab, pd.Timestamp(str(k)[:10])); ok &= not np.isnan(v); pk += np.nan_to_num(v)
                elif kind == "player":
                    i = row(str(pa.loc[x, "sid"]), day)
                    if i is None: ok = False
                    else: idx.append(i)
                else: ok = False
            S_.append((pk, idx))
        if ok and (S_[0][1] or S_[1][1]): tr.append((pd.Timestamp(str(k)[:10]), S_))
    cut = []
    for r in drops.itertuples():
        i = row(r.sid, board_day(pd.Timestamp(r.date).strftime("%Y-%m-%d"), dd))
        if i is not None: cut.append(i)
    return tr, np.array(cut, dtype=int)


def evidence_dates(TR, pa):
    """the boards the evidence is read on that the grid does not have (offseason days other than Tuesdays): each
    trade's board day (see board_day), added to the grid for every player so a trade is valued on its own day"""
    dd = league_draft_days(pa)
    return sorted({board_day(k, dd) for k, s in TR.items() if len(s) == 2})


MODEL_COLS = ("L", "S")


def refresh_block(b, F_all, R0, R1):
    """a cached snapshot block brought up to the current features: its models never change (fit on data before R0),
    but the stats a rule reads (e_x_*) are re-read from today's feature frame, and grid rows the block lacks (a new
    evidence date) are added with the model's output carried from the player's latest earlier row in the block.
    Returns (block, rows added). Before 2026-11-09 a cached block kept the e_x_* columns of the run that fit it, so a
    column added since was empty on every cached row (14 game-log columns in the 2026-11-08 rebuild)."""
    F = F_all[(F_all.date >= R0) & (F_all.date < R1)].copy(); F["date"] = F.date.astype("datetime64[ns]")
    b = b.copy(); b["date"] = b.date.astype("datetime64[ns]")
    ex = [c for c in F.columns if c.startswith("e_x_")]
    keys = F[["sid", "date"] + ex].drop_duplicates(["sid", "date"])
    have = pd.MultiIndex.from_frame(b[["sid", "date"]]); new = keys[~pd.MultiIndex.from_frame(keys[["sid", "date"]]).isin(have)]
    m = b[["sid", "date"]].merge(keys.assign(_in=True), on=["sid", "date"], how="left")
    hit = m._in.fillna(False).values.astype(bool)
    for c in ex:                 # today's stats where the frame has the row; a row it lacks keeps what it had
        old = b[c].values if c in b else np.full(len(b), np.nan)
        b[c] = np.where(hit, m[c].values, old)
    if not len(new): return b, 0
    model = [c for c in b.columns if c not in F.columns or c in MODEL_COLS]
    src = b[["sid", "date"] + [c for c in model if c not in ("sid", "date")]].sort_values("date")
    n = F.merge(new[["sid", "date"]], on=["sid", "date"]).drop_duplicates(["sid", "date"])
    n = pd.merge_asof(n.drop(columns=[c for c in model if c in n.columns and c not in ("sid", "date")]).sort_values("date"),
                      src.rename(columns={"date": "_from"}).assign(date=lambda x: x._from).sort_values("date"),
                      on="date", by="sid", direction="backward").dropna(subset=["_from"]).drop(columns="_from")
    return pd.concat([b, n.reindex(columns=b.columns)], ignore_index=True), len(n)


def rule_columns():
    src = Path(V.__file__).read_text()
    cols = sorted(set(re.findall(r'col\(R, "([\w]+)"\)', src)))
    base = ["sid", "date", "name", "pos", "age", "exp", "injury", "V_raw", "un_x", "rank_raw", "line_n"]
    return base + [c for c in cols if c not in base]


def vote_rows(R, responses=None):
    """rows of every player a rating-page vote was about, on the grid date of the board he was shown on"""
    df = FV.read_responses(FV.RESPONSES if responses is None else responses)
    dates = np.array(sorted(R.date.unique()), dtype="datetime64[ns]")
    key = {(s, d): i for i, (s, d) in enumerate(zip(R.sid.astype(str).values, R.date.values.astype("datetime64[ns]")))}
    idx, vd = [], {}
    for bd, sid in FV.vote_keys(df):
        try: g = dates[dates <= np.datetime64(pd.Timestamp(bd))]
        except Exception: continue
        if not len(g): continue
        vd[bd] = str(pd.Timestamp(g[-1]).date()); i = key.get((str(sid), g[-1]))
        if i is not None: idx.append(i)
    return np.array(idx, dtype=int), vd


def row_call_rows(R):
    """rows of the players and dates the dated calls name (LC.ROW_CALLS, LC.REVIEW_OPEN, LC.FLOOR_CALLS, LC.PAIR_CALLS, LC.PAIR_OPEN): each player's latest row in the week up to it"""
    want = [(day, n) for day, n, *_ in LC.ROW_CALLS + LC.REVIEW_OPEN] + [(day, n) for day, a, b in LC.PAIR_CALLS + LC.PAIR_OPEN for n in (a, b)]
    want += [(str(t.date()), n) for a, b, n, *_ in LC.FLOOR_CALLS for t in pd.date_range(a, b, freq=f"{LC.FLOOR_EVERY}D")]
    if not want or "name" not in R: return np.array([], int)
    d = pd.to_datetime(R.date).values.astype("datetime64[ns]"); nm = R.name.astype(str).values; out = []; at = {n: np.nonzero(nm == n)[0] for _, n in want}
    for day, n in want:
        t = np.datetime64(pd.Timestamp(day)); m = at[n][(d[at[n]] <= t) & (d[at[n]] >= t - np.timedelta64(7, "D"))]
        if len(m): out.append(m[np.argmax(d[m])])
    return np.array(out, dtype=int)


LAG_DAYS, LAG_SLACK = 28, 7


def lag_rows(R, idx, days=LAG_DAYS, slack=LAG_SLACK):
    """row positions in R of each kept row's player on the latest grid date at least `days` earlier (and no more
    than `slack` days before that): the 'value four weeks earlier' a cap on fast risers reads"""
    if not len(idx): return np.array([], int)
    L = pd.DataFrame(dict(sid=R.sid.astype(str).values[idx], t=pd.to_datetime(R.date.values[idx]) - pd.Timedelta(days=days)))
    G = pd.DataFrame(dict(sid=R.sid.astype(str).values, t=pd.to_datetime(R.date.values), i=np.arange(len(R))))
    m = pd.merge_asof(L.sort_values("t"), G.sort_values("t"), on="t", by="sid", direction="backward", tolerance=pd.Timedelta(days=slack))
    return np.unique(m.i.dropna().astype(int).values)


def wr_mates(R, idx):
    """for each kept WR row (positions in R), the row of his team's other WR with the highest base value that day:
    {row: mate row}. A team's top WR gets its second; nobody else on the team gets anyone but the top one."""
    if "gsis" not in R or getattr(X, "RW", None) is None: return {}
    sel = idx[R.pos.values[idx] == "WR"]
    if not len(sel): return {}
    W = np.where((R.pos.values == "WR") & np.isin(R.date.values, np.unique(R.date.values[sel])))[0]
    D = pd.DataFrame(dict(i=W, date=R.date.values[W], team=X.team_on(R.gsis.values[W], R.date.values[W], X.RW), v=R.V_raw.values[W]))
    D = D[D.team.notna()].sort_values("v", ascending=False)
    top = D.groupby(["date", "team"]).i.apply(lambda x: list(x.iloc[:2]))
    team = dict(zip(D.i, zip(D.date, D.team))); out = {}
    for i in sel:
        k = team.get(i)
        if k is None: continue
        t = top.get(k, [])
        m = t[1] if t and t[0] == i and len(t) > 1 else (t[0] if t and t[0] != i else None)
        if m is not None: out[int(i)] = int(m)
    return out


def qb_base(R, idx):
    """for each kept WR/TE row (positions in R), the base value (V_raw) of his team's best QB that day (tgt_lead's QB
    gate); NaN when the team or its QB is not known"""
    out = np.full(len(idx), np.nan)
    if "gsis" not in R or getattr(X, "RW", None) is None or not len(idx): return out
    sel = np.asarray(idx)[np.isin(R.pos.values[idx], ("WR", "TE"))]
    if not len(sel): return out
    days = np.unique(R.date.values[sel])
    Q = np.where((R.pos.values == "QB") & np.isin(R.date.values, days))[0]
    qt = X.team_on(R.gsis.values[Q], R.date.values[Q], X.RW)
    best = pd.DataFrame(dict(date=R.date.values[Q], team=qt, v=R.V_raw.values[Q])).dropna(subset=["team"]).groupby(["date", "team"]).v.max()
    st = X.team_on(R.gsis.values[sel], R.date.values[sel], X.RW)
    known = np.array([t is not None and not (isinstance(t, float) and np.isnan(t)) for t in st], dtype=bool)
    got = np.full(len(sel), np.nan)
    if known.any() and len(best):          # each (date, team)'s best QB, read in one lookup
        got[known] = best.reindex(pd.MultiIndex.from_arrays([R.date.values[sel][known], st[known]])).values.astype(float)
    look = dict(zip(sel, got))
    return np.array([look.get(i, np.nan) for i in idx], dtype=float)


def backup_table(R, pa):
    """backup_columns on every (sid, date) row of the grid frame R (finished_values' rows, in its order), with the
    keys they are a function of (sid, gsis, date, pos): computed once and read by both the history and the exported
    rows. None when it cannot be built (each caller then computes its own, as before)."""
    try:
        Rd = R.drop_duplicates(["sid", "date"]).reset_index(drop=True)
        E0 = Rd[["sid", "date", "pos", "exp", *(["e_x_free_agent"] if "e_x_free_agent" in Rd else [])]].copy()      # who has no team that day: no_deal reads it
        out = backup_columns(E0, Rd.gsis.values, pa)
        out = out.assign(**rb_line(pd.concat([Rd[["pos", "date", "injury", "e_x_ppg_cur", "e_x_ppg_l0", "e_x_gp_cur"]].reset_index(drop=True),
                                              out.reindex(columns=["e_x_dc_team", "e_x_dc_rank", *LEFT_EARLY]).reset_index(drop=True)], axis=1)))
        cols = [c for c in out.columns if c not in ("sid", "date", "pos", "exp", "e_x_free_agent")]
        key = pd.MultiIndex.from_arrays([Rd.sid.astype(str).values, pd.Series(Rd.gsis).astype(str).values,
                                         pd.to_datetime(Rd.date).values.astype("datetime64[ns]"), Rd.pos.astype(str).values])
        return dict(values=out[cols].reset_index(drop=True), key=key, n=len(Rd))
    except Exception as e:          # noqa: BLE001 - a shortcut, but rb_line's inputs come from here alone: say so
        print(f"backup_table failed, e_x_lead_out / e_x_line will be missing: {e!r}", flush=True)
        return None


LEFT_EARLY = ("e_x_last_opp_ratio", "e_x_snap_jump", "e_x_last_opp_days")     # what rb_line reads a lead back's early exit from


def rb_line(R):
    """for each running back on a team that day (needs every row of the grid, not only the exported ones): e_x_lead_out =
    1 when the best other back on his depth chart (points a game: this season's, shrunk by three games toward last
    season's) is Out / IR / PUP, e_x_lead_ppg = that back's points a game on the same blend, and e_x_line = his own place
    in line among the healthy backs (1 = next up). NaN for the rest. swap_review's RB rules read them (Oliver 2026-12-23:
    who is hurt ahead of him decides a backup's worth), and faab_value.open_job reads e_x_lead_ppg. e_x_lead_left (0-1): that
    back left his last game early, by a third or more of his usual touches and 15 -> 22 points of snap share, until he
    plays again (gone after two weeks): his injury tag only shows a week later (Clyde Edwards-Helaire and Darrel Williams, 2021-10-13)."""
    num = lambda k: pd.to_numeric(R[k], errors="coerce").values.astype(float)
    n = len(R); out = {k: np.full(n, np.nan) for k in ("e_x_lead_out", "e_x_lead_ppg", "e_x_line", "e_x_lead_left")}
    team, dc = num("e_x_dc_team"), num("e_x_dc_rank"); gp = np.nan_to_num(num("e_x_gp_cur")); cur = num("e_x_ppg_cur")
    w = np.where(np.isnan(cur), 0.0, gp / (gp + 3.0)); q = w * np.nan_to_num(cur) + (1 - w) * np.nan_to_num(num("e_x_ppg_l0"))
    hurt = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out"))
    ramp = lambda x, a, b: np.nan_to_num(np.clip((x - a) / (b - a), 0, 1))
    left = ramp(num("e_x_last_opp_ratio"), .65, .55) * ramp(num("e_x_snap_jump"), -.15, -.22) * ramp(num("e_x_last_opp_days"), 14, 10) \
        if set(LEFT_EARLY) <= set(R) else np.full(n, np.nan)
    day = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64)
    m = np.nonzero((R.pos.values == "RB") & ~np.isnan(team))[0]; o = m[np.lexsort((team[m], day[m]))]
    if not len(o): return out
    for g in np.split(o, np.nonzero((np.diff(day[o]) != 0) | (np.diff(team[o]) != 0))[0] + 1):
        if len(g) < 2: continue
        d = np.where(np.isnan(dc[g]), 9, dc[g]); best = np.argsort(-q[g], kind="stable")
        for j, i in enumerate(g):
            top = g[best[0] if best[0] != j else best[1]]; out["e_x_lead_out"][i] = float(hurt[top]); out["e_x_lead_ppg"][i] = q[top]; out["e_x_lead_left"][i] = left[top]
            if d[j] < 9: out["e_x_line"][i] = 1.0 + ((d < d[j]) & ~hurt[g]).sum()
    return out


def take_backup(E, gsis, pa, table):
    """backup_columns(E, gsis, pa) read from backup_table's rows (each column is a function of the row's sid, gsis,
    date and position only), or computed when a row is not there"""
    if table is not None:
        key = pd.MultiIndex.from_arrays([E.sid.astype(str).values, pd.Series(gsis).astype(str).values,
                                         pd.to_datetime(E.date).values.astype("datetime64[ns]"), E.pos.astype(str).values])
        ix = table["key"].get_indexer(key) if table["key"].is_unique else None
        if ix is not None and (ix >= 0).all():
            v = table["values"].iloc[ix]
            return E.assign(**{c: v[c].values for c in v.columns})
    return backup_columns(E, gsis, pa)


def backup_columns(E, gsis, pa, workers=None):
    """e_x_rookie_backup (league spend on this season's same-team, same-position rookies) and e_x_rookie_backup_use
    (the player's own usage so far over his last season) and e_x_draft_comp (same-team, same-position rookies the NFL
    took in rounds 1-2 this season) for the exported rows; needs the feature store (load_store).

    Each feature is its own function of the rows and the store, so they run side by side over `workers` forked
    processes (default faab_base.WORKERS; 1 = in this process; serial for a small E) and are assigned in the order
    they always were: the same columns either way."""
    if getattr(X, "RW", None) is None: return E
    adds = pd.DataFrame(dict(sid=pa.sid.astype(str), date=pd.to_datetime(pa.Date.astype(str).str[:10]), type=pa["Addition type"],
                             price=pa["Price paid (FAAB)"])).dropna(subset=["sid"])
    info = kp.player_info(sorted(set(adds.sid)))
    rows = pd.DataFrame(dict(sid=E.sid.astype(str).values, gsis=pd.Series(gsis).astype(str).values, date=pd.to_datetime(E.date).values, pos=E.pos.values))
    dp = pd.read_csv(ROOT / "exports" / "snapshot" / "dynastyprocess_playerids.csv", low_memory=False)
    pos_of = dp.dropna(subset=["gsis_id"]).drop_duplicates("gsis_id").set_index(dp.dropna(subset=["gsis_id"]).drop_duplicates("gsis_id").gsis_id.astype(str)).position
    gone = lambda: X.departed(dp, X.RW, X.GL) if X.GL is not None else None

    def contracts():
        try:
            from . import contracts as CT
            c = CT.load_contracts()
            return X.vet_deal_cap(rows, c), X.contract_left(rows, c), X.contract_left(rows, c, extend=True)
        except Exception as e:      # no contracts file (offline, no pyarrow): the rule reads NaN and stays off
            return e
    jobs = dict(spend=lambda: X.rookie_backup_spend(rows, adds, info, X.RW, X.GL),
                dc=lambda: X.nfl_draft_comp(rows, dp, X.RW, gone=gone()),
                dc1=lambda: X.nfl_draft_comp(rows, dp, X.RW, max_round=1, gone=gone()),
                undrafted=lambda: X.league_undrafted(rows, adds),
                draft_done=lambda: X.league_draft_done(rows, adds),
                contracts=contracts, ceiling=lambda: X.game_ceiling(rows, gl=X.GL), last_game=lambda: X.last_game(rows, X.GL, dp=dp), qb_change=lambda: X.qb_change_form(rows), vacated=lambda: X.vacated_role(rows), vacated_on=lambda: X.vacated_role(rows, days_on=35),
                cuff=lambda: X.activated_cuff(rows, lead_ppg=True), rqb=lambda: X.rookie_qb_pick(rows, X.RW), qahead=lambda: X.qb_ahead(rows, X.RW), ldown=lambda: X.lead_down(rows), room=lambda: X.rookie_room(rows.assign(exp=E.exp.values)), opts=lambda: X.other_options(rows), vopen=lambda: X.vacated_open(rows.assign(exp=E.exp.values)), nyg=lambda: X.on_team(rows, X.RW, "NYG"), dch=lambda: X.depth_chart(rows), tnow=lambda: X.team_now_l0(rows, X.RW), ncoach=lambda: X.new_coach(rows, X.RW), frk=lambda: X.finish_ranks(rows), dmates=lambda: X.depth_mates(rows),
                susp=lambda: X.suspended_last(rows, X.SUSP), eir=lambda: X.ended_ir(rows), cir=lambda: X.camp_ir(rows), pir=lambda: X.post_ir(rows), qb3=lambda: X.third_qb(rows), swk=lambda: X.signed_week(rows), ntd=lambda: X.new_team_days(rows), conc=lambda: X.concussions(rows, X.GL, extra=pd.read_csv(X.DATA / "concussions.csv", parse_dates=["date"])))
    if X.GL is not None:
        jobs.update(te_one_off=lambda: X.te_one_off(rows, X.GL, X.RW), ypc=lambda: X.ypc_with_current(rows, X.GL),
                    overtaken=lambda: X.overtaken_by_rookie(rows, X.GL, X.RW, dp), te_top3=lambda: X.te_top3(rows, X.GL, pos=pos_of),
                    round5=lambda: X.round5_columns(rows, X.GL, pos_of, adds), rb_room=lambda: X.rb_room(rows, X.GL, X.RW, dp, pos_of))
    J = _run_jobs(jobs, workers if len(E) >= 2000 else 1)
    sp, sn = J["spend"]
    E = E.assign(e_x_rookie_backup=np.round(sp, 5), e_x_rookie_backup_held=np.round(sn, 5), e_x_draft_comp=J["dc"], e_x_draft_comp_r1=J["dc1"])
    E = E.assign(e_x_league_undrafted=np.round(J["undrafted"], 5))
    E = E.assign(e_x_league_draft_done=J["draft_done"])
    if X.GL is not None:
        E = E.assign(e_x_te_one_off=J["te_one_off"], e_x_ypc_3s=np.round(J["ypc"], 5),
                     e_x_overtaken=np.round(J["overtaken"], 5), e_x_te_top3=J["te_top3"])
        E = E.assign(**{k: (np.round(v, 5) if np.asarray(v).dtype.kind == "f" else v) for k, v in J["round5"].items()})
        rk, cp = J["rb_room"]
        E = E.assign(e_x_rb_prev_rank=rk, e_x_rb_comp=cp)
    E = E.assign(**{f"e_x_{k}": v for k, v in {**J["ceiling"], **J["last_game"]}.items()})
    E = E.assign(e_x_vacated=J["vacated"], e_x_vacated_on=J["vacated_on"], e_x_cuff_act=J["cuff"][0], e_x_cuff_lead_ppg=J["cuff"][1][0], e_x_cuff_lead_ypc=J["cuff"][1][1], e_x_cuff_lead_eff=J["cuff"][1][2], e_x_rookie_qb_pick=J["rqb"], e_x_qb_ahead=J["qahead"], e_x_nyg=J["nyg"], e_x_susp_last=J["susp"], e_x_dc_rank=J["dch"][0], e_x_dc_prev=J["dch"][1], e_x_tnow_win_l0=J["tnow"][0], e_x_tnow_implied_l0=J["tnow"][1], e_x_new_coach=J["ncoach"], e_x_best_rank_4y=J["frk"][0], e_x_team_rank_l0=J["frk"][1], e_x_dc_team=J["dmates"][0], e_x_dc_won2=J["dmates"][1])
    E = E.assign(e_x_lead_down=J["ldown"][0], e_x_lead_rest=J["ldown"][1], e_x_vac_open=J["vopen"], e_x_room_best=J["room"][0], e_x_room_age=J["room"][1], e_x_room_no1=J["room"][2], e_x_other_option=J["opts"])
    E = E.assign(e_x_ended_ir=J["eir"][0], e_x_pup_open=J["eir"][1], e_x_camp_ir=J["cir"], e_x_post_ir=J["pir"], e_x_qb3=J["qb3"], e_x_signed_week=J["swk"], e_x_new_team_days=J["ntd"], e_x_conc=np.round(J["conc"][0], 4), e_x_conc_games=J["conc"][1])
    E = E.assign(e_x_ppg_alt_qb=J["qb_change"][0], e_x_n_alt_qb=J["qb_change"][1], e_x_ppg_main_qb=J["qb_change"][2])
    off_ = pd.read_csv(X.DATA / "offfield_events.csv", parse_dates=["start", "end"])
    E = E.assign(e_x_jailed=X.jailed(rows.gsis.values, rows.date.values, off_), e_x_retired=X.jailed(rows.gsis.values, rows.date.values, off_, "retired"))
    E = E.assign(e_x_case=open_case(rows.gsis.values, rows.date.values, pd.read_csv(X.DATA / "open_cases.csv", parse_dates=["start", "end"])))
    E = E.assign(e_x_named_start=open_case(rows.gsis.values, rows.date.values, pd.read_csv(X.DATA / "named_starters.csv", parse_dates=["start", "end"])))     # same reading: 1 from start to the day before end
    E = E.assign(e_x_cancer=came_back(rows.gsis.values, rows.date.values, pd.read_csv(X.DATA / "cancer_comebacks.csv", parse_dates=["start"])))
    E = E.assign(e_x_year_out=year_out(rows.gsis.values, rows.date.values, pd.read_csv(X.DATA / "camp_season_enders.csv", parse_dates=["start"])))
    E["e_x_camp_ir"] = np.maximum(E.e_x_camp_ir, camp_out(rows.gsis.values, rows.date.values, pd.read_csv(X.DATA / "camp_season_enders.csv", parse_dates=["start"])))
    if isinstance(J["contracts"], Exception):
        print(f"contracts unavailable ({type(J['contracts']).__name__}): e_x_vet_deal_cap left empty")
    else:
        E = E.assign(e_x_vet_deal_cap=J["contracts"][0], e_x_contract_left=J["contracts"][1], e_x_deal_left=J["contracts"][2])
        E = no_deal(E)
    return E


def no_deal(E):
    """a man without a team has no deal, whatever was left on the one he was let go from: -1 seasons left"""
    if "e_x_free_agent" not in E: return E
    none = np.nan_to_num(np.asarray(E.e_x_free_agent, float)) > 0
    old = {k: np.asarray(E[k], float) for k in ("e_x_contract_left", "e_x_deal_left") if k in E}
    return E.assign(**{k: np.where(none & (v >= 0), -1.0, v) for k, v in old.items()})


def open_case(gsis, date_v, cases):
    """1 while a serious legal case against a player is open (data/faab_value/open_cases.csv: from its first filing to the decision), else 0"""
    out = np.zeros(len(gsis)); g = np.asarray(gsis)
    for r in cases.itertuples():
        out = np.maximum(out, ((g == r.gsis_id) & (date_v >= np.datetime64(r.start)) & (date_v < np.datetime64(r.end))).astype(float))
    return out


def camp_out(gsis, date_v, hurt):
    """1 from the day a season-ending injury before week 1 was reported (data/faab_value/camp_season_enders.csv, dated from public reports) to the second week of
    the season, when the weekly injured-reserve tag has taken over; else 0 (added to e_x_camp_ir). Weekly rosters start with week 1, so Cam Akers read as healthy for eight weeks after he tore
    his Achilles on July 20, 2021"""
    out = np.zeros(len(gsis)); g = np.asarray(gsis)
    for r in hurt.itertuples():
        end = pd.Timestamp(X.KO_ALL.get(r.start.year, f"{r.start.year}-09-08")) + pd.Timedelta(days=9)
        out = np.maximum(out, ((g == r.gsis_id) & (date_v >= np.datetime64(r.start)) & (date_v < np.datetime64(end))).astype(float))
    return out


def year_out(gsis, date_v, hurt):
    """1 from the day a player was ruled out for the season (data/faab_value/camp_season_enders.csv) to January 31, 0.5 from then to the sixth week of the next season, else 0
    (faab_value.out_hold)"""
    out = np.zeros(len(gsis)); g = np.asarray(gsis)
    for r in hurt.itertuples():
        y = r.start.year + 1; feb, ko = np.datetime64(f"{y}-02-01"), np.datetime64(pd.Timestamp(X.KO_ALL.get(y, f"{y}-09-08")) + pd.Timedelta(days=42)); m = g == r.gsis_id
        out = np.maximum(out, np.where(m & (date_v >= np.datetime64(r.start)) & (date_v < feb), 1.0, np.where(m & (date_v >= feb) & (date_v < ko), 0.5, 0.0)))
    return out


def came_back(gsis, date_v, back):
    """1 from the day a player was back from cancer (data/faab_value/cancer_comebacks.csv, dated from public reports), else 0"""
    out = np.zeros(len(gsis)); g = np.asarray(gsis)
    for r in back.itertuples():
        out = np.maximum(out, ((g == r.gsis_id) & (date_v >= np.datetime64(r.start))).astype(float))
    return out


_JOBS = None


def _job(name):
    return _JOBS[name]()


def _run_jobs(jobs, workers=None):
    """{name: thunk()} for independent thunks, over forked processes (they share the parent's tables); the children
    run pandas / numpy only, no OpenMP"""
    global _JOBS
    if not workers:
        from . import faab_base as B
        workers = B.WORKERS
    n = min(max(1, int(workers)), len(jobs))
    if n <= 1:
        return {k: f() for k, f in jobs.items()}
    import multiprocessing as mp
    _JOBS = jobs
    try:
        with mp.get_context("fork").Pool(n) as pool:
            return dict(zip(jobs, pool.map(_job, list(jobs), chunksize=1)))
    finally:
        _JOBS = None


def export(R, tr, cut, out=V.DATA, responses=None, pa=None, backup=None):
    """the committed inputs: the as-of board + every evidence row + every voted row, and the evidence structure"""
    now = R.date.max(); latest = np.where(R.date.values == np.datetime64(now))[0]
    vi, vd = vote_rows(R, responses)
    cd = R.date[R.date <= pd.Timestamp(LC.CALLS_DATE)].max()          # the board the league's calls were about, kept for good
    # and the board of each day a group of calls was made (each group is judged on its own day's board)
    cds = {d: R.date[R.date <= pd.Timestamp(d)].max() for d in LC.CALL_DATES}; cds = {d: x for d, x in cds.items() if pd.notna(x)}
    keep = [np.datetime64(x) for x in ([cd] if pd.notna(cd) else []) + list(cds.values())]
    calls = np.where(np.isin(R.date.values.astype("datetime64[ns]"), np.array(keep, dtype="datetime64[ns]")))[0]
    idx = np.unique(np.r_[cut, [i for _, s in tr for side in s for i in side[1]], latest, vi, calls, row_call_rows(R)].astype(int))
    mates = wr_mates(R, idx)                                          # each WR's top teammate WR that day (and his row)
    idx = np.unique(np.r_[idx, list(mates.values())].astype(int))
    idx = np.unique(np.r_[idx, lag_rows(R, idx)].astype(int))          # and each one's row four weeks earlier
    need = [c for c in rule_columns() if c in R]
    E = R.iloc[idx][need].copy()
    E["wr_mate"] = [str(R.sid.values[mates[i]]) if i in mates else "" for i in idx]
    E["e_x_qb_base"] = np.round(qb_base(R, idx), 5)
    if pa is not None and "gsis" in R: E = take_backup(E, R.gsis.values[idx], pa, backup)
    E["date"] = pd.to_datetime(E.date).dt.strftime("%Y-%m-%d")
    for c in E.columns:
        if E[c].dtype.kind == "f": E[c] = E[c].astype("float64").round(5)
    E.to_csv(out / "inputs.csv", index=False)
    key = lambda i: [str(R.sid.values[i]), pd.Timestamp(R.date.values[i]).strftime("%Y-%m-%d")]
    json.dump(dict(as_of=str(pd.Timestamp(now).date()), calls_date=str(pd.Timestamp(cd).date()) if pd.notna(cd) else None,
                   call_dates={d: str(pd.Timestamp(x).date()) for d, x in cds.items()},
                   trades=[dict(date=str(d.date()), sides=[dict(other_value=round(float(pk), 3), players=[key(i) for i in ix]) for pk, ix in s]) for d, s in tr],
                   cuts=[key(i) for i in cut], vote_dates=dict(sorted(vd.items()))), open(out / "evidence.json", "w"), indent=0)
    return len(E)


def draft_classes():
    """NFL rounds 1-2 picks per (draft year, position) from nflverse's draft picks (the frozen base's class context);
    None (the base then counts the universe's own players) when the file is not cached"""
    from . import faab_frozen as FZ
    f = D.CACHE / "draft_picks.parquet"
    return FZ.class_table(pd.read_parquet(f, columns=["season", "round", "position"])) if f.exists() else None


def rebuild(full=False, fetch=True, log=print, end=None, out=None, max_minutes=None, refreeze=False, frozen=None):
    """everything. The base is the frozen one (faab_frozen, data/faab_value/frozen/): applied to every grid date from
    the 2020 startup draft on, reading no KTC. `refreeze=True` (or `full=True`, or no manifest at all) fits it first,
    on all history, and writes it to `frozen` (default the committed folder): a reviewed change, like a params refit.
    A manifest whose model files are missing is restored from its asset_url (faab_frozen.ensure), never refit."""
    from . import faab_base as B          # the models need scikit-learn / scipy (the rebuild workflow installs them)
    from . import faab_formula as FM
    from . import faab_frozen as FZ
    t0 = time.time(); WORK.mkdir(parents=True, exist_ok=True)
    fdir = Path(frozen) if frozen else FZ.DIR
    refreeze = refreeze or full or not FZ.exists(fdir)
    last = D.current_season()
    if fetch: D.fetch_all(last, log=log)
    # the feature store (it writes only its own files) is built in a forked process while this one reads the league
    # tables and the league-date stats frame, which never read the store; then the store is loaded as before
    child = _fork(X.build_store, last)
    pa = I.player_additions_sid(); TR = I.trades(pa); drops = I.drops(pa); picks = I.Picks(pa)
    LF = I.league_frame(pa)
    _join(child, X.build_store, last, log)
    X.load_store()
    o0 = X.add_x(LF); LR = B.league_rows(o0, pa)
    E = I.evidence(LR)
    ED = evidence_dates(TR, pa)
    # the grid from the supply universe's first Tuesday: rows before the first valued date (the 2020 startup draft)
    # are the universe only
    F_all = X.add_x_parallel(I.grid_frame(pa, E, start=FZ.UNIVERSE_START, end=end, dates=ED))
    U = FZ.universe(F_all)
    seasons = B.load_seasons(last)
    classes = draft_classes()
    log(f"frames: league {len(o0)}, grid {len(F_all)}, supply universe {len(U)} ({time.time() - t0:.0f}s)")
    if refreeze:
        Fd = X.add_x(I.ktc_panel())           # KTC is read here only: the translator's training scale
        fb = B.Football(seasons).fit(B.season_done(pd.Timestamp(end) if end else pd.Timestamp.today().normalize()))
        import os           # a league-price-step change can keep a stored base's translators (FAAB_REUSE_TRANSLATORS=dir)
        ru = os.environ.get("FAAB_REUSE_TRANSLATORS")
        FB = FZ.FrozenBase.fit(Fd, LR, U, fb, log=log, classes=classes, reuse=FZ.FrozenBase.load(ru) if ru else None)
        FB.save(fdir); del Fd
        log(f"froze the base into {fdir} ({sum(f.stat().st_size for f in fdir.glob('*')) / 1e6:.1f} MB, {time.time() - t0:.0f}s)")
    else:
        FB = FZ.FrozenBase.load(FZ.ensure(fdir, log=log))
        log(f"frozen base {fdir} (frozen {FB.meta.get('freeze_date')}, {FB.meta['bags']} bags)")
    # (Oliver 2026-11-09: a player's value must not change because he was in a trade) the base routes each player to
    # his last league price and its anchors read it; a trade's price is the trade itself, so only draft, waiver and
    # free-agent prices anchor a value (ROUTE_TRADES False). The frozen models' fit still learns from every channel.
    # A $0 pickup is no price at all (FREE_PRICES False): nobody bid, he was simply there. It used to pull the base toward $0 the
    # next day (Justin Herbert $1,202 -> $89 on 2020-09-24, the day after a free add). A real bid still counts.
    LRa = LR if ROUTE_TRADES else LR[LR.ch != "trade"]
    if not FREE_PRICES: LRa = LRa[~(LRa.ch.isin(["waiver", "free"]) & (LRa.price.fillna(0) <= 0))]
    LRv = LRa[LRa.date <= (pd.Timestamp(end) if end else LRa.date.max())]
    Fg = F_all[F_all.date >= FZ.GRID_START]; del F_all       # one copy of the grid in memory while the base runs
    import os               # FAAB_PREDICT_CACHE=0: predict every row (the cache returns the same floats, only faster)
    pc = None if os.environ.get("FAAB_PREDICT_CACHE", "1") == "0" else WORK / "predict"
    Bk = FB.apply(Fg, LRv, U, seasons, log=log, classes=classes, cache=pc)
    del Fg
    # rows that exist only for an evidence date's full board are smoothed after the others, so adding them changes no
    # other row's value (each is smoothed with the rows before it)
    old = set(zip(E.sid.astype(str), pd.to_datetime(E.date).values.astype("datetime64[ns]")))
    gd = set(I.grid_dates(start=FZ.GRID_START, end=end).values.astype("datetime64[ns]"))
    bd = Bk.date.values.astype("datetime64[ns]")
    xtra = np.array([(d not in gd) and ((s_, d) not in old) for s_, d in zip(Bk.sid.astype(str).values, bd)], dtype=bool)
    tl = B.smooth_route(Bk.loc[~xtra, ["sid", "date", "L"]].copy(), LRa[["sid", "date", "y"]])
    if xtra.any():
        t2 = B.smooth_route(Bk[["sid", "date", "L"]].copy(), LRa[["sid", "date", "y"]])
        k2 = set(zip(Bk.sid.astype(str).values[xtra], bd[xtra]))
        tl = pd.concat([tl, t2[[(a, d) in k2 for a, d in zip(t2.sid.astype(str).values, t2.date.values.astype("datetime64[ns]"))]]], ignore_index=True)
    TL = Bk.merge(tl[["sid", "date", "Ls", "Lf", "a_y", "a_date"]], on=["sid", "date"], how="left")
    log(f"base: {len(TL)} rows ({time.time() - t0:.0f}s)")
    try:        # the base's own columns, cached for diagnostics (git-ignored; nothing reads it back)
        bc = [c for c in ("sid", "date", "pos", "age", "exp", "L", "S", "Ls", "Lf", "a_y", "ctx_repl", "PV", "u0", "aS0") if c in TL]
        TL[bc].to_parquet(WORK / ("base.parquet" if end is None else "base_partial.parquet"))
    except Exception as e:      # noqa: BLE001 - a diagnostics cache only
        log(f"base cache not written ({type(e).__name__})")
    PW = pd.read_csv(ROOT / "exports" / "player_week.csv", usecols=["Player", "Year", "Week", "Injury?"], low_memory=False)
    TRK = pd.read_csv(ROOT / "data" / "injury_tracker.csv", dtype={"player_id": str})
    RPK = pd.read_csv(ROOT / "exports" / "rookie_picks.csv")
    F = FM.Formula(TL, pa, RPK, E, seasons, PW, TRK, holding=FB.holding)
    if refreeze or FB.holding is None:       # the holding map is fit once, on the frozen base's smoothed values
        FB.save_holding(F._hold, fdir); log(f"holding map fit on {F._hold['n']} evidence rows, stored")
    R = pd.concat(formula_frames(F), ignore_index=True)
    log(f"formula: {len(F.GRID)} grid dates ({time.time() - t0:.0f}s)")
    for c in R.columns:
        if R[c].dtype == "float64": R[c] = R[c].astype("float32")
    players = json.load(open(ROOT / "exports" / "snapshot" / "sleeper_players_nfl.json"))
    R = add_rank(latest_status(R, players))
    R.to_parquet(WORK / ("raw.parquet" if end is None else "raw_partial.parquet"))
    tr, cut = evidence_rows(R, TR, pa, picks, drops)
    BK = backup_table(R, pa)              # the league-spend / NFL-draft columns once, for the inputs and the history
    n = export(R, tr, cut, out or V.DATA, pa=pa, backup=BK)
    log(f"exported {n} input rows, {len(tr)} trades, {len(cut)} cuts as of {R.date.max().date()} ({time.time() - t0:.0f}s)")
    write_history(R, pa, picks, out or V.DATA, log=log, backup=BK)
    if end is None:         # the scoreboard's unowned players (24c-24g): a separate pass that changes nothing above
        try:
            from . import faab_unowned as UN
            del F, BK
            UN.refresh(pa, TL, FB, LRv, LRa, U, seasons, classes, E, RPK, PW, TRK, players, out=out or V.DATA,
                       full=refreeze or os.environ.get("FAAB_UNOWNED_FULL") == "true", log=log)
        except Exception as e:      # noqa: BLE001 - logged; the last pool stays committed
            log(f"unowned players NOT refreshed ({type(e).__name__}: {e})")
    return R


_FORMULA = None


def _fork(fn, *a):
    """fn(*a) in a forked process (None where fork is unavailable: _join then runs it here)"""
    try:
        import multiprocessing as mp, sys
        sys.stdout.flush(); sys.stderr.flush()      # (or the child would print this process's buffered lines again)
        p = mp.get_context("fork").Process(target=fn, args=a); p.start(); return p
    except Exception:          # noqa: BLE001 - no fork: run it in this process
        return None


def _join(p, fn, last, log):
    if p is None: return fn(last, log=log)
    p.join()
    if p.exitcode != 0: raise RuntimeError(f"{fn.__name__} failed in its process (exit {p.exitcode})")


def _formula_at(g):
    d = _FORMULA.at(g)
    keep = [c for c in KEEP if c in d] + [c for c in d.columns if c.startswith("e_x_")]
    return d.reset_index().rename(columns={"index": "sid"})[["sid"] + [c for c in keep if c != "sid"]].assign(date=pd.Timestamp(g))


def formula_frames(F, workers=None):
    """the formula on every grid date, in grid order. Each date reads only the formula's inputs (its caches are pure),
    so the dates are spread over `workers` forked processes (default faab_base.WORKERS; 1 = in this process): the
    same frames, ~4x sooner on a 4-core runner. Forked (the formula's base timeline is shared, not copied); the
    children run no OpenMP code."""
    global _FORMULA
    if not workers:     # faab_base needs scipy / scikit-learn: import it only for its default worker count
        from . import faab_base as B
        workers = B.WORKERS
    n = max(1, int(workers)); _FORMULA = F
    try:
        if n == 1 or len(F.GRID) < 2 * n:
            return [_formula_at(g) for g in F.GRID]
        import multiprocessing as mp
        with mp.get_context("fork").Pool(n) as pool:
            return pool.map(_formula_at, F.GRID, chunksize=max(1, len(F.GRID) // (8 * n)))
    finally:
        _FORMULA = None


def write_history(R, pa, picks, out=V.DATA, log=print, backup=None):
    """the build's dated FAAB values (lotg_support.faab_history): every grid row valued with the committed params.
    A failure here never blocks the inputs: the previous history stays committed."""
    from . import faab_history as FH
    t1 = time.time()
    try:
        H = FH.finished_values(R, pa, V.load_params(), backup=backup, keep=WORK / "rule_rows.parquet")
        n = FH.write(H, FH.pick_price_table(picks), out)
        log(f"history: {n} player-date values, {H.date.nunique()} dates, {H.sid.nunique()} players ({time.time() - t1:.0f}s)")
        return n
    except Exception as e:      # noqa: BLE001 - logged, the inputs are already written
        log(f"history NOT written ({type(e).__name__}: {e})")
        return None


def reprice_evidence(out=None, log=print):
    """evidence.json's trades re-derived on the committed inputs with today's pick prices (no refit, no fetch): the
    pick / FAAB side values change, the players and cuts do not. For a change to faab_inputs.Picks between rebuilds
    (2026-11-10: pick slots fade in, faab_pick_slots); the inputs hold every evidence row, so evidence_rows on them
    reproduces the rebuild's trades exactly (same order, same players)."""
    out = Path(out or V.DATA)
    R = V.load_inputs(out); ev = json.load(open(out / "evidence.json"))
    pa = I.player_additions_sid(); TR = I.trades(pa); picks = I.Picks(pa)
    tr, _ = evidence_rows(R, TR, pa, picks, I.drops(pa))
    key = lambda i: [str(R.sid.values[i]), pd.Timestamp(R.date.values[i]).strftime("%Y-%m-%d")]
    new = [dict(date=str(d.date()), sides=[dict(other_value=round(float(pk), 3), players=[key(i) for i in ix]) for pk, ix in s]) for d, s in tr]
    same = [dict(date=t["date"], sides=[dict(players=x["players"]) for x in t["sides"]]) for t in ev["trades"]]
    if same != [dict(date=t["date"], sides=[dict(players=x["players"]) for x in t["sides"]]) for t in new]:
        log("evidence trades differ from the committed ones beyond their pick values: run the full rebuild instead")
        return None
    n = sum(a["other_value"] != b["other_value"] for t0, t1 in zip(ev["trades"], new) for a, b in zip(t0["sides"], t1["sides"]))
    ev["trades"] = new
    json.dump(ev, open(out / "evidence.json", "w"), indent=0)
    log(f"repriced {n} trade sides of {len(new)} trades")
    return n


def history_only(out=None, log=print):
    """refresh the dated FAAB values from the cached grid frame (after a params.json change; no refit, no fetch)"""
    p = WORK / "raw.parquet"
    if not p.exists():
        log(f"no cached grid frame at {p}: run the full rebuild first")
        return None
    X.load_store()
    pa = I.player_additions_sid(); picks = I.Picks(pa)
    R = pd.read_parquet(p)
    return write_history(R, pa, picks, out or V.DATA, log=log)
