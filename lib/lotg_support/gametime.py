"""Game times: which slot each player's NFL game fell in, and where a matchup
stood entering Sunday night, Monday night and its own last game.

Used by the build (player_week "Game slot", the team_week margin and comeback
columns) and by `scripts/inquire.py gametime`, so both read a week the same way.

Inputs are the nflverse schedule the build already caches
(`.cache/nfldata_games.csv`: `gameday`, `weekday`, `gametime` in ET) and the
starters' `NFL team` / `Points` from player_week. A starter's points are placed
at his team's kickoff that week; the league week is the NFL week.

Rules [per user, 2026-10-05]:

- **Game slot** is the kickoff's place in the week: `Thursday` / `Friday` /
  `Saturday` (and `Wednesday` for a Christmas game played before Sunday),
  `Sunday morning` (before 1 pm ET — the international games), `Sunday early`
  (1 pm), `Sunday late` (4 pm), `SNF` (7 pm or later), then `MNF` and, after
  it, `Tuesday` / `Wednesday` (2020's COVID makeups). `Bye` when his team had
  no game that week; N/A without an NFL team.
- **Entering a stage** = every point scored in games that kicked off before it.
  SNF = the first Sunday game at 7 pm or later; Monday = the first game after
  the week's Sunday, so 2020's Tuesday/Wednesday makeups are part of Monday;
  last game = the latest kickoff with a starter from either side of the
  matchup, pulled back to the start of its window (`windows`: a game is over
  GAME_HOURS after kickoff, so the late half of a Monday doubleheader is
  entered when the early half kicks off), and only when it is SNF or later
  (else N/A). A week with no such
  game is N/A. Games that kick off together all count as that stage.
- **Margin entering X** = own points going in minus the opponent's points going
  in. The semifinal +5 counts: points going in are PF minus the starters'
  points from that kickoff on, so the bonus is in from the start.
Comeback columns, per stage X [renamed and extended per user, 2026-10-06]:

- **Margin overcome (entering X)** = how far behind the team was at that moment
  (−Margin entering X), when it was behind and won.
- **Points overcome (entering X)** = the opponent's FINAL score minus own points
  going in, when that is above 0 and the team won (whatever the margin then: it
  is judged against the final, so the opponent's own late players count).
- **% of own points scored X or later** (`in last game` for the last-game stage)
  = own points from that kickoff on ÷ PF. Every game the stage happened in, not
  only comebacks.
- **% of opponent's final points overcome (entering X)** = points overcome ÷ the
  opponent's final.
- **Points / Margin overcome per player left (entering X)** = points / margin
  overcome ÷ the team's own starters still to play from that kickoff on.
- **% of opponent's score overcome (X or later)** = margin overcome ÷ the
  opponent's points going in.
  The overcome columns are N/A unless the team won from behind; % columns are
  fractions (the workbook shows them as percents).
- **Comeback size entering X (P Projection)** and **Comeback size (P
  Projection)** (every kickoff in the week), one set per projection P =
  Sleeper / Claude / Enhanced [per user, 2026-10-07] — every game, comeback or
  not; see `comeback_size`. 0.00 = never behind its expected finish (a blowout
  that never got close). Below is the Claude set; `COMEBACK_MODELS` has how
  the Sleeper and Enhanced sets differ (`projection_comeback_columns`).

Comeback size model [per user, 2026-10-06; chosen by log loss over 2020-25]:
at any kickoff, the team's expected final margin is the margin going in plus
the expected points of its starters still to play minus the opponent's. A
starter's expectation is his CLAUDE PROJECTION — the pre-kickoff expected
points `lotg_support.boldness` computes, player_week's "Claude Projection"
(`claude_expectations`): recency-weighted NFL games scored with that season's
rules, the LOTG rookie-slot prior, the next-man-up cuff lift; a starter known
to be out (a dead start: flagged bye / injured / suspended, scored 0) expects
0. [#481 moved the original columns to the Enhanced projection; since
2026-10-07 each projection has its own set, this one carrying the pre-#481
values.] A start without one falls back to his
season-to-date points per game padded with last season and the position
(`expected_points`). Each player's points vary like 2.0·√(his expectation);
z = expected final margin ÷ the spread of everything still to play; win chance
= Φ(z), taken at the start of each kickoff window (never with a game half
played). A team BEHIND ON THE SCOREBOARD has its hole measured from the
projection less a band for projection error, 2.5 × √(starters still to play)
(`projection_band`) [per user, 2026-10-07]: down 57.38 with 4 left and
projected 58 or 60 is a comeback, projected 69.4 is not. The band is the 75th
percentile of how far the Claude and Sleeper projections (what the league
sees live)
disagree on the final margin. Depth of a hole = −z when z < 0 (standard deviations behind the
expected finish, capped at 10). Comeback size = the largest depth × the win
chance at any later point (1 at the end for a win, 0 for a loss) × how much of
the turnaround in between the team's own players made: HOLD_SHARE (¼) + ¾ × own
share, own share = own points over expectation ÷ (that + the opponent's points
short of expectation), clipped to 0-1. A win from the hole on the team's own
players scores its whole depth; a lead that survived only because the
opponent's late players fell short counts a quarter [per user: a hold is a
comeback, "but not as a big one"]; a loss scores the comeback it was on course
for at its best moment.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

NA = "N/A"

SNF_HOUR = 19        # a Sunday kickoff at 7 pm ET or later is the night game
EARLY_HOUR = 13      # before 1 pm ET: an international morning game
LATE_HOUR = 16       # 4 pm ET window

STAGES = ("SNF", "Monday", "last game")

# Team-week columns, in sheet order.
MARGIN_COLUMNS = {s: f"Margin entering {s}" for s in STAGES}


def _stage_columns(s: str) -> Tuple[str, ...]:
    later = "in last game" if s == "last game" else f"{s} or later"
    after = "last game" if s == "last game" else f"{s} or later"
    return (f"Margin overcome (entering {s})",
            f"Points overcome (entering {s})",
            f"% of own points scored {later}",
            f"% of opponent's final points overcome (entering {s})",
            f"Points overcome per player left (entering {s})",
            f"Margin overcome per player left (entering {s})",
            f"% of opponent's score overcome ({after})",
            f"Comeback size entering {s} (Claude Projection)")


COMEBACK_COLUMNS = {s: _stage_columns(s) for s in STAGES}
COMEBACK_SIZE_COLUMN = "Comeback size (Claude Projection)"
TEAM_WEEK_COLUMNS: Tuple[str, ...] = tuple(
    [MARGIN_COLUMNS[s] for s in STAGES] + [c for s in STAGES for c in COMEBACK_COLUMNS[s]]
    + [COMEBACK_SIZE_COLUMN])
# Fractions on the sheet (the workbook formats them as percents).
PERCENT_COLUMNS = frozenset(c for s in STAGES for c in COMEBACK_COLUMNS[s] if c.startswith("% of "))
# What was overcome, on a comeback only: the digest ranks only the high end —
# the low end is a pile of 0.1-point "comebacks", not records.
HIGH_END_ONLY = frozenset(c for s in STAGES for i, c in enumerate(COMEBACK_COLUMNS[s])
                          if i in (0, 1, 3, 4, 5, 6))
# #477's names -> today's, for the columns whose meaning and scale did not change
# (the digest snapshot keys boards by column name). The two old % columns were
# 0-100 and are fractions now, and "% of points going in" became a different
# stat, so they start fresh rather than being carried over.
LEGACY_COLUMNS = {
    old: new for s in STAGES for old, new in (
        (f"Down entering {s} comeback (margin overcome)", COMEBACK_COLUMNS[s][0]),
        (f"Down entering {s} comeback (points overcome)", COMEBACK_COLUMNS[s][1]),
        (f"Down entering {s} comeback (per player left)", COMEBACK_COLUMNS[s][4]),
        # #479-#481's names: on the Claude projections until #481 moved them to
        # Enhanced; one set per projection since 2026-10-07 [per user], the
        # Claude set carrying the pre-#481 values — so the digest's boards
        # carry over to it.
        (f"Comeback size (entering {s})", COMEBACK_COLUMNS[s][7]))
} | {"Comeback size": COMEBACK_SIZE_COLUMN}

# Comeback size model (see the module docstring).
SD_PER_ROOT_POINT = 2.0        # a starter's points vary like 2.0·√(his Claude projection)
HOLD_SHARE = 0.25              # what a turnaround counts for when the team's own players did none of it
# The sheet's Comeback / Choke size is out of 100: SIZE_FULL_SCALE standard
# deviations = 100, capped there [per user, 2026-10-12: "set 100 as 3 which I
# assume is basically unreachable"; then 3.5] — a win from a 1-in-4,300 spot,
# all on the team's own players; 2020-26's biggest is 2.9 (82.86).
SIZE_FULL_SCALE = 3.5
Z_CAP = 10.0
BAND_PER_ROOT_STARTER = 2.5    # projection-error band for a team behind on the scoreboard (Claude)


@dataclass(frozen=True)
class ComebackModel:
    """How one projection's Comeback size reads a matchup: `win` "calibrated"
    (Φ of the projected margin over sd·√ projected points) or "app" (the
    Sleeper app-style A^k/(A^k+B^k), k = APP_WIN_EXPONENT, read as z = Φ⁻¹);
    `band` = the projection-error band per √(starters left) for a team behind
    on the scoreboard: the 75th percentile of how far that projection and
    Sleeper's (what the league sees) disagree on the final margin, 2020-26
    trailing windows — Claude 2.42 (2.5), Enhanced 1.60, Sleeper 0 (it IS
    what the league sees) [per user, 2026-10-07: "fix band to match each"]."""
    win: str
    sd: float
    band: float


# One Comeback size set per projection [per user, 2026-10-07: "make the
# comeback size columns separate for all three projections like others"].
COMEBACK_MODELS: Dict[str, ComebackModel] = {
    "Sleeper": ComebackModel("app", SD_PER_ROOT_POINT, 0.0),
    "Claude": ComebackModel("calibrated", SD_PER_ROOT_POINT, BAND_PER_ROOT_STARTER),
    # Enhanced: spread refit by log loss (0.375 v 0.393 on Claude), 2020-25
    "Enhanced": ComebackModel("calibrated", 1.8, 1.6),
}
_MODEL_ALIASES = {"calibrated": "Claude", "app": "Sleeper"}
GAME_HOURS = 3.0               # a game is over this long after kickoff (see `windows`)
# Fallback expectation, for a starter boldness has none for (or a build where
# boldness failed): season-to-date PPG padded with last season and the position.
EXPECT_POSITION_GAMES = 6      # games' worth of the position average in a starter's expectation
EXPECT_LAST_SEASON_GAMES = 4   # games' worth of his last-season average, when he has one
POSITION_PRIOR_STARTS = 20     # starts' worth of the fixed seed in the position average
POSITION_SEED = {"QB": 18.0, "RB": 15.0, "WR": 14.0, "TE": 11.5}   # starter PPG, 2020-25, rounded
SEED_OTHER = 14.0
GAME_SLOT_COLUMN = "Game slot"

# Sleeper / ESPN spellings the nflverse schedule writes differently.
_TEAM_ALIASES = {"LAR": "LA", "JAC": "JAX", "WSH": "WAS", "LVR": "LV", "OAK": "LV",
                 "SD": "LAC", "STL": "LA"}


# Games nflverse struck but the league played: see lotg_support.struck_games.
from lotg_support.struck_games import STRUCK_GAMES, restore_struck_games  # noqa: E402,F401


def norm_team(team) -> str:
    t = str(team or "").strip().upper()
    return _TEAM_ALIASES.get(t, t)


@dataclass(frozen=True)
class Schedule:
    """Kickoffs (naive ET datetimes) per (season, week, team), and each week's Sunday."""
    kickoff: Dict[Tuple[int, int, str], datetime]
    sunday: Dict[Tuple[int, int], date]

    def week_kickoffs(self, season: int, week: int) -> List[datetime]:
        return sorted({k for (s, w, _t), k in self.kickoff.items() if s == season and w == week})

    def team_kickoff(self, season, week, team) -> Optional[datetime]:
        return self.kickoff.get((int(season), int(week), norm_team(team)))

    def stage_start(self, season: int, week: int, stage: str) -> Optional[datetime]:
        """First kickoff of a league-wide stage: 'SNF', 'Monday', or any game
        slot name ('Sunday early', 'Sunday late', ...). None if the week has none."""
        sun = self.sunday.get((int(season), int(week)))
        if sun is None:
            return None
        if stage == "Monday":
            stage = "MNF"
        ks = self.week_kickoffs(int(season), int(week))
        if stage == "MNF":   # the first game after Sunday, makeups included
            later = [k for k in ks if k.date() > sun]
            return later[0] if later else None
        hit = [k for k in ks if game_slot(k, sun) == stage]
        return hit[0] if hit else None


