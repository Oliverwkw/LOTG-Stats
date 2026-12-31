"""FAAB-unit player values from stats: one fixed set of general rules over a stats-only base value.

What the league would pay, in its own FAAB dollars, for every QB/RB/WR/TE on a date, the way the league
values players (its trades and cuts), using only what was known that day. Nothing here names a player or
pins a value: every rule acts on a measurable characteristic (usage, team share, availability, a sustained
elite record, age, injury status, ...) and is applied the same way on every date. Each rule's strength is
fitted ONCE, jointly, on

  - completed trades (both sides valued the day before; picks and FAAB at their walk-forward value),
  - cuts (a dropped player was worth under ~$100 the day before: the league's own rule of thumb),
  - the league's calls about specific players (`faab_calls`) — tests the rules are fitted to, never edits,
  - league members' rating-page votes (`faab_votes`), a capped signal that grows only as votes accumulate.

Trade/cut history outweighs the calls and votes (one person's view, a few voters). Sign locks keep each rule
pointing the way it can only plausibly point (an injury can only lower a value, an award only raise it); a
wrong-signed bound fails at import.

Inputs (data/faab_value/, plain text):
  inputs.csv      one row per (player, date) the rules read: the as-of date's board plus every trade side and
                  cut's day-before row. `V_raw` is the walk-forward base value (models refit quarterly on data
                  dated before each snapshot, smoothed causally); `rank_raw`/`line_n` are the player's base
                  rank that day and that season's replacement line (roster spots x 8); the excused-absence
                  fallback (exempt 2+ weeks -> preseason value) is already applied.
  evidence.json   the trades (each side: FAAB + pick value, players as (sid, date) keys) and cuts.
  params.json     the fitted rule strengths.
The base and the e_x_* stats columns are produced upstream (see plan/notes/FAAB_VALUE_SYSTEM.md).
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "faab_value"

def _rowmean(*cols, fill=None):
    """Per-player mean of the non-NaN values; NaN for a player with none (no
    stats of that kind yet, expected), without numpy's empty-slice warning.
    An entry may be (values, weight): a weight in [0, 1] per row, so this season's stat phases in (2026-11-24 smoothing):
    the result is weight * (mean with it) + (1 - weight) * (mean without it), the second read as `fill` (the caller's
    no-data default) when nothing else is there, so a half-weighted sample moves the value only halfway."""
    def plain(cs):
        vs = [np.asarray(c, dtype=float) for c in cs]
        if not vs: return None
        V = np.vstack(vs); n = (~np.isnan(V)).sum(axis=0)
        return np.where(n > 0, np.nansum(V, axis=0) / np.maximum(n, 1), np.nan)
    wt = [k for k, c in enumerate(cols) if isinstance(c, tuple)]
    if not wt: 
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return plain(cols)
    assert len(wt) == 1, "one phased-in entry per mean"
    k = wt[0]; a, w = cols[k]; a = np.asarray(a, dtype=float); w = np.broadcast_to(np.asarray(w, dtype=float), a.shape)
    rest = [c for i, c in enumerate(cols) if i != k]
    m1 = plain([a] + rest); m0 = plain(rest)
    m0 = np.full(a.shape, np.nan) if m0 is None else m0
    if fill is not None: m0f = np.where(np.isnan(m0), fill, m0)
    else: m0f = np.where(np.isnan(m0), m1, m0)
    return np.where(np.isnan(a), m0, np.where(w > 0, w * m1 + (1 - w) * m0f, m0))


# ------------------------------------------------------------------ rules
P0 = dict(y200=200.0, y450=450.0, y650=650.0, lvl=1.0, vet=1.0, vet_hi=900.0, top_g=0.62,
          youth_role=0.0, te_lo=0.0, te_hi=0.0, inj_ir=0.0, inj_out=0.0, prone=0.0, two_way=0.0, aw_college=0.0, aw_nfl=0.0, usage=0.0, youth_usage=0.0, qb_lo=0.0, qb_hi=0.0, rb_lo=0.0, rb_hi=0.0, wr_lo=0.0, wr_hi=0.0, youth_age=26.0, spike=0.0, team_up=0.0, severe=0.0, spike_hi=1500.0, anchor_w=0.0, anchor_slope=0.5, qb_quality=0.0, elite_streak=0.0, track=0.0, recurring=0.0, steady=0.0, pedigree=0.0, efficiency=0.0, opening=0.0, team_q=0.0, new_team_burst=0.0, share_talent=0.0, availability=0.0, rb_multi=0.0, wr_talent=0.0, pick_boom=0.0, rb_age=0.0, rookie_capital=0.0, alpha=0.0, off_field=0.0, journeyman=0.0, bust=0.0, bubble=0.0, line_frac=0.8, summer=0.0, te_line=0.0, regress=0.0, te_thr=11.0, te_soft=0.0, te_thr2=9.0, te_relief=0.0, te_pv16=0.0, old_cliff=0.0, rec_age=0.0, avail_up=0.0, share_age=0.0, anchor_old=0.0, rookie_day3=0.0, vet_move=0.0, ypc_bad=0.0, duds=0.0, peak_share=0.0, slump=0.0, boom_week=0.0, boom_hi=600.0, fresh_start=0.0, rookie_backup=0.0, draft_comp=0.0, cheap_deal=0.0, undrafted=0.0, te_one_off=0.0, team_q_lo=0.0, qb_paid=0.0, avail_young_floor=0.0, avail_young_age=24.0, share_old_cap=99.0, share_old_age=30.0, wr_pair=0.0, young_upside=0.0, young_elite=0.0, te_top3=0.0, rookie_r1=0.0, r1_wr=0.0, lag_cap=99.0, lag_floor=0.0, overtaken=0.0)
BOUNDS = dict(y200=(80, 230), y450=(250, 520), y650=(500, 950), lvl=(0.6, 1.6), vet=(0.2, 1.0), vet_hi=(600, 3500), top_g=(0.45, 0.85),
              youth_role=(-0.5, 2.0), te_lo=(-1.5, 0.8), te_hi=(-1.0, 0.6), inj_ir=(-1.0, 0.3), inj_out=(-0.8, 0.3), prone=(-2.5, 0.5),
              two_way=(0.0, 2.5), aw_college=(-0.3, 1.5), aw_nfl=(-0.3, 1.0), usage=(-0.3, 1.5), youth_usage=(-0.3, 2.0), qb_lo=(-0.5, 0.4), qb_hi=(-0.6, 0.6), rb_lo=(-0.5, 0.15), rb_hi=(-0.6, 0.6), wr_lo=(-0.5, 0.15), wr_hi=(-0.6, 0.6), youth_age=(24.5, 29.0), spike=(-0.5, 2.0), team_up=(-0.5, 1.0), severe=(-1.5, 0.3), spike_hi=(500.0, 3000.0), anchor_w=(0.0, 0.7), anchor_slope=(0.2, 0.9), qb_quality=(-0.5, 2.0), elite_streak=(0.0, 1.5), track=(-0.3, 1.0), recurring=(-0.6, 0.2), steady=(-0.3, 1.0), pedigree=(-0.3, 1.0), efficiency=(-0.3, 1.2), opening=(-0.3, 1.2), team_q=(-0.3, 0.8), new_team_burst=(-0.3, 1.2), share_talent=(-0.3, 1.2), availability=(0.0, 1.5), rb_multi=(-0.3, 1.0), wr_talent=(-0.3, 1.0), pick_boom=(-0.3, 1.5), rb_age=(-1.2, 0.2), rookie_capital=(-0.3, 1.5), alpha=(-0.3, 1.0), off_field=(-5.0, 0.0), journeyman=(-2.0, 0.3), bust=(-2.0, 0.3), bubble=(0.0, 4.0), line_frac=(0.4, 1.1), summer=(-1.5, 0.5), te_line=(-3.0, 0.0), regress=(0.0, 1.0), te_thr=(9.5, 13.0), te_soft=(-3.0, 0.0), te_thr2=(7.0, 10.0), te_relief=(0.0, 1.0), te_pv16=(0.0, 1.0), old_cliff=(-3.0, 0.0), rec_age=(0.0, 1.0), avail_up=(0.0, 1.5), share_age=(0.0, 1.0), anchor_old=(0.0, 0.7), rookie_day3=(-3.0, 0.0), vet_move=(-2.0, 0.0), ypc_bad=(-2.0, 0.0), duds=(-1.5, 0.0), peak_share=(0.0, 1.5), slump=(-1.5, 0.0), boom_week=(0.0, 1.5), boom_hi=(300.0, 1500.0), fresh_start=(0.0, 4.0), rookie_backup=(-2.0, 0.0), draft_comp=(-2.5, 0.0), cheap_deal=(-2.5, 0.0), undrafted=(-2.5, 0.0), overtaken=(-2.5, 0.0), wr_pair=(-3.0, 0.0), lag_cap=(1.5, 99.0), lag_floor=(0.0, 500.0), young_upside=(0.0, 1.5), young_elite=(0.0, 2.0), te_top3=(0.0, 1.0), rookie_r1=(-2.5, 0.0), r1_wr=(-2.5, 0.0), te_one_off=(-2.5, 0.0), team_q_lo=(0.0, 1.5), qb_paid=(0.0, 2.5))
P0.update(vet_floor=0.0, rb_duds=0.0, wr_band=0.0, qb_band=0.0, rb_band=0.0, rb_inj=0.0, spike_vet_rb=0.0, qb_inj=0.0, wr_backup=0.0, wr_clean_old=0.0, tgt_lead=0.0, young_boom=0.0, rb_touch=0.0, te_slide=0.0, qb_tough=0.0, qb_ypg=0.0, snap_cap=0.0, rb_hold=0.0, rb_old_hi=0.0,
          boom_bust=0.0, td_dep=0.0, one_game=0.0, young_starter=0.0, carry=0.0, qb_pedigree=0.0, qb_starter=0.0, ir_no_double=0.0, qb_opening=0.0)
# round 6 (Oliver's 2026-11-22 notes on the failing calls and the far-off trades): every one starts at 0 (off)
P0.update(young_peak=0.0, qb_proof=0.0, wr_room_top=0.0, flop_r1=0.0, rb_role=0.0, boom_rate_lo=0.0, rb_pass_team=0.0, contract_old=0.0, contract_boom=0.0, ceiling_lo=0.0, new_home=0.0, comp_young=0.0, wr_adv=0.0, soph_fall=0.0, wr_room=0.0, summer_old=0.0, cutdown=0.0)
BOUNDS.update(vet_floor=(0.0, 1.0), rb_duds=(-1.0, 0.0), wr_band=(-0.6, 0.0), qb_band=(-0.6, 0.0), rb_band=(0.0, 0.6), rb_inj=(-1.0, 0.0),
    spike_vet_rb=(-1.0, 0.0), qb_inj=(-1.0, 0.0), wr_backup=(-1.0, 0.0), wr_clean_old=(-1.0, 0.0), tgt_lead=(0.0, 1.5), young_boom=(0.0, 1.5), rb_touch=(-1.5, 0.0), te_slide=(-1.5, 0.0), qb_tough=(0.0, 1.0), qb_ypg=(-1.0, 0.0), snap_cap=(0.0, 1.0), rb_hold=(0.0, 1.5), rb_old_hi=(-1.0, 0.0),
    rb_hi=(0.0, 0.6), wr_hi=(-0.6, 0.0), qb_hi=(-0.2, 0.2),   # wr_hi: top-end WR fade, lower only, held -0.5 (Oliver 2026-11-18)
    
    # can only LOWER value
    inj_ir=(-1.5, 0.0), inj_out=(-0.8, 0.0), severe=(-1.5, 0.0), prone=(-2.0, 0.0), recurring=(-0.8, 0.0), off_field=(-5.0, 0.0),
    journeyman=(-2.0, 0.0), bust=(-2.0, 0.0), rb_age=(-1.2, 0.0), boom_bust=(-1.0, 0.0), td_dep=(-1.0, 0.0), one_game=(-1.5, 0.0), young_starter=(0.0, 1.5), carry=(0.0, 1.0), opening=(0.0, 1.0),
    # can only RAISE value
    aw_nfl=(0.0, 1.0), aw_college=(0.0, 1.5), usage=(0.0, 1.5), steady=(0.0, 1.0), youth_usage=(0.0, 2.0), youth_role=(0.0, 1.0),
    elite_streak=(0.15, 1.5), track=(0.2, 1.0), qb_quality=(0.0, 2.0), top_g=(0.1, 0.85),
    # track and elite streak have floors (sustained records, per review); top compression can go further
    wr_talent=(0.0, 1.0), rb_multi=(0.0, 1.0), efficiency=(0.0, 1.2),
    pedigree=(0.0, 1.0), rookie_capital=(0.0, 1.5), alpha=(0.0, 1.0), availability=(0.0, 1.5), pick_boom=(0.0, 1.5), new_team_burst=(0.0, 1.2),
    team_up=(0.0, 0.6), two_way=(0.0, 2.5), share_talent=(0.3, 2.0),            # team share: a floor, per review ("increase team-share bonuses")
    spike=(0.0, 1.2), team_q=(0.0, 0.25),                                         # big weeks and team strength: capped
    qb_pedigree=(0.0, 1.5), qb_starter=(0.0, 1.0), qb_opening=(0.0, 2.0),        # QB draft capital, established starting QB, QB opening
    ir_no_double=(0.0, 1.0),                                                      # a blend weight (IR: prior seasons stand in), either direction
    young_peak=(0.0, 0.5), qb_proof=(0.0, 0.5), wr_room_top=(0.0, 0.5), flop_r1=(-1.5, 0.0), rb_role=(0.0, 1.0), boom_rate_lo=(-1.5, 0.0), rb_pass_team=(-1.0, 0.0), contract_old=(-1.5, 0.0), contract_boom=(0.0, 1.0), ceiling_lo=(-1.5, 0.0), new_home=(0.0, 1.0), comp_young=(0.0, 1.0), wr_adv=(0.0, 1.5), soph_fall=(-1.5, 0.0), wr_room=(0.0, 1.0), summer_old=(-1.5, 0.0), cutdown=(-2.0, 0.0))
RAISE_ONLY = ["young_peak", "qb_proof", "wr_room_top", "contract_boom", "new_home", "rb_hold", "tgt_lead", "young_boom", "qb_tough", "vet_floor", "rb_band", "young_elite", "young_upside", "qb_paid", "team_q_lo", "fresh_start", "boom_week", "aw_nfl", "aw_college", "usage", "steady", "youth_usage", "youth_role", "elite_streak", "track", "qb_quality", "wr_talent", "rb_multi", "efficiency",
              "pedigree", "rookie_capital", "alpha", "availability", "pick_boom", "new_team_burst", "team_up", "two_way", "share_talent", "spike", "team_q", "opening",
              "young_starter", "carry", "qb_pedigree", "qb_starter", "qb_opening", "peak_share", "avail_up", "wr_adv", "wr_room"]
LOWER_ONLY = ["wr_hi", "rb_touch", "te_slide", "qb_ypg", "rb_duds", "wr_band", "qb_band", "rb_inj", "spike_vet_rb", "qb_inj", "wr_backup", "wr_clean_old", "r1_wr", "rookie_r1", "wr_pair", "overtaken", "te_one_off", "undrafted", "cheap_deal", "draft_comp", "rookie_backup", "te_line", "te_soft", "old_cliff", "rookie_day3", "vet_move", "ypc_bad", "duds", "slump", "inj_ir", "inj_out", "severe", "prone", "recurring", "off_field", "journeyman", "bust", "rb_age", "boom_bust", "td_dep", "one_game", "soph_fall", "summer_old", "cutdown", "ceiling_lo", "contract_old", "boom_rate_lo", "rb_pass_team", "flop_r1"]
_bad = [k for k in RAISE_ONLY if BOUNDS[k][0] < 0] + [k for k in LOWER_ONLY if BOUNDS[k][1] > 0]
assert not _bad, f"rules with the wrong sign allowed: {_bad}"
VET_AGE = {"QB": 33, "RB": 26.5, "WR": 28.5, "TE": 28.5}
# round 6 (Oliver 2026-11-22, Kelce 2024: "still producing"): old_cliff eases (by OLD_KEEP, full 3 PPR/g past the line) for
# an old player still scoring like a starter at his position (PPR per game now, the same blend old_cliff reads)
OLD_KEEP, OLD_KEEP_PPG = 1.0, {"RB": 14.0, "WR": 14.0, "TE": 11.0}
AGE_WALL = {"QB": 99, "RB": 30, "WR": 31, "TE": 32}     # past this, a declining player's value goes whatever his record (old_cliff, rec_age);
                                                         # not QBs (the superflex QB rules carry their own age fade, and the calls hold old QBs up)
UK = 2.5     # no NFL team (off every depth chart, no games, not hurt): x0.08
def col(R, c): return R[c].values.astype(float) if c in R else np.full(len(R), np.nan)


# (Oliver 2026-11-24: "no arbitrary steep drops/cutoffs; everything that can fade in/out should") a rule's line on a
# continuous input is a ramp, not a step: ge(x, c, w) rises from 0 at c - w to 1 at c (RAMP_AT = 1), so a player a hair
# short of the line gets most of it; gec/lec do the same for whole-number counts (games, duds), starting the ramp at the
# old first failing count. SMOOTH scales every width (0 = the old hard steps).
SMOOTH = 1.0
RAMP_AT = 1.0   # where the old line sits on the ramp: 1 = the ramp ends there (anyone who passed before still fully passes; near
                # misses now get part of it), 0.5 = centred on it


def ge(x, c, w, at=None):
    """smooth x >= c: 0 at c - w * at, 1 at c + w * (1 - at), linear between (NaN -> 0); at defaults to RAMP_AT, 0.5 centres
    the ramp on the line where players sit on both sides of it"""
    x = np.asarray(x, dtype=float); ww = w * SMOOTH; at = RAMP_AT if at is None else at
    if ww <= 0: return (np.nan_to_num(x, nan=-np.inf) >= c).astype(float)
    return np.clip((np.nan_to_num(x, nan=-np.inf) - c) / ww + at, 0.0, 1.0)


def le(x, c, w, at=None):
    """smooth x <= c (NaN -> 0)"""
    x = np.asarray(x, dtype=float); ww = w * SMOOTH; at = RAMP_AT if at is None else at
    if ww <= 0: return (np.nan_to_num(x, nan=np.inf) <= c).astype(float)
    return np.clip((c - np.nan_to_num(x, nan=np.inf)) / ww + at, 0.0, 1.0)


def gec(x, c, w):
    """a count line (games, duds): 0 at c - 1 (the old first failing count, so a player who just missed is where he was)
    rising to 1 at c - 1 + w, so each game moves a player a step of 1/w of the way instead of all at once"""
    return ge(x, c - 1 + w * RAMP_AT, w)


def lec(x, c, w):
    """count line x <= c: 0 at c + 1, 1 at c + 1 - w"""
    return le(x, c + 1 - w * RAMP_AT, w)


FLOOR_AT = 1.0   # a dollar floor's gates: 1 = a player past the line keeps the full floor (the floors were set on players just past it:
                 # Jalen Coker, Pollard, Baker Mayfield); 0 = ramp from the line up, so a near miss keeps his value (the
                 # league's trades priced those near misses low: Tre Tucker 2025, Tyler Lockett 2024), one just past it gets part


def gef(x, c, w): return ge(x, c, w, at=FLOOR_AT)
def lef(x, c, w): return le(x, c, w, at=FLOOR_AT)


def flo(out, f, g):
    """a floor f applied with weight g in [0, 1] (g = 1: max(out, f)); a gate that ramps in lifts the value smoothly"""
    return out + np.asarray(g, dtype=float) * np.maximum(f - out, 0.0)


def cap(out, c, g):
    """a cap c applied with weight g in [0, 1]"""
    return out - np.asarray(g, dtype=float) * np.maximum(out - c, 0.0)


def boom_age(R):
    """1 while a player's best recent game is fresh, 0 once he has played on for a while (see YOUNG_BOOM_AGO)"""
    if "e_x_recent_max_ago" not in R: return 1.0
    return np.clip((YOUNG_BOOM_AGO[1] - np.nan_to_num(np.asarray(col(R, "e_x_recent_max_ago"), float))) / (YOUNG_BOOM_AGO[1] - YOUNG_BOOM_AGO[0]), 0, 1)


def blend(gp, a, b, g0=3, w=2, fill=None):
    """this season's stat a, phased in over games played (w games around g0) from last season's b (NaN-safe); fill = the
    value a missing b stands for (e.g. 0 PPR/g for a player with no last season), so 2 games alone count only partly"""
    k = ge(gp, g0 - 0.5, w); a = np.asarray(a, dtype=float); b = np.asarray(b, dtype=float)
    if fill is not None: b = np.where(np.isnan(b), fill, b)
    return np.where(np.isnan(a), b, np.where(np.isnan(b), np.where(k > 0, a, np.nan), k * a + (1 - k) * b))
# UPSIDE_GAMES  (2026-12-26 scan: James Cook III 2022, $304 -> $671 after a first game of -1.8 points) one quiet game does not show upside: a rookie back's credit for not
#               producing yet builds over his first games. 0 = in full from the first
UPSIDE_GAMES = 0.0
UPSIDE_EXP = 2       # young_upside: a player in his first three seasons
# (Oliver 2026-11-23, TreVeyon Henderson / Makai Lemon / Jadarian Price / KC Concepcion / Kenyon Sadiq): low production
# in a young player is credited as "upside not shown yet" (young_upside for QB/RB, the talent-minus-production gap in
# wr_talent for WR/TE) and a rookie keeps his draft capital (rookie_capital) all season. Both are priors: once he has an
# NFL sample, low output is information, not upside. SHOWN fades the low-production credit by NFL games played (this
# season and the last two, full at SHOWN_G); CAP_SHOWN fades rookie_capital by this season's games (full at CAP_SHOWN_G)
# times how far under replacement his usage runs (CAP_SHOWN_U = full). 0 = off.
SHOWN, SHOWN_G = 1.0, 16.0
SHOWN_PPG = 13.0   # PPR/g at which the ramp is fully off (full at 3 under it; 0 = no points gate)
SHOWN_B0, SHOWN_B1 = 150.0, 300.0   # (none, full) stats base for the fades; (0, 0) = everyone
SHOWN_T0, SHOWN_T1 = 7.0, 10.0  # (start, full) in team games this season: the fades ramp over the season instead (full 0 = off; needs 3+ games played)
CAP_SHOWN, CAP_SHOWN_G, CAP_SHOWN_U = 1.0, 12.0, 0.5
ELITE_AGE = 24.0     # young_elite: full under this age, none a year older
ROOKIE_PRIOR = {"QB": 1.0, "RB": 0.25, "WR": 1.0, "TE": 1.0}   # share of the 4-game usage prior a rookie year gets (Kyren 2023)
OVR_AGE = 29.0      # "an aging veteran who loses his role to a rookie": full from this age, none 2 years younger
BACKUP_POS = ("RB",)
DEAL_CHEAP = {"RB": 0.03, "WR": 0.04, "TE": 0.03}     # APY share of the cap: a backup's deal at or under this ...
DEAL_FULL = {"RB": 0.015, "WR": 0.015, "TE": 0.01}      # ... and a minimum-level deal (full)


def rookie_backup(R, exp_):
    """a non-rookie RB whose team just added a same-position rookie the league paid for (e_x_rookie_backup: draft price,
    Week-1 waiver bids x4; $250 = 1, capped at 2). Early in the season (his first 4 games, fading out by 8) a drop in his
    own carries / targets / snaps vs last season (e_x_rookie_backup_held under 0.9; 0.6 = full) raises it up to 1.5x;
    later, keeping his workload (held 0.75 -> 0.95) fades it out: the vet kept the job. Low rookie usage never dampens it."""
    sp = np.clip(np.nan_to_num(col(R, "e_x_rookie_backup")) / 250.0, 0, 2.0)
    h = col(R, "e_x_rookie_backup_held"); gp = np.nan_to_num(col(R, "e_x_cur_games"))
    early = 1 - np.clip((gp - 4) / 4.0, 0, 1)
    amp = 1 + 0.5 * early * np.where(np.isnan(h), 0, np.clip((0.9 - np.nan_to_num(h)) / 0.3, 0, 1))
    fade = 1 - (1 - early) * np.where(np.isnan(h), 0, np.clip((np.nan_to_num(h) - 0.75) / 0.2, 0, 1))
    return np.isin(R.pos.values, BACKUP_POS) * (exp_ >= 1) * sp * amp * fade


def boom_bust_early(R, cur_gp):
    cv = _rowmean((col(R, "e_x_cur_ppr_cv"), ge(cur_gp, 4, 2)), col(R, "e_x_l0_ppr_cv"), col(R, "e_x_l1_ppr_cv"), fill=0.5)
    tds = _rowmean((col(R, "e_x_cur_td_share"), ge(cur_gp, 4, 2)), col(R, "e_x_l0_td_share"), col(R, "e_x_l1_td_share"), fill=0.2)
    return np.clip((np.nan_to_num(cv, nan=0.5) - 0.5) / 0.25, 0, 1.5) + np.clip((np.nan_to_num(tds, nan=0.2) - 0.25) / 0.15, 0, 1.5)
def summer_weight(R):
    """the summer window on each row's date (Oliver 2026-11-10, grid of start/end dates and fades): 0 until SUMMER_FADE_IN
    days before the NFL draft, rising to 1 at the draft, 1 until SUMMER_END days after kickoff (Week 1 still counts),
    then 0. A year without an NFL draft or kickoff date falls back to the exported June 1 -> kickoff - 3 flag."""
    if "date" not in R: return np.nan_to_num(col(R, "e_x_offseason"))
    from .faab_features import KO, NFL_DRAFT
    d = pd.to_datetime(R.date).dt.normalize(); y = d.dt.year
    nd = pd.to_datetime(y.map(NFL_DRAFT)); ko = pd.to_datetime(y.map(lambda v: KO.get(v)))
    up = np.clip(((d - nd).dt.days.values + SUMMER_FADE_IN) / max(SUMMER_FADE_IN, 1e-9), 0, 1) if SUMMER_FADE_IN > 0 \
        else ((d - nd).dt.days.values >= 0).astype(float)
    since = (d - ko).dt.days.values
    down = np.clip((SUMMER_END - since) / SUMMER_FADE_OUT, 0, 1) if SUMMER_FADE_OUT > 0 else (since < SUMMER_END).astype(float)
    if SUMMER_GAMES:
        g = _team_games_or_weeks(R); l0 = col(R, "e_x_ppg_l0")
        form = np.clip(col(R, "e_x_ppg_cur") / np.where((l0 >= 5) & (np.nan_to_num(col(R, "e_x_l0_games")) >= 4), l0, np.nan), SUMMER_SLOW, 1)      # this season's points against his last one
        down = np.where(since >= -3, np.clip(1 - g * np.where(np.isnan(form), 1.0, form) / SUMMER_GAMES, 0, 1), 1.0)
    w = up * down
    known = nd.notna().values & ko.notna().values
    return np.where(known, np.nan_to_num(w), np.nan_to_num(col(R, "e_x_offseason")))


# (Oliver 2026-12-25: a young player's lift should fade "as games are played", not over the offseason) a lift for youth that ends at a
# birthday drained away between February and September with no game played (Bijan Robinson 2026, x5.75 -> x2.14). His age for it stands still from
# the end of the season and catches up over the next one, by his team's games. False = the calendar age.
AGE_BY_GAMES, AGE_GAMES = True, 7.0
AGE_JAN = True


def played_age(R):
    """his age, with the part gained since February 1 counted only as his team's games of the season are played"""
    age = np.nan_to_num(col(R, "age"), nan=30)
    if "date" not in R: return age
    d = pd.to_datetime(R.date); feb = pd.to_datetime((d.dt.year - (d.dt.month < 2)).astype(str) + "-02-01")
    since = (d - feb).dt.days.values / 365.25; tg = np.nan_to_num(col(R, "e_x_team_games_cur"))
    if AGE_JAN: tg = np.where(d.dt.month.values == 1, AGE_GAMES, tg)          # his season is played, also after its games became "last season's" (late January)
    return age - np.clip(since, 0, 1) * (1 - np.clip(tg / AGE_GAMES, 0, 1))


def characteristics(R, youth_age=26.0):
    """the measurable characteristics the rules act on (each 0..1 or a small count)"""
    age = col(R, "age"); exp_ = np.nan_to_num(col(R, "exp"))
    cur_gp = np.nan_to_num(col(R, "e_x_cur_games"))
    snap = blend(cur_gp, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct"))
    role = np.clip((np.nan_to_num(snap) - 0.45) / 0.35, 0, 1)                          # real offensive role (snap share 45% -> 80%)
    youth = np.clip((youth_age - np.nan_to_num(age, nan=26)) / 4.0, 0, 1)             # fades over the 4 years before youth_age (fitted)
    dshare = np.fmax(np.nan_to_num(col(R, "e_x_cur_def_share")), np.nan_to_num(col(R, "e_x_l0_def_share")))
    two_way = np.where(R.pos.isin(["WR", "RB", "TE", "QB"]).values, np.clip(dshare / 0.3, 0, 1), 0)   # 30%+ of snaps on defense
    early = np.clip((4.0 - exp_) / 3.0, 0, 1)                                             # college pedigree fades over 3 NFL seasons
    awc = (col(R, "e_x_aw_heisman") + 0.5 * col(R, "e_x_aw_heisman_finalist") + 0.5 * col(R, "e_x_aw_multi_position")
           + 0.3 * (col(R, "e_x_aw_biletnikoff") + col(R, "e_x_aw_doak_walker") + col(R, "e_x_aw_mackey") + col(R, "e_x_aw_obrien") + col(R, "e_x_aw_maxwell") + col(R, "e_x_aw_walter_camp")))
    awn = col(R, "e_x_aw_allpro1") + 0.5 * col(R, "e_x_aw_allpro2") + col(R, "e_x_aw_mvp") + 0.7 * col(R, "e_x_aw_opoy") + 0.3 * col(R, "e_x_aw_cpoy")
    inj = R.injury.fillna("").values
    # this season's usage fades in over his first 4 games (w4: 1 game = 25%, 4+ = all of it) where a rule switches from
    # last season's number to this season's, so week 3 is not priced on last season alone and week 4 is not a jump
    w4 = np.where(np.isnan(col(R, "e_x_cur_xfp_pg")), 0.0, np.clip(cur_gp / 4.0, 0, 1))
    # usage: expected fantasy points per game (what the role is worth, not what bounced right), this season blended
    # with last season as 4 games of prior, relative to the position's superflex replacement level
    # (in his second season the prior is his rookie year, which counts for less: ROOKIE_PRIOR games of 4, RBs least)
    rp = np.where(exp_ == 1, R.pos.map(ROOKIE_PRIOR).fillna(1.0).values, 1.0)
    xc, xl = col(R, "e_x_cur_xfp_pg"), col(R, "e_x_l0_xfp_pg"); g = np.where(np.isnan(xc), 0, cur_gp); gl = np.where(np.isnan(xl), 0, 4.0 * rp)
    xfp_b = (np.nan_to_num(xc) * g + np.nan_to_num(xl) * gl) / np.maximum(g + gl, 1e-9)
    rep = R.pos.map({"QB": 15.7, "RB": 12.1, "WR": 12.2, "TE": 10.5}).fillna(12).values
    best = np.fmax(np.nan_to_num(xl, nan=-9), np.nan_to_num(col(R, "e_x_l1_xfp_pg"), nan=-9))                # best of the last two full seasons
    xfp_b = np.where(best > -9, np.fmax(xfp_b, 0.85 * best), xfp_b)
    usage = np.where(g + gl > 0, np.clip((xfp_b - rep) / 6.0, -1, 2), 0.0)
    xfp_p = np.where(best > -9, np.fmax(np.nan_to_num(xl, nan=-9), 0.85 * best), np.nan); xfp_p = np.where(xfp_p > -9, xfp_p, np.nan)   # last full season(s) only
    xfp_hb = np.where(np.isnan(xfp_p), xfp_b, xfp_p)
    usage_h = np.where(np.isnan(xfp_hb), usage, np.clip((xfp_hb - rep) / 6.0, -1, 2))
    # big weeks (a breakout: non-QBs, fading out from 26 to 29): share of games at 15+ PPR (20+ is 'big'; 25/19 for QBs), this season with last season as prior
    cg_, gd_, l0g, l0d = cur_gp, np.nan_to_num(col(R, "e_x_cur_good")), np.nan_to_num(col(R, "e_x_l0_games")), np.nan_to_num(col(R, "e_x_l0_good"))
    spike = (gd_ + 0.5 * l0d + 0.5 * np.nan_to_num(col(R, "e_x_cur_big"))) / np.maximum(cg_ + 0.5 * l0g, 1)
    trend = np.clip(np.nan_to_num(col(R, "e_x_team_trend")) / 15.0, -1, 1) * gec(cur_gp, 3, 2)
    severe = np.isin(inj, ["IR", "PUP"]) * np.clip(np.nan_to_num(col(R, "age"), nan=26) / 30, 0.7, 1.2)
    # QB passing quality: EPA per dropback, this season (by dropbacks) blended with the last two full seasons
    e_c, e_0, e_1 = col(R, "e_x_cur_epa_db"), col(R, "e_x_l0_epa_db"), col(R, "e_x_l1_epa_db")
    wc = np.where(np.isnan(e_c), 0, np.clip(cur_gp / 8, 0, 1)); w0 = np.where(np.isnan(e_0), 0, 1.0); w1 = np.where(np.isnan(e_1), 0, 0.5)
    epa = (np.nan_to_num(e_c) * wc + np.nan_to_num(e_0) * w0 + np.nan_to_num(e_1) * w1) / np.maximum(wc + w0 + w1, 1e-9)
    cp = _rowmean(col(R, "e_x_l0_cpoe"), (col(R, "e_x_cur_cpoe"), ge(cur_gp, 3, 2)), fill=0.0)
    qbq = np.where((R.pos.values == "QB") & (wc + w0 + w1 > 0), np.clip(0.75 * (epa - 0.10) / 0.15 + 0.25 * np.nan_to_num(cp) / 4, -1.5, 1.5), 0.0)
    # youth x usage counts only usage above replacement (a young player without a real role gets nothing)
    xfp_z = np.where(g + gl > 0, xfp_b - rep, np.nan)
    # a WR who has not had a starter's role (expected PPG over WR replacement) last season, the one before, or so far
    # this season (2+ games): his youth no longer spares him from the replacement line (Osborn 2023)
    _xc2 = np.where(cur_gp >= 2, xc, np.nan)
    _bst = np.fmax(np.fmax(np.nan_to_num(xl, nan=-9), np.nan_to_num(col(R, "e_x_l1_xfp_pg"), nan=-9)), np.nan_to_num(_xc2, nan=-9))
    wr_no_role = ((R.pos.values == "WR") & (_bst > -9) & ~np.isnan(col(R, "e_x_l1_xfp_pg"))) * le(_bst, rep, 0.6, at=0.5)                                    # usage above replacement (expected PPG)
    # a veteran TE (4th season on) whose role is below a usage level (expected PPG, fitted as te_thr in apply_rules): a
    # waiver-level body. The usage is this season's, fading in over his first 4 games from the blend; a level, not a rank, because
    # how many TEs hold a real role changes year to year (the shared replacement line ranks every position together,
    # so a TE14 sat well inside it)
    te_x = np.where((R.pos.values == "TE") & (exp_ >= 3) & (g + gl > 0), w4 * np.nan_to_num(xc) + (1 - w4) * xfp_b, np.nan)
    # a proven TE (two of the last four complete seasons at 15+ PPR a game, or last season) gets a softer TE line;
    # te_proven16 is the same at 16+ (apply_rules blends the two by te_pv16, fitted)
    _l0 = np.nan_to_num(col(R, "e_x_ppg_l0"))
    # a super-boom week: his best single game in the last two complete seasons and this one (e_x_max_2y), for a TE
    # under 29 (fading out from 27): 40+ PPR (Oliver: super-boom games only), +8 = full. apply_rules gives it only to
    # cheap players (under boom_hi): a ceiling a low value has not priced in (Pitts' 45.6 in 2025). Every position at
    # 40+ with the same age fade scores slightly worse (total +0.025); with no age fade it lifts old RBs / WRs with one
    # big game (Adams, Evans, Lockett, Derrick Henry: +0.7-1.2). So it is the TE ceiling only
    # a fresh start: a non-QB under 28 (full under 27) who changed teams and followed his head coach there
    # (e_x_coach_follow), with 3+ games at 15+ PPR in the last three seasons (5+ = full): the coach who used him is
    # buying him for a bigger role, so his old role is not the one he moves into (Likely BAL -> NYG with Harbaugh, 2026).
    # Offseason only (e_x_moved_off: the day free agency opens to his first game for the new team); once he plays, his usage prices him
    fresh = (R.pos.values != "QB") * np.nan_to_num(col(R, "e_x_coach_follow")) * np.nan_to_num(col(R, "e_x_moved_off")) * np.clip(28.0 - np.nan_to_num(age, nan=30), 0, 1) \
        * np.clip((np.nan_to_num(col(R, "e_x_g15_3y")) - 2.0) / 3.0, 0, 1)
    boom_week = (R.pos.values == "TE") * np.clip((29.0 - np.nan_to_num(age, nan=30)) / 2.0, 0, 1) * np.clip((np.nan_to_num(col(R, "e_x_max_2y")) - 40.0) / 8.0, 0, 1)
    te_proven = (R.pos.values == "TE") * np.clip(np.fmax(np.nan_to_num(col(R, "e_x_s15_4y")) / 2.0, ge(_l0, 15, 1.0)), 0, 1)
    te_proven16 = (R.pos.values == "TE") * np.clip(np.fmax(np.nan_to_num(col(R, "e_x_s16_4y")) / 2.0, ge(_l0, 16, 1.0)), 0, 1)
    # dud games: in the last two complete seasons, full-role games (50%+ of the snaps) under 5 PPR, for a WR / TE
    # (a boom-or-bust receiver's floor); 2 or fewer is normal, each one past that counts a quarter, 8+ is the cap
    duds = np.isin(R.pos.values, ["WR", "TE"]) * np.clip((np.nan_to_num(col(R, "e_x_duds_2y")) - 2.0) / 4.0, 0, 1.5)
    # a young receiver who has already been a true alpha: his best season's share of the team's expected points
    # (this season fading in over 4 games from last season's, the last two with 8+) at 26.5%+, full by 29.5%, fading out from age 24 to 25 (an
    # alpha share that early is rare; later, the share and usage rules already price it)
    _sc, _s0 = col(R, "e_x_cur_xfp_share"), col(R, "e_x_l0_xfp_share")
    _pk = np.vstack([np.where(np.isnan(_sc), np.nan, w4 * np.nan_to_num(_sc) + (1 - w4) * np.where(np.isnan(_s0), np.nan_to_num(_sc), _s0)),
                     np.where(np.nan_to_num(col(R, "e_x_l0_games")) >= 8, col(R, "e_x_l0_xfp_share"), np.nan),
                     np.where(np.nan_to_num(col(R, "e_x_l1_games")) >= 8, col(R, "e_x_l1_xfp_share"), np.nan)])
    peak_sh = np.nanmax(np.where(np.isnan(_pk), -1, _pk), axis=0)
    peak_share = np.isin(R.pos.values, ["WR", "TE"]) * np.clip((peak_sh - 0.265) / 0.03, 0, 1.5) * np.clip(25.0 - np.nan_to_num(age, nan=30), 0, 1)
    # a young player's slump: his last 10 games (crossing seasons) against the 10 before, in his first four seasons;
    # a 10% drop is noise, a 40% drop is full
    f_l, f_p = col(R, "e_x_form_last"), col(R, "e_x_form_prev")
    slump = (R.pos.values != "QB") * (exp_ <= 3) * np.where(np.isnan(f_l) | np.isnan(f_p), 0.0,
                                                           np.clip(((np.nan_to_num(f_p) - np.nan_to_num(f_l)) / np.maximum(np.nan_to_num(f_p), 5.0) - 0.1) / 0.3, 0, 1.5))
    # regression of an older player (RBs 26 -> 28, others 28 -> 30): the drop in his expected PPG, this season vs last
    # (fading in over his first 4 games), else last season vs the one before; a 30% drop is full. It fades the record-based boosts (see apply_rules)
    # this season fades in by w4: now = w4 x this season + (1 - w4) x last, prev = w4 x last + (1 - w4) x the one before
    # (last season again when there is none before it, so the drop itself fades in)
    x1 = col(R, "e_x_l1_xfp_pg")
    now_ = np.where(w4 > 0, w4 * np.nan_to_num(xc) + (1 - w4) * np.where(np.isnan(xl), np.nan_to_num(xc), xl), xl)
    prev_ = np.where(w4 > 0, w4 * xl + (1 - w4) * np.where(np.isnan(x1), xl, x1), x1)
    drop = np.where(np.isnan(now_) | np.isnan(prev_) | (np.nan_to_num(prev_) <= 0), 0.0, np.clip((prev_ - now_) / np.maximum(prev_, 1e-9) / 0.3, 0, 1))
    # past the age wall a smaller drop is the signal, but it must show in both his usage (15% = full) and his fantasy
    # points per game (5% is noise, 20% = full): a role trimmed while he still scores (or a new team where he scores
    # more) is not a decline. Points (PPR from the game log): this season vs last (fading in over 4 games), else last season vs the one before
    drop_u = np.where(np.isnan(now_) | np.isnan(prev_) | (np.nan_to_num(prev_) <= 0), 0.0, np.clip((prev_ - now_) / np.maximum(prev_, 1e-9) / 0.15, 0, 1))
    pp_c, pp_0, pp_1 = col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")
    wp4 = np.where(np.isnan(pp_c), 0.0, np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 4.0, 0, 1))      # same fade-in, by games in the log
    pn_ = np.where(wp4 > 0, wp4 * np.nan_to_num(pp_c) + (1 - wp4) * np.where(np.isnan(pp_0), np.nan_to_num(pp_c), pp_0), pp_0)
    pv_ = np.where(wp4 > 0, wp4 * pp_0 + (1 - wp4) * np.where(np.isnan(pp_1), pp_0, pp_1), pp_1)
    drop_p = np.where(np.isnan(pn_) | np.isnan(pv_) | (np.nan_to_num(pv_) <= 0), 0.0, np.clip(((pv_ - pn_) / np.maximum(pv_, 1e-9) - 0.05) / 0.15, 0, 1))
    drop_old = np.minimum(drop_u, drop_p)
    a0 = np.where(R.pos.values == "RB", 26.0, 28.0)
    regress = drop * np.clip((np.nan_to_num(age, nan=25) - a0) / 2.0, 0, 1)
    # sustained elite record: consecutive top-2 seasons (Allen: 6-7 years), consecutive top-5, and top-12 seasons out of 6
    elite = np.clip(np.nan_to_num(col(R, "e_x_streak2")), 0, 7) / 4 + 0.5 * np.clip(np.nan_to_num(col(R, "e_x_streak5")), 0, 7) / 4
    track = np.nan_to_num(col(R, "e_x_top12_6y")) / 6
    # recurring injuries: distinct body parts on the report over 3 seasons beyond the first
    recurring = np.clip(np.nan_to_num(col(R, "e_x_bodyparts_3y")) - 1, 0, 4) / 2
    # sustained usage: the weaker of the last two full seasons' expected PPG, above replacement (one big year is not a track)
    l1x = col(R, "e_x_l1_xfp_pg"); steady = np.where(np.isnan(xl) | np.isnan(l1x), 0.0, np.clip((np.fmin(xl, l1x) - rep) / 6.0, -1, 2))
    # early-career pedigree: draft slot (top-64 picks) and college usage share, fading over the first 3 NFL seasons
    pick = col(R, "e_x_draft_pick"); dc = np.where(np.isnan(pick), 0.0, np.clip((64 - pick) / 63, 0, 1))
    cs = np.clip((np.nan_to_num(col(R, "e_x_c_max_share")) - 0.15) / 0.2, 0, 1)
    pedigree = early * (0.7 * dc + 0.3 * cs) * (R.pos.values != "QB")
    # a QB's draft capital: top-64 picks, fading over his first four NFL seasons (a franchise QB is given time)
    qb_pedigree = (R.pos.values == "QB") * dc * np.clip((5.0 - exp_) / 4.0, 0, 1)
    # an established starting QB before the age decline (superflex QB premium): usage above replacement (expected PPG, 3+ over = full),
    # two or more top-12 seasons in the last six (one = half), fading from 30 to 34
    qb_starter = (R.pos.values == "QB") * np.clip(np.nan_to_num(xfp_b - rep) / 3.0, 0, 1) * np.clip((34.0 - np.nan_to_num(age, nan=30)) / 4.0, 0, 1) * np.clip(np.nan_to_num(col(R, "e_x_top12_6y")) / 2, 0, 1)
    # a QB who has played well when healthy: fantasy PPG over the QB line (15.7; +2 = full) in last season (6+ games) or this one (4+)
    ppg_l0 = np.nan_to_num(col(R, "e_x_l0_xfp_pg") + col(R, "e_x_l0_fpoe_pg"), nan=0) * gec(col(R, "e_x_l0_games"), 6, 2)
    ppg_c = np.nan_to_num(col(R, "e_x_cur_xfp_pg") + col(R, "e_x_cur_fpoe_pg"), nan=0) * w4
    qb_played = (R.pos.values == "QB") * np.clip((np.fmax(ppg_l0, ppg_c) - 15.7) / 2.0, 0, 1)
    # the QB opening is an early-career bet: full in his first two seasons, fading to 0 by his fifth (like QB draft capital)
    qb_early = np.clip((4.0 - np.nan_to_num(exp_, nan=0.0)) / 3.0, 0, 1)
    # efficiency early in a career: points over expected per touch and rush yards over expected, last full season + this one
    ft = _rowmean(col(R, "e_x_l0_fpoe_touch"), (col(R, "e_x_cur_fpoe_touch"), gec(cur_gp, 3, 2)), fill=0.0)
    ry = _rowmean(col(R, "e_x_l0_ryoe"), (col(R, "e_x_cur_ryoe"), gec(cur_gp, 3, 2)), fill=0.0)
    eff = 0.5 * np.clip(np.nan_to_num(ft) / 0.15, -1, 1.5) + 0.5 * np.clip(np.nan_to_num(ry) / 0.8, -1, 1.5)
    efficiency = eff * early * (R.pos.values != "QB")
    # an opening: the top same-position teammate is 28+ and holds the snaps (aging competition), for young players
    opening = np.clip((np.nan_to_num(col(R, "e_x_comp_age")) - 27) / 3, 0, 1) * np.clip(np.nan_to_num(col(R, "e_x_comp_share")) / 0.6, 0, 1) * youth
    # team strength: win % (this season, with last season as prior), last season's playoff depth, implied points from the lines
    wcur, wl0 = col(R, "e_x_team_win_cur"), col(R, "e_x_team_win_l0")
    win = np.where(np.isnan(wcur), wl0, np.where(np.isnan(wl0), wcur, (wcur * np.clip(cur_gp, 0, 17) + wl0 * 6) / (np.clip(cur_gp, 0, 17) + 6)))
    imp = np.where(np.isnan(col(R, "e_x_team_implied_cur")), col(R, "e_x_team_implied_l0"), col(R, "e_x_team_implied_cur"))
    team_q = np.nan_to_num((win - 0.5) / 0.25) * 0.4 + np.nan_to_num(col(R, "e_x_team_depth_l0")) / 5 * 0.3 + np.nan_to_num((imp - 22) / 4) * 0.3
    # a new team, and a bigger share of it than last year's role (the new role is the information)
    sh_c, sh_0 = col(R, "e_x_cur_xfp_share"), col(R, "e_x_l0_xfp_share")
    new_team_burst = np.nan_to_num(col(R, "e_x_new_team")) * np.clip(np.nan_to_num(sh_c - sh_0) / 0.12, 0, 1.5) * gec(cur_gp, 3, 2)
    # talent independent of the offense: share of the team's expected points over three seasons
    shb = _rowmean((sh_c, gec(cur_gp, 3, 2)), sh_0, col(R, "e_x_l1_xfp_share"), fill=0.12)
    share_talent = np.where(R.pos.isin(["WR", "TE", "RB"]).values, np.clip(np.nan_to_num(shb, nan=0.12) - 0.15, -0.1, 0.15) / 0.08, 0.0)
    # availability over an extended period: games played out of games available this season and the last two, any reason
    # (injury, suspension); seasons before a player's NFL start don't count
    has_c = ~np.isnan(col(R, "e_x_cur_games")); tg = col(R, "e_x_team_games_cur")
    s_c = np.where(has_c, cur_gp, 0); n_c = np.where(has_c, np.clip(np.where(np.isnan(tg), cur_gp, tg), 0, 18), 0)
    g0_, g1_ = col(R, "e_x_l0_games"), col(R, "e_x_l1_games"); e0 = (exp_ >= 1) | ~np.isnan(g0_); e1 = (exp_ >= 2) | ~np.isnan(g1_)
    played = s_c + np.where(e0, np.nan_to_num(g0_), 0) + np.where(e1, np.nan_to_num(g1_), 0)
    avail_n = n_c + np.where(e0, 17, 0) + np.where(e1, 17, 0)
    avail = np.where(avail_n >= 1, played / np.maximum(avail_n, 1), np.nan)
    # a short record phases in from 13 to 17 available games (was: none below 17, all from 17)
    availability = np.where(np.isnan(avail), 0.0, np.clip((avail - 0.85) / 0.15, -3, 1)) * ge(avail_n, 17, 4)
    # the same, leaving out this season (when the IR rule is already charging for this season's injury)
    pn = played - s_c; an = avail_n - n_c
    avail_prior = np.where(an >= 1, np.clip((pn / np.maximum(an, 1) - 0.85) / 0.15, -3, 1), 0.0) * ge(an, 17, 4)
    posv = R.pos.values
    # positional scarcity: an RB with top finishes over several seasons is harder to find than a WR
    rb_multi = (posv == "RB") * np.clip((np.nan_to_num(col(R, "e_x_top5_6y")) + np.nan_to_num(col(R, "e_x_streak5"))) / 4, 0, 1.5)
    # receiver talent independent of the offense: yards and targets per route (last two full seasons), separation, top-5 seasons
    yp = _rowmean(col(R, "e_x_l0_yprr"), col(R, "e_x_l1_yprr")); tp = col(R, "e_x_l0_tprr")
    sp_ = _rowmean(col(R, "e_x_l0_sep"), (col(R, "e_x_cur_sep"), gec(cur_gp, 3, 2)), fill=2.8)
    wr_talent_raw = np.isin(posv, ["WR", "TE"]) * np.clip(0.35 * np.nan_to_num((yp - 2.0) / 0.6) + 0.2 * np.nan_to_num((tp - 0.22) / 0.05)
                                                    + 0.2 * np.nan_to_num((sp_ - 2.8) / 0.4) + 0.25 * np.nan_to_num(col(R, "e_x_top5_6y")) / 3, -1, 2)
    # count talent only beyond what the player already produces (no double count for a star on a good offense)
    prod_z = np.clip(usage, -1, 2)
    nfl_g = cur_gp + np.nan_to_num(col(R, "e_x_l0_games")) + np.nan_to_num(col(R, "e_x_l1_games"))
    tgc_ = np.nan_to_num(col(R, "e_x_team_games_cur"))
    ramp_ = np.clip((tgc_ - SHOWN_T0) / (SHOWN_T1 - SHOWN_T0), 0, 1) * gec(cur_gp, 3, 2)   # the season's second half
    # ... and only for a player whose fantasy points are short too (an efficient scorer on few expected points is not a bust)
    ramp_ = ramp_ * (np.clip((SHOWN_PPG - np.nan_to_num(col(R, "e_x_ppg_cur"), nan=0)) / 3.0, 0, 1) if SHOWN_PPG else 1.0)
    # ... and only for a priced-in prospect (stats base over SHOWN_BAND): a cheap backup's upside is what the league buys
    ramp_ = ramp_ * np.interp(np.nan_to_num(col(R, "V_raw"), nan=0), (SHOWN_B0, SHOWN_B1), [0, 1]) if SHOWN_B1 > 0 else ramp_
    shown = 1 - SHOWN * (ramp_ if SHOWN_T1 > 0 else np.clip(nfl_g / SHOWN_G, 0, 1))   # share of the low-production credit kept
    prod_s = np.where(prod_z < 0, prod_z * shown, prod_z)
    wr_talent = np.isin(posv, ["WR", "TE"]) * np.clip(wr_talent_raw - prod_s, 0, 2)   # (QBs/RBs: their own rule below)
    # a QB or RB in his first three seasons not producing yet: upside the stats have not shown (until 2026-11-08 this leaked into
    # wr_talent for every QB/RB with usage under replacement; now its own rule, young players only)
    young_upside = np.isin(posv, ["QB", "RB"]) * (exp_ <= UPSIDE_EXP) * np.clip(-prod_s, 0, 1)
    if UPSIDE_GAMES: young_upside = young_upside * np.where((exp_ == 0) & (posv == "RB"), np.clip(cur_gp / UPSIDE_GAMES, 0, 1), 1.0)
    # a top pick finally playing as advertised: this season's points per game above his own last season (upswings only)
    fp_c = col(R, "e_x_cur_xfp_pg") + col(R, "e_x_cur_fpoe_pg"); fp_0 = col(R, "e_x_l0_xfp_pg") + col(R, "e_x_l0_fpoe_pg")
    pk = col(R, "e_x_draft_pick"); top_pick = np.where(np.isnan(pk), 0, np.clip((16 - pk) / 15, 0, 1))
    pick_boom = top_pick * (exp_ <= 4) * gec(cur_gp, 3, 2) * np.where(~np.isnan(fp_c) & ~np.isnan(fp_0), np.clip((fp_c - fp_0) / 6, 0, 1.5), 0.0)
    # trial (votes 2026-11-10): an Out tag on a player with a clean record (no games missed over two seasons, has played)
    out_clean = np.clip(1 - np.nan_to_num(col(R, "e_x_inj_rate_2y")) / OUT_CLEAN_TO, 0, 1) * ((np.nan_to_num(col(R, "e_x_l0_games")) + np.nan_to_num(col(R, "e_x_cur_games"))) > 0).astype(float)
    # an Out tag's weight with its clean-record sparing (what inj_out multiplies); exit_early uses the same
    out_w = 1.0 - OUT_CLEAN * out_clean * (1.0 + OUT_LONG * np.clip(np.nan_to_num(col(R, "e_x_gp_since_inj")) / 34.0, 0, 1))
    # RBs fall off a cliff from 29, whatever their value
    # ... and it is the hurt ones who fall: scaled by injury history and being hurt now (a durable, healthy vet RB holds up)
    hurt = 0.3 + 0.7 * np.clip(np.nan_to_num(col(R, "e_x_inj_rate_2y")) / 0.15, 0, 2) + 0.7 * np.isin(inj, ["IR", "PUP", "Out", "Doubtful"])
    rb_age = (posv == "RB") * np.clip((np.nan_to_num(age, nan=25) - 28.5) / 2, 0, 1.5) * hurt
    # a high-drafted rookie keeps his draft value through his rookie season
    rookie_capital = (exp_ == 0) * np.where(np.isnan(pk), 0, np.clip((64 - pk) / 63, 0, 1))
    rookie_capital = rookie_capital * (1 - CAP_SHOWN * (ramp_ if SHOWN_T1 > 0 else np.clip(cur_gp / CAP_SHOWN_G, 0, 1)) * np.clip(-prod_z / CAP_SHOWN_U, 0, 1))
    # the team's top target: leading target share (this season with last as prior)
    tsc, ts0 = col(R, "e_x_cur_tgt_share"), col(R, "e_x_l0_tgt_share")
    tsb = np.where(np.isnan(tsc), ts0, np.where(np.isnan(ts0), tsc, (tsc * cur_gp + ts0 * 4) / (cur_gp + 4)))
    alpha = np.isin(posv, ["WR", "TE"]) * np.clip(np.nan_to_num(tsb - 0.18) / 0.07, 0, 1.5)
    # off the field: out of the league / unsigned after June 1 / a dated off-field event, plus the share of a season suspended
    off_field = np.clip(np.nan_to_num(col(R, "e_x_career_over")) + np.nan_to_num(col(R, "e_x_unsigned")) + np.nan_to_num(col(R, "e_x_offfield")), 0, 1)
    off_field = np.maximum(off_field, 0.5 * np.nan_to_num(col(R, "e_x_suspended")))
    # the summer (summer_weight: fading in over the 90 days before the NFL draft, through Week 1): one level shift for
    # every player against picks and FAAB, which the league prices differently in the offseason (0 on in-season boards);
    # SUMMER_TO_DRAFT of it lifts after the league's rookie draft (Oliver: after it, the picks are players)
    summer = summer_weight(R) * (1 - np.nan_to_num(col(R, "e_x_league_draft_done")) * SUMMER_TO_DRAFT)
    # journeyman QB: 27+ with at most one full season as a starter in the last four (a dime a dozen)
    journeyman = (posv == "QB") * (np.nan_to_num(col(R, "e_x_qb_full_4y")) <= 1) * np.clip((np.nan_to_num(age, nan=25) - 26) / 2, 0, 1)
    # bust: nothing as a rookie and nothing again in year two (both well below replacement usage), and no breakout now
    xl1 = col(R, "e_x_l1_xfp_pg"); best2 = np.fmax(np.nan_to_num(xl, nan=0), np.nan_to_num(xl1, nan=0))
    bust = (posv != "QB") * (exp_ >= 2) * (exp_ <= 4) * np.clip((rep - 3 - best2) / 4, 0, 1) * (1 - np.clip(spike / 0.5, 0, 1))
    # low lows: week-to-week volatility and TD dependence, this season and the last two (big weeks are counteracted by these)
    cv = _rowmean((col(R, "e_x_cur_ppr_cv"), ge(cur_gp, 4, 2)), col(R, "e_x_l0_ppr_cv"), col(R, "e_x_l1_ppr_cv"), fill=0.5)
    tds = _rowmean((col(R, "e_x_cur_td_share"), ge(cur_gp, 4, 2)), col(R, "e_x_l0_td_share"), col(R, "e_x_l1_td_share"), fill=0.2)
    boom_bust = (posv != "QB") * np.clip((np.nan_to_num(cv, nan=0.5) - 0.5) / 0.25, 0, 1.5)
    td_base = np.where(posv == "RB", 0.38, 0.25)                 # an RB's normal TD share is higher (goal-line role)
    td_dep = (posv != "QB") * np.clip((np.nan_to_num(tds, nan=0.2) - td_base) / 0.15, 0, 1.5)
    # one game carrying a season: share of points from the best game (this season by games played, with last season as prior)
    tg_c, tg_0 = col(R, "e_x_cur_top_game_share"), col(R, "e_x_l0_top_game_share")
    wc_ = np.where(np.isnan(tg_c), 0, np.clip(cur_gp, 0, 17)); w0_ = np.where(np.isnan(tg_0), 0, 6.0 * np.clip(np.nan_to_num(col(R, "e_x_l0_games")) / 10, 0, 1))
    tgs = (np.nan_to_num(tg_c) * wc_ + np.nan_to_num(tg_0) * w0_) / np.maximum(wc_ + w0_, 1e-9)
    one_game = (posv != "QB") * np.where(wc_ + w0_ > 0, np.clip((tgs - 0.15) / 0.15, 0, 1.5), 0.0)
    # a young multi-season starter: seasons finishing as a positional starter (top-24 RB / 30 WR / 12 TE / 16 QB) in the last three,
    # plus this season on pace (by expected points), while still young ("a three-year track record" and under 25)
    on_pace = gec(cur_gp, 4, 2) * ge(col(R, "e_x_cur_xfp_pg"), R.pos.map({"QB": 17, "RB": 11.5, "WR": 11.5, "TE": 8}).fillna(12).values, 1.5)
    young_starter = np.clip((np.nan_to_num(col(R, "e_x_starter_3y")) + on_pace) / 3, 0, 1.3) * np.clip((27.0 - np.nan_to_num(age, nan=27)) / 3, 0, 1)
    # carrying a weak offense: team share counts more when the offense's implied points are low ("doing it with a much worse offense")
    imp_ = np.where(np.isnan(col(R, "e_x_team_implied_cur")), col(R, "e_x_team_implied_l0"), col(R, "e_x_team_implied_cur"))
    carry = np.clip(np.nan_to_num(col(R, "e_x_cur_xfp_share"), nan=0.0) / 0.2, 0, 1.5) * np.clip((23.0 - np.nan_to_num(imp_, nan=23)) / 3, 0, 1) * (posv != "QB") * np.clip(usage / 0.25, 0, 1)   # only with real usage
    # ---- round 6 (Oliver 2026-11-22)
    # advanced receiving stats (yards / targets per route, separation, top-5 seasons) for a receiver in a middle value
    # band, NOT net of what he produces: "guys in his range with advanced stats like his should get a bigger boost"
    # (Garrett Wilson); wr_talent above counts only the talent beyond production
    wr_adv = np.isin(posv, ["WR", "TE"]) * np.clip(wr_talent_raw, 0, 2)
    # a big early season, then one or two seasons well under it while still playing the snaps: the big year was not him
    # (Oliver: BTJ "carried by his big first year but awful since DESPITE getting snaps"; a second bad year counts again)
    p1, p0_, pc_ = col(R, "e_x_ppg_l1"), col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_cur")
    big1 = ge(p1, SOPH_PPG, 1.5, at=0.0)
    r0_ = np.nan_to_num(p0_, nan=99) / np.maximum(np.nan_to_num(p1), 1e-9); rc_ = np.nan_to_num(pc_, nan=99) / np.maximum(np.nan_to_num(p1), 1e-9)
    bad0 = big1 * gec(col(R, "e_x_l0_games"), SOPH_G, 3) * ge(col(R, "e_x_l0_off_pct"), SOPH_SNAP, 0.08) * le(r0_, SOPH_DROP, 0.08, at=0.0)
    badc = big1 * gec(cur_gp, 4, 2) * le(rc_, SOPH_DROP, 0.08, at=0.0)
    soph_fall = np.isin(posv, ["RB", "WR", "TE"]) * (exp_ <= SOPH_EXP) * (bad0 + bad0 * badc * w4)
    # an aging top teammate at his position (29+, full at 32) holding the snaps, for a WR under 28: the room opens soon
    # (Oliver: Puka over ARSB, "his competition is a very-aging Tae Adams, not a young stud Jamo"); `opening` above is the
    # same for young players only
    wr_room = (posv == "WR") * np.clip((np.nan_to_num(col(R, "e_x_comp_age")) - WR_ROOM_AGE) / 3.0, 0, 1) * np.clip(np.nan_to_num(col(R, "e_x_comp_share")) / 0.6, 0, 1) \
        * np.clip((WR_ROOM_MAXAGE + 2.0 - np.nan_to_num(age, nan=30)) / 2.0, 0, 1)
    # the summer shift is bigger for an older player (29+, full at 32): a summer price is a bet on next season's role
    # (Oliver: Adams 2025, "play with a bigger summer cut for older players")
    summer_old = summer * np.clip((np.nan_to_num(age, nan=25) - SUMMER_OLD_AGE) / 3.0, 0, 1)
    # roster cutdown (late August to Sep 3): a player near or under the replacement line is a body the team must make room
    # for (Oliver: the 2026-09-01 Pat Bryant / Tre' Harris trade "made to create roster space on cutdown day")
    if "date" in R:
        dd_ = pd.to_datetime(R.date); md = dd_.dt.month.values * 100 + dd_.dt.day.values
        cut_w = ((md >= CUTDOWN[0][0] * 100 + CUTDOWN[0][1]) & (md <= CUTDOWN[1][0] * 100 + CUTDOWN[1][1])).astype(float)
    else:
        cut_w = np.zeros(len(R))
    n_ = col(R, "line_n"); rr_ = col(R, "rank_raw")
    near_line = np.where(np.isnan(n_) | np.isnan(rr_), 0.0, np.clip((rr_ - 0.6 * n_) / (0.3 * n_), 0, 1))
    cutdown = cut_w * near_line
    return dict(_ya=youth_age, wr_adv=wr_adv, soph_fall=soph_fall, wr_room=wr_room, summer_old=summer_old, cutdown=cutdown, usage_h=usage_h, xfp_zh=xfp_hb - rep, youth_usage_h=youth * np.clip(usage_h, 0, 3) / 3, qb_played=qb_played, old_cliff=np.clip((np.nan_to_num(age, nan=25) - R.pos.map(AGE_WALL).fillna(31).values) / 2.0, 0, 1.5) * drop_old * (1 - OLD_KEEP * np.clip((np.nan_to_num(pn_) - R.pos.map(OLD_KEEP_PPG).fillna(99).values) / 3.0, 0, 1)),
                past_wall=np.clip((np.nan_to_num(age, nan=25) - R.pos.map(AGE_WALL).fillna(31).values) / 2.0, 0, 1),
                near_wall=(R.pos.values != "QB") * np.clip((np.nan_to_num(age, nan=25) - R.pos.map(AGE_WALL).fillna(31).values + 2.0) / 2.0, 0, 1),
                # a veteran (27 -> 29) on a new team: signed or traded since last season (offseason from the day free agency opens)
                vet_move=(R.pos.values != "QB") * np.fmax(np.nan_to_num(col(R, "e_x_new_team")), np.nan_to_num(col(R, "e_x_moved_off"))) * np.clip((np.nan_to_num(age, nan=25) - 27.0) / 2.0, 0, 1),
                # an RB who can't run: yards per carry over the last two seasons and this one so far (e_x_ypc_3s; else the
                # last two) under 4.1 (3.7 = full), from his 3rd season (a pattern over years, not a rookie behind a bad line;
                # this season counts so a workhorse running well now is not docked for two seasons ago: Mixon 2021)
                ypc_bad=(R.pos.values == "RB") * (exp_ >= 2) * np.clip((4.1 - np.nan_to_num(np.where(np.isnan(col(R, "e_x_ypc_3s")), col(R, "e_x_ypc_2y"), col(R, "e_x_ypc_3s")), nan=9.0)) / 0.4, 0, 1.5),
                rookie_backup=rookie_backup(R, exp_),
                # the NFL just drafted his replacement: same-team, same-position rookies taken in rounds 1-2 this season
                # (from the NFL draft day; a second one counts half), from his 3rd season (a 2nd-year player is still the
                # team's bet); gated to mid-priced players in apply_rules
                draft_comp=(exp_ >= 2) * np.clip(np.nan_to_num(col(R, "e_x_draft_comp")), 0, 1.5),
                # the NFL market's price: a veteran who changed teams (signed or traded since last season) on a cheap
                # veteran deal signed this season (APY share of the cap under DEAL_CHEAP for his position; DEAL_FULL = full).
                # Gated to players the base values (apply_rules): a cheap deal for a cheap player is no news
                cheap_deal=(R.pos.values != "QB") * np.fmax(np.nan_to_num(col(R, "e_x_new_team")), np.nan_to_num(col(R, "e_x_moved_off")))
                    * np.where(np.isnan(col(R, "e_x_vet_deal_cap")), 0.0, np.clip((R.pos.map(DEAL_CHEAP).fillna(0).values - np.nan_to_num(col(R, "e_x_vet_deal_cap")))
                                                                         / (R.pos.map(DEAL_CHEAP).fillna(1).values - R.pos.map(DEAL_FULL).fillna(0).values), 0, 1)),
                # a rookie the league passed on: not taken in its rookie draft and not a top pre-Week-1 add
                # (e_x_league_undrafted: 1 = neither, less credit for his bid); fades out over his first 4 games, when
                # his own usage prices him (Oliver: Luke McCaffrey 2024, a 3rd-round NFL pick no one here drafted)
                # a TE's one big year: last season on a team he had just joined, after mid-or-worse seasons
                # (e_x_te_one_off), and now on the move again (signed or traded since): the big year was the situation,
                # not him (Oliver: Jonnu Smith 2025). Fades out over his first 4 games for the new team
                # a QB a new team just paid as its starter (a veteran deal this season at 8%+ of the cap, 15% = full):
                # the market's call on his role until he plays (fading out over 4 games; Oliver: Carr to New Orleans 2023); the
                # replacement line is lifted with it
                qb_paid=(R.pos.values == "QB") * np.fmax(np.nan_to_num(col(R, "e_x_new_team")), np.nan_to_num(col(R, "e_x_moved_off")))
                    * np.clip((np.nan_to_num(col(R, "e_x_vet_deal_cap")) - 0.08) / 0.07, 0, 1) * (1 - np.clip(cur_gp / 4.0, 0, 1)),
                # last season a same-team rookie outscored him (e_x_overtaken), fading as he plays this season; an aging player only (OVR_AGE)
                overtaken=np.nan_to_num(col(R, "e_x_overtaken")) * (1 - np.clip(cur_gp / 8.0, 0, 1)) * np.clip((np.nan_to_num(age, nan=25) - OVR_AGE + 2.0) / 2.0, 0, 1),
                young_upside=young_upside,
                # elite production at a young age: fantasy points per game (this season from 4 games, else last season)
                # at 18+ PPR (22 = full) for an RB/WR under ELITE_AGE, gone a year later: the rarest asset (Oliver:
                # Jefferson at 23, 2022; kept off the 2026 top 3's 24-25 year-olds so they stay inside the top-3 band)
                young_elite=np.isin(R.pos.values, ["RB", "WR"]) * np.clip((np.nan_to_num(pn_, nan=0) - 18.0) / 4.0, 0, 1) * np.clip(ELITE_AGE + 1.0 - (played_age(R) if AGE_BY_GAMES else np.nan_to_num(age, nan=30)), 0, 1),
                te_top3=(R.pos.values == "TE") * np.nan_to_num(col(R, "e_x_te_top3")),
                # an RB the NFL did not draft early (pick 65+ or undrafted) whose team took a 1st-round RB this season
                # (e_x_draft_comp_r1): the job is the rookie's (Oliver: James Robinson after Etienne, 2021)
                rookie_r1=(R.pos.values == "RB") * (exp_ >= 1) * np.clip(np.nan_to_num(col(R, "e_x_draft_comp_r1")), 0, 1) * (np.nan_to_num(col(R, "e_x_draft_pick"), nan=999) > 64),
                # a veteran WR whose team took a 1st-round WR this season (Oliver: Deebo 2024 after Pearsall)
                r1_wr=(R.pos.values == "WR") * (exp_ >= 2) * np.clip(np.nan_to_num(col(R, "e_x_draft_comp_r1")), 0, 1),
                te_one_off=(R.pos.values == "TE") * np.nan_to_num(col(R, "e_x_te_one_off")) * np.fmax(np.nan_to_num(col(R, "e_x_new_team")), np.nan_to_num(col(R, "e_x_moved_off")))
                    * (1 - np.clip(cur_gp / 4.0, 0, 1)),
                undrafted=(exp_ == 0) * np.nan_to_num(col(R, "e_x_league_undrafted")) * (1 - np.clip((np.fmax(cur_gp, np.nan_to_num(col(R, "e_x_l0_games"))) if UND_ROLL else cur_gp) / 4.0, 0, 1)),
                rookie_day3=(exp_ == 0) * (R.pos.values != "QB") * np.where(np.isnan(pk), 1.0, np.clip((pk - 100) / 60, 0, 1)),
                rec_age=np.clip((np.nan_to_num(age, nan=25) - R.pos.map(AGE_WALL).fillna(31).values + 2.0) / 3.0, 0, 1) * drop_old, qb_early=qb_early, te_x=te_x, boom_week=boom_week, fresh=fresh, wr_no_role=wr_no_role, te_proven=te_proven, te_proven16=te_proven16, duds=duds, peak_share=peak_share, slump=slump, regress=regress, rostered=np.nan_to_num(col(R, "e_x_rostered_recent")), avail_prior=avail_prior, qb_starter=qb_starter, qb_pedigree=qb_pedigree, young_starter=young_starter, carry=carry, one_game=one_game, boom_bust=boom_bust, td_dep=td_dep, off_field=off_field, summer=summer, journeyman=journeyman, bust=bust, rb_multi=rb_multi, wr_talent=wr_talent, pick_boom=pick_boom, rb_age=rb_age, rookie_capital=rookie_capital, alpha=alpha,
                availability=availability, efficiency=efficiency, opening=opening, team_q=np.clip(team_q, -1.5, 1.5), new_team_burst=new_team_burst, share_talent=share_talent,
                xfp_z=xfp_z, qbq=qbq, elite=elite, track=track, recurring=recurring, steady=steady, pedigree=pedigree, spike=np.clip(spike / 0.5, 0, 1.5) * (1 - 0.4 * np.clip(boom_bust_early(R, cur_gp), 0, 1.5)) * (R.pos.values != "QB") * np.clip((29.0 + SPIKE_PROVEN * (np.nan_to_num(col(R, "e_x_s15_4y")) >= 1) - np.nan_to_num(age, nan=30)) / 3.0, 0, 1), team_up=trend, severe=severe.astype(float), usage=usage, youth_usage=youth * np.clip(usage, 0, 3) / 3, youth_role=youth * role, two_way=two_way, aw_college=np.clip(np.nan_to_num(awc), 0, 2) * early,
                aw_nfl=np.clip(np.nan_to_num(awn), 0, 3), prone=np.nan_to_num(col(R, "e_x_inj_rate_2y")),
                ir=np.isin(inj, ["IR", "PUP"]).astype(float), out=np.isin(inj, ["Out", "Doubtful"]).astype(float) * out_w,
                out_w=out_w,
                te=(R.pos.values == "TE").astype(float), vet_age=np.clip((np.nan_to_num(age, nan=25) - R.pos.map(VET_AGE).fillna(30).values) / 2, 0, 1),
                un=np.nan_to_num(col(R, "un_x")))
RULE_KEYS = {"r1_wr": "r1_wr", "rookie_r1": "rookie_r1", "young_elite": "young_elite", "young_upside": "young_upside", "overtaken": "overtaken", "qb_paid": "qb_paid", "te_one_off": "te_one_off", "undrafted": "undrafted", "qb_starter": "qb_starter", "qb_pedigree": "qb_pedigree", "young_starter": "young_starter", "carry": "carry", "one_game": "one_game", "boom_bust": "boom_bust", "td_dep": "td_dep", "off_field": "off_field", "summer": "summer", "old_cliff": "old_cliff", "vet_move": "vet_move", "ypc_bad": "ypc_bad", "rookie_backup": "rookie_backup", "duds": "duds", "peak_share": "peak_share", "slump": "slump", "journeyman": "journeyman", "bust": "bust", "rb_multi": "rb_multi",
             "wr_talent": "wr_talent", "pick_boom": "pick_boom", "rb_age": "rb_age", "rookie_capital": "rookie_capital", "alpha": "alpha",
             "availability": "availability", "efficiency": "efficiency", "opening": "opening", "team_q": "team_q", "new_team_burst": "new_team_burst",
             "share_talent": "share_talent", "recurring": "recurring", "steady": "steady", "pedigree": "pedigree", "elite_streak": "elite", "track": "track",
             "qb_quality": "qbq", "severe": "severe", "usage": "usage", "youth_usage": "youth_usage", "youth_role": "youth_role", "two_way": "two_way",
             "aw_college": "aw_college", "aw_nfl": "aw_nfl", "prone": "prone", "inj_ir": "ir", "inj_out": "out"}
FRESH_MAX = 200.0     # fresh_start reaches only a player whose value without it is under this

# ---- the final stage (round 4, Oliver 2026-11-09): rules on the value the rules above produce, applied after the usage
# anchor and top compression, each a log multiplier. Every one passed the noise bar on trades (FAAB_VALUE_SYSTEM.md)
# and has a football reason, written beside it.
VET_FLOOR = 40.0           # vet_floor: the floor ($) a veteran starter's value is pulled toward
VET_FLOOR_EXP = 4          # ... from his 5th NFL season
# The floor is for a starter, so it fades with the depth chart: gone at fifth from third (VET_FLOOR_CHART; Allen Lazard read $28 as the Jets' sixth
# receiver in 2025), and for a second-string quarterback from age 28.5 -> 30 (VET_FLOOR_QB2; Drew Lock $31, Gardner Minshew II $19 in 2026, Jameis Winston $46
# the week he went back to the bench). A backup who played in the last week (gone at 10 days) is filling in and keeps it: the charts lag (Andy Dalton 2022)
VET_FLOOR_CHART, VET_FLOOR_QB2 = 1.0, 1.0
VET_FLOOR_SNAPS = 0.6      # ... with 60%+ of the offensive snaps (this season or last)
VET_FLOOR_PPG = 9.0        # ... and at least this PPR per game (this season from 3 games, else last season); 0 = off
VET_FLOOR_AT = 0.5         # the gates ramp up from the line (a near miss is a waiver body: Tyler Lockett 2024, D'Onta Foreman 2023 traded for ~$2)
VET_FLOOR_POS = ("QB", "RB", "WR", "TE")
VET_FLOOR_ROLE = 4.0   # in season, this season's snaps take over by this many team games (0 = off)   # TEs too: the PPR floor keeps out a blocking TE who plays the snaps without the points
BAND_LOG = np.log([900.0, 1300.0, 2300.0, 3000.0])   # wr_band / qb_band: full from $1,300 to $2,300, fading out to $900 / $3,000
RB_BAND_LOG = np.log([25.0, 45.0, 90.0, 160.0])      # rb_band: full from $45 to $90, fading out to $25 / $160
# (Oliver's price review, 2026-12-26) 80% of the cut for body-part wear is waived for a back under 28 (all of it applies at 28.8) who played 15 games (none at
# 12) and scored 15 a game (none at 12) two seasons running: the injuries have not cost him work yet. Aaron Jones Sr. read $301 in September 2022
# off 15.2 a game with two games missed; "at least a low first". It ends in his fourth game or on injured reserve.
RB_INJ_GOOD = 0.8          # (not for a back who changed teams over the offseason: Todd Gurley, September 2020, released with a bad knee)
RB_INJ_FULL = 0.0          # (tried 2026-12-26, off) the same for any back with a full season behind him: Jaylen Warren 2025 $31 -> $40, but costs 26, c31 and c128
RB_INJ_AGE = 26.0          # rb_inj: an RB this old or older ...
RB_INJ_PPG = 19.0          # ... is spared when he has averaged this since his last week out (3+ games) ...
RB_INJ_PPG_STEP = 0.25     # ... less this per game past 3 ...
RB_INJ_PPG_MIN = 14.0      # ... down to this (Walker 2026: 14.8 over 23 games since his last absence)
RB_INJ_CUR_PPG, RB_INJ_CUR_G = 15.0, 4.5   # rb_inj: also spared by this season's PPR/g (6+ games) at this or more (0 = off)
WR_BACKUP_MIN = 100.0      # wr_backup: at least this much league spend ($) on the same-team rookie WR (Oliver: a FAAB floor)
# round 5 (Oliver 2026-11-09, his notes on the failing calls)
TGT_LEAD_LO, TGT_LEAD_HI = 50.0, 1000.0   # tgt_lead: base value range it reaches (McConkey's to Kraft's)
TGT_LEAD_LOST = True             # ... only once the lead is lost (a current leader's usage is already in his value)
CATCH_MED = {"WR": 0.64, "TE": 0.69}   # tgt_lead: median catch rate, WR/TE seasons with 50+ targets, 2018-26 game logs
TGT_LEAD_CATCH_GAP = 0.02         # ... the boost fades out this far below the median
TGT_LEAD_QB = 600.0              # ... with a team QB whose base value is this much (full; none below 75% of it; Herbert $629 on 2026-10-24)
YOUNG_BOOM_EXP = (1, 2)          # young_boom: 2nd-3rd NFL season (Sleeper's exp 1-2; Coker is a 2024 UDFA, exp 2)
YOUNG_BOOM_PPG, YOUNG_BOOM_PTS = 12.0, 30.0   # ... with this PPR/g and a game over this in his last 3 healthy games
# (fifteenth round; Khalil Herbert went $211 -> $391 overnight on November 1, 2022, when his average passed 12.0, on a 30.9-point game from September 25, and lost it all a week later)
YOUNG_BOOM_RAMP = (2.0, 4.0)     # both lines are ramps this wide (points a game, points in the big game)
YOUNG_BOOM_AGO = (2.0, 5.0)      # games he has played since the big one (e_x_recent_max_ago): in full until the first, gone by the second
YOUNG_BOOM_MAX = 450.0           # ... for a player worth under this (full under 75% of it): a star is priced by his ceiling already
RB_TOUCH_N = 3                   # rb_touch: an RB past his rookie year with fewer than this many 20+ touch games
RB_TOUCH_EXP = 2                 # ... up to this NFL season (exp)
RB_TOUCH_SNAP = 1.0              # ... with a snap share (this season once 3 games, else last) under this
TE_SLIDE_TOP = True              # te_slide: only a TE who had a top-7 season before the slide (a fall, not a slow riser)
QB_TOUGH_MIN = 2                 # qb_tough: at least this many straight seasons hurt-or-top-5 (full at 4)
YPG_THR, YPG_SPAN, YPG_MIN_V = 230.0, 40.0, 1000.0   # qb_ypg: passing yards a game under THR (full SPAN below), QBs worth $1,000+
SNAP_CAP_GAMES = 2               # snap_cap: fewer than this many career games on half the snaps -> at most his league draft price
SNAP_CAP_LAST = 0.8              # that cap, applied to the finished value: this share of the price (snap_cap_last; 0 = the old rule term)
SNAP_CAP_POS = ("QB",)          # ... at these positions (every position: trades worse, +0.005)
OUT_CLEAN_TO = 0.08   # ... fading out by 8% of games missed over two seasons, about three (it used to vanish the day the first missed game was recorded: Tyler Warren 2026-10-27)
OUT_CLEAN = 0.5                  # an Out tag on a clean record (no games missed over two seasons, has played): half its discount spared
OUT_LONG = 1.0                   # ... rising to all of it with 34+ games since his last absence (Oliver 2026-11-10, votes)
ROOKIE_LOST = -0.4               # a rookie on IR/PUP with <= 1 NFL game and 75%+ of team games missed: rookie year lost (x0.67, Oliver 2026-11-10)
SUMMER_FADE_IN = 90               # summer: rises from 0 this many days before the NFL draft to full at the draft (Oliver 2026-11-10 grid)
SUMMER_FADE_OUT = 0               # ... fading out linearly over this many days before SUMMER_END (0 = hard stop)
# SUMMER_GAMES  (Oliver 2026-12-26, Zach Ertz September 2020: up 47% overnight with no game) ending the summer cut on one day lifted every price up to 40% a week after
#               kickoff, however he had started. It now ends over his team's first games, so the season's own numbers take over as it goes. 0 = SUMMER_END's hard stop
# SUMMER_SLOW   a player scoring under his own last season gets the cut back more slowly, down to this share of the pace: a bad first week must not lift him
SUMMER_GAMES, SUMMER_SLOW = 2.5, 0.25
SUMMER_END = 7                    # ... and ends this many days after kickoff (Week 1 still counts)
SUMMER_TO_DRAFT = 0.5             # ... share of it lifted after the league draft (Oliver: a smaller post-draft impact; the Aug 2025
                                  # Conner trade $271 vs $292 at -0.7; Oliver chose 0.5)
RB_OLD_AGE, RB_OLD_MINV = 32.0, 1000.0   # rb_old_hi: RBs this old, valued at least this (fading in from 75% of it)
RB_HOLD_SNAP = (0.2, 0.4)        # rb_hold needs him to hold the job once he has played: none at the first share of the snaps, full at the second (Leonard Fournette, 13% in week 1 of 2020)
RB_HOLD_TOP = 15                 # rb_hold: last season's RB rank (total PPR) at or above this
RB_HOLD_LO, RB_HOLD_HI = 400.0, 1000.0   # ... base value range, fading over the 25% past each end (Conner $667 on 2025-08-02)
RB_HOLD_MAXV = 600.0            # ... only while his value at this stage is under this (fading from 75% of it)
COMP_YOUNG_AGE = (24.0, 28.0)   # comp_young: the share of the rookie-competition docks spared, full at or under 24, none from 28
COMP_NO_STACK = True             # the three docks for one rookie (draft_comp, r1_wr, wr_backup) as the strongest of them, not their sum
WR_ADV_BAND = (200.0, 300.0, 1500.0, 2200.0)   # wr_adv: base value band (fading in / full / fading out) it reaches
SOPH_PPG, SOPH_DROP, SOPH_SNAP, SOPH_G, SOPH_EXP = 14.0, 0.7, 0.6, 10, 2   # soph_fall: a big early season (14+ PPR/g) then seasons under 70% of it on 60%+ snaps (10+ games)
WR_ROOM_AGE, WR_ROOM_MAXAGE = 29.0, 28.0   # wr_room: the top teammate WR 29+ (full at 32) for a WR under 28 (fading out by 30)
SUMMER_OLD_AGE = 29.0            # summer_old: the summer shift's extra for players 29+ (full at 32)
CEIL_EXP = 1
SPIKE_DROP, YPC_ROLE = 1.0, 1.0
YPC_REC = 0.0
UPSIDE_ROLE = 1.0
SPIKE_ROOKIE_G = 0.001
LEAD_SPARE, RB_YOUNG_COMP = 0.0, -1.0
LEAD_SHARE, LEAD_G = 0.2, 99
ROLE_G = 1
W_FAROFF, FAR_AT, W_CALLS, FAR_OK_RISE = 0.0, 1.8, 1.0, 0.5     # the fit's far-off term (0 = off): trades past 1.8x (80% off) are penalised; W_CALLS weights the calls
RB_JOB_FLOOR = 40.0
PROVEN_FLOOR, PROVEN_PPG, PROVEN_AGE = 0.0, 10.0, 34.0
LOW_ADD, LOW_S, LOW_PPG = 0.0, 60.0, 0.0
SUMMER_MOVE = 0.0                 # share of the summer shift lifted for a player who moved teams that offseason (e_x_moved_off)
SUMMER_LOW, SUMMER_LOW_V = 0.0, (40.0, 150.0)
DC2_FLOOR, DC2_IMPL = 0.0, 26.0     # depth chart: an RB listed second on a top offense (implied points) is worth at least this (the handcuff)
DC1_FLOOR, DC1_WIN, DC1_G = 50.0, 0.65, 6   # depth chart: a starter on a contender (win % so far, 6+ team games) is worth at least this
# (Oliver 2026-11-23: "the fade on bad aging RBs is too strong. White, Dowdle, Aaron Jones ... should be worth a solid
# fourth") an RB 27+ who still holds a share of a backfield this season (4+ games, 40%+ of the snaps, 8+ PPR/g, not on
# IR/PUP) is a weekly flex play a contender pays a late pick for: the age / injury / replacement-line docks cannot take
# him under VET_RB_FLOOR dollars (a solid 4th: $30 at 8 PPR/g, VET_RB_STEP more per PPR/g, VET_RB_CAP at most)
VET_RB_FLOOR, VET_RB_AGE, VET_RB_G, VET_RB_SNAP, VET_RB_PPG, VET_RB_STEP, VET_RB_CAP = 30.0, 27.0, 4, 0.40, 8.0, 2.5, 50.0   # cap 40 -> 50 (Oliver 2026-11-24, Rhamondre Stevenson higher)
VET_RB_SINCE = 1.0   # 1 = the floor reads the better of this season's PPR/g and since his last missed week (Oliver 2026-11-24)
# ... and a back who was a real lead in one of the last two seasons (15%+ of his team's expected points; Oliver: not
# D'Onta Foreman 2023 / Devin Singletary 2024, 14.4% / 14.7% at best, whom the league traded for nothing)
VET_RB_PEAK = 0.15
# (Oliver 2026-11-23, Courtland Sutton "worth a fourth: past heights and ascendent offense combo") a WR / TE under 34 who
# finished top-16 at his position in the last 4 seasons, is on a contender now (65%+ wins, 6+ team games), is in his
# team's top 3 at the position, scores 5+ PPR/g and is healthy: a proven starter on a winning offense is worth at least
# PEAK_WIN_FLOOR (a 4th)
# (Oliver 2026-12-10, Josh Downs $37 in May 2026 "too low") a young WR with a proven starter season in the last two
# (YP_PPG+ PPR/g over 8+ games), a full healthy last season (YP_G+ games), on his team's depth chart top 3 (or no chart
# out) and healthy: one down year does not make him a waiver body; the league trades for that two-year line. Floor
# YP_FLOOR dollars at YP_PPG, YP_STEP more per PPR/g, YP_CAP at most; this season's form (4+ games) under YP_CUR fades it
YP_FLOOR, YP_AGE, YP_PPG, YP_G, YP_STEP, YP_CAP, YP_CUR = 60.0, 26.0, 12.0, 12, 30.0, 180.0, 7.0
PEAK_WIN_FLOOR, PEAK_WIN_RANK, PEAK_WIN_WIN, PEAK_WIN_AGE, PEAK_WIN_PPG = 32.0, 16, 0.65, 34.0, 5.0
# (Oliver 2026-11-23, Seth McGowan "won the RB2 role ... a boost to guys who have claimed the number two position behind an
# aging back against competition (he beat out Giddens)") a rookie / 2nd-year RB under 27 who is second on his team's depth
# chart after passing the teammate who held the job (e_x_dc_won2), behind a lead back 27+, 4+ team games in, not on
# IR/PUP: the next man up for an aging starter, worth at least HEIR_FLOOR (a solid 3rd)
HEIR_FLOOR, HEIR_EXP, HEIR_LEAD_AGE = 93.0, 1, 27.0
# (Oliver 2026-11-23, Devaughn Vele "decent with Tyson out, and Tyson and Olave both have extensive injury problems") a WR
# second or third on the chart, scoring 9+ PPR/g on 80%+ of the snaps over 6+ games this season, healthy, with a WR
# ahead of him on the same chart who was hurt in 2+ body parts in 3 years: a producing fill-in behind a fragile starter
# plays real games every season, worth at least INJ_AHEAD_FLOOR (a 4th)
INJ_AHEAD_FLOOR, INJ_AHEAD_PARTS, INJ_AHEAD_PPG, INJ_AHEAD_SNAP = 32.0, 2.0, 9.0, 0.80
PAID_UP, PAID_CAP, PAID_BAND = 0.0, (0.07, 0.12), (-2.0, -1.0, 400.0, 800.0)   # a non-QB the NFL just paid a big veteran deal (APY share of the cap), until he plays
TEAM_NOW_ROOKIE = False
COACH_EASE = 0.0                  # share of the negative team-quality docks lifted in the offseason when his team has a new head coach
TEAM_NOW = True                   # team quality (last season) from the team he is on at the date (load_inputs)
QB_BENCH = -1.0                   # depth chart: a QB who was his team's starter on the charts 3-8 weeks ago and is not now (log, lower only)
BENCH_FULL = (0.94, 1.0)          # (fifty-fifth round) from January to March this cut does not count for one who started every game of the season (the share of them it goes from and is gone at): he was not benched, he was hurt in
                                  # the playoffs or the chart was cleared (Bo Nix, January 19, 2026, broken ankle, third on the chart: $1,532 to $852)
DC2_RB, DC2_BAND = 0.0, (-2.0, -1.0, 150.0, 300.0)   # depth chart: an RB listed second on his team's chart (the handcuff), base band
DC1_UP, DC1_POS, DC1_BAND = 0.0, ("WR", "RB", "TE"), (-2.0, -1.0, 60.0, 150.0)   # depth chart: listed first at his position
OUT_ROOKIE = 1.0
OUT_RB1, OUT_RB1_PPG, OUT_RB1_AGE = 0.75, (10.0, 13.0), (28.0, 26.0)   # young RB1 Out-dock relief (0 = off)
# far-off #3 (Fuller 2020, "consistent week-to-week production"): a missed-games dock fades (AVAIL_NOW = how much) for a
# player who has played every team game this season (AVAIL_NOW_G+ games) at AVAIL_NOW_PPG+ PPR/g: he is healthy and producing now
AVAIL_NOW, AVAIL_NOW_G, AVAIL_NOW_PPG, AVAIL_NOW_POS = 1.0, 3, 14.0, ("WR",)
AVAIL_NOW_BAND = (-2.0, -1.0, 1e9, 2e9)
LONG_OUT = 1.0
# (Oliver 2026-11-23, Roman Wilson: "6 targets every healthy game this year ... probably worth a low 3/high 4") a young
# WR who has earned a steady target role this season (4+ games, 7+ expected PPR/g, 12%+ of the team's targets, 40%+ of
# the snaps), missed 3+ of the team's games and is healthy now: the missed games, not the role, sank his value, and a
# team pays a late 3rd for that role back on the field: worth at least TGT_FLOOR dollars (0 = off)
TGT_FLOOR, TGT_ROLE_AGE, TGT_ROLE_G, TGT_ROLE_XFP, TGT_ROLE_SH, TGT_ROLE_SNAP, TGT_ROLE_MISS = 57.0, 26.0, 4, 7.0, 0.12, 0.40, 3   # ... back from 3+ missed games
# far-off #3 (Aiyuk 2020: "rookie, target competition"): a rookie's breakout bonus is a few games' sample; it is capped at
# SPIKE_ROOKIE_CAP (a multiplier; 99 = off) while he has under SPIKE_ROOKIE_CAP_G games
SPIKE_ROOKIE_CAP, SPIKE_ROOKIE_CAP_G = 1.6, 6
# far-off #3 (Fuller 2020, "consistent week-to-week production boost in that range"): a low-base WR scoring like a starter
# two seasons running (PROD_L0+ PPR/g last season, PROD_CUR+ over PROD_G+ games this one) is raised (PROD_LO, a log term)
PROD_LO, PROD_L0, PROD_CUR, PROD_G, PROD_POS = 0.4, 12.0, 14.0, 4, ("WR",)
PROD_BAND = (40.0, 80.0, 200.0, 300.0)
# far-off #5 (Brooks 2024-12-09, "bigger cut for injury severity": he left his last game after 1 touch with a re-torn ACL;
# no injury tag yet): a skill player with no tag whose last game's touches + targets fell under EXIT_R of his recent
# average (an early exit or a benching) takes EXIT (a log term) until he plays again
EXIT, EXIT_R = -0.25, 0.25      # was -1.25 (x0.29): no single rule should cut a price that far; -0.8 is x0.45 (Drake London Nov 2024)
# the exit is news only until the next one: practice reports start about three days after a game and the last comes on the
# fifth, so by then he is tagged (Out / IR price it) or he is fine. Without the fade it stayed until his next game (CeeDee
# Lamb, rested in week 18 of 2025: $3,019 -> $1,000 for 44 days) and came back when an Out tag cleared (2026-12-23).
# (2026-12-26, Oliver's price review: Austin Ekeler $2,365 -> $1,300 with a pulled hamstring, "over $1,000 every day"; Josh Jacobs
# about $1,084 -> $800; Travis Etienne Jr. $1,104 -> $436, "should be $900-1,100") a man who left hurt is a week or a few to miss, not
# half his worth: EXIT -0.8 -> -0.25 (x0.78). It holds until his next game is known or the injury report takes over (day 8 -> 12; at
# 5 days he read healthy for three days and was then cut a second time), and he must also have been off the field: his
# share of the snaps in that game under EXIT_SNAP of his recent games' (none at the first number, full at the second).
# T.J. Hockenson, 84% of the snaps and 2 targets in week 3 of 2021, went $537 -> $201 as if he had been carried off.
EXIT_OLD = 2.4     # times the left-hurt cut for a back of 28.5 or older (none more at 27): his next injury is more often the long one (Josh Jacobs 2026-11-09)
EXIT_SNAP = (0.8, 0.55)
# EXIT_YOUNG (twelfth round of the price review) the share of the left-hurt cut that stays for a young starter (10 points a game none, 12 full; backs to 24, receivers and tight ends to 26,
#                gone at the second age): a week or two out hardly touches a price that is mostly later seasons (Travis Etienne Jr., Antonio Gibson, Amon-Ra St. Brown, Nico Collins)
EXIT_YOUNG, EXIT_YOUNG_AGE = 0.2, {"RB": (24.0, 25.4), "WR": (26.0, 27.5)}
EXIT_DAYS = (8.0, 12.0)     # days since the game was known: full until, gone by. Missing = full (rows built before the input)
EXIT_RAMP = 0.05           # EXIT_R's own ramp: full at EXIT_R - this, none at EXIT_R + this
EXIT_AS_OUT = False      # True: exit_early docked like an Out tag (costs the Brooks 2024-12-09 trade)
# far-off #7 / #24 (Dobbins: "run-first offense, no competition"): a young RB's missed-games dock fades (RUN_AVAIL = how
# much) when the carries are his once healthy: a run-first team (team_run 0.25 none -> 0.30 full) whose other RBs are older (28+)
RUN_AVAIL = 1.0
# far-off #9 (Mike Davis 2020-10-01, "huge carries, cuff"): a cheap RB whose share of his team's expected points this
# season (3+ games) is well above last season's (+XFP_JUMP_LO none, +XFP_JUMP_HI full) has the job now: raised (XFP_JUMP)
XFP_JUMP, XFP_JUMP_LO, XFP_JUMP_HI, XFP_JUMP_BAND = 3.0, 0.08, 0.18, (-2.0, -1.0, 60.0, 120.0)
# Oliver (round 6, #57 Herbert): "an activated cuff should be a short term boost, esp pre-playing". When his team's lead
# RB has just missed a game or left one early (e_x_cuff_act = games in a row, 1 = just went down) the RB who was second
# going in is raised by CUFF_ACT (log), fading over CUFF_FADE games as the injury shows in his own usage, at a base
# under CUFF_BAND's top. Does not stack on xfp_jump / rb_role (the larger counts).
RQB_OFF = True
RQB_WR, RQB_PICK, RQB_SH, RQB_BAND = 2.0, 12, 0.2, (-2.0, -1.0, 300.0, 600.0)   # (trial) top target of a top-12 rookie QB
# (2026-12-24, column c46) The boost used to end on September 2 with nothing new known: Terry McLaurin, Jayden Daniels' top
# target, went $840 -> $140 overnight in 2024 and then had 15.5 points a game. A top-two pick starts at once, so his top target
# keeps the boost into the season, fading over RQB_FADE team games as the target's own season takes over. A later pick often
# sits first (Tua Tagovailoa 2020, Michael Penix Jr. 2024): none of it from pick RQB_STARTS[1] on (Oliver: too high for Michael
# Pittman Jr. 2023, behind the #4 pick).
RQB_FROM = 8      # (fifty-third round) the fade takes over from August, while the offseason's share runs out; from September it left a hole of a week (Calvin Ridley, August 25 to September 1, 2025, $223, $52, $216)
RQB_FADE, RQB_STARTS = 4.0, (2, 4)
# (#57 Herbert, #19 "cuff premium"): a young RB behind one lead back (that back holds CUFF_PREM_COMP+ of the other RBs'
# share) with a role of his own this season (CUFF_PREM_SH+ of the team's expected points): one injury from the job
CUFF_PREM, CUFF_PREM_COMP, CUFF_PREM_SH, CUFF_PREM_AGE, CUFF_PREM_BAND = 1.0, 0.65, 0.10, 26.0, (-2.0, -1.0, 80.0, 160.0)
# Oliver (round 6, #28 / #35, "a real phenomenon", kept although it costs trades overall): the league pays a small
# premium for Giants players: an NYG player (his NFL team on the date, e_x_nyg) is raised by NYG_UP (log) in NYG_BAND
NYG_UP, NYG_BAND = 0.2231, (-2.0, -1.0, 300.0, 600.0)
AVAIL_UP_XFP, AVAIL_UP_POS, AVAIL_UP_V = (10.0, 13.0), ("WR", "TE"), 100.0
VAC_SPARE = 0.0
SUSP_EASE = 1.0
NOT_BACK, NOT_BACK_G = -0.3, 14
NOT_BACK_IR = 1.0     # (Oliver 2026-12-10, T.J. Hockenson summer 2024 "insane") a player whose team had him on IR / PUP at its last
                      # regular-season game (or on PUP at cutdown) is not back either, however many games he played before it
POST_IR = 1.0         # ... nor is a player hurt in the playoffs (e_x_post_ir): Zach Charbonnet's torn ACL and Bo Nix's broken ankle in January 2026 read as healthy
                      # (2026-12-31, all-targets thread) the cut waited for "no games this season", which only comes true when the numbers roll over in February, and the limit on
                      # moves without news then let it in at 1.1% a day: Zach Charbonnet stood at $428 four days after the injury. It now counts, and is news, from the Monday after the game
POST_IR_QB = 0.5      # half for a passer
NOT_BACK_NOUP = 1.0   # ... and a clean-record raise (avail_up) does not apply while he is not back
NOT_BACK_PUP = -0.3   # on PUP at cutdown (2 weeks before kickoff to week 1): he misses at least the first four games
NOT_BACK_SKIP = ("Out", "Doubtful", "Questionable")
CONTRACT_SUSP, CONTRACT_SUSP_G = 0.3, 3.0    # final-year RB/WR/TE suspended this season (log dock), full at this many games
CONTRACT_SIT, CONTRACT_SIT_MID, CONTRACT_SIT_AGE, CONTRACT_SIT_BAND = 0.0, 22.5, 30.0, (-2.0, -1.0, 400.0, 800.0)
DOCK_CAP, DOCK_KEEP, DOCK_POS = -99.0, ("summer",), ("QB", "RB", "WR", "TE")
SPIKE_DAY3, SPIKE_DAY3_PICK = 0.5, 100
# CUFF_OUT  (2026-12-26) a backup who is out himself cannot take the open job that week: he keeps this much less of the lift (Tank Bigsby, October 2026)
# (Oliver's price review, 2026-12-26) The next man up whose own snaps fell in the starter's first missed game has been passed for the work: up to
# 60% of the lift goes as his snaps in the last game drop from 95% to 78% of his usual. Joshua Kelley read $147 in October 2020 after Justin
# Jackson out-carried him, 15 to 11, in the first game without Austin Ekeler.
CUFF_PASSED = 0.6
CUFF_OUT = 0.4
CUFF_ACT, CUFF_FADE, CUFF_BAND = 2.0, (1.0, 2.0, 4.0), (-2.0, -1.0, 150.0, 300.0)
CUFF_SHORT = 1.0
# CUFF_FIRST  (Oliver's price review, 2026-12-26) half of that cut is waived from the game the starter left hurt until his first missed game: nobody knows yet how long he is
# out or who takes the work, and that is when the league pays for the next man up (Joshua Kelley, October 2020: "the third range right after Austin Ekeler's injury", $22)
CUFF_FIRST = 0.5
CUFF_BAD_PPG = 10.0   # lead back's PPR/g under which the short-absence cut eases (0 = off)
CUFF_BAD_YPC, CUFF_BAD_EFF = 4.0, 0.9   # ... and his yards a carry / actual over expected PPR under which it eases
RET_BAD, RET_G = 0.5, 3   # dock for a bad return from injury (log), over the first RET_G games back (0 = off)
# round 7 (Oliver 2026-11-24; 0 = off):
ROOKIE_LOST_R1 = 0.2             # share of rookie_lost itself eased for that first-round pick (0 = off; option on Oliver's 2026-12-12 card)
# LOST_BUILD (days after kickoff, 0 at the first, full at the second): the cut for a lost rookie year builds as the weeks are lost. It landed whole on the Tuesday after week 1, although
# everybody knew since camp that he would miss it and that day taught nobody anything: Jonathon Brooks went from $384 to $176, Jordyn Tyson from $1,189 to $721, Travis Etienne Jr.
# from $928 to $506 overnight. Every injury dock (IR_DOCKS) of a rookie who has not played builds with it. None = the old step. Full for a pick up to LOST_PICK[0], none from LOST_PICK[1]: a team
# holds the job for an early pick, a late one has none to come back to.
LOST_BUILD, LOST_PICK = (4.0, 46.0), (36.0, 64.0)
ROOKIE_LOST_ONLY, ROOKIE_LOST_PICK = 1.0, 32   # (proposed 2026-12-11 for the O-Score must, Travis Etienne 2021; needs Oliver's OK)
# a first-round NFL pick (pick <= ROOKIE_LOST_PICK) whose rookie year is lost on IR/PUP (the rookie_lost test): rookie_lost
# (x0.67, Oliver 2026-11-10) is the price of that lost year, so this share of the other IR docks (inj_ir, availability,
# severe, not_back, replacement line), which charge for the same season (IR_EASE's reasoning), is lifted; his team's
# first-round investment keeps the job waiting. Later picks (Eli Stowers, pick 54: "below $142") keep the full stack (0 = off)
IR_EASE, IR_CONTRACT, IR_ROLE_SNAP = 0.5, 0.25, 0.5   # on IR with a proven role: share of the injury docks lifted (+ more with 2+ contract years left)
RB_PASS_YPC, RB_PASS_RUN, RB_PASS_YPC_LO = 0.1, 0.18, 4.5   # round 7 middle tier (0 = off)
VOL_EXP = 4   # VOL_SPIKE: a veteran (4+ seasons) with 5+ duds in 2 seasons: the volatility is established
AW_NFL_AGES = {"TE": (32.5, 35.0, 0.8)}      # the same fade for a tight end: Travis Kelce Feb 2025, 35, was 2.8x for his All-Pro years
AW_NFL_OLD = 0.6                   # (Oliver 2026-12-24, Derrick Henry July 2025 at 31.5: "that's high. Maybe 1500?", he read $2,024) share of a back's All-Pro bonus gone by 31.5 (from 30)
AW_NFL_YR = 0.7                    # (Oliver 2026-12-24) the college-award bonus after an ordinary NFL season (see apply_rules): Travis Hunter $1,525 in February 2026
VOL_SPIKE, VOL_CV, TE_INCONS, TE_VOL, WR_LAPPED, AW_SNAP, CUFF_SMALL, WR_SHOWN = 0.75, 0.5, 0.4, 0.0, 0.5, 0.3, 0.3, 0.5
# round 7 middle tier, part 2 (Oliver 2026-11-24; 0 = off)
TWO_BAD, WR_TOP_TGT, QB_LOST, YU_DC, MID_TRADE = 0.5, 1.0, 1.0, 1.0, 1.0
TWO_BAD_DOCK, WR_TOP_TGT_UP = 0.5, 0.2
WR_TOP_IMPL = 21.0   # implied team points under this = a bottom-third offense (2026-11-24 board: 33rd pct 20.99)   # extra log dock / raise for the same narrow sets (Oliver 2026-11-24: bigger effects for the narrower WR sets)
OLD_CAP, OLD_CAP_AGE = 90.0, 36.0          # a non-QB this old is worth at most OLD_CAP ($; 0 = off)
PAID_FADE = (4.0, 12.0)                     # ... which stop counting between these many games of this season: Daniel Jones held $100 through eleven games at 8 points a game (2026)
PAID_LAST = 10.0                            # games of last season's scoring blended into QB_PAID's test: Derek Carr was $14 after three weak games of 2023
QB_PAID_FLOOR = 300.0                      # a starting QB (1st on the chart) with 2+ contract years left, under 34: at least this ($)
QB_YOUNG_FLOOR = 75.0                     # a young (under 26) first-round QB, 1st on the chart, 12+ games over 2 seasons: at least this ($)
SCRATCH, SCRATCH_N = 0.4, 3.0              # healthy-scratch dock (log), full at this many scratches this season
# (Oliver 2026-12-10, Nicholas Singleton "increase the healthy scratch cut") a player his team keeps leaving out week after
# week: SCRATCH_MORE more (log), ramping in from SCRATCH_N to SCRATCH_MORE_N scratches this season
SCRATCH_MORE, SCRATCH_MORE_N = 0.4, 8.0
WR_ROLE_XFP = 11.0                         # ... with 11+ expected PPR/g (his targets' worth; Tucker 2025 had 9.6, Jalen Coker 12.6)
WR_ROLE_FLOOR = 140.0                      # a WR under 26 with a starter's role (70%+ snaps, 18%+ targets, 10+ PPR/g over 8+ games): at least this ($)
TE_R1_BOOM, TE_R1_PICK, TE_R1_PTS = 0.15, 10, 35.0   # top-10 pick TE with a 35+ PPR game in the last 2 seasons + this one: raise (log)
RB_PROD_FLOOR, RB_PROD_PPG = 350.0, 15.0
RB_PROD_OLD, RB_PROD_OLD_AGE = 0.7, 29.0   # the floor fades for an RB this old as his team's season goes on (x(1 - RB_PROD_OLD * games/17))   # a healthy lead RB under 30 scoring RB_PROD_PPG+ PPR/g over 8+ games this season: at least this ($)
MID_TRADE_FLOOR = 90.0                   # a WR traded in season to a 65%+ contender (MID_TRADE gate): at least this ($)
ROOKIE_SMALL_CAP, ROOKIE_SMALL_G = 1.0, 4   # 1 = a rookie with this few NFL games, 4+ team games into the season, is worth at most the next class's 1.01
DC1_TE_FLOOR = 25.0                      # DC1_FLOOR for a TE (Oliver: a replacement TE is a low 4th at best)
HEIR_SHOWN = 1.0                         # 1 = HEIR_FLOOR needs something shown (20%+ snaps or 4+ PPR/g, 3+ games)
IR_POS = ("RB", "WR", "TE")   # positions the IR relief reaches
IR_QB = 1.0                   # 1 = QBs too (Oliver 2026-11-24, Lamar Jackson > Drake Maye)
QB_PRE_BAD, QB_PRE_R, QB_PRE_SPAN = 1.25, 0.87, 0.04   # dock (log) on a hurt QB whose pre-injury PPR/g ran under QB_PRE_R of last season's (0 = off)
IR_DOCKS = ("inj_ir", "availability", "severe", "not_back", "rookie_lost", "replacement line")   # the replacement line reads the injury-shortened season
# (2026-12-24, columns c57 and c58, before a player's 3rd game of the season)
#   TWO_WAY_DEEP  a two-way player fourth or lower on the receiver chart (none at second) plays mostly defense: -50% (Travis Hunter $913 in July 2026)
#   SOPH_IDLE     a back, receiver or tight end entering his second year, not a first-round pick, who barely played as a rookie (under 20% of the snaps, none at
#                 35%, or for a receiver under 8% of the targets, none at 11%) and scored little: -50%, full from $200 (none at $60). SOPH_UP: and no young-upside
#                 lift (it reached x2.4: Trey Sermon 2022, Jonathon Brooks 2025, Kaleb Johnson 2026)
TWO_WAY_DEEP, SOPH_IDLE, SOPH_UP = 0.5, 0.5, 1.0
# (readiness loop, 2026-12-24, on Oliver's "KTC roughly right for all of those": Josh Downs, Isiah Pacheco, Sam LaPorta, Travis Etienne Jr.) Offseason and
# the first three games only, every edge ramps:
#   THIRD_IDLE  a third-year player whose second year failed: -40%. A back on under 20% of the snaps (none at 35%) who scored little; a receiver under .95 yards a
#               route (none at 1.3) and 13% of the targets (none at 17%)
#   THIRD_UP    the same back also loses the lift for young players (young_upside, up to 2.4x): by his third year not playing is an answer, not a promise. Not one
#               who has finished as a top-36 back (none of it at 60th or worse) or is on half the snaps now (none lost). Also a third-year quarterback traded away
#               after five games or fewer (none at nine). Trey Sermon 2023 $21 to $9, Trey Lance 2023 $48 to $24
#   SPIKE_OFF   the most the big-weeks lift gives a third-year player picked after 75 (none before 45): one breakout year from a later pick is less sure to
#               repeat than a first-rounder's. Josh Downs June 2025, Isiah Pacheco Aug 2024
#   TE_SLIDE    a tight end whose scoring fell below 78% of a 12+ point year (none at 88%, or from 9 points), to under 12 (none at 13.5): -40%, and no summer lift
#               (TE:off). Sam LaPorta 2025. Not a top-15 pick
#   TE_OFF_HI   the summer lift TE:off was sized on cheap tight ends: it fades from $600 to gone at $1,200, half for a top-five pick in his second year. TE_OFF_ROOK: rookies too,
#               unless picked in the top five (full from pick 13): Brock Bowers 2024, Dalton Kincaid 2023; Kyle Pitts Sr. 2021 was priced right
#               With it, proven stars read 1.5 to 6 times the worth of their KTC rank in June and July (George Kittle, Travis Kelce 2023)
#   SPIKE_SHARE a back who shares his job (under 48% of the snaps last season, none at 51.5%) and whose price is not yet high (none of it at a base of $600) keeps less and less
#               of the big-weeks lift as the offseason goes on (a backup with a base under $140 is worth his next chance, not last year, and keeps it): two big games last fall say little about next year when somebody else has half the work. From February
#               to June, and back out over the first three games of the new season, at once if they are good. Not the year after a lost season (Javonte Williams 2024). Ronald Jones August 2021 (Oliver: $826 is "a big red flag")
SPIKE_SHARE, SPIKE_SHARE_SNAP, SPIKE_SHARE_V, SPIKE_SHARE_LOW = 0.7, (0.515, 0.48), (600.0, 350.0), (140.0, 185.0)
#   SPIKE_SECOND share of the big-weeks lift a second back loses who is past his third season (none in it), under 54% of the snaps (none at 62%) and scored under 5 a game the year
#               before (none at 8): by then teams have seen what he is, and his big weeks last as long as the starter lets them (Kenny Gainwell December 2025 $185, Oliver: "at his
#               peak around $100, and that is a peak"). It holds until his next season starts
SPIKE_SECOND = 0.9
#   THIRD_LATE  the lift for young players also goes for a third-year back who went undrafted or in round five and later (full from pick 160, none at 130) and has only
#               ever been a spare: 30 to 42% of the snaps last season (none under 20%, he has not had his chance yet, or at 50%), under 6.5 points a game (none at 8), never a top-50 back (none at 42nd). All
#               season, unless he now starts, plays half the snaps or scores 10 a game. Nobody spent anything on him and two years have shown no more (Gus
#               Edwards September 2020, $41 and $60, Oliver: "under $10 that September")
THIRD_LATE, THIRD_LATE_PICK = 1.0, (130.0, 160.0)
THIRD_UP = 1.0
THIRD_IDLE, SPIKE_OFF = 0.4, 0.3
TE_SLIDE, TE_OFF_HI, TE_OFF_ROOK = 0.4, 1.0, 1.0
#   TE_PGY_HI   the same fade ($600 to $1,200, three quarters of it) for the winter lift TE:pgy_pre: Dalton Kincaid, Kyle Pitts Sr. and Tyler Warren after their rookie years
#   TWO_WAY_IR  the two-way receiver's backup dock (TWO_WAY_DEEP) also applies on IR from late November: his season is over. Travis Hunter 2025, $1,356 on Dec 26
TE_PGY_HI, TWO_WAY_IR = 0.75, 1.0
RET_GOOD, RET_GOOD_G, RET_GOOD_PPG = 0.6, 3, 9.0     # back from a long absence (under 4 games last season) and scoring: availability dock lifted
QB_DC1 = 0.3                                         # a healthy QB first on the depth chart (named starter): availability dock lifted
WR_BAD, WR_BAD_PPG, WR_BAD_L0 = 1.5, 6.0, 7.0        # a WR/TE in his 3rd+ year, deep on the depth chart, no snaps, scoring under these (log dock)
JOB_DC = 2                                           # xfp_jump / RB_JOB_FLOOR need the depth chart rank at or under this (9 = off)
CUFF_PROVEN_FLOOR, CUFF_PROVEN_RANK, CUFF_PROVEN_AGE, CUFF_PROVEN_LEAD = 60.0, 24, 29.0, 1000.0   # a proven starter (top-24 finish in 4 seasons) now a team's RB2/3: at least this ($)
ROOKIE_UP = 0.6   # log raise for the rookie who outplays a same-team, same-position rookie drafted ahead of him
ROOKIE_OUT = 0.5   # log dock for a rookie outplayed by a same-team, same-position rookie (0 = off)
# far-off #14 / #16 / #20 / #48 / #51 (Pacheco to Detroit, Samuel to Buffalo, Gallup, JSN after DK, Palmer 2024): in the
# offseason, a player whose upcoming team lost players at his position holding a share of its expected points (net of
# other newcomers', e_x_vacated) has a role opening: raised (VAC_UP, a log term; VAC_LO none, VAC_HI full) in VAC_BAND
VAC_UP, VAC_LO, VAC_HI, VAC_BAND = 1.0, 0.05, 0.2, (-2.0, -1.0, 300.0, 500.0)
VAC_STACK = 1.0
VAC_WR_RANK = (24, 0.0)   # (best position rank, weight of vac_up for a WR/TE never that good; 1 = off)
VAC_POS = (1.0, 1.0, 1.0)   # vac_up weight for RB, WR, TE (Oliver 2026-11-23: test RB-only / half for WRs)
VAC_LESS = False   # vac_up only when his own share of his team's expected points last season is under the share that left
VAC_IMPL = (18.0, 22.0)  # vac_up fades in with his team's implied points last season (none at [0], full from [1]; (0, 1) = always full)
# far-off #14 (Oliver 2026-11-22, Pacheco to Detroit: "removing some docks from RBs in a range under a certain age when
# they switch teams"): an RB under MOVE_AGE who changed teams this offseason (or is new and has under 4 games there),
# at a base under MOVE_V (fading out at 1.5x), has his old-role docks eased by MOVE_EASE (0..1): bad YPC, duds, wear
# (rb_inj) and missed games, which were read behind his old line, in his old committee
MOVE_PROVEN, MOVE_PROVEN_AGE, MOVE_PROVEN_RANK = 0.17, 28.0, 15   # log boost on top of MOVE_EASE (Oliver: Pacheco)
REPL_TOP_RANK = 3
REPL_TOP2 = 0.0    # share of the replacement-line dock lifted for a former top-REPL_TOP_RANK PPR finisher at his position (NFL, last 4 seasons; Oliver)
MOVE_IMPL = 24.0   # ... and a new team scoring at least this many implied points a game last season (0 = any)
MOVE_VAC = 0.1     # MOVE_EASE only for a move into a vacated role (e_x_vacated at least this; -99 = any move)
MOVE_FIRST = False   # first NFL team switch only (Oliver): needs e_x_n_teams (scratch-only; tested 11-22: same result, every case was a first switch)
MOVE_EASE, MOVE_AGE, MOVE_V, MOVE_DOCKS = 1.0, 28.0, 200.0, ("ypc_bad", "rb_duds", "rb_inj", "availability", "replacement line", "share_talent", "usage")
OUT_STAR, OUT_STAR_PPG, OUT_STAR_POS = 0.5, 18.0, ("RB",)
VAC_OWN = 0.06    # ... for a player who had a role last season (his share of his team's expected points) or missed it (under 8 games)
# (2026-12-26, Oliver's price review) -1.2 over $1,000 -> $1,500 left a $1,500 back below a $1,000 one, and it deepened after every big game
# (De'Von Achane November 2023, Kenneth Walker III $1,946 -> $734 after 28.7 points). At -0.35 the cut grows slower than the price under it.
TD_SPIKE, TD_SPIKE_SNAP, TD_SPIKE_V = -0.35, 0.55, (1000.0, 1500.0)
JOB_POOR = (-2.0, -6.0)     # points a game over (under) expected: xfp_jump and rb_role in full, none
RUN_UP = 0.0
RUN_UP_BAND = (-2.0, -1.0, 250.0, 400.0)   # rb_run_team: a young RB (under 27) at a base under $250
# (Oliver 2026-12-24, limiting what one rule can cut) RB_YOUNG_LEAD: rb_young_comp took 59% off Kenneth Walker III in summer 2025 while he was still the lead
# back; it lifts at 55% -> 63% of the snaps and 13 -> 15 points a game last season. CUFF_THIRD: the proven-handcuff floor needs more than a third back's
# role (30% -> 20% of the snaps): Dameon Pierce went $5, $33, $6 in August 2025.
RB_YOUNG_LEAD, CUFF_THIRD = 1.0, 1.0
# RB_YOUNG_HIRED  (Oliver 2026-12-26, call: Derrick Henry over Najee Harris, August 2024) nor is a back losing his job to young teammates when his new team just paid
#                 him (1.5% -> 2.7% of the cap) to fill a role that had opened (5% -> 15% of its expected points): they are the ones he was hired over
RB_YOUNG_HIRED = 1.0
RB_YOUNG_G = 1   # rb_young_comp before this many games this season (the offseason read; in-season his own games say)
SPIKE_ROOKIE_COMP = 0.6   # ... when young teammates (under 28) hold 60%+ of the position's share (Kittle, Deebo)
UPSIDE_BAND = (200.0, 300.0, 1e9, 2e9)   # ... at a base of $300+ (a priced-in prospect; a cheap backup's upside is the bet)
ROLE_BAND = (-2.0, -1.0, 100.0, 150.0)   # rb_role base band
SPIKE_DROP_EXP, SPIKE_DROP_BAND = 2, (-2.0, -1.0, 1e9, 2e9)
ROLE_LO = 0.0   # rb_role: -1 = a lost job lowers too, 0 = only a won job raises
CEIL_POS = ("RB", "WR", "TE")
CEIL_VET_EXP = 5   # ceiling_lo skips a WR past this many seasons (a vet's ceiling is known and priced)
PEAK_AGE = 24.5
PEAK_SEASONS = 2
PEAK_BAND = (2500.0, 2900.0)
QB_PROOF_N = 6
QB_SPARE = 1.0
COMP_POS, COMP_BAND = ("WR",), (560.0, 580.0, 760.0, 780.0)   # comp_young's reach
QB_START_ADD, QB_START_SNAP, QB_START_PPG, QB_START_FLOOR = 0.0, 0.9, 13.0, 60.0   # Penix floor: a 3rd ($60); 10 PPG (Oliver) floors Mills / O'Connell / Cousins, whom the league traded for less
FLOP_PPG = 10.0   # flop_r1: under 10 PPR a game (6 = full)
# round 6 (Oliver 2026-11-22, Ridley 2023: "formerly great players with a resurgence get a bigger spike"): the spike's
# age fade starts SPIKE_PROVEN years later for a player with a 15+ PPR/g season in the last four
SPIKE_PROVEN = 0.0
BOOM_RATE, BOOM_V, BOOM_POS = (0.3, 0.15), (500.0, 550.0, 850.0, 950.0), ("RB",)   # boom_rate_lo: RB, base $550-850 (Chase Brown; Jacobs at $1,006 is outside)
RUN_LO = (0.17, 0.21)
RUN_BAND = (500.0, 550.0, 850.0, 950.0)   # rb_pass_team's base band
RUN_BOOM = 0.3   # rb_pass_team only for an RB whose 20+ game rate is under this (9 = every RB)
# (2026-12-27) Over The Cap gives an extension its new years only, and we counted them from the day it was signed: Cooper Kupp (signed through 2026) and George Kittle (through 2025)
# entered their "final year" in March 2024. e_x_deal_left has the true end (DEAL_LEFT). Once the years counted from the signing are gone the guarantees mostly are too, and the
# team can walk away (Kupp was cut in March 2025), so an aging player still takes CONTRACT_SOFT of the final-year cut. Without any, A.J. Brown and Derrick Henry fail their calls
CONTRACT_SOFT, DEAL_LEFT = 0.8, True
# (Oliver 2026-12-25, offseason fade-outs) the final contract year is a risk that comes closer as that season is played: contract_old grows over his
# team's first CONTRACT_GAMES games instead of landing between February and April. 0 = at once.
CONTRACT_GAMES = 0.0
# CONTRACT_OUT (2026-12-26): the deal's last year ends on March 1 in our inputs, and the cut for it ended overnight (Terry McLaurin, 2025: $397 to $586). It fades from the end of
# the season to March 1 instead: the year he could have been let go in is over
CONTRACT_OUT = 1.0
CONTRACT_AGE = 28.0   # contract_old from 27 (half) / 28 (full); contract_boom under it
CEIL_FULL_L0 = True   # ceiling_lo: only with a full (8+ game) last season, so a sample cut short by injury is not judged
CEIL_PTS, CEIL_SPAN, CEIL_BAND = 28.0, 4.0, (150.0, 250.0, 99999.0, 99999.0)
# (Oliver 2026-11-24, Harold Fannin Jr. "idt he's topped 30") a young player (3 seasons or fewer) is judged against a higher
# best-game bar: his price is all upside, so no 30-point game in the sample is a bigger knock than on a known veteran
CEIL_YOUNG_PTS, CEIL_YOUNG_EXP, CEIL_YOUNG_POS = 30.0, 3, ("TE",)   # TEs: a young WR/RB bar of 30 broke David Montgomery 2021 / Rachaad White 2024   # ceiling_lo: best game under 28 PPR (24 = full), base $250+
NEW_HOME_PPG, NEW_HOME_G, NEW_HOME_V = 3.0, 5, (1200.0, 1800.0)   # ... at a value (after compression) fading in over NEW_HOME_V   # new_home: 3+ PPR a game over last season (9+ = full) on a new team, 5+ games
CUTDOWN = ((8, 24), (9, 3))      # cutdown: the days before and at the NFL's roster cutdown (late August to Sep 3)
# draft_comp: share taken off for a veteran whose own deal is worth the second share of the cap a year (none at the first) and runs two more seasons (none at one): a team that pays
# him like a starter does not bench him for the rookie (Chris Godwin Jr. signed for three years in March 2025 and read $12 in September, after Tampa Bay drafted Emeka Egbuka)
DRAFT_COMP_PAID, DRAFT_COMP_DEAL = 0.4, (0.03, 0.06)
DRAFT_COMP_NEW = 0.5             # draft_comp: share taken off for a player who joined the team that offseason (not vs a first-rounder)


# (2026-12-26, Oliver's price review) Rules read before the season ended on kickoff day, because the share of work his team
# lost over the summer (e_x_vacated) is blank from then on: Kenneth Walker III fell $899 -> $310 on 2026-09-10 and James Conner
# $293 -> $62 on 2021-09-09 without playing. The opening is still there until he has shown what he does with it: it fades
# over his first VAC_GAMES games instead (e_x_vacated_on runs five weeks past kickoff). 0 = ends at kickoff, as before.
VAC_GAMES = 4.0


def vacated_now(R):
    """(share of the work his team lost over the summer, weight 0-1 of the rules that read it)"""
    v, on = col(R, "e_x_vacated"), col(R, "e_x_vacated_on")
    if not VAC_GAMES: return v, np.ones(len(R))
    since = np.nan_to_num(col(R, "e_x_team_games_cur"))
    return np.where(np.isnan(v), on, v), np.where(np.isnan(v), np.clip(1 - since / VAC_GAMES, 0, 1), 1.0)


def catch_ok(R, pos):
    """1 for a WR/TE who catches at least his position's typical share of his targets (last two seasons and this one,
    e_x_catch3), fading to 0 at TGT_LEAD_CATCH_GAP below it; 1 where the column is missing (Oliver 2026-11-10: McConkey
    68% and Kraft 71% keep the target-lead boost, Quentin Johnston 60% does not)"""
    c = col(R, "e_x_catch3"); med = np.select([pos == "WR", pos == "TE"], [CATCH_MED["WR"], CATCH_MED["TE"]], np.nan)
    return np.where(np.isnan(c) | np.isnan(med), 1.0, np.clip((c - med + TGT_LEAD_CATCH_GAP) / max(TGT_LEAD_CATCH_GAP, 1e-9), 0, 1))


# (2026-12-26, swing sweep of Oliver's price review) tgt_lead pays for a go-to receiver who lost the lead to an injury or to a new
# teammate, but it also fired when his own quiet game cost him the lead: a dud raised him up to 60% and the big game that won
# it back took the lift away (Nico Collins $2,188 -> $1,648 after 33 points, 2024). Losing it needs a cause that is not his own
# play: games missed this season (none at LEAD_MISSED's first number, full at the second), a lead he had already lost last
# season, or one he still held at its end and has not won back over his team's first games (LEAD_TEAM_G), which is what a new
# teammate looks like, or a week he was used as much as usual (LEAD_OPP: his last game's targets + carries over his average,
# none at the first number, full at the second), when a teammate's bigger week took the lead (Isaiah Likely, Oct 2026).
# LEAD_MISSED None = any loss counts.
LEAD_MISSED, LEAD_TEAM_G, LEAD_OPP = (1.0, 3.0), (2.0, 5.0), (0.75, 1.0)
# LEAD_WEEKS (tenth round) with his own usage unchanged, the lift is for a lead lost by a week's fluke: in full one week behind, gone at three, when the teammate has simply passed him. A.J. Brown went
#            from $1,538 to $2,172 on November 18, 2025 and stayed near $2,340 until he led again, when it vanished ($1,716). One missed game no longer counts as an absence (LEAD_MISSED was (0, 2))
LEAD_WEEKS = (1.0, 3.0)


def lead_lost(R):
    """0-1: he lost his team's target lead through an absence or to a new teammate (see LEAD_MISSED)"""
    if not LEAD_MISSED: return np.ones(len(R))
    tg, gp = np.nan_to_num(col(R, "e_x_team_games_cur")), np.nan_to_num(col(R, "e_x_gp_cur"))
    w = np.nan_to_num(col(R, "e_x_tgt_lead_w")); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1)
    before = 17.0 * (1 - w) - gp                             # his games between the last week he led and this season's first
    week = r(np.nan_to_num(col(R, "e_x_wk_opp_ratio")), *LEAD_OPP)
    if LEAD_WEEKS: week = week * r(17.0 * (1 - w), LEAD_WEEKS[1], LEAD_WEEKS[0])
    return np.select([before > 0.5, before > -0.5], [1.0, np.maximum(r(tg - gp, *LEAD_MISSED), r(tg, *LEAD_TEAM_G))], np.maximum(r(tg - gp, *LEAD_MISSED), week))


def rb_moved(R):
    """1 (fading) for an RB under MOVE_AGE who switched teams (MOVE_EASE): see MOVE_EASE"""
    if not MOVE_EASE: return np.zeros(len(R))
    vac_, on_ = vacated_now(R)
    mv = (np.nan_to_num(col(R, "e_x_moved_off")) > 0) | ((np.nan_to_num(col(R, "e_x_new_team")) > 0) & (np.nan_to_num(col(R, "e_x_gp_cur")) < 4))
    if MOVE_FIRST: mv = mv & (np.nan_to_num(col(R, "e_x_n_teams"), nan=9) <= 2)   # his first NFL team switch only (Oliver)
    if MOVE_VAC > -9: mv = mv * (np.nan_to_num(vac_, nan=-1) >= MOVE_VAC) * on_   # (Oliver: Pacheco takes over Monty's role) only into a vacated role
    if MOVE_IMPL: mv = mv * (np.nan_to_num(col(R, "e_x_team_implied_l0")) >= MOVE_IMPL)   # ... on a good offense (his new team's, TEAM_NOW)
    return MOVE_EASE * (R.pos.values == "RB") * (np.nan_to_num(col(R, "age"), nan=99) < MOVE_AGE) * mv * np.interp(np.maximum(np.nan_to_num(col(R, "V_raw")), 0), [MOVE_V, 1.5 * MOVE_V], [1, 0])


def lost_build(R):
    """share (0-1) of the injury docks that counts for a rookie on IR/PUP who has not played: it builds over LOST_BUILD as the weeks are lost; 1 for everybody else"""
    from .faab_features import KO
    if "date" not in R: return np.ones(len(R))
    d = pd.to_datetime(R.date); y = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda v: KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08")))).values
    on = np.clip(((d.values - ko) / np.timedelta64(1, "D") - LOST_BUILD[0]) / (LOST_BUILD[1] - LOST_BUILD[0]), 0, 1)
    new = (np.nan_to_num(col(R, "exp")) == 0) * np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (np.nan_to_num(col(R, "e_x_gp_cur")) == 0) * (np.nan_to_num(col(R, "e_x_inj_rate_2y")) >= 0.75)
    new = new * np.clip((LOST_PICK[1] - np.nan_to_num(col(R, "e_x_draft_pick"), nan=260)) / (LOST_PICK[1] - LOST_PICK[0]), 0, 1)
    return 1 - new * (1 - on)


def final_terms(R, v, p, X):
    """{rule: log multiplier} of the final stage on value v (one per row of R)"""
    pos = R.pos.values; exp_ = np.nan_to_num(col(R, "exp")); age = np.nan_to_num(col(R, "age"), nan=25.0)
    cur_g = np.nan_to_num(col(R, "e_x_cur_games")); gp = np.nan_to_num(col(R, "e_x_gp_cur"))
    lv = np.log(np.maximum(v, 1.0)); T = {}
    # a veteran starter is never worth nothing: a 5th-year-plus QB/RB/WR who plays 60%+ of the snaps has a floor near $40
    # (a team that starts him would not cut him for a waiver body). vet_floor closes that share of the log gap.
    snap = np.fmax(np.nan_to_num(col(R, "e_x_cur_off_pct")), np.nan_to_num(col(R, "e_x_l0_off_pct")))
    if VET_FLOOR_ROLE:   # (step 2 class A, Oliver 2026-12-13: a veteran backup with no role is worth $10 or less, as KTC has
        # it) in season the role must be this season's: last season's snaps fade out over the team's first VET_FLOOR_ROLE games
        tg = np.nan_to_num(col(R, "e_x_team_games_cur")); w = np.clip(tg / VET_FLOOR_ROLE, 0, 1)
        snap = (1 - w) * snap + w * np.nan_to_num(col(R, "e_x_cur_off_pct"))
    ppg = blend(gp, col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0"), fill=0.0)
    gate = np.isin(pos, VET_FLOOR_POS) * (exp_ >= VET_FLOOR_EXP) * ge(snap, VET_FLOOR_SNAPS, 0.03, at=VET_FLOOR_AT) * ((VET_FLOOR_PPG <= 0) + ge(ppg, VET_FLOOR_PPG, 0.5, at=VET_FLOOR_AT) * (VET_FLOOR_PPG > 0))
    if VET_FLOOR_CHART or VET_FLOOR_QB2:
        dcr = np.nan_to_num(col(R, "e_x_dc_rank"), nan=1.0)
        gate = gate * (1 - np.where(pos == "QB", VET_FLOOR_QB2 * np.clip(dcr - 1, 0, 1) * np.clip((np.nan_to_num(col(R, "age"), nan=40.0) - 28.5) / 1.5, 0, 1) * np.clip((np.nan_to_num(col(R, "e_x_last_opp_days"), nan=99.0) - 7) / 3, 0, 1), VET_FLOOR_CHART * np.clip((dcr - 3) / 2, 0, 1)))
    T["vet_floor"] = p.get("vet_floor", 0.0) * gate * np.clip(np.log(VET_FLOOR) - lv, 0, 4)
    # an RB's duds (full-role games under 5 PPR, last two seasons) before he has played 3 games: a low floor the league
    # prices in until this season shows otherwise (the WR/TE duds rule's RB side, preseason only)
    T["rb_duds"] = p.get("rb_duds", 0.0) * (pos == "RB") * (gp < 3) * np.clip(np.nan_to_num(col(R, "e_x_duds_2y")) / 2.0, 0, 1.5)
    # the league pays less for a WR1-tier WR than the base does ($1.3-2.3K, Oliver: "how we value WRs"), and the same
    # for a mid-tier QB; a cheap RB ($45-90) is worth a bit more (a handcuff with a path)
    T["wr_band"] = p.get("wr_band", 0.0) * (pos == "WR") * np.interp(lv, BAND_LOG, [0, 1, 1, 0])
    T["qb_band"] = p.get("qb_band", 0.0) * (pos == "QB") * np.interp(lv, BAND_LOG, [0, 1, 1, 0])
    T["rb_band"] = p.get("rb_band", 0.0) * (pos == "RB") * np.interp(lv, RB_BAND_LOG, [0, 1, 1, 0])
    # an RB 26+ hurt in several places (distinct body parts on the report, 3 seasons): wear the league discounts, unless he
    # has scored like a star since he came back (19+ PPR a game over 3+ games, less with more games: Oliver, Walker 2026)
    thr = np.maximum(RB_INJ_PPG - RB_INJ_PPG_STEP * np.maximum(np.nan_to_num(col(R, "e_x_gp_since_inj")) - 3, 0), RB_INJ_PPG_MIN)
    back = gec(col(R, "e_x_gp_since_inj"), 3, 2) * ge(col(R, "e_x_ppg_since_inj"), thr, 1.5)   # a weight in [0, 1] (smoothing 2026-11-24)
    # (Oliver 2026-11-24: Kenneth Walker III "not a serious injury and he's been amazing", Chuba Hubbard "an insane season")
    # a star season (RB_INJ_CUR_G+ games at RB_INJ_CUR_PPG+ PPR/g) spares him too, through a short (non-IR) absence
    if RB_INJ_CUR_PPG:
        back = np.maximum(back, gec(col(R, "e_x_gp_cur"), RB_INJ_CUR_G, 2) * ge(col(R, "e_x_ppg_cur"), RB_INJ_CUR_PPG, 1.5)
                          * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]))
    won_ = (AT_WON_JOB != 0) & (np.nan_to_num(col(R, "exp")) >= 2) & (np.nan_to_num(col(R, "e_x_rookie_backup")) > 0) & (np.nan_to_num(col(R, "e_x_gp_cur")) >= 1) & (np.nan_to_num(col(R, "e_x_gp_cur")) <= 2) \
        & (np.nan_to_num(col(R, "e_x_cur_big")) >= 1) & (np.nan_to_num(col(R, "e_x_cur_xfp_share")) >= 0.2)   # AT_WON_JOB: won the job, so no wear dock
    if RB_INJ_GOOD:
        rr = lambda n, a, b: np.nan_to_num(np.clip((np.asarray(col(R, n), dtype=float) - a) / (b - a), 0, 1))
        back = np.maximum(back, RB_INJ_GOOD * np.clip(28.8 - np.nan_to_num(age, nan=40), 0, 1) * rr("e_x_ppg_l0", 12, 15) * rr("e_x_l0_games", 12, 15) * rr("e_x_ppg_l1", 12, 15) * (np.nan_to_num(col(R, "e_x_moved_off")) == 0) * (np.nan_to_num(col(R, "e_x_gp_cur")) < 4) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]))
        if RB_INJ_FULL:
            back = np.maximum(back, RB_INJ_FULL * np.clip(28.8 - np.nan_to_num(age, nan=40), 0, 1) * rr("e_x_l0_games", 12, 15) * rr("e_x_ppg_l0", 6, 9) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]))
    T["rb_inj"] = p.get("rb_inj", 0.0) * (pos == "RB") * ge(age, RB_INJ_AGE, 0.5, at=0.5) * (1 - back) * ~won_ * np.clip(np.nan_to_num(col(R, "e_x_bodyparts_3y")) / 2.0, 0, 1.5)
    # a veteran RB's big weeks are last season's before his 3rd game: the spike bonus (a breakout) counts less for him
    T["spike_vet_rb"] = p.get("spike_vet_rb", 0.0) * X["spike"] * (pos == "RB") * (cur_g < 3) * (exp_ >= 3)
    # a rookie whose rookie year is being lost on IR/PUP (at most 1 NFL game, 75%+ of his team's games missed): no role, no tape
    T["rookie_lost"] = ROOKIE_LOST * (exp_ == 0) * np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (cur_g <= 1) * (np.nan_to_num(col(R, "e_x_inj_rate_2y")) >= 0.75)
    if ROOKIE_LOST_R1:   # (option on Oliver's 2026-12-12 card) a first-round NFL pick's lost rookie year costs less: the team's job waits
        T["rookie_lost"] = T["rookie_lost"] * (1 - ROOKIE_LOST_R1 * (np.nan_to_num(col(R, "e_x_draft_pick"), nan=999) <= ROOKIE_LOST_PICK))
    if LOST_BUILD: T["rookie_lost"] = T["rookie_lost"] * lost_build(R)
    # a QB who misses games (out-or-doubtful share of his weeks, 2 seasons; 25% = full): superflex needs him every week
    T["qb_inj"] = p.get("qb_inj", 0.0) * (pos == "QB") * np.clip(np.nan_to_num(col(R, "e_x_inj_rate_2y")) / 0.25, 0, 1.5)
    # a veteran WR whose team's league owner just paid for a same-team rookie WR (e_x_rookie_backup, $250 = 1, capped at
    # 2): the league expects the rookie's role to come out of his (never a WR who is himself a rookie)
    rbk = np.nan_to_num(col(R, "e_x_rookie_backup"))
    T["wr_backup"] = p.get("wr_backup", 0.0) * (pos == "WR") * (exp_ >= 1) * (rbk >= WR_BACKUP_MIN) * np.clip(rbk / 250.0, 0, 2.0)
    # a WR 26+ with a clean record: the clean-record boost (avail_up) is worth less to the league for him
    T["wr_clean_old"] = p.get("wr_clean_old", 0.0) * np.maximum(X["availability"], 0) * (pos == "WR") * (age >= 26)
    # round 5. A young receiver/back who just had a 30+ PPR game in his last three healthy games and scores 12+ a game:
    # the league prices the ceiling it has just seen (Oliver 2026-11-09, Coker)
    ppg_b = blend(gp, col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0"))
    T["young_boom"] = p.get("young_boom", 0.0) * np.isin(pos, ("RB", "WR", "TE")) * (exp_ >= YOUNG_BOOM_EXP[0]) * (exp_ <= YOUNG_BOOM_EXP[1]) \
        * ge(np.nan_to_num(ppg_b), YOUNG_BOOM_PPG, YOUNG_BOOM_RAMP[0]) * ge(np.nan_to_num(col(R, "e_x_recent_max3")), YOUNG_BOOM_PTS, YOUNG_BOOM_RAMP[1]) * boom_age(R) \
        * np.interp(lv, np.log([0.75 * YOUNG_BOOM_MAX, YOUNG_BOOM_MAX]), [1, 0])
    # an RB past his rookie year who has rarely carried a full load (few career games over 20 touches): the league does
    # not pay for a workhorse it has not seen (Oliver 2026-11-09, Tuten: one such game)
    sn_b = np.where(cur_g >= 3, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct"))
    T["rb_touch"] = p.get("rb_touch", 0.0) * (pos == "RB") * (exp_ >= 1) * (exp_ <= RB_TOUCH_EXP) * (np.nan_to_num(sn_b) < RB_TOUCH_SNAP) \
        * np.where(np.isnan(col(R, "e_x_touch20")), 0.0, np.clip(1 - np.nan_to_num(col(R, "e_x_touch20")) / RB_TOUCH_N, 0, 1))   # no game log: off
    # a TE whose last two seasons both finished outside the top 7 TEs (twice as much when the last was outside the top
    # 20), unless 3 of his last 4 games were top-5 TE weeks (Oliver 2026-11-09, LaPorta; the OC change he named is not in
    # the data)
    sl = np.nan_to_num(col(R, "e_x_te_slide"))
    if TE_SLIDE_TOP: sl = sl * (np.nan_to_num(col(R, "e_x_te_was_top")) > 0)
    T["te_slide"] = p.get("te_slide", 0.0) * (pos == "TE") * sl * (1 - np.nan_to_num(col(R, "e_x_te_recovered")))
    # a QB who has been either hurt or top 5 for several straight seasons: when he plays he is elite (Oliver 2026-11-09, Burrow)
    st = np.nan_to_num(col(R, "e_x_qb_hurt_top"))
    T["qb_tough"] = p.get("qb_tough", 0.0) * (pos == "QB") * (st >= QB_TOUGH_MIN) * np.clip(st / 4.0, 0, 1)
    # a receiver who led his team in targets (18%+ of them, 4+ games into a season) and has since lost the lead, fading
    # over his next 17 games, with a good QB (base $600+): the league keeps paying for a good QB's go-to target after an
    # injury or a new teammate takes the lead for a while (Oliver 2026-11-09, McConkey and Kraft)
    base = np.maximum(col(R, "V_raw"), 0); qv = np.nan_to_num(col(R, "e_x_qb_base")); tl = np.nan_to_num(col(R, "e_x_tgt_lead_w"))
    lb_ = np.log(np.maximum(base, 1.0))   # the base band fades over ~20% at each end (smoothing 2026-11-24)
    T["tgt_lead"] = p.get("tgt_lead", 0.0) * np.isin(pos, ("WR", "TE")) * ge(lb_, np.log(TGT_LEAD_LO), 0.2, at=0.5) * le(lb_, np.log(TGT_LEAD_HI), 0.2, at=0.5) \
        * np.interp(qv, [0.75 * TGT_LEAD_QB, TGT_LEAD_QB], [0, 1]) * tl * ((tl < 0.999) | (not TGT_LEAD_LOST)) * lead_lost(R) \
        * catch_ok(R, pos)
    # a QB with almost no NFL snaps (under 2 career games on half the snaps) is worth at most what the league paid for
    # him in its rookie draft (Oliver 2026-11-09, Mendoza)
    pr = col(R, "e_x_league_draft_price")
    capped = (p.get("snap_cap", 0.0) > 0) & (not SNAP_CAP_LAST) & np.isin(pos, SNAP_CAP_POS) & (np.nan_to_num(col(R, "e_x_big_games"), nan=99) < SNAP_CAP_GAMES) & ~np.isnan(pr)
    T["snap_cap"] = np.where(capped, np.minimum(0.0, np.log(np.maximum(np.nan_to_num(pr), 1.0)) - lv), 0.0)
    # a $1,000+ QB with low passing volume (passing yards a game, this season once 4 games else last): the knock on Hurts
    # (Oliver 2026-11-09: "a stat Hurts famously was very bad at"; time to throw, the other candidate, docks Allen, Lamar
    # and Purdy as much as him and breaks their calls)
    ypg = np.nan_to_num(col(R, "e_x_pass_ypg"), nan=YPG_THR)
    T["qb_ypg"] = p.get("qb_ypg", 0.0) * (pos == "QB") * np.interp(lv, np.log([0.75 * YPG_MIN_V, YPG_MIN_V]), [0, 1]) \
        * np.clip((YPG_THR - ypg) / YPG_SPAN, 0, 1.5)
    # an RB 32 or older valued $1,000+ (fading in from $750): the league will not pay first-round money for a back that
    # age, however well he is still running, since the drop comes without warning (Oliver 2026-11-10, Henry)
    T["rb_old_hi"] = p.get("rb_old_hi", 0.0) * (pos == "RB") * (age >= RB_OLD_AGE) * np.interp(lv, np.log([0.75 * RB_OLD_MINV, RB_OLD_MINV]), [0, 1])
    # an RB who was a top-15 RB last season and whose team added no proven RB (a 13+ PPR/game season in the last two) and
    # no rounds 1-2 rookie for this one: the job is still his, which the league pays for even as he ages (Oliver
    # 2026-11-09, the Aug 2025 Conner trade). Base RB_HOLD_LO-HI, fading over the 25% beyond each end.
    rk_ = col(R, "e_x_rb_prev_rank")
    T["rb_hold"] = p.get("rb_hold", 0.0) * (pos == "RB") * (np.nan_to_num(rk_, nan=99) <= RB_HOLD_TOP) * (np.nan_to_num(col(R, "e_x_rb_comp"), nan=1) == 0) \
        * np.interp(base, [0.75 * RB_HOLD_LO, RB_HOLD_LO, RB_HOLD_HI, 1.25 * RB_HOLD_HI], [0, 1, 1, 0]) \
        * np.interp(lv, np.log([0.75 * RB_HOLD_MAXV, RB_HOLD_MAXV]), [1, 0])
    if RB_HOLD_SNAP:
        T["rb_hold"] = T["rb_hold"] * np.where(np.nan_to_num(col(R, "e_x_gp_cur")) > 0, np.clip((np.nan_to_num(col(R, "e_x_cur_off_pct"), nan=1.0) - RB_HOLD_SNAP[0]) / (RB_HOLD_SNAP[1] - RB_HOLD_SNAP[0]), 0, 1), 1.0)
    mvd = rb_moved(R)
    for k in ("rb_duds", "rb_inj"):
        if k in MOVE_DOCKS: T[k] = T[k] * (1 - mvd)
    return T


# Targeted rules (Oliver 2026-11-23: "a targeted attach for each of the 9 ... something unique or nearly-unique"). Each keys
# on stats only (any player can meet it in any season); strengths 0 = off. AT_* names the trade that prompted it.
AW_ELITE, AW_ELITE_BAND, AW_ELITE_POS = 0.45, (2000.0, 4000.0), ("RB",)   # share of the NFL-award boost removed for a top base (0 = off)
AT_EX_ELITE = 2.72 # Saquon Barkley 2026: a 28+ RB/WR who finished top 3 at his position in the last 4 seasons and is still his
                   # team's depth-chart starter (not on IR / PUP: Oliver, a short-term Out keeps it): a former elite starter is not a cheap aging body yet
RB_OLD_TOP, RB_OLD_TOP_AT, RB_OLD_TOP_AGE = 0.7, 1500.0, 27.0   # an RB past 27 keeps this share of his final value above $1,500 (1 = off)
RB_CEDE, RB_CEDE_AT, RB_CEDE_SH = 0.15, 1500.0, 0.4            # dock (log) on a $1,500+ RB ceding work to a younger teammate (0 = off)
NYG_TOP, NYG_TOP_AT = 0.15, 1500.0                              # Giants premium (share) on a $1,000+ final value (0 = off)

# ---- readiness-scoreboard candidates (2026-12-10; each 0 = off)
UN_GAP = 1.0       # 1 = "no NFL team" also in NFL weeks 1-2 (un_x lapses there): off every chart, no games this season or the two before, not a rookie, not hurt
UN_RAMP_DAYS = 18.0   # (readiness loop 2026-12-13, stability 46) "no NFL team" eases in over the season's first 18 days
                      # (weeks 1-3) instead of stepping in after week 3: see un_season_ramp. 0 = off.
UND_ROLL = 1.0     # 1 = undrafted's fade-out also counts last season's games (after the January rollover a rookie's games move to l0 while Sleeper still lists him exp 0)
QB_DEPTH = 0.8     # log dock for a QB without a starter's job (not 1st on the chart, under ~60% of the snaps), full under QBD_BAND[0], none from QBD_BAND[1]
QBD_BAND = (150.0, 1500.0)
PROD_LOW = 0.3     # in season, non-QB under PRODL_BAND[0] (none from [1]): log dock x clip((PROD_MID - expected PPR/g) / 6, 0, 1)
PRODL_BAND = (150.0, 600.0)
PROD_MID = 6.0
ROLE_JUMP = 0.0    # log raise for a cheap non-QB whose snap share jumped (last 2 games vs the 4 before, same season): full at a 35-point
                   # jump, none under 15; full under $100, none from $400 (bidders pay for the new role before the points come)
RBTE_DEPTH = 0.0   # log raise for a cheap RB / TE with a depth role (2nd-3rd on his team's chart, 20%+ of the snaps): he covers byes and
                   # injuries, so managers keep him (cuts: RBs and TEs kept beyond value); full under $50, none from $300
ROOKIE_LOW = 0.6   # log raise for a rookie the league passed on (e_x_league_undrafted) under $100 (none from $400)
WR_TOP, WR_TOP_AT = 0.4, 3600.0   # a WR's final value above WR_TOP_AT keeps only this share of the excess (1 = off)
AT_EX_ELITE_IR = 1.03  # AT_EX_ELITE on IR / PUP x this (Oliver 2026-11-23: still about a 2.08 on IR; over 1 because the IR docks still apply)
AT_EX_ELITE_OUT = 1.17 # AT_EX_ELITE on Out / Doubtful x this (Oliver: 2.05 healthy, 2.06 Out, 2.08 IR)
AT_TE_TD = 1.3     # Cole Kmet 2022: a young TE (under 26) with a 16%+ target share and no touchdowns last season (14+ games): TDs follow volume
AT_PAID_BRK = 0.6  # Mike Williams 2022: a WR just paid 9%+ of the cap after a breakout (14+ PPG, 4+ over the year before): the team bet on him
# (2026-12-27, Hunter Renfrow September 2022: $242 to $449 in the nine days before kickoff with no news, Oliver: $250 to $350) The cut
# below ended just before kickoff, when nobody had yet seen how the targets are split with the new man. It now ends as that is seen:
# over the team's first CROWD_GAMES games, sooner for a man who scores as he did last season (gone at 100% of it, all left at 70%:
# Nico Collins 2024 beside Stefon Diggs). 0 = ends before kickoff, as before.
CROWD_GAMES, CROWD_FORM = 4.0, (1.0, 0.7)
AT_CROWD = -0.5     # Hunter Renfrow 2022 (Davante Adams arrives): offseason, after a one-year jump (5+ PPG over the year before) his team added
                   # receivers holding 8%+ of its expected points (vacated <= -0.08): the jump came in a role the newcomer now takes
AT_OUT_EARLY = 0.5 # Tee Higgins 2024: Out in week 1-2 with no game played, a 12+ game starter last season: a short early absence
AT_CUR_LEAD = 0.2  # Courtland Sutton 2022: 3+ games, a 25%+ target share and 5+ PPG over last season: a new lead role
AT_EFF_LEAD = 0.0  # Damien Harris 2021: an RB at 4.8+ yards a carry (2 seasons) whose team's lead back left (vacated 10%+)
AT_MOVE_PAID = 1.0 # Curtis Samuel 2024: a WR who signed with a new team (new deal) into a 15%+ vacated role: no waiver body
AT_FADE = -0.3      # Tre Tucker 2025: 8+ games in, his opportunity fell under 45% of his earlier level, on a team winning under 25%
# LEAD_W       (forty-ninth round; Oliver: "No sharp cutoffs") the share of the last 17 weeks he led his team in targets, none of the rule at the first and all of it at the second: it used to need every week, so it ended with one game
#              behind a teammate (Jakobi Meyers, September 13, 2022, $122 to $65 after 10.2 points)
LEAD_W = (0.6, 0.9)
AT_LEAD_CHEAP = 0.5  # Jakobi Meyers 2021: his team's target leader (24%+ share last season) priced under $100 base: no waiver body
# (Oliver 2026-12-10) LeQuint Allen Jr.: a 2nd-year RB (exp 1) 3rd or lower on his team's depth chart, base under ~$150: his
# rookie year did not earn him a role, and two backs are ahead of him
AT_SOPH_DEEP = 0.5
# (Oliver 2026-12-10) Chase Brown: an RB scoring well under the expected points of his touches (this season's
# points over expected per game, -1.5 starts, -3 full) on a good offense (implied points 23+, full at 25): the volume is
# there and he is not turning it into points; base $300-$1,200 (his range: a cheap back has no price to lose, a top back
# has a record that carries him)
AT_RB_EMPTY = 0.7
# (Oliver 2026-12-10, "keeps falling as the low production continues, esp late in the season") the cut grows with every game
# of it: 0 at 3 games, full at RB_EMPTY_FULL (Chase Brown: about $1,000 by 11-24 at 10 games, $850-900 by 12-10 at 12)
RB_EMPTY_FULL, RB_EMPTY_POW = 14.0, 1.5   # POW > 1: the later games weigh more (the season is running out)
WON_JOB_V = (75.0, 250.0)   # (thirty-second round) base $: in full to the first, gone by the second. It ended between $82 and $100, so a rising base cost him (Javonte Williams, September 17 to 19, 2025: $83 to $99, his price $1,286 to $590)
WON_JOB_G = (2.0, 6.0)   # ... in full through this many games, gone by the second: it used to stop overnight after his second
AT_WON_JOB = 1.8   # Malcolm Brown 2020: a veteran RB behind a league-priced rookie who led the backfield once games began (20%+ xFP share)


def _attach(R, T_, pos, raw):
    c_ = lambda n, d=0.0: np.nan_to_num(col(R, n), nan=d)
    def spare(k, m, a):   # m: a weight in [0, 1] (or a mask)
        if k in T_: T_[k] = np.where(T_[k] < 0, T_[k] * (1 - a * np.asarray(m, dtype=float)), T_[k])
    lr_ = np.log(np.maximum(raw, 1.0)); under = lambda d: le(lr_, np.log(d), 0.2, at=0.0)   # "base under $d", fading out over the last ~20% below it
    off_ = (c_("e_x_offseason") > 0) | (c_("e_x_gp_cur") == 0)
    if AT_TE_TD:
        T_["at_te_td"] = AT_TE_TD * (pos == "TE") * le(c_("age", 99), 26, 1.0) * ge(c_("e_x_l0_tgt_share"), 0.16, 0.03) * le(c_("e_x_l0_td_share"), 0.01, 0.01) * ge(c_("e_x_l0_games"), 14, 3) * lec(c_("e_x_gp_cur"), 3, 2)
    if AT_PAID_BRK:
        m = (pos == "WR") * ge(c_("e_x_vet_deal_cap"), 0.09, 0.02) * ge(c_("e_x_ppg_l0"), 14, 1.5) * ge(c_("e_x_ppg_l0") - c_("e_x_ppg_l1", 99), 4, 1.5) * off_
        spare("replacement line", m, 1.0); T_["at_paid_brk"] = AT_PAID_BRK * m
    if AT_CROWD:
        T_["at_crowd"] = AT_CROWD * (np.isin(pos, ["WR", "TE"]) & (c_("exp") >= 1)) * crowd_season(R) * le(np.nan_to_num(vacated(R)), -0.08, 0.02, at=0.5) * ge(c_("e_x_ppg_l0") - c_("e_x_ppg_l1", 99), 5, 1.5, at=0.5)
    if AT_OUT_EARLY:
        m = (R.injury.fillna("").values == "Out") & (c_("e_x_team_games_cur", 9) <= 2) & (c_("e_x_gp_cur") == 0) & (c_("e_x_l0_games") >= 12) & (c_("exp") >= 2) & (raw >= 300)
        spare("inj_out", m, AT_OUT_EARLY)
    if AT_CUR_LEAD:
        m = (pos == "WR") * ge(c_("e_x_gp_cur"), 3, 2) * ge(c_("e_x_cur_tgt_share"), 0.25, 0.03) * ge(c_("e_x_ppg_cur") - c_("e_x_ppg_l0", 99), 5, 1.5) * under(300)
        spare("replacement line", m, 1.0); T_["at_cur_lead"] = AT_CUR_LEAD * m
    if AT_EFF_LEAD:
        T_["at_eff_lead"] = AT_EFF_LEAD * ((pos == "RB") & (c_("exp") >= 1) & (c_("e_x_offseason") > 0)) * ge(c_("e_x_ypc_2y"), 4.8, 0.3) * ge(c_("e_x_vacated"), 0.1, 0.04)
    if AT_MOVE_PAID:
        m = (pos == "WR") * (c_("e_x_moved_off") > 0) * (c_("e_x_vet_deal_cap") > 0) * ge(c_("e_x_vacated"), 0.15, 0.04)
        spare("replacement line", m, AT_MOVE_PAID)
    if AT_FADE:
        T_["at_fade"] = AT_FADE * np.isin(pos, ["WR", "TE", "RB"]) * ge(c_("e_x_gp_cur"), 8, 2) * le(c_("e_x_last_opp_ratio", 9), 0.45, 0.08) * le(c_("e_x_team_win_cur", 1), 0.25, 0.08)
    if AT_LEAD_CHEAP:
        T_["at_lead_cheap"] = AT_LEAD_CHEAP * ((pos == "WR") & (c_("exp") >= 1)) * np.clip((c_("e_x_tgt_lead_w") - LEAD_W[0]) / (LEAD_W[1] - LEAD_W[0]), 0, 1) * ge(c_("e_x_l0_tgt_share"), 0.24, 0.03) * under(100)
    if AT_EX_ELITE:
        T_["at_ex_elite"] = AT_EX_ELITE * (np.isin(pos, ["RB", "WR"]) & (c_("e_x_dc_rank", 9) == 1)) * ge(c_("age"), 28, 1.0, at=0.0) * lec(c_("e_x_best_rank_4y", 99), 3, 2) * under(400) \
            * np.select([np.isin(R.injury.fillna("").values, ["IR", "PUP"]), np.isin(R.injury.fillna("").values, ["Out", "Doubtful"])], [AT_EX_ELITE_IR, AT_EX_ELITE_OUT], 1.0)   # (Oliver) IR/PUP: a share of the raise
    if AT_SOPH_DEEP:
        T_["at_soph_deep"] = -AT_SOPH_DEEP * ((pos == "RB") & (c_("exp", 9) == 1)) * ge(c_("e_x_dc_rank", 0), 3, 1) * under(150)
    if AT_RB_EMPTY:
        T_["at_rb_empty"] = -AT_RB_EMPTY * ((pos == "RB") & (c_("exp") >= 1)) * np.clip((c_("e_x_gp_cur") - 3) / (RB_EMPTY_FULL - 3), 0, 1) ** RB_EMPTY_POW * le(c_("e_x_cur_fpoe_pg"), -1.5, 1.5, at=0.0) \
            * ge(c_("e_x_team_implied_cur"), 23, 2, at=0.0) * ge(lr_, np.log(300), 0.3, at=0.0) * under(1200)
    if AT_WON_JOB:
        m = ((pos == "RB") & (c_("exp") >= 2) & (c_("e_x_rookie_backup") > 0) & (c_("e_x_gp_cur") >= 1) & (c_("e_x_gp_cur") < WON_JOB_G[1]) & (c_("e_x_cur_big") >= 1) & (c_("e_x_cur_xfp_share") >= 0.2)) \
            * np.clip((WON_JOB_G[1] - c_("e_x_gp_cur")) / (WON_JOB_G[1] - WON_JOB_G[0]), 0, 1) * np.clip((np.log(WON_JOB_V[1]) - lr_) / np.log(WON_JOB_V[1] / WON_JOB_V[0]), 0, 1)   # (2026-12-22) was a step at $100: James Cook, base $100.3 -> $99.1 on 2024-09-19, went $435 -> $2,207
        for k in ("rookie_backup", "share_talent", "replacement line"): spare(k, m, 1.0)
        T_["at_won_job"] = AT_WON_JOB * m   # (rb_inj spared in final_terms)


def _group_rows(df, keys):
    """positions (0-based, into df) of each group's rows, in df's order within a group: the per-(date, team) rules loop
    over these arrays instead of a sub-frame per group and a filtered frame per row (2026-12-10: those loops made the
    history rewrite ~7x slower; same comparisons, same values)"""
    return list(df.reset_index(drop=True).groupby(keys, sort=False).indices.values()) if len(df) else []


# (readiness loop, 2026-12-14, vote metric 34c: price checks the league's teams decided 2-1 / 3-2) per-position, per-season
# strength factors on rule terms, applied after the dock cap: (term, position, "all" | "ins" in season | "off" offseason)
# -> factor (T[k] *= 1 + (factor - 1) * weight). Every met scoreboard target and every call held when they were added.
#   RB boom-rate dock (boom_rate_lo) x0.1 in season: once the season is under way a back is priced on the role and
#     production he has now; a career share of boom weeks double-counts it (Breece Hall, Oct + Nov 2026 "about right");
#   RB Out dock x0.8: a back listed Out for a game keeps his job, so a one-game tag costs him less (Breece Hall, Quinshon
#     Judkins);
#   QB veteran floor (vet_floor) x1.1 in season: a veteran QB who is starting this season holds one of 32 jobs a team
#     cannot fill from waivers, so his floor is firmer than a veteran RB's or WR's (star bias 14, 2026-12-15);
#   WR draft-competition dock (draft_comp) x0.8 in the offseason: most snaps are three-receiver sets, so a drafted
#     rookie WR usually takes the WR3 role in year one rather than a veteran's; in season the dock is unchanged, as the
#     targets show who has the job (star bias 14, 2026-12-15);
# (Oliver 2026-12-24: "95% cut from the YPC rule is concerning") The most one rule may take off a price. A cut counts in full to half the limit (log
# scale) and then eases toward it. Bad yards per carry took 95% off Saquon Barkley in 2022 and 93% off Rachaad White in 2024; the tight end production
# line took 86% off Dallas Goedert for four seasons. 65% for yards per carry loses metric 4 by one trade and 65% for tight ends loses c31.
# (2026-12-26, Tucker Kraft) te_line cuts a tight end past his third year whose expected points are a waiver-level body's. It switched on in
# full the February before year 4, and read three games of September as a season ($593 -> $151 with no game played; $229 -> $578 on one
# week). A man who scored last season (from 12 a game, all of it at 14.5; going into year 4, 9 to 12) for the team he is still on is judged on
# last season until he has played as many this season. 0 = off
TE_LINE_GAMES = 12.0
# (sixteenth round; Oliver 2026-12-27 on George Kittle, November 14, 2022: "29 isn't necessarily old for TEs (see Kelce, Kittle, etc). Beats hock on proven track record even if
# underperforming that year") the line took him from $1,668 to $750 on one 1-catch game, and $1,014 to $1,865 on one good one three weeks before. A tight end with a record is not
# re-judged on a game: his expected points a game count last season's as TE_LINE_LAST more games, and the line is half as steep.
#   TE_LINE_RANK   best finish at tight end in the last four seasons: in full from 6th, none at 12th
#   TE_LINE_TWO    points a game in BOTH of the last two seasons (the lower one): none at the first, in full from the second. One good season is not a record: from 10 points last
#                  season alone, it lifted Austin Hooper 2020 to $500 and lost 16b, 29b, c7, c31 and c100
#   TE_LINE_HALF   for him the line starts this many expected points higher, and this share of it is waived
TE_LINE_LAST, TE_LINE_RANK, TE_LINE_TWO, TE_LINE_HALF = 6.0, (12.0, 6.0), (12.5, 14.0), (0.6, 0.6)
RULE_MAX_CUT = {"ypc_bad": .7, "te_line": .75, "team_q_lo": .5}   # team_q_lo: a bad team took up to 67% off a cheap player (Tyjae Spears, $10 in September 2026)
TERM_SCALE = {("boom_rate_lo", "RB", "ins"): 0.1, ("inj_out", "RB", "all"): 0.8, ("vet_floor", "QB", "ins"): 1.1,
              ("draft_comp", "WR", "off"): 0.8}


# term -> ($ from, $ full): the factor fades in with the stage value (log scale), so cheap players keep the old dock
# (cheap backs keep the old dock)
TERM_SCALE_V = {"inj_out": (150.0, 400.0)}
INJ_RECORD, INJ_RECORD_POS = -0.25, ("WR",)   # log dock: a receiver with a 2-year injury-absence record, Out again in season
SUSP_INJ = -0.075   # log dock for the ban + long-absences record (see apply_rules final terms)


def _term_scale(R, T, pos, v=None):
    if not TERM_SCALE: return
    off = season_off(R)
    for (k, P, g), f in TERM_SCALE.items():
        if k not in T: continue
        w = (pos == P) * (1.0 if g == "all" else (off if g == "off" else 1 - off))
        if k in TERM_SCALE_V and v is not None:
            lo, hi = TERM_SCALE_V[k]
            w = w * np.clip((np.log(np.maximum(v, 1)) - np.log(lo)) / (np.log(hi) - np.log(lo)), 0, 1)
        T[k] = T[k] * (1 + (f - 1) * w)


def apply_rules(R, p, X=None, explain=False):
    """base value -> curve/level -> aging-vet discount -> sum of rule terms (log multipliers) -> usage anchor -> top compression.
    explain=True also returns each rule's log multiplier and the stage values (what the board breakdown prints)."""
    if X is None or X.get("_ya") != p.get("youth_age", 26.0):
        with warnings.catch_warnings():          # all-NaN rows (no stats of that kind yet) are expected
            warnings.simplefilter("ignore", RuntimeWarning)
            X = characteristics(R, p.get("youth_age", 26.0))
    raw = np.maximum(col(R, "V_raw"), 0)
    xk = np.log1p([0, 40, 200, 450, 650, 1000, 1500, 2500, 3500]); yk = np.log1p([0, 40, p["y200"], p["y450"], p["y650"], 1000, 1500, 2500, 3500])
    v0 = p["lvl"] * np.where(raw >= 3500, raw, np.expm1(np.interp(np.log1p(raw), xk, yk)))
    v = v0 * (1 - (1 - p["vet"]) * X["vet_age"] * np.clip((p["vet_hi"] - v0) / (0.55 * p["vet_hi"]), 0, 1))
    v1 = v; lv = np.log(np.maximum(v, 1)); pos = R.pos.values
    curve = lambda lo, hi: np.interp(lv, np.log([150, 400, 900, 1800, 3000]), [lo, lo * 0.5, 0, hi * 0.5, hi])   # TE curve: ends move, middle stays
    top_curve = lambda lo, hi: np.interp(lv, np.log([150, 400, 900, 3000, 5000]), [lo, lo * 0.5, 0, 0, hi])   # QB/RB/WR: top end only above $3,000
    # WRs at the top (wr_hi, lower only): an elite RB stands further above a flex-level starter than an elite WR does (top-3
    # PPG over the 24th, rostered, weeks 1-14: RB 1.75-2.20 vs WR 1.66-1.85 in 2021-25, RB higher in 4 of 5), and the
    # league's own fit already prices the top RBs up (rb_hi at its +0.6 bound). Held at -0.5 on Oliver's call (2026-11-18:
    # "JSN jumped Gibbs & Bijan ... increase the fade on WRs in that range"); trades are indifferent (-0.08 to -0.6 all
    # within 0.0003), -0.75 breaks CeeDee > Kyren.
    unpriced = np.clip((p.get("spike_hi", 1500) - v) / (0.6 * p.get("spike_hi", 1500)), 0, 1)     # a breakout the base value has not priced in
    T_ = {k: p.get(k, 0) * X[x] for k, x in RULE_KEYS.items()}
    # on IR the IR rule already charges for this season's injury: availability counts only the seasons before it
    # availability: missed games lower a value (availability); a clean record raises it by its own strength (avail_up)
    # (#17 Tucker "max $15") the clean-record boost needs a role: it fades in from AVAIL_UP_XFP[0] to [1] expected
    # PPR/g this season (4+ games; else last season's) for a WR / TE: every game played as a small part is no premium
    avr = np.ones(len(R))
    if float(AVAIL_UP_XFP[1]) > 0:
        xg = blend(col(R, "e_x_cur_games"), col(R, "e_x_cur_xfp_pg"), col(R, "e_x_l0_xfp_pg"), g0=4)
        u_ = le(np.log(np.maximum(np.nan_to_num(col(R, "V_raw"), nan=0), 1.0)), np.log(AVAIL_UP_V), 0.2, at=0.5)   # under $AVAIL_UP_V, fading over ~20%
        avr = np.where(np.isin(pos, AVAIL_UP_POS) & ~np.isnan(xg), 1 - u_ + u_ * np.clip((np.nan_to_num(xg) - float(AVAIL_UP_XFP[0])) / (float(AVAIL_UP_XFP[1]) - float(AVAIL_UP_XFP[0])), 0, 1), 1.0)
    av_ = lambda x: p.get("availability", 0) * np.minimum(x, 0) + p.get("avail_up", 0) * np.maximum(x, 0) * avr
    T_["availability"] = np.where(X["ir"] > 0, (1 - p.get("ir_no_double", 0.0)) * av_(X["availability"]) + p.get("ir_no_double", 0.0) * av_(X["avail_prior"]), av_(X["availability"]))
    # a young player's missed games: the availability drop is floored (avail_young_floor, a multiplier; 0 = off) under
    # avail_young_age, fading out over the 2 years after (Oliver: Brooks, Dobbins, Kyren)
    yf = p.get("avail_young_floor", 0.0)
    if yf > 0:
        yw = np.clip((p.get("avail_young_age", 24.0) + 2.0 - np.nan_to_num(col(R, "age"), nan=30)) / 2.0, 0, 1)
        T_["availability"] = np.maximum(T_["availability"], (1 - yw) * T_["availability"] + yw * np.log(yf))
    if PROD_LO:
        T_["prod_lo"] = PROD_LO * ge(col(R, "e_x_ppg_l0"), PROD_L0, 0.3) * ge(col(R, "e_x_ppg_cur"), PROD_CUR, 0.5) * gec(col(R, "e_x_gp_cur"), PROD_G, 2) * np.isin(pos, PROD_POS) * np.interp(raw, PROD_BAND, [0, 1, 1, 0])
    if VAC_UP:
        T_["vac_up"] = VAC_UP * np.select([pos == "RB", pos == "WR", pos == "TE"], [float(v) for v in VAC_POS], 0.0) * (np.nan_to_num(col(R, "exp")) >= 1) * ((np.nan_to_num(col(R, "e_x_l0_xfp_share")) >= VAC_OWN) | (np.nan_to_num(col(R, "e_x_l0_games")) < 8)) * np.clip((np.nan_to_num(vacated_now(R)[0]) - VAC_LO) / (VAC_HI - VAC_LO), 0, 1) * vacated_now(R)[1] * np.interp(raw, VAC_BAND, [0, 1, 1, 0]) \
            * np.interp(np.nan_to_num(col(R, "e_x_team_implied_l0"), nan=99), VAC_IMPL, [0, 1]) \
            * ((np.nan_to_num(col(R, "e_x_l0_xfp_share")) < np.nan_to_num(col(R, "e_x_vacated"))) | (not VAC_LESS))
        if float(VAC_WR_RANK[1]) < 1:   # a WR/TE who has never finished in the top VAC_WR_RANK[0] at his position (last 4 seasons) is
            # not yet proven in a lead role: only VAC_WR_RANK[1] of the raise (Oliver 2026-11-23, Gabe Davis / Xavier Worthy vs Curtis Samuel / Cooper Kupp)
            un_ = np.isin(pos, ["WR", "TE"]) & ~(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=999) <= float(VAC_WR_RANK[0]))
            T_["vac_up"] = np.where(un_, T_["vac_up"] * float(VAC_WR_RANK[1]), T_["vac_up"])
        # ... fading out on a bad offense (his new team's, TEAM_NOW), and (VAC_LESS, Oliver) only into a bigger role than his own
    if XFP_JUMP:
        xj = np.nan_to_num(col(R, "e_x_cur_xfp_share")) - np.nan_to_num(col(R, "e_x_l0_xfp_share"), nan=1)
        T_["xfp_jump"] = XFP_JUMP * (pos == "RB") * (np.nan_to_num(col(R, "e_x_gp_cur")) >= (2 if JOB_POOR else 3)) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=0) <= JOB_DC) * np.clip((xj - XFP_JUMP_LO) / (XFP_JUMP_HI - XFP_JUMP_LO), 0, 1) * np.interp(raw, XFP_JUMP_BAND, [0, 1, 1, 0])
    if RQB_WR:
        rq = col(R, "e_x_rookie_qb_pick")
        T_["rqb_wr"] = RQB_WR * np.isin(pos, ["WR", "TE"]) * (np.nan_to_num(rq) > 0) * (np.nan_to_num(rq) <= RQB_PICK) * (np.nan_to_num(col(R, "e_x_l0_tgt_share")) >= RQB_SH) * (np.nan_to_num(col(R, "e_x_moved_off")) == 0) * (rqb_season(R) if RQB_OFF else 1) * np.interp(raw, RQB_BAND, [0, 1, 1, 0])
    if NYG_UP:
        T_["nyg"] = NYG_UP * np.nan_to_num(col(R, "e_x_nyg")) * np.interp(raw, NYG_BAND, [0, 1, 1, 0])
    if CUFF_PREM:
        T_["cuff_prem"] = CUFF_PREM * (pos == "RB") * le(col(R, "age"), CUFF_PREM_AGE, 1.0, at=0.0) * ge(col(R, "e_x_comp_share"), CUFF_PREM_COMP, 0.05, at=0.0) \
            * ge(col(R, "e_x_cur_xfp_share"), CUFF_PREM_SH, 0.03, at=0.0) * (np.nan_to_num(col(R, "e_x_gp_cur")) >= 1) * np.interp(raw, CUFF_PREM_BAND, [0, 1, 1, 0])
    if RET_BAD:   # (Oliver 2026-11-23, Kyle Monangai 1.8 PPR in his first game back) back from an injury and scoring far under
        # his pre-injury rate: the injury may not be behind him and the job may have moved. Over the first RET_G games back,
        # docked by RET_BAD x the share of his pre-injury PPR/g he has lost (full at 75%+ lost); 0 once 4+ games back
        gc_ = np.nan_to_num(col(R, "e_x_gp_cur")); gs_ = np.nan_to_num(col(R, "e_x_gp_since_inj")); pc_ = np.nan_to_num(col(R, "e_x_ppg_cur")); ps_ = np.nan_to_num(col(R, "e_x_ppg_since_inj"))
        pre_ = np.where(gc_ - gs_ >= 2, (pc_ * gc_ - ps_ * gs_) / np.maximum(gc_ - gs_, 1), np.nan)
        lost_ = np.clip((1 - ps_ / np.maximum(np.nan_to_num(pre_, nan=0), 1e-9)) / 0.75, 0, 1) * ge(pre_, 8, 1.5)
        T_["ret_bad"] = -RET_BAD * lost_ * (gs_ >= 1) * lec(gs_, RET_G, 2) * (gs_ < gc_) * (R.injury.fillna("").values == "") * np.isin(pos, ["RB", "WR", "TE"])
    if ROOKIE_OUT:   # (Oliver 2026-11-23, KC Concepcion behind Denzel Boston) a rookie outplayed by another rookie on his team at
        # his position (3+ games each, more PPR/g and more expected points a game): the room has picked its rookie. Ramps in
        # over the season's second half like SHOWN (team games SHOWN_T0 -> SHOWN_T1)
        tm_ = np.nan_to_num(col(R, "e_x_dc_team"), nan=-1); dt_ = R["date"].values if "date" in R else np.zeros(len(R))
        rk_ = (np.nan_to_num(col(R, "exp"), nan=9) == 0) & (np.nan_to_num(col(R, "e_x_gp_cur")) >= 3) & (tm_ >= 0)
        df_ = pd.DataFrame({"d": dt_, "t": tm_, "p": pos, "ppg": np.where(rk_, np.nan_to_num(col(R, "e_x_ppg_cur")), -1.0),
                            "xfp": np.where(rk_, np.nan_to_num(col(R, "e_x_cur_xfp_pg")), -1.0)})
        out_ = np.zeros(len(R))
        dr_ = df_[rk_]; ri_ = dr_.index.values; pp_, xp_ = dr_.ppg.values, dr_.xfp.values
        for ix in _group_rows(dr_, ["d", "t", "p"]):      # each (date, team, position): plain arrays, no frame per row
            if len(ix) < 2: continue
            gi, gp, gx = ri_[ix], pp_[ix], xp_[ix]
            for k in range(len(ix)): out_[gi[k]] = float(((gp > gp[k]) & (gx > gx[k]) & (gi != gi[k])).any())
        tg_ = np.nan_to_num(col(R, "e_x_team_games_cur"))
        # (Oliver 2026-11-23, Denzel Boston over KC Concepcion) the other side: a rookie who outplays (same test) a same-team,
        # same-position rookie drafted ahead of him in the NFL draft has won the room: raised by ROOKIE_UP
        pk_ = np.nan_to_num(col(R, "e_x_draft_pick"), nan=300); up_ = np.zeros(len(R))
        df_["pk"] = pk_
        dr_ = df_[rk_]; ri_ = dr_.index.values; pp_, xp_, kk_ = dr_.ppg.values, dr_.xfp.values, dr_.pk.values
        for ix in _group_rows(dr_, ["d", "t", "p"]):
            if len(ix) < 2: continue
            gi, gp, gx, gk = ri_[ix], pp_[ix], xp_[ix], kk_[ix]
            for k in range(len(ix)): up_[gi[k]] = float(((gp < gp[k]) & (gx < gx[k]) & (gk < gk[k])).any())
        ramp6 = np.clip((tg_ - SHOWN_T0) / max(SHOWN_T1 - SHOWN_T0, 1e-9), 0, 1)
        T_["rookie_out"] = -ROOKIE_OUT * out_ * ramp6
        T_["rookie_up"] = ROOKIE_UP * up_ * ramp6
    if CUFF_ACT:
        ca = np.nan_to_num(col(R, "e_x_cuff_act"))
        T_["cuff_act"] = CUFF_ACT * (pos == "RB") * (ca > 0) * np.interp(ca, CUFF_FADE, [1, 0.6, 0]) * np.interp(raw, CUFF_BAND, [0, 1, 1, 0])
        if CUFF_OUT and "injury" in R: T_["cuff_act"] = T_["cuff_act"] * (1 - CUFF_OUT * np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out")))
        if CUFF_PASSED and "e_x_last_snap_ratio" in R:
            T_["cuff_act"] = T_["cuff_act"] * (1 - CUFF_PASSED * np.nan_to_num(np.clip((.95 - col(R, "e_x_last_snap_ratio")) / .17, 0, 1)))
        if CUFF_SHORT:   # (Oliver 2026-11-23, Emmett Johnson behind Kenneth Walker's Out tag): the backup's bump is for a
            # long absence; when his team's lead RB (depth chart 1 now or last week) is not on IR/PUP the starter is week to week, keep 1 - CUFF_SHORT
            tm_ = pd.Series(np.nan_to_num(col(R, "e_x_dc_team"), nan=-1)); dt_ = pd.Series(R["date"].values if "date" in R else np.zeros(len(R)))
            lead_ = (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) <= 1) | (np.nan_to_num(col(R, "e_x_dc_prev"), nan=9) <= 1)   # the lead back
            lir = pd.Series(((pos == "RB") & lead_ & R.injury.fillna("").isin(["IR", "PUP"]).values).astype(float))
            long_ = lir.groupby([dt_, tm_]).transform("max").values * (tm_.values >= 0)
            if IR_LEAD_KEPT and "x_ir_team" in R:      # the lead back's own chart row ends three weeks into his stay on injured reserve
                k_ = R["x_ir_team"].notna().values
                gone_ = pd.Series(np.asarray(R["x_ir_fresh"], float)[k_], index=pd.MultiIndex.from_arrays([dt_[k_], np.asarray(R["x_ir_team"], float)[k_]])).groupby(level=[0, 1]).max()
                long_ = np.maximum(long_, np.nan_to_num(gone_.reindex(pd.MultiIndex.from_arrays([dt_, tm_])).values)) if len(gone_) else long_
            # (Oliver 2026-11-23, Devin Singletary 2023 for Dameon Pierce): stepping in for a bad starter is a real shot at the
            # job, so the short-absence cut eases. "Bad" (Oliver: combine PPR/g, YPC, xFP) = the mean of three 0-1 scores on the
            # lead's season before he went down: PPR/g under CUFF_BAD_PPG (full at 4 under), yards a carry under CUFF_BAD_YPC
            # (full at 1 under; 20+ carries), actual / expected PPR under CUFF_BAD_EFF (full at 0.25 under); a missing score is left out
            if CUFF_BAD_PPG:
                sc_ = np.vstack([np.clip((CUFF_BAD_PPG - col(R, "e_x_cuff_lead_ppg")) / 4.0, 0, 1),
                                 np.clip((CUFF_BAD_YPC - col(R, "e_x_cuff_lead_ypc")) / 1.0, 0, 1),
                                 np.clip((CUFF_BAD_EFF - col(R, "e_x_cuff_lead_eff")) / 0.25, 0, 1)])
                n_ = (~np.isnan(sc_)).sum(0)
                bad_ = np.where(n_ > 0, np.nansum(sc_, axis=0) / np.maximum(n_, 1), 0.0)
            else: bad_ = 0.0
            T_["cuff_act"] = T_["cuff_act"] * (1 - CUFF_SHORT * (1 - long_) * (1 - bad_) * (1 - CUFF_FIRST * np.nan_to_num(col(R, "e_x_lead_left")) * np.clip(2 - ca, 0, 1)))
    if NOT_BACK:   # (#20 Godwin 2022 "off injury") in the offseason, not yet back from the injury that ended last season
        nb = np.maximum(POST_IR * np.where(pos == "QB", POST_IR_QB, 1.0) * np.nan_to_num(col(R, "e_x_post_ir")), (np.nan_to_num(col(R, "e_x_gp_since_inj"), nan=9) == 0) * np.maximum(lec(np.nan_to_num(col(R, "e_x_l0_games"), nan=17), NOT_BACK_G, 2) * gec(np.nan_to_num(col(R, "e_x_l0_games"), nan=0), 4, 2),
                                                                             NOT_BACK_IR * np.nan_to_num(col(R, "e_x_ended_ir")))) \
            * ((np.nan_to_num(col(R, "e_x_gp_cur")) == 0) | (np.nan_to_num(col(R, "e_x_post_ir")) > 0)) * (np.nan_to_num(col(R, "e_x_susp_last")) == 0) \
            * ~np.isin(R.injury.fillna("").values, NOT_BACK_SKIP)    # a game-week tag (Out) is this season's injury, priced by inj_out
        T_["not_back"] = NOT_BACK * nb * np.isin(pos, ["RB", "WR", "TE", "QB"])
        if NOT_BACK_PUP:
            T_["not_back"] = T_["not_back"] + NOT_BACK_PUP * np.nan_to_num(col(R, "e_x_pup_open")) * (np.nan_to_num(col(R, "e_x_gp_cur")) == 0) * np.isin(pos, ["RB", "WR", "TE", "QB"])
        if NOT_BACK_NOUP:
            T_["availability"] = np.where(T_["availability"] > 0, T_["availability"] * (1 - NOT_BACK_NOUP * nb), T_["availability"])
    if SUSP_EASE:   # (#18 Ridley 2023) games lost to last season's suspension are no injury record
        sl = np.clip(np.nan_to_num(col(R, "e_x_susp_last")) / 0.5, 0, 1) * lec(np.nan_to_num(col(R, "e_x_gp_cur")), 3, 2)
        T_["availability"] = np.where(T_["availability"] < 0, T_["availability"] * (1 - SUSP_EASE * sl), T_["availability"])
    if RUN_AVAIL:
        ra = (pos == "RB") * le(col(R, "age"), 27, 1.0) * ge(col(R, "e_x_comp_age"), 28, 1.0) * np.clip((np.nan_to_num(col(R, "e_x_team_run")) - 0.25) / 0.05, 0, 1)
        T_["availability"] = np.where(T_["availability"] < 0, T_["availability"] * (1 - RUN_AVAIL * ra), T_["availability"])
    if LONG_OUT:   # (Oliver 2026-11-23, Brandon Aiyuk "good last healthy season and has just been out a really long time")
        # no games this season or last, a top-24 finish at his position in the last 4 seasons, one injury on record (at
        # most one body part in 3 years), under 30: one long absence, not a pattern of missed games, so the missed-games
        # dock eases by LONG_OUT (1 = gone)
        lo_ = np.isin(pos, ["RB", "WR", "TE"]) * (np.nan_to_num(col(R, "e_x_gp_cur")) == 0) * (np.nan_to_num(col(R, "e_x_l0_games"), nan=9) == 0) \
            * lec(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=999), 24, 4) * (np.nan_to_num(col(R, "e_x_bodyparts_3y"), nan=9) <= 1) * le(col(R, "age"), 30, 1.0)
        T_["availability"] = np.where(T_["availability"] < 0, T_["availability"] * (1 - LONG_OUT * lo_), T_["availability"])
    if AVAIL_NOW:
        gpc, tgc = np.nan_to_num(col(R, "e_x_gp_cur")), col(R, "e_x_team_games_cur")
        now_ = ((gpc >= AVAIL_NOW_G) & (gpc >= np.nan_to_num(tgc, nan=99)) & np.isin(pos, AVAIL_NOW_POS)) * ge(col(R, "e_x_ppg_cur"), AVAIL_NOW_PPG, 1.0)
        T_["availability"] = np.where(T_["availability"] < 0, T_["availability"] * (1 - AVAIL_NOW * now_ * np.interp(raw, AVAIL_NOW_BAND, [0, 1, 1, 0])), T_["availability"])
    # team-share talent is a bet on the future: it fades past the age wall (share_age)
    T_["share_talent"] = T_["share_talent"] * (1 - p.get("share_age", 0.0) * X["past_wall"])
    # ... and an older WR's team share is capped (share_old_cap, a multiplier, full from share_old_age, fading in over the
    # 2 years before): a 30+ receiver's share is what he has done, not a long bet (Oliver: Adams 2025, "limit to 1.25-1.5")
    old_wr = (pos == "WR") * np.clip((np.nan_to_num(col(R, "age"), nan=25) - p.get("share_old_age", 30.0) + 2.0) / 2.0, 0, 1)
    T_["share_talent"] = np.where(old_wr > 0, np.minimum(T_["share_talent"], (1 - old_wr) * T_["share_talent"] + old_wr * np.log(p.get("share_old_cap", 99.0))), T_["share_talent"])
    # a rookie drafted on day 3 (pick 100+, or undrafted) is priced near his slot until he plays (rookie_day3)
    T_["rookie_day3"] = p.get("rookie_day3", 0.0) * X["rookie_day3"]
    nd = p.get("ir_no_double", 0.0) * X["ir"]                       # on IR: the healthy role (prior seasons) stands in for this season
    T_["usage"] = p.get("usage", 0) * ((1 - nd) * X["usage"] + nd * X["usage_h"])
    T_["youth_usage"] = p.get("youth_usage", 0) * ((1 - nd) * X["youth_usage"] + nd * X["youth_usage_h"])
    T_["qb_opening"] = p.get("qb_opening", 0.0) * X["qb_played"] * X["opening"] * X["qb_early"]   # a young QB who has played well (PPG over the QB line), competition only an aging backup
    T_["draft_comp"] = p.get("draft_comp", 0.0) * X["draft_comp"] * np.interp(np.log(np.maximum(raw, 1)), np.log(DRAFT_COMP_BAND), [0, 1, 1, 0])   # base $200-600 (fading out around it): Oliver
    # ... a bit less for a player who himself joined the team that offseason, unless the rookie is a first-rounder: the
    # team brought him in for the job as well (Oliver 2026-11-09, Dobbins and RJ Harvey, 2025)
    new_ = np.fmax(np.nan_to_num(col(R, "e_x_new_team")), np.nan_to_num(col(R, "e_x_moved_off"))) * (np.nan_to_num(col(R, "e_x_draft_comp_r1")) == 0)
    T_["draft_comp"] = T_["draft_comp"] * (1 - DRAFT_COMP_NEW * new_)
    if DRAFT_COMP_PAID:
        left_ = np.nan_to_num(np.asarray(col(R, "e_x_contract_left"), float)); deal_ = np.nan_to_num(np.asarray(col(R, "e_x_vet_deal_cap"), float))
        T_["draft_comp"] = T_["draft_comp"] * (1 - DRAFT_COMP_PAID * np.clip((deal_ - DRAFT_COMP_DEAL[0]) / (DRAFT_COMP_DEAL[1] - DRAFT_COMP_DEAL[0]), 0, 1) * np.clip(left_ - 1, 0, 1))
    # a cheap player's team counts for more: a mediocre player on a bad team is worth little, on a good one he has a
    # path (team_q_lo, extra team-quality strength at base under $75, fading out by $150: Oliver, Tre Tucker 2025)
    # round 6 (Oliver 2026-11-22): the rookie-competition docks weigh less on a younger player (comp_young, full under
    # COMP_YOUNG_AGE[0], none from [1]): a 26-year-old in his prime is not pushed aside by a rookie the way a vet is (Garrett Wilson)
    yw_ = np.clip((COMP_YOUNG_AGE[1] - np.nan_to_num(col(R, "age"), nan=30)) / (COMP_YOUNG_AGE[1] - COMP_YOUNG_AGE[0]), 0, 1)
    yw_ = yw_ * np.isin(pos, COMP_POS) * np.interp(raw, COMP_BAND, [0, 1, 1, 0])   # narrowed to a position and a base band
    spare = 1 - p.get("comp_young", 0.0) * yw_
    # ... and (Oliver: "his previous numbers were lowered by bad QB play") the bad-team dock eases by QB_SPARE in the same reach
    T_["team_q"] = np.where(T_["team_q"] < 0, T_["team_q"] * (1 - QB_SPARE * np.clip(yw_ / 0.25, 0, 1) * np.interp(raw, COMP_BAND, [0, 1, 1, 0]) * np.isin(pos, COMP_POS)), T_["team_q"])
    T_["draft_comp"] = T_["draft_comp"] * spare; T_["r1_wr"] = T_["r1_wr"] * spare
    if COMP_NO_STACK:          # one rookie, one dock: the strongest of draft_comp, r1_wr and wr_backup (final stage), not their sum
        wb_ = p.get("wr_backup", 0.0) * (R.pos.values == "WR") * (np.nan_to_num(col(R, "exp")) >= 1) * (np.nan_to_num(col(R, "e_x_rookie_backup")) >= WR_BACKUP_MIN) \
            * np.clip(np.nan_to_num(col(R, "e_x_rookie_backup")) / 250.0, 0, 2.0) * spare
        m_ = np.minimum(np.minimum(T_["draft_comp"], T_["r1_wr"]), wb_)
        nb_ = yw_ > 0                     # only inside comp_young's reach (position and base band)
        T_["draft_comp"] = np.where(nb_, m_ - wb_, T_["draft_comp"]); T_["r1_wr"] = np.where(nb_, 0.0, T_["r1_wr"])
    if SECOND_ROOK:            # a second-round receiver joins two full-time starters, he does not replace them
        T_["draft_comp"] = T_["draft_comp"] * (1 - SECOND_ROOK * second_rook(R))
    lone_ = 1 - LONE_WR1 * lone_wr1(R)
    T_["draft_comp"] = T_["draft_comp"] * lone_; T_["r1_wr"] = T_["r1_wr"] * lone_
    T_["wr_adv"] = p.get("wr_adv", 0.0) * X["wr_adv"] * np.interp(raw, WR_ADV_BAND, [0, 1, 1, 0])
    T_["soph_fall"] = p.get("soph_fall", 0.0) * X["soph_fall"]
    T_["wr_room"] = p.get("wr_room", 0.0) * X["wr_room"]
    T_["summer_old"] = p.get("summer_old", 0.0) * X["summer_old"]
    T_["cutdown"] = p.get("cutdown", 0.0) * X["cutdown"]
    # round 6 (Oliver 2026-11-22, MHJ like BTJ: "a severe second-year slump despite getting snaps that continued into (RB/WR: a TE grows slower, Loveland)
    # the third year"): flop_r1 = a 1st-round RB/WR/TE (pick 1-32, full by pick 16) in his 2nd-3rd season (exp 1-2) who
    # plays the snaps (60%+) but scores under FLOP_PPG PPR a game: last season, and again this season (4+ games) counts twice
    pk_ = col(R, "e_x_draft_pick"); r1_ = np.where(np.isnan(pk_), 0, np.clip((33 - pk_) / 17, 0, 1))
    ex_ = np.nan_to_num(col(R, "exp")); fz = np.isin(pos, ["RB", "WR"]) * (ex_ >= 1) * (ex_ <= 2) * r1_
    f0 = (np.nan_to_num(col(R, "e_x_l0_off_pct")) >= 0.6) * np.clip((FLOP_PPG - np.nan_to_num(col(R, "e_x_ppg_l0"), nan=99)) / 4.0, 0, 1)
    fc = (np.nan_to_num(col(R, "e_x_gp_cur")) >= 4) * (np.nan_to_num(col(R, "e_x_cur_off_pct")) >= 0.6) * np.clip((FLOP_PPG - np.nan_to_num(col(R, "e_x_ppg_cur"), nan=99)) / 4.0, 0, 1)
    T_["flop_r1"] = p.get("flop_r1", 0.0) * fz * (f0 + fc)
    # round 6 (Oliver 2026-11-22, far-off #1/#4/#13/#14/#45: an RB who lost or won the job): rb_role = this season's snap
    # share (3+ games) minus last season's, 25 points = full, either way (a job lost lowers him, a job won raises him)
    sc_, s0_ = col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct")
    T_["rb_role"] = p.get("rb_role", 0.0) * (pos == "RB") * (np.nan_to_num(col(R, "e_x_gp_cur")) >= ROLE_G) * ~np.isnan(sc_) * ~np.isnan(s0_) \
        * np.clip((np.nan_to_num(sc_) - np.nan_to_num(s0_)) / 0.25, ROLE_LO, 1) * np.interp(raw, ROLE_BAND, [0, 1, 1, 0])
    # (xfp_jump, the same job won read from expected points, does not stack on it: the larger of the two counts)
    if JOB_POOR:
        # (2026-12-26, Oliver's price review: Alexander Mattison should not rise after four bad starts, $81 -> $804 in September 2023) work
        # he does nothing with is not a job won: both lifts fade as his points a game fall short of what his touches were worth
        # (none left at the second number), and xfp_jump builds over games 2 -> 5 instead of landing in full after his third
        ok_ = np.clip((np.nan_to_num(col(R, "e_x_cur_fpoe_pg")) - JOB_POOR[1]) / (JOB_POOR[0] - JOB_POOR[1]), 0, 1)
        T_["rb_role"] = np.where(T_["rb_role"] > 0, T_["rb_role"] * ok_, T_["rb_role"])
        if "xfp_jump" in T_: T_["xfp_jump"] = T_["xfp_jump"] * ok_ * np.clip((np.nan_to_num(col(R, "e_x_gp_cur")) - 1) / 4.0, 0, 1)
    if XFP_JUMP_VET and "xfp_jump" in T_:
        rv = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
        T_["xfp_jump"] = T_["xfp_jump"] * (1 - XFP_JUMP_VET * rv(col(R, "age"), 26, 27.5) * rv(np.nan_to_num(col(R, "e_x_l0_xfp_share")), .14, .06))
    if "xfp_jump" in T_: T_["xfp_jump"] = np.maximum(T_["xfp_jump"] - np.maximum(T_["rb_role"], 0), 0)
    if "cuff_act" in T_: T_["cuff_act"] = np.maximum(T_["cuff_act"] - np.maximum(T_["rb_role"], 0) - T_.get("xfp_jump", 0), 0)
    # round 6 (Oliver 2026-11-22, Chase Brown: "streaks of single-digit games and his pass-first offense"): boom_rate_lo =
    # an RB/WR/TE (8+ games in the window) with few 20+ PPR games over the last two seasons and this one (e_x_g20_2y / e_x_ng_2y;
    # BOOM_RATE[0] = none, [1] = full) at a value of BOOM_V+ (fading in), the league's starters win weeks with them;
    # rb_pass_team = an RB on a pass-first offense (his team's share of expected fantasy points from runs, e_x_team_run,
    # RUN_LO[1] = none, RUN_LO[0] = full)
    ng_ = np.nan_to_num(col(R, "e_x_ng_2y")); br_ = np.nan_to_num(col(R, "e_x_g20_2y")) / np.maximum(ng_, 1)
    T_["boom_rate_lo"] = p.get("boom_rate_lo", 0.0) * np.isin(pos, BOOM_POS) * (ng_ >= 8) * np.clip((BOOM_RATE[0] - br_) / (BOOM_RATE[0] - BOOM_RATE[1]), 0, 1) * np.interp(raw, BOOM_V, [0, 1, 1, 0])
    tr_ = col(R, "e_x_team_run")
    # (far-off #7, Dobbins 2023 "run-first offense, no competition"): an RB on a run-first offense (e_x_team_run 25%
    # none, 30% full) whose other RBs are older (28+): the carries are his (RUN_UP, raise only)
    T_["rb_run_team"] = RUN_UP * (pos == "RB") * (np.nan_to_num(col(R, "age"), nan=99) < 27) * np.interp(raw, RUN_UP_BAND, [0, 1, 1, 0]) * (np.nan_to_num(col(R, "e_x_comp_age"), nan=0) >= 28) * np.clip((np.nan_to_num(col(R, "e_x_team_run")) - 0.25) / 0.05, 0, 1)
    T_["rb_pass_team"] = p.get("rb_pass_team", 0.0) * (pos == "RB") * ~np.isnan(tr_) * ((br_ < RUN_BOOM) | (ng_ < 8)) * np.interp(raw, RUN_BAND, [0, 1, 1, 0]) * np.clip((RUN_LO[1] - np.nan_to_num(tr_, nan=1)) / (RUN_LO[1] - RUN_LO[0]), 0, 1)
    # round 6 (Oliver 2026-11-22: "contract length might be a good one"; Kirk "aging on an expiring contract", Singletary
    # "expiring contract -> his boom raised FA speculation"): e_x_contract_left = seasons left on his latest NFL deal after
    # this one (0 = the final year; Over The Cap). An RB/WR/TE CONTRACT_AGE+ in his final year may be cut or moved
    # (contract_old); a younger one in his final year who just spiked is a free agent other teams will pay (contract_boom)
    cl_ = col(R, "e_x_contract_left"); last_ = (~np.isnan(cl_)) & ((np.nan_to_num(cl_, nan=9) == 0) | ((np.nan_to_num(cl_, nan=9) < 0) & (np.nan_to_num(col(R, "e_x_free_agent")) > 0))) & np.isin(pos, ["RB", "WR", "TE"])     # or it has run out and nobody has signed him
    age_ = np.nan_to_num(col(R, "age"), nan=25.0)
    more_ = np.nan_to_num(deal_left(R), nan=0) >= 1; near_ = last_ * np.where(more_, CONTRACT_SOFT, 1.0)
    T_["contract_old"] = p.get("contract_old", 0.0) * near_ * np.clip((age_ - CONTRACT_AGE + 1) / 2.0, 0, 1)
    if CONTRACT_GAMES:
        T_["contract_old"] = T_["contract_old"] * np.clip(np.nan_to_num(col(R, "e_x_team_games_cur")) / CONTRACT_GAMES, 0, 1)
    if CONTRACT_OUT and "date" in R:
        dv_ = pd.to_datetime(R.date).dt.dayofyear.values
        T_["contract_old"] = T_["contract_old"] * np.where(dv_ < 60, 1 - CONTRACT_OUT * np.clip((dv_ - 22) / 38.0, 0, 1), 1.0)
    T_["contract_boom"] = p.get("contract_boom", 0.0) * (last_ & ~more_) * (age_ < CONTRACT_AGE) * np.clip(X["spike"], 0, 1.5)
    # (Oliver 2026-11-24, Puka Nacua: "a cut for his expiring contract and suspension") a conduct suspension in the final
    # year of his deal: his team has the leverage (or the reason) not to pay him, and his next contract, team and
    # availability are all in doubt. e_x_suspended = share of a season suspended, from the announcement (data/suspensions.csv);
    # full at CONTRACT_SUSP_G+ games, a share for fewer
    if CONTRACT_SUSP:
        sg_ = np.nan_to_num(col(R, "e_x_suspended")) * 17.0
        T_["contract_susp"] = -CONTRACT_SUSP * last_ * np.clip(sg_ / CONTRACT_SUSP_G, 0, 1)
    # Oliver (round 6): a final contract year cuts both ways with his situation: in a bad offense he may leave for a
    # better one (raised), in a good one he may leave it (lowered). Situation = his team's implied points (this season
    # from 4 games, else last), CONTRACT_SIT_MID +-4 for full; CONTRACT_SIT a log strength (0 = off)
    if CONTRACT_SIT:
        ti = np.where(np.nan_to_num(col(R, "e_x_team_games_cur")) >= 4, col(R, "e_x_team_implied_cur"), col(R, "e_x_team_implied_l0"))
        sit = np.clip((CONTRACT_SIT_MID - np.nan_to_num(ti, nan=CONTRACT_SIT_MID)) / 4.0, -1, 1)
        T_["contract_sit"] = CONTRACT_SIT * last_ * (age_ < CONTRACT_SIT_AGE) * sit * np.interp(raw, CONTRACT_SIT_BAND, [0, 1, 1, 0])
    # round 6 (Oliver 2026-11-22: "a knock against players in this range with no more than X games over 20 and zero over
    # 30"; Fannin "a low ceiling, his boom weeks are only so big"): an RB/WR/TE past his rookie year whose best game in
    # the last two complete seasons and this one (e_x_max_2y) is under CEIL_PTS: the league pays for the weeks that win
    # matchups. Full CEIL_SPAN under it; only for base values in CEIL_BAND (fading in / full / fading out)
    mx_ = col(R, "e_x_max_2y")
    ceil_ = np.isin(pos, CEIL_POS) * (np.nan_to_num(col(R, "exp")) >= CEIL_EXP) * ~np.isnan(mx_) * (~np.isnan(col(R, "e_x_ppg_l0")) | (not CEIL_FULL_L0)) * np.clip((np.where((np.nan_to_num(col(R, "exp"), nan=9) <= CEIL_YOUNG_EXP) & np.isin(pos, CEIL_YOUNG_POS), CEIL_YOUNG_PTS, CEIL_PTS) - np.nan_to_num(mx_, nan=99)) / CEIL_SPAN, 0, 1)
    T_["ceiling_lo"] = p.get("ceiling_lo", 0.0) * ceil_ * ~((pos == "WR") & (np.nan_to_num(col(R, "exp")) > CEIL_VET_EXP)) * np.interp(raw, CEIL_BAND, [0, 1, 1, 0])
    T_["team_q_lo"] = p.get("team_q_lo", 0.0) * np.minimum(X["team_q"], 0) * np.interp(raw, [75, 150], [1, 0])
    T_["cheap_deal"] = p.get("cheap_deal", 0.0) * X["cheap_deal"] * np.interp(raw, [300, 600], [0, 1])
    T_["boom_week"] = p.get("boom_week", 0.0) * X["boom_week"] * np.clip((p.get("boom_hi", 600.0) - v) / (0.6 * p.get("boom_hi", 600.0)), 0, 1)
    T_["spike"] = p.get("spike", 0) * X["spike"] * unpriced; T_["team_up"] = p.get("team_up", 0) * X["team_up"] * unpriced
    # round 6 (far-off #1, Rhamondre 2023 "lost his starting role"): an RB/WR/TE whose PPR a game this season (4+ games)
    # is well under last season's: the breakout bonus fades (SPIKE_DROP = how much; under 80% of last season starts, 60% = full)
    pc6, p06 = col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0")
    fall6 = (np.nan_to_num(col(R, "e_x_gp_cur")) >= 4) * ~np.isnan(pc6) * ~np.isnan(p06) * np.clip((0.8 - np.nan_to_num(pc6) / np.maximum(np.nan_to_num(p06), 1)) / 0.2, 0, 1)
    # (far-off #3, Aiyuk 2020: a rookie's 3 good games behind young established targets): a rookie's breakout bonus fades in with his games (SPIKE_ROOKIE_G = full)
    T_["spike"] = T_["spike"] * np.where((np.nan_to_num(col(R, "exp")) == 0) & (np.nan_to_num(col(R, "e_x_comp_share")) >= SPIKE_ROOKIE_COMP) & (np.nan_to_num(col(R, "e_x_comp_age"), nan=99) < 28), np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / SPIKE_ROOKIE_G, 0, 1), 1.0)
    T_["spike"] = np.where((np.nan_to_num(col(R, "exp")) == 0) & (np.nan_to_num(col(R, "e_x_gp_cur")) < SPIKE_ROOKIE_CAP_G), np.minimum(T_["spike"], np.log(SPIKE_ROOKIE_CAP)), T_["spike"])
    # (vac_up does not stack on a breakout: the larger counts, VAC_STACK = 0; 1 = both count)
    if VAC_MARCH and "vac_up" in T_ and "date" in R:
        dv = pd.to_datetime(R.date).dt.dayofyear.values
        T_["vac_up"] = T_["vac_up"] * np.where(dv < 200, 1 - VAC_MARCH * (1 - np.clip((dv - 71) / 34, 0, 1)), 1.0)
    rc_ = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    if COMP_HURT:
        T_["draft_comp"] = T_["draft_comp"] * (1 - COMP_HURT * (pos == "WR") * np.isin(R.injury.fillna("").values, ("IR", "PUP")) * rc_(col(R, "e_x_ppg_l0"), 11, 13.5) * rc_(col(R, "age"), 28, 26))
    if JOB_RENTED and "xfp_jump" in T_:
        w_ = 1 - JOB_RENTED * (pos == "RB") * np.clip(np.nan_to_num(col(R, "e_x_lead_out")), 0, 1) * rc_(col(R, "e_x_gp_cur"), 9, 6) * rc_(raw, 35, 70)
        T_["xfp_jump"] = T_["xfp_jump"] * w_; T_["rb_role"] = np.where(T_["rb_role"] > 0, T_["rb_role"] * w_, T_["rb_role"])
    if "vac_up" in T_ and VAC_STACK < 1: T_["vac_up"] = np.maximum(T_["vac_up"] - (1 - VAC_STACK) * np.maximum(T_["spike"], 0), 0)
    if SPIKE_DAY3:   # (#24 / #44 Renfrow "way down") a day-3 / undrafted WR's breakout season, priced in the offseason
        d3 = (pos == "WR") * (np.nan_to_num(col(R, "e_x_draft_pick"), nan=300) > SPIKE_DAY3_PICK) * (np.nan_to_num(col(R, "exp")) >= 2) * (np.nan_to_num(col(R, "e_x_gp_cur")) < 3)
        T_["spike"] = np.where(T_["spike"] > 0, T_["spike"] * (1 - SPIKE_DAY3 * d3), T_["spike"])
    T_["spike"] = T_["spike"] * (1 - SPIKE_DROP * fall6 * np.isin(pos, ["RB", "WR", "TE"]) * (np.nan_to_num(col(R, "exp")) >= SPIKE_DROP_EXP) * np.interp(raw, SPIKE_DROP_BAND, [0, 1, 1, 0]))
    # (far-off #1, Mattison 2023 took the job): an RB's bad yards per carry counts less once he has the snaps this
    # season (3+ games, 25+ points over last season = full by YPC_ROLE)
    gain6 = (np.nan_to_num(col(R, "e_x_gp_cur")) >= 3) * np.clip((np.nan_to_num(col(R, "e_x_cur_off_pct")) - np.nan_to_num(col(R, "e_x_l0_off_pct"), nan=1)) / 0.25, 0, 1)
    T_["ypc_bad"] = T_["ypc_bad"] * (1 - YPC_ROLE * gain6)
    # (far-off #6, Mims 2020): an Out tag on a rookie who has not played an NFL game yet (a camp injury) costs him
    # less: his value is his draft slot, not this week (OUT_ROOKIE spared)
    # (Oliver 2026-12-04, Colston Loveland: left the Thanksgiving game early, x0.22 for four days until his Out tag
    # took him to x0.72) eased to x0.29 (EXIT): the gentlest dock that costs no trade. Docking it like an Out tag
    # (EXIT_AS_OUT) moved Jonathon Brooks 2024-12-09 (sold for Burton + a 3rd the day after his ACL) far off.
    _ex = p.get("inj_out", 0.0) * X["out_w"] if EXIT_AS_OUT else EXIT
    T_["exit_early"] = _ex * np.clip((EXIT_R + EXIT_RAMP - np.nan_to_num(col(R, "e_x_last_opp_ratio"), nan=9)) / max(2 * EXIT_RAMP, 1e-9), 0, 1) \
        * np.clip((EXIT_DAYS[1] - np.nan_to_num(col(R, "e_x_last_opp_days"), nan=0)) / (EXIT_DAYS[1] - EXIT_DAYS[0]), 0, 1) * (R.injury.fillna("").values == "") * np.isin(pos, ["RB", "WR", "TE"])
    T_["exit_early"] = T_["exit_early"] * np.where(pos == "RB", 1 + (EXIT_OLD - 1) * np.clip((np.nan_to_num(col(R, "age"), nan=25) - 27.0) / 1.5, 0, 1), 1.0)
    if EXIT_SNAP:
        sr_ = col(R, "e_x_last_snap_ratio")
        T_["exit_early"] = T_["exit_early"] * np.where(np.isnan(sr_), 1.0, np.clip((EXIT_SNAP[0] - np.nan_to_num(sr_)) / (EXIT_SNAP[0] - EXIT_SNAP[1]), 0, 1))
    if QB3_EXIT: T_["exit_early"] = T_["exit_early"] * (1 - QB3_EXIT * np.isin(pos, ["RB", "WR", "TE"]) * np.nan_to_num(col(R, "e_x_qb3")) * np.clip((raw - QB3_V[0]) / (QB3_V[1] - QB3_V[0]), 0, 1))
    exit_full = T_["exit_early"].copy()        # ret_bad below reads the whole cut: he left hurt, however little it costs him
    if EXIT_YOUNG < 1:
        ag_ = np.nan_to_num(col(R, "age"), nan=30.0); yg_ = np.where(pos == "RB", *(np.clip((b_ - ag_) / (b_ - a_), 0, 1) for a_, b_ in (EXIT_YOUNG_AGE["RB"], EXIT_YOUNG_AGE["WR"])))
        T_["exit_early"] = T_["exit_early"] * (1 - (1 - EXIT_YOUNG) * yg_ * np.clip((np.nan_to_num(col(R, "e_x_ppg_cur")) - 10) / 2, 0, 1))
    # an Out tag on a player scoring like a star this season (OUT_STAR_PPG+ PPR/g over 5+ games) is a week-to-week
    # absence the league does not halve him for (K. Walker 2026-11-22, Out with 24.6 PPR/g): the dock fades by OUT_STAR
    T_["inj_out"] = T_["inj_out"] * (1 - OUT_STAR * np.isin(pos, OUT_STAR_POS) * (np.nan_to_num(col(R, "e_x_gp_cur")) >= 5) * (np.nan_to_num(col(R, "e_x_ppg_cur")) >= OUT_STAR_PPG))
    T_["inj_out"] = T_["inj_out"] * (1 - OUT_ROOKIE * (np.nan_to_num(col(R, "exp")) == 0) * (np.nan_to_num(col(R, "e_x_gp_cur")) == 0))
    # a young RB1 with a full season of RB1 scoring behind him and this season's role intact (dc 1) is a short absence
    # the league waits out, not a lost job (Breece Hall 2026-10-24, Out at 14.2 PPR/g): the Out dock fades by OUT_RB1
    if OUT_RB1:
        _r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
        _pp = np.minimum(np.nan_to_num(col(R, "e_x_ppg_l0")), np.nan_to_num(col(R, "e_x_ppg_cur"), nan=0))
        T_["inj_out"] = T_["inj_out"] * (1 - OUT_RB1 * (pos == "RB") * _r(_pp, *OUT_RB1_PPG) * _r(col(R, "age"), *OUT_RB1_AGE)
                                         * _r(col(R, "e_x_dc_rank"), 2, 1) * _r(col(R, "e_x_gp_cur"), 1, 3))
    if OUT_QB1:
        T_["inj_out"] = T_["inj_out"] * (1 - OUT_QB1 * (pos == "QB") * _r(np.nan_to_num(col(R, "e_x_ppg_cur")), 11, 14) * _r(col(R, "e_x_gp_cur"), 5, 9) * _r(col(R, "e_x_dc_rank"), 2, 1) * _r(col(R, "age"), 32, 29))
    if RET_LEFT and "ret_bad" in T_:
        T_["ret_bad"] = T_["ret_bad"] * (1 - RET_LEFT * np.clip(exit_full / -.25, 0, 1))
        if RET_SNAP:
            sr_ = np.nan_to_num(col(R, "e_x_last_snap_ratio"), nan=9)
            T_["ret_bad"] = T_["ret_bad"] * (1 - RET_LEFT * np.clip((RET_SNAP[0] - sr_) / (RET_SNAP[0] - RET_SNAP[1]), 0, 1) * np.clip((EXIT_DAYS[1] - np.nan_to_num(col(R, "e_x_last_opp_days"), nan=0)) / (EXIT_DAYS[1] - EXIT_DAYS[0]), 0, 1))
    # (far-off #5, Brooks Dec 2024): young upside needs a role once the season is well along: a player with 2+ games
    # played whose team has played 10+ and who is on under 30% of the snaps (15% = none left) keeps UPSIDE_ROLE less of it
    nr6 = (np.nan_to_num(col(R, "e_x_gp_cur")) >= 2) * (np.nan_to_num(col(R, "e_x_team_games_cur")) >= 10) * np.clip((0.3 - np.nan_to_num(col(R, "e_x_cur_off_pct"), nan=1)) / 0.15, 0, 1)
    T_["young_upside"] = T_["young_upside"] * (1 - UPSIDE_ROLE * nr6 * np.interp(raw, UPSIDE_BAND, [0, 1, 1, 0]))
    # (far-off #4, Rhamondre 2025 "a receiving back, PPR boost"): an RB who earns targets (this season's target share, else
    # last season's; 8% none, 14% full) is paid for catches, so bad yards per carry counts less (YPC_REC)
    ts6 = np.where(np.isnan(col(R, "e_x_cur_tgt_share")), col(R, "e_x_l0_tgt_share"), col(R, "e_x_cur_tgt_share"))
    mvd_ = rb_moved(R)
    for k in ("ypc_bad", "availability"):
        if k in MOVE_DOCKS: T_[k] = np.where(T_[k] < 0, T_[k] * (1 - mvd_), T_[k])
    T_["ypc_bad"] = T_["ypc_bad"] * (1 - YPC_REC * np.clip((np.nan_to_num(ts6) - 0.08) / 0.06, 0, 1))
    T_["position curve"] = X["te"] * curve(p["te_lo"], p["te_hi"]) + np.select([pos == "QB", pos == "RB", pos == "WR"], [top_curve(p["qb_lo"], p["qb_hi"]), top_curve(p["rb_lo"], p["rb_hi"]), top_curve(p["wr_lo"], p["wr_hi"])], 0.0)
    # TE line in two tiers: a light drop below te_thr (capped, te_soft) and a harsh one below te_thr2 (te_line); a proven
    # TE's line is eased by te_relief
    tx_ = np.nan_to_num(X["te_x"], nan=99.0); pv = p.get("te_pv16", 0.0); relief = 1 - p.get("te_relief", 0.0) * ((1 - pv) * X["te_proven"] + pv * X["te_proven16"])
    relief = relief * (1 - p.get("te_top3", 0.0) * X["te_top3"])         # a recent top-3 TE season eases it too (Schultz 2022)
    if TE_LINE_GAMES:   # see TE_LINE_GAMES
        gp6 = np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / TE_LINE_GAMES, 0, 1)
        l0_ = np.nan_to_num(col(R, "e_x_ppg_l0")); up = np.where(np.nan_to_num(col(R, "exp")) == 3, np.clip((l0_ - 9.0) / 3.0, 0, 1), np.clip((l0_ - 12.0) / 2.5, 0, 1))
        relief = relief * (1 - (1 - gp6) * up * ~((np.nan_to_num(col(R, "e_x_moved_off")) > 0) | (np.nan_to_num(col(R, "e_x_new_team")) > 0)))
    known_ = np.zeros(len(R)); thr_ = p.get("te_thr", 11.0)
    if TE_LINE_LAST:   # see TE_LINE_LAST
        ramp_ = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); c0_ = lambda k, n=0.0: np.nan_to_num(np.asarray(col(R, k), float), nan=n)
        n_, l0x = c0_("e_x_gp_cur"), col(R, "e_x_l0_xfp_pg")
        known_ = ramp_(c0_("e_x_best_rank_4y", 260), *TE_LINE_RANK) * ramp_(np.fmin(c0_("e_x_ppg_l0"), c0_("e_x_ppg_l1")), *TE_LINE_TWO) * ramp_(c0_("e_x_l0_games"), 0, 12) * ((n_ > 0) & ~np.isnan(l0x) & (tx_ < 90))
        g0 = TE_LINE_LAST * known_; tx_ = np.where(g0 > 0, (n_ * tx_ + g0 * np.maximum(np.nan_to_num(l0x), tx_)) / np.maximum(n_ + g0, 1e-9), tx_); thr_ = thr_ + TE_LINE_HALF[0] * known_
    T_["te_line"] = relief * (p.get("te_soft", 0.0) * (1 - TE_LINE_HALF[1] * known_) * np.clip((thr_ - tx_) / 2.5, 0, 1)
                              + p.get("te_line", 0.0) * np.clip((p.get("te_thr2", 9.0) - tx_) / 2.5, 0, 1.5))
    un_ = X["un"]
    if UN_RAMP_DAYS:
        un_ = np.maximum(un_, un_season_ramp(R))
    if UN_GAP:   # the formula's un_x lapses in NFL weeks 1-2 (no 3-week sample yet), so every player with no team jumps x12 for two
        # weeks (Julian Edelman, Rob Gronkowski 2026-09-15): off every chart, no games this season or the two before, not a rookie, not hurt
        gp0_ = (np.nan_to_num(col(R, "e_x_gp_cur")) == 0) & (np.nan_to_num(col(R, "e_x_l0_games")) == 0) \
            & (np.nan_to_num(col(R, "e_x_l1_games")) == 0) & (np.nan_to_num(col(R, "exp")) >= 1)
        un_ = np.maximum(un_, UN_GAP * (gp0_ & np.isnan(col(R, "e_x_dc_rank")) & (R.injury.fillna("").values == "")))
    T_["no NFL team"] = -UK * un_ * (1 - np.fmax(X["rostered"], banned(R)))     # on a roster last season or this one (IR, suspended): he has a team
    # an older player's regression fades his record boosts (elite streak, NFL awards, top-12 track)
    # ... and near or past the age wall, a declining player's record boosts fade (rec_age) and his value drops (old_cliff),
    # scaled by the drop in his expected PPG: an old star in decline is priced on his next season, not on his record (the
    # vet discount above spares expensive players). An old player still producing (no drop) keeps his value
    for k_ in ("elite_streak", "aw_nfl", "track"): T_[k_] = T_[k_] * (1 - p.get("regress", 0.0) * X["regress"]) * (1 - p.get("rec_age", 0.0) * X["rec_age"])
    if AW_ELITE:   # (Oliver 2026-11-23, Bijan Robinson > Jahmyr Gibbs) an NFL award confirms talent that a top stats base
        # already prices: the award boost fades out as the base rises through AW_ELITE_BAND
        T_["aw_nfl"] = T_["aw_nfl"] * (1 - AW_ELITE * np.interp(raw, AW_ELITE_BAND, [0, 1]) * np.isin(pos, AW_ELITE_POS))
    # replacement level: a veteran (4th season on) ranked near or below the line is a waiver-wire body worth ~0;
    # players in their first three seasons keep their upside value
    if "rank_raw" in R:
        n_ = col(R, "line_n"); vetr = (np.nan_to_num(col(R, "exp")) >= 3) * np.maximum(X["wr_no_role"], np.clip((np.nan_to_num(col(R, "age"), nan=28) - 25.0) / 3.0, 0, 1))   # 4th season on, fading in from 25 to 28 (a WR who never had a starter's role: full)
        T_["replacement line"] = -p.get("bubble", 0.0) * np.nan_to_num(vetr * np.clip((col(R, "rank_raw") - p.get("line_frac", 0.8) * n_) / (0.25 * n_), 0, 1.5))
    if "replacement line" in T_: T_["replacement line"] = T_["replacement line"] * (1 - X["qb_paid"])
    # round 6 (far-off #2, Ridley 2025 "clear #1 target"): his team's target leader last season (e_x_tgt_lead_w = 1, a
    # 20%+ share) is no waiver body: the replacement line spares him by LEAD_SPARE
    lead6 = (pos == "WR") * (np.nan_to_num(col(R, "e_x_tgt_lead_w")) >= 1) * (np.nan_to_num(col(R, "e_x_l0_tgt_share")) >= LEAD_SHARE) * (np.nan_to_num(col(R, "e_x_gp_cur")) < LEAD_G)
    if "replacement line" in T_: T_["replacement line"] = T_["replacement line"] * (1 - LEAD_SPARE * lead6)
    # (#16 Samuel 2024 "top option in BUF") an offseason arrival into a big vacated role is no waiver body either
    if VAC_SPARE and "replacement line" in T_:
        vs = np.isin(pos, ["WR", "TE"]) * np.clip((np.nan_to_num(col(R, "e_x_vacated")) - 0.1) / 0.1, 0, 1)
        T_["replacement line"] = T_["replacement line"] * (1 - VAC_SPARE * vs)
    # (far-off #2, White 2025 "lost his job to Bucky"): an RB 25+ whose team's other RBs include a young one (their
    # average age under 24) holding 45-60% of the RB share: the job is going to him (RB_YOUNG_COMP, lower only)
    T_["rb_young_comp"] = RB_YOUNG_COMP * (pos == "RB") * ge(col(R, "age"), 25, 1.0) * le(np.nan_to_num(col(R, "e_x_comp_age"), nan=99), 24, 1.0) \
        * np.interp(np.nan_to_num(col(R, "e_x_comp_share")), (0.3, 0.45, 0.6, 0.72), (0, 1, 1, 0)) * (np.nan_to_num(col(R, "e_x_gp_cur")) < RB_YOUNG_G) \
        * (1 - RB_YOUNG_LEAD * np.clip((np.nan_to_num(col(R, "e_x_l0_off_pct")) - 0.55) / 0.08, 0, 1) * np.clip((np.nan_to_num(col(R, "e_x_ppg_l0")) - 13.0) / 2.0, 0, 1)) \
        * (1 - RB_YOUNG_HIRED * hired_role(R))   # a share past 72%: he is the star's handcuff (a cuff premium), not losing a committee
    # a fresh start (followed his coach to a new team): the role-based docks (TE line, replacement line) are lifted
    # and the move is priced by its own strength (fresh_start, held on Oliver's call). Only for a player who would
    # otherwise be worth under $200 (Oliver): a valued player's price already carries his role
    fr = X["fresh"] * le(np.log(np.maximum(v * np.exp(sum(T_.values())), 1.0)), np.log(FRESH_MAX), 0.2)
    for k_ in ("te_line", "replacement line"):
        if k_ in T_: T_[k_] = T_[k_] * (1 - fr)
    T_["fresh_start"] = p.get("fresh_start", 0.0) * fr
    # round 6 (far-off trades): the docks mostly measure one weakness from several angles (a so-so player is slow, often
    # hurt, below the replacement line, with duds): stacked past DOCK_CAP (log; the seasonal summer shift aside) they
    # double-count it, so the negative terms are scaled back together to the cap (None = off)
    # round 6 (depth charts, weekly to 2024, daily from Aug 2025): what the team says the role is today
    dcr_ = col(R, "e_x_dc_rank"); dcp_ = col(R, "e_x_dc_prev"); hl_ = R.injury.fillna("").values == ""
    T_["paid_up"] = PAID_UP * (pos != "QB") * np.interp(np.nan_to_num(col(R, "e_x_vet_deal_cap")), PAID_CAP, [0, 1]) \
        * (1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 4.0, 0, 1)) * np.interp(raw, PAID_BAND, [0, 1, 1, 0])
    hl_q = hl_ * (1 - started_all(R))
    T_["qb_bench"] = QB_BENCH * (pos == "QB") * (dcr_ >= 2) * (dcp_ == 1) * hl_q * (1 - STARTED2 * np.nan_to_num(col(R, "x_started2")))
    T_["dc2_rb"] = DC2_RB * (pos == "RB") * (dcr_ == 2) * np.interp(raw, DC2_BAND, [0, 1, 1, 0])
    T_["dc1_up"] = DC1_UP * np.isin(pos, DC1_POS) * (dcr_ == 1) * hl_ * np.interp(raw, DC1_BAND, [0, 1, 1, 0])
    if COACH_EASE:   # (Likely 2026, Harbaugh to the Giants) a new head coach: last season's bad-team docks say less before he plays
        nc_ = np.nan_to_num(col(R, "e_x_new_coach")) * (np.nan_to_num(col(R, "e_x_gp_cur")) == 0)
        for k in ("team_q", "team_q_lo"):
            if k in T_: T_[k] = np.where(T_[k] < 0, T_[k] * (1 - COACH_EASE * nc_), T_[k])
    if MOVE_EASE:   # the rest of MOVE_DOCKS (role docks from his old team), eased with the same weight
        for k in MOVE_DOCKS:
            if k in T_ and k not in ("ypc_bad", "availability", "rb_duds", "rb_inj"): T_[k] = np.where(T_[k] < 0, T_[k] * (1 - mvd_), T_[k])
    if MOVE_PROVEN:   # (Oliver, Pacheco 2026) the vacated-role move for a back young enough who has had a top-15 PPR RB season
        T_["move_proven"] = MOVE_PROVEN * (np.clip(mvd_ / max(MOVE_EASE, 1e-9), 0, 1) if VAC_GAMES else (mvd_ > 0)) * le(col(R, "age"), MOVE_PROVEN_AGE, 1.0) \
            * lec(col(R, "e_x_best_rank_4y"), MOVE_PROVEN_RANK, 4)
    if REPL_TOP2 and "replacement line" in T_:   # (Oliver 2026-11-23) a former top-2 finisher at his position (NFL, last 4 seasons) is no replacement body
        t2 = np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99) <= REPL_TOP_RANK
        T_["replacement line"] = np.where(t2, T_["replacement line"] * (1 - REPL_TOP2), T_["replacement line"])
    if SUMMER_MOVE and "summer" in T_:   # (Oliver, Curtis Samuel 2024) a player who changed teams this offseason: the new
        # team has just paid for him, so the summer cut on him is smaller
        mo_ = np.nan_to_num(col(R, "e_x_moved_off")) > 0
        T_["summer"] = np.where(mo_, T_["summer"] * (1 - SUMMER_MOVE), T_["summer"])
    if SUMMER_LOW and "summer" in T_:
        pre_ = v * np.exp(sum(t for k, t in T_.items() if k != "summer"))
        T_["summer"] = T_["summer"] * np.interp(pre_, SUMMER_LOW_V, (1 - SUMMER_LOW, 1.0))
    if IR_EASE or IR_CONTRACT:   # (Oliver 2026-11-24, Alec Pierce / Terry McLaurin / Ricky Pearsall / Jalen McMillan) the IR tag,
        # the missed-games record, the severity and the not-back docks all charge for the same lost season; for a player with a
        # proven role before it (50%+ of the snaps last season) the job is still his when he is back, so part of them is lifted,
        # more when his team is committed to him (2+ contract years left: Alec Pierce's new deal)
        ir_ = (R.injury.fillna("").values == "IR") & (np.isin(pos, IR_POS) | ((pos == "QB") & (IR_QB > 0))) & (np.nan_to_num(col(R, "e_x_l0_off_pct")) >= IR_ROLE_SNAP)
        # ... and not already fading before it (3+ games this season under 60% of last season's PPR/g: Michael Pittman Jr. 2026)
        # (smoothing 2026-11-24) as weights: the fade phases in over 10 points of the ratio below the line and over games 3-4
        rr_ = np.nan_to_num(col(R, "e_x_ppg_cur"), nan=99) / np.maximum(np.nan_to_num(col(R, "e_x_ppg_l0"), nan=0), 1e-9)
        fade_ = gec(col(R, "e_x_gp_cur"), 3, 1.2) * le(rr_, 0.6, 0.1, at=0.0)
        # a QB already below his own level before it (QB_PRE_R) gets no relief either (Jalen Hurts 2026)
        fade_ = np.maximum(fade_, (pos == "QB") * gec(col(R, "e_x_gp_cur"), 3, 1.2) * le(rr_, QB_PRE_R, QB_PRE_SPAN, at=0.0))
        ir_ = ir_ * (1 - fade_)
        e_ = ir_ * np.clip(IR_EASE + IR_CONTRACT * (np.nan_to_num(col(R, "e_x_contract_left")) >= 2), 0, 1)
        for k in IR_DOCKS:
            if k in T_: T_[k] = np.where(T_[k] < 0, T_[k] * (1 - e_), T_[k])
    if ROOKIE_LOST_ONLY:
        rl_ = (np.nan_to_num(col(R, "exp")) == 0) * np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (np.nan_to_num(col(R, "e_x_cur_games")) <= 1) \
            * (np.nan_to_num(col(R, "e_x_inj_rate_2y")) >= 0.75) * (np.nan_to_num(col(R, "e_x_draft_pick"), nan=999) <= ROOKIE_LOST_PICK) * ROOKIE_LOST_ONLY
        for k in IR_DOCKS:
            if k in T_ and k != "rookie_lost": T_[k] = np.where(T_[k] < 0, T_[k] * (1 - rl_), T_[k])
    if LOST_BUILD:
        for k in IR_DOCKS:
            if k in T_ and k != "rookie_lost": T_[k] = np.where(T_[k] < 0, T_[k] * lost_build(R), T_[k])
    if SCRATCH:   # (Oliver 2026-11-24, Eli Stowers "a cut for healthy scratches") a healthy player his team chose not to dress
        # has no role yet: docked SCRATCH (log) at SCRATCH_N+ healthy scratches this season, a share of it for fewer
        sc_ = np.nan_to_num(col(R, "e_x_scratch_cur"))
        T_["scratched"] = -(SCRATCH * np.clip(sc_ / SCRATCH_N, 0, 1)
                            + SCRATCH_MORE * np.clip((sc_ - SCRATCH_N) / max(SCRATCH_MORE_N - SCRATCH_N, 1e-9), 0, 1)) * np.isin(pos, ["RB", "WR", "TE"])
    if QB_PRE_BAD:   # (Oliver 2026-11-24, Jalen Hurts "bad before injury") a QB on IR whose season before the injury
        # (3+ games) ran under QB_PRE_R of last season's PPR/g: the decline started before the injury; full dock QB_PRE_SPAN under it
        qb_ = (pos == "QB") * (R.injury.fillna("").values == "IR") * gec(col(R, "e_x_gp_cur"), 3, 2)   # IR: a lost season, not a week; a sample of 2-3 games phases in
        r_ = np.nan_to_num(col(R, "e_x_ppg_cur"), nan=99) / np.maximum(np.nan_to_num(col(R, "e_x_ppg_l0"), nan=0), 1e-9)
        T_["qb_pre_bad"] = -QB_PRE_BAD * qb_ * np.clip((QB_PRE_R - r_) / QB_PRE_SPAN, 0, 1) * (np.nan_to_num(col(R, "e_x_ppg_l0"), nan=0) > 0)
    # ---- round 7 middle tier (Oliver 2026-11-24); the volatility rules read this season's games (4+), not a summer guess ----
    gpc_ = np.nan_to_num(col(R, "e_x_gp_cur")); ppc_ = np.nan_to_num(col(R, "e_x_ppg_cur"))
    cvs_ = np.vstack([col(R, "e_x_cur_ppr_cv"), col(R, "e_x_l0_ppr_cv")])
    cv2_ = np.nansum(cvs_, axis=0) / np.maximum((~np.isnan(cvs_)).sum(0), 1)   # mean of the two seasons' weekly PPR variation
    if RB_PASS_YPC:   # (Chase Brown "YPC + pass first") an RB on a pass-first offense (run share under RB_PASS_RUN) with a middling
        # 2-season yards a carry (under RB_PASS_YPC_LO): his touches depend on a script he does not control
        tr_ = col(R, "e_x_team_run"); yp_ = col(R, "e_x_ypc_2y")
        T_["rb_pass_ypc"] = -RB_PASS_YPC * (pos == "RB") * gec(gpc_, 4, 2) * np.clip((RB_PASS_RUN - np.nan_to_num(tr_, nan=1)) / 0.015, 0, 1) \
            * np.clip((RB_PASS_YPC_LO - np.nan_to_num(yp_, nan=9)) / 0.15, 0, 1)
    if VOL_SPIKE and "spike" in T_:   # (Jameson Williams "too high bc volatility") a WR/TE whose weekly PPR swings (coefficient of variation,
        # this season and last) run past VOL_CV: his big weeks come with duds, so the big-game (spike) bonus counts less
        vs_ = np.isin(pos, ["WR", "TE"]) * (np.nan_to_num(col(R, "exp")) >= VOL_EXP) * gec(col(R, "e_x_duds_2y"), 5, 2) * ge(gpc_, 4, 2)
        T_["spike"] = np.where(T_["spike"] > 0, T_["spike"] * (1 - VOL_SPIKE * vs_ * np.clip((np.nan_to_num(cv2_) - VOL_CV) / 0.05, 0, 1)), T_["spike"])
    if TE_INCONS:   # (Sam LaPorta "inconsistent") a TE past his rookie year with swinging weeks (VOL_CV+) and 4+ duds in 2 seasons
        # ... not one with a lead target share (22%+: his floor is the volume, Isaiah Likely)
        T_["te_incons"] = -TE_INCONS * (pos == "TE") * (np.nan_to_num(col(R, "exp")) >= 1) * ge(col(R, "e_x_duds_2y"), 4, 2) * le(np.nan_to_num(col(R, "e_x_cur_tgt_share")), 0.22, 0.04, at=0.5) * gec(gpc_, 4, 2) \
            * np.clip((np.nan_to_num(cv2_) - VOL_CV + 0.05) / 0.1, 0, 1)
    if TE_VOL and "ceiling_lo" in T_:   # (Tyler Warren "held back by a bad team") a young TE (2 seasons or fewer) with an 18%+ target share
        # (6+ games): the volume is there, the big games come later; ceiling_lo eased
        tv_ = (pos == "TE") * (np.nan_to_num(col(R, "exp"), nan=9) <= 2) * gec(gpc_, 6, 2) * ge(col(R, "e_x_cur_tgt_share"), 0.18, 0.04)
        T_["ceiling_lo"] = T_["ceiling_lo"] * (1 - TE_VOL * tv_)
    if WR_LAPPED and "spike" in T_:   # (Rome Odunze "lapped by Burden") a WR outscored by a younger teammate WR by 30%+ (6+ games each,
        # more expected points too): the big-game bonus that props him is lifted by WR_LAPPED
        tm_ = pd.Series(np.nan_to_num(col(R, "e_x_dc_team"), nan=-1)); dt_ = pd.Series(R["date"].values if "date" in R else np.zeros(len(R)))
        G_ = pd.DataFrame(dict(d=dt_.values, t=tm_.values, ag=np.nan_to_num(col(R, "age"), nan=99), pp=ppc_, xf=np.nan_to_num(col(R, "e_x_cur_xfp_pg")), i=np.arange(len(R))))
        G_["gw"] = gec(gpc_, 6, 2); G_ = G_[(pos == "WR") & (tm_.values >= 0) & (G_.gw.values > 0)]
        lap_ = np.zeros(len(R))
        ga_, gx_, gp_, gw_, gi_ = G_.ag.values, G_.xf.values, G_.pp.values, G_.gw.values, G_.i.values
        for ix in _group_rows(G_, ["d", "t"]):          # each (date, team): plain arrays, no frame per row
            if len(ix) < 2: continue
            a_, x_, p_, w_, i_ = ga_[ix], gx_[ix], gp_[ix], gw_[ix], gi_[ix]
            for k in range(len(ix)):
                m = (a_ < a_[k]) & (x_ > x_[k])
                if m.any(): lap_[i_[k]] = float((ge(p_[m] / max(p_[k], 1e-9), 1.3, 0.2) * w_[m]).max()) * w_[k]   # outscored by 10-30%+ ramps in
        T_["spike"] = np.where(T_["spike"] > 0, T_["spike"] * (1 - WR_LAPPED * lap_), T_["spike"])
    if AW_SNAP and "aw_college" in T_:   # (Travis Hunter "just not playing on offense") the college-award bonus fades when he plays under
        # 30% of the offensive snaps (3+ games): the award was for a role he is not being given
        aw_ = gec(gpc_, 3, 2) * ~np.isnan(col(R, "e_x_cur_off_pct"))
        T_["aw_college"] = np.where(T_["aw_college"] > 0, T_["aw_college"] * (1 - AW_SNAP * aw_ * np.clip((0.3 - np.nan_to_num(col(R, "e_x_cur_off_pct"))) / 0.2, 0, 1)), T_["aw_college"])
    if AW_NFL_OLD and "aw_nfl" in T_:   # an All-Pro season says how good a back was, not how long he will last
        T_["aw_nfl"] = np.where(T_["aw_nfl"] > 0, T_["aw_nfl"] * (1 - AW_NFL_OLD * (pos == "RB") * np.clip((np.nan_to_num(col(R, "age")) - 30.0) / 1.5, 0, 1)), T_["aw_nfl"])
        if AW_WR_FORM:
            rw = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
            T_["aw_nfl"] = np.where(T_["aw_nfl"] > 0, T_["aw_nfl"] * (1 - AW_WR_FORM * (pos == "WR") * rw(col(R, "age"), 27, 28) * rw(col(R, "e_x_ppg_cur"), 17, 15) * rw(col(R, "e_x_gp_cur"), 5, 10)), T_["aw_nfl"])
    if "aw_nfl" in T_:   # ... and the same for a tight end, who lasts longer
        for ps_, (a0_, a1_, k_) in AW_NFL_AGES.items():
            T_["aw_nfl"] = np.where(T_["aw_nfl"] > 0, T_["aw_nfl"] * (1 - k_ * (pos == ps_) * np.clip((np.nan_to_num(col(R, "age")) - a0_) / (a1_ - a0_), 0, 1)), T_["aw_nfl"])
    if AW_NFL_YR and "aw_college" in T_:   # an NFL season outweighs the college award: a receiver past his rookie year at 1.8 -> 1.45 yards per route
        wy_ = np.isin(pos, ["WR"]) * (np.nan_to_num(col(R, "exp")) >= 1) * np.nan_to_num(np.clip((1.8 - col(R, "e_x_l0_yprr")) / .35, 0, 1))
        T_["aw_college"] = np.where(T_["aw_college"] > 0, T_["aw_college"] * (1 - AW_NFL_YR * wy_), T_["aw_college"])
    if CUFF_SMALL:   # (Emmett Johnson "too high for a two game sample") a backup RB (2nd+ on the depth chart) with 3 or fewer big games:
        # the spike and efficiency raises come from a few fill-in games, so they count CUFF_SMALL less
        cs_ = (pos == "RB") * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=0) >= 2) * lec(col(R, "e_x_big_games"), 3, 2)
        for k in ("spike", "efficiency"):
            if k in T_: T_[k] = np.where(T_[k] > 0, T_[k] * (1 - CUFF_SMALL * cs_), T_[k])
    if WR_SHOWN:   # (Antonio Williams "hasn't been amazing despite opportunity") a rookie WR with the snaps (60%+, 6+ games) and under
        # 9 PPR/g: the talent, big-game and opening raises are lifted by WR_SHOWN
        ws_ = (pos == "WR") * (np.nan_to_num(col(R, "exp")) == 0) * gec(gpc_, 6, 2) * ge(col(R, "e_x_cur_off_pct"), 0.6, 0.1) * le(ppc_, 9.0, 1.5)
        for k in ("wr_talent", "spike", "opening"):
            if k in T_: T_[k] = np.where(T_[k] > 0, T_[k] * (1 - WR_SHOWN * ws_), T_[k])
    if TE_R1_BOOM:   # (Kyle Pitts Sr., Oliver 2026-11-24) a top-10 NFL pick TE who has had a 35+ PPR game in the last two seasons:
        # the ceiling that got him drafted there has shown up, so the inconsistency docks say less
        T_["te_r1_boom"] = TE_R1_BOOM * (pos == "TE") * le(col(R, "e_x_draft_pick"), TE_R1_PICK, 6) * ge(col(R, "e_x_max_2y"), TE_R1_PTS, 5)
    if TWO_BAD and "spike" in T_:   # (Jordan Addison "bad for two years") a 4th-year+ WR under 10 PPR/g this season (5+ games) and last (8+):
        # two seasons of a middling role, so the big-game bonus counts less
        tb_ = (pos == "WR") * (np.nan_to_num(col(R, "exp")) >= 3) * gec(gpc_, 5, 2) * le(ppc_, 10, 0.6, at=0.5) * gec(col(R, "e_x_l0_games"), 8, 3) * le(col(R, "e_x_ppg_l0"), 10, 0.6, at=0.5)
        T_["spike"] = np.where(T_["spike"] > 0, T_["spike"] * (1 - TWO_BAD * tb_), T_["spike"])
        if TWO_BAD_DOCK: T_["two_bad"] = -TWO_BAD_DOCK * tb_
    if WR_TOP_TGT:   # (Michael Wilson "a top target held back by QB play") a WR with a 24%+ target share (6+ games): the team docks
        # (bad offense, bad QB) say less about him, the volume is his
        # and the role held last season too (12+ PPR/g): one heavy-volume year on a bad team is priced as such (Wan'Dale Robinson 2025)
        tt_ = (pos == "WR") * gec(gpc_, 6, 2) * ge(col(R, "e_x_cur_tgt_share"), 0.24, 0.03) * ge(col(R, "e_x_ppg_l0"), 12, 1.0, at=0.5)
        for k in ("team_q", "team_q_lo"):
            if k in T_: T_[k] = np.where(T_[k] < 0, T_[k] * (1 - WR_TOP_TGT * tt_), T_[k])
        if WR_TOP_TGT_UP:   # held back by his offense: his team's implied points this season (betting lines, the offense's expected output)
            # under WR_TOP_IMPL, about the league's bottom third, not its record, which a defense can carry (Oliver 2026-11-24: Minnesota).
            # A fixed bar, because a dated row cannot rank against teams not in the inputs that day
            T_["wr_top_tgt"] = WR_TOP_TGT_UP * tt_ * le(col(R, "e_x_team_implied_cur"), WR_TOP_IMPL, 1.0)
    if QB_LOST:   # (Kyler Murray "lost his job", Oliver 2026-11-24: "use the midseason trade for another team's starting QB") his team
        # traded in season for a QB who now starts (e_x_moved_cur, 1st on the chart) and he, the starter before (e_x_dc_prev 1), is off
        # the top: the team replaced him, so it is not a short injury absence. qb_bench (healthy only) is not doubled
        tmq_ = pd.Series(np.nan_to_num(col(R, "e_x_dc_team"), nan=-1)); dtq_ = pd.Series(R["date"].values if "date" in R else np.zeros(len(R)))
        newq_ = pd.Series(((pos == "QB") & (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1) & (np.nan_to_num(col(R, "e_x_moved_cur")) > 0)).astype(float))
        repl_ = (newq_.groupby([dtq_, tmq_]).transform("max").values > 0) & (tmq_.values >= 0)
        T_["qb_lost"] = -QB_LOST * (np.nan_to_num(T_.get("qb_bench", 0.0)) == 0) * ((pos == "QB") & (np.nan_to_num(col(R, "e_x_dc_rank"), nan=1) >= 2)
                                     & (np.nan_to_num(col(R, "e_x_dc_prev"), nan=9) == 1) & repl_ & ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]))
    if YU_DC and "young_upside" in T_:   # (Nicholas Singleton healthy scratches, Jalen Milroe / LeQuint Allen Jr. cut and buried) the young-upside
        # raise needs a path: a QB 3rd+ or RB/WR 4th+ on the depth chart, 6+ team games in, loses YU_DC of it
        dcr_ = np.nan_to_num(col(R, "e_x_dc_rank"), nan=0)
        yd_ = gec(col(R, "e_x_team_games_cur"), 6, 3) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (((pos == "QB") & (dcr_ >= 3)) | (np.isin(pos, ["RB", "WR"]) & (dcr_ >= 4)))
        T_["young_upside"] = np.where(T_["young_upside"] > 0, T_["young_upside"] * (1 - YU_DC * yd_), T_["young_upside"])
    if MID_TRADE and "replacement line" in T_:   # (Josh Downs to Kansas City, a good first game) traded in season (6+ games) to a contender
        # (65%+ wins): the contender bought him for a role, so the replacement-line dock eases
        mt_ = (pos == "WR") * gec(gpc_, 6, 3) * (np.nan_to_num(col(R, "e_x_moved_cur")) > 0) * ge(col(R, "e_x_team_win_cur"), 0.65, 0.1)
        T_["replacement line"] = np.where(T_["replacement line"] < 0, T_["replacement line"] * (1 - MID_TRADE * mt_), T_["replacement line"])
    if RET_GOOD and "availability" in T_:   # (Oliver 2026-11-24, Tank Dell) back from a lost season and producing: the missed
        # games are behind him, so most of the availability dock goes
        rg_ = le(np.nan_to_num(col(R, "e_x_l0_games"), nan=0), 3, 3) * gec(col(R, "e_x_gp_since_inj"), RET_GOOD_G, 2) \
            * ge(col(R, "e_x_ppg_since_inj"), RET_GOOD_PPG, 1.5) * (R.injury.fillna("").values == "") * (np.nan_to_num(col(R, "exp")) >= 1) \
            * (np.nan_to_num(col(R, "e_x_susp_last")) == 0)   # a suspension (Calvin Ridley 2023) is not an injury comeback
        T_["availability"] = np.where(T_["availability"] < 0, T_["availability"] * (1 - RET_GOOD * rg_), T_["availability"])
    if TWO_WAY_DEEP:
        two_ir = np.zeros(len(pos))
        if TWO_WAY_IR and "date" in R and "injury" in R:   # season over: on IR from late November to mid March
            d_ = pd.to_datetime(R.date).dt.dayofyear.values
            two_ir = np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * np.where(d_ < 75, 1.0, np.clip((d_ - 320) / 30.0, 0, 1)) * np.clip((X["two_way"] - .1) / .2, 0, 1)
        T_["two_way_deep"] = np.log(1 - TWO_WAY_DEEP) * X["two_way"] * (pos == "WR") * np.clip((np.nan_to_num(col(R, "e_x_dc_rank")) - 2) / 2.0, 0, 1) * np.maximum(1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 2.0, 0, 1),
            TWO_WAY_IR * two_ir)
    if SOPH_IDLE:
        si_ = np.isin(pos, ["RB", "WR", "TE"]) * (np.nan_to_num(col(R, "exp")) == 1) * np.maximum(np.clip((.35 - np.nan_to_num(col(R, "e_x_l0_off_pct"), nan=.0)) / .15, 0, 1), (pos == "WR") * np.clip((.11 - np.nan_to_num(col(R, "e_x_l0_tgt_share"), nan=.0)) / .03, 0, 1)) * np.clip((np.nan_to_num(col(R, "e_x_draft_pick"), nan=300.0) - 20) / 25.0, 0, 1) \
            * (1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 3.0, 0, 1)) * (1 - ge(col(R, "e_x_ppg_l0"), 7, 3)) * np.interp(raw, [60, 200], [0, 1])
        T_["soph_idle"] = np.log(1 - SOPH_IDLE) * si_
        T_["young_upside"] = np.where(T_["young_upside"] > 0, T_["young_upside"] * (1 - SOPH_UP * si_), T_["young_upside"])
    if THIRD_IDLE:
        yr_, tg_ = np.nan_to_num(col(R, "e_x_l0_yprr"), nan=0.0), np.nan_to_num(col(R, "e_x_l0_tgt_share"), nan=0.0)
        ti_ = np.where(pos == "RB", np.clip((.35 - np.nan_to_num(col(R, "e_x_l0_off_pct"), nan=.0)) / .15, 0, 1) * (1 - ge(col(R, "e_x_ppg_l0"), 6, 3)), (pos == "WR") * np.clip((1.3 - yr_) / .35, 0, 1) * np.clip((.17 - tg_) / .04, 0, 1)) \
            * (np.nan_to_num(col(R, "exp")) == 2) * (1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 3.0, 0, 1))
        T_["third_idle"] = np.log(1 - THIRD_IDLE) * ti_
        if THIRD_UP:
            up_ = np.fmax(ti_ * (pos == "RB") * np.clip((np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=120.0) - 36) / 24.0, 0, 1) * np.clip((.5 - np.nan_to_num(col(R, "e_x_cur_off_pct"))) / .15, 0, 1), (pos == "QB") * (np.nan_to_num(col(R, "exp")) == 2) * (1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 3.0, 0, 1)) * (np.nan_to_num(col(R, "e_x_moved_off")) > 0) * np.clip((9 - np.nan_to_num(col(R, "e_x_l0_games"))) / 4.0, 0, 1))
            T_["young_upside"] = np.where(T_["young_upside"] > 0, T_["young_upside"] * (1 - THIRD_UP * up_), T_["young_upside"])
    if THIRD_LATE:
        tl_ = third_late(R)
        T_["young_upside"] = np.where(T_["young_upside"] > 0, T_["young_upside"] * (1 - THIRD_LATE * tl_), T_["young_upside"])
    if TE_SLIDE:
        T_["te_slide"] = np.log(1 - TE_SLIDE) * te_slid(R)
    if SPIKE_OFF and "spike" in T_:
        so_ = (1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 3.0, 0, 1)) * (np.nan_to_num(col(R, "exp")) == 2) * np.clip((np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0) - 45) / 30.0, 0, 1)
        T_["spike"] = np.where(T_["spike"] > SPIKE_OFF, T_["spike"] - so_ * (T_["spike"] - SPIKE_OFF), T_["spike"])
    if SPIKE_SHARE and "spike" in T_:
        T_["spike"] = np.where(T_["spike"] > 0, T_["spike"] * (1 - SPIKE_SHARE * shared_summer(R, raw)), T_["spike"])
    if SPIKE_SECOND and "spike" in T_:
        T_["spike"] = np.where(T_["spike"] > 0, T_["spike"] * (1 - SPIKE_SECOND * second_back(R)), T_["spike"])
    if QB_DC1 and "availability" in T_:   # (Oliver 2026-11-24, Anthony Richardson named the Colts' starter) a healthy QB first on the
        # depth chart has the job now: part of the missed-games dock goes
        # ... a young (under 26) first-round QB: his team's investment, not a stopgap (Sam Darnold / Tommy DeVito 2024 were priced low)
        q1_ = (pos == "QB") * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1) * (R.injury.fillna("").values == "") \
            * le(col(R, "age"), 26, 1.0) * le(col(R, "e_x_draft_pick"), 32, 10)
        T_["availability"] = np.where(T_["availability"] < 0, T_["availability"] * (1 - QB_DC1 * q1_), T_["availability"])
    if WR_BAD:   # (Oliver 2026-11-24, Xavier Legette "replacement and bad") a 3rd-year+ WR/TE 4th+ on the depth chart, under 40% of the
        # snaps, under WR_BAD_PPG PPR/g this season (2+ games) and WR_BAD_L0 last season: no role and no sign of one
        wb_ = np.isin(pos, ["WR", "TE"]) * (np.nan_to_num(col(R, "exp")) >= 2) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=0) >= 4) \
            * le(col(R, "e_x_cur_off_pct"), 0.4, 0.1) * gec(col(R, "e_x_gp_cur"), 2, 2) \
            * le(col(R, "e_x_ppg_cur"), WR_BAD_PPG, 1.5) * le(col(R, "e_x_ppg_l0"), WR_BAD_L0, 1.5)
        T_["wr_bad"] = -WR_BAD * wb_
    _attach(R, T_, pos, raw)
    if DOCK_CAP > -90:
        ks = [k for k in T_ if k not in DOCK_KEEP]
        neg = sum(np.minimum(T_[k], 0) for k in ks)
        sc = np.where(neg < DOCK_CAP, DOCK_CAP / np.minimum(neg, -1e-9), 1.0) * np.isin(pos, DOCK_POS) + (1 - np.isin(pos, DOCK_POS))
        for k in ks: T_[k] = np.where(T_[k] < 0, T_[k] * sc, T_[k])
    _term_scale(R, T_, pos, v)
    for k, most in RULE_MAX_CUT.items():
        if k in T_:
            lo_ = np.log(1 - most); kn_ = lo_ / 2     # full to half the limit, then eases toward it
            T_[k] = np.where(T_[k] < kn_, lo_ + (kn_ - lo_) * np.exp((T_[k] - kn_) / (kn_ - lo_)), T_[k])
    v = v * np.exp(sum(T_.values()))
    # usage anchor: pull part of the way toward the value the current role implies (history-built values drift to what a player does now)
    w = p.get("anchor_w", 0.0) + p.get("anchor_old", 0.0) * X["near_wall"]       # older players: priced on what they do now
    ndz = p.get("ir_no_double", 0.0) * X["ir"]; z = np.where(np.isnan(X["xfp_zh"]), X["xfp_z"], (1 - ndz) * np.nan_to_num(X["xfp_z"]) + ndz * X["xfp_zh"])
    z = np.where(np.isnan(X["xfp_z"]) & (ndz == 0), np.nan, z)
    u = 50.0 * np.exp(p.get("anchor_slope", 0.5) * np.clip(np.nan_to_num(z, nan=0.0), -3, 12))
    v2 = np.where(np.isnan(z) | (w <= 0), v, np.exp((1 - w) * np.log(np.maximum(v, 1)) + w * np.log(u)))
    v3 = np.where(v2 > 2000, 2000 * (np.maximum(v2, 2000) / 2000) ** p["top_g"], v2)
    TF = final_terms(R, v3, p, X)
    TF["wr_backup"] = TF["wr_backup"] * (1 - p.get("comp_young", 0.0) * yw_) * lone_
    # round 6 (Oliver 2026-11-22, Kenneth Walker: "huge success in a new place this year"): a player on a new NFL team
    # this season (e_x_new_team) scoring NEW_HOME_PPG+ PPR a game more than last season over NEW_HOME_G+ games. Applied
    # after the top compression: it is a star-level jump the top end otherwise flattens (x2.4 in rules = x1.15 at $2,300)
    # round 6 (Oliver 2026-11-22, Puka > ARSB: "his competition is a very-aging Tae Adams, not a young stud Jamo"): the WR
    # target-room rule (wr_room) for a star WR, after the top compression (it flattens a rules-stage boost there)
    TF["wr_room_top"] = p.get("wr_room_top", 0.0) * X["wr_room"] * np.interp(v3, (2000.0, 2500.0), (0.0, 1.0))
    # round 6 (Oliver 2026-11-22, Chase > Puka: "proven success even with a QB change when Burrow went down"): a star
    # receiver who kept scoring in QB_PROOF_N+ games his team's usual QB did not start (4 seasons + this one), as a share
    # of his PPR a game with him (0.7 = none, 0.9 = full); after the top compression, $2,000-2,500 fade-in
    rq_ = np.nan_to_num(col(R, "e_x_ppg_alt_qb")) / np.maximum(np.nan_to_num(col(R, "e_x_ppg_main_qb")), 1)
    TF["qb_proof"] = p.get("qb_proof", 0.0) * np.isin(R.pos.values, ["WR", "TE"]) * (np.nan_to_num(col(R, "e_x_n_alt_qb")) >= QB_PROOF_N) \
        * np.clip((rq_ - 0.7) / 0.2, 0, 1) * np.interp(v3, (2000.0, 2500.0), (0.0, 1.0))
    # round 6 (Oliver 2026-11-22, Jefferson 2022 "at his peak, >= $3,500"): a WR under PEAK_AGE with two or more 16+ PPR
    # seasons in the last four, after the top compression (it flattens his rules value), $2,500-2,900 fade-in
    TF["young_peak"] = p.get("young_peak", 0.0) * (R.pos.values == "WR") * (np.nan_to_num(col(R, "age"), nan=30) < PEAK_AGE) \
        * (np.nan_to_num(col(R, "e_x_s16_4y")) >= PEAK_SEASONS) * np.interp(v3, PEAK_BAND, (0.0, 1.0))
    dppg = np.nan_to_num(col(R, "e_x_ppg_cur")) - np.nan_to_num(col(R, "e_x_ppg_l0"), nan=99)
    TF["new_home"] = p.get("new_home", 0.0) * np.nan_to_num(col(R, "e_x_new_team")) * (np.nan_to_num(col(R, "e_x_gp_cur")) >= NEW_HOME_G) \
        * np.clip((dppg - NEW_HOME_PPG) / 6.0, 0, 1) * np.interp(v3, NEW_HOME_V, [0, 1])
    # far-off #10 (CEH 2022-10-08, "TD spike, no huge weeks"): an RB scoring well over his expected points (TDs) on a
    # part-time role (under TD_SPIKE_SNAP of the snaps) early in a season (3-8 games) is lowered after the top compression
    # (TD_SPIKE, a log term; full at +4 PPR/g over expected, none at +2), fading in over TD_SPIKE_V
    oe_ = np.nan_to_num(col(R, "e_x_ppg_cur")) - np.nan_to_num(col(R, "e_x_cur_xfp_pg"), nan=99)
    gpf = np.nan_to_num(col(R, "e_x_gp_cur"))
    TF["td_spike"] = TD_SPIKE * (R.pos.values == "RB") * gec(gpf, 3, 2) * lec(gpf, 8, 3) * le(np.nan_to_num(col(R, "e_x_cur_off_pct"), nan=1), TD_SPIKE_SNAP, 0.08) \
        * np.clip((oe_ - 2.0) / 2.0, 0, 1) * np.interp(v3, TD_SPIKE_V, [0, 1])
    # (Oliver 2026-12-14, replacing a broader in-season WR Out dock: "a targeted rule ... based on multiple suspensions and
    # long out stints") a player who lost part of last season to a ban, has missed a large share of games to injury over
    # two years, and is out again now: one more stretch out on a record of them, so his price drops further. Ramps: the
    # banned share of last season 0.10 -> 0.30, the 2-year injury-missed rate 0.30 -> 0.50; tagged Out/Doubtful/IR/PUP.
    TF["susp_inj"] = SUSP_INJ * np.clip((np.nan_to_num(col(R, "e_x_susp_last")) - 0.1) / 0.2, 0, 1) \
        * np.clip((np.nan_to_num(col(R, "e_x_inj_rate_2y")) - 0.3) / 0.2, 0, 1) * np.isin(R.injury.fillna("").values, ["Out", "Doubtful", "IR", "PUP"])
    # Without a ban: a receiver who missed 30-50%+ of his games to injury over two years and is Out again in season
    # (soft-tissue repeaters: Kadarius Toney, Treylon Burks, Chris Godwin Jr.; 56 receivers). The league sold Toney, Out in
    # Nov 2022, for a 3rd + 4th; this keeps trade metric 10 that a broad WR Out dock had held.
    TF["inj_record"] = INJ_RECORD * np.clip((np.nan_to_num(col(R, "e_x_inj_rate_2y")) - 0.3) / 0.2, 0, 1) \
        * np.isin(R.injury.fillna("").values, ["Out", "Doubtful"]) * (1 - np.nan_to_num(col(R, "e_x_offseason"))) * np.isin(pos, INJ_RECORD_POS) \
        * (1 - np.clip((np.nan_to_num(col(R, "e_x_susp_last")) - 0.1) / 0.2, 0, 1))   # the ban version above replaces it, never stacks
    _term_scale(R, TF, pos, v3)
    out = v3 * np.exp(sum(TF.values()))
    # round 6 (Oliver 2026-11-22, Penix: "inflate the base value by a 3rd for every QB under contract for next year, with
    # a full hold on the starting job when healthy, averaging 10+ a game as the starter"): a superflex starter with a
    # job next year is a roster asset whatever his injuries; adds QB_START_ADD dollars (about a 3rd) to his value
    gq_ = np.nan_to_num(col(R, "e_x_gp_cur"))
    snp_ = np.nan_to_num(blend(gq_, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct")))
    qpp_ = np.nan_to_num(blend(gq_, col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0"), fill=0.0))
    qs_ = (R.pos.values == "QB") * (np.nan_to_num(col(R, "e_x_contract_left"), nan=-1) >= 1) * gef(snp_, QB_START_SNAP, 0.1) * gef(qpp_, QB_START_PPG, 2.0)
    out = flo(out, QB_START_FLOOR, qs_) if QB_START_FLOOR else out + QB_START_ADD * qs_   # floor variant: at least a 3rd
    # round 6 (far-off #6, Malcolm Brown 2020 "won the RB job: worth 75+"): an RB who has just taken the job (this season
    # 55%+ of the snaps, 25+ points over last season's) is worth at least RB_JOB_FLOOR, a multiplier cannot lift a $2 body
    sj_ = np.nan_to_num(col(R, "e_x_cur_off_pct")); s0j = np.nan_to_num(col(R, "e_x_l0_off_pct"))
    # (Oliver 2026-11-24, Dameon Pierce: 3 games as the lead, now 5th on the depth chart) the job won must still be his: depth chart rank <= JOB_DC
    job_ = (R.pos.values == "RB") * (np.nan_to_num(col(R, "e_x_gp_cur")) >= 1) * gef(sj_, 0.55, 0.1) * gef(sj_ - s0j, 0.25, 0.1) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=0) <= JOB_DC)
    out = flo(out, RB_JOB_FLOOR, job_)
    if CUFF_PROVEN_FLOOR:   # (Oliver 2026-11-24, Brian Robinson Jr. behind Bijan Robinson: "has shown he can handle the role") a back who
        # has finished top-CUFF_PROVEN_RANK at RB in the last 4 seasons, under CUFF_PROVEN_AGE, now his team's RB2/RB3: a handcuff who can carry the job
        cp_ = (R.pos.values == "RB") * lef(col(R, "e_x_best_rank_4y"), CUFF_PROVEN_RANK, 8) * lef(col(R, "age"), CUFF_PROVEN_AGE, 1.0) \
            * np.isin(np.nan_to_num(col(R, "e_x_dc_rank"), nan=0), [2, 3]) \
            * (1 - CUFF_THIRD * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=0) == 3) * np.clip((0.3 - np.nan_to_num(np.fmax(col(R, "e_x_l0_off_pct"), col(R, "e_x_cur_off_pct")), nan=1.0)) / 0.1, 0, 1))
        # ... behind a star (the team's RB1 at CUFF_PROVEN_LEAD+ stats base): the long-term handcuff to a lead worth protecting
        tm_ = pd.Series(np.nan_to_num(col(R, "e_x_dc_team"), nan=-1)); dt_ = pd.Series(R["date"].values if "date" in R else np.zeros(len(R)))
        l1_ = pd.Series(np.where((R.pos.values == "RB") & (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1), np.nan_to_num(col(R, "V_raw")), 0.0))
        cp_ = cp_ * gef(np.log(np.maximum(l1_.groupby([dt_, tm_]).transform("max").values, 1)), np.log(CUFF_PROVEN_LEAD), 0.3) * (tm_.values >= 0)
        out = flo(out, CUFF_PROVEN_FLOOR, cp_)
    if QB_PAID_FLOOR:   # (Oliver 2026-11-24, Baker Mayfield "a big boost for his contract") a starting QB signed 2+ more years, under 34
        qp_ = (R.pos.values == "QB") * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1) * (np.nan_to_num(col(R, "e_x_contract_left"), nan=0) >= 2) \
            * lef(col(R, "age"), 34, 1.0) * (np.nan_to_num(col(R, "exp")) >= 3) * lef(col(R, "e_x_best_rank_4y"), 6, 4)   # a proven top-6 QB (not Derek Carr 2023)
        out = flo(out, QB_PAID_FLOOR, qp_)
    if QB_YOUNG_FLOOR:   # (J.J. McCarthy "started long enough to get a job elsewhere") a young first-round QB first on the chart, 12+ games over 2 seasons
        qy_ = (R.pos.values == "QB") * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1) * lef(col(R, "age"), 26, 1.0) \
            * lef(col(R, "e_x_draft_pick"), 32, 10) * gec(np.nan_to_num(col(R, "e_x_gp_cur")) + np.nan_to_num(col(R, "e_x_l0_games")), 12, 3)
        out = flo(out, QB_YOUNG_FLOOR, qy_)
    if WR_ROLE_FLOOR:   # (Jalen Coker "his good first half should keep him in the high 3 / low 2") a young WR with a starter's role producing
        wf_ = (R.pos.values == "WR") * lef(col(R, "age"), 26, 1.0) * gec(col(R, "e_x_gp_cur"), 8, 2) \
            * gef(col(R, "e_x_cur_off_pct"), 0.7, 0.1) * gef(col(R, "e_x_cur_tgt_share"), 0.18, 0.04) * gef(col(R, "e_x_ppg_cur"), 10, 2) \
            * gef(col(R, "e_x_cur_xfp_pg"), WR_ROLE_XFP, 1.5)   # (Oliver 2026-11-24, Tre Tucker 2025 traded for $2) the role is the usage: expected PPR/g, not TD-padded points
        out = flo(out, WR_ROLE_FLOOR, wf_)
    if RB_PROD_FLOOR:   # (Jaylen Warren "WAY too low ... same as Hubbard but not quite as good") a lead RB having a top-12 season
        # is a starter for any contender this year and next, whatever his age discount says
        rp_ = (R.pos.values == "RB") * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1) * lef(col(R, "age"), 30, 1.0) \
            * gec(col(R, "e_x_gp_cur"), 8, 2) * gef(col(R, "e_x_ppg_cur"), RB_PROD_PPG, 2) * (R.injury.fillna("").values == "")
        # (Oliver 2026-11-24, Tony Pollard) at 29+ a big season is more likely a one-year thing, and more so the later it gets
        rpf_ = RB_PROD_FLOOR * (1 - gef(col(R, "age"), RB_PROD_OLD_AGE, 1.0) * RB_PROD_OLD * np.clip(np.nan_to_num(col(R, "e_x_team_games_cur")) / 17.0, 0, 1))
        out = flo(out, rpf_, rp_)
    if MID_TRADE_FLOOR:   # (Josh Downs to Kansas City) a contender traded for him in season, for a role
        mf_ = (R.pos.values == "WR") * gec(col(R, "e_x_gp_cur"), 6, 2) * (np.nan_to_num(col(R, "e_x_moved_cur")) > 0) \
            * gef(col(R, "e_x_team_win_cur"), 0.65, 0.1) * (R.injury.fillna("").values == "") \
            * lef(col(R, "age"), 30, 1.0)   # a 30+ deadline pickup is a rental (Keenan Allen 2026, 34)
        out = flo(out, MID_TRADE_FLOOR, mf_)
    if ROOKIE_SMALL_CAP:   # (Oliver 2026-11-24, Fernando Mendoza "too high for two career games ... around the 1.01, but no more")
        # a rookie this few games in has shown too little to be worth more than the best unknown rookie: the next class's 1.01 that day
        from lotg_support import faab_pick_schedule as PS
        sch_ = PS.load(); dts_ = pd.to_datetime(pd.Series(R["date"].values if "date" in R else [pd.Timestamp.today()] * len(R)))
        c101_ = {}
        for d_ in dts_.unique():
            d_ = pd.Timestamp(d_); y_ = d_.year + (1 if d_.month >= 8 else 0)   # the next league draft's class (it is held in July)
            c101_[d_] = sch_.table(y_, d_).get("1.01", np.inf)
        cap_ = dts_.map(c101_).values.astype(float)
        rs_ = (np.nan_to_num(col(R, "exp"), nan=9) == 0) * le(np.nan_to_num(col(R, "e_x_gp_cur")), ROOKIE_SMALL_G + 0.5, 3) \
            * ge(col(R, "e_x_team_games_cur"), 4, 3)
        out = cap(out, cap_, rs_)
    if OLD_CAP:   # (Travis Kelce "seconds from retirement") a non-QB 36 or older: one season left at most, a 3rd at best
        out = cap(out, OLD_CAP, (R.pos.values != "QB") * ge(col(R, "age"), OLD_CAP_AGE, 1.0))
    # round 6 (Oliver: far-off trades must go under 100%): a proven producer is never a free body in a trade. The
    # league never trades a player who scored PROVEN_PPG+ PPR/g over a real sample (this season from 4 games, else
    # last season from 8) for nothing: he is worth at least PROVEN_FLOOR (a late pick), under age PROVEN_AGE
    pg_ = np.nan_to_num(col(R, "e_x_gp_cur")) >= 4
    ppv = np.nan_to_num(blend(col(R, "e_x_gp_cur"), col(R, "e_x_ppg_cur"), np.nan_to_num(col(R, "e_x_ppg_l0")) * gec(col(R, "e_x_l0_games"), 8, 3), g0=4))
    pr_ = np.isin(R.pos.values, ["RB", "WR", "TE", "QB"]) * gef(ppv, PROVEN_PPG, 1.0) * lef(col(R, "age"), PROVEN_AGE, 1.0)
    if PROVEN_FLOOR: out = flo(out, PROVEN_FLOOR * np.clip((ppv - PROVEN_PPG) / 2.0 + 0.5, 0.5, 1.0), pr_)
    # round 6 (depth charts): the team's own chart sets a floor under two roles a multiplier can take to nothing
    dcr2 = col(R, "e_x_dc_rank"); tgc = np.nan_to_num(col(R, "e_x_team_games_cur"))
    imp_ = np.nan_to_num(blend(tgc, col(R, "e_x_team_implied_cur"), col(R, "e_x_team_implied_l0")))
    if DC2_FLOOR: out = flo(out, DC2_FLOOR, (R.pos.values == "RB") * (dcr2 == 2) * gef(imp_, DC2_IMPL, 1.0))
    if DC1_FLOOR:
        c1 = np.isin(R.pos.values, ["RB", "WR", "TE"]) * (dcr2 == 1) * gec(tgc, DC1_G, 2) * gef(col(R, "e_x_team_win_cur"), DC1_WIN, 0.1) * (R.injury.fillna("").values == "")
        out = flo(out, np.where(R.pos.values == "TE", DC1_TE_FLOOR, DC1_FLOOR), c1)   # TE: DC1_TE_FLOOR (Oliver 2026-11-24, Gesicki / Engram / Strange)
    if VET_RB_FLOOR:
        vr_ = (R.pos.values == "RB") * gef(col(R, "age"), VET_RB_AGE, 1.0) * gec(col(R, "e_x_gp_cur"), VET_RB_G, 2) \
            * gef(col(R, "e_x_cur_off_pct"), VET_RB_SNAP, 0.1) * gef(col(R, "e_x_ppg_cur"), VET_RB_PPG, 1.5) \
            * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) \
            * ge(np.fmax(np.nan_to_num(col(R, "e_x_l0_xfp_share")), np.nan_to_num(col(R, "e_x_l1_xfp_share"))), VET_RB_PEAK, 0.01, at=0.5)   # narrow: Oliver ruled out Singletary 2024 (14.7%)
        # (Oliver 2026-11-24, Rhamondre Stevenson dragged down by a game played hurt on a snap count) with VET_RB_SINCE the
        # floor reads the better of this season's PPR/g and his PPR/g since his last missed week (4+ games: his healthy stretch)
        pf_ = np.nan_to_num(col(R, "e_x_ppg_cur"))
        if VET_RB_SINCE: pf_ = pf_ + gec(col(R, "e_x_gp_since_inj"), 4, 2) * np.maximum(np.nan_to_num(col(R, "e_x_ppg_since_inj")) - pf_, 0)
        vf_ = np.minimum(VET_RB_FLOOR + VET_RB_STEP * (pf_ - VET_RB_PPG), VET_RB_CAP)
        out = flo(out, np.maximum(vf_, 0), vr_)
    if TGT_FLOOR:
        tr_ = (R.pos.values == "WR") * lef(col(R, "age"), TGT_ROLE_AGE, 1.0) * gec(col(R, "e_x_gp_cur"), TGT_ROLE_G, 2) \
            * gef(col(R, "e_x_cur_xfp_pg"), TGT_ROLE_XFP, 1.5) * gef(col(R, "e_x_cur_tgt_share"), TGT_ROLE_SH, 0.04) \
            * gef(col(R, "e_x_cur_off_pct"), TGT_ROLE_SNAP, 0.1) * (R.injury.fillna("").values == "") \
            * gec(np.nan_to_num(col(R, "e_x_team_games_cur")) - np.nan_to_num(col(R, "e_x_gp_cur")), TGT_ROLE_MISS, 2)
        out = flo(out, TGT_FLOOR, tr_)
    if YP_FLOOR:
        g0_, g1_ = np.nan_to_num(col(R, "e_x_l0_games")), np.nan_to_num(col(R, "e_x_l1_games"))
        best_ = np.fmax(np.where(g0_ >= 8, np.nan_to_num(col(R, "e_x_ppg_l0")), 0), np.where(g1_ >= 8, np.nan_to_num(col(R, "e_x_ppg_l1")), 0))
        cur_ok_ = 1 - gec(col(R, "e_x_gp_cur"), 4, 2) * lef(col(R, "e_x_ppg_cur"), YP_CUR, 1.5)
        yp_ = (R.pos.values == "WR") * lef(col(R, "age"), YP_AGE, 1.0) * gef(best_, YP_PPG, 1.5) * gec(g0_, YP_G, 2) \
            * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=1) <= 3) * (R.injury.fillna("").values == "") * cur_ok_
        out = flo(out, np.minimum(YP_FLOOR + YP_STEP * np.maximum(best_ - YP_PPG, 0), YP_CAP), yp_)
    if PEAK_WIN_FLOOR:
        pw_ = np.isin(R.pos.values, ["WR", "TE"]) * lef(col(R, "e_x_best_rank_4y"), PEAK_WIN_RANK, 6) * lef(col(R, "age"), PEAK_WIN_AGE, 1.0) \
            * gef(col(R, "e_x_team_win_cur"), PEAK_WIN_WIN, 0.1) * gec(col(R, "e_x_team_games_cur"), 6, 2) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) <= 3) \
            * gef(col(R, "e_x_ppg_cur"), PEAK_WIN_PPG, 1.5) * (R.injury.fillna("").values == "")
        out = flo(out, PEAK_WIN_FLOOR, pw_)
    if HEIR_FLOOR and "e_x_dc_won2" in R:
        hr_ = (R.pos.values == "RB") * (np.nan_to_num(col(R, "exp"), nan=9) <= HEIR_EXP) * lef(col(R, "age"), 27, 1.0) \
            * (np.nan_to_num(col(R, "e_x_dc_won2")) == 1) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 2) * gef(col(R, "e_x_comp_age"), HEIR_LEAD_AGE, 1.0) \
            * gec(col(R, "e_x_team_games_cur"), 4, 2) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"])
        if HEIR_SHOWN:   # (Oliver 2026-11-24, Trevor Etienne / Corey Kiner "hasn't shown anything") the heir has to have shown something
            hr_ = hr_ * gec(col(R, "e_x_gp_cur"), 3, 2) * np.fmax(gef(col(R, "e_x_cur_off_pct"), 0.2, 0.03), gef(col(R, "e_x_ppg_cur"), 4, 0.5))   # narrow: Oliver named the near misses (Kiner 16% / 3.5)
        out = flo(out, HEIR_FLOOR, hr_)
    if INJ_AHEAD_FLOOR and "e_x_dc_team" in R:
        tm_ = np.nan_to_num(col(R, "e_x_dc_team"), nan=-1); rk_ = np.nan_to_num(col(R, "e_x_dc_rank"), nan=99); bp_ = np.nan_to_num(col(R, "e_x_bodyparts_3y"))
        K = pd.DataFrame(dict(d=R.date.values, t=tm_, p=R.pos.values, r=rk_, b=bp_)); K = K[(K.t >= 0) & (K.b >= INJ_AHEAD_PARTS) & (K.r < 99)]
        best = K.groupby(["d", "t", "p"]).r.min()          # the highest-ranked fragile WR on each chart
        fr_ = pd.Series(list(zip(R.date.values, tm_, R.pos.values))).map(best).values.astype(float)
        ia_ = (R.pos.values == "WR") * np.isin(rk_, [2, 3]) * (np.nan_to_num(fr_, nan=99) < rk_) * gec(col(R, "e_x_gp_cur"), 6, 2) \
            * gef(col(R, "e_x_cur_off_pct"), INJ_AHEAD_SNAP, 0.1) * gef(col(R, "e_x_ppg_cur"), INJ_AHEAD_PPG, 1.5) * (R.injury.fillna("").values == "")
        out = flo(out, INJ_AHEAD_FLOOR, ia_)
    if LOW_ADD:
        lp_ = np.nan_to_num(blend(col(R, "e_x_gp_cur"), col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0"), g0=4, fill=0.0))
        out = out + LOW_ADD * np.exp(-out / LOW_S) * np.isin(R.pos.values, ["RB", "WR", "TE", "QB"]) * gef(lp_, LOW_PPG, 1.5)
    # (Oliver 2026-11-23: "increase WR fade over 3600 even more", Jaxon Smith-Njigba about $3,750 on Oct 24) a WR above
    # $3,600 keeps only WR_TOP of the excess: an elite WR stands less far above the next tier than an elite RB or QB
    if WR_TOP < 1: out = np.where((R.pos.values == "WR") & (out > WR_TOP_AT), WR_TOP_AT + (out - WR_TOP_AT) * WR_TOP, out)
    # (Oliver 2026-11-24: "older RBs seem inflated a bit", Jonathan Taylor / James Cook / Christian McCaffrey) an RB past
    # RB_OLD_TOP_AGE above RB_OLD_TOP_AT keeps only RB_OLD_TOP of the excess: the league pays less for the years he has left
    if RB_OLD_TOP < 1:
        ro_ = (R.pos.values == "RB") * ge(col(R, "age"), RB_OLD_TOP_AGE, 1.0)
        out = out - ro_ * np.maximum(out - RB_OLD_TOP_AT, 0) * (1 - RB_OLD_TOP)
    # (Oliver 2026-11-24, Kyren Williams ceding work to Blake Corum) an RB valued RB_CEDE_AT+ whose team has a younger RB
    # with RB_CEDE_SH+ of his share of the team's expected points this season (4+ games each): the younger back is taking
    # the job over, so he is docked RB_CEDE (fading in over the next 0.2 of share)
    if RB_CEDE:
        tm_ = pd.Series(np.nan_to_num(col(R, "e_x_dc_team"), nan=-1)); dt_ = pd.Series(R["date"].values if "date" in R else np.zeros(len(R)))
        sh_ = np.where(np.nan_to_num(col(R, "e_x_gp_cur")) >= 4, np.nan_to_num(col(R, "e_x_cur_xfp_share")), 0.0)
        ag_ = np.nan_to_num(col(R, "age"), nan=99); rb_ = R.pos.values == "RB"
        G_ = pd.DataFrame(dict(d=dt_.values, t=tm_.values, sh=np.where(rb_, sh_, 0.0), age=ag_))
        ced_ = np.zeros(len(R))
        # per (date, team): for each RB, the largest share held by a younger RB on the team
        G_["i"] = np.arange(len(R)); G_ = G_[rb_ & (tm_.values >= 0)]
        ga_, gs_, gi_ = G_.age.values, G_.sh.values, G_.i.values
        for ix in _group_rows(G_, ["d", "t"]):          # each (date, team): plain arrays, no frame per row
            if len(ix) < 2: continue
            a_, s_, i_ = ga_[ix], gs_[ix], gi_[ix]
            for k in range(len(ix)):
                m = a_ < a_[k]
                if m.any() and s_[k] > 0: ced_[i_[k]] = s_[m].max() / s_[k]
        out = out * np.exp(-RB_CEDE * rb_ * ge(np.log(np.maximum(out, 1)), np.log(RB_CEDE_AT), 0.2) * np.clip((ced_ - RB_CEDE_SH) / 0.2, 0, 1))
    # (Oliver 2026-11-24, Malik Nabers too low: "increase giants premium for players over X") the Giants premium for a
    # player whose value is past NYG_TOP_AT (the NYG_UP band fades out at a $600 stats base)
    if NYG_TOP:
        out = out * (1 + NYG_TOP * (np.nan_to_num(col(R, "e_x_nyg")) > 0) * ge(np.log(np.maximum(out, 1)), np.log(NYG_TOP_AT), 0.2))
    # ---- readiness-scoreboard candidates (all off at 0)
    if QB_DEPTH or PROD_LOW or ROOKIE_LOW or RBTE_DEPTH or ROLE_JUMP:
        lo_ = np.log(np.maximum(out, 1.0)); pz_ = R.pos.values
        band = lambda a, b: np.interp(lo_, np.log([a, b]), [1.0, 0.0])      # 1 under a, fading out to 0 at b (log dollars)
        gpc_ = np.nan_to_num(col(R, "e_x_gp_cur"))
        if QB_DEPTH:   # a superflex team starts 2 of 32 QBs' jobs; a QB without one is a bye-week fill (cuts, $0 pickups, trades: QBs too high at the low end)
            snp_ = np.nan_to_num(blend(gpc_, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct"), g0=3), nan=0.0)
            st_ = np.fmax((np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1).astype(float), ge(snp_, 0.6, 0.2))
            out = out * np.exp(-QB_DEPTH * (pz_ == "QB") * band(*QBD_BAND) * (1 - st_))
        if PROD_LOW:   # a cheap player with no usage this season is a free agent in waiting (cuts: low expected points get cut beyond value)
            xf_ = np.nan_to_num(blend(gpc_, col(R, "e_x_cur_xfp_pg"), col(R, "e_x_l0_xfp_pg"), g0=3), nan=0.0)
            out = out * np.exp(-PROD_LOW * (pz_ != "QB") * gec(gpc_, 2, 2) * band(*PRODL_BAND) * np.clip((PROD_MID - xf_) / 6.0, 0, 1))
        if ROLE_JUMP:
            out = out * np.exp(ROLE_JUMP * (pz_ != "QB") * band(100, 400) * np.clip((np.nan_to_num(col(R, "e_x_snap_jump")) - 0.15) / 0.2, 0, 1)
                               * (R.injury.fillna("").values == ""))
        if RBTE_DEPTH:
            snr_ = np.nan_to_num(blend(gpc_, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct"), g0=3), nan=0.0)
            dcr_ = np.nan_to_num(col(R, "e_x_dc_rank"), nan=9)
            out = out * np.exp(RBTE_DEPTH * np.isin(pz_, ["RB", "TE"]) * band(50, 300) * ((dcr_ >= 2) & (dcr_ <= 3)) * ge(snr_, 0.2, 0.1)
                               * (R.injury.fillna("").values == ""))
        if ROOKIE_LOW:   # the league bids on the rookies its draft passed over (waiver bids: rookies +0.44 log beyond value)
            out = out * np.exp(ROOKIE_LOW * (np.nan_to_num(col(R, "exp"), nan=9) == 0) * band(100, 400) * np.nan_to_num(col(R, "e_x_league_undrafted")))
    if explain:
        return out, dict(T_, **TF), dict(base=raw, curve=v0, vet=v1, rules=v, anchor=v2, top=v3, final=out)
    return out

# ------------------------------------------------------------------ inputs and evidence
REG_KEYS = ["young_peak", "qb_proof", "wr_room_top", "flop_r1", "rb_role", "boom_rate_lo", "rb_pass_team", "contract_old", "contract_boom", "ceiling_lo", "new_home", "comp_young", "wr_adv", "soph_fall", "wr_room", "summer_old", "cutdown", "rb_hold", "rb_old_hi", "tgt_lead", "young_boom", "rb_touch", "te_slide", "qb_tough", "qb_ypg", "vet_floor", "rb_duds", "wr_band", "qb_band", "rb_band", "rb_inj", "spike_vet_rb", "qb_inj", "wr_backup", "wr_clean_old", "r1_wr", "rookie_r1", "te_top3", "young_elite", "young_upside", "wr_pair", "overtaken", "qb_paid", "team_q_lo", "te_one_off", "undrafted", "cheap_deal", "draft_comp", "rookie_backup", "fresh_start", "boom_week", "qb_starter", "qb_pedigree", "ir_no_double", "qb_opening", "young_starter", "carry", "one_game", "boom_bust", "td_dep", "off_field", "summer", "te_line", "te_soft", "te_relief", "old_cliff", "rec_age", "avail_up", "share_age", "anchor_old", "rookie_day3", "vet_move", "ypc_bad", "regress", "duds", "peak_share", "slump", "journeyman", "bust", "rb_multi", "wr_talent", "pick_boom", "rb_age",
            "rookie_capital", "alpha", "availability", "efficiency", "opening", "team_q", "new_team_burst", "share_talent", "recurring", "steady", "pedigree",
            "elite_streak", "track", "qb_quality", "spike", "team_up", "severe", "qb_lo", "qb_hi", "rb_lo", "rb_hi", "wr_lo", "wr_hi", "usage", "youth_usage",
            "youth_role", "te_lo", "te_hi", "inj_ir", "inj_out", "prone", "two_way", "aw_college", "aw_nfl"]
W_TRADES, W_CUTS = 3.0, 3.0      # trade/cut history counts more than one person's calls


def load_inputs(data=DATA):
    R = pd.read_csv(Path(data) / "inputs.csv", dtype={"sid": str, "injury": str, "wr_mate": str}, keep_default_na=False, na_values=[""]).copy()   # copy: read_csv keeps one block per column, and every column added to that warns "highly fragmented"
    R["injury"] = R.injury.fillna("")
    return team_now(R)


def team_now(R):
    """round 6 (Samuel 2024 read Washington's 4-13): last season's team quality is the team he is on now, not the one
    he played for (a player who moved in the offseason is judged by his new team; once he has played this season the
    team he played for stands, as before). Every path that values rows applies it: load_inputs (the fit, the board)
    and faab_history.finished_values (history.csv, the build's FAAB Value columns); R is changed in place."""
    if TEAM_NOW:
        for a, b in (("e_x_team_win_l0", "e_x_tnow_win_l0"), ("e_x_team_implied_l0", "e_x_tnow_implied_l0")):
            if a in R and b in R: R[a] = R[b].where(R[b].notna() & (R[a].notna() | TEAM_NOW_ROOKIE) & ~(R.get("e_x_gp_cur", pd.Series(0, index=R.index)).fillna(0) > 0), R[a])   # a rookie (no team last season) keeps none unless TEAM_NOW_ROOKIE
    return season_over(R)


#  SEASON_ROLL    days after kickoff when a finished season's games become "last season's" (faab_features): late January
#  ROOK_COMP_DAYS (Oliver 2026-12-26, "the offseason variance is suspect") a drafted rival's cut belongs to the season they shared. Once that season is over his own
#                 numbers show who won the job, so the cut fades over this many days instead of growing back to full size until March (Jaylen Warren and Rhamondre
#                 Stevenson, February 2026: his kept workload stopped counting the day the season rolled over). A second-year player never starts paying for a
#                 rival drafted during his own first season (Ladd McConkey, February 2026: $1,000 -> $330 -> $1,300 with no news)
PRE_IN, HEIR_IN, VAC_IN = (22, 62), (90, 152), (121, 152)
SEASON_ROLL, ROOK_COMP_DAYS = 140, 30.0
ROOK_OVER = False          # True also ends his rookie-without-a-game rules then, not on February 1: smoother, but prices at the end of the rookie year follow later production a little worse (c54)
ROOK_COMP = ("e_x_rookie_backup", "e_x_draft_comp", "e_x_draft_comp_r1")


# BANNED_SIGNED  (thirty-second round, 2026-12-28) a suspended player is on his team's books: he counts neither as unsigned nor as a player with no NFL team (Calvin Ridley,
#                September to October 2022, banned for the season with a year left on his Atlanta deal: $825 to $4, and $1,044 on the day of his trade)
BANNED_SIGNED = True
# IR_LEAD_KEPT the backup keeps the lift for a lead back on injured reserve for the first 30 days of that stay (none at 37), also once the weekly chart has dropped the lead back: he must
#              miss four games, and nobody has taken the job from him yet (Tyler Allgeier, October 29, 2022, for Cordarrelle Patterson). After that the chart shows who has the job
IR_LEAD_KEPT = True
# STARTED2     share of the benched-passer cut waived for one the chart lists second who started his team's last game (x_started2, see started_second): the first chart of a week can still show the
#              order from before the injury (Justin Fields, September 27, 2024, ahead of a hurt Russell Wilson)
STARTED2 = 1.0


def banned(R):
    """1 while he is suspended (BANNED_SIGNED)"""
    return BANNED_SIGNED * (np.nan_to_num(np.asarray(col(R, "e_x_suspended"), dtype=float)) > 0) * 1.0


def started_all(R):
    """January to March: 1 for one who played every game of the season just over, 0 at BENCH_FULL[0] of them; 0 for the rest of the year"""
    if not BENCH_FULL or "date" not in R or "e_x_l0_games" not in R or "e_x_team_games_cur" not in R: return np.zeros(len(R))
    d = pd.to_datetime(R.date).dt; z = lambda c: np.nan_to_num(np.asarray(col(R, c), float)); tg = z("e_x_team_games_cur")
    full = np.where(tg >= 16, z("e_x_gp_cur") / np.maximum(tg, 1), np.where(tg < 1, z("e_x_l0_games") / np.where(d.year.values <= 2021, 16.0, 17.0), 0.0))      # the season's own numbers until they roll over in late January
    return (d.month.values <= 3) * np.clip((full - BENCH_FULL[0]) / (BENCH_FULL[1] - BENCH_FULL[0]), 0, 1)


def started_second(R):
    """x_ir_team, x_ir_fresh: the team of a lead back on injured reserve and how fresh that stay is (see IR_LEAD_KEPT). x_picked_up: see PICKED_UP.
    x_started2: 1 while he started his last game (90%+ of his usual snaps, within 8 days) though the chart had listed him second, for up to three weeks: the chart is behind"""
    if "sid" not in R or "e_x_dc_rank" not in R or not len(R): return
    dn = pd.to_datetime(R["date"]).values.astype("datetime64[D]").astype(np.int64); sid = R["sid"].astype(str).values; o = np.lexsort((dn, sid)); ss, dd = sid[o], dn[o]; z = lambda c, n: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[o]
    if "e_x_league_undrafted" in R:      # x_picked_up: a rookie nobody drafted, added in the last three days before kickoff (his base still has the summer in it)
        u = z("e_x_league_undrafted", 0); same = np.r_[False, (ss[1:] == ss[:-1]) & (np.diff(dd) <= 4)]; hit = np.where(same & (np.r_[0, u[:-1]] > .5) & (u <= .5), dd, -10 ** 6); ko = np.array(sorted(pd.Timestamp(v).to_datetime64().astype("datetime64[D]").astype(np.int64) for v in _kickoffs().values()))
        left = ko[np.minimum(np.searchsorted(ko, dd), len(ko) - 1)] - dd; b = np.empty(len(o)); hit = pd.Series(hit).groupby(ss).cummax().values; b[o] = ((dd - hit <= 3) & (left >= 0) & (left <= 3) & (z("e_x_gp_cur", 0) == 0) & (z("exp", 9) == 0)) * 1.0; R["x_picked_up"] = b
    second = z("e_x_dc_rank", 9) == 2; brk = np.r_[True, (ss[1:] != ss[:-1]) | (np.diff(dd) > 10) | (second[1:] != second[:-1])]; start = dd[np.maximum.accumulate(np.where(brk, np.arange(len(o)), 0))]; lg = z("e_x_lg_days", 99)
    x = np.empty(len(o)); x[o] = second & (dd - lg >= start) & (dd - start <= 21) & (lg <= 8) & (z("e_x_cur_off_pct", 0) >= .9) & (z("e_x_last_snap_ratio", 0) >= .9); R["x_started2"] = x
    if "injury" in R and "e_x_dc_team" in R:
        ir = np.isin(R["injury"].fillna("").astype(str).values[o], ["IR", "PUP"]); run = pd.Series(np.cumsum(np.r_[True, (ss[1:] != ss[:-1]) | (np.diff(dd) > 10) | (ir[1:] != ir[:-1])]))
        led = pd.Series(((z("e_x_dc_rank", 9) <= 1) | (z("e_x_dc_prev", 9) <= 1)).astype(float)).groupby(run).cummax().values; tm = pd.Series(np.asarray(R["e_x_dc_team"], float)[o]).groupby(run).ffill().values
        t = np.empty(len(o)); t[o] = np.where(ir & (led > 0) & (R["pos"].values[o] == "RB") & (z("e_x_team_games_cur", 0) > 0), tm, np.nan); R["x_ir_team"] = t
        w = np.empty(len(o)); w[o] = np.clip((37 - (dd - pd.Series(dd).groupby(run).transform("min").values)) / 7.0, 0, 1); R["x_ir_fresh"] = w      # in full for 30 days, gone at 37


def season_over(R):
    """the weeks between a season's end and March 1, when last spring's rookies still count as new and a rookie's own season is already "last season's": every
    path that values rows applies it (with team_now); R is changed in place and only once (the attrs flag)"""
    if not ROOK_COMP_DAYS or "date" not in R or "exp" not in R or R.attrs.get("season_over"): return R
    if "e_x_unsigned" in R: R["e_x_unsigned"] = R["e_x_unsigned"] * (1 - banned(R))
    started_second(R)
    from .faab_features import KO_ALL
    d = pd.to_datetime(R["date"]).dt.normalize(); ko = pd.to_datetime((d.dt.year - 1).map(lambda y: KO_ALL.get(y)))
    t = (d - ko).dt.days.values - float(SEASON_ROLL); on = (t >= 0) & (d.dt.month.values <= 2)
    if on.any():
        exp = np.nan_to_num(np.asarray(R["exp"], dtype=float)); jan = d.dt.month.values == 1
        held = np.nan_to_num(np.asarray(col(R, "e_x_rookie_backup_held"), dtype=float), nan=0.0)
        year2 = on & np.where(jan, exp == 0, exp == 1)                                        # just finished his first season
        w = np.where(on, np.clip(1 - t / ROOK_COMP_DAYS, 0, 1) * (1 - np.clip((held - 0.75) / 0.2, 0, 1)), 1.0)
        for k in ROOK_COMP:
            if k in R: R[k] = R[k] * np.where(year2, 0.0, np.where(k == "e_x_rookie_backup", w, np.where(on, np.clip(1 - t / ROOK_COMP_DAYS, 0, 1), 1.0)))
        R["x_rook_over"] = (ROOK_OVER * (on & jan & (exp == 0) & R["exp"].notna().values)).astype(float)
        R["exp"] = np.where(R["x_rook_over"] > 0, 1.0, R["exp"])          # his rookie season is over: he is no longer a rookie without a game
    R.attrs["season_over"] = True
    return R


LAG_DAYS, LAG_SLACK = 28, 7       # "his value four weeks earlier": the latest row at least 28 days back, at most 35
PAIR_MIN = 1750.0                 # two WRs on one team both worth this much: the lesser one is docked (wr_pair)
# (Oliver's price review, 2026-12-26) Prices he set that later rounds had moved away from:
#   OUT_QB1       the cut for an Out tag, 80% waived for a starting passer under 29 (none at 32) with 14 points a game (none at 11) over 9 games (none at 5): one
#                 missed game does not cost him the job (Jordan Love, January 2026, a concussion: $593, "$850 to $1,100")
#   XFP_JUMP_VET  30% off the took-over-the-job lift for a back of 27.5 (none at 26) who had under 6% of his team's expected points last season (none at 14%): a
#                 fill-in, not a late bloomer (Mike Davis, October 2020: $449, "$150 to $250")
#   AW_WR_FORM    the All-Pro lift, 90% gone for a receiver of 28 (none at 27) under 15 points a game (none at 17) ten games into the season (none at five): the honor
#                 was for what he did, and he is not doing it now (A.J. Brown, December 2025, "a mid-low first at best")
#   VAC_MARCH, TAKE_IN  the lift and the floor for work departed teammates left: teammates whose deals lapse in mid-March often sign again within days, so the lift builds over
#                 March 12 to April 15 and the floor over March 21 to April 25 (Isiah Pacheco 2025: $71 -> $391 -> $94 in two weeks)
OUT_QB1, XFP_JUMP_VET, AW_WR_FORM, VAC_MARCH = 0.8, 0.3, 0.9, 1.0
#   (2026-12-26, the price review, fifth round)
#   COMP_HURT     a rookie drafted at a proven receiver's position says little about his job while he is on injured reserve: the cut for it is 80% smaller for a receiver
#                 of 26 or under who scored 13.5 a game last season (none at 11, or at 28). Courtland Sutton, December 2020: $92 the year his team drafted Jerry Jeudy
#   RET_LEFT      a game he left hurt is not a poor return from injury: the cut for a bad first game back is waived with the cut for leaving early, which already counts it
#                 (Amon-Ra St. Brown, October 2022: out with a concussion in the first quarter)
#   JOB_RENTED    a back whose work comes while the starter is out is holding the job for him: he keeps 40% of the lift for a new role until his sixth game, all of it
#                 after nine (Khalil Herbert, October 2022, behind David Montgomery). Not for backs with a base under $35-70, who are priced by the week already
#   QUIET_SNAPS   the share of snaps under which ROOK_QUIET (below) starts and is full
#   NO15_GAMES    WR_NO15's third season average: a receiver under 11.5 a game last season needs five games, not three, of 15 a game to show it (Christian Kirk, September 2021)
#   NO15_YEARS    ... and the cap builds over the first seven games of his third season, not all of it, for a receiver picked after 45 (none at 32): Christian Kirk, November 2020, $828
#   NO15_SHARE    ... and the target share that spares him starts at 24% and is full at 27%
#   SLOW_PPG      the rookie average under which WR_SLOW (below) starts and is full
#   SPENT_AGE     RB_SPENT (a veteran back who never scored like a starter) does not fit a back under 25.3 who has played 11 games this season (none at 26.8, or seven games):
#                 he is still rising. Tony Pollard, December 2022
COMP_HURT, RET_LEFT, JOB_RENTED = 0.8, 1.0, 0.6
# RET_SNAP (fifteenth round; Garrett Wilson, November 10, 2025: back from injury, hurt again on 39% of the snaps, 0 points, $1,495 -> $921 overnight, then up $216 the day he went on
#           injured reserve) the cut for a bad return is waived as his snaps in that game fall from the first number to the second (share of his usual): he was not on the field long
#           enough to show whether he is right
RET_SNAP = (0.7, 0.5)
SLOW_PPG = (7.5, 6.0)
QUIET_SNAPS = (.5, .37)
NO15_GAMES, NO15_SHARE, SPENT_AGE = 5.0, (.27, .24), (25.3, 26.8)
NO15_YEARS = (2, 2.35)
# NO15_PPG, NO15_LEAST (eleventh round of the price review): the limit is full up to 14.25 points a game, gone at 15.5 (Christian Kirk, November 10, 2020, 14.19: never over $483 in
#                Arizona), and a large share of the targets lifts three quarters of it, not all: many short targets are not yet a season at 15 (Wan'Dale Robinson, January 2026: $800 at most)
# NO15_SHARE_G (forty-third round): this season's share of the throws counts from his third game (not at all after one); it had started all at once at the fourth. Nor is he held to
#              what he was when he now sees 8% more of them than last season (none of it at 5%, see role_up): Courtland Sutton, September 28, 2022, 16.2 a game on 26% of the throws after 18% the year before
NO15_PPG, NO15_LEAST, NO15_SHARE_G = (15.5, 14.25), 0.25, (1.0, 3.0)
TAKE_IN = (80, 115)
TAKE_SNAP = (.05, .15)            # ... and he played last season: Mike Boone (8% of Minnesota's and Denver's snaps) read $134 for two weeks of May 2022
# (ninth round of the price review; George Pickens, A.J. Brown) the cut started at $1,500 and grew so fast that a receiver worth $1,750 came out near $700: playing better made him cheaper.
#  PAIR_LEAST    the cut never takes him below this ($). More than $1,100 loses c48 and c100
#  PAIR_EVEN     share of the cut waived when he sees as many targets as his teammate (none under 85% of them, in full at 110%): two lead receivers, not a lead and a second
PAIR_LEAST = 1100.0
PAIR_EVEN = 0.6
# PAIR_BEST    share of the cut for a star teammate waived for the receiver who scores more this season: none of it at 2 points a game more, in full at 5, from his second season (PAIR_BEST_EXP) and
#              four games on. The one who leads the room is not held back by it (A.J. Brown, November 5, 2022, next to DeVonta Smith)
PAIR_BEST, PAIR_BEST_EXP = 1.0, 1
PAIR_NEAR = 0.2                  # ... all of it when he is 20%+ below, none 20% above, half when they are level (Oliver 2026-12-24, "Yes, smooth"; 10% until 2026-12-26: the
# cut still flipped between A.J. Brown and DeVonta Smith within a week in November 2022):
# with a hard line the dock jumped from one to the other on a $1 move (Travis Hunter, September 2025: $793 -> $1,522 -> $789)


def links(R):
    """positions in R of each row's top WR teammate that day (the export's wr_mate) and of his own row LAG_DAYS
    earlier (within LAG_SLACK more days); -1 = not in the inputs"""
    sid = R.sid.astype(str).values; d = pd.to_datetime(R.date).values
    key = {(a, x): i for i, (a, x) in enumerate(zip(sid, d))}
    wm = R["wr_mate"].fillna("").astype(str).values if "wr_mate" in R else np.full(len(R), "")
    mate = np.array([key.get((m, x), -1) if m not in ("", "nan") else -1 for m, x in zip(wm, d)], dtype=int)
    L = pd.DataFrame(dict(sid=sid, t=pd.to_datetime(d) - pd.Timedelta(days=LAG_DAYS), j=np.arange(len(R))))
    G = pd.DataFrame(dict(sid=sid, t=pd.to_datetime(d), i=np.arange(len(R))))
    m = pd.merge_asof(L.sort_values("t"), G.sort_values("t"), on="t", by="sid", direction="backward", tolerance=pd.Timedelta(days=LAG_SLACK))
    lag = np.full(len(R), -1, dtype=int); lag[m.j.values] = m.i.fillna(-1).astype(int).values
    return mate, lag


def un_season_ramp(R):
    """the "no NFL team" flag in the season's first UN_RAMP_DAYS days. The base formula's flag (un_x) reads last season's
    games until 3 weeks of this season are done, then this season's, so every player off every depth chart who played last
    season but has no team now kept his offseason value through week 2 and dropped x0.08 after week 3 (2024: 182 players
    at once; 20% of the board moved 10+ rank points that week). Here the evidence moves over as the weeks pass: from
    kickoff the offseason reading (off every chart, not hurt, no games last season) fades out and the in-season one (off
    every chart, not hurt, no game yet this season) fades in, linearly over UN_RAMP_DAYS; the larger of the two counts."""
    from .faab_features import KO
    n = len(R)
    if "date" not in R or "e_x_dc_rank" not in R: return np.zeros(n)
    d = pd.to_datetime(R.date)
    y = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda v: KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08")))).values
    days = (d.values - ko) / np.timedelta64(1, "D")
    early = (days >= 0) & (days < UN_RAMP_DAYS + 7)
    if not early.any(): return np.zeros(n)
    a = np.clip(days / UN_RAMP_DAYS, 0, 1)
    off = np.isnan(col(R, "e_x_dc_rank")) & (R.injury.fillna("").astype(str).values == "")
    pre = off & (np.nan_to_num(col(R, "e_x_l0_games")) == 0)
    now = off & (np.nan_to_num(col(R, "e_x_gp_cur")) == 0)
    return early * np.maximum((1 - a) * pre, a * now)


# (Oliver 2026-12-26: "has any unowned player ever been worth more than $50"; at most 2.5% of unowned players over $25 and 5% over $10) the end of a roster is
# free to replace: real bids for players like that are $0 to $2, ours read $10 to $40. So the last dollars are on a steeper scale, which keeps every order:
# from EDGE_LOW up to the line, what a player is worth over EDGE_LOW shrinks to EDGE_MIN of itself at the bottom and nothing at the line. No line jumps.
#   EDGE_LINE     the line; EDGE_LINE_QB for passers (there are 32 jobs and a team here starts one or two)
#   EDGE_BACK     spared: back from a lost season (3 -> 5 games last season) and scoring 7 -> 9 a game since, from his third game (Tank Dell 2026)
#   EDGE_QB       spared: a passer picked in the top 8 -> 15 in his first three seasons, who gets another chance (Anthony Richardson)
# EDGE_CLEAR ("def too high") again for idle backup passers: line, power, and the edge_score where it starts and is full. They are not cut while they step in
# (just_played: 5 -> 10 points or expected points in the last game). The same cut for little-used receivers, backs and tight ends costs c44 (and 26).
# EDGE_ROLE  half of both curves waived for a passer who starts and just played (8 points, actual or expected, none at 3), under 32 (none at 35): he is not the
#            end of a roster in a two-quarterback league (Joshua Dobbs, December 2023: "$25 to $50", $20 on the full curve). The same for backs and receivers with
#            a full role costs metrics 18, 26 and c44
EDGE_ROLE = 0.5
EDGE_LOW, EDGE_LINE, EDGE_LINE_QB, EDGE_POW, EDGE_MIN = 5.0, 40.0, 60.0, 2.5, 0.2
EDGE_BACK, EDGE_QB = 0.9, 0.9
EDGE_CLEAR = (120.0, 2.5, 1.0, 2.0)
#   the score, for a passer: how likely he is on no team, at the same price (fitted once on 2022-26 weeks, rounded). Listed second (+), a small workload expected in the last game (+), a top-12 to
#   top-36 season in the last four years (-), 8 -> 13 points a game last season (-), a drafted rookie our league took (-) or passed on (+), a high NFL pick (-), 28 -> 31 or older (+)
EDGE_SCORE = dict(base=-0.6, bench=1.8, quiet=0.7, track=-0.4, good=-0.5, drafted=-2.0, passed=0.5, pick=-0.7, old=0.4)


def edge_score(R):
    """see EDGE_SCORE (passers only)"""
    c = lambda n, f=np.nan: np.where(np.isnan(np.asarray(col(R, n), dtype=float)), f, np.asarray(col(R, n), dtype=float)); r = lambda x, a, b: np.nan_to_num(np.clip((x - a) / (b - a), 0, 1))
    rook, un = np.clip(1 - c("exp", 9), 0, 1), c("e_x_league_undrafted", 0)
    F = dict(bench=r(c("e_x_dc_rank", 2), 1, 2), quiet=r(c("e_x_lg_exp"), 10, 4), track=r(c("e_x_best_rank_4y"), 36, 12), good=r(c("e_x_ppg_l0"), 8, 13), drafted=rook * (1 - un), passed=rook * un,
             pick=r(c("e_x_draft_pick", 260), 100, 40), old=r(c("age", 25), 28, 31))
    return EDGE_SCORE["base"] + sum(EDGE_SCORE[k] * v for k, v in F.items())


def low_curve(V, R):
    """the end of the roster on a steeper scale (see EDGE_LINE)"""
    V = np.asarray(V, dtype=float); qb = R.pos.values == "QB"
    c = lambda n, f=np.nan: np.where(np.isnan(np.asarray(col(R, n), dtype=float)), f, np.asarray(col(R, n), dtype=float)); r = lambda x, a, b: np.nan_to_num(np.clip((x - a) / (b - a), 0, 1))
    back = ~qb * r(c("e_x_l0_games", 17), 5, 3) * r(c("exp", 0), .5, 1) * r(c("e_x_gp_since_inj"), 1, 3) * r(c("e_x_ppg_since_inj"), 7, 9) * EDGE_BACK
    w = 1 - np.maximum(back, qb * r(c("e_x_draft_pick", 260), 15, 8) * r(c("exp", 9), 4, 3) * EDGE_QB)
    if UNSIGNED_BACK and "date" in R:      # the scale would take a proven back without a team below his ceiling again
        days = since_kickoff(R); w = w * (1 - unsigned_back(R, days) * np.clip(c("e_x_unsigned", 0), 0, 1) * np.clip(days / UNSIGNED_DAYS, 0, 1))
    if EDGE_ROLE > 0:
        inseason = c("e_x_team_games_cur", 0) >= 1
        role = qb * r(c("e_x_dc_rank", 9), 2, 1) * r(np.fmax(c("e_x_lg_xfp"), c("e_x_lg_pts")), 3, 8) * r(c("e_x_lg_days"), 16, 10) * r(c("age", 25), 35, 32) * inseason
        w = w * (1 - EDGE_ROLE * role)
    def scale(v, line, power, w):
        q = np.clip((v - EDGE_LOW) / (line - EDGE_LOW), 0, 1)
        return np.where((v > EDGE_LOW) & (v < line), EDGE_LOW + (v - EDGE_LOW) * (1 - w * (1 - EDGE_MIN) * (1 - q ** (power - 1))), v)
    out = scale(V, np.where(qb, EDGE_LINE_QB, EDGE_LINE), EDGE_POW, w)
    if EDGE_CLEAR[0] > 0:
        playing = r(np.fmax(c("e_x_lg_xfp"), c("e_x_lg_pts")), 5, 10) * r(c("e_x_lg_days"), 14, 9); hurt = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP")) if "injury" in R else False
        out = scale(out, EDGE_CLEAR[0], EDGE_CLEAR[1], w * qb * np.logical_not(hurt) * (1 - playing) * np.clip((edge_score(R) - EDGE_CLEAR[2]) / (EDGE_CLEAR[3] - EDGE_CLEAR[2]), 0, 1))
    return out


# (2026-12-26, the price review: offseason variance) Each January the inputs roll over ("last season" becomes the one just played) about ten days before the year of
# experience is added on February 1. In between, a rookie read as a player before his first game and a third-year player as a second-year one, and every rule that asks
# for both misfired: Brock Bowers went $2,709, $3,948, $3,339 between January 12 and February 5, 2025. The rules after apply_rules now count the year from the rollover.
ROLL_EXP = 1                      # 2 = all but rookies, 0 = off


def rolled_early(R):
    """last season's numbers have rolled over (20 weeks after kickoff, late January) but the year of experience is not added until February 1"""
    d = pd.to_datetime(R.date); at = {t.year: t for t in rollovers().values()}
    return (d.dt.month == 1).values & (d >= d.dt.year.map(at)).values


# SOFT_FLOOR (tenth round of the price review; Oliver 2026-12-26: "flat mins as isolated need to be addressed") a minimum holds everyone under it at one exact price, whatever they do. This share of what
#            it adds is left out, so the price still follows the player's own. For the stages in SOFT_STAGES. The others were tried at 0.15-0.25 and each costs a target: qb_now, qb_heir, rookie_open, step_in
#            (c48, c73), summer_roles and preseason_backs (c128), young_wrs and rookie_year (c54, c100, Cam Skattebo's price), preseason_vets (c44)
SOFT_FLOOR = 0.2
SOFT_STAGES = ('still_wrs',)


def softened(stage, V, R):
    """a stage that sets a minimum, with SOFT_FLOOR of what the minimum adds left out: two players it holds are not worth the same (see SOFT_FLOOR)"""
    V = np.asarray(V, dtype=float); out = np.asarray(stage(V, R), dtype=float)
    return np.where(out > V, out - SOFT_FLOOR * (out - V), out) if SOFT_FLOOR and stage.__name__ in SOFT_STAGES else out


# (thirty-fourth round, 2026-12-28) prices Oliver set in the review that no earlier rule reached. Each is a $ limit or minimum that a price is pulled toward on the log scale, so it still follows the
# player's own, and every condition is a ramp. REVIEW_PULL is the share of the way for the limits
# PAST_WR      a receiver past 26.5 (in full at 27.5) has a ceiling by points a game (PAST_PPG to PAST_V; this season's games and six games of last season's, less PAST_AGE a year from 28): his best
#              years are priced only while he still has them. Before a season only if he scored less than the season before (PAST_DROP points a game), in season as games pile up (PAST_G). From
#              PAST_TOP[1] to [0] it ends: the league's best receivers are kept for years ahead (Chris Godwin Jr. September 2023, A.J. Brown December 2025, DeAndre Hopkins December 2021)
# LATE_WR      a receiver from his fifth season on who was never a top-18 receiver (none of it past 26th best): a good run at under 14 points a game is a second receiver's (Christian Kirk, November 2022)
# FILL_WR      a receiver picked after the first rounds who is not first on the chart and is thrown under a fifth of the passes: the season is made by injuries ahead of him (Joshua Palmer, December 2022)
# TD_WR        before a season, a receiver with a fifth of the passes or fewer and over a quarter of his team's touchdown catches: touchdowns do not repeat, passes do (Quentin Johnston, spring 2026)
# ROOK_LEAD_WR minimum for a rookie of the first two rounds who plays two thirds of the snaps and scores 14 a game after six games: that is a starter already (Tee Higgins, October 2020)
# SOPH_WR      minimum before his second season for a receiver of the first two rounds with 2.7 yards for every route run (none at 2.2), the best sign that he earns more passes (Luther Burden III 2026)
# FILL_RB      a back picked in the fourth round or later who starts only while the lead back is out: the job goes back (Khalil Herbert, October 2022)
# ALONE_WR     minimum from the second week of free agency for a receiver under 26 with a quarter of the passes and 12.5 points a game whose team has no other proven target left (Darnell Mooney after Allen
#              Robinson left, March 2022). It fades over his first three games, as SOPH_WR and TD_WR do
# PICKED_UP    $ limit for a rookie nobody drafted in his first three days on a roster before the season's first kickoff, when his base still has the summer in it (Bucky Irving 2024, Kaelon Black 2026)
# NAMED_QB     minimum for a passer his team has named the starter for the next game while the injury list does not show the one ahead of him yet (data/faab_value/named_starters.csv, dated and sourced;
#              Shedeur Sanders, November 6, 2026). BENCH_QB does not apply to him either
PAST_WR, PAST_AGE, PAST_TOP = 0.6, 0.7, (2600.0, 2000.0)
PAST_DROP, PAST_G = (1.0, 3.0), (4.0, 11.0)
PAST_PPG, PAST_V = (13.0, 15.5, 18.7, 22.0), (800.0, 1150.0, 2000.0, 3500.0)
LATE_WR, FILL_WR, TD_WR, ROOK_LEAD_WR, SOPH_WR, ALONE_WR = 750.0, 200.0, 250.0, 450.0, 550.0, 450.0
FILL_RB, PICKED_UP, NAMED_QB, REVIEW_PULL = 250.0, 50.0, 75.0, 0.8
OPEN_PRICES = 1
# ROOK_BURST   $ limit for a rookie receiver picked after the second round (none of it at 50) in his first three games (none after six) with under a fifth of the passes (none at 24%): one big game on
#              a small role (Tank Dell, September 26, 2023, $51 to $898)
# TWO_YEARS    minimum for a healthy receiver to age 26.5 (none at 27.5) with 20 points a game after five games (none at 18) on top of 17 a game last season (none at 15): one year could be luck, two are
#              not (Nico Collins, October 2024)
ROOK_BURST, TWO_YEARS = 550.0, 1750.0


def open_prices(V, R):
    """prices from the review (see PAST_WR to TWO_YEARS)"""
    V = np.asarray(V, dtype=float)
    if "pos" not in R or "date" not in R or "age" not in R: return V
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1)); z = lambda n, d=0.0: np.nan_to_num(np.asarray(col(R, n), dtype=float), nan=d)
    out = np.nan_to_num(V, nan=1.0); wr, rb = R.pos.values == "WR", R.pos.values == "RB"; age, exp, pick, gp = z("age", 25), z("exp"), z("e_x_draft_pick", 260), z("e_x_gp_cur")
    cur, last = z("e_x_ppg_cur"), z("e_x_ppg_l0"); has = ~np.isnan(np.asarray(col(R, "e_x_ppg_l0"), dtype=float)) * 6.0; ppg = (gp * cur + has * last) / np.maximum(gp + has, 1e-9)
    known = r(gp + has, 3, 6); rank4 = z("e_x_best_rank_4y", 99); dc = z("e_x_dc_rank", 9); off = r(gp, 3, 0); doy = pd.to_datetime(R.date).dt.dayofyear.values
    pull = lambda x, at, w, up: np.where((w > 0) & ((x < at) if up else (x > at)), np.exp((1 - w) * np.log(np.maximum(x, .5)) + w * np.log(at)), x)
    if PAST_WR:
        at = np.exp(np.interp(ppg - PAST_AGE * np.maximum(age - 28, 0), PAST_PPG, np.log(PAST_V))); out = pull(out, at, PAST_WR * wr * known * np.maximum(r(z("e_x_ppg_l1") - ppg, *PAST_DROP), r(gp, *PAST_G)) * r(age, 26.5, 27.5) * r(out, *PAST_TOP), False)
    if LATE_WR: out = pull(out, LATE_WR, REVIEW_PULL * wr * known * r(exp, 3, 4) * r(rank4, 18, 26) * r(ppg, 16, 14), False)
    if FILL_WR: out = pull(out, FILL_WR, REVIEW_PULL * wr * r(gp, 4, 9) * r(exp, 0, 1) * r(last, 9, 7) * r(cur, 14, 12.5) * r(dc, 1, 2) * r(z("e_x_cur_tgt_share"), .22, .19) * r(pick, 50, 75), False)
    if TD_WR: out = pull(out, TD_WR, REVIEW_PULL * wr * off * r(doy, 25, 39) * r(doy, 345, 315) * r(exp, 1, 2) * r(rank4, 24, 34) * r(z("e_x_l0_tgt_share"), .22, .2) * r(z("e_x_l0_td_share"), .2, .26), False)
    if ROOK_LEAD_WR: out = pull(out, ROOK_LEAD_WR, wr * (exp == 0) * r(pick, 64, 40) * r(cur, 11, 14) * r(gp, 3, 6) * r(z("e_x_cur_off_pct"), .5, .65), True)
    if SOPH_WR: out = pull(out, SOPH_WR, wr * off * (exp == 1) * r(doy, 25, 39) * r(doy, 345, 315) * r(pick, 64, 42) * r(z("e_x_l0_yprr"), 2.2, 2.7), True)
    if FILL_RB: out = pull(out, FILL_RB, .6 * rb * r(gp, 1, 3) * r(exp, 0, 1) * r(last, 8, 6) * r(dc, 1, 2) * z("e_x_lead_out") * r(pick, 100, 150), False)
    if ALONE_WR: out = pull(out, ALONE_WR, wr * off * (exp >= 1) * r(doy, 74, 88) * r(age, 26, 25.2) * r(z("e_x_moved_off"), 1, 0) * r(z("e_x_l0_tgt_share"), .22, .25) * r(z("e_x_other_option", 1), .14, .11) * r(last, 11, 12.5) * r(z("e_x_l0_games"), 10, 14), True)
    if PICKED_UP and "x_picked_up" in R: out = pull(out, PICKED_UP, z("x_picked_up") * r(pick, 64, 90), False)
    if ROOK_BURST: out = pull(out, ROOK_BURST, wr * (exp == 0) * r(pick, 50, 64) * r(gp, 0, 1) * r(gp, 6, 3) * r(z("e_x_cur_tgt_share"), .24, .19), False)
    if TWO_YEARS: out = pull(out, TWO_YEARS, wr * r(cur, 18, 20) * r(last, 15, 17) * r(z("e_x_l0_games"), 10, 14) * r(age, 27.5, 26.5) * r(gp, 3, 5) * (R.injury.fillna("").values == ""), True)
    if NAMED_QB: out = pull(out, NAMED_QB, (R.pos.values == "QB") * z("e_x_named_start"), True)
    return np.where(np.isnan(V), V, out)


# ONE_CUT      (forty-first round, Oliver 2026-12-30: "Look into that $11") four stages each cut a cheap receiver for the same weak weeks: no 15-point game lately (COLD_STARTER, READY), a poor last game (LAST_GAME)
#              and little work in it (FRINGE_FORM). Chase Claypool, on the field for 88% of the snaps, went from $81 after the scoring rules to $11 on October 4, 2022. A receiver who plays every down
#              still has the job, which is what the next good game comes from, so this share of every cut but the deepest is given back. Healthy receivers on the field for ONE_CUT_SNAP of the snaps (none at the
#              first, in full from the second) over ONE_CUT_G games, to age ONE_CUT_AGE (none at the first): an old receiver's weak weeks are how he ends
ONE_CUT, ONE_CUT_SNAP, ONE_CUT_G, ONE_CUT_AGE, ONE_CUT_V = 1.0, (0.65, 0.75), (1.0, 3.0), (31.0, 28.0), (40.0, 80.0)


def every_down(R):
    """0 to 1: a healthy receiver, not old, who is on the field nearly every down this season (see ONE_CUT)"""
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))
    return (R.pos.values == "WR") * (np.nan_to_num(col(R, "e_x_team_games_cur")) >= 1) * r(col(R, "e_x_cur_off_pct"), *ONE_CUT_SNAP) * r(col(R, "e_x_gp_cur"), *ONE_CUT_G) * r(col(R, "age"), *ONE_CUT_AGE) \
        * (R.injury.fillna("").astype(str).values == "")


def one_cut(V, R, cuts, start):
    """the weaker of several cuts for the same weak weeks are given back to a receiver who plays every down (see ONE_CUT); cuts = each stage's log change"""
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1)); c = np.minimum(np.nan_to_num(np.array(cuts, dtype=float)), 0.0)
    w = ONE_CUT * every_down(R) * r(np.log(np.maximum(start, .5)), *np.log(ONE_CUT_V))
    return np.where(w > 0, V * np.exp(w * (c.min(axis=0) - c.sum(axis=0))), V)


def post_rules(V, R, p, mate, lag, X=None):
    """the rules that read another row's value (after apply_rules; the other row's own value is taken before them):
    wr_pair: when a team's two WRs are both worth PAIR_MIN+, the lesser one x exp(wr_pair x the other's target share),
             shared between them when they are within PAIR_NEAR of each other
             (Oliver 2026-11-08: Waddle under Hill, Higgins under Chase, Godwin under Evans);
    lag_cap: no row above lag_cap x his value LAG_DAYS earlier (with a floor of lag_floor), when that row is in the
             inputs (Oliver 2026-11-08: CEH and Kirk, 2022-10). 99 = off."""
    V = np.asarray(V, dtype=float); out = V.copy()
    if ROLL_EXP and "date" in R:
        o_ = rolled_early(R) & ((ROLL_EXP == 1) | (np.nan_to_num(col(R, "exp")) > 0))
        if o_.any(): R = R.assign(exp=np.asarray(R.exp, dtype=float) + o_, x_rolled=o_.astype(float))
    k = p.get("wr_pair", 0.0)
    if k and (mate >= 0).any():
        cur = np.nan_to_num(col(R, "e_x_cur_games"))
        sh = np.nan_to_num(np.where(cur >= 4, col(R, "e_x_cur_tgt_share"), col(R, "e_x_l0_tgt_share")))
        has = (mate >= 0) & (R.pos.values == "WR"); m = np.maximum(mate, 0)
        vm = np.where(has, V[m], 0.0)
        less = np.interp(np.log(np.maximum(V, 1) / np.maximum(vm, 1)), [-PAIR_NEAR, PAIR_NEAR], [1, 0])
        w = has * less * np.interp(np.minimum(V, vm), [PAIR_MIN - 250, PAIR_MIN], [0, 1])
        if PAIR_EVEN:
            w = w * np.interp(np.where(has, sh / np.maximum(sh[m], 1e-9), 0.0), [0.85, 1.1], [1.0, 1.0 - PAIR_EVEN])
        if PAIR_BEST:
            g_ = np.where(cur >= 4, col(R, "e_x_ppg_cur"), np.nan); w = w * (1 - PAIR_BEST * (np.nan_to_num(col(R, "exp")) >= PAIR_BEST_EXP) * np.nan_to_num(np.clip((np.where(has, g_ - g_[m], 0.0) - 2) / 3, 0, 1)))
        out = np.maximum(out * np.exp(w * k * np.where(has, sh[m], 0.0)), np.minimum(out, PAIR_LEAST))
    c = p.get("lag_cap", 99.0)
    if c < 50 and (lag >= 0).any():
        has = lag >= 0
        lim = np.where(has, np.maximum(c * V[np.maximum(lag, 0)], p.get("lag_floor", 0.0)), np.inf)
        out = np.minimum(out, lim)
    cuts = []; start = out; ratio = lambda a, b: np.log(np.maximum(a, .5) / np.maximum(b, .5))
    if COLD_STARTER:
        was = out; out = cold_starter(out, R); cuts.append(ratio(out, was))
    if ROLL_DAYS > 0 and not ROLL_LATE:
        out = roll_ramp(out, R)
    if UNSIGNED_CAP > 0:
        out = unsigned_cap(out, R)
    if FRINGE_FLOOR > 0 and FRINGE_AT == "ready":
        out = fringe_floor(out, R)
    if READY:
        was = out; out = ready_adjust(out, R); cuts.append(ratio(out, was))
    if BID:
        out = bid_adjust(out, R)
    if FRINGE_FLOOR > 0 and FRINGE_AT == "waiver":
        out = fringe_floor(out, R)
    if WAIVER:
        out = waiver_adjust(out, R)
    if SEASON_LEAN:
        out = season_lean(out, R)
    if ROLL_DAYS > 0 and ROLL_LATE:
        out = roll_ramp(out, R)
        if UNSIGNED_CAP > 0: out = unsigned_cap(out, R)
    if SNAP_CAP_LAST and p.get("snap_cap", 0.0) > 0:
        out = snap_cap_last(out, R)
    if QB_HEIR > 0:
        out = softened(qb_heir, out, R)
    if SIT_QB > 0:
        out = sit_qb(out, R)
    if STEP_IN:
        out = softened(step_in, out, R)
    if ROOKIE_OPEN:
        out = softened(rookie_open, out, R)
    if LEAD_WR:
        out = softened(lead_wr, out, R)
    if QB_PRE_GAMES:
        out = softened(preseason_roles, out, R)
    if RB_TAKE or RB_WORK:
        out = softened(preseason_backs, out, R); out = led_backs(wait_backs(out, R), R); out = lost_season(out, R); out = old_thirds(out, R); out = spare_qb(out, R)
    if TE_VET or RB_SPENT or WR_YOUNG1 or RB_PROD or QB_YOUNG_PROD:
        out = softened(preseason_vets, out, R)
    if WR_AGAIN or WR_HOPE:
        out = softened(young_wrs, out, R)
    if QB_HOT:
        out = hot_young_qb(out, R)
    if QB_LOST_HOLD: out = softened(qb_lost_hold, out, R)
    if QB_NOW:
        out = softened(qb_now, out, R)
    if WR_NEXT or RB_OPEN or TE_STAR or RB_DONE or QB_CROWD:
        out = softened(summer_roles, out, R)
    if ROOK_POOR or ROOK_QB_NONE or ROOK_WR_ON:
        out = softened(rookie_year, out, R)
    if any(JOBS.values()):
        out = softened(job_notes, out, R)
    if OFF_VET_FLOOR > 0:
        out = off_vet_floor(out, R)
    if IDLE_CAP > 0:
        out = idle_cap(out, R)
    if FRINGE_FLOOR > 0 and FRINGE_AT == "end":
        out = fringe_floor(out, R)
    if TOP_WR_CHEAP:
        out = top_wr_cheap(out, R)
    if BACKUP_SMOOTH_DAYS > 0:
        out = backup_smooth(out, R)
    if LAST_GAME:
        was = out; out = last_game_adjust(out, R); cuts.append(ratio(out, was))
    if FRINGE_FORM or EXPECTED_FORM:
        was = out; out = fringe_form(out, R); cuts.append(ratio(out, was))
    if ONE_CUT and len(cuts) > 1 and "pos" in R and "injury" in R: out = one_cut(out, R, cuts, start)
    if WR_STILL:
        out = softened(still_wrs, out, R)
    job = open_job(R)
    if OPEN_RAISE > 0:
        out = open_job_raise(out, job)
    if JUMP_FREE > 0:
        out = jump_ramp(out, R, job)
    if TINY_SMOOTH_DAYS > 0:
        out = tiny_smooth(out, R)
    if WINTER_SMOOTH_DAYS > 0:
        out = winter_smooth(out, R)
    out = spare_qb(out, R, again=True)      # the smoothing stages carry the old price over the day a passer becomes the spare (Jake Browning, March 11, 2024, $19 to $65)
    if any((TE_ROPE, WR_ROPE, RB_FILLIN, RB_STALLED, RB_STOPGAP, QB_MID, QB_BACKUP, QB_JOURNEY, QB_IR, JAILED, UNSIGNED_PRE)):
        out = swap_review(out, R)
    if WR_CROWD > 0:
        out = wr_crowd(out, R)
    if ROLES:
        out = fringe_roles(out, R)
    if QB_OLD_CAP > 0:
        out = qb_last_year(out, R)
    if QB_COMMIT[1] or RB_HURT_STAR or WR_PRIME:
        out = late_review(out, R)
    if CHEAP:
        out = cheap_review(out, R)
    if NOTES:
        out = review_notes(out, R)
    if OPEN_PRICES: out = open_prices(out, R)
    if STUCK: out = stuck(out, R)
    if GAME_GUARD:
        out = game_guard(out, R)
    if ONE_GAME:
        out = one_game(out, R)
    if GAME_FALL: out = one_fall(out, R)
    if QB3_KEEP: out = third_qb_keep(out, R)
    out = away(hot_wr(faded_wr(work_backs(out, R), R), R), R)
    if DEBUT: out = debut(out, R)
    if IDLE_STEP:
        out = idle_guard(out, R)
    if IR_ENTRY:
        out = ir_entry(out, R)
    if LEFT_FALL is not None or LEFT_RB: out = left_game(out, R)
    if OUT_FALL or OUT_RISE: out = out_entry(out, R)
    if OUT_CEILING or OUT_KEEP[0]:
        out = out_hold(out, R)
    if EDGE_LINE > 0:
        out = low_curve(out, R)
    if BENCH_QB[0]:
        out = np.where(np.nan_to_num(col(R, "e_x_named_start")) > 0, out, bench_qb(out, R))     # not one his team has just named the starter
    if BENCH[0]:
        out = bench_idle(out, R)
    if LEAD_BACK:
        out = lead_back(out, R)
    if SHARE_BACK:
        out = share_back(out, R)
    if HANDCUFF: out = handcuff(out, R)
    if QB_STOPGAP:
        out = qb_stopgap(out, R)
    if ROLL_END:
        new = np.fmax(roll_ramp(out, R, ROLL_END_DAYS), 0.0); hold = np.ones(len(out))
        if ROLL_END_ROOK: hold = hold * (np.nan_to_num(col(R, "exp")) > 1)
        hold = hold * np.clip((np.fmax(out, new) - ROLL_END_V[0]) / (ROLL_END_V[1] - ROLL_END_V[0]), 0, 1)
        out = np.where(hold > 0, np.exp(hold * np.log(np.maximum(new, .01)) + (1 - hold) * np.log(np.maximum(out, .01))), out)
    if CALM_TOTAL: out = calm(out, R)
    if GOOD_KEEP or GAME_DAY: out = good_keep(out, R)
    if MISSED_RISE is not None: out = missed_rise(out, R)
    if BAD_NEWS: out = bad_news(out, R)
    if QB_KEPT_JOB: out = qb_kept_job(out, R)
    if PLAYOFF_GAMES: out = playoff_games(out, R)
    if PLAYOFF_POOR: out = poor_playoffs(out, R)
    if CONCUSSIONS: out = concussed(out, R)
    if GONE_V: out = gone(out, R)
    from . import faab_confirm, faab_traits
    if faab_confirm.ON: out = faab_confirm.confirm_rise(out, R)       # one good week from a cheap player waits for a second
    if faab_traits.ON:
        out = faab_traits.trait_rules(out, R)          # broad football traits, small moves
        if OUT_CEILING: out = out_hold(out, R)         # a trait that grows through the season must not lift a man who is out for all of it
    return out


# The last stage: groups whose prices sat well off the market's order across many players (2026-12-24 sweep). KTC was read to find them, never as an input.
#  QB_COMMIT ($, weight) a quarterback past his third season, drafted in rounds 1-3 (NFL pick 90, none at 110), whose deal runs 3+ seasons past this one (none at 1), is
#                 pulled this far (log scale) toward $: a team that has committed those years keeps starting him. Only up, full from $40. Derek Carr 2023 read $54,
#                 Daniel Jones 2023 $64
#  RB_HURT_STAR   cut for a back of $800+ (none under $500) past his rookie year while he is Out or on injured reserve: a back loses more to a long injury than others
#  WR_PRIME       lift for a listed starting receiver in his seventh to ninth season (none in the sixth or by the eleventh), 29 or younger (none at 31), on an offense that scores 20.5+ points a game (none
#                 at 18; Jerry Jeudy June 2025). A proven starter in his prime keeps his job for years, which the form stages forget after one plain season. $400 up
#                 (none at $200), fading $1,800 -> $3,000. Before a chart exists, last season's snaps say who starts (85%, none at 70%), so it holds through the summer
QB_COMMIT = (220.0, 0.4)
RB_HURT_STAR = 0.05
#  WR_LATE_CAREER a receiver in his ninth season or later (none in the eighth) priced $16-40 (none under $8 or over $60) keeps this share of it unless he scores 14 a game (full
#                 cut at 11): only his name holds the price, and the league drops him (Tyler Lockett 2024, Cooper Kupp late 2025)
#  RB_LATE_YEAR   the same for a back in his sixth to ninth season from week 8 on (full by week 11), unless he scores 13 a game (full cut at 10): what is left of this
#                 season is all he is worth (Kareem Hunt 2025). Gone again by the end of February
#  EXP_DAYS       a season of experience is added on February 1; these rules let it count over this many days, so no price steps overnight
#  CANCER_BACK    (Oliver 2026-12-26) lift for a player who came back from cancer, for the rest of his career: this league likes to have him, and pays
#                 for it. From a dated list with public sources (data/faab_value/cancer_comebacks.csv), open to anyone it happens to. 1 = off
CANCER_BACK = 1.15
WR_PRIME, WR_PRIME_EXP = 0.12, (5.0, 6.0)
EXP_DAYS = 90.0
WR_LATE_CAREER, RB_LATE_YEAR = 0.6, 0.6


def late_review(V, R):
    V = np.asarray(V, dtype=float); out = np.nan_to_num(V, nan=1.0); pos = R.pos.values
    ramp = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))
    c = lambda n, nan=0.0: np.nan_to_num(np.asarray(col(R, n), dtype=float), nan=nan)
    exp, pick = c("exp"), c("e_x_draft_pick", 260)
    if "date" in R:
        d = pd.to_datetime(R["date"])
    if "date" in R and EXP_DAYS:
        since = (d - pd.to_datetime(d.dt.year.astype(str) + "-02-01")).dt.days.values
        exp = np.where(((since >= 0) | (np.nan_to_num(col(R, "x_rook_over")) > 0) | (np.nan_to_num(col(R, "x_rolled")) > 0)) & (exp > 0), exp - 1 + np.clip(since / EXP_DAYS, 0, 1), exp)
    if RB_HURT_STAR and "injury" in R:
        hurt = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out"))
        out = out * (1 - RB_HURT_STAR * (pos == "RB") * ramp(exp, 1, 2) * ramp(out, 500, 800) * hurt)
    if WR_PRIME:
        dc, age = np.asarray(col(R, "e_x_dc_rank"), dtype=float), c("age", 25)
        listed = np.where(np.isnan(dc), ramp(c("e_x_l0_off_pct"), .7, .85), ramp(np.nan_to_num(dc, nan=9), 2, 1))
        w = (pos == "WR") * listed * ramp(exp, *WR_PRIME_EXP) * ramp(exp, 8.5, 7) * ramp(age, 31, 29) * ramp(c("e_x_team_implied_cur", 22), 18, 20.5)
        out = out * (1 + WR_PRIME) ** (w * ramp(out, 200, 400) * ramp(out, 3000, 1800))
    if CANCER_BACK > 1:
        out = out * CANCER_BACK ** np.nan_to_num(col(R, "e_x_cancer"))
    if (WR_LATE_CAREER < 1 or RB_LATE_YEAR < 1) and "date" in R:
        from .faab_features import KO_ALL
        lv = np.log(np.maximum(out, 0.5)); lr = lambda a, b: ramp(lv, np.log(a), np.log(b)); band = lr(8.5, 16) * lr(60, 40)     # wide enough at the bottom that a $16 player never drops below a $10 one
        ppg = np.where(c("e_x_gp_cur") > 2, c("e_x_ppg_cur"), c("e_x_ppg_l0"))
        y = d.dt.year - (d.dt.month < 3); ko = pd.to_datetime(y.map(lambda q: KO_ALL.get(int(q), f"{int(q)}-09-08"))); days = (d - ko).dt.days.values
        cut = (pos == "WR") * ramp(exp, 7, 8) * ramp(ppg, 14, 11) * np.log(WR_LATE_CAREER)
        cut = cut + (pos == "RB") * ramp(exp, 4, 5) * ramp(exp, 9, 8) * ramp(ppg, 13, 10) * ramp(days, 50, 75) * ramp(days, 170, 130) * np.log(RB_LATE_YEAR)
        out = out * np.exp(cut * band)
    if QB_COMMIT[1]:
        at, k = QB_COMMIT
        w = k * (pos == "QB") * ramp(exp, 2, 3) * ramp(pick, 110, 90) * ramp(c("e_x_contract_left"), 1, 3) * ramp(out, 20, 40)
        out = np.where((w > 0) & (out < at), np.exp((1 - w) * np.log(np.maximum(out, 0.5)) + w * np.log(at)), out)
    return np.where(np.isnan(V), V, out)


# Cheap players in season (readiness loop 2026-12-24). The bottom of the board was priced on production alone, so men with a job and men
# without one read the same few dollars. Two broad rules, both small in dollars (at most $20 on any price):
#   TE_ONE / WR_ONE / WR_TWO  a healthy tight end listed first, or receiver listed first or second, is worth more than a few dollars: he is on the field
#            every week and one target away from a start in this league. Full under $8, none at $20, so the order between two of them never flips.
#   QB_EARLY a quarterback in his third to eighth season at $16-40 early in the season (none by day 75): his price is last year's name; by midseason those
#            still playing have earned it. A listed starter scoring well is spared (from 14 points a game, fully at 18).
# Not for anyone unsigned, suspended, retired or off the field. Any one = 0 or 1 turns it off.
CHEAP = dict(TE_ONE=2.2, WR_ONE=1.8, WR_TWO=1.55, QB_EARLY=0.5)
CHEAP_UP, CHEAP_QB, CHEAP_QB_PPG = (8, 20), (8, 16, 40, 80), (14, 18)


def cheap_review(V, R, rules=None):
    from .faab_features import KO_ALL
    k = {n: x or 1.0 for n, x in {**CHEAP, **(rules or {})}.items()}      # 0 is off, like 1
    V = np.asarray(V, dtype=float); pos = R.pos.values if "pos" in R else np.full(len(V), "")
    ramp = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))
    c = lambda n, nan=0.0: np.nan_to_num(np.asarray(col(R, n), dtype=float), nan=nan)
    lv = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 1e-9)); lr = lambda a, b: ramp(lv, np.log(a), np.log(b))
    inj = R.injury.fillna("").astype(str).values if "injury" in R else np.full(len(V), ""); fit = ~np.isin(inj, ("IR", "PUP", "Out"))
    on = (c("e_x_career_over") <= 0) & (c("e_x_unsigned") < 0.5) & (c("e_x_suspended") <= 0) & (c("e_x_jailed") <= 0) & (c("e_x_offfield") <= 0)
    d = pd.to_datetime(R.date); y = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda q: KO_ALL.get(int(q), f"{int(q)}-09-08"))).values; days = (d.values - ko) / np.timedelta64(1, "D")
    dc, exp = c("e_x_dc_rank", 99), c("exp"); start = ramp(days, 0, 14); lo, hi = CHEAP_UP; q0, q1, q2, q3 = CHEAP_QB
    lift = (pos == "TE") * (dc <= 1) * np.log(k["TE_ONE"]) + (pos == "WR") * ((dc <= 1) * np.log(k["WR_ONE"]) + (dc == 2) * np.log(k["WR_TWO"]))
    lift = lift * fit * lr(hi, lo) * start * ramp(days, 170, 130)
    works = (dc <= 1) * ramp(c("e_x_ppg_cur"), *CHEAP_QB_PPG)
    cut = (pos == "QB") * (1 - works) * ramp(exp, 1, 2) * ramp(exp, 8, 7) * lr(q0, q1) * lr(q3, q2) * start * ramp(days, 75, 60) * np.log(k["QB_EARLY"])
    return np.where(np.isnan(V), V, V * np.exp((lift + cut) * on))


# (Oliver 2026-12-23, his review of the 50 widest add-for-drop swaps since 2021) Eleven narrow rules from his notes. Soft: aim for
# the right player higher, 15-20% off is fine. All ramps; the caps lower on a log scale, the floors only raise, and nothing
# reads a name. Any one = 0 turns it off. They run after the smoothers (which would hold an old price up) and before qb_last_year.
#  TE_ROPE $      a tight end 25 or younger in his first two seasons, NFL pick inside ~120 (gone by 180), first on the depth
#                 chart and catching passes (4 -> 7.5 PPR a game) is worth at least this: "young TEs generally have long rope"
#                 (Cole Kmet 2021, Daniel Bellinger 2022). TE_ROPE_NYG = extra share for a Giants rookie ("Giants boost even bigger")
#  WR_ROPE $      the same for a third-round-or-better receiver in years 1-4 with 13%+ of his team's expected points (Roman Wilson)
#  RB_STALLED $   a back in years 2-4 under ~4 PPR a game last season and this one, his team's lead healthy (Kaleb Johnson 2026)
#  RB_FILLIN $    after the season, a day-3 backup who only played because the lead was hurt: the lead comes back (Audric Estime);
#                 up to 4x that for one who did the job for 5 -> 12 games (Kimani Vidal 2025)
#  RB_STOPGAP $   a back 26+ with no role last season (under ~4 PPR a game or none), who has played under half his team's games
#                 and is not first on the chart: he is there because others are hurt (Dameon Pierce Oct 2026: "not worth very
#                 much, like $10 max"). Out over 10 -> 13 PPR a game, and for a back with a top-20 season in the last four
#  QB_BACKUP $    a QB past his rookie year, not an early pick, who has played under a quarter to a half of his healthy
#                 team's games (Gardner Minshew Dec 2021: "clearly journeyman backup by this point")
#  QB_JOURNEY $   a 28-31+ QB, not an early pick, never a top-12 season in six years, under ~16-18 points a game (Jacoby Brissett)
#  QB_MID $       a 32-33+ QB scoring like a QB2 ("15.5 isn't great"; Ryan Tannehill Dec 2021): capped at QB_MID $ at 16.3 points
#                 a game, a third of it at 13, x QB_MID_HI at 17.2 and no real cap from 18; lower by QB_MID_AGE a year from 33;
#                 x exp(QB_MID_LEFT) with the season ahead, easing to 1 by its end and back up over the winter (managers paid a
#                 2nd for him in June 2022 and more in Oct 2021). Not under QB_MID_MIN (falling QB_MID_FADE a year from 33). MVPs
#                 and QBs with 4+ top-12 seasons (until 36-39) are left alone. Gone from 40 to 41,
#                 where qb_last_year's cap is full (Joe Flacco, traded in Nov 2025 at 40)
#  QB_IR $        a 28+ journeyman quarterback on injured reserve on a bad team: in his first season there, under ~22.3 -> 21.3
#                 implied points a game, at most one top-12 season in six years, never an MVP (Carson Wentz Nov 2022, "under
#                 $30"; also Marcus Mariota that winter). Daniel Jones 2025 stays up: the Colts were good
#  JAILED $       arrested and let go by his team (Henry Ruggs, Nov 2 2021: under $5). From the dated events in
#                 data/faab_value/offfield_events.csv, kind "legal"
#  UNSIGNED_PRE $ a free agent as the season arrives (from UNSIGNED_FROM days out; Leonard Fournette Sept 2023 vs rookie Tank Dell);
#                 UNSIGNED_CAP takes over from kickoff
# RB_*, QB_BACKUP, QB_JOURNEY and UNSIGNED_PRE only touch cheap players: full under $175, gone at $350, so a hurt starter keeps
# his price. A general floor for the next back up behind a good or injury-prone lead was tried first and is NOT here: over all
# 819 swaps managers drop those backs about as often as they add them (94 vs 111) and it cost metric 26 twelve swaps.
TE_ROPE = 28.0
TE_ROPE_NYG = 0.3
WR_ROPE = 13.5
RB_STALLED = 16.5
RB_FILLIN = 6.5
# RENTAL_ROLL  in the last days of January, when this season's average has just become last season's, a rental is judged on it in full, as the day before (Zack Moss, January 25, 2024)
RENTAL_ROLL = True
RB_STOPGAP = 10.0
QB_BACKUP = 40.0
QB_JOURNEY = 30.0
QB_L1 = 1
# RENTAL_END days since kickoff over which the bit-part cap (RENTAL) ends: mid March to mid April, when he has signed somewhere or has not (2026-12-26). It faded from mid January to
#            March 1, so players whose deals had just run out rose for six weeks with no news (Russell Wilson, 2025: $25 to $98)
RENTAL_END = (215, 185)
QB_IR = 24.0
JAILED = 3.0
#  CASE_OPEN      cut while a serious legal case is open (data/faab_value/open_cases.csv): his team may not play him and a ban is likely. Deshaun Watson, March 2021 to
#                 March 2022, read $1,700 to $2,300 through a season Houston held him out of
CASE_OPEN = 0.5
#  CAMP_IR        cut (backs, others) from roster cutdown until the injury tag starts: a player on injured reserve, PUP or the non-football injury list for week 1. Backs
#                 fell about half once tagged, others about a fifth. J.K. Dobbins September 2021 read $1,184. A suspended player has his own rule
CAMP_IR = (0.45, 0.2)
#  CAMP_ROOKIE    share of it waived for a rookie picked in the top 32 (none at 45): a lost year costs him less, and our league still took Travis Etienne Jr. 1.06 four days
#                 after he was ruled out for 2021. Season-ending injuries before cutdown start on the day they were reported (data/faab_value/camp_season_enders.csv)
CAMP_ROOKIE = 0.45
#  RENTAL         weight toward RENTAL_CAP ($) over the first games of a season (RENTAL_WK) for a bit-part player whose NFL deal ends with it: he has no job after it, so
#                 a buyer gets the weeks left. None from RENTAL_V[1] up, at a starter's scoring (RENTAL_PPG: quarterbacks, others), under RENTAL_AGE (undrafted: 24-25), while
#                 injured or after a lost year. RENTAL_POS: how much of it a QB / RB / WR / TE gets. Mitchell Trubisky (December 23, 2020) read $70, Jeff Wilson $74
RENTAL, RENTAL_WK, RENTAL_V, RENTAL_PPG, RENTAL_AGE, RENTAL_POS = 0.9, (0, 6), (90, 160), ((18.5, 15.5), (12.5, 10)), (25.3, 26.3), (1, 1, 0, 0.5)
RENTAL_CAP = 25.0
RENTAL_QB_OUT = .65        # ... and this much less for a passer who had the job (50% to 70% of the snaps in his games, four to seven of them, 11 to 14 points lately), from the season's last days (118 to 126 days after kickoff): somebody signs him to start or to compete (Oliver 2026-12-30: Mitchell Trubisky
#                            $35 to $75 as a free agent, January 11 to March 17, 2021)
RENTAL_LEAD = 1.0          # a back with 12 points a game lately (none at 10) and 11 expected in his last game (none at 8) leads his backfield: no bit-part player (Devin Singletary, January 2024)
QB_MID = 60.0
QB_MID_AGE = 0.33
QB_MID_HI = 10.0
QB_MID_LEFT = 1.8
QB_MID_MIN = 45.0
QB_MID_FADE = 0.13
QB_MID_END = (41.0, 40.0)
UNSIGNED_PRE = 40.0
UNSIGNED_FROM = -30.0
SWAP_CHEAP = (175.0, 350.0)


def swap_review(V, R):
    from .faab_features import KO
    V = np.asarray(V, dtype=float); out = np.nan_to_num(V, nan=1.0)
    ramp = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))     # 0 at a, 1 at b (NaN = 0)
    c = lambda n, nan=0.0: np.nan_to_num(np.asarray(col(R, n), dtype=float), nan=nan)

    def cap(x, at, w):
        return np.where((w > 0) & (x > at), np.exp((1 - w) * np.log(np.maximum(x, 0.5)) + w * np.log(at)), x)

    d = pd.to_datetime(R.date); y = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda v: KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08")))).values
    days = (d.values - ko) / np.timedelta64(1, "D")                               # since this season's kickoff (March 1 on: the next)
    season = ramp(days, -30, -10) * ramp(days, 130, 110)
    pos = R.pos.values; fit = 1.0 - (np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out")) if "injury" in R else np.zeros(len(R)))
    age, exp, pick = c("age", 25), c("exp"), c("e_x_draft_pick", 260); dc = c("e_x_dc_rank", 9)
    cur, last = c("e_x_ppg_cur"), c("e_x_ppg_l0"); gp, tg = c("e_x_gp_cur"), c("e_x_team_games_cur")
    cheap = ramp(out, SWAP_CHEAP[1], SWAP_CHEAP[0])

    if TE_ROPE:
        w = (pos == "TE") * season * fit * ramp(age, 25, 23.5) * ramp(exp, 2, 1) * ramp(dc, 2, 1) * ramp(pick, 180, 120) * ramp(cur, 4, 7.5) * ramp(gp, 0, 1)
        out = np.maximum(out, TE_ROPE * w * (1 + TE_ROPE_NYG * c("e_x_nyg") * (exp == 0)))
    if WR_ROPE:
        w = (pos == "WR") * season * fit * ramp(exp, 4, 3) * ramp(pick, 130, 100) * ramp(c("e_x_cur_xfp_share"), 0.08, 0.13) * ramp(gp, 0, 2)
        out = np.maximum(out, WR_ROPE * w)
    if RB_FILLIN:
        w = (pos == "RB") * ramp(days, 112, 126) * ramp(days, 172, 155) * ramp(exp, 0, 1) * ramp(dc, 1, 2) * ramp(c("e_x_line", 9), 3, 2) * c("e_x_lead_out") * ramp(pick, 64, 110)
        played = np.where(gp > 0, gp, c("e_x_l0_games"))                          # last season's games once the year has rolled over
        out = cap(out, RB_FILLIN * (1 + 3 * ramp(played, 5, 12)), cheap * w)
    if RB_STALLED:
        w = (pos == "RB") * season * fit * ramp(exp, 0, 1) * ramp(exp, 4, 3) * ramp(c("e_x_ppg_l0", 9), 5, 3) * ramp(c("e_x_ppg_cur", 9), 5.5, 4) * ramp(gp, 0, 1) * ramp(tg, 1, 3) * (1 - c("e_x_lead_out"))
        out = cap(out, RB_STALLED, cheap * w)
    if RB_STOPGAP:
        w = (pos == "RB") * season * ramp(age, 25, 26.5) * ramp(exp, 2, 4) * ramp(last, 6, 4) * ramp(cur, 13, 10) * ramp(tg, 2, 5) * ramp(gp / np.maximum(tg, 1), 0.6, 0.4)
        out = cap(out, RB_STOPGAP, cheap * w * ramp(gp, 0, 1) * ramp(dc, 1, 2) * ramp(c("e_x_best_rank_4y", 99), 16, 26))
    # a QB's points a game: this season's games plus two games' worth of last season
    wl = 2.0 * ~np.isnan(np.asarray(col(R, "e_x_ppg_l0"), dtype=float)); wc = gp * ~np.isnan(np.asarray(col(R, "e_x_ppg_cur"), dtype=float))
    if QB_L1:   # too few games last season for an average: the season before speaks for him (Joshua Dobbs, January 2025: $13 -> $122 when his two starts stopped counting)
        w1 = 2.0 * ((wc + wl) == 0) * ~np.isnan(np.asarray(col(R, "e_x_ppg_l1"), dtype=float)); wl = wl + w1; last_qb = np.where(w1 > 0, c("e_x_ppg_l1"), last)
    else: last_qb = last
    ppg = (wc * cur + wl * last_qb) / np.maximum(wc + wl, 1e-9); qb = (pos == "QB") * ((wc + wl) > 0); top12 = c("e_x_top12_6y")
    if QB_MID:
        ahead = np.maximum(np.clip(1 - days / 120.0, 0, 1), np.clip((days - 125) / 45.0, 0, 1)); old = np.clip(age - 33, 0, 8)
        at = QB_MID * np.exp(np.interp(ppg, [13, 16.3, 17.2, 18], np.log([0.33, 1.0, QB_MID_HI, 6 * QB_MID_HI])) - QB_MID_AGE * old + QB_MID_LEFT * ahead)
        w = qb * ramp(age, 31.8, 33.4) * ramp(age, *QB_MID_END) * (1 - ramp(c("e_x_aw_mvp"), 0.1, 0.3)) * (1 - ramp(top12, 2, 4) * ramp(age, 39, 36))
        out = cap(out, np.maximum(at, QB_MID_MIN * np.exp(-QB_MID_FADE * old)), w)
    late = ramp(c("e_x_draft_pick", 250), 20, 64)
    if QB_BACKUP:
        out = cap(out, QB_BACKUP, cheap * qb * late * fit * ramp(exp, 1, 2) * ramp(tg, 4, 8) * ramp(gp / np.maximum(tg, 1), 0.5, 0.25))
    if QB_JOURNEY:
        out = cap(out, QB_JOURNEY, cheap * qb * late * ramp(age, 28, 31) * (1 - ramp(top12, 0, 1)) * ramp(ppg, 18, 16.3))
    if QB_IR and "injury" in R:
        w = qb * np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP")) * c("e_x_new_team") * ramp(age, 27, 28.5) * ramp(c("e_x_team_implied_cur", 99), 22.3, 21.3)
        out = cap(out, QB_IR, w * ramp(top12, 3, 1) * (1 - ramp(c("e_x_aw_mvp"), 0.1, 0.3)))
    if RENTAL:
        since = np.where(days < -150, days + 365, days)
        w = ramp(np.nan_to_num(deal_left(R), nan=9), 1, 0) * np.maximum(ramp(age, *RENTAL_AGE), ramp(pick, 230, 262) * ramp(age, 24, 25)) \
            * np.maximum(ramp(tg, *RENTAL_WK), ramp(since, 60, 100)) * ramp(since, *RENTAL_END) * ramp(out, *RENTAL_V[::-1]) * fit * ramp(np.maximum(c("e_x_l0_games"), gp), 2, 6) \
            * np.select([pos == "QB", pos == "RB", pos == "WR"], RENTAL_POS[:3], RENTAL_POS[3]) \
            * np.where(pos == "QB", ramp(np.maximum(cur, last), *RENTAL_PPG[0]), ramp(np.where(RENTAL_ROLL & (tg < 1) & (since >= 130), last, np.maximum(cur, last * .9)), *RENTAL_PPG[1])) \
            * (1 - RENTAL_QB_OUT * (pos == "QB") * ramp(since, 118, 126) * ramp(np.where(tg > 0, c("e_x_cur_off_pct"), c("e_x_l0_off_pct")), .5, .7) * ramp(np.where(tg > 0, gp, c("e_x_l0_games")), 4, 7) * ramp(c("e_x_form_last"), 11, 14)) \
            * (1 - RENTAL_LEAD * (pos == "RB") * ramp(last, 10, 12) * ramp(c("e_x_lg_xfp"), 8, 11))
        # a first-round pick in his fourth year may still have the fifth-year option, which the contract table does not show: only a quarterback who lost the job counts
        w = w * (1 - ramp(pick, 40, 32) * np.where(pos == "QB", ramp(np.where(tg > 0, gp / np.maximum(tg, 1), c("e_x_l0_games") / 17), .65, .85), ramp(exp, 4, 3)))
        out = cap(out, RENTAL_CAP, RENTAL * w)
    if CAMP_IR and "injury" in R:
        out = out * (1 - np.where(R.pos.values == "RB", *CAMP_IR) * np.clip(c("e_x_camp_ir"), 0, 1) * (c("e_x_pup_open") < .5) * (c("e_x_suspended") == 0) * (R.injury.fillna("").astype(str).values == "") \
                   * (1 - CAMP_ROOKIE * (c("exp") == 0) * ramp(c("e_x_draft_pick", 260), 45, 32)))
    if CASE_OPEN:
        out = out * (1 - CASE_OPEN * np.clip(c("e_x_case"), 0, 1))
    if JAILED:
        out = cap(out, JAILED, np.clip(c("e_x_jailed"), 0, 1))
    if UNSIGNED_PRE:
        out = cap(out, UNSIGNED_PRE, cheap * np.clip(c("e_x_unsigned") - c("e_x_suspended"), 0, 1) * ramp(days, UNSIGNED_FROM, -4) * ramp(days, 150, 130))
    return np.where(np.isnan(V), V, out)


# A veteran receiver whose team added more targets than it lost this summer (Hunter Renfrow 2022 once Davante Adams came, Jamison
# Crowder 2021): up to this much off, full when the team added 12%+ of its targets net, before the season and through its first
# three games. Not for a player in his first two years or worth over $250 -> $330 (he is the one the others make room for)
# or under $90 -> $30 (little left to lose).
WR_CROWD = 0.25
# WR_CROWD_DAYS (forty-ninth round; Oliver: "No sharp cutoffs") days of the year over which it comes in, May 1 to June 15: it was all there on May 1 (Amari Cooper, May 7, 2024, $147 to $100 in a week)
WR_CROWD_DAYS = (121.0, 166.0)


def vacated(R):
    """the share of his position's work his team lost over the summer (e_x_vacated), carried into the season's first weeks (e_x_vacated_on): the
    preseason rules fade over the first games, and with the blank from kickoff on they stopped overnight"""
    v = col(R, "e_x_vacated")
    return np.where(np.isnan(v), col(R, "e_x_vacated_on"), v) if "e_x_vacated_on" in R else v


def wr_crowd(V, R):
    """the summer cut on a veteran receiver whose room filled up (see WR_CROWD)"""
    V = np.asarray(V, dtype=float)
    if "pos" not in R or "e_x_vacated" not in R: return V
    r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda n, d=0.0: np.nan_to_num(np.asarray(col(R, n), dtype=float), nan=d)
    mo = pd.to_datetime(R.date).dt.month.values
    w = (R.pos.values == "WR") * np.isin(mo, (5, 6, 7, 8, 9, 10)) * r(z("e_x_gp_cur"), 3, 0) * r(z("e_x_team_games_cur"), 4, 1) * r(np.nan_to_num(vacated(R)), -.02, -.12) * r(z("exp"), 1, 3) * r(V, 330, 250) * r(V, 30, 90)
    if WR_CROWD_DAYS: w = w * r(pd.to_datetime(R.date).dt.dayofyear.values, *WR_CROWD_DAYS)
    return V * (1 - WR_CROWD * np.nan_to_num(w))


# (Oliver 2026-12-24, his notes on 29 of the 93 swaps KTC had right and these values wrong) What the league weighed that day. Same
# kind of rule as swap_review: soft (the right player higher), ramps, stats and depth charts only, no names. Floors only raise.
# Caps lower on a log scale and only touch cheap players: full under $55, gone at $115 (FRINGE_JOB_TOP), so no real asset is cut.
# Each is $ (0 = off). A player a cap has just lowered gets no floor.
#  floors
#   STAR_ONCE     a receiver with an All-Pro season behind him who has not played yet this season (gone after 3 games): "a
#                 speculative floor of 5ish based on past success" (Josh Gordon 2021); a back gets STAR_ONCE_RB of it ("bigger for WRs")
#   WR_WIDE_OPEN  first on the chart, on the field nearly every play, 20%+ of his team's expected points, in the first weeks (Malik
#                 Washington 2026: "a wide open offense who got opportunity")
#   WR_GIANTS     a Giants receiver who plays 80%+ of the snaps: the league's Giants premium (Darius Slayton 2025)
#   WR_BOOM       a receiver with a 15 -> 24 point game this week (Marquez Valdes-Scantling 2024: "better boom chance")
#   RB_ROOKIE_OLD a rookie back behind a lead of 28 -> 30.5 or in a room without a lead, until he has had his chance and done little
#                 (Adam Randall 2026: "rookie boost esp bc RB1 is old"; Kyren Williams 2022: "age upside")
#   RB_TWO        a back in years 2-3 second on the chart behind an ordinary lead (Ty Chandler 2023: "looked like the backup")
#   RB_TWO_UP     the same with the lead hurt, whoever he is (Sione Vaki 2026)
#   RB_SHOWED     a backup who beat his chances last season, before this one starts (Jordan Mason 2024: "proven ability when given chance")
#   RB_NEXT_MAN   second on the chart the week the lead leaves a game hurt, before any tag shows (Darrel Williams 2021-10-13)
#   RB_BACKUP     second on the chart with 5+ yards a carry over three seasons (Justin Jackson 2021: "proven as a backup")
#   RB_LEADS      a drafted back under 26 who tops the chart as the season opens (MarShawn Lloyd 2026, Josh Jacobs not available)
#   QB_SHOT       a rookie quarterback next in line behind a 31 -> 33 year old who scores little (Spencer Rattler 2024: "was going to
#                 get a shot")
#   QB_PAID       a starter under contract for 2+ more years after a top-16 season (Jimmy Garoppolo 2020: "a contract to back up his value")
#   QB_SECOND     a second-year starter taken from pick 20 -> 32 to 60 after a 12 -> 18 point game (Drew Lock 2020: "a good shot")
#   TE_SECOND     a top-80 tight end after a season with 50%+ of the snaps and 5 -> 6.5 PPR a game, in the winter (Brenton Strange 2025)
#   RB_SIGNED     a back under 30 with a recent useful season, in his first three weeks with a new team (J.K. Dobbins 2026)
#  caps
#   RB_OLD_END    a back 31 -> 32 once the season is over (Mark Ingram 2022: "about to retire")
#   RB_THIRD      third on the chart, under 30% -> 15% of the snaps and 7 -> 4.5 points a game, no real share of the last game
#                 (La'Mical Perine 2020, Demetric Felton 2021, Tyrone Tracy Jr. 2026: "relegated to special teams"); 3x as much for a
#                 rookie or one with some snaps. Prices under $22 -> $37 are left alone
#   WR_NOTHING    a receiver outside the first two rounds with nothing to show after his first season or two, from its last weeks on
#                 (Anthony Schwartz 2021, Jermaine Burton 2025)
#   RB_NO_JOB     a day-3 back who did nothing last season and whose room did not open up (Isaiah Spiller 2023)
#   RB_REPLACE    an undrafted veteran behind a healthy lead, under 4 yards a carry (Darrel Williams 2021: "replacement level")
#   RB_POOR       an undrafted back playing for now and scoring under his chances (Tony Jones 2023)
#   RB_FADED      a fourth-year or older back third on the chart by midseason (Isiah Pacheco 2026)
#   WR_ONE_HIT    a late pick with 1-3 big games and nothing before them (Travis Fulgham 2020)
#   WR_REPLACE    a receiver 27+ outside the first five rounds, no top-55 season in four years, on a losing team (Nick Westbrook-Ikhine 2025)
#   WR_FLUBBED    a former top-40 pick after three seasons without a top-48 one, scoring under his chances (Elijah Moore 2024)
#   WR_PART       a receiver past his rookie year on 60% -> 45% of the snaps and 10 -> 8.5 points a game after three games; fades by
#                 $160, not $115 (Mecole Hardman Jr. and Hunter Renfrow 2020)
#   QB_OLD_BACKUP a 37 -> 39 year old on the bench without a top-12 season in six years (Joe Flacco 2024 and 2025)
#   QB_LATE_PICK  a sixth-round-or-later quarterback in years 1-3 on a losing team, no top-12 season (Gardner Minshew 2020); the one
#                 cap that reaches dearer players, down to 28% of the price at most
ROLES = dict(STAR_ONCE=5.0, STAR_ONCE_RB=0.6, WR_WIDE_OPEN=12.0, WR_GIANTS=6.0, WR_BOOM=3.0, RB_ROOKIE_OLD=12.0, RB_TWO=6.0, RB_TWO_UP=9.0, RB_SHOWED=42.0,
             RB_BACKUP=9.2, RB_LEADS=35.0, QB_SHOT=14.0, QB_PAID=95.0, QB_SECOND=95.0, TE_SECOND=15.0, RB_SIGNED=8.0,
             RB_OLD_END=5.0, RB_THIRD=4.5, WR_NOTHING=7.0, RB_NO_JOB=10.0, RB_REPLACE=17.0, RB_POOR=6.0, RB_FADED=8.0, WR_ONE_HIT=16.0,
             WR_REPLACE=10.0, WR_FLUBBED=11.0, QB_OLD_BACKUP=4.0, QB_LATE_PICK=85.0,
             RB_NEXT_MAN=35.0, WR_PART=80.0)
FRINGE_JOB_TOP = (55.0, 115.0)
FRINGE_MAX_CUT = (0.75, 0.92)   # the most a cap takes off a price (Oliver 2026-12-24: a rule that cuts 95% "makes me less confident");
#                                 the second only for a third back on the field for 12% -> 4% of the snaps ("special teams at best")


def fringe_roles(V, R, roles=None):
    """the floors and caps for fringe players by role (see ROLES)"""
    from .faab_features import KO
    if "pos" not in R or "e_x_dc_rank" not in R: return V
    V = np.asarray(V, dtype=float); lo = np.zeros(len(V)); hi = [] ; K = ROLES if roles is None else roles
    ramp = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))     # 0 at a, 1 at b (NaN = 0)
    raw = lambda n: np.asarray(col(R, n), dtype=float); c = lambda n, nan=0.0: np.nan_to_num(raw(n), nan=nan)
    d = pd.to_datetime(R.date); y = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda v: KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08")))).values
    days = (d.values - ko) / np.timedelta64(1, "D"); season = ramp(days, -30, -10) * ramp(days, 130, 110); winter = ramp(days, 112, 126) * ramp(days, 172, 155)
    pos = R.pos.values; rb, wr, te, qb = (pos == p for p in ("RB", "WR", "TE", "QB")); inj = R.injury.fillna("").astype(str).values if "injury" in R else np.full(len(V), "")
    ir = np.isin(inj, ("IR", "PUP")); fit = ~np.isin(inj, ("IR", "PUP", "Out"))
    age, exp, pick, dc = c("age", 25), c("exp", 9), c("e_x_draft_pick", 260), c("e_x_dc_rank", 9)
    gp, tg = c("e_x_gp_cur"), c("e_x_team_games_cur"); snap, snap0 = c("e_x_cur_off_pct"), c("e_x_l0_off_pct")
    cur, last = raw("e_x_ppg_cur"), raw("e_x_ppg_l0"); xs, xs0 = c("e_x_cur_xfp_share"), c("e_x_l0_xfp_share")
    early = ramp(tg, 6, 1); pre = ramp(days, -45, -30) * ramp(gp, 1, 0) * ramp(tg, 2, 0); best = c("e_x_best_rank_4y", 300)
    signed = (c("e_x_unsigned") < .5) & (c("e_x_suspended") <= 0) & (c("e_x_career_over") <= 0)

    up = np.maximum(c("e_x_lead_out"), c("e_x_lead_left"))                             # the lead is out, or left his last game hurt

    def floor(k, w): np.maximum(lo, K.get(k, 0.0) * np.clip(np.nan_to_num(w), 0, 1), out=lo)

    def cap(k, w, scale=1.0, unused=0.0):
        keep = 1 - (FRINGE_MAX_CUT[0] + (FRINGE_MAX_CUT[1] - FRINGE_MAX_CUT[0]) * unused)
        hi.append((np.maximum(np.maximum(K.get(k, 0.0), 1e-9) * scale, keep * np.nan_to_num(V)), np.clip(np.nan_to_num(w), 0, 1) * (K.get(k, 0.0) > 0)))
    star = ramp(c("e_x_aw_allpro1") + .5 * c("e_x_aw_allpro2"), .05, .15) * season * signed * fit * ramp(age, 34, 32) * ramp(gp, 3, 0)
    floor("STAR_ONCE", star * np.where(wr, 1.0, np.where(rb, K.get("STAR_ONCE_RB", 0.0), 0.0)))
    floor("WR_WIDE_OPEN", wr * season * fit * early * ramp(gp, 0, 1) * ramp(dc, 2, 1) * ramp(snap, .7, .85) * ramp(xs, .15, .20) * ramp(age, 29, 27))
    floor("WR_GIANTS", wr * season * fit * c("e_x_nyg") * ramp(gp, 0, 1) * ramp(snap, .6, .8) * ramp(dc, 3, 2) * ramp(age, 32, 30))
    floor("WR_BOOM", wr * season * fit * ramp(c("e_x_lg_pts"), 15, 24) * ramp(c("e_x_lg_days", 99), 12, 7) * ramp(age, 33, 31))
    room = np.maximum(ramp(c("e_x_room_age", 0), 28, 30.5), ramp(c("e_x_room_best", 9), .24, .17))
    shown = ramp(gp, 2, 5) * ramp(np.nan_to_num(cur, nan=0), 6, 4)                    # had his chance and did little
    floor("RB_ROOKIE_OLD", rb * season * (exp == 0) * room * ramp(pick, 230, 190) * (1 - shown) * signed)
    lead = c("e_x_lead_ppg", 11.5); young2 = rb * season * ramp(exp, 0, 1) * ramp(exp, 4, 3) * ramp(pick, 230, 180) * ramp(age, 27, 26) * (dc < 2.5) * ramp(dc, 1, 2)
    floor("RB_TWO", young2 * signed * ramp(lead, 10.5, 9) * ~ir)
    floor("RB_TWO_UP", young2 * signed * c("e_x_lead_out") * ~ir)
    floor("RB_NEXT_MAN", rb * season * fit * (dc < 9) * ramp(dc, 3, 2) * c("e_x_lead_left") * ramp(lead, 8, 12) * ramp(age, 32, 31) * signed)
    floor("RB_SHOWED", rb * pre * season * fit * ramp(exp, 0, 1) * ramp(exp, 4, 3) * ramp(c("e_x_l0_fpoe_pg"), .8, 1.1) * ramp(xs0, .12, .08) * ramp(snap0, .02, .06) * signed)
    floor("RB_BACKUP", rb * season * fit * (dc < 2.5) * ramp(dc, 1, 2) * ramp(c("e_x_ypc_3s"), 4.6, 5.1) * ramp(age, 29, 27.5) * ramp(gp, 0, 2))
    floor("RB_LEADS", rb * season * fit * ramp(tg, 3, 0) * ramp(dc, 2, 1) * ramp(age, 27, 26) * ramp(pick, 150, 110) * signed)
    floor("QB_SHOT", qb * season * fit * (exp == 0) * ramp(pick, 200, 160) * ramp(c("e_x_room_age"), 31, 33) * ramp(c("e_x_room_best", 99), 20, 17) * ramp(c("e_x_qb_ahead"), 2, 1))
    job = qb * season * fit * ramp(dc, 2, 1) * ramp(age, 33, 31)
    floor("QB_PAID", job * ramp(c("e_x_contract_left"), 1, 2) * ramp(best, 20, 16) * ramp(last, 13, 15) * ramp(np.where(gp > 0, cur, 99), 9.5, 12))
    floor("QB_SECOND", job * (exp >= 1) * ramp(exp, 2, 1) * ramp(pick, 80, 60) * ramp(pick, 20, 32) * ramp(gp, 0, 2) * ramp(c("e_x_lg_pts"), 12, 18))
    floor("TE_SECOND", te * winter * fit * ramp(exp, 0, 1) * ramp(exp, 4, 3) * ramp(pick, 110, 80) * ramp(np.where(gp > 0, snap, snap0), .35, .5) * ramp(np.where(gp > 0, cur, last), 5, 6.5))
    floor("RB_SIGNED", rb * season * fit * ramp(c("e_x_new_team_days", 99), 42, 21) * ramp(age, 30.5, 29) * ramp(np.fmax(last, np.nan_to_num(cur)), 7, 10))
    now = np.where(gp > 0, cur, last); act = np.where(gp > 0, snap, snap0)
    cap("RB_OLD_END", rb * winter * ramp(age, 31, 32) * ramp(now, 12, 9))
    late = ramp(pick, 64, 100)
    quiet = ramp(c("e_x_lg_xfp"), 9, 6)                                               # a real share of the last game: he may be taking over
    part = wr * season * fit * (exp >= 1) * ramp(gp, 1, 3) * ramp(snap, .60, .45) * ramp(cur, 10, 8.5)
    cap("RB_THIRD", ramp(V, 22, 37) * quiet * (dc < 9) * rb * season * late * ramp(dc, 2, 3) * ramp(snap, .30, .15) * ramp(cur, 7, 4.5) * ramp(gp, 0, 1) * (1 - up), 1 + 2 * np.maximum(ramp(snap, .04, .12), ramp(exp, 2, 0)), unused=ramp(snap, .12, .04) * ramp(exp, 0, 2))
    cap("WR_NOTHING", wr * np.minimum(season + winter, 1) * quiet * ramp(pick, 60, 80) * ramp(exp, 3, 1) * np.where(gp > 0, ramp(tg, 12, 16) * ramp(gp, 4, 8) * ramp(cur, 5, 3.5) * ramp(xs, .08, .055), (exp >= 1) * ramp(last, 4, 2.5) * ramp(snap0, .3, .2)))
    cap("RB_NO_JOB", rb * pre * season * ramp(pick, 80, 115) * ramp(exp, 0, 1) * ramp(exp, 4, 3) * ramp(np.nan_to_num(last, nan=0), 5, 4.3) * ramp(snap0, .25, .15) * ramp(c("e_x_vacated"), .10, .06) * ramp(dc, 1, 2) * ramp(c("e_x_l0_fpoe_pg"), .8, .2))
    cap("RB_REPLACE", rb * season * ramp(pick, 180, 220) * ramp(exp, 2, 3) * ramp(dc, 1, 2) * (1 - up) * ramp(c("e_x_ypc_3s", 9), 4.2, 3.9) * ramp(best, 36, 50) * ramp(cur, 14, 11))
    cap("RB_POOR", rb * season * (1 - up) * ramp(pick, 180, 220) * ramp(exp, 1, 2) * ramp(gp, 0, 1) * ramp(raw("e_x_cur_fpoe_pg"), -1, -2) * ramp(best, 50, 80) * ramp(cur, 11, 9) * ramp(c("e_x_ypc_3s"), 4.7, 4.3))
    cap("RB_FADED", rb * season * fit * ramp(exp, 3, 4) * ramp(dc, 2, 3) * ramp(cur, 10, 9) * ramp(act, .6, .45) * ramp(gp, 0, 1) * ramp(tg, 5, 10))
    cap("WR_ONE_HIT", wr * season * ramp(pick, 120, 170) * ramp(exp, 0, 1) * ramp(gp, 5, 3) * ramp(best, 100, 160) * ramp(cur, 12, 16))
    cap("WR_REPLACE", wr * np.minimum(season + winter, 1) * ramp(pick, 150, 190) * ramp(age, 26.5, 27.5) * ramp(exp, 3, 4) * ramp(best, 45, 60) * ramp(now, 12, 10) * ramp(np.where(tg > 0, c("e_x_team_win_cur", 1), c("e_x_team_win_l0", 1)), .55, .35))
    cap("WR_FLUBBED", wr * pre * season * ramp(pick, 60, 40) * ramp(exp, 2, 3) * ramp(best, 36, 48) * ramp(c("e_x_l0_fpoe_pg"), -1.2, -2.0) * ramp(last, 10.5, 9))
    cap("QB_OLD_BACKUP", qb * season * ramp(age, 36.5, 38.5) * ramp(dc, 1, 2) * ramp(c("e_x_top12_6y"), 2, 1) * ramp(cur, 17.5, 15) * ~(c("e_x_aw_mvp") > .1))
    late_qb = qb * np.maximum(season, 0) * ramp(pick, 120, 170) * ramp(exp, 0, 1) * ramp(exp, 4, 3) * ramp(c("e_x_team_win_cur", .5), .35, .2) * ramp(tg, 2, 5) * ramp(c("e_x_top12_6y"), 1, 0)
    out = np.nan_to_num(V, nan=1.0); cheap = ramp(out, FRINGE_JOB_TOP[1], FRINGE_JOB_TOP[0])
    for at, w in hi:
        w = w * cheap; out = np.where((w > 0) & (out > at), np.exp((1 - w) * np.log(np.maximum(out, 0.5)) + w * np.log(at)), out)
    for k, w, top in (("WR_PART", part, (100.0, 160.0)),):
        if K.get(k, 0.0) > 0:
            w = np.clip(np.nan_to_num(w), 0, 1) * ramp(out, top[1], top[0])
            out = np.where((w > 0) & (out > K[k]), np.exp((1 - w) * np.log(np.maximum(out, .5)) + w * np.log(K[k])), out)
    a = np.maximum(K.get("QB_LATE_PICK", 0.0), .28 * out)
    if K.get("QB_LATE_PICK", 0.0) > 0: out = np.where(out > a, np.exp((1 - late_qb) * np.log(np.maximum(out, .5)) + late_qb * np.log(a)), out)
    out = np.where(out < .97 * V, out, np.maximum(out, lo))                            # a player just capped gets no floor
    return np.where(np.isnan(V), V, out)


# (Oliver 2026-12-23, Tom Brady at $1,197-1,536 in January 2022, aged 44: "he was clearly a one year aging 40+ vet he should've
# been worth way way less than that"; the call: under $100) A quarterback in his 40s has one season left at most, whatever he
# scores, so he is worth at most what is left of it: QB_OLD_SEASON $ at kickoff with the whole season ahead, falling evenly
# to QB_OLD_CAP $ over its 17 weeks, and staying there until the next one is QB_OLD_PRE days away (then back up as his
# return firms up). The QB twin of OLD_CAP (36+ at the other positions), on a log scale, only down, ramping in over the ages
# QB_OLD_AGES. Last stage of all, so no smoother stretches it. A fade from 38.5 failed the Matthew Stafford "just under a
# first" call (38.7 on 10-24); a flat $90 all year undersold Drew Brees and Brady at the 2020 startup draft (c78). 0 = off.
QB_OLD_CAP = 90.0
QB_OLD_SEASON = 300.0
QB_OLD_PRE = 60
QB_OLD_AGES = (39.0, 41.0)


def qb_last_year(V, R):
    from .faab_features import KO
    V = np.asarray(V, dtype=float); a, b = QB_OLD_AGES
    w = (R.pos.values == "QB") * np.clip((np.nan_to_num(col(R, "age"), nan=25) - a) / (b - a), 0, 1)
    if not (w > 0).any(): return V
    d = pd.to_datetime(R.date); y = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda v: KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08")))).values
    ahead = np.interp((d.values - ko) / np.timedelta64(1, "D"), [-QB_OLD_PRE, 0, 17 * 7], [0, 1, 0])   # share of his season still to come
    cap_ = np.exp((1 - ahead) * np.log(QB_OLD_CAP) + ahead * np.log(QB_OLD_SEASON)); v = np.nan_to_num(V)
    return np.where((w > 0) & (v > cap_), np.exp((1 - w) * np.log(np.maximum(v, 0.5)) + w * np.log(cap_)), V)


# (readiness loop, 2026-12-14; Oliver 12-14: "what if you only do it for some players") A cheap backup's value drifts
# down week to week on snaps and touches he gets only when someone ahead of him sits; the league does not reprice a
# backup on one quiet week (stability 46: ~70% of 10+ rank-point moves were players under $25). For a backup (WR/TE
# second or lower on the depth chart, any position third or lower, or off the chart) a DROP is slowed: his value is
# the larger of today's and an exponential average (log1p $, time constant BACKUP_SMOOTH_DAYS) of his earlier values.
# A rise applies at once (an injury ahead makes him a starter that day). It fades in below BACKUP_SMOOTH_MAX $ (full at
# a quarter of it, on a log scale), so starters' and priced players' values never move. RBs second on the chart are left
# out (a backup RB's role swings are real and the waiver bids follow them: with them in, the winning-bid Spearman 17
# fell below target). From Aug 2025 a WR's depth rank is his rank among the team's WRs (ESPN), so a cheap WR2 there
# is a team's second WR; the $40 fade keeps any priced starter out. 0 = off.
# (readiness loop 2026-12-15, far-off trades #4) a receiver listed first on his team's depth chart in season is playing
# every snap he can; at under $5 the model has priced him as roster filler (K.J. Osborn, Vikings starter with Justin
# Jefferson on IR, Oct 2023: $2, sold for a 4th). Raise him up to x exp(TOP_WR_CHEAP), full under $5, gone by $15 (log ramp).
TOP_WR_CHEAP = 0.2
TOP_WR_CHEAP_V = (5.0, 15.0)


def top_wr_cheap(V, R):
    V = np.asarray(V, dtype=float)
    dc = np.nan_to_num(col(R, "e_x_dc_rank"), nan=9); off = np.nan_to_num(col(R, "e_x_offseason")) if "e_x_offseason" in R else np.zeros(len(V))
    lo, hi = TOP_WR_CHEAP_V
    w = (R.pos.values == "WR") * (dc <= 1) * (1 - off) * np.clip((np.log(hi) - np.log(np.maximum(V, 1e-3))) / (np.log(hi) - np.log(lo)), 0, 1)
    return V * np.exp(TOP_WR_CHEAP * w)


BACKUP_SMOOTH_DAYS = 34.0
BACKUP_SMOOTH_MAX = 48.0


def backup_smooth(V, R):
    V = np.asarray(V, dtype=float)
    if "e_x_dc_rank" not in R or "sid" not in R or "date" not in R: return V
    dc = np.nan_to_num(col(R, "e_x_dc_rank"), nan=9)
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    m = (dc >= 3) | ((dc >= 2) & np.isin(pos, ["WR", "TE"]))
    if not m.any(): return V
    sid = R.sid.astype(str).values; d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64)
    o = np.lexsort((d, sid))
    x = np.log1p(np.maximum(np.nan_to_num(V), 0)); f = np.clip((np.log(BACKUP_SMOOTH_MAX) - np.log(np.maximum(V, 1e-3))) / np.log(4), 0, 1)
    xs, ds, ss, ms, fs = x[o].tolist(), d[o].tolist(), sid[o].tolist(), m[o].tolist(), f[o].tolist()
    mv = ((pos == "QB") * np.nan_to_num(col(R, "e_x_moved_off")))[o].tolist() if "e_x_moved_off" in R else [0.0] * len(xs)      # a passer who signs elsewhere is news: nothing of his old price is carried over (Mitchell Trubisky, March 2021)
    ys = list(xs)
    for k in range(1, len(xs)):
        if ms[k] and ss[k] == ss[k - 1] and fs[k] > 0 and not (mv[k] > mv[k - 1]):
            a = np.exp(-(ds[k] - ds[k - 1]) / BACKUP_SMOOTH_DAYS)
            sm = max(a * ys[k - 1] + (1 - a) * xs[k], xs[k])
            ys[k] = fs[k] * sm + (1 - fs[k]) * xs[k]
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V), V, np.expm1(y))


# (readiness loop, 2026-12-23; columns c15 / c26 and metric 26: was the player added worth more than the one dropped, and
# did the swap pay off?) Under $120 the league reprices a player on his last game: owners cut the one who just went
# quiet and add the one who just broke out, while his season averages (all the model read) hardly move. LAST_GAME reads
# his team's latest game (faab_features.last_game; a missed game counts 0). Everything is full under $40 and gone at
# $120, fades out below $8, fades from 12 to 35 days after his last game and over the last three weeks to January 6, and
# together moves a value by at most exp(LAST_GAME_CAP), 2.2x. Terms, each scaled 0 -> 1 ("not hurt" = not Out / IR / PUP):
#   drop   0 -> 7 points under his average before that game, not hurt, and not just back from a long layoff (3 -> 6
#          missed weeks, first 6 -> 3 games back: he is being eased in)
#   xdrop  the same for a QB's expected points, 0 -> 4.9: he lost the job or left the game
#   dud    6 -> 0 points in that game, not hurt
#   pop    0 -> 10 points over his average before it, for a player in his first three years (gone by the third):
#          a young player's breakout is more often a new role than a hot hand
#   low    no game over 15.7 -> 12.5 points among his recent ones, 0 -> 3 games in: no sign of a ceiling
#   two    6.5 -> 12.5 points a game over the last two
#   games  4 -> 8 games played this season
#   idle   a young QB (full through his 2nd year, gone by his 4th), second or higher on the depth chart (gone at third),
#          who has hardly played this season (full at 1 game, gone at 4): teams keep him as the next man up. It needs no
#          recent game, and fades out over team games 14 -> 17
#   next   the rest of idle's lift, only for one who played in his team's last game (5 -> 10 points, actual or expected): he has just stepped in. Teams
#          keep a next man up; our league does not pay for one who has not played (Oliver 2026-12-26 on unowned backup passers: "def too high")
# The share of 819 swaps whose added player was worth more than the dropped one the day before rose in every season,
# 2020-2026 (0.526 -> 0.564 overall). Young RBs get the biggest pop: Kyren Williams $46 -> $101 in September 2023.
LAST_GAME: dict = {"WR:drop": -0.53, "WR:pop": 0.45, "WR:low": -0.25, "TE:drop": -0.6, "TE:low": -0.2, "TE:games": 0.24, "RB:pop": 0.844,
                   "QB:xdrop": -0.4, "QB:pop": 0.25, "QB:two": 0.12, "QB:idle": 0.45, "QB:next": 0.25}
LAST_GAME_CAP = 0.8


def last_game_adjust(V, R):
    """cheap players' values moved by the last game, in season (see LAST_GAME)"""
    V = np.asarray(V, dtype=float)
    if "e_x_lg_pts" not in R: return V
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    c = lambda n: np.asarray(col(R, n), dtype=float)
    lv = np.log(np.maximum(np.where(np.isnan(V), 1.0, V), .5)); cheap = r(lv, np.log(120), np.log(40)) * r(lv, np.log(2), np.log(8))
    pts, avg, n = c("e_x_lg_pts"), np.nan_to_num(c("e_x_lg_avg")), c("e_x_lg_n"); tg = np.nan_to_num(c("e_x_team_games_cur"))
    on = cheap * r(c("e_x_lg_days"), 35, 12) * r(c("e_x_lg_left"), 0, 3) * ~np.isnan(pts)
    fit = 1.0 - np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out"))
    back = r(tg - 1 - n, 3, 6) * r(n, 6, 3); high = c("e_x_recent_max3")
    T = {
        "drop": on * r(avg - pts, 0, 7) * fit * (1 - back), "xdrop": on * r(np.nan_to_num(c("e_x_lg_xavg")) - c("e_x_lg_xfp"), 0, 4.9) * fit,
        "dud": on * r(pts, 6, 0) * fit, "pop": on * r(pts - avg, 0, 10) * r(c("exp"), 3, 1),
        "low": on * r(high, 15.7, 12.5) * r(n, 0, 3), "two": on * r(c("e_x_lg_pts2"), 6.5, 12.5),
        "games": on * r(c("e_x_gp_cur"), 4, 8),
        "idle": cheap * (tg >= 1) * r(tg, 17, 14) * r(np.nan_to_num(c("e_x_cur_games")), 4, 1) * r(c("exp"), 4, 2) * r(np.nan_to_num(c("e_x_dc_rank"), nan=1), 3, 2),
    }
    T["next"] = T["idle"] * r(np.fmax(c("e_x_lg_xfp"), pts), 5, 10) * r(c("e_x_lg_days"), 14, 9)
    t = np.zeros(len(V))
    for k, b in LAST_GAME.items():
        P, term = k.split(":")
        t += b * T[term] * (pos == P)
    return np.where(np.isnan(V), V, V * np.exp(np.clip(t, -LAST_GAME_CAP, LAST_GAME_CAP)))


# (2026-12-23) A running back 27 or older whom a new team signs in midseason, who has not played a game and is on no depth
# chart, is a practice-squad arm; last season's points say nothing any more. Leonard Fournette was $102 in November 2023
# (14.1 points a game for Tampa Bay in 2022), on Buffalo's practice squad. His value fades to at most IDLE_CAP $ between the team's 5th
# and 8th game and ages 25 -> 27, and the cap is gone once he has played twice, or later (IDLE_QUIET) if he did little. Not for the hurt or suspended. 0 = off.
# "Signed in midseason": first on a roster this season in week 2 (no weight) to 5 (full), or a new team by e_x_new_team, which is
# only known from his first game there and so missed Leonard Fournette himself (2026-12-23).
IDLE_CAP = 5.0
IDLE_SIGNED = (2.0, 5.0)
IDLE_QUIET = ((4.0, 1.0), (10.0, 4.0))     # games played and points a game (cap gone at, full at): two 2-point cameos in January had
#                                            put him back at $100; Dontrell Hilliard, 17 a game in his first two for Tennessee (2021), is free


def idle_cap(V, R):
    """the cap on an aging back signed in midseason who has not played (see IDLE_CAP)"""
    V = np.asarray(V, dtype=float)
    if "pos" not in R or not ("e_x_signed_week" in R or "e_x_new_team" in R): return V
    r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda n, d=0.0: np.nan_to_num(np.asarray(col(R, n), dtype=float), nan=d)
    idle = (R.pos.values == "RB") & np.isnan(np.asarray(col(R, "e_x_dc_rank"), dtype=float)) & (z("e_x_suspended") <= 0) & (z("e_x_unsigned") < 0.5) \
        & ~np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out"))
    late = np.maximum(z("e_x_new_team") > 0, r(z("e_x_signed_week"), *IDLE_SIGNED))
    tg = np.asarray(col(R, "e_x_team_games_cur"), dtype=float)          # blank until the team's first game with him: half weight, he may
    games = np.where(np.isnan(tg), 0.5 * r(z("e_x_signed_week") - 1, 5, 8), r(tg, 5, 8))   # be there to play (Darrell Henderson 2023)
    gp = z("e_x_gp_cur"); quiet = np.maximum(r(gp, 2, 0), r(gp, *IDLE_QUIET[0]) * r(z("e_x_ppg_cur", 99), *IDLE_QUIET[1]))
    w = idle * late * games * quiet * r(z("age", 25), 25, 27)
    return np.where(V > IDLE_CAP, IDLE_CAP * (np.maximum(V, 1e-9) / IDLE_CAP) ** (1 - w), V)


# (Oliver 2026-12-23: "Max it out losing only the 5 hindsight columns, then win those back"; waivers 26) What the league weighs
# when it swaps one fringe player for another, beyond LAST_GAME. In season only (gone by January 20), full up to a third of
# FORM_TOP $ and gone at it, at most exp(FORM_CAP) together. A raise for a backup QB or TE fades out between the two prices of
# FORM_UP: one good game makes him a streamer, not more. Terms, each scaled 0 -> 1:
#   xup / xdn  1 -> 5 expected points over / under his average before his last game (xdn_lo: only a late pick or undrafted)
#   pop        1 -> 8 points over that average;  big  9 -> 15 points in that game
#   lo         6 -> 4 points a game this season;  lucky  0 -> 3 points a game more than his chances were worth
#   snup       5 -> 20% more of the snaps than before;  newtm  on a new team;  rook  a rookie
#   old        turns 29 -> 31;  hurt  listed Out, IR or PUP
FRINGE_FORM: dict = {"QB:lo": -0.18, "QB:pop": 0.1, "QB:rook": 0.12, "QB:xup": 0.17, "RB:big": 0.28, "RB:hurt": -0.38, "RB:xup": 0.05,
                     "WR:big": 0.13, "WR:lucky": -0.31, "WR:newtm": -0.16, "WR:old": -0.05, "WR:pop": 0.13, "WR:rook": 0.45, "WR:xdn": -0.13,
                     "WR:xdn_lo": -0.18, "TE:big": 0.17, "TE:hurt": -0.33, "TE:pop": 0.27, "TE:snup": 0.33, "TE:xup": 0.27}
FORM_TOP, FORM_CAP = 200.0, 1.2
# LUCKY_OUT (Allen Lazard, fall 2020: about $75 the whole time he was hurt; it fell to $44) the lucky cut lets go of a player who is out as his team plays on without him (none at one
# game missed, all of it at four): his few games before the injury are not new evidence every week
LUCKY_OUT, LUCKY_WAIT = 1.0, (1.0, 4.0)
FORM_UP = {"TE": (15.0, 40.0), "QB": (25.0, 80.0)}
# The same, against what the experts expected of him that week (faab_features.pregame_points, known before the game): his
# chances (expected points) in his last game over (su) or under (sd) it, 0 -> 6 points. Full from $8 to $40, gone at $120;
# sd leaves out hurt players and those just back from a long layoff.
EXPECTED_FORM: dict = {"RB:sd": -0.37, "WR:sd": -0.38, "WR:su": 0.294, "TE:sd": -0.37, "TE:su": 0.19}
EXPECTED_CAP = 0.8


def fringe_form(V, R):
    """cheap players' values moved by role and last game, in season (see FRINGE_FORM, EXPECTED_FORM)"""
    V = np.asarray(V, dtype=float)
    if "e_x_lg_pts" not in R or "pos" not in R: return V
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))
    c = lambda n: np.asarray(col(R, n), dtype=float); z = lambda n, d=0.0: np.nan_to_num(c(n), nan=d); pos = R.pos.values
    def lift(v):
        u = np.ones(len(V))
        for p, (lo, top) in FORM_UP.items(): u = np.where(pos == p, r(np.log(v), np.log(top), np.log(lo)), u)
        return u
    hurt = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out")) * 1.0
    tg, gp, exp_ = z("e_x_team_games_cur"), z("e_x_gp_cur"), z("exp"); lg = r(c("e_x_lg_days"), 35, 12) * r(c("e_x_lg_left"), 0, 3)
    xfp, pts, avg = c("e_x_lg_xfp"), c("e_x_lg_pts"), c("e_x_lg_avg")
    if EXPECTED_FORM and "e_x_lg_exp" in R:
        v = np.maximum(np.where(np.isnan(V), 0.5, V), 0.5); n = z("e_x_lg_n"); over = xfp - c("e_x_lg_exp")
        cheap = r(np.log(v), np.log(120), np.log(40)) * r(np.log(v), np.log(2), np.log(8)) * lg; back = r(tg - 1 - n, 3, 6) * r(n, 6, 3)
        T = {"su": cheap * r(over, 0, 6) * lift(v), "sd": cheap * r(-over, 0, 6) * (1 - hurt) * (1 - back)}
        t = sum(b * T[k.split(":")[1]] * (pos == k.split(":")[0]) for k, b in EXPECTED_FORM.items())
        V = np.where(np.isnan(V), V, V * np.exp(np.clip(t, -EXPECTED_CAP, EXPECTED_CAP)))
    if not FRINGE_FORM: return V
    v = np.where(np.isnan(V), 1.0, np.maximum(V, 0.5)); ins = (tg >= 1) * r(tg, 17.5, 16); on = r(gp, 0, 2) * ins; well = lg * (1 - hurt); ppg = c("e_x_ppg_cur"); xavg = c("e_x_lg_xavg")
    T = {"xup": r(xfp - xavg, 1, 5) * well, "xdn": r(xavg - xfp, 1, 5) * well, "pop": r(pts - avg, 1, 8) * well, "big": r(pts, 9, 15) * lg,
         "lo": r(ppg, 6, 4) * on, "lucky": r(ppg - c("e_x_cur_xfp_pg"), 0, 3) * on * (1 - LUCKY_OUT * hurt * r(tg - gp, *LUCKY_WAIT)), "snup": r(c("e_x_snap_jump"), .05, .2) * ins, "newtm": (z("e_x_new_team") > 0) * ins,
         "rook": (exp_ == 0) * ins, "old": r(z("age", 25), 29, 31) * ins, "hurt": hurt * ins}
    T["xdn_lo"] = T["xdn"] * r(z("e_x_draft_pick", 260), 110, 170) * ins
    doy = pd.to_datetime(R.date).dt.dayofyear.values; when = np.where(doy < 200, np.clip((20 - doy) / 14, 0, 1), 1.0); up = lift(v); t = np.zeros(len(V))
    for k, b in FRINGE_FORM.items():
        p, term = k.split(":"); t += b * T[term] * (pos == p) * (up if b > 0 else 1.0)
    return np.where(np.isnan(V), V, V * np.exp(np.clip(t, -FORM_CAP, FORM_CAP) * when * r(np.log(v), np.log(FORM_TOP), np.log(FORM_TOP / 3))))


# (same round; stability 46) One week seldom settles what a fringe player is worth. In season a cheap player's move away from
# his recent level (an average of his earlier values with time constant JUMP_DAYS) goes through at once up to a factor
# exp(JUMP_FREE); of the part beyond it, JUMP_THROUGH goes through at once and the rest follows as the recent level catches up,
# in about a week. A rise is held back only JUMP_RISE as much, since a new starter is news. Full up to a third of JUMP_MAX $,
# gone at it (log scale). Uses only earlier rows, at most 10 days apart. JUMP_FREE 0 = off.
JUMP_FREE = 0.344
JUMP_THROUGH = 0.3
JUMP_DAYS = 5.0
JUMP_RISE = 0.649
JUMP_FALL = 0.82
JUMP_MAX = 147.5


# (Oliver 2026-12-23, on Malcolm Brown after week 1 of 2020: "A big spike in opportunity and production at the beginning of
# the season for a team without an entrenched starter at the position is worth a lot") An open job: a running back whose last
# game gave him far more work than the experts expected (expected points OPEN_WORK over his dated pregame projection, or over
# his own average where there is none), who also produced (OPEN_PTS), in the first weeks (full through three team games, gone
# at six), on a team whose best other back is no established starter (points a game, OPEN_LEAD: full at the second number).
# It fades from 9 to 21 days after the game. Such a player gains up to OPEN_RAISE (full under OPEN_FADE's first $, gone at its
# second), and jump_ramp holds none of his rise back. OPEN_RAISE 0 = no raise.
OPEN_RAISE = 0.6
OPEN_WORK = (6.0, 14.0)
OPEN_PTS = (12.0, 20.0)
OPEN_LEAD = (11.0, 6.0)
OPEN_FADE = (150.0, 400.0)


def open_job(R):
    """0-1: how surely this back has just taken an open job (see OPEN_RAISE)"""
    c = lambda n: np.asarray(col(R, n), dtype=float)
    r = lambda x, a, b: np.nan_to_num(np.clip((x - a) / (b - a), 0, 1))
    exp_, tg = c("e_x_lg_exp"), c("e_x_team_games_cur"); exp_ = np.where(np.isnan(exp_), c("e_x_lg_xavg"), exp_)
    return (R.pos.values == "RB") * r(c("e_x_lg_xfp") - exp_, *OPEN_WORK) * r(c("e_x_lg_pts"), *OPEN_PTS) * r(c("e_x_lead_ppg"), *OPEN_LEAD) \
        * r(tg, 0, 1) * r(tg, 6, 3) * r(c("e_x_lg_days"), 21, 9)


def open_job_raise(V, job):
    V = np.asarray(V, dtype=float)
    return V * (1 + OPEN_RAISE * job * np.nan_to_num(np.clip((OPEN_FADE[1] - V) / (OPEN_FADE[1] - OPEN_FADE[0]), 0, 1)))


# (Oliver's price review, 2026-12-24 to 26) Floors and caps in dollars from his one-by-one prices, each a class of player the rules
# above misread, with a reason and ramps on every condition; none names a player. 0 = off.
#   WR_NO15   cap: a receiver past his second year whose best season of the last three is under 14 points a game (none at 15.5) is a second
#             or third starter, however hot his last weeks are (Christian Kirk 2021, Curtis Samuel 2021, Wan'Dale Robinson and Quentin Johnston
#             January 2026). His price keeps WR_NO15_KEEP of what is above the cap, on a log scale. The cap is
#             WR_NO15_MOVED of that for one whose team let him go; spared: a man thrown 27% of his
#             team's targets (none at 24%) or on a contract of 8.5% of the salary cap (none at 6.5%)
#   RB_THIRD  cap: a back in his third season who is still a backup (listed second, under 42% of the snaps) at under 6.5 points a game this year and last has had his chance; spared
#             while the back ahead of him is out (Kenny Gainwell, November 2023: at most $20)
#   RB_IDLE   cap: a back in his first two seasons, undrafted or a seventh-round pick, who shares the work (under 32% of the snaps) and scores under 3 a game after three weeks has no role
#             to pay for, wherever the depth chart lists him (CJ Donaldson 2026: under $10 through week 14); spared while the back ahead of
#             him is out, until he has played three or four games without taking it
#   QB_STEP   floor in season: a drafted passer in his second year who scored 10.5 a game last season (none at 9) and took over the job during the season, by the chart or by his snaps in the last game
#             (Shedeur Sanders, November 2026: at least a low third)
#   RB_LET_GO cap: a back his team let go who signed elsewhere for under 3.5% of the salary cap (none at 4.5%) is not a first-round-and-more asset on the years before, unless he
#             scores 18 to 20 a game for the new team (Todd Gurley 2020, Oliver 2026-12-26: never topped $1,200 after leaving the Rams; ours reached $2,697)
#   QB_LAPPED cap: a passer whose own team took a quarterback in the first four picks (none at eight) has lost his job by the summer, in over the month after the draft,
#             unless he is signed for four more years (Gardner Minshew II 2021, behind Trevor Lawrence: $185). So has one past 30 on an
#             ending deal once his team takes any quarterback in the first round (Cam Newton 2021, Mac Jones), unless he scored 20 a game last season
#   QB_LAST   cap: a quarterback listed second or lower who has not played this season sits behind a healthy starter: his old numbers
#             are not coming back this year (Jameis Winston 2020 behind Drew Brees)
#   QB_RISE   floor before a season, on top of QB_YOUNG_PROD's: a quarterback of 26 or younger who scored 18 a game (none at 16) for the team he is still on is a first-round
#             pick's worth in a two-quarterback league (Josh Allen 2020, Jalen Hurts 2022)
#   TE_RISE   floor: a tight end of 26 or younger (none at 28) who scored 14 a game (none at 12) over 8 games (none at 5) on 16% of his team's targets (none at 13%), this season or last.
#             One of the few who score like receivers at a position where most do not, and a torn ligament does not take that away at that
#             age. It lasts through the next offseason, a little higher once next season's roster is set, and until his fourth game (Tucker Kraft)
#   WR_OLD    band before a season: a receiver of 31 or older (none at 29.5) still first on his team's chart with 15 to 17.5 points a game last
#             season (none at 13 or 19.5). One or two years are left, so at most $320, but they start now, so at least $165 (none of it by 33.5); $60 in season (Mike Evans 2025)
#   WR_OLDROOK cap: a receiver picked in the top 64 (none at 110) and already 23.4 as a rookie (none at 22.6) who scored under 9 a game (none at 11) in it: an older rookie has had
#             the time to be ready, so a weak year says more. From the end of that season until he scores 11 (Xavier Legette)
#   RB_OLD_OUT cap: a back of 28.5 or older (none at 27.5) who has missed 5 of his team's games this season (none at 2) and played 3 (none at 7): one or two big
#             games back do not make him a star again, because an old back who breaks down once does it again (Josh Jacobs November
#             2026, two games at 21.7 points). His price keeps 30% of what is above the cap, on a log scale
#   TE_LAST   cap: a tight end of 35 (none at 34) late in a season (week 10 -> 14): this may be his last one (Travis Kelce December 2024)
#   RB_LEAD2  floor from final cuts (built up over late August, when camp has settled who starts) to his third game: a listed back of 28 or younger (none at 29) who scored 14 a game (none at 12.5)
#             over 14 games (none at 10) on the same team (Javonte Williams, D'Andre Swift 2026). Before a chart exists he counts as listed: David Montgomery read $70
#             the day before kickoff in 2024 and $450 the day after, when the first chart came out
#   WR_SOPH2  floor before a second season: a receiver picked in the top 50 (none at 80) who scored 13 a game (none at 11) as a rookie (Tee Higgins)
#   RB_RETURN what the RB_LOST floor (a young back's lost year) keeps after his first game back, gone by his fourth (J.K. Dobbins September 2022)
#   RB_BENCHED cut of up to 45% late in a season (team game 8 -> 11) for a back who played 60% of the snaps last season (none at 50%) and is under 38% (none at
#             46%) and 6 points a game (none at 8.5) now: he has lost the job (Dameon Pierce, January 2024, behind Devin Singletary)
#   RB_RENT   cap over the summer: a back of 27 (none at 26) on a small one-year deal whose new team then drafted a back in the first round (none by the
#             late second) is a rental (Najee Harris 2025 behind Omarion Hampton: under $100)
#   WR_HOT    cap: an undrafted or seventh-round receiver who has never been a top-40 receiver (none at 55) or scored 9.5 a game, and whose
#             season is one big game: one game with the starters out is not a new player (Allen Lazard, September 2020: $355, the league would say a
#             3.02). Spared: 65% of last season's snaps (none at 50%), he had the job before (Jalen Coker 2026)
#   QB_DEALT  cap in season: a passer of 28.5 (none at 27), not a top-64 pick, who has never been a top-24 passer (none at 36), traded in midseason, is
#             a stopgap (Joshua Dobbs 2023: never over $150)
#   ROOK_WAIT floor from the opener to his team's tenth game (full to the fifth): a rookie back or receiver picked in the top 62 (none at 85) who has not played
#             yet keeps most of his draft price, because nothing has been learned (Denzel Mims 2020, over KJ Hamler "for opportunity"). Half for one on
#             injured reserve, none for a rookie every league team passed on
#   RB_LOST_YEAR floor: a back in his second season, a top-64 pick (none at 100) with 9 points a game as a rookie (none at 7), out hurt before he played: the year is lost, not the
#             career (Cam Akers 2021, "at least the 2.08" from the tear to his return)
#   RB_SOPH2  floor before a second season, in over February: a back picked in the top 55 (none at 80) who scored 9 a game (none at 8) as a rookie on
#             32% of the snaps and 9.5 a game at the end is next season's starter (Cam Akers, July 2021: about the 2.01)
#   WR_UDFA    cap of $250 (a quarter of what is above it stays): an undrafted receiver in his fourth year or later (none in his second) without a season of 15.5 points a
#              game or a top-12 finish. Teams gave him nothing on the way in, and a hot month does not change what the league pays (Jakobi Meyers, October 2023)
#   WR_SLOW    cap of $420 (5% stays) for his second and third season: a first-round receiver (none from pick 45) who averaged under 6 points as a rookie (none at 7.5) in 13
#              games. The league saw the job handed to him and nothing come of it, so he needs a real sample to win it back: 15.5 points a game over five games in his
#              second season, nine in his third (Quentin Johnston, "never more than about a second" after his rookie year; Matthew Golden did it in 2026)
#   RB_REPLACED cap of $150 (a quarter stays): a back past his third year in the last year of his deal whose team drafted another back early, without a season of 15 a game.
#              His next team is not known and his job here is spoken for (Devin Singletary, 2022, behind James Cook)
#   ROOK_QUIET cap of $17 (30% stays): a rookie receiver or tight end picked after 80 (none at 50) who has played three games, averages under 4 points (none at 6) and is on
#              under 37% of the snaps (none at 50%). Nobody in the league holds him (Tyquan Thornton, Kyle Philips, Tre Tucker); not while he is on injured reserve
#   RB_SPIKY   cap of $125 (15% stays) from February until he has a new season's work: a back picked after 104 (none at 80) on under 38% of the snaps (none at 45%) whose
#              scoring swings more than its half (cv .6, none at .5). His two big games came in a part-time job that has not grown (Nyheim Miller-Hines 2021, Oliver: "no
#              more than $150 while he was unsigned"). Not with 12% of the team's carries and targets open, nor at 60% of the snaps in the new season (Jordan Mason 2024)
# FLOOR_GIVE: the share of a floor that follows the player's own price, for the floors that would hold several players at one number for months.
FLOOR_GIVE = 0.4
#   RB_LET_GO_PRE  share of that cap taken off until he has shown something for the new team: back to the whole over five games at 13 a game (none at 9). Todd Gurley September 11, 2020
#             (Oliver: $450 to $650)
RB_LET_GO_PRE = 0.47
# (thirty-fifth round, 2026-12-28; Oliver: neither was ever worth more than a couple of 3rds)
# UDFA_LATE   share off WR_UDFA from an undrafted receiver's fourth season (none in his third): by then the league knows what he is (Jakobi Meyers, December 2022 and October 2023)
# NO15_NEVER  share off WR_NO15 at the end of a receiver's fourth season (none after three) when he was never better than 34th at his position in four years (none at 26th): four full years without one
#             useful season say more than one good winter (Curtis Samuel, February 2021)
#             .3 until 2026-12-31: Oliver on Jakobi Meyers, July 4, 2022: "$100 max"; at any time: two 3rds at most. A club that never spent a pick on him, and three seasons without one
#             the league would call a starter's, are enough to stop waiting for more
UDFA_LATE, NO15_NEVER = 0.47, 0.3
# (fifty-first round, 2026-12-31; Oliver on Rashid Shaheed: "The October prices are too high") UDFA_LOW: the same for a third-year undrafted receiver whose own base price is still low
#             (in full at $70, not at all at $120): a few big games lifted a $59 player to $263 in two weeks, and nobody pays that for a man no team drafted until the good games last
UDFA_LOW_CUT = 0.3   # share off WR_UDFA in that third year (less than UDFA_LATE: one more season can still change the view; Rashid Shaheed, right at $128 on November 3, 2024)
UDFA_LOW = (120.0, 70.0)
# WR_OLD_WINTER (fifty-first round; Oliver on Courtland Sutton: "He wasn't worth a second in the offseason I'd say 2 thirds") limit of $125 (a quarter of what is above it stays) from the end of a season to the
#             draft for a receiver of 30 (none at 29.7) who averaged 13.2 points or less (none at 14.5) and has no season better than 14th at his position in four years (none at 10th): nobody
#             pays a second for a good-not-great receiver who can only get older. Comes in with his team's last three games and goes out from March 26 to April 21, when the yearly cut has taken over
WR_OLD_WINTER, OLD_WINTER_AGE, OLD_WINTER_PPG, OLD_WINTER_RANK, OLD_WINTER_OUT = 125.0, (29.7, 30.2), (14.5, 13.2), (10.0, 14.0), (85.0, 111.0)
NOTES = dict(WR_SLOW=420.0, ROOK_QUIET=17.0, WR_UDFA=200.0, RB_REPLACED=150.0, RB_BENCHED=0.45, RB_SPIKY=125.0, RB_RENT=95.0, WR_HOT=110.0, QB_DEALT=135.0, ROOK_WAIT=156.0, RB_LOST_YEAR=190.0, RB_SOPH2=950.0, RB_IDLE=8.5, RB_THIRD=17.0, QB_STEP=62.0, RB_LET_GO=1150.0, WR_NO15=470.0, QB_LAST=280.0, QB_LAPPED=60.0, QB_RISE=900.0, TE_RISE=765.0, WR_OLD=1.0, WR_OLDROOK=115.0, RB_OLD_OUT=1000.0, TE_LAST=450.0, RB_LEAD2=450.0,
             WR_SOPH2=940.0, RB_RETURN=350.0)
WR_NO15_KEEP, WR_NO15_MOVED = 0.05, 0.46


# REPLACED_HOT (eleventh round of the price review) points a game taken off this season's average (none after 2 games, full after 6) before RB_REPLACED reads it: a back on an ending deal
#                with his replacement already drafted needs more than a good half season to be out of its reach (Chuba Hubbard, November 2, 2024: about $148, then $415 once extended)
# OLD_OUT_AGAIN  share taken off RB_OLD_OUT's limit while he has just left a game hurt: hurt again in the season he had missed half of (Josh Jacobs, November 9, 2026: about $800)
REPLACED_HOT = 2.0
OLD_OUT_AGAIN = 0.35


def left_hurt(R):
    """0 -> 1: he left his last game early (few of his usual chances and snaps) and no injury tag says more yet; gone once the next reports are out (as exit_early reads it)"""
    r = lambda c, a, b, n: np.clip((np.nan_to_num(np.asarray(col(R, c), float), nan=n) - a) / (b - a), 0, 1)
    return r("e_x_last_opp_ratio", EXIT_R + EXIT_RAMP, EXIT_R - EXIT_RAMP, 9) * r("e_x_last_snap_ratio", *EXIT_SNAP, 0) * r("e_x_last_opp_days", EXIT_DAYS[1], EXIT_DAYS[0], 0) * (R.injury.fillna("").values == "")


# WR_PLAIN, RB_PLAIN (twelfth round of the price review) $: a man some years in the league who has never finished near the top 24 at his position, has no season at 15 points a game and
#                whose own numbers say $200 or less is what he looks like; the lifts for a few big games had him at two or three times that (Jakobi Meyers: "never really been worth more
#                than" two 3rds; Curtis Samuel, Jamison Crowder, Darrell Henderson, Devin Singletary). PLAIN_KEEP of what is over the limit stays. Receivers from their fourth or fifth
#                season (PLAIN_YEARS), not first-round picks or men on a big new deal (PLAIN_DEAL, share of the salary cap: a team has just paid for more); backs from their third, not
#                early picks. A receiver limit that reached third-year men, first-round picks and big deals (Jameson Williams, Christian Kirk 2022) loses metric 4; RB_PLAIN $160 loses c44
WR_PLAIN, RB_PLAIN, PLAIN_YEARS, PLAIN_KEEP = 120.0, 190.0, (3.9, 4.4), 0.25
PLAIN_DEAL = (.08, .05)
WR_PLAIN_KEEP = 0.1
# WR_PLAIN_KEEP   (thirty-sixth round) what a receiver keeps over WR_PLAIN: less than a back, for whom one injury ahead opens a job (Jamison Crowder, January 2021)
# REPLACED_PLAIN  share off RB_REPLACED when the drafted rookie is himself worth $300 (none at $100) and this season's average is 11.5 or less (none at 13): not one who is breaking out, such as Chuba
#                 Hubbard 2024 (Devin Singletary next to James Cook III, 2022; for everyone it costs c39)
REPLACED_PLAIN = 0.4


def review_notes(V, R, notes=None):
    """floors and caps from Oliver's price review (see NOTES)"""
    if "e_x_ppg_l0" not in R or "date" not in R: return V
    k = {**NOTES, **(notes or {})}
    V = np.asarray(V, dtype=float); out = np.nan_to_num(V, nan=1.0); pos = R.pos.values
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    d = pd.to_datetime(R.date); doy = d.dt.dayofyear.values; inj = R.injury.fillna("").astype(str).values
    age, exp_, pick, dc = z("age", 40), z("exp"), z("e_x_draft_pick", 260), z("e_x_dc_rank", 9)
    listed = np.isnan(np.asarray(col(R, "e_x_dc_rank"), float)) & (doy < 260) | (dc <= 1)     # no chart yet = not held against him
    gp, tg, cur, l0, l1, g0 = z("e_x_gp_cur"), z("e_x_team_games_cur"), z("e_x_ppg_cur"), z("e_x_ppg_l0"), z("e_x_ppg_l1"), z("e_x_l0_games")
    camp = z("e_x_camp_ir") > 0; live = (tg > 0) * 1.0; before = 1 - live; job = ~(z("e_x_unsigned") > 0) & ~(z("e_x_career_over") > 0); stay = z("e_x_moved_off") == 0

    def cap(o, w, c, keep=0.0):
        lc = np.log(np.maximum(c, 1e-9)); lo_ = np.log(np.maximum(o, 0.5)); return np.where((w > 0) & (lo_ > lc), np.exp(lo_ - w * (1 - keep) * (lo_ - lc)), o)

    def floor(o, amt, give=0.0):          # give: the share of the floor that still follows his own price, so that he is not held at one number (Oliver: "flat mins ... need to be addressed")
        a = np.maximum(amt * job, 1e-9); return np.where(o < a, np.fmax(o, a * (1 - give + give * o / a)), o)

    over = rolled_early(R) & ~(z("x_rolled") > 0)
    if k["WR_NO15"]:
        best = np.fmax(np.fmax(cur * np.clip(gp / (3 + (NO15_GAMES - 3) * r(l0, 13, 11.5)), 0, 1), l0), l1); years = np.where(over, exp_ + 1, exp_ + np.clip(tg / 17, 0, 1))
        moved = ((z("e_x_moved_off") > 0) | (z("e_x_new_team") > 0)) & (z("e_x_vet_deal_cap") > 0); share = np.fmax(z("e_x_l0_tgt_share"), z("e_x_cur_tgt_share") * r(gp, *NO15_SHARE_G)); deal = z("e_x_vet_deal_cap")
        out = cap(out, (pos == "WR") * np.fmax(r(years, 2, 3), r(years, *NO15_YEARS) * r(pick, 32, 45)) * r(best, *NO15_PPG) * r(z("e_x_best_rank_4y", 260), 5, 12) * r(deal, .085, .065) * np.maximum(r(share, *NO15_SHARE), NO15_LEAST) * (1 - role_up(R) * r(gp, *NO15_SHARE_G)), k["WR_NO15"] * np.where(moved, WR_NO15_MOVED, 1.0) * (1 - NO15_NEVER * r(z("e_x_best_rank_4y", 260), 26, 34) * r(years, 3, 4)), WR_NO15_KEEP)
    base = np.asarray(R["V_raw"], float) if "V_raw" in R else np.full(len(V), np.nan)
    if WR_PLAIN:
        best = np.fmax(np.fmax(cur * np.clip(gp / 8, 0, 1), l0), l1)
        out = cap(out, (pos == "WR") * r(exp_ + np.clip(tg / 17, 0, 1), *PLAIN_YEARS) * r(best, 15.5, 14.25) * r(z("e_x_best_rank_4y", 260), 20, 26) * r(base, 260, 200) * r(pick, 25, 38) * r(z("e_x_vet_deal_cap"), *PLAIN_DEAL), WR_PLAIN, WR_PLAIN_KEEP)
    if RB_PLAIN:
        out = cap(out, (pos == "RB") * r(exp_ + np.clip(tg / 17, 0, 1), 1.8, 2.8) * r(np.fmax(cur * np.clip(gp / 8, 0, 1), l0), 15.5, 14.25) * r(z("e_x_best_rank_4y", 260), 20, 26) * r(pick, 50, 64) * r(base, 220, 170), RB_PLAIN, PLAIN_KEEP)
    if k["RB_THIRD"]:
        out = cap(out, (pos == "RB") * (exp_ == 2) * live * r(dc, 1, 2) * r(gp, 4, 8) * r(np.fmax(cur, l0), 8, 6.5) * r(z("e_x_cur_off_pct"), .5, .42) * (inj == "") * (1 - (z("e_x_lead_out") > 0)), k["RB_THIRD"], 0.1)
    if k["RB_IDLE"]:
        out = cap(out, (pos == "RB") * (exp_ <= 1) * live * r(pick, 200, 240) * r(tg, 1, 3) * r(cur, 5, 3) * r(l0, 8, 6) * r(z("e_x_cur_off_pct"), .4, .32) * r(dc, 1, 2) * (1 - (z("e_x_lead_out") > 0) * r(gp, 4, 2)), k["RB_IDLE"], 0.05)
    if k["RB_LET_GO"]:
        moved = (z("e_x_moved_off") > 0) | (z("e_x_new_team") > 0)
        out = cap(out, (pos == "RB") * moved * (z("e_x_vet_deal_cap") > 0) * r(z("e_x_vet_deal_cap"), .045, .035) * (exp_ >= 3) * (1 - np.clip(gp / 3.0, 0, 1) * (1 - r(np.where(gp >= 1, cur, 0), 20, 18))),      # one big game does not lift it (Joe Mixon September 10, 2024)
                  k["RB_LET_GO"] * (1 - RB_LET_GO_PRE * (1 - np.clip(gp / 5.0, 0, 1) * r(np.where(gp >= 1, cur, 0), 9, 13))), 0.05)
    if UNSIGNED_OFF and "e_x_free_agent" in R:
        out = np.fmax(np.minimum(out, unsigned_ceiling(R, since_kickoff(R))), out * (1 - UNSIGNED_OFF[1][-1] * unsigned_now(R) * (np.nan_to_num(col(R, "e_x_free_agent")) > 0)))     # not under the cap a man without a team gets in season
    if k["RB_SPIKY"]:
        w = (pos == "RB") * r(exp_, 1, 2) * r(z("e_x_draft_pick", 260), 80, 104) * r(z("e_x_l0_off_pct", 1), .45, .38) * r(z("e_x_l0_ppr_cv"), .5, .6) * r(z("e_x_l0_games"), 6, 10) * r(l0, 15, 13.5) * stay
        w = w * r(np.nan_to_num(vacated_now(R)[0]), .12, .05) * ((doy > 31) & (doy < 330)) * np.where(tg > 0, r(tg, 3, 1) * r(z("e_x_cur_off_pct"), .6, .48), 1.0) * r(gp, 3, 1)
        out = cap(out, w, k["RB_SPIKY"], .15)
    if k["RB_BENCHED"]:
        out = out * (1 - k["RB_BENCHED"] * (pos == "RB") * (exp_ >= 1) * r(tg, 8, 11) * r(gp, 4, 7) * r(z("e_x_form_last"), 8.5, 6) * r(z("e_x_cur_off_pct"), .46, .38) * r(z("e_x_l0_off_pct"), .5, .6) * (inj == ""))
    if k["RB_RENT"]:
        out = cap(out, (pos == "RB") * r(age, 26, 27) * r(np.nan_to_num(deal_left(R), nan=9), 1, 0) * r(z("e_x_rookie_backup"), 900, 1200) * r(z("e_x_vet_deal_cap", 1), .03, .025) * r(tg, 3, 0) * r(np.where(doy > 60, doy, 0), 121, 152), k["RB_RENT"], 0.1)
    if k["WR_HOT"]:
        best = z("e_x_best_rank_4y", 260); few = r(gp, 7, 5) * (tg >= 1) * r(z("e_x_cur_top_game_share") * np.maximum(gp, 1), 1.2, 1.45)
        out = cap(out, (pos == "WR") * (exp_ >= 1) * few * r(pick, 200, 240) * r(best, 40, 55) * r(np.fmax(l0, l1), 11, 9.5) * r(z("e_x_l0_off_pct"), .65, .5), k["WR_HOT"] * (.55 + .45 * r(z("e_x_max_2y"), 15, 24)), 0.05)
    if k["WR_UDFA"]:
        low = r(np.nan_to_num(base, nan=1e9), *UDFA_LOW) if UDFA_LOW else 0.0
        out = cap(out, (pos == "WR") * np.fmax(r(exp_, 1, 3), r(exp_, 1, 2) * low) * r(pick, 200, 240) * r(np.fmax(l0, l1), 15.5, 14) * r(z("e_x_best_rank_4y", 260), 12, 20), k["WR_UDFA"] * (1 - np.fmax(UDFA_LATE * r(exp_, 2, 3), UDFA_LOW_CUT * low)), .25)
    if WR_OLD_WINTER:
        end = np.where(doy <= OLD_WINTER_OUT[1], np.where(tg > 0, r(tg, 14, 17), 1.0) * (1 - r(doy, *OLD_WINTER_OUT)), (doy > 330) * r(tg, 14, 17))
        out = cap(out, (pos == "WR") * r(age, *OLD_WINTER_AGE) * r(np.where(tg > 0, cur, l0), *OLD_WINTER_PPG) * r(z("e_x_best_rank_4y", 0), *OLD_WINTER_RANK) * end, WR_OLD_WINTER, .25)
    if k["WR_SLOW"]:
        yr = exp_ + over; first = np.where(yr == 1, l0, np.where(yr == 2, l1, np.nan)); played = np.where(yr == 1, r(z("e_x_l0_games"), 10, 13), 1.0)
        since = np.fmax(cur * np.clip(gp / np.where(yr == 1, 5, 9), 0, 1), np.where(yr == 2, l0, 0))
        out = cap(out, (pos == "WR") * np.isin(yr, (1, 2)) * r(pick, 45, 32) * r(first, *SLOW_PPG) * played * r(since, 15.5, 14) * r(z("e_x_best_rank_4y", 260), 12, 20) * stay, k["WR_SLOW"], .05)
    if k["RB_REPLACED"]:
        out = cap(out, (pos == "RB") * r(exp_, 2, 3) * r(z("e_x_draft_comp"), 0, 1) * r(np.nan_to_num(deal_left(R), nan=9), 1, 0) * r(np.fmax(cur - REPLACED_HOT * r(gp, 2, 6), np.fmax(l0, l1)), 15, 12.5) * stay, k["RB_REPLACED"] * (1 - REPLACED_PLAIN * r(cur, 13, 11.5) * r(gp, 4, 8) * r(z("e_x_rookie_backup"), 100, 300)), .25)
    if k["ROOK_QUIET"]:
        out = cap(out, np.isin(pos, ("WR", "TE")) * (exp_ == 0) * live * r(pick, 50, 80) * r(gp, 1, 3) * r(cur, 6, 4) * r(z("e_x_cur_off_pct"), *QUIET_SNAPS) * np.where(np.isin(inj, ("IR", "PUP")), 0, 1), k["ROOK_QUIET"], .3)
    if k["QB_DEALT"]:
        out = cap(out, (pos == "QB") * r(age, 27, 28.5) * r(pick, 64, 100) * r(z("e_x_best_rank_4y", 260), 24, 36) * (z("e_x_moved_cur") > 0) * live, k["QB_DEALT"], 0.1)
    if k["ROOK_WAIT"]:
        from .faab_features import KO_ALL
        wk = np.where(np.isnan(np.asarray(col(R, "e_x_team_games_cur"), float)) | (tg == 0), np.clip((d - pd.to_datetime(d.dt.year.map(KO_ALL))).dt.days.values / 7, 0, 18), tg)
        out = floor(out, np.isin(pos, ("WR", "RB")) * (exp_ == 0) * (gp == 0) * (doy > 230) * r(wk, 0, 1) * r(wk, 10, 5) * r(pick, 85, 62) * (1 - z("e_x_league_undrafted")) * np.where(np.isin(inj, ("IR", "PUP", "SUSP")), .5, 1) * k["ROOK_WAIT"], .2)
    if k["RB_LOST_YEAR"]:
        out = floor(out, (pos == "RB") * r(exp_, 2, 1) * (exp_ >= 1) * (gp == 0) * (np.isin(inj, ("IR", "PUP", "Out")) | camp) * r(pick, 100, 64) * r(l0, 7, 9) * r(g0, 6, 10) * k["RB_LOST_YEAR"])
    if k["RB_SOPH2"]:
        out = floor(out, (pos == "RB") * (exp_ == 1) * r(tg, 3, 0) * r(doy, 31, 75) * r(pick, 80, 55) * r(l0, 8, 9) * r(z("e_x_l0_off_pct"), .28, .32) * r(z("e_x_form_last"), 8, 9.5) * ~(np.isin(inj, ("IR", "PUP", "Out")) | camp) * k["RB_SOPH2"], FLOOR_GIVE)
    if k["QB_LAPPED"]:
        out = cap(out, (pos == "QB") * before * (doy > 100) * r(doy, 115, 145) * r(exp_, 0, 1) * stay * np.where(z("e_x_rookie_qb_pick") > 0, r(z("e_x_rookie_qb_pick"), 8, 4), 0.0) * r(z("e_x_contract_left"), 4, 2), k["QB_LAPPED"])
        out = cap(out, (pos == "QB") * before * (doy > 100) * r(doy, 115, 145) * r(age, 30, 32) * stay * np.where(z("e_x_rookie_qb_pick") > 0, r(z("e_x_rookie_qb_pick"), 32, 20), 0.0) * r(np.nan_to_num(col(R, "e_x_contract_left"), nan=9), 1, 0) * r(l0, 20, 18), .8 * k["QB_LAPPED"])
    if k["QB_LAST"]:
        out = cap(out, (pos == "QB") * live * r(dc, 1, 2) * r(gp, 2, 0) * r(exp_, 1, 3) * (inj == ""), k["QB_LAST"])
    if k["QB_STEP"]:
        out = floor(out, (pos == "QB") * live * r(exp_, 2, 1) * r(age, 27.5, 26.5) * np.fmax(r(dc, 2, 1), r(z("e_x_last_snap_ratio"), 2, 3)) * r(pick, 230, 180) * r(tg - gp, 1, 4) * r(l0, 9, 10.5) * r(g0, 3, 6) * ~np.isin(inj, ("IR", "PUP")) * k["QB_STEP"])
    if k["QB_RISE"]:
        out = floor(out, (pos == "QB") * stay * ~(z("e_x_new_team") > 0) * r(tg, 2, 0) * r(age, 28, 26) * r(l0, 16, 18) * r(g0, 10, 14) * listed * k["QB_RISE"])
    if k["TE_RISE"]:
        now, was = r(cur, 12, 14) * r(gp, 5, 8) * r(z("e_x_cur_tgt_share"), .13, .16), r(l0, 12, 14) * r(g0, 5, 8) * r(gp, 4, 2) * r(z("e_x_l0_tgt_share"), .13, .16)
        out = floor(out, (pos == "TE") * stay * ~(z("e_x_new_team") > 0) * r(age, 28, 26) * np.fmax(now, was * (1 + 0.1 * r(doy, 60, 240) * (doy > 60))) * k["TE_RISE"])
    if k["WR_OLD"]:
        w = (pos == "WR") * r(age, 29.5, 31) * r(l0, 13, 15) * r(l0, 19.5, 17.5) * r(g0, 8, 11) * k["WR_OLD"] * listed
        out = cap(out, w * np.fmax(r(tg, 3, 0), r(doy, 5, 14) * (doy < 60)), 320.0, 0.05); out = floor(out, w * r(age, 33.5, 32) * np.where(live > 0, np.interp(tg, [0, 2, 10], [165, 75, 40]), np.interp(doy, [110, 121], [225, 165]) * (doy < 260)))
    if k["WR_OLDROOK"]:
        rookie = np.where(exp_ == 0, np.fmax(r(tg, 14, 17), doy < 60), 1.0); ppg = np.where((exp_ == 0) & (tg > 0), cur, np.where(gp >= 3, np.fmax(cur, l0), l0)); since = exp_ + (doy + 365 * ((doy < 32) & ~(z("x_rolled") > 0)) - 250) / 365.0   # years since the September of his rookie season
        out = cap(out, (pos == "WR") * rookie * (exp_ <= 2) * r(pick, 110, 64) * r(age - since, 22.6, 23.4) * r(ppg, 11, 9) * r(np.where((exp_ == 0) & (tg > 0), gp, g0), 5, 9), np.where(exp_ >= 1, k["WR_OLDROOK"] * np.where(doy > 235, .7, 1.0), k["WR_OLDROOK"]), 0.1)
    if k["RB_OLD_OUT"]:
        out = cap(out, (pos == "RB") * live * r(age, 27.5, 28.5) * r(tg - gp, 2, 5) * r(gp, 7, 3), k["RB_OLD_OUT"] * (1 - OLD_OUT_AGAIN * left_hurt(R)), 0.3)
    if k["TE_LAST"]:
        out = cap(out, (pos == "TE") * r(age, 34, 35) * np.fmax(r(tg, 9, 13), (doy < 60) * 1.0), k["TE_LAST"], 0.05)
    if k["RB_LEAD2"]:
        out = floor(out, (pos == "RB") * stay * listed * r(tg, 3, 0) * r(age, 29, 28) * r(l0, 12.5, 14) * r(g0, 10, 14) * r(doy, 225, 250) * k["RB_LEAD2"])
    if k["WR_SOPH2"]:
        out = floor(out, (pos == "WR") * (exp_ == 1) * r(tg, 3, 0) * r(l0, 11, 13) * r(g0, 8, 12) * r(pick, 80, 50) * k["WR_SOPH2"], .25)
        out = floor(out, (pos == "WR") * (exp_ == 0) * r(tg, 14, 16) * r(cur, 11, 13) * r(gp, 8, 12) * r(pick, 80, 50) * k["WR_SOPH2"], .25)
    if k["RB_RETURN"]:
        out = floor(out, (pos == "RB") * r(age, 25.5, 24.5) * r(pick, 100, 64) * r(l1, 9, 11) * r(g0, 5, 2) * (exp_ <= 3) * live * (gp >= 1) * r(gp, 5, 1) * k["RB_RETURN"])
    return np.where(np.isnan(V), V, out)


# (Oliver 2026-12-26: "even a 0.1% cut after a good game is a flag, and the vice versa") Some 700 of 5,800 clear good or bad games
# since 2020 moved a price the wrong way, each through a different rule reading its own window. After those rules were fixed one
# by one, this holds what is left: on the day a player's own game first counts, his price does not fall after a good game (from
# 1.1 times his usual points, in full from 1.4, and GAME_MIN points) or rise after a bad one (from 0.85, in full from 0.6),
# unless there is news: a new injury tag or one lifted, a new team, a changed place on the depth chart, or the lead back's.
# What it holds back is let go when his next game counts. Usual = last season's points a game as GAME_PRIOR games, and this
# season's before that game. Uses only his earlier rows. GAME_GUARD False = off.
GAME_GUARD = True
# GAME_GUARD_DAY (ninth round of the price review) a game's points, snaps and touches reach the rules the morning after it, his season line a day later. The guard watched only the second day,
#                so a rule that read the game at once got past it (Marvin Harrison Jr. after a scoreless December 28, 2025: $1,177 to $1,511). It now watches both days.
GAME_GUARD_DAY = True
# TAG_LIFTED (ninth round) a player listed Out is held near his earlier price, so the day he was cleared he could fall (Ladd McConkey, November 2026; DJ Moore, November 2026). Being cleared is good
#                news: his price does not fall that day in season; his next game decides. 0 = off
TAG_LIFTED = 1.0
GAME_LOW = ((50.0, 110.0), (30.0, 80.0))     # falls and rises are held in full from the second $, not at all under the first: one game by a bit player is priced by other rules
# GAME_LOW_BIG (forty-ninth round) ... but after a big game a fall is held from these lower $ on (none more at the first number of points, all of it at the second): J.K. Dobbins, September 9, 2024,
#              $50 to $42 the day after 22.9 points, because the rules began to read his new team
GAME_LOW_BIG = ((14.0, 20.0), (20.0, 45.0))
GAME_ONE = True          # his first game of the season counts as such a game too, from the day after it, unless it was a poor one
# GAME_GUARD_WR a receiver who plays every down (see ONE_CUT): a game is good if it beats his average of this season, not only the one with last season in it (none at 6 points, in full from 9), and he is held
#            from these $: Chase Claypool's best game of the fall, 10 points, took him from $74 to $48 (October 11, 2022). None = as others
GAME_GUARD_WR = (30.0, 60.0)
GAME_FADE = (14.0, 42.0)          # days: with no next game (his last of the season, or hurt) what is held is let go bit by bit over these
GAME_GOOD, GAME_BAD, GAME_MIN, GAME_PRIOR = (1.1, 1.4), (0.85, 0.6), (8.0, 13.0), 4.0


# BENCH_QB (ninth round of the price review; Oliver 2026-12-26: at most 8% of the quarterbacks nobody owns should be worth over $10; it was 14%). (weight, $): a passer listed behind his team's starter
#                scores nothing until somebody is hurt, so in season (full from the second team game, through December, gone by January 9, when he is priced for the next job) he goes to this $. In full up to BENCH_QB_V[0],
#                not at all from [1]: a price that high says more than bench. Spared: a recent high pick waiting his turn (BENCH_QB_HEIR: picks, in his first three seasons, still with the team that drafted
#                him), and one who came in or started in the last days (BENCH_QB_LAG: days since that game), because the depth chart lags the news
#  BENCH_QB_VET  the same for a listed starter past BENCH_QB_AGE on a deal that ends within a year who scores under BENCH_QB_PPG and is starting now (BENCH_QB_NOW: days since his last start): a fill-in (Jacoby Brissett, Taylor Heinicke 2022). None from
#                BENCH_QB_VET_V[1] $ up; a starter on a longer deal keeps his price (Matthew Stafford 2023)
BENCH_QB, BENCH_QB_V, BENCH_QB_VET = (1.0, 9.3), (60.0, 110.0), 1.0
BENCH_QB_VET_V, BENCH_QB_PPG, BENCH_QB_WK = (40.0, 80.0), (16.4, 15.4), (1.0, 3.0)
BENCH_QB_HOT = (25.0, 20.0)
BENCH_QB_LAG, BENCH_QB_HEIR, BENCH_QB_AGE, BENCH_QB_NOW = (14.0, 8.0), (75.0, 40.0), (26.0, 28.0), (16.0, 11.0)


# MOVED_SPARE (weight, $): a passer who changed teams for a backup's pay (MOVED_SPARE_DEAL: under 2.5% of the cap, none at 3.5%) with no job open there goes to this $ from the day he moves to the season, when BENCH_QB takes
#          over (Oliver 2026-12-30: Mitchell Trubisky under $20 once he signed behind Josh Allen; his price climbed from $18 to $58 that spring). In full up to $90, not at all from $160. Spared: 17 points a game last season
# BENCH_QB_SAT days since his last start (28 to 42) after which BENCH_QB holds at any price to $300 (none at $600): Carson Wentz came off injured reserve in December 2022 behind Taylor Heinicke and went from $9 to $200 overnight
MOVED_SPARE, MOVED_SPARE_DEAL, MOVED_SPARE_OPEN, MOVED_SPARE_V, MOVED_SPARE_PPG = (.95, 12.0), (.035, .025), (.10, .05), (160.0, 90.0), (17.0, 16.0)
BENCH_QB_SAT, BENCH_QB_SAT_V = (28.0, 42.0), (600.0, 300.0)


# QB_LET_GO share off a passer near 30 (28.5 to 30) who was among the worst starters of the season (EPA per dropback -.06, in full -.12) and has nothing guaranteed after it (none with a year left): his team lets him go. From
#          the last week of the season to the next (Oliver 2026-12-30: Carson Wentz at most $20 on February 21, 2023, a week before Washington cut him)
QB_LET_GO = .55
# KEPT_SPARE  (weight, $) a late pick or undrafted passer in his third year or later (in full from the fourth) who filled in for ten games or fewer, never started a season, and stays behind the man he filled in for on a backup's
#             deal: he is the spare again until somebody is hurt. Jake Browning went from $20 to $82 in March 2024 when the Bengals tendered him, with Joe Burrow healthy (Oliver 2026-12-30: "fix March issue"). Not one whose team let
#             its starter go (10% to 15% of its expected points open), and not one listed first
KEPT_SPARE = (.95, 12.0)


def spare_qb(V, R, again=False):
    """a passer who moved to be a backup (see MOVED_SPARE)"""
    if not MOVED_SPARE or "e_x_vet_deal_cap" not in R or "e_x_moved_off" not in R or "date" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    doy = pd.to_datetime(R.date).dt.dayofyear.values
    w = MOVED_SPARE[0] * (R.pos.values == "QB") * (z("e_x_moved_off") > 0) * (doy > 60) * (doy < 300) * (1 - r(z("e_x_team_games_cur"), 0, 2)) * r(z("e_x_vet_deal_cap", 1.0), *MOVED_SPARE_DEAL) * r(vacated(R), *MOVED_SPARE_OPEN)
    w = w * r(V, *MOVED_SPARE_V) * r(z("e_x_ppg_l0"), *MOVED_SPARE_PPG) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=2.0) > 1)
    V = np.where((V > MOVED_SPARE[1]) & (w > 0), np.exp((1 - w) * np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5)) + w * np.log(MOVED_SPARE[1])), V)
    if KEPT_SPARE and "e_x_l0_games" in R:
        w = KEPT_SPARE[0] * (R.pos.values == "QB") * (doy > 60) * (doy < 300) * (1 - r(z("e_x_team_games_cur"), 0, 2)) * r(z("exp"), 2, 4) * r(z("e_x_draft_pick", 260.0), 70, 110) * (1 - r(z("e_x_starter_3y"), 0, 1)) * r(z("e_x_l0_games", 17.0), 13, 10)
        w = w * (1 - np.nan_to_num(np.clip((np.asarray(col(R, "e_x_vacated"), float) - .10) / .05, 0, 1))) * r(z("e_x_vet_deal_cap"), .035, .02) * (z("e_x_moved_off") <= 0) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=2.0) > 1)
        V = np.where((V > KEPT_SPARE[1]) & (w > 0), np.exp((1 - w) * np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5)) + w * np.log(KEPT_SPARE[1])), V)
    if QB_LET_GO and not again and "e_x_cur_epa_db" in R:
        now = (z("e_x_team_games_cur") > 0) & ((doy > 300) | (doy < 45)); epa, g = np.where(now, col(R, "e_x_cur_epa_db"), col(R, "e_x_l0_epa_db")), np.where(now, z("e_x_gp_cur"), z("e_x_l0_games"))
        end = np.where(doy > 300, r(doy, 355, 363), np.where(now | (z("e_x_team_games_cur") <= 0), 1.0, 0.0))
        V = V * (1 - QB_LET_GO * (R.pos.values == "QB") * end * r(epa, -.06, -.12) * r(g, 4, 7) * r(z("age"), 28.5, 30) * r(z("e_x_contract_left", 2.0), 1, 0) * r(V, 400, 200))
    return V


def bench_qb(V, R):
    """a passer listed behind his team's starter in season is worth what a spot on the bench is worth (see BENCH_QB)"""
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(col(R, c), nan=n)
    tg = z("e_x_team_games_cur"); pick, exp, age = z("e_x_draft_pick", 260), z("exp"), z("age", 26)
    heir = r(pick, *BENCH_QB_HEIR) * r(exp, 3, 1) * (1 - z("e_x_moved_off"))
    w = r(tg, 0, 2) * r(z("e_x_dc_rank", 1), 1, 2) * (1 - heir) * np.fmax(r(V, *BENCH_QB_V[::-1]), r(z("e_x_last_opp_days"), *BENCH_QB_SAT) * r(V, *BENCH_QB_SAT_V) if BENCH_QB_SAT else 0.0) + r(tg, *BENCH_QB_WK) * (z("e_x_dc_rank", 9) <= 1) * BENCH_QB_VET * r(V, *BENCH_QB_VET_V[::-1]) * r(z("e_x_last_opp_days"), *BENCH_QB_NOW) * r(z("e_x_contract_left", 0), 2, 1) * r(age, *BENCH_QB_AGE) * r(z("e_x_ppg_cur"), *BENCH_QB_PPG) * (1 - (1 - r(z("e_x_lg_pts"), *BENCH_QB_HOT)) * r(z("e_x_gp_cur"), 6, 4))      # nor one in his first starts (four games, none at six) who has just played well: being named first is no reason to fall (Jake Browning, December 8, 2023, 26.7 points, $18 to $11)
    if "date" in R:                                                                # through December: then he is priced for the next job
        d = pd.to_datetime(R.date); doy = d.dt.dayofyear.values; w = w * np.where(d.dt.month.values <= 2, r(doy, 9, 1), 1.0)
    played = r(z("e_x_lg_days", 99), *BENCH_QB_LAG) * r(z("e_x_lg_xfp"), 3, 7)                # he just came in or started: the chart lags the news
    sat = r(z("e_x_last_opp_days"), *BENCH_QB_SAT) * r(V, *BENCH_QB_SAT_V) * r(V, *BENCH_QB_V) * r(exp, 3, 5) * (1 - heir) * r(z("e_x_dc_rank", 1), 1, 2) if BENCH_QB_SAT else 0.0      # an afternoon of relief does not make a veteran backup worth $200
    w = np.fmax(w * (1 - played * (z("e_x_dc_rank", 9) > 1)), r(tg, 0, 2) * sat)
    w = BENCH_QB[0] * w * (R.pos.values == "QB")
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); at = np.log(BENCH_QB[1])
    return np.where(np.isnan(V) | (x <= at) | (w <= 0), V, np.exp(x + w * (at - x)))


# BENCH (tenth round of the price review; Oliver 2026-12-26: at most 5% of the players nobody owns should be worth over $10) (weight, $): a back, receiver or tight end listed behind others, healthy and
#       barely used (BENCH_XFP: expected points a game, this season or in his last game; in full at the first number, not at the second) goes to this $ over his team's first games (BENCH_WK), through
#       December: once the season has shown that he has no role, a small price is only hope. In full up to BENCH_V[0], not at all from [1]. Spared: a recent early pick (BENCH_PICK, in his first three
#       seasons) and the next man up while the lead back is out
BENCH, BENCH_V, BENCH_XFP, BENCH_PICK, BENCH_WK = (1.0, 9.3), (14.0, 24.0), (5.0, 7.0), (80.0, 50.0), (1.0, 4.0)


def bench_idle(V, R):
    """a back, receiver or tight end behind others on his team's chart who is barely used in season is worth what a spot on the bench is worth (see BENCH)"""
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(col(R, c), nan=n)
    used = np.maximum(z("e_x_cur_xfp_pg"), np.where(z("e_x_lg_days", 99) <= 14, z("e_x_lg_xfp"), 0.0))
    fit = R.injury.fillna("").astype(str).values == "" if "injury" in R else True
    w = r(z("e_x_team_games_cur"), *BENCH_WK) * r(z("e_x_dc_rank", 1), 1, 2) * r(used, *BENCH_XFP[::-1]) * fit * (1 - np.maximum(z("e_x_lead_out"), np.minimum(z("e_x_cuff_act"), 1)))
    w = w * (1 - r(z("e_x_draft_pick", 260), *BENCH_PICK) * r(z("exp"), 3, 1)) * np.isin(R.pos.values, ("RB", "WR", "TE")) * r(V, *BENCH_V[::-1]) * BENCH[0]
    if "date" in R:
        d = pd.to_datetime(R.date); w = w * np.where(d.dt.month.values <= 2, r(d.dt.dayofyear.values, 9, 1), 1.0)
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); at = np.log(BENCH[1])
    return np.where(np.isnan(V) | (x <= at) | (w <= 0), V, np.exp(x + w * (at - x)))


# LEAD_BACK (thirteenth round of the price review; Oliver: Jeff Wilson on November 19, 2022, about $100, ours $50; Jaylen Warren on September 18, 2025, $100-150, ours $31) $: a healthy back
#                who leads his backfield is pulled LEAD_BACK_PULL of the way up to this. The cuts for wear, an ending deal and last season add up on him while he starts every week. In full
#                from 11.5 points a game (this season's, or his last ten games'), 52% of the snaps and two games, to age 27.5 (none at 28.5); he has been a top-36 back in the last four
#                years (none at 45), his team's lead back is not merely out, and he still holds the job: as many snaps in his last game as before (LEAD_BACK_KEEPS, his last game's
#                snaps over his usual). Without that last test Zack Moss, October 2024, losing his job to Chase Brown, loses c44
LEAD_BACK, LEAD_BACK_PULL = 145.0, 0.8
LEAD_BACK_KEEPS = (.9, 1.05)
LEAD_BACK_PPG, LEAD_BACK_SNAPS, LEAD_BACK_AGE, LEAD_BACK_WK = (9.5, 11.5), (.45, .52), (28.5, 27.5), (0.0, 2.0)


# SHARE_BACK (seventeenth round; Oliver's call: Jaylen Warren over $75 after his 15.4-point game of November 21, 2024, ours $56) $: a healthy back who splits the work, not the lead, is pulled
#            SHARE_BACK_PULL of the way up to this: 39% of the snaps (none at 34%), 8 expected points a game (none at 7), SHARE_BACK_PPG points a game (this season's, or since he came back
#            from an injury), five games in, to age 26.5 (none at 27.5), a top-27 finish in the last four years (none at 36). Contenders start him in a flex spot most weeks. Read from his
#            averages: read from one big game, he fell from $90 to $39 the morning after the next one
SHARE_BACK, SHARE_BACK_PULL, SHARE_BACK_PPG = 95.0, 0.8, (7.5, 8.1)


def share_back(V, R):
    """a proven younger back who splits his team's work and scores enough to start in a flex spot (see SHARE_BACK)"""
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    w = (R.pos.values == "RB") * r(z("e_x_gp_cur"), 2, 5) * (z("e_x_team_games_cur") > 0) * r(z("e_x_dc_rank", 9), 3, 2) * r(z("e_x_cur_off_pct"), .34, .39) * r(z("e_x_cur_xfp_pg"), 7, 8) * r(z("age", 40), 27.5, 26.5)
    w = w * (R.injury.fillna("").astype(str).values == "" if "injury" in R else True) * r(z("e_x_best_rank_4y", 260), 36, 27) * r(np.where(z("e_x_gp_since_inj") >= 3, np.fmax(z("e_x_ppg_since_inj"), z("e_x_ppg_cur")), z("e_x_ppg_cur")), *SHARE_BACK_PPG)
    w = w * r(z("e_x_last_opp_ratio", 1.0), .5, .8)          # not one whose touches just went to somebody else (Devin Singletary October 2024, behind Tyrone Tracy Jr.)
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); at = np.log(max(SHARE_BACK, 1e-9))
    return np.where(np.isnan(V) | (x >= at) | (w <= 0), V, np.exp(x + w * SHARE_BACK_PULL * (at - x)))


# HANDCUFF   (thirty-first round; Oliver 2026-12-28 on Alexander Mattison, November 24, 2021, $16: too low, my view $90 to $150) $: a healthy backup who has already had two big games this season
#            (none of it at one) is pulled HANDCUFF_PULL of the way up to this: he has shown he wins a week the day the starter is out, and he is one injury away from it. Second on
#            the chart (none at third), to age 26.5 (none at 28). He counted as a barely used bench player (BENCH)
# HANDCUFF_DAYS  (thirty-third round) days after kickoff over which it fades out: his worth is the weeks the starter could still miss, and by the end of the playoffs there are none. It
#            ended in one night when the season's games became last season's (Zack Moss January 25, 2024 $104 to $56, Darrel Williams January 27, 2022 $57 to $16)
HANDCUFF, HANDCUFF_PULL, HANDCUFF_DAYS = 110.0, 0.8, (110.0, 137.0)


def handcuff(V, R):
    """a younger backup who has already won weeks this season when he started (see HANDCUFF)"""
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    w = (R.pos.values == "RB") * r(z("e_x_cur_big"), 1, 2) * (z("e_x_team_games_cur") > 0) * r(z("e_x_dc_rank", 9), 3, 2) * r(z("age", 40), 28, 26.5) * (R.injury.fillna("").astype(str).values == "" if "injury" in R else True)
    from .faab_features import KO_ALL
    d = pd.to_datetime(R["date"]).dt.normalize(); ko = pd.to_datetime((d.dt.year - (d.dt.month < 3)).map(lambda y: KO_ALL.get(y)))
    w = w * r(np.nan_to_num((d - ko).dt.days.values.astype(float), nan=0.0), HANDCUFF_DAYS[1], HANDCUFF_DAYS[0])
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); at = np.log(max(HANDCUFF, 1e-9))
    return np.where(np.isnan(V) | (x >= at) | (w <= 0), V, np.exp(x + w * HANDCUFF_PULL * (at - x)))


# QB_STOPGAP (seventeenth round; Cam Newton 2020-21: $71 -> $772 overnight on January 5, 2021 and $892 by the end of the month, a 31-year-old on a one-year deal for under 1% of the cap who had been
#            pulled from games; AceMatthew dropped him that December) $ limit, from his team's sixth game to its 13th (QB_STOPGAP_WK) and through February, for a passer of 30 or older (none at 28)
#            whose team pays him like a backup (QB_STOPGAP_CAP, share of the cap: none at the first, in full at the second), whose deal ends with the season and who scores less than his chances
#            are worth (in full at two points a game under). Nobody has committed to him past January. Under $190 at the end it loses c32 through his own two pickups of 2020
QB_STOPGAP, QB_STOPGAP_WK, QB_STOPGAP_CAP, QB_STOPGAP_AGE = (420.0, 200.0), (6.0, 13.0), (.015, .011), (28.0, 30.0)


def qb_stopgap(V, R):
    """an older passer his team pays like a backup, on a deal that ends with the season (see QB_STOPGAP)"""
    V = np.asarray(V, dtype=float)
    if "date" not in R or "e_x_vet_deal_cap" not in R: return V
    r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n); mo = pd.to_datetime(R.date).dt.month.values
    tg = np.where((mo <= 2) & (z("e_x_team_games_cur") == 0), 17.0, z("e_x_team_games_cur")); fp = np.where(z("e_x_gp_cur") > 0, z("e_x_cur_fpoe_pg", 9), z("e_x_l0_fpoe_pg", 9)); cap = z("e_x_vet_deal_cap", 9)
    w = (R.pos.values == "QB") * (cap > 0) * r(cap, *QB_STOPGAP_CAP) * r(z("age"), *QB_STOPGAP_AGE) * (z("e_x_contract_left", 9) <= 0) * r(fp, 0, -2) * r(tg, 0, QB_STOPGAP_WK[0]) * ((mo >= 9) | (mo <= 2))
    at = np.log(QB_STOPGAP[0]) + r(tg, *QB_STOPGAP_WK) * np.log(QB_STOPGAP[1] / QB_STOPGAP[0]); x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))
    return np.where(np.isnan(V) | (x <= at) | (w <= 0), V, np.exp(x + w * (at - x)))


def lead_back(V, R):
    """a back who leads his backfield and scores like a starter is worth what a starter's weeks are worth (see LEAD_BACK)"""
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    gp = z("e_x_gp_cur"); ppg = np.fmax(z("e_x_ppg_cur"), z("e_x_form_last") * r(gp, 5, 9))
    w = (R.pos.values == "RB") * r(gp, *LEAD_BACK_WK) * (z("e_x_team_games_cur") > 0) * r(z("e_x_dc_rank", 9), 2, 1) * r(ppg, *LEAD_BACK_PPG) * r(z("e_x_cur_off_pct"), *LEAD_BACK_SNAPS) * r(z("age", 40), *LEAD_BACK_AGE)
    fit = R.injury.fillna("").astype(str).values == "" if "injury" in R else True
    w = w * (1 - (z("e_x_lead_out") > 0)) * fit * r(z("e_x_best_rank_4y", 260), 45, 36) * r(z("e_x_last_snap_ratio", 9), *LEAD_BACK_KEEPS)
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); at = np.log(max(LEAD_BACK, 1e-9))
    return np.where(np.isnan(V) | (x >= at) | (w <= 0), V, np.exp(x + w * LEAD_BACK_PULL * (at - x)))


# GAME_FIRST   (twenty-sixth round) the guard skipped a player's second game when he had no season before it, and read a player whose scoring average last season is not on file as having
#              scored nothing (Deebo Samuel Sr. September 28, 2021: 10.2 points counted as a good game and he went $299 to $1,001). One earlier game is enough now
# GAME_REST    (same round) it watched only the two mornings after a game, so a rule reading a slower window moved him against the game a day or two later (Cooper Kupp January 2025, $99 to
#              $184 in the five days after 3.9 points; Javonte Williams September 2025, $1,621 to $365 after 25). Until his next game he now stays on the right side of his price before it; with no next game that is let go
#              over these days. None = off
# GAME_NEWS    (same round) a changed place on the depth chart let any move through, so a demotion could free a rise (Marvin Harrison Jr. January 1, 2026: scoreless, down to fourth on the
#              chart, $1,228 to $1,525). A promotion now explains only a rise and a demotion only a fall; the same for the lead back ruled out or back. False = off
GAME_FIRST, GAME_REST, GAME_NEWS = True, (7.0, 21.0), True


# STUCK      (2026-12-29, Oliver: "flat mins as isolated need to be addressed", and rule-level problems left) a minimum or a cap says roughly what a player is worth; it does not say that nothing he
#            does counts. 215 players since 2020 stood on one exact price for a month or more (Tyrone Tracy Jr. $200 from December 25, 2024 to September 8, 2025; Terry McLaurin $360 from
#            September 12 to December 8, 2024, through 12 games). While the price stands still, this share of what his games have done to his own numbers (his base) since it stopped comes through,
#            STUCK_MAX at most either way. In the offseason nothing moves: there are no games. In full from STUCK_V[1] $, not at
#            all under [0], as in the game guard: one game by a bit player says little. 0 = off
STUCK, STUCK_MAX, STUCK_V = 0.25, 0.12, (60.0, 120.0)


def stuck(V, R):
    """a price held on one number follows a part of the player's own base (see STUCK)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "V_raw" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); s, v = sid[o], np.nan_to_num(V)[o]
    b = np.log(np.maximum(np.nan_to_num(np.asarray(R.V_raw, float)), 1.0))[o]
    start = np.r_[True, (s[1:] != s[:-1]) | (np.abs(v[1:] - v[:-1]) > 1e-6 * np.maximum(v[1:], 1.0))]
    first = np.maximum.accumulate(np.where(start, np.arange(len(o)), 0))
    b = np.cumsum(np.r_[0.0, np.diff(b)] * (np.nan_to_num(np.asarray(col(R, "e_x_team_games_cur"), float))[o] > 0))       # what his games did to it, not the turn of the year
    y = np.empty(len(V)); y[o] = np.exp(np.clip(STUCK * (b - b[first]), -STUCK_MAX, STUCK_MAX) * np.clip((v - STUCK_V[0]) / (STUCK_V[1] - STUCK_V[0]), 0, 1))
    return np.where(np.isnan(V), V, V * y)

# GAME_GUARD_PART  (forty-fourth round) snaps and share of the throws from which a receiver counts as one who plays, for GAME_GUARD_WR: Khalil Shakir, 64% of the snaps and 19% of the throws, went from $70 to $42 after 11.0 points
#            against an average of 7.7 (October 13, 2026) and from $60 to $20 over two games at his average
GAME_GUARD_PART = ((.45, .6), (.12, .17))


# GAME_GOOD_NOW  the share of this season's average a game must reach (none, in full) to hold such a receiver's price: an average game is no reason to fall (Khalil Shakir, November 10, 2026, 9.8 points against 9.5 a game, $65 to $40)
#                For prices under the second $ (none at the first): a cheap price swings furthest on one game. For everyone it holds KC Concepcion above his call (November 2026)
GAME_GOOD_NOW, GAME_GOOD_NOW_V = (0.85, 1.0), (300.0, 150.0)


def game_guard(V, R):
    """hold a price that would move against the game that just counted (see GAME_GUARD)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "e_x_ppg_cur" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss = sid[o]
    z = lambda c, n=0.0: np.nan_to_num(col(R, c), nan=n)[o]
    gp, tot = z("e_x_gp_cur"), z("e_x_gp_cur") * z("e_x_ppg_cur"); same = np.r_[False, (ss[1:] == ss[:-1]) & (np.diff(d[o]) <= 4)]
    back = lambda x: np.r_[x[:1], x[:-1]]
    new = same & (gp - back(gp) == 1)                                              # one more of his games counts today
    n0 = np.minimum(z("e_x_l0_games"), GAME_PRIOR); n0 = np.where(np.isnan(np.asarray(col(R, "e_x_ppg_l0"), float))[o], 0.0, n0) if GAME_FIRST else n0; usual = (n0 * z("e_x_ppg_l0") + back(tot)) / np.maximum(n0 + back(gp), 1e-9)
    pts = tot - back(tot); g_now = back(gp)
    when = pd.to_datetime(R.date).reset_index(drop=True)
    if GAME_GUARD_DAY and "e_x_lg_n" in R:                                          # the game itself is in the rows a day before it joins his season line
        seen = same & ~new & ~(GAME_FIRST & R.injury.fillna("").isin(["Out", "Doubtful", "IR", "PUP"]).values[o]) & (z("e_x_lg_n", -1.0 if GAME_ONE else 0.0) - back(z("e_x_lg_n", -1.0 if GAME_ONE else 0.0)) == 1) & (z("e_x_lg_days", 9.0) <= 2) & ((when.dt.month.values >= 9) | (when.dt.dayofyear.values <= 9))[o]     # playoff games do not count in our league
        usual = np.where(seen, (n0 * z("e_x_ppg_l0") + tot) / np.maximum(n0 + gp, 1e-9), usual); pts = np.where(seen, z("e_x_lg_pts"), pts)
        g_now = np.where(seen, gp, g_now); new = new | seen
    known = new & (n0 + g_now >= (1 if GAME_FIRST else 2)) & (usual > 0); ratio = np.where(known, pts / np.maximum(usual, 1e-9), 1.0)
    ramp = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1)
    good = ramp(ratio, *GAME_GOOD) * ramp(pts, *GAME_MIN); bad = ramp(ratio, *GAME_BAD) * ramp(usual, 4, 7)
    passer = R.pos.astype(str).values[o] == "QB" if "pos" in R else np.ones(len(o), dtype=bool)      # twenty points are an ordinary day for one
    if GAME_ONE and GAME_GUARD_DAY and "e_x_lg_n" in R: bad = np.where(seen & (z("e_x_lg_n") == 0), 0.0, bad); good = np.where(seen & (z("e_x_lg_n") == 0), good * ramp(pts, *GAME_LOW_BIG[0]) * ~passer, good)
    if GAME_LOW_BIG: good = np.where(new & ~known & ~passer, ramp(pts, *GAME_LOW_BIG[0]), good)      # nothing to compare it with: a big game is a good one (J.K. Dobbins had one game in the season before)
    wide = every_down(R)[o] if GAME_GUARD_WR and "pos" in R and "injury" in R else np.zeros(len(o))
    if GAME_GUARD_WR and GAME_GUARD_PART and "pos" in R and "injury" in R:          # or half the snaps with a real share of the throws
        (a_, b_), (c_, e_) = GAME_GUARD_PART; wide = np.maximum(wide, (R.pos.values[o] == "WR") * (R.injury.fillna("").values[o] == "") * ramp(z("e_x_cur_off_pct"), a_, b_) * ramp(z("e_x_cur_tgt_share"), c_, e_))
    if GAME_GUARD_WR:                                                               # for a receiver who plays every down, good for this season is enough
        now = np.where(new & (g_now >= 3), back(tot) / np.maximum(back(gp), 1.0), np.nan); now = np.where(new & (z("e_x_gp_cur") == back(gp)), tot / np.maximum(gp, 1.0), now)
        cheap = ramp(back(np.nan_to_num(V)[o]), *GAME_GOOD_NOW_V); share = np.nan_to_num(pts / np.maximum(now, 1.0))
        good = np.maximum(good, wide * np.maximum(ramp(share, *GAME_GOOD), cheap * ramp(share, *GAME_GOOD_NOW)) * ramp(pts, 6.0, 9.0))
    inj = R.injury.fillna("").astype(str).values[o]
    was_inj = np.r_[inj[:1], inj[:-1]]; news = inj != was_inj; tag_only = same & np.isin(was_inj, ["Out", "IR", "PUP", "Doubtful"]) & (inj == "") & (z("e_x_team_games_cur") > 0) & (z("e_x_unsigned") == 0) & (when.dt.month.values[o] >= 9)
    lifts, lowers = np.zeros(len(o), bool), np.zeros(len(o), bool)
    for c, n in (("e_x_dc_team", -1.0), ("e_x_dc_rank", 9.0), ("e_x_unsigned", 0.0), ("e_x_lead_out", 0.0)):
        if c not in R: continue
        x = z(c, n); tag_only &= x == back(x)
        if GAME_NEWS and c in ("e_x_dc_rank", "e_x_lead_out"):
            up = back(x) - x if c == "e_x_dc_rank" else x - back(x); lifts |= up > 0; lowers |= up < 0
        else: news |= x != back(x)
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; xs, ys = x.tolist(), x.tolist(); off = 0.0; DOWN, UP = ([float(np.log(q)) for q in b] for b in GAME_LOW)
    TOP = float(np.log(4300.0))     # nobody is held above the top of the board
    step = lambda x, a, b: min(max((x - a) / (b - a), 0.0), 1.0); LOW = DOWN; WR_ = [float(np.log(q)) for q in (GAME_GUARD_WR or GAME_LOW[0])]; wide = wide.tolist()
    big = np.where(new & ~passer, ramp(pts, *GAME_LOW_BIG[0]), 0.0).tolist() if GAME_LOW_BIG else [0.0] * len(xs); BIG_ = [float(np.log(q)) for q in (GAME_LOW_BIG or (0, (1.0, 2.0)))[1]]
    since, dl = 0, d[o].tolist(); ref, wt, n = 0.0, 0.0, False                               # his price before the game, and how much of it is held: + a good game's floor, - a bad one's ceiling
    for k, (s_, n_, w_, g_, b_, t_, u_, l_) in enumerate(zip(same.tolist(), new.tolist(), news.tolist(), good.tolist(), bad.tolist(), (tag_only & bool(TAG_LIFTED)).tolist(), lifts.tolist(), lowers.tolist())):
        DOWN = [a + wide[k] * (b - a) for a, b in zip(LOW, WR_)] if wide[k] else LOW
        if big[k]: DOWN = [a + big[k] * (min(a, b) - a) for a, b in zip(DOWN, BIG_)]
        if GAME_NEWS and s_ and not t_ and not w_ and (u_ or l_):                      # a move on the chart, or the lead back's tag: a reason to move that way only
            move = xs[k] - ys[k - 1]; w_ = (u_ and (move > 0 or off < 0)) or (l_ and (move < 0 or off > 0))
        if s_ and t_:                                                               # cleared to play, and nothing else is new: no reason to be worth less (his game decides, if it is in already)
            move, was = xs[k] - ys[k - 1], ys[k - 1]
            off = -move * TAG_LIFTED * step(was, *DOWN) * (g_ if n_ else 1.0) if move < 0 else 0.0; since = dl[k]; wt = 0.0
        elif not s_ or w_:
            off = wt = 0.0
        elif n_:
            move, was = xs[k] - ys[k - 1], ys[k - 1]
            hold = g_ * step(was, TOP + 0.05, TOP - 0.05) * step(was, *DOWN) if move < 0 else b_ * step(was, *UP)
            off = -move * hold
            if not (n and dl[k] - since == 1): ref = was                             # both mornings of one game keep the price before the first
            wt = g_ * step(was, TOP + 0.05, TOP - 0.05) * step(was, *DOWN) if g_ > 0 else -b_ * step(was, *UP); since = dl[k]
        ys[k] = xs[k] + off * (step(dl[k] - since, *GAME_FADE[::-1]) if off else 0.0)
        if GAME_REST and wt and s_ and (xs[k] - ref) * wt < 0:                       # the same share of a later move, not on top of what is held already
            at = xs[k] + (ref - xs[k]) * abs(wt) * step(dl[k] - since, *GAME_REST[::-1]); ys[k] = max(ys[k], at) if wt > 0 else min(ys[k], at)
        n = n_
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (np.abs(y - np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))) < 1e-12), V, np.exp(y))


# ONE_GAME   (fifteenth round; Oliver on Darnell Mooney: "look into that overnight 1/11 jump", $341 -> $512 on January 11, 2022 after his 17th game) one game is counted in his average,
#            in his best recent game and in his team's points, and a cheap player's base is steep, so late in a season it could double a price or more: 237 of 5,107 games after the eighth
#            raised one by 40% (Bucky Irving $248 -> $1,056 on December 3, 2024). The day a game counts, a price can rise at most by the share 1 + ONE_GAME / his games so far (75% after
#            eight, 35% after 17); what is over it comes in evenly over ONE_GAME_DAYS days, or with his next games. In full from ONE_GAME_G[1] games (none at [0]: early games are most of
#            what is known) and ONE_GAME_V[1] $ (none at [0]). A new tag or a cleared one, a new team, a move on the depth chart or the starter going down counts at once: that is news.
#            ONE_GAME 5 or lower loses c54 and c117
#            (Repaired in the seventeenth round: a game that lowers him lets no more of an earlier rise in, a held rise never takes him under his price before the game, and a tag
#            on a later day does not let it in all at once. James Conner went $137 -> $870 on November 17, 2021, Travis Kelce $802 -> $1,282 after 2.8 points.)
# ONE_GAME_KNOWN  a player with last season behind him (ten games, none at four) counts as this many games known already, from his second game on: early in a season one big
#            game doubled 100 prices that were back within two weeks (DJ Moore October 5, 2021 $1,594 to $2,886 to $2,054; Jared Goff October 4, 2022 $167 to $524 to $286).
#            Not one with a bigger role than last season, by a tenth of the snaps (none of it at a quarter): last year says little about him (Kyren Williams October 2023)
#            ONE_GAME_BACK: nor does the limit hold him under his own price of the last weeks (days): a good game after a bad one takes him back (William Fuller October 2020)
ONE_GAME_KNOWN, ONE_GAME_ROLE, ONE_GAME_BACK = 12.0, (0.10, 0.25), 28
ONE_GAME_KNOWN_V = (150.0, 300.0)      # price before the game: a cheap player's one game is how he breaks out (Courtland Sutton September 2022, $111 to $474, then $805)
# ONE_GAME_QB  (twenty-ninth round; Oliver 2026-12-28: "heinicke might be too high") the same for a quarterback with this many years in the league (none at the first, in full from
#            the second), whatever last season or his role was: a journeyman gets the job because of an injury, and his one big game says little against years of evidence. Taylor
#            Heinicke went $35, $196, $76 around October 5, 2021, Marcus Mariota $276 on September 30, 2025. From ONE_GAME_QB_V[1] $ before the game (none at [0])
ONE_GAME_QB, ONE_GAME_QB_V = (2.0, 4.0), (20.0, 35.0)
# ONE_LEAP   (forty-third round; Oliver 2026-12-30 on Nico Collins, October 3, 2023, $156 to $1,009: "too much I'd put him around 750 after that first huge breakout") one game multiplies the
#            price of a player past his second year at most by this, from his second game on; the rest comes in like ONE_GAME's. Rookies and second-year players can still leap: nobody knows
#            yet what they are (Puka Nacua, Kyren Williams)
#            ONE_LEAP_V: only for a leap to a starter's price, in full at the second
ONE_LEAP, ONE_LEAP_V = 6.2, (400.0, 800.0)
ONE_GAME_TGT = (.05, .08)      # nor one with a bigger share of the targets (see role_up)
# ONE_GAME_LAST  days for the rest of the last game of a season to come in: no game follows, so a quiet month should not finish the rise (Darnell Mooney, January 2022, $341 to $626 with no game after the 9th)
ONE_GAME_LAST = 90.0
ONE_GAME, ONE_GAME_G, ONE_GAME_V, ONE_GAME_DAYS = 6.0, (4.0, 7.0), (60.0, 120.0), 14.0


def role_up(R):
    """0-1: he sees 5% (none) to 8% (in full) more of his team's targets than last season: last season says little about him (Courtland Sutton, September 2022, 18% to 26%)"""
    if "e_x_cur_tgt_share" not in R or "e_x_l0_tgt_share" not in R: return np.zeros(len(R))
    return np.nan_to_num(np.clip((np.asarray(col(R, "e_x_cur_tgt_share"), float) - np.asarray(col(R, "e_x_l0_tgt_share"), float) - ONE_GAME_TGT[0]) / (ONE_GAME_TGT[1] - ONE_GAME_TGT[0]), 0, 1)) * (R.pos.values != "QB")


def one_game(V, R):
    """one game late in a season raises a price only so far (see ONE_GAME)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "e_x_gp_cur" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd = sid[o], d[o]
    z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[o]; back = lambda x: np.r_[x[:1], x[:-1]]
    same = np.r_[False, (ss[1:] == ss[:-1]) & (np.diff(dd) <= 10)]; gp = z("e_x_gp_cur"); new = same & (gp - back(gp) == 1)          # prices go weekly in late February
    if "e_x_lg_n" in R:
        mo = pd.to_datetime(R.date).dt.month.values[o]; new = new | (same & (z("e_x_lg_n") - back(z("e_x_lg_n")) == 1) & (z("e_x_lg_days", 9.0) <= 2) & ((mo >= 9) | (mo == 1)) & (gp > 0))
    inj = R.injury.fillna("").astype(str).values[o] if "injury" in R else np.full(len(V), ""); news = inj != back(inj)
    for c, n in (("e_x_dc_team", -1.0), ("e_x_dc_rank", 9.0), ("e_x_unsigned", 0.0), ("e_x_lead_out", 0.0)):
        if c in R: x = z(c, n); news |= x != back(x)
    w = np.clip((gp - ONE_GAME_G[0]) / (ONE_GAME_G[1] - ONE_GAME_G[0]), 0, 1); known = np.clip((z("e_x_l0_games") - 4) / 6.0, 0, 1) * (gp >= 2) * (gp < ONE_GAME_G[1]) * np.clip((ONE_GAME_ROLE[1] - z("e_x_cur_off_pct") + z("e_x_l0_off_pct")) / (ONE_GAME_ROLE[1] - ONE_GAME_ROLE[0]), 0, 1) * (1 - role_up(R)[o]) if ONE_GAME_KNOWN else np.zeros(len(V))
    qb = np.zeros(len(V), bool)
    if ONE_GAME_QB and "pos" in R and "exp" in R:
        q_ = (R.pos.astype(str).values[o] == "QB") * np.clip((z("exp") - ONE_GAME_QB[0]) / (ONE_GAME_QB[1] - ONE_GAME_QB[0]), 0, 1) * (gp >= 2) * (gp < ONE_GAME_G[1]); qb = q_ > 0; known = np.maximum(known, q_)
    w = np.maximum(w, known); cap = np.log1p(ONE_GAME / np.maximum(gp, np.where(known > 0, ONE_GAME_KNOWN, 1))).tolist()
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; xs, ys = x.tolist(), x.tolist(); a, b = (float(np.log(q)) for q in ONE_GAME_V); dl = dd.tolist()
    off = ref = raw = 0.0; seen = since = -99; kn_ = ((known > 0) & (gp < ONE_GAME_G[1])).tolist(); a2, b2 = (float(np.log(q)) for q in ONE_GAME_KNOWN_V)
    days_ = np.where((z("e_x_team_games_cur") >= 16) | (pd.to_datetime(R.date).dt.month.values[o] <= 6), ONE_GAME_LAST, ONE_GAME_DAYS).tolist()
    lv_ = tuple(float(np.log(q)) for q in ONE_LEAP_V); lp_ = (np.clip(z("exp") - 1, 0, 1) * (gp >= 2)).tolist() if "exp" in R else [0.0] * len(V)
    qb_ = qb.tolist(); qv = tuple(float(np.log(q)) for q in ONE_GAME_QB_V)
    for k, (s_, n_, w_, g_) in enumerate(zip(same.tolist(), new.tolist(), news.tolist(), w.tolist())):
        if not s_: off, seen = 0.0, -99
        elif n_:
            if dl[k] - seen > 3: ref, raw, seen = ys[k - 1], xs[k - 1], dl[k]        # his line catches up a day or two after the game is seen: one game, one limit
            was = max((ys[j] for j in range(k - 1, max(k - 1 - ONE_GAME_BACK, -1), -1) if ss[j] == ss[k] and dl[k] - dl[j] <= ONE_GAME_BACK), default=ref) if ONE_GAME_BACK and kn_[k] else ref
            over = xs[k] - (max(ref + cap[k], was) if xs[k] > raw else ref)                    # a game that lowered him does not let the rest of an earlier rise in
            lo_, hi_ = qv if qb_[k] else (a2, b2) if kn_[k] else (a, b); off = 0.0 if w_ or over <= 0 else over * g_ * min(max((ref - lo_) / (hi_ - lo_), 0.0), 1.0); since = dl[k] + (7 if xs[k] <= raw else 0)      # nor does it start coming in until his next game
            if ONE_LEAP and lp_[k] and not w_: off = max(off, (xs[k] - ref - float(np.log(ONE_LEAP))) * lp_[k] * min(max((xs[k] - lv_[0]) / (lv_[1] - lv_[0]), 0.0), 1.0))
        if off:
            ys[k] = max(xs[k] - off * min(max(1 - (dl[k] - since) / days_[k], 0.0), 1.0), min(xs[k], ref))
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (np.abs(y - np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))) < 1e-12), V, np.exp(y))


# GAME_FALL  (thirtieth round) the other side of ONE_GAME: since 2020 one game took more than half off a healthy player's price of $150 or more 170 times, because the base is a steep
#            curve and a small step in his average falls down it (Tank Dell October 3, 2023 $900 to $14 after three good games and one bad one; Derek Carr November 1, 2022 $971 to
#            $127). One game is one game: from his second on it takes at most this share off; the rest waits for his next game. In full from GAME_FALL_V[1] $
#            before the game (none at [0]). A tag, a new team or a move on the depth chart counts at once, and a first game does too: it is most of what is known since the summer.
# GAME_FALL_GOOD, GAME_FALL_WAIT  (thirty-first round; Oliver on quiet weeks: "a low % ability to move without news until the next news") the rest comes in with his next game, again up to
#            GAME_FALL, unless he scores this share of his average in it: then it waits for the one after. Without a next game it comes in over GAME_FALL_DAYS days from the day
#            GAME_FALL_WAIT on (a bye takes 7). It used to come in a bit every night: 126 more falls of 5%+ with no game behind them
#            Only what the game itself took off is held: a later fall with another cause counts in full (Henry Ruggs, released on November 2, 2021)
# GAME_FALL_QB  not for an older passer (age: in full at the first, none at the second): in a league that starts one quarterback he is dropped at once (Ryan Tannehill, December 5,
#            2021, dropped five days after a bad game: 29b)
# GAME_FALL_QB_V  the price range for a passer: a cheaper one is a fill-in who is dropped for the next one (Gardner Minshew II, November 6, 2020: 26 and c31). None either for a backup who
#            came in (Jameis Winston, November 2020)
GAME_FALL_QB_V = (250.0, 400.0)
GAME_FALL_WAIT, GAME_FALL_GOOD = 8.0, 1.0
# GAME_FALL_WR the price range for a receiver who plays every down (see ONE_CUT): he keeps the job after one empty game, not after a second in a row (Alec Pierce, October 22, 2024) (Chase Claypool, October 4, 2022: no points on 73% of the snaps, $99 to $41). None = as others
GAME_FALL_WR = (50.0, 100.0)
# GAME_FALL_LOW  (forty-fourth round; Oliver 2026-12-30: limits "should be phased in/out. No sharp cutoffs") the price range for backs and receivers, by his share of the snaps (GAME_FALL_PLAY): the limit used to begin at $150
#            (Rashid Shaheed, September 19, 2023, $69 to $21; Devaughn Vele, December 3, 2024, $92 to $34). A part-time player's bad game is his role going away (Ronald Jones, October 2021), and a cheap tight end is
#            swapped for the next one after one (Tyler Higbee for Robert Tonyan, October 15, 2020: 26; Dalton Schultz, October 8, 2020: c44)
GAME_FALL_LOW, GAME_FALL_PLAY = (25.0, 75.0), {"WR": (.35, .5), "RB": (.45, .65)}
GAME_FALL_TE = ((.45, .65), (90.0, 140.0), (.4, .8))      # (fifty-second round) and for a tight end who plays that share of the snaps, from the second $ (none of it at the first), if his game before was no bad one too (share of his average): Dallas Goedert, October 15, 2024, $140 to $18 after leaving a game early
GAME_FALL, GAME_FALL_V, GAME_FALL_DAYS, GAME_FALL_QB = 0.4, (150.0, 300.0), 14.0, (30.0, 33.0)


# GAME_FALL_SEEN  (forty-sixth round) a game counts from the day it is first read, not from the day it joins his season line: what an earlier good game had held fell off in between, outside the limit (Khalil Shakir,
#                 November 15 to 17, 2026, $71 to $27 to $21 after 7.5 points against 9.5 a game)
GAME_FALL_BACK = True      # (fifty-second round) a tag that ends because he played is not news that lifts the limit: George Kittle, October 21, 2025, $990 to $282 for a first game back without a catch
GAME_FALL_SEEN = True


def one_fall(V, R):
    """one game takes only so much off a price (see GAME_FALL)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "pos" not in R or "e_x_gp_cur" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd = sid[o], d[o]
    z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[o]; back = lambda x: np.r_[x[:1], x[:-1]]
    same = np.r_[False, (ss[1:] == ss[:-1]) & (np.diff(dd) <= 4)]; gp = z("e_x_gp_cur"); new = same & (gp - back(gp) == 1)
    late, nil = np.zeros(len(o), bool), np.zeros(len(o), bool)                                                       # the days a game already counted joins his season line
    if GAME_FALL_SEEN and "e_x_lg_n" in R:                                             # the game is in some inputs days before that. No points and no chances (nil): he sat out, or he played and never saw the ball; it starts no second fall while the last game's is held
        seen = same & (z("e_x_lg_n") - back(z("e_x_lg_n")) == 1) & (z("e_x_lg_days", 9.0) <= 2) & (pd.to_datetime(R.date).dt.month.values[o] >= 9) & (gp > 0); nil = seen & (z("e_x_lg_pts") == 0) & (z("e_x_lg_xfp") <= 0)
        pend, nw, who_ = -99, new.copy(), None
        for k in np.flatnonzero(seen | new).tolist():
            if new[k] and not seen[k] and 0 < dd[k] - pend <= 6 and ss[k] == who_: nw[k] = False; late[k] = True; pend = -99
            elif seen[k]: nw[k] = True; pend, who_ = (-99 if new[k] else dd[k]), ss[k]
        new = nw; late |= same & back(late)
    inj = R.injury.fillna("").astype(str).values[o] if "injury" in R else np.full(len(V), ""); news = (inj != back(inj)) | (inj != "")
    if GAME_FALL_BACK and "e_x_lg_xfp" in R: news &= ~(same & (back(inj) != "") & (z("e_x_lg_days", 9.0) <= 3) & ((z("e_x_lg_xfp") > 0) | (z("e_x_lg_pts") != 0)))
    for c, n in (("e_x_dc_team", -1.0), ("e_x_dc_rank", 9.0), ("e_x_unsigned", 0.0)):
        if c in R: x = z(c, n); news |= x != back(x)
    full = (gp >= 2) * (1 - (R.pos.astype(str).values[o] == "QB") * np.maximum(z("e_x_dc_rank", 1.0) > 1, np.clip((z("age", 25.0) - GAME_FALL_QB[0]) / (GAME_FALL_QB[1] - GAME_FALL_QB[0]), 0, 1))); full = full.tolist()
    late_, nil_ = late.tolist(), nil.tolist(); x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; xs, ys = x.tolist(), x.tolist(); a, b = (float(np.log(q)) for q in GAME_FALL_V); dl = dd.tolist(); f_ = float(np.log(1 - GAME_FALL))
    qb = (R.pos.astype(str).values[o] == "QB").tolist(); qv = tuple(float(np.log(q)) for q in GAME_FALL_QB_V); wide = (every_down(R)[o] if GAME_FALL_WR and "injury" in R else np.zeros(len(V))).tolist(); wv = tuple(float(np.log(q)) for q in (GAME_FALL_WR or GAME_FALL_V)); off = ref = raw = left = top = 0.0; day = since = -99; good = (z("e_x_lg_pts") >= z("e_x_ppg_cur") * GAME_FALL_GOOD).tolist(); gd = False
    ps, sn = R.pos.astype(str).values[o], z("e_x_cur_off_pct"); plays = sum((ps == q) * np.clip((sn - a_) / (b_ - a_), 0, 1) for q, (a_, b_) in GAME_FALL_PLAY.items()).tolist(); lw = tuple(float(np.log(q)) for q in (GAME_FALL_LOW or (1.0, 2.0)))
    te_ = ((ps == "TE") * np.clip((sn - GAME_FALL_TE[0][0]) / (GAME_FALL_TE[0][1] - GAME_FALL_TE[0][0]), 0, 1) * np.clip(((2 * z("e_x_lg_pts2") - z("e_x_lg_pts")) / np.maximum(z("e_x_lg_avg"), 1.0) - GAME_FALL_TE[2][0]) / (GAME_FALL_TE[2][1] - GAME_FALL_TE[2][0]), 0, 1)).tolist() if GAME_FALL_TE else None; tw = tuple(float(np.log(q)) for q in GAME_FALL_TE[1]) if GAME_FALL_TE else None
    for k, (s_, n_, w_) in enumerate(zip(same.tolist(), new.tolist(), news.tolist())):
        if not s_ or w_: off, day = 0.0, -99; continue
        if n_ and not (nil_[k] and off > 0 and dl[k] - since < GAME_FALL_DAYS):
            left = off * min(max(1 - (dl[k] - since) / GAME_FALL_DAYS, 0.0), 1.0); ref, raw, day, off = ys[k - 1], xs[k - 1], dl[k], 0.0; gd = good[k]; since = day + GAME_FALL_WAIT
        if dl[k] - day <= 2 or (late_[k] and day > 0):                                                   # what this game took off, read over three days: his line catches up late
            u = wide[k] * (left <= 0); lo_, hi_ = qv if qb[k] else (a + u * (wv[0] - a), b + u * (wv[1] - b)); w = full[k] * min(max((ref - lo_) / (hi_ - lo_), 0.0), 1.0)
            if GAME_FALL_LOW and not qb[k] and left <= 0: w = max(w, full[k] * plays[k] * min(max((ref - lw[0]) / (lw[1] - lw[0]), 0.0), 1.0))
            if te_ and left <= 0 and te_[k] > 0: w = max(w, full[k] * te_[k] * min(max((ref - tw[0]) / (tw[1] - tw[0]), 0.0), 1.0))
            if gd and left > 0: w = max(w, min(max((ref - lo_) / 0.4 + 1, 0.0), 1.0))          # after a good game the rest of an earlier fall waits for the next one
            off = max(w * (ref + (min(max(xs[k] - raw, f_), 0.0) if gd else f_) - xs[k]), 0.0)
            if off: top = xs[k] + off
        if off: ys[k] = max(xs[k], min(xs[k] + off * min(max(1 - (dl[k] - since) / GAME_FALL_DAYS, 0.0), 1.0), top))      # what is held never lifts him above where the game left him
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (np.abs(y - np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))) < 1e-12), V, np.exp(y))


# QB3_KEEP   (fifty-first round; Oliver: "Consider a rule that lowers skill position players' value loss from third and lower string QBs") share of what a back, receiver or tight end loses after a game his
#            team played with a third-string or lower passer (e_x_qb3, 0-1; see faab_features.third_qb) that he gets back: the game says more about who threw than about him (Jerry Jeudy, November 29,
#            2020, one target with a practice-squad receiver at quarterback). From $25, in full from $60 (QB3_V): a cheap player falls because his chances are gone. Only a loss is softened, a good game counts in full. It fades over his next four games, and after his last game over days 21 to 77
# QB3_EXIT   share of the cut for leaving a game early (exit_early) it takes away: few chances with such a passer do not mean he was hurt
# QB3_SOME   none of it for a fifth of the passes or less, in full from half: a few late throws did not decide his game
# QB3_MOST   what is given back at any time is at most this much (log): a price that halves has more against it than one bad passer (Eli Stowers, November 2026, whom three voters had lower)
QB3_SOME, QB3_MOST = (0.2, 0.5), 0.1
QB3_KEEP, QB3_EXIT, QB3_GAMES, QB3_DAYS, QB3_V = 0.5, 1.0, 4, (21, 77), (25.0, 60.0)


def third_qb_keep(V, R):
    """part of the fall after a game with a third-string passer is given back (see QB3_KEEP)"""
    V = np.asarray(V, dtype=float)
    if not QB3_KEEP or any(c not in R for c in ("e_x_qb3", "sid", "date", "pos", "e_x_gp_cur")): return V
    q3 = np.nan_to_num(np.asarray(col(R, "e_x_qb3"), float)) * np.isin(R.pos.astype(str).values, ("RB", "WR", "TE"))
    q3 = q3 * np.clip((q3 - QB3_SOME[0]) / (QB3_SOME[1] - QB3_SOME[0]), 0, 1)
    if not (q3 > 0).any(): return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd = sid[o], d[o]; hit = set(sid[q3 > 0])
    gp = np.nan_to_num(np.asarray(col(R, "e_x_gp_cur"), float))[o].tolist(); q = q3[o].tolist(); x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; add = np.zeros(len(o)); xs = x.tolist(); who, held = None, []
    for k in np.flatnonzero(np.isin(ss, list(hit))).tolist():
        if ss[k] != who or dd[k] - dd[k - 1] > 14: who, held = ss[k], []; continue
        if gp[k] - gp[k - 1] >= 1:                                     # a new game: what was given back before fades by a game
            held = [[h[0] * h[1] / (h[1] + 1), h[1] - 1, dd[k], None, 0.0] for h in held if h[1] > 0 and dd[k] - h[2] <= 35]          # not over a summer
            if q[k] > 0: held.append([0.0, QB3_GAMES - 1, dd[k], xs[k - 1], q[k] * min(max((np.exp(xs[k - 1]) - QB3_V[0]) / (QB3_V[1] - QB3_V[0]), 0.0), 1.0)])
        y = 0.0
        for h in held:
            if h[3] is not None and dd[k] - h[2] <= 2: h[0] = max(QB3_KEEP * h[4] * (h[3] - xs[k]), 0.0)          # the game reaches all his numbers over three days
            y += h[0] * min(max((QB3_DAYS[1] - (dd[k] - h[2])) / (QB3_DAYS[1] - QB3_DAYS[0]), 0.0), 1.0)
        add[k] = QB3_MOST * np.tanh(y / QB3_MOST) if QB3_MOST else y      # bends to the limit, no edge
    if not add.any(): return V
    y = np.zeros(len(V)); y[o] = add; return np.where(np.isnan(V) | (y == 0), V, V * np.exp(y))


# DEBUT      (thirty-first round; Oliver: a rise after a bad game "is a flag") the summer cuts end with a player's first game, however he played, so 60 poor first games since 2020 raised a
#            price of $60 or more by 15% or more (James Cook III, September 13, 2022: $322 to $750 after a fumble and -1.8 points; Jameson Williams December 2022, Jonathon Brooks November
#            2024). After a first game of DEBUT[0] points or fewer (none of it at [1]) he keeps the price he had. The rise comes in over DEBUT_DAYS days, or at once with a better game
# DEBUT_V    the higher of the two prices: none of it at the first $, in full from the second
DEBUT, DEBUT_V, DEBUT_DAYS = (3.0, 6.0), (60.0, 120.0), 21.0
# DEBUT_WAIT (forty-seventh round) what is held comes in with a game, not a bit every night (Jameson Williams, December 13 to 19, 2022, $928 to $1,003 between games); without a next game from this day on
DEBUT_WAIT = 14.0


def debut(V, R):
    """a poor first game of the season does not raise a price (see DEBUT)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "e_x_gp_cur" not in R or "e_x_ppg_cur" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd = sid[o], d[o]
    z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[o]; gp, pts = z("e_x_gp_cur"), z("e_x_ppg_cur", 99.0)
    same = np.r_[False, (ss[1:] == ss[:-1]) & (np.diff(dd) <= 4)]; new = same & (gp == 1) & (np.r_[1.0, gp[:-1]] == 0); poor = np.clip((DEBUT[1] - pts) / (DEBUT[1] - DEBUT[0]), 0, 1).tolist()
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; xs, ys = x.tolist(), x.tolist(); a, b = (float(np.log(q)) for q in DEBUT_V); dl, g = dd.tolist(), gp.tolist(); off = ref = 0.0; day = last = -99
    for k, (s_, n_) in enumerate(zip(same.tolist(), new.tolist())):
        if not s_: off, day = 0.0, -99; continue
        if n_: ref, day, last = ys[k - 1], dl[k], dl[k]
        if g[k] != 1 and (g[k] > 3 or poor[k] <= 0): off, day = 0.0, -99; continue             # his play takes over
        if dl[k] - day <= 2: off = max(xs[k] - ref, 0.0) * poor[k] * min(max((max(xs[k], ref) - a) / (b - a), 0.0), 1.0)
        if g[k] > g[k - 1]: last = dl[k]
        if off: ys[k] = max(xs[k] - off * min(max(1 - ((max(last, dl[k] - DEBUT_WAIT) if DEBUT_WAIT else dl[k]) - day - 2) / DEBUT_DAYS, 0.0), 1.0), min(xs[k], ref))
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (np.abs(y - np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))) < 1e-12), V, np.exp(y))


# IDLE_STEP  (Oliver 2026-12-26, Zach Ertz 2020: "the big drop while injured that's worth looking into") a hurt player who has not played gives no news, yet his price moved with his
#            team's results: on injured reserve he read $386, $517 a day later and $300 the week after. While he stays out with the same tag, his price moves at most this share a day
#            (about 7% a week), up or down; a new tag, a return, a new team or a move on the depth chart counts at once. 0 = off
IDLE_STEP, IDLE_FROM = 0.01, (100.0, 250.0)     # in full from the second $, not at all under the first


def idle_guard(V, R):
    """a price that moves slowly while a player is hurt and nothing about him changes (see IDLE_STEP)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "injury" not in R or "e_x_team_games_cur" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd = sid[o], d[o]
    inj = R.injury.fillna("").astype(str).values[o]; z = lambda c, n=0.0: np.nan_to_num(col(R, c), nan=n)[o]; same = lambda x: np.r_[False, x[1:] == x[:-1]]
    gap = np.r_[99, np.diff(dd)]; tg = z("e_x_team_games_cur"); tm = z("e_x_dc_team", -1.0)
    held = same(ss) & (gap <= 4) & np.isin(inj, ("IR", "PUP", "Out")) & same(inj) & same(z("e_x_gp_cur")) & (same(tm) | (tm < 0) | np.r_[True, tm[:-1] < 0]) & (tg >= 1) & (tg <= 17)
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; xs, ys = x.tolist(), x.tolist(); a, b = (float(np.log(q)) for q in IDLE_FROM)
    for k in np.flatnonzero(held).tolist():
        s_ = IDLE_STEP * gap[k]; was = ys[k - 1]; w = min(max((was - a) / (b - a), 0.0), 1.0)
        ys[k] = (1 - w) * xs[k] + w * min(max(xs[k], was - s_), was + s_)
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (np.abs(y - np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))) < 1e-12), V, np.exp(y))


# (Oliver 2026-12-27, on Travis Etienne Jr.: any first before his August 24, 2021 injury, then "worth a lower FRP" and "not go back up while injured") A player ruled out
# for the season cannot play before it ends, so nothing he does can raise his price until then; the calendar steps meant for men who may play did ($712 -> $918 in one week).
# Players and days: data/faab_value/camp_season_enders.csv (input e_x_year_out: 1 while the season he misses runs, 0.5 from February to the sixth week of the next one).
#   OUT_CEILING   share of any rise taken back while he is on injured reserve or PUP (none under OUT_V[0] $, in full from OUT_V[1] up); his price can still fall
#   OUT_KEEP      floor for a rookie picked in the top 32 (none at 45) who has never played, as a share of his price the day before: the first while he is out, easing to the
#                 second from February to May. A buyer still gets the player he drafted, a year later. It fades over his first OUT_KEEP_GAMES games, when his play takes over
OUT_CEILING, OUT_V = 1.0, (60.0, 150.0)
OUT_KEEP, OUT_KEEP_PICK, OUT_KEEP_GAMES = (0.85, 0.68), (45.0, 32.0), 4.0


# IR_ENTRY (nineteenth round, Oliver 2026-12-26: "the big drop while injured that's worth looking into") the cut for a player ruled Out or who left hurt is often deeper than the one
#          for injured reserve, so prices jumped up the day he was placed on it: Kyler Murray $900 -> $1,430 (November 2025), Jaxson Dart $581 -> $1,066 (October 2026), Brandon
#          Aiyuk $151 -> $302 (October 2024). In season such a rise is let in over IR_ENTRY days, for a price over the first $ of IR_ENTRY_V (in full from the second: cheaper loses
#          the calls on Terry McLaurin and Jalen McMillan). When the injury is new (a week; none of it after three) he may go back to IR_ENTRY_WELL of his best price in the two
#          weeks before it: the first days after he left the game were the overreaction (Joe Burrow, September 2025; without it c44 goes on his one trade)
IR_ENTRY, IR_ENTRY_V, IR_ENTRY_WELL = 90.0, (60.0, 160.0), 0.9


# CALM      (twentieth round, Oliver 2026-12-27: "start working on these no news jumps", then "a low % ability to move without news until the next news, so in a full week without
#           news, it's not changing 1.5-6% every day") from kickoff to the end of the season a price with no news behind it stays within CALM_TOTAL of where the last news left it,
#           however many days pass, for a price over the first $ of CALM_V (in full from the second). News is a game of his or his team's, his injury tag, his place on a depth chart,
#           his team, his contract, a suspension, a rookie drafted at his position, or a teammate who left, arrived or was hurt. The news has CALM_FREE days to work through the other
#           stages; then the price is held. A depth chart that merely appears at kickoff is not news. It reads the player's previous prices, so it needs rows ten days apart or less
CALM_TOTAL, CALM_V, CALM_FREE = 0.03, (15.0, 45.0), 4
CALM_OUT, CALM_OUT_V = 0.011, (10.0, 30.0)      # after the season's numbers roll over in late January the limit widens by this much a day, so a price that was held does not catch up in one night. Not for rookies (c54), nor for a price under the first $ (c32)
CALM_TAG = True         # the injury tags end for everyone in the middle of February: a tag that goes away then is no news (Matthew Stafford February 21, 2023, $60 to $89)
CALM_TICK = True        # a year coming off a contract each March is on the calendar, not news, while years are left (Matthew Stafford March 2023, $91 to $69)
CALM_TICK_LEFT = -1.0   # (forty-ninth round) down to this many years: a contract that runs out on March 1 has been known for a year (Darrel Williams, March 1, 2022, $21 to $58); being without a team counts by itself (CALM_JOBLESS)
CALM_OUT_END = 200      # ... until this day of the year. It used to stop on March 20 and a price still held fell at once (Rachaad White 2024, $796 to $535 in a week). At 1% or 1.2% a day c100 was lost by .00004 then; 1.1% keeps everything now, .75% too, but with more nights of 20% when it lets go
CALM_OUT_FADE = 28.0   # (fifty-second round) and then it lets go over this many days, not in one night: Leonard Fournette, July 18 to 25, 2023, $57 to $70 with no team and no news
# CALM_AWAY    a man with a team who is away from it for the season (banned) has no games to be judged by, so his price keeps within the season's no-news limit too (Calvin Ridley, October 4 and 11, 2022,
#              $1,000 to $1,365 and $1,021 to $1,434)
# CALM_JOBLESS_DAYS  the kickoff-week hold of a man without a team runs out over this many days, not at once: nobody signs him, week by week (Antonio Brown, September 16, 2020, $442 to $12 overnight)
CALM_AWAY, CALM_JOBLESS_DAYS = True, 35.0
CALM_SETTLE_V = (60.0, 140.0)
CALM_SETTLE_ON = True   # ... except further the way the news took him: a big rise or fall is spread over some days by other rules (Romeo Doubs, October 3 to 6, 2023, $404 to $683, was stopped at $440)
CALM_SETTLE = 0.08     # (fifty-third round) and in the days right after news, while the inputs still come in, by at most this
CALM_JOBLESS = 14.0     # after the season a man without a team keeps no held price: the limit on his falls is let go over this many days without one. Being cut, and staying unsigned, is
                        # news every week (Joe Mixon April 2026, $39 where Oliver called $10 to $25; Dalvin Cook July 2023, $468 where he said $225 to $350). 0 = off
CALM_JOBLESS_UP = True  # the days a man goes without a team do not widen the limit on his rises: nobody signing him is no reason to pay more (Carson Wentz, March 7 to April 11, 2023, $26 to $45)
CALM_ROOK = (500.0, 1000.0)      # (forty-eighth round) the late-winter limit holds a rookie too from the second $ (none of it at the first): Jerry Jeudy, January 29, 2021, $1,054 to $795 with no news. Not a cheaper one: his price is put right when the
                         # season's numbers roll over (Tee Higgins and Brock Purdy, two of Oliver's calls; c54). None = no rookie
CALM_WAY = True          # (forty-ninth round) see calm: Rashid Shaheed, March 14 to 18, 2025, $76 to $37 when a teammate left; Amari Cooper, May 13, 2024, $130 to $101
CALM_SHIFT = True        # after the season such a change moves the price by what it is worth that day and no more: it does not let go of all the price had been held back by (Rashid Shaheed, April 1, 2025, $55 to $15)
CALM_START = "2020-09-09"      # the first priced day (the 2020 startup draft, the night before kickoff) is no news: half of the summer cut lifted overnight and 77 of the 174 players
                        # over $20 rose more than 20% (Gus Edwards $41 to $60, Oliver: "clearly wrong"). On kickoff day in 2021 to 2023 it is two at most.
                        # Until his first game (or other news) a price stays within CALM_TOTAL of that day's, at any price
CALM_KICK = 0.13       # the same between kickoff night and his own team's first game
CALM_NEWS = dict(e_x_dc_rank=0.0, e_x_dc_team=0.0, e_x_contract_left=0.0, e_x_unsigned=0.0, e_x_new_team=0.0, e_x_moved_off=0.0, e_x_moved_cur=0.0, e_x_suspended=0.0, e_x_draft_comp=0.0,
                 e_x_rookie_qb_pick=0.0, e_x_year_out=0.0, e_x_career_over=0.0, e_x_camp_ir=0.0, e_x_case=0.0, e_x_offfield=0.0, e_x_lead_out=0.0, e_x_qb_ahead=0.0, e_x_post_ir=0.0, e_x_vacated=0.02)     # change that counts


def calm(V, R):
    """a price stays within CALM_TOTAL of where the last news left it (see CALM); touches that open up on his team are news for a rise only, touches that close for a fall only (CALM_WAY)"""
    V = np.asarray(V, dtype=float)
    if not CALM_WAY or not CALM_TOTAL or "e_x_vacated" not in R or "sid" not in R or "date" not in R: return _calm(V, R)
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); same = np.r_[False, sid[o][1:] == sid[o][:-1]]
    x = np.asarray(col(R, "e_x_vacated"), float)[o]; way = np.where(same, np.nan_to_num(np.r_[0.0, x[1:] - x[:-1]]), 0.0); way = np.where(np.abs(way) > CALM_NEWS["e_x_vacated"] + 1e-9, np.sign(way), 0.0)
    if not way.any(): return _calm(V, R)
    held = np.log(np.maximum(np.nan_to_num(_calm(V, R, np.zeros(len(V), bool)), nan=1.0), .5))[o]; raw = np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5))[o]      # where he would stand without that news
    ok = np.empty(len(V), bool); ok[o] = (way != 0) & ((raw - held) * way >= 0); return _calm(V, R, ok)


# BAD_NEWS     (fifty-second round) an injury tag, or a drop on the depth chart, never lifts a price: rules that cut a cold starter or a man who sat stop counting that day, and he climbed (Zack Moss, January 5,
#              2024, first to third, $64 to $77; KJ Hamler, January 5, 2021, to injured reserve, $57 to $72). He stays at most CALM_TOTAL over the price of the day before; the hold is gone after this many days,
#              or at his next game, the end of the tag, a climb on the chart, a new team, or touches opening up. BAD_NEWS_V: $ it starts at and is full from
BAD_NEWS = 42.0
BAD_NEWS_V = (15.0, 45.0)


BAD_NEWS_GAME = 3       # (fifty-third round) bad news within this many days after a game came out of that game: he is held at what he was worth before it (Tyreek Hill, September 29, 2025, knee: $333, then $514 a day later)


def bad_ref(k, ys, dd, who, played):
    """the price bad news on row k holds him at: his highest of the last week, before a game that ended in it"""
    js = [j for j in range(max(k - 7, 0), k) if who[j] == who[k]]; g = [j for j in js + [k] if played[j] and dd[k] - dd[j] < BAD_NEWS_GAME]
    return max(ys[j] for j in (([i for i in js if i < g[0]] if g else []) or js))


def bad_news(V, R):
    """an injury tag or a drop on the depth chart never lifts a price (see BAD_NEWS)"""
    V = np.asarray(V, dtype=float)
    if not BAD_NEWS or any(c not in R for c in ("sid", "date", "injury", "e_x_dc_rank", "e_x_gp_cur", "e_x_team_games_cur", "e_x_lg_n")): return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[o]; back = lambda x: np.r_[x[:1], x[:-1]]
    dd = d[o]; same = np.r_[False, sid[o][1:] == sid[o][:-1]] & (np.r_[99, np.diff(dd)] <= 4); hurt = np.isin(R.injury.fillna("").astype(str).values[o], ("Out", "Doubtful", "IR", "PUP")); dc, gp, tg = z("e_x_dc_rank", -1.0), z("e_x_gp_cur"), z("e_x_team_games_cur")
    low = (dc > back(dc)) & (back(dc) > 0); bad = same & (tg >= 1) & (tg <= 18) & ((hurt & ~back(hurt)) | low)
    off = ~same | (back(hurt) & ~hurt & (tg >= 1)) | ((dc < back(dc)) & (dc > 0)) | (z("e_x_lg_n") > back(z("e_x_lg_n"))) & (z("e_x_lg_pts") > 0)
    for c in ("e_x_dc_team", "e_x_vacated", "e_x_contract_left", "e_x_unsigned", "e_x_suspended"):
        if c in R: off |= np.abs(z(c, -9.0) - back(z(c, -9.0))) > CALM_NEWS.get(c, 0.0) + 1e-9
    who = sid[o].tolist(); played = (same & (z("e_x_lg_n") > back(z("e_x_lg_n")))).tolist()
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5))[o]; ys = v.tolist(); a, b = (float(np.log(q)) for q in BAD_NEWS_V); at, day = None, 0
    for k in range(len(ys)):
        if off[k]: at = None
        elif bad[k]: at, day = bad_ref(k, ys, dd, who, played) if at is None else at, dd[k]
        if at is None: continue
        if hurt[k]: day = dd[k]                              # held while he is out, then it fades
        w = min(max((max(at, ys[k]) - a) / (b - a), 0.0), 1.0) * max(1 - (dd[k] - day) / BAD_NEWS, 0.0)
        if w <= 0: at = None
        elif ys[k] > at + CALM_TOTAL: ys[k] -= w * (ys[k] - at - CALM_TOTAL)
    y = np.empty(len(V)); y[o] = ys; vo = np.empty(len(V)); vo[o] = v
    return np.where(np.isnan(V) | (np.abs(y - vo) < 1e-12), V, np.exp(y))


# GONE_V       (fifty-third round) $ at most for a man who has retired or left the game (data/faab_value/offfield_events.csv), all year: the cut for that came only in season, on the day the first week's numbers did
#              (Tom Brady, retired February 1, 2023, still $168 on September 12). Over GONE_DAYS (log), because some come back (two teams picked Tom Brady up on January 29, 2022, the day of his first retirement, which lasted six weeks)
GONE_V, GONE_DAYS = 4.0, 45.0


def gone(V, R):
    """a man who has retired is worth next to nothing, whatever the month (see GONE_V)"""
    V = np.asarray(V, dtype=float)
    if not GONE_V or "e_x_retired" not in R or "sid" not in R or "date" not in R: return V
    on = np.nan_to_num(np.asarray(col(R, "e_x_retired"), float)) > 0
    if not on.any(): return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd, f = sid[o], d[o], on[o]; since = np.full(len(o), -1.0); day = None
    for k in np.flatnonzero(f).tolist():
        if k == 0 or not f[k - 1] or ss[k - 1] != ss[k]: day = dd[k]
        since[k] = dd[k] - day
    t = np.empty(len(V)); t[o] = np.where(since >= 0, np.minimum(since / GONE_DAYS, 1.0), 0.0); x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5)); lo = np.minimum(x, np.log(GONE_V))
    return np.where(np.isnan(V) | (t <= 0) | (V <= GONE_V), V, np.exp(x + t * (lo - x)))


# GOOD_KEEP    (fifty-second round) a price does not fall in the days after a good game until there is other news: at most CALM_TOTAL, for this share of the fall. The game counts the night it is played and his season's
#              numbers follow a day or two later, and the two did not agree (J.D. McKissic, September 17 to 22, 2021, 20.3 points: $44, $31, $12, $10; Kirk Cousins, December 7 to 8, 2020, $562 to $363)
# GOOD_PTS     points in that game from which it counts in full (none at the first), if they are also above his average: by position, quarterbacks score more
GOOD_KEEP = 0.5
GOOD_PTS = {"QB": (15.0, 20.0), "RB": (10.0, 15.0), "WR": (10.0, 15.0), "TE": (8.0, 13.0)}
GOOD_OVER = 3.0        # and points above his average (this season's, else last season's) for all of it
GOOD_V = (15.0, 45.0)
# GAME_DAY     and on the day of the game itself the price moves the way the game went: up only after more points than his average, down only after fewer (all of it GOOD_OVER points off). Every limit lets go that
#              day because there is news, so a held price went where it had been held back from and returned when the season's numbers came (James Conner, October 11 to 13, 2020, 15.3 points on an average of 16.2: $1,503, $2,418, $1,825)
GAME_DAY = 1.0
GAME_DAY_V = (60.0, 140.0)


def good_keep(V, R):
    """a price does not fall in the days after a good game without other news (see GOOD_KEEP)"""
    V = np.asarray(V, dtype=float)
    if not (GOOD_KEEP or GAME_DAY) or any(c not in R for c in ("sid", "date", "pos", "injury", "e_x_lg_n", "e_x_lg_pts", "e_x_lg_avg", "e_x_ppg_l0", "e_x_team_games_cur")): return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); z = lambda c: np.asarray(col(R, c), float)[o]
    same = np.r_[False, sid[o][1:] == sid[o][:-1]] & (np.r_[99, np.diff(d[o])] <= 2); n = np.nan_to_num(z("e_x_lg_n")); played = same & np.r_[False, n[1:] > n[:-1]]; pts, av = np.nan_to_num(z("e_x_lg_pts")), z("e_x_lg_avg"); av = np.where(np.isnan(av), np.nan_to_num(z("e_x_ppg_l0")), av)
    lo, hi = (np.array([GOOD_PTS.get(p, (15.0, 20.0))[i] for p in R.pos.values[o]]) for i in (0, 1)); good = np.clip((pts - lo) / (hi - lo), 0, 1) * np.clip((pts - av) / GOOD_OVER, 0, 1)
    inj = R.injury.fillna("").astype(str).values[o]; news = ~same | np.r_[True, inj[1:] != inj[:-1]] | (np.nan_to_num(z("e_x_team_games_cur")) < 1)
    for c, q in CALM_NEWS.items():
        if c in R: x = z(c); news |= np.r_[True, np.abs(x[1:] - x[:-1]) > q + 1e-9]
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5))[o]; ys = v.tolist(); a, b = (float(np.log(q)) for q in GOOD_V); at, g = None, 0.0
    gp = np.nan_to_num(z("e_x_gp_cur")) if "e_x_gp_cur" in R else np.zeros(len(n)); early = ~np.r_[True, gp[1:] != gp[:-1]]      # his season's numbers are not in yet: after a Monday game both come at once, and then nothing is missing
    over = np.clip((pts - av) / GOOD_OVER, -1, 1).tolist(); a_, b_ = (float(np.log(q)) for q in GAME_DAY_V)
    for k in range(len(ys)):
        if played[k]:
            if GAME_DAY and early[k] and not news[k]:
                was, x = ys[k - 1], ys[k]; w = GAME_DAY * min(max((max(was, x) - a_) / (b_ - a_), 0.0), 1.0); free = max(over[k], 0.0) if x > was else max(-over[k], 0.0)
                ys[k] -= w * (1 - free) * float(np.sign(x - was)) * max(abs(x - was) - CALM_TOTAL, 0.0)
            at, g = ys[k], float(good[k]) * GOOD_KEEP
        elif news[k]: at = None
        elif at is not None and g > 0 and ys[k] < at - CALM_TOTAL: ys[k] += g * min(max((at - a) / (b - a), 0.0), 1.0) * (at - CALM_TOTAL - ys[k])
    y = np.empty(len(V)); y[o] = ys; vo = np.empty(len(V)); vo[o] = v
    return np.where(np.isnan(V) | (np.abs(y - vo) < 1e-12), V, np.exp(y))


def _calm(V, R, vacated_news=None):
    """a price stays within CALM_TOTAL of where the last news left it until there is more (see CALM)"""
    V = np.asarray(V, dtype=float)
    if not CALM_TOTAL or "sid" not in R or "date" not in R or "injury" not in R or "e_x_team_games_cur" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss, dd = sid[o], d[o]
    gap = np.r_[99, np.diff(dd)]; run = np.r_[False, ss[1:] == ss[:-1]] & (gap <= 10) & (gap > 0); inj = R.injury.fillna("").astype(str).values[o]; tag = np.r_[True, inj[1:] != inj[:-1]]
    if CALM_TAG: tag &= ~((inj == "") & (pd.to_datetime(R.date).dt.month.values[o] == 2))
    news = ~run | tag; away_, way_ = np.zeros(len(dd), bool), np.zeros(len(dd))
    for c in ("e_x_gp_cur", "e_x_team_games_cur", "e_x_lg_n"):
        if c in R: x = np.nan_to_num(np.asarray(col(R, c), float))[o]; news |= np.r_[True, x[1:] > x[:-1]]
    for c, n in CALM_NEWS.items():
        if c in R: x = np.asarray(col(R, c), float)[o]; new_ = np.r_[True, np.abs(x[1:] - x[:-1]) > n + 1e-9]      # an empty side is no change
        else: continue
        if CALM_TICK and c == "e_x_contract_left": new_ &= ~(np.r_[False, x[1:] - x[:-1] == -1] & (x >= CALM_TICK_LEFT) & np.isin(pd.to_datetime(R.date).dt.month.values[o], (2, 3)))
        if CALM_TICK and c == "e_x_rookie_qb_pick": new_ &= ~(np.r_[False, (x[1:] == 0) & (x[:-1] > 0)] & np.isin(pd.to_datetime(R.date).dt.month.values[o], (2, 3)))      # last year's rookie passer is a rookie no more (Darnell Mooney, March 1, 2022)
        if CALM_TICK and c == "e_x_draft_comp": new_ &= ~(np.r_[False, x[1:] < x[:-1]] & np.isin(pd.to_datetime(R.date).dt.month.values[o], (1, 2, 3)) & (np.nan_to_num(np.asarray(col(R, "exp"), float))[o] <= 1))      # for a rookie, nor is last spring's draft pick at his position a new one any more (Jerry Jeudy, January 28, 2021)
        if c == "e_x_vacated" and vacated_news is not None: new_ &= vacated_news[o]
        if c == "e_x_vacated" and CALM_SHIFT:
            doy = pd.to_datetime(R.date).dt.dayofyear.values[o]; winter = (doy >= 10) & (doy <= CALM_OUT_END)
            away_, new_, way_ = new_ & winter, new_ & ~winter, np.sign(np.nan_to_num(np.r_[0.0, x[1:] - x[:-1]]))
        news |= new_
    seen = np.maximum.accumulate(np.where(news, np.arange(len(dd)), 0)); free = dd - dd[seen] < CALM_FREE; away_ &= ~news
    day1 = np.zeros(len(dd), dtype=bool)
    if CALM_START: day1 = ~run[seen] & (dd[seen] == np.datetime64(CALM_START, "D").astype(np.int64)); free &= ~day1       # the first day we price anyone is not news about him
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))[o]; xs, ys = x.tolist(), x.tolist(); a, b = (float(np.log(q)) for q in CALM_V)
    tg = np.nan_to_num(np.asarray(col(R, "e_x_team_games_cur"), float))[o]; on = (tg >= 1) & (tg <= 18)
    ko = np.array([pd.Timestamp(v).to_datetime64().astype("datetime64[D]").astype(np.int64) for v in sorted(_kickoffs().values())]); i = np.searchsorted(ko, dd, side="right") - 1
    first = (tg < 1) & (i >= 0) & (dd - ko[np.maximum(i, 0)] < 6)
    since = np.where(i >= 0, dd - ko[np.maximum(i, 0)], 999); none_ = np.nan_to_num(np.asarray(col(R, "e_x_free_agent"), float))[o] > 0 if "e_x_free_agent" in R else np.zeros(len(dd), bool)
    away = bool(CALM_AWAY) & (tg < 1) & ~none_ & (since >= 6) & (since < 120); wait = np.zeros(len(dd), bool) if not CALM_JOBLESS_DAYS else (tg < 1) & none_ & (since >= 0) & (since < CALM_JOBLESS_DAYS)
    fade = np.where(wait, since / max(CALM_JOBLESS_DAYS, 1.0), 0.0).tolist(); doy = pd.to_datetime(R.date).dt.dayofyear.values[o]; late = bool(CALM_OUT) & (tg < 1) & (doy >= 10) & (doy <= CALM_OUT_END + CALM_OUT_FADE); go = np.where(late, np.clip((doy - CALM_OUT_END) / max(CALM_OUT_FADE, 1.0), 0.0, 1.0), 0.0).tolist(); rook = late & (np.nan_to_num(np.asarray(col(R, "exp"), float))[o] <= 1); late &= ~rook | bool(CALM_ROOK); rook = rook.tolist(); r0, r1 = (float(np.log(q)) for q in (CALM_ROOK or (1.0, 2.0))); c, e = (float(np.log(q)) for q in CALM_OUT_V); held = run & (~free | (bool(CALM_SETTLE) & on & (dd > dd[seen]))) & (on | first | late | away | wait); goes, at, out_ = 0.0, 0.0, 0      # first: kickoff night to his own team's first game
    lim = np.where(free & on & bool(CALM_SETTLE), CALM_SETTLE, np.where(on | day1 | away, CALM_TOTAL, CALM_KICK)).tolist(); fr = (free & on).tolist(); s0, s1 = (float(np.log(q)) for q in CALM_SETTLE_V)
    jobless = np.zeros(len(dd))
    if CALM_JOBLESS and "e_x_free_agent" in R and "e_x_free_days" in R:
        jobless = (np.nan_to_num(np.asarray(col(R, "e_x_free_agent"), float)) * np.clip(np.nan_to_num(np.asarray(col(R, "e_x_free_days"), float)) / CALM_JOBLESS, 0, 1))[o]
    jobless = np.where(late, jobless, 0.0).tolist(); idle = np.zeros(len(dd))
    if CALM_JOBLESS_UP and "e_x_free_agent" in R and "e_x_free_days" in R: idle = (np.nan_to_num(np.asarray(col(R, "e_x_free_agent"), float)) * np.nan_to_num(np.asarray(col(R, "e_x_free_days"), float)))[o]
    idle = idle.tolist()
    dx = np.r_[0.0, x[1:] - x[:-1]]; shift = np.where(away_, np.where(way_ > 0, np.maximum(dx, 0), np.minimum(dx, 0)), 0.0).tolist()
    for k in np.flatnonzero(held).tolist():
        if news[k - 1] and run[k - 1] and k > 1: goes = float(np.sign(round((ys[k - 1] - ys[k - 2]) / 0.02 / 2)))      # which way the news took him (none under 2%)
        elif not run[k] or news[k - 1]: goes = 0.0
        if not held[k - 1] or news[k - 1] or (fr[k - 1] and not fr[k]): at = ys[k - 1]                                                       # where the news left him
        at += shift[k]
        if late[k] and not (held[k - 1] and late[k - 1]): out_ = dd[k - 1]                       # the season's last day
        m = lim[k] if not late[k] else CALM_TOTAL + CALM_OUT * (dd[k] - out_)
        lo, hi = (c, e) if late[k] else (s0, s1) if fr[k] else (a, b)
        up = m if not late[k] else CALM_TOTAL + CALM_OUT * max(dd[k] - out_ - idle[k], 0.0)
        dn = m
        if fr[k] and CALM_SETTLE_ON: up, dn = 99.0 if goes > 0 else up, 99.0 if goes < 0 else dn      # a move other rules spread over some days goes on
        if xs[k] > at + up or xs[k] < at - dn: w = (1.0 if day1[k] else min(max((max(at, xs[k]) - lo) / (hi - lo), 0.0), 1.0)) * (min(max((at - r0) / (r1 - r0), 0.0), 1.0) if rook[k] else 1.0) * (1 - jobless[k] * (xs[k] < at)) * (1 - go[k]) * (1 - fade[k]); ys[k] = (1 - w) * xs[k] + w * min(max(xs[k], at - dn), at + up)
        if fr[k] and CALM_SETTLE_ON and goes * (ys[k] - at) > 0: at = ys[k]
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (np.abs(y - np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5))) < 1e-12), V, np.exp(y))


# LEFT_FALL    (thirty-sixth round, 2026-12-28) a receiver who left his last game hurt loses at most this share of his price of the day before: the few snaps say nothing about his play, and receivers are
#              back soon (Amon-Ra St. Brown, October 25, 2022, $1,599 to $1,356). The hold ends over LEFT_DAYS days, or when a tag takes over. To age 26 (LEFT_AGE; none at 28)
# LEFT_RB      a back who left one loses at least this share that day: of the sixteen worth $1,000 or more who did since 2020, twelve were out within two weeks. Not in the last two weeks, when starters rest
# LEFT_STAR    and a proven young back (a top-6 season in four years, none at 12th; to age 26; 17 points a game last season) then stays there while he is out: in full for three missed games, gone after
#              nine (Austin Ekeler, October 2020, Oliver: "about 1,750 through the injury")
# LEFT_V, LEFT_RB_V  $ the day before from which all of it counts (none at the first), receivers and backs: a cheaper back has already lost it through his average (Travis Etienne Jr., November 28, 2022)
LEFT_DAYS = 28.0
LEFT_FALL, LEFT_RB, LEFT_STAR, LEFT_V, LEFT_RB_V, LEFT_AGE = 0.05, 0.28, 1.0, (400.0, 800.0), (1000.0, 1800.0), (28.0, 26.0)


def left_game(V, R):
    """a game a receiver left hurt says nothing about his play; a back who left one is about to miss some (see LEFT_FALL)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "injury" not in R: return V
    hurt = left_hurt(R) * (np.nan_to_num(np.asarray(col(R, "e_x_gp_cur"), float)) > 0); who = R.sid.astype(str).values; mine = np.flatnonzero(np.isin(who, np.unique(who[hurt > 0])))
    if not len(mine): return V
    dd = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64)[mine]; o = np.lexsort((dd, who[mine])); ix = mine[o]; ss, dd, h = who[ix], dd[o], hurt[ix]; pos = R.pos.values[ix]
    young = np.clip((LEFT_AGE[0] - np.nan_to_num(np.asarray(col(R, "age"), float), nan=30.0)[ix]) / (LEFT_AGE[0] - LEFT_AGE[1]), 0, 1); v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); x = v[ix]; y = x.copy(); a, b = np.log(LEFT_V[0]), np.log(LEFT_V[1]); at = None
    q = lambda c, x0, x1, n: np.clip((np.nan_to_num(np.asarray(col(R, c), float), nan=n)[ix] - x0) / (x1 - x0), 0, 1)
    star = LEFT_STAR * (pos == "RB") * q("e_x_best_rank_4y", 12, 6, 99) * q("age", 27, 26, 30) * q("e_x_ppg_l0", 14, 17, 0); away = np.isin(R.injury.fillna("").astype(str).values, ("Out", "Doubtful", "IR"))[ix]; tg = np.nan_to_num(np.asarray(col(R, "e_x_team_games_cur"), float))[ix]
    for k in range(len(ix)):
        if not k or ss[k] != ss[k - 1] or dd[k] - dd[k - 1] > 4 or not (h[k] > 0 or (at is not None and ((star[k] > 0 and (away[k] or dd[k] - day <= 10)) or (pos[k] == "WR" and dd[k] - day <= LEFT_DAYS)))): at = None; continue
        if at is None: at, day, t0, top = y[k - 1], dd[k], tg[k], 0.0
        top = max(top, h[k])
        a_, b_ = np.log(LEFT_RB_V) if pos[k] == "RB" else (a, b); w = min(max((at - a_) / (b_ - a_), 0.0), 1.0)
        if LEFT_FALL is not None and pos[k] == "WR": y[k] += w * top * min(max((LEFT_DAYS - (dd[k] - day)) / (LEFT_DAYS - 7.0), 0.0), 1.0) * young[k] * max(at + np.log(1 - LEFT_FALL) - x[k], 0.0)
        elif LEFT_RB and pos[k] == "RB":
            line = at + np.log(1 - LEFT_RB)
            y[k] = x[k] - w * h[k] * min(max((16.0 - tg[k]) / 2.0, 0.0), 1.0) * max(x[k] - line, 0.0) + w * star[k] * min(max(1.5 - (tg[k] - t0) / 6.0, 0.0), 1.0) * max(line - x[k], 0.0)
    out = v.copy(); out[ix] = y
    return np.where(np.isnan(V) | (np.abs(out - v) < 1e-12), V, np.exp(out))


# OUT_FALL     (2026-12-27, Leonard Fournette October 6, 2020, $948 to $534 overnight, Oliver: "suspect") a quarter of the players worth $250 or more lost 40% or more of their price
#              overnight for one missed game (Garrett Wilson November 2026, $792 to $357, and $621 a week later). Being ruled out now takes at most this
#              share off. Injured reserve is a different matter and has its own rules
# OUT_GAMES    the limit fades over this many further team games missed, as a short absence turns into a long one
# OUT_BACK     it also fades over this many games after he returns: coming back must not cost him more (Kenyan Drake 2020, $336 to $161 the week he returned)
# OUT_RISE     share of a price rise taken back while he is out: missing a game is not good news (Travis Etienne Jr. October 2024, James Cook III 2024). Not for quarterbacks (Baker Mayfield's call)
# OUT_FALL_V   price before the absence over which it all comes in
OUT_STAR = 0.32
OUT_FALL, OUT_GAMES, OUT_BACK, OUT_RISE, OUT_FALL_V = 0.42, 8.0, 3.0, 1.0, (200.0, 400.0)


def out_entry(V, R):
    """a first missed game takes only so much off a price, and never adds to it (see OUT_FALL)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "injury" not in R: return V
    who = R.sid.astype(str).values; gone = np.isin(R.injury.fillna("").astype(str).values, ("Out", "Doubtful")) & (np.nan_to_num(np.asarray(col(R, "e_x_gp_cur"), float)) > 0)
    mine = np.flatnonzero(np.isin(who, np.unique(who[gone])))
    if not len(mine): return V
    dd = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64)[mine]; o = np.lexsort((dd, who[mine])); ix = mine[o]; ss, dd, on = who[ix], dd[o], gone[ix]
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); xs = v[ix].tolist(); ys = list(xs); a, b = (float(np.log(q)) for q in OUT_FALL_V); at = None; qb = (R.pos.values == "QB")[ix]
    gp, tg = (np.nan_to_num(np.asarray(col(R, c), float))[ix] for c in ("e_x_gp_cur", "e_x_team_games_cur")); well = (R.injury.fillna("").astype(str).values == "")[ix]
    q = lambda c, x0, x1, n: np.clip((np.nan_to_num(np.asarray(col(R, c), float), nan=n)[ix] - x0) / (x1 - x0), 0, 1)
    star = OUT_STAR * (R.pos.values == "RB")[ix] * q("e_x_best_rank_4y", 12, 6, 99) * q("age", 27, 26, 30) * q("e_x_ppg_l0", 14, 17, 0)
    for k, y in enumerate(xs):
        run = k > 0 and ss[k] == ss[k - 1] and dd[k] - dd[k - 1] <= 10
        if not run or not (on[k] or (well[k] and OUT_BACK and gp[k] > 0 and tg[k] > 0)): at = None; continue
        if on[k] and not on[k - 1]: at, t0, g0 = ys[k - 1], tg[k], gp[k]      # his price before the first missed game
        if at is None: continue
        w = min(max((at - a) / (b - a), 0.0), 1.0) * min(max(1.0 - (tg[k] - t0) / OUT_GAMES, 0.0), 1.0)      # all of it after the first missed game, then fading out
        if not on[k]: w *= max(1.0 - (gp[k] - g0) / OUT_BACK, 0.0)       # and gone after OUT_BACK games back
        if OUT_FALL: y += w * max(at + float(np.log(1 - OUT_FALL + star[k])) - y, 0.0)
        if OUT_RISE and on[k]: y -= OUT_RISE * (not qb[k]) * w * max(y - at, 0.0)
        ys[k] = y
    out = v.copy(); out[ix] = ys
    return np.where(np.isnan(V) | (np.abs(out - v) < 1e-12), V, np.exp(out))


# MISSED_RISE  (2026-12-30) a game a man sat out hurt is no reason to pay more for him: Chris Godwin Jr. went from $69 to $190 the night after the first game he missed in September 2025 and to $303 by October 1. While he
#              carries a tag (Out, Doubtful, injured reserve, PUP) his price rises by at most this share over his best of the MISSED_SEEN days before the first missed game (DJ Moore, October 2026: two bad games had taken a
#              price down that people never gave up on), unless there is other news about him or his team (CALM_NEWS). What is held comes back over his first MISSED_BACK games played, or at once with a good one (none at MISSED_GOOD[0] points, in full at MISSED_GOOD[1]). Not for
#              quarterbacks, who are priced on the job (see OUT_RISE). From MISSED_V[0] $, in full from MISSED_V[1].
# MISSED_QB    the same for a passer listed behind his team's starter: a game he watched is no news about him (Jake Browning, September 24, 2024: $8 to $122 as his team's third game counted, back to $14 a week later; Carson Wentz,
#              December 20, 2022: $9 to $200 to $13 as Taylor Heinicke's backup). It ends the day he is listed first or plays
MISSED_QB = True
# MISSED_NEW   for one who has not played this season the ceiling is what the tag left him at: no bad games to look past (Jameson Williams, September 13 to 25, 2022, $819 to $982 on the physically-unable list)
MISSED_NEW = True
MISSED_DAYS = 3.0       # (forty-eighth round) while he is out the ceiling follows his price down: what he was worth up to two weeks before is no reason to climb back there (KJ Hamler, October 20, 2020, $17 to $39 on being ruled out; J.D.
                        # McKissic, December 28, 2021, $15 to $34 on injured reserve). 0 = the highest price of MISSED_SEEN days
MISSED_DAYS_V = (60.0, 110.0)      # by that highest price: in full up to the first $, none from the second. A dearer player's dip in the week he is hurt is mostly the inputs coming in one by one, and he does come back (DJ Moore, October 2026; 13)
MISSED_CHART = True      # (forty-eighth round) dropping on the depth chart while he is hurt is no reason to rise (Zack Moss, January 5, 2024, first to third, $62 to $76)
# MISSED_EVE   ... or his price the evening before, when that is lower: the game he missed must not lift him on the day the tag appears either (Chris Godwin Jr., September 9, 2025, $69 to $190 after a week 1 he sat out)
MISSED_EVE = True
# CAMP_HOLD    one put on a reserve list in camp (not a passer or a suspended player) does not climb towards a season he will not start (Jameson Williams, August 30 to September 12, 2022, $805 to $980, then $819 as the tag came)
CAMP_HOLD = True
MISSED_OVER = True       # (fifty-second round) and ends the night the season's numbers roll over: his games fell from 15 to 0 there, which counted the held rise many times over (Tyreek Hill, January 28, 2021, $2,367 to $808 to $2,926)
MISSED_RISE, MISSED_BACK, MISSED_V, MISSED_SEEN, MISSED_GOOD = 0.03, 3.0, (8.0, 20.0), 14, (6.0, 11.0)


def missed_rise(V, R):
    """no price climbs on games the man himself missed (see MISSED_RISE)"""
    V = np.asarray(V, dtype=float)
    if MISSED_RISE is None or any(c not in R for c in ("sid", "date", "injury", "pos", "e_x_team_games_cur", "e_x_gp_cur")): return V
    who = R.sid.astype(str).values; tag = np.isin(R.injury.fillna("").astype(str).values, ("Out", "Doubtful", "IR", "PUP")) & (R.pos.values != "QB")
    if MISSED_QB and "e_x_dc_rank" in R: tag = tag | ((R.pos.values == "QB") & (np.nan_to_num(np.asarray(col(R, "e_x_dc_rank"), float), nan=1.0) >= 2) & (np.nan_to_num(np.asarray(col(R, "e_x_team_games_cur"), float)) > 0))
    mine = np.flatnonzero(np.isin(who, np.unique(who[tag | (CAMP_HOLD & (np.nan_to_num(np.asarray(col(R, "e_x_camp_ir"), float)) > 0))])))
    if not len(mine): return V
    dd = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64)[mine]; o = np.lexsort((dd, who[mine])); ix = mine[o]; ss, dd, on = who[ix], dd[o], tag[ix]; z = lambda c: np.nan_to_num(np.asarray(col(R, c), float))[ix]
    gp, tg = z("e_x_gp_cur"), np.floor(np.nan_to_num(np.asarray(_team_games_or_weeks(R), float)))[ix]; tot = gp * z("e_x_ppg_cur"); other = np.zeros(len(ix), bool)
    for c, n in CALM_NEWS.items():
        if c in R: x = np.asarray(col(R, c), float)[ix]; other |= np.r_[True, (np.abs(x[1:] - x[:-1]) > n + 1e-9) & ~((c == "e_x_camp_ir") & (x[1:] < x[:-1]) & on[1:]) & ~(MISSED_CHART & (c == "e_x_dc_rank") & (x[1:] > x[:-1]) & on[1:])]      # the weekly tag taking over from the camp list is no news
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); xs = v[ix].tolist(); ys = list(xs); a, b = (float(np.log(q)) for q in MISSED_V); at, t0, g0 = None, 0.0, 0.0; m0, m1 = (float(np.log(q)) for q in MISSED_DAYS_V)
    camp = (z("e_x_camp_ir") > 0) & (R.pos.values[ix] != "QB") & (z("e_x_suspended") <= 0) if "e_x_camp_ir" in R else np.zeros(len(ix), bool); low = None; spell = None        # what the tag left him at
    for k in range(1, len(ix)):
        if CAMP_HOLD and camp[k] and ss[k] == ss[k - 1] and tg[k] < 1:                   # out before the season starts: no climb towards it
            if low is None: low = ys[k - 1]
            ys[k] = xs[k] - min(max((max(low, xs[k]) - a) / (b - a), 0.0), 1.0) * max(xs[k] - low - MISSED_RISE, 0.0)
        else: low = None
        if ss[k] != ss[k - 1] or not on[k] or tg[k] < 1: spell = None
        elif spell is None: spell = min(xs[k], ys[k - 1]) if MISSED_EVE and dd[k] - dd[k - 1] <= 1 else xs[k]
        if ss[k] != ss[k - 1] or dd[k] - dd[k - 1] > 1 or tg[k] < 1 or tg[k] < tg[k - 1] or (MISSED_OVER and gp[k] < gp[k - 1]) or other[k]: at = None; continue      # the season's numbers rolled over: none of this counts any more
        if on[k] and gp[k] > gp[k - 1]: at = None                                     # he played, then was hurt: that game counts
        elif on[k] and at is None and (tg[k] > tg[k - 1] or (not on[k - 1] and (k < 3 or gp[k] == gp[max(k - 3, 0)]))): at, g0, t0 = spell if MISSED_NEW and gp[k] <= 0 and spell is not None else max(ys[j] for j in range(max(k - 40, 0), k) if ss[j] == ss[k] and dd[k] - dd[j] <= MISSED_SEEN), gp[k], tot[k]      # or the tag itself, unless he has just played
        if at is None: continue
        if MISSED_DAYS and on[k]:
            now = max((ys[j] for j in range(max(k - 5, 0), k) if ss[j] == ss[k] and dd[k] - dd[j] <= MISSED_DAYS), default=at)
            at -= max(at - now, 0.0) * min(max((m1 - at) / (m1 - m0), 0.0), 1.0)
        good = min(max(((tot[k] - t0) / max(gp[k] - g0, 1.0) - MISSED_GOOD[0]) / (MISSED_GOOD[1] - MISSED_GOOD[0]), 0.0), 1.0)      # points a game since he came back
        w = min(max((max(at, xs[k]) - a) / (b - a), 0.0), 1.0) * max(1.0 - (gp[k] - g0) / (MISSED_BACK + (1.0 - MISSED_BACK) * good), 0.0)
        if w <= 0: at = None; continue
        ys[k] = xs[k] - w * max(xs[k] - at - MISSED_RISE, 0.0)
    out = v.copy(); out[ix] = ys
    return np.where(np.isnan(V) | (np.abs(out - v) < 1e-12), V, np.exp(out))


# QB_KEPT_JOB    (forty-fifth round) the share of his mid-February price a young first-round passer keeps through the offseason while he still has his job: Bryce Young, the first pick of 2023, went from $1,204 in February 2025
#                to $285 in July without a game, a signing or a drafted rival. He falls to it evenly until July 1 (day 182), and it ends over his team's first three games
# QB_KEPT_*      in full / none: picks, seasons played, games and points a game last season (a starter, not a stopgap), yards-and-points value a dropback (Anthony Richardson Sr., -.14, was about to lose his). A passer drafted behind him ends it, a late pick (none of it from 140) hardly
QB_KEPT_JOB, QB_KEPT_PICK, QB_KEPT_EXP, QB_KEPT_G, QB_KEPT_PPG, QB_KEPT_EPA = 0.75, (32.0, 12.0), (4.0, 3.0), (9.0, 12.0), (13.0, 13.9), (-0.12, -0.08)


def qb_kept_job(V, R):
    """a young first-round passer who keeps his job keeps part of his February price (see QB_KEPT_JOB)"""
    V = np.asarray(V, dtype=float); need = ("sid", "date", "pos", "exp", "e_x_draft_pick", "e_x_l0_games", "e_x_ppg_l0", "e_x_l0_epa_db", "e_x_team_games_cur")
    if not QB_KEPT_JOB or any(c not in R for c in need): return V
    mine = np.flatnonzero(R.pos.values == "QB")
    if not len(mine): return V
    when = pd.to_datetime(R.date).iloc[mine]; dd = when.values.astype("datetime64[D]").astype(np.int64); who = R.sid.astype(str).values[mine]; o = np.lexsort((dd, who)); ix = mine[o]; when = when.iloc[o]
    r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[ix]; doy, y = when.dt.dayofyear.values.astype(float), when.dt.year.values
    v = V[ix]; feb = pd.Series(np.where((doy >= 25) & (doy <= 46), v, np.nan)).groupby([who[o], y]).ffill().values           # his last price up to February 15
    here = 1 - np.clip(z("e_x_unsigned") + z("e_x_free_agent") + z("e_x_new_team") + z("e_x_moved_off") + z("e_x_moved_cur"), 0, 1)
    w = r(z("e_x_draft_pick", 300.0), *QB_KEPT_PICK) * r(z("exp", 9.0), *QB_KEPT_EXP) * r(z("e_x_l0_games"), *QB_KEPT_G) * r(z("e_x_ppg_l0"), *QB_KEPT_PPG) * r(z("e_x_l0_epa_db", -1.0), *QB_KEPT_EPA) * here \
        * np.where(z("e_x_rookie_qb_pick") <= 0, 1.0, r(z("e_x_rookie_qb_pick"), 40, 140)) * r(np.fmax(z("e_x_dc_rank", 1.0), 1.0), 2, 1) * r(z("e_x_team_games_cur"), 3, 0) * (doy > 46) * (doy < 310)
    least = np.nan_to_num(feb) * (1 - (1 - QB_KEPT_JOB) * r(doy, 46, 182)); out = V.copy(); out[ix] = np.where(np.isnan(v), v, v + w * np.maximum(least - v, 0.0))
    return out


# PLAYOFF_GAMES  (forty-fifth round) the most a man's NFL playoff games add to his price. Every scoring input stops with the regular season, so Colston Loveland's 23.7 points on January 10, 2026 moved nothing (Oliver
#                2026-12-30: good playoff performances should move players after the fantasy season ends). What counts is his points above his season's average over those games, shared over one game more than he played, so
#                one big game is not the whole story and a poor one after it takes part back
# PLAYOFF_OVER   that number (none, in full). PLAYOFF_V  prices over which it fades out: a star's place is known already
# PLAYOFF_FADE   days after the season's last regular week over which it fades away: new teams, the draft and summer say more by then
# PLAYOFF_AGE    ages (none, in full): one more good game says little about a man of 30 (Mike Evans, January 14, 2025, about a 2.04 to Oliver two days after 22 points). Passers last longer: PLAYOFF_QB years more
PLAYOFF_GAMES, PLAYOFF_OVER, PLAYOFF_V, PLAYOFF_FADE = 0.2, (1.5, 6.5), (3500.0, 1800.0), (235.0, 60.0)
PLAYOFF_AGE, PLAYOFF_QB = (30.5, 27.5), 7.0


# PLAYOFF_POOR   (forty-sixth round) shares of his average (in full, none): a playoff game under it lets nothing rise. A game used to open the limits on moves without news in both directions, so Matthew Stafford went from $260 to $428
#                after 10.2 points against 20.9, and Colston Loveland from $1,410 to $1,801 after 9.6 against 10.5 (January 19, 2026). What came with the game then comes in by PLAYOFF_DAY, or with other news
#                (forty-seventh round) After a better one it may rise by PLAYOFF_GAMES at once, not more (Matthew Stafford, January 26, 2026, $286 to $428 after 28.6 points): PLAYOFF_LIFT
PLAYOFF_POOR, PLAYOFF_LIFT = (0.95, 1.1), True
PLAYOFF_DAY, PLAYOFF_WAIT = 0.002, 130.0      # what came with the game then comes in by this much a day, all of it between half of so many days and all of them
PLAYOFF_ALL = (300.0, 800.0)                 # $ before the game: from the second on any later rise without news is held the same way (Colston Loveland, January 25 to March 3, 2026, $1,410 to $2,539), none at the first: a
                                             # cheap player's price can still be put right when the season's numbers roll over (Brock Purdy, February 2023, $22 to $371)


def last_sunday(year):
    """the last regular-season Sunday (days since 1970) of the seasons that began in `year`: weeks after Labor Day's"""
    sept = pd.to_datetime(pd.Series(year).astype(str) + "-09-01")
    return (sept + pd.to_timedelta((7 - sept.dt.dayofweek) % 7 + 6 + 7 * np.where(np.asarray(year) >= 2021, 17, 16), unit="D")).values.astype("datetime64[D]").astype(np.int64)


def poor_playoffs(V, R):
    """a poor NFL playoff game does not raise a price (see PLAYOFF_POOR)"""
    V = np.asarray(V, dtype=float)
    if not PLAYOFF_POOR or any(c not in R for c in ("sid", "date", "e_x_lg_pts", "e_x_lg_avg", "e_x_lg_n", "e_x_lg_days")): return V
    when = pd.to_datetime(pd.Series(R.date.values)); mine = np.flatnonzero(when.dt.month.values <= 4)
    if not len(mine): return V
    dd = when.values.astype("datetime64[D]").astype(np.int64)[mine]; who = R.sid.astype(str).values[mine]; o = np.lexsort((dd, who)); ix, ss, dd = mine[o], who[o], dd[o]; z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[ix]
    same = np.r_[False, (ss[1:] == ss[:-1]) & (np.diff(dd) <= 10)]; n = z("e_x_lg_n"); new = same & (n > np.r_[n[:1], n[:-1]]) & (dd - z("e_x_lg_days", 99.0) - last_sunday(when.dt.year.values[ix] - 1) >= 4)
    poor = np.clip((PLAYOFF_POOR[1] - z("e_x_lg_pts") / np.maximum(z("e_x_lg_avg"), 1.0)) / (PLAYOFF_POOR[1] - PLAYOFF_POOR[0]), 0, 1); news = ~same
    for c in ("e_x_new_team", "e_x_moved_off", "e_x_unsigned", "e_x_vacated"):
        if c in R: x = z(c); news |= np.abs(x - np.r_[x[:1], x[:-1]]) > CALM_NEWS.get(c, 0.0) + 1e-9
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); xs = v[ix].tolist(); ys = list(xs); at, w, day, off, more = None, 0.0, 0, 0.0, 0.0; a, b = (float(np.log(q)) for q in PLAYOFF_ALL)
    for k in range(len(ix)):
        if news[k]: at = None
        if new[k]: at, w, day, off = (ys[k - 1], 1.0 if PLAYOFF_LIFT else poor[k], dd[k], 0.0) if PLAYOFF_LIFT or poor[k] > 0 else (None, 0.0, 0, 0.0); more = (1 - poor[k]) * float(np.log1p(PLAYOFF_GAMES)) if PLAYOFF_LIFT else 0.0
        if at is None: continue
        if dd[k] - day <= 2: off = max(xs[k] - at - CALM_TOTAL - more, 0.0)                  # only what came with the game: a later rise has its own cause (Brock Purdy, February 4, 2023)
        rest = max(off - PLAYOFF_DAY * (dd[k] - day), min(max((at - a) / (b - a), 0.0), 1.0) * (xs[k] - at - CALM_TOTAL - more - PLAYOFF_DAY * (dd[k] - day)), 0.0)
        ys[k] = max(xs[k] - w * rest * min(max(2 * (1 - (dd[k] - day) / PLAYOFF_WAIT), 0.0), 1.0), min(xs[k], at))
    out = v.copy(); out[ix] = ys
    return np.where(np.isnan(V) | (np.abs(out - v) < 1e-12), V, np.exp(out))


def playoff_games(V, R):
    """a good NFL playoff game raises a price (see PLAYOFF_GAMES)"""
    V = np.asarray(V, dtype=float)
    if not PLAYOFF_GAMES or any(c not in R for c in ("sid", "date", "pos", "age", "e_x_lg_pts", "e_x_lg_avg", "e_x_lg_n", "e_x_lg_days")): return V
    dd = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); who = R.sid.astype(str).values; o = np.lexsort((dd, who)); ss, dd = who[o], dd[o]; z = lambda c: np.asarray(col(R, c), float)[o]
    r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); ago, n = z("e_x_lg_days"), z("e_x_lg_n"); when = pd.to_datetime(pd.Series(R.date.values[o]))
    first = np.r_[True, ss[1:] != ss[:-1]]; new = np.r_[False, (n[1:] > n[:-1])] & ~first
    last = last_sunday(when.dt.year.values - 1)
    part = np.where(when.dt.month.values <= 3, r(dd - np.nan_to_num(ago, nan=99.0) - last, 1, 5), 0.0)      # a game after it
    y = when.dt.year.values; grp = np.cumsum(first | np.r_[False, y[1:] != y[:-1]])
    got = pd.DataFrame(dict(g=grp, s=np.where(new, part * np.nan_to_num(z("e_x_lg_pts") - z("e_x_lg_avg")), 0.0), n=np.where(new, part, 0.0))).groupby("g")[["s", "n"]].cumsum()
    day = when.dt.dayofyear.values - 8.0                                             # days since the last regular week
    w = np.empty(len(o)); w[o] = r(got.s.values / (got.n.values + 1.0), *PLAYOFF_OVER) * r(day, *PLAYOFF_FADE) * r(np.nan_to_num(z("age"), nan=25.0) - PLAYOFF_QB * (R.pos.values[o] == "QB"), *PLAYOFF_AGE)
    return np.where(np.isnan(V) | (w <= 0), V, V * (1 + PLAYOFF_GAMES * w * r(np.nan_to_num(V), *PLAYOFF_V)))


# CONCUSSIONS  (forty-eighth round; Oliver on Chris Olave, October 16, 2024: "Multiple concussions is a big concern for a player") the share taken off for the second separate concussion in three years, and
#              for the third and later ones together. A first one costs nothing here (his injury tag does that). One counts in full for two years, then fades over a year (e_x_conc)
# CONC_GAMES   games played since the last one: in full up to the first number, none from the second. Healthy games are the only thing that settles it, so nothing comes back over a summer
CONCUSSIONS, CONC_GAMES = (0.05, 0.15), (2.0, 12.0)


def concussed(V, R):
    """repeat concussions lower a price until he has played healthy games (see CONCUSSIONS)"""
    V = np.asarray(V, dtype=float)
    if not CONCUSSIONS or "e_x_conc" not in R: return V
    n = np.nan_to_num(np.asarray(col(R, "e_x_conc"), float)); g = np.nan_to_num(np.asarray(col(R, "e_x_conc_games"), float), nan=99.0)
    cut = CONCUSSIONS[0] * np.clip(n - 1, 0, 1) + (CONCUSSIONS[1] - CONCUSSIONS[0]) * np.clip(n - 2, 0, 1)
    return V * (1 - cut * np.clip((CONC_GAMES[1] - g) / (CONC_GAMES[1] - CONC_GAMES[0]), 0, 1))


def ir_entry(V, R):
    """going on injured reserve is not good news: the rise that comes with it is let in over IR_ENTRY days (see IR_ENTRY)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "injury" not in R: return V
    who = R.sid.astype(str).values; ir = R.injury.fillna("").astype(str).values == "IR"; tg = np.nan_to_num(np.asarray(col(R, "e_x_team_games_cur"), float))
    mine = np.flatnonzero(np.isin(who, np.unique(who[ir & (tg > 0)])))
    if not len(mine): return V
    dd = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64)[mine]; o = np.lexsort((dd, who[mine])); ix = mine[o]; ss, dd = who[ix], dd[o]; on = (ir & (tg > 0))[ix]
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); xs = v[ix].tolist(); ys = list(xs); a, b = (float(np.log(q)) for q in IR_ENTRY_V); start = low = None; first = 0; well = float(np.log(max(IR_ENTRY_WELL, 1e-9)))
    hurt = (R.injury.fillna("").astype(str).values != "")[ix]
    for k, y in enumerate(xs):
        run = k > 0 and ss[k] == ss[k - 1] and dd[k] - dd[k - 1] <= 10
        if not run or not on[k]: start = None
        if hurt[k] and not (run and hurt[k - 1]): first = k              # the first day of this stay on the injury report
        if on[k] and run and not on[k - 1]:
            before = [ys[j] for j in range(max(first - 14, 0), first) if ss[j] == ss[k] and dd[first] - dd[j] <= 14]
            fresh = min(max((21 - (dd[k] - dd[first])) / 14.0, 0.0), 1.0)          # out for weeks already: yesterday's price knew it
            start, low = dd[k], ys[k - 1] + fresh * max(max([x + well for x in before], default=ys[k - 1]) - ys[k - 1], 0.0)
        if start is not None:
            w = max(0.0, 1.0 - (dd[k] - start) / IR_ENTRY) * min(max((y - a) / (b - a), 0.0), 1.0)
            ys[k] = y - w * max(y - low, 0.0)
    out = v.copy(); out[ix] = ys
    return np.where(np.isnan(V) | (np.abs(out - v) < 1e-12), V, np.exp(out))


def second_back(R):
    """0 to 1: a second back past his third season who did little the year before (see SPIKE_SECOND)"""
    z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n); f = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1); live = z("e_x_gp_cur") > 0
    before = np.where(live, z("e_x_ppg_l0", 99), z("e_x_ppg_l1", 99)); snaps = np.where(live, z("e_x_cur_off_pct", 1.0), z("e_x_l0_off_pct", 1.0)); years = z("exp") + np.where(live, 0, -1)
    return (R.pos.values == "RB") * f(years, 2, 3) * f(before, 8, 5) * f(snaps, .62, .54) * f(z("e_x_dc_rank", 2), 1, 2)


def third_late(R):
    """0-1: a third-year back nobody drafted early who has only been a spare (see THIRD_LATE)"""
    f = lambda c, nan: np.nan_to_num(np.asarray(col(R, c), float), nan=nan); ramp = lambda x, none, full: np.clip((x - none) / (full - none), 0, 1)
    return (R.pos.values == "RB") * (f("exp", 0) == 2) * ramp(f("e_x_draft_pick", 300.0), *THIRD_LATE_PICK) * ramp(f("e_x_l0_off_pct", 0.0), 0.50, 0.42) * ramp(f("e_x_l0_off_pct", 0.0), 0.20, 0.30) * ramp(f("e_x_ppg_l0", 99.0), 8.0, 6.5) \
        * ramp(f("e_x_best_rank_4y", 120.0), 42.0, 50.0) * ramp(f("e_x_cur_off_pct", 0.0), 0.50, 0.35) * ramp(f("e_x_ppg_cur", 0.0), 10.0, 7.0) * (f("e_x_dc_rank", 9.0) != 1)


def shared_summer(R, raw):
    """0 to 1: how far into the offseason a back who shared his job last season is (see SPIKE_SHARE)"""
    if "date" not in R: return np.zeros(len(R))
    z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n); doy = pd.to_datetime(R.date).dt.dayofyear.values; gp = z("e_x_gp_cur"); f = lambda x, ab: np.clip((x - ab[0]) / (ab[1] - ab[0]), 0, 1)
    when = np.clip((doy - 32) / 120.0, 0, 1) * (1 - np.clip(gp / 3.0, 0, 1)) * np.where(gp > 0, 1 - f(z("e_x_ppg_cur"), (8.0, 13.0)), 1.0)     # good games this season bring the lift back
    return (R.pos.values == "RB") * (z("exp") >= 2) * f(z("e_x_l0_games"), (9.0, 13.0)) * f(z("e_x_l1_games", 17), (4.0, 10.0)) * (z("e_x_moved_off") == 0) * when * f(z("e_x_l0_off_pct", 1.0), SPIKE_SHARE_SNAP) * f(np.nan_to_num(np.asarray(raw, float)), SPIKE_SHARE_V) * f(np.nan_to_num(np.asarray(raw, float)), SPIKE_SHARE_LOW)


def out_hold(V, R):
    """a player ruled out for the season cannot gain value until he is back or the season is over (see OUT_CEILING)"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R or "e_x_year_out" not in R: return V
    who = R.sid.astype(str).values; yo = np.nan_to_num(np.asarray(col(R, "e_x_year_out"), float)); mine = np.flatnonzero(np.isin(who, np.unique(who[yo > 0])))
    if not len(mine): return V
    when = pd.to_datetime(R.date).iloc[mine]; dd = when.values.astype("datetime64[D]").astype(np.int64); o = np.lexsort((dd, who[mine])); ix = mine[o]; ss, dd = who[ix], dd[o]
    z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)[ix]; inj = R.injury.fillna("").astype(str).values[ix] if "injury" in R else np.full(len(ix), ""); doy = when.dt.dayofyear.values[o]
    out = (yo[ix] >= 1) & (np.isin(inj, ("IR", "PUP")) | (z("e_x_camp_ir") > 0)); after = (yo[ix] > 0) & (yo[ix] < 1); gone = z("e_x_unsigned") > 0
    early = np.clip((OUT_KEEP_PICK[0] - z("e_x_draft_pick", 260)) / (OUT_KEEP_PICK[0] - OUT_KEEP_PICK[1]), 0, 1) * np.clip(1 - z("e_x_gp_cur") / OUT_KEEP_GAMES, 0, 1) * (z("e_x_l0_games") == 0) * (z("exp") <= 1)
    v = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); xs = v[ix].tolist(); ys = list(xs); a, b = (float(np.log(q)) for q in OUT_V); was = low = None
    for k, y in enumerate(xs):
        run = k > 0 and ss[k] == ss[k - 1] and dd[k] - dd[k - 1] <= 45 and not gone[k]
        if not run: was = low = None
        if out[k]:
            if low is None: was = ys[k - 1] if run else None; low = y if was is None else was
            if was is not None: y += early[k] * max(was + float(np.log(OUT_KEEP[0])) - y, 0.0)
            ys[k] = y - min(max((low - a) / (b - a), 0.0), 1.0) * OUT_CEILING * max(y - low, 0.0); low = min(low, ys[k])
        elif after[k] and was is not None and OUT_KEEP[1]:
            share = OUT_KEEP[0] + (OUT_KEEP[1] - OUT_KEEP[0]) * min(max((doy[k] - 32) / 90.0, 0.0), 1.0); ys[k] = y + early[k] * max(was + float(np.log(share)) - y, 0.0)
        elif not after[k]: was = low = None
    y = v.copy(); y[ix] = ys
    return np.where(np.isnan(V) | (np.abs(y - v) < 1e-12), V, np.exp(y))


def jump_ramp(V, R, job=None):
    """the extreme part of a cheap player's weekly move is spread over the next days, in season (see JUMP_FREE); job =
    open_job's weights, whose rises are not held back"""
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid)); ss = sid[o]
    tg = np.nan_to_num(col(R, "e_x_team_games_cur"))[o]; on = ((tg >= 1) & (tg <= 17)).tolist()
    gap = np.r_[99, np.diff(d[o])]; gap[np.r_[True, ss[1:] != ss[:-1]]] = 99
    x = np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)); xs = x[o].tolist(); ys = list(xs); top = np.log(JUMP_MAX); level = 0.0
    step = {g: 1 - np.exp(-g / JUMP_DAYS) for g in range(11)}; rise = (JUMP_RISE * (1 - (np.zeros(len(V)) if job is None else job))[o]).tolist()
    for k, g in enumerate(gap.tolist()):
        a = xs[k]
        if g > 10:
            level = a; continue
        move = a - level
        if on[k] and abs(move) > JUMP_FREE:
            f = min(max((top - max(a, level)) / 1.1, 0.0), 1.0) * (rise[k] if move > 0 else JUMP_FALL)
            ys[k] = a - f * (1 - JUMP_THROUGH) * (move - (JUMP_FREE if move > 0 else -JUMP_FREE))
        level += step[g] * move
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (y == x), V, np.exp(y))


# (readiness loop, 2026-12-23; stability 46) Under a few dollars every price is roster filler, and a cent-sized change
# moves a player 10+ rank points. Below TINY_SMOOTH_MAX $ (full at a third of it, on the larger of the two values, log
# scale) rises and drops are spread over TINY_SMOOTH_DAYS. Uses only his earlier rows, at most 31 days back. 0 = off.
TINY_SMOOTH_DAYS = 14.0
TINY_SMOOTH_MAX = 7.8


def tiny_smooth(V, R):
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R: return V
    d = pd.to_datetime(R.date).values.astype("datetime64[D]").astype(np.int64); sid = R.sid.astype(str).values; o = np.lexsort((d, sid))
    x = np.log1p(np.maximum(np.nan_to_num(V), 0)); hi, lo = np.log1p(TINY_SMOOTH_MAX), np.log1p(TINY_SMOOTH_MAX / 3)
    xs, ds, ss = x[o].tolist(), d[o].tolist(), sid[o].tolist(); ys = list(xs)
    for k in range(1, len(xs)):
        g = ds[k] - ds[k - 1]
        if ss[k] == ss[k - 1] and g <= 31 and xs[k] != ys[k - 1]:
            f = min(max((hi - max(xs[k], ys[k - 1])) / (hi - lo), 0.0), 1.0)
            if f > 0:
                a = np.exp(-g / TINY_SMOOTH_DAYS) * f
                ys[k] = a * ys[k - 1] + (1 - a) * xs[k]
    y = np.empty(len(V)); y[o] = ys
    return np.where(np.isnan(V) | (y == x), V, np.expm1(y))


# (readiness loop, 2026-12-23: c103, stability 46) No games are played between the end of the fantasy season and free
# agency, but the stat windows roll over (last season's points per game, games played, role shares), and a mid-priced
# player could lose or gain most of his price overnight: Keon Coleman $402 -> $100 on 2025-01-20, Odell Beckham Jr.
# $602 -> $203 on 2021-01-12. A roll-over is not news, so the league would not reprice him that day. From
# WINTER_SMOOTH_FROM (day of the year: the week after the fantasy championship; full 3 days later) his value moves toward
# the new one with time constant WINTER_SMOOTH_DAYS, up or down, and the smoothing fades out over WINTER_SMOOTH_OUT, when
# free agency brings real news. Full up to a quarter of WINTER_SMOOTH_MAX $, gone at it (log scale). Uses only earlier
# rows of the same winter (at most 31 days back). 0 = off.
WINTER_SMOOTH_DAYS = 30.0
WINTER_SMOOTH_MAX = 500.0
WINTER_SMOOTH_FROM = 7
WINTER_SMOOTH_OUT = (70, 90)


def winter_smooth(V, R):
    V = np.asarray(V, dtype=float)
    if "sid" not in R or "date" not in R: return V
    dt = pd.to_datetime(R.date); ix = np.nonzero(dt.dt.month.values <= 3)[0]
    if not len(ix): return V
    sid = R.sid.astype(str).values; d = dt.values.astype("datetime64[D]").astype(np.int64); doy = dt.dt.dayofyear.values
    o = ix[np.lexsort((d[ix], sid[ix]))]
    v = np.maximum(np.nan_to_num(V[o]), 0); lo, hi = WINTER_SMOOTH_OUT
    f = (np.clip((np.log(WINTER_SMOOTH_MAX) - np.log(np.maximum(v, 1e-3))) / np.log(4), 0, 1)
         * np.clip((doy[o] - WINTER_SMOOTH_FROM) / 3, 0, 1) * np.clip((hi - doy[o]) / (hi - lo), 0, 1))
    xs, ds, ss, fs = np.log1p(v).tolist(), d[o].tolist(), sid[o].tolist(), f.tolist()
    mv = (np.nan_to_num(col(R, "e_x_moved_off")) > 0)[o]; signed = np.r_[False, mv[1:] & ~mv[:-1]].tolist()   # the day a new team is known is news
    ys = list(xs)
    for k in range(1, len(xs)):
        g = ds[k] - ds[k - 1]
        if fs[k] > 0 and ss[k] == ss[k - 1] and g <= 31 and not signed[k]:
            a = np.exp(-g / WINTER_SMOOTH_DAYS) * fs[k]
            ys[k] = a * ys[k - 1] + (1 - a) * xs[k]
    out = V.copy(); out[o] = np.where(np.isnan(V[o]), V[o], np.expm1(ys))
    return out


# (step 2 class D, Oliver 2026-12-13: "Unsigned in season by week 5 is worth very little, even if likely to sign. $4
# seems right as a ceiling.") A player with no NFL team (e_x_unsigned) after kickoff is pulled down to UNSIGNED_CAP $,
# ramping in from kickoff to UNSIGNED_DAYS later (week 5) on a log scale, so there is no step; in-season only (the
# season runs to kickoff + ROLL_AFTER days). A retired / out-of-league player (e_x_career_over) is capped the same way:
# Derek Carr (retired, 2025) sat near $50 on the vet floors. 0 = off.
UNSIGNED_CAP = 4.0
# UNSIGNED_BACK  (fiftieth round, Oliver 2026-12-31: "Agreed higher ceiling for proven backs") $ ceiling for a proven back instead: teams that lose their starter call these men first, and he plays at once
#               (Leonard Fournette, October 18, 2023; Joe Mixon, October 5, 2026). On a log scale between the two for a part of it
# UNSIGNED_BACK_RANK  his best finish at the position in four years: all of it from a top-6 season, none at 12th. He must have led a backfield within three years
# UNSIGNED_BACK_AGE   all of it to the second age, none at the first
# UNSIGNED_BACK_LATE  days after kickoff from which it goes out again, and by which it is gone: every week that passes without a team makes a real job less likely (Leonard Fournette was picked up and dropped the same day, October 18, 2023)
UNSIGNED_BACK, UNSIGNED_BACK_RANK, UNSIGNED_BACK_AGE, UNSIGNED_BACK_LATE = 9.0, (12.0, 6.0), (33.0, 31.0), (21.0, 84.0)
UNSIGNED_DAYS = 28
# (readiness loop, cuts thread, 2026-12-13) the cap on a retired player (e_x_career_over: out of the league after his last
# roster season, from Feb 1) holds in the offseason too, ramping in over UNSIGNED_DAYS from Feb 1: Tom Brady (retired
# Feb 2023) was still worth $210 when the league cut him in July 2023, Rob Gronkowski $118 when cut in September 2022,
# three months after he retired. 0 = in season only. OFF (tested 2026-12-13): it met c16 (dropped players over $100,
# 0.0364 -> 0.0349) but cost the 2-year hindsight metric 16b (0.170 -> 0.169) and column c7: a retired player's value
# two years after a trade falls to the cap (Tyreek Hill, out of the league in 2026, after the 2024-05 trade), and the
# Spearman with the trade's net points drops.
RETIRED_ALL_YEAR = 0
RETIRED_DAYS = 28


def since_kickoff(R):
    """days since the kickoff of the season a day belongs to (from March on the next one's: negative)"""
    from .faab_features import KO
    d = pd.to_datetime(R.date); y = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    return (d.values - pd.to_datetime(pd.Series(y).map(lambda v: KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08")))).values) / np.timedelta64(1, "D")


def unsigned_back(R, days):
    """0-1: a proven back, for the ceiling while he is on no team (see UNSIGNED_BACK)"""
    if not UNSIGNED_BACK or "pos" not in R: return np.zeros(len(R))
    r = lambda c, ab, n: np.clip((np.nan_to_num(np.asarray(col(R, c), float), nan=n) - ab[0]) / (ab[1] - ab[0]), 0, 1)
    w = (R.pos.values == "RB") * r("e_x_best_rank_4y", UNSIGNED_BACK_RANK, 99.0) * r("e_x_starter_3y", (0.0, 1.0), 0.0) * r("age", UNSIGNED_BACK_AGE, 40.0) * (1 - np.clip(np.nan_to_num(col(R, "e_x_career_over")), 0, 1))
    return w * np.clip((UNSIGNED_BACK_LATE[1] - days) / (UNSIGNED_BACK_LATE[1] - UNSIGNED_BACK_LATE[0]), 0, 1)


def unsigned_ceiling(R, days):
    """$ an unsigned player is worth at most in season (UNSIGNED_CAP), more for a proven back (UNSIGNED_BACK)"""
    return UNSIGNED_CAP * (max(UNSIGNED_BACK, UNSIGNED_CAP) / UNSIGNED_CAP) ** unsigned_back(R, days)


def unsigned_cap(V, R):
    V = np.asarray(V, dtype=float)
    u = np.fmax(np.nan_to_num(col(R, "e_x_unsigned")), np.nan_to_num(col(R, "e_x_career_over")))   # retired: out of the league
    if not (u > 0).any(): return V
    d = pd.to_datetime(R.date); days = since_kickoff(R)
    w = np.clip(days / UNSIGNED_DAYS, 0, 1) * (days <= ROLL_AFTER) * np.clip(u, 0, 1)
    if RETIRED_ALL_YEAR:   # a retired / out-of-league player in the offseason too, ramping in over UNSIGNED_DAYS from Feb 1
        fy = np.where(d.dt.month.values >= 2, d.dt.year.values, d.dt.year.values - 1)
        feb = pd.to_datetime(pd.Series(fy).map(lambda v: f"{int(v)}-02-01")).values
        wr = np.clip(((d.values - feb) / np.timedelta64(1, "D")) / RETIRED_DAYS, 0, 1) * np.clip(np.nan_to_num(col(R, "e_x_career_over")), 0, 1)
        w = np.maximum(w, wr)
    cap = np.exp((1 - w) * np.log(np.maximum(V, 0.5)) + w * np.log(unsigned_ceiling(R, days)))
    return np.where(np.isnan(V) | (w <= 0), V, np.minimum(V, cap))


# (readiness push, 2026-12-13; Oliver: "go one by one through each metric and column ... whatever it takes") A last
# multiplicative stage: value x exp(sum of READY[pos:term] * term), every term a ramp or a clipped z-score of a stat the
# rules already read, each with a fixed sign that has a football reason (more production / a better depth-chart spot /
# more draft capital never lowers a value; low output, a deep depth-chart spot or no NFL team never raises it). The
# z-scores and the per-position PPG-to-dollar curves are frozen constants (data/faab_value/ready_consts.json), so the
# same player in any year gets the same adjustment. Strengths come from a sign-constrained search on the readiness
# scoreboard (all calls and the O-Score must held; 2026-12-13: 16/47 + 10/117 -> 19/47 + 16/117, second pass 21/47 +
# 17/117 on the same rule rows). Empty dict = off.
# Reasons: l0_lo / rmax_lo = little output last season / lately; dc3 / nodc = deep on, or off, the depth chart in season;
# unsigned = no NFL team; aug0 = a backup with no game yet in August-September (the cutdown cuts the league makes);
# pg_cheap = a cheap player's value pulled toward what his PPG is worth at his position (frozen curve); cheap (QB, WR
# down, TE up: the bottom of the board), winter (QB, TE up, RB down from January to April), off (RB, TE up in the
# offseason), young / soph QB down, dp_lo (late-round RB down), aug (TE down in August-September), z_l0_vet (veteran TE
# with a good last season up): Oliver 2026-12-13, "All of those have a football reason."
# Step 2 (Oliver's answers to the step-1 class list, 2026-12-13): old (QB 32+ fades, "they age at different rates":
# Matthew Stafford, MVP last season, "prob worth a late second"); rookie_hurt (a rookie RB on IR / PUP / Out: the 10-24
# vote, 3 of 4 teams, put Jonah Coleman about $128); soph_bust (class E: a second-year WR taken after round 2 with
# little year-1 output, the league cuts them). rookie_hurt -0.2 -> -0.25 (2026-12-14, vote metric 34c: the same Jonah Coleman item sat at the 15% edge).
# (Oliver 2026-12-13, Michael Pittman Jr.: the 10-24 vote, 3 of 4 teams, "about $71") paid_move: a WR who switched teams in
# the offseason on a new deal worth PAID_MOVE_CAP of the cap (ramp) is valued on the role he was paid for, fading out over
# his new team's first PAID_MOVE_GAMES games as this season's output takes over
PAID_MOVE_CAP, PAID_MOVE_GAMES = (0.02, 0.05), 14
PAID_MOVE_PPG = (8.0, 12.0)   # the boost fades out as this season's PPR/game rises from 8 to 12: a mover who is producing
# already shows the role (an ungated boost cost the 2-year hindsight metric 16b and column c7)
# (readiness loop, 2026-12-13; star bias #14, target 0.125) soph_lo: a second-year WR drafted after round 1 (ramp over
# picks 24-40) with little rookie-season output (l0_lo); the league moves on from them. dp_lo_unp: a late-drafted QB
# (dp_lo) who has not produced (last-season PPG 16 -> 10 ramps it in; no last season = full), so a proven late pick
# such as Brock Purdy is spared. Together: star bias 0.126 -> 0.122, top-bid waivers (21) held, all calls pass.
# (readiness loop, cuts thread, 2026-12-13; columns c18 / c21 / c24 / c27: does a dropped player's value track what he
# went on to score) pgin: in season, a cheap player's (under $60, full by $15) value pulled toward what his PPG is worth
# at his position on the frozen curve, the same reason as pg_cheap: for a fringe player, what he does on the field now
# is most of his value (his snaps, targets and depth-chart spot predicted the next 17 games of the league's dropped
# players at Spearman 0.37-0.41; the value at the drop, 0.21). Raise or lower, by the same curve. With it RB:pg_cheap
# 0.05 and RB:rmax_lo -0.1 (a cheap RB with no recent output). All calls and every met target held.
# (readiness loop, 2026-12-13; rookie / draft-pick columns c59, c71, c76) Between seasons a young player's (NFL years 2-5)
# last season is the best evidence of the role he will have: zly_pre moves a young RB with the z-score of last season's
# PPG (4+ games; up for a good season, down for a poor one), pgy_pre pulls a young WR's value toward what last season's
# PPG is worth at WR (the frozen per-position curve pg_cheap uses). Both apply in the offseason and fade out over his
# team's first PRE_GAMES games, as this season's output takes over (so in-season values and the calls barely move).
# Rule-row scoreboard: c59, c71, c76 met (16 -> 19 of 117 columns), 23/47 held, nothing lost, all calls and 42b pass.
# (readiness loop, trades group, 2026-12-14; multi-team trades #7) RB:nodc -0.3 -> -0.2: an in-season RB with no
# depth-chart slot was docked too hard (backup RBs keep handcuff value: the league trades them as such), and TE:old
# -0.1: a TE from 28, fully by 32, loses value faster than the rest of the board shows (TE aging). Rule rows on main bb76c3fa:
# #7 0.581 -> 0.577 (met), trade 1 / 9a / 10 margins open (0.2249 -> 0.2239 on 9a), all calls and 42b pass, nothing lost.
PRE_GAMES = 4
# (readiness loop, trades/hindsight thread, 2026-12-15; c40: does a waiver pickup's value change a year later track his
# PPG on the team) WR:l0_lo -0.15: a WR whose last season was poor (PPG 8 -> 3, 2+ games), like QBs and TEs already, is
# worth less, since a poor season is the best single predictor of the next. TE:pgy_pre -0.1: a young TE's (NFL years
# 2-5) offseason value leans less on last season's output, because TEs break out late and early output regresses.
# (The same dock on RBs pushed Malcolm Brown's 2020 startup trade past 2x and cost metric 4.) Rule rows on main
# 1105d297: c40 0.109 -> 0.115 (met), nothing lost, all calls and 42b pass.
# (readiness loop, 2026-12-21; log-scale pick columns) WR:l0_hi_sub -0.066 (new term l0_hi_sub: last season 10 -> 18
# PPG over 2 -> 8 games, fading out from $2,500 to $3,500): a WR off a strong season is worth a little less, since WR
# scoring years regress more than RB years; the top WRs keep their price (the plain version failed the Justin Jefferson
# $3,500 call on 2022-09-27). Meets c78 (vet/startup draft-day value, slot-adjusted, vs career PPG, beats KTC on the
# log scale: .4029 vs .4026). Rule-row scoreboard on main e5fa96fa: 34/43 76/117 -> 34/43 77/117, nothing lost, all
# calls and 42b pass. Edges: c37 .29948 vs .2994, c78 margin .0003.
# (readiness loop, 2026-12-21; Oliver: the 24 slot-adjusted pick columns pass when FAAB beats KTC on a log scale)
# For c52 (rookie draft-day value vs career PPG, slot-adjusted): pre-season rookie RBs a little higher
# (RB:rookie_pre 0.05: rookie backs produce at once, unlike rookie WRs) and rookie TEs higher (TE:rookie_pre 0.15) with
# offseason TEs (TE:off 0.2 -> 0.35): the league's rookie drafts take TEs earlier than FAAB priced them, and summer is
# when TEs are bought. Second-year RBs taken after round 2 whose rookie year failed go down (RB:soph_bust -0.15, the
# RB twin of WR:soph_bust, Oliver's class E); RBs off a good season a little higher (RB:z_l0_sub 0.05, fading out $2,500 -> $3,500 so the top backs stay under the $4,300 top-3 cap; RB:zly_pre 0.2 ->
# 0.25); cheap RBs a little lower (RB:cheap -0.08 -> -0.13); third-year QBs back up a little after the soph discount
# (QB:yr3 0.05); offseason QBs a little lower (QB:off -0.1, weaker reason: summer trades price QBs lower; QB:winter
# keeps its Jan-Apr lift). Found by a call-, vote- and waiver-guarded greedy, checked in the real code. Rule-row
# scoreboard on main (rebuild 50748827917 rows, scoreboard dce5ae15): 34/43 75/117 -> 34/43 76/117 (+c52), nothing
# lost, all calls and 42b pass. c52 margin is thin (.0956 vs KTC .0954).
# (readiness loop, 2026-12-21) WR:rookie_pre -0.1 and WR:aug0 -0.1: a rookie WR before his team has played (fading
# out over its first PRE_GAMES games, new term rookie_pre) and a WR in August-September with no game played this
# season who is third or lower on the depth chart (or off it) are worth a little less. Rookie WRs rarely produce in
# year 1 and camp-depth WRs rarely start, but summer hype prices both in early;
# the in-season rookie price (Omar Cooper Jr.'s 10-24 vote call) is left alone, as a plain WR:rookie version failed it.
# Rule-row scoreboard on main (rebuild 50748827917): 34/43 56/117 -> 34/43 57/117 (+c42, value change 2 years after
# a pickup vs PPG on team: -0.025 -> -0.013), nothing lost, all calls and 42b pass.
# (readiness loop, 2026-12-21) after the trade-price fix (bcf33c18) cost metrics 3 and 10: unproven QBs worth less --
# QB:dp_lo_unp -0.05 -> -0.55 (late-drafted QB whose last season was poor), QB:soph -0.2 -> -0.3, QB:cheap -0.2 -> -0.3,
# new QB:rookie -0.1; TE:pg_cheap 0.15 -> 0.25 (cheap TE pulled toward his PPG). Found by a call-, vote- and
# waiver-aware greedy (24b sits one $0 pickup from its edge; RB:newteam / TE:rookie versions tripped it). Rule-row
# scoreboard on main (rebuild 50654929714): 32/43 55/117 -> 34/43 56/117 (+3, 10, c115), nothing lost, all calls + 42b pass.
# (readiness loop, 2026-12-19) RB:cheap -0.08: a cheap RB (under $60, full by $8) is worth a little less. His value is
# a short-lived handcuff or injury-fill role, and the league's winning waiver bids on these backs sit below his FAAB
# value. With the 12-17 waiver data, metric 18 (winning bids > $0 vs value) read .246, under its .25 target; with this
# change it reads .253. -0.1 drops metric 20 (number of bidders) under .15. Rule-row scoreboard on main (rebuild
# 49871082062 + PR 734): +18, nothing lost, all calls and 42b pass.
# (readiness loop, 2026-12-19) QB:xfp_mid 0.06: a QB whose offense runs through him this season (in-season share of
# his team's expected fantasy points, ramp 12% -> 25%) is worth a little more; fading out from $2,000 to $4,000, where
# the elite QBs' price already rests on their production (the plain version lifts Josh Allen past the $4,300 top-3 cap). Needed after nflverse revised the 2026
# NGS completion-over-expected rows (12-16 refresh): Baker Mayfield's Sept-Oct CPOE fell (0.1 -> -1.8 through week 3),
# his 10-24 value $573 -> $551 and his "just under a first" call failed. 0.08 fails Jordan Love / Matthew Stafford.
# Rule-row scoreboard on main (rebuild 49871082062): all 212 calls pass again, no met target lost.
# (readiness loop, 2026-12-14, with the backup smoothing / cold-starter / waiver-fade change for stability 46; Oliver:
# "keep pushing until you get net gain") strength retune so no met target is lost: QB:pg_cheap 0.1 -> 0.05,
# QB:dp_lo_unp -0.1 -> -0.05, RB:off 0.2 -> 0.15, RB:pg_cheap 0.05 -> 0.1, TE:pg_cheap 0.3 -> 0.25, TE:aug -0.2 -> -0.3.
# Rule-row scoreboard on main (rebuild 49210223554): 27/43 22/117 -> 28/43 24/117 (+46, c23, c31), nothing lost, all
# calls and 42b pass.
# (base refit, 2026-12-22; Oliver: "Refit ... then adjust to get back up/higher") the frozen base was refitted on all
# history to 2026-12-22. Its values sit within about 9% of the old base's, with no pattern by position, but 7 calls and
# 9 targets tipped over. Strength retune that restores them, every rule keeping its reason. READY: QB:ppg_hi -0.07 (a
# passer on a strong scoring season is not priced up twice: Jordan Love "a low first"), QB:pg_young 0.01, QB:cheap
# -0.3 -> -0.08 (the refitted base already prices cheap QBs lower; metric 18), QB:rookie_pre 0.05, TE:soph 0.07 (Tyler
# Warren > Sam LaPorta), WR:newteam 0.04 (DJ Moore), WR:young -0.02, WR:ppg_lo -0.02 (Jordan Addison <= $350),
# WR:winter 0.07 (c37), RB:pg_all 0.04 (c2). params.json: young_boom 0.375 -> 0.2625 (Jalen Coker), avail_young_floor
# 0.5 -> 0.6 (Jalen McMillan), youth_role 0.083 -> 0.075, qb_opening 1.5 -> 1.875 (its bound 1.5 -> 2: young passers with
# no real competition; metrics 16b and 34b). Rule rows of run 51089828705: 29/43 73/117 and 205/212 calls after the bare
# refit -> 34/43 76/117 (c78 short), 212/212 calls.
# c78 (vet / startup draft-day value vs career PPG, slot-adjusted), two preseason rules (new weight `camp`: ramps in over
# July, fades out over the team's first PRE_GAMES games): QB:qb_vet_camp 0.9, a cheap QB with 4+ seasons who scored 14-17+
# PPG last season is worth more going into a season (he starts, and the base prices him on age alone: Tom Brady and
# Aaron Rodgers 2020), fading out from $150 to $400; RB:fade_camp -0.1, a $40-150 back whose expected points per game
# fell 1-3+ from the season before is worth less (Phillip Lindsay, Kerryon Johnson 2020). WR:winter 0.07 -> 0.08 keeps
# c37. 34/43 76/117 -> 34/43 77/117, the same targets as main, all calls. Edges: c37 .3002 / .2994, c78 .4039 / .4026.
# Same day, on the week-15 data refresh (it moved main itself from 34/43 77/117 to 34/43 71/117): WR:winter 0.08 -> 0.1
# (c37) and TE:rookie_pre 0.15 -> 0.2 (c52). Scored on the same rows and outcomes: main 34/43 71/117, this 34/43 74/117.
# (single rules, 2026-12-22) RB:dp_lo -0.12 and QB:pg_cheap 0.05 removed: the league bids more on late-drafted and undrafted
# RBs, and less on cheap QBs, than those terms allowed (c12, winning bid vs value .230 -> .236). Small retunes keep every
# met target and also meet c100: RB:cheap -0.13 -> -0.11, TE:rookie_pre 0.2 -> 0.24, WR:l0_hi_sub -0.066 -> -0.086,
# WR:winter 0.1 -> 0.13, and WR:off 0.03 (WRs hold value through the offseason better than RBs).
# (single rules, 2026-12-22, trades / pickups group) c45: a pickup's value change four years on vs whether he beat his price.
# Five new terms and one retune, each a ramp:
#  - RB:young_camp -0.2: a young (25.5 -> 23) RB already priced high ($600 -> $1,500, fading out by $3,500) before the season
#    (July, out over his team's first PRE_GAMES games). Camp prices assume the workload he has yet to win or keep.
#  - RB:ryoe_hi 0.05: a back gaining more than his blocking gives him this season (rush yards over expected 0.3 -> 1.3).
#  - RB:inj_record -0.05: a back with a recurring injury record (injury rate over 2 years .07 -> .36), in season.
#  - QB:vet_camp -0.1: a cheap QB in year 5+ going into a season is a bridge or a backup; the ones who scored last season
#    keep their raise (qb_vet_camp).
#  - QB:fpoe_lo_cheap -0.17: a cheap QB scoring well under what his chances are worth (1 -> 2.6 points a game) loses the job.
#  - RB:pg_cheap 0.1 -> 0.12: a cheap back is pulled a little more toward what his PPG is worth. (Kept small: c105, Wins added, sits on a
#    rounding edge, .3274 or .3288 against a target of .3285, in local runs of this set.)
# Scored on main b0837d57 with rule rows 51089828705: 34/43 76/117 -> 34/43 77/117 (+c45), nothing lost, all calls and 42b
# pass. No value of $300+ moves more than 18% and the top value is unchanged. The gain is spread over the date the change is
# read on: +.002 to +.008 at every shift from -90 to +90 days. c45's own margin is thin (just over 0.0); 27 goes
# .6507 -> .6561 and 18 .2503 -> .2557.
# (single rules, 2026-12-22, waivers group) RB:fpoe_cheap 0.3: a cheap RB (full under $80, gone by $250) who scores more
# than his chances are worth this season (0 -> 3 points a game over expected, in over his team's first 3 games) earns more
# of them: the league's bids follow it (metric 18, bids above $0 vs value).
# (single rules, 2026-12-22, column c117: does the price paid explain what a pickup produced)
#   WR:yelite_pre 0.14: a receiver under about 27 with two or three top-12 seasons already has his best years left, and
#     the offseason is when years are what is being bought. Out over his team's first PRE_GAMES games. (Ja'Marr Chase was
#     $1,572 in June 2024, under A.J. Brown.) From $300-$900 up, out over $2,800-$4,000.
#   RB:grown_role 0.16: a back whose share of his team's expected points is well over last season's (+3 -> +10 points of
#     share) has won a role his base value has not caught up with. Out over the team's games 4-7, by when it has.
# (Oliver 2026-12-23, his notes on the targets a few rows short; each is a ramp and reads no name)
#   TE:te_share 1.5: a rookie tight end drafted on day 2 or early day 3 who was his college offense (best season's share of its
#     receiving 22% -> 28%), while he is cheap (full under $40, gone by $150), until his team's fourth game. "A mid-round
#     rookie TE boost, or TEs drafted into a specific situation". On all 35 tight ends drafted 33rd-110th in the data, the
#     share with a top-8 or top-12 finish is 11% under a 15% share, 44% at 15-20%, 50% at 20-25%, 75% above. (Trey McBride
#     $16 in 2022, Harold Fannin Jr. $18 in 2025; Michael Mayer is the miss.)
#   RB:aw_r1 0.6: a back who won a national college award and went in the first round or early second is not a mid first
#     (from $100-$300 up, gone by $1,000-$1,300). Najee Harris was $829 at 1.01 in 2021 beside $2,270-$2,490 for the backs
#     taken 1.01 since. "Highly touted/drafted rookies who won awards in college. Consider a boost".
#   RB:bk_boom 0.4: a young backup back (years 2-4, under half the snaps, under contract) who has had a 20 -> 26+ point game
#     when the job was his for a day: A.J. Dillon and Tony Pollard in 2021. Summer only, gone by $300. Small on purpose: of 19
#     such summers 5 went on to 10+ points a game (26%, against 13% of the other backups), and their own PPG already says most of it.
# (2026-12-24) the calendar terms ("off" from June 1, "aug" from August 1) fade in over CAL_RAMP days centred on the date. As steps they moved every tight end +38% on
# June 1 and -44% on August 1, every year.
CAL_RAMP = 30.0
# (2026-12-26, Oliver's price review) "winter" (January to April) was left a step: every January 1 all quarterbacks rose 35% and all backs fell 18%
# overnight, and every May 1 the reverse, with no news behind it. It ramps over this many days around both dates. 0 = the step.
WINTER_RAMP = 40.0
# AUG_GAMES  (Oliver 2026-12-26, Zach Ertz 2020) the late-summer term ended overnight on September 30: every tight end rose 35% on October 1, every year. It now fades out over
#            his team's first games instead, as the season's own numbers take over
AUG_GAMES = 4.0
# OFF_GAMES     the same for the summer term, which ended three days before kickoff: tight ends fell 28% and backs 14% that night, every year. 0 = the step
# OFF_LEAD      (Oliver 2026-12-27) ... and as a step it still moved about 40 of the 120 players worth $100+ by 10% overnight, three days before every kickoff. It now goes out over
#               the OFF_LEAD days before that day. Longer (28 days) loses 4, c48, c73 and c128; over the first games instead (OFF_GAMES) loses 43, c44 and c73
#               ... and over 25 or 45 days for tight ends alone, who still lose up to 15% in that week, loses 4, c48 and c50
OFF_LEAD = 6.0
#               (2026-12-29) the same over 45 days for quarterbacks alone, who rise 7 to 11% in that week, loses c31, c48 and c128
# CHART_BLANK   depth charts are blank before kickoff through 2024, and a blank one was read as "not a starter": every tight end lost a quarter in August and got it back
#               the day after kickoff. A blank chart before the season now reads last season's snaps instead: a starter at 85% (not one at 50%), BLANK_SNAPS
# NODC_HURT     a player on injured reserve leaves the chart, and three weeks later he was cut 18% again for being on none (Christian McCaffrey October 2020, $4,251 -> $3,478)
#               though the injury rules already charge him: the cut is not for a hurt player
OFF_GAMES, CHART_BLANK, NODC_HURT = 0.0, True, False
BLANK_SNAPS = (.85, .5)
BLANK_FROM = 2020       # not in 2020, when there was no preseason to learn the jobs from; and not for quarterbacks, who lose a job between seasons more often than anyone
AUG0_GAMES = 0.0
NODC_HURT_V = (400.0, 800.0)
# NODC_STAR     the same only for one on the physically-unable list, which ends after his team's fourth game, of 26 and under (none at 28) who was a top-2 finisher at his position in the last four seasons (none at 6th): nobody doubts whose job it is when he is back (Jonathan Taylor, $1,434 on
#               October 5, 2023, three days before he came off the list and signed for three more years). For every hurt player it loses c44 and c46 (Saquon Barkley, out for the year, December 2020)
NODC_STAR = 1.0
# (Oliver 2026-12-29, his choice) QB:winter was 0.3: every quarterback rose 9% in January and fell 28% between April 20 and June 1, with no news. Off. Alone it
#   costs c100 through one trade (December 16, 2020, T.J. Hockenson for Kenyan Drake, Cole Kmet and the 2.01 that became Justin Fields); SOPH_PROVEN wins it back
READY: dict = {
    "QB:old": -0.2, "QB:young": -0.2, "QB:soph": -0.3, "QB:l0_lo": -0.2, "QB:cheap": -0.08, "QB:rmax_lo": -0.12, "QB:unsigned": -0.2, "QB:nodc": -0.2, "QB:aug0": -0.1, "QB:winter": 0.0, "QB:dp_lo_unp": -0.55, "QB:rookie": -0.1, "QB:pgin": 0.2, "QB:xfp_mid": 0.06, "QB:off": -0.1, "QB:yr3": 0.05,
    "RB:rookie_hurt": -0.25, "RB:cheap": -0.11, "RB:dc3": -0.2, "RB:off": 0.15, "RB:unsigned": -0.4, "RB:nodc": -0.2, "RB:winter": -0.2, "RB:pgin": 0.3, "RB:pg_cheap": 0.137, "RB:rmax_lo": -0.1, "RB:zly_pre": 0.25, "RB:soph_bust": -0.15, "RB:z_l0_sub": 0.05, "RB:rookie_pre": 0.05,
    "WR:cheap": -0.5, "WR:rmax_lo": -0.4, "WR:soph_bust": -0.3, "WR:paid_move": 0.7, "WR:soph_lo": -0.3, "WR:pgin": 0.1, "WR:pgy_pre": 0.1, "WR:l0_lo": -0.169, "WR:rookie_pre": -0.1, "WR:aug0": -0.1, "WR:l0_hi_sub": -0.086, "WR:off": 0.03,
    "TE:l0_lo": -0.3, "TE:dc3": -0.12, "TE:cheap": 0.2, "TE:off": 0.2, "TE:rmax_lo": -0.2, "TE:unsigned": -0.3, "TE:aug0": -0.2, "TE:pg_cheap": 0.25, "TE:aug": -0.2, "TE:winter": 0.1, "TE:z_l0_vet": 0.12, "TE:old": -0.1, "TE:pgin": 0.1, "WR:old": -0.03, "TE:pgy_pre": -0.1, "TE:rookie_pre": 0.24,
    "QB:ppg_hi": -0.07, "QB:pg_young": 0.01, "TE:soph": 0.07, "WR:newteam": 0.04, "WR:young": -0.02, "RB:pg_all": 0.04, "WR:ppg_lo": -0.02, "QB:rookie_pre": 0.05, "WR:winter": 0.13,
    "QB:qb_vet_camp": 0.9, "RB:fade_camp": -0.1,
    "RB:young_camp": -0.2, "RB:ryoe_hi": 0.05, "RB:inj_record": -0.05, "QB:vet_camp": -0.1, "QB:fpoe_lo_cheap": -0.17,
    "RB:fpoe_cheap": 0.3,
    "WR:yelite_pre": 0.14, "RB:grown_role": 0.16,
    "TE:te_share": 1.5, "RB:aw_r1": 0.6, "RB:bk_boom": 0.4,
}
_RC = None


def _ready_consts():
    global _RC
    if _RC is None:
        _RC = json.loads((DATA / "ready_consts.json").read_text())
    return _RC


def _kickoffs():
    from .faab_features import KO
    return KO


# SOPH_PROVEN  (2026-12-29, Oliver: "Win back the targets") "QB:soph" takes 26% off every quarterback in his second year, because one season says little about who keeps the job. One who has
#              scored like a top starter for most of the second season has answered that, so this share of the cut goes: from SOPH_PROVEN_PPG[0] points a game, in full from [1], as his
#              games go from SOPH_PROVEN_G[0] to [1]. First-round picks only (none from pick SOPH_PROVEN_PICK[1]): their teams have them signed for years. Justin Fields 2022, Justin Herbert 2021,
#              Trevor Lawrence 2022, Drake Maye 2025. 0 = off
SOPH_PROVEN, SOPH_PROVEN_PPG, SOPH_PROVEN_G, SOPH_PROVEN_PICK = 0.5, (16.0, 20.0), (6.0, 11.0), (32.0, 64.0)


# OLD_QB_HOT   share of the age cut taken back from a quarterback of 38 or younger (none at 40) who scores 23.5 a game (none at 20.5) over ten games of this season (none after four): that is
#   a season among the best in the league, not a decline (Aaron Rodgers, December 2020, 24.1 a game in his most valuable player season)
OLD_QB_HOT, OLD_QB_HOT_PPG = 1.0, (20.5, 23.5)


def soph_proven(R):
    """0 to SOPH_PROVEN: the share of the second-year cut a quarterback has earned back (see SOPH_PROVEN)"""
    if not SOPH_PROVEN or "date" not in R: return 0.0
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); d = pd.to_datetime(R.date); tg = np.nan_to_num(col(R, "e_x_team_games_cur"))
    over = (d.dt.month.values == 1) & (tg == 0)                                    # late January: the season has become last season's
    ppg = np.where(over, col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_cur")); g = np.where(over, col(R, "e_x_l0_games"), col(R, "e_x_gp_cur"))
    return SOPH_PROVEN * (R.pos.values == "QB") * r(ppg, *SOPH_PROVEN_PPG) * r(g, *SOPH_PROVEN_G) * r(np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0), *SOPH_PROVEN_PICK[::-1])


def _team_games_or_weeks(R):
    """e_x_team_games_cur, or where it is missing during a season (kickoff to kickoff + ROLL_AFTER days) the weeks
    since kickoff, so a player without this season's weekly data is not read as 'no games played yet'"""
    from . import faab_frame as kp
    tg = np.asarray(col(R, "e_x_team_games_cur"), float)
    d = pd.to_datetime(R.date).values.astype("datetime64[D]")
    ko = np.array(sorted(pd.Timestamp(k).to_datetime64().astype("datetime64[D]") for k in kp.KO.values()))
    i = np.searchsorted(ko, d, side="right") - 1
    days = np.where(i >= 0, (d - ko[np.clip(i, 0, None)]).astype(float), np.inf)
    wk = np.where(days <= ROLL_AFTER, days / 7.0, 0.0)
    return np.where(np.isnan(tg), wk, tg)


# SWITCH_G     (forty-sixth round, Oliver 2026-12-30: "No sharp cutoffs") games over which this season's points a game take over from last season's in the terms below; they used to switch in one go at the third
#              game. None = that switch. A player with only one of the two is read on it (this season's from his third game)
#              SWITCH_V: prices over which that comes in. The cheapest are waiver bodies, and there the league does move on his first three games (metric 26)
SWITCH_G, SWITCH_V = (1.0, 4.0), (25.0, 75.0)


def form_now(R, ins, gp, V):
    """points a game: last season's, handing over to this season's (see SWITCH_G)"""
    cur, l0, gp = col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0"), np.nan_to_num(gp)
    if not SWITCH_G: return np.where(ins & (gp >= 3), cur, l0)
    w = ins * np.clip((gp - SWITCH_G[0]) / (SWITCH_G[1] - SWITCH_G[0]), 0, 1); w = np.where(np.isnan(cur), 0.0, np.where(np.isnan(l0) & ins & (gp >= 3), 1.0, w))
    k = np.clip((np.nan_to_num(np.asarray(V, float)) - SWITCH_V[0]) / (SWITCH_V[1] - SWITCH_V[0]), 0, 1); w = np.where(np.isnan(cur), 0.0, k * w + (1 - k) * (ins & (gp >= 3)))
    return np.where(w <= 0, l0, np.where((w >= 1) | np.isnan(l0) & (w > 0) & (gp >= 3), cur, w * np.nan_to_num(cur) + (1 - w) * l0))


def ready_terms(V, R):
    """{term: array} of the READY stage's inputs for rows R with values V (before the stage)"""
    K = _ready_consts(); n = len(R)
    pos = R.pos.values if "pos" in R else np.full(n, "")
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    age, exp_ = col(R, "age"), col(R, "exp")
    ins = np.nan_to_num(col(R, "e_x_team_games_cur")) >= 1
    dc, dp = col(R, "e_x_dc_rank"), col(R, "e_x_draft_pick")
    gp, l0g = col(R, "e_x_gp_cur"), col(R, "e_x_l0_games")
    mon = pd.to_datetime(R.date).dt.month.values
    lv = np.log(np.maximum(np.asarray(V, float), .5))

    def z(name, x, mask):
        out = np.zeros(n)
        for P, (mu, sd) in K[name].items():
            m = (pos == P) & ~np.isnan(x) & mask
            out[m] = np.clip((x[m] - mu) / sd, -2, 2) / 2
        return out
    zl0 = z("ppg_l0", col(R, "e_x_ppg_l0"), np.nan_to_num(l0g) >= 4)
    zcur = z("ppg_cur", col(R, "e_x_ppg_cur"), np.nan_to_num(gp) >= 3)
    zx = z("xfp", np.where(ins, col(R, "e_x_cur_xfp_share"), col(R, "e_x_l0_xfp_share")), np.ones(n, bool))
    old = np.zeros(n)
    for P, (a, b) in {"QB": (32, 38), "RB": (26, 30), "WR": (28, 32), "TE": (28, 32)}.items():
        m = pos == P; old[m] = r(age[m], a, b)
    old = old * (1 - OLD_QB_HOT * (pos == "QB") * r(age, 40, 38) * r(col(R, "e_x_ppg_cur"), *OLD_QB_HOT_PPG) * r(gp, 4, 10))
    # production-implied dollars: the frozen per-position curve of value against PPG (this season once 3+ games, else last)
    ppg = form_now(R, ins, gp, V)
    ok = ~np.isnan(ppg) & (exp_ >= 1) & (np.asarray(V, float) > 0)
    lp = np.full(n, np.nan); g = np.asarray(K["ppg_curve"]["grid"])
    for P, cv in K["ppg_curve"]["curves"].items():
        m = ok & (pos == P); lp[m] = np.interp(ppg[m], g, cv)
    pg = np.where(ok, np.clip(lp - lv, -3, 3), 0.0)
    aug = np.isin(mon, (8, 9)) * 1.0; offs = np.nan_to_num(col(R, "e_x_offseason"))
    if CAL_RAMP:   # the calendar terms fade in over CAL_RAMP days around June 1 and August 1
        dt_ = pd.to_datetime(R.date); y_ = dt_.dt.year.astype(str); since = lambda md: (dt_ - pd.to_datetime(y_ + md)).dt.days.values
        up_ = lambda md: np.clip(since(md) / CAL_RAMP + .5, 0, 1)
        aug = np.where(np.isin(mon, (7, 8)), up_("-08-01"), aug); offs = np.where(np.isin(mon, (5, 6)) & (np.nan_to_num(gp) == 0), up_("-06-01"), offs)
    if OFF_LEAD:        # out over the weeks before kickoff instead of three days before it
        ko_ = pd.to_datetime(dt_.dt.year.map(lambda v: _kickoffs().get(v))); left = (ko_ - dt_).dt.days.values - 3.0
        offs = np.where((mon >= 7) & (mon <= 9), offs * np.nan_to_num(np.clip(left / OFF_LEAD, 0, 1), nan=1.0), offs)
    if OFF_GAMES: offs = np.where((mon >= 8) & (dt_.dt.dayofyear.values > 240) & (mon <= 11), np.clip(1 - _team_games_or_weeks(R) / OFF_GAMES, 0, 1), offs)
    if AUG_GAMES: aug = np.where((mon >= 9) & (dt_.dt.dayofyear.values > 243), np.clip(1 - _team_games_or_weeks(R) / AUG_GAMES, 0, 1), aug)
    blank = (dt_.dt.year.values <= 2024) * (dt_.dt.dayofyear.values > 240) * np.clip(1 - _team_games_or_weeks(R) / AUG0_GAMES, 0, 1) if AUG0_GAMES else 0.0
    winter = np.isin(mon, (1, 2, 3, 4)) * 1.0
    if WINTER_RAMP:     # in over the days around January 1, out around May 1
        doy_ = dt_.dt.dayofyear.values; jan = np.where(doy_ > 300, doy_ - 366.0, doy_ - 1.0)
        winter = np.clip(jan / WINTER_RAMP + .5, 0, 1) * np.clip(.5 - since("-05-01") / WINTER_RAMP, 0, 1)
        winter = np.where(doy_ > 300, np.clip(jan / WINTER_RAMP + .5, 0, 1), winter)
    # before the season (and fading out over his team's first PRE_GAMES games of it, as this season's output takes over)
    # (a missing team-games count in season falls back to the weeks since kickoff, so the fade can't stall)
    pre = np.clip(1 - _team_games_or_weeks(R) / PRE_GAMES, 0, 1)
    inj_ = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out")) * 1.0 if "injury" in R else np.zeros(n)
    # preseason weight for the 2026-12-22 terms: ramps in over July, fades out over the team's first PRE_GAMES games
    camp = r(pd.to_datetime(R.date).dt.dayofyear.values, 182, 213) * pre
    l0p = col(R, "e_x_ppg_l0")
    summer = r(pd.to_datetime(R.date).dt.dayofyear.values, 121, 152) * pre      # in over May, out over the team's first PRE_GAMES games
    college = np.zeros(n)                     # won one of college football's national awards in his last season
    for k in ("biletnikoff", "doak_walker", "heisman", "mackey", "maxwell", "obrien", "walter_camp"): college = np.fmax(college, np.nan_to_num(col(R, "e_x_aw_" + k)))
    return {
        "te_share": (exp_ == 0) * pre * r(col(R, "e_x_c_max_share"), .22, .28) * r(dp, 24, 40) * (1 - r(dp, 100, 140)) * (1 - r(lv, np.log(40), np.log(150))),
        "aw_r1": (exp_ == 0) * pre * college * r(dp, 48, 30) * r(lv, np.log(100), np.log(300)) * (1 - r(lv, np.log(1000), np.log(1300))),
        "bk_boom": summer * ((exp_ >= 1) & (exp_ <= 3)) * r(age, 26, 24.5) * r(col(R, "e_x_max_2y"), 20, 26) * r(col(R, "e_x_l0_off_pct"), .5, .35)
                   * r(col(R, "e_x_contract_left"), 0, 1) * (1 - r(lv, np.log(150), np.log(300))),
        "old": old, "young": r(age, 25, 21.5), "rookie": (exp_ == 0) * 1.0, "rookie_hurt": (exp_ == 0) * inj_, "paid_move": (np.nan_to_num(col(R, "e_x_new_team")) > 0) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), PAID_MOVE_CAP[0], PAID_MOVE_CAP[1]) * np.clip(1 - np.nan_to_num(col(R, "e_x_team_games_cur")) / PAID_MOVE_GAMES, 0, 1) * (r(np.nan_to_num(col(R, "e_x_ppg_cur"), nan=0), PAID_MOVE_PPG[1], PAID_MOVE_PPG[0]) if PAID_MOVE_PPG else 1.0), "soph_bust": (exp_ == 1) * r(np.nan_to_num(dp, nan=262), 64, 100) * np.fmax(r(col(R, "e_x_ppg_l0"), 8, 3) * r(l0g, 2, 8), 1.0 * (np.nan_to_num(l0g) < 2)), "soph": (exp_ == 1) * (1 - soph_proven(R)), "yr3": (exp_ == 2) * 1.0,
        "ppg_hi": r(col(R, "e_x_ppg_cur"), 10, 18) * r(gp, 1, 4), "ppg_lo": r(col(R, "e_x_ppg_cur"), 10, 4) * r(gp, 1, 4),
        "l0_hi": r(col(R, "e_x_ppg_l0"), 10, 18) * r(l0g, 2, 8), "l0_lo": r(col(R, "e_x_ppg_l0"), 8, 3) * r(l0g, 2, 8),
        "dc1": np.nan_to_num(dc == 1) * 1.0, "dc3": r(dc, 2, 4), "cheap": r(lv, np.log(60), np.log(8)),
        "pricey": r(lv, np.log(400), np.log(2500)), "off": offs,
        "inj": (R.injury.fillna("").astype(str).values != "") * 1.0 if "injury" in R else np.zeros(n),
        "rmax_hi": r(col(R, "e_x_recent_max3"), 15, 26) * ins, "rmax_lo": r(col(R, "e_x_recent_max3"), 12, 5) * ins,
        "dp_hi": r(dp, 64, 5), "dp_lo": r(np.nan_to_num(dp, nan=262), 100, 230), "ctr0": np.nan_to_num(col(R, "e_x_contract_left") <= 0) * 1.0,
        "newteam": np.nan_to_num(col(R, "e_x_new_team")), "all": np.ones(n),
        "z_l0": zl0, "z_l0_sub": zl0 * (1 - r(lv, np.log(2500), np.log(3500))), "l0_hi_sub": r(col(R, "e_x_ppg_l0"), 10, 18) * r(l0g, 2, 8) * (1 - r(lv, np.log(2500), np.log(3500))), "z_cur": zcur, "z_l0_young": zl0 * ((exp_ >= 1) & (exp_ <= 4)), "z_cur_young": zcur * ((exp_ >= 1) & (exp_ <= 4)),
        "z_xfp": zx, "aug": aug, "winter": winter, "z_l0_vet": zl0 * (exp_ >= 5),
        "unsigned": unsigned_now(R), "nodc": ins * np.isnan(dc) * (1 - inj_ * NODC_HURT * r(lv, *np.log(NODC_HURT_V)) - (1 - NODC_HURT) * NODC_STAR * (R.injury.fillna("").astype(str).values == "PUP" if "injury" in R else 0.0) * (np.nan_to_num(col(R, "e_x_gp_cur")) <= 0) * r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99), 6, 2) * r(age, 28, 26)),
        "qb_vet_camp": camp * (1 - np.nan_to_num(col(R, "e_x_career_over"))) * (exp_ >= 4) * r(l0p, 14, 17) * (1 - r(lv, np.log(150), np.log(400))),
        "fade_camp": camp * r(col(R, "e_x_l1_xfp_pg") - col(R, "e_x_l0_xfp_pg"), 1, 3) * r(lv, np.log(20), np.log(40)) * (1 - r(lv, np.log(150), np.log(250))),
        "aug0": aug * ((1 - np.clip(np.nan_to_num(gp) / AUG0_GAMES, 0, 1)) if AUG0_GAMES else (np.nan_to_num(gp) == 0)) * np.fmax(np.where(np.isnan(dc), np.where((pd.to_datetime(R.date).dt.year.values > BLANK_FROM) & (R.pos.values != "QB"), r(np.nan_to_num(col(R, "e_x_l0_off_pct")), *BLANK_SNAPS), 1.0) if CHART_BLANK else 1.0, r(dc, 2, 3)), blank),
        "pg_cheap": pg * r(lv, np.log(400), np.log(100)), "pg_all": pg, "pgin": pg * r(lv, np.log(60), np.log(15)) * ins, "pg_young": pg * ((exp_ >= 1) & (exp_ <= 4)),
        "xfp_hi": r(col(R, "e_x_cur_xfp_share"), .12, .25) * ins,
        "xfp_mid": r(col(R, "e_x_cur_xfp_share"), .12, .25) * ins * (1 - r(lv, np.log(2000), np.log(4000))), "l0xfp_hi": r(col(R, "e_x_l0_xfp_share"), .12, .25),
        "soph_lo": (exp_ == 1) * r(col(R, "e_x_ppg_l0"), 8, 3) * r(l0g, 2, 8) * r(np.nan_to_num(dp, nan=262), 24, 40),
        "young_camp": camp * (exp_ >= 0) * r(age, 25.5, 23) * r(lv, np.log(600), np.log(1500)) * (1 - r(lv, np.log(2500), np.log(3500))),
        "ryoe_hi": ins * r(gp, 1, 4) * r(col(R, "e_x_cur_ryoe"), .3, 1.3) * r(lv, np.log(60), np.log(200)) * (1 - r(lv, np.log(2500), np.log(3500))),
        "inj_record": ins * (exp_ >= 1) * r(col(R, "e_x_inj_rate_2y"), .07, .36) * r(lv, np.log(60), np.log(200)),
        "vet_camp": camp * (exp_ >= 4) * (1 - r(lv, np.log(150), np.log(400))),
        "fpoe_lo_cheap": ins * r(gp, 1, 4) * r(col(R, "e_x_cur_fpoe_pg"), -1, -2.6) * (1 - r(lv, np.log(150), np.log(400))),
        "fpoe_cheap": r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, 3) * r(lv, np.log(250), np.log(80)) * r(col(R, "e_x_cur_fpoe_pg"), 0, 3),
        "dp_lo_unp": r(np.nan_to_num(dp, nan=262), 100, 230) * np.nan_to_num(np.clip((16 - col(R, "e_x_ppg_l0")) / 6, 0, 1), nan=1.0),
        "zly_pre": zl0 * ((exp_ >= 1) & (exp_ <= 4)) * pre, "rookie_pre": (exp_ == 0) * pre, "pgy_pre": pg * ((exp_ >= 1) & (exp_ <= 4)) * pre,
        "yelite_pre": r(age, 27.5, 25.5) * r(col(R, "e_x_top12_6y"), 1, 3) * pre * r(V, 300, 900) * (1 - r(V, 2800, 4000)),
        "grown_role": r(col(R, "e_x_cur_xfp_share"), .12, .25) * ins * (1 - r(lv, np.log(2000), np.log(4000))) * r(np.nan_to_num(col(R, "e_x_cur_xfp_share")) - np.nan_to_num(col(R, "e_x_l0_xfp_share")), .03, .10)
                      * r(np.nan_to_num(col(R, "e_x_team_games_cur")), 7, 4) * r(V, 150, 400),
    }


def te_slid(R):
    """0-1: a tight end (not a top-15 pick) whose scoring fell from a strong year to a weaker one (see TE_SLIDE); gone by his third game"""
    l0, l1 = np.nan_to_num(col(R, "e_x_ppg_l0"), nan=99.0), np.nan_to_num(col(R, "e_x_ppg_l1"))
    w = np.clip((.88 - l0 / np.maximum(l1, 1)) / .1, 0, 1) * np.clip((l1 - 9) / 3.0, 0, 1) * np.clip((np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0) - 15) / 17.0, 0, 1)
    w = w * np.clip((13.5 - l0) / 1.5, 0, 1)   # still scoring like a star = no slide
    return w * (R.pos.values == "TE") * (1 - np.clip(np.nan_to_num(col(R, "e_x_gp_cur")) / 3.0, 0, 1))


#   UNSIGNED_OFF  (Oliver 2026-12-26: "Unsigned in March or mid April is fine, but by draft week it's a real concern that should be a hit. By June it's a serious hit") share taken off a
#                 free agent's price by day of the year: nothing to April 15, a quarter by April 25, half from June 1. It ends the day he signs
UNSIGNED_OFF = ((105, 115, 152), (0.0, .25, .5))
# FREE_BUILD (Oliver 2026-12-26, Dalvin Cook "$225-350" on July 11, 2023: the cut "should depend on how long he has been free, not the date alone"): and it builds over this many days
# without a team. A player let go in June has had no time to sign: Dalvin Cook fell from $787 to $255 within days of his release, DeAndre Hopkins from $274 to $80.
# (fifty-sixth round, 2026-12-31) 30 -> 45: his release now counts from June 8 (faab_features.RELEASES), eight days earlier, and at 30 he read $200 on July 11
FREE_BUILD = 45.0


def unsigned_now(R):
    """0-1: on no NFL team. In season e_x_unsigned; before one, a free agent counts from mid-April and in full by June 1 (UNSIGNED_OFF's days), without a step"""
    u = np.nan_to_num(col(R, "e_x_unsigned"))
    if "e_x_free_agent" not in R or "date" not in R: return u
    f = np.nan_to_num(col(R, "e_x_free_agent")); days, off = UNSIGNED_OFF
    w = f * np.interp(pd.to_datetime(R.date).dt.dayofyear.values, days, np.asarray(off) / off[-1])
    if FREE_BUILD and "e_x_free_days" in R: w = np.minimum(w, np.maximum(np.clip(np.nan_to_num(col(R, "e_x_free_days"), nan=FREE_BUILD) / FREE_BUILD, 0, 1), np.nan_to_num(col(R, "e_x_offfield"))))     # retired: at once
    return np.where(f > 0, w, u)


# TE_AUG_HI: the share of the August cut for tight ends lifted off the pricey ones (from the first $, all of it at the second). Off: costs c10, c44, c46 and c100
# TE_FLAT (2026-12-26, the price review: offseason variance): "TE:off" raised tight ends about 20% in June and "TE:aug" took it back in August, and nothing happens to a
# tight end in between. In the offseason both shrink by this share, half for one worth up to $250, all of it from $700, so August and the season read as before.
# TE_FLAT_DAYS (2026-12-29, Oliver: rule-level problems) the relief ended with the offseason, three days before kickoff, so the whole August cut came back on the pricey ones that
# week: tight ends fell 11 to 18% in the last week before every kickoff with no news. It now goes out evenly over this many days before that day. Keeping a part of it on until his team
# has played loses c46 (.35 of it, by .0001, through Mark Andrews in the 2020 startup draft). 0 = as before
TE_FLAT, TE_FLAT_V = (0.5, 1.0), (250.0, 700.0)
TE_FLAT_DAYS = 60.0


def te_flat_on(R):
    """0 to 1: how much of the tight ends' offseason relief from the August cut is on (see TE_FLAT_DAYS)"""
    off = (np.nan_to_num(col(R, "e_x_offseason")) > 0) * 1.0
    if not TE_FLAT_DAYS: return off
    d = pd.to_datetime(R.date); ko = pd.to_datetime(d.dt.year.map(lambda v: _kickoffs().get(v))); left = (ko - d).dt.days.values - 3.0
    return off * np.nan_to_num(np.clip(left / TE_FLAT_DAYS, 0, 1), nan=1.0)


TE_AUG_HI, TE_AUG_V = 0.0, (600.0, 1200.0)


def ready_adjust(V, R):
    V = np.asarray(V, dtype=float)
    T = ready_terms(V, R); pos = R.pos.values; t = np.zeros(len(V))
    for k, b in READY.items():
        P, term = k.split(":")
        hi = 1.0
        if k == "TE:off":
            hi = (1 - TE_OFF_HI * np.clip((np.nan_to_num(V) - 600) / 600.0, 0, 1) * np.maximum(np.clip(np.nan_to_num(col(R, "exp")) / 2.0, 0, 1), TE_OFF_ROOK * np.clip((np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0) - 5) / 8.0, 0, 1))) * (1 - te_slid(R) if TE_SLIDE else 1.0)
        if k in ("TE:aug", "TE:off") and max(TE_FLAT):
            hi = hi * (1 - np.interp(np.nan_to_num(V), TE_FLAT_V, TE_FLAT) * te_flat_on(R))
        if k in ("TE:aug", "TE:aug0") and TE_AUG_HI:
            hi = 1 - TE_AUG_HI * np.clip((np.nan_to_num(V) - TE_AUG_V[0]) / (TE_AUG_V[1] - TE_AUG_V[0]), 0, 1)
        if k == "TE:pgy_pre" and TE_PGY_HI:
            hi = np.where(b * T[term] > 0, 1 - TE_PGY_HI * np.clip((np.nan_to_num(V) - 600) / 600.0, 0, 1), 1.0)
        t += b * T[term] * hi * (pos == P)
    return np.where(np.isnan(V), V, V * np.exp(t))


# (readiness loop, waiver group, 2026-12-14; metrics 17-20, 26, columns c12-c31) What the league pays for on waivers,
# applied after READY to cheap players only, so stars and the trade board barely move. Each term is a ramp times a
# cheap gate on the value after READY: "c" full under $20, gone by $100; "n" full under $8, gone by $40; "i" = in
# season (his team has played). The league's bids (687 Sleeper waiver runs 2021-26, failed bids included) follow
# upside and a fresh role, not a cheap player's proven past:
#   big     a cheap player with many career games on 50%+ of the snaps (5 -> 40) is a known veteran: his level is
#           already priced, there is no breakout left in it (Oliver 2026-12-13: a veteran backup with no role is
#           worth $10 or less). Bids on them: median $0.
#   wr_young  a cheap WR in his first three seasons (years 3 -> 0): young receivers break out in years 1-3 and the
#           league bids for that.
#   wr_snaps_lo  a cheap WR on under half of the snaps this season (50% -> 20%, after 1 -> 4 games) is a backup:
#           unlike a backup RB, an injury ahead of him rarely makes him startable.
#   te_vet / qb_vet  a cheap TE / QB in year 4 -> 8+ is a streamer or a bye-week fill-in (Kirk Cousins, Russell
#           Wilson, Aaron Rodgers went for $1-2 at $40-70 values).
#   qb2     a cheap QB second on his team's chart in season is one injury from starting; in this league's lineup a
#           starting QB is worth a real bid (Gardner Minshew $48, Joe Flacco $10-12 as backups).
#   te_spike / rb_spike  a cheap TE (in season) or RB whose best PPR game of his last three is big (8 -> 20) has
#           shown a role the league chases.
# big, wr_young and te_vet count in season only: before his team plays, a veteran can still win a job and a young
# WR's camp is unknown, and the offseason versions put 4 more small trades past 2x (metric 4) and tipped youth bias
# (15). te_vet eased to -0.25 on top of PR 707 (pgin): at -1 it broke the Evan Engram call. Scoreboard on main's rule
# rows after PRs 704 + 707: 24/47 + 18/117 -> 26/47 + 19/117 (+17, 20, c12, c37; c20 0.2528 -> 0.2454, target 0.2519,
# a loss Oliver accepted 2026-12-14), all calls and the O-Score must pass. Empty dict = off.
# qb_prime_slump keeps part of a price through a slump; a passer still priced as a star has not lost any (Patrick Mahomes rose
# $4,076 -> $4,738 on 12 points, 2023-10-01, and fell to $4,186 on 34): full up to the first $, none from the second
QB_SLUMP_V = (1200.0, 2600.0)
WAIVER: dict = {
    "ALL:big:ni": -1.0, "WR:wr_young:ni": 0.75, "WR:wr_snaps_lo:n": -0.5, "TE:te_vet:ci": -0.25, "QB:qb_vet:c": -0.5,
    "QB:qb2:ni": 1.5, "TE:spike:ni": 1.5, "RB:spike:c": 0.5,
    "RB:rb_big_l0:sum": -0.1,
    "QB:qb_prime_slump:a": 0.4, "WR:wr_ir_fade:a": -0.35, "TE:te_avail:a": -0.05, "TE:te_set_qb:a": 0.7,
}
# (2026-12-15, waiver thread; repair for the no-trade-prices base, Oliver's 11-09 rule) Two stat rules, gate "a" = any value:
#  - QB:qb_prime_slump 0.4: a QB in his prime (age 29 or younger, fading out by 31) with a long record of big games
#    (15+ point games over 3 years, 15 -> 30) and a strong last season (PPG 14 -> 18) keeps part of his value through a
#    bad current season (last-season minus this-season PPG 2 -> 7, from 2 games played -> full at 4). A proven prime QB's
#    slump is mostly the supporting cast or health and usually reverts. At full x1.49; Justin Herbert 10-24 $604 -> ~$800.
#  - WR:wr_ir_fade -0.35: a veteran WR (27 -> 30) on IR or PUP who was producing little this season (PPG 9 -> 5 over
#    1 -> 3 games) under $400 (full by $150) is marked down: an aging receiver who was already fading and is now out has
#    little left to sell. Michael Pittman Jr. 10-24 $101 -> ~$71 (3-of-4 vote).
#  - TE:te_avail -0.05: a TE with a recurring injury record (injury rate over 2 years .08 -> .2) who has missed games
#    this season (team games minus games played 0 -> 2) is marked down slightly for availability: a TE takes the most
#    contact of any pass catcher and a repeat-injury TE misses more games. Brock Bowers 10-24 x0.975 (below Justin Jefferson).
# Rule rows of the no-trade-prices branch (run 49461788076): calls 207 -> 210 of 212, +34b, nothing lost.
# (readiness loop 2026-12-15, waiver thread; summer trade margins) RB:rb_big_l0:sum -0.1: from May through August
# (before his team's first game) an RB coming off a good season (last-season PPG 8 -> 14, over 2 -> 8 games) is marked
# down a little. RB production repeats least of any position and wears with every carry, so summer buyers discount last
# year's RB output; the league's summer trades price it that way. The summer trade metrics sat at their targets and
# blocked the add/drop, cut and hindsight columns. Rule rows of main 109917ff: 9a .2225 -> .2197, 9b .2249 -> .2217,
# 10 .2242 -> .2236, 1 .2209 -> .2198, 5 .683 -> .687; nothing lost (16a .199 -> .193, still met); calls + O-Score
# must pass. Tested and left out: ALL:old:c -0.1 (cheap players 27-31 down) widens 10 to .2227 but costs c18/c21/c27.


WAIVER_FADE = 1

# (single rules, 2026-12-22, waivers group; column c32: value on February 1 vs the points a pickup had added per rostered
# week) Once a season is over, a cheap player is worth more or less by what he did in it: until free agency, the draft and
# camp say otherwise, it is the best evidence of who gets a role next year. The lean is in over January 5-25, then fades
# steadily to nothing by kickoff (day 250). It is full under $60 and gone by $250, and never moves a value by more than
# exp(SEASON_LEAN_CAP), 2.2x. It comes after the waiver stage, whose cheap-player docks would otherwise stretch that cap.
# "The season" is this one until the inputs roll over in late January (with 3+ games), then the last one. Per position:
#   ppg     toward what his PPG is worth at his position (the frozen curve, log gap clipped at +-1, WR +-1.5), scaled in
#           over 2 -> 8 games played. A markdown is off in his first year and full from his third: young players improve.
#   main_qb an RB who scored 6 -> 14 PPR a game with his team's main QB, so in its normal offense
#   big     an RB with a record of 10 -> 60 games on half the snaps: teams keep giving a proven back work
#           (both need a role in the season just played, 3 -> 8 PPG over 2 -> 8 games)
#   snaps   a TE on 40% -> 80% of the snaps: playing time carries over from year to year better than a TE's points
#   exp     a QB with 2 -> 6 years of experience: teams sign experienced QBs as starters and bridges (fades out by age 41)
# The gain holds on other dates (March 15, May 1, July 1, August 15), so it is not fitted to February 1.
SEASON_LEAN: dict = {"WR:ppg": 0.8, "RB:ppg": 0.3, "RB:main_qb": 0.8, "RB:big": 0.8, "TE:snaps": 0.7, "QB:ppg": 0.6, "QB:exp": 0.4, "TE:big": 0.17}
SEASON_LEAN_CAP, SEASON_LEAN_IN, SEASON_LEAN_END, SEASON_LEAN_CHEAP = 0.8, (5, 25), 250, (60.0, 250.0)


def season_lean(V, R):
    """cheap players' values leaned toward the season just played, January to kickoff (see SEASON_LEAN)"""
    V = np.asarray(V, dtype=float); V1 = np.where(np.isnan(V), 1.0, V)
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    doy = pd.to_datetime(R.date).dt.dayofyear.values
    when = np.where(doy <= SEASON_LEAN_END, r(doy, *SEASON_LEAN_IN) * np.clip((SEASON_LEAN_END - doy) / (SEASON_LEAN_END - SEASON_LEAN_IN[1]), 0, 1), 0.0)
    cheap = r(np.log(np.maximum(V1, .5)), np.log(SEASON_LEAN_CHEAP[1]), np.log(SEASON_LEAN_CHEAP[0]))
    ins = np.nan_to_num(col(R, "e_x_team_games_cur")) >= 1; gp = np.nan_to_num(col(R, "e_x_gp_cur"))
    ppg = form_now(R, ins, gp, V1)
    games = r(np.where(ins, gp, np.nan_to_num(col(R, "e_x_l0_games"))), 2, 8)
    exp_, age, role = col(R, "exp"), col(R, "age"), r(ppg, 3, 8) * games
    gap = ready_terms(V1, R)["pg_all"]; lim = np.where(pos == "WR", 1.5, 1.0)
    T = {
        "ppg": np.clip(gap, -lim, lim) * games * np.where(gap < 0, r(exp_, 1, 3), 1.0),
        "main_qb": role * r(col(R, "e_x_ppg_main_qb"), 6, 14), "big": role * r(col(R, "e_x_big_games"), 10, 60),
        "snaps": r(np.where(ins, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct")), .4, .8),
        "exp": r(exp_, 2, 6) * r(age, 41, 37),
    }
    t = np.zeros(len(V))
    for k, b in SEASON_LEAN.items():
        P, term = k.split(":")
        t += b * T[term] * (pos == P)
    return np.where(np.isnan(V), V, V * np.exp(when * cheap * np.clip(t, -SEASON_LEAN_CAP, SEASON_LEAN_CAP)))


# (single rules, 2026-12-22; column c117: does the price paid explain what a pickup produced) A first-round QB in years
# 2-5 who has barely played, and whose team let its starter go, is the starter. FAAB saw only that he had not played:
# Jordan Love sat at $3 all summer 2023 after the Packers traded Aaron Rodgers, J.J. McCarthy at $26 in 2025 after Sam
# Darnold left. A floor of $QB_HEIR, times the weight:
#   who     draft pick 32 (full) -> 64 (none), 17 (full) -> 25 (none) games on half the snaps
#   summer  15% -> 21% of the team's expected points left at QB (e_x_vacated, net of arrivals). In over May 1 - June 1:
#           the input reads week-1 rosters, and by then the QB moves are public
#   season  first on the depth chart, in over August; out over his team's first PRE_GAMES games, when his play takes over
QB_HEIR = 150.0
# QB_HEIR_NEW $ more for one who has not had his chance yet (in full up to 4 games of 15+ points, none at 10; 2026-12-30): a first-round passer about to start is close to a high second whatever he has not shown. $150 read Jordan
#             Love level with a spare receiver the summer Aaron Rodgers left. One who started and played badly stays at the $150 (Dwayne Haskins 2020, Will Levis 2024)
QB_HEIR_NEW = 200.0


# (Oliver 2026-12-23: "make a specific rule for FRP QBs who sit for multiple years behind an all time QB") A first-round QB
# who has hardly played because the man ahead of him is a multiple MVP is waiting, not failing: Jordan Love sat at $5-20
# behind Aaron Rodgers through 2021 and 2022, then became a top-ten QB. A floor of $SIT_QB, times the weight:
#   who     draft pick 32 (full) -> 64 (none), in his first four years, 4 (full) -> 12 (none) games on half the snaps
#   ahead   league MVPs won by the best other QB on his team (e_x_qb_ahead): 0 (none) -> 2 (full)
# Not for one on IR or PUP. When the veteran leaves, qb_heir's higher floor takes over.
SIT_QB = 90.0


def snap_cap_last(V, R):
    """the unplayed-QB cap (final_terms, snap_cap) on the finished value: at most SNAP_CAP_LAST x what the
    league paid for him in its rookie draft (the team that took him is the one that liked him most; the others would pay less). (2026-12-23) As a rule term every later markdown was taken off the cap again: Jayden Daniels went $1,447 -> $721
    the day after the league paid $1,202 for him, Bryce Young $1,311 -> $620, and both had doubled back by week 3."""
    if "e_x_league_draft_price" not in R or "e_x_big_games" not in R: return V
    pr = col(R, "e_x_league_draft_price"); pos = R.pos.values if "pos" in R else np.full(len(V), "")
    on = np.isin(pos, SNAP_CAP_POS) & (np.nan_to_num(col(R, "e_x_big_games"), nan=99) < SNAP_CAP_GAMES) & ~np.isnan(pr)
    return np.where(on & ~np.isnan(V), np.minimum(V, np.maximum(SNAP_CAP_LAST * np.nan_to_num(pr), 1.0)), V)


# (Oliver 2026-12-23) "Ty Simpson can get cut for sitting behind the MVP so long as he stays above 225": a young first-round
# QB who is not the starter and has an MVP ahead of him loses up to SIT_CUT[0] of his value, never below SIT_CUT[1] dollars.
# The same conditions as the floor above (pick 64 -> 32), with one MVP enough, who is still playing like one (a rookie's best returning
# passer at 18 -> 20 expected points a game: not Cam Newton for Mac Jones); gone when he is first on the depth chart.
SIT_CUT = (0.2, 230.0)


def sit_qb(V, R):
    """the floor for a first-round QB waiting behind a multiple MVP (see SIT_QB)"""
    if "e_x_qb_ahead" not in R or "e_x_draft_pick" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    exp_ = np.nan_to_num(col(R, "exp"), nan=9)
    w = (pos == "QB") * (exp_ <= 3) * r(col(R, "e_x_draft_pick"), 64, 32) * (1 - r(np.nan_to_num(col(R, "e_x_big_games")), 4, 12))
    w = w * r(col(R, "e_x_qb_ahead"), 0, 2) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"])
    V = np.where(np.isnan(V), V, np.maximum(V, w * SIT_QB))
    # the discount for the same wait in his first two seasons (see SIT_CUT)
    c = (pos == "QB") * (exp_ <= 1) * r(col(R, "e_x_draft_pick"), 64, 32) * r(col(R, "e_x_qb_ahead"), 0, 1) * r(np.nan_to_num(col(R, "e_x_dc_rank"), nan=2), 1, 2)
    if "e_x_room_best" in R: c = c * r(np.nan_to_num(col(R, "e_x_room_best"), nan=99), 18, 20)
    return np.where(np.isnan(V), V, V - c * np.clip(V - SIT_CUT[1], 0, SIT_CUT[0] * V))


# (Oliver 2026-12-23: Gus Edwards and Marquez Callaway "retained solid roles supplanting a specific type of failed player
# (Dobbins, MT)"; "Callaway extra boost for big game history & lack of strong competition. Gus extra boost for run heavy
# offense") A back or receiver who kept a real role on the same team is next in line when the lead ahead of him opens the
# season on IR or PUP. A floor in dollars, from the last preseason weekend, gone by his team's fourth game (usage has him by
# then). Each condition ramps:
#   lead    the hurt man's share of the team's expected points a game last season: RB 9% -> 13%, WR 13% -> 17%, and he
#           was the bigger man (this player's own share under 100% -> 85% of it)
#   role    this player's own share last season, 4% -> 8%, on the same team; under 28 -> 30 years old; not hurt himself
#   room    the next man behind the lead: none of it at 15% of the points, all at 10% (RB 11%) or less
#   boosts  RB on a run-heavy team (runs 25% -> 33% of its expected points): up to double. WR with a 12 -> 15+ point game in
#           two years, and with the next man at 13% -> 9% or less: +40% each.
# RB $46 (Oliver: $200 for Gus Edwards was "too big a boost"): $92 with the run-heavy double, just over Jordan Love's $90 floor.
# Also reaches Darrell Henderson 2021 (Cam Akers; 13 points a game that year) and Zack Moss 2023 (Jonathan Taylor; 12).
STEP_IN: dict = {"RB": 46.0, "WR": 60.0, "run": 1.0, "big": 0.4, "open": 0.4}


def step_in(V, R):
    """the floor for a back or receiver next in line behind a lead who opens the season on reserve (see STEP_IN)"""
    if "e_x_lead_down" not in R or "e_x_l0_xfp_share" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    rb, wr = pos == "RB", pos == "WR"; down = col(R, "e_x_lead_down"); own = col(R, "e_x_l0_xfp_share")
    with np.errstate(divide="ignore", invalid="ignore"): ratio = own / down
    w = np.where(rb, r(down, .09, .13), r(down, .13, .17)) * r(ratio, 1.0, .85) * r(own, .04, .08) * r(col(R, "age"), 30, 28)
    w = w * (np.nan_to_num(col(R, "exp"), nan=0) >= 1) * ~(np.nan_to_num(col(R, "e_x_new_team")) > 0) * (R.injury.fillna("").values == "")
    w = w * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, PRE_GAMES)) * np.where(wr, r(col(R, "e_x_lead_rest"), .15, .10), r(col(R, "e_x_lead_rest"), .15, .11))
    amt = np.where(rb, STEP_IN["RB"] * (1 + STEP_IN["run"] * r(col(R, "e_x_team_run"), .25, .33)),
                   np.where(wr, STEP_IN["WR"] * (1 + STEP_IN["big"] * r(col(R, "e_x_max_2y"), 12, 15) + STEP_IN["open"] * r(col(R, "e_x_lead_rest"), .13, .09)), 0.0))
    return np.where(np.isnan(V), V, np.maximum(V, w * amt))


# (Oliver 2026-12-23, the 2023 Kyler Murray trade) "Achane boost for college receiving skill + opportunity"; "Rice boost bc of
# opportunity & aging competition plus team history of clear #1 guy", "150 max"; "Shough boost for opportunity", "Levis should
# get the same boost"; "Give Ward a boost if he's not high already as a 1.01 QB"; "Burks should get a vacated-#1 w/ no #2
# boost (AJB left)". For a rookie drafted into an open room: floors in dollars and one percentage, from the NFL draft, gone by
# his team's fourth game. Each condition ramps; pick = NFL pick.
#   RB $675    pick 90 -> 130; caught 10% -> 13% of his college team's targets in his last season; best returning back at
#              19% -> 15.5% of the points or less; half of it for the room's age (26 -> 28.5)
#              De'Von Achane, and part of it Cam Skattebo 2025: 16 points a game each as rookies
#   WR $150    pick 80 -> 150; best returning receiver at 15% -> 12.5%; on an offense that scores (betting lines, last
#              season, 24 -> 27 a game) and feeds one man (top target 17% -> 20% over two years)
#              Rashee Rice
#   QB $63     pick 60 -> 80, after the first round; no returning passer over 15.5 -> 13.5 expected points a game
#              Tyler Shough 2025, Will Levis 2023
#   QB1 $1,000 first overall (gone by pick 3), no returning passer over 14.5 -> 12.5: Cam Ward 2025 stood at $727, the
#              other first-overall QBs at $920-1,090
#   WR1 +12%   first-round receiver (pick 24 -> 40); the receivers his team lost, less those it signed, held 19% -> 23% of its
#              points (e_x_vac_open): the #1 left and nobody replaced him. Treylon Burks 2022, part of it Christian Watson
ROOKIE_OPEN: dict = {"RB": 675.0, "WR": 150.0, "QB": 63.0, "QB1": 1000.0, "WR1": 0.12}


def rookie_open(V, R):
    """the floor for a rookie drafted into an open room (see ROOKIE_OPEN)"""
    if "e_x_room_best" not in R or "e_x_draft_pick" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); dp = col(R, "e_x_draft_pick"); room = col(R, "e_x_room_best")
    rb = r(dp, 130, 90) * r(col(R, "e_x_c_last_tgt_share"), .10, .13) * r(room, .19, .155) * (.5 + .5 * r(col(R, "e_x_room_age"), 26, 28.5))
    wr = r(dp, 150, 80) * r(room, .15, .125) * r(col(R, "e_x_tnow_implied_l0"), 24, 27) * r(col(R, "e_x_room_no1"), .17, .20)
    qb = r(dp, 80, 60) * r(dp, 24, 33) * r(room, 15.5, 13.5)
    qb = np.maximum(qb * ROOKIE_OPEN["QB"], r(dp, 3, 1) * r(room, 14.5, 12.5) * ROOKIE_OPEN["QB1"])
    w = np.where(pos == "RB", rb * ROOKIE_OPEN["RB"], np.where(pos == "WR", wr * ROOKIE_OPEN["WR"], np.where(pos == "QB", qb, 0.0)))
    on = (np.nan_to_num(col(R, "exp"), nan=9) == 0) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, PRE_GAMES))
    if "e_x_vac_open" in R: V = V * (1 + ROOKIE_OPEN["WR1"] * on * (pos == "WR") * r(dp, 40, 24) * r(col(R, "e_x_vac_open"), .19, .23))
    return np.where(np.isnan(V), V, np.maximum(V, w * on))


# (Oliver 2026-12-24) "Terry [McLaurin] was never worth less than 350 while he was on my team" (September 2020 to October 2024): he
# read $60-200 from May 2022, when Washington drafted Jahan Dotson, to February 2023, and again in autumn 2024. A receiver who
# has been the #1 for years, plays every week and produced on bad offenses keeps a price: one drafted rookie, one cold month
# or an old contract does not end it. A floor of $LEAD_WR; every condition ramps:
#   role     17% -> 20.5% of the targets and 75% -> 85% of the snaps last season
#   record   10 -> 11.9 points a game last season (the season before if he hardly played), 10.5 -> 12.5 the season before; 30 -> 45
#            career games on half the snaps
#   health   missed 15% -> 7% of the last two years, 20 points more by age 26.5 (none extra at 28.5: Oliver asked why Garrett Wilson,
#            back from a knee injury at 26, was not covered); not on IR, PUP or out today
#   draft    a pick after 100 fades to LEAD_WR_LATE of it by pick 200 (Oliver: too high for the undrafted Jakobi Meyers)
#   offense  his team scored under 23 -> 21 a game last season by the betting lines: the numbers came in spite of it
#   age      all of it to 29.2, none at 30.5
#   season   as this season's games pile up (3 -> 8 team games), only while he scores 7 -> 10.5 a game and
#            LEAD_WR_FORM of last season's average (Michael Pittman Jr. 2024 fell from 15.8 to 10.4; Oliver: too high for him)
LEAD_WR, LEAD_WR_FORM, LEAD_WR_LATE = 360.0, (.7, .8), .33


# (Oliver 2026-12-24) "Try out a lesser cut for Cooper/Jahan situations where there are zero other options on the team": the docks for a
# drafted receiver (draft_comp, r1_wr, wr_backup) cut a team's only target as hard as one of three good ones: Terry McLaurin 2022
# (Jahan Dotson; the next man had 8% of the expected points) and Garrett Wilson 2026 (Omar Cooper Jr.; 10%). With nobody else to
# throw to, the rookie joins him instead of replacing him. LONE_WR1 = the share of those docks spared, full when the best other
# option (e_x_other_option) had LONE_ROOM[0] of the team's expected points last season, none from [1], and only for a true #1
# (17% -> 20.5% of the targets last season).
LONE_WR1, LONE_ROOM = .5, (.10, .13)


# (2026-12-31) SECOND_ROOK: draft_comp cut a full-time starter as hard for a second-round rookie as for a first-round one. Teams play three receivers on most snaps, so a rookie from the second
# round starts out as the third; the two men who were on the field for nearly every snap and drew their share of the targets keep their work (Cooper Kupp and Robert Woods, May 4, 2021: down 56%
# and 74% overnight when the Rams took Tutu Atwell at pick 57). Share of that dock spared, by last season's snaps (SECOND_SNAPS) and targets (SECOND_TGT); none when a first-rounder came.
SECOND_ROOK, SECOND_SNAPS, SECOND_TGT = 0.7, (.70, .82), (.15, .20)


def second_rook(R):
    """0-1: a full-time receiver whose team took one at his position in the second round, not the first (see SECOND_ROOK)"""
    if "pos" not in R: return np.zeros(len(R))
    z = lambda c: np.nan_to_num(np.asarray(col(R, c), float)); r = lambda x, q: np.clip((x - q[0]) / (q[1] - q[0]), 0, 1)
    return (R.pos.values == "WR") * r(z("e_x_l0_off_pct"), SECOND_SNAPS) * r(z("e_x_l0_tgt_share"), SECOND_TGT) * np.clip(1 - z("e_x_draft_comp_r1"), 0, 1)


def lone_wr1(R):
    """0-1: a #1 receiver with no other real option on his team (see LONE_WR1)"""
    if "e_x_other_option" not in R or "pos" not in R: return np.zeros(len(R))
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    return (R.pos.values == "WR") * r(col(R, "e_x_other_option"), LONE_ROOM[1], LONE_ROOM[0]) * r(col(R, "e_x_l0_tgt_share"), .17, .205)


# OFF_IN  (Oliver 2026-12-27, no-news jumps) rules that hold "in the offseason" read a flag that turns on overnight on June 1 and off three days before kickoff. They now come in
#         over the OFF_IN days around June 1 and go out over the OFF_LEAD days before the season. 0 = the flag
OFF_IN = 30.0
# the base prices the cut for a drafted rival applies to. Steep at the low end ($150 to $200 of base is worth 60% of the price); wider bands lose c31, c73, c100 or c117
DRAFT_COMP_BAND = (150.0, 200.0, 600.0, 800.0)


def deal_left(R):
    """seasons left on his deal, extensions added to the deal they extend (e_x_deal_left); e_x_contract_left counts an extension from the day it was signed"""
    old = np.asarray(col(R, "e_x_contract_left"), dtype=float)
    return np.where(np.isnan(np.asarray(col(R, "e_x_deal_left"), float)), old, np.asarray(col(R, "e_x_deal_left"), float)) if "e_x_deal_left" in R and DEAL_LEFT else old


def season_off(R):
    """0 to 1: how far the offseason rules apply on the day (see OFF_IN)"""
    flag = np.nan_to_num(col(R, "e_x_offseason")) if "e_x_offseason" in R else np.zeros(len(R))
    if not OFF_IN or "date" not in R: return flag
    d = pd.to_datetime(R.date); mo = d.dt.month.values; y = d.dt.year
    up = np.clip((d - pd.to_datetime(y.astype(str) + "-06-01")).dt.days.values / OFF_IN + .5, 0, 1)
    left = (pd.to_datetime(y.map(lambda v: _kickoffs().get(v))) - d).dt.days.values - 3.0
    out = np.where(np.isin(mo, (5, 6)) & (np.nan_to_num(col(R, "e_x_gp_cur")) == 0), up, flag)
    return np.where(np.isin(mo, (8, 9)), out * np.nan_to_num(np.clip(left / OFF_LEAD, 0, 1), nan=1.0), out) if OFF_LEAD else out


def crowd_season(R):
    """how much of the new-rival cut (at_crowd) applies on the day: all of it until kickoff, then less with each game (see CROWD_GAMES)"""
    if not CROWD_GAMES or "date" not in R: return season_off(R)
    fall = pd.to_datetime(R.date).dt.month.values >= 8; z = lambda c, n: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    form = np.where(z("e_x_gp_cur", 0) > 0, z("e_x_ppg_cur", 0) / np.maximum(z("e_x_ppg_l0", 1), 1.0), 0.0); a, b = CROWD_FORM
    return np.fmax(season_off(R), fall * np.clip(1 - z("e_x_team_games_cur", 0) / CROWD_GAMES, 0, 1) * np.clip((a - form) / (a - b), 0, 1))


def rqb_season(R):
    """how much of the rookie-QB target boost applies on the day: all of it in the offseason, then the top-pick fade (see RQB_FADE)"""
    rq, tg = np.nan_to_num(col(R, "e_x_rookie_qb_pick"), nan=99), np.nan_to_num(col(R, "e_x_team_games_cur"))
    fall = pd.to_datetime(R.date).dt.month.values >= RQB_FROM if "date" in R else np.zeros(len(R), bool)
    fade = fall * np.interp(rq, RQB_STARTS, [1, 0]) * (1 - np.clip(tg / RQB_FADE, 0, 1))
    return np.fmax(season_off(R), fade)


# (Oliver 2026-12-24, column c73; his guesses for the 2020 startup and the 2021 vet draft: "Goff around 500, Ryan around 200, rodgers
# around 400, Stafford around 450, Darnold 2021 around 35, Winston 25. Guesstimates not calls") Passers before a season were priced
# on fantasy points alone. Each rule fades over the first QB_PRE_GAMES team games, as this season takes over.
#   slide    a passer whose EPA per dropback fell from the season before (QB_SLIDE = the cut at a .16 fall, log scale), to under .08
#            -> .13: Matt Ryan .186 -> .027, Jared Goff .200 -> .094. Only a passer past his third season (a young one is bought on
#            upside), who played (10 -> 14 games), scored under 18 -> 19 a game and whose team won less than 58% -> 68% (a winner keeps
#            the league's trust: Ryan Tannehill still brought about $470 in June 2022), and not an MVP of the last two seasons (Lamar Jackson
#            2026). None under $60, all from $150 to $900, fading out by $2,600 (QB_SLIDE_TOP, on a log scale: a quicker fade let Baker
#            Mayfield jump from $400 to $1,300 when his base rose by a third)
#   proven   the floor for a passer with a top-7 finish in four years (none at 10) and 15 -> 17 points a game last season, who was
#            either very efficient (.17 -> .21 EPA per dropback: Matthew Stafford .222) or a recent MVP on a winning team (Aaron
#            Rodgers), same team, all of it to age 37, none at 40
#   job      the floor for a former early pick (pick 10, none at 32) whose team's last starter left: Sam Darnold, Jameis Winston 2021
#   deal     nobody pays a starter 1% of the cap: a passer on a new team for under 1% (none at 3%), with no open job there, is worth at
#            most QB_DEAL (Jameis Winston, Drew Brees' backup in 2020, read $943; Cam Newton had Tom Brady's job open)
QB_SLIDE, QB_PROVEN, QB_JOB, QB_DEAL, QB_PRE_GAMES = -1.05, 430.0, 35.0, 60.0, 4.0
QB_SLIDE_TOP = (900.0, 2600.0)
# A starting tight end whose partner left has the whole job: Tyler Higbee 2021 (Gerald Everett left; the 7th pick of the vet draft
# read $23), Mark Andrews 2026 (Isaiah Likely left; $8). 50% -> 60% of the snaps, 7 -> 8.5 points a game in one of the last two seasons, a
# top-10 -> top-14 finish in four years, 5% -> 7% of the expected points gone, age 33 -> 31; from the day free agency opens
TE_JOB = 60.0


def preseason_roles(V, R):
    """passers and tight ends before a season (see QB_SLIDE and TE_JOB)"""
    if "e_x_l0_epa_db" not in R or "e_x_vacated" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); doy = pd.to_datetime(R.date).dt.dayofyear.values
    pre = r(doy, *HEIR_IN) * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, QB_PRE_GAMES))
    ok = ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]); age = np.nan_to_num(col(R, "age"), nan=40.0); qb = (pos == "QB") * pre
    e0, e1, ppg, moved = col(R, "e_x_l0_epa_db"), col(R, "e_x_l1_epa_db"), col(R, "e_x_ppg_l0"), np.nan_to_num(col(R, "e_x_moved_off"))
    out = V * np.exp(qb * QB_SLIDE * r(e1 - e0, 0, .16) * r(e0, .13, .08) * r(col(R, "exp"), 3, 4) * r(col(R, "e_x_l0_games"), 10, 14)
                     * r(ppg, 19, 18) * r(col(R, "e_x_tnow_win_l0"), .68, .58) * r(np.nan_to_num(col(R, "e_x_aw_mvp")), .7, .55)
                     * r(V, 60, 150) * r(np.log(np.maximum(V, 1.0)), np.log(QB_SLIDE_TOP[1]), np.log(QB_SLIDE_TOP[0])))
    sharp = r(e0, .17, .21); mvp = r(np.nan_to_num(col(R, "e_x_aw_mvp")), .2, .35) * r(col(R, "e_x_tnow_win_l0"), .55, .7)
    best = r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99), 10, 7)
    out = np.fmax(out, qb * ok * (1 - moved) * best * r(ppg, 15, 17) * np.maximum(sharp, mvp) * r(age, 40, 37) * QB_PROVEN)
    early = r(col(R, "e_x_draft_pick"), 32, 10) * r(np.nan_to_num(col(R, "e_x_big_games")), 10, 16) * r(age, 32, 29)
    out = np.fmax(out, qb * ok * early * r(vacated(R), .10, .15) * QB_JOB)
    d = qb * moved * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) != 1) * (1 - r(vacated(R), .10, .15)) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap"), nan=1.0), .03, .01)
    out = np.where(out > QB_DEAL, np.exp((1 - d) * np.log(np.maximum(out, 1)) + d * np.log(QB_DEAL)), out)
    te = (pos == "TE") * r(doy, 60, 69) * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, QB_PRE_GAMES)) * ok * (1 - moved) * r(col(R, "e_x_l0_off_pct"), .5, .6) * r(np.fmax(ppg, col(R, "e_x_ppg_l1")), 7, 8.5) * r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99), 14, 10)
    out = np.fmax(out, te * r(vacated(R), .05, .07) * r(age, 33, 31) * TE_JOB)
    return np.where(np.isnan(V), V, out)


# (Oliver 2026-12-24, metric 43: rough prices for players the league priced far above us) Backs before a season. Every rule comes in from
# March to May, fades over the first QB_PRE_GAMES team games and skips a player on IR / PUP. The first three need the same team and no
# worse than first on a depth chart:
#   RB_TAKE   he inherits the job: the backs who left had 13% -> 17% of the team's expected points, and he has shown it in a start (18 ->
#             25 points in one of his last games), age 28 -> 26. Alexander Mattison read $5 in 2023 after Minnesota cut Dalvin Cook ("maybe 400 max")
#   RB_WORK   a proven young starter: 50% -> 60% of the snaps, a top-15 -> top-10 finish in four years, 10 -> 11.4 points a game in one of the
#             last two seasons, age 28 -> 26 ($600 lost c100)
#   RB_STAR   the same, drafted in the top 50 (none at 64), a top-10 finish (none at 12) and age 27 -> 26: RB_STAR for a former overall #1,
#             RB_STAR_LO for a tenth place. Saquon Barkley read $50 in September 2022 (ypc_bad alone cut him 95%), Joe Mixon $132 in April
#             2021 ("minimum 1500 then", Joe Mixon "a tad less")
#   RB_MOVED  a former top-12 back (none at 15) who scored 13 a game (none at 11) in one of the last two seasons signs elsewhere, age 28.5 ->
#             27.6: Rachaad White read $9 in 2026 ("180 max")
#   RB_KEEP   the listed starter who keeps a job he did well enough: 11 -> 12.5 points a game over 9 -> 13 games with 50% -> 58% of the snaps, age
#             30 -> 28.6. Rhamondre Stevenson read $16 in September 2026 after 12.8 points a game (columns c127 and c128)
# Tried and left out: a $25 cap on a 29-year-old who moved on a small deal after a fall in scoring (Austin Ekeler 2024, "$25 max"). It is
# right, but one July 2022 trade then costs 16b, c7 and c100, at any size from $25 to $600.
# (Oliver 2026-12-24, later) "Breece too high, CMC prob higher": the RB_STAR floor goes when he stayed healthy and still scored less (12 -> 15 games,
# 0.5 -> 2 points a game down, to under 14 -> 13): Breece Hall 2026, Najee Harris 2023. An injury year (Saquon Barkley, Joe Mixon) keeps it.
# RB_STAR_PASS adds 30% for an elite pass catcher (14% -> 18% of the targets, best finish 4th -> 1st): Christian McCaffrey 2022.
#   RB_AWAY   a cap: he missed all of last season (none at three games) and is third or lower on the chart from his fourth season on, until he scores (4 -> 8
#             points a game). A.J. Dillon read $57 as Philadelphia's fourth back in August 2025, on his 2023 season
BACK_SIGNED = True        # these minimums are for backs on a team: a contract the table still lists is no job once he is waived (James Robinson, September 4 to 25, 2023, $5 to a flat $40)
RB_TAKE, RB_WORK, RB_MOVED, RB_KEEP, RB_AWAY = 400.0, 400.0, 125.0, 165.0, 25.0
RB_STAR, RB_STAR_LO, RB_STAR_PASS = 1900.0, 1500.0, .3
# RB_STAR_WELL: the star floor is for a back whose last season undersells him, so it is 25% lower after a full season (14 -> 17 games) that was no worse
# than the one before: Travis Etienne Jr. read $1,811 in summer 2024 on $1,208 of stats. The full cut would put Joe Mixon at $589 in 2022.
RB_STAR_WELL = 0.25


# (column c44: three years after a pickup) Two veteran groups the rules read wrong:
#   TE_VET    floor before a season: a tight end listed first who scored 9.5 -> 10.6 points a game over 6 -> 9 games last season and 7 -> 11 the season before, with a
#             top-5 -> top-2 finish in four years, age 32.6 -> 31.2. Darren Waller read $28 in September 2023, after the Giants traded for him
#   RB_SPENT  35% off a breakout ($700 -> $1,200) from his fourth season on when neither of the last two seasons reached 14.5 -> 12.5 points a game, from game 2 -> 5: one hot
#             season does not undo two poor ones. Javonte Williams read $1,640 in October 2025, D'Andre Swift $1,173 in fall 2024
#   WR_YOUNG1 floor before a season: a receiver of 25 or younger (none at 26) who drew 23% of his team's targets (none at 19%) and scored 13.8 points a game
#             (none at 12) over 14 games (none at 10): Courtland Sutton September 2020 was $180 after 1,112 yards
#   RB_PROD   floor before a season: a listed back who scored 15.5 a game (none at 13.5) over 14 games (none at 10) and stayed with his team, gone at 31.5. Mark
#             Ingram September 2020 was $15 with a second-round rookie behind him
TE_VET, RB_SPENT = 120.0, 0.35
WR_YOUNG1, RB_PROD = 400.0, 90.0
#   QB_YOUNG_PROD floor before a season: a quarterback of 26 or younger (none at 28) who started 14 games (none at 10) and scored 16 a game (none at 13). Not one
#             who signed elsewhere for a backup's pay (under 3% of the cap, none held back at 6%; a traded one's pay is not known). Oliver's guesses for Jared
#             Goff, September 2020 and fall 2021, were $500 and $250-500 where he read $238 and $104
#                 (QB_YOUNG_LATE, 2026-12-26: one picked after 120 (none at 64) needs this many more points a game: his team owes him nothing and looks for a better one that
#                 spring. Sam Howell, 2024: $80 at the end of the season, $385 on March 5, traded and $60 two weeks later. Brock Purdy scored enough)
QB_YOUNG_PROD, QB_YOUNG_PPG = 550.0, (13.0, 16.0)
# QB_BAD_TEAM  share of a young passer's preseason minimum left out when his team won a quarter of its games or fewer (none at 40%) and he scored under 17 a game (none at 18): a team that loses that
#              much looks at other passers. Not for one of the first four picks, who gets the time (Daniel Jones, September 2020)
QB_BAD_TEAM = 0.3
QB_YOUNG_LATE = 2.0
#   QB_ONCE       a young starter who scored 16.5 a game the year before (none at 14.5; a top-10 season, none at 14) and slipped: 12 points last season (none at 10),
#                 age 25.8 (none at 27), same team. C.J. Stroud read $268 in August 2025, Trevor Lawrence $109 that May
#   TE_ONCE       a tight end picked in the top 12 (none at 32) with a top-7 season (none at 10) at 10.3 points the year before (none at 9), still 22% of the targets
#                 (none at 16%), age 23.5 (none at 25). Kyle Pitts Sr. read $227 in August 2023 after his knee injury
QB_ONCE, TE_ONCE, ONCE_PPG = 600.0, 450.0, (14.5, 16.5)
#   QB_SOPH       a quarterback picked in the top 4 (none at 12) before his second season, 13 points a game (none at 11) over 13 games (none at 10), same team: a team
#                 that spends that much gives him time. Drake Maye read $398 in July 2025
#   WR_YOUNG2     a receiver picked in the top 64 (none at 100), 24.5 or younger (none at 25.5), at 15.3 points a game (none at 13.5) on 22% of the targets (none at 18%).
#                 DJ Chark September 2020 $149, Michael Gallup $224
#   RB_LOST       a back picked in the top 64 (none at 100), 24.5 or younger (none at 25.5), who missed last season (2 games, none at 5) and had 11 points a game the
#                 year before (none at 9). J.K. Dobbins read $76 in summer 2022
#   RB_CHEAP      cut: a back in his fourth season or later whose new team pays him next to nothing (1.5% of the cap, none at 2.5%) is one of several there. From $600 up
#                 (none at $250) 2.5% is enough (none at 4.5%): the price needs a lead role the deal does not promise. Fades over his first 4 games.
#                 Leonard Fournette September 2020 $888, James Conner 2021 $626, Austin Ekeler 2024 $910, Tony Pollard 2024 $673. A traded back has no new deal and is left alone
#   RB_CHEAP_ONCE share of the lower cut spared for a back of 28 (none at 27) who started last season (12 points a game, none at 10, over 12 games, none at 8): his last deal is
#                 already taken off by contract_old and vet_move. Ezekiel Elliott September 1, 2023, $41 (Oliver: $75 to $110). The same for one who
#                 joins a team with 22% of its expected points open at the position (none at 12%): he was hired to play. Zack Moss May 14, 2024, $55 (Oliver: $100 to $125).
#                 For a price under $150 (none over $300): above that the deal still says he is no lead back
RB_CHEAP_ONCE = 1.0
# CHEAP_YOUNG: not a back of 25.5 and under (all of it at 26.2) who scored 12 a game or more in each of his last two seasons (none at 10.5) and signed for 3.4% of the cap (none at 2%): that is a
#   starter's deal for a back at his best age, not a cheap flyer (D'Andre Swift, three years and $24 million, June 2024)
CHEAP_YOUNG, CHEAP_YOUNG_PPG = (26.2, 25.5), (10.5, 12.0)
# CHEAP_UPSIDE (fifty-first round, 2026-12-31; Oliver on J.K. Dobbins, August 2024, $46: "still seen as an upside player then", a mid third) share of that cut a back keeps off when he is still young (all at 25.7,
#              none at 26.5), went in the first two rounds (none from pick 100), ran for 5.2 yards a carry (none at 4.6) and lost last season to injury (3 games or fewer; none at 8): the small deal is about his health, not his play
CHEAP_UPSIDE = 0.35
QB_SOPH, WR_YOUNG2, RB_LOST, RB_CHEAP = 900.0, 700.0, 400.0, 0.6
CHEAP_CAP, CHEAP_CAP_HI = (.025, .015), (.045, .025)
#   RB_MOVED_CAP  cap ($ at age 27, at 29): a back of 27.1 or older (none at 26.3) who joins a team on 2.8% of the cap or less (none at 4%) and scored under 13.3 a game
#                 (none at 14.5), until he has played 4 games. Oliver on Austin Ekeler, summer 2024: "struggled to move for a fourth ... max 100-150"; he read $440
RB_MOVED_CAP = (200.0, 125.0)
#   WR_CHEAP      cut: a receiver in his fourth season or later on a new deal of 4% of the cap or less (none at 5.5%), from $600 up (none at $300): the league had its chance to pay
#                 him as a starter. Fades over his first 4 games. JuJu Smith-Schuster summer 2021 read $906
WR_CHEAP = 0.5
#   WR_PAID       floor: a receiver of 26.5 or younger (none at 27.5) just paid 9.5% of the cap a year (none at 8.8%), a lead receiver's pay, for two more seasons or longer (none at one) who
#                 scored 11.5 a game (none at 9.5). Fades over his first 4 games. Alec Pierce signed for four years and $114 million in March 2026 and fell from $276 to $122 by June. Oliver
#                 2026-12-28, a very rough call: "After Pittman gone and big contract in offseason I'd put him around 2.01"
#   WR_PAID_HURT  share of it taken off while he is ruled out or on injured reserve in season ("down to 2.06 ish after injury took him out for the year")
#   WR_PAID_SOFT  share of what the floor adds that is left out, so the price still follows his own (Oliver: "flat mins as isolated need to be addressed"): it sat at exactly $480 from April to September
WR_PAID, WR_PAID_HURT, WR_PAID_SOFT = 505.0, 0.36, 0.12

def hired_role(R):
    """0-1: this spring's arrival on a real deal (1.5% -> 2.7% of the cap) into a role that had opened on his new team (5% -> 15% of its expected points)"""
    z = lambda c: np.nan_to_num(np.asarray(col(R, c), float)); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1)
    return (z("e_x_moved_off") > 0) * r(z("e_x_vacated"), 0.05, 0.15) * r(z("e_x_vet_deal_cap"), 0.015, 0.027)


def preseason_vets(V, R):
    """a floor for proven older tight ends before a season, and a trim for backs who break out after two poor seasons (see TE_VET)"""
    if "e_x_l0_tgt_share" not in R or "e_x_dc_rank" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); doy = pd.to_datetime(R.date).dt.dayofyear.values; age = np.nan_to_num(col(R, "age"), nan=40.0)
    ok = r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, QB_PRE_GAMES)) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=1.0) <= 1)
    p0, p1 = col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")
    te = (pos == "TE") * r(p0, 9.5, 10.6) * r(p1, 7, 11) * r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99), 5, 2) * r(age, 32.6, 31.2) * r(col(R, "e_x_l0_games"), 6, 9)
    out = np.fmax(V, ok * te * TE_VET)
    sp = (pos == "RB") * (np.nan_to_num(col(R, "exp")) >= 3) * r(np.fmax(np.nan_to_num(p0, nan=99), np.nan_to_num(p1, nan=99)), 14.5, 12.5) * (1 - r(age, SPENT_AGE[1], SPENT_AGE[0]) * r(np.nan_to_num(col(R, "e_x_gp_cur")), 7, 11)) * r(np.nan_to_num(col(R, "e_x_gp_cur")), 2, 5) * r(out, 700, 1200)
    if WR_YOUNG1:
        w1 = (pos == "WR") * r(col(R, "age"), 26, 25) * r(col(R, "e_x_l0_games"), 10, 14) * r(col(R, "e_x_ppg_l0"), 12, 13.8) * r(col(R, "e_x_l0_tgt_share"), .19, .23) * r(col(R, "e_x_l0_off_pct"), .75, .85)
        out = np.fmax(out, ok * w1 * WR_YOUNG1)
    if QB_YOUNG_PROD:
        qy = (pos == "QB") * r(col(R, "age"), 28, 26) * r(col(R, "e_x_l0_games"), 10, 14) * r(col(R, "e_x_ppg_l0") - QB_YOUNG_LATE * r(np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0), 64, 120), *QB_YOUNG_PPG) \
            * (1 - (np.nan_to_num(col(R, "e_x_moved_off")) > 0) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap"), nan=1.0), .06, .03))
        out = np.fmax(out, ok * qy * QB_YOUNG_PROD * (1 - QB_BAD_TEAM * r(np.nan_to_num(col(R, "e_x_team_win_l0"), nan=.5), .4, .25) * r(p0, 18, 17)))
    age_, best, pk, gone = np.nan_to_num(col(R, "age"), nan=40.0), np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99.0), np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0), np.nan_to_num(col(R, "e_x_moved_off")) > 0
    if QB_SOPH:
        out = np.fmax(out, ok * (pos == "QB") * (np.nan_to_num(col(R, "exp")) == 1) * ~gone * r(pk, 12, 4) * r(p0, 11, 13) * r(col(R, "e_x_l0_games"), 10, 13) * QB_SOPH * (1 - QB_BAD_TEAM * r(np.nan_to_num(col(R, "e_x_team_win_l0"), nan=.5), .4, .25) * r(p0, 18, 17) * r(pk, 4, 6)))
    if WR_YOUNG2:
        out = np.fmax(out, ok * (pos == "WR") * r(age_, 25.5, 24.5) * r(p0, 13.5, 15.3) * r(col(R, "e_x_l0_games"), 10, 14) * r(col(R, "e_x_l0_tgt_share"), .18, .22) * r(pk, 100, 64) * ~gone * WR_YOUNG2)
    if RB_LOST:
        out = np.fmax(out, ok * (pos == "RB") * r(age_, 25.5, 24.5) * r(pk, 100, 64) * r(p1, 9, 11) * r(np.nan_to_num(col(R, "e_x_l0_games")), 5, 2) * (np.nan_to_num(col(R, "exp")) <= 3) * ~gone * RB_LOST)
    if RB_CHEAP:
        cap_ = np.nan_to_num(col(R, "e_x_vet_deal_cap"), nan=1.0)
        paid = RB_CHEAP_ONCE * np.maximum(r(age_, 27, 28), r(col(R, "e_x_vacated"), .12, .22)) * r(np.nan_to_num(p0), 10, 12) * r(col(R, "e_x_l0_games"), 8, 12) * r(out, 300, 150)
        young = r(age_, *CHEAP_YOUNG) * r(np.fmin(np.nan_to_num(p0), np.nan_to_num(p1)), *CHEAP_YOUNG_PPG) * r(cap_, .02, .034) * r(col(R, "e_x_l0_games"), 8, 12)
        w_ = np.maximum(r(cap_, *CHEAP_CAP) * r(out, 40, 100) * (1 - paid), r(cap_, *CHEAP_CAP_HI) * r(out, 250, 600)) * (1 - young)
        if CHEAP_UPSIDE and "e_x_ypc_2y" in R:
            w_ = w_ * (1 - CHEAP_UPSIDE * r(age_, 26.5, 25.7) * r(pk, 100, 64) * r(np.nan_to_num(col(R, "e_x_ypc_2y")), 4.6, 5.2) * r(np.nan_to_num(col(R, "e_x_l0_games")), 8, 3))
        out = out * (1 - RB_CHEAP * w_ * r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_gp_cur")), 0, 4)) * (pos == "RB") * gone * (np.nan_to_num(col(R, "exp")) >= 3) * (1 - hired_role(R)))     # not one paid to fill an open role
    if QB_ONCE:
        out = np.fmax(out, ok * (pos == "QB") * r(age_, 27, 25.8) * r(p1, *ONCE_PPG) * r(p0, 10, 12) * r(best, 14, 10) * r(col(R, "e_x_l0_games"), 6, 10) * ~gone * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=1) <= 1) * QB_ONCE)
    if TE_ONCE:
        out = np.fmax(out, ok * (pos == "TE") * r(age_, 25, 23.5) * r(pk, 32, 12) * r(p1, 9, 10.3) * r(best, 10, 7) * r(col(R, "e_x_l0_tgt_share"), .16, .22) * ~gone * TE_ONCE)
    if WR_CHEAP:
        out = out * (1 - WR_CHEAP * r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_gp_cur")), 0, 4)) * (pos == "WR") * (np.nan_to_num(col(R, "exp")) >= 3) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap"), nan=1.0), .055, .04) * r(out, 300, 600))
    if WR_PAID:
        paid = r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_gp_cur")), 0, 4)) * (pos == "WR") * (np.nan_to_num(col(R, "exp")) >= 3) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), .088, .095) \
            * r(np.nan_to_num(deal_left(R)), 1, 2) * r(age_ - np.where(doy > 244, (doy - 244) / 365.25, 0.0), 27.5, 26.5) * r(np.nan_to_num(p0), 9.5, 11.5) * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0) \
            * WR_PAID \
            * (1 - WR_PAID_HURT * np.isin(R.injury.fillna("").values, ["Out", "Doubtful", "IR", "PUP"]) * (np.nan_to_num(col(R, "e_x_team_games_cur")) > 0))       # his age on September 1: a birthday in November is no news
        out = np.where(paid > out, paid - WR_PAID_SOFT * (paid - out), out)
    if RB_MOVED_CAP:
        wm = r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_gp_cur")), 0, 4)) * (pos == "RB") * gone * (np.nan_to_num(col(R, "exp")) >= 3) * r(age_, 26.3, 27.1) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap"), nan=1.0), .04, .028) \
            * r(np.nan_to_num(p0, nan=0.0), 14.5, 13.3)
        top = np.interp(age_, [27, 29], RB_MOVED_CAP)
        out = np.where(out > top, np.exp((1 - wm) * np.log(np.maximum(out, 1)) + wm * np.log(top)), out)
    if RB_PROD:
        rp = (pos == "RB") * r(col(R, "age"), 31.5, 30.7) * r(col(R, "e_x_l0_games"), 10, 14) * r(col(R, "e_x_ppg_l0"), 13.5, 15.5) * (np.nan_to_num(col(R, "e_x_moved_off")) == 0)
        out = np.fmax(out, ok * rp * RB_PROD)
    return np.where(np.isnan(V), V, out * (1 - RB_SPENT * sp))


# RB_STAR_HOLD (twenty-sixth round) that star's price is kept until he has played this many games (first $: when it starts to go) when he missed half of last season: the docks for the lost year
#              lift only by his fifth game, and in between he fell to $609 (Christian McCaffrey, September 28, 2022, healthy and on 84% of the snaps; $2,400 two weeks later). None = off
RB_STAR_HOLD = (2, 6)


def preseason_backs(V, R):
    """floors for running backs before a season (see RB_TAKE and RB_WORK)"""
    if "e_x_vacated" not in R or "e_x_recent_max3" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); doy = pd.to_datetime(R.date).dt.dayofyear.values
    pre = r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, QB_PRE_GAMES))
    if BACK_SIGNED: pre = pre * (1 - np.clip(np.nan_to_num(col(R, "e_x_unsigned")) - np.nan_to_num(col(R, "e_x_suspended")), 0, 1))
    ok = (pos == "RB") * pre * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (1 - np.nan_to_num(col(R, "e_x_moved_off"))); age = np.nan_to_num(col(R, "age"), nan=40.0)
    dc = np.nan_to_num(col(R, "e_x_dc_rank"), nan=1.0) <= 1
    out = np.fmax(V, ok * dc * r(vacated(R), .13, .17) * r(col(R, "e_x_recent_max3"), 18, 25) * r(age, 28, 26) * np.where(doy < 200, r(doy, *TAKE_IN), 1.0) * r(col(R, "e_x_l0_off_pct"), *TAKE_SNAP) * RB_TAKE)
    out = np.fmax(out, ok * dc * r(col(R, "e_x_l0_off_pct"), .5, .6) * r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99), 15, 10) * r(age, 28, 26) * r(np.fmax(col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")), 10, 11.4) * RB_WORK)
    out = np.fmax(out, ok * (col(R, "e_x_dc_rank") == 1) * r(col(R, "e_x_ppg_l0"), 11, 12.5) * r(col(R, "e_x_l0_games"), 9, 13) * r(col(R, "e_x_l0_off_pct"), .5, .58) * r(age, 30, 28.6) * RB_KEEP)
    mv = (pos == "RB") * pre * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * np.nan_to_num(col(R, "e_x_moved_off"))
    out = np.fmax(out, mv * r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99), 15, 12) * r(np.fmax(col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")), 11, 13) * r(age, 28.5, 27.6) * RB_MOVED)
    rank = np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99); star = np.interp(rank, [1, 10], [RB_STAR, RB_STAR_LO])
    l0, l1 = col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1"); star = star * (1 - r(np.nan_to_num(col(R, "e_x_l0_games")), 12, 15) * r(l1 - l0, .5, 2) * r(l0, 14, 13))
    star = star * (1 - RB_STAR_WELL * r(np.nan_to_num(col(R, "e_x_l0_games")), 14, 17) * r(l0 - np.nan_to_num(l1), -1, 0))
    if RB_AWAY:
        aw = (pos == "RB") * r(doy, *PRE_IN) * r(np.where(np.nan_to_num(col(R, "e_x_free_agent")) > 0, 3.0, col(R, "e_x_dc_rank")), 2, 3) * (np.nan_to_num(col(R, "exp")) >= 3) * (1 - r(np.nan_to_num(col(R, "e_x_l0_games"), nan=9), 0, 3)) * (1 - r(np.nan_to_num(col(R, "e_x_ppg_cur")), 4, 8))
        out = np.where(out > RB_AWAY, np.exp((1 - aw) * np.log(np.maximum(out, 1)) + aw * np.log(RB_AWAY)), out)
    star = star * (1 + RB_STAR_PASS * r(rank, 4, 1) * r(col(R, "e_x_l0_tgt_share"), .14, .18))
    if RB_STAR_HOLD:
        late = r(np.nan_to_num(col(R, "e_x_l0_games"), nan=17), 13, 8) * (1 - r(np.nan_to_num(col(R, "e_x_gp_cur")), *RB_STAR_HOLD)) * r(doy, *PRE_IN); ok = np.fmax(ok, late * (pos == "RB") * (np.nan_to_num(col(R, "e_x_team_games_cur")) > 0) * (R.injury.fillna("").values == "") * (1 - np.nan_to_num(col(R, "e_x_moved_off"))))
    out = np.fmax(out, ok * dc * r(col(R, "e_x_draft_pick"), 64, 50) * r(col(R, "e_x_l0_off_pct"), .5, .6) * r(rank, 12, 10) * r(age, 27.5, 26.5) * star)
    return np.where(np.isnan(V), V, out)


# (price review, 2026-12-30: "Jones, Pacheco, and JWill are all low" on April 14, 2025; James Conner read $157 in June 2024 after 15.5 points a game, Aaron Jones Sr. $22 in May 2024 as
# Minnesota's new lead back) A back who led his team last season keeps a price until the next one: nobody lets a starter go for a fourth-round pick because nothing happened since January.
# WORK_RB $  in-season minimum for a back who has the job to himself: 75% of his team's snaps (none at 60%) over WORK_RB_G games, 10.5 expected points a game (none at 8), first on the chart, no tag. Someone starts him every
#            week whatever his last box score says: Tony Pollard played 89% of Tennessee's snaps in September 2025 at $83 to $103. Less from 29 on, gone at 32; none for a back on injured reserve or out.
WORK_RB, WORK_RB_SNAP, WORK_RB_XFP, WORK_RB_G, WORK_RB_AGE = 150.0, (.60, .75), (8.0, 10.5), (0.0, 2.0), (32.0, 29.0)


# AWAY  share taken off a player on the list for non-football reasons after he has played this season (a "PUP" tag on a man with games played: the physically-unable list is only for those who have not): he left the team and nobody
#       knows when he is back. Calvin Ridley stepped away from the Falcons on October 31, 2021 and was held at $1,354 to $1,455 as if hurt, until he was banned the next March. None after one game missed, in full after AWAY_G[1];
#       the last weeks of the tag in January and February count in full
AWAY, AWAY_G = .55, (1.0, 5.0)


def away(V, R):
    """a player who left his team during the season is worth far less than a hurt one (see AWAY)"""
    if not AWAY or "injury" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    pup = R.injury.fillna("").astype(str).values == "PUP"; gp, tg = z("e_x_gp_cur"), z("e_x_team_games_cur"); doy = pd.to_datetime(R.date).dt.dayofyear.values
    return V * (1 - AWAY * pup * np.where(tg > 0, (gp > 0) * r(tg - gp, *AWAY_G), (doy < 60) * (z("e_x_l0_games") > 0) * r(17 - z("e_x_l0_games", 17.0), 8, 11)))


# HOT_WR $   what a receiver of 27.5 and over (none at 26.5) is worth in the first good season of his career: four years or more in the league (none at three), under 8 points a game in each of the two seasons before (none at 10), never
#            among the top 32 (none of it at 20th). The league treats it as a hot spell: Zay Jones was claimed for $2, dropped, added free and dropped again in 2022, and read $76 to $118 (Oliver 2026-12-30: "under $30 and my guess is
#            lower"); Josh Reynolds, Noah Brown and Demarcus Robinson are the same. The offseason after it reads the season before alone, and spares one who reached 15 a game (none of it under 13)
HOT_WR_DEAL = (.07, .045)      # not one his team has just paid as a starter (Christian Watson, 2026)
HOT_WR, HOT_WR_AGE, HOT_WR_EXP, HOT_WR_PPG, HOT_WR_RANK, HOT_WR_DONE = (.95, 30.0), (26.5, 27.5), (3.0, 4.0), (10.0, 8.0), (20.0, 32.0), (15.0, 13.0)


# FADED_WR $   (forty-third round) limit for a receiver of 28 (none at 27) in a season under 10.5 points a game (none at 11.5; in full after eight games, none at five) who has not had a
#            star's season in the last two (15 points a game, none of it at 16.5): he is a third receiver at the age where they do not come back. FADED_WR_KEEP of what is above it, on a log
#            scale, stays (Jarvis Landry, November 2020, 10.2 a game at 28, $620 to $700 for seven weeks)
FADED_WR, FADED_WR_KEEP, FADED_WR_AGE, FADED_WR_PPG, FADED_WR_BEST, FADED_WR_G = 350.0, 0.2, (27.0, 28.0), (11.5, 10.5), (16.5, 15.0), (5.0, 8.0)


def faded_wr(V, R):
    """a limit for an older receiver in a poor season (see FADED_WR)"""
    if not FADED_WR or "pos" not in R or "e_x_ppg_cur" not in R: return V
    V = np.asarray(V, dtype=float); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n); r = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1)
    part = lambda ppg, g, best: r(ppg, *FADED_WR_PPG) * r(g, *FADED_WR_G) * r(best, *FADED_WR_BEST)
    now = part(z("e_x_ppg_cur", 20), z("e_x_gp_cur"), np.maximum(z("e_x_ppg_l0"), z("e_x_ppg_l1"))); then = part(z("e_x_ppg_l0", 20), z("e_x_l0_games"), z("e_x_ppg_l1", 20)) * (1 - r(z("e_x_gp_cur"), 0, FADED_WR_G[0]))
    w = (R.pos.values == "WR") * r(z("age"), *FADED_WR_AGE) * np.maximum(now, then) * (1 - FADED_WR_KEEP)      # the season stays with him until he has played five games of the next
    with np.errstate(invalid="ignore"): return np.where((w > 0) & (V > FADED_WR), np.exp((1 - w) * np.log(np.maximum(V, 0.5)) + w * np.log(FADED_WR)), V)


def hot_wr(V, R):
    """a veteran receiver's first good season is worth a small price (see HOT_WR)"""
    if not HOT_WR or "e_x_ppg_l1" not in R or "pos" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    on = z("e_x_gp_cur") > 0; l0, l1 = z("e_x_ppg_l0"), z("e_x_ppg_l1")
    w = HOT_WR[0] * (R.pos.values == "WR") * r(z("age"), *HOT_WR_AGE) * r(z("exp"), *HOT_WR_EXP) * r(l1, *HOT_WR_PPG) * np.where(on, r(l0, *HOT_WR_PPG), r(l0, *HOT_WR_DONE)) * r(z("e_x_best_rank_4y", 99.0), *HOT_WR_RANK) * r(z("e_x_vet_deal_cap"), *HOT_WR_DEAL)
    return np.where((V > HOT_WR[1]) & (w > 0), np.exp((1 - w) * np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5)) + w * np.log(HOT_WR[1])), V)


# YOUNG_QB $  in-season minimum for a starting passer of 25 and under (none at 27) who scores 16.5 a game (none at 14.5) over six games (none at three) and plays well doing it: .12 expected points added a dropback (none at .04). Brock
#            Purdy read $146 on October 31, 2023 at 17.3 a game, because he had been the last pick of his draft (Oliver 2026-12-30: above $350). Not for the ones who pile up points behind bad play (Gardner Minshew II 2020,
#            Sam Howell 2023)
# YOUNG_QB_NEXT $ the same through the offseason after it and the first weeks of the next season, for one who took his team's job and played well in it: .18 expected points added a dropback (none at .12) over eight games (none at five),
#            at 25 and under (none at 26), still with that team. Purdy read $12 to $18 from February to August 2023, the winner of his first seven starts (Oliver 2026-12-30: "never lower than $275 from after playoffs of his rookie year").
#            Fades out over games 6 to 9, when the season itself speaks
YOUNG_QB_NEXT, YOUNG_QB_NEXT_EPA = 330.0, (.12, .18)
YOUNG_QB, YOUNG_QB_AGE, YOUNG_QB_PPG, YOUNG_QB_G, YOUNG_QB_EPA = 400.0, (27.0, 25.0), (14.5, 16.5), (3.0, 6.0), (.04, .12)


def work_backs(V, R):
    """an in-season minimum for backs with the job to themselves (see WORK_RB)"""
    if not WORK_RB or "e_x_cur_off_pct" not in R or "pos" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    inj = R.injury.fillna("").values if "injury" in R else np.full(len(V), ""); tg = z("e_x_team_games_cur")
    w = (R.pos.values == "RB") * ~np.isin(inj, ["IR", "PUP", "Out"]) * r(z("e_x_cur_off_pct"), *WORK_RB_SNAP) * r(z("e_x_cur_xfp_pg"), *WORK_RB_XFP) * r(z("e_x_gp_cur"), *WORK_RB_G) * r(z("age", 40.0), *WORK_RB_AGE)
    w = w * r(z("e_x_dc_rank", 1.0), 2.0, 1.0) * r(tg - z("e_x_gp_cur"), 2.0, 0.5) * r(tg, 17.0, 10.0) * (1 - z("e_x_free_agent")) * r(z("e_x_starter_3y"), 0, 1)      # not one who has only filled in (Joshua Kelley, October 2023)
    at = w * (WORK_RB + RB_LED_OWN * np.nan_to_num(V))
    if YOUNG_QB and "e_x_cur_epa_db" in R:
        w = (R.pos.values == "QB") * ~np.isin(inj, ["IR", "PUP"]) * r(z("age", 40.0), *YOUNG_QB_AGE) * r(z("e_x_ppg_cur"), *YOUNG_QB_PPG) * r(z("e_x_gp_cur"), *YOUNG_QB_G) * r(z("e_x_cur_epa_db"), *YOUNG_QB_EPA) * r(z("e_x_dc_rank", 1.0), 2, 1)
        at = np.fmax(at, w * (YOUNG_QB + RB_LED_OWN * np.nan_to_num(V)))
    if YOUNG_QB_NEXT and "e_x_l0_epa_db" in R:
        doy = pd.to_datetime(R.date).dt.dayofyear.values; when = np.where((doy > 300) & (tg <= 0), 0.0, np.where(doy < 60, r(doy, 27, 42), 1.0)) * (1 - r(z("e_x_gp_cur"), 6, 9))
        w = (R.pos.values == "QB") * when * r(z("age", 40.0), 26, 25) * r(z("e_x_l0_epa_db"), *YOUNG_QB_NEXT_EPA) * r(z("e_x_l0_games"), 5, 8) * r(z("e_x_ppg_l0"), 9, 11) * r(z("e_x_dc_rank", 1.0), 2, 1) * (1 - np.clip(z("e_x_moved_off") + z("e_x_unsigned"), 0, 1))
        at = np.fmax(at, w * (YOUNG_QB_NEXT + RB_LED_OWN * np.nan_to_num(V)))
    return np.where(np.isnan(V), V, np.fmax(V, at))


# WR_LOST $  offseason minimum for a receiver of 25.7 and under (none at 27) who scored 12.5 a game the season before last (none at 11.5) over 14 games (none at 11), was taken in the first two rounds or so (none at pick 75)
#            and then lost most of last season to injury (in full at 8 games, none at 11) while still the team's target: one lost season does not undo two good ones
#            (Chris Olave, $159 in August 2025, the 11th pick of his draft; Deebo Samuel Sr., $141 in August 2021, the 36th). Ends over the first three games.
WR_LOST, WR_LOST_AGE, WR_LOST_PPG, WR_LOST_L1, WR_LOST_G, WR_LOST_PICK, WR_LOST_TGT = 350.0, (25.7, 27.0), (11.5, 12.5), (11.0, 14.0), (11.0, 8.0), (75.0, 45.0), (.12, .16)


# WR_FIRST $  offseason minimum for a first-round receiver (none at pick 40) in his first two offseasons after playing (none in the fourth) who was good per route when he played: 1.9 yards a route over his two seasons (none at 1.6) and 17% of the
#            targets (none at 14%) over 10 games (none at 6). Jerry Jeudy, 23 and the 15th pick, read $113 in August 2022, under Hunter Renfrow. The ones who did not earn it on the field get nothing (Jalen Reagor 0.8, Quentin Johnston
#            0.9 as a rookie, Xavier Legette 1.0)
WR_FIRST, WR_FIRST_PICK, WR_FIRST_YRS, WR_FIRST_YPRR, WR_FIRST_TGT, WR_FIRST_G = 350.0, (40.0, 32.0), (4.0, 2.0), (1.6, 1.9), (.14, .17), (6.0, 10.0)
# TE_LIMIT $   offseason limit for a tight end of 28 (none at 27) who never finished among the top 4 at his position in the last four seasons (in full from 6th): David Njoku read $721 in August 2024 after the one strong half season
#            of his career, and $313 a year later after a better one. The proven ones are untouched (Travis Kelce, George Kittle, Mark Andrews, Evan Engram)
TE_LIMIT, TE_LIMIT_AGE, TE_LIMIT_RANK = 400.0, (27.0, 28.0), (4.0, 6.0)


# WR_DEAL $   offseason minimum for a receiver of 27 and under (none at 28.5) with two years or more left on a deal worth 7.5% of the cap a year (none at 5.5%): the team that pays him plans to throw to him. Courtland Sutton read $16 to $27
#            in August 2022, nine months after signing for $60 million and with Russell Wilson arriving. Not for the ones third on the chart, or hurt to the point of injured reserve
# WR_DEAL_BUSY  (forty-fifth round) ages (none, in full), expected points a game last season (none, in full) and the share of WR_DEAL (in full c117 is lost by .004) that let an older one in: a team that paid him this much and threw to him this often will do it again (Chris
#            Godwin Jr., 15.1 expected points a game, then three years and $66 million; he slid from $425 to $61 between April and September 2025 without a game). Not Allen Robinson 2022 or Kenny Golladay 2021
WR_DEAL_BUSY = ((30.5, 29.2), (13.0, 15.0), .65)
WR_DEAL, WR_DEAL_CAP, WR_DEAL_AGE, WR_DEAL_LEFT = 250.0, (.055, .075), (28.5, 27.0), (.5, 2.0)


def lost_season(V, R):
    """an offseason minimum for young receivers who proved themselves and then lost a season to injury (see WR_LOST)"""
    if not WR_LOST or "e_x_l0_tgt_share" not in R or "pos" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    doy = pd.to_datetime(R.date).dt.dayofyear.values; pre = np.where((doy > 300) | (z("e_x_l0_games") <= 0), 0.0, np.where(doy > 200, 1 - r(z("e_x_team_games_cur"), 0, RB_LED_OUT), np.clip((doy - 45) / 30.0, 0, 1)))
    w = (R.pos.values == "WR") * pre * (1 - z("e_x_free_agent")) * (1 - np.clip(z("e_x_unsigned") - z("e_x_suspended"), 0, 1)) * r(z("age", 40.0), *WR_LOST_AGE[::-1]) * r(z("e_x_ppg_l1"), *WR_LOST_PPG) * r(z("e_x_l1_games"), *WR_LOST_L1)
    w = w * r(z("e_x_l0_games", 17.0), *WR_LOST_G) * r(z("e_x_draft_pick", 260.0), *WR_LOST_PICK) * r(z("e_x_l0_tgt_share"), *WR_LOST_TGT) * r(z("e_x_dc_rank", 1.0), 2.5, 1.5)
    at = w * (WR_LOST + RB_LED_OWN * np.nan_to_num(V))
    if WR_FIRST and "e_x_l0_yprr" in R:
        w = (R.pos.values == "WR") * pre * (1 - z("e_x_free_agent")) * (1 - np.clip(z("e_x_unsigned") - z("e_x_suspended"), 0, 1)) * r(z("e_x_draft_pick", 260.0), *WR_FIRST_PICK) * (z("exp") >= 1) * r(z("exp"), *WR_FIRST_YRS)
        l0, l1 = (np.asarray(col(R, c), float) for c in ("e_x_l0_yprr", "e_x_l1_yprr")); yprr = np.where((z("exp") >= 2) & ~np.isnan(l1), (l0 + l1) / 2, l0)
        at = np.fmax(at, w * r(yprr, *WR_FIRST_YPRR) * r(z("e_x_l0_tgt_share"), *WR_FIRST_TGT) * r(z("e_x_l0_games"), *WR_FIRST_G) * r(z("e_x_dc_rank", 1.0), 3, 2) * (WR_FIRST + RB_LED_OWN * np.nan_to_num(V)))
    if WR_DEAL and "e_x_vet_deal_cap" in R:
        w = (R.pos.values == "WR") * pre * (1 - z("e_x_free_agent")) * (1 - np.clip(z("e_x_unsigned") - z("e_x_suspended"), 0, 1)) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"])
        w = w * np.fmax(r(z("e_x_vet_deal_cap"), *WR_DEAL_CAP), np.isnan(np.asarray(col(R, "e_x_vet_deal_cap"), float)) * r(z("exp"), 3, 4) * r(z("e_x_deal_left"), 1.5, 2.5) * r(z("e_x_tgt_lead_w"), .5, .9))      # signed during a season: no size in the data
        at = np.fmax(at, w * np.fmax(r(z("age", 40.0), *WR_DEAL_AGE), r(z("age", 40.0), *WR_DEAL_BUSY[0]) * r(z("e_x_l0_xfp_pg"), *WR_DEAL_BUSY[1]) * WR_DEAL_BUSY[2]) * r(z("e_x_deal_left"), *WR_DEAL_LEFT) * r(z("e_x_dc_rank", 1.0), 3, 2) * (WR_DEAL + RB_LED_OWN * np.nan_to_num(V)))
    out = np.where(np.isnan(V), V, np.fmax(V, at))
    if TE_LIMIT:
        w = (R.pos.values == "TE") * pre * r(z("age"), *TE_LIMIT_AGE) * r(z("e_x_best_rank_4y", 99.0), *TE_LIMIT_RANK)
        out = np.where((w > 0) & (out > TE_LIMIT), np.exp((1 - w) * np.log(np.maximum(np.nan_to_num(out, nan=1.0), .5)) + w * np.log(TE_LIMIT)), out)
    return out


# RB_LED $ offseason minimum for such a back, in full at 13 a game (none at 11) on the average of his points and expected points last season and 4.5 yards a carry over two years (none at 4.1), plus RB_LED_OWN of his own
# price so it is never flat. In full from 12 games (none at 7), with starts in two of three seasons (none with one), to age 31 (none at 33.5), on a team; a back who changed teams needs a real deal (2.5% of the cap, none at
# 1.8%) and an open job (13% of the expected points left behind, none at 8%). It comes in over the last weeks of the season and goes over the first three team games.
RB_LED, RB_LED_AT, RB_LED_G, RB_LED_AGE, RB_LED_DEAL, RB_LED_OWN = 200.0, (11.0, 13.0), (7.0, 12.0), (33.5, 31.0), (.018, .025), .15
RB_LED_YPC, RB_LED_OPEN, RB_LED_OUT, RB_LED_IN = (4.1, 4.5), (.08, .13), 3.0, (12.0, 17.0)
# RB_LED_STAR more for one who was a top-3 back in the last four seasons (none at 5th) and scored 18.5 a game the season before (none at 16.5): one quieter year (Derrick Henry signing with Baltimore, $450 in May 2024)
RB_LED_STAR = 350.0


# OLD_THIRD $ a receiver near 30 (28 to 29.5) who is third on the chart or lower before a season (none at second), was never a top-24 receiver in four years (in full from 34th) and is paid under 2% of the cap
# (none at 3%) is on his way out: Allen Lazard, $29 in August 2025 after a pay cut, $4 a month later. Two thirds of the way there on the log scale, over the first four games
OLD_THIRD, OLD_THIRD_PULL = 8.0, .67


def old_thirds(V, R):
    """a limit for receivers near 30 who are not in the first two before a season (see OLD_THIRD)"""
    if not OLD_THIRD or "e_x_dc_rank" not in R or "pos" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    doy = pd.to_datetime(R.date).dt.dayofyear.values
    w = OLD_THIRD_PULL * (R.pos.values == "WR") * r(doy, 120, 180) * (doy < 300) * (1 - r(z("e_x_team_games_cur"), 0, 4)) * r(z("age"), 28, 29.5) * r(z("e_x_dc_rank", 1.0), 2, 3) * r(z("e_x_best_rank_4y", 99.0), 24, 34) * r(z("e_x_vet_deal_cap"), .03, .02)
    return np.where((V > OLD_THIRD) & (w > 0), np.exp((1 - w) * np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5)) + w * np.log(OLD_THIRD)), V)


# WAIT_BACK $   (forty-third round) offseason limit for a back of three years or more in the league who has never been his team's starter, is in the last year of his deal and has not shown more than the job: 4.3 yards
#            a carry or less over two years (none at 4.6). WAIT_BACK_KEEP of what is above it stays, on a log scale. The league waits for him to win a job: Cam Akers 2023, Chuba Hubbard and Javonte Williams 2024 and Zach
#            Charbonnet 2026 read $90 to $130 there, A.J. Dillon $243 in the summer of 2023 (he scored 9.9 and 10.9 a game behind Aaron Jones Sr.). In from February, out over the first three team games
WAIT_BACK, WAIT_BACK_KEEP, WAIT_BACK_YPC = 130.0, 0.2, (4.6, 4.3)


def wait_backs(V, R):
    """an offseason limit for a backup with one year left (see WAIT_BACK)"""
    if not WAIT_BACK or "e_x_starter_3y" not in R or "e_x_deal_left" not in R or "pos" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    doy = pd.to_datetime(R.date).dt.dayofyear.values; pre = np.where(doy > 200, (doy < 330) * (1 - r(z("e_x_team_games_cur"), 0, 3)), r(doy, 32, 60)) * (z("e_x_l0_games") > 0)
    w = (1 - WAIT_BACK_KEEP) * (R.pos.values == "RB") * pre * r(z("exp"), 2, 3) * r(z("e_x_starter_3y"), 1, 0) * r(z("e_x_deal_left", 9.0), 1, 0) * r(z("e_x_ypc_2y", 9.0), *WAIT_BACK_YPC)
    return np.where((V > WAIT_BACK) & (w > 0), np.exp((1 - w) * np.log(np.maximum(np.nan_to_num(V, nan=1.0), .5)) + w * np.log(WAIT_BACK)), V)


def led_backs(V, R):
    """an offseason minimum for the backs who led their teams last season (see RB_LED)"""
    if not RB_LED or "e_x_l0_xfp_pg" not in R or "e_x_starter_3y" not in R or "pos" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    doy = pd.to_datetime(R.date).dt.dayofyear.values; tg = z("e_x_team_games_cur"); inj = R.injury.fillna("").values if "injury" in R else np.full(len(V), "")
    late = (z("e_x_gp_cur") > 0) & ((doy > 300) | (doy < 45))                          # the season being played counts as it ends, so nothing jumps when the numbers roll over in late January
    pre = np.where(late, r(tg, *RB_LED_IN), np.where((doy > 300) | (z("e_x_ppg_l0") <= 0), 0.0, np.where(doy > 200, 1 - r(tg, 0, RB_LED_OUT), 1.0)))
    ppg, xfp, g = (np.where(late, z(a), z(b)) for a, b in (("e_x_ppg_cur", "e_x_ppg_l0"), ("e_x_cur_xfp_pg", "e_x_l0_xfp_pg"), ("e_x_gp_cur", "e_x_l0_games"))); l1 = np.where(late, z("e_x_ppg_l0"), z("e_x_ppg_l1"))
    w = (R.pos.values == "RB") * pre * (1 - np.clip(z("e_x_unsigned") - z("e_x_suspended"), 0, 1)) * (1 - z("e_x_free_agent")) * ~np.isin(inj, ["IR", "PUP"]) * r(g, *RB_LED_G) * r(z("e_x_starter_3y"), 1, 2)
    w = w * r(z("age", 40.0), *RB_LED_AGE) * r(z("e_x_dc_rank", 1.0), 2.5, 1.5) * np.where((z("e_x_moved_off") > 0) & ~late, r(z("e_x_vet_deal_cap"), *RB_LED_DEAL) * r(vacated(R), *RB_LED_OPEN), 1.0)
    s_, ypc = (ppg + xfp) / 2, z("e_x_ypc_2y"); star = r(l1, 16.5, 18.5) * r(z("e_x_best_rank_4y", 99.0), 5, 3) * r(s_, 12, 13.5) * r(ypc, 3.9, 4.3)
    at = np.maximum(RB_LED * r(s_, *RB_LED_AT) * r(ypc, *RB_LED_YPC), star * (RB_LED + RB_LED_STAR))
    return np.where(np.isnan(V), V, np.fmax(V, w * (at + RB_LED_OWN * np.nan_to_num(V))))


# (Oliver 2026-12-24, metric 43) Young receivers the league still paid for ("200 max prob less"):
#   WR_AGAIN  he scores again this season: 10 -> 11.5 points a game (from team game 3 -> 6), 9.5 -> 10.5 in one of the last two seasons, a full
#             role last season (60% -> 70% of the snaps, 17% -> 20% of the targets), age 28.5 -> 27.2: Rashid Shaheed read $23 in November 2025
#   WR_HOPE   a first-round pick (full to pick 20) before his second or third season, who played (HOPE_SNAP of the snaps) and once averaged
#             HOPE_PPG points a game, age 26 -> 24.8: Treylon Burks read $5 in July 2024, Jameson Williams $44 that August
#   WR_FLASH  a receiver picked in the top 64 (none at 100), under 25.5 (none at 27), before his second to fourth season, whose last one was efficient: 9.5 -> 11 points a game and 1.35 -> 1.6 yards
#             per route over 5 -> 8 games with 55% -> 70% of the snaps. Missed games had buried it: Christian Watson read $76 in August 2024
#   WR_STILL  a proven receiver in a quieter season whose role has not changed: 12 -> 13.5 points a game last season with 70% -> 80% of the snaps, and now 65% -> 75% of the snaps, 15% -> 19% of the
#             targets and 7.5 -> 9 points a game, from team game 3 -> 5, age 31 -> 30. Jakobi Meyers read $9 the week he was traded to Jacksonville in November 2025, Calvin Ridley $42 in October 2024
WR_AGAIN, WR_HOPE, WR_STILL = 140.0, 100.0, 80.0
HOPE_MOVED = 1.0         # ... and not one his team has traded away (Jahan Dotson 2024 $95, Jalen Reagor 2022 $92)
HOPE_PPG, HOPE_SNAP, WR_FLASH = (5.5, 6.7), (.35, .5), 170.0
FLASH_RANK = (45.0, 60.0)     # WR_FLASH needs a season in the top 45 receivers (none at 60): Rondale Moore, 63rd at best, read $169 in August 2023


def young_wrs(V, R):
    """floors for a receiver scoring again this season and for a first-round receiver before his third season (see WR_AGAIN)"""
    if "e_x_ppg_cur" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); doy = pd.to_datetime(R.date).dt.dayofyear.values; tg = np.nan_to_num(col(R, "e_x_team_games_cur"))
    ok = (pos == "WR") * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]); age = np.nan_to_num(col(R, "age"), nan=40.0)
    again = r(tg, 3, 6) * r(col(R, "e_x_ppg_cur"), 10, 11.5) * r(np.fmax(col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")), 9.5, 10.5) * r(age, 28.5, 27.2) * r(col(R, "e_x_l0_off_pct"), .6, .7) * r(col(R, "e_x_l0_tgt_share"), .17, .2)
    hope = r(doy, *PRE_IN) * (1 - r(tg, 0, QB_PRE_GAMES)) * r(col(R, "e_x_draft_pick"), 32, 20) * r(age, 26, 24.8) * (np.nan_to_num(col(R, "exp")) <= 2) \
        * r(np.fmax(col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")), *HOPE_PPG) * r(col(R, "e_x_l0_off_pct"), *HOPE_SNAP) * (1 - HOPE_MOVED * (np.nan_to_num(col(R, "e_x_moved_off")) > 0)) * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0)
    flash = r(doy, *PRE_IN) * (1 - r(tg, 0, QB_PRE_GAMES)) * r(col(R, "e_x_draft_pick"), 100, 64) * r(age, 27, 25.5) * (np.nan_to_num(col(R, "exp")) <= 3) * r(col(R, "e_x_ppg_l0"), 9.5, 11) \
        * r(col(R, "e_x_l0_games"), 5, 8) * r(col(R, "e_x_l0_off_pct"), .55, .7) * r(col(R, "e_x_l0_yprr"), 1.35, 1.6) * (1 - r(np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99.0), *FLASH_RANK)) * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0)
    return np.where(np.isnan(V), V, np.fmax(V, ok * np.fmax(again * WR_AGAIN, np.fmax(hope * WR_HOPE, flash * WR_FLASH))))


# Two more floors in the same stage, for the season under way.
#   RB_TOP_HURT  a rookie back picked in the top 10 (none at 20) who is Out or on IR: an injury costs him weeks, not the job he was drafted for. Three teams
#                voted Jeremiyah Love above players at $1,100-1,650 in November 2026, when he read $742-883. RB_TOP_LATE of it is gone once his team has
#                played 11 -> 14 games, when the rookie year is lost (on 2026-12-10 he was voted even with a $626 player). Age 23.5 -> 22.5.
#   QB_LIVE      a quarterback who has started 40 -> 70% of his team's games on 75 -> 90% of the snaps and scores 12 -> 14 a game: he fills a lineup spot
#                every week (Baker Mayfield 2023 $48, Desmond Ridder 2023 $56). Not a listed backup; gone at 36.
RB_TOP_HURT, RB_TOP_LATE = 1300.0, 0.45
#   QB_PAID      a listed quarterback signed for 13% of the cap (none at 8%): a team that pays that keeps starting him through a poor stretch (Derek Carr read $13 in
#                October 2023). 11 points a game this season (none at 9), age 37 -> 34
#   TE_PAID      a team's first tight end on 72% of the snaps (none at 60%), on 5.5% of the cap (none at 3.5%), at 10.5 points a game last season (none at 8.5), 28 or younger
#                (none at 30). Dawson Knox read $8 in October 2022
TE_PAID, QB_PAID = 80.0, 100.0
#   QB_TOP_ROOK  a rookie quarterback picked in the top 6 (none at 8), 40% less once he has played 6 games (none at 2). Tua Tagovailoa read $30 until his first start
QB_TOP_ROOK = 370.0
# (2026-12-26) and he has thrown or run the ball lately: 14 days since his last game is a bye week, 21 is a benching the stale depth chart has not caught up with (Daniel Jones
# read $61 on 2024-11-28, a week after the Giants released him; Oliver: $20-35).
QB_LIVE_SAT = (14.0, 21.0)
QB_LIVE, QB_LIVE_PPG = 80.0, (12.0, 14.0)

def still_wrs(V, R):
    """a floor for proven receivers whose role has not changed (see WR_STILL); after the form stages, which read the fringe of a roster"""
    if "e_x_cur_off_pct" not in R or "e_x_cur_tgt_share" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); tg = np.nan_to_num(col(R, "e_x_team_games_cur")); age = np.nan_to_num(col(R, "age"), nan=40.0)
    ok = (pos == "WR") * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"])
    still = r(tg, 3, 5) * r(col(R, "e_x_ppg_l0"), 12, 13.5) * r(col(R, "e_x_l0_off_pct"), .7, .8) * r(col(R, "e_x_cur_off_pct"), .65, .75) * r(col(R, "e_x_cur_tgt_share"), .15, .19) * r(col(R, "e_x_ppg_cur"), 7.5, 9) * r(age, 31, 30)
    out = np.fmax(V, ok * still * WR_STILL)
    if RB_TOP_HURT:
        hurt = np.isin(R.injury.fillna("").values, ["Out", "IR", "PUP"]) * (pos == "RB") * (np.nan_to_num(col(R, "exp"), nan=9) == 0) * r(col(R, "e_x_draft_pick"), 20, 10) * r(age, 23.5, 22.5) * r(tg, 1, 3)
        out = np.fmax(out, hurt * RB_TOP_HURT * (1 - RB_TOP_LATE * r(tg, 11, 14)))
    if TE_PAID:
        out = np.fmax(out, (pos == "TE") * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * r(tg, 0, 1) * r(col(R, "e_x_vet_deal_cap"), .035, .055) * r(age, 30, 28) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) <= 1)
                      * r(col(R, "e_x_ppg_l0"), 8.5, 10.5) * r(np.nan_to_num(col(R, "e_x_cur_off_pct"), nan=0), .6, .72) * TE_PAID)
    if QB_TOP_ROOK:
        out = np.fmax(out, (pos == "QB") * (np.nan_to_num(col(R, "exp"), nan=9) == 0) * r(np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0), 8, 6) * (1 - .4 * r(np.nan_to_num(col(R, "e_x_gp_cur")), 2, 6)) * QB_TOP_ROOK)
    if QB_PAID:
        gq = np.nan_to_num(col(R, "e_x_gp_cur")); pc = np.nan_to_num(col(R, "e_x_ppg_cur"), nan=99); l_ = np.nan_to_num(col(R, "e_x_ppg_l0"), nan=0); l_ = np.where(l_ > 0, l_, pc)
        l_w = PAID_LAST * r(gq, PAID_FADE[1], PAID_FADE[0])
        paid_ppg = np.where(pc > 98, pc, (pc * gq + l_ * l_w) / np.maximum(gq + l_w, 1e-9))
        paid = (pos == "QB") * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (tg > 0) * r(col(R, "e_x_vet_deal_cap"), .08, .13) * r(age, 37, 34) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) <= 1) * r(paid_ppg, 9, 11)
        out = np.fmax(out, paid * QB_PAID)
    if QB_LIVE:
        live = (pos == "QB") * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * r(tg, 2, 4) * r(col(R, "e_x_cur_off_pct"), .75, .9) * r(np.nan_to_num(col(R, "e_x_gp_cur")) / np.maximum(tg, 1), .4, .7) * r(col(R, "e_x_ppg_cur"), *QB_LIVE_PPG) * r(age, 36, 34) * (1 - r(np.nan_to_num(col(R, "e_x_last_opp_days")), *QB_LIVE_SAT)) * ~(np.nan_to_num(col(R, "e_x_dc_rank"), nan=1) > 1)
        out = np.fmax(out, live * QB_LIVE)
    return np.where(np.isnan(V), V, out)


# (metric 43) A young passer drafted in the top 64 (none at 105) who starts and scores 17 -> 20 points a game over 1 -> 3 games this season has
# won the job: Jordan Love fell from $150 to $58 in September 2023 while he averaged 22 a game (the league said a first-round pick). Age
# 27.5 -> 26.5.
# (2026-12-26, "flat mins ... need to be addressed") it builds over four games, not three, and 40% of it follows his own price, so nobody sits at exactly
# $600 for a month through good games and bad (Daniel Jones, fall 2021).
QB_HOT, QB_HOT_GIVE, QB_HOT_G = 700.0, 0.4, (1, 4)


# (columns c125 and c126) The listed starter who is scoring this season is worth at least a late second in a two-quarterback league, whatever he did before:
# QB_NOW_PPG points a game over QB_NOW_GP games, age 32 -> 29.5. Daniel Jones read $274 in November 2025 at 19 points a game, Sam Darnold $195 in 2024. $700 loses c31
# QB_NOW_SPOT (twenty-sixth round; Oliver 2026-12-28 on Sam Darnold, December 2024: "his history made him seem much less trustworthy and like a lucky spot starter") share of that floor taken off
#             for a passer with 50 career games on half the snaps (none at 25) who never finished better than 24th in the last four years (none at 16)
QB_NOW_SPOT = 0.35
QB_NOW, QB_NOW_PPG, QB_NOW_GP = 350.0, (16.5, 19.0), (4, 8)


def qb_now(V, R):
    """a floor for a starter who is scoring this season, whatever he did before (see QB_NOW)"""
    if "e_x_ppg_cur" not in R or "e_x_dc_rank" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); ok = (pos == "QB") * (col(R, "e_x_dc_rank") == 1) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP", "Out"])
    w = ok * r(col(R, "e_x_ppg_cur"), *QB_NOW_PPG) * r(col(R, "e_x_gp_cur"), *QB_NOW_GP) * r(np.nan_to_num(col(R, "age"), nan=40.0), 32, 29.5)
    if QB_NOW_SPOT and "e_x_big_games" in R: w = w * (1 - QB_NOW_SPOT * r(np.nan_to_num(col(R, "e_x_big_games")), 25, 50) * r(np.nan_to_num(col(R, "e_x_best_rank_4y")), 16, 24))
    return np.where(np.isnan(V), V, np.fmax(V, w * QB_NOW))


# QB_LOST_HOLD (twenty-sixth round; Oliver 2026-12-28, a call: J.J. McCarthy "should drop a tad after injury and then hold value or even potentially raise") floor ($ on injured reserve in his first
#              season, $ by the next summer) for a quarterback picked in the top 12 (none at 32) who has not played an NFL game: nothing he did lowered his price and the job is still being kept for
#              him. It ends over his first two games. None = off
QB_LOST_HOLD = (270.0, 300.0)


def qb_lost_hold(V, R):
    """the floor for a first-round quarterback who loses his whole first season (see QB_LOST_HOLD)"""
    if "e_x_big_games" not in R or "e_x_draft_pick" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(np.asarray(col(R, c), float), nan=n)
    exp_, doy, hurt = z("exp", 9.0), pd.to_datetime(R.date).dt.dayofyear.values, np.isin(R.injury.fillna("").values, ["IR", "PUP"])
    first = (exp_ == 0) & hurt; second = (exp_ == 1) & (z("e_x_l0_games") == 0) & (doy < 260)
    w = (R.pos.values == "QB") * (first | second) * r(z("e_x_draft_pick", 260.0), 32, 12) * r(z("e_x_big_games"), 2, 0) * (z("e_x_gp_cur") < 2)
    return np.where(np.isnan(V), V, np.fmax(V, w * np.where(second, np.interp(doy, [32, 200], QB_LOST_HOLD), QB_LOST_HOLD[0])))


def hot_young_qb(V, R):
    """the floor for a young starting passer who is producing this season (see QB_HOT)"""
    if "e_x_ppg_cur" not in R or "e_x_cur_games" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    w = (pos == "QB") * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) <= 1) * r(col(R, "e_x_ppg_cur"), 17, 20) * r(col(R, "e_x_cur_games"), *QB_HOT_G) \
        * r(np.nan_to_num(col(R, "age"), nan=40.0), 27.5, 26.5) * r(col(R, "e_x_draft_pick"), 105, 64) * (np.nan_to_num(col(R, "e_x_team_games_cur")) > 0)
    lo = np.maximum(w * QB_HOT, 1e-9); return np.where(np.isnan(V), V, np.where(V < lo, lo * (1 - QB_HOT_GIVE) + QB_HOT_GIVE * V, V))


# (Oliver 2026-12-24, after metric 43) Summer prices the rules got wrong, found by asking which prices hold back the pick columns while KTC and the
# player's career both disagree with us. All of them come in from March to May and fade over the first QB_PRE_GAMES team games.
#   WR_NEXT   floor: a receiver taken in the first 100 picks (none at 140) who had a real role last season: 60% -> 70% of the snaps, 16% -> 18.5% of the
#             targets, 8.5 -> 9.7 points a game, 1.5 -> 1.75 yards per route, age 26.5 -> 25. Nico Collins read $10 in August 2023
#   RB_OPEN   floor: a back signed to start (first on the chart) where the backs who left had 11% -> 15% of the expected points, 9 -> 11 points a game
#             in one of the last two seasons, age 28 -> 26. Javonte Williams read $19 when Dallas signed him in 2025
#   TE_STAR   floor: a young tight end with a top-3 finish (none at 8) and 10 -> 11.5 points a game in one of the last two seasons, 60% -> 70% of
#             the snaps, age 28 -> 27. Sam LaPorta read $80 in August 2026 and $541 three weeks later
#   RB_DONE   cap: a back in his fourth season or later (none in his third) who played 0 or 1 games last season (none at 4), never finished in the top
#             70 (none at 45), was not an early pick (80 -> 50) and is on a minimum deal. Jaret Patterson read $37 in 2024, Tyrion Davis-Price $12 in 2025
#   QB_CROWD  cap: a passer who joins a team that lost no starter (3% -> 8% of its expected points left with its passers), without a starter's
#             contract (2% -> 6% of the cap), not listed first and still on his rookie deal (fifth season -> sixth). Justin Fields read $1,009 as Russell
#             Wilson's backup in August 2024. Veterans are left out: Carson Wentz 2022 was traded for to start, and his salary is missing from the data
WR_NEXT, RB_OPEN, TE_STAR, RB_DONE, QB_CROWD = 70.0, 100.0, 300.0, 1.0, 60.0
# (2026-12-24, column c65) RB_DONE is $1 (was $3). Two more caps for players without a job:
#   QB_NEVER   a passer in his third season or later (none in his second) who never finished in the top 65 (none at 55), hardly played last season and
#              is neither first on the chart nor on a real deal (1% -> 2% of the cap): Hendon Hooker 2026, Kyle Trask 2023
#   RB_FOURTH  a back in his fourth season or later (none in his third), third or lower on the chart, never in the top 55 (none at 40), under 4.5 points
#              a game last season (none at 6), on a minimum deal: Trey Sermon read $8 and Zamir White $4 in September 2025
QB_NEVER, RB_FOURTH = 1.0, 2.0
# (2026-12-24, columns c69 and c70)
#   WRTE_DONE  cap, the RB_DONE idea for receivers and tight ends: fourth season or later (none in his third), 0 or 1 games last season (none at 4), never in
#              the top 90 receivers or 65 tight ends (none at 65 / 45), not a first-round pick, on a minimum deal: Albert Okwuegbunam read $8 in August 2026
#   TE_YOUNG   floor: a top-15 pick (none at 32) in his third season or later, under 25.5 (none at 26.5), still the starter, with a top-6 finish (none at 9)
#              in the last four seasons: Kyle Pitts Sr. read $25 in the summer of 2025
#   QB2_PAST   floor: a No. 2 passer under 29 (none at 32) with a top-30 season (none at 40) in the last four: Kenny Pickett read $0.70 in September 2026, the
#              least of the 32 backups, below passers who have hardly started
#   RB_PAST    floor: a back under 27.5 (none at 30) with a top-30 season (none at 40) in the last four, on the chart (two thirds at fourth, none at sixth): Elijah
#              Mitchell read $1.70 in September 2025, similar backs $3 to $7
#   RB_FOURTH_PRE  RB_FOURTH before the August charts exist: a snap share under 25% last season (none at 35%) says the same, for backs under $10 (none at $20)
WRTE_DONE, TE_YOUNG, QB2_PAST = 1.0, 100.0, 3.0
# (2026-12-24, columns c57 and c58) all but QB_FILL_IN act before the season and fade over QB_PRE_GAMES team games
#   QB_FILL_IN    cap, in season: a quarterback picked after 120 (none at 75) in his first or second year, 4+ games, under 10 points a game (none at 13):
#                 Aidan O'Connell read $80 in December 2023, the week he was traded for a $5 player
#   QB_SAT        cap: a quarterback picked after 75 (none at 45) who hardly played as a rookie (none after one full game) and is not the starter: Jalen Milroe 2026
#   RB_R1_BACK    floor: a first-round back (none at pick 50) healthy again after a lost rookie year: Travis Etienne Jr. 2022 read $168
#   QB_YOUNG_JOB  floor: a second-year starting quarterback picked in the first two rounds (none at 110) at 14.5 points a game (none at 11): Tyler Shough read
#                 $25 in the summer of 2026
#   RB_NEXT_JOB   floor: a second-year back who ran well (rush yards over expected per carry .5, none at 0), first on the chart, whose team lost touches from last
#                 season: Chase Brown 2024, Bhayshul Tuten 2026
#   WRTE_STARTED  floor: a receiver or tight end who started as a rookie (60% of the snaps, none at 50%; 6 points a game, none at 4.5): Nico Collins read $5 in 2022
#   RB_LEAD_Y     floor: a lead back in his first four years, under 25 (none at 26), on 58% of the snaps (none at 50%) at 12 points a game (none at 10) who beat his
#                 expected rush yards by .5 a carry (none at 0): Travis Etienne Jr. 2023, $211 (Oliver 2026-12-24: KTC's $631 is roughly right)
RB_LEAD_Y = 450.0
QB_FILL_IN, QB_SAT, RB_R1_BACK = 25.0, 5.0, 400.0
QB_YOUNG_JOB, RB_NEXT_JOB, WRTE_STARTED = 300.0, 120.0, 20.0
RB_PAST, RB_FOURTH_PRE = 5.0, 1.0


def summer_roles(V, R):
    """preseason floors and caps for players whose job or draft pick the rules misread (see WR_NEXT)"""
    if "e_x_l0_off_pct" not in R or "e_x_draft_pick" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); dt = pd.to_datetime(R.date); doy = dt.dt.dayofyear.values
    pre = r(doy, *PRE_IN) * (1 - r(np.nan_to_num(col(R, "e_x_team_games_cur")), 0, QB_PRE_GAMES)); ok = pre * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0)
    age, exp_ = np.nan_to_num(col(R, "age"), nan=40.0), np.nan_to_num(col(R, "exp")); best = np.fmax(col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_l1")); pick = np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0)
    rank = np.nan_to_num(col(R, "e_x_best_rank_4y"), nan=99); mv = np.nan_to_num(col(R, "e_x_moved_off")); snap, dc = col(R, "e_x_l0_off_pct"), col(R, "e_x_dc_rank")
    te = (pos == "TE") * ok * r(rank, 8, 3) * r(best, 10, 11.5) * r(snap, .6, .7) * r(age, 28, 27) * TE_STAR
    wr = (pos == "WR") * ok * (exp_ >= 1) * r(pick, 140, 100) * r(age, 26.5, 25) * r(snap, .6, .7) * r(col(R, "e_x_l0_tgt_share"), .16, .185) * r(col(R, "e_x_ppg_l0"), 8.5, 9.7) * r(col(R, "e_x_l0_yprr"), 1.5, 1.75) * WR_NEXT
    rb = (pos == "RB") * ok * mv * (dc == 1) * r(vacated(R), .11, .15) * r(best, 9, 11) * r(age, 28, 26) * RB_OPEN
    te = np.fmax(te, (pos == "TE") * ok * (exp_ >= 2) * (np.nan_to_num(dc, nan=1.0) <= 1) * r(rank, 9, 6) * r(pick, 32, 15) * r(best, 6, 7.5) * r(snap, .5, .6) * r(age, 26.5, 25.5) * TE_YOUNG)
    q2 = (pos == "QB") * ok * (dc == 2) * r(rank, 40, 30) * r(age, 32, 29) * QB2_PAST
    rb = np.fmax(rb, (pos == "RB") * ok * r(dc, 6, 3) * r(rank, 40, 30) * r(age, 30, 27.5) * RB_PAST)
    rb = np.fmax(rb, (pos == "RB") * ok * (mv == 0) * (exp_ == 1) * (np.nan_to_num(dc, nan=1.0) == 1) * r(vacated(R), .04, .07) * r(pick, 200, 165) * r(col(R, "e_x_l0_games"), 6, 10) * r(col(R, "e_x_ppg_l0"), 3, 4.8) * r(col(R, "e_x_l0_ryoe"), 0, .5) * RB_NEXT_JOB)
    wr = np.fmax(wr, np.isin(pos, ["WR", "TE"]) * ok * (exp_ == 1) * r(snap, .5, .6) * r(pick, 200, 135) * r(col(R, "e_x_ppg_l0"), 4.5, 6) * WRTE_STARTED)
    rb = np.fmax(rb, (pos == "RB") * ok * (exp_ == 1) * r(np.nan_to_num(col(R, "e_x_l0_games")), 4, 1) * r(pick, 50, 32) * RB_R1_BACK)
    rb = np.fmax(rb, (pos == "RB") * ok * (mv == 0) * (exp_ <= 3) * (np.nan_to_num(dc, nan=1.0) <= 1) * r(age, 26, 25) * r(snap, .5, .58) * r(col(R, "e_x_ppg_l0"), 10, 12) * r(col(R, "e_x_l0_ryoe"), 0, .5) * RB_LEAD_Y)
    job = np.where(np.isnan(dc), r(snap, .7, .85) * (mv == 0), dc == 1)
    q1 = (pos == "QB") * ok * job * (exp_ == 1) * r(age, 29, 27) * r(pick, 110, 64) * r(col(R, "e_x_l0_games"), 5, 9) * r(col(R, "e_x_ppg_l0"), 11, 14.5) * QB_YOUNG_JOB
    out = np.fmax(V, np.fmax(np.fmax(np.fmax(te, wr), rb), np.fmax(q1, q2)))
    if RB_DONE:
        w = (pos == "RB") * pre * r(exp_, 2, 3) * r(np.nan_to_num(col(R, "e_x_l0_games")), 4, 1) * r(rank, 45, 70) * r(pick, 50, 80) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), .01, .004)
        out = np.where(out > RB_DONE, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(RB_DONE) * w), out)
    if WRTE_DONE:
        w = np.isin(pos, ["WR", "TE"]) * pre * r(exp_, 2, 3) * r(np.nan_to_num(col(R, "e_x_l0_games")), 4, 1) * np.where(pos == "TE", r(rank, 45, 65), r(rank, 65, 90)) * r(pick, 25, 50) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), .015, .008)
        out = np.where(out > WRTE_DONE, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(WRTE_DONE) * w), out)
    if QB_SAT:
        w = (pos == "QB") * pre * (exp_ == 1) * r(pick, 45, 75) * r(np.nan_to_num(col(R, "e_x_l0_games")) * np.nan_to_num(snap), 1, .3) * ~(dc <= 1)
        out = np.where(out > QB_SAT, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(QB_SAT) * w), out)
    if QB_FILL_IN:
        gp = np.nan_to_num(col(R, "e_x_gp_cur")); w = (pos == "QB") * r(exp_, 2, 1) * r(pick, 75, 120) * r(gp, 1, 4) * r(np.nan_to_num(col(R, "e_x_ppg_cur"), nan=99.0), 13, 10)
        out = np.where(out > QB_FILL_IN, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(QB_FILL_IN) * w), out)
    if QB_NEVER:
        w = (pos == "QB") * pre * r(exp_, 1, 2) * r(rank, 55, 65) * r(np.nan_to_num(col(R, "e_x_l0_games")) * np.nan_to_num(snap), 1.5, .5) * ~(dc <= 1) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), .02, .01)
        out = np.where(out > QB_NEVER, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(QB_NEVER) * w), out)
    if RB_FOURTH:
        w = (pos == "RB") * pre * r(exp_, 2, 3) * np.where(np.isnan(dc), RB_FOURTH_PRE * r(np.nan_to_num(snap), .35, .25) * r(np.nan_to_num(out), 20, 10), np.interp(np.nan_to_num(dc), [2, 3], [0, 1])) * r(rank, 40, 55) * r(np.nan_to_num(col(R, "e_x_ppg_l0")), 6, 4.5) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), .01, .004)
        out = np.where(out > RB_FOURTH, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(RB_FOURTH) * w), out)
    if QB_CROWD:
        w = (pos == "QB") * pre * mv * ~(dc == 1) * r(exp_, 5, 4) * r(np.nan_to_num(vacated(R), nan=1.0), .08, .03) * r(np.nan_to_num(col(R, "e_x_vet_deal_cap")), .06, .02)
        out = np.where(out > QB_CROWD, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(QB_CROWD) * w), out)
    return np.where(np.isnan(V), V, out)


# (readiness loop, 2026-12-24; columns c53-c56) What a finished rookie year says. Fades in from November 1 to Christmas of the rookie year, holds through the winter and
# summer, and is gone by his team's third game of his second season. Every edge ramps. Cuts:
#   ROOK_POOR     a drafted receiver under 5.5-7 points a game over 12 games (none at 7 games): up to -65%, and ROOK_POOR2 up to -60% more from 5 down to 3.5 points.
#                 Skyy Moore 2022, Quentin Johnston 2023, Tre' Harris 2025
#   ROOK_RB_POOR  a back on under 15% of the snaps (none at 30%) who scored little and ran below expectation, or barely ran: up to -60%. Kaleb Johnson 2025
#   ROOK_QB_NONE  cap: a quarterback picked after 75 (none before 45) who never played, or (ROOK_QB_BAD share of it) scored under 6 a game (none at 10), and is not
#                 the starter. Hendon Hooker 2023, Malik Willis 2022
# Floors, for players with a team who have not moved:
#   ROOK_WR_ON    a receiver on 65% of the snaps (none at 50%) at 7 points a game (none at 5), up to ROOK_WR_UP more at 9.5. Alec Pierce 2022, Elic Ayomanor 2025
#   ROOK_TE_ON    a top-110 tight end (none at 200) at 11 points a game (none at 8). Harold Fannin Jr. 2025 was $43
#   ROOK_QB_ON    a top-64 quarterback (none at 110) at 14.5 points a game over 9 games (none at 12, 6 games), up to ROOK_QB_UP more for a first-rounder at 18.5.
#                 Tyler Shough 2025, Bo Nix 2024, Joe Burrow 2020
#   ROOK_RB_ON    a back on half the snaps (none at 35%) at 10 points a game (none at 7.5). Tyrone Tracy Jr. 2024. ROOK_RB_UP: one at 16 points (none at 10) who beat his
#                 expected rush yards by 1.8 a carry (none at .7). De'Von Achane 2023
#   ROOK_RB_ROT   a drafted back already in the rotation, 27% of the snaps (none at 15%): one injury from a job. Kimani Vidal 2024 was $3
ROOK_POOR, ROOK_QB_NONE, ROOK_WR_ON = 0.65, 10.0, 50.0
ROOK_POOR2, ROOK_RB_UP, ROOK_RB_ROT = 0.6, 1100.0, 15.0
ROOK_WR_UP, ROOK_RB_ON, ROOK_RB_POOR = 60.0, 200.0, 0.6
ROOK_QB_BAD = 0.7
ROOK_POOR_FROM = (40.0, 120.0)
#   ROOK_HURT     a receiver picked in the top 43 (none at 64) whose rookie year an injury cut to 6 games (none at 9): nothing was learned, so he keeps part of his draft
#                 price, up to ROOK_HURT1 more for a top-12 pick (none at 32). Jameson Williams $236, Wan'Dale Robinson $44 in 2023
#   ROOK_RB_CUT   a back picked in the top 110 (none at 150) at 15 points a game (none at 12) on half the snaps (none at 40%) over 8 games (none at 5). Cam Skattebo 2026
ROOK_HURT, ROOK_HURT1, ROOK_RB_CUT = 90.0, 300.0, 500.0
#   ROOK_WR_HI    a receiver picked in the top 80 (none at 130) on 60% of the snaps (none at 45%) at 13 points a game (none at 10): Tee Higgins February 2021 was $272
#   ROOK_QB_SPOT  a listed quarterback who started 6 games' worth of snaps (none at 3) at 10.5 points (none at 8.5): Shedeur Sanders 2025 was $15
#   ROOK_POOR_AT  ROOK_POOR fades out on cheap players from $120 to $40; for one under .8 yards per route (none at 1.1) only from $40 to $10. Ja'Lynn Polk 2024
ROOK_WR_HI, ROOK_QB_SPOT, ROOK_POOR_AT, ROOK_POOR_YPRR = 400.0, 25.0, (10.0, 40.0), (1.1, 0.8)
ROOK_TE_ON, ROOK_QB_ON, ROOK_QB_UP = 600.0, 300.0, 900.0


def rookie_year(V, R):
    """what a finished rookie year says, from late in it until his second season's third game (see ROOK_POOR)"""
    if "e_x_l0_off_pct" not in R or "e_x_draft_pick" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); doy = pd.to_datetime(R.date).dt.dayofyear.values; exp_ = np.nan_to_num(col(R, "exp"), nan=9)
    tg = np.nan_to_num(col(R, "e_x_team_games_cur")); live = (exp_ == 0) & (tg > 0); pick = np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0)
    g = np.where(live, col(R, "e_x_gp_cur"), col(R, "e_x_l0_games")); ppg = np.where(live, col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l0")); snap = np.where(live, col(R, "e_x_cur_off_pct"), col(R, "e_x_l0_off_pct"))
    w = np.where(exp_ == 0, np.where(doy > 240, r(doy, 305, 360), (doy < 75) * 1.0), (exp_ == 1) * np.isnan(col(R, "e_x_ppg_l1")) * (1 - r(tg, 0, 3)))
    out = V; tg_done = np.where(live, tg, 17); ryoe = np.where(live, col(R, "e_x_cur_ryoe"), col(R, "e_x_l0_ryoe"))
    if ROOK_POOR:
        k = w * (pos == "WR") * r(g, 7, 12) * r(pick, 260, 220) * r(np.nan_to_num(ppg, nan=99.0), 7, 5) * np.maximum(r(np.nan_to_num(V), *ROOK_POOR_FROM), r(np.nan_to_num(V), *ROOK_POOR_AT) * r(np.nan_to_num(col(R, "e_x_l0_yprr"), nan=9.0), *ROOK_POOR_YPRR))
        out = out * np.exp(np.log(1 - ROOK_POOR) * k + np.log(1 - ROOK_POOR2) * k * r(np.nan_to_num(ppg, nan=99.0), 5, 3.5))
    if ROOK_RB_POOR:
        k = w * (pos == "RB") * r(np.nan_to_num(snap), .3, .15) * r(np.nan_to_num(ppg), 6, 3.5) * np.where(np.isnan(ryoe), .7 * r(np.nan_to_num(ppg), 3, 1.5), r(ryoe, 0, -.6)) * r(tg_done, 7, 12) * np.where(np.isin(R.injury.fillna("").values, ["IR", "PUP"]), r(np.nan_to_num(g), 8, 12), r(np.nan_to_num(g), 4, 8)) * r(np.nan_to_num(V), 20, 60)
        out = out * np.exp(np.log(1 - ROOK_RB_POOR) * k)
    if ROOK_QB_NONE:
        k = w * (pos == "QB") * r(pick, 45, 75) * np.maximum(r(np.nan_to_num(g) * np.fmax(np.nan_to_num(snap), .2), 1, .3), ROOK_QB_BAD * r(np.nan_to_num(ppg, nan=99.0), 10, 6)) * ~(np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) <= 1)
        out = np.where(out > ROOK_QB_NONE, np.exp(np.log(np.maximum(out, 1e-9)) * (1 - k) + np.log(ROOK_QB_NONE) * k), out)
    if ROOK_WR_ON:
        ok = ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0)
        out = np.fmax(out, w * ok * (pos == "WR") * r(g, 7, 12) * r(snap, .5, .65) * r(ppg, 5, 7) * r(pick, 200, 135) * (ROOK_WR_ON + ROOK_WR_UP * r(ppg, 7, 9.5)))
    ok = w * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0) * (np.nan_to_num(col(R, "e_x_moved_off")) == 0)
    if ROOK_WR_HI:
        out = np.fmax(out, ok * (pos == "WR") * r(g, 7, 12) * r(snap, .45, .6) * r(ppg, 10, 13) * r(pick, 130, 80) * ROOK_WR_HI)
    if ROOK_QB_SPOT:
        out = np.fmax(out, ok * (pos == "QB") * r(np.nan_to_num(g) * np.nan_to_num(snap), 3, 6) * r(ppg, 8.5, 10.5) * ~(np.nan_to_num(col(R, "e_x_dc_rank"), nan=1) > 1) * ROOK_QB_SPOT)
    if ROOK_TE_ON:
        out = np.fmax(out, ok * (pos == "TE") * r(g, 8, 13) * r(snap, .5, .65) * r(ppg, 8, 11) * r(pick, 200, 110) * ROOK_TE_ON)
    if ROOK_QB_ON:
        out = np.fmax(out, ok * (pos == "QB") * r(g, 6, 9) * r(pick, 110, 64) * r(ppg, 12, 14.5) * ~(np.nan_to_num(col(R, "e_x_dc_rank"), nan=1) > 1) * (ROOK_QB_ON + ROOK_QB_UP * r(ppg, 16, 18.5) * r(pick, 64, 32)))
    if ROOK_RB_ON:
        out = np.fmax(out, w * ~(np.nan_to_num(col(R, "e_x_unsigned")) > 0) * (pos == "RB") * r(g, 7, 12) * np.maximum(r(snap, .35, .5) * r(ppg, 7.5, 10) * ROOK_RB_ON, r(snap, .3, .42) * r(ppg, 10, 16) * r(ryoe, .7, 1.8) * ROOK_RB_UP))
    if ROOK_RB_ROT:
        out = np.fmax(out, ok * (pos == "RB") * r(g, 5, 9) * r(snap, .15, .27) * r(pick, 260, 200) * ROOK_RB_ROT)
    if ROOK_HURT:
        hurt = np.isin(R.injury.fillna("").values, ["IR", "PUP"]) | (r(g, 9, 6) > 0)
        out = np.fmax(out, ok * hurt * (pos == "WR") * r(np.nan_to_num(g, nan=0.0), 9, 6) * r(pick, 64, 43) * (ROOK_HURT + ROOK_HURT1 * r(pick, 32, 12)))
    if ROOK_RB_CUT:
        out = np.fmax(out, ok * (pos == "RB") * r(g, 5, 8) * r(snap, .4, .5) * r(ppg, 12, 15) * r(pick, 150, 110) * ROOK_RB_CUT)
    return np.where(np.isnan(V), V, out)


# (2026-12-24) Preseason jobs and draft picks the older rules read wrong. Everything ramps; 0 turns a line off.
#   RB_WAITING  floor: a top-64 back (none at 100) before his second season whose team let another back go. A.J. Dillon 2021
#   TE_THIRD    floor: a top-64 tight end (none at 110) before his third season, his team's first tight end on 60% of the snaps (none at 50%), at 7.5
#               points a game (none at 6). Irv Smith 2021
#   WR_KEPT     floor: a receiver first on the chart, on a real deal (6% of the cap, none at 4%), at 12.5 points a game (none at 11), under 28 (none at 29),
#               whose team let another receiver go (15% of its touches, none at 8%). Christian Watson 2026
#   PICK_PAST   cap: a receiver or tight end in his fourth season or later who barely got on the field (15% of the snaps or fewer, none at 30%; 2 points a
#               game, none at 4) and has a small deal, never a top-60 receiver in the last four years (full from 85). Skyy Moore 2026
#   QB_THIRD    cap: a quarterback in his fourth season or later, third on the chart, who hardly played last season, on a small deal. Trey Lance 2025
#   RB_STARTS   floor, from three days before kickoff to his team's 3rd game (gone by the 6th): a back under 26 (none at 28) who was a backup last season (40% of the snaps,
#               none at 50%) and is now first on the chart: on 70% of the snaps (none at 60%) with 14 expected points a game (none at 11), or before his first
#               game with a 21-point game among his recent ones (and worth $25 already, none at $10). The preseason floor ended at kickoff:
#               Alexander Mattison read $360, then $35, on September 8, 2023
#   TE_PRIME    floor: a top-3 tight end of the last four years (none past 8th), first on the chart, with a 13-point season in the last two (none at 10),
#               on 70% of the snaps (none at 60%), aged 29 or less (none at 30.5). Darren Waller 2020
#   RB_AGAIN    floor: the lead back his team kept, 27.5 or younger (none at 28.5), with a 15-point season in the last two (none at 12), whose team let
#               another back go (15% of its touches, none at 8%). Chuba Hubbard 2026
#   BUST        cap: a player in his fourth season or later (none at two) who never had a useful one: outside BUST_HI at his position in each of the last four
#               years (none inside BUST_LO), under 4 points a game (none at 6), on a small deal and not first on the chart. A backup quarterback one injury
#               from a job is spared (third on the chart or lower only). It grows over the summer (BUST_DAYS) and fades over the season (BUST_FADE team
#               games). It acts only on cheap prices: full under $4 (none over $12), and in season under $2 (none over $6), because a higher price then
#               means he has just been handed work: Geno Smith October 2021, Justice Hill September 2023. Kyle Trask, Dee Eskridge 2026
#   TE_WORKS    floor: a signed starting tight end under 30 (full at 28.8), by his points a game last season (none at 6, full at 11) or 60% of that for the
#               season before. With no depth chart on file, half of last season's snaps (none at 35%) stands in for the job. Gone after two team games: this season's usage says more by then (it cost metric 26 three swaps). Pat Freiermuth 2026 was $6 at 27.7, starting, after 7.6 and 10.0 points a game
#   QB_BEEN     floor: a signed second- or third-string quarterback under 33 (full at 30) who has held a job for a full season in the last four years. Teams turn
#               to him first when the starter goes down. Zach Wilson 2026 was $1, under quarterbacks who have never had a job
#   QB_NEVER    cap, the other side: a signed backup quarterback in his sixth season or later (none at four) with no full season as a starter in four years,
#               outside the top 55 (none inside 40) in each of them and under 6 points a game (none at 10). Same season fade and price range as BUST. Trey Lance 2026
#   QB_SITS     cap: before the season, a healthy quarterback in his sixth season or later (none at four) who is listed behind another and is not on a starter's deal
#               (5% of the cap, none at 8%). He scores nothing unless someone is hurt. Gone once his team has played or he is listed first; never more than a 55% cut
#               (QB_SITS_MIN), and full only under $95 (none at $160): a dearer one is a starter who is hurt or held out (Joe Burrow September 2025, Dak Prescott 2022,
#               Deshaun Watson 2021). Justin Fields 2026 was $52
JOBS = dict(RB_WAITING=140.0, TE_THIRD=60.0, WR_KEPT=220.0, PICK_PAST=1.0, QB_THIRD=2.0, RB_STARTS=250.0, TE_PRIME=450.0, RB_AGAIN=160.0, BUST=0.1,
            TE_WORKS=60.0, QB_BEEN=4.0, QB_NEVER=0.8, QB_SITS=25.0)
QB_SITS_MIN = 0.45
BUST_FADE, BUST_DAYS, BUST_FROM, BUST_LIVE = 17, (60, 210), (12, 4), (6, 2)
BUST_LO, BUST_HI = dict(QB=37, RB=60, TE=40), dict(QB=60, RB=80, TE=55)  # best positional finish of the last four seasons; WR 62 -> 82


# RB_STARTS is a job, and an Out tag for a week in September does not lose it: the floor keeps this much of itself while he is
# Out and, before his first game, fades over his team's first three (it ended the day after week 1: Zack Moss, $250 -> $35 on
# 2023-09-12, back to $271 a week later; 2026-12-26)
RB_STARTS_OUT = 0.35


def job_notes(V, R, jobs=None):
    """preseason floors and caps for jobs the older rules misread, and a floor for a new starting back early in the season (see JOBS)"""
    if "e_x_l0_off_pct" not in R or "e_x_draft_pick" not in R: return V
    k = {**JOBS, **(jobs or {})}
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)); z = lambda c, n=0.0: np.nan_to_num(col(R, c), nan=n)
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); doy = pd.to_datetime(R.date).dt.dayofyear.values; pre = r(doy, *PRE_IN) * (1 - r(z("e_x_team_games_cur"), 0, QB_PRE_GAMES))
    ok = pre * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"]) * ~(z("e_x_unsigned") > 0); stay = z("e_x_moved_off") == 0
    age, exp_, pick, snap = z("age", 40.0), z("exp"), z("e_x_draft_pick", 260.0), z("e_x_l0_off_pct"); dc, deal, left = z("e_x_dc_rank", 1.0), z("e_x_vet_deal_cap"), np.nan_to_num(vacated(R)); ppg = z("e_x_ppg_l0")
    wrte = np.isin(pos, ["WR", "TE"])
    fl = (pos == "RB") * ok * stay * (exp_ == 1) * r(pick, 100, 64) * r(left, .07, .12) * k["RB_WAITING"]
    fl = np.fmax(fl, (pos == "TE") * ok * stay * (exp_ == 2) * (dc <= 1) * r(pick, 110, 64) * r(snap, .5, .6) * r(ppg, 6, 7.5) * (z("e_x_team_rank_l0", 9) <= 1) * k["TE_THIRD"])
    fl = np.fmax(fl, (pos == "WR") * ok * stay * (dc <= 1) * r(deal, .04, .06) * r(ppg, 11, 12.5) * r(age, 29, 28) * r(left, .08, .15) * k["WR_KEPT"])
    rank = z("e_x_best_rank_4y", 260.0); best = np.fmax(z("e_x_ppg_l0"), z("e_x_ppg_l1"))
    fl = np.fmax(fl, (pos == "RB") * ok * stay * (dc <= 1) * r(age, 28.5, 27.5) * r(best, 12, 15) * r(left, .08, .15) * k["RB_AGAIN"])
    fl = np.fmax(fl, (pos == "TE") * ok * (dc <= 1) * r(rank, 8, 3) * r(best, 10, 13) * r(snap, .6, .7) * r(age, 30.5, 29) * k["TE_PRIME"])
    tg, gp = z("e_x_team_games_cur"), z("e_x_gp_cur"); live = (doy > 245) & (z("e_x_offseason", 1) == 0) & (col(R, "e_x_dc_rank") == 1) & ~(z("e_x_unsigned") > 0) & ~np.isin(R.injury.fillna("").values, ["IR", "PUP"])
    seen = np.where(gp == 0, r(col(R, "e_x_recent_max3"), 18, 21) * r(tg, 3, 1) * np.where(tg == 0, r(V, 10, 25), 1.0), r(col(R, "e_x_cur_off_pct"), .6, .7) * r(col(R, "e_x_cur_xfp_pg"), 11, 14))
    fl = np.fmax(fl, (pos == "RB") * live * stay * r(tg, 6, 3) * (exp_ >= 1) * r(snap, .5, .4) * r(age, 28, 26) * (0.4 + 0.6 * r(pick, 220, 150)) * seen * np.where(R.injury.fillna("").values == "Out", RB_STARTS_OUT, 1.0) * k["RB_STARTS"])
    works = np.fmax(r(ppg, 6, 11), .6 * r(z("e_x_ppg_l1"), 6, 11))
    fl = np.fmax(fl, (pos == "TE") * ok * ~(z("e_x_career_over") > 0) * np.where(np.isnan(col(R, "e_x_dc_rank")), r(snap, .35, .5), dc <= 1) * r(age, 30, 28.8) * (1 - r(tg, 0, 2)) * works * k["TE_WORKS"])
    sat = (pos == "QB") * ~(z("e_x_career_over") > 0) * ~(z("e_x_unsigned") > 0) * (dc >= 1.5) * (dc < 9)
    fl = np.fmax(fl, sat * (dc <= 3.5) * r(z("e_x_qb_full_4y"), 0, 1) * r(age, 33, 30) * k["QB_BEEN"])
    out = np.fmax(V, fl)

    def cap(out, w, c): return np.where((c > 0) & (out > max(c, 1e-9)), np.exp(np.log(np.maximum(out, 1e-9)) * (1 - w) + np.log(max(c, 1e-9)) * w), out)

    out = cap(out, wrte * pre * r(exp_, 2, 3) * r(snap, .3, .15) * r(ppg, 4, 2) * r(deal, .015, .008) * r(z("e_x_best_rank_4y", 260.0), 60, 85) * r(out, 60, 30), k["PICK_PAST"])
    out = cap(out, (pos == "QB") * pre * r(exp_, 2, 3) * r(dc, 2, 3) * r(z("e_x_l0_games") * snap, 3, 1.5) * r(deal, .02, .01) * r(z("e_x_best_rank_4y", 99.0), 25, 35) * r(out, 60, 30), k["QB_THIRD"])
    lo, hi = (pd.Series(pos).map(d).fillna(n).values.astype(float) for d, n in ((BUST_LO, 62), (BUST_HI, 82)))
    when = np.where(tg > 0, 1 - r(tg, 0, BUST_FADE), r(doy, *BUST_DAYS))
    out = cap(out, when * r(exp_, 2, 4) * r((rank - lo) / (hi - lo), 0, 1) * (z("e_x_dc_rank", 9) > 1 + (pos == "QB")) * r(np.fmax(best, z("e_x_ppg_cur")), 6, 4) * r(deal, .02, .01) * np.where(z("e_x_offseason", 1) > 0, r(out, *BUST_FROM), r(out, *BUST_LIVE)), k["BUST"])
    out = cap(out, sat * when * r(exp_, 3, 5) * r(z("e_x_qb_full_4y"), 1, 0) * r(rank, 40, 55) * r(np.fmax(best, z("e_x_ppg_cur")), 10, 6) * np.where(z("e_x_offseason", 1) > 0, r(out, *BUST_FROM), r(out, *BUST_LIVE)), k["QB_NEVER"])
    sits = sat * ok * (R.injury.fillna("").values == "") * r(exp_, 3, 5) * r(deal, .08, .05) * (1 - r(tg, 0, 1)) * r(out, 160, 95) * (k["QB_SITS"] > 0)
    out = np.where(out > k["QB_SITS"], out * (np.maximum(k["QB_SITS"], QB_SITS_MIN * out) / np.maximum(out, 1e-9)) ** sits, out)
    return np.where(np.isnan(V), V, out)


def lead_wr(V, R):
    """the floor for a proven, durable #1 receiver on a bad offense (see LEAD_WR)"""
    if not LEAD_WR or "e_x_l0_off_pct" not in R or "e_x_tnow_implied_l0" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), ""); tg = np.nan_to_num(col(R, "e_x_team_games_cur"))
    age, cur, l1 = np.nan_to_num(col(R, "age"), nan=40.0), col(R, "e_x_ppg_cur"), col(R, "e_x_ppg_l1")
    l0 = np.where(np.isnan(col(R, "e_x_ppg_l0")), l1, col(R, "e_x_ppg_l0"))
    w = (pos == "WR") * r(col(R, "e_x_l0_tgt_share"), .17, .205) * r(col(R, "e_x_l0_off_pct"), .75, .85) * r(l0, 10, 11.9)
    w = w * r(l1, 10.5, 12.5) * r(col(R, "e_x_big_games"), 30, 45) * r(col(R, "e_x_tnow_implied_l0"), 23, 21) * r(age, 30.5, 29.2)
    young = .2 * r(age, 28.5, 26.5)
    w = w * r(np.nan_to_num(col(R, "e_x_inj_rate_2y"), nan=1.0) - young, .15, .07) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP", "Out"])
    w = w * np.maximum(r(np.nan_to_num(col(R, "e_x_draft_pick"), nan=260.0), 200, 100), LEAD_WR_LATE)
    form = r(cur, 7, 10.5) * r(cur / np.maximum(l0, 1), *LEAD_WR_FORM)
    w = w * (1 - r(tg, 3, 8) * (1 - form))
    return np.where(np.isnan(V), V, np.maximum(V, w * LEAD_WR))

# QB_HEIR_IN  days of the year over which the floor comes in (2026-12-26): from the week free agency opens, when the old starter signs elsewhere. It waited for
#          the league's draft day, so J.J. McCarthy fell from $322 to $26 over the spring of 2025, the months Minnesota let Sam Darnold go and kept him.
QB_HEIR_IN = (74, 100)
# HEIR_TRIED  career games of 15+ points over which the floor goes for a passer in his fourth year or later (2026-12-26): one who has had a job and lost it is a stopgap, not an
#          heir (Josh Rosen and Dwayne Haskins read $150 and $109 in April 2022); one who has only waited keeps it (Jordan Love, 2023)
HEIR_TRIED = (5, 12)


def qb_heir(V, R):
    """the floor for a first-round QB who has just been handed the job (see QB_HEIR)"""
    if "e_x_vacated" not in R or "e_x_draft_pick" not in R: return V
    V = np.asarray(V, dtype=float); r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    pos = R.pos.values if "pos" in R else np.full(len(V), "")
    exp_ = np.nan_to_num(col(R, "exp"), nan=0); doy = pd.to_datetime(R.date).dt.dayofyear.values
    who = (pos == "QB") * ((exp_ >= 1) & (exp_ <= 4)) * r(col(R, "e_x_draft_pick"), 64, 32) * (1 - np.where(exp_ >= 3, r(np.nan_to_num(col(R, "e_x_big_games")), *HEIR_TRIED), r(np.nan_to_num(col(R, "e_x_big_games")), 17, 25)))
    who = who * ~(np.nan_to_num(col(R, "e_x_career_over")) > 0)
    summer = r(col(R, "e_x_vacated"), .15, .21) * r(doy, *QB_HEIR_IN)
    season = (np.nan_to_num(col(R, "e_x_dc_rank"), nan=9) == 1) * r(doy, 213, 244) * (1 - np.clip(np.nan_to_num(col(R, "e_x_team_games_cur")) / PRE_GAMES, 0, 1))
    w = who * np.maximum(summer, season) * ~np.isin(R.injury.fillna("").values, ["IR", "PUP"])
    return np.where(np.isnan(V), V, np.maximum(V, w * (QB_HEIR + QB_HEIR_NEW * (1 - r(col(R, "e_x_big_games"), 4, 10)))))


# (readiness loop, rookie / pick group, 2026-12-14; columns c34 / c36 / c42 / c95 / c96: does a startup-draft pick's or
# a pickup's value years later still rank them by how their careers went) Over the summer a proven veteran keeps a
# small value: a player with top-12 finishes at his position in the last six seasons can still win a job, sign
# somewhere or come back from injury, so the cheap veterans are ordered by that record instead of all tied at $0-1
# (before it, about half of the startup picks four years on sat there, Aaron Rodgers $0.3 in Aug 2024 and Dalvin Cook
# $1 among them). Floor = OFF_VET_FLOOR x a ramp over 0 -> OFF_VET_TOP12 top-12 finishes x the summer: in over the
# OFF_VET_IN days before the NFL draft (as summer_weight), out over the OFF_VET_KO days before kickoff, so it never
# steps and is gone by the season (the league bids $0 on these veterans in September: Zach Ertz, Mike Gesicki, Jonnu
# Smith 2024, Tyler Lockett, DeAndre Hopkins 2025). A backup's drop off the floor is slowed like any backup's
# (backup_smooth). $10 is Oliver's veteran cap (2026-12-13: "veteran floors: KTC is right, $10 or less").
OFF_VET_FLOOR, OFF_VET_TOP12, OFF_VET_IN, OFF_VET_KO = 10.0, 2.0, 90, 30


def off_vet_floor(V, R):
    from .faab_features import KO, NFL_DRAFT
    V = np.asarray(V, dtype=float)
    t12 = np.nan_to_num(np.clip(np.asarray(col(R, "e_x_top12_6y"), float) / OFF_VET_TOP12, 0, 1))
    d = pd.to_datetime(R.date).dt.normalize(); y = d.dt.year
    nd = pd.to_datetime(y.map(NFL_DRAFT)); ko = pd.to_datetime(y.map(lambda v: KO.get(v)))
    up = np.where(nd.notna().values, np.clip(((d - nd).dt.days.values + OFF_VET_IN) / OFF_VET_IN, 0, 1), 0.0)
    down = np.where(ko.notna().values, np.clip((ko - d).dt.days.values / OFF_VET_KO, 0, 1), 0.0)
    return np.where(np.isnan(V), V, np.maximum(V, OFF_VET_FLOOR * t12 * np.nan_to_num(up) * np.nan_to_num(down)))


# (readiness loop, cuts group, 2026-12-14; columns c18 / c21 / c24 / c27: does a dropped player's value, at the drop and
# up to two years on, rank the cut players by what they went on to score) At the bottom of the board the value carries
# no order: among dropped players worth under $5 the value's Spearman with what they scored is 0.03, while the latest
# season's PPG / expected points is 0.6-0.7. A fringe player is worth what his latest production or his upside says,
# not a coin flip between $0 and $1: a veteran is a cheap fill-in in proportion to the points he scores (or the
# expected points of his touches and targets), a young drafted player on his draft capital (what the league's waiver
# bids track for backups). Floor = FRINGE_FLOOR x the larger of a production ramp (PPG / xFP per game, this season by
# games played else last season, two seasons ago at FRINGE_L1; from FRINGE_PPG[0] to full at FRINGE_PPG[1]) and an
# upside ramp (FRINGE_UP x full through year 2, gone by year 4, x NFL pick 100 -> gone by 290); a retired player gets
# only FRINGE_RET x the production ramp, an unsigned one at most the $4 unsigned cap. It only raises (max), stays under Oliver's $10 veteran cap, and is
# too small to move a trade's sides. It runs after READY and before the WAIVER stage (FRINGE_AT), so the waiver
# stage's in-season pricing of cheap players still applies on top: placed last it cost waiver metrics 17 / 21 (the
# league bids $0 on producing veterans in season). Rule-row scoreboard on main a3d3b6d8: columns 33 -> 36 (+c20 c25
# c28), metrics 31 held, all calls and the O-Score must pass; c18 .493 -> .510, c21 .490 -> .548, c24 .382 -> .463,
# c27 .235 -> .260.
FRINGE_AT = "waiver"
# (2026-12-14, second pass) A player out of the league (career_over) is worth very little (Oliver 2026-12-13), but not
# all the same: the one who scored more last time out is the likelier late signing / camp body, so he keeps up to
# FRINGE_RET ($1, under the $4 unsigned ceiling) on the same production ramp. Two years after a cut, 204 of the 229
# dropped players valued $0 were out of the league, tied, while their last production ranked what they had scored at
# 0.73. Rule-row scoreboard on main 81b3ed85: columns 39 -> 41 (+c24 c35), metrics 32/43 held, calls + O-Score pass.
FRINGE_RET = 1.0
FRINGE_PULL = 0.0   # off: tested 2026-12-14, a pull of cheap non-producers down toward the floor (0.45 cost c12)
FRINGE_LATE, FRINGE_LATE_G = 0.0, (11.0, 15.0)
# (2026-12-14, third pass) Late in the season (team games 11 -> full by 15) a cheap player's value (full under $15, gone
# by $60) is pulled toward what his season PPG is worth at his position (READY's frozen PPG curve, term pg_all): by
# then most of a season is in, the best read on a fringe player, and the trade deadline has passed. At the end of the
# season dropped players' $5-100 values ranked what they went on to score at .34-.38, their season PPG at .61-.64.
# Rule-row scoreboard on main a780bf2f: columns 41 -> 42 (+c19), metrics 32/43 held, calls + O-Score must pass;
# waiver 17 .255 -> .270, 21 .234 -> .246, c18 .510 -> .542.
FRINGE_LATE_PG, FRINGE_LATE_V = 0.8, (15.0, 60.0)
# (2026-12-14, fourth pass) $7 -> $9 and full at 12 PPG instead of 14 (+c26 on main da13b83a, nothing lost).
FRINGE_FLOOR, FRINGE_PPG, FRINGE_L1, FRINGE_UP, FRINGE_EXP, FRINGE_PICK = 9.0, (2.0, 12.0), 0.7, 0.5, (2.0, 4.0), (100.0, 290.0)


# FRINGE_OLD, FRINGE_DEEP  (forty-second round, 2026-12-30) the production part of the floor goes for a player near 30 (none of it lost at the first age, all at the second) who is well down his team's chart (none at
#            second in line, in full from fourth): what he scored a year or two ago was for a job he no longer has, and nobody claims him as a fill-in (Ameer Abdullah, 33 and fourth in line, 2.4 points a
#            game, was $5 in December 2026). Not quarterbacks: the third one still starts some day
FRINGE_OLD, FRINGE_DEEP = (26.0, 30.0), (2.0, 4.0)


def fringe_floor(V, R):
    V = np.asarray(V, dtype=float)
    c_ = lambda n: np.nan_to_num(np.asarray(col(R, n), float))
    w = np.clip(c_("e_x_gp_cur") / 4.0, 0, 1)
    prod = np.maximum(w * np.maximum(c_("e_x_ppg_cur"), c_("e_x_cur_xfp_pg")) + (1 - w) * np.maximum(c_("e_x_ppg_l0"), c_("e_x_l0_xfp_pg")),
                      FRINGE_L1 * c_("e_x_ppg_l1"))
    s_p = np.clip((prod - FRINGE_PPG[0]) / (FRINGE_PPG[1] - FRINGE_PPG[0]), 0, 1)
    dp = np.asarray(col(R, "e_x_draft_pick"), float); dp = np.where(np.isnan(dp), 999.0, dp)
    ex = np.asarray(R["exp"], float) if "exp" in R else c_("exp")
    s_u = FRINGE_UP * np.clip((FRINGE_EXP[1] - np.nan_to_num(ex, nan=99)) / (FRINGE_EXP[1] - FRINGE_EXP[0]), 0, 1) \
        * np.clip((FRINGE_PICK[1] - dp) / (FRINGE_PICK[1] - FRINGE_PICK[0]), 0, 1)
    if FRINGE_OLD: s_p = s_p * np.where(R.pos.values == "QB", 1.0, 1 - np.clip((np.nan_to_num(col(R, "age"), nan=26.0) - FRINGE_OLD[0]) / (FRINGE_OLD[1] - FRINGE_OLD[0]), 0, 1) * (np.clip((np.nan_to_num(col(R, "e_x_dc_rank"), nan=1.0) - FRINGE_DEEP[0]) / (FRINGE_DEEP[1] - FRINGE_DEEP[0]), 0, 1)))
    ret = np.clip(c_("e_x_career_over"), 0, 1)
    fl = FRINGE_FLOOR * np.maximum(s_p, s_u) * (1 - ret) + FRINGE_RET * s_p * ret
    fl = np.where(c_("e_x_unsigned") > 0, np.minimum(fl, UNSIGNED_CAP), fl)
    if FRINGE_PULL > 0 or FRINGE_LATE > 0:      # below 2 x FRINGE_FLOOR the value is also pulled toward the floor (down for no output)
        late = FRINGE_LATE * np.clip((c_("e_x_team_games_cur") - FRINGE_LATE_G[0]) / (FRINGE_LATE_G[1] - FRINGE_LATE_G[0]), 0, 1)
        lam = np.clip(FRINGE_PULL + late, 0, 1) * np.clip((2 * FRINGE_FLOOR - V) / FRINGE_FLOOR, 0, 1)
        return np.where(np.isnan(V), V, np.maximum(fl, (1 - lam) * V + lam * fl))
    out = np.where(np.isnan(V), V, np.maximum(V, fl))
    if FRINGE_LATE_PG > 0:   # late in the season a cheap player's value is pulled toward what his season PPG is worth
        pg = ready_terms(np.where(np.isnan(out), 1.0, out), R)["pg_all"]
        lv = np.log(np.maximum(np.nan_to_num(out, nan=1.0), .5))
        gate = np.clip((np.log(FRINGE_LATE_V[1]) - lv) / (np.log(FRINGE_LATE_V[1]) - np.log(FRINGE_LATE_V[0])), 0, 1)
        late = np.clip((c_("e_x_team_games_cur") - FRINGE_LATE_G[0]) / (FRINGE_LATE_G[1] - FRINGE_LATE_G[0]), 0, 1)
        out = out * np.exp(FRINGE_LATE_PG * late * gate * np.nan_to_num(pg))
    return out


# (readiness loop 2026-12-14, waiver thread + cuts thread; metric 18: does the value rank the waiver bids over $0) A
# cheap in-season player is priced by the league on what bidders chase: youth (first three years), a TE or WR who is
# getting the targets (season PPG, share of his team's top games), a WR whose snap share just jumped, a QB with good
# games; and marked down for a cheap veteran WR (8+ years fading in from 4), a big-game veteran RB already passed over,
# a QB whose best recent game is low. Every term is gated to the season (team has played) and to cheap values (c:
# $100 -> full at $20, n: $40 -> full at $8), so summer and August trades are untouched. Runs right after READY.
# Term set from the waiver thread's guarded search (readiness_loop/waiver_18_termset_2026-12-14.json, in-season
# terms only). Rule rows of main 1d30a43c with TE:pg_cheap .25 -> .15 and WR:old -0.03: 18 .240 -> .260 (met),
# nothing lost, calls + O-Score must pass. Empty dict = off.
BID: dict = {
    "WR:exp_lo:ni": 0.1, "TE:ppg:ni": 0.4, "QB:exp_lo:ni": 0.2, "WR:vet:ci": -0.2, "WR:tgs:ni": 0.2, "QB:good:ci": 0.4,
    "TE:tgs:ni": 0.1, "RB:big:ni": -0.1, "WR:l0hi:ci": 0.1, "WR:jump:ni": 0.4, "QB:rmaxlo:ni": -0.4, "TE:ppg:ci": 0.1,
}


def bid_terms(V, R):
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    c = lambda n: np.asarray(col(R, n), float)
    lv = np.log(np.maximum(np.nan_to_num(np.asarray(V, float), nan=1.0), .5))
    ins = (np.nan_to_num(c("e_x_team_games_cur")) >= 1) * 1.0
    ex, gp = c("exp"), c("e_x_gp_cur")
    T = {"exp_lo": r(ex, 3, 0), "vet": r(ex, 4, 8), "ppg": r(c("e_x_ppg_cur"), 6, 14) * r(gp, 1, 4),
         "good": r(c("e_x_cur_good"), 0, 3), "tgs": r(c("e_x_cur_top_game_share"), .1, .4), "jump": r(c("e_x_snap_jump"), 0, .25),
         "big": r(c("e_x_big_games"), 5, 40), "rmaxlo": r(c("e_x_recent_max3"), 10, 4) * ins,
         "l0hi": r(c("e_x_ppg_l0"), 8, 14) * r(c("e_x_l0_games"), 2, 8)}
    ch, n = r(lv, np.log(100), np.log(20)), r(lv, np.log(40), np.log(8))
    return T, {"ci": ch * ins, "ni": n * ins}


def bid_adjust(V, R):
    V = np.asarray(V, dtype=float)
    T, G = bid_terms(V, R); pos = R.pos.values if "pos" in R else np.full(len(V), ""); t = np.zeros(len(V))
    for k, b in BID.items():
        P, term, g = k.split(":")
        t += b * T[term] * G[g] * (1.0 if P == "ALL" else (pos == P))
    return np.where(np.isnan(V), V, V * np.exp(t))


# te_set_qb (Oliver 2026-12-15, Colston Loveland over Tyler Warren: "his truly elite stretch at the end of last year ...
# and the fact that his team looks long term good with a set QB"): a TE in his first two NFL seasons who has already had
# 20+ point games (the elite stretch; full at 3 in two seasons) on a team with an established starting QB (the team QB's
# own value, $400 -> $1,000) is a long-term TE1 bet the league pays for. Under $1,200, fading out by $1,800 (a priced
# star already carries it). Strength 0.7 (WAIVER, gate "a").
TE_SETQB_QB = (400.0, 1000.0)    # team QB value ($): no lift with a $400 starter, full with $1,000+
TE_SETQB_G20 = (1.0, 3.0)        # 20+ PPR games in the last two seasons (playoffs not counted): none at 1, full at 3
TE_SETQB_EXP = 1.0               # NFL seasons: full through his 2nd year (exp 1), gone in his 3rd
TE_SETQB_V = (1200.0, 1800.0)    # full under $1,200, gone by $1,800


def waiver_terms(V, R):
    """({term: array}, {gate: array}) of the WAIVER stage for rows R with values V (after READY)"""
    r = lambda x, a, b: np.nan_to_num(np.clip((np.asarray(x, float) - a) / (b - a), 0, 1))
    lv = np.log(np.maximum(np.nan_to_num(np.asarray(V, float), nan=1.0), .5))
    ins = (np.nan_to_num(col(R, "e_x_team_games_cur")) >= 1) * 1.0
    if WAIVER_FADE and "date" in R:
        # (readiness loop 2026-12-14, stability 46) the in-season gate fades out over the winter blend's window after
        # the rollover (late January) instead of switching off in one step: the WAIVER stage runs after the blend
        d = pd.to_datetime(R.date).values.astype("datetime64[D]")
        for ro in rollovers().values():
            age = (d - np.datetime64(ro.date(), "D")).astype(int)
            ins = np.maximum(ins, ((age >= 0) & (age < ROLL_DAYS)) * (1 - age / float(ROLL_DAYS)))
    ex, gp, dc = col(R, "exp"), col(R, "e_x_gp_cur"), col(R, "e_x_dc_rank")
    vet = r(ex, 4, 8)
    T = {"big": r(col(R, "e_x_big_games"), 5, 40), "wr_young": r(ex, 3, 0),
         "wr_snaps_lo": r(col(R, "e_x_cur_off_pct"), .5, .2) * r(gp, 1, 4), "te_vet": vet, "qb_vet": vet,
         "qb2": np.nan_to_num(dc == 2) * 1.0, "spike": r(col(R, "e_x_recent_max3"), 8, 20),
         "rb_big_l0": r(col(R, "e_x_ppg_l0"), 8, 14) * r(col(R, "e_x_l0_games"), 2, 8)}
    l0, cur = col(R, "e_x_ppg_l0"), col(R, "e_x_ppg_cur")
    inj = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP")) * 1.0 if "injury" in R else np.zeros(len(V))
    hurt = np.isin(R.injury.fillna("").astype(str).values, ("IR", "PUP", "Out", "Doubtful")) * 1.0 if "injury" in R else np.zeros(len(V))
    T["qb_prime_slump"] = (r(col(R, "e_x_g15_3y"), 15, 30) * r(l0, 14, 18) * r(col(R, "age"), 31, 29)
                           * r(np.nan_to_num(l0) - np.nan_to_num(cur), 2, 7) * r(gp, 2, 4)
                           * (1 - hurt) * r(lv, np.log(QB_SLUMP_V[1]), np.log(QB_SLUMP_V[0])))   # a hurt QB is not in a slump: the injury rules price him (Jalen Hurts 2026, IR)
    T["te_set_qb"] = (r(col(R, "e_x_qb_base"), TE_SETQB_QB[0], TE_SETQB_QB[1]) * r(ex, TE_SETQB_EXP + 1, TE_SETQB_EXP)
                      * r(col(R, "e_x_g20_2y"), TE_SETQB_G20[0], TE_SETQB_G20[1]) * r(lv, np.log(TE_SETQB_V[1]), np.log(TE_SETQB_V[0])))
    T["te_avail"] = r(col(R, "e_x_inj_rate_2y"), .08, .2) * r(np.nan_to_num(col(R, "e_x_team_games_cur")) - np.nan_to_num(gp), 0, 2)
    T["wr_ir_fade"] = inj * r(col(R, "age"), 27, 30) * r(cur, 9, 5) * r(gp, 1, 3) * r(lv, np.log(400), np.log(150))
    c, n = r(lv, np.log(100), np.log(20)), r(lv, np.log(40), np.log(8))
    pre = (np.nan_to_num(col(R, "e_x_team_games_cur")) < 1) * 1.0
    summer = (np.isin(pd.to_datetime(R.date).dt.month.values, (5, 6, 7, 8)) * pre) if "date" in R else np.zeros(len(V))
    return T, {"c": c, "n": n, "ci": c * ins, "ni": n * ins, "sum": summer, "a": np.ones(len(V))}


def waiver_adjust(V, R):
    V = np.asarray(V, dtype=float)
    T, G = waiver_terms(V, R); pos = R.pos.values if "pos" in R else np.full(len(V), ""); t = np.zeros(len(V))
    for k, b in WAIVER.items():
        P, term, g = k.split(":")
        t += b * T[term] * G[g] * (1.0 if P == "ALL" else (pos == P))
    return np.where(np.isnan(V), V, V * np.exp(t))


# (plan step 5, 2026-12-12; Oliver: separate backups' upside from "now value" players) In season the league's waiver
# bids on a cheap depth-chart starter follow what he has done lately (failed-bid Spearman with his best game of the
# last 3: 0.50, with the value: 0.34); a starting job with no recent output is a waiver body. COLD_STARTER docks a
# cheap (under COLD_CHEAP[0] $, fading out by COLD_CHEAP[1]) first-on-the-chart player during the season by up to
# exp(-COLD_STARTER) as his best PPR game of the last three falls from COLD_REF to COLD_REF - COLD_SPAN. Raise-only
# versions (backup youth, hot starters) lifted $0 pickups and trade error: off. 0 = off.
# 0.9 -> 0.45 (readiness loop 2026-12-14, stability 46): the dock follows one game in three, so at full strength a cheap
# starter's value swung week to week with each game's points; half strength keeps the direction (waiver bids, metric 17
# held) with half the swing.
COLD_STARTER = 0.45
COLD_REF, COLD_SPAN = 15.0, 8.0
COLD_CHEAP = (150.0, 300.0)


def cold_starter(V, R):
    V = np.asarray(V, dtype=float)
    ins = np.nan_to_num(col(R, "e_x_team_games_cur")) >= 1
    cheap = 1 - np.clip((V - COLD_CHEAP[0]) / (COLD_CHEAP[1] - COLD_CHEAP[0]), 0, 1)
    rm = np.nan_to_num(col(R, "e_x_recent_max3"), nan=COLD_REF)
    t = COLD_STARTER * ins * (col(R, "e_x_dc_rank") == 1) * cheap * np.clip((rm - COLD_REF) / COLD_SPAN, -1, 0)
    return V * np.exp(t)


# (plan step 3, 2026-12-12) Each winter the inputs switch seasons on three days with no football news: the rule
# inputs at kickoff + 20 weeks (late January: the finished season becomes "last season"), the base frame's last
# completed season on Feb 1, and the league year (contracts, team, depth) on March 1. 25-36% of the board moved 5+
# rank percentiles on the first day and 14-24% on March 1. ROLL_DAYS eases all three: from the first switch until
# ROLL_DAYS after it a row's value is the log-blend of his value on his last row before the switch (known then) and
# the new one, the new one's weight rising linearly from 0 to 1. Rows without a pre-switch row in the frame are left
# alone. 0 = off.
# ROLL_LATE     (Oliver 2026-12-26, "the offseason variance is suspect") the ramp blends the prices after the readiness terms, which switch between their in-season
#               and offseason sides on the same days; before them, prices jumped in the last week of January (Joe Mixon 2022: $1,548 -> $2,068 -> $1,555)
ROLL_LATE = False
# ROLL_END      (Oliver 2026-12-27, "start working on these no news jumps") the ramp above blends the prices before the later stages, and those read the switched stats and
#               stepped in full: every late January 16 to 24 of the 120 players worth $100+ moved more than 10% overnight (Davante Adams 2024 $1,553 -> $347, Brock Purdy
#               2024 $691 -> $1,487, Drake Maye 2026 $2,296 -> $3,370). The FINISHED price is now blended too, over ROLL_END_DAYS days, for a price over the first $ of
#               ROLL_END_V (in full from the second). Not for rookies (ROLL_END_ROOK): c54 is read on February 1 and loses. Cheaper players: loses c32
ROLL_END, ROLL_END_DAYS, ROLL_END_ROOK, ROLL_END_V = True, 75, True, (100.0, 250.0)
ROLL_DAYS = 60                     # late January -> about March 22: past the March 1 switch
ROLL_AFTER = 140                   # days after kickoff (faab_features: in-season until kickoff + 20 weeks)
ROLL_SLACK = 14                    # the pre-switch row is at most this many days before it


def rollovers():
    from . import faab_frame as kp
    return {int(y): pd.Timestamp(k) + pd.Timedelta(days=ROLL_AFTER) for y, k in kp.KO.items()}


def roll_ramp(V, R, days=None):
    days = days or ROLL_DAYS
    V = np.asarray(V, dtype=float); out = V.copy()
    d = pd.to_datetime(R.date).values.astype("datetime64[D]"); sid = R.sid.astype(str).values
    for _, r in sorted(rollovers().items()):
        r = np.datetime64(r.date(), "D")
        age = (d - r).astype(int)
        win = np.flatnonzero((age >= 0) & (age < days))
        if not len(win): continue
        pre = np.flatnonzero((age < 0) & (age >= -ROLL_SLACK))
        if not len(pre): continue
        last = pd.DataFrame(dict(s=sid[pre], d=d[pre], i=pre)).sort_values("d").drop_duplicates("s", keep="last").set_index("s").i
        j = last.reindex(sid[win]).values
        ok = ~np.isnan(j); i = win[ok]; j = j[ok].astype(int)
        w = np.where((np.nan_to_num(col(R, "e_x_moved_off"))[i] > 0) | (np.nan_to_num(col(R, "e_x_career_over"))[i] > 0), 1.0, age[i] / float(days))   # a new team is news: his new price at once
        # blended on log(1 + $), so the ends are exactly the two values: a log blend floored at $0.50 held every
        # sub-$0.50 player at $0.50 for the whole window, then dropped them all at once (readiness loop 2026-12-13,
        # stability 46: 22-24% of the board moved 10+ rank points on the window's first and last Tuesday)
        out[i] = np.expm1((1 - w) * np.log1p(np.maximum(V[j], 0)) + w * np.log1p(np.maximum(V[i], 0)))
    return out


def load_params(path=None):
    p = json.load(open(path or DATA / "params.json"))
    return dict(P0, **{k: float(v) for k, v in p.items() if k in P0})


class Evidence:
    """the rows a fit reads: today's board (one row per name) and the trade/cut rows, with their structure"""

    def __init__(self, R, ev):
        self.as_of = pd.Timestamp(ev["as_of"])
        key = {(s, d): i for i, (s, d) in enumerate(zip(R.sid.values, R.date.values))}
        self.calls_date = ev.get("calls_date") or ev["as_of"]      # the league's calls are judged on the board they were about
        self.T = R[R.date == self.calls_date].drop_duplicates("name").reset_index(drop=True)
        # each group of calls on the board of the day it was made: call date -> the inputs' grid date holding it
        # (the export's choice when it kept that board, else the latest full board on or before the call date)
        from . import faab_calls as LC
        n = R.date.value_counts(); full = sorted(n.index[n >= 0.5 * n.max()]); cd = ev.get("call_dates") or {}
        self.call_boards = {}
        for d in LC.CALL_DATES:
            gd = cd.get(d)
            if gd is None or not (R.date == gd).any(): gd = max([x for x in full if x <= d] or [self.calls_date])
            self.call_boards[d] = gd
        R = R.reset_index(drop=True); self.R = R
        self.pTs = {gd: R[R.date == gd].drop_duplicates("name").index.values for gd in set(self.call_boards.values())}
        self.Ts = {gd: R.iloc[i].reset_index(drop=True) for gd, i in self.pTs.items()}
        self.mate, self.lag = links(R)
        rows = sorted({key[tuple(k)] for k in ev["cuts"]} | {key[tuple(k)] for t in ev["trades"] for s in t["sides"] for k in s["players"]})
        pos = {i: j for j, i in enumerate(rows)}
        self.pE = np.array(rows, dtype=int); self.E = R.iloc[rows].reset_index(drop=True)
        self.trades = [(t["date"], [(s["other_value"], [pos[key[tuple(k)]] for k in s["players"]]) for s in t["sides"]]) for t in ev["trades"]]
        self.cuts = np.array([pos[key[tuple(k)]] for k in ev["cuts"]], dtype=int)
        # boards the rating-page votes were asked on: board date -> the inputs' grid date holding its rows
        self.vote_dates = {str(pd.Timestamp(ev["as_of"]).date()): ev["as_of"], **ev.get("vote_dates", {})}
        self.pVR = R[R.date.isin(set(self.vote_dates.values()))].drop_duplicates(["sid", "date"]).index.values
        self.VR = R.iloc[self.pVR].reset_index(drop=True)

    def values(self, p, X=None):
        """every inputs row's value, the rules on other rows' values (post_rules) included"""
        return post_rules(apply_rules(self.R, p, X), self.R, p, self.mate, self.lag, X)

    def vote_values(self, v):
        """values of the vote rows (aligned with VR) as {(board date, sid): value}"""
        by = {}
        for (sid, d), x in zip(zip(self.VR.sid.values, self.VR.date.values), v): by.setdefault(d, {})[sid] = float(x)
        return {(bd, sid): x for bd, gd in self.vote_dates.items() for sid, x in by.get(gd, {}).items()}

    @classmethod
    def load(cls, data=DATA):
        return cls(load_inputs(data), json.load(open(Path(data) / "evidence.json")))


def trade_err(V, trades):
    """median + mean |log ratio| of the two sides' totals (each side: its players' values + FAAB/picks, +25)"""
    r = np.array([np.log((a[0] + V[a[1]].sum() + 25) / (b[0] + V[b[1]].sum() + 25)) for _, (a, b) in trades])
    return float(np.median(np.abs(r)) + np.mean(np.abs(r))), r


def far_ok_mask(ev, path=None):
    """per fitted trade: how far off (ratio - 1) it was when Oliver judged it fine although far off, NaN if he has not (data/faab_value/far_off_ok.csv: date + the
    Sleeper ids of every player in it); the far-off term leaves those out"""
    path = Path(path or DATA / "far_off_ok.csv")
    if not path.exists(): return np.zeros(len(ev.trades), bool)
    ok = {(r.date, r.sids): float(r.was_off) for r in pd.read_csv(path, dtype=str).itertuples()}
    sid = ev.E.sid.astype(str).values
    return np.array([ok.get((str(d)[:10], ";".join(sorted(sid[j] for s_ in sides for j in s_[1]))), np.nan) for d, sides in ev.trades])


def far_err(V, trades, at=FAR_AT):
    """far-off trades (Oliver, round 6: every trade he has not OK'd under 100% off): the mean, over trades, of how far
    past `at` (a ratio of the sides, +25 each) a trade's |log ratio| goes; 0 for a trade within it"""
    r = np.array([np.log((a[0] + V[a[1]].sum() + 25) / (b[0] + V[b[1]].sum() + 25)) for _, (a, b) in trades])
    return float(np.mean(np.maximum(np.abs(r) - np.log(at), 0)))


def cut_err(V, cuts):
    """cuts valued over $100 the day before, in log units above $100 (capped at 2)"""
    return float(np.mean(np.minimum(np.maximum(0, np.log(V[cuts] / 100)), 2)))


def board(R, p, as_of=None):
    """the as-of date's board: one row per name, ranked by value"""
    as_of = as_of or R.date.max()
    T = R[R.date == as_of].drop_duplicates("name").copy()
    T["V"] = with_links(R, p)[R.index.get_indexer(T.index)]
    T = T.sort_values("V", ascending=False).reset_index(drop=True)
    T["rank"] = np.arange(1, len(T) + 1)
    return T


def with_links(R, p):
    """every row's value with the rules on other rows' values (post_rules)"""
    mate, lag = links(R.reset_index(drop=True))
    return post_rules(apply_rules(R, p), R, p, mate, lag)


def call_values(ev, p):
    """{call date: name -> value}: each group of the league's calls on the board of the day it was made"""
    V = ev.values(p)
    vb = {gd: pd.Series(V[i], index=ev.Ts[gd].name.values) for gd, i in ev.pTs.items()}
    return {d: vb[gd] for d, gd in ev.call_boards.items()}


def explain(R, p, names):
    """each rule's multiplier and the stage values for the named players (what moved them, and how far)"""
    T = R[R.name.isin(names)].drop_duplicates("name").reset_index(drop=True)
    out, terms, stages = apply_rules(T, p, explain=True)
    rows = []
    for i, n in enumerate(T.name):
        t = {k: float(np.exp(v[i])) for k, v in terms.items() if abs(v[i]) > 0.005}
        rows.append(dict(name=n, **{f"${k}": round(float(v[i])) for k, v in stages.items()}, rules=dict(sorted(t.items(), key=lambda kv: -abs(np.log(kv[1]))))))
    return rows


def _norm(s): return " ".join("".join(c for c in s.lower() if c.isalnum() or c == " ").split())


def _initials(name, q):
    """q is the name's initials, the last word allowed a longer start: "cmc" Christian McCaffrey, "jsn" Jaxon Smith-Njigba"""
    w = _norm(name.replace("-", " ")).split()
    return len(w) >= 2 and len(q) > len(w) - 1 and q[:len(w) - 1] == "".join(x[0] for x in w[:-1]) and w[-1].startswith(q[len(w) - 1:])


def match_names(names, query, n=5):
    """board names for a typed query, best first: exact (ignoring case and punctuation, so "aj brown" is A.J. Brown),
else every name containing it ("Etienne" -> both), else initials ("CMC" -> Christian McCaffrey), else close spellings
("Jaxon Dart" -> Jaxson Dart). [] = no close name"""
    import difflib
    by = {}
    for x in names: by.setdefault(_norm(x), x)
    q = _norm(query)
    if q in by: return [by[q]]
    sub = [x for k, x in by.items() if q and q in k]
    ini = [x for x in by.values() if " " not in q and _initials(x, q)] if not sub else []
    return (sub or ini or [by[k] for k in difflib.get_close_matches(q, list(by), n, 0.6)])[:n]


# ------------------------------------------------------------------ fit
def objective(ev, ref, votes=None, band=True):
    """the fit's score for a parameter set: calls + 3 x trade error + 3 x cut penalty + capped votes + a light
    pull of every rule strength toward zero (a rule has to earn its strength)"""
    from . import faab_calls as LC
    first = ev.Ts[ev.call_boards[LC.CALL_DATES[0]]]
    qbs = set(first.name[first.pos == "QB"]); exp_ = pd.Series(first.exp.values, index=first.name.values) if band else None
    cache = {}
    ok_ = far_ok_mask(ev)
    far_at = np.where(np.isnan(ok_), FAR_AT, 1 + np.nan_to_num(ok_) + FAR_OK_RISE)   # an OK'd trade: only past +50 points

    def obj(p, detail=False):
        ya = p.get("youth_age", 26.0)
        if ya not in cache:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                cache[ya] = characteristics(ev.R, ya)
        V = ev.values(p, cache[ya])
        vb = {gd: pd.Series(V[i], index=ev.Ts[gd].name.values) for gd, i in ev.pTs.items()}
        c, t = LC.score({d: vb[gd] for d, gd in ev.call_boards.items()}, ref, qbs, exp=exp_)
        rc = [(n, min(x, LC.CALL_CAP)) for n, x in LC.row_calls(ev.R, V)]; c += sum(x for _, x in rc); t = t + rc
        ve = V[ev.pE]
        te, ce = trade_err(ve, ev.trades)[0], cut_err(ve, ev.cuts)
        vo = votes.loss(ev.vote_values(V[ev.pVR])) if votes is not None and len(votes.C) else 0.0
        reg = 0.02 * sum(abs(p[k]) for k in REG_KEYS)
        fo = far_err(ve, ev.trades, far_at) if W_FAROFF else 0.0
        tot = W_CALLS * c + W_TRADES * te + W_CUTS * ce + vo + reg + W_FAROFF * fo
        return dict(total=tot, calls=c, trades=te, cuts=ce, votes=vo, reg=reg, faroff=fo, tests=t) if detail else tot
    obj.cache = cache            # module constants read by characteristics() (try-rule's F.X=v) need it cleared
    return obj


def _ok(q): return q["y200"] < q["y450"] < q["y650"] < 1000


def fit(obj, starts, restarts=8, passes=3, polish=4, seed=0, log=print, workers=None):
    """coordinate search over every rule's strength within its sign-locked bounds, perturbed restarts, a polish.

    The candidates are scored over `workers` forked processes (default FIT_WORKERS: one per CPU; 1 = in this process)
    with the search's choices made in the same order as before 2026-11-10, so the fit lands on the same parameters:
    a coordinate step's 13 values of one strength are independent of each other (only that strength moves when one is
    taken), and the polish draws its random steps in the same order and re-scores any step drawn before a move from the
    moved point.

    A parameter with no BOUNDS entry is not a fitted strength: it is held at the starting point's value (Oliver,
    2026-11-10: keep the values as they are) and returned unchanged."""
    p0 = min(starts, key=obj)
    fixed = {k: v for k, v in p0.items() if k not in BOUNDS}
    if fixed:
        log(f"held (no bounds): {', '.join(f'{k}={v:g}' for k, v in fixed.items())}")
        inner = obj

        def obj(q, detail=False): return inner({**q, **fixed}, detail)
        starts = [{k: v for k, v in p0.items() if k in BOUNDS}]
    with _Scorer(obj, workers) as score:
        p = _fit(obj, score, starts, restarts, passes, polish, seed, log)
    return {k: p[k] if k in p else fixed[k] for k in p0}


def _fit(obj, score, starts, restarts, passes, polish, seed, log):
    p = min(starts, key=obj); best = obj(p); rng = np.random.default_rng(seed)
    log(f"start: total {best:.3f}")
    scale_keys = ("y200", "y450", "y650", "lvl", "vet", "vet_hi", "top_g", "spike_hi", "youth_age")

    def coord(p, best, n):
        for _ in range(n):
            for k, (lo, hi) in BOUNDS.items():
                qs = [q for q in (dict(p, **{k: float(x)}) for x in np.linspace(lo, hi, 13)) if _ok(q)]
                for q, e in zip(qs, score(qs)):
                    if e < best: best, p = e, q        # p moves only in k, so the later q are unchanged
        return p, best
    gbest, gp = best, p
    for rs in range(restarts):
        q = {k: float(np.clip(v * np.exp(rng.normal(0, 0.3)) if k in scale_keys else v + rng.normal(0, 0.25), *BOUNDS[k])) for k, v in gp.items()}
        if not _ok(q): q = dict(gp)
        q, e = coord(q, obj(q), passes)
        log(f"restart {rs + 1}: {e:.3f} (best {min(e, gbest):.3f})")
        if e < gbest: gbest, gp = e, q
    p, best = gp, gbest
    for it in range(polish):
        p, best = coord(p, best, 1)
        # 400 random steps around the current point: the noise is drawn step by step, key by key, as before (each step
        # draws one normal per strength whether it is taken or not); a batch is scored at once and, after the first
        # step that improves, the rest of the batch is rebuilt from the new point and scored again
        drawn, queue, B = 0, [], max(1, 2 * score.n)
        while drawn < 400 or queue:
            while len(queue) < B and drawn < 400:
                queue.append([rng.normal(0, 0.08) for _ in p]); drawn += 1
            batch, queue = queue[:B], queue[B:]
            qs = [{k: float(np.clip(v * np.exp(z) if k in scale_keys[:7] else v + z, *BOUNDS[k])) for (k, v), z in zip(p.items(), zs)} for zs in batch]
            ok = [j for j, q in enumerate(qs) if _ok(q)]
            es = dict(zip(ok, score([qs[j] for j in ok])))
            for j in ok:
                if es[j] < best:
                    best, p = es[j], qs[j]
                    queue = batch[j + 1:] + queue
                    break
        d = obj(p, True)
        log(f"pass {it + 1}: total {d['total']:.3f} | calls {d['calls']:.3f} ({sum(x == 0 for _, x in d['tests'])}/{len(d['tests'])} pass) "
            f"| trades {d['trades']:.3f} | cuts {d['cuts']:.3f} | votes {d['votes']:.3f}")
    return p


FIT_WORKERS = int(__import__("os").environ.get("FAAB_WORKERS", "0")) or (__import__("os").cpu_count() or 1)
_OBJ = None


def _score_one(q):
    return _OBJ(q)


class _Scorer:
    """obj over a list of parameter sets, in order: in this process (n == 1) or over a forked pool"""

    def __init__(self, obj, workers=None):
        self.obj, self.n, self.pool = obj, max(1, int(workers or FIT_WORKERS)), None

    def __enter__(self):
        global _OBJ
        if self.n > 1:
            import multiprocessing as mp
            _OBJ = self.obj; self.pool = mp.get_context("fork").Pool(self.n)
        return self

    def __exit__(self, *a):
        global _OBJ
        if self.pool is not None: self.pool.terminate(); self.pool.join()
        _OBJ = None
        return False

    def __call__(self, qs):
        if not qs: return []
        if self.pool is None or len(qs) == 1: return [self.obj(q) for q in qs]
        return self.pool.map(_score_one, qs, chunksize=max(1, len(qs) // (2 * self.n)))
