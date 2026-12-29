"""A traded pick's slot as it was knowable on the trade date, for the FAAB system's pick prices (Oliver, 2026-11-10).

A pick's number is not known until its deciding season ends. Before then it is estimable from that day's standings,
and the estimate firms up as the season is played. This mirrors what the KTC "Price paid" already does
(`acquisition.project_slot_odds` / `post_season_slot_odds`, src/lotg.py's `_pae_traded_pick_faab`), on the FAAB
system's own inputs:

  - two or more drafts out (its deciding season not next up or under way): the round's average slot price;
  - its deciding season next up, not started: odds over the slots from the original team's roster strength that day
    (the sum of its best ROSTER_TOP players' FAAB values, `faab_history.FaabIndex`), spread SLOT_SIGMA[0] = 2.75
    slots, so it is still close to the round average;
  - during the regular season: roster strength blended toward the stat that sets the order (record; under the Max PF
    rule, 2026 draft on, record for the playoff / bottom split and Max PF within the bottom four), the blend and the
    spread narrowing by week (`acquisition.roster_weight`, `SLOT_SIGMA`, fitted on 2021-25);
  - regular season over: the bottom four by the draft's rule, the playoff four over 5-8, then losers / winners of
    the semifinals over 5-6 / 7-8;
  - after the season's last week: the exact slot (the label's number).

How sure the slot is drives the fade-in (Oliver, 2026-12-10: "peter at this point is like 99% locked in 1.01 ...
why isn't his FRP valued as the 1.01"). The odds while the deciding season is next up or under way come from
simulating its remaining regular-season weeks (`simulate_odds`, SIM = True) on the real schedule, from each team's
record, points and Max PF so far: a team that cannot be caught is ~100% its slot with one week left, a close race
stays split. Before 2026-12-10 the odds put every team at its projected RANK and spread it by a width set by the week
alone (`acquisition.project_slot_odds`, SLOT_SIGMA 1.00 in week 13), so a pick 240 Max PF clear with a week to go was
57% 1.01 / 35% 1.02 and a 2nd-worst team kept a 26% share of 1.01. Each team's weekly scoring in the simulation is its
average so far shrunk toward a roster-strength prior (`SIM_K0` weeks of prior), the prior's pull ramping with how much
the roster says in the offseason (SIM_PRIOR_*). Calibrated on the 2020-25 seasons (log loss of each team's own
1st-round slot, every week 0 to the last regular-season week): 1.504 old vs 1.40 simulated; week 13 1.15 -> 1.08.

The price is the odds-weighted mean of the slot prices (the fixed weekly schedule, `faab_pick_schedule`). Nothing reads the slot the
pick eventually landed in before its order is set; the label's number is used only once it is.

Inputs are the committed exports (team_week, rookie_picks, player_additions) and the FAAB history; any piece
missing falls back to the round average (the price before 2026-11-10).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from . import acquisition as A
from . import faab_frame as kp

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ROOT / "exports"
LABEL = re.compile(r"^\s*(\d{4}) (\d)(?:\.(\d\d))?\s*(?:\(([^)]*)\))?")
ROSTER_TOP = A.ROSTER_TOP
WEEK_END_DAYS = 4          # a fantasy week is played by the Monday after its Thursday (kickoff + 7 (w - 1) + 4)

# Slot odds by simulating the rest of the regular season (2026-12-10); False = the rank-and-width projection before it.
SIM = True
SIM_N = 4000              # simulated seasons per (draft, date); common random numbers per (draft, weeks played), so a
                          # pick's odds move smoothly day to day and every build gives the same values
SIM_K0 = 16.0             # weeks of roster-strength prior behind each team's scoring average (fitted 2020-25: 12-32 flat)
SIM_CV = 0.17             # a team's weekly points spread, as a share of the league's weekly average
SIM_RHO = 0.85            # weekly points vs Max PF correlation
SIM_MAX_RATIO = 1.25      # league Max PF / points when no week is played yet
# the roster prior's pull (z of top-15 roster strength x SIM_CV x this) ramps with the calendar's information, never
# steps: 0 on Jan 1 of the deciding season (the round average the day before), 0.2 from Feb 1 (winter rosters still
# change: fitted 0.2 Jan-Jun), up to 0.5 at kickoff (fitted 0.4-0.5 Aug-Sept and in season)
SIM_PRIOR_WINTER, SIM_PRIOR_SEASON = 0.2, 0.5

# Off switch: False prices every pick as before 2026-11-10 (exact slot from January of its draft year, else the
# round's average) — for comparisons only.
FADE_IN = True


def _week_end(season: int, week: int) -> Optional[pd.Timestamp]:
    ko = kp.KO.get(int(season))
    if ko is None:
        return None
    return pd.Timestamp(ko) + pd.Timedelta(days=7 * (int(week) - 1) + WEEK_END_DAYS)


def _last_final_week(g: pd.DataFrame, season: int) -> Optional[int]:
    """the week the season's Final ended, from its team_week rows; None until it has. The 2026+ Final runs two weeks
    (the second and third playoff weeks): with only its first in, the order is not set yet"""
    nm = g["Week Name"].astype(str)
    fin = g.loc[nm == "Final", "Week"]
    if not len(fin): return None
    if season >= 2026 and fin.nunique() < 2: return None
    return int(fin.max())


def _scheduled_last_reg(exports: Path, season: int) -> Optional[int]:
    """the last regular-season week in the league's settings (playoff_week_start - 1), or None"""
    import json
    f = Path(exports) / "raw" / f"league_{int(season)}.json"
    try:
        w = int(json.load(open(f))["settings"]["playoff_week_start"])
    except Exception:          # noqa: BLE001 - no settings: the weeks played
        return None
    return w - 1 if w > 1 else None


