"""The two fixed KTC references the readiness scoreboard reads (faab_scoreboard), never a FAAB value:

  trade  key = "<export Date>|<team>|<team>" (sorted): a / b = the best single asset's KTC value received by the first /
         second team (#14, star bias: which side holds KTC's best asset)
  vote   key = "<board date>|<player a>|<player b>": a / b = each player's KTC value that day (#36, pairs where FAAB
         and KTC disagree)

Kept in data/faab_value/scoreboard_ktc.csv; refresh() adds the keys it lacks from the KTC cache (data/ktc_cache, which
the rebuild restores), so a week adds only that week's trades and votes. With no cache it changes nothing.

metric_refs() is KTC's own score on every metric that is not a column test (Oliver 2026-12-31: a target KTC beats becomes "beat KTC").
KTC's scale is far flatter than league dollars, so its ORDER is scored: each player gets the FAAB value of his KTC rank among that
day's board, each pick the FAAB value its KTC price sits at (the fair version of the 2026-12-10 study). A player KTC does not list is
last. The dollars come from a curve fixed on 2026-12-31 (data/faab_value/scoreboard_ktc_curve.csv.gz: main's price at each rank that
day, week-of-the-year averages after it), so a change to our prices never moves KTC's score. Kept in data/faab_value/scoreboard_ktc_metrics.json, refreshed by the rebuild. It feeds targets only, never a value.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from . import faab_scoreboard as S

COLS = ["kind", "key", "a", "b"]


def _pick(K, KI, label, drafted, d: date):
    v = K.asset_value_at(str(label), None, d, KI)
    if v is None and drafted and drafted[0] and drafted[1] and d >= drafted[1]:
        v = K.asset_value_at(None, str(drafted[0]), d, KI)
    if v is None:
        m = re.match(r"^(\d{4})(\s.*)$", str(label))
        if m:
            got = []
            for n in (1, 2, 3):
                try:
                    dd = d.replace(year=d.year + n)
                except ValueError:
                    dd = d.replace(year=d.year + n, day=28)
                if dd > date.today():
                    break
                x = K.asset_value_at(f"{int(m.group(1)) + n}{m.group(2)}", None, dd, KI)
                if x is not None:
                    got.append(x)
            if got:
                v = sum(got) / len(got)
    return v


def refresh(log=print) -> int:
    from . import ktc as K
    root = S.ROOT
    if not (root / "data" / "ktc_cache").exists():
        log("no KTC cache: refs unchanged"); return 0
    ctx = S.Context(root)
    old = pd.read_csv(S.KTC_REFS, dtype=str) if S.KTC_REFS.exists() else pd.DataFrame(columns=COLS)
    have = set(zip(old.kind, old.key))
    want_t = [r for r in ctx.trades if r["first"] and ("trade", r["key"]) not in have]
    v = ctx.votes
    want_v = sorted({(d, a, b) for d, a, b in zip(v.board_date, v.player_a, v.player_b) if ("vote", f"{d}|{a}|{b}") not in have})
    if not want_t and not want_v:
        log("KTC refs up to date"); return 0
    sids = {s for r in want_t for s in r["A"].players + r["B"].players} | {x for _, a, b in want_v for x in (a, b)}
    sids |= {dk[0] for r in want_t for _, dk in r["A"].picks + r["B"].picks if dk and dk[0]}
    players = json.load(open(root / "exports" / "snapshot" / "sleeper_players_nfl.json"))
    meta = {s: {"full_name": (players.get(s) or {}).get("full_name") or "", "pos": (players.get(s) or {}).get("position") or ""} for s in sids}
    labels = sorted({lab for r in want_t for lab, _ in r["A"].picks + r["B"].picks})
    y0, y1 = 2020, date.today().year + 4
    labels = sorted(set(labels) | {f"{y} {r}.??" for y in range(y0, y1) for r in range(1, 5)})
    KI = K.build_index(root, sids, labels, value_col="sf_trade_value", sid_to_meta=meta)
    rows = []
    for r in want_t:
        best = []
        for side in (r["A"], r["B"]):
            vals = [K.asset_value_at(None, str(s), r["date"], KI) for s in side.players]
            vals += [_pick(K, KI, lab, dk, r["date"]) for lab, dk in side.picks]
            vals = [x for x in vals if x is not None]
            best.append(max(vals) if vals else (0.0 if side.n == 0 or side.faab > 0 else None))
        first = r["key"].split("|")[1]
        a, b = (best[0], best[1]) if r["team"] == first else (best[1], best[0])
        rows.append(("trade", r["key"], a, b))
    for d, a, b in want_v:
        dd = S._day(d)
        rows.append(("vote", f"{d}|{a}|{b}", K.asset_value_at(None, str(a), dd, KI), K.asset_value_at(None, str(b), dd, KI)))
    new = pd.DataFrame(rows, columns=COLS)
    out = pd.concat([old, new], ignore_index=True).drop_duplicates(["kind", "key"], keep="last").sort_values(["kind", "key"])
    out.to_csv(S.KTC_REFS, index=False)
    log(f"KTC refs: +{len(new)} ({len(want_t)} trades, {len(want_v)} vote pairs)")
    return len(new)


# ------------------------------------------------------------------------------------------------ KTC's own scores

def _ktc_on_history(H: pd.DataFrame, KI) -> np.ndarray:
    """KTC's quote for each history row (sid, date): the last one on or before the day, 0 when the daily source was up and did not list him"""
    out = np.zeros(len(H)); src = np.array(sorted(KI.source_days), dtype="datetime64[D]")
    d = pd.to_datetime(H.date).values.astype("datetime64[D]"); up = np.isin(d, src) & (d >= np.datetime64("2021-04-16"))
    for sid, i in H.groupby("sid").indices.items():
        q = KI.player.get(sid)
        if not q:
            continue
        qd = np.array([x[0] for x in q], dtype="datetime64[D]"); qv = np.array([x[1] for x in q], dtype=float)
        j = np.searchsorted(qd, d[i], side="right") - 1; k = np.where(j >= 0, qv[np.maximum(j, 0)], 0.0)
        out[i] = np.where(up[i] & ~((j >= 0) & (qd[np.maximum(j, 0)] == d[i])), 0.0, k)
    return out


