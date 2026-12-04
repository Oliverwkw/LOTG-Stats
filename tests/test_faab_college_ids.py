"""ESPN ids joined as plain integer strings (lotg_support.faab_features.id_str): sportsdataverse's refreshed college
usage files carry player_id as a float (2026-12-04), which matched no ESPN id and dropped every college-usage row."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from lotg_support.faab_features import id_str  # noqa: E402


def test_float_int_and_text_ids_meet():
    assert id_str(pd.Series([4027873.0, 4027873, "4027873", np.nan, None])) == ["4027873", "4027873", "4027873", None, None]
    assert id_str(pd.Series(["abc", -6842.0])) == ["abc", "-6842"]


def test_a_float_usage_id_maps_to_its_gsis():
    espn2g = dict(zip(id_str(pd.Series([4027873, 3116385])), ["00-0037000", "00-0036000"]))
    us = pd.Series([4027873.0, 3116385.0, 1.0])
    assert pd.Series(id_str(us)).map(espn2g).tolist()[:2] == ["00-0037000", "00-0036000"]


if __name__ == "__main__":
    test_float_int_and_text_ids_meet(); test_a_float_usage_id_maps_to_its_gsis(); print("ok")