def load_schedule(games: pd.DataFrame) -> Schedule:
    """Schedule from the nfldata games table (regular season only — the league's
    weeks are NFL regular-season weeks)."""
    kick: Dict[Tuple[int, int, str], datetime] = {}
    sunday: Dict[Tuple[int, int], date] = {}
    if games is None or games.empty or not {"season", "week", "gameday", "gametime",
                                            "home_team", "away_team"}.issubset(games.columns):
        return Schedule(kick, sunday)
    g = restore_struck_games(games)
    if "game_type" in g.columns:
        g = g[g["game_type"].astype(str).str.upper() == "REG"]
    for s, w, gd, gt, h, a in g[["season", "week", "gameday", "gametime", "home_team", "away_team"]] \
            .dropna(subset=["season", "week", "gameday"]).itertuples(index=False):
        try:
            d = datetime.strptime(str(gd)[:10], "%Y-%m-%d").date()
            hh, mm = (str(gt).strip() or "13:00").split(":")[:2] if isinstance(gt, str) else ("13", "00")
            k = datetime.combine(d, time(int(hh), int(mm)))
        except (ValueError, TypeError):
            continue
        for t in (h, a):
            if isinstance(t, str) and t:
                kick[(int(s), int(w), norm_team(t))] = k
        if d.weekday() == 6:
            sunday[(int(s), int(w))] = d
    return Schedule(kick, sunday)


def game_slot(kickoff: Optional[datetime], sunday: Optional[date]) -> str:
    """The kickoff's slot in its week (see the module docstring)."""
    if kickoff is None:
        return "Bye"
    d = kickoff.date()
    if sunday is None or d != sunday:
        if sunday is not None and d > sunday and d.weekday() == 0:
            return "MNF"
        return kickoff.strftime("%A")
    h = kickoff.hour
    if h < EARLY_HOUR:
        return "Sunday morning"
    if h < LATE_HOUR:
        return "Sunday early"
    if h < SNF_HOUR:
        return "Sunday late"
    return "SNF"


