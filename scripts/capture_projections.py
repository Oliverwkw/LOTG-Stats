#!/usr/bin/env python3
"""Gameday capture of Sleeper's weekly projections, frozen before kickoff.

Run by sweep_injuries.yml on every sweep. Exits in seconds unless the fixed NFL
schedule has a game today; then it fetches the week's Sleeper projections and
merges into data/sleeper_projection_captures.csv every player whose NFL team
has not kicked off yet, so each player-week keeps the last copy taken before
his game. Why, and what the build does with it: lotg_support.projection_capture.

  python scripts/capture_projections.py              # today's gameday week
  python scripts/capture_projections.py --week 14    # a given week (still pre-kickoff only)
  python scripts/capture_projections.py --dry-run    # fetch and summarise, write nothing
"""
from __future__ import annotations

import argparse
import io
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from lotg_support import projection_capture as C  # noqa: E402
from lotg_support.injury_tracker import _SCHEDULE_URL, gameday_week, season_from_date  # noqa: E402
from lotg_support.projections import fetch_sleeper_week  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=None)
    ap.add_argument("--week", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    season = int(args.season or season_from_date())
    week = args.week if args.week is not None else gameday_week(season)
    if not week:
        print("No NFL game today (or the schedule could not be read): nothing to capture.")
        return 0

    r = requests.get(_SCHEDULE_URL, timeout=60)
    r.raise_for_status()
    kick = C.kickoffs_utc(pd.read_csv(io.StringIO(r.text), low_memory=False), season, int(week))
    if not kick:
        print(f"::warning::no kickoff times for {season} week {week}; nothing captured.")
        return 0

    now = datetime.now(timezone.utc)
    new = C.pre_kickoff_rows(fetch_sleeper_week(season, int(week), keep_team=True), kick, now)
    later = sum(1 for k in kick.values() if now < k)
    print(f"{season} week {week}: {len(new)} projections captured for the {later} of "
          f"{len(kick)} teams not yet kicked off ({now:%Y-%m-%d %H:%M} UTC).")
    if new.empty or args.dry_run:
        if args.dry_run:
            print("[dry run] nothing written.")
        return 0
    path = C.write(C.merge(C.load(ROOT), new), ROOT)
    print(f"-> {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
