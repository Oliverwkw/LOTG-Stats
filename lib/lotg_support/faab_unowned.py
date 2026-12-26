"""The unowned players the readiness scoreboard scores (24c-24g, Oliver 2026-12-26), kept current by the weekly rebuild.

The pool: every QB / RB / WR / TE on an NFL active roster or reserve list (no practice squads) that no league team held, on
the Tuesday after each of NFL weeks 1-17, from 2022 -> data/faab_value/unowned_pool.parquet (date, season, week, pos, sid;
sid is blank for a player with no Sleeper id).

history.csv only holds players a league team has rostered at some time. The pool players nobody ever rostered are valued
here in a second, separate pass through the same base, formula and rule columns, so adding them cannot move any player's
published value -> data/faab_value/unowned_rows/<season>.parquet (their rule rows, valued with whatever params are being
scored). Each rebuild rewrites the current season and any season whose file is missing or lacks a rule column the code
now has; a refreeze, or the workflow's unowned_full input (FAAB_UNOWNED_FULL=1), rewrites them all.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import faab_data as D
from . import faab_frame as kp

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "faab_value"
POOL = "unowned_pool.parquet"
ROWS = "unowned_rows"
FIRST_SEASON = 2022                       # the first FAAB season
WEEKS = 17                                # the last Tuesday scored is the one after week 17
STATUSES = ("ACT", "INA", "RES", "PUP", "NON", "SUS", "RSN", "RSR")       # active, inactive or reserve; not DEV (practice squad)
POSITIONS = ("QB", "RB", "WR", "TE")
LEAD_IN_MONTH = 6                         # the smoothed base starts in June a year before the season, so it has settled by week 1


def owned_on(pa: pd.DataFrame, day) -> set:
    """ids a league team held on `day` (bench, taxi and IR included); the day he was added or dropped counts as held"""
    d = pd.Timestamp(day)
    on = pd.to_datetime(pa.Date.astype(str).str[:10], errors="coerce")
    off = pd.to_datetime(pa["Date dropped/traded"].astype(str).str[:10], errors="coerce")
    return set(pa.sid[(on <= d) & (off.isna() | (off >= d))].dropna().astype(str))


def pool_dates(season: int, last=None) -> list:
    """[(week, Tuesday after it)] for weeks 1-17, up to `last`"""
    k = pd.Timestamp(kp.KO[season])
    first = k + pd.Timedelta(days=(1 - k.dayofweek) % 7)
    out = [(w, first + pd.Timedelta(weeks=w - 1)) for w in range(1, WEEKS + 1)]
    return [(w, d) for w, d in out if last is None or d <= pd.Timestamp(last)]


def sleeper_ids(players: dict) -> dict:
    """gsis id -> Sleeper id (the DynastyProcess bridge first, then Sleeper's own dictionary)"""
    dp = pd.read_csv(ROOT / "exports" / "snapshot" / "dynastyprocess_playerids.csv", low_memory=False)
    dp = dp.dropna(subset=["gsis_id", "sleeper_id"])
    out = dict(zip(dp.gsis_id.astype(str).str.strip(), dp.sleeper_id.astype("int64").astype(str)))
    for s, p in players.items():
        g = str((p or {}).get("gsis_id") or "").strip()
        if g: out.setdefault(g, str(s))
    return out


def build_pool(pa: pd.DataFrame, players: dict, last, cache=None) -> pd.DataFrame:
    """the pool on every scored Tuesday through `last` whose NFL rosters are in the download cache"""
    ids = sleeper_ids(players); out = []
    for y in range(FIRST_SEASON, pd.Timestamp(last).year + 1):
        f = Path(cache or D.CACHE) / f"roster_weekly_{y}.parquet"
        if y not in kp.KO or not f.exists(): continue
        r = pd.read_parquet(f, columns=["gsis_id", "sleeper_id", "week", "status", "position"])
        r = r[r.status.isin(STATUSES) & r.position.isin(POSITIONS)]
        own_id = pd.to_numeric(r.sleeper_id, errors="coerce").astype("Int64").astype("string")
        r = r.assign(sid=r.gsis_id.astype(str).str.strip().map(ids).astype("string").fillna(own_id).fillna(""))
        for w, d in pool_dates(y, last):
            q = r[r.week == w].drop_duplicates("gsis_id")
            if not len(q): continue
            q = q[~q.sid.isin(owned_on(pa, d))]
            q = q[(q.sid == "") | ~q.sid.duplicated()]
            out.append(pd.DataFrame(dict(date=d.strftime("%Y-%m-%d"), season=y, week=w, pos=q.position.values, sid=q.sid.astype(str).values)))
    P = pd.concat(out, ignore_index=True)
    return P.sort_values(["date", "pos", "sid"], kind="stable").reset_index(drop=True)


def load_rows(data: Path = DATA) -> pd.DataFrame:
    """the never-rostered players' rule rows, every season"""
    X = pd.concat([pd.read_parquet(f) for f in sorted((Path(data) / ROWS).glob("*.parquet"))], ignore_index=True)
    X["sid"] = X.sid.astype(str); X["wr_mate"] = ""
    X["injury"] = X.injury.fillna("").astype(str)
    return X


def _schema(f: Path):
    import pyarrow.parquet as pq
    return set(pq.ParquetFile(f).schema_arrow.names)


def refresh(pa, TL, FB, LRv, LRa, U, seasons, classes, evidence, rookie_picks, PW, TRK, players, out=DATA, full=False, log=print):
    """rewrite the pool and the never-rostered players' rule rows. TL: the rebuild's base timeline (league players);
    the rest are the rebuild's own inputs. Reads them only."""
    from . import faab_base as B, faab_features as X, faab_formula as FM, faab_history as FH, faab_pipeline as P
    t0 = time.time(); out = Path(out)
    P_ = build_pool(pa, players, TL.date.max())
    ever = set(pa.sid.dropna().astype(str))
    want = P_[(P_.sid != "") & ~P_.sid.isin(ever)]
    # league rows on Tuesdays only: the formula's cross-player pieces (depth charts, top teammates) need them on each date
    T0 = TL[pd.to_datetime(TL.date).dt.dayofweek == 1]
    tues = sorted(pd.to_datetime(T0.date.unique()))
    season_of = dict(zip(pd.to_datetime(P_.date), P_.season)); cur = int(P_.season.max())
    folder = out / ROWS; folder.mkdir(parents=True, exist_ok=True)

    def rows(ys):
        """rule rows of the wanted players of these seasons, from their own base values since the June a year before"""
        ds = [d for d in tues if pd.Timestamp(min(ys) - 1, LEAD_IN_MONTH, 1) <= d and d.year <= max(ys) + 1]
        w = want[want.season.isin(ys)]
        G = pd.DataFrame([(s, d) for s in sorted(set(w.sid)) for d in ds], columns=["sid", "date"])
        F = kp.build_parallel(G.assign(ktc=np.nan)); F["date"] = F.date.astype("datetime64[ns]")
        F = X.add_x_parallel(F[F.pos.isin(POSITIONS)].reset_index(drop=True))
        # its own prediction cache: the rebuild's keeps only the rows of its last run (without it this step took 80 of 120 s)
        Bk = FB.apply(F, LRv, U, seasons, log=lambda *_: None, classes=classes, cache=P.WORK / "predict_unowned")
        tl = B.smooth_route(Bk[["sid", "date", "L"]].copy(), LRa[["sid", "date", "y"]])
        N = Bk.merge(tl[["sid", "date", "Ls", "Lf", "a_y", "a_date"]], on=["sid", "date"], how="left")
        FO = FM.Formula(pd.concat([T0, N], ignore_index=True), pa, rookie_picks, evidence, seasons, PW, TRK, holding=FB.holding)
        FO.GRID = [d for d in sorted(season_of) if season_of[d] in ys]
        R = pd.concat(P.formula_frames(FO), ignore_index=True)
        for c in R.columns:
            if R[c].dtype == "float64": R[c] = R[c].astype("float32")
        E = FH.rule_rows(P.add_rank(R), pa)
        E["wr_mate"] = ""                       # his mate's own row is not in the file, so the teammate rule stays off
        k = pd.MultiIndex.from_arrays([E.sid.astype(str), E.date.dt.strftime("%Y-%m-%d")])
        E = E[k.isin(pd.MultiIndex.from_frame(w[["sid", "date"]]))].sort_values(["date", "sid"])
        for y, g in E.groupby(E.date.map(season_of)):
            g.reset_index(drop=True).to_parquet(folder / f"{int(y)}.parquet", compression="zstd", index=False)
        log(f"unowned players: {len(E)} rule rows for {sorted(ys)}, {E.sid.nunique()} players ({time.time() - t0:.0f}s)")
        return set(E.columns)
    cols = rows({cur})
    old = {int(y) for y in set(P_.season) - {cur} if full or not (folder / f"{y}.parquet").exists() or not cols <= _schema(folder / f"{y}.parquet")}
    if old: rows(old)
    P_.to_parquet(out / POOL, compression="zstd", index=False)          # last: a pool date always has its rows
    log(f"unowned players: pool {len(P_)} player-weeks through {P_.date.max()} ({time.time() - t0:.0f}s)")
    return P_
