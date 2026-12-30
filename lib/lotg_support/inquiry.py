"""Read-only access + search layer for ad-hoc league inquiries.

Nothing here is part of the build. `python -m lotg` never imports this module,
no workflow calls it, and every function is pure-read: it opens committed files
under `exports/` and returns values. It exists so that a question about the
league ("who ...", "when ...", "what if ...") can be answered from primitives
that are already correct, instead of re-deriving them in a throwaway script.

Three layers, smallest first:

  1. **Sheets** — the fourteen committed export CSVs, loaded once and cached, plus
     `find_columns()` to answer "which sheet holds this concept?" across all
     ~1,300 columns without grepping headers by hand, and a tiny predicate
     filter (`Year=2025`, `Points>200`) that reads the same in code and on a
     command line.

  2. **Season metadata** — playoff structure and the starting-lineup template
     read from each season's `league.json`, so nothing has to hardcode "8-team
     superflex, two flex" (true in 2024+, false in 2021-23) or "playoffs start
     week 16" (false in 2026).

  3. **Snapshot** — the raw Sleeper capture: players, rosters, weekly matchups,
     transactions, drafts. This is where counterfactual work starts, and it is
     the layer that is most tedious to re-open by hand.

Gotchas that live here as code so no future inquiry has to rediscover them:

  * `exports/*.csv` covers 2020-, the snapshot only 2021-. 2020 came from the
    ESPN dump (`data/espn_2020_raw`), so snapshot-based tooling must skip it —
    `season_meta(2020).has_snapshot` is False.
  * A team's `PF` in `team_week.csv` is NOT always Sleeper's raw `points`: the
    league's +5 home-field bonus for the higher seed in each semifinal is added
    by the build, and only there (see `SEMIFINAL_HOME_BONUS`). Ten rows across
    2021-2025 differ for exactly this reason (two per season); 2020 carries two
    more in its week-15 semifinal, outside the snapshot.
  * Sleeper writes `"0"` into `starters` for a start slot left empty, and puts
    offseason trades in `week_01` of the season they precede.

Usage:
    import sys; sys.path.insert(0, "lib")
    from lotg_support import inquiry as Q

    Q.load_sheet("team_week")                     # DataFrame
    Q.find_columns("efficien")                    # every sheet/column that matches
    Q.rows("player_year", "Year=2025", "Points>250")
    Q.top("player_all_time", "Points", n=10)
    Q.trades(player="Justin Herbert")             # both sides, named, with picks
"""
from __future__ import annotations

import difflib
import functools
import json
import operator
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pandas as pd

# Single source of truth for cell -> number parsing (handles "", "-", "75%",
# "1,234" and the build's blank sentinels). Shared with the digest so an
# inquiry and the weekly email never disagree about what a cell means.
from lotg_support.digest import _to_float as to_number  # noqa: F401

# One registry for every consumer of a fantasy position — see Players.__init__.
# Guarded because `external` pulls the download stack: a reader that only wants
# to look at CSVs should not fail to import over it, and an empty map simply
# means this layer reports exactly what Sleeper published.
try:                                                    # pragma: no cover
    from lotg_support.external import FANTASY_POSITION_PINS as _POSITION_PINS
except Exception:                                       # pragma: no cover
    _POSITION_PINS: Dict[str, str] = {}
from lotg_support import pick_index
from lotg_support.late_listing import undo_late_listings


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
_ROOT_OVERRIDE: Optional[Path] = None


