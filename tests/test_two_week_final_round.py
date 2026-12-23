"""The 2026+ two-week final judged as ONE round outside the build's Win?:

  * gametime: win % / comeback / margin columns on the whole round, stages
    (SNF, Monday, last game) only the last leg's; the first leg keeps only the
    pre-round win %; a round with a leg to play gets nothing yet
  * league_site head-to-head: the final counted once, at its two-week score
  * live: in the last leg, Win? / Margin carry the earlier legs

Synthetic data only (no exports needed).
Run: python tests/test_two_week_final_round.py
"""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))

import pandas as pd  # noqa: E402

from lotg_support import gametime as G  # noqa: E402
from lotg_support import league_site as LS  # noqa: E402
from lotg_support import live as L  # noqa: E402

Y = 2026
SUN16, SUN17 = date(2026, 12, 27), date(2027, 1, 3)
K16_EARLY, K16_MNF = datetime(2026, 12, 27, 13, 0), datetime(2026, 12, 28, 20, 15)
K17_EARLY, K17_SNF, K17_MNF = datetime(2027, 1, 3, 13, 0), datetime(2027, 1, 3, 20, 20), datetime(2027, 1, 4, 20, 15)


def _schedule() -> G.Schedule:
    kick = {(Y, 16, "AAA"): K16_EARLY, (Y, 16, "BBB"): K16_MNF,
            (Y, 17, "AAA"): K17_EARLY, (Y, 17, "BBB"): K17_SNF, (Y, 17, "CCC"): K17_MNF}
    return G.Schedule(kickoff=kick, sunday={(Y, 16): SUN16, (Y, 17): SUN17})


def _team_week(win_a=True, legs=(16, 17)) -> pd.DataFrame:
    # Ace trails leg 1 by 100 (50 v 150) and wins leg 2 by 110 (160 v 50): wins the round 210-200.
    pts = {16: (50.0, 150.0), 17: (160.0, 50.0)}
    rows = []
    for w in legs:
        a, b = pts[w]
        wa = "" if win_a is None else str(win_a)
        wb = "" if win_a is None else str(not win_a)
        rows.append({"Team": "Ace", "Opponent": "Bro", "Year": Y, "Week": w, "Week Name": "Final",
                     "PF": a, "Points against": b, "Win?": wa})
        rows.append({"Team": "Bro", "Opponent": "Ace", "Year": Y, "Week": w, "Week Name": "Final",
                     "PF": b, "Points against": a, "Win?": wb})
    return pd.DataFrame(rows)


def _plays():
    # (kickoff, points, expected, out?)
    return {("Ace", Y, 16): [(K16_EARLY, 50.0, 100.0, False)],
            ("Bro", Y, 16): [(K16_MNF, 150.0, 100.0, False)],
            ("Ace", Y, 17): [(K17_EARLY, 60.0, 90.0, False), (K17_MNF, 100.0, 40.0, False)],
            ("Bro", Y, 17): [(K17_SNF, 50.0, 100.0, False)]}


def test_fold_combines_legs_on_last_leg():
    tw, plays = G.fold_two_week_finals(_team_week(), _plays())
    last = tw[(tw.Team == "Ace") & (tw.Week == 17)].iloc[0]
    first = tw[(tw.Team == "Ace") & (tw.Week == 16)].iloc[0]
    assert (last.PF, last["Points against"]) == (210.0, 200.0)
    assert last["_round_pre"] == K17_EARLY            # pre-week of leg 2 = entering its first kickoff
    assert first["_round_pre"] == "round"
    assert len(plays[("Ace", Y, 17)]) == 3 and plays[("Ace", Y, 16)] == plays[("Ace", Y, 17)]


def test_stage_rows_round_margin_and_last_leg_stages_only():
    tw, plays = G.fold_two_week_finals(_team_week(), _plays())
    r = G.stage_rows(tw, None, _schedule(), "Monday", plays)
    assert set(r.Week) == {17}                          # no stage on leg 1's row
    ace = r[r.Team == "Ace"].iloc[0]
    # entering week 17's Monday: Ace 50 + 60 = 110, Bro 150 + 50 = 200
    assert ace["Margin entering"] == -90.0
    assert ace["Margin overcome"] == 90.0               # won the round from 90 down


def test_win_pct_whole_round():
    tw, plays = G.fold_two_week_finals(_team_week(), _plays())
    r = G.win_pct_rows(tw, plays, _schedule()).set_index(["Team", "Week"])
    # leg 1's row: the chance of winning the whole round before it (Ace projected 230 v 200)
    assert r.loc[("Ace", 16), "pre"] > 0.5
    assert pd.isna(r.loc[("Ace", 16)].get("pre_over")) and pd.isna(r.loc[("Ace", 16)].get("snf"))
    # leg 2's pre-week: 100 down, projected 130 more v 100 -> an underdog, overcome
    p = r.loc[("Ace", 17), "pre"]
    assert p < 0.5 and abs(r.loc[("Ace", 17), "pre_over"] - (1 - p)) < 1e-9


def test_unfinished_round_gets_nothing():
    tw, plays = G.fold_two_week_finals(_team_week(win_a=None, legs=(16,)), _plays())
    assert tw.empty


def test_site_head_to_head_counts_final_once():
    g = _team_week()
    g["W"] = g["Win?"].astype(str).str.lower().eq("true")
    g["Kind"] = "playoffs"
    out = LS._one_row_per_final(g)
    assert len(out) == 2
    ace = out[out.Team == "Ace"].iloc[0]
    assert (ace.PF, ace["Points against"], bool(ace.W)) == (210.0, 200.0, True)
    pending = _team_week(win_a=None, legs=(16,))
    pending["W"] = False
    assert LS._one_row_per_final(pending).empty        # not decided: not a loss


def test_live_last_leg_carries_first_leg():
    m = [{"roster_id": 1, "matchup_id": 1, "starters": [], "players": [], "starters_points": [60.0],
          "players_points": {}},
         {"roster_id": 2, "matchup_id": 1, "starters": [], "players": [], "starters_points": [50.0],
          "players_points": {}}]
    ro = [{"roster_id": 1, "owner_id": "u1"}, {"roster_id": 2, "owner_id": "u2"}]
    us = [{"user_id": "u1", "display_name": "Ace"}, {"user_id": "u2", "display_name": "Bro"}]
    lw = L.build(Y, 17, m, ro, us, roster_positions=[], carried={1: 50.0, 2: 150.0})
    a = lw.team_week.set_index("Team").loc["Ace"]
    assert a.PF == 60.0 and a["Round PF"] == 110.0 and a.Margin == -90.0 and not a["Win?"]
    assert lw.two_week_final
    plain = L.build(Y, 17, m, ro, us, roster_positions=[])
    assert bool(plain.team_week.set_index("Team").loc["Ace", "Win?"])
    assert L.round_legs_before(2026, 17) == [16] and L.round_legs_before(2026, 16) == []
    assert L.round_legs_before(2025, 17) == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok: {name}")
    print("all two-week-final round checks passed")
