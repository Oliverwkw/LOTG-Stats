"""Bye weeks in the 2020-25 injury statuses (lotg_support.faab_formula.bye_weeks / carry_through_byes): nflverse
publishes no weekly roster or injury report for a team's bye week, so an injured player must keep his status through
it (Oliver 2026-12-14, "are byes handled correctly?")."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "lib"), str(ROOT / "src")]

import pandas as pd  # noqa: E402

try:
    from lotg_support import faab_formula as FF  # noqa: E402
except ImportError:  # sklearn missing outside CI
    FF = None


def _roster():
    rows = []
    for w in (1, 2, 3, 5, 6):            # KC: bye in week 4
        rows += [dict(gsis_id="A", week=w, team="KC", status="RES"), dict(gsis_id="B", week=w, team="KC", status="ACT")]
    for w in (1, 2, 3, 4, 5, 6):         # BUF: no bye in this span
        rows.append(dict(gsis_id="C", week=w, team="BUF", status="ACT"))
    return pd.DataFrame(rows)


def test_bye_weeks():
    if FF is None:
        return
    assert FF.bye_weeks(_roster()) == {"KC": {4}, "BUF": set()}


def test_status_carried_through_bye():
    if FF is None:
        return
    r = _roster()
    t = pd.DataFrame({"gsis": ["A", "A", "A", "A", "B"], "week": [2, 3, 5, 6, 3], "injury_status": ["IR", "IR", "IR", "IR", "Out"],
                      "body_part": ["", "", "", "", "Knee"]})
    out = FF.carry_through_byes(t, r, FF.bye_weeks(r))
    a = out[out.gsis == "A"]
    assert sorted(a.week) == [2, 3, 4, 5, 6] and (a.injury_status == "IR").all()     # the run is unbroken
    b = out[out.gsis == "B"]
    assert sorted(b.week) == [3, 4] and set(b.injury_status) == {"Out"}            # an Out in the week before the bye
    assert len(out) == len(t) + 2


def test_no_carry_without_bye():
    if FF is None:
        return
    r = _roster()
    t = pd.DataFrame({"gsis": ["C"], "week": [3], "injury_status": ["Out"], "body_part": [""]})
    assert len(FF.carry_through_byes(t, r, FF.bye_weeks(r))) == 1


if __name__ == "__main__":
    for f in [v for k, v in dict(globals()).items() if k.startswith("test_")]:
        f()
    print("ok")
