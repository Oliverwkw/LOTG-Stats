"""FAAB readiness scoreboard: Oliver's 2026-12-10 targets for how well FAAB values match the league.

Every metric of the 2026-12-10 FAAB-vs-KTC study (trades, waivers, cuts, drafts, votes, calls, chat, stability,
and each column test of the build's FAAB Value columns) is computed here from committed data and one value source
(a faab_history.FaabIndex: history.csv, or a history re-valued with candidate params from the rebuild's rule rows),
and checked against its target in data/faab_value/scoreboard_targets.json ("ge" = higher is better, "le" = lower is
better, "abs_le" = within that distance of 0). FAAB is "ready" when every target is met (Oliver); call 42 (every
league call passes) must hold after every change. Review every rule change and refit against it, in addition to the
existing tests (calls, try-rule bar).

KTC is read for two fixed references only, never for a value: which side of a trade holds KTC's best asset (#14) and
which player of a vote pair KTC ranks higher (#36). They live in data/faab_value/scoreboard_ktc.csv, refreshed by
`scripts/faab_scoreboard.py ktc-refs` where the KTC cache is on disk (the rebuild restores it).

Waiver dollars are not one scale across the year or across seasons (Oliver: "$1 now and $1 in June and $1 in
September are all different, and that is not consistent year to year"), so the bid metrics (17-22, 25) are computed
within each (season, phase) stratum and pooled by count; the pooled-over-all-time number is shown beside them.

  ctx = Context.load()                    # the league events, cached under .cache/faab/ (~1 s warm)
  fidx = FaabIndex.load()                 # or index_for(params) / index_from_rule_rows(E, params)
  S = scoreboard(ctx, fidx, params)       # one row per metric: value, target, dir, met
"""
from __future__ import annotations

import hashlib
import json
import pickle
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import faab_history as FH

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ROOT / "exports"
DATA = ROOT / "data" / "faab_value"
TARGETS = DATA / "scoreboard_targets.json"
KTC_REFS = DATA / "scoreboard_ktc.csv"
KTC_METRICS = DATA / "scoreboard_ktc_metrics.json"
CACHE = ROOT / ".cache" / "faab" / "scoreboard"
PAD = 25.0                       # the fit's pad on a trade side (faab_value.trade_err)
NPERM = 60                       # random pairings behind the normalized trade error
FAAB_FROM = 2022                 # (Oliver 2026-12-10) $0-pickup and cut-value tests (#23, 24, 24b, 29) from the first FAAB season:
                                 # 2020 (ESPN) and 2021 (rolling waivers) had no bids, so a $0 pickup then was not a cheap player
INJ_MATE_W = 0.5                 # (Oliver 2026-12-10) a roster mate the NFL lists IR / PUP / Out that week counts this much toward the
                                 # cut band (#27, 28): he sits in a reserve slot and is rarely cut, but not never
CUT_BAND_EXTRA = 2               # (Oliver 2026-12-14) #27: widen the cut band "until 65% is achieved" (60% on the old
                                 # band was past a held-out model on every FAAB input, 55.3%): bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+)
SINGLE_VOTER_W = 0.5             # a board only one team voted on counts half again (Oliver: "further discount")
MIN_STRATUM = 8                  # a waiver stratum needs this many rows to enter a pooled rank correlation


# ------------------------------------------------------------------------------------------------ small helpers

def _day(x) -> date:
    return x if isinstance(x, date) else pd.Timestamp(str(x)[:10]).date()


def spearman(a, b) -> float:
    a = pd.Series(np.asarray(a, float)); b = pd.Series(np.asarray(b, float))
    m = a.notna() & b.notna()
    if m.sum() < 3:
        return float("nan")
    ra, rb = a[m].rank(), b[m].rank()
    if ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def auc(pos, neg) -> float:
    pos = np.asarray(pos, float); neg = np.asarray(neg, float)
    if not len(pos) or not len(neg):
        return float("nan")
    allv = np.concatenate([pos, neg]); r = pd.Series(allv).rank().values
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def phase(d: date) -> str:
    """the waiver-dollar phase of the league year (bids are compared only within one season's phase)"""
    m = d.month
    if m in (8, 9):
        return "1 early (Aug-Sep)"
    if m in (10, 11):
        return "2 mid (Oct-Nov)"
    if m in (12, 1):
        return "3 late (Dec-Jan)"
    return "4 offseason (Feb-Jul)"


def league_year(d: date) -> int:
    return d.year if d.month >= 2 else d.year - 1


def strat_spearman(df, x, y) -> float:
    """count-weighted mean Spearman within (league year, phase) strata of MIN_STRATUM+ rows"""
    num = den = 0.0
    for _, g in df.groupby(["ly", "ph"]):
        g = g.dropna(subset=[x, y])
        if len(g) < MIN_STRATUM:
            continue
        r = spearman(g[x], g[y])
        if r == r:
            num += r * len(g); den += len(g)
    return num / den if den else float("nan")


