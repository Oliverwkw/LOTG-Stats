"""FAAB value, just before the trait stage: a cheap player's rise waits for a second good week (readiness targets 45, 46 and c43, 2026-12-31).

One good game from a player priced under about $20 is mostly luck: he played because someone sat out, or he scored on one long play. The league waits to see it again.
So in season such a rise goes part of the way at once, and the next news about him brings the rest if it still holds.
 - A fall counts at once and in full: a bad week needs no confirming, and a man on no roster should not stay dear.
 - A new role is no luck. A better place on the depth chart, a new injury tag, or a player who is out: the price moves in full.
 - Point in time: a day's price depends on that day and the days before it. No names, no KTC, nothing about trades.
 - Everything is a ramp: the price where it starts, the weeks of the season, and the size of a wait worth keeping.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ON = True
WAIT = {"QB": 0.60, "RB": 0.55, "WR": 0.55, "TE": 0.75}      # share of a rise that waits: tight ends score on the fewest touches, so one of their weeks says least
CHEAP = (8.0, 25.0)         # in full up to the first price, none from the second
KEEP = (0.05, 0.15)         # a wait of under 5% is let go, one of 15% or more is kept whole
SEASON = (0.0, 10.0, 115.0, 135.0)      # days after the first game of the season: grows over the first two, fades over the last two
SAME = 0.002                # a smaller change is no news
FADE = 0.97                 # what is still waiting when the season ends shrinks by 3% a day
HURT = ("Out", "IR", "PUP", "Suspended", "NFI")


def _ramp(x, a, b):
    return np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))


def confirm_rise(V, R):
    """V with the rises of cheap players held back until the next news about them (see the top of this file)"""
    V = np.asarray(V, dtype=float)
    if not ON or any(c not in R for c in ("sid", "date", "pos", "injury")): return V
    from .faab_features import KO_ALL
    d = pd.to_datetime(R["date"]); y = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
    ko = pd.to_datetime(pd.Series(y).map(lambda q: KO_ALL.get(int(q), f"{int(q)}-09-08"))).values; days = (d.values - ko) / np.timedelta64(1, "D")
    day = d.values.astype("datetime64[D]").astype(np.int64); sid = R["sid"].astype(str).values; o = np.lexsort((day, sid)); s, dd = sid[o], day[o]
    same = np.r_[False, s[1:] == s[:-1]]; gap = np.r_[99, np.diff(dd)]; run = same & (gap <= 10)
    inj = R["injury"].fillna("").astype(str).values[o]; news = np.isin(inj, HURT) | (same & np.r_[False, inj[1:] != inj[:-1]])
    if "e_x_dc_rank" in R:
        rank = np.nan_to_num(np.asarray(R["e_x_dc_rank"], dtype=float), nan=5.0)[o]; news |= same & (np.r_[0.0, np.diff(rank)] < 0)
    share = pd.Series(R["pos"].values).map(WAIT).fillna(0.0).to_numpy()[o]
    a = np.where(news, 0.0, share * _ramp(days[o], *SEASON[:2]) * (1 - _ramp(days[o], *SEASON[2:]))).tolist()
    x = np.log(np.maximum(np.nan_to_num(V[o], nan=1.0), 0.5)); xs, ys, r, gaps = x.tolist(), x.tolist(), run.tolist(), gap.tolist()
    for k in range(1, len(xs)):
        if not r[k]: continue
        was = ys[k - 1] - xs[k - 1]                       # what is still waiting (0 or less)
        if a[k] <= 0 and abs(was) < 1e-9: continue
        move = xs[k] - xs[k - 1]
        if abs(move) <= SAME:
            ys[k] = xs[k] + (was if a[k] > 0 else was * FADE ** gaps[k]); continue
        left = xs[k] - ys[k - 1]
        if left * move > 0: ys[k] = ys[k - 1] + (1 - (a[k] if left > 0 else 0.0)) * left
        else: ys[k] = ys[k - 1]                           # he fell, but not below where the wait still holds him
    w = np.empty(len(V)); w[o] = np.minimum(np.array(ys) - x, 0.0)
    w = w * _ramp(-w, *KEEP) * (1 - _ramp(np.log(np.maximum(np.nan_to_num(V, nan=1.0), 0.5)), *np.log(CHEAP)))
    return np.where(w < 0, V * np.exp(w), V)
