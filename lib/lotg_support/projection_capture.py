"""Pre-kickoff capture of Sleeper's weekly projections.

WHY: Sleeper's projection API serves the LATEST version of a week's projection
and keeps revising it after the games have been played. The build re-fetches
the current season every Tuesday, so the "Sleeper Projection" it published for
a finished week was Sleeper's post-game revision, not the number the league
saw before kickoff. 2026 week 13: Jaxon Smith-Njigba (MNF) read 28.35 in the
Nov 29 copy, 27.58 on Dec 2 and 26.37 after the Dec 8 refresh (the API's own
`updated_at` was 2026-12-08 05:00 UTC, after his game). The digest called
Jahmyr Gibbs's 27.98 the highest Sleeper projection ever on those revised
numbers [per user, 2026-12-09: "JSN was projected 29"].

WHAT: on each gameday sweep (sweep_injuries.yml),
`scripts/capture_projections.py` fetches the week's Sleeper projections and
keeps a player's row only while his NFL team's game has NOT kicked off yet, so
the row stored for a player-week is the last one taken before his kickoff. The
build (`projections.load_sleeper`) uses that row in place of the API's copy.

LIMITS, stated plainly: a capture is only as close to kickoff as the sweep that
took it, and GitHub's queue delivers sweeps 1-3 hours late (see
sweep_injuries.yml), so a late change Sleeper makes in the last hour is missed.
Weeks with no capture (every week before this file existed, 2026 week 13
included) keep the API's copy, revisions and all: Sleeper keeps no history of
its projections, so those cannot be recovered.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import pandas as pd

CAPTURE_REL = Path("data") / "sleeper_projection_captures.csv"
KEY = ["season", "week", "sleeper_id"]
META = ["team", "kickoff_utc", "captured_at"]   # capture bookkeeping, not projected stats
_ET = "America/New_York"


def capture_path(root: Path) -> Path:
    return Path(root) / CAPTURE_REL


def kickoffs_utc(games: pd.DataFrame, season: int, week: int) -> Dict[str, datetime]:
    """{team: kickoff as an aware UTC datetime} for one regular-season week, from
    the nflverse games table (gameday + gametime are US Eastern)."""
    from lotg_support.gametime import load_schedule
    from zoneinfo import ZoneInfo
    sched = load_schedule(games)
    et = ZoneInfo(_ET)
    return {t: k.replace(tzinfo=et).astimezone(timezone.utc)
            for (s, w, t), k in sched.kickoff.items() if s == int(season) and w == int(week)}


def pre_kickoff_rows(proj: pd.DataFrame, kickoffs: Dict[str, datetime],
                     now: Optional[datetime] = None) -> pd.DataFrame:
    """The rows of one week's fetch (`projections.fetch_sleeper_week(...,
    keep_team=True)`) whose player's team has not kicked off at `now`. A row
    whose team has no game that week (bye, free agent, unknown team) is dropped:
    there is no kickoff to freeze it before."""
    from lotg_support.gametime import norm_team
    if proj is None or proj.empty or "team" not in proj.columns:
        return pd.DataFrame()
    now = now or datetime.now(timezone.utc)
    ko = proj["team"].map(lambda t: kickoffs.get(norm_team(t)) if isinstance(t, str) and t else None)
    keep = ko.map(lambda k: k is not None and now < k).astype(bool)
    out = proj[keep].copy()
    out["kickoff_utc"] = ko[keep].map(lambda k: k.strftime("%Y-%m-%dT%H:%M:%SZ"))
    out["captured_at"] = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out["sleeper_id"] = out["sleeper_id"].astype(str)
    return out.reset_index(drop=True)


def merge(existing: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """One row per (season, week, sleeper_id): the latest capture wins. Every
    capture is pre-kickoff by construction, so the latest is the closest to it."""
    frames = [f for f in (existing, new) if f is not None and not f.empty]
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    df["sleeper_id"] = df["sleeper_id"].astype(str)
    df = df.sort_values("captured_at", kind="stable").drop_duplicates(KEY, keep="last")
    lead = KEY + META
    return df[lead + sorted(c for c in df.columns if c not in lead)] \
        .sort_values(KEY, kind="stable").reset_index(drop=True)


def load(root: Path) -> pd.DataFrame:
    path = capture_path(root)
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    return pd.read_csv(path, dtype={"sleeper_id": str})


def write(df: pd.DataFrame, root: Path) -> Path:
    path = capture_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    path.write_text(buf.getvalue())
    return path


def apply(api: pd.DataFrame, captures: pd.DataFrame, season: int) -> pd.DataFrame:
    """The API's season of Sleeper projections with every captured player-week
    replaced by its pre-kickoff capture (a captured player the API no longer
    projects is added back). Uncaptured rows are left exactly as they were."""
    if captures is None or captures.empty:
        return api
    cap = captures[pd.to_numeric(captures["season"], errors="coerce") == int(season)]
    if cap.empty:
        return api
    cap = cap.drop(columns=[c for c in META if c in cap.columns]).copy()
    cap["sleeper_id"] = cap["sleeper_id"].astype(str)
    cap["has_projection"] = True
    if api is None or api.empty:
        return cap.reset_index(drop=True)
    api = api.copy()
    api["sleeper_id"] = api["sleeper_id"].astype(str)
    have = set(zip(pd.to_numeric(cap["week"]).astype(int), cap["sleeper_id"]))
    hit = [(int(w), s) in have for w, s in zip(pd.to_numeric(api["week"]), api["sleeper_id"])]
    return pd.concat([api[[not h for h in hit]], cap], ignore_index=True)