def repo_root() -> Path:
    """Repository root: $LOTG_ROOT, an explicit set_root(), or this file's repo."""
    if _ROOT_OVERRIDE is not None:
        return _ROOT_OVERRIDE
    env = os.environ.get("LOTG_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2]


def set_root(path: Optional[os.PathLike]) -> None:
    """Point the whole module at another checkout (used by tests). Clears caches."""
    global _ROOT_OVERRIDE
    _ROOT_OVERRIDE = Path(path).resolve() if path is not None else None
    clear_caches()


def exports_dir() -> Path:
    return repo_root() / "exports"


def snapshot_dir() -> Path:
    return repo_root() / "exports" / "snapshot"


# ---------------------------------------------------------------------------
# Layer 1: the committed export sheets
# ---------------------------------------------------------------------------
SHEETS: Tuple[str, ...] = (
    "player_week",
    "player_year",
    "player_all_time",
    "team_week",
    "team_year",
    "team_all_time",
    "league_week",
    "league_year",
    "league_all_time",
    "add_drops",
    "player_additions",
    "trades",
    "non_rookie_picks",
    "rookie_picks",
    "picks",          # virtual: the two pick sheets as one frame (see load_sheet)
    "formulas",
)

# The build writes the picks frame as TWO sheets. "picks" is kept as a VIRTUAL
# sheet — the two put back together in the frame's own row order — so every
# question that spans both drafts ("who has the most X across all picks") still
# has one table to ask, and the helpers written against it keep working. Ask for
# a real sheet by name when the distinction matters, which for O-Score it does:
# the two are scored in separate percentile universes and only one is
# slot-de-trended.
_PICKS_PARTS = ("non_rookie_picks", "rookie_picks")

# What identifies a row, per sheet — used by top()/describe() for labelling and
# by find_columns() to keep keys out of "value" columns.
ENTITY_COL: Dict[str, str] = {
    "player_week": "Player",
    "player_year": "Player",
    "player_all_time": "Player",
    "team_week": "Team",
    "team_year": "Team",
    "team_all_time": "Team",
    "league_week": "Week Name",
    "league_year": "Year",
    "league_all_time": "",
    "add_drops": "Player Added",
    "player_additions": "Player",
    "trades": "Team",
    "non_rookie_picks": "Player Picked",
    "rookie_picks": "Player Picked",
    "picks": "Player Picked",
    "formulas": "Stat",
}

_ALIASES = {
    "pw": "player_week", "py": "player_year", "pa": "player_all_time",
    "pat": "player_all_time", "tw": "team_week", "ty": "team_year",
    "ta": "team_all_time", "tat": "team_all_time", "lw": "league_week",
    "ly": "league_year", "la": "league_all_time", "lat": "league_all_time",
    "txn": "add_drops", "trans": "add_drops", "trade": "trades",
    "transactions": "add_drops", "transaction": "add_drops",
    "add_drop": "add_drops", "adddrop": "add_drops", "adddrops": "add_drops",
    "pick": "picks", "draft": "picks",
    "nonrookie_picks": "non_rookie_picks", "nrp": "non_rookie_picks",
    "startup_picks": "non_rookie_picks", "vet_picks": "non_rookie_picks",
    "rookie": "rookie_picks", "rp": "rookie_picks",
    "additions": "player_additions", "player_additions": "player_additions",
    "adds": "player_additions", "gains": "player_additions",
}


def sheet_name(name: str) -> str:
    """Canonical sheet name from an alias / loose spelling ('Player-Week' -> player_week)."""
    key = re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")
    key = _ALIASES.get(key, key)
    if key not in SHEETS:
        raise KeyError(f"unknown sheet {name!r}; known: {', '.join(SHEETS)}")
    return key


@functools.lru_cache(maxsize=None)
def _load_sheet_cached(name: str, root: str) -> pd.DataFrame:
    path = Path(root) / "exports" / f"{name}.csv"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found — run the build, or check LOTG_ROOT")
    # Read as text: the build writes mixed cells ("34-20", "75%", "TRUE") and
    # pandas' inference would silently retype them differently per column. Use
    # numeric()/to_number() when a column needs to be a number.
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def load_sheet(name: str) -> pd.DataFrame:
    """One export sheet as an all-text DataFrame (cached; do not mutate in place).

    "picks" is virtual — the two real pick sheets as ONE table again — so a
    question about the draft as a whole still has one to ask. It is a plain row
    union: both sheets carry the same columns.

    Row ORDER is the build frame's, restored from `exports/raw/pick_ref_index.csv`,
    not the two sheets end to end: the sheets interleave in the frame, and a
    `PH#N` ref counts through that frame, so concatenation would put row N
    somewhere else. Only if that map is missing does this fall back to
    non-rookie-then-rookie, which is fine for aggregates and wrong for PH# refs.
    """
    canon = sheet_name(name)
    root = str(repo_root())
    if canon == "picks":
        parts = {}
        for part in _PICKS_PARTS:
            try:
                parts[part] = _load_sheet_cached(part, root)
            except FileNotFoundError:
                continue
        if parts:
            ordered = pick_index.order_frame(Path(root) / "exports", parts)
            if ordered is not None:
                return ordered.drop(columns=["_sheet"])
            return pd.concat(parts.values(), ignore_index=True)
        # An exports/ directory written BEFORE the split still has the single
        # picks.csv. Read it, so a checkout whose build predates the split keeps
        # answering questions instead of failing on a file it never had.
        return _load_sheet_cached("picks", root)
    if canon in _PICKS_PARTS:
        try:
            return _load_sheet_cached(canon, root)
        except FileNotFoundError:
            # Same pre-split fallback, sliced to the half that was asked for.
            df = _load_sheet_cached("picks", root)
            nr = _non_rookie_rows(df)
            return (df[nr] if canon == "non_rookie_picks" else df[~nr]).reset_index(drop=True)
    return _load_sheet_cached(canon, root)


def _non_rookie_rows(df: pd.DataFrame) -> pd.Series:
    """Startup + 2021 vet rows of a pre-split picks frame (see load_sheet)."""
    year = df["Year"].astype(str) if "Year" in df.columns else pd.Series("", index=df.index)
    return year.str.strip().str.lower().eq("startup") | year.str.contains("vet", case=False, na=False)


def all_sheets() -> Dict[str, pd.DataFrame]:
    """Every export sheet that exists, keyed by canonical name."""
    out: Dict[str, pd.DataFrame] = {}
    for name in SHEETS:
        if name == "picks":
            continue        # virtual — its two parts are already listed
        try:
            out[name] = load_sheet(name)
        except FileNotFoundError:
            continue
    return out


def numeric(df: pd.DataFrame, column: str) -> pd.Series:
    """One column parsed to float (unparseable -> NaN), index preserved."""
    return pd.Series([to_number(v) for v in df[column]], index=df.index, dtype="float64")


def clear_caches() -> None:
    """Drop every cached read (call after the exports/snapshot change on disk)."""
    _load_sheet_cached.cache_clear()
    _load_json_cached.cache_clear()
    _week_last_game_days.cache_clear()
    _players_cached.cache_clear()
    _season_meta_cached.cache_clear()
    _formula_index.cache_clear()
    _export_team_names.cache_clear()
    _season_eligibility_cached.cache_clear()
    _ever_rostered_cached.cache_clear()
    _unavailable_cached.cache_clear()


# ---------------------------------------------------------------------------
# Column search: "which sheet holds this concept?"
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ColumnHit:
    sheet: str
    column: str
    formula: str = ""
    notes: str = ""

    def __str__(self) -> str:  # pragma: no cover - display only
        tail = f"  — {self.notes}" if self.notes else ""
        return f"{self.sheet}.{self.column}{tail}"


# The data sheets a Formulas row can name; its Sheet field is free text that
# often lists several ('add_drops / trades', 'team_week / team_year (Luck); …').
_FORMULA_SHEETS = tuple(s for s in SHEETS if s not in ("picks", "formulas"))


def _formula_keys(stat: str, sheet_field: str) -> List[Tuple[str, str]]:
    """(sheet, column) pairs a Formulas row documents: every data sheet named in
    its Sheet field x every '/'-separated name in its Stat."""
    field = str(sheet_field or "")
    sheets = [s for s in _FORMULA_SHEETS if re.search(rf"(?<![\w]){re.escape(s)}(?![\w])", field)]
    names = [n.strip() for n in str(stat or "").split("/") if n.strip()]
    return [(s, n) for s in sheets for n in names]


@functools.lru_cache(maxsize=1)
def _formula_index(root: str) -> Dict[Tuple[str, str], Tuple[str, str]]:
    """{(sheet, column): (formula, notes)} from formulas.csv. A row whose Sheet
    names several sheets (or whose Stat lists several names) indexes under each;
    the first row to claim a key wins."""
    try:
        df = _load_sheet_cached("formulas", root)
    except FileNotFoundError:
        return {}
    out: Dict[Tuple[str, str], Tuple[str, str]] = {}
    for _, r in df.iterrows():
        for key in _formula_keys(r.get("Stat", ""), r.get("Sheet", "")):
            out.setdefault(key, (str(r.get("Formula", "")), str(r.get("Notes", ""))))
    return out


@dataclass(frozen=True)
class FormulaDoc:
    """One stat's definition, in words and as an equation over raw API data."""
    stat: str
    sheets: str
    english: str                      # the Formulas sheet's Formula
    notes: str
    math: str                         # the Equation column, in-cell definitions included
    glossary: Tuple[Tuple[str, str, str, str], ...]   # (block, symbol, meaning, definition) it relies on

    def text(self, with_glossary: bool = True) -> str:  # pragma: no cover - display only
        out = [f"{self.stat}  [{self.sheets}]", "", "In words:", f"  {self.english}"]
        if self.notes:
            out += ["", "Notes:", f"  {self.notes}"]
        out += ["", "As an equation (raw API variables only):", f"  {self.math}"]
        if with_glossary and self.glossary:
            out += ["", "Glossary symbols it uses:"]
            out += [f"  {sym} = {m} ({d})" if d.startswith("API field") else f"  {sym} = {d}"
                    for _b, sym, m, d in self.glossary]
        return "\n".join(out)


@functools.lru_cache(maxsize=1)
def _formula_modules():
    """src/formulas.py and src/formula_equations.py, loaded from the code (not
    exports/formulas.csv), so an answer reflects the current definitions even
    before the next build commits the sheet."""
    import importlib.util
    import sys
    src = repo_root() / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    mods = []
    for name in ("formula_equations", "formulas"):
        spec = importlib.util.spec_from_file_location(name, src / f"{name}.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules.setdefault(name, m)
        spec.loader.exec_module(m)
        mods.append(m)
    return tuple(mods)


def formula(column: str, sheet: Optional[str] = None) -> List[FormulaDoc]:
    """A stat's definition in words AND as an equation in raw API variables.

    `column` matches a documented column name (case-insensitive; a Formulas
    row's Stat may list several names separated by '/'); `sheet` narrows to one
    sheet. One FormulaDoc per matching Formulas row — a column documented
    separately on two sheets returns both. Raises KeyError with suggestions when
    nothing matches."""
    eqs, fm = _formula_modules()
    want = column.strip().lower()
    only = sheet_name(sheet) if sheet else None
    out: List[FormulaDoc] = []
    names_seen: List[str] = []
    for r in fm._ROWS:
        names = [n.strip() for n in r["Stat"].split("/") if n.strip()] + list(r.get("Columns") or [])
        names_seen += names
        if want not in {n.lower() for n in names}:
            continue
        if only and only not in {s for s, _n in _formula_keys(r["Stat"], r["Sheet"])}:
            continue
        key = (r["Stat"], r["Sheet"])
        out.append(FormulaDoc(stat=r["Stat"], sheets=r["Sheet"], english=r.get("Formula", ""),
                              notes=r.get("Notes", ""), math=eqs.expanded(key),
                              glossary=tuple((b, s, m, d) for b, s, m, d in eqs.glossary_for(key))))
    if not out:
        raise KeyError(f"no Formulas row documents {column!r}"
                       + (f" on {only}" if only else "") + _suggest(column, sorted(set(names_seen))))
    return out


def find_columns(pattern: str, sheets: Optional[Sequence[str]] = None,
                 search_notes: bool = True) -> List[ColumnHit]:
    """Every (sheet, column) whose name — or documented formula/notes — matches.

    `pattern` is a case-insensitive regex. This is the fast way in to a cold
    question: the twelve sheets carry ~1,300 columns between them, and the one
    that answers a question is rarely in the sheet you would guess.
    """
    rx = re.compile(pattern, re.IGNORECASE)
    names = [sheet_name(s) for s in sheets] if sheets else [s for s in SHEETS if s != "formulas"]
    formulas = _formula_index(str(repo_root()))
    hits: List[ColumnHit] = []
    for name in names:
        try:
            df = load_sheet(name)
        except FileNotFoundError:
            continue
        for col in df.columns:
            formula, notes = formulas.get((name, col), ("", ""))
            if rx.search(col) or (search_notes and (rx.search(formula) or rx.search(notes))):
                hits.append(ColumnHit(name, col, formula, notes))
    return hits


def column_catalog() -> Dict[str, List[str]]:
    """{sheet: [columns]} for every sheet — a grep-able inventory."""
    return {name: list(df.columns) for name, df in all_sheets().items()}


def describe_column(sheet: str, column: str) -> Dict[str, Any]:
    """Shape of one column: fill rate, range, extremes, and its documented formula."""
    name = sheet_name(sheet)
    df = load_sheet(name)
    if column not in df.columns:
        raise KeyError(f"{name} has no column {column!r}" + _suggest(column, df.columns))
    vals = numeric(df, column)
    entity = ENTITY_COL.get(name) or (df.columns[0] if len(df.columns) else "")
    formula, notes = _formula_index(str(repo_root())).get((name, column), ("", ""))
    out: Dict[str, Any] = {
        "sheet": name, "column": column, "rows": int(len(df)),
        "numeric_values": int(vals.notna().sum()),
        "blank_or_text": int(len(df) - vals.notna().sum()),
        "formula": formula, "notes": notes,
    }
    if vals.notna().any():
        out.update(min=float(vals.min()), max=float(vals.max()), mean=float(vals.mean()))
        if entity in df.columns:
            out["argmax"] = str(df.loc[vals.idxmax(), entity])
            out["argmin"] = str(df.loc[vals.idxmin(), entity])
    else:
        sample = [v for v in df[column] if str(v).strip()][:5]
        out["sample_values"] = sample
    return out


# ---------------------------------------------------------------------------
# Predicate filtering: "Year=2025", "Points>200", "Player~mahomes"
# ---------------------------------------------------------------------------
def _suggest(wanted: str, columns: Iterable[str]) -> str:
    """'; did you mean [...]?' — substring matches first, then close spellings."""
    cols = list(columns)
    near = [c for c in cols if str(wanted).lower() in c.lower()]
    near += [c for c in difflib.get_close_matches(str(wanted), cols, n=5, cutoff=0.6)
             if c not in near]
    return f"; did you mean {near[:5]}?" if near else ""


_OPS: Tuple[Tuple[str, Callable[[Any, Any], bool]], ...] = (
    (">=", operator.ge), ("<=", operator.le), ("!=", operator.ne),
    ("==", operator.eq), ("~", None), (">", operator.gt), ("<", operator.lt),
    ("=", operator.eq),
)


@dataclass(frozen=True)
class Predicate:
    column: str
    op: str
    value: str

    def matches(self, cell: Any) -> bool:
        text = "" if cell is None else str(cell).strip()
        if self.op == "~":
            return re.search(self.value, text, re.IGNORECASE) is not None
        want_num, got_num = to_number(self.value), to_number(text)
        fn = dict(_OPS)[self.op]
        if want_num is not None and got_num is not None:
            return bool(fn(got_num, want_num))
        if self.op in (">", ">=", "<", "<="):
            return False  # ordering a non-number against a number is never true
        # Equality on text: case-insensitive, and TRUE/True/1 all read as true.
        a, b = text.lower(), self.value.strip().lower()
        if a in ("true", "false") or b in ("true", "false"):
            a = {"1": "true", "0": "false"}.get(a, a)
            b = {"1": "true", "0": "false"}.get(b, b)
        return bool(fn(a, b))


def parse_predicate(expr: str) -> Predicate:
    """'Avg points >= 12.5' -> Predicate. Operators: = == != > >= < <= ~ (regex)."""
    for token, _ in _OPS:
        idx = expr.find(token)
        if idx > 0:
            return Predicate(expr[:idx].strip(), token, expr[idx + len(token):].strip())
    raise ValueError(f"cannot parse filter {expr!r} (expected e.g. \"Year=2025\")")


def filter_rows(df: pd.DataFrame, *filters: str) -> pd.DataFrame:
    """Rows matching every filter. Unknown column -> KeyError with near-misses."""
    out = df
    for expr in filters:
        if not expr:
            continue
        pred = parse_predicate(expr)
        if pred.column not in out.columns:
            raise KeyError(f"no column {pred.column!r}" + _suggest(pred.column, out.columns))
        out = out[[pred.matches(v) for v in out[pred.column]]]
    return out


def rows(sheet: str, *filters: str) -> pd.DataFrame:
    """Filtered rows of one sheet: rows('player_year', 'Year=2025', 'Points>250')."""
    return filter_rows(load_sheet(sheet), *filters)


def top(sheet: str, column: str, *filters: str, n: int = 10,
        ascending: bool = False, columns: Optional[Sequence[str]] = None) -> pd.DataFrame:
    """Leaderboard for one column, blanks dropped, with the row's identifying keys."""
    name = sheet_name(sheet)
    df = filter_rows(load_sheet(name), *filters)
    if column not in df.columns:
        raise KeyError(f"{name} has no column {column!r}")
    vals = numeric(df, column)
    df = df.assign(**{"_value": vals}).dropna(subset=["_value"])
    df = df.sort_values("_value", ascending=ascending)
    keys = [c for c in (ENTITY_COL.get(name), "Year", "Week Name", "Week", "Team", "Season")
            if c and c in df.columns]
    keep = list(dict.fromkeys(list(columns) if columns else keys + [column]))
    return df.head(n)[keep].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Over-inclusive sweeps: rank on EVERY column, not a curated few
# ---------------------------------------------------------------------------
# The house rule for the audits and the weekly digest is to auto-discover every
# numeric column and report movement on all of them, rather than hand-pick the
# "interesting" stats — a curated list is exactly how a real finding gets
# filtered out before anyone sees it. These helpers apply the same rule to an
# ad-hoc question: point them at a row (or a filtered subset) and they report
# every column where it lands near either end of the board.
@dataclass(frozen=True)
class RankHit:
    """One row's standing on one column."""
    sheet: str
    label: str
    column: str
    value: float
    rank_high: int          # 1 = highest value on the board
    rank_low: int           # 1 = lowest
    out_of: int
    end: str                # "high" | "low" | "both" (a board of one)
    volatile: bool = False  # build-volatile column — flagged, never dropped

    @property
    def rank(self) -> int:
        return self.rank_high if self.end != "low" else self.rank_low

    def describe(self) -> str:
        mark = "  [build-volatile]" if self.volatile else ""
        side = "highest" if self.end != "low" else "lowest"
        # Rank 1 reads "highest", not "1st-highest" — same as the digest.
        place = side if self.rank == 1 else f"{_ordinal(self.rank)}-{side}"
        return (f"{self.label}: {place} {self.column} "
                f"({_fmt_value(self.value)} of {self.out_of}){mark}")


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= (n % 100) <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _fmt_value(v: float) -> str:
    return f"{int(round(v)):,}" if abs(v - round(v)) < 1e-9 else f"{v:,.2f}"


def rankable_columns(sheet: str) -> List[str]:
    """Every column of a sheet that ranks — discovered, not curated.

    Delegates to the digest's own discovery so an inquiry and the weekly email
    consider the same set of stats (plus the "now" columns, which the email leaves out). Record strings ("34-20"), result
    labels ("Champion") and name columns fail numeric parsing and drop out on
    their own, with no exclusion list to maintain.
    """
    from lotg_support.digest import discover_numeric_columns

    name = sheet_name(sheet)
    df = load_sheet(name)
    return discover_numeric_columns(df, ENTITY_COL.get(name, ""), include_now=True)


def row_label(sheet: str, row: pd.Series) -> str:
    """Human-readable identity for a row ('Josh Allen 2025', 'shmuel256 Week 6 2025')."""
    name = sheet_name(sheet)
    parts = [str(row[c]) for c in (ENTITY_COL.get(name), "Team", "Year", "Week Name")
             if c and c in row.index and str(row[c]).strip()]
    return " ".join(dict.fromkeys(parts)) or f"row {row.name}"


def sweep(sheet: str, *filters: str, window: int = 5, within: Sequence[str] = (),
          columns: Optional[Sequence[str]] = None,
          include_volatile: bool = True) -> List[RankHit]:
    """Every column where the filtered row(s) land within `window` of either end.

    `filters` pick the row(s) you are asking about; `within` narrows the board
    they are ranked against (e.g. rank a 2025 row against 2025 only). Returns
    hits sorted best-first, and *flags* build-volatile columns rather than
    hiding them — classify them in the write-up, per the over-inclusive rule.

        sweep("player_year", "Player~^Josh Allen$", "Year=2025")
        sweep("team_year", "Team=shmuel256", "Year=2025", within=["Year=2025"])
    """
    name = sheet_name(sheet)
    board = filter_rows(load_sheet(name), *within)
    subject = filter_rows(board if within else load_sheet(name), *filters)
    if subject.empty:
        return []
    cols = list(columns) if columns else rankable_columns(name)
    hits: List[RankHit] = []
    for col in cols:
        if col not in board.columns:
            continue
        volatile = _is_volatile(col)
        if volatile and not include_volatile:
            continue
        values = numeric(board, col).dropna()
        if len(values) < 2:
            continue
        ordered = values.sort_values(ascending=False)
        rank_of = {idx: i + 1 for i, idx in enumerate(ordered.index)}
        total = len(ordered)
        for idx in subject.index:
            if idx not in rank_of:
                continue
            high = rank_of[idx]
            low = total - high + 1
            if min(high, low) > window:
                continue
            hits.append(RankHit(
                sheet=name, label=row_label(name, board.loc[idx]), column=col,
                value=float(values.loc[idx]), rank_high=high, rank_low=low,
                out_of=total, end="high" if high <= low else "low", volatile=volatile))
    hits.sort(key=lambda h: (h.rank, h.column))
    return hits


def extremes(sheet: str, *within: str, n: int = 1,
             columns: Optional[Sequence[str]] = None,
             include_volatile: bool = True) -> List[RankHit]:
    """Both ends of EVERY rankable column — "what stands out here at all?".

        extremes("team_year", "Year=2025")     # every 2025 team record, high and low
    """
    name = sheet_name(sheet)
    board = filter_rows(load_sheet(name), *within)
    cols = list(columns) if columns else rankable_columns(name)
    hits: List[RankHit] = []
    for col in cols:
        if col not in board.columns:
            continue
        volatile = _is_volatile(col)
        if volatile and not include_volatile:
            continue
        values = numeric(board, col).dropna()
        if len(values) < 2:
            continue
        ordered = values.sort_values(ascending=False)
        total = len(ordered)
        for pos, idx in enumerate(list(ordered.index[:n]) + list(ordered.index[-n:])):
            high = list(ordered.index).index(idx) + 1
            hits.append(RankHit(
                sheet=name, label=row_label(name, board.loc[idx]), column=col,
                value=float(values.loc[idx]), rank_high=high, rank_low=total - high + 1,
                out_of=total, end="high" if pos < n else "low", volatile=volatile))
    return hits


def _is_volatile(column: str) -> bool:
    from lotg_support.volatile_columns import is_volatile_column

    return bool(is_volatile_column(column))


# ---------------------------------------------------------------------------
# Layer 2: season metadata (playoff shape + starting-lineup template)
# ---------------------------------------------------------------------------
# The league's home-field rule: the higher seed in each semifinal gets +5 points,
# in the playoff-start week only. src/lotg.py bakes this into team_week's PF, so
# any replay that wants to match the build must add it too.
SEMIFINAL_HOME_BONUS = 5.0

# Sleeper's sentinel for a starting slot left unfilled.
EMPTY_SLOT = "0"

_FLEX_POOL: Dict[str, Tuple[str, ...]] = {
    "QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",), "K": ("K",),
    "DEF": ("DEF",), "FLEX": ("RB", "WR", "TE"), "WRRB_FLEX": ("RB", "WR"),
    "REC_FLEX": ("WR", "TE"), "SUPER_FLEX": ("QB", "RB", "WR", "TE"),
}


@dataclass(frozen=True)
class SeasonMeta:
    """Everything about a season's shape, read from its own league.json."""
    year: int
    has_snapshot: bool
    playoff_teams: int = 4
    playoff_week_start: int = 16
    starting_slots: Tuple[Tuple[str, ...], ...] = ()
    roster_positions: Tuple[str, ...] = ()
    status: str = ""

    @property
    def regular_season_weeks(self) -> int:
        return self.playoff_week_start - 1

    @property
    def playoff_weeks(self) -> Tuple[int, ...]:
        """Playoff weeks with data in the snapshot (2026+ finals run two weeks)."""
        return tuple(range(self.playoff_week_start, self.last_week + 1))

    @property
    def last_week(self) -> int:
        # 2021-2025: semis (16) + final (17). 2026 moved the start to 15 and made
        # the final a two-week round, which still ends at 17.
        return 17

    @property
    def is_complete(self) -> bool:
        """True once the season is over (Sleeper's own league status).

        Guards and regression tests only assert against completed seasons: a
        season still being played has weeks in the snapshot that the build has
        not written to `exports/` yet, and comparing the two mid-week would
        compare a partial week against nothing.
        """
        # "post_season" is Sleeper's playoffs-in-progress status, not a
        # finished season: counting it put a half-played 2026 bracket (and its
        # missing champion) in front of every completed-season guard.
        return str(self.status).lower() == "complete"

    @property
    def semifinal_week(self) -> int:
        """The playoff-start week: semifinals, and the only week the +5 lands in."""
        return self.playoff_week_start

    @property
    def finals_weeks(self) -> Tuple[int, ...]:
        """Weeks the final is played over — one before 2026, two from 2026 on."""
        return tuple(range(self.playoff_week_start + 1, self.last_week + 1))

    @property
    def lineup_size(self) -> int:
        return len(self.starting_slots)


@functools.lru_cache(maxsize=None)
def _season_meta_cached(year: int, root: str) -> SeasonMeta:
    path = Path(root) / "exports" / "snapshot" / f"season_{year}" / "league.json"
    if not path.exists():
        # 2020 and earlier: exports exist (ESPN backfill) but no Sleeper snapshot.
        return SeasonMeta(year=year, has_snapshot=False, playoff_week_start=15 if year <= 2020 else 16)
    blob = json.loads(path.read_text())
    settings = blob.get("settings") or {}
    positions = tuple(blob.get("roster_positions") or ())
    slots = tuple(_FLEX_POOL.get(p, (p,)) for p in positions if p not in ("BN", "IR", "TAXI"))
    return SeasonMeta(
        year=year,
        has_snapshot=True,
        playoff_teams=int(settings.get("playoff_teams") or 4),
        playoff_week_start=int(settings.get("playoff_week_start") or 16),
        starting_slots=slots,
        roster_positions=positions,
        status=str(blob.get("status") or ""),
    )


def season_meta(year: int) -> SeasonMeta:
    """Playoff structure + starting-lineup template for one season."""
    return _season_meta_cached(int(year), str(repo_root()))


def completed_seasons() -> List[int]:
    """Snapshot seasons that have finished — what the guards assert against."""
    return [y for y in snapshot_seasons() if season_meta(y).is_complete]


def snapshot_seasons() -> List[int]:
    """Seasons with a Sleeper snapshot (i.e. replayable). 2020 is not one of them."""
    base = snapshot_dir()
    if not base.exists():
        return []
    out = []
    for child in base.glob("season_*"):
        if (child / "league.json").exists():
            try:
                out.append(int(child.name.split("_")[1]))
            except (IndexError, ValueError):
                continue
    return sorted(out)


def export_seasons() -> List[int]:
    """Seasons present in the built exports (includes 2020's ESPN backfill)."""
    df = load_sheet("team_week")
    return sorted({int(v) for v in numeric(df, "Year").dropna()})


# ---------------------------------------------------------------------------
# Layer 3: the Sleeper snapshot
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=None)
def _load_json_cached(rel: str, root: str) -> Any:
    path = Path(root) / rel
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")
    return json.loads(path.read_text())