def player_slot(schedule: Schedule, season, week, nfl_team) -> str:
    """Game slot for a player_week row; N/A without a real NFL team."""
    t = norm_team(nfl_team)
    if not t or t in ("NFL", "NAN", "NONE", "FA", "N/A"):
        return NA
    try:
        s, w = int(season), int(week)
    except (TypeError, ValueError):
        return NA
    return game_slot(schedule.kickoff.get((s, w, t)), schedule.sunday.get((s, w)))


def late_threshold(sunday: Optional[date]) -> Optional[datetime]:
    """'After Sunday afternoon': Sunday 7 pm ET."""
    return datetime.combine(sunday, time(SNF_HOUR)) if sunday else None


# A starter's week: (kickoff or None, points, expected points, known out?).
# Known out (a dead start: flagged bye / injured / suspended, scored 0)
# expects 0 with no spread — the lineup's manager could see it before kickoff.
Play = Tuple[Optional[datetime], float, float, bool]


def _mu(s: Sequence) -> float:
    return 0.0 if len(s) > 3 and s[3] else s[2]


def _var(s: Sequence, sd: float = SD_PER_ROOT_POINT) -> float:
    return 0.0 if len(s) > 3 and s[3] else sd ** 2 * max(s[2], 1.0)


def points_from(starters: Iterable[Sequence], t: datetime) -> float:
    """Points scored in games kicking off at or after t."""
    return sum(s[1] for s in starters if s[0] is not None and s[0] >= t)


def _left(starters: Iterable[Sequence], t: datetime) -> List[Sequence]:
    return [s for s in starters if s[0] is not None and s[0] >= t]


def comeback(own_in: float, opp_final: float, won: bool, players_left: int = 0):
    """(points overcome, fraction of own points going in, fraction of the
    opponent's final, per own player left), or None."""
    deficit = round(float(opp_final) - float(own_in), 2)
    if not won or deficit <= 0:
        return None
    pct_in = round(deficit / own_in, 4) if own_in > 0 else None
    pct_opp = round(deficit / opp_final, 4) if opp_final > 0 else None
    per_player = round(deficit / players_left, 2) if players_left > 0 else None
    return deficit, pct_in, pct_opp, per_player


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def win_z(own_in: float, opp_in: float, own_left: Sequence[Sequence],
          opp_left: Sequence[Sequence], band: float = 0.0, sd: float = SD_PER_ROOT_POINT) -> float:
    """Expected final margin (less `band`) ÷ its spread (sd·√ expected points),
    from points going in and the expected points of the starters still to play
    (capped at ±Z_CAP)."""
    mean = own_in - opp_in + sum(_mu(s) for s in own_left) - sum(_mu(s) for s in opp_left) - band
    var = sum(_var(s, sd) for s in list(own_left) + list(opp_left))
    if var <= 0:
        z = Z_CAP if mean > 0 else (-Z_CAP if mean < 0 else 0.0)
    else:
        z = mean / math.sqrt(var)
    return max(-Z_CAP, min(Z_CAP, z))


def projection_band(own_in: float, opp_in: float, own_left: Sequence[Sequence],
                    opp_left: Sequence[Sequence], per_root: float = BAND_PER_ROOT_STARTER) -> float:
    """Points of projection error a team BEHIND ON THE SCOREBOARD is allowed:
    `per_root` × √(starters still to play on both sides, known outs aside); 0
    when level or ahead. [per user, 2026-10-07] down 57.38 with 4 starters
    projected 58 or 60 is a comeback, projected 69.4 is not. `per_root` is the
    projection's own (`ComebackModel.band`): 2.5 on Claude (5.0 for 4 left),
    1.6 on Enhanced, 0 on Sleeper."""
    if own_in - opp_in >= 0:
        return 0.0
    n = sum(1 for s in list(own_left) + list(opp_left) if not (len(s) > 3 and s[3]))
    return per_root * math.sqrt(n)


def _own_part(hole: Sequence[float], later: Sequence[float]) -> float:
    """HOLD_SHARE + the rest × the share of the turnaround between two points
    that the team's own players made (points over their expectation), against
    the opponent's falling short of theirs. 1 = all its own doing; HOLD_SHARE =
    none (a lead that survived the opponent's late players, own side done)."""
    own = hole[1] - later[1]
    turn = own + (hole[2] - later[2])
    share = min(1.0, max(0.0, own / turn)) if turn > 0 else 0.0
    return HOLD_SHARE + (1.0 - HOLD_SHARE) * share


def comeback_size(points: Sequence[Sequence[float]], final: float, from_first: bool = False,
                  side: Optional[str] = None, scaled: bool = False) -> float:
    """Largest depth (−z, when behind) × the win chance at any later point ×
    the own-doing factor (`_own_part`) between them; the end counts as win
    chance `final` (1 win, 0 loss, ½ tie). `points` in time order, each
    (z, own players' points over expectation still to come, the opponent's
    shortfall still to come[, the hole's z: z with the projection band]) — a
    bare z means no split is known (factor 1). The hole's depth reads the
    banded z (`projection_band`), the later win chance the plain one.
    `from_first` = only the first point's hole counts (a stage's version).
    `side` [per user, 2026-10-12]: "down" = only holes the team was in while
    BEHIND on the scoreboard (a comeback), "up" = only holes it was in while
    AHEAD on it (projected to lose all the same — the opponent's choke, when
    the team won); a point needs its scoreboard margin (5th item) to count
    for either. None = every hole. `scaled` = on the sheet's 0-100 scale
    (`SIZE_FULL_SCALE` standard deviations = 100, capped) instead of
    standard deviations."""
    split = [p for p in points if isinstance(p, (tuple, list))]
    pts = [p if isinstance(p, (tuple, list)) else (p, 0.0, 0.0) for p in points]
    later = [(_phi(p[0]), p) for p in pts] + [(final, (None, 0.0, 0.0))]
    best = 0.0
    for i, hole in enumerate(pts[:1] if from_first else pts):
        if side is not None and not (len(hole) > 4 and (hole[4] < 0 if side == "down" else hole[4] > 0)):
            continue
        depth = max(0.0, -(hole[3] if len(hole) > 3 else hole[0]))
        for chance, p in later[i + 1:]:
            if depth:
                best = max(best, depth * chance * (_own_part(hole, p) if split else 1.0))
    if scaled:
        return round(min(100.0, best * 100.0 / SIZE_FULL_SCALE), 2)
    return round(best, 2)


def matchup_stage(own: Sequence[Sequence], opp: Sequence[Sequence],
                  own_final: float, opp_final: float, won: bool,
                  t: Optional[datetime]) -> dict:
    """Margin entering t and the comeback from t, for one side of a matchup."""
    if t is None:
        return {"in": None, "opp_in": None, "margin": None, "left": None, "comeback": None}
    own_in = round(own_final - points_from(own, t), 2)
    opp_in = round(opp_final - points_from(opp, t), 2)
    left = len(_left(own, t))
    return {"in": own_in, "opp_in": opp_in, "margin": round(own_in - opp_in, 2), "left": left,
            "comeback": comeback(own_in, opp_final, won, left)}


def checkpoint_z(own: Sequence[Sequence], opp: Sequence[Sequence], own_final: float,
                 opp_final: float, t: datetime, sd: float = SD_PER_ROOT_POINT) -> float:
    """win_z entering kickoff t."""
    return win_z(own_final - points_from(own, t), opp_final - points_from(opp, t),
                 _left(own, t), _left(opp, t), sd=sd)


def comeback_model(model) -> ComebackModel:
    """A ComebackModel, a projection name ("Claude" / "Enhanced" / "Sleeper") or
    the old win names ("calibrated" = Claude, "app" = Sleeper)."""
    if isinstance(model, ComebackModel):
        return model
    return COMEBACK_MODELS[_MODEL_ALIASES.get(model, model)]


