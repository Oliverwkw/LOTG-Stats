"""The "now" columns: each move's KTC and FAAB Value at today's prices, beside its dated checkpoints
("1 year later", "3 years after draft day", ...) on trades, add_drops, player_additions and both pick sheets.

The build writes them (src/lotg.py) and the league site re-prices them on every deploy (`refresh`, run by
.github/workflows/site.yml): the Wednesday FAAB rebuild triggers a deploy but not a build, so without this the
site's "now" would sit at Tuesday's values next to a newer FAAB board.

What "now" reads:
  FAAB Value  a player's value on docs/rate/board.json, the board the site's FAAB page shows (else the committed
              history on its last date); a pick's price on that date (faab_history), the drafted player once drafted
  KTC         today's superflex quote (dynasty-daddy's directory; a cached history can end a day early); a pick already used is the drafted
              player, unlike the dated KTC trade columns, which keep reading the pick's own last quote

They move every day by design, so they are left out of the weekly digest (`digest.discover_numeric_columns`),
the weekly audit's diff, every O-Score, and the KTC provenance file (`unrecorded`).
"""
from __future__ import annotations

import csv
import json
import re
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import pandas as pd

from . import faab_history as FH

ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "docs" / "rate" / "board.json"
KTC_DEPTH_FACTOR = 0.6          # src/lotg.py's _KTC_DEPTH_FACTOR (the trades' depth tax)
SIDE_COLUMNS = ("_fd_now_recv", "_fd_now_sent")      # raw/faab_derived/trades.csv: each side's KTC asset values

_NOW = re.compile(r"(KTC|FAAB Value)\b.* now$|^(KTC|FAAB Value) now$")


def is_now_column(col) -> bool:
    """'KTC now', 'Net FAAB Value now', 'KTC change to now', ... (not 'Assets retained now')"""
    return bool(_NOW.search(str(col)))


@contextmanager
def unrecorded():
    """KTC lookups inside are left out of raw/ktc_provenance.csv. A lookup dated today is a 'trailing-edge-carry'
    whenever the mirror has not published today yet; one per asset would tell the weekly audit that every player
    was about to be re-priced, and it would stop flagging real KTC breaks (audit_weekly.KtcAttribution)."""
    from . import ktc
    n = len(ktc._PROVENANCE)
    try:
        yield
    finally:
        del ktc._PROVENANCE[n:]


class FaabNow:
    """today's FAAB values with FaabIndex's lookups, so faab_history's trade / pick rules run on it unchanged"""

    def __init__(self, fidx: FH.FaabIndex, board: Optional[Dict[str, float]] = None, today: Optional[date] = None):
        self.f = fidx
        self.board = board or {}
        last = pd.Timestamp(fidx.last).date()
        # the last date valued: "now" is the latest rebuild, never blank because a rebuild is late
        self.day = min(last, today) if today else last
        self.draft_days = fidx.draft_days
        self._picks: Dict[tuple, Optional[float]] = {}

    @classmethod
    def load(cls, fidx: Optional[FH.FaabIndex] = None, board: Path = BOARD, today: Optional[date] = None):
        fidx = fidx or FH.FaabIndex.load()
        if fidx is None or fidx.last is None:
            return None
        vals = {}
        try:
            vals = {str(p["sid"]): float(p["value"]) for p in json.loads(Path(board).read_text())["players"]
                    if p.get("value") is not None}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return cls(fidx, vals, today)

    def player(self, sid, _d=None) -> Optional[float]:
        if sid is None:
            return None
        s = re.sub(r"\.0$", "", str(sid).strip())
        return self.board[s] if s in self.board else self.f.player(s, self.day)

    player_entering = player

    def pick(self, label, _d=None, pid=None) -> Optional[float]:
        k = (str(label), pid)
        if k not in self._picks:
            self._picks[k] = self.f.pick(label, self.day, pid=pid)
        return self._picks[k]


# ------------------------------------------------------------------------------------------------ KTC trade sides

