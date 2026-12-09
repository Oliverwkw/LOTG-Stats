"""Guards for `lotg_support.projections` — the Sleeper / Claude / Enhanced
Projection columns [per user, 2026-10-07].

The synthetic checks pin the rules: league scoring of projected stats, a
Sleeper row with no projected points is NO projection (never 0), a known-out
player projects 0 under all three, Sleeper falls back to the weakened model then
Claude, the team projection carries the semifinal bonus, one player award a week
with an alphabetical tie-break (team ties all win), and the rollups. The data
checks run over the committed exports once a build has written the columns:
completed seasons only.

Run: python tests/test_projections.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from lotg_support import projections as P  # noqa: E402
from lotg_support import inquiry as Q  # noqa: E402

_HAVE_EXPORTS = (_ROOT / "exports" / "player_week.csv").exists()


def _skip(reason: str) -> bool:
    print(f"  SKIP — {reason}")
    return True


def test_column_names():
    assert P.WEEK_COLUMNS[:6] == ("Sleeper Projection", "Points above Sleeper Projection",
                                  "Overachiever (Sleeper Projection)", "Underachiever (Sleeper Projection)",
                                  "Overachiever (Sleeper Projection) streak",
                                  "Underachiever (Sleeper Projection) streak")
    assert len(P.WEEK_COLUMNS) == 18 and len(P.LEAGUE_WEEK_COLUMNS) == 6
    assert "Times as Overachiever (Enhanced Projection)" in P.rollup_columns("Times as ")
    assert "Avg Points above Claude Projection" in P.rollup_columns(None)
    assert not any("achiever" in c for c in P.rollup_columns(None))     # league: totals only


def test_ids_match_however_the_table_was_loaded():
    # The build reads the DynastyProcess id table with numeric dtypes: 4837248
    # comes back as "4837248.0". Unnormalised, ESPN / FantasyPros never matched
    # a player (branch run 683: outside-source coverage 77% instead of 99%, and
    # the model fit on near-duplicate columns blew up — Justin Fields 2024 wk 12
    # projected 23.9 as a backup).
    num = pd.Series([4837248.0, np.nan, 28013.0])
    assert P._id_str(num).tolist()[0] == "4837248" and pd.isna(P._id_str(num).tolist()[1])
    assert P._id_str(num.astype(str)).fillna("-").tolist() == P._id_str(num).fillna("-").tolist()


def test_scoring_uses_the_league_table():
    stats = pd.DataFrame([{"pass_yd": 250, "pass_td": 2, "rec": 5, "rec_yd": 60, "kr_yd": 99}])
    table = {"pass_yd": 0.04, "pass_td": 4, "rec": 1, "rec_yd": 0.1}
    assert abs(P.score_stats(stats, table).iloc[0] - (10 + 8 + 5 + 6)) < 1e-9


def _frame(rows):
    return pd.DataFrame(rows, columns=["Year", "Week", "Team", "Player", "Starter/Bench", "Points",
                                       "Sleeper Projection", "Claude Projection", "Enhanced Projection"])


def test_player_awards_ties_all_win():
    pw = _frame([(2025, 1, "A", "Zed", "Starter", 30.0, 10.0, 10.0, 10.0),   # +20
                 (2025, 1, "B", "Amy", "Starter", 25.0, 5.0, 5.0, 5.0),      # +20 (tie: both win, user rule 2026-11-18)
                 (2025, 1, "B", "Bob", "Starter", 2.0, 15.0, 15.0, 15.0),    # −13
                 (2025, 1, "B", "Out", "Starter", 0.0, 0.0, 0.0, 0.0),       # known out: never Underachiever
                 (2025, 1, "A", "Ben", "Bench", 40.0, 5.0, 5.0, 5.0)])       # bench: not eligible
    out = pd.Series([False, False, False, True, False])
    aw = P.player_week_awards(pw, out)
    for x in P.NAMES:
        assert aw[P.over_col(x)].tolist() == [1, 1, 0, 0, 0]
        assert aw[P.under_col(x)].tolist() == [0, 0, 1, 0, 0]


def test_team_projection_carries_the_semifinal_bonus():
    pw = _frame([(2025, 15, "A", "p1", "Starter", 20.0, 15.0, 12.0, 14.0),
                 (2025, 15, "A", "p2", "Starter", 10.0, 10.0, 10.0, 10.0),
                 (2025, 15, "A", "p3", "Bench", 30.0, 9.0, 9.0, 9.0)])
    tw = pd.DataFrame([{"Team": "A", "Year": 2025, "Week": 15, "PF": 35.0}])   # 30 + the +5 bonus
    t = P.team_week_projection(tw, pw)
    assert t.loc[0, "Enhanced Projection"] == 24.0 + 5.0          # starters + bonus, bench ignored
    assert t.loc[0, "Points above Enhanced Projection"] == 6.0     # the bonus is never "above"
    tie = pd.DataFrame({"Team": ["A", "B", "C"], "Year": 2025, "Week": 1,
                        **{P.above_col(x): [5.0, 5.0, -3.0] for x in P.NAMES}})
    aw = P.team_week_awards(tie)
    assert aw[P.over_col("Enhanced")].tolist() == [1, 1, 0] and aw[P.under_col("Enhanced")].tolist() == [0, 0, 1]


def test_rollup_sums_averages_and_counts():
    f = pd.DataFrame({"Team": ["A", "A"], "Year": [2025, 2025],
                      **{P.proj_col(x): [10.0, 20.0] for x in P.NAMES},
                      **{P.above_col(x): [5.0, -1.0] for x in P.NAMES},
                      **{P.over_col(x): [1, 0] for x in P.NAMES}, **{P.under_col(x): [0, 1] for x in P.NAMES}})
    r = P.rollup(f, ["Team", "Year"], "Times ").iloc[0]
    assert r["Enhanced Projection"] == 30.0 and r["Avg Enhanced Projection"] == 15.0
    assert r["Points above Sleeper Projection"] == 4.0 and r["Avg Points above Sleeper Projection"] == 2.0
    assert r["Times Overachiever (Claude Projection)"] == 1 and r["Times Underachiever (Claude Projection)"] == 1


def test_upset_and_opponent_gap():
    tw = pd.DataFrame({"Team": ["A", "B", "C", "D"], "Opponent": ["B", "A", "D", "C"], "Year": 2025, "Week": 1,
                       "Win?": [True, False, True, False],
                       **{P.proj_col(x): [100.0, 110.0, 100.0, 108.0] for x in P.NAMES}})
    g = P.opponent_gaps(tw)
    assert g[P.opp_gap_col("Enhanced")].tolist() == [-10.0, 10.0, -8.0, 8.0]
    # A won 10 behind (an upset); C won only 8 behind (under the 9-point bar)
    assert g["UPST"].tolist() == [1.0, 0.0, 0.0, 0.0]


def test_startsit_difference_uses_the_same_reference():
    pw = pd.DataFrame({"Player ID": ["s", "b"], "Year": 2025, "Week": 3, "Position": ["WR", "WR"],
                       "Starter/Bench": ["Starter", "Bench"], "Reference player ID": ["b", "s"],
                       **{P.proj_col(x): [12.0, 15.0] for x in P.NAMES}})
    m = P.startsit_miss(pw, lambda y, p: 1.0)
    # him minus his reference, like the actual-points pair: the starter was projected
    # 3 under his best bench option, the bench player 3 over the worst starter
    st, be = P.startsit_col("Enhanced", "starter"), P.startsit_col("Enhanced", "bench")
    assert m.loc[0, st] == -3.0 and np.isnan(m.loc[0, be])
    assert m.loc[1, be] == 3.0 and np.isnan(m.loc[1, st])
    assert m.loc[0, P.startsit_col("Claude", "starter", True)] == -3.0
    assert P.startsit_col("Sleeper", "bench") == \
        "Difference in Sleeper Projection from worst benchable starter (if bench)"
    assert P.startsit_name("5-game avg", "starter", True) == \
        "Difference in 5-game avg from best startable bench (if starter) adjusted by position"
    assert len(P.STARTSIT_COLUMNS) == 12 and len(P.FIVE_GAME_STARTSIT_COLUMNS) == 4


def test_startsit_difference_is_na_for_a_zeroed_bench_player():
    # Daniel Jones 2026 wk 13: benched, no snap -> projection zeroed after the games.
    # "0 minus the worst starter" is no lineup call [per user, 2026-12-09].
    pw = pd.DataFrame({"Player ID": ["s", "b", "s2"], "Year": 2026, "Week": 13,
                       "Position": ["WR", "QB", "WR"],
                       "Starter/Bench": ["Starter", "Bench", "Starter"],
                       "Reference player ID": ["b", "s", "b"],
                       "_proj_zeroed": [False, True, True],
                       **{P.proj_col(x): [26.37, 0.0, 0.0] for x in P.NAMES}})
    m = P.startsit_miss(pw, lambda y, p: 1.0)
    for c in P.STARTSIT_COLUMNS:
        assert np.isnan(m.loc[1, c]), c                  # the zeroed bench row: N/A
    # a starter keeps his, zeroed or not: starting a man who did not play is a call
    assert m.loc[0, P.startsit_col("Sleeper", "starter")] == 26.37
    assert m.loc[2, P.startsit_col("Sleeper", "starter")] == 0.0


# --------------------------------------------------------------------------- #
def _data():
    pw = Q.load_sheet("player_week")
    if "Enhanced Projection" not in pw.columns:
        return None
    done = set(Q.completed_seasons())
    return pw[Q.numeric(pw, "Year").isin(done)]


def _dnp_case():
    """A small player_week, its gsis ids, an appearance log and a schedule:
    BUF / CIN 2022 wk 17 is the struck Hamlin game, LV 2026 wk 4 played,
    NYJ 2026 wk 4 on a bye, MIA 2026 wk 4 played but its stats not in yet."""
    pw = pd.DataFrame([
        (2026, 4, "LV", 0.0),    # 0 Mendoza: no stat line, no snap, LV played  -> True
        (2026, 4, "LV", 0.0),    # 1 Cousins: appeared                          -> False
        (2026, 4, "LV", 6.4),    # 2 scored points (a stat line the log missed) -> False
        (2026, 4, "NYJ", 0.0),   # 3 bye                                        -> False
        (2026, 4, "MIA", 0.0),   # 4 MIA's stats have not landed                -> False
        (2022, 17, "CIN", 0.0),  # 5 Ja'Marr Chase, the struck game [per user] -> False
        (2026, 4, "LV", 0.0),    # 6 no gsis id                                 -> False
        (2026, 4, "", 0.0),      # 7 no NFL team (free agent)                   -> False
    ], columns=["Year", "Week", "NFL team", "Points"])
    gsis = pd.Series(["00-M", "00-C", "00-X", "00-J", "00-T", "00-JC", None, "00-F"])
    log = pd.DataFrame([("00-C", 2026, 4, "LV"), ("00-O", 2026, 4, "LV"),
                        ("00-B", 2022, 17, "BUF"), ("00-H", 2022, 17, "CIN")],
                       columns=["gsis_id", "season", "week", "team"])
    games = pd.DataFrame([
        ("2026_04_KC_LV", 2026, "REG", 4, "KC", "LV", np.nan, np.nan),   # score not in the cached schedule yet
        ("2026_04_MIA_BUF", 2026, "REG", 4, "MIA", "BUF", 20.0, 27.0),
        ("2022_17_BUF_CIN", 2022, "REG", 17, "BUF", "CIN", np.nan, np.nan),
    ], columns=["game_id", "season", "game_type", "week", "away_team", "home_team", "away_score", "home_score"])
    return pw, gsis, log, games


def test_did_not_play_rule():
    # [per user, 2026-10-07] no stat line and no offensive snap in a game the
    # team played projects 0 — but never the voided Hamlin game.
    pw, gsis, log, games = _dnp_case()
    assert P.did_not_play(pw, gsis, log, games).tolist() == [True, False, False, False, False, False, False, False]
    # nothing to judge against -> nothing flagged
    assert not P.did_not_play(pw, gsis, log.iloc[0:0], games).any()
    assert not P.did_not_play(pw, gsis, log, games.iloc[0:0]).any()
    # an LV game nflverse already marks as struck would not count either
    struck = games.assign(game_id=games["game_id"].where(games["game_id"] != "2026_04_KC_LV", "2022_17_BUF_CIN"))
    assert not P.did_not_play(pw, gsis, log, struck).any()


def test_qb_cameo_rule():
    # [per user, 2026-10-10] a QB with <= 10% of the snaps and under 1 point did
    # not really play — unless he was his team's QB going in (an early injury
    # is a bust). QBs only; a team's first game reads his last game of last season.
    pw = pd.DataFrame([
        (2024, 8, "CIN", "QB", 0.0),     # 0 Browning: 3 kneels, Burrow had wk 7       -> True
        (2022, 14, "ARI", "QB", 0.66),   # 1 Murray: hurt on the first drive, QB in wk 12 -> False
        (2024, 8, "CIN", "QB", 2.6),     # 2 a cameo that scored                        -> False
        (2024, 8, "CIN", "RB", 0.0),     # 3 not a QB                                   -> False
        (2024, 8, "CIN", "QB", 0.0),     # 4 15% of the snaps: not a cameo              -> False
        (2023, 1, "NYJ", "QB", 0.0),     # 5 Rodgers: team's first game, 100% last year -> False
        (2025, 1, "NYG", "QB", 0.1),     # 6 a rookie with no history                   -> True
    ], columns=["Year", "Week", "NFL team", "Position", "Points"])
    gsis = pd.Series(["B", "M", "X", "R", "Y", "A", "K"])
    snaps = pd.DataFrame([
        ("Q", 2024, 7, "CIN", 1.00), ("B", 2024, 8, "CIN", 0.05), ("Q", 2024, 8, "CIN", 0.95),
        ("X", 2024, 8, "CIN", 0.08), ("R", 2024, 8, "CIN", 0.03), ("Y", 2024, 8, "CIN", 0.15),
        ("M", 2022, 12, "ARI", 1.00), ("M", 2022, 14, "ARI", 0.04),
        ("A", 2022, 18, "GB", 1.00), ("A", 2023, 1, "NYJ", 0.07),
        ("K", 2025, 1, "NYG", 0.02),
    ], columns=["gsis_id", "season", "week", "team", "offense_pct"])
    log = snaps.rename(columns={"offense_pct": "_"})[["gsis_id", "season", "week", "team"]]
    games = pd.DataFrame([
        ("2024_08_PHI_CIN", 2024, "REG", 8, "PHI", "CIN"), ("2022_14_ARI_NE", 2022, "REG", 14, "NE", "ARI"),
        ("2023_01_BUF_NYJ", 2023, "REG", 1, "BUF", "NYJ"), ("2025_01_WAS_NYG", 2025, "REG", 1, "NYG", "WAS"),
    ], columns=["game_id", "season", "game_type", "week", "away_team", "home_team"])
    got = P.did_not_play(pw, gsis, log, games, snaps=snaps).tolist()
    assert got == [True, False, False, False, False, False, True], got
    # [per user, 2026-11-03] the team's games he was KNOWN OUT are skipped:
    # Lamar Jackson 2026 wk 8 (out wks 5-7, BAL's QB in wk 4, 1 snap) is a bust,
    # not a cameo; without `out` the wk 7 backup's game reads him as a backup.
    # Browning (healthy, not out in wk 7) stays a cameo.
    pw2 = pd.DataFrame([
        (2026, 4, "BAL", "QB", 20.0), (2026, 5, "BAL", "QB", 0.0), (2026, 6, "BAL", "QB", 0.0),
        (2026, 7, "BAL", "QB", 0.0), (2026, 8, "BAL", "QB", 0.0), (2024, 8, "CIN", "QB", 0.0),
    ], columns=["Year", "Week", "NFL team", "Position", "Points"])
    gsis2 = pd.Series(["L", "L", "L", "L", "L", "B"])
    out2 = pd.Series([False, True, True, True, False, False])
    snaps2 = pd.DataFrame([
        ("L", 2026, 4, "BAL", 0.52), ("H", 2026, 4, "BAL", 0.48), ("H", 2026, 5, "BAL", 1.0),
        ("H", 2026, 6, "BAL", 1.0), ("H", 2026, 7, "BAL", 1.0), ("L", 2026, 8, "BAL", 0.02),
        ("H", 2026, 8, "BAL", 0.98), ("Q", 2024, 7, "CIN", 1.0), ("B", 2024, 8, "CIN", 0.05),
        ("B", 2023, 18, "CIN", 1.0),
    ], columns=["gsis_id", "season", "week", "team", "offense_pct"])
    log2 = snaps2[["gsis_id", "season", "week", "team"]]
    games2 = pd.DataFrame([(f"2026_{w:02d}_BAL", 2026, "REG", w, "X", "BAL") for w in (4, 5, 6, 7, 8)]
                          + [("2024_08_PHI_CIN", 2024, "REG", 8, "PHI", "CIN")],
                          columns=["game_id", "season", "game_type", "week", "away_team", "home_team"])
    got = P.did_not_play(pw2, gsis2, log2, games2, snaps=snaps2, out=out2).tolist()
    assert got[4] is False and got[5] is True, got
    # out for EVERY earlier game: last season counts only for the same team
    # (Quinn Ewers 2026 wk 3: JAX backup, out wks 1-2, MIA's starter in 2025)
    pw3 = pd.DataFrame([(2026, 1, "JAX", "QB", 0.0), (2026, 2, "JAX", "QB", 0.0), (2026, 3, "JAX", "QB", 0.0),
                        (2026, 3, "BAL", "QB", 0.0)], columns=["Year", "Week", "NFL team", "Position", "Points"])
    snaps3 = pd.DataFrame([("E", 2025, 18, "MIA", 1.0), ("T", 2026, 1, "JAX", 1.0), ("T", 2026, 2, "JAX", 1.0),
                           ("E", 2026, 3, "JAX", 0.05), ("T", 2026, 3, "JAX", 0.95),
                           ("L", 2025, 18, "BAL", 1.0), ("H", 2026, 1, "BAL", 1.0), ("H", 2026, 2, "BAL", 1.0),
                           ("L", 2026, 3, "BAL", 0.02), ("H", 2026, 3, "BAL", 0.98)],
                          columns=["gsis_id", "season", "week", "team", "offense_pct"])
    games3 = pd.DataFrame([(f"2026_{w:02d}_{t}", 2026, "REG", w, "X", t) for w in (1, 2, 3) for t in ("JAX", "BAL")],
                          columns=["game_id", "season", "game_type", "week", "away_team", "home_team"])
    pw3x = pd.concat([pw3, pd.DataFrame([(2026, 1, "BAL", "QB", 0.0), (2026, 2, "BAL", "QB", 0.0)],
                                        columns=pw3.columns)], ignore_index=True)
    g3 = pd.Series(["E", "E", "E", "L", "L", "L"])
    o3 = pd.Series([True, True, False, False, True, True])
    got = P.did_not_play(pw3x, g3, snaps3[["gsis_id", "season", "week", "team"]], games3,
                         snaps=snaps3, out=o3).tolist()
    assert got[2] is True and got[3] is False, got
    assert P.did_not_play(pw2, gsis2, log2, games2, snaps=snaps2).tolist()[4] is True
    # without snap shares only the no-appearance half runs: nothing here
    assert not P.did_not_play(pw, gsis, log, games).any()


def test_backup_qb_rule():
    # [per user, 2026-11-28] a QB whose team started someone else is a backup;
    # project() zeroes him only where Sleeper has no projection (Mac Jones 2026
    # wk 11: 6 snaps behind Purdy, fallback-projected 12.53).
    pw = pd.DataFrame([
        (2026, 11, "SF", "QB"),    # 0 Mac Jones, Purdy started            -> True
        (2026, 11, "SF", "QB"),    # 1 Purdy himself                       -> False
        (2026, 11, "SF", "RB"),    # 2 not a QB                            -> False
        (2026, 12, "SF", "QB"),    # 3 game not played yet (no score/log)  -> False
        (2026, 11, "MIN", "QB"),   # 4 no starter id in the schedule       -> False
        (2026, 11, "SF", "QB"),    # 5 no gsis id                          -> False
        (2026, 12, "LV", "QB"),    # 6 no score yet but LV's stats landed  -> True
    ], columns=["Year", "Week", "NFL team", "Position"])
    gsis = pd.Series(["MJ", "BP", "CM", "MJ", "KC", None, "FM"])
    games = pd.DataFrame([
        ("2026_11_MIN_SF", 2026, "REG", 11, "MIN", "SF", 20.0, 24.0, None, "BP"),
        ("2026_12_SF_X", 2026, "REG", 12, "X", "SF", np.nan, np.nan, "XQ", "BP"),
        ("2026_12_LV_Y", 2026, "REG", 12, "Y", "LV", np.nan, np.nan, "YQ", "GS"),
    ], columns=["game_id", "season", "game_type", "week", "away_team", "home_team",
                "away_score", "home_score", "away_qb_id", "home_qb_id"])
    log = pd.DataFrame([("GS", 2026, 12, "LV")], columns=["gsis_id", "season", "week", "team"])
    got = P.backup_qb(pw, gsis, games, appeared=log).tolist()
    assert got == [True, False, False, False, False, False, True], got
    # [2026-11-28] a listed starter with no snap is a bad listing: nflverse has
    # Flacco for IND 2024 wk 11, Richardson took every snap -> nobody flagged
    snaps = pd.DataFrame([("BP", 2026, 11, "SF", 0.89), ("MJ", 2026, 11, "SF", 0.11),
                          ("GS", 2026, 12, "LV", 1.0)],
                         columns=["gsis_id", "season", "week", "team", "offense_pct"])
    assert P.backup_qb(pw, gsis, games, appeared=log, snaps=snaps).tolist() == got
    ar = pd.DataFrame([(2024, 11, "IND", "QB")], columns=["Year", "Week", "NFL team", "Position"])
    ind = pd.DataFrame([("2024_11_IND_NYJ", 2024, "REG", 11, "IND", "NYJ", 28.0, 27.0, "JF", "AR2")],
                       columns=games.columns)
    ind_snaps = pd.DataFrame([("AR", 2024, 11, "IND", 1.0)], columns=snaps.columns)
    assert P.backup_qb(ar, pd.Series(["AR"]), ind).tolist() == [True]       # the bad listing alone
    assert P.backup_qb(ar, pd.Series(["AR"]), ind, snaps=ind_snaps).tolist() == [False]
    # a schedule without the starter columns flags nothing
    assert not P.backup_qb(pw, gsis, games.drop(columns=["home_qb_id", "away_qb_id"])).any()


def test_exports_backup_qb_projects_zero():
    # On a build with the rule: Mac Jones 2026 wks 2 and 11 (Purdy started,
    # Sleeper had no projection) project 0 under all three; Purdy does not.
    if not _HAVE_EXPORTS:
        return _skip("no exports")
    log = _ROOT / "exports" / "raw" / "build_debug.log"
    if not log.exists() or "unprojected backup-QB weeks zeroed" not in log.read_text(errors="ignore"):
        return _skip("exports predate the backup-QB rule")
    pw = _data()
    if pw is None:
        return _skip("exports predate the projection columns")
    yr, wk = Q.numeric(pw, "Year"), Q.numeric(pw, "Week")
    for x in P.NAMES:
        v = Q.numeric(pw, P.proj_col(x))
        assert (v[(pw["Player"] == "Mac Jones") & (yr == 2026) & wk.isin([2, 11])] == 0).all(), x
        assert (v[(pw["Player"] == "Brock Purdy") & (yr == 2026) & (wk == 11)] > 0).all(), x


def test_exports_did_not_play_projects_zero():
    # On a build with the rule (its log line says so): Desmond Ridder's 2022
    # weeks 1-13 (no snap behind Mariota) and Jake Browning's 2024 weeks 1-8
    # (wk 8: a 3-kneel QB cameo) project 0 under all three; Kyler Murray's 2022
    # wk 14 (hurt on the first drive) does not, nor does Ja'Marr Chase's start in
    # the voided 2022 wk 17 game [per user].
    if not _HAVE_EXPORTS:
        return _skip("no exports")
    log = _ROOT / "exports" / "raw" / "build_debug.log"
    if not log.exists() or "did-not-play weeks zeroed" not in log.read_text(errors="ignore"):
        return _skip("exports predate the did-not-play rule")
    pw = _data()
    if pw is None:
        return _skip("exports predate the projection columns")
    yr, wk = Q.numeric(pw, "Year"), Q.numeric(pw, "Week")
    row = lambda n, y: (pw["Player"] == n) & (yr == y)
    for x in P.NAMES:
        v = Q.numeric(pw, P.proj_col(x))
        assert (v[row("Desmond Ridder", 2022) & wk.between(1, 13)] == 0).all(), x
        assert (v[row("Jake Browning", 2024) & wk.between(1, 8)] == 0).all(), x
        assert (v[row("Kyler Murray", 2022) & (wk == 14)] > 0).all(), x
        assert (v[row("Ja'Marr Chase", 2022) & (wk == 17)] > 0).all(), x


def test_exports_projection_accuracy():
    # Enhanced is the best broad-use projection: on completed seasons' starters it
    # must beat the Claude projection on RMSE and stay unbiased (2020-25 at build
    # time: Enhanced 8.01 / 0.00, Claude 8.29 / −1.27).
    if not _HAVE_EXPORTS:
        return _skip("no exports")
    pw = _data()
    if pw is None:
        return _skip("exports predate the projection columns")
    st = pw[pw["Starter/Bench"].astype(str) == "Starter"]
    pts = Q.numeric(st, "Points")
    rmse = {x: float(np.sqrt(((Q.numeric(st, P.proj_col(x)) - pts) ** 2).mean())) for x in P.NAMES}
    bias = float((Q.numeric(st, P.proj_col("Enhanced")) - pts).mean())
    print(f"  starters RMSE {({k: round(v, 3) for k, v in rmse.items()})}, Enhanced bias {bias:+.2f}")
    assert rmse["Enhanced"] < rmse["Claude"] and rmse["Enhanced"] < 8.2
    # and it must clearly beat Sleeper alone (8.006 v 8.103 when every source
    # joins; a broken source join left only 8.058 v 8.103)
    assert rmse["Sleeper"] - rmse["Enhanced"] > 0.06, rmse
    assert abs(bias) < 0.3


def test_exports_rules_hold():
    if not _HAVE_EXPORTS:
        return _skip("no exports")
    pw = _data()
    if pw is None:
        return _skip("exports predate the projection columns")
    flag = pd.Series(False, index=pw.index)
    for c in ("Bye?", "Injury?", "Suspension?"):
        if c in pw.columns:
            flag = flag | pw[c].astype(str).str.lower().isin(("true", "1", "1.0"))
    out = flag & (Q.numeric(pw, "Points").fillna(0) == 0)
    for x in P.NAMES:
        v = Q.numeric(pw, P.proj_col(x))
        assert (v[out] == 0).all(), (x, "a known-out week must project 0")
        assert v.notna().mean() > 0.99, (x, "coverage")
        diff = Q.numeric(pw, "Points") - v
        assert ((Q.numeric(pw, P.above_col(x)) - diff).abs().fillna(0) < 0.011).all()
        # exactly one Overachiever per week among starters
        n = pw.assign(a=Q.numeric(pw, P.over_col(x)).fillna(0)).groupby(["Year", "Week"]).a.sum()
        assert (n == 1).all(), (x, n[n != 1].head())


def test_exports_sleeper_boldness():
    # Boldness judged on the Sleeper Projection [per user, 2026-10-07]: never
    # negative, starters only, and the lineup version never negative.
    if not _HAVE_EXPORTS:
        return _skip("no exports")
    pw = Q.load_sheet("player_week")
    if "Sleeper Boldness" not in pw.columns:
        return _skip("exports predate Sleeper Boldness")
    v = Q.numeric(pw, "Sleeper Boldness")
    bench = pw["Starter/Bench"].astype(str) != "Starter"
    assert (v.dropna() >= 0).all() and v[bench].isna().all()
    tw = Q.load_sheet("team_week")
    # the Combined projection columns keep the matchup convention: the loser's row
    # points at the winner's ("winner"), never blank (branch run 689 blanked it)
    cmb = tw["Combined Enhanced Projection"].astype(str)
    assert (cmb.isin(["winner"]) | Q.numeric(tw, "Combined Enhanced Projection").notna()).mean() > 0.99
    lb = Q.numeric(tw, "Sleeper Lineup Boldness")
    assert (lb.dropna() >= 0).all() and lb.notna().mean() > 0.9


def test_exports_claude_hardship():
    # Hardship (Claude Projections) [per user, 2026-10-07]: never negative, the
    # starter-adjusted one never above it, a loss flip only on a loss and a win
    # flip only on a win — and it is NOT zero wherever Hardship is not (the
    # out-week trap: a projection read after the known-out zeroing is 0).
    if not _HAVE_EXPORTS:
        return _skip("no exports")
    tw = Q.load_sheet("team_week")
    cp = " (Claude Projections)"
    if "Hardship" + cp not in tw.columns:
        return _skip("exports predate Hardship (Claude Projections)")
    h, sa = Q.numeric(tw, "Hardship" + cp), Q.numeric(tw, "Starter-adjusted Hardship" + cp)
    assert (h >= 0).all() and (sa <= h + 0.01).all()
    old = Q.numeric(tw, "Hardship")
    assert ((old > 5) & (h == 0)).mean() < 0.02, "Claude hardship reads 0 where Hardship is not"
    won = tw["Win?"].astype(str).str.lower().isin(("true", "1", "1.0"))
    flag = lambda c: tw[c + cp].astype(str).str.lower().isin(("true", "1", "1.0"))
    assert not (flag("Loss from hardship?") & won).any()
    assert not (flag("Win from hardship (2-sided)?") & ~won).any()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    print("ok")