def _snap(rel: str) -> Any:
    return _load_json_cached(str(Path("exports") / "snapshot" / rel), str(repo_root()))


@dataclass(frozen=True)
class PlayerMeta:
    player_id: str
    name: str
    position: str
    nfl_team: str = ""


def _normalize(name: str) -> str:
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower())


class AmbiguousPlayer(KeyError):
    """Raised when a name matches several players — the candidates are listed."""


_STARTABLE = ("QB", "RB", "WR", "TE", "K", "DEF")


@functools.lru_cache(maxsize=1)
def _ever_rostered_cached(root: str) -> frozenset:
    out: Set[str] = set()
    for year in snapshot_seasons():
        try:
            for roster in _snap(f"season_{year}/rosters.json"):
                out.update(str(p) for p in (roster.get("players") or ()))
        except FileNotFoundError:
            continue
    return frozenset(out)


def ever_rostered() -> frozenset:
    """Every player id on any roster in any snapshot season."""
    return _ever_rostered_cached(str(repo_root()))


class Players:
    """The Sleeper player dictionary, indexed for lookup by id or by name."""

    def __init__(self, blob: Dict[str, dict]):
        self._by_id: Dict[str, PlayerMeta] = {}
        self._by_norm: Dict[str, List[str]] = {}
        # The build does not read this dictionary raw — `external.FANTASY_POSITION_PINS`
        # overrides a fantasy position upstream has relabelled, on the NFLverse
        # files and on the Sleeper map the build holds in memory. The pin is
        # never written back into the committed snapshot (deliberately: it stays
        # a faithful copy of what Sleeper published), so a reader that takes the
        # raw JSON disagrees with the exports it is being compared against.
        #
        # That is not hypothetical either. `replay.check_max_pf` builds its
        # ceiling from `players().positions()`; with Travis Hunter still reading
        # DB here it left him out of the optimal lineup and computed 167.14 for
        # Oliverwkw 2025 week 1, against the 168.04 the build had written with
        # him in it — four failing guards (three in test_draft_capital, one in
        # test_replay) for a disagreement about one label.
        #
        # Applied here, at the one place the dictionary is turned into metadata,
        # so every consumer of this layer sees what the build saw.
        # Keyed by gsis_id, like the registry. Sleeper's own gsis_id is null for
        # a slice of players — Travis Hunter, the player the registry exists for,
        # is one of them — so the committed DynastyProcess map is consulted
        # behind it, the same chain the build's enrichment uses.
        pins = {}
        if _POSITION_PINS:
            bridge = _sleeper_to_gsis()
            for pid, rec in blob.items():
                gsis = str(((rec or {}).get("gsis_id") or "")).strip() or bridge.get(str(pid), "")
                want = _POSITION_PINS.get(gsis)
                if want:
                    pins[str(pid)] = want.upper()
        for pid, rec in blob.items():
            rec = rec or {}
            name = rec.get("full_name") or " ".join(
                x for x in (rec.get("first_name"), rec.get("last_name")) if x) or str(pid)
            position = pins.get(str(pid)) or (rec.get("position") or "").upper()
            meta = PlayerMeta(str(pid), name, position, rec.get("team") or "")
            self._by_id[str(pid)] = meta
            self._by_norm.setdefault(_normalize(name), []).append(str(pid))

    def meta(self, player_id: str) -> PlayerMeta:
        return self._by_id.get(str(player_id), PlayerMeta(str(player_id), str(player_id), ""))

    def name(self, player_id: str) -> str:
        return self.meta(player_id).name

    def position(self, player_id: str) -> str:
        return self.meta(player_id).position

    def positions(self) -> Dict[str, str]:
        """{player_id: position} for the whole dictionary (what lineup code wants)."""
        return {pid: m.position for pid, m in self._by_id.items()}

    def names(self) -> Dict[str, str]:
        return {pid: m.name for pid, m in self._by_id.items()}

    def resolve(self, who: str) -> str:
        """Player id from an id, an exact name, or an unambiguous partial name.

        Raises AmbiguousPlayer listing the candidates rather than guessing —
        picking silently is how a counterfactual ends up replaying the wrong
        player for seventeen weeks.
        """
        key = str(who).strip()
        if key in self._by_id:
            return key
        needle = _normalize(key)
        exact = self._by_norm.get(needle, [])
        partial = [] if exact else [
            pid for norm, ids in self._by_norm.items() if needle and needle in norm for pid in ids]
        candidates = exact or partial
        if not candidates:
            raise KeyError(f"no player matches {who!r}")
        # Narrow by relevance before giving up: a startable position first
        # ("Lamar Jackson" is also a cornerback), then whoever was actually on a
        # roster in this league. Only a tie that survives both is ambiguous.
        for narrower in (lambda p: self.meta(p).position in _STARTABLE,
                         lambda p: p in ever_rostered()):
            if len(candidates) > 1:
                narrowed = [p for p in candidates if narrower(p)]
                if narrowed:
                    candidates = narrowed
        if len(candidates) == 1:
            return candidates[0]
        raise AmbiguousPlayer(
            f"{who!r} matches {len(candidates)} players: "
            + ", ".join(f"{self.meta(p).name} [{p}] {self.meta(p).position}"
                        for p in sorted(candidates)[:12])
            + " — pass the id instead")