class KtcVals(S.Vals):
    """value lookups with KTC's order on the FAAB dollar curve of the day (players from the index given, picks here)"""

    def __init__(self, fidx, ctx, KI, curves):
        super().__init__(fidx, ctx)
        from . import ktc as K
        days = np.array(sorted(curves)); base = self.V

        class V(type(base)):
            def pick(self, label, drafted, d):
                v = _pick(K, KI, str(label).split(" cond:")[0], drafted, d)
                if v is None:
                    return None
                u, f = curves[days[max(np.searchsorted(days, str(d)[:10], side="right") - 1, 0)]]
                return float(np.interp(v, u, f)) if v <= u[-1] else float(f[-1] * (v / u[-1]) ** 3.5)   # above his best player: KTC's best-fit power
        base.__class__ = V


CURVE = S.DATA / "scoreboard_ktc_curve.csv.gz"
_GRID = np.r_[1:251, np.unique(np.round(np.geomspace(255, 800, 40)).astype(int))]


def make_curve(H: pd.DataFrame) -> pd.DataFrame:
    """our price at each rank of the board, day by day. Run once, on main of 2026-12-31: refreshing it would move KTC's scores"""
    L = {}
    for d, v in H.groupby("date").value:
        v = np.log(np.maximum(np.sort(v.values)[::-1], .1)); L[d] = np.interp(_GRID, np.arange(1, len(v) + 1), v)
    return pd.DataFrame(L, index=_GRID).T.round(3).rename_axis("date").reset_index()


