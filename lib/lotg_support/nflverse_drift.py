"""What NFLverse changed underneath us between two builds.

NFLverse back-corrects completed seasons. A 2025 own-fumble recovery yard was
revised in July 2026 and moved a player's full-season points by 0.1; a routine
week brings a few hundred such touch-ups across first downs, fumble yardage and
position labels. Those are upstream data corrections, not our build failing to
reproduce — so the weekly health email must not report them as dataset
breakages. It should say what NFLverse changed and move on.

This module answers that by diffing the NFLverse cache files themselves:
`.cache/nflverse_*.csv` as the audit job starts (the Tuesday build's own cache,
restored read-only and snapshotted before the rebuild) against the freshly
downloaded ones (the audit build sets LOTG_REFRESH_EXTERNAL=1, so every season
re-downloads). The result carries both a human summary — "NFLverse made N
changes" — and the (player, season, week) coordinates of the revisions, which
`audit_weekly` uses to attribute its own Part 1 diffs.

`baseline_age` dates that BEFORE side and the summary leads with it, because the
number is only readable next to the window it covers. This used to baseline on
the hand-committed `.cache`, which nothing refreshed: on 2026-09-02 it reported
"25,045 values" over a 65-day vintage gap in a section headed "since the
committed exports were built", and the same 157 of our rows were attributed to
it week after week.

Significance. Ordinary stat touch-ups are noise and stay informational. A
change is escalated to a real flag when it is STRUCTURAL (rows or columns
appearing / disappearing, a file that vanished) or when it moved more of our
own exports than `MAX_ATTRIBUTED_ROWS` — at which point "upstream corrected
some data" is no longer an adequate description of what happened.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

from .external import read_cached_csv

# Candidate primary keys, most specific first. NFLverse files disagree on
# whether the player column is player_id (stats) or gsis_id (injuries), and
# whether rows are per-week or per-season.
_KEYS = (
    ("player_id", "season", "week"),
    ("gsis_id", "season", "week"),
    ("player_id", "season"),
    ("gsis_id", "season"),
    ("player_id",),
    ("gsis_id",),
    # snap_counts is the one family with NEITHER id: it keys on
    # pfr_player_id. Appended rather than inserted so every existing family
    # still picks the same key it always did (weekly_rosters carries a pfr_id
    # too, and must keep matching on gsis_id). Without these it reports
    # `unkeyed` — row counts only, no cell diff.
    #
    # ATTRIBUTION still cannot bridge it: `_player_ids_of` would hand back pfr
    # ids, and the audit's attribution spans are keyed by gsis, so a snap-count
    # revision that moves `Injury?` surfaces as an UNATTRIBUTED export diff.
    # That is the safe direction — an unexplained diff is flagged, never
    # excused — but it is why a snap revision reads noisier than a stats one.
    ("pfr_player_id", "season", "week"),
    ("pfr_player_id", "season"),
    ("pfr_player_id",),
)
# Where a file keeps the player's display name, best first.
_NAME_COLS = ("player_display_name", "full_name", "player_name", "display_name")
# Churn that is cosmetic rather than a data revision.
_IGNORE_COLS = frozenset({"headshot_url"})

# Weekly stats before 2018, which the build never reads. The contract tests
# (lotg_support.contracts re-scores deals from 2011) download them DURING the
# suite, after the build has saved its cache, and .gitignore keeps them out of
# the repo — so the health run saw the same 8 files as "new" every week.
_TEST_ONLY_FILES = re.compile(r"^nflverse_stats_player_week_20(?:0\d|1[0-7])\.csv$")

# Floor for the volume check in `is_significant`: below this many attributed
# rows the drift is routine housekeeping whatever the ratio, so a tiny upstream
# week can't trip the alarm on a handful of rows.
MAX_ATTRIBUTED_ROWS = 500

# --- pool-relevant upstream columns ---------------------------------------
# A revision here does not just move the player it lands on: our league-relative
# stats pool every player's scores by position, so one relabelled position or
# one corrected yardage figure re-seats the whole distribution. See
# `audit_weekly._POOL_COLUMNS` for the export columns that ride this channel.
#
# The position label decides which pool a score joins.
_POSITION_COLS = frozenset({"position", "position_group", "depth_chart_position"})
# The scoring inputs decide what the score is. Mirrors `lotg._LEAGUE_SCORE_MAP` /
# `_LEAGUE_SCORE_BONUS` — the columns the build actually turns into points;
# tests/test_nflverse_drift.py checks the two stay in sync.
_SCORING_COLS = frozenset({
    "passing_yards", "passing_tds", "passing_interceptions",
    "passing_2pt_conversions", "passing_first_downs",
    "rushing_yards", "rushing_tds", "rushing_2pt_conversions", "rushing_first_downs",
    "receptions", "receiving_yards", "receiving_tds",
    "receiving_2pt_conversions", "receiving_first_downs",
    "fumbles_total", "fumbles_lost_total",
    "fumble_recovery_tds", "fumble_recovery_yards_opp",
    "special_teams_tds",
    "fg_made_0_19", "fg_made_20_29", "fg_made_30_39", "fg_made_40_49",
    "fg_made_50_59", "fg_made_60_", "fg_missed", "pat_made", "pat_missed",
})
POOL_COLUMNS = _POSITION_COLS | _SCORING_COLS

_SEASON_IN_NAME = re.compile(r"_(\d{4})\.csv$")
# Generational suffixes NFLverse carries and Sleeper (our exports) did not until
# 2026-10-22, when it added them to 34 players; others still differ.
_NAME_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})


def normalize_name(value) -> str:
    """Fold a player name to a form the two sides can be compared on.

    NFLverse ships the full legal name — "Calvin Austin III", "Deebo Samuel Sr.",
    "Audric Estimé" — while our exports carry the Sleeper display name: "Calvin
    Austin", "Deebo Samuel", "Audric Estime". The build never notices, because it
    joins players by id; the audit has only names to work with, and matching them
    with `==` silently dropped ~10% of the league from attribution (31 of the 308
    players in the 2025 exports), so their genuinely-upstream revisions came out
    as "historical data is not supposed to change".

    Casefold, strip accents, drop punctuation and any generational suffix. That
    takes the unmatched share of the players in our exports from 5.8% to 1.9%;
    Folding alone still leaves genuine alias divergence — Sleeper's "Zonovan
    Knight" against upstream's "Bam Knight" — which `load_name_aliases` closes
    by reading the other spellings NFLverse itself publishes.
    """
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    parts = [p for p in s.split() if p]
    while len(parts) > 1 and parts[-1] in _NAME_SUFFIXES:
        parts.pop()
    return " ".join(parts)


def name_variants(value) -> Set[str]:
    """Every folded spelling a name might be indexed under.

    The space-free variant exists for initials: our exports say "P.J. Walker"
    and upstream says "PJ Walker", which fold to "p j walker" and "pj walker".
    """
    folded = normalize_name(value)
    if not folded:
        return set()
    return {folded, folded.replace(" ", "")}


# Where nflverse_player_ids.csv keeps the pieces of a name. NFLverse publishes
# several spellings per player and they do not agree with each other, which is
# the whole point: `player_display_name` in the stats files is only one of them.
_ALIAS_FIRST = ("common_first_name", "first_name", "football_name")
_ALIAS_LAST = ("last_name",)
_PLAYER_IDS_FILE = "nflverse_player_ids.csv"


def load_name_aliases(cache_dir: Optional[Path]) -> Dict[str, Set[str]]:
    """gsis id -> every folded spelling of that player NFLverse publishes.

    The stats files carry one name per player and it is not always the one our
    Sleeper-sourced exports use. `nflverse_player_ids.csv` carries the rest, and
    between them they close the alias gap folding cannot:

      * 00-0037157 — display_name "Bam Knight", football_name "Zonovan",
        last_name "Knight". Our exports say "Zonovan Knight".
      * 00-0034367 — display_name "Nyheim Hines", short_name "N.Miller-Hines".
        Our exports say "Nyheim Miller-Hines".

    `short_name` earns its place twice over: "K.Vidal" is also exactly the form
    our pick labels use ("2024 4.06(K. Vidal)"), so the same index resolves the
    players behind traded picks. It is an initial plus a surname, so it can be
    shared by two players; attribution is permissive by design and reports the
    rows it withheld, so an ambiguous match costs a reported row, not a silent one.
    """
    out: Dict[str, Set[str]] = {}
    if not cache_dir:
        return out
    path = Path(cache_dir) / _PLAYER_IDS_FILE
    if not path.is_file():
        return out
    try:
        ids = pd.read_csv(path, low_memory=False, dtype=str).fillna("")
    except Exception:
        return out
    if "gsis_id" not in ids.columns:
        return out
    cols = [c for c in (*_ALIAS_FIRST, *_ALIAS_LAST, "display_name", "short_name")
            if c in ids.columns]
    for row in ids[["gsis_id", *cols]].itertuples(index=False):
        gsis = str(getattr(row, "gsis_id", "") or "")
        if not gsis:
            continue
        display = str(getattr(row, "display_name", "") or "")
        short = str(getattr(row, "short_name", "") or "")
        names = {display, short}
        # Surnames: the explicit column, the tail of the display name, and the
        # tail of "K.Vidal" — which is where "Miller-Hines" only ever appears.
        lasts = {str(getattr(row, c, "") or "") for c in _ALIAS_LAST}
        if display:
            lasts.add(display.split()[-1])
        if "." in short:
            lasts.add(short.split(".", 1)[1])
        firsts = {str(getattr(row, c, "") or "") for c in _ALIAS_FIRST}
        if display:
            firsts.add(display.split()[0])
        for f in firsts:
            for l in lasts:
                if f and l:
                    names.add(f"{f} {l}")
        variants: Set[str] = set()
        for n in names:
            variants |= name_variants(n)
        if variants:
            out.setdefault(gsis, set()).update(variants)
    return out


@dataclass
class FileDrift:
    name: str
    changed_cells: int = 0
    changed_rows: int = 0
    added_rows: int = 0
    removed_rows: int = 0
    # Of `added_rows` + `removed_rows`, how many carry a non-zero SCORING stat.
    # Upstream emits all-zero lines for players who dressed and did nothing —
    # see `_scoring_rows`. Those are roster housekeeping, not football.
    scoring_rows_moved: int = 0
    columns_added: List[str] = field(default_factory=list)
    columns_removed: List[str] = field(default_factory=list)
    top_columns: List[Tuple[str, int]] = field(default_factory=list)
    unkeyed: bool = False           # no usable primary key; counted coarsely

    @property
    def structural(self) -> bool:
        return bool(self.added_rows or self.removed_rows or self.columns_removed)

    @property
    def season(self) -> Optional[int]:
        """The season this file covers, read off its name (…_2026.csv)."""
        m = _SEASON_IN_NAME.search(self.name)
        return int(m.group(1)) if m else None


@dataclass
class Drift:
    files: List[FileDrift] = field(default_factory=list)
    missing_files: List[str] = field(default_factory=list)
    new_files: List[str] = field(default_factory=list)
    # Files present on both sides that could not be read, as "name (why)". These
    # used to be skipped with a bare `continue`, so an unreadable file read as
    # "no changes" — on 2026-09-23 a gzip body cached under a .csv name dropped
    # the 2025 snap counts out of the comparison without a word.
    unreadable_files: List[str] = field(default_factory=list)
    # Coordinates of the revised rows, for attributing our own diffs.
    player_weeks: Set[Tuple[str, int, int]] = field(default_factory=set)
    player_seasons: Set[Tuple[str, int]] = field(default_factory=set)
    # Every revised player, without a season. Our forward-looking and
    # career-spanning columns read a player's whole game log, so a revision in
    # ANY season can move a completed season's row (a 2022 correction moves the
    # 2023 "Change in points from previous season", and every later "… from
    # career"); pinning attribution to the row's own season missed all of that.
    players: Set[str] = field(default_factory=set)
    # True once upstream moved a position label or a scoring input — which
    # re-seats the league-relative pools every percentile / PAR / position-
    # adjusted value is measured against. See POOL_COLUMNS.
    pools_disturbed: bool = False
    # The seasons those pool revisions landed in. Most of our league-relative
    # baselines are computed WITHIN a season (the positional adjustment factor,
    # the per-week PAR replacement level), so they only excuse a row from that
    # same season; the all-time percentile pool is the exception and rides
    # `pools_disturbed` instead.
    pool_seasons: Set[int] = field(default_factory=set)
    compared: bool = False          # False when there was nothing to diff
    # How old the BEFORE side is, e.g. "2026-06-29 (65 days)". The diff is
    # "live NFLverse vs the committed .cache", and the committed cache is only
    # rewritten when someone refreshes it — the weekly build force-refreshes
    # the in-progress season alone, so completed seasons can sit on a months-old
    # vintage. Without this the headline number reads as a week of upstream
    # churn when it is really a standing vintage gap that reappears, identical,
    # every week (the 2026-08-26 and 2026-09-02 runs attributed the same 157
    # trade rows, to the same values). Set by the caller; None when unknown.
    baseline_age: Optional[str] = None

    @property
    def changed_cells(self) -> int:
        return sum(f.changed_cells for f in self.files)

    @property
    def changed_rows(self) -> int:
        return sum(f.changed_rows for f in self.files)

    @property
    def structural(self) -> bool:
        return (bool(self.missing_files) or bool(self.unreadable_files)
                or any(f.structural for f in self.files))

    @property
    def any_change(self) -> bool:
        return bool(self.changed_cells or self.structural or self.new_files)

    def new_files_text(self, limit: int = 5) -> str:
        """"2 new file(s) (a.csv, b.csv)" — named, so a new one can be told
        from a familiar one."""
        more = len(self.new_files) - limit
        return (f"{len(self.new_files)} new file(s) ({', '.join(self.new_files[:limit])}"
                + (f" … +{more} more)" if more > 0 else ")"))

    def summary(self) -> str:
        """The one-liner the email leads the NFLverse section with."""
        if not self.compared:
            return "No NFLverse snapshot to compare — upstream drift not measured this run."
        if not self.any_change:
            # The age matters MOST here. "No changes" is reassuring against a
            # cache refreshed on Tuesday and alarming against one refreshed in
            # June — that is the difference between upstream being quiet and our
            # loaders having quietly stopped fetching.
            return ("NFLverse made no changes to the data this build reads"
                    + (f" since the committed cache was last refreshed, {self.baseline_age}."
                       if self.baseline_age else "."))
        bits = []
        if self.changed_cells:
            bits.append(f"{self.changed_cells} value(s) across {self.changed_rows} row(s)")
        added = sum(f.added_rows for f in self.files)
        removed = sum(f.removed_rows for f in self.files)
        if added:
            bits.append(f"{added} new row(s)")
        if removed:
            bits.append(f"{removed} row(s) withdrawn")
        cols_a = sum(len(f.columns_added) for f in self.files)
        cols_r = sum(len(f.columns_removed) for f in self.files)
        if cols_a:
            bits.append(f"{cols_a} new column(s)")
        if cols_r:
            bits.append(f"{cols_r} column(s) dropped")
        if self.new_files:
            bits.append(self.new_files_text())
        if self.missing_files:
            bits.append(f"{len(self.missing_files)} file(s) gone")
        if self.unreadable_files:
            bits.append(f"{len(self.unreadable_files)} file(s) unreadable")
        n_files = len([f for f in self.files if f.changed_cells or f.structural])
        vintage = (f" since the committed cache was last refreshed, {self.baseline_age}"
                   if self.baseline_age else "")
        return (f"NFLverse made {', '.join(bits)}"
                + (f" across {n_files} file(s){vintage}." if n_files
                   else f"{vintage}."))

    def detail_lines(self, limit: int = 8) -> List[str]:
        rows = sorted((f for f in self.files if f.changed_cells or f.structural),
                      key=lambda f: -(f.changed_cells + f.added_rows + f.removed_rows))
        out = []
        for f in rows[:limit]:
            bits = []
            if f.changed_cells:
                cols = ", ".join(f"{c} ({n})" for c, n in f.top_columns[:4])
                bits.append(f"{f.changed_cells} value(s) in {f.changed_rows} row(s)"
                            + (f" — {cols}" if cols else ""))
            if f.added_rows:
                bits.append(f"+{f.added_rows} row(s)")
            if f.removed_rows:
                bits.append(f"-{f.removed_rows} row(s)")
            if f.columns_added:
                bits.append(f"+{len(f.columns_added)} column(s)")
            if f.columns_removed:
                bits.append(f"dropped {', '.join(f.columns_removed[:4])}")
            out.append(f"{f.name}: {'; '.join(bits)}")
        if len(rows) > limit:
            out.append(f"… and {len(rows) - limit} more file(s)")
        for n in self.missing_files[:limit]:
            out.append(f"{n}: file is gone from the fresh build")
        for n in self.unreadable_files[:limit]:
            out.append(f"{n}: could not be read, so it was not compared")
        return out

    def is_significant(self, attributed_rows: int,
                       current_season: Optional[int] = None) -> Optional[str]:
        """Why this drift deserves a flag, or None if it's routine."""
        if not self.compared:
            return None      # nothing was measured; there is nothing to escalate
        if self.missing_files:
            return (f"{len(self.missing_files)} NFLverse file(s) disappeared: "
                    f"{', '.join(self.missing_files[:4])}")
        if self.unreadable_files:
            return (f"{len(self.unreadable_files)} NFLverse file(s) could not be read, "
                    f"so upstream drift in them was not measured: "
                    f"{', '.join(self.unreadable_files[:4])}")
        dropped = [c for f in self.files for c in f.columns_removed]
        if dropped:
            return (f"NFLverse dropped {len(dropped)} column(s) the build may read: "
                    f"{', '.join(dropped[:6])}")
        # Rows appearing / disappearing in a COMPLETED season means a game moved,
        # which is worth a look. In the IN-PROGRESS season it means nothing of the
        # sort: the weekly roster file gains rows every time somebody is signed or
        # shuffled off the practice squad. Escalating that churn is how a quiet
        # August week ("+17 rows in nflverse_weekly_rosters_2026") came out as
        # "games appearing or disappearing" — an alarm about routine transactions.
        # A file with no season in its name is not a game log — it is a
        # DIRECTORY (nflverse_player_ids.csv), which gains and loses rows every
        # time upstream re-syncs its player list. Counting that churn as games
        # moving reported "NFLverse added / withdrew 1365 row(s) — games
        # appearing or disappearing" for a week whose games did not move at all.
        moved = sum(f.scoring_rows_moved for f in self.files
                    if f.season is not None
                    and (current_season is None or f.season != current_season))
        if moved:
            return (f"NFLverse added / withdrew {moved} scoring row(s) — "
                    "a completed season's production changed")
        # Volume. A big upstream release is not itself a problem — NFLverse
        # shipped 18678 revised values in one August 2026 week — and a fixed
        # ceiling on how many of OUR rows may follow just turned every such week
        # into an alarm about nothing. What is genuinely suspect is attribution
        # reaching further than the revision behind it: each directly-attributed
        # row of ours should answer to at least one revised row upstream, so our
        # count overtaking theirs means the excuse is doing more work than the
        # evidence supports and someone should check it. (Rows swept along by a
        # re-seated league baseline are counted apart by the audit and never
        # reach this test — that fan-out is unbounded by design.)
        if attributed_rows > MAX_ATTRIBUTED_ROWS and attributed_rows > self.changed_rows:
            return (f"upstream revised {self.changed_rows} row(s), but "
                    f"{attributed_rows} of our export rows were attributed to it — "
                    "attribution is reaching further than the revision explains")
        return None