def _fingerprint(paths) -> str:
    h = hashlib.sha1()
    for p in paths:
        p = Path(p)
        if p.is_dir():
            for f in sorted(p.rglob("*.json")):
                st = f.stat(); h.update(f"{f}:{st.st_size}:{int(st.st_mtime)}".encode())
        elif p.exists():
            st = p.stat(); h.update(f"{p}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()[:16]


# ------------------------------------------------------------------------------------------------ the events

class Context:
    """every league event the metrics read (value-free), parsed once and cached"""

    VERSION = 5

    @classmethod
    def inputs(cls, root: Path = ROOT):
        e = root / "exports"
        return [e / f for f in ("trades.csv", "add_drops.csv", "player_additions.csv", "rookie_picks.csv",
                                "non_rookie_picks.csv", "player_week.csv")] + [
            e / "snapshot", root / "data" / "votes" / "responses.csv", root / "data" / "faab_value" / "chat_evidence.csv",
            KTC_REFS, Path(__file__)]

    @classmethod
    def load(cls, root: Path = ROOT, cache: bool = True) -> "Context":
        fp = f"v{cls.VERSION}-" + _fingerprint(cls.inputs(root))
        f = CACHE / f"context-{fp}.pkl"
        if cache and f.exists():
            try:
                return pickle.load(open(f, "rb"))
            except Exception:      # noqa: BLE001 - rebuilt below
                pass
        c = cls(root)
        if cache:
            CACHE.mkdir(parents=True, exist_ok=True)
            for old in CACHE.glob("context-*.pkl"):
                old.unlink()
            pickle.dump(c, open(f, "wb"))
        return c

    def __init__(self, root: Path = ROOT):
        import sys
        if str(root / "src") not in sys.path:
            sys.path.insert(0, str(root / "src"))          # faab_derived reads the build's calendar (lotg)
        from . import faab_derived as FD
        e = root / "exports"
        self.root = root
        players = json.load(open(e / "snapshot" / "sleeper_players_nfl.json"))
        seasons = [int(p.name.split("_")[1]) for p in (e / "snapshot").glob("season_*")]
        self.cur_season = max(seasons) if seasons else date.today().year
        self.today = date.today()
        self.pos = {s: (p or {}).get("position") or "" for s, p in players.items()}
        self.yexp = {s: (p or {}).get("years_exp") for s, p in players.items()}
        refs = pd.read_csv(KTC_REFS, dtype=str) if KTC_REFS.exists() else pd.DataFrame(columns=["kind", "key", "a", "b"])
        self.ktc = {(r.kind, r.key): (float(r.a) if r.a not in ("", "nan", None) and r.a == r.a else np.nan,
                                      float(r.b) if r.b not in ("", "nan", None) and r.b == r.b else np.nan)
                    for r in refs.itertuples()}
        X = FD.load(e)
        self.pa = X["player_additions"]
        self.draft_days = FD.draft_days(self.pa)
        self._trades(X, FD)
        self._waivers(e)
        self._cuts(e, FD)
        self._drafts(e)
        self._votes(root)
        ch = pd.read_csv(root / "data" / "faab_value" / "chat_evidence.csv", dtype={"sid": str})
        self.chat = ch
        self.tables = X

    # ---- trades
    def _trades(self, X, FD):
        tr = X["trades"]
        sides = FD.trade_sides(tr, X["rookie_picks"], X["player_additions"], X["non_rookie_picks"])
        self.trade_sides = sides
        rows, seen = [], set()
        num = lambda v: pd.to_numeric(v, errors="coerce")
        for i, (rd, (rs, ss)) in enumerate(zip(tr.to_dict("records"), sides)):
            n_teams = int(num(rd.get("Number of teams involved")) or 2)
            dt = str(rd["Date"]); d = FD._utc_day(rd["Date"])
            pair = tuple(sorted([str(rd["Team"]), str(rd.get("Team's traded with 1"))]))
            swaps = isinstance(rd.get("Pick swaps and protections"), str) and bool(rd.get("Pick swaps and protections").strip())
            season = int(num(rd.get("Season"))) if pd.notna(num(rd.get("Season"))) else league_year(d)
            key = f"{dt}|{pair[0]}|{pair[1]}"
            first2 = n_teams == 2 and key not in seen
            if n_teams == 2:
                seen.add(key)
            rows.append(dict(i=i, date=d, season=season, team=str(rd["Team"]), n_teams=n_teams, swaps=swaps,
                             key=key, first=first2, net=num(rd.get("Net points")),
                             A=rs, B=ss,
                             A_exp=[self._exp(s, season) for s in rs.players], B_exp=[self._exp(s, season) for s in ss.players]))
        self.trades = rows

    def _exp(self, sid, season):
        y = self.yexp.get(str(sid))
        return np.nan if y is None else y - (self.cur_season - int(season))

    # ---- waivers (Sleeper claims, failed ones included) and add/drops
    def _waivers(self, e):
        from . import db
        M = db.snapshot_frames()["sleeper_moves"]
        M = M[(M["type"] == "waiver") & (M["Move"] == "add")].copy()
        M["d"] = pd.to_datetime(M["Status updated (ET)"]).dt.date
        runs = []
        for (sid, d), g in M.groupby(["Player ID", "d"]):
            w = g[g.status == "complete"]; lo = g[g.status == "failed"]
            runs.append(dict(sid=str(sid), date=d, won=len(w) > 0,
                             win_bid=float(w["Waiver bid"].max()) if len(w) else np.nan,
                             max_fail=float(lo["Waiver bid"].max()) if len(lo) else np.nan,
                             n_bidders=int(g.Team.nunique())))
        W = pd.DataFrame(runs)
        W["win_bid"] = W.win_bid.where(~(W.won & W.win_bid.isna()), 0.0)    # a won claim with no bid is a $0 claim
        W["top_bid"] = W[["win_bid", "max_fail"]].max(axis=1)
        W["ly"] = [league_year(d) for d in W.date]; W["ph"] = [phase(d) for d in W.date]
        self.waivers = W
        ad = pd.read_csv(e / "add_drops.csv", dtype={"Player Added ID": str, "Player Dropped ID": str}, low_memory=False)
        ad["d"] = [_day(x) for x in ad.Date]
        typ = ad["type of add/drop (waiver/free agency)"].astype(str).str.lower()
        ad["kind"] = np.where(typ.str.contains("waiver"), "waiver", np.where(typ.str.contains("free"), "fa", "other"))
        ad["bid"] = pd.to_numeric(ad.Faab, errors="coerce")
        ad["ly"] = [league_year(d) for d in ad.d]; ad["ph"] = [phase(d) for d in ad.d]
        self.adds = ad[["Team", "d", "Season", "kind", "bid", "Player Added ID", "Player Dropped ID", "ly", "ph"]].rename(
            columns={"Player Added ID": "added", "Player Dropped ID": "dropped"})

    # ---- cuts with the cutting team's roster that week
    def _cuts(self, e, FD):
        pw = pd.read_csv(e / "player_week.csv", dtype={"Player ID": str}, usecols=["Player ID", "Team", "Year", "Week"], low_memory=False)
        pw = pw.dropna(subset=["Year", "Week"])
        wk = {(y, w): FD.week_tuesday(int(y), int(w)) - timedelta(days=1) for y, w in pw[["Year", "Week"]].drop_duplicates().itertuples(index=False)}
        pw["wd"] = [wk[(y, w)] for y, w in zip(pw.Year, pw.Week)]
        yw = {d: (int(y), int(w)) for (y, w), d in wk.items()}
        by = {t: {d: set(g["Player ID"]) for d, g in tg.groupby("wd")} for t, tg in pw.groupby("Team")}
        cuts = []
        for r in self.adds[self.adds.dropped.notna()].itertuples():
            days = by.get(r.Team)
            if not days:
                continue
            ok = [d for d in days if r.d - timedelta(days=21) <= d <= r.d + timedelta(days=1)]
            if not ok:
                continue
            mates = sorted(days[max(ok)] - {r.dropped})
            season = int(r.Season) if pd.notna(r.Season) else league_year(r.d)
            cuts.append(dict(date=r.d, team=r.Team, sid=str(r.dropped), mates=mates, season=season, nfl_week=yw.get(max(ok)),
                             band=2 if season <= 2022 else (4 if season <= 2024 else 5)))
        self.cuts = cuts
        self.nfl_hurt = nfl_hurt({c["nfl_week"][0] for c in cuts if c["nfl_week"]})

    # ---- league drafts
    def _drafts(self, e):
        out = []
        for f, kind in (("rookie_picks", "rookie"), ("non_rookie_picks", "vet")):
            d = pd.read_csv(e / f"{f}.csv", dtype=str)
            for r in d.to_dict("records"):
                y = str(r.get("Year")); sid = str(r.get("Player Picked ID") or "")
                m = re.match(r"\s*(\d+)\.(\d+)", str(r.get("Number")))
                if not sid.isdigit() or not m:
                    continue
                k = "startup" if y == "startup" else kind
                season = 2020 if y == "startup" else int(y[:4])
                if season not in self.draft_days or (k == "rookie" and int(m.group(1)) > 4):
                    continue
                out.append(dict(kind=k, season=season, ovr=(int(m.group(1)) - 1) * 8 + int(m.group(2)), sid=sid,
                                day=self.draft_days[season]))
        self.drafts = pd.DataFrame(out)

    # ---- rating-page votes (latest answer per team and question)
    def _votes(self, root):
        v = pd.read_csv(root / "data" / "votes" / "responses.csv", dtype=str)
        v = v[(v.team != "TEST") & v.player_a.notna() & v.player_b.notna()]
        v = v.sort_values("timestamp").drop_duplicates(["team", "question_id"], keep="last")
        v["shown_a"] = pd.to_numeric(v.shown_a, errors="coerce"); v["shown_b"] = pd.to_numeric(v.shown_b, errors="coerce")
        self.votes = v[["team", "board_date", "player_a", "player_b", "answer", "verdict_a", "verdict_b", "shown_a", "shown_b"]].reset_index(drop=True)


# ------------------------------------------------------------------------------------------------ value sources

def index_from_history(H: pd.DataFrame, data: Path = DATA) -> FH.FaabIndex:
    P = pd.read_csv(data / "pick_prices.csv", dtype={"slot": str, "draft_day": str}) if (data / "pick_prices.csv").exists() else None
    return FH.FaabIndex(H, P)


def load_rule_rows(path) -> pd.DataFrame:
    E = pd.read_parquet(path)
    E["sid"] = E.sid.astype(str)
    if "wr_mate" in E:
        E["wr_mate"] = E.wr_mate.fillna("").astype(str)
    E["injury"] = E.injury.fillna("").astype(str) if "injury" in E else ""
    return E


def index_from_rule_rows(E: pd.DataFrame, params: dict, data: Path = DATA) -> FH.FaabIndex:
    """the whole history re-valued with params from the rebuild's rule rows (faab_rule_rows artifact)"""
    H = FH.values_of(E, params)
    return index_from_history(H.dropna(subset=["value"]), data)


class Vals:
    """value lookups on one FaabIndex, memoized (a metric pass asks for the same (sid, day) many times)"""

    def __init__(self, fidx: FH.FaabIndex, ctx: Context):
        from . import faab_derived as FD
        self.f = fidx
        self.V = FD.Values(fidx)
        self._m: Dict[tuple, Optional[float]] = {}
        FD.set_condition_context(fidx, ctx.tables["rookie_picks"])

    def player(self, sid, d) -> Optional[float]:
        k = ("p", str(sid), d)
        if k not in self._m:
            self._m[k] = self.f.player(sid, d)
        return self._m[k]

    def first(self, sid, d, win=7) -> Optional[float]:
        """his value on d or, when not on the board that day, his first value within `win` days after (a free agent
        has no value until he is rostered: the value the day he lands)"""
        k = ("f", str(sid), d)
        if k not in self._m:
            s = str(sid); v = None
            if s in self.f._p:
                ds, vs = self.f._p[s]; t = np.datetime64(d, "D")
                i = np.searchsorted(ds, t, side="left")
                if i < len(ds) and (ds[i] - t).astype(int) <= win:
                    v = float(vs[i])
            self._m[k] = v
        return self._m[k]

    def side(self, assets, d):
        """(values, missing) of a trade side on day d: players, picks, FAAB dollars"""
        vals, miss = [], 0
        for s in assets.players:
            v = self.player(s, d)
            if v is None:
                miss += 1
            else:
                vals.append(v)
        for lab, dk in assets.picks:
            k = ("k", lab, dk, d)
            if k not in self._m:
                self._m[k] = self.V.pick(lab, dk, d)
            v = self._m[k]
            if v is None:
                miss += 1
            else:
                vals.append(v)
        if assets.faab > 0:
            vals.append(float(assets.faab))
        return vals, miss


# ------------------------------------------------------------------------------------------------ metric groups

def _lr(a, b):
    return np.log((np.asarray(a, float) + PAD) / (np.asarray(b, float) + PAD))


def _shuffle_mean(A, B):
    rng = np.random.default_rng(7); n = len(A)
    perms = [rng.permutation(max(400, n)) for _ in range(NPERM)]
    v = [np.abs(_lr(A, B[p[p < n]])) for p in perms]
    v = np.concatenate(v)
    return float(v.mean()), float(np.median(v))


def _kind(r) -> str:
    ap, bp = len(r["A"].players) > 0, len(r["B"].players) > 0
    ak, bk = len(r["A"].picks) > 0, len(r["B"].picks) > 0
    ac, bc = r["A"].faab > 0, r["B"].faab > 0
    if not ap and not bp:
        return "picks only"
    if (ap and not bp and not ac and not ak and (bk or bc)) or (bp and not ap and not bc and not bk and (ak or ac)):
        return "players for picks"
    if ap and bp and not (ak or bk or ac or bc):
        return "players for players"
    return "mixed"


def trade_metrics(ctx: Context, V: Vals) -> dict:
    D = []
    for r in ctx.trades:
        if not r["first"] or r["swaps"] or r["A"].n == 0 or r["B"].n == 0:
            continue
        a, am = V.side(r["A"], r["date"]); b, bm = V.side(r["B"], r["date"])
        if am or bm:
            continue
        D.append(dict(r, Av=a, Bv=b))
    A = np.array([sum(x["Av"]) for x in D]); B = np.array([sum(x["Bv"]) for x in D])
    lr = _lr(A, B); ab = np.abs(lr)
    sm, smed = _shuffle_mean(A, B)
    out = {"n_trades": len(D)}
    out["1"] = float(ab.mean() / sm)
    out["2"] = float(np.median(ab) / smed)
    out["3"] = spearman(A, B)
    out["4"] = float((ab > np.log(2)).mean())
    out["5"] = float((ab < np.log(1.5)).mean())
    kinds = np.array([_kind(x) for x in D]); months = np.array([x["date"].month for x in D])
    grp = lambda m: float(ab[m].mean() / sm) if m.any() else float("nan")
    out["6"] = grp(kinds == "picks only")
    out["9a"] = grp(np.isin(months, (5, 6, 7)))
    out["9b"] = grp(months == 8)
    out["10"] = grp(kinds == "players for picks")
    # directional biases: mean log ratio oriented toward the named side (+ = FAAB rates that side too high)
    na = np.array([x["A"].n for x in D]); nb = np.array([x["B"].n for x in D])
    m = na != nb
    out["13"] = float(np.where(na > nb, lr, -lr)[m].mean())
    kb = []
    for x in D:
        k = ctx.ktc.get(("trade", x["key"]))
        # the refs store, per trade key, the best KTC asset received by the first-sorted team ("a") and the other ("b")
        if k is None or not (k[0] == k[0] and k[1] == k[1]) or k[0] == k[1]:
            kb.append(np.nan); continue
        first_team = x["key"].split("|")[1]
        a_best = (k[0] > k[1]) == (x["team"] == first_team)
        kb.append(1.0 if a_best else -1.0)
    kb = np.array(kb); mk = ~np.isnan(kb)
    out["14"] = float((lr[mk] * kb[mk]).mean()) if mk.any() else float("nan")
    out["n_14"] = int(mk.sum())
    ya = np.array([any(e == e and e <= 1 for e in x["A_exp"]) for x in D]); yb = np.array([any(e == e and e <= 1 for e in x["B_exp"]) for x in D])
    m = ya != yb
    out["15"] = float(np.where(ya, lr, -lr)[m].mean()) if m.any() else float("nan")
    # hindsight: value difference a year / two years on vs the points the trade produced (each team's row)
    for lag, key in ((365, "16a"), (730, "16b")):
        xs, ys = [], []
        for r in ctx.trades:
            if r["swaps"] or pd.isna(r["net"]):
                continue
            d = FH._d(r["date"]) + timedelta(days=lag)
            if d > ctx.today:
                continue
            a, am = V.side(r["A"], d); b, bm = V.side(r["B"], d)
            if am or bm:
                continue
            xs.append(sum(a) - sum(b)); ys.append(r["net"])
        out[key] = spearman(xs, ys)
    # multi-team trades: each team's received vs sent
    lm = []
    for r in ctx.trades:
        if r["n_teams"] <= 2 or r["swaps"]:
            continue
        a, am = V.side(r["A"], r["date"]); b, bm = V.side(r["B"], r["date"])
        if am or bm or not (a or b):
            continue
        lm.append(abs(float(_lr(sum(a), sum(b)))))
    out["7"] = float(np.mean(lm)) if lm else float("nan")
    return out


def nfl_hurt(seasons, cache=None) -> dict:
    """{(season, week): set of Sleeper ids} on NFL reserve (IR / PUP / NFI) or reported Out / Doubtful that week, from
    the nflverse weekly rosters and injury reports in the FAAB download cache; empty without the files"""
    from . import faab_data as FD
    cache = Path(cache or FD.CACHE); out = {}
    for y in sorted(seasons):
        try:
            r = pd.read_parquet(cache / f"roster_weekly_{y}.parquet", columns=["gsis_id", "sleeper_id", "week", "status", "status_description_abbr"])
        except Exception:
            continue
        r = r.dropna(subset=["sleeper_id"])
        sid = pd.to_numeric(r.sleeper_id, errors="coerce").astype("Int64").astype(str)
        g2s = dict(zip(r.gsis_id.astype(str), sid))
        res = r[(r.status == "RES") & r.status_description_abbr.isin(["R01", "R47", "R48", "R49", "R04", "R05", "R27"])]
        for (w,), g in res.assign(s=sid).groupby(["week"]):
            out.setdefault((y, int(w)), set()).update(g.s)
        try:
            i = pd.read_parquet(cache / f"injuries_{y}.parquet", columns=["gsis_id", "week", "report_status"])
            i = i[i.report_status.isin(["Out", "Doubtful"])]
            for (w,), g in i.groupby(["week"]):
                out.setdefault((y, int(w)), set()).update(g2s.get(str(x)) for x in g.gsis_id if str(x) in g2s)
        except Exception:
            pass
    return out


def waiver_metrics(ctx: Context, V: Vals) -> dict:
    W = ctx.waivers.copy()
    W["v"] = [V.first(s, d) for s, d in zip(W.sid, W.date)]
    W = W.dropna(subset=["v"])
    won = W[W.won]
    out = {}
    out["17"] = strat_spearman(won, "win_bid", "v"); out["17_pooled"] = spearman(won.win_bid, won.v)
    pos = won[won.win_bid > 0]
    out["18"] = strat_spearman(pos, "win_bid", "v"); out["18_pooled"] = spearman(pos.win_bid, pos.v)
    f = W[W.max_fail.notna()]
    out["19"] = strat_spearman(f, "max_fail", "v"); out["19_pooled"] = spearman(f.max_fail, f.v)
    out["20"] = strat_spearman(won, "n_bidders", "v"); out["20_pooled"] = spearman(won.n_bidders, won.v)
    out["21"] = strat_spearman(W, "top_bid", "v"); out["21_pooled"] = spearman(W.top_bid, W.v)
    # level error: |log value/bid| after each stratum's typical value-per-bid ratio is taken out
    p = pos.assign(l=np.log((pos.v + 1) / (pos.win_bid + 1)))
    out["25_pooled"] = float(np.abs(p.l).mean()) if len(p) else float("nan")
    p["c"] = p.groupby(["ly", "ph"]).l.transform("median")
    out["25"] = float(np.abs(p.l - p.c).mean()) if len(p) else float("nan")
    ad = ctx.adds
    wa = ad[(ad.kind == "waiver") & ad.added.notna()].copy(); wa["v"] = [V.first(s, d) for s, d in zip(wa.added, wa.d)]
    fa = ad[(ad.kind == "fa") & ad.added.notna()].copy(); fa["v"] = [V.first(s, d) for s, d in zip(fa.added, fa.d)]
    wa = wa.dropna(subset=["v"]); fa = fa.dropna(subset=["v"])
    wb = wa[wa.bid > 0]
    num = den = 0.0
    for k, g in wb.groupby(["ly", "ph"]):
        h = fa[(fa.ly == k[0]) & (fa.ph == k[1])]
        if len(g) and len(h):
            a = auc(g.v, h.v); w = len(g) * len(h); num += a * w; den += w
    out["22"] = num / den if den else float("nan"); out["22_pooled"] = auc(wb.v, fa.v)
    f2 = fa[fa.ly >= FAAB_FROM]
    out["23"] = float((f2.v > 100).mean()); out["24"] = float((f2.v > 25).mean()); out["24b"] = float((f2.v > 50).mean())
    out["23_all"] = float((fa.v > 100).mean()); out["24_all"] = float((fa.v > 25).mean()); out["24b_all"] = float((fa.v > 50).mean())
    sw = ad[ad.added.notna() & ad.dropped.notna()]
    res = []
    for r in sw.itertuples():
        a = V.first(r.added, r.d); b = V.player(r.dropped, r.d - timedelta(days=1))
        if a is not None and b is not None:
            res.append(a > b)
    out["26"] = float(np.mean(res)) if res else float("nan")
    out["n_waiver_runs"] = len(W); out["n_fa_adds"] = len(fa)
    return out


def unowned_metrics(fidx: FH.FaabIndex, params: dict, targets: Optional[dict] = None, never: Optional[dict] = None) -> dict:
    """24c-24g (Oliver 2026-12-26): few unowned players may be worth real money. The pool is every QB / RB / WR / TE on an
    NFL active roster or reserve list (no practice squads) that no league team held, on the Tuesday after each of NFL weeks
    1-17 from 2022. The value reported is the worst season's share over $25 / $10, for everyone and for quarterbacks;
    `_pooled` is all seasons together, `_by_season` each season's own share. A season with smaller rosters has a looser
    target (the target row's `by_season`), so its share is scaled by target / its own target before the worst is taken.

    History only holds players a league team has rostered at some time, so the ones never rostered are valued here from
    their own committed rule rows with the same params (leaving them out would hide about a fifth of the players over
    $10). A pool player with neither (no usable stats) counts as under $10. The weekly rebuild refreshes both
    (faab_unowned)."""
    from . import faab_unowned as UN
    P = pd.read_parquet(DATA / UN.POOL)
    if never is None:
        X = FH.values_of(UN.load_rows(), params)
        never = dict(zip(zip(X.sid, X.date), X.value))
    v = []
    for s, d in zip(P.sid, P.date):
        x = fidx.player(s, _day(d)) if s else None
        v.append(never.get((s, d), np.nan) if x is None else x)
    P = P.assign(v=np.asarray(v, float))
    tg = {m["id"]: m for m in (targets or load_targets())["metrics"]}
    out = {}
    for k, cap, D in (("24c", 25, P), ("24d", 10, P), ("24e", 25, P[P.pos == "QB"]), ("24f", 10, P[P.pos == "QB"])):
        over = D.v > cap
        by = over.groupby(D.season).mean()
        own = {int(y): x for y, x in (tg[k].get("by_season") or {}).items()}
        out[k] = float(max(x * tg[k]["target"] / own.get(int(y), tg[k]["target"]) for y, x in by.items())); out[f"{k}_pooled"] = float(over.mean())
        out[f"{k}_by_season"] = {int(y): round(float(x), 4) for y, x in by.items()}
    # 24g (Oliver 2026-12-26): how many players a season stayed over $50 and unowned for two weeks (three Tuesdays in a row).
    # Someone really worth that is claimed sooner
    q = P[P.v > 50].sort_values(["sid", "season", "week"])
    run = q.groupby(["sid", "season", q.week - q.groupby(["sid", "season"]).cumcount()]).size()
    held = run[run >= 3].reset_index()[["sid", "season"]].drop_duplicates()
    n = {int(y): int((held.season == y).sum()) for y in sorted(set(P.season))}
    own = {int(y): x for y, x in (tg["24g"].get("by_season") or {}).items()}
    out["24g"] = float(max(x * tg["24g"]["target"] / own.get(y, tg["24g"]["target"]) for y, x in n.items()))
    out["24g_by_season"] = n
    out["24g_players"] = {int(y): sorted(g.sid) for y, g in held.groupby("season")}
    out["n_unowned_per_week"] = float(P.groupby("date").size().mean()); out["unowned_through"] = str(P.date.max())
    return out


BIG_DROP = 200.0     # Oliver 2026-12-23: the number of drops over $200 must not grow past the ones he accepted (29b)


def cut_metrics(ctx: Context, V: Vals) -> dict:
    inb, pct, over, over_all = [], [], [], []
    hurt = getattr(ctx, "nfl_hurt", {}) or {}
    for c in ctx.cuts:
        day = c["date"] - timedelta(days=1)
        v = V.player(c["sid"], day)
        if v is None:
            continue
        h = hurt.get(c.get("nfl_week"), set())
        mm = [(x, INJ_MATE_W if s in h else 1.0) for s, x in ((s, V.player(s, day)) for s in c["mates"]) if x is not None]
        if len(mm) < 5:
            continue
        m = np.array([x for x, _ in mm]); w = np.array([y for _, y in mm])
        inb.append(float(w[m < v].sum()) < c["band"] + CUT_BAND_EXTRA)
        pct.append(float((w * ((m < v) + 0.5 * (m == v))).sum() / w.sum()))
        over_all.append(v > 100)
        if c["season"] >= FAAB_FROM: over.append(v > 100)
    # every drop, also one with nobody added and one the build infers from a roster that changed; priced on the drop day
    big = [v for v in (V.player(r.dropped, r.d) for r in ctx.adds[ctx.adds.dropped.notna()].itertuples()) if v is not None and v > BIG_DROP]
    return {"29b": float(len(big)), "27": float(np.mean(inb)), "28": float(np.mean(pct)), "29": float(np.mean(over)), "29_all": float(np.mean(over_all)), "n_cuts": len(inb)}


def draft_metrics(ctx: Context, V: Vals) -> dict:
    D = ctx.drafts
    out = {}
    rs = []
    for y, g in D[D.kind == "rookie"].groupby("season"):
        before = g.day.iloc[0] - timedelta(days=1)
        v = [V.player(s, before) for s in g.sid]
        x = pd.Series([np.nan if a is None else a for a in v], dtype=float)
        if x.notna().sum() >= 5:
            rs.append(spearman(g.ovr.values, -x.values))
    out["30"] = float(np.nanmean(rs)) if rs else float("nan"); out["n_30_years"] = len(rs)
    g = D[D.kind == "startup"]
    if len(g):
        v = [V.f.player_entering(s, g.day.iloc[0]) for s in g.sid]
        out["32"] = spearman(g.ovr.values, -pd.Series([np.nan if a is None else a for a in v], dtype=float).values)
    g = D[(D.kind == "vet") & (D.season == 2021)]
    if len(g):
        before = g.day.iloc[0] - timedelta(days=1)
        v = [V.player(s, before) for s in g.sid]
        out["33"] = spearman(g.ovr.values, -pd.Series([np.nan if a is None else a for a in v], dtype=float).values)
    return out


def vote_metrics(ctx: Context, V: Vals) -> dict:
    v = ctx.votes.copy()
    v["fa"] = [V.player(a, _day(d)) for a, d in zip(v.player_a, v.board_date)]
    v["fb"] = [V.player(b, _day(d)) for b, d in zip(v.player_b, v.board_date)]
    v = v.dropna(subset=["fa", "fb"])
    voters = v.groupby("board_date").team.nunique()
    v["w"] = 1.0 / v.groupby(["board_date", "team"]).team.transform("size")
    v["w"] *= np.where(v.board_date.map(voters) == 1, SINGLE_VOTER_W, 1.0)
    out = {}
    p = v[v.answer.isin(["A", "B"])].copy()
    s = np.where(p.answer == "A", 1, -1)
    p["F"] = (np.sign(p.fa - p.fb) * s > 0).astype(float)
    wavg = lambda x, w: float((x * w).sum() / w.sum()) if w.sum() else float("nan")
    out["34"] = wavg(p.F, p.w)
    out["35a"] = float(p.F.mean())
    wt = 1.0 / p.groupby("team").team.transform("size")
    out["35b"] = wavg(p.F, wt)
    k = [ctx.ktc.get(("vote", f"{d}|{a}|{b}")) for d, a, b in zip(p.board_date, p.player_a, p.player_b)]
    ka = np.array([x[0] if x else np.nan for x in k]); kb = np.array([x[1] if x else np.nan for x in k])
    dis = (~np.isnan(ka)) & (np.sign(p.fa.values - p.fb.values) != np.sign(ka - kb)) & (ka != kb) & (p.fa.values != p.fb.values)
    out["36"] = wavg(p.F[dis], p.w[dis]) if dis.any() else float("nan")
    out["36_unweighted"] = float(p.F[dis].mean()) if dis.any() else float("nan"); out["n_36"] = int(dis.sum())
    # 2+-team majority per (board, pair)
    p["pair"] = p.board_date + "|" + p.player_a + "|" + p.player_b
    maj = []
    for _, g in p.groupby("pair"):
        if g.team.nunique() < 2:
            continue
        na, nb = (g.answer == "A").sum(), (g.answer == "B").sum()
        if na == nb:
            continue
        r = g.iloc[0]; want = 1 if na > nb else -1
        maj.append(np.sign(r.fa - r.fb) == want)
    out["37"] = float(np.mean(maj)) if maj else float("nan"); out["n_37"] = len(maj)
    ev = v[v.answer == "even"]
    out["38"] = float(np.abs(np.log((ev.fa + PAD) / (ev.fb + PAD))).mean()) if len(ev) else float("nan")
    vv = pd.concat([v[["verdict_a", "shown_a", "fa", "w"]].set_axis(["verdict", "shown", "f", "w"], axis=1),
                    v[["verdict_b", "shown_b", "fb", "w"]].set_axis(["verdict", "shown", "f", "w"], axis=1)]).dropna(subset=["shown", "f"])
    x = vv[vv.verdict == "lower"]; out["39"] = wavg((x.f < x.shown).astype(float), x.w)
    x = vv[vv.verdict == "higher"]; out["40"] = wavg((x.f > x.shown).astype(float), x.w)
    x = vv[vv.verdict == "right"]; out["41"] = wavg((np.abs(np.log((x.f + 1) / (x.shown + 1))) < np.log(1.15)).astype(float), x.w)
    out["n_votes"] = len(p)
    out.update(vote_class_metrics(v, p))
    return out


def _vote_class(hi: int, lo: int) -> str:
    """(Oliver 2026-12-14) an item's class by its vote count (hi = the winning answer's teams, lo = the rest)"""
    if hi == lo:
        return "tie"
    if hi + lo == 1:
        return "one"
    if hi == 2 and lo == 0:
        return "two"
    if hi >= 3 and lo <= 1:
        return "call"           # 3-0, 3-1 (and stronger): calls, judged in faab_calls.VOTE_CALLS (#42)
    return "split"              # 2-1, 3-2, ...


def vote_class_metrics(v: pd.DataFrame, p: pd.DataFrame) -> dict:
    """(Oliver 2026-12-14) one share per vote class over every item: an A/B pair (board, pair) and a price check
    (board, player, verdict lower / higher / about right). FAAB agrees with an item when it agrees with the winning
    answer (pairs: the order; verdicts as #39-41: lower / higher than shown, or within 15% for 'about right').
    34a one vote (target 60%), 34b two votes in agreement (75%), 34c split wins 2-1 / 3-2 (65%); ties are left out;
    3-0 / 3-1 items are calls (#42, counted here as n_34_calls)."""
    items = []
    for _, g in p.groupby(["board_date", "player_a", "player_b"]):
        na, nb = int((g.answer == "A").sum()), int((g.answer == "B").sum())
        r = g.iloc[0]
        items.append((_vote_class(max(na, nb), min(na, nb)), float(np.sign(r.fa - r.fb) == (1 if na > nb else -1))))
    vv = pd.concat([v[["team", "board_date", "player_a", "verdict_a", "shown_a", "fa"]].set_axis(["team", "bd", "pl", "verdict", "shown", "f"], axis=1),
                    v[["team", "board_date", "player_b", "verdict_b", "shown_b", "fb"]].set_axis(["team", "bd", "pl", "verdict", "shown", "f"], axis=1)])
    vv = vv[vv.verdict.isin(["lower", "higher", "right"])].dropna(subset=["shown", "f"]).drop_duplicates(["team", "bd", "pl"], keep="last")
    for _, g in vv.groupby(["bd", "pl"]):
        c = g.verdict.value_counts()
        hi = int(c.iloc[0]); lo = int(c.iloc[1:].sum())
        if len(c) > 1 and c.iloc[0] == c.iloc[1]:
            hi = lo
        f = float(g.f.iloc[0]); sh = float(g.shown.iloc[0]); vd = c.index[0]
        ok = {"lower": f < sh, "higher": f > sh, "right": abs(np.log((f + 1) / (sh + 1))) < np.log(1.15)}[vd]
        items.append((_vote_class(hi, lo), float(ok)))
    I = pd.DataFrame(items, columns=["cls", "ok"])
    out = {}
    for k, cls in (("34a", "one"), ("34b", "two"), ("34c", "split")):
        x = I[I.cls == cls].ok
        out[k] = float(x.mean()) if len(x) else float("nan"); out[f"n_{k}"] = int(len(x))
    out["n_34_calls"] = int((I.cls == "call").sum()); out["n_34_ties"] = int((I.cls == "tie").sum())
    return out


def call_metrics(params: dict) -> dict:
    from . import faab_value as F, faab_calls as LC
    ev = F.Evidence.load()
    v = F.call_values(ev, params); ref = pd.read_csv(DATA / "reviewed_board_2026-10-24.csv").set_index("name").V
    first = ev.Ts[ev.call_boards[LC.CALL_DATES[0]]]
    t = LC.calls(v, ref, set(first.name[first.pos == "QB"]))
    t = t + [(n, min(x, LC.CALL_CAP)) for n, x in LC.row_calls(ev.R, ev.values(params))]
    bad = [n for n, x in t if x > 0]
    return {"42": len(t) - len(bad), "42_total": len(t), "42_fails": bad}


def chat_metrics(ctx: Context, V: Vals) -> dict:
    c = ctx.chat.copy()
    c["f"] = [V.player(s, _day(d)) for s, d in zip(c.sid, c.date)]
    c = c.dropna(subset=["f"])
    return {"43": spearman(c.y, c.f), "44": spearman(c[c.typ == "valuation"].y, c[c.typ == "valuation"].f)}


def stability_metrics(fidx: FH.FaabIndex) -> dict:
    """week-to-week (Tuesdays from 2021-04-20) rank stability of the rostered board"""
    rows = []
    for s, (ds, vs) in fidx._p.items():
        rows.append(pd.DataFrame(dict(sid=s, d=ds, v=vs)))
    P = pd.concat(rows, ignore_index=True)
    P = P[(pd.DatetimeIndex(P.d).dayofweek == 1) & (P.d >= np.datetime64("2021-04-20"))]
    P = P.sort_values(["sid", "d"])
    P["prev"] = P.groupby("sid").v.shift(); P["gap"] = (P.d - P.groupby("sid").d.shift()).dt.days
    P["pct"] = P.groupby("d").v.rank(pct=True)
    P["pprev"] = P.groupby("sid").pct.shift()
    rs, mv = [], []
    for d, g in P[P.gap == 7].groupby("d"):
        if len(g) > 50:
            rs.append(spearman(g.v, g.prev)); mv.append(float((np.abs(g.pct - g.pprev) > 0.10).mean()))
    return {"45": float(np.mean(rs)), "46": float(np.mean(mv)), "n_weeks": len(rs)}


# ------------------------------------------------------------------------------------------------ column tests (47/48)
# Each test pairs a FAAB Value column, recomputed from the committed exports with this value source (the build's own
# faab_derived recompute, which reproduces the exported columns at today's history), with a KTC-free outcome or league
# price, on the rows where the KTC column, the FAAB column and the outcome all exist (the study's sample). The
# "(derived)" sheets (O-Score, Trade impact, Wins added, Price paid, PAE) need the build's side output
# (exports/raw/faab_derived from the LOTG_outputs artifact): pass side_dir, else they read n/a.

def _num(s):
    return pd.to_numeric(s, errors="coerce")


LOG_PREFIX = "Log-scale pick-adjusted Difference in "


def column_frames(ctx: Context, V: Vals, side_dir: Optional[Path] = None, derived: Optional[dict] = None) -> dict:
    from . import faab_derived as FD
    X = ctx.tables
    tr = X["trades"]; tt = FD.trade_twins(tr, ctx.trade_sides, V.V, ctx.today)
    ad = X["add_drops"]; at = FD.add_drop_twins(ad, V.V, ctx.today)
    F = {"trades": _over(tr, tt), "add_drops": _over(ad, at)}
    ov = {}
    for sh in ("rookie_picks", "non_rookie_picks"):
        p = X[sh]; pt = FD.pick_twins(p, V.V, ctx.today, ctx.draft_days)
        for c in [f"FAAB Value {k}" for k in FD.PICK_CKPTS]:
            if c not in pt:
                pt[c] = np.nan
            pt[f"Pick-adjusted Difference in {c}"] = (FD.pick_adjust_rookie(p.assign(**{c: pt[c]}), c) if sh == "rookie_picks"
                                                      else FD.pick_adjust_non_rookie(p.assign(**{c: pt[c]}), c))
        # (Oliver 2026-12-21) the slot-adjusted columns are also judged on a log scale, FAAB against KTC: both values
        # go through log1p before the build's own pick adjustment (the exported columns themselves are unchanged)
        adj = FD.pick_adjust_rookie if sh == "rookie_picks" else FD.pick_adjust_non_rookie
        for k in FD.PICK_CKPTS:
            for src, frame in ((f"FAAB Value {k}", pt), (f"KTC {k}", p)):
                if src in frame:
                    lg = np.log1p(np.clip(_num(pd.Series(np.asarray(frame[src]), index=p.index)), 0, None))
                    pt[f"{LOG_PREFIX}{src}"] = adj(p.assign(**{src: lg}), src).values
        P = _over(p, pt)
        P["ovr"] = [-((int(m.group(1)) - 1) * 8 + int(m.group(2))) if (m := re.match(r"(\d+)\.(\d+)", str(x))) else np.nan for x in P.Number]
        for sid, y, o in zip(P["Player Picked ID"].astype(str), P.Year.astype(str), P.ovr):
            ov[(str(sid).replace(".0", ""), "2020" if str(y) == "startup" else str(y)[:4])] = o
        F[sh] = P
    PA = _over(X["player_additions"], _pickup_twins(X["player_additions"], V, ctx))
    PA["bid"] = _num(PA["Price paid (FAAB)"])
    PA["ovr"] = [ov.get((str(a).replace(".0", ""), str(b)[:4]), np.nan) for a, b in zip(PA["Player ID"], PA.Season)]
    F["player_additions"] = PA
    if derived:
        F.update(derived)
    return F


def _over(base: pd.DataFrame, twins: pd.DataFrame) -> pd.DataFrame:
    """base with its FAAB columns replaced by the recompute"""
    out = base.copy()
    for c in twins.columns:
        out[c] = twins[c].values
    return out


def derived_frames(ctx: Context, fidx: FH.FaabIndex, side_dir: Path) -> dict:
    """the derived sheets (O-Score, Trade impact, Price paid, PAE) recomputed with this value source"""
    from . import faab_derived as FD
    side_dir = Path(side_dir)
    s = FD.Search(side_dir.parent.parent, side_dir, ctx.today, fidx)
    r = s.run(FD.Transform(), with_pae=True)
    S = s.side; E = ctx.tables; out = {}
    t = S["trades"].copy()
    t["O-Score (FAAB values)"] = r["trades"]["O-Score"].values; t["Trade impact score (FAAB values)"] = r["trades"]["Trade impact score"].values
    out["trades (derived)"] = t
    a = S["add_drops"].copy(); a["O-Score (FAAB values)"] = r["add_drops"]["O-Score"].values; out["add_drops (derived)"] = a
    k = S["picks"].copy(); k["O-Score (FAAB values)"] = r["picks"]["O-Score"].values; out["picks (derived)"] = k
    pa = S["player_additions"].copy()
    if "player_additions" in r:
        for c in r["player_additions"].columns:
            pa[c + FD.SUFFIX] = r["player_additions"][c].reindex(pa.index).values
    keep = ["Team", "Date", "Player", "Avg points added per rostered week adjusted by position", "Avg PPG on team adjusted by position"]
    pa = pa.drop(columns=[c for c in keep[3:] if c in pa]).merge(E["player_additions"][keep].astype({"Date": str}).assign(Date=lambda d: d.Date.str[:19]),
                                                                  on=["Team", "Date", "Player"], how="left") if "Date" in pa else pa
    out["player_additions (derived)"] = pa
    return out


def _pickup_twins(PA, V: Vals, ctx: Context) -> pd.DataFrame:
    from . import faab_derived as FD
    rows = []
    for r in PA.to_dict("records"):
        sid = str(r.get("Player ID") or "").replace(".0", ""); on = FD._utc_day(r.get("Date"))
        o = {}
        if sid and on:
            try:
                season = int(r.get("Season"))
            except Exception:  # noqa: BLE001
                season = league_year(on)
            # the build's checkpoints (lotg.py player_additions): end of season = Feb 1 after it; at pickup = that
            # day's value, or for a draftee his first value on the board after the draft
            refs = [("at pickup", on), ("at end of season", date(season + 1, 2, 1))] + \
                   [(f"{n} year{'s' if n > 1 else ''} after pickup", FD.plus_years(on, n)) for n in (1, 2, 3, 4, 5)]
            v0 = V.player(sid, on) if on <= ctx.today else None
            if v0 is None and r.get("Addition type") == "Draft" and on <= ctx.today:
                v0 = V.f.player_entering(sid, on)
            for lab, d in refs:
                if d > ctx.today:
                    continue
                v = v0 if lab == "at pickup" else V.player(sid, d)
                o[f"FAAB Value {lab}"] = v
                if lab != "at pickup":
                    ch = "by end of season" if lab == "at end of season" else lab
                    o[f"FAAB Value change {ch}"] = (v - v0) if (v is not None and v0 is not None) else None
        rows.append(o)
    return pd.DataFrame(rows, index=PA.index)


def column_test(t: dict, F: dict) -> float:
    df = F.get(t["sheet"])
    if df is None or t["faab_col"] not in df:
        return float("nan")
    flt = t.get("filter"); sel = pd.Series(True, index=df.index)
    typ = df.get("type of add/drop (waiver/free agency)", df.get("Addition type"))
    if flt == "waiver":
        sel = typ.astype(str).str.contains("aiver", case=False)
    elif flt == "waiver_pos":
        sel = typ.astype(str).str.contains("aiver", case=False) & (_num(df.Faab) > 0)
    elif flt == "draft":
        sel = df["Addition type"] == "Draft"
    elif flt == "fa":
        sel = typ.astype(str).str.contains("ree", case=False)
    elif flt == "swap":
        sel = df["Player Added"].notna() & df["Player Dropped"].notna()
    elif flt and flt.startswith("channel:"):
        sel = df["Channel"] == flt.split(":", 1)[1]
    elif flt == "priced":
        sel = df["Channel"].isin(["trade", "rookie", "startup"])
    d = df[sel]; f = _num(d[t["faab_col"]]); k = _num(d[t["ktc_col"]]) if t["ktc_col"] in d else pd.Series(np.nan, index=d.index)
    if t.get("scale") == "log_vs_ktc":
        return _log_vs_ktc(t, d)
    kind = t.get("kind", "spearman")
    m = f.notna() & k.notna()
    if kind == "share_pos":
        return float((f[m] > 0).mean())
    if kind == "share_over100":
        return float((f[m] > 100).mean())
    if kind == "sd":
        return float(f[m].std())
    if kind == "spread":
        base = _num(d[t["faab_col"].replace("Pick-adjusted Difference in ", "")]); kb = _num(d[t["ktc_col"].replace("Pick-adjusted Difference in ", "")])
        m = m & base.notna() & kb.notna()
        return float(np.abs(f[m]).mean() / base[m].std())
    y = _num(d[{"bid": "Faab" if "Faab" in d else "bid", "nb": "Number of bids"}.get(t["outcome"], t["outcome"])])
    m = m & y.notna()
    return spearman(f[m], y[m]) if m.sum() > 5 else float("nan")


def _log_vs_ktc(t: dict, d: pd.DataFrame) -> tuple:
    """(FAAB, KTC) Spearman of the log-scale slot-adjusted values with the outcome, on the rows both have"""
    raw = t["faab_col"].replace("Pick-adjusted Difference in ", "")
    fc, kc = LOG_PREFIX + raw, LOG_PREFIX + raw.replace("FAAB Value", "KTC")
    if fc not in d or kc not in d:
        return (float("nan"), float("nan"))
    f, k, y = _num(d[fc]), _num(d[kc]), _num(d[t["outcome"]])
    m = f.notna() & k.notna() & y.notna()
    if m.sum() <= 5:
        return (float("nan"), float("nan"))
    return (spearman(f[m], y[m]), spearman(k[m], y[m]))


def column_test_pair(t: dict, F: dict) -> tuple:
    """(value, target): a log_vs_ktc column's target is KTC's log-scale score on the same rows"""
    v = column_test(t, F)
    return v if isinstance(v, tuple) else (v, t["target"])


def ktc_column(t: dict, F: dict) -> float:
    """KTC's own score on a column test, on the same rows as ours"""
    return column_test(dict(t, faab_col=t["ktc_col"], ktc_col=t["faab_col"]), F) if t.get("ktc_col") else float("nan")


def ktc_target(m: dict, target, ktc) -> tuple:
    """(target, from KTC?). Oliver 2026-12-31: every target keeps its number unless KTC's own score on the same data beats it; then
    the target is to beat KTC. A target marked "ktc": "follow" is KTC's number either way (c117: a total of season points, so ours
    and KTC's both rise every week whatever the prices). One marked "ktc": "excused" keeps its number even where KTC does better
    (Oliver 2026-12-31: the unowned-player shares, and any target KTC wins only because its list stops short)."""
    if m.get("ktc") == "excused" or ktc is None or ktc != ktc or m["dir"] not in ("ge", "le", "abs_le"):
        return target, False
    k = abs(ktc) if m["dir"] == "abs_le" else ktc
    better = k > target + 1e-12 if m["dir"] == "ge" else k < target - 1e-12
    return (k, True) if better or m.get("ktc") == "follow" else (target, False)


def load_ktc_metrics() -> dict:
    """KTC's score on each metric that is not a column test (faab_scoreboard_ktc.metric_refs, refreshed by the rebuild)"""
    return json.load(open(KTC_METRICS))["metrics"] if KTC_METRICS.exists() else {}


def column_metrics(ctx: Context, V: Vals, tests: List[dict], side_dir: Optional[Path] = None) -> Dict[str, float]:
    der = derived_frames(ctx, V.f, side_dir) if side_dir and Path(side_dir).exists() else None
    F = column_frames(ctx, V, derived=der)
    out = {}
    for t in tests:
        v, tg = column_test_pair(t, F)
        out[t["id"]] = v
        if t.get("scale") == "log_vs_ktc":
            out[t["id"] + "_ktc_log"] = tg
        else:
            out[t["id"] + "_ktc"] = ktc_column(t, F)
    return out


def oscore_must(ctx: Context, fidx: FH.FaabIndex, side_dir: Path, must: dict) -> dict:
    """42b (Oliver 2026-12-10, a must like the calls): the FAAB-values O-Score board's top X trades include each
    all-time-great trade in `must`, X = the worst rank any of them holds on the current (KTC) O-Score board"""
    from . import faab_derived as FD
    side_dir = Path(side_dir)
    s = FD.Search(side_dir.parent.parent, side_dir, ctx.today, fidx)
    r = s.run(FD.Transform(), with_pae=False)
    t = s.side["trades"]
    k = _num(t["O-Score"]); f = pd.Series(r["trades"]["O-Score"].values, index=t.index, dtype=float)
    rk_k = k.rank(ascending=False, method="min"); rk_f = f.rank(ascending=False, method="min")
    rows = []
    for m in must["trades"]:
        hit = t[(t.Team == m["team"]) & t.Date.astype(str).str.startswith(m["date"]) & t["Assets received"].astype(str).str.contains(m["player"], regex=False)]
        if len(hit) != 1:
            rows.append(dict(m, ktc_rank=None, faab_rank=None)); continue
        i = hit.index[0]
        rows.append(dict(m, ktc_rank=int(rk_k[i]), faab_rank=int(rk_f[i])))
    worst = max([r_["ktc_rank"] for r_ in rows if r_["ktc_rank"]] or [0])
    X = max(worst, must.get("min_x", 6)) if worst else 0      # Oliver 2026-12-10: X never below 6
    # (Oliver 2026-12-14) a trade with max_rank (the Cook trade) may sit anywhere in the top max(X, max_rank)
    ok = all(r_["faab_rank"] is not None and r_["faab_rank"] <= max(X, r_.get("max_rank", 0)) for r_ in rows) and X > 0
    return {"42b": ok, "42b_X": X, "42b_rows": rows}


# ------------------------------------------------------------------------------------------------ the scoreboard

def load_targets(path: Path = TARGETS) -> dict:
    return json.load(open(path))


def met(value, target, direction, beat: bool = False) -> Optional[bool]:
    """beat: the target is KTC's number, so equal is not enough (except at zero, which nothing can beat)"""
    if value is None or value != value:
        return None
    if beat:
        v = abs(value) if direction == "abs_le" else value
        return v > target + 1e-12 if direction == "ge" else v < target - 1e-12 or v == target == 0
    if direction == "ge":
        return value >= target - 1e-12
    if direction == "le":
        return value <= target + 1e-12
    if direction == "abs_le":
        return abs(value) <= target + 1e-12
    if direction == "eq_all":
        return bool(value)
    raise ValueError(direction)


def scoreboard(ctx: Context, fidx: FH.FaabIndex, params: dict, targets: Optional[dict] = None,
               columns: bool = True, side_dir: Optional[Path] = None, log=None) -> pd.DataFrame:
    import time
    targets = targets or load_targets()
    V = Vals(fidx, ctx)
    got, t0 = {}, time.time()
    for name, fn in (("trades", lambda: trade_metrics(ctx, V)), ("waivers", lambda: waiver_metrics(ctx, V)),
                     ("unowned", lambda: unowned_metrics(fidx, params, targets)),
                     ("cuts", lambda: cut_metrics(ctx, V)), ("drafts", lambda: draft_metrics(ctx, V)),
                     ("votes", lambda: vote_metrics(ctx, V)), ("calls", lambda: call_metrics(params)),
                     ("chat", lambda: chat_metrics(ctx, V)), ("stability", lambda: stability_metrics(fidx))):
        got.update(fn())
        if log:
            log(f"  {name}: {time.time() - t0:.1f}s")
    if side_dir and Path(side_dir).exists() and targets.get("oscore_must"):
        got.update(oscore_must(ctx, fidx, side_dir, targets["oscore_must"]))
        if log:
            log(f"  O-Score must: {time.time() - t0:.1f}s")
    if columns:
        got.update(column_metrics(ctx, V, targets.get("columns", []), side_dir))
        if log:
            log(f"  columns: {time.time() - t0:.1f}s")
    got["42_all"] = got["42"] == got["42_total"]
    rows, ref = [], load_ktc_metrics()
    for m in targets["metrics"] + (targets.get("columns", []) if columns else []):
        v = got.get(m["id"])
        tg = got.get(m["id"] + "_ktc_log", m["target"]) if m.get("scale") == "log_vs_ktc" else m["target"]
        k = tg if m.get("scale") == "log_vs_ktc" else got.get(m["id"] + "_ktc", ref.get(m["id"]))
        tg, beat = (tg, False) if m.get("scale") == "log_vs_ktc" else ktc_target(m, tg, k)
        rows.append(dict(id=m["id"], group=m.get("group", "columns"), name=m["name"], value=v, target=tg,
                         dir=m["dir"], met=None if m.get("skip") else met(v, tg, m["dir"], beat), ref=m.get("ref"), ktc=k, beat_ktc=beat,
                         extra=got.get(m["id"] + "_pooled", got.get(m["id"] + "_unweighted"))))
    S = pd.DataFrame(rows)
    S.attrs["details"] = {k: v for k, v in got.items() if not re.fullmatch(r"\d+[ab]?|c\d+(_ktc)?", k)}
    return S


def summary(S: pd.DataFrame) -> dict:
    core = S[S.group != "columns"]; cols = S[S.group == "columns"]
    calls = S[S.id == "42_all"].met.iloc[0] if (S.id == "42_all").any() else None
    return dict(core_met=int((core.met == True).sum()), core_n=int(core.met.notna().sum()),       # noqa: E712
                cols_met=int((cols.met == True).sum()), cols_n=int(cols.met.notna().sum()),       # noqa: E712
                all_calls=bool(calls), ready=bool((S.met.dropna() == True).all()))                # noqa: E712


def fmt_value(v, direction=None) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "n/a"
    if isinstance(v, (bool, np.bool_)):
        return "yes" if v else "NO"
    if isinstance(v, (int, np.integer)):
        return str(v)
    return f"{v:.3f}"


def report(S: pd.DataFrame, base: Optional[pd.DataFrame] = None, columns_detail: bool = False) -> str:
    sm = summary(S)
    lines = [f"FAAB readiness: {sm['core_met']}/{sm['core_n']} metric targets met, {sm['cols_met']}/{sm['cols_n']} column targets met; "
             f"all calls pass: {'yes' if sm['all_calls'] else 'NO (must)'}; ready: {'YES' if sm['ready'] else 'no'}"]
    sym = {"ge": ">=", "le": "<=", "abs_le": "|x|<=", "eq_all": ""}
    bv = dict(zip(base.id, base.value)) if base is not None else {}
    for g, G in S.groupby("group", sort=False):
        if g == "columns" and not columns_detail:
            miss = G[G.met == False]                    # noqa: E712
            lines.append(f"\n[columns] {int((G.met == True).sum())}/{int(G.met.notna().sum())} met; misses: " +   # noqa: E712
                         ("; ".join(f"{r.id} {fmt_value(r.value)} (target {sym[r.dir]}{r.target:.3f}{', KTC' if r.beat_ktc else ''})" for r in miss.itertuples()) or "none"))
            continue
        lines.append(f"\n[{g}]")
        for r in G.itertuples():
            mark = {True: "ok ", False: "-- ", None: " ? "}[r.met]
            t = "" if r.dir == "eq_all" else f"target {sym[r.dir]}{r.target:.4g}" + (" (KTC's score)" if r.beat_ktc else "")
            b = f"  (was {fmt_value(bv.get(r.id))})" if r.id in bv else ""
            ex = f"  [pooled/unweighted {fmt_value(r.extra)}]" if r.extra is not None and r.extra == r.extra else ""
            lines.append(f"  {mark}{r.id:>5} {r.name}: {fmt_value(r.value)}  {t}{b}{ex}")
    return "\n".join(lines)