@functools.lru_cache(maxsize=None)
def _sleeper_to_gsis_cached(root: str) -> Dict[str, str]:
    """sleeper_id -> gsis_id from the committed DynastyProcess map.

    Only the position pins need it, so a missing or unreadable file is an empty
    bridge rather than an error: the pins then apply to whoever Sleeper does
    carry a gsis_id for, and everyone else reads exactly what Sleeper published.
    """
    path = Path(root) / "exports" / "snapshot" / "dynastyprocess_playerids.csv"
    if not path.exists():
        return {}
    try:
        df = pd.read_csv(path, low_memory=False, usecols=["sleeper_id", "gsis_id"])
    except Exception:
        return {}
    out: Dict[str, str] = {}
    for sid, gsis in zip(df["sleeper_id"], df["gsis_id"]):
        s = str(sid).strip()
        if s.endswith(".0"):
            s = s[:-2]
        g = str(gsis).strip()
        if s and g and s.lower() != "nan" and g.lower() != "nan":
            out[s] = g
    return out


def _sleeper_to_gsis() -> Dict[str, str]:
    return _sleeper_to_gsis_cached(str(repo_root()))


@functools.lru_cache(maxsize=None)
def _players_cached(root: str) -> Players:
    return Players(_load_json_cached("exports/snapshot/sleeper_players_nfl.json", root))