def checkpoint(own: Sequence[Sequence], opp: Sequence[Sequence], own_final: float,
               opp_final: float, t: datetime, model="Claude") -> Tuple[float, float, float, float, float]:
    """(z, own points over expectation still to come, opponent's shortfall
    still to come, the hole's z with the projection band, the scoreboard
    margin) entering kickoff t — a `comeback_size` point."""
    ol, pl = _left(own, t), _left(opp, t)
    own_in, opp_in = own_final - points_from(own, t), opp_final - points_from(opp, t)
    rest = (sum(s[1] - _mu(s) for s in ol), sum(_mu(s) - s[1] for s in pl))
    m = comeback_model(model)
    band = projection_band(own_in, opp_in, ol, pl, m.band)
    if m.win == "app":
        # The app-style win % [per user, 2026-10-07: "use app-style win % inside
        # it"], read on the same z scale (z = Φ⁻¹(win %)) so a hole still reads
        # in standard deviations: own and opponent projected finals = points so
        # far + the remaining starters' projections; any band comes off ours.
        a = own_in + sum(_mu(s) for s in ol)
        b = opp_in + sum(_mu(s) for s in pl)
        done = _scored_share(own_in, opp_in, a, b)
        return (_app_z(a, b, done), rest[0], rest[1], _app_z(a - band, b, done), own_in - opp_in)
    return (win_z(own_in, opp_in, ol, pl, sd=m.sd), rest[0], rest[1],
            win_z(own_in, opp_in, ol, pl, band, sd=m.sd), own_in - opp_in)


def _app_z(own_final: float, opp_final: float, scored: float = 0.0) -> float:
    """The app-style win % as a z: Φ⁻¹, capped at ±Z_CAP. NOT held to the
    app's 1-99% [per user, 2026-10-12: the size columns only may go below 1%],
    so a Sleeper-projection hole can run deeper than Φ⁻¹(1%) = 2.33."""
    from statistics import NormalDist
    p = min(max(app_win_pct(own_final, opp_final, scored, hold=False), 1e-12), 1 - 1e-12)
    return max(-Z_CAP, min(Z_CAP, NormalDist().inv_cdf(p)))


def kickoffs(own: Sequence[Sequence], opp: Sequence[Sequence]) -> List[datetime]:
    """The matchup's distinct kickoffs, in order."""
    return sorted({s[0] for s in list(own) + list(opp) if s[0] is not None})


def windows(own: Sequence[Sequence], opp: Sequence[Sequence]) -> List[datetime]:
    """The matchup's kickoff windows, by their first kickoff: a kickoff opens a
    new window only when every earlier game is over (GAME_HOURS after its
    kickoff). 4:05 + 4:25, or a Monday doubleheader, is one window: entering
    the 4:25 game, the 4:05 game is still being played, so no moment has the
    one done and the other not started [per user, 2026-10-06]."""
    out: List[datetime] = []
    prev = None
    for k in kickoffs(own, opp):
        if prev is None or k - prev >= timedelta(hours=GAME_HOURS):
            out.append(k)
        prev = k
    return out


def last_game_start(schedule: Schedule, season: int, week: int,
                    own: Sequence[Sequence], opp: Sequence[Sequence]) -> Optional[datetime]:
    """Start of the matchup's last window (`windows`: the latest kickoff with a
    starter from either side, pulled back to the first kickoff of any game still
    being played then), if SNF or later."""
    ws = windows(own, opp)
    thr = late_threshold(schedule.sunday.get((int(season), int(week))))
    if not ws or thr is None:
        return None
    return ws[-1] if ws[-1] >= thr else None


def _won(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "1.0", "yes")


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


# ---------------------------------------------------------------------------
# The 2026+ two-week final [per user, 2026-12-23]: weeks 16 & 17 are ONE game
# decided by combined points-for, so its win % / comeback / choke / margin
# columns are judged on the whole round: "chance of winning the whole matchup",
# with the stages (SNF, Monday, last game) only week 17's — being down entering
# week 16's Monday night is not a comeback stage. The legs are folded into one
# matchup (both legs' starters, each at his own kickoff) written on the LAST
# leg's row; the first leg's row keeps only the pre-round win %. A round with a
# leg still to play (its Win? blank) gets nothing until it is decided.
# ---------------------------------------------------------------------------
TWO_WEEK_FINAL_FROM = 2026
_FINAL_ROUND_NAMES = frozenset({"final", "3rd place", "toilet final", "toilet trash"})


def _final_round_legs(team_week: pd.DataFrame) -> Dict[Tuple[str, int], List[int]]:
    """(Team, Year) -> its two-week-final legs (weeks, in order), 2026+ only:
    the weeks labelled with a finals-round name (Final / 3rd Place / Toilet
    Final / Toilet Trash)."""
    out: Dict[Tuple[str, int], List[int]] = {}
    if team_week is None or team_week.empty or "Week Name" not in team_week.columns:
        return out
    for t, y, w, n in team_week[["Team", "Year", "Week", "Week Name"]].itertuples(index=False, name=None):
        y_, w_ = _num(y), _num(w)
        if y_ is None or w_ is None or int(y_) < TWO_WEEK_FINAL_FROM:
            continue
        if str(n).strip().lower() in _FINAL_ROUND_NAMES:
            out.setdefault((str(t), int(y_)), []).append(int(w_))
    return {k: sorted(set(v)) for k, v in out.items()}


def fold_two_week_finals(team_week: pd.DataFrame, plays: Dict) -> Tuple[pd.DataFrame, Dict]:
    """`team_week` and `plays` with each 2026+ two-week final folded into one
    matchup. The last leg's row carries the round: PF and points against summed
    over the legs, its Win? (the round's result, stamped by the build), and
    `_round_pre` = the last leg's first kickoff (where its pre-week win % is
    taken; "none" without one). The first leg's row stays only for the pre-round win % (`_round_pre`
    = "round"). Both keys' plays = every leg's starters at their own kickoffs.
    A round not fully played (one leg, or a blank Win?) is dropped."""
    legs = _final_round_legs(team_week)
    if not legs:
        return team_week, plays
    orig, plays = plays, dict(plays)
    tw = team_week.copy()
    tw["_round_pre"] = None
    yrs = pd.to_numeric(tw["Year"], errors="coerce")
    wks = pd.to_numeric(tw["Week"], errors="coerce")
    drop = []
    for (team, y), ws in legs.items():
        rows = tw[(tw["Team"].astype(str) == team) & (yrs == y) & wks.isin(ws)]
        decided = rows["Win?"].map(lambda v: str(v).strip().lower() in
                                   ("true", "false", "1", "0", "1.0", "0.0", "0.5")).all()
        if len(ws) < 2 or not decided:
            drop.extend(rows.index)
            continue
        last = rows.index[wks[rows.index].argmax()]
        first = rows.index[wks[rows.index].argmin()]
        pf = sum(_num(v) or 0.0 for v in rows["PF"])
        pa = sum(_num(v) or 0.0 for v in rows["Points against"])
        tw.loc[last, "PF"] = round(pf, 2)
        tw.loc[last, "Points against"] = round(pa, 2)
        tw.loc[first, "PF"] = round(pf, 2)
        tw.loc[first, "Points against"] = round(pa, 2)
        combined = [p for w in ws for p in orig.get((team, y, w), [])]
        for w in ws:
            plays[(team, y, w)] = combined
        opp = str(tw.at[last, "Opponent"])
        leg2 = kickoffs(orig.get((team, y, ws[-1]), []), orig.get((opp, y, ws[-1]), []))
        tw.at[last, "_round_pre"] = leg2[0] if leg2 else "none"
        tw.at[first, "_round_pre"] = "round"
        drop.extend(i for i in rows.index if i not in (first, last))
    return tw.drop(index=drop), plays


