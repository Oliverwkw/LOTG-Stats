"""2026+ two-week-final playoff rule (src/lotg.py pure helpers).

From 2026 the fantasy playoffs open with a one-week Semifinal (week 15, as in
2020) and close with a TWO-week Final: weeks 16 & 17 are one combined round for
the championship and every other bracket, decided by combined points-for. Earlier
seasons keep their one-week final (2020 also starts week 15 but its final is
week 16 only).

These guard the pure decision helpers that gate that behavior:
  * _finals_weeks       -> which week(s) form the final round
  * _matchup_stage      -> SEMIS / FINALS / None per week
  * _is_second_finals_week -> the week-17 leg that additive win stats skip
  * _champions_by_year  -> no champion between the legs (2026 wk16 digest)
  * _game_margins       -> the week's margins without needing a result
  * _is_pending_final_week -> leg 1 was played even though Win? is blank

Run: python tests/test_two_week_final.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))
sys.path.insert(0, str(_ROOT / "src"))

import pandas as pd  # noqa: E402

from lotg import (  # noqa: E402
    FIRST_TWO_WEEK_FINAL_SEASON,
    _champions_by_year,
    _fill_missing_values,
    _final_round_pending,
    _finals_weeks,
    _game_margins,
    _is_pending_final_week,
    _is_second_finals_week,
    _matchup_stage,
    _finish_is_known,
    _once_per_round,
    _whole_win_flags,
)


def test_constant_is_2026():
    assert FIRST_TWO_WEEK_FINAL_SEASON == 2026


def test_finals_weeks_pre_2026_single_week():
    # 2021-2025: playoff_start 16 -> single finals week 17.
    assert _finals_weeks(16, 2025) == [17]
    # 2020: playoff_start 15 -> single finals week 16 (NOT two weeks).
    assert _finals_weeks(15, 2020) == [16]


def test_finals_weeks_2026_two_weeks():
    # 2026+: playoff_start 15 -> finals weeks 16 & 17.
    assert _finals_weeks(15, 2026) == [16, 17]
    assert _finals_weeks(15, 2027) == [16, 17]


def test_finals_weeks_no_playoff_start():
    assert _finals_weeks(None, 2026) == []
    assert _finals_weeks(0, 2026) == []


def test_matchup_stage_2026_three_playoff_weeks():
    ps = 15
    assert _matchup_stage(14, ps, 2026) is None          # regular season
    assert _matchup_stage(15, ps, 2026) == "SEMIS"        # semifinal
    assert _matchup_stage(16, ps, 2026) == "FINALS"       # final leg 1
    assert _matchup_stage(17, ps, 2026) == "FINALS"       # final leg 2
    assert _matchup_stage(18, ps, 2026) is None


def test_matchup_stage_2020_single_week_final_unchanged():
    # 2020 also starts week 15, but week 17 is NOT a finals week.
    ps = 15
    assert _matchup_stage(15, ps, 2020) == "SEMIS"
    assert _matchup_stage(16, ps, 2020) == "FINALS"
    assert _matchup_stage(17, ps, 2020) is None


def test_matchup_stage_2025_unchanged():
    ps = 16
    assert _matchup_stage(15, ps, 2025) is None
    assert _matchup_stage(16, ps, 2025) == "SEMIS"
    assert _matchup_stage(17, ps, 2025) == "FINALS"
    assert _matchup_stage(18, ps, 2025) is None


def test_second_finals_week_only_2026_week17():
    ps_by = {2020: 15, 2025: 16, 2026: 15, 2027: 15}
    # 2026 week 17 is the de-dup leg.
    assert _is_second_finals_week(2026, 17, ps_by) is True
    assert _is_second_finals_week(2027, 17, ps_by) is True
    # Week 16 (first finals leg) is NOT skipped.
    assert _is_second_finals_week(2026, 16, ps_by) is False
    # 2020 week 16 is its (single) final — not a second leg.
    assert _is_second_finals_week(2020, 16, ps_by) is False
    assert _is_second_finals_week(2020, 17, ps_by) is False
    # 2025 week 17 is its single-week final — not a two-week second leg.
    assert _is_second_finals_week(2025, 17, ps_by) is False
    # Unknown season / bad input.
    assert _is_second_finals_week(2099, 17, ps_by) is False
    assert _is_second_finals_week(None, 17, ps_by) is False


def test_final_round_pending_only_between_legs():
    # 2026: leg 1 (wk 16) final, leg 2 (wk 17) not yet -> no result yet.
    assert _final_round_pending(15, 2026, range(1, 17)) is True
    # Both legs in -> decided by combined PF.
    assert _final_round_pending(15, 2026, range(1, 18)) is False
    # Before the final starts (semis just played).
    assert _final_round_pending(15, 2026, range(1, 16)) is False
    # Single-week finals never pend.
    assert _final_round_pending(16, 2025, range(1, 17)) is False
    assert _final_round_pending(15, 2020, range(1, 16)) is False
    assert _final_round_pending(None, 2026, range(1, 17)) is False


def _final_rows(leg1_win, leg2=None):
    """2025's decided Final plus 2026's: leg 1 (B ahead by 5.78), maybe leg 2."""
    rows = [("A", 2025, 17, "Final", 120.0, 20.0, 1.0), ("B", 2025, 17, "Final", 100.0, -20.0, 0.0),
            ("A", 2026, 16, "Final", 133.06, -5.78, leg1_win[0]), ("B", 2026, 16, "Final", 138.84, 5.78, leg1_win[1]),
            ("C", 2026, 16, "3rd Place", 168.34, 31.56, leg1_win[1]), ("D", 2026, 16, "3rd Place", 136.78, -31.56, leg1_win[0])]
    rows += leg2 or []
    return pd.DataFrame(rows, columns=["Team", "Year", "Week", "Week Name", "PF", "Margin", "Win?"])


def test_no_champion_between_the_legs():
    # The leg-1 leader was crowned on PF: Kirk Cousins' false 4th title.
    assert _champions_by_year(_final_rows((None, None))) == {2025: "A"}
    assert _champions_by_year(pd.DataFrame()) == {}


def test_champion_is_the_combined_winner_even_if_he_lost_leg_1():
    tw = _final_rows((1.0, 0.0), [("A", 2026, 17, "Final", 150.0, 40.0, 1.0), ("B", 2026, 17, "Final", 110.0, -40.0, 0.0)])
    assert _champions_by_year(tw) == {2025: "A", 2026: "A"}


def test_margins_do_not_need_a_result():
    for win in ((None, None), (1.0, 0.0), (0.0, 1.0)):   # pending; leg-1 loser wins the round; leader does
        wk = _final_rows(win).query("Year == 2026 and Week == 16")
        assert sorted(_game_margins(wk)) == [5.78, 31.56], win


def test_pending_leg_is_a_played_week():
    ps = {2025: 16, 2026: 15}
    assert _is_pending_final_week(2026, 16, None, ps) is True
    assert _is_pending_final_week(2026, 16, float("nan"), ps) is True
    assert _is_pending_final_week(2026, 16, 1.0, ps) is False      # decided
    assert _is_pending_final_week(2026, 15, None, ps) is False     # semifinal
    assert _is_pending_final_week(2025, 17, None, ps) is False     # one-week final
    assert _is_pending_final_week(None, None, None, ps) is False


def test_luck_is_na_not_zero_while_pending_and_keeps_four_decimals():
    out = _fill_missing_values(pd.DataFrame({"Luck": [-0.254669, 0.0, None]}), ["Luck"])
    assert out["Luck"].tolist() == [-0.2547, 0.0, "N/A"]


def test_win_flags_stay_whole_when_the_combined_result_arrives():
    # 1.0 read as text is not "1": every past win read as "not won".
    text = lambda v: [str(x) for x in _whole_win_flags(pd.Series(v)) if x is not None]   # noqa: E731
    assert text([1, 0, 1.0, 0.0]) == ["1", "0", "1", "0"]            # both legs in
    assert text([1, 0, None, 0.5]) == ["1", "0", "0.5"]              # pending; a tie
    assert _whole_win_flags(pd.Series([1, 0, 1.0])).dtype == "int64"


def test_a_flag_on_both_legs_counts_one_game():
    cols = ["Team", "Year", "Week", "Week Name", "F"]
    rows = [("a", 2026, 15, "Toilet Semis", True), ("a", 2026, 16, "Toilet Trash", True), ("a", 2026, 17, "Toilet Trash", True),
            ("b", 2026, 16, "Final", False), ("b", 2026, 17, "Final", True),          # only the second leg: still counts
            ("c", 2025, 16, "Semifinal", True), ("c", 2025, 17, "Final", True),      # one-week rounds untouched
            ("d", 2026, 16, "3rd Place", None)]
    tw = pd.DataFrame(rows, columns=cols, index=[9, 8, 7, 6, 5, 4, 3, 2])
    got = _once_per_round(tw, "F")
    assert got.tolist()[:-1] == [1, 1, 0, 0, 1, 1, 1] and pd.isna(got.iloc[-1])
    assert list(got.index) == list(tw.index)


def test_a_combined_number_that_changes_rows_is_the_same_game():
    from lotg_support import digest as D
    tw = pd.DataFrame([("a", 2026, 16, "b", "winner"), ("b", 2026, 16, "a", 300.0), ("c", 2026, 16, "d", 250.0),
                       ("d", 2026, 16, "c", "winner")], columns=["Team", "Year", "Week", "Opponent", "Combined PF"])
    entry = lambda t: {"sheet": "team_week", "column": "Combined PF", "key": f"team_week|{t}|2026|16",   # noqa: E731
                       "label": f"{t} 2026 week 16", "rank": 1, "end": "high", "value": 1.0}
    prior = D.migrate_combined_winner({"event_board": [entry("a"), entry("c")]}, {"team_week": tw})
    assert [(e["key"], e["label"]) for e in prior["event_board"]] == \
        [("team_week|b|2026|16", "b 2026 week 16"), ("team_week|c|2026|16", "c 2026 week 16")]


def test_no_finish_until_the_final_has_a_result():
    from datetime import datetime, timezone
    after = datetime(2027, 1, 5, 9, tzinfo=timezone.utc)
    tw = lambda *w: pd.DataFrame([("a", 2026, 16, "Final", w[0]), ("b", 2026, 16, "Final", w[1])],   # noqa: E731
                                 columns=["Team", "Year", "Week", "Week Name", "Win?"])
    assert not _finish_is_known(2026, tw(None, None), after)        # the clock ran out, week 17 is not in
    assert _finish_is_known(2026, tw(1, 0), after)
    assert not _finish_is_known(2026, tw(1, 0), datetime(2027, 1, 5, 7, tzinfo=timezone.utc))


def test_completed_seasons_keep_their_champions():
    """Every decided one-week final names the champion team_year does."""
    exp = _ROOT / "exports"
    if not (exp / "team_week.csv").exists() or not (exp / "player_week.csv").exists():
        return
    tw = pd.read_csv(exp / "team_week.csv", usecols=["Team", "Year", "Week", "Week Name", "PF", "Win?"], low_memory=False)
    tw = tw[tw["Year"] <= 2025]   # completed seasons only
    tw["Win?"] = tw["Win?"].astype(str).str.lower().map({"true": 1.0, "false": 0.0})
    assert _champions_by_year(tw) == {2020: "shmuel256", 2021: "stevenb123", 2022: "LWebs53",
                                      2023: "LWebs53", 2024: "stevenb123", 2025: "shmuel256"}


if __name__ == "__main__":
    for fn in (
        test_constant_is_2026,
        test_finals_weeks_pre_2026_single_week,
        test_finals_weeks_2026_two_weeks,
        test_finals_weeks_no_playoff_start,
        test_matchup_stage_2026_three_playoff_weeks,
        test_matchup_stage_2020_single_week_final_unchanged,
        test_matchup_stage_2025_unchanged,
        test_second_finals_week_only_2026_week17,
        test_final_round_pending_only_between_legs,
        test_no_champion_between_the_legs,
        test_champion_is_the_combined_winner_even_if_he_lost_leg_1,
        test_margins_do_not_need_a_result,
        test_pending_leg_is_a_played_week,
        test_luck_is_na_not_zero_while_pending_and_keeps_four_decimals,
        test_win_flags_stay_whole_when_the_combined_result_arrives,
        test_a_flag_on_both_legs_counts_one_game,
        test_a_combined_number_that_changes_rows_is_the_same_game,
        test_no_finish_until_the_final_has_a_result,
        test_completed_seasons_keep_their_champions,
    ):
        fn()
        print(f"ok: {fn.__name__}")
    print("all two-week-final checks passed")
