"""lotg_support.faab_confirm: a cheap player's rise waits for the next news about him"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / p) for p in ("lib", "src")]
from lotg_support import faab_confirm as C  # noqa: E402


def _rows(n, start="2025-10-01", **k):
    d = pd.date_range(start, periods=n, freq="D").strftime("%Y-%m-%d")
    return pd.DataFrame({**dict(sid=["1"] * n, date=d, pos=["WR"] * n, injury=[""] * n, e_x_dc_rank=[3.0] * n), **k})


V = np.array([4.0, 4.0, 8.0, 8.0, 8.0, 10.0, 6.0, 6.0])


def test_a_rise_waits_and_the_next_news_brings_the_rest():
    y = C.confirm_rise(V, _rows(8))
    assert np.allclose(y[:2], 4.0) and np.isclose(y[2], 8.0 * np.exp(-C.WAIT["WR"] * np.log(2))) and np.allclose(y[2:5], y[2])      # part of the way, and it stays there without news
    assert y[2] < y[5] < 10.0                                                                                                        # the next good week brings more of it


def test_a_fall_counts_in_full_and_no_price_is_raised():
    y = C.confirm_rise(V, _rows(8)); assert (y <= V + 1e-9).all() and np.allclose(y[6:], 6.0)
    down = np.array([9.0, 5.0, 3.0]); assert np.allclose(C.confirm_rise(down, _rows(3)), down)


def test_a_new_role_or_an_injury_tag_does_not_wait():
    assert np.allclose(C.confirm_rise(V[:4], _rows(4, e_x_dc_rank=[3.0, 3.0, 1.0, 1.0])), V[:4])
    assert np.allclose(C.confirm_rise(V[:4], _rows(4, injury=["Out", "Out", "", ""])), V[:4])


def test_only_cheap_players_in_season():
    assert np.allclose(C.confirm_rise(V * 10, _rows(8)), V * 10)                          # $40 and up
    assert np.allclose(C.confirm_rise(V, _rows(8, start="2025-05-01")), V)
    assert np.allclose(C.confirm_rise(np.array([4.0, 4.1, 4.15]), _rows(3)), [4.0, 4.1, 4.15])      # too small a wait to keep


def test_players_do_not_mix_and_order_of_rows_does_not_matter():
    R = pd.concat([_rows(8), _rows(8, sid=["2"] * 8)], ignore_index=True); v = np.r_[V, V[::-1]]; y = C.confirm_rise(v, R)
    p = np.random.default_rng(0).permutation(16); assert np.allclose(C.confirm_rise(v[p], R.iloc[p].reset_index(drop=True)), y[p])
    assert np.allclose(y[:8], C.confirm_rise(V, _rows(8)))


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"): f(); print("ok", n)