def players() -> Players:
    """The (cached) player dictionary."""
    return _players_cached(str(repo_root()))


@functools.lru_cache(maxsize=1)
def _export_team_names(root: str) -> Tuple[str, ...]:
    try:
        df = _load_sheet_cached("team_week", root)
    except FileNotFoundError:
        return ()
    return tuple(sorted({str(t) for t in df["Team"] if str(t).strip()}))


def canonical_team(name: str) -> str:
    """A team name spelled the way the exports spell it.

    Sleeper's display name and the built sheets can disagree on case
    ("Shmuel256" vs "shmuel256"), which silently breaks a join between a
    snapshot-derived result and `team_week.csv`. Unknown names pass through.
    """
    for known in _export_team_names(str(repo_root())):
        if known.lower() == str(name).strip().lower():
            return known
    return str(name)


def teams(year: int) -> Dict[int, str]:
    """{roster_id: team name}, spelled as the exports spell it (see canonical_team)."""
    users = {u["user_id"]: (u.get("display_name") or u.get("username") or u["user_id"])
             for u in _snap(f"season_{int(year)}/users.json")}
    return {r["roster_id"]: canonical_team(users.get(r.get("owner_id"), f"Roster {r['roster_id']}"))
            for r in _snap(f"season_{int(year)}/rosters.json")}