def _pick_key(a: pd.DataFrame, b: pd.DataFrame) -> Optional[List[str]]:
    for cand in _KEYS:
        if all(c in a.columns and c in b.columns for c in cand):
            return list(cand)
    return None


def _name_col(df: pd.DataFrame) -> Optional[str]:
    for c in _NAME_COLS:
        if c in df.columns:
            return c
    return None


def _seasons_of(rows: pd.DataFrame, key: List[str],
                fallback: Optional[int]) -> Set[int]:
    """The seasons a set of revised rows belongs to — from the `season` column,
    the key, or (a per-season file's) name."""
    ser = None
    if "season" in rows.columns:
        ser = pd.to_numeric(rows["season"], errors="coerce")
    elif "season" in key:
        ser = pd.to_numeric(
            pd.Series([i[key.index("season")] for i in rows.index], index=rows.index),
            errors="coerce")
    if ser is None:
        return {fallback} if fallback is not None else set()
    out = {int(v) for v in ser.dropna().unique()}
    if not out and fallback is not None:
        out = {fallback}
    return out


def _player_ids_of(rows: pd.DataFrame, key: List[str]) -> Set[str]:
    """The gsis ids of a set of revised rows, for the alias lookup."""
    for col in ("player_id", "gsis_id"):
        if col in rows.columns:
            return {str(v) for v in rows[col].dropna().unique()}
        if col in key:
            pos = key.index(col)
            return {str(i[pos] if isinstance(i, tuple) else i) for i in rows.index}
    return set()


