"""Pre-kickoff capture of Sleeper projections (lotg_support.projection_capture).

Sleeper revises a week's projections after the games; the gameday sweeps freeze
each player's last pre-kickoff copy and the build prefers it [per user,
2026-12-09: JSN's 2026 wk 13 read 26.37 after Sleeper's post-game revision]."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))

import pandas as pd  # noqa: E402

from lotg_support import projection_capture as C  # noqa: E402

UTC = timezone.utc


def _games():
    # 2026 wk 13: Sunday early (13:00 ET = 18:00 UTC) and MNF (20:15 ET Mon = 01:15 UTC Tue)
    return pd.DataFrame({"season": [2026, 2026], "game_type": "REG", "week": 13,
                         "gameday": ["2026-12-06", "2026-12-07"], "gametime": ["13:00", "20:15"],
                         "home_team": ["DET", "SEA"], "away_team": ["CHI", "LA"]})


def _fetch(rec_yd):
    return pd.DataFrame({"season": 2026, "week": 13, "sleeper_id": ["9221", "9488", "1", "2"],
                         "team": ["DET", "SEA", "LAR", "BUF"], "has_projection": True,
                         "rec_yd": rec_yd})


def test_kickoffs_are_eastern_converted_to_utc():
    k = C.kickoffs_utc(_games(), 2026, 13)
    assert k["DET"] == datetime(2026, 12, 6, 18, 0, tzinfo=UTC)
    assert k["SEA"] == datetime(2026, 12, 8, 1, 15, tzinfo=UTC)
    assert k["LA"] == k["SEA"]


def test_only_teams_not_yet_kicked_off_are_captured():
    k = C.kickoffs_utc(_games(), 2026, 13)
    sunday_pm = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)          # DET under way, SEA not
    rows = C.pre_kickoff_rows(_fetch([38.0, 121.0, 50.0, 60.0]), k, sunday_pm)
    # DET has kicked off; BUF has no game in this table; LAR maps to nflverse's LA
    assert sorted(rows.sleeper_id) == ["1", "9488"]
    assert set(rows.kickoff_utc) == {"2026-12-08T01:15:00Z"}


def test_latest_pre_kickoff_capture_wins_and_api_revision_is_ignored():
    k = C.kickoffs_utc(_games(), 2026, 13)
    wed = C.pre_kickoff_rows(_fetch([37.0, 121.8, 50.0, 60.0]), k, datetime(2026, 12, 2, 12, tzinfo=UTC))
    sun = C.pre_kickoff_rows(_fetch([38.0, 125.0, 51.0, 60.0]), k, datetime(2026, 12, 6, 20, tzinfo=UTC))
    cap = C.merge(C.merge(pd.DataFrame(), wed), sun)
    got = dict(zip(cap.sleeper_id, cap.rec_yd))
    assert got == {"9221": 37.0, "9488": 125.0, "1": 51.0}      # Gibbs frozen at Wednesday's
    # the Tuesday API copy is Sleeper's post-game revision
    api = _fetch([38.3, 120.63, 99.0, 60.0]).drop(columns="team")
    api = pd.concat([api, api.assign(week=12)], ignore_index=True)
    out = C.apply(api, cap, 2026)
    w13 = dict(zip(out[out.week == 13].sleeper_id, out[out.week == 13].rec_yd))
    assert w13 == {"9221": 37.0, "9488": 125.0, "1": 51.0, "2": 60.0}
    assert len(out[out.week == 12]) == 4                           # uncaptured weeks untouched
    assert not set(C.META) & set(out.columns)
    assert C.apply(api, cap, 2025) is api                           # other seasons untouched


def test_committed_captures_are_one_row_per_player_week():
    cap = C.load(_ROOT)
    if cap.empty:
        return
    assert not cap.duplicated(C.KEY).any()
    assert (pd.to_datetime(cap.captured_at) < pd.to_datetime(cap.kickoff_utc)).all()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    print("ok")