def roster_id(year: int, team: str) -> int:
    """Roster id for a team name (case-insensitive; accepts a numeric id as-is)."""
    if str(team).isdigit():
        return int(team)
    table = teams(year)
    for rid, name in table.items():
        if str(name).lower() == str(team).strip().lower():
            return rid
    near = [n for n in table.values() if str(team).lower() in str(n).lower()]
    if len(near) == 1:
        return roster_id(year, near[0])
    raise KeyError(f"no {year} team named {team!r}; have {sorted(table.values())}")


@dataclass(frozen=True)
class WeekRow:
    """One roster's week, straight from Sleeper (points are RAW — see module docstring)."""
    roster_id: int
    matchup_id: Optional[int]
    points: float
    starters: Tuple[str, ...]
    players: Tuple[str, ...]
    players_points: Dict[str, float] = field(default_factory=dict)

    @property
    def bench(self) -> Tuple[str, ...]:
        started = set(self.starters)
        return tuple(p for p in self.players if p not in started)


def schedule() -> pd.DataFrame:
    """The nflverse schedule the build caches (`.cache/nfldata_games.csv`), or an
    empty frame without it. Feed it to `lotg_support.gametime.load_schedule`."""
    from lotg_support.gametime import restore_struck_games
    path = repo_root() / ".cache" / "nfldata_games.csv"
    return restore_struck_games(pd.read_csv(path, low_memory=False)) if path.exists() else pd.DataFrame()


@functools.lru_cache(maxsize=None)
def _week_last_game_days(root: str) -> Dict[Tuple[int, int], str]:
    """(season, week) -> the day of its last regular-season game, from the
    schedule the build caches (the build's `_last_game_date`); {} without it."""
    path = Path(root) / ".cache" / "nfldata_games.csv"
    if not path.exists():
        return {}
    from lotg_support.gametime import restore_struck_games
    games = restore_struck_games(pd.read_csv(path, usecols=["season", "week", "game_type", "gameday",
                                                            "home_team", "away_team"], low_memory=False))
    games = games[games["game_type"].astype(str).str.upper() == "REG"].dropna(subset=["gameday"])
    games = games.assign(day=games["gameday"].astype(str).str[:10])
    return {(int(s), int(w)): str(d) for (s, w), d in games.groupby(["season", "week"])["day"].max().items()}


