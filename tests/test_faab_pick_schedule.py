"""The fixed FAAB pick schedule (lotg_support.faab_pick_schedule): one standard price per slot and week to the class's
NFL draft, the same in every year, read from committed CSVs only (KTC is design-time)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

import pandas as pd  # noqa: E402

from lotg_support import faab_pick_schedule as PS  # noqa: E402


def test_same_point_of_cycle_same_price_every_year():
    S = PS.load()
    for slot in ("1.01", "1.05", "2.03", "3.08", "4.08"):
        for w in (-120, -60, -20, 0, 8):
            d26 = PS.nfl_draft(2026) + pd.Timedelta(weeks=w)
            p = [S.base[slot] * __import__("math").exp(S.shape(PS.overall(slot), w))
                 * PS.ROUND_MULT.get(int(slot[0]), 1.0) * PS.league_discount(2026, d26) * PS.top_pick_factor(slot, 2026, d26) for _ in range(2)]
            t21 = S.table(2021, PS.nfl_draft(2021) + pd.Timedelta(weeks=w))[slot]
            t26 = S.table(2026, PS.nfl_draft(2026) + pd.Timedelta(weeks=w))[slot]
            assert abs(t21 - t26) < 1e-9 and abs(t21 - p[0]) < 1e-9


def test_anchor_is_todays_slot_price_at_league_draft_week():
    S = PS.load()
    t = S.table(2027, PS.nfl_draft(2027) + pd.Timedelta(weeks=PS.LEAGUE_DRAFT_WEEK))
    for slot, p in S.base.items():   # the base, less the league's late-round discount (no time discount that close)
        p = p * PS.ROUND_MULT.get(int(slot[0]), 1.0) * PS.TOP_PEAK.get(slot, 1.0)      # 1.01 / 1.02: the draft-week premium
        assert abs(t[slot] - p) < 1e-6 * max(p, 1)


def test_top_pick_premium_only_around_the_draft():
    n = PS.nfl_draft(2024)
    f = lambda slot, w: PS.top_pick_factor(slot, 2024, n + pd.Timedelta(weeks=w))
    assert f("1.01", PS.LEAGUE_DRAFT_WEEK) == PS.TOP_PEAK["1.01"] and f("1.02", PS.LEAGUE_DRAFT_WEEK) == PS.TOP_PEAK["1.02"]
    assert f("1.03", PS.LEAGUE_DRAFT_WEEK) == 1.0 and f("1.01", -20) == 1.0
    assert 1.0 < f("1.01", PS.LEAGUE_DRAFT_WEEK - 5) < PS.TOP_PEAK["1.01"]          # a ramp


def test_further_out_never_dearer_before_the_nfl_draft():
    S = PS.load()
    for ov in (1, 8, 13, 24, 32):
        v = [S.shape(ov, w) for w in range(-200, 1)]
        assert all(a <= b + 1e-12 for a, b in zip(v, v[1:]))


def test_every_later_pick_worth_less_at_every_week():
    """a second is never worth a first (Oliver, 2026-11-14): strictly decreasing down the board, every week"""
    S = PS.load()
    slots = sorted((s for s in S.base if s != "2.09"), key=PS.overall)
    for w in range(-200, 25, 3):
        d = PS.nfl_draft(2027) + pd.Timedelta(weeks=w)
        t = S.table(2027, d)
        v = [t[s] for s in slots]
        assert all(a > b for a, b in zip(v, v[1:])), (w, [(s, round(x)) for s, x in zip(slots, v)])
    assert S.base["2.09"] == S.base["2.08"]


def test_strict_board_spreads_ties():
    b = PS.strict_board({"1.07": 800.0, "1.08": 600.0, "2.01": 600.0, "2.02": 450.0, "2.08": 100.0, "2.09": 180.0})
    assert b["1.08"] == 600.0 and 450.0 < b["2.01"] < 600.0
    assert b["2.09"] == b["2.08"] == 100.0


def test_runtime_reads_no_ktc():
    src = (ROOT / "lib" / "lotg_support" / "faab_pick_schedule.py").read_text()
    head = src[:src.index("# ---------------------------------------------------------------------------------------------")]
    assert "ktc" not in head.split('"""', 2)[2].lower()      # outside the docstring, the run-time half never touches KTC


def test_nfl_draft_rule_matches_known_drafts():
    for y, d in PS.NFL_DRAFT.items():
        x = pd.Timestamp(f"{y}-04-23"); x = x + pd.Timedelta(days=(3 - x.dayofweek) % 7)
        assert x == pd.Timestamp(d), y


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