def _round_first_leg(rec: Dict) -> bool:
    """The first leg of a folded two-week final: pre-round win % only."""
    return rec.get("_round_pre") == "round"


def expected_points(player_week: pd.DataFrame, schedule: Schedule) -> pd.Series:
    """Each starter row's expected points (NaN elsewhere), from games before
    that week only: his points per game this season, padded with
    EXPECT_LAST_SEASON_GAMES at his last-season average and EXPECT_POSITION_GAMES
    at the position's starter average to date. History = his rostered weeks with
    a game on the schedule (bench weeks too); keyed by Player ID when the frame
    has one (the build), else by name (the exports)."""
    out = pd.Series(float("nan"), index=player_week.index, dtype=float)
    if player_week is None or player_week.empty:
        return out
    id_col = next((c for c in ("Player ID", "Player") if c in player_week.columns), None)
    key = player_week[id_col].astype(str) if id_col else pd.Series(  # no names: no history
        [f"row {i}" for i in player_week.index], index=player_week.index)
    yr = pd.to_numeric(player_week["Year"], errors="coerce")
    wk = pd.to_numeric(player_week["Week"], errors="coerce")
    pts = pd.to_numeric(player_week["Points"], errors="coerce").fillna(0.0)
    pos = player_week["Position"].astype(str) if "Position" in player_week.columns \
        else pd.Series("", index=player_week.index)
    starter = player_week["Starter/Bench"].astype(str).str.lower() == "starter"
    had_game = pd.Series([y == y and w == w and schedule.team_kickoff(y, w, t) is not None
                          for y, w, t in zip(yr, wk, player_week["NFL team"])], index=player_week.index)
    t = yr * 100 + wk
    hist: Dict[str, Tuple[list, list]] = {}
    for k, tt, p in sorted(zip(key[had_game], t[had_game], pts[had_game]), key=lambda r: (r[0], r[1])):
        h = hist.setdefault(k, ([], []))
        h[0].append(int(tt)); h[1].append(float(p))
    # position starter average over every start before the week
    pos_hist: Dict[str, Tuple[list, list]] = {}
    for ps, tt, p in sorted(zip(pos[starter & had_game], t[starter & had_game], pts[starter & had_game]),
                            key=lambda r: (r[0], r[1])):
        h = pos_hist.setdefault(ps, ([], [0.0]))
        h[0].append(int(tt)); h[1].append(h[1][-1] + float(p))
    for i in player_week.index[starter & t.notna()]:
        ti, y, ps = int(t[i]), int(yr[i]), pos[i]
        seed = POSITION_SEED.get(ps, SEED_OTHER)
        ph = pos_hist.get(ps)
        n_pos = bisect_left(ph[0], ti) if ph else 0
        m0 = ((ph[1][n_pos] if ph else 0.0) + POSITION_PRIOR_STARTS * seed) / (n_pos + POSITION_PRIOR_STARTS)
        num, den = EXPECT_POSITION_GAMES * m0, float(EXPECT_POSITION_GAMES)
        h = hist.get(key[i])
        if h:
            ts, ps_ = h
            a, b = bisect_left(ts, (y - 1) * 100), bisect_left(ts, y * 100)
            if b > a:
                num += EXPECT_LAST_SEASON_GAMES * sum(ps_[a:b]) / (b - a)
                den += EXPECT_LAST_SEASON_GAMES
            c = bisect_left(ts, ti)
            num += sum(ps_[b:c]); den += c - b
        out[i] = num / den
    return out


def claude_projections(seasons: Sequence[int]) -> pd.DataFrame:
    """Every start's Claude projection — the pre-kickoff expected points
    `lotg_support.boldness` computes, the ones the build hands
    `team_week_columns` — read off the committed exports and snapshot: Year,
    Week, Team, Player, Player ID, E starter, Dead start?."""
    from lotg_support import boldness as B
    frames = []
    for season in sorted({int(x) for x in seasons}):
        b = B.boldness(season, include_live=False)
        if not b.empty:
            frames.append(b[b["Starter ID"].notna()][["Year", "Week", "Team", "Starter", "Starter ID",
                                                       "E starter", "Dead start?"]])
    if not frames:
        return pd.DataFrame(columns=["Year", "Week", "Team", "Player", "Player ID", "E starter", "Dead start?"])
    return pd.concat(frames, ignore_index=True).rename(columns={"Starter": "Player", "Starter ID": "Player ID"})


def claude_expectations(player_week: pd.DataFrame) -> pd.DataFrame:
    """Every start's Claude projection — what the build's Comeback size (Claude
    projections) reads — from player_week's "Claude Projection" (0 for a dead
    start, which `Dead start?` also marks): the pre-kickoff E boldness
    computes, the same one it judged lineups on before #481."""
    return projection_expectations(player_week, "Claude Projection")


def enhanced_projections(player_week: pd.DataFrame) -> pd.DataFrame:
    """Every start's Enhanced projection (`projection_expectations` reads any
    projection column through it) from player_week's own "Enhanced
    Projection" column: Year, Week, Team, Player, E starter, Dead start? (a
    starter flagged bye / injured / suspended who scored 0)."""
    cols = ["Year", "Week", "Team", "Player", "E starter", "Dead start?"]
    if player_week is None or player_week.empty or "Enhanced Projection" not in player_week.columns:
        return pd.DataFrame(columns=cols)
    st = player_week[player_week["Starter/Bench"].astype(str).str.lower() == "starter"]
    flag = pd.Series(False, index=st.index)
    for c in ("Bye?", "Injury?", "Suspension?"):
        if c in st.columns:
            flag = flag | st[c].astype(str).str.lower().isin(("true", "1", "1.0"))
    dead = flag & (pd.to_numeric(st["Points"], errors="coerce").fillna(0) == 0)
    return pd.DataFrame({"Year": st["Year"], "Week": st["Week"], "Team": st["Team"], "Player": st["Player"],
                         "E starter": pd.to_numeric(st["Enhanced Projection"], errors="coerce"),
                         "Dead start?": dead})


def starter_plays(player_week: pd.DataFrame, schedule: Schedule,
                  expected: Optional[pd.DataFrame] = None) -> Dict[Tuple[str, int, int], List[Play]]:
    """(Team, Year, Week) -> [(kickoff or None, points, expected points, known
    out?)] over the week's starters. `expected` = the Claude projection (pre-kickoff
    expectation per start (Year, Week, Team, Player ID or Player, E starter,
    Dead start?: the build's `boldness.build_columns`, or
    `claude_projections`); a start it lacks falls back to `expected_points`."""
    out: Dict[Tuple[str, int, int], List[Play]] = {}
    if player_week is None or player_week.empty:
        return out
    mu = expected_points(player_week, schedule)
    st = player_week[player_week["Starter/Bench"].astype(str).str.lower() == "starter"]
    known: Dict[tuple, Tuple[float, bool]] = {}
    key_col = None
    if expected is not None and not expected.empty:
        key_col = next((c for c in ("Player ID", "Player") if c in expected.columns and c in st.columns), None)
    if key_col:
        for y, w, t, k, e, d in expected[["Year", "Week", "Team", key_col, "E starter", "Dead start?"]] \
                .itertuples(index=False, name=None):
            e_ = _num(e)
            if _num(y) is not None and _num(w) is not None and e_ is not None:
                known[(int(_num(y)), int(_num(w)), str(t), str(k))] = (e_, _won(d))
    keys = st[key_col].astype(str) if key_col else pd.Series("", index=st.index)
    for i, team, y, w, nfl, pts, k in zip(st.index, st["Team"], st["Year"], st["Week"], st["NFL team"],
                                          st["Points"], keys):
        y_, w_ = _num(y), _num(w)
        if y_ is None or w_ is None:
            continue
        e = known.get((int(y_), int(w_), str(team), k))
        if e is None:
            m = mu.get(i)
            e = (m if m is not None and m == m else 0.0, False)
        out.setdefault((str(team), int(y_), int(w_)), []).append(
            (schedule.team_kickoff(y_, w_, nfl), _num(pts) or 0.0, e[0], e[1]))
    return out