def week(year: int, wk: int, raw: bool = False) -> Dict[int, WeekRow]:
    """{roster_id: WeekRow} for one week of one season.

    Corrected for Sleeper's late listings, as the build is (see
    `lotg_support.late_listing`): a move completed after the week's last game
    is taken back off it. `raw=True` returns Sleeper's rows untouched."""
    raw_rows = _snap(f"season_{int(year)}/weeks/week_{int(wk):02d}/matchups.json")
    if not raw and int(year) >= 2021:
        end = _week_last_game_days(str(repo_root())).get((int(year), int(wk)))
        if end:
            try:
                tx = _snap(f"season_{int(year)}/weeks/week_{int(wk):02d}/transactions.json")
            except FileNotFoundError:
                tx = []
            raw_rows, _ = undo_late_listings(raw_rows, tx, end)
    out: Dict[int, WeekRow] = {}
    for row in raw_rows:
        out[row["roster_id"]] = WeekRow(
            roster_id=row["roster_id"],
            matchup_id=row.get("matchup_id"),
            points=float(row.get("points") or 0.0),
            starters=tuple(str(p) for p in (row.get("starters") or ())),
            players=tuple(str(p) for p in (row.get("players") or ())),
            players_points={str(k): float(v or 0.0)
                            for k, v in (row.get("players_points") or {}).items()},
        )
    return out


def finalized_week(year: int) -> Optional[int]:
    """The last week of `year` the committed build finalized: its team_week
    rows (0 = none yet). None when there are no exports to say.

    The build finalizes a week only after the Tuesday after its Monday night
    game (`_week_is_complete` in src/lotg.py). Sleeper points go live DURING
    games, so "has points" alone also catches the week in progress from
    Thursday night on."""
    return _finalized_week_cached(int(year), str(repo_root()))


@functools.lru_cache(maxsize=None)
def _finalized_week_cached(year: int, root: str) -> Optional[int]:
    try:
        tw = _load_sheet_cached("team_week", root)
    except FileNotFoundError:
        return None
    if "Year" not in tw.columns or "Week" not in tw.columns:
        return None
    wk = pd.to_numeric(tw.loc[pd.to_numeric(tw["Year"], errors="coerce") == year, "Week"], errors="coerce")
    return int(wk.max()) if wk.notna().any() else 0


def played_weeks(year: int, include_in_progress: bool = False) -> List[int]:
    """Weeks of a season that have FINAL scores: weeks with points (an unplayed
    week is all zeros), up to the last week the committed build finalized —
    never the week in progress (`finalized_week`). `include_in_progress=True`
    adds the week whose games have started: "has the season begun?", not
    "which results are in"."""
    meta = season_meta(year)
    if not meta.has_snapshot:
        return []
    done = None if include_in_progress else finalized_week(year)
    last = meta.last_week if done is None else min(meta.last_week, done)
    out = []
    for wk in range(1, last + 1):
        try:
            rows = week(year, wk)
        except FileNotFoundError:
            continue
        if any(r.points for r in rows.values()):
            out.append(wk)
    return out


def player_points(year: int, wk: int) -> Dict[str, float]:
    """{player_id: points} for everyone rostered that week (starters and bench)."""
    out: Dict[str, float] = {}
    for row in week(year, wk).values():
        for pid, val in row.players_points.items():
            out[pid] = float(val or 0.0)
    return out


def pairings(year: int, wk: int) -> List[Tuple[int, int]]:
    """[(roster_id, roster_id)] head-to-heads for a week, from Sleeper matchup ids."""
    groups: Dict[Any, List[int]] = {}
    for rid, row in week(year, wk).items():
        groups.setdefault(row.matchup_id, []).append(rid)
    return [tuple(sorted(sides)) for sides in groups.values() if len(sides) == 2]


@functools.lru_cache(maxsize=None)
def _season_eligibility_cached(year: int, root: str) -> Dict[str, frozenset]:
    meta = season_meta(year)
    learned: Dict[str, Set[str]] = {}
    for wk in played_weeks(year):
        for row in week(year, wk).values():
            for idx, pid in enumerate(row.starters):
                if pid == EMPTY_SLOT or idx >= len(meta.starting_slots):
                    continue
                slot = meta.starting_slots[idx]
                if len(slot) == 1:  # a strict slot proves eligibility; a flex proves nothing
                    learned.setdefault(pid, set()).add(slot[0])
    out: Dict[str, frozenset] = {}
    for pid, pos in players().positions().items():
        elig = set(learned.pop(pid, set()))
        if pos:
            elig.add(pos)
        if elig:
            out[pid] = frozenset(elig)
    for pid, elig in learned.items():  # rostered but absent from the dictionary
        out[pid] = frozenset(elig)
    return out


def season_eligibility(year: int) -> Dict[str, frozenset]:
    """{player_id: positions he could start at} for one season.

    The Sleeper player dictionary holds only a player's *current* position, so
    it drifts: Cordarrelle Patterson is listed RB today but filled a strict WR
    slot in 2021, which makes three of that season's real lineups look illegal.
    Eligibility is therefore the current position PLUS every strict slot the
    player was actually fielded in that season — observed, not guessed. Flex
    slots teach nothing and are ignored.

    Note this is for *legality*. `Max PF` in the exports is computed by the
    build from current positions plus the per-season listings in
    `position_pins.MAX_PF_POSITION_PINS` (call `lineup.compute_optimal_lineup`
    with `week=` to match the built column exactly).
    """
    return _season_eligibility_cached(int(year), str(repo_root()))


@functools.lru_cache(maxsize=None)
def _unavailable_cached(year: int, root: str) -> frozenset:
    return frozenset(_unavailable(year))


def unavailable(year: int) -> Set[Tuple[str, int]]:
    """{(player_id, week)} the build flags as on bye / injured / suspended.

    Read from `player_week.csv` (the build's own judgement) and mapped back to
    player ids by name, so a counterfactual lineup never starts someone who was
    never going to take the field.
    """
    return set(_unavailable_cached(int(year), str(repo_root())))


def _unavailable(year: int) -> Set[Tuple[str, int]]:
    weeks_by_name: Dict[str, Set[int]] = {}
    df = load_sheet("player_week")
    year_s, week_s = numeric(df, "Year"), numeric(df, "Week")
    flags = [c for c in ("Bye?", "Injury?", "Suspension?") if c in df.columns]
    if "Player ID" in df.columns:
        # Keyed by the exported Sleeper id: no trip through names (renames,
        # namesakes). Exports from before the id column take the name path.
        from lotg_support.player_ids import clean_id
        out: Set[Tuple[str, int]] = set()
        for idx, pid in enumerate(df["Player ID"]):
            pid = clean_id(pid)
            if not pid or year_s.iloc[idx] != year:
                continue
            if any(str(df[c].iloc[idx]).strip().lower() in ("true", "1", "yes") for c in flags):
                wk = week_s.iloc[idx]
                if pd.notna(wk):
                    out.add((pid, int(wk)))
        return out
    for idx, name in enumerate(df["Player"]):
        if year_s.iloc[idx] != year:
            continue
        if any(str(df[c].iloc[idx]).strip().lower() in ("true", "1", "yes") for c in flags):
            wk = week_s.iloc[idx]
            if pd.notna(wk):
                weeks_by_name.setdefault(str(name), set()).add(int(wk))
    if not weeks_by_name:
        return set()
    pl = players()
    return {(pid, wk) for pid, name in pl.names().items() for wk in weeks_by_name.get(name, ())}