def ktc_margin(recv: Sequence, sent: Sequence, n_recv: int, n_sent: int) -> Optional[float]:
    """depth-taxed received - sent of [kind, key, value] assets, by the dated columns' rules: an unpriced asset is
    left out of its side, a side that had assets but priced none is unknown, an empty side is 0"""
    def total(side):
        vals = sorted((float(v) for _k, _i, v in side if v is not None), reverse=True)
        return sum(v * KTC_DEPTH_FACTOR ** i for i, v in enumerate(vals)), len(vals)
    if not n_recv and not n_sent:
        return None
    (r, hr), (s, hs) = total(recv), total(sent)
    if (n_recv and not hr) or (n_sent and not hs):
        return None
    return round(r - s, 1)


# ------------------------------------------------------------------------------------------ the site's refresh

def directory_values(rows) -> tuple:
    """dynasty-daddy's directory -> ({Sleeper id: superflex value}, {pick name: value}).
    The directory keeps a player KTC has just dropped at his last quote for a while (2026-12-30: Zach Ertz still
    441, quoted 12-29), so a player not quoted on its latest day is 0, as in ktc.asset_value_at. A latest day
    covering under half the players is a scrape under way: then every row stands as it is."""
    players, picks = {}, {}
    days = [str(r.get("date") or "")[:10] for r in rows or [] if r.get("position") != "PI" and r.get("sleeper_id")]
    latest = max(days, default="")
    whole = bool(latest) and days.count(latest) * 2 >= len(days)
    for r in rows or []:
        v = r.get("sf_trade_value")
        if not isinstance(v, (int, float)):
            continue
        if r.get("position") == "PI":
            picks[str(r.get("full_name") or "")] = float(v)
        elif r.get("sleeper_id"):
            off = whole and str(r.get("date") or "")[:10] != latest
            players.setdefault(str(r["sleeper_id"]), 0.0 if off else float(v))
    return players, picks


def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _write(path: Path, df: pd.DataFrame) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(df.columns)
        w.writerows(df.itertuples(index=False, name=None))


def _put(df: pd.DataFrame, col: str, vals) -> int:
    """write a column (None = blank); how many cells changed"""
    old = df[col].map(_num)
    new = pd.Series([_num(v) for v in vals], index=df.index, dtype=object)
    df[col] = ["" if v is None else str(float(v)) for v in new]
    return sum(1 for a, b in zip(old, new) if a != b and not (_num(a) is None and b is None))


