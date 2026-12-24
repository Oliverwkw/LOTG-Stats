"""A trade leg is priced off its own pick: never the 2021 vet draft's row, the 2.09's or a 5.0X's (lotg_support.pick_keys).

Run directly (`python tests/test_pick_keys.py`) or via pytest.
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_ROOT / "lib"), str(_ROOT / "src")]

from lotg_support import faab_derived as D  # noqa: E402
from lotg_support import faab_history as FH  # noqa: E402
from lotg_support import pick_keys as K  # noqa: E402


def test_round_key():
    assert K.round_key(2021, "2.01") == (2021, 2) and K.round_key("2021.0", "2.01") == (2021, 2)
    assert K.round_key("2021 (vet)", "2.08") is None                  # the snake vet draft never names a traded pick
    assert K.round_key(2024, "2.09") == (2024, 209) and K.round_key(2026, "5.02") == (2026, 502)
    assert K.round_key(2020, "5.02", startup=True) == (2020, 5) and K.round_key(2020, "2.09", startup=True) == (2020, 2)
    assert K.round_key("startup", "1.01") is None and K.round_key(None, None) is None


def test_display_label():
    assert K.display_label("2024 209.??") == "2024 2.09" and K.display_label("2026 501.??") == "2026 5.01"
    assert K.display_label("2026 209") == "2026 2.09" and K.display_label("2025 209.09(J. Doe)") == "2025 2.09(J. Doe)"
    for s in ("2024 2.09", "2024 2.??", "2027 4(plehv79)", "2020 19.01", "2025 cond:DOBBINS-2025-2ND"):
        assert K.display_label(s) == s


def test_the_toilet_pick_is_not_a_round_average_2nd():
    f = FH.FaabIndex.load()
    if f is None:
        return
    d = date(2024, 7, 13)
    v = f.pick("2024 209.??", d)
    assert v == f.pick("2024 2.09", d) and abs(v - f.pick("2024 2.08", d)) < 1.0, v
    assert v < f.pick("2024 2.??", d) * 0.8                              # what it read before 2026-12-24
    after = date(2025, 1, 6)                                             # drafted: the player taken with it
    assert FH.pick_value(f, "2024 209.??", ("11619", d), after) == f.player("11619", after) is not None


def test_a_protected_pick_reads_as_its_condition():
    rp = pd.DataFrame({"Year": [2025, 2025], "Number": ["2.08", "2.07"], "Original Team": ["stevenb123", "Oliverwkw"],
                       "Player Picked ID": ["12508", "12517"]})
    pa = pd.DataFrame({"Addition type": ["Draft"], "Date": ["2025-07-20"], "Season": [2025]})
    tr = pd.DataFrame({"Date": ["2022-06-08 02:10:00", "2022-06-09 02:10:00"], "Assets sent": ["", ""],
                       "Assets received": ["2025 2.08(J. Dart); 2025 2.07(M. Taylor)"] * 2})
    (a, _), (b, _) = D.trade_sides(tr, rp, pa)
    assert [x for x, _ in a.picks] == ["2025 cond:DOBBINS-2025-2ND", "2025 2.??"], a.picks
    assert [x for x, _ in b.picks] == ["2025 2.??", "2025 2.??"]         # any other trade: a plain pick


def test_startup_legs_name_their_player():
    nr = pd.DataFrame({"Year": ["startup", "2021 (vet)"], "Number": ["4.07", "4.07"], "Player Picked ID": ["3214", "9"]})
    rp = pd.DataFrame({"Year": [2024], "Number": ["2.09"], "Original Team": ["A"], "Player Picked ID": ["11619"]})
    assert D.drafted_ids(rp, nr) == {(2020, "4.07"): "3214", (2024, "2.09"): "11619"}


def test_the_build_keys_both_maps_through_pick_keys():
    src = (_ROOT / "src" / "lotg.py").read_text()
    for a in ("_pick_slot_lookup: Dict[", "_pick_drafted_ktc: Dict["):
        i = src.index(a)
        assert "_pick_keys.round_key(" in src[i:i + 1500], a


def test_scoreboard_agrees_with_the_builds_side_output():
    side = D.load_side(D.OUT)
    if not side or "_fd_pk_recv" not in side.get("trades", pd.DataFrame()):
        return
    X = D.load()
    tr = X["trades"]
    f = FH.FaabIndex.load()
    D.set_condition_context(f, X["rookie_picks"])
    V = D.Values(f)
    mine = D.trade_sides(tr, X["rookie_picks"], X["player_additions"], X["non_rookie_picks"])
    build = D.trade_sides(tr, X["rookie_picks"], X["player_additions"], X["non_rookie_picks"])
    assert D.use_pick_specs(build, tr, side["trades"]) > 0.9 * len(tr)
    a, b = (D.trade_twins(tr, s, V, date.today()) for s in (mine, build))
    for c in b.columns:
        x, y = pd.to_numeric(a[c]), pd.to_numeric(b[c])
        bad = ((x - y).abs() > 0.11) | (x.isna() != y.isna())
        assert not bad.any(), (c, tr.loc[bad, ["Date", "Team"]].values.tolist()[:6])


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_") and callable(v):
            v(); print("ok", k)