def starter_kickoffs(player_week: pd.DataFrame, schedule: Schedule) -> Dict[Tuple[str, int, int], list]:
    """(Team, Year, Week) -> [(kickoff or None, points)] over the week's starters."""
    return {k: [(s[0], s[1]) for s in v] for k, v in starter_plays(player_week, schedule).items()}


def _pct(num, den) -> Optional[float]:
    return round(num / den, 4) if num is not None and den is not None and den > 0 else None


def stage_rows(team_week: pd.DataFrame, player_week: pd.DataFrame, schedule: Schedule,
               stage: str, plays: Optional[Dict] = None,
               expected: Optional[pd.DataFrame] = None, model="Claude") -> pd.DataFrame:
    """Every team-week entering one stage: points going in on both sides, the
    margin, the comeback (vs the opponent's final) and its size. `stage` is
    'SNF', 'Monday', 'last game' or any game slot name. Percents are fractions."""
    starts = plays if plays is not None else starter_plays(player_week, schedule, expected)
    rows = []
    cols = list(team_week.columns)
    for vals in team_week.itertuples(index=False, name=None):
        rec = dict(zip(cols, vals))
        if _round_first_leg(rec):        # a two-week final is judged on its last leg's row
            continue
        y, w = _num(rec.get("Year")), _num(rec.get("Week"))
        pf, pa = _num(rec.get("PF")), _num(rec.get("Points against"))
        if y is None or w is None or pf is None or pa is None:
            continue
        y, w = int(y), int(w)
        own = starts.get((str(rec["Team"]), y, w), [])
        opp = starts.get((str(rec["Opponent"]), y, w), [])
        if stage == "last game":
            t = last_game_start(schedule, y, w, own, opp)
        else:
            t = schedule.stage_start(y, w, stage)
        won = _won(rec.get("Win?"))
        final = 1.0 if won else (0.5 if pf == pa else 0.0)
        m = matchup_stage(own, opp, pf, pa, won, t)
        cb = m["comeback"]
        margin_over = -m["margin"] if won and m["margin"] is not None and m["margin"] < 0 else None
        size = choke = None
        if t is not None:
            # Nothing changes between the stage and the matchup's next window,
            # so later points start after that one (never the same state twice);
            # only window starts are moments with every earlier game over.
            ks = windows(own, opp)
            k0 = next((k for k in ks if k >= t), None)
            zs = [checkpoint(own, opp, pf, pa, t, model)] + \
                 [checkpoint(own, opp, pf, pa, k, model) for k in ks if k0 is not None and k > k0]
            size = comeback_size(zs, final, from_first=True, side="down", scaled=True)
            choke = comeback_size(zs, final, from_first=True, side="up", scaled=True) if won else 0.0
        rows.append({
            "Team": rec["Team"], "Year": y, "Week": w, "Week Name": rec.get("Week Name"),
            "Opponent": rec["Opponent"], "Win?": won, "PF": pf, "Points against": pa,
            "Stage kickoff": t.strftime("%a %Y-%m-%d %H:%M") if t else None,
            "Points going in": m["in"], "Opponent going in": m["opp_in"],
            "Margin entering": m["margin"], "Players left": m["left"],
            "Margin overcome": margin_over,
            "Points after": round(pf - m["in"], 2) if m["in"] is not None else None,
            "Opponent after": round(pa - m["opp_in"], 2) if m["opp_in"] is not None else None,
            "Points overcome": cb[0] if cb else None,
            "% of own points scored after": _pct(round(pf - m["in"], 2), pf) if m["in"] is not None else None,
            "% of opponent's final overcome": cb[2] if cb else None,
            "Points overcome per player left": cb[3] if cb else None,
            "Margin overcome per player left": (round(margin_over / m["left"], 2)
                                                if margin_over is not None and m["left"] else None),
            "% of opponent's score overcome": _pct(margin_over, m["opp_in"]),
            "Win chance going in": round(_phi(zs[0][0]), 4) if t is not None else None,
            "Comeback size": size,
            # the opponent's Choke size (goes on ITS row: `choke_on_loser`)
            "Choke given": choke,
        })
    return pd.DataFrame(rows)


def week_comeback_size(team_week: pd.DataFrame, player_week: pd.DataFrame, schedule: Schedule,
                       plays: Optional[Dict] = None,
                       expected: Optional[pd.DataFrame] = None, model="Claude") -> pd.DataFrame:
    """Team, Year, Week, Comeback size over every kickoff of the matchup but the
    first (nothing has been scored entering it), plus the lowest win chance."""
    starts = plays if plays is not None else starter_plays(player_week, schedule, expected)
    rows = []
    cols = list(team_week.columns)
    for vals in team_week.itertuples(index=False, name=None):
        rec = dict(zip(cols, vals))
        if _round_first_leg(rec):        # a two-week final is judged on its last leg's row
            continue
        y, w = _num(rec.get("Year")), _num(rec.get("Week"))
        pf, pa = _num(rec.get("PF")), _num(rec.get("Points against"))
        if y is None or w is None or pf is None or pa is None:
            continue
        y, w = int(y), int(w)
        own = starts.get((str(rec["Team"]), y, w), [])
        opp = starts.get((str(rec["Opponent"]), y, w), [])
        ks = windows(own, opp)
        won = _won(rec.get("Win?"))
        final = 1.0 if won else (0.5 if pf == pa else 0.0)
        zs = [checkpoint(own, opp, pf, pa, k, model) for k in ks[1:]]
        rows.append({"Team": rec["Team"], "Year": y, "Week": w, "Opponent": rec["Opponent"],
                     "Win?": won, "PF": pf, "Points against": pa,
                     "Lowest win chance": round(min(_phi(z[0]) for z in zs), 4) if zs else None,
                     COMEBACK_SIZE_COLUMN: comeback_size(zs, final, side="down", scaled=True) if ks else None,
                     "Choke given": (comeback_size(zs, final, side="up", scaled=True) if won else 0.0) if ks else None})
    return pd.DataFrame(rows)


def choke_on_loser(rows: pd.DataFrame, name: str) -> pd.DataFrame:
    """Team, Year, Week, `name`: each row's "Choke given" moved to its
    opponent's row — the choke is the loser's [per user, 2026-10-12]."""
    if rows.empty or "Choke given" not in rows.columns:
        return pd.DataFrame(columns=["Team", "Year", "Week", name])
    return rows[["Opponent", "Year", "Week", "Choke given"]].rename(
        columns={"Opponent": "Team", "Choke given": name}).drop_duplicates(["Team", "Year", "Week"])


