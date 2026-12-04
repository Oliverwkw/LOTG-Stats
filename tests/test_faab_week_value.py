"""Week-over-week FAAB value on player_week / team_week (lotg_support.faab_week_value)."""
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))

from lotg_support import faab_week_value as FWV  # noqa: E402

CLOSE = lambda y, w: date(y, 9, 14) + timedelta(days=7 * (w - 1))      # a Monday per week
VALS = {("a", date(2026, 9, 7)): 100.0, ("a", date(2026, 9, 14)): 130.0, ("a", date(2026, 9, 21)): 90.0,
        ("b", date(2026, 9, 14)): 50.0, ("b", date(2026, 9, 21)): 60.0, ("c", date(2026, 9, 21)): 40.0,
        ("c", date(2026, 9, 14)): 35.0}


def _value_of(sid, d):
    return VALS.get((sid, d))


def _pw():
    return pd.DataFrame({"Player ID": ["a", "b", "a", "b", "c", "k"], "Team": ["T", "T", "T", "U", "T", "T"],
                         "Year": [2026] * 6, "Week": [1, 1, 2, 2, 2, 2]})


def test_player_value_is_the_monday_close_and_change_is_seven_days():
    v = FWV.player_values(_pw(), _value_of, CLOSE)
    assert v[FWV.VALUE].tolist()[:5] == [130.0, 50.0, 90.0, 60.0, 40.0]
    assert v[FWV.CHANGE].iloc[0] == 30.0 and v[FWV.CHANGE].iloc[2] == -40.0 and v[FWV.CHANGE].iloc[4] == 5.0
    assert np.isnan(v[FWV.CHANGE].iloc[1])                     # b has no value the Monday before week 1
    assert np.isnan(v[FWV.VALUE].iloc[5]) and np.isnan(v[FWV.CHANGE].iloc[5])   # never valued (a kicker)


def test_roster_value_sums_the_week_and_change_reads_the_teams_previous_week():
    pw = _pw()
    pv = FWV.player_values(pw, _value_of, CLOSE)[FWV.VALUE]
    tw = pd.DataFrame({"Team": ["T", "T", "U", "U"], "Year": [2026] * 4, "Week": [1, 2, 1, 2]})
    t = FWV.team_values(tw, pw, pv)
    assert t[FWV.ROSTER].iloc[:2].tolist() == [180.0, 130.0] and t[FWV.ROSTER].iloc[3] == 60.0
    assert np.isnan(t[FWV.ROSTER].iloc[2])                     # U rostered nobody in week 1
    assert np.isnan(t[FWV.ROSTER_CHANGE].iloc[0])              # week 1: no previous week
    assert t[FWV.ROSTER_CHANGE].iloc[1] == -50.0               # b traded away, c added, a fell
    assert np.isnan(t[FWV.ROSTER_CHANGE].iloc[3])              # U had no roster value in week 1


def test_team_value_adds_held_picks_and_its_change_counts_them():
    pw = _pw()
    pv = FWV.player_values(pw, _value_of, CLOSE)[FWV.VALUE]
    tw = pd.DataFrame({"Team": ["T", "T"], "Year": [2026, 2026], "Week": [1, 2]})
    t = FWV.team_values(tw, pw, pv, pd.Series([300.0, 420.0], index=tw.index))
    assert t[FWV.PICKS].tolist() == [300.0, 420.0]
    assert t[FWV.TEAM].tolist() == [480.0, 550.0]                 # roster 180 / 130 + picks
    assert np.isnan(t[FWV.TEAM_CHANGE].iloc[0]) and t[FWV.TEAM_CHANGE].iloc[1] == 70.0   # -50 roster, +120 picks
    assert np.isnan(FWV.team_values(tw, pw, pv)[FWV.TEAM].iloc[0])            # picks unknown -> team blank


def test_exports_agree_with_their_definition():
    """on the committed exports: team roster value = the sum of its players' FAAB Value; changes chain week to week"""
    ex = _ROOT / "exports"
    if not (ex / "player_week.csv").exists():
        return
    pw = pd.read_csv(ex / "player_week.csv", low_memory=False)
    tw = pd.read_csv(ex / "team_week.csv", low_memory=False)
    if FWV.VALUE not in pw.columns or FWV.ROSTER not in tw.columns:
        return                                            # exports built before the columns existed
    num = lambda s: pd.to_numeric(s, errors="coerce")
    tw = tw[["Team", "Year", "Week", FWV.ROSTER, FWV.ROSTER_CHANGE]]   # narrow first: no fragmented-frame warning
    pw = pw[["Team", "Year", "Week", FWV.VALUE]]
    done = tw[num(tw["Year"]) < 2026]                     # completed seasons only
    s = pw.assign(v=num(pw[FWV.VALUE])).groupby(["Team", "Year", "Week"]).v.sum(min_count=1)
    got = done.set_index(["Team", "Year", "Week"])[FWV.ROSTER].map(lambda x: num(pd.Series([x])).iloc[0])
    both = pd.concat([got.rename("t"), s.rename("p")], axis=1, join="inner").dropna()
    assert len(both) > 100 and (both.t - both.p).abs().max() <= 0.2 * 30   # rounding: 0.1 per player
    tw2 = done.assign(r=num(done[FWV.ROSTER]), c=num(done[FWV.ROSTER_CHANGE])).sort_values(["Team", "Year", "Week"])
    prev = tw2.groupby(["Team", "Year"]).r.shift(1)
    ok = tw2.c.notna() & prev.notna()
    assert ok.sum() > 100 and ((tw2.r - prev - tw2.c)[ok].abs() <= 0.11).all()
    full = pd.read_csv(ex / "team_week.csv", low_memory=False)
    if FWV.TEAM in full.columns:                          # team = roster + picks, row for row
        f = full[num(full["Year"]) < 2026]
        d = (num(f[FWV.TEAM]) - num(f[FWV.ROSTER]) - num(f[FWV.PICKS])).dropna()
        assert len(d) > 100 and (d.abs() <= 0.11).all()


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]:
        fn(); print(f"{fn.__name__}: ok")
