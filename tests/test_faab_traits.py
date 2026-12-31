"""faab_traits: the last stage of the FAAB formula, small moves on broad football traits. Runs under pytest and directly."""
import inspect
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from lotg_support import faab_traits as T  # noqa: E402

PARTS = {"all", "season", "early", "late", "off", "spring", "pre"}


def _rows(n, **k):
    b = dict(pos="WR", date=pd.Timestamp("2025-08-01"), exp=4.0, age=26.0, e_x_draft_pick=20.0, e_x_contract_left=2.0, e_x_best_rank_4y=20.0, e_x_big_games=50.0, e_x_ppg_l0=12.0, e_x_ppg_l1=8.0,
             e_x_l0_games=17.0, e_x_l0_xfp_share=.25, e_x_top12_6y=2.0, e_x_vet_deal_cap=.1, injury="")
    return pd.DataFrame({q: (v if np.ndim(v) else [v] * n) for q, v in {**b, **k}.items()})


def test_every_rule_has_a_reason_and_known_parts():
    seen = set(); t = T.Traits(np.full(2, 100.0), _rows(2))
    for key, why in T.RULES:
        s, pos, part, stage, a, b, price = key
        assert len(why.split()) >= 8, key
        assert 0 < abs(s) <= T.MOST and pos in ("all", "QB", "RB", "WR", "TE") and part in PARTS, key
        assert (s > 0) == (a in T.RAISE), f"{key}: a good trait raises, a bad one cuts"
        assert key[1:] not in seen; seen.add(key[1:])
        w = t.weight(key[1:]); assert w.shape == (2,) and (0 <= w).all() and (w <= 1).all(), key


def test_no_spring_rises():
    """a spring-only raise would undo part of the yearly spring cut, which is Oliver's to decide"""
    assert not [k for k, _ in T.RULES if k[2] == "spring"]


def test_nothing_about_ktc_names_or_trades():
    code = inspect.getsource(T).split('from __future__')[1]
    assert not [w for w in ("ktc", "R[\"name\"]", "R[\"sid\"]", "trade") if w in code.lower()]


def test_the_stage_is_capped_and_leaves_the_top_of_the_board():
    big = [(5.0, "all", "all", "any", "any", "any", "*")]; v = np.array([50.0, 1800.0, 2600.0, 3500.0, 4300.0]); y = T.trait_rules(v, _rows(5), big)
    assert np.allclose(y[:2], v[:2] * np.exp(T.MOST), rtol=1e-3) and v[2] < y[2] < v[2] * np.exp(T.MOST) and np.allclose(y[3:], v[3:])   # raises are gone from $3,500
    cut = T.trait_rules(v, _rows(5), [(-5.0, "all", "all", "any", "any", "any", "*")]); assert np.allclose(cut, v * np.exp(-T.MOST), rtol=1e-3)
    assert np.allclose(T.trait_rules(v, _rows(5), []), v)


def test_an_old_passer_gets_no_raise():
    """raises fade out from 39 to 41 for quarterbacks only, cuts stay (Tom Brady, January 2022: a one-year asset at most)"""
    up = [(5.0, "all", "all", "any", "any", "any", "*")]; R = _rows(5, age=[38.0, 40.0, 41.0, 44.0, 44.0]); R["pos"] = ["QB"] * 4 + ["WR"]
    v = np.full(5, 80.0); y = T.trait_rules(v, R, up)
    assert np.isclose(y[0], y[4]) and y[0] > y[1] > v[1] and np.allclose(y[2:4], v[2:4])
    assert (T.trait_rules(v, R, [(-5.0,) + up[0][1:]]) < v * 0.8).all()


def test_a_missing_value_stays_missing():
    y = T.trait_rules(np.array([np.nan, 100.0]), _rows(2)); assert np.isnan(y[0]) and y[1] > 0


def test_a_dearer_player_never_ends_below_a_cheaper_one():
    """the same player at rising prices: the price ranges ramp slowly enough that the order holds, for every rule and all together"""
    v = np.exp(np.linspace(np.log(1), np.log(4300), 400))
    for d in ("2025-08-20", "2025-10-20", "2025-05-20"):
        for a in (dict(), dict(e_x_ppg_l0=5.0, e_x_ppg_l1=12.0, e_x_contract_left=0.0), dict(e_x_draft_pick=200.0, e_x_contract_left=3.0, e_x_best_rank_4y=90.0)):
            for p in ("QB", "RB", "WR", "TE"):
                R = _rows(400, date=pd.Timestamp(d), pos=p, **a)
                for r in [None] + [[k] for k, _ in T.RULES]: assert (np.diff(T.trait_rules(v, R, r)) > 0).all(), (d, p, r)


def test_no_price_steps_from_one_day_to_the_next():
    """one player with fixed inputs, every day of a year: this stage never moves him more than about 1.1% a day, the pace moves without news are held to"""
    D = pd.date_range("2025-02-01", "2026-03-15"); n = len(D)
    for p in ("QB", "RB", "WR", "TE"):
        for a in (dict(), dict(e_x_contract_left=0.0, exp=2.0), dict(e_x_ppg_l0=5.0, e_x_ppg_l1=12.0)):
            for v in (5.0, 25.0, 100.0, 600.0):
                y = T.trait_rules(np.full(n, v), _rows(n, date=D, pos=p, **a)); assert np.abs(np.diff(np.log(y))).max() < .0115, (p, a, v)


def test_inputs_that_roll_over_in_winter_do_not_step():
    """contract years, last season's numbers and new rivals roll over between late January and early March: the rules on them are at zero then"""
    D = pd.date_range("2026-01-31", "2026-03-01"); n = len(D); v = np.full(n, 100.0)
    for p in ("QB", "RB", "WR", "TE"):
        a = T.trait_rules(v, _rows(n, date=D, pos=p, e_x_contract_left=1.0)); b = T.trait_rules(v, _rows(n, date=D, pos=p, e_x_contract_left=0.0, e_x_ppg_l0=5.0, e_x_ppg_l1=12.0, e_x_vet_deal_cap=0.0))
        assert np.abs(np.log(a / b)).max() < .02, p


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_") and callable(f): f(); print("ok", k)