class Curve:
    """the fixed prices by rank: a day's own row up to 2026-12-31, after that the average of the rows for that week of the year"""

    def __init__(self):
        T = pd.read_csv(CURVE, dtype={"date": str}); self.v = T.drop(columns="date").values; self.i = {d: k for k, d in enumerate(T.date)}
        self.wk = self._week(T.date)

    @staticmethod
    def _week(dates): return np.minimum((pd.to_datetime(pd.Series(dates)).dt.dayofyear.values - 1) // 7, 51)

    def __call__(self, n: int, day: str) -> np.ndarray:
        """the prices for a board of n players on that day, cheapest first"""
        r = self.v[self.i[day]] if day in self.i else self.v[self.wk == self._week([day])[0]].mean(0)
        return np.exp(np.interp(np.arange(n, 0, -1), _GRID, r))


def ktc_index(root: Path, H: pd.DataFrame):
    """(KTC quotes, history with each player at the fixed curve's value of his KTC rank, {day: KTC quote -> FAAB value})"""
    from . import ktc as K, faab_unowned as UN
    U = UN.load_rows(); sids = set(H.sid) | set(U.sid.astype(str))
    players = json.load(open(root / "exports" / "snapshot" / "sleeper_players_nfl.json"))
    meta = {s: {"full_name": (players.get(s) or {}).get("full_name") or "", "pos": (players.get(s) or {}).get("position") or ""} for s in sids}
    y1 = date.today().year + 4
    labels = [f"{y} {r}.??" for y in range(2020, y1) for r in range(1, 5)] + [f"{y} {r}.{s:02d}" for y in range(2021, y1) for r in range(1, 5) for s in range(1, 9)]
    KI = K.build_index(root, sids, labels, value_col="sf_trade_value", sid_to_meta=meta)
    C = Curve()
    k = _ktc_on_history(H, KI); new = np.empty(len(H)); curves = {}
    for d, i in H.groupby("date").indices.items():
        f = C(len(i), d); new[i] = np.interp(pd.Series(k[i]).rank().values - 1, np.arange(len(f)), f)
        u, a = np.unique(np.sort(k[i]), return_index=True); curves[d] = (u, np.add.reduceat(f, a) / np.diff(np.append(a, len(f))))
    days = np.array(sorted(curves)); never = {}
    for s, d in zip(U.sid.astype(str), pd.to_datetime(U.date).dt.strftime("%Y-%m-%d")):
        x = K.asset_value_at(None, s, S._day(d), KI)
        if x is not None:
            never[s, d] = float(np.interp(x, *curves[days[max(np.searchsorted(days, d, side="right") - 1, 0)]]))
    return KI, H.assign(value=np.round(new, 1)), curves, never


def metric_refs(log=print) -> dict:
    from . import faab_value as F
    root = S.ROOT
    if not (root / "data" / "ktc_cache").exists():
        log("no KTC cache: KTC's metric scores unchanged"); return {}
    H = pd.read_csv(S.DATA / "history.csv", dtype={"sid": str, "date": str}).dropna(subset=["value"]).reset_index(drop=True)
    KI, HK, curves, never = ktc_index(root, H)
    if len(KI.player) < 500:             # the source was down: keep the last scores
        log(f"KTC quotes for only {len(KI.player)} players: KTC's metric scores unchanged"); return {}
    ctx = S.Context.load(); fidx = S.index_from_history(HK); V = KtcVals(fidx, ctx, KI, curves); got = {}
    for fn in (S.trade_metrics, S.waiver_metrics, S.cut_metrics, S.draft_metrics, S.vote_metrics, S.chat_metrics):
        got.update(fn(ctx, V))
    got.update(S.stability_metrics(fidx)); got.update(S.unowned_metrics(fidx, F.load_params(), never=never))
    # 36 is only defined between the two systems (KTC's share is one minus ours); calls have no KTC side
    out = {m["id"]: float(got[m["id"]]) for m in S.load_targets()["metrics"]
           if not m.get("skip") and m["id"] != "36" and m["dir"] != "eq_all" and got.get(m["id"]) == got.get(m["id"]) and got.get(m["id"]) is not None}
    S.KTC_METRICS.write_text(json.dumps(dict(about="KTC's own score on each scoreboard metric (faab_scoreboard_ktc.metric_refs)", through=str(H.date.max()),
                                             metrics={k: round(v, 6) for k, v in out.items()}), indent=1) + "\n")
    log(f"KTC's own scores: {len(out)} metrics through {H.date.max()}")
    return out
