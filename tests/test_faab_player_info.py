"""faab_frame.player_info: DynastyProcess's "XX" (position unknown) is no position, so Sleeper's is used.

It overrode Sleeper's WR for Rondale Moore (7601), which kept him off the FAAB valuation grid (the grid keeps
QB/RB/WR/TE only), so his 2021 draft pickup never had a FAAB Value (health triage 2026-12-09).
Skips without the committed snapshot. Run: python tests/test_faab_player_info.py
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))


def test_dp_xx_position_falls_back_to_sleeper():
    snap = _ROOT / "exports" / "snapshot"
    if not (snap / "sleeper_players_nfl.json").exists() or not (snap / "dynastyprocess_playerids.csv").exists():
        print("  (skip: no snapshot)")
        return
    from lotg_support.faab_frame import POS, player_info
    pi = player_info(["7601"]).set_index("sid")
    assert pi.loc["7601", "pos"] == "WR", pi.loc["7601", "pos"]
    assert pi.loc["7601", "pos"] in POS


if __name__ == "__main__":
    test_dp_xx_position_falls_back_to_sleeper(); print("ok")