def refresh(exports: Path, side: Optional[Path] = None, faab: Optional[FaabNow] = None,
            directory: Optional[list] = None) -> Dict[str, int]:
    """re-price every "now" column of the sheets in `exports` (rewritten in place; every other cell keeps its text).
    side = the build's raw/faab_derived folder, for the trades (without it they keep the build's values).
    faab / directory: None leaves that market at the build's values. A sheet from before these columns is skipped.
    Returns {sheet: cells changed}."""
    from . import faab_derived as D
    exports = Path(exports)
    S: Dict[str, pd.DataFrame] = {}
    for sh in ("trades", "add_drops", "player_additions", "rookie_picks", "non_rookie_picks"):
        p = exports / f"{sh}.csv"
        if p.exists():
            df = pd.read_csv(p, dtype=str, keep_default_na=False)
            if any(is_now_column(c) for c in df.columns):
                S[sh] = df
    n = {sh: 0 for sh in S}
    players, picks = directory_values(directory)

    def one(sid) -> Optional[str]:
        return (D._ids(sid) or [None])[0]

    # (prefix, a player's value today given the value the build wrote)
    markets: List[tuple] = []
    if faab is not None:
        markets.append(("FAAB Value", lambda sid, old: old if faab.player(sid) is None else round(faab.player(sid), 1)))
    if players:
        # off KTC's list, or listed without a Sleeper id: the build's own reading (0 or its name match) stands
        markets.append(("KTC", lambda sid, old: players.get(sid, old)))

    for u, val in markets:
        def reprice(df, id_col, col):
            return [val(s, _num(o)) if (s := one(i)) else _num(o) for i, o in zip(df[id_col], df[col])]
        if "add_drops" in S:
            df = S["add_drops"]
            of = "KTC value of player" if u == "KTC" else "FAAB Value of player"
            a = reprice(df, "Player Added ID", f"{of} added now")
            d = reprice(df, "Player Dropped ID", f"{of} dropped now")
            net = "Net KTC value now" if u == "KTC" else "Net FAAB Value now"
            for c, v in ((f"{of} added now", a), (f"{of} dropped now", d), (net, [FH.net(x, y) for x, y in zip(a, d)])):
                n["add_drops"] += _put(df, c, v)
        if "player_additions" in S:
            df = S["player_additions"]
            v = reprice(df, "Player ID", f"{u} now")
            base = [_num(x) for x in df[f"{u} at pickup"]]
            n["player_additions"] += _put(df, f"{u} now", v)
            n["player_additions"] += _put(df, f"{u} change to now",
                                          [None if x is None or b is None else round(x - b, 1) for x, b in zip(v, base)])
        for sh in ("rookie_picks", "non_rookie_picks"):
            if sh not in S:
                continue
            df = S[sh]
            n[sh] += _put(df, f"{u} now", reprice(df, "Player Picked ID", f"{u} now"))
            if sh == "rookie_picks":
                tw = exports / "team_week.csv"
                early = D.early_class(df, pd.read_csv(tw, usecols=["Year", "Week"]) if tw.exists() else None)
                adj = D.pick_adjust_rookie(df, f"{u} now", early)
            else:
                adj = D.pick_adjust_non_rookie(df, f"{u} now")
            n[sh] += _put(df, f"Pick-adjusted Difference in {u} now", adj)

    side_tr = Path(side) / "trades.csv" if side else None
    if "trades" in S and side_tr is not None and side_tr.exists():
        n["trades"] = _refresh_trades(S, pd.read_csv(side_tr, low_memory=False), faab, players, picks)
    for sh, df in S.items():
        _write(exports / f"{sh}.csv", df)
    return n


def _refresh_trades(S, side_tr, faab, players, picks) -> int:
    from . import faab_derived as D
    from . import ktc
    tr, n = S["trades"], 0
    if faab is not None and all(k in S for k in ("player_additions", "rookie_picks", "non_rookie_picks")):
        rp = S["rookie_picks"]
        D.set_condition_context(faab, rp)
        sides = D.trade_sides(tr, rp, S["player_additions"], S["non_rookie_picks"])
        if D.use_pick_specs(sides, tr, side_tr):
            V = D.Values(faab)
            n += _put(tr, "FAAB Value difference now", [D._diff(V, faab.day, faab.day, r, s) for r, s in sides])
    if players and set(SIDE_COLUMNS) <= set(side_tr.columns):
        def today(asset):
            k, key, v = asset
            if k == "p":
                v = players.get(str(key), v)
            elif k == "k":
                q = [picks[c] for c in ktc.pick_label_candidates(str(key)) if c in picks]
                v = sum(q) / len(q) if q else v
            return [k, key, v]
        cols = ["Team", "Date", "Assets received"]
        by = dict(zip(D._key(side_tr, cols), zip(*(side_tr[c] for c in SIDE_COLUMNS))))
        col, out = "KTC value difference now", []
        for k, old in zip(D._key(tr, cols), tr[col]):
            old, cells = _num(old), by.get(k)
            if old is None or cells is None or not all(isinstance(c, str) for c in cells):
                out.append(old)
                continue
            r, s = (json.loads(c) for c in cells)
            # only where the stored assets rebuild the build's own number
            if ktc_margin(r, s, len(r), len(s)) != old:
                out.append(old)
                continue
            out.append(ktc_margin([today(a) for a in r], [today(a) for a in s], len(r), len(s)))
        n += _put(tr, col, out)
    return n