def _scoring_rows(rows: pd.DataFrame) -> int:
    """How many of these rows record a non-zero scoring stat.

    A player-week row is not the same thing as a game of football. NFLverse also
    emits an ALL-ZERO line for a player who dressed and recorded nothing, and it
    revises which players get one: the 2026-08-19 run saw five rows appear or
    vanish across completed 2024 and 2025, and every single one was blank — a
    fullback, a guard, a defensive end, a safety and a receiver, no yards, no
    touches, no points, on either side of the diff. Nothing that happened on a
    field changed.

    That is not nothing to us — a blank row still counts as a game in a career
    average's denominator, and the one of those five players we have ever
    rostered had his career PPG move 2.3253 -> 2.2917 on 83 games becoming 84 —
    but it is a different event from a score being corrected, and reporting it
    as "games appearing or disappearing" says the louder of the two. The cell
    diff still reports the averages that followed.
    """
    if rows is None or rows.empty:
        return 0
    cols = [c for c in _SCORING_COLS if c in rows.columns]
    if not cols:
        return len(rows)          # can't tell; don't quietly downgrade it
    vals = rows[cols].apply(pd.to_numeric, errors="coerce").fillna(0.0)
    return int((vals != 0).any(axis=1).sum())


def _diff_one(name: str, before: pd.DataFrame, after: pd.DataFrame,
              drift: Drift, aliases: Optional[Dict[str, Set[str]]] = None) -> FileDrift:
    fd = FileDrift(name=name)
    fd.columns_added = [c for c in after.columns if c not in before.columns]
    fd.columns_removed = [c for c in before.columns if c not in after.columns]
    shared = [c for c in before.columns if c in after.columns and c not in _IGNORE_COLS]

    key = _pick_key(before, after)
    if not key:
        # No key to align on — all we can honestly say is whether the row count
        # moved. Reporting a cell count here would be fiction.
        fd.unkeyed = True
        fd.added_rows = max(0, len(after) - len(before))
        fd.removed_rows = max(0, len(before) - len(after))
        return fd

    b = before.drop_duplicates(key).set_index(key).sort_index()
    a = after.drop_duplicates(key).set_index(key).sort_index()
    added_ix = a.index.difference(b.index)
    removed_ix = b.index.difference(a.index)
    fd.added_rows = len(added_ix)
    fd.removed_rows = len(removed_ix)
    fd.scoring_rows_moved = (_scoring_rows(a.loc[added_ix])
                             + _scoring_rows(b.loc[removed_ix]))
    common = b.index.intersection(a.index)
    if len(common) == 0:
        return fd
    b, a = b.loc[common], a.loc[common]

    name_col = _name_col(after)
    per_col: Dict[str, int] = {}
    changed_mask = pd.Series(False, index=common)
    pool_mask = pd.Series(False, index=common)
    for c in [c for c in shared if c not in key]:
        bs, as_ = b[c], a[c]
        neq = ~((bs.astype(str) == as_.astype(str)) | (bs.isna() & as_.isna()))
        n = int(neq.sum())
        if n:
            per_col[c] = n
            fd.changed_cells += n
            changed_mask = changed_mask | neq
            if c in POOL_COLUMNS:
                pool_mask = pool_mask | neq
    fd.changed_rows = int(changed_mask.sum())
    fd.top_columns = sorted(per_col.items(), key=lambda kv: -kv[1])
    if bool(pool_mask.any()):
        drift.pools_disturbed = True
        drift.pool_seasons |= _seasons_of(a.loc[pool_mask], key, fd.season)

    if fd.changed_rows and aliases:
        # Register EVERY spelling of each revised player, not just the one this
        # file happens to print. Our exports carry the Sleeper name, which for
        # some players is a different string entirely.
        for pid in _player_ids_of(a.loc[changed_mask], key):
            drift.players |= aliases.get(pid, set())

    if fd.changed_rows and name_col:
        touched = a.loc[changed_mask]
        names = touched[name_col].astype(str)
        seasons = pd.to_numeric(touched["season"], errors="coerce") \
            if "season" in touched.columns else None
        if seasons is None and "season" in key:
            seasons = pd.Series([i[key.index("season")] for i in touched.index],
                                index=touched.index)
        weeks = pd.to_numeric(touched["week"], errors="coerce") \
            if "week" in touched.columns else None
        if weeks is None and "week" in key:
            weeks = pd.Series([i[key.index("week")] for i in touched.index],
                              index=touched.index)
        for i in touched.index:
            nm = names.loc[i]
            if not nm or nm == "nan":
                continue
            drift.players |= name_variants(nm)
            yr = seasons.loc[i] if seasons is not None else None
            if yr is None or pd.isna(yr):
                continue
            yr = int(yr)
            drift.player_seasons.add((nm, yr))
            wk = weeks.loc[i] if weeks is not None else None
            if wk is not None and not pd.isna(wk):
                drift.player_weeks.add((nm, yr, int(wk)))
    return fd


