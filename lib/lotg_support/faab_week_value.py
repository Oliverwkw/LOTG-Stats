"""Week-over-week FAAB value on player_week and team_week.

Each fantasy week is valued at its Monday close (the week runs Tuesday-Monday), from the FAAB value system's
committed dated history (`faab_history.FaabIndex`, the same history the build's "FAAB Value" twin columns read):

  player_week  FAAB Value                                  the player's value at the week's Monday close
               FAAB Value change from previous week        that value minus his value at the previous Monday close
  team_week    Roster FAAB Value                           the sum of FAAB Value over the team's rostered players that
                                                           week (every player_week row: starters, bench, taxi, IR)
               Roster FAAB Value change from previous week this week's Roster FAAB Value minus the team's previous week's
                                                           (same season); trades, adds and drops count. Week 1 has no
                                                           previous week in the sheet, so it is blank.
               FAAB Value of picks held                    the FAAB value of every rookie pick the team holds for the next
                                                           five drafts at the Monday close (faab_history.FaabIndex.pick:
                                                           the next draft's picks by the original team's slot odds, later
                                                           drafts at the round average, on the weekly pick schedule)
               Team FAAB Value                             Roster FAAB Value + FAAB Value of picks held
               Team FAAB Value change from previous week   this week's Team FAAB Value minus the team's previous week's:
                                                           picks traded and picks gaining or losing value count too

The roster columns are players only. A player the history does not value that day (a kicker, a defence, a date before
the history) is blank on player_week and counts 0 in the roster sum.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Optional

import numpy as np
import pandas as pd

VALUE = "FAAB Value"
CHANGE = "FAAB Value change from previous week"
ROSTER = "Roster FAAB Value"
ROSTER_CHANGE = "Roster FAAB Value change from previous week"
PICKS = "FAAB Value of picks held"
TEAM = "Team FAAB Value"
TEAM_CHANGE = "Team FAAB Value change from previous week"
PLAYER_COLUMNS = (VALUE, CHANGE)
TEAM_COLUMNS = (ROSTER, ROSTER_CHANGE, PICKS, TEAM, TEAM_CHANGE)


def player_values(pw: pd.DataFrame, value_of: Callable[[str, date], Optional[float]],
                  close_of: Callable[[int, int], date]) -> pd.DataFrame:
    """(FAAB Value, change) for each player_week row: value_of(sid, d) on the week's Monday close and 7 days before.
    Rows without a Player ID, Year or Week, or with no value that day, are blank."""
    out = pd.DataFrame(index=pw.index, columns=list(PLAYER_COLUMNS), dtype=float)
    if pw is None or pw.empty or not {"Player ID", "Year", "Week"} <= set(pw.columns):
        return out
    yr = pd.to_numeric(pw["Year"], errors="coerce")
    wk = pd.to_numeric(pw["Week"], errors="coerce")
    cache = {}
    for i, sid, y, w in zip(pw.index, pw["Player ID"], yr, wk):
        if pd.isna(y) or pd.isna(w) or sid is None or str(sid).strip() in ("", "nan", "None"):
            continue
        key = (str(sid), int(y), int(w))
        if key not in cache:
            d = close_of(int(y), int(w))
            now, before = value_of(key[0], d), value_of(key[0], d - timedelta(days=7))
            cache[key] = (now, None if now is None or before is None else now - before)
        now, chg = cache[key]
        out.at[i, VALUE] = np.nan if now is None else round(float(now), 1)
        out.at[i, CHANGE] = np.nan if chg is None else round(float(chg), 1)
    return out


def team_values(tw: pd.DataFrame, pw: pd.DataFrame, player_value: pd.Series,
                pick_value: Optional[pd.Series] = None) -> pd.DataFrame:
    """the team columns for each team_week row from the player_week rows' FAAB Value (player_value, aligned with pw)
    and each team-week's held picks' value (pick_value, aligned with tw; blank = unknown). A team-week with no valued
    player is blank; a change is blank when the previous week (same team, same season) has no value."""
    out = pd.DataFrame(index=tw.index, columns=list(TEAM_COLUMNS), dtype=float)
    if tw is None or tw.empty or pw is None or pw.empty or not {"Team", "Year", "Week"} <= set(tw.columns):
        return out
    p = pd.DataFrame({"Team": pw["Team"].astype(str), "Year": pd.to_numeric(pw["Year"], errors="coerce"),
                      "Week": pd.to_numeric(pw["Week"], errors="coerce"), "v": pd.to_numeric(player_value, errors="coerce")})
    p = p.dropna(subset=["Year", "Week"])
    grp = p.groupby(["Team", "Year", "Week"])["v"]
    tot = grp.sum(min_count=1)                      # all-blank -> NaN, not 0
    look = tot.to_dict()
    ty = pd.to_numeric(tw["Year"], errors="coerce")
    twk = pd.to_numeric(tw["Week"], errors="coerce")
    for i, t, y, w in zip(tw.index, tw["Team"].astype(str), ty, twk):
        if pd.isna(y) or pd.isna(w):
            continue
        now = look.get((t, float(y), float(w)), np.nan)
        prev = look.get((t, float(y), float(w) - 1), np.nan)
        out.at[i, ROSTER] = np.nan if pd.isna(now) else round(float(now), 1)
        out.at[i, ROSTER_CHANGE] = np.nan if pd.isna(now) or pd.isna(prev) else round(float(now - prev), 1)
    pk = pd.to_numeric(pick_value, errors="coerce").reindex(tw.index) if pick_value is not None else pd.Series(np.nan, index=tw.index)
    out[PICKS] = pk.round(1)
    team = out[ROSTER] + pk                                          # blank when either part is unknown
    out[TEAM] = team.round(1)
    key = pd.Series(list(zip(tw["Team"].astype(str), ty, twk)), index=tw.index)
    tlook = dict(zip(key, team))
    prev_team = pd.Series([tlook.get((t, y, w - 1), np.nan) for t, y, w in key], index=tw.index, dtype=float)
    out[TEAM_CHANGE] = (team - prev_team).round(1)
    return out