# ---------------------------------------------------------------------------
# Transactions and trades
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Trade:
    """A completed trade with both sides already resolved to names."""
    season: int
    date: str
    transaction_id: str
    roster_ids: Tuple[int, ...]
    received: Dict[int, Tuple[str, ...]]          # roster_id -> player ids gained
    faab: Dict[int, float] = field(default_factory=dict)   # roster_id -> net FAAB
    picks: Tuple[dict, ...] = ()
    sent_by: Dict[str, int] = field(default_factory=dict)  # player id -> roster that gave him up

    def team(self, rid: int, year: Optional[int] = None) -> str:
        return teams(year or self.season).get(rid, f"Roster {rid}")

    def describe(self) -> str:
        pl = players()
        parts = []
        for rid in self.roster_ids:
            got = ", ".join(pl.name(p) for p in self.received.get(rid, ())) or "—"
            cash = self.faab.get(rid, 0.0)
            if cash:
                got += f", ${cash:+.0f} FAAB"
            picks = [f"{p.get('season')} r{p.get('round')}" for p in self.picks
                     if p.get("owner_id") == rid]
            if picks:
                got += ", " + ", ".join(picks)
            parts.append(f"{self.team(rid)} gets {got}")
        return f"[{self.date}] " + "; ".join(parts)


def raw_transactions(year: int, wk: Optional[int] = None) -> List[dict]:
    """Raw Sleeper transaction records. Offseason deals live in week_01."""
    meta = season_meta(year)
    weeks = [wk] if wk else range(1, meta.last_week + 1)
    out: List[dict] = []
    for w in weeks:
        try:
            out.extend(_snap(f"season_{int(year)}/weeks/week_{int(w):02d}/transactions.json"))
        except FileNotFoundError:
            continue
    return out


def _txn_date(txn: dict) -> str:
    stamp = txn.get("status_updated") or txn.get("created")
    if not stamp:
        return ""
    return datetime.fromtimestamp(int(stamp) / 1000, tz=timezone.utc).date().isoformat()


def trades(season: Optional[int] = None, player: Optional[str] = None,
           date: Optional[str] = None) -> List[Trade]:
    """Completed trades, optionally narrowed to a season / a player / a date.

    `player` accepts an id or a name (resolved through Players.resolve, so a
    partial name is fine as long as it is unambiguous).
    """
    pid = players().resolve(player) if player else None
    seasons = [int(season)] if season else snapshot_seasons()
    out: List[Trade] = []
    for yr in seasons:
        for txn in raw_transactions(yr):
            if txn.get("type") != "trade" or txn.get("status") != "complete":
                continue
            adds = {str(k): int(v) for k, v in (txn.get("adds") or {}).items()}
            if pid and pid not in adds and pid not in {str(k) for k in (txn.get("drops") or {})}:
                continue
            when = _txn_date(txn)
            if date and when != date:
                continue
            received: Dict[int, List[str]] = {}
            for player_id, rid in adds.items():
                received.setdefault(int(rid), []).append(player_id)
            cash: Dict[int, float] = {}
            for move in (txn.get("waiver_budget") or ()):
                cash[int(move["receiver"])] = cash.get(int(move["receiver"]), 0.0) + float(move["amount"])
                cash[int(move["sender"])] = cash.get(int(move["sender"]), 0.0) - float(move["amount"])
            out.append(Trade(
                season=yr, date=when, transaction_id=str(txn.get("transaction_id") or ""),
                roster_ids=tuple(int(r) for r in (txn.get("roster_ids") or ())),
                received={k: tuple(v) for k, v in received.items()},
                faab=cash, picks=tuple(txn.get("draft_picks") or ()),
                sent_by={str(k): int(v) for k, v in (txn.get("drops") or {}).items()},
            ))
    out.sort(key=lambda t: (t.season, t.date))
    return out


def transactions_for(player: str, season: Optional[int] = None) -> List[dict]:
    """Every completed transaction (add/drop/waiver/trade) touching one player."""
    pid = players().resolve(player)
    seasons = [int(season)] if season else snapshot_seasons()
    out: List[dict] = []
    for yr in seasons:
        for txn in raw_transactions(yr):
            if txn.get("status") != "complete":
                continue
            touched = {str(k) for k in (txn.get("adds") or {})} | {str(k) for k in (txn.get("drops") or {})}
            if pid in touched:
                out.append({**txn, "_season": yr, "_date": _txn_date(txn)})
    out.sort(key=lambda t: (t["_season"], t["_date"]))
    return out


def drafts(year: int) -> List[dict]:
    """Draft picks for a season, from the committed raw capture."""
    path = Path("exports") / "raw" / f"drafts_{int(year)}.json"
    return _load_json_cached(str(path), str(repo_root()))


# ---------------------------------------------------------------------------
# Convenience dossiers — the shape most inquiries start from
# ---------------------------------------------------------------------------
def player_dossier(name: str) -> Dict[str, Any]:
    """Everything the exports know about one player, in one call."""
    label = name
    try:
        label = players().name(players().resolve(name))
    except (KeyError, FileNotFoundError):
        pass
    matcher = f"^{re.escape(label)}$"
    return {
        "player": label,
        "all_time": rows("player_all_time", f"Player~{matcher}"),
        "by_year": rows("player_year", f"Player~{matcher}"),
        "by_week": rows("player_week", f"Player~{matcher}"),
        "added": rows("add_drops", f"Player Added~{matcher}"),
        "dropped": rows("add_drops", f"Player Dropped~{matcher}"),
        "drafted": rows("picks", f"Player Picked~{matcher}"),
    }


def team_dossier(team: str) -> Dict[str, Any]:
    """Everything the exports know about one team."""
    matcher = f"^{re.escape(team)}$"
    return {
        "team": team,
        "all_time": rows("team_all_time", f"Team~{matcher}"),
        "by_year": rows("team_year", f"Team~{matcher}"),
        "by_week": rows("team_week", f"Team~{matcher}"),
        "trades": rows("trades", f"Team~{matcher}"),
        "transactions": rows("add_drops", f"Team~{matcher}"),
    }


def season_dossier(year: int) -> Dict[str, Any]:
    """One season: league row, team-year table, and the playoff bracket as built."""
    return {
        "year": int(year),
        "league": rows("league_year", f"Year={year}"),
        "teams": rows("team_year", f"Year={year}"),
        "weeks": rows("league_week", f"Year={year}"),
        "bracket": rows("team_week", f"Year={year}", "Week Name~final|semi|place|toilet"),
        "meta": season_meta(year),
    }
