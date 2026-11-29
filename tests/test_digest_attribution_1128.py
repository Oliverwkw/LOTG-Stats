"""Digest "new data vs edits" and idle-row fixes from the 2026 week-11 digest
(user, 2026-11-28).

1. An open stint's counting columns (starts before next drop, (all stints),
   weeks rostered by this team) keep counting: Ja'Marr Chase 80 -> 81 is news.
2. "(to this point)" season-to-date columns move with the calendar: news.
3. A past row's pooled tier stat (quartile / middle 50%) moved by the week's
   re-cut is news.
4. "Times as X" all-time counts the week's X flag: Jonathan Taylor's 11 -> 12
   with no RB of the week in his new week is an edit.
5. An EARLIER week of the current season on a settled stat (xFP) is an edit:
   Puka Nacua 2026 week 5 was nflverse revising, not week 11.
6. A row with no new games is not told falling on a relative column: Russell
   Gage's Consistency percentile, a positional adjustment, a tier share.

Run: PYTHONPATH=src:lib python tests/test_digest_attribution_1128.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from lotg_support import digest as D              # noqa: E402
from lotg_support import email_summary as DS      # noqa: E402


def _nd(**kw):
    base = dict(season=2026, weeks_completed=11, edit_landed=True,
                new_weeks={(2026, 11)})
    base.update(kw)
    return DS.NewData(**base)


def test_open_stint_counts_are_news():
    title = "All-time leaderboard moves — player additions"
    nd = _nd(players={"Ja'Marr Chase"}, teams={"BROsenzweig"})
    for col in ("Number of starts before next drop", "Total weeks as team starter (all stints)",
                "Weeks rostered by this team (all stints)", "Total weeks on bench (all stints)"):
        ev = D.EventCrossing("player_additions", "BROsenzweig's 2021-08-29 draft of Ja'Marr Chase",
                             col, "high", 4, 81.0, key="C1")
        assert DS.attribute(ev, title, nd) == "new", col
        # ... unless the stint is over
        assert DS.attribute(ev, title, _nd(players={"Ja'Marr Chase"}, closed_keys={"C1"})) == "edit", col


def test_to_this_point_and_past_pool_are_news():
    title = "All-time leaderboard moves — team seasons"
    nd = _nd(teams={"stevenb123", "AceMatthew"})
    ev = D.EventCrossing("team_year", "stevenb123 2020", "Weekly score swing (to this point)",
                         "low", 1, 14.04, key="T1")
    assert DS.attribute(ev, title, nd) == "new"
    ev = D.EventCrossing("team_year", "AceMatthew 2025", "% of starters middle 50%",
                         "high", 1, 59.4, key="T2")
    assert DS.attribute(ev, title, nd) == "new"
    # a settled stat on a past season is still an edit
    ev = D.EventCrossing("team_year", "AceMatthew 2025", "Points above Enhanced Projection",
                         "high", 1, 59.4, key="T3")
    assert DS.attribute(ev, title, nd) == "edit"


def test_earlier_week_this_season_settled_stat_is_an_edit():
    title = "All-time leaderboard moves — earlier player weeks"
    nd = _nd(players={"Puka Nacua"})
    ev = D.EventCrossing("player_week", "Puka Nacua 2026 week 5", "xFP", "high", 1, 46.44, key="P1")
    assert DS.attribute(ev, title, nd) == "edit"
    # this week's own row is news; a stat that keeps counting is news
    ev11 = D.EventCrossing("player_week", "Puka Nacua 2026 week 11", "xFP", "high", 1, 46.44, key="P2")
    assert DS.attribute(ev11, title, nd) == "new"
    for col in ("Change from overall career average", "Total times lowest starter on team this season",
                "Starter boom streak", "Positional scoring percentile"):
        ev = D.EventCrossing("player_week", "Puka Nacua 2026 week 5", col, "high", 1, 1.0, key="P3")
        assert DS.attribute(ev, title, nd) == "new", col


def test_times_as_flag_is_additive():
    pw = pd.DataFrame({"Player": ["JT", "JT", "CMC", "CMC"], "Year": [2021, 2026, 2026, 2026],
                       "Week": [5, 11, 10, 11],
                       "RB of the week?": ["True", "False", "True", "False"]})
    pa = pd.DataFrame({"Player": ["JT", "CMC"], "Times as RB of the week?": [1, 1]})
    add, contrib = D.alltime_week_contributions({"player_all_time": pa, "player_week": pw}, {(2026, 11)})
    assert "Times as RB of the week?" in add["players"]
    assert ("players", "JT", "Times as RB of the week?") not in contrib     # week 11 added 0
    cr = D.Crossing("players", "Times as RB of the week?", "high", 1, "JT", 12.0)
    nd = _nd(players={"JT"}, additive=add, contrib=contrib)
    assert DS.attribute(cr, "All-time leaderboard moves — players", nd) == "edit"


def test_idle_faller_on_relative_column_is_not_told():
    def rows(pairs):
        return [{"entity": e, "value": v} for e, v in pairs]
    rest = [("C", 99.4), ("D", 98.), ("E", 97.), ("F", 96.)]
    for col in ("Consistency percentile", "Rostered middle 50% %",
                "Avg points (full career) adjusted by position"):
        prev = rows([("A", 100.), ("Gage", 100.)] + rest)
        curr = rows([("A", 100.), ("Gage", 99.6)] + rest)
        told = D._column_crossings("players", col, prev, curr, ["high"], 5, False,
                                   idle=frozenset({"Gage"}))
        assert not told, (col, [c.sentence() for c in told])
        # a player who played is still told
        told = D._column_crossings("players", col, prev, curr, ["high"], 5, False,
                                   idle=frozenset())
        assert told, col
    assert not D.is_relative_column("Points (full career)")


def test_idle_player_rows_dropped_on_relative_columns():
    nd = _nd(players={"Puka Nacua"})
    gage = D.EventCrossing("player_year", "Russell Gage 2021", "Rostered consistency percentile",
                           "high", 1, 100.0, key="G", passed=("Puka Nacua 2025",))
    puka = D.EventCrossing("player_year", "Puka Nacua 2025", "Rostered consistency percentile",
                           "high", 1, 100.0, key="P")
    settled = D.EventCrossing("player_year", "Russell Gage 2021", "Points", "high", 1, 300.0, key="G2")
    team = D.EventCrossing("team_year", "AceMatthew 2025", "% of starters boom", "high", 1, 20.0, key="T")
    assert D.drop_idle_relative([gage, puka, settled, team], nd) == [puka, settled, team]
    assert D.drop_idle_relative([gage], None) == [gage]
    sch = D.EventCrossing("player_week", "Dalton Schultz 2022 week 12",
                          "Total times lowest starter on team this season", "high", 1, 4.0, key="S")
    assert DS.attribute(sch, "All-time leaderboard moves — earlier player weeks",
                        _nd(players={"Dalton Schultz"})) == "edit"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