def diff_nflverse_cache(before_dir: Optional[Path], after_dir: Optional[Path],
                        pattern: str = "nflverse_*.csv") -> Drift:
    """Diff two snapshots of the NFLverse cache directory.

    Files only the test suite downloads (`_TEST_ONLY_FILES`) are left out of
    both sides: the build does not read them, so they cannot move our data."""
    drift = Drift()
    if not before_dir or not after_dir:
        return drift
    before_dir, after_dir = Path(before_dir), Path(after_dir)
    if not before_dir.is_dir() or not after_dir.is_dir():
        return drift
    before, after = ({p.name: p for p in sorted(d.glob(pattern))
                      if not _TEST_ONLY_FILES.match(p.name)}
                     for d in (before_dir, after_dir))
    if not before and not after:
        return drift
    drift.compared = True
    drift.missing_files = [n for n in before if n not in after]
    drift.new_files = [n for n in after if n not in before]
    # Read the alias table from the same snapshot the fresh build fetched.
    aliases = load_name_aliases(after_dir)
    for name in sorted(set(before) & set(after)):
        try:
            b = read_cached_csv(before[name], low_memory=False)
            a = read_cached_csv(after[name], low_memory=False)
        except Exception as e:
            drift.unreadable_files.append(f"{name} ({type(e).__name__})")
            continue
        drift.files.append(_diff_one(name, b, a, drift, aliases))
    return drift
