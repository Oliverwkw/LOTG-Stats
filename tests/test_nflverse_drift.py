"""NFLverse upstream drift: measure it, report it, don't call it a breakage.

NFLverse back-corrects completed seasons. Those revisions used to surface as
Part 1 "historical data is not supposed to change" flags — true statements about
rows that moved, but nothing our build could fix. These tests cover the split:

  * lotg_support.nflverse_drift diffs two cache snapshots and summarises them
  * audit_weekly attributes its own past-season diffs to that drift and reports
    them instead of flagging them
  * a change upstream cannot explain is still flagged
  * structural drift (rows/columns/files moving) and drift that has moved an
    unreasonable share of our exports DO get flagged

Run: PYTHONPATH=src:lib python tests/test_nflverse_drift.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "scripts"))
sys.path.insert(0, str(_ROOT / "lib"))

import audit_weekly as A                       # noqa: E402
from lotg_support import nflverse_drift as N    # noqa: E402


def _ok(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + ("" if cond or not detail else f" — {detail}"))
    return bool(cond)


def _stats(rows):
    return pd.DataFrame(rows, columns=["player_id", "player_display_name", "season",
                                       "week", "receiving_yards", "rushing_first_downs"])


_BASE_STATS = [
    ["1", "Cooper Kupp", 2025, 13, 24, 0],
    ["2", "Jaylin Noel", 2025, 17, 54, 1],
    ["3", "Derrick Henry", 2023, 6, 12, 8],
]


def _write_cache(d: Path, rows) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    _stats(rows).to_csv(d / "nflverse_stats_player_week_2025.csv", index=False)
    return d


def check_diff_finds_and_locates_revisions(tmp):
    before = _write_cache(tmp / "nb", _BASE_STATS)
    after_rows = [r[:] for r in _BASE_STATS]
    after_rows[0][4] = 23          # Kupp week 13 receiving yards revised
    after_rows[1][5] = 0           # Noel week 17 rushing first down withdrawn
    after = _write_cache(tmp / "na", after_rows)

    d = N.diff_nflverse_cache(before, after)
    ok = _ok("compared", d.compared)
    ok &= _ok("counts the revised values", d.changed_cells == 2, f"cells={d.changed_cells}")
    ok &= _ok("counts the revised rows", d.changed_rows == 2, f"rows={d.changed_rows}")
    ok &= _ok("summary reads as 'NFLverse made N changes'",
              d.summary().startswith("NFLverse made 2 value(s) across 2 row(s)"), d.summary())
    ok &= _ok("locates Kupp's revised week", ("Cooper Kupp", 2025, 13) in d.player_weeks)
    ok &= _ok("locates Noel's revised week", ("Jaylin Noel", 2025, 17) in d.player_weeks)
    ok &= _ok("leaves untouched players alone",
              ("Derrick Henry", 2023) not in d.player_seasons)
    ok &= _ok("routine revisions are not significant",
              d.is_significant(attributed_rows=2) is None, str(d.is_significant(2)))
    return ok


def check_no_change_reads_clean(tmp):
    before = _write_cache(tmp / "cb", _BASE_STATS)
    after = _write_cache(tmp / "ca", [r[:] for r in _BASE_STATS])
    d = N.diff_nflverse_cache(before, after)
    ok = _ok("no drift detected", not d.any_change)
    ok &= _ok("says so plainly", "no changes" in d.summary(), d.summary())
    return ok


def check_missing_snapshot_is_not_a_finding(tmp):
    d = N.diff_nflverse_cache(None, tmp / "nowhere")
    ok = _ok("nothing to compare -> compared is False", d.compared is False)
    ok &= _ok("not treated as drift", not d.any_change)
    ok &= _ok("never significant", d.is_significant(attributed_rows=10_000) is None)
    return ok


def check_structural_drift_is_significant(tmp):
    before = _write_cache(tmp / "sb", _BASE_STATS)
    after_rows = [r[:] for r in _BASE_STATS] + [["4", "New Guy", 2025, 3, 10, 0]]
    after = _write_cache(tmp / "sa", after_rows)
    d = N.diff_nflverse_cache(before, after)
    ok = _ok("an added row is structural", d.structural)
    ok &= _ok("and is flagged", "added / withdrew" in (d.is_significant(0) or ""),
              str(d.is_significant(0)))

    # A dropped column is worse: the build may be reading it.
    d2f = tmp / "sc"
    d2f.mkdir(parents=True, exist_ok=True)
    _stats(_BASE_STATS).drop(columns=["rushing_first_downs"]).to_csv(
        d2f / "nflverse_stats_player_week_2025.csv", index=False)
    d2 = N.diff_nflverse_cache(before, d2f)
    ok &= _ok("a dropped column is flagged",
              "dropped" in (d2.is_significant(0) or ""), str(d2.is_significant(0)))
    return ok


def check_volume_threshold_is_significant(tmp):
    """The volume check asks whether attribution out-reaches the revision behind
    it, not whether upstream had a busy week. A fixed ceiling on our attributed
    rows made every large-but-fully-explained release an alarm — which is the
    2026-08-05 email's whole complaint."""
    before = _write_cache(tmp / "vb", _BASE_STATS)
    after_rows = [r[:] for r in _BASE_STATS]
    after_rows[0][4] = 23
    after = _write_cache(tmp / "va", after_rows)
    d = N.diff_nflverse_cache(before, after)     # 1 revised row upstream
    ok = _ok("a handful of attributed rows is routine",
             d.is_significant(N.MAX_ATTRIBUTED_ROWS) is None)
    ok &= _ok("attribution out-reaching the revision is flagged",
              "reaching further" in (d.is_significant(N.MAX_ATTRIBUTED_ROWS + 1) or ""),
              str(d.is_significant(N.MAX_ATTRIBUTED_ROWS + 1)))

    # A big upstream release that our exports merely follow stays informational,
    # however many of our rows moved with it.
    big = N.Drift(compared=True)
    big.files.append(N.FileDrift(name="nflverse_stats_player_week_2025.csv",
                                 changed_cells=18678, changed_rows=12382))
    ok &= _ok("a large release our rows only follow is not escalated",
              big.is_significant(2954) is None, str(big.is_significant(2954)))
    return ok


# --- attribution inside the audit -----------------------------------------
def _exports(d: Path, py: pd.DataFrame, pw: pd.DataFrame) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    py.to_csv(d / "player_year.csv", index=False)
    pw.to_csv(d / "player_week.csv", index=False)
    return d