class SlotOdds:
    """{original team: [P(slot 1..n)]} for a draft on a date, from what was knowable that day.

    value(sid, date) -> FAAB value (or None) gives roster strength; without it the pre-season / early-season odds are
    skipped (round average) and the in-season stat alone is used from week 8."""

    def __init__(self, exports: Path = EXPORTS, value: Optional[Callable] = None, tw: Optional[pd.DataFrame] = None,
                 rp: Optional[pd.DataFrame] = None, pa: Optional[pd.DataFrame] = None):
        exports = Path(exports)
        tw = tw if tw is not None else pd.read_csv(exports / "team_week.csv", low_memory=False,
                                                   usecols=lambda c: c in ("Team", "Year", "Week", "Week Name", "Win?", "PF", "Max PF", "Opponent"))
        tw = tw.copy()
        tw["Year"] = pd.to_numeric(tw.Year, errors="coerce"); tw["Week"] = pd.to_numeric(tw.Week, errors="coerce")
        tw = tw.dropna(subset=["Year", "Week"]); tw["Year"] = tw.Year.astype(int); tw["Week"] = tw.Week.astype(int)
        tw["win"] = tw["Win?"].astype(str).str.strip().str.lower().isin(["true", "1", "yes"])
        tw["PF"] = pd.to_numeric(tw.PF, errors="coerce").fillna(0.0)
        tw["Max PF"] = pd.to_numeric(tw["Max PF"], errors="coerce").fillna(0.0)
        self.teams = sorted(tw.Team.astype(str).unique())
        self.tw = tw
        self.seasons: Dict[int, dict] = {}
        for y, g in tw.groupby("Year"):
            nm = g["Week Name"].astype(str)
            reg = g[nm.str.fullmatch(r"Week \d+")]
            semi = g[nm == "Semifinal"]
            played = int(reg.Week.max()) if len(reg) else None
            sched = _scheduled_last_reg(exports, int(y))
            self.seasons[int(y)] = dict(
                # the scheduled regular season (league settings), not the weeks played so far: mid-season the max
                # played week read as the season's end, so every pick looked post-season and locked (2026-11-14,
                # Oliver: "its not locked at 2.01")
                last_reg=max(played, sched) if (played is not None and sched is not None) else played,
                semi=int(semi.Week.iloc[0]) if len(semi) else None,
                final=_last_final_week(g, int(y)),
                reg=reg)
        rp = rp if rp is not None else pd.read_csv(exports / "rookie_picks.csv", usecols=["Year", "Number", "Original Team",
                                                                                          "Player Picked ID"], dtype={"Player Picked ID": str})
        self.orig = {(str(y)[:4], str(n).strip()): str(t) for y, n, t in zip(rp.Year, rp.Number, rp["Original Team"])
                     if isinstance(t, str) and t}
        self.orig_pid = ({(str(y)[:4], str(i).replace(".0", "")): str(t) for y, i, t in zip(rp.Year, rp["Player Picked ID"], rp["Original Team"])
                          if isinstance(t, str) and t and pd.notna(i)} if "Player Picked ID" in rp else {})
        self.value = value
        self.tenures: Dict[str, List[Tuple[pd.Timestamp, pd.Timestamp, str]]] = {}
        if pa is None and value is not None and (exports / "player_additions.csv").exists():
            pa = pd.read_csv(exports / "player_additions.csv", usecols=["Team", "Date", "Date dropped/traded", "Player ID"],
                             dtype={"Player ID": str}).rename(columns={"Player ID": "sid"})
        if pa is not None and value is not None:
            p = pa.dropna(subset=["sid"])
            st = pd.to_datetime(p.Date.astype(str).str[:10], errors="coerce")
            en = pd.to_datetime(p["Date dropped/traded"].astype(str).str[:10], errors="coerce")
            for tm, s, e, sid in zip(p.Team.astype(str), st, en, p.sid.astype(str).str.replace(r"\.0$", "", regex=True)):
                if pd.notna(s): self.tenures.setdefault(tm, []).append((s, e, sid))
        self._cache: Dict[tuple, dict] = {}
        self.exports = exports
        self._sched: Dict[int, dict] = {}

    # ---------------------------------------------------------------- the pick
    def original_team(self, label, pid=None) -> Optional[str]:
        """the team whose finish sets the pick's slot: named in a future pick's label, else the original team of the
        slot it was drafted at (the label's number, or the player later taken with it: the build's labels read
        "2026 3.??" before the deciding season)"""
        m = LABEL.match(str(label))
        if m is None: return None
        y, rn, sl, par = m.group(1), m.group(2), m.group(3), (m.group(4) or "").strip()
        if par in self.teams: return par                       # "2027 4(plehv79)": a future pick names its team
        if sl and (y, f"{rn}.{sl}") in self.orig: return self.orig[(y, f"{rn}.{sl}")]   # "2026 3.08(M. Fields)"
        if pid is not None: return self.orig_pid.get((y, str(pid).replace(".0", "")))
        return None

    # ---------------------------------------------------------------- the season on a date
    def state(self, draft_year: int, d) -> Tuple[str, int]:
        """('set' | 'post' | 'season' | 'pre' | 'far', regular-season weeks played) for draft `draft_year` on d"""
        d = pd.Timestamp(d); det = int(draft_year) - 1
        if det > d.year: return "far", 0
        s = self.seasons.get(det)
        if s is None or s["last_reg"] is None:
            # no league weeks for its deciding season yet: next up (it starts this year) or past with no data
            return ("pre", 0) if det >= d.year else ("set", 0)
        if s["final"] is not None:
            fe = _week_end(det, s["final"])
            if fe is not None and d >= fe: return "set", s["last_reg"]
        elif det < d.year and d >= pd.Timestamp(f"{det + 1}-01-15"):
            return "set", s["last_reg"]
        k = sum(1 for w in range(1, s["last_reg"] + 1) if (_week_end(det, w) or d + pd.Timedelta(days=1)) <= d)
        if k >= s["last_reg"]: return "post", k
        return ("season", k) if k > 0 else ("pre", 0)

    def _record(self, det: int, k: int):
        g = self.seasons[det]["reg"]; g = g[g.Week <= k]
        rec = {str(t): float(x.win.sum()) + float(x.PF.sum()) / 1e5 for t, x in g.groupby("Team")}
        mpf = {str(t): float(x["Max PF"].sum()) for t, x in g.groupby("Team")}
        return rec, mpf

    def roster_strength(self, d) -> Dict[str, float]:
        d = pd.Timestamp(d); out = {}
        if self.value is None: return out
        for tm, ten in self.tenures.items():
            ids = {sid for s, e, sid in ten if s <= d and (pd.isna(e) or e > d)}
            v = sorted((float(self.value(sid, d) or 0.0) for sid in ids), reverse=True)[:ROSTER_TOP]
            out[tm] = sum(v)
        return out

    def odds(self, draft_year: int, d) -> Dict[str, List[float]]:
        """{original team: [P(slot)]}; {} when the order is set, the pick is two drafts out, or nothing is known"""
        st, k = self.state(draft_year, d)
        key = (int(draft_year), pd.Timestamp(d).normalize(), st, k)
        if key in self._cache: return self._cache[key]
        det = int(draft_year) - 1; out: Dict[str, List[float]] = {}
        try:
            from .draft_capital import order_rule
            rule = order_rule(int(draft_year))
        except Exception:      # noqa: BLE001
            rule = "placement"
        if st == "post":
            rec, mpf = self._record(det, k)
            s = self.seasons[det]; sw = None
            if s["semi"] is not None and (_week_end(det, s["semi"]) or pd.Timestamp(d) + pd.Timedelta(days=1)) <= pd.Timestamp(d):
                g = self.tw[(self.tw.Year == det) & (self.tw.Week == s["semi"]) & (self.tw["Week Name"] == "Semifinal")]
                sw = [str(t) for t, w in zip(g.Team, g.win) if w]
            if SIM and self._toilet_counts(int(draft_year), rule):
                out = self.simulate_odds(int(draft_year), d, k, rule, semifinal_winners=sw)
            else:
                out = A.post_season_slot_odds(rec, mpf, int(draft_year), rule, semifinal_winners=sw)
        elif st in ("pre", "season") and SIM:
            out = self.simulate_odds(int(draft_year), d, k, rule)
        elif st in ("pre", "season"):
            rs = self.roster_strength(d)
            have = len([v for v in rs.values() if v > 0]) >= 2
            rec, mpf = self._record(det, k) if st == "season" else ({}, {})
            if have:
                rs = {t: rs.get(t, 0.0) for t in (self.teams if not rec else sorted(set(self.teams) | set(rec)))}
                out = A.project_slot_odds(rs, k, rec or None, mpf or None, rule)
            elif rec and A.roster_weight(k) == 0.0:
                out = A.project_slot_odds({t: 0.0 for t in rec}, k, rec, mpf, rule)
        self._cache[key] = out
        return out

    # ---------------------------------------------------------------- simulated odds (2026-12-10)
    def schedule(self, det: int) -> Dict[int, List[Tuple[str, str]]]:
        """{week: [(team, opponent)]} of a season's regular season: played weeks from team_week's Opponent, weeks not
        yet played from the Sleeper snapshot's matchups (rosters -> users, names matched case-blind); {} for a week
        neither has (the simulation pairs that week at random)"""
        if det in self._sched: return self._sched[det]
        import json
        out: Dict[int, List[Tuple[str, str]]] = {}
        if "Opponent" in self.tw:
            g = self.tw[self.tw.Year == det]
            for w, x in g.groupby("Week"):
                seen, pr = set(), []
                for a, b in zip(x.Team.astype(str), x.Opponent.astype(str)):
                    if a not in seen and b not in seen and a != b and b in self.teams: pr.append((a, b)); seen |= {a, b}
                out[int(w)] = pr
        snap = Path(self.exports) / "snapshot" / f"season_{det}"
        try:
            low = {t.lower(): t for t in self.teams}
            users = {u["user_id"]: str(u.get("display_name") or "") for u in json.load(open(snap / "users.json"))}
            team = {r["roster_id"]: low.get(users.get(r.get("owner_id"), "").lower()) for r in json.load(open(snap / "rosters.json"))}
            for f in sorted(snap.glob("weeks/week_*/matchups.json")):
                w = int(f.parent.name.split("_")[1])
                if out.get(w): continue
                by: Dict[int, list] = {}
                for m in json.load(open(f)):
                    t = team.get(m.get("roster_id"))
                    if t is not None and m.get("matchup_id") is not None: by.setdefault(m["matchup_id"], []).append(t)
                out[w] = [(x[0], x[1]) for x in by.values() if len(x) == 2]
        except Exception:      # noqa: BLE001 - no snapshot: random pairs
            pass
        self._sched[det] = out
        return out

    @staticmethod
    def _ramp(d, a, b) -> float:
        a, b = pd.Timestamp(a), pd.Timestamp(b)
        return float(min(max((pd.Timestamp(d) - a) / (b - a), 0.0), 1.0)) if b > a else 1.0

    def prior_pull(self, det: int, d) -> float:
        """the roster prior's strength on d (SIM_PRIOR_*): a ramp, 0 -> winter Jan -> Feb, winter -> season Jun 1 ->
        kickoff, the season value from kickoff on"""
        ko = kp.KO.get(int(det), f"{det}-09-07")
        return (SIM_PRIOR_WINTER * self._ramp(d, f"{det}-01-01", f"{det}-02-01")
                + (SIM_PRIOR_SEASON - SIM_PRIOR_WINTER) * self._ramp(d, f"{det}-06-01", ko))

    @staticmethod
    def _toilet_counts(draft_year: int, rule: str) -> bool:
        """drafts through 2024 (seasons 2020-23): the bottom four go by the FULL season's record, toilet-bowl games
        included, ties on points (Oliver 2026-12-10, "record through all 17 games (16 in 2020)"; it reproduces the
        2021-24 drafts' bottom four exactly, the regular season alone misses 2022-24). The 2025 draft fits either
        reading (record through the regular season is kept); the 2026 draft on is Max PF."""
        return rule != "max_pf" and int(draft_year) <= A.PLACEMENT_COUNTS_TOILET_BOWL_THROUGH

    def simulate_odds(self, draft_year: int, d, k: int, rule: str, semifinal_winners=None) -> Dict[str, List[float]]:
        """{team: [P(slot)]} from SIM_N simulated finishes of the deciding season's regular season (weeks k+1 .. last),
        each finish placed by the draft's rule (acquisition.post_season_slot_odds: the bottom four by record or, 2027
        draft on, Max PF; the playoff four spread over 5-8, the 2024-and-earlier toilet bowl spread included)"""
        det = int(draft_year) - 1
        s = self.seasons.get(det)
        L = (s or {}).get("last_reg") or _scheduled_last_reg(self.exports, det) or \
            next((self.seasons[y]["last_reg"] for y in sorted(self.seasons, reverse=True) if self.seasons[y]["last_reg"]), 14)
        T = sorted(set(self.teams) | (set(s["reg"].Team.astype(str)) if s else set()))
        n_t, n = len(T), SIM_N
        if n_t < 2: return {}
        ix = {t: i for i, t in enumerate(T)}
        g = s["reg"][s["reg"].Week <= k] if (s and k > 0) else None
        if g is not None and len(g):
            pf_w = g.groupby("Team").PF.agg(["sum", "count"]); mx_w = g.groupby("Team")["Max PF"].sum()
            wins = g.groupby("Team").win.sum()
            cnt = np.array([float(pf_w["count"].get(t, 0)) for t in T])
            pf0 = np.array([float(pf_w["sum"].get(t, 0.0)) for t in T]); mx0 = np.array([float(mx_w.get(t, 0.0)) for t in T])
            w0 = np.array([float(wins.get(t, 0.0)) for t in T])
            kk = np.maximum(cnt, 1.0)
            m = float(np.mean(pf0 / kk)); mr = float(np.sum(mx0) / max(np.sum(pf0), 1e-9))
            avg, ratio0 = pf0 / kk, mx0 / np.maximum(pf0, 1e-9)
        else:
            cnt = np.zeros(n_t); pf0 = np.zeros(n_t); mx0 = np.zeros(n_t); w0 = np.zeros(n_t)
            m, mr = 1.0, SIM_MAX_RATIO
            avg, ratio0 = np.full(n_t, m), np.full(n_t, mr)
        b = self.prior_pull(det, d)
        z = np.zeros(n_t)
        if b > 0 and self.value is not None:
            rs = self.roster_strength(d)
            r = np.array([rs.get(t, 0.0) for t in T], dtype=float)
            if (r > 0).sum() >= 2 and r.std() > 0: z = (r - r.mean()) / r.std()
        prior = m * (1.0 + b * SIM_CV * z)
        mu = (cnt * avg + SIM_K0 * prior) / (cnt + SIM_K0)
        ratio = (cnt * ratio0 + SIM_K0 * mr) / (cnt + SIM_K0)
        sd = SIM_CV * m
        rng = np.random.default_rng(int(draft_year) * 100 + int(k))
        W = np.tile(w0, (n, 1)); P = np.tile(pf0, (n, 1)); M = np.tile(mx0, (n, 1))
        sched = self.schedule(det)
        for w in range(int(k) + 1, int(L) + 1):
            z1 = rng.standard_normal((n, n_t)); z2 = rng.standard_normal((n, n_t))
            p = mu + sd * z1
            mx = np.maximum(mu * ratio + sd * ratio * (SIM_RHO * z1 + np.sqrt(1 - SIM_RHO ** 2) * z2), p)
            P += p; M += mx
            pairs = [(ix[a], ix[c]) for a, c in sched.get(w, []) if a in ix and c in ix]
            if len(pairs) * 2 == n_t:
                a_, c_ = np.array([x[0] for x in pairs]), np.array([x[1] for x in pairs])
            else:                                       # no schedule: random pairs, the same draws every run
                perm = rng.permuted(np.tile(np.arange(n_t), (n, 1)), axis=1)
                a_, c_ = perm[:, 0::2], perm[:, 1::2]
            if a_.ndim == 1:
                W[:, a_] += p[:, a_] > p[:, c_]; W[:, c_] += p[:, c_] > p[:, a_]
            else:
                rows = np.arange(n)[:, None]
                pa_, pc_ = p[rows, a_], p[rows, c_]
                np.add.at(W, (np.repeat(rows, a_.shape[1], 1), a_), pa_ > pc_)
                np.add.at(W, (np.repeat(rows, c_.shape[1], 1), c_), pc_ > pa_)
        full = None
        if self._toilet_counts(int(draft_year), rule):
            full = self._toilet(det, int(L), d, T, W, P, mu, sd, rng)
        return self._place(T, W + P / 1e5, M, int(draft_year), rule, full=full, semifinal_winners=semifinal_winners)

    def _toilet(self, det: int, L: int, d, T, W, P, mu, sd, rng, nb: int = 4):
        """the bottom four's full-season record (n x teams: wins + points / 1e5) after the two toilet-bowl weeks: seeds
        by regular-season record, 1 v 4 and 2 v 3, then the winners and the losers meet; a week already played on d
        counts as played (team_week's Toilet rows)"""
        n, n_t = W.shape
        W, P = W.copy(), P.copy()
        seeds = np.argsort(W + P / 1e5, axis=1, kind="stable")[:, :nb]              # worst first
        rows = np.arange(n)[:, None]
        tw = self.tw[(self.tw.Year == det) & self.tw["Week Name"].astype(str).str.contains("Toilet")]
        ix = {t: i for i, t in enumerate(T)}
        pairs = np.stack([seeds[:, [0, 3]], seeds[:, [1, 2]]], axis=1)              # n x 2 games x 2 teams
        for r in (1, 2):
            wk = L + r
            done = tw[tw.Week == wk]
            we = _week_end(det, wk)
            if len(done) and we is not None and we <= pd.Timestamp(d):
                won = np.zeros(n_t, bool); pts = np.zeros(n_t)
                for t, w, pf in zip(done.Team.astype(str), done.win, done.PF):
                    if t in ix: won[ix[t]] = bool(w); pts[ix[t]] = float(pf)
                W += won[None, :]; P += pts[None, :]
                win_of = won[pairs]
            else:
                z = rng.standard_normal((n, n_t)); p = mu + sd * z
                P[rows, pairs.reshape(n, -1)] += p[rows, pairs.reshape(n, -1)]
                pp = p[rows[:, :, None], pairs]
                win_of = np.stack([pp[:, :, 0] > pp[:, :, 1], pp[:, :, 1] > pp[:, :, 0]], axis=2)
                np.add.at(W, (np.repeat(rows, 4, 1), pairs.reshape(n, -1)), win_of.reshape(n, -1))
            if r == 1:
                winners = np.where(win_of[:, :, 0], pairs[:, :, 0], pairs[:, :, 1])
                losers = np.where(win_of[:, :, 0], pairs[:, :, 1], pairs[:, :, 0])
                pairs = np.stack([winners, losers], axis=1)
        return W + P / 1e5

    @staticmethod
    def _place(T, rec, M, draft_year: int, rule: str, playoff_teams: int = 4, full=None,
               semifinal_winners=None) -> Dict[str, List[float]]:
        """average of acquisition.post_season_slot_odds over simulated finishes (vectorised: rec / M are n x teams;
        full = the bottom four's full-season record where the toilet bowl counts)"""
        n, n_t = rec.shape
        nb = max(n_t - playoff_teams, 0)
        rank = np.argsort(np.argsort(rec, axis=1, kind="stable"), axis=1, kind="stable")     # 0 = worst record
        bottom = rank < nb
        if rule == "max_pf":
            key = np.where(bottom, M, np.inf)
            pos = np.argsort(np.argsort(key, axis=1, kind="stable"), axis=1, kind="stable")
            sig = 0.0
        elif full is not None:
            key = np.where(bottom, full, np.inf)
            pos = np.argsort(np.argsort(key, axis=1, kind="stable"), axis=1, kind="stable")
            sig = 0.0
        else:
            pos = rank
            sig = A.TOILET_BOWL_SIGMA if draft_year <= A.PLACEMENT_COUNTS_TOILET_BOWL_THROUGH else 0.0
        out = np.zeros((n_t, n_t))
        if sig > 0:
            ker = np.array([A._normal_odds(i + 1, n_t, sig, range(1, nb + 1)) for i in range(nb)])
        else:
            ker = np.eye(n_t)[:nb]
        for j in range(n_t):
            bj = bottom[:, j]
            cnt = np.bincount(pos[bj, j], minlength=nb)[:nb]
            out[j] += cnt @ ker
            if semifinal_winners:
                sw = set(semifinal_winners)
                grp = range(n_t - 2, n_t) if T[j] in sw else range(nb, nb + 2)
                for g_ in grp: out[j, g_] += (~bj).sum() / 2.0
            else:
                out[j, nb:] += (~bj).sum() / max(n_t - nb, 1)
        out /= n
        return {T[j]: list(out[j]) for j in range(n_t)}

    def price(self, label, d, slot_price: Dict[str, float], round_avg: Dict[int, float], pid=None) -> Optional[float]:
        """the odds-weighted slot price of a rounds 1-4 pick on d (before any future-draft discount), or None when the
        caller should keep its own rule (order set: the exact slot; far out / nothing known: the round average)"""
        if not FADE_IN: return None
        m = LABEL.match(str(label))
        if m is None: return None
        y, rn = int(m.group(1)), int(m.group(2))
        st, _ = self.state(y, d)
        if st in ("set", "far"): return None
        t = self.original_team(label, pid)
        if t is None: return None
        p = self.odds(y, d).get(t)
        if not p: return None
        ra = round_avg.get(rn)
        each = [slot_price.get(f"{rn}.{s:02d}", ra) for s in range(1, len(p) + 1)]
        if any(x is None or (isinstance(x, float) and np.isnan(x)) for x in each): return None
        return float(sum(a * b for a, b in zip(p, each)))


def load(exports: Path = EXPORTS, value: Optional[Callable] = None, pa: Optional[pd.DataFrame] = None) -> Optional[SlotOdds]:
    """SlotOdds on the committed exports (None when they are missing: every pick keeps the round-average rule)"""
    try:
        return SlotOdds(exports, value=value, pa=pa)
    except Exception:          # noqa: BLE001 - a missing export means the old rule, never a failed build
        return None