def _all_keys(team_week: pd.DataFrame) -> pd.DataFrame:
    """Team, Year, Week (ints) of every row with a Year and Week: outputs are
    reindexed to these, so a row a computation leaves out (a two-week final's
    first leg) reads N/A like every other missing value."""
    k = pd.DataFrame({"Team": team_week["Team"].values,
                      "Year": [_num(v) for v in team_week["Year"]],
                      "Week": [_num(v) for v in team_week["Week"]]}).dropna(subset=["Year", "Week"])
    return k.astype({"Year": int, "Week": int}).drop_duplicates(["Team", "Year", "Week"])


def team_week_columns(team_week: pd.DataFrame, player_week: pd.DataFrame,
                      schedule: Schedule, expected: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Team, Year, Week + TEAM_WEEK_COLUMNS + `choke_names("Claude")`, N/A where
    the stage did not happen or there was no comeback. `expected`: see
    `starter_plays`."""
    plays = starter_plays(player_week, schedule, expected)
    keys = _all_keys(team_week)
    team_week, plays = fold_two_week_finals(team_week, plays)
    base = None
    chokes = []
    for stage in STAGES:
        r = stage_rows(team_week, player_week, schedule, stage, plays)
        if r.empty:
            return pd.DataFrame(columns=["Team", "Year", "Week", *TEAM_WEEK_COLUMNS, *choke_names("Claude")])
        chokes.append(choke_on_loser(r, choke_names("Claude")[1 + STAGES.index(stage)]))
        names = COMEBACK_COLUMNS[stage]
        part = pd.DataFrame({"Team": r["Team"], "Year": r["Year"], "Week": r["Week"],
                             MARGIN_COLUMNS[stage]: r["Margin entering"]})
        for name, src in zip(names, ("Margin overcome", "Points overcome", "% of own points scored after",
                                     "% of opponent's final overcome", "Points overcome per player left",
                                     "Margin overcome per player left", "% of opponent's score overcome",
                                     "Comeback size")):
            part[name] = r[src]
        base = part if base is None else base.merge(part, on=["Team", "Year", "Week"], how="outer")
    size = week_comeback_size(team_week, player_week, schedule, plays)
    base = base.merge(size[["Team", "Year", "Week", COMEBACK_SIZE_COLUMN]], on=["Team", "Year", "Week"],
                      how="left")
    for c in [choke_on_loser(size, choke_names("Claude")[0])] + chokes:
        base = base.merge(c, on=["Team", "Year", "Week"], how="left")
    base = keys.merge(base, on=["Team", "Year", "Week"], how="left")
    out = base[["Team", "Year", "Week", *TEAM_WEEK_COLUMNS, *choke_names("Claude")]].astype(object)
    return out.where(pd.notna(out), NA)


def slot_points(player_week: pd.DataFrame, schedule: Schedule) -> pd.DataFrame:
    """Starter points per team-week by game slot (one column per slot seen)."""
    st = player_week[player_week["Starter/Bench"].astype(str).str.lower() == "starter"].copy()
    st["Game slot"] = [player_slot(schedule, y, w, t)
                       for y, w, t in zip(st["Year"], st["Week"], st["NFL team"])]
    st["Points"] = pd.to_numeric(st["Points"], errors="coerce").fillna(0.0)
    order = ["Wednesday", "Thursday", "Friday", "Saturday", "Sunday morning", "Sunday early",
             "Sunday late", "SNF", "MNF", "Tuesday", "Bye", NA]
    pv = st.pivot_table(index=["Team", "Year", "Week"], columns="Game slot", values="Points",
                        aggfunc="sum", fill_value=0.0)
    pv = pv[[c for c in order if c in pv.columns] + [c for c in pv.columns if c not in order]]
    return pv.round(2).reset_index()


# ---------------------------------------------------------------------------
# App-style win % [per user, 2026-10-07]
# ---------------------------------------------------------------------------
# The Sleeper app's matchup win %, replicated: A^k / (A^k + B^k) on the two
# teams' projected finals (points so far + the remaining starters'
# projections), k = APP_WIN_EXPONENT / (1 − f)^APP_TIME_POWER, f = the share
# of the two projected finals already scored — the app grows more sure as the
# week is played. Pre-week (f = 0) k = 3.757: fitted to the app's own numbers
# for the 2026 weeks 5-14 matchups, read off the app by the user on 2026-10-07
# (every k in 3.751-3.764 reproduces all 40 to the whole percent). The time
# power 0.6 [per user, 2026-10-11]: 20 live readings of 2026 week 5 (Saturday
# after TNF through Sunday before SNF, f up to 0.74) — with them every
# (k, power) in 3.751-3.763 x 0.60-0.62 matches 59 of the 60 readings, the
# 60th (79.47 v the app's 80) two hundredths short of rounding up; the fixed
# k matched 6 of the 20 live ones. The app shows 1-99% until a matchup is
# over (APP_MIN). Applied to each of the three projections. Whole percents,
# stored as fractions (0.77).
APP_WIN_EXPONENT = 3.757
APP_TIME_POWER = 0.6
APP_MIN = 0.01
WIN_PCT_PROJECTIONS: Tuple[str, ...] = ("Sleeper", "Claude", "Enhanced")


def app_exponent(scored: float = 0.0) -> float:
    """k once `scored` (0-1) of the two projected finals is in."""
    f = min(max(float(scored), 0.0), 0.999)
    return APP_WIN_EXPONENT / (1.0 - f) ** APP_TIME_POWER


def app_win_pct(own_final: float, opp_final: float, scored: float = 0.0, hold: bool = True) -> float:
    """The app-style win chance of a team projected to finish at `own_final`
    against `opp_final`, `scored` (0-1) of the two projected finals already
    in (0 pre-week); unrounded, held to APP_MIN-(1 − APP_MIN) like the app
    while any game is left (`hold`; the size columns pass False)."""
    a, b = max(float(own_final), 0.01), max(float(opp_final), 0.01)
    x = min(max(app_exponent(scored) * math.log(b / a), -700.0), 700.0)
    p = 1.0 / (1.0 + math.exp(x))
    return min(max(p, APP_MIN), 1.0 - APP_MIN) if hold else p


def _scored_share(own_in: float, opp_in: float, own_final: float, opp_final: float) -> float:
    """Share of the two projected finals already scored (0 when there is none)."""
    tot = own_final + opp_final
    return (own_in + opp_in) / tot if tot > 0 else 0.0


def _live_pct(own: Sequence[Sequence], opp: Sequence[Sequence], pf: float, pa: float,
              t: datetime) -> float:
    """The app-style win % entering kickoff t."""
    a, b = _live_final(own, pf, t), _live_final(opp, pa, t)
    return app_win_pct(a, b, _scored_share(pf - points_from(own, t), pa - points_from(opp, t), a, b))


def win_pct_names(x: str) -> Tuple[str, ...]:
    p = f"({x} Projection)"
    return (f"Pre-week Win % {p}", f"Difference in pre-week Win % {p}",
            f"Pre-week Win % overcome {p}", f"Largest Win % overcome {p}",
            f"Win % overcome entering SNF {p}", f"Win % overcome entering Monday {p}",
            f"Win % overcome entering last game {p}")


WIN_PCT_COLUMNS: Tuple[str, ...] = tuple(c for x in WIN_PCT_PROJECTIONS for c in win_pct_names(x))


def projection_expectations(player_week: pd.DataFrame, column: str) -> pd.DataFrame:
    """`enhanced_projections` for any projection column of player_week."""
    if column not in player_week.columns:
        return pd.DataFrame(columns=["Year", "Week", "Team", "Player", "E starter", "Dead start?"])
    return enhanced_projections(player_week.assign(**{"Enhanced Projection": player_week[column]}))


def _live_final(starters: Sequence[Sequence], final: float, t: Optional[datetime]) -> float:
    """Projected final entering `t`: points so far + the remaining starters'
    projections (all of them pre-week, t None)."""
    if t is None:
        return sum(_mu(s) for s in starters) + (final - sum(s[1] for s in starters))
    return final - points_from(starters, t) + sum(_mu(s) for s in _left(starters, t))


def win_pct_rows(team_week: pd.DataFrame, plays: Dict, schedule: Schedule) -> pd.DataFrame:
    """Team, Year, Week + the seven win % columns of one projection (`plays`
    from `starter_plays` with that projection). Overcome = 1 − the live win %
    at that point, when the team won from below 50%; else N/A. Pre-week keeps
    PF's non-starter points (the semifinal bonus) in the projected total."""
    rows = []
    cols = list(team_week.columns)
    for vals in team_week.itertuples(index=False, name=None):
        rec = dict(zip(cols, vals))
        y, w = _num(rec.get("Year")), _num(rec.get("Week"))
        pf, pa = _num(rec.get("PF")), _num(rec.get("Points against"))
        if y is None or w is None or pf is None or pa is None:
            continue
        y, w = int(y), int(w)
        own = plays.get((str(rec["Team"]), y, w), [])
        opp = plays.get((str(rec["Opponent"]), y, w), [])
        if not own or not opp:
            continue
        won = _won(rec.get("Win?"))
        p_round = app_win_pct(_live_final(own, pf, None), _live_final(opp, pa, None))
        p_pre = p_round
        rp = rec.get("_round_pre")
        if rp == "round":
            # first leg of a two-week final: the chance of winning the whole
            # round before it starts; every overcome column is the last leg's
            rows.append({"Team": rec["Team"], "Year": y, "Week": w, "pre": p_pre,
                         "diff": 2 * p_pre - 1.0})
            continue
        if isinstance(rp, datetime):
            # last leg: entering its first kickoff, with the first leg banked
            p_pre = _live_pct(own, opp, pf, pa, rp)
        elif rp == "none":
            p_pre = None
        r = {"Team": rec["Team"], "Year": y, "Week": w, "pre": p_pre,
             "diff": None if p_pre is None else 2 * p_pre - 1.0}
        over = lambda p: (1.0 - p) if (won and p is not None and p < 0.5) else None
        r["pre_over"] = over(p_pre)
        live = [p_round] + [_live_pct(own, opp, pf, pa, k) for k in windows(own, opp)[1:]]
        lows = [1.0 - p for p in live if p < 0.5]
        r["largest"] = max(lows) if (won and lows) else None
        for stage, key in (("SNF", "snf"), ("Monday", "mon"), ("last game", "last")):
            t = last_game_start(schedule, y, w, own, opp) if stage == "last game" else schedule.stage_start(y, w, stage)
            r[key] = over(_live_pct(own, opp, pf, pa, t)) if t is not None else None
        rows.append(r)
    out = pd.DataFrame(rows)
    return out


def win_pct_columns(team_week: pd.DataFrame, player_week: pd.DataFrame,
                    schedule: Schedule) -> pd.DataFrame:
    """Team, Year, Week + WIN_PCT_COLUMNS for the three projections (whole
    percents as fractions; N/A where there is no comeback / no stage)."""
    base = team_week[["Team", "Year", "Week"]].copy()
    base["Year"] = pd.to_numeric(base["Year"], errors="coerce")
    base["Week"] = pd.to_numeric(base["Week"], errors="coerce")
    for x in WIN_PCT_PROJECTIONS:
        names = win_pct_names(x)
        exp = projection_expectations(player_week, f"{x} Projection")
        if exp.empty:
            for n in names:
                base[n] = np.nan
            continue
        r = win_pct_rows(*fold_two_week_finals(team_week, starter_plays(player_week, schedule, exp)), schedule)
        if r.empty:
            for n in names:
                base[n] = np.nan
            continue
        r = r.rename(columns=dict(zip(("pre", "diff", "pre_over", "largest", "snf", "mon", "last"), names)))
        for n in names:
            r[n] = pd.to_numeric(r[n], errors="coerce").round(2)
        base = base.merge(r[["Team", "Year", "Week", *names]], on=["Team", "Year", "Week"], how="left")
    return base


# ---------------------------------------------------------------------------
# Comeback size per projection [per user, 2026-10-07: "make the comeback size
# columns separate for all three projections like others"]. The Claude set is
# TEAM_WEEK_COLUMNS' own (`team_week_columns`, fed `claude_expectations`);
# Sleeper and Enhanced come from `projection_comeback_columns`.
# ---------------------------------------------------------------------------
def comeback_names(x: str) -> Tuple[str, ...]:
    """(whole week, entering SNF, entering Monday, entering last game)."""
    p = f"({x} Projection)"
    return (f"Comeback size {p}",) + tuple(f"Comeback size entering {s} {p}" for s in STAGES)


assert comeback_names("Claude") == (COMEBACK_SIZE_COLUMN,) + tuple(COMEBACK_COLUMNS[s][7] for s in STAGES)


def choke_names(x: str) -> Tuple[str, ...]:
    """The loser's side of a projected-to-lose win [per user, 2026-10-12]:
    (whole week, entering SNF, entering Monday, entering last game)."""
    p = f"({x} Projection)"
    return (f"Choke size {p}",) + tuple(f"Choke size entering {s} {p}" for s in STAGES)


PROJECTION_COMEBACK_COLUMNS: Tuple[str, ...] = comeback_names("Sleeper") + comeback_names("Enhanced")
CHOKE_COLUMNS: Tuple[str, ...] = tuple(c for x in ("Sleeper", "Claude", "Enhanced") for c in choke_names(x))


def projection_comeback_columns(team_week: pd.DataFrame, player_week: pd.DataFrame,
                                schedule: Schedule, x: str) -> pd.DataFrame:
    """Team, Year, Week + `comeback_names(x)` + `choke_names(x)`: Comeback size on player_week's
    "X Projection" under COMEBACK_MODELS[x] (Sleeper: the app-style win %, no
    band; Enhanced: Φ at a 1.8 spread, 1.6·√n band); every other rule (kickoff
    windows, the own-doing share, holds at ¼) as the Claude set."""
    names = comeback_names(x)
    cnames = choke_names(x)
    cols = ["Team", "Year", "Week", *names, *cnames]
    exp = projection_expectations(player_week, f"{x} Projection")
    if exp.empty:
        return pd.DataFrame(columns=cols)
    plays = starter_plays(player_week, schedule, exp)
    keys = _all_keys(team_week)
    team_week, plays = fold_two_week_finals(team_week, plays)
    week = week_comeback_size(team_week, player_week, schedule, plays, model=x)
    base = week[["Team", "Year", "Week", COMEBACK_SIZE_COLUMN]].rename(columns={COMEBACK_SIZE_COLUMN: names[0]})
    base = base.merge(choke_on_loser(week, cnames[0]), on=["Team", "Year", "Week"], how="left")
    for stage, name, cname in zip(STAGES, names[1:], cnames[1:]):
        r = stage_rows(team_week, player_week, schedule, stage, plays, model=x)
        if not r.empty:
            base = base.merge(r[["Team", "Year", "Week", "Comeback size"]].rename(columns={"Comeback size": name}),
                              on=["Team", "Year", "Week"], how="left")
            base = base.merge(choke_on_loser(r, cname), on=["Team", "Year", "Week"], how="left")
        else:
            base[name] = np.nan
            base[cname] = np.nan
    base = keys.merge(base, on=["Team", "Year", "Week"], how="left")
    out = base[cols].astype(object)
    return out.where(pd.notna(out), NA)