def _audit(tmp, cur_py, cur_pw, base_py, base_pw, drift):
    cur_d = _exports(tmp / "cur", cur_py, cur_pw)
    base_d = _exports(tmp / "base", base_py, base_pw)
    cur = {n: A._read(cur_d, n) for n in A.SHEETS}
    base = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    attributed = A.audit_diffs(cur, base, 2026, rep, A.NflverseAttribution(drift, cur))
    return rep, attributed


def check_audit_withholds_attributable_rows(tmp):
    """The 2026-07-29 email in miniature: two players whose past-season rows
    moved only because NFLverse revised them, plus one that upstream cannot
    account for. Only the last one is a breakage."""
    base_py = pd.DataFrame({
        "Player": ["Cooper Kupp", "Jaylin Noel", "Derrick Henry"],
        "Year": ["2025", "2025", "2023"],
        "Points (full season)": ["153.10", "68.40", "300.00"],
    })
    cur_py = base_py.copy()
    cur_py.loc[0, "Points (full season)"] = "153.00"   # NFLverse revision
    cur_py.loc[1, "Points (full season)"] = "68.30"    # NFLverse revision
    cur_py.loc[2, "Points (full season)"] = "999.00"   # ours — must flag
    pw = pd.DataFrame({"Player": ["Cooper Kupp"], "Team": ["BROsenzweig"],
                       "Year": ["2025"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.player_seasons |= {("Cooper Kupp", 2025), ("Jaylin Noel", 2025)}
    drift.player_weeks |= {("Cooper Kupp", 2025, 13), ("Jaylin Noel", 2025, 17)}

    rep, attributed = _audit(tmp / "w", cur_py, pw, base_py, pw, drift)
    text = rep.render()
    ok = _ok("only the unexplained row is a breakage", rep.confirmed == 1,
             f"confirmed={rep.confirmed}\n{text}")
    ok &= _ok("and it is named", "Derrick Henry" in text, text)
    ok &= _ok("the attributable rows are withheld",
              "Cooper Kupp" not in text and "Jaylin Noel" not in text, text)
    ok &= _ok("but counted", attributed == 2, f"attributed={attributed}")
    ok &= _ok("and reported, with the column",
              "2 row(s) moved because NFLverse revised" in text
              and "Points (full season) (2)" in text, text)
    return ok


def check_no_drift_means_everything_still_flags(tmp):
    """With no NFLverse drift to attribute to, behaviour is unchanged."""
    base_py = pd.DataFrame({"Player": ["Cooper Kupp"], "Year": ["2025"],
                            "Points (full season)": ["153.10"]})
    cur_py = base_py.copy()
    cur_py.loc[0, "Points (full season)"] = "153.00"
    pw = pd.DataFrame({"Player": ["Cooper Kupp"], "Team": ["T"], "Year": ["2025"], "Week": ["1"]})
    rep, attributed = _audit(tmp / "n", cur_py, pw, base_py, pw, N.Drift())
    text = rep.render()
    ok = _ok("flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("nothing attributed", attributed == 0)
    ok &= _ok("shows the delta", "153.10 → 153.00" in text, text)
    return ok


def check_downstream_rows_follow_the_player(tmp):
    """A team/league row has no player on it, so it is attributed through the
    roster: the revised player was on that team that week."""
    pw = pd.DataFrame({"Player": ["Jaylin Noel"], "Team": ["plehv79"],
                       "Year": ["2025"], "Week": ["17"]})
    base_tw = pd.DataFrame({"Team": ["plehv79", "LWebs53"], "Year": ["2025", "2025"],
                            "Week": ["17", "17"], "Donuts (roster)": ["3", "1"]})
    cur_tw = base_tw.copy()
    cur_tw.loc[0, "Donuts (roster)"] = "2"    # plehv79 — reachable from Noel
    cur_tw.loc[1, "Donuts (roster)"] = "5"    # LWebs53 — not

    drift = N.Drift(compared=True)
    drift.player_seasons.add(("Jaylin Noel", 2025))
    drift.player_weeks.add(("Jaylin Noel", 2025, 17))

    cur_d, base_d = tmp / "dc", tmp / "db"
    for d, tw in ((cur_d, cur_tw), (base_d, base_tw)):
        d.mkdir(parents=True, exist_ok=True)
        tw.to_csv(d / "team_week.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    cur = {n: A._read(cur_d, n) for n in A.SHEETS}
    base = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    attributed = A.audit_diffs(cur, base, 2026, rep, A.NflverseAttribution(drift, cur))
    text = rep.render()
    ok = _ok("the revised player's team-week is withheld", "plehv79" not in text, text)
    ok &= _ok("another team's is still flagged", "LWebs53" in text, text)
    ok &= _ok("one row attributed", attributed == 1, f"attributed={attributed}")
    return ok


def check_added_removed_rows_are_never_attributed(tmp):
    """Roster membership comes from Sleeper, so upstream can never add or remove
    one of our rows — those stay flagged even for a revised player."""
    base_py = pd.DataFrame({"Player": ["Cooper Kupp"], "Year": ["2025"], "Points": ["10"]})
    cur_py = pd.DataFrame({"Player": ["Cooper Kupp", "Cooper Kupp"],
                           "Year": ["2025", "2024"], "Points": ["10", "5"]})
    pw = pd.DataFrame({"Player": ["Cooper Kupp"], "Team": ["T"], "Year": ["2025"], "Week": ["1"]})
    drift = N.Drift(compared=True)
    drift.player_seasons |= {("Cooper Kupp", 2025), ("Cooper Kupp", 2024)}
    rep, attributed = _audit(tmp / "ar", cur_py, pw, base_py, pw, drift)
    text = rep.render()
    ok = _ok("the added row is still flagged", rep.confirmed == 1, f"{rep.confirmed}\n{text}")
    ok &= _ok("reported as added", "1 added row(s) moved" in text, text)
    ok &= _ok("nothing attributed", attributed == 0, f"attributed={attributed}")
    return ok


def check_significant_drift_flags_in_the_report(tmp):
    drift = N.Drift(compared=True)
    drift.missing_files = ["nflverse_stats_player_week_2024.csv"]
    rep = A.Report()
    A.audit_nflverse(drift, 0, rep)
    ok = _ok("a vanished upstream file is a confirmed problem", rep.confirmed == 1,
             f"confirmed={rep.confirmed}")

    routine = N.Drift(compared=True)
    routine.files.append(N.FileDrift(name="f.csv", changed_cells=9, changed_rows=4))
    rep2 = A.Report()
    A.audit_nflverse(routine, 4, rep2)
    ok &= _ok("routine drift is informational", rep2.confirmed == 0)
    ok &= _ok("and still says what changed",
              "NFLverse made 9 value(s) across 4 row(s)" in rep2.render(), rep2.render())
    return ok


# --- the channels a revision reaches our exports through -------------------
# The 2026-08-05 email reported 2015 past-season rows as breakages on a week
# whose only cause was upstream drift, because attribution could only match a
# revision to the exact (player, season, week) it landed on. These cover the
# three wider spans, and the line each one must not cross.
def check_name_suffixes_do_not_break_attribution(tmp):
    """NFLverse ships "Calvin Austin III"; Sleeper (our exports) says "Calvin
    Austin". Matching those with == excluded ~6% of the league from
    attribution, so their upstream revisions read as our build breaking."""
    ok = _ok("suffixes fold away",
             N.normalize_name("Calvin Austin III") == N.normalize_name("Calvin Austin"))
    ok &= _ok("so do accents",
              N.normalize_name("Audric Estimé") == N.normalize_name("Audric Estime"))
    ok &= _ok("and initials, via the space-free variant",
              bool(N.name_variants("P.J. Walker") & N.name_variants("PJ Walker")))
    ok &= _ok("distinct players stay distinct",
              N.normalize_name("Josh Allen") != N.normalize_name("Keenan Allen"))

    base_py = pd.DataFrame({"Player": ["Calvin Austin", "Deebo Samuel"],
                            "Year": ["2023", "2023"],
                            "Points (full season)": ["60.60", "185.30"]})
    cur_py = base_py.copy()
    cur_py.loc[0, "Points (full season)"] = "60.40"
    cur_py.loc[1, "Points (full season)"] = "185.20"
    pw = pd.DataFrame({"Player": ["Calvin Austin"], "Team": ["T"],
                       "Year": ["2023"], "Week": ["1"]})
    drift = N.Drift(compared=True)
    drift.player_seasons |= {("Calvin Austin III", 2023), ("Deebo Samuel Sr.", 2023)}
    rep, attributed = _audit(tmp / "s", cur_py, pw, base_py, pw, drift)
    ok &= _ok("both suffixed players are attributed", attributed == 2,
              f"attributed={attributed}\n{rep.render()}")
    ok &= _ok("so nothing is flagged", rep.confirmed == 0, rep.render())
    return ok


def check_alltime_pool_columns_follow_a_position_relabel(tmp):
    """"Positional scoring percentile" places a score in the pooled distribution
    of EVERY active starter score ever recorded at that position, so one
    relabelled position re-seats the whole file — including seasons and players
    upstream never touched. 1596 such rows were flagged as breakages."""
    base_pw = pd.DataFrame({
        "Player": ["Cooper Kupp", "Derrick Henry"], "Team": ["T", "T"],
        "Year": ["2020", "2021"], "Week": ["5", "9"],
        "Positional scoring percentile": ["80.5", "46.7"]})
    cur_pw = base_pw.copy()
    cur_pw["Positional scoring percentile"] = ["80.4", "46.6"]
    py = pd.DataFrame({"Player": ["Cooper Kupp"], "Year": ["2020"], "Points": ["1"]})

    drift = N.Drift(compared=True)
    drift.pools_disturbed = True        # a position label moved upstream
    rep, attributed = _audit(tmp / "p", py, cur_pw, py, base_pw, drift)
    ok = _ok("the pool move explains both rows", attributed == 2,
             f"attributed={attributed}\n{rep.render()}")
    ok &= _ok("nothing is flagged", rep.confirmed == 0, rep.render())

    # ... but only that column. An ordinary stat moving on the same row is not
    # something a repooling can account for.
    cur2 = base_pw.copy()
    cur2["Positional scoring percentile"] = ["80.4", "46.6"]
    cur2["Points"] = ["9.9", "9.9"]
    base2 = base_pw.copy()
    base2["Points"] = ["1.0", "1.0"]
    rep2, attributed2 = _audit(tmp / "p2", py, cur2, py, base2, drift)
    ok &= _ok("an unexplained column keeps the row flagged", rep2.confirmed == 1,
              rep2.render())
    ok &= _ok("and nothing is withheld", attributed2 == 0, f"attributed={attributed2}")
    return ok


def check_season_pool_columns_are_scoped_to_their_season(tmp):
    """The positional adjustment factor and the PAR replacement level are built
    WITHIN a season, so a 2023 revision excuses a 2023 row and no other."""
    base_pk = pd.DataFrame({
        "Year": ["2023", "2021"], "Number": ["1.01", "1.01"],
        "Player Picked": ["Bijan Robinson", "Kyle Pitts"],
        "Avg career PPG adjusted by position": ["13.42", "9.10"]})
    cur_pk = base_pk.copy()
    cur_pk["Avg career PPG adjusted by position"] = ["13.41", "9.09"]
    pw = pd.DataFrame({"Player": ["X"], "Team": ["T"], "Year": ["2023"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.pools_disturbed = True
    drift.pool_seasons.add(2023)

    cur_d, base_d = tmp / "sc", tmp / "sb"
    for d, pk in ((cur_d, cur_pk), (base_d, base_pk)):
        d.mkdir(parents=True, exist_ok=True)
        pk.to_csv(d / "rookie_picks.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    cur = {n: A._read(cur_d, n) for n in A.SHEETS}
    base = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    attributed = A.audit_diffs(cur, base, 2026, rep, A.NflverseAttribution(drift, cur))
    text = rep.render()
    ok = _ok("the revised season's pick is withheld", "Bijan Robinson" not in text, text)
    ok &= _ok("an untouched season's is still flagged", "Kyle Pitts" in text, text)
    ok &= _ok("one row attributed", attributed == 1, f"attributed={attributed}")
    return ok


def check_career_columns_follow_an_earlier_seasons_revision(tmp):
    """"Change in points from career" reads every season BEFORE the row's, so a
    2022 correction moves the 2023 row. Season-pinned attribution missed all of
    them and reported the carry-over as historical data coming unfrozen."""
    base_py = pd.DataFrame({
        "Player": ["Bailey Zappe", "Jake Browning"], "Year": ["2023", "2024"],
        "Change in points from career": ["29.34", "-141.74"]})
    cur_py = base_py.copy()
    cur_py["Change in points from career"] = ["30.14", "-141.64"]
    pw = pd.DataFrame({"Player": ["Bailey Zappe"], "Team": ["T"],
                       "Year": ["2022"], "Week": ["1"]})

    drift = N.Drift(compared=True)          # both revised in an EARLIER season
    drift.player_seasons |= {("Bailey Zappe", 2022), ("Jake Browning", 2023)}
    rep, attributed = _audit(tmp / "c", cur_py, pw, base_py, pw, drift)
    ok = _ok("the carry-over is attributed", attributed == 2,
             f"attributed={attributed}\n{rep.render()}")
    ok &= _ok("nothing flagged", rep.confirmed == 0, rep.render())

    # A player upstream never touched at all is still a breakage.
    base2 = pd.DataFrame({"Player": ["Derrick Henry"], "Year": ["2023"],
                          "Change in points from career": ["10.0"]})
    cur2 = base2.copy()
    cur2.loc[0, "Change in points from career"] = "99.0"
    rep2, attributed2 = _audit(tmp / "c2", cur2, pw, base2, pw, drift)
    ok &= _ok("an untouched player is still flagged", rep2.confirmed == 1, rep2.render())
    ok &= _ok("and not attributed", attributed2 == 0, f"attributed={attributed2}")
    return ok


def check_alltime_rows_are_attributable_at_all(tmp):
    """A career total is the sum of season rows that WERE attributed.

    The all-time sheets carry no `Year`, and every path into the attribution
    read that blank as "no season matched": `covers` had no branch for them and
    the within-season pool test compared "" against the disturbed seasons. So
    every career and franchise total was unattributable by construction — 206 of
    one week's 455 flagged rows, each one the roll-up of a player_year row the
    same audit had just explained on the sheet above.
    """
    base = pd.DataFrame({"Player": ["Baker Mayfield", "Untouched Guy"],
                         "Points (full career)": ["1991.02", "500.0"],
                         "Avg points (full career)": ["15.5548", "10.0"]})
    cur = base.copy()
    cur["Points (full career)"] = ["1988.62", "480.0"]
    cur["Avg points (full career)"] = ["15.5361", "9.6"]
    pw = pd.DataFrame({"Player": ["Baker Mayfield"], "Team": ["T"],
                       "Year": ["2024"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.player_seasons.add(("baker mayfield", 2024))
    drift.pools_disturbed = True
    drift.pool_seasons.add(2024)

    cur_d, base_d = tmp / "ac", tmp / "ab"
    for d, pat in ((cur_d, cur), (base_d, base)):
        d.mkdir(parents=True, exist_ok=True)
        pat.to_csv(d / "player_all_time.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    c = {n: A._read(cur_d, n) for n in A.SHEETS}
    b = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(c, b, 2026, rep, A.NflverseAttribution(drift, c))
    text = rep.render()
    ok = _ok("the revised player's career total is withheld",
             "Baker Mayfield" not in text, text)
    ok &= _ok("an unrevised player's career total still flags",
              "Untouched Guy" in text, text)
    return ok


def check_alltime_usage_columns_follow_the_players_revision(tmp):
    """The usage columns (Air yards, Targets, xFP ...) are the player's own
    nflverse rows summed, so a stat correction to him moves his career row too.
    The 2026-11-25 health email flagged George Kittle's career Air yards
    (4210 -> 4205) while explaining the week-10 row (57 -> 52) under it."""
    cols = ["Air yards", "Targets", "Avg snap %", "xFP", "Points minus xFP",
            "Weeks with usage data"]
    base = pd.DataFrame({"Player": ["George Kittle", "Untouched Guy"],
                         **{c: ["4210.0", "100.0"] for c in cols}})
    cur = base.copy()
    for c in cols:
        cur[c] = ["4205.0", "90.0"]
    pw = pd.DataFrame({"Player": ["George Kittle"], "Team": ["T"],
                       "Year": ["2026"], "Week": ["10"]})
    drift = N.Drift(compared=True)
    drift.player_seasons.add(("george kittle", 2026))
    drift.player_weeks.add(("george kittle", 2026, 10))

    cur_d, base_d = tmp / "uc", tmp / "ub"
    for d, pat in ((cur_d, cur), (base_d, base)):
        d.mkdir(parents=True, exist_ok=True)
        pat.to_csv(d / "player_all_time.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    c = {n: A._read(cur_d, n) for n in A.SHEETS}
    b = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    attributed = A.audit_diffs(c, b, 2026, rep, A.NflverseAttribution(drift, c))
    text = rep.render()
    ok = _ok("the revised player's career usage is withheld", "George Kittle" not in text, text)
    ok &= _ok("an unrevised player's career usage still flags", "Untouched Guy" in text, text)
    ok &= _ok("one row attributed", attributed == 1, f"attributed={attributed}")
    return ok


def check_alltime_rows_still_flag_an_unexplained_column(tmp):
    """Containment: making the all-time sheets attributable must not make them
    unflaggable.

    This is the Travis Hunter case in miniature. Upstream relabelled a rostered
    WR as a CB, and the franchise's "Number of WR started" fell by one. Nothing
    about that rides a scoring or roster channel, so it has to survive — it was
    the single real finding buried under that week's 455 rows.
    """
    base = pd.DataFrame({"Team": ["Oliverwkw"], "Number of WR started": ["34"],
                         "Hardship": ["4891.36"]})
    cur = pd.DataFrame({"Team": ["Oliverwkw"], "Number of WR started": ["33"],
                        "Hardship": ["4890.62"]})
    pw = pd.DataFrame({"Player": ["Travis Hunter"], "Team": ["Oliverwkw"],
                       "Year": ["2025"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.player_seasons.add(("travis hunter", 2025))
    drift.player_weeks.add(("travis hunter", 2025, 1))
    drift.pools_disturbed = True
    drift.pool_seasons.add(2025)

    cur_d, base_d = tmp / "fc", tmp / "fb"
    for d, tat in ((cur_d, cur), (base_d, base)):
        d.mkdir(parents=True, exist_ok=True)
        tat.to_csv(d / "team_all_time.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    c = {n: A._read(cur_d, n) for n in A.SHEETS}
    b = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(c, b, 2026, rep, A.NflverseAttribution(drift, c))
    text = rep.render()
    return _ok("a franchise column with no channel is still flagged",
               "Number of WR started" in text and "team_all_time" in text, text)


def check_pick_year_labels_that_are_not_years_resolve(tmp):
    """`picks.Year` is a LABEL: "2021 (vet)" and "startup" are not season keys.

    Compared for equality against the disturbed seasons they matched nothing, so
    182 of one week's 386 changed pick rows could never be attributed however
    plainly upstream had moved them. The leading year resolves "2021 (vet)";
    "startup" has no year at all and spans every season, as a startup pick's
    career-spanning values genuinely do.
    """
    cols = ["Year", "Number", "Player Picked", "Starter PAR"]
    base = pd.DataFrame([["2021 (vet)", "2.03", "Jordan Love", "100.0"],
                         ["startup", "1.01", "Alvin Kamara", "200.0"],
                         ["2019", "1.01", "Quiet Season", "300.0"]], columns=cols)
    cur = base.copy()
    cur["Starter PAR"] = ["99.0", "199.0", "299.0"]
    pw = pd.DataFrame({"Player": ["X"], "Team": ["T"], "Year": ["2021"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.pools_disturbed = True
    drift.pool_seasons |= {2021, 2025}
    drift.player_seasons |= {("someone", 2021), ("someone", 2025)}

    cur_d, base_d = tmp / "lc", tmp / "lb"
    for d, pk in ((cur_d, cur), (base_d, base)):
        d.mkdir(parents=True, exist_ok=True)
        pk.to_csv(d / "rookie_picks.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    c = {n: A._read(cur_d, n) for n in A.SHEETS}
    b = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(c, b, 2026, rep, A.NflverseAttribution(drift, c))
    text = rep.render()
    ok = _ok('"2021 (vet)" resolves to the 2021 pool', "Jordan Love" not in text, text)
    ok &= _ok('"startup" spans every season', "Alvin Kamara" not in text, text)
    ok &= _ok("a season nothing disturbed is still flagged",
              "Quiet Season" in text, text)
    return ok


def check_sheet_rank_columns_ride_the_pool(tmp):
    """O-Score is a row's PLACE among every row of its sheet, not a value.

    `_add_oscore` averages four percentiles taken across the whole sheet, so one
    corrected yardage figure re-ranks every row it passes and the row that moves
    need never have been revised itself. Its INPUTS stay on the narrower
    channels, so a component moving for a player upstream did not touch is still
    a finding.
    """
    cols = ["Team", "Player Added", "Player Dropped", "Date", "O-Score", "Avg net points"]
    base = pd.DataFrame([["T1", "A", "", "2023-01-01", "32.8", "5.0"],
                         ["T2", "Stranger", "", "2023-01-02", "40.0", "7.0"]], columns=cols)
    cur = base.copy()
    cur.loc[0, "O-Score"] = "32.7"                     # rank fan-out alone
    cur.loc[1, ["O-Score", "Avg net points"]] = ["39.9", "6.0"]   # an input moved too
    pw = pd.DataFrame({"Player": ["A"], "Team": ["T1"], "Year": ["2023"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.pools_disturbed = True
    drift.pool_seasons.add(2023)
    drift.player_seasons.add(("a", 2023))

    cur_d, base_d = tmp / "oc", tmp / "ob"
    for d, tx in ((cur_d, cur), (base_d, base)):
        d.mkdir(parents=True, exist_ok=True)
        tx.to_csv(d / "add_drops.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    c = {n: A._read(cur_d, n) for n in A.SHEETS}
    b = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(c, b, 2026, rep, A.NflverseAttribution(drift, c))
    text = rep.render()
    ok = _ok("an O-Score moving on its own is rank fan-out",
             "Player Added=A" not in text, text)
    ok &= _ok("an O-Score input moving for an unrevised player still flags",
              "Stranger" in text, text)
    return ok


def check_event_and_upstream_explanations_compose(tmp):
    """Two true explanations on one row must not cancel each other out.

    The 2026-08-19 trade moved every team's all-time trade counts in the same
    week upstream moved their hardship. Each channel used to have to account for
    the WHOLE row or nothing, so the event channel bailed on the hardship, the
    upstream channel bailed on the trade counts, and a row both of them could
    explain between them was flagged.
    """
    base_tr = pd.DataFrame({"Team": ["A"], "Team's traded with 1": ["B"],
                            "Date": ["2020-01-01"], "O-Score": ["50.0"]})
    cur_tr = pd.concat([base_tr, pd.DataFrame({
        "Team": ["A"], "Team's traded with 1": ["B"],
        "Date": ["2026-08-19"], "O-Score": ["60.0"]})], ignore_index=True)
    base = pd.DataFrame({"Team": ["A"], "Total trades": ["1"], "Hardship": ["100.0"]})
    cur = pd.DataFrame({"Team": ["A"], "Total trades": ["2"], "Hardship": ["99.0"]})
    pw = pd.DataFrame({"Player": ["P"], "Team": ["A"], "Year": ["2025"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.player_seasons.add(("p", 2025))
    drift.player_weeks.add(("p", 2025, 1))
    drift.pools_disturbed = True
    drift.pool_seasons.add(2025)

    cur_d, base_d = tmp / "cc", tmp / "cb"
    for d, tat, tr in ((cur_d, cur, cur_tr), (base_d, base, base_tr)):
        d.mkdir(parents=True, exist_ok=True)
        tat.to_csv(d / "team_all_time.csv", index=False)
        tr.to_csv(d / "trades.csv", index=False)
        pw.to_csv(d / "player_week.csv", index=False)
    c = {n: A._read(cur_d, n) for n in A.SHEETS}
    b = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(c, b, 2026, rep, A.NflverseAttribution(drift, c))
    text = rep.render()
    return _ok("a row half-explained by each channel is fully explained",
               rep.confirmed == 0, text)


def check_the_nflverse_breakdown_is_not_a_findings_evidence(tmp):
    """The per-file drift breakdown belongs to its SECTION, not to the flag
    above it — `grouped_flags` (what the email renders) must not adopt it."""
    drift = N.Drift(compared=True)
    drift.files.append(N.FileDrift(name="nflverse_stats_player_week_2024.csv",
                                  changed_cells=2682, changed_rows=2065,
                                  added_rows=3, removed_rows=1))
    rep = A.Report()
    A.audit_nflverse(drift, 10, rep, 2026, 10)
    flags = rep.grouped_flags()
    ok = _ok("the breakdown still renders for stdout / the step summary",
             "nflverse_stats_player_week_2024.csv" in rep.render(), rep.render())
    ok &= _ok("but no finding claims it as its detail",
              all("nflverse_stats_player_week_2024.csv" not in d
                  for f in flags for d in f["details"]), str(flags))
    return ok


def check_blank_rows_appearing_are_not_a_production_change(tmp):
    """A player-week row is not the same thing as a game of football.

    NFLverse also emits an ALL-ZERO line for a player who dressed and recorded
    nothing, and revises which players get one. Every one of the five rows that
    appeared or vanished in completed 2024/2025 on the 2026-08-19 run was blank
    — a fullback, a guard, a defensive end, a safety and a receiver, no yards,
    no touches, no points on either side — and the week was escalated to a
    breakage reading "games appearing or disappearing". Nothing on a field had
    changed.
    """
    cols = ["player_id", "player_display_name", "season", "week",
            "receiving_yards", "rushing_yards"]
    before = pd.DataFrame([["00-1", "Kept Guy", 2024, 1, 40, 0]], columns=cols)
    after = pd.DataFrame([["00-1", "Kept Guy", 2024, 1, 40, 0],
                          ["00-2", "Blank Lineman", 2024, 5, 0, 0]], columns=cols)
    bd, ad = tmp / "bb", tmp / "ba"
    for d, f in ((bd, before), (ad, after)):
        d.mkdir(parents=True, exist_ok=True)
        f.to_csv(d / "nflverse_stats_player_week_2024.csv", index=False)
    drift = N.diff_nflverse_cache(bd, ad)
    ok = _ok("the blank row is still counted as a row",
             drift.files[0].added_rows == 1, str(drift.files[0]))
    ok &= _ok("but not as production", drift.files[0].scoring_rows_moved == 0)
    ok &= _ok("so the week is not escalated",
              drift.is_significant(0, 2026) is None, str(drift.is_significant(0, 2026)))
    return ok


def check_a_scoring_row_appearing_still_escalates(tmp):
    """The alarm this replaces was worth having — a completed season gaining a
    row that carries actual production really is history moving."""
    cols = ["player_id", "player_display_name", "season", "week",
            "receiving_yards", "rushing_yards"]
    before = pd.DataFrame([["00-1", "Kept Guy", 2024, 1, 40, 0]], columns=cols)
    after = pd.DataFrame([["00-1", "Kept Guy", 2024, 1, 40, 0],
                          ["00-3", "Real Game", 2024, 5, 88, 12]], columns=cols)
    bd, ad = tmp / "sb", tmp / "sa"
    for d, f in ((bd, before), (ad, after)):
        d.mkdir(parents=True, exist_ok=True)
        f.to_csv(d / "nflverse_stats_player_week_2024.csv", index=False)
    drift = N.diff_nflverse_cache(bd, ad)
    reason = drift.is_significant(0, 2026)
    ok = _ok("a row carrying yards counts as production",
             drift.files[0].scoring_rows_moved == 1)
    ok &= _ok("and escalates", reason is not None and "scoring row(s)" in reason, str(reason))
    ok &= _ok("naming production, not games", "games appearing" not in (reason or ""), str(reason))
    return ok


def check_a_withdrawn_scoring_row_escalates_too(tmp):
    """Production vanishing from a completed season is the same alarm."""
    cols = ["player_id", "player_display_name", "season", "week", "receiving_yards"]
    before = pd.DataFrame([["00-1", "Kept", 2024, 1, 40],
                           ["00-4", "Erased Game", 2024, 9, 61]], columns=cols)
    after = pd.DataFrame([["00-1", "Kept", 2024, 1, 40]], columns=cols)
    bd, ad = tmp / "wb", tmp / "wa"
    for d, f in ((bd, before), (ad, after)):
        d.mkdir(parents=True, exist_ok=True)
        f.to_csv(d / "nflverse_stats_player_week_2024.csv", index=False)
    drift = N.diff_nflverse_cache(bd, ad)
    return _ok("a withdrawn scoring row escalates",
               (drift.is_significant(0, 2026) or "").startswith("NFLverse added / withdrew 1"),
               str(drift.is_significant(0, 2026)))


def check_directory_churn_is_not_games_moving(tmp):
    """`nflverse_player_ids.csv` has no season: it is a player DIRECTORY, and it
    gains and loses rows whenever upstream re-syncs its list. Counting that as
    games appearing reported 1365 games moving in a week where none did."""
    drift = N.Drift(compared=True)
    drift.files.append(N.FileDrift(name="nflverse_player_ids.csv",
                                  added_rows=682, removed_rows=678))
    ok = _ok("directory churn is not significant",
             drift.is_significant(0, 2026) is None, str(drift.is_significant(0, 2026)))
    drift.files.append(N.FileDrift(name="nflverse_stats_player_week_2024.csv",
                                  added_rows=3, removed_rows=1,
                                  scoring_rows_moved=4))
    reason = drift.is_significant(0, 2026)
    ok &= _ok("a completed season's production moving still is",
              reason is not None and "4 scoring row(s)" in reason, str(reason))
    return ok


def check_current_season_roster_churn_is_not_significant(tmp):
    """The in-progress season's weekly roster file gains rows every time somebody
    is signed. That is not history moving — escalating it is how a quiet August
    week led with a red flag.

    The rows here carry production (`scoring_rows_moved`), so the ONLY thing
    keeping them quiet is that they are the in-progress season; the season gate
    is what this pins. Blank rows in a completed season are a separate case with
    its own check.
    """
    d = N.Drift(compared=True)
    d.files.append(N.FileDrift(name="nflverse_weekly_rosters_2026.csv",
                               changed_cells=4416, changed_rows=699, added_rows=17,
                               scoring_rows_moved=17))
    ok = _ok("routine in-progress-season roster churn is not escalated",
             d.is_significant(0, current_season=2026) is None,
             str(d.is_significant(0, current_season=2026)))
    ok &= _ok("a COMPLETED season gaining scoring rows still is",
              "added / withdrew" in (d.is_significant(0, current_season=2027) or ""),
              str(d.is_significant(0, current_season=2027)))
    ok &= _ok("and with no season known, the old behaviour holds",
              "added / withdrew" in (d.is_significant(0) or ""), str(d.is_significant(0)))
    ok &= _ok("the file's season is read off its name",
              d.files[0].season == 2026, str(d.files[0].season))
    return ok


def check_pool_columns_track_the_builds_scoring_inputs(_tmp):
    """POOL_COLUMNS decides whether a revision counts as re-seating the league
    pools, so it has to stay in step with the columns the build actually turns
    into points (`lotg._LEAGUE_SCORE_MAP` / `_LEAGUE_SCORE_BONUS`)."""
    import ast
    src = ast.parse((_ROOT / "src" / "lotg.py").read_text())
    scoring = set()
    for node in ast.walk(src):
        if not isinstance(node, ast.Assign):
            continue
        names = {t.id for t in node.targets if isinstance(t, ast.Name)}
        if "_LEAGUE_SCORE_MAP" in names:
            for v in ast.literal_eval(node.value).values():
                scoring.update(v)
        elif "_LEAGUE_SCORE_BONUS" in names:
            for _k, col, _thr in ast.literal_eval(node.value):
                scoring.add(col)
    missing = sorted(scoring - N.POOL_COLUMNS)
    ok = _ok("every scoring input is pool-relevant", not missing, f"missing={missing}")
    # and nothing the build no longer scores is: a revision to a column that
    # moves no score (the old split fumble counts) re-seats no pool
    stale = sorted(N._SCORING_COLS - scoring)
    ok &= _ok("no column the build no longer scores is counted as one", not stale, f"stale={stale}")
    ok &= _ok("so is the position label", {"position", "position_group"} <= N.POOL_COLUMNS)
    return ok


def check_trade_chain_columns_are_build_volatile(_tmp):
    """Chain-of-custody columns answer "where did these assets end up" as of
    TODAY, so any new trade rewrites them on every deal the assets descend from.
    One 2026-08 trade rewrote three 2024-25 trade rows. Their fixed-fact
    siblings must stay under the immutability check."""
    from lotg_support.volatile_columns import is_volatile_column as vol
    volatile = ["Assets retained now", "Assets traded away", "Assets dropped to FA",
                "Return from trades", "Additional assets traded away in those deals",
                "Return from trades of trades...of trades. Keep going until present day"]
    frozen = ["Assets received", "Assets sent", "Number of assets traded away",
              "Number of assets received", "Total number of assets in trade"]
    ok = _ok("chain-of-custody columns are volatile",
             all(vol(c) for c in volatile), str([c for c in volatile if not vol(c)]))
    ok &= _ok("the deal's own contents and counts are not",
              not any(vol(c) for c in frozen), str([c for c in frozen if vol(c)]))
    return ok


# --- the 2026-08-12 email: what folding alone could not reach ---------------
def check_nflverse_alias_table_bridges_sleeper_spellings(tmp):
    """Some players are spelled differently upstream in a way no folding fixes.
    NFLverse publishes the other spellings itself, in nflverse_player_ids.csv —
    display_name "Bam Knight" carries football_name "Zonovan"; "Nyheim Hines"
    carries short_name "N.Miller-Hines". Both are what our exports say."""
    d = tmp / "al"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([
        {"gsis_id": "00-0037157", "display_name": "Bam Knight", "first_name": "Bam",
         "common_first_name": "Bam", "football_name": "Zonovan",
         "last_name": "Knight", "short_name": "Z.Knight"},
        {"gsis_id": "00-0034367", "display_name": "Nyheim Hines", "first_name": "Nyheim",
         "common_first_name": "Nyheim", "football_name": "Nyheim",
         "last_name": "Hines", "short_name": "N.Miller-Hines"},
        {"gsis_id": "00-0039901", "display_name": "Kimani Vidal", "first_name": "Kimani",
         "common_first_name": "Kimani", "football_name": "Kimani",
         "last_name": "Vidal", "short_name": "K.Vidal"},
    ]).to_csv(d / "nflverse_player_ids.csv", index=False)

    al = N.load_name_aliases(d)
    ok = _ok("Sleeper's 'Zonovan Knight' reaches upstream's 'Bam Knight'",
             bool(N.name_variants("Zonovan Knight") & al["00-0037157"]))
    ok &= _ok("and 'Nyheim Miller-Hines' reaches 'Nyheim Hines'",
              bool(N.name_variants("Nyheim Miller-Hines") & al["00-0034367"]))
    ok &= _ok("the published spelling still matches too",
              bool(N.name_variants("Bam Knight") & al["00-0037157"]))
    ok &= _ok("a pick label's short form resolves",
              bool(N.name_variants("K. Vidal") & al["00-0039901"]))
    ok &= _ok("no alias file -> empty table, not a crash", N.load_name_aliases(tmp / "nope") == {})

    # End to end: the stats file prints "Bam Knight", our export says "Zonovan
    # Knight", and the row must still be attributed.
    stats = pd.DataFrame([["00-0037157", "Bam Knight", 2022, 5, 24, 0]],
                         columns=["player_id", "player_display_name", "season",
                                  "week", "receiving_yards", "rushing_first_downs"])
    nb, na = tmp / "nb", tmp / "na"
    for p, yards in ((nb, 24), (na, 23)):
        p.mkdir(parents=True, exist_ok=True)
        s = stats.copy(); s.loc[0, "receiving_yards"] = yards
        s.to_csv(p / "nflverse_stats_player_week_2022.csv", index=False)
    (na / "nflverse_player_ids.csv").write_text((d / "nflverse_player_ids.csv").read_text())
    drift = N.diff_nflverse_cache(nb, na)

    base_py = pd.DataFrame({"Player": ["Zonovan Knight"], "Year": ["2022"],
                            "Points (full season)": ["57.10"]})
    cur_py = base_py.copy(); cur_py.loc[0, "Points (full season)"] = "57.00"
    pw = pd.DataFrame({"Player": ["Zonovan Knight"], "Team": ["T"],
                       "Year": ["2022"], "Week": ["5"]})
    rep, attributed = _audit(tmp / "e2e", cur_py, pw, base_py, pw, drift)
    ok &= _ok("the Sleeper-spelled row is attributed", attributed == 1,
              f"attributed={attributed}\n{rep.render()}")
    ok &= _ok("and not flagged", rep.confirmed == 0, rep.render())
    return ok


def check_traded_picks_name_the_player_they_became(tmp):
    """A trade of nothing but draft picks writes its players as "2024 4.06(K.
    Vidal)". The PPG columns are computed from those players, but the asset
    string folds to nothing a name can match, so 11 such trades were flagged."""
    ok = _ok("the pick's player is pulled out of the label",
             bool(A.NflverseAttribution._names_in("2024 4.06(K. Vidal)")
                  & N.name_variants("K. Vidal")))
    ok &= _ok("plain players still work",
              bool(A.NflverseAttribution._names_in("Mike Gesicki; Allen Lazard")
                   & N.name_variants("Allen Lazard")))

    base_tr = pd.DataFrame({
        "Team": ["BROsenzweig", "LWebs53"], "Team's traded with 1": ["shmuel256", "x"],
        "Date": ["2024-07-13 18:51:36", "2024-01-01 00:00:00"], "Season": ["2024", "2024"],
        "Assets received": ["2024 4.06(K. Vidal)", "2024 4.09(Q. Nobody)"],
        "Assets sent": ["2024 4.07(T. Tracy)", "2024 4.10(Z. Nobody)"],
        "Avg PPG of received players on team": ["6.7826", "1.0"]})
    cur_tr = base_tr.copy()
    cur_tr["Avg PPG of received players on team"] = ["6.8261", "1.5"]
    pw = pd.DataFrame({"Player": ["Kimani Vidal"], "Team": ["T"],
                       "Year": ["2024"], "Week": ["1"]})

    drift = N.Drift(compared=True)
    drift.players |= N.name_variants("K. Vidal") | N.name_variants("T. Tracy")

    cur_d, base_d = tmp / "tc", tmp / "tb"
    for dd, tr in ((cur_d, cur_tr), (base_d, base_tr)):
        dd.mkdir(parents=True, exist_ok=True)
        tr.to_csv(dd / "trades.csv", index=False)
        pw.to_csv(dd / "player_week.csv", index=False)
    cur = {n: A._read(cur_d, n) for n in A.SHEETS}
    base = {n: A._read(base_d, n) for n in A.SHEETS}
    rep = A.Report()
    attributed = A.audit_diffs(cur, base, 2026, rep, A.NflverseAttribution(drift, cur))
    text = rep.render()
    ok &= _ok("the revised pick's trade is withheld", "BROsenzweig" not in text, text)
    ok &= _ok("a trade of picks upstream never touched still flags", "LWebs53" in text, text)
    ok &= _ok("one row attributed", attributed == 1, f"attributed={attributed}")
    return ok


def check_added_columns_are_a_stale_pin_not_a_breakage(_tmp):
    """Three sheets came back red for "columns reordered" because a feature PR
    added 8 columns mid-sheet and the pin hadn't caught up. Nothing was lost —
    that is a pin to refresh, not history coming unfrozen. A real shuffle, and
    a column actually going missing, still flag."""
    pinned = ["A", "B", "C", "D"]
    ok = _ok("inserting new columns keeps the pinned order",
             A._only_insertions(["A", "NEW", "B", "C", "D2", "D"], pinned))
    ok &= _ok("swapping two pinned columns does not",
              not A._only_insertions(["B", "A", "C", "D"], pinned))
    ok &= _ok("a dropped pinned column does not",
              not A._only_insertions(["A", "B", "D"], pinned))

    import json, tempfile, pathlib
    # audit_schema reads a column-only frame as a missing sheet, so give each
    # one a row — otherwise every case below "passes" for the wrong reason.
    def sheet(cols):
        return pd.DataFrame([{c: "1" for c in cols}], columns=cols)

    real = A._SCHEMA_BASELINE
    tmpf = pathlib.Path(tempfile.mkdtemp()) / "schema.json"
    tmpf.write_text(json.dumps({"team_year": pinned}))
    A._SCHEMA_BASELINE = tmpf
    try:
        rep = A.Report()
        A.audit_schema({"team_year": sheet(["A", "B", "NEW", "C", "D"])}, rep)
        # A column that is not in the pin is a change to the shape of what we
        # ship. The audit cannot tell a feature PR from an accident, so it says
        # so and the pin is refreshed deliberately rather than by default.
        ok &= _ok("an insertion is flagged, naming the column and the fix",
                  rep.confirmed == 1 and "NEW" in rep.render()
                  and "--update-schema" in rep.render(), rep.render())
        ok &= _ok("and says to re-pin", "--update-schema" in rep.render(), rep.render())

        rep2 = A.Report()
        A.audit_schema({"team_year": sheet(["B", "A", "C", "D"])}, rep2)
        ok &= _ok("a genuine reorder still flags", rep2.confirmed == 1, rep2.render())
        ok &= _ok("and says so", "reordered" in rep2.render(), rep2.render())

        rep3 = A.Report()
        A.audit_schema({"team_year": sheet(["A", "B", "C"])}, rep3)
        ok &= _ok("a missing column still flags", rep3.confirmed == 1, rep3.render())
        ok &= _ok("naming what is gone", "column(s) gone" in rep3.render(), rep3.render())
    finally:
        A._SCHEMA_BASELINE = real
    return ok


def run_all() -> bool:
    all_ok = True
    tests = [
        check_diff_finds_and_locates_revisions,
        check_no_change_reads_clean,
        check_missing_snapshot_is_not_a_finding,
        check_structural_drift_is_significant,
        check_volume_threshold_is_significant,
        check_audit_withholds_attributable_rows,
        check_no_drift_means_everything_still_flags,
        check_downstream_rows_follow_the_player,
        check_added_removed_rows_are_never_attributed,
        check_name_suffixes_do_not_break_attribution,
        check_alltime_pool_columns_follow_a_position_relabel,
        check_season_pool_columns_are_scoped_to_their_season,
        check_career_columns_follow_an_earlier_seasons_revision,
        check_current_season_roster_churn_is_not_significant,
        check_alltime_rows_are_attributable_at_all,
        check_alltime_usage_columns_follow_the_players_revision,
        check_alltime_rows_still_flag_an_unexplained_column,
        check_pick_year_labels_that_are_not_years_resolve,
        check_sheet_rank_columns_ride_the_pool,
        check_event_and_upstream_explanations_compose,
        check_the_nflverse_breakdown_is_not_a_findings_evidence,
        check_directory_churn_is_not_games_moving,
        check_blank_rows_appearing_are_not_a_production_change,
        check_a_scoring_row_appearing_still_escalates,
        check_a_withdrawn_scoring_row_escalates_too,
        check_pool_columns_track_the_builds_scoring_inputs,
        check_trade_chain_columns_are_build_volatile,
        check_nflverse_alias_table_bridges_sleeper_spellings,
        check_traded_picks_name_the_player_they_became,
        check_added_columns_are_a_stale_pin_not_a_breakage,
        lambda _t: check_significant_drift_flags_in_the_report(_t),
    ]
    with tempfile.TemporaryDirectory() as d:
        for i, t in enumerate(tests):
            print(f"\n{getattr(t, '__name__', 'check_significant_drift_flags_in_the_report')}:")
            all_ok &= bool(t(Path(d) / f"t{i}"))
    print("\n" + ("ALL PASS" if all_ok else "SOME FAILED"))
    return all_ok


def test_files_only_the_tests_download_are_not_new():
    """The contract tests fetch 2010-17 weekly stats after the build has saved
    its cache; every health email since called them 8 new files."""
    with tempfile.TemporaryDirectory() as t:
        before, after = Path(t) / "before", Path(t) / "after"
        for d in (before, after):
            d.mkdir()
            (d / "nflverse_stats_player_week_2018.csv").write_text("player_id,season,week\na,2018,1\n")
        for y in range(2010, 2018):
            (after / f"nflverse_stats_player_week_{y}.csv").write_text("player_id\na\n")
        d = N.diff_nflverse_cache(before, after)
        assert d.compared and d.new_files == [] and not d.any_change, d.new_files
        # A file that really is new is still reported, and by name.
        (after / "nflverse_stats_player_week_2027.csv").write_text("player_id\na\n")
        (after / "nflverse_injuries_2015.csv").write_text("gsis_id\na\n")
        d = N.diff_nflverse_cache(before, after)
        assert d.new_files == ["nflverse_injuries_2015.csv", "nflverse_stats_player_week_2027.csv"]
        assert "2 new file(s) (nflverse_injuries_2015.csv, " in d.summary(), d.summary()
        # The one-line clean email names it too.
        import send_audit_email as E
        _s, html, issues = E.render_email([], {}, True, d)
        assert not issues and "nflverse_injuries_2015.csv" in html
        # A build-read season that vanishes is still structural.
        (after / "nflverse_stats_player_week_2018.csv").unlink()
        assert N.diff_nflverse_cache(before, after).missing_files


def test_nflverse_drift():
    assert run_all()


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)
