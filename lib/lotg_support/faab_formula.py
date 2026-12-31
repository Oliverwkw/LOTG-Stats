"""Date-aware formula: the walk-forward base (`Lf`) -> V_raw, the value the general rules in faab_value start from.

On any date, using only what was known then: the base value (injured players at the best of now, just before the
injury and preseason), this season's games so far (best game at half weight), the injury report for the latest
completed week, the last league price, the rookie-draft slot's price once the rookie draft has happened. Then:

  holding-value map  isotonic map base -> league price, fit once on all owned-player evidence and stored with the
                     frozen base (trades, drafts, and the league chat's valuations x4: data/faab_value/chat_evidence.csv)
  league terms       young / old QB, old RB, the decline past each position's fade age, past top finishes
                     (half-life 2.5 seasons), a breakout this season against the established level
  floors (soft)      young players hold their rookie-slot price, a sophomore-or-younger star holds 1.6x his last
                     price, a starting QB never under $50, production rank by position (smooth in rank)
  rookies            the slot's price x how they have played, fading out by the next rookie draft
  offseason          from the stats rollover to kickoff, the end-of-season view blends into the new-season view

Moved from the research scripts (fast_board / fast_board2 / fast_board3 / faab_wf) with the logic unchanged.
Floors are soft maxima (fmax + 0.12 log1p(exp(-|a-b|/0.12))), as in the research run, so floored players keep
their own differences.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

from . import faab_frame as kp
from .faab_features import NFL_DRAFT

KO = {int(k): pd.Timestamp(v) for k, v in kp.KO.items()}
P = {'oldqb': -0.6, 'oldrb': -0.2, 'h': 2.5, 'leg_cap': 0.4, 'kappa': 1.0, 'top_lo': 1200, 'top_hi': 2200, 'young_floor': 1.0,
     'last_w': 0.6, 'rookie_w': 0.9, 'hold': 1.6, 'scale': 1.0, 'te_f': 0.5, 'age_min': 0.6, 'prime_extra': 0.0}
TOP5 = {"QB": 22.0, "RB": 18.5, "WR": 17.0, "TE": 13.0}            # approx position top-5 PPG level
FADE = {"QB": (33, 37), "RB": (29, 33), "WR": (30, 33), "TE": (30, 33)}
EXP = {"QB": 14, "RB": 9, "WR": 7, "TE": 5}                        # rookie-year PPG that holds a slot's price
# (Oliver 2026-11-23, KC Concepcion at 10 PPR/g read as beating his 1.07) the PPG that holds a slot's price rises with the
# slot: EXP_TOP at the 1.01, falling linearly to EXP by the last pick of round EXP_ROUNDS (EXP from there on). A first-
# round pick is drafted to start; a late-round pick only has to show he belongs. EXP_TOP = EXP: off.
EXP_TOP = {"QB": 16, "RB": 14, "WR": 12, "TE": 7}   # QB / TE lower (Oliver 2026-11-23): they take a while to adjust and break out
EXP_ROUNDS, EXP_TEAMS = 2, 9
TIER_R, TIER_V = [1, 3, 6, 10, 16, 22], [2000, 2000, 1500, 1000, 500, 0]
TAU = 20.0
CRED_MIN = 0.35


def smax(a, b, t=0.12):
    a = np.asarray(a, float); b = np.asarray(b, float)
    return np.fmax(a, b) + t * np.log1p(np.exp(-np.abs(a - b) / t))


NFLV_INJ = True                                  # 2020-25 injury status from nflverse (False = the league's player_week flag)
NFLV_IR = ("R01", "R47", "R48", "R49")           # nflverse reserve codes read as IR
NFLV_PUP = ("R04", "R05", "R27")                 # ... and as PUP / NFI
NFLV_COVID = "R59"                               # the reserve / COVID-19 list


def weeks_done(date):
    s = max(y for y, k in KO.items() if k <= date + pd.Timedelta(days=200))
    return s, int(np.clip((date - KO[s]).days // 7 + (1 if (date - KO[s]).days % 7 >= 5 else 0), 0, 18)) if date >= KO[s] else 0


def yqb(d, size): return np.where(d.pos.values == "QB", size * np.clip((29 - d.age.fillna(30).values) / 1.5, 0, 1), 0.0)
def oldqb(d, size): return np.where(d.pos.values == "QB", size * np.clip((d.age.fillna(30).values - 35) / 3, 0, 1), 0.0)
def old_rb(d, size): return np.where(d.pos.values == "RB", size * np.clip((d.age.fillna(25).values - 28.5) / 1.5, 0, 1), 0.0)


def yqb_exp(d, size):
    """the young-QB discount is about an unproven track record, not age: full for a QB's first two seasons, half in
    his third, none after"""
    return yqb(d, size) * np.clip((3 - d.exp.fillna(0).values) / 2, 0, 1)


STARTUP_SEASON = 2020    # the startup draft priced veterans and rookies on one board: not a rookie-draft price
# (Oliver 2026-11-23, TreVeyon Henderson: Out/IR after six healthy games of a shrinking role took his base from $220
# back to $1,036, his 2025-only value) an injured player's base hides this season's games (c_ppg/c_gp) so a partial
# game does not count against him; that hides a season's evidence once he has a sample. They stay hidden only while he
# has fewer than INJ_SEASON_G games this season (a camp or early injury). 99 = always hidden (the old behaviour).
INJ_SEASON_G = 4
PRE_FULL, PRE_NONE = 5, 8      # an injured player's preseason value: full weight to 5 games played, none from 8
# (5, not 4: Terry McLaurin, hurt after 5 games, keeps Oliver's 2026-11-24 "up from $40" call; Herbert, 10 games, none)
# (Oliver 2026-12-25) a young player's draft price fades over his third season as games are played, not over the offseason
# before it. The floor used to end when a second year of experience was added in February, so the base of Trevor Lawrence
# went $1,265 -> $400 and Marvin Harrison Jr. $1,780 -> $495 between February and June with no game played. In year 3 it
# is his draft price x how he has produced, and it is gone after YEAR3_GAMES games; the third-year discount on the model's
# value phases in over the same games. How he has produced = his PPR a game last season (the year before if he missed it),
# handing over to this season's as he plays, from nothing at YEAR3_PPG's first number to all of it at the second: a player who
# has shown nothing in two years gets no third-year grace (J.J. McCarthy, Xavier Legette). A back gets YEAR3_RB of it: his
# third year is already half of a short prime, so his draft slot says less by then. YEAR3_GAMES 0 = off.
YEAR3_GAMES = 7
YEAR3_PPG = {"QB": (12.0, 18.0), "RB": (8.0, 14.0), "WR": (8.0, 14.0), "TE": (6.0, 10.0)}
YEAR3_RB = 0.3
UNDRAFTED_PICK = 300.0     # NFL overall pick an undrafted rookie counts as (past the 7th round)


def bye_weeks(roster) -> dict:
    """{team: set of regular-season weeks with no weekly-roster rows}: nflverse publishes no roster for a team's bye
    week, so a week between its first and last listed week with no rows is a bye"""
    out = {}
    for tm, g in roster.dropna(subset=["team"]).groupby("team"):
        wk = set(g.week.astype(int))
        out[tm] = {w for w in range(min(wk), max(wk) + 1) if w not in wk}
    return out


def reserve_codes(res):
    """the reserve code of each RES row (gsis_id, week, status_description_abbr). Early 2020 rows, and a few later ones, carry no
    code or still the active one (Marlon Mack, Achilles, weeks 2-6 of 2020): they take the code the same stay on reserve gets
    in its first coded week. A stay that never gets one stays unknown."""
    r = res[["gsis_id", "week"]].assign(code=res.status_description_abbr.where(~res.status_description_abbr.isin(["A01"])), at=np.arange(len(res)))
    r = r.sort_values(["gsis_id", "week"], kind="stable")
    gap = r.week - r.groupby("gsis_id").week.shift()
    stay = (gap.isna() | (gap > 2)).cumsum()                     # one missing week inside a stay is a bye
    r["code"] = r.groupby(stay).code.bfill()
    # (2026-12-26, Travis Etienne Jr. week 16 of 2021) a COVID week in the middle of a stay on injured reserve is still that stay:
    # his tag vanished for one week and his price went $597 -> $1,483 -> $554
    before = r.code.where(r.code != NFLV_COVID).groupby(stay).ffill()        # (what came before only: nothing from later weeks)
    r["code"] = r.code.where(~((r.code == NFLV_COVID) & before.isin(NFLV_IR + NFLV_PUP)), before)
    return pd.Series(r.sort_values("at").code.values, index=res.index).astype(str)


def coded_by_report(res, code, rep):
    """(2026-12-26, Deebo Samuel Sr. weeks 1-3 of 2020) a stay on reserve that never gets a code is injured reserve when the
    injury report listed him, with an injury and Out or Doubtful, in its first week or the one before. The rest stay unknown."""
    r = res[["gsis_id", "week"]].assign(code=np.asarray(code), at=np.arange(len(res))).sort_values(["gsis_id", "week"], kind="stable")
    gap = r.week - r.groupby("gsis_id").week.shift(); stay = (gap.isna() | (gap > 2)).cumsum()
    first = r.groupby(stay).week.transform("min").astype(int)
    out = rep[rep.report_status.isin(["Out", "Doubtful"]) & rep.report_primary_injury.notna()]
    hurt = set(zip(out.gsis_id.astype(str), out.week.astype(int)))
    listed = np.array([(g, w) in hurt or (g, w - 1) in hurt for g, w in zip(r.gsis_id.astype(str), first)], dtype=bool)
    blank = r.code.isin(["nan", "None", ""]).values
    r["code"] = np.where(blank & listed, NFLV_IR[0], r.code)
    return pd.Series(r.sort_values("at").code.values, index=res.index).astype(str)


def missed_hurt(rep, roster):
    """injury-report rows of a player listed Questionable with an injury who was then inactive on game day: he missed the game
    hurt, the same as one ruled Out before it. Without it the tag vanished in the middle of an absence (Brock Purdy, week 9
    of 2025) or came a week late (George Pickens, week 14 of 2024)."""
    ina = roster[roster.status == "INA"]; ina = set(zip(ina.gsis_id.astype(str), ina.week.astype(int)))
    ok = (rep.report_status == "Questionable") & rep.report_primary_injury.notna()
    return ok & np.array([(g, w) in ina for g, w in zip(rep.gsis_id.astype(str), rep.week.astype(int))], dtype=bool)


def carry_through_byes(t, res, byes):
    """(Oliver 2026-12-14, "are byes handled correctly?") the weekly status rows plus, for a player on IR / PUP / Out /
    Doubtful in the week before his team's bye, the same status in the bye week(s): nflverse has no roster or injury
    report for a bye week, so without this an injured player read as healthy for that one week (Aaron Rodgers 2023,
    IR: $34 -> $8 -> $34; Marquise Brown 2024, IR: $137 -> $35 -> $132) and the weeks-out run restarted after it"""
    if not len(t) or not byes:
        return t
    team = res.assign(gsis=res.gsis_id.astype(str), week=res.week.astype(int)).drop_duplicates(["gsis", "week"]).set_index(["gsis", "week"]).team
    add = []
    for g, w, st, bp in t[["gsis", "week", "injury_status", "body_part"]].itertuples(index=False):
        tm = team.get((g, w))
        if tm is None:
            continue
        b = w + 1
        while b in byes.get(tm, ()):
            add.append((g, b, st, bp)); b += 1
    if not add:
        return t
    a = pd.DataFrame(add, columns=["gsis", "week", "injury_status", "body_part"])
    out = pd.concat([t, a], ignore_index=True)
    out["rk"] = out.injury_status.map({"IR": 0, "PUP": 1, "Out": 2, "Doubtful": 3})
    return out.sort_values(["gsis", "week", "rk"]).drop_duplicates(["gsis", "week"])


class Formula:
    """V_raw on any date from the base timeline TL (sid, date, Lf, a_y and the frame columns)"""

    def __init__(self, TL, PA, rookie_picks, evidence, seasons, player_week, injury_tracker, wk_dir=None, holding=None):
        TL = TL.copy(); TL["date"] = pd.to_datetime(TL.date); TL["sid"] = TL.sid.astype(str)
        self.TL = TL.drop_duplicates(["sid", "date"]).sort_values(["sid", "date"])
        self._hist = {s_: (g.date.values, g.Lf.values) for s_, g in self.TL[["sid", "date", "Lf"]].groupby("sid")}
        n = self.TL.groupby("date").size(); self.GRID = sorted(n.index[n >= 0.5 * n.max()])
        self._by_date = {d: g for d, g in self.TL.groupby("date")}
        cg = self.TL.groupby("date").c_gp.apply(lambda x: x.notna().mean())
        self.C_MAX = float(cg.max()); cg = cg / cg.max()
        self.ROLL = [g for g, p in zip(cg.index[1:], cg.values[1:]) if p < 0.03 and cg[cg.index < g].iloc[-1] >= 0.03]
        pa = PA.copy(); pa["d"] = pd.to_datetime(pa.Date.astype(str).str[:10]); pa["sid"] = pa.sid.astype(str)
        self.DR = pa[pa["Addition type"] == "Draft"].sort_values("d")
        self.DRAFT_DAY = self.DR.groupby("Season").d.min(); self.DRAFT_DAY.index = self.DRAFT_DAY.index.astype(int)
        # rookie-draft slot of each young player, and the league's slot prices (drafts before a date)
        dr = pa[pa["Addition type"] == "Draft"].assign(Season=lambda x: x.Season.astype(str))
        rp = rookie_picks[rookie_picks.Number.astype(str).str.fullmatch(r"\d\.\d\d")].assign(Year=lambda x: x.Year.astype(str))
        self.m = rp.merge(dr[["Player", "Season", "sid", "Price paid (FAAB)"]], left_on=["Player Picked", "Year"], right_on=["Player", "Season"], how="left")
        # a rookie's league draft price as his NFL draft capital predicts it (for the days between the NFL draft and
        # the league's rookie draft): each rookie class's prices against NFL overall pick
        dov = self.TL.drop_duplicates("sid").set_index("sid")
        rk = self.DR[(self.DR.Season.astype(int) == self.DR.sid.map(dov.dyear).values) & (self.DR.Season.astype(int) > STARTUP_SEASON)].copy()
        rk["dovr"] = rk.sid.map(dov.dovr).fillna(UNDRAFTED_PICK).values; self.ROOKIE_DR = rk.dropna(subset=["Price paid (FAAB)"])
        self._xdp = {}
        self.SLOT_OF = self.m.dropna(subset=["sid"]).assign(sid=lambda x: x.sid.astype(str)).drop_duplicates("sid", keep="last").set_index("sid").Number
        E = evidence.copy(); E["date"] = pd.to_datetime(E.date); E["sid"] = E.sid.astype(str); self.E_ALL = E
        # past finishes for the legacy term: positional rank among 8+ game seasons, historic years
        X = seasons[seasons.games >= 8].copy()
        X["prank"] = X.groupby(["season", "position"]).ppg.rank(ascending=False)
        fifth = X[X.prank == 5].set_index(["season", "position"]).ppg
        X["historic"] = X.ppg >= 1.25 * pd.Series(list(zip(X.season, X.position))).map(fifth).values
        X["pts"] = np.select([X.prank <= 1, X.prank <= 3, X.prank <= 6], [1.0, 0.6, 0.3], 0.0) + 0.5 * X.historic
        X["pts2"] = X.pts + np.where((X.prank > 6) & (X.prank <= 12), 0.15, 0.0)
        self.LEG2 = {g: dd[["season", "pts2"]].values for g, dd in X[X.pts2 > 0].groupby("player_id")}
        self.PW = player_week; self.TRK = injury_tracker[injury_tracker.injury_status.isin(["IR", "PUP", "Out", "Doubtful"])]
        self.wk_dir = wk_dir or kp.CACHE
        self._wk = {}
        self._hold = holding
        self._recal_fn = self.recal()

    # ---- inputs on a date
    def _wkfile(self, s):
        if s not in self._wk:
            w = pd.read_csv(self.wk_dir / f"wk_{s}.csv", low_memory=False, usecols=["player_id", "position", "week", "season_type", "fantasy_points_ppr"])
            self._wk[s] = w[w.season_type == "REG"]
        return self._wk[s]

    def _memo(self, name, key, fn):
        """fn() once per key (the pieces below are functions of the season and weeks played, or of the drafts held:
        most grid dates share them); a copy, so a caller can never change the stored one"""
        m = self.__dict__.setdefault("_memo_" + name, {})
        if key not in m: m[key] = fn()
        return m[key].copy()

    def rob_at(self, date):
        s, n = weeks_done(date)
        return self._memo("rob", (s, n), lambda: self._rob(s, n))

    def _rob(self, s, n):
        w = self._wkfile(s); w = w[w.week <= n]
        return w.groupby("player_id").fantasy_points_ppr.apply(lambda s_: (lambda p: (sum(p) - 0.5 * p[-1]) / (len(p) - 0.5) if len(p) >= 4 else sum(p) / len(p))(sorted(s_)))

    def _prov(self, season, n):
        return self._memo("prov", (season, n), lambda: self._prov_(season, n))

    def _prov_(self, season, n):
        w = self._wkfile(season); w = w[w.week <= n]
        g = w.groupby(["player_id", "position"]).fantasy_points_ppr.agg(["mean", "size"]).reset_index()
        g = g[g["size"] >= max(3, n * 8 / 17)]
        g["prank"] = g.groupby("position")["mean"].rank(ascending=False)
        fifth = g.groupby("position")["mean"].apply(lambda x: x.nlargest(5).min())
        hist = g["mean"] >= 1.25 * g.position.map(fifth)
        pts = np.select([g.prank <= 1, g.prank <= 3, g.prank <= 6], [1.0, 0.6, 0.3], 0.0) + 0.5 * hist + np.where((g.prank > 6) & (g.prank <= 12), 0.15, 0.0)
        return dict(zip(g.player_id, pts * min(1.0, n / 18)))

    def legacy_t(self, d, h, date):
        s_, n = weeks_done(date); t = s_ - 1 + n / 18
        prov = self._prov(s_, n) if 0 < n < 18 else {}
        out = np.zeros(len(d))
        for i, g in enumerate(d.gsis.values):
            v = self.LEG2.get(g); tot = 0.0
            if v is not None:
                v = v[(v[:, 0] < s_) | ((v[:, 0] == s_) & (n >= 18))]; tot = float(np.sum(v[:, 1] * 0.5 ** ((t - v[:, 0]) / h)))
            out[i] = tot + prov.get(g, 0.0)
        return out

    def injuries_at(self, date, d):
        """status and body part for the latest completed week (2026+: the injury tracker; earlier: player_week's Injury?)"""
        s, n = weeks_done(date); st_, bp = pd.Series("", index=d.index), pd.Series("", index=d.index)
        if n == 0: return st_, bp, {}
        if s >= 2026:
            t = self.TRK[(self.TRK.season == s) & (self.TRK.week <= n)]
            cur = t[t.week == n].set_index("player_id")
            st_.update(cur.injury_status.reindex(d.index).dropna()); bp.update(cur.injury_body_part.fillna("").reindex(d.index).dropna())
            start = {}
            for sid in st_[st_ != ""].index:
                wks = set(t[t.player_id == sid].week); w = n
                while w - 1 in wks: w -= 1
                start[sid] = w
        elif NFLV_INJ and self._nflv(s) is not None:
            # (2026-12-10 cross-metric study) before the tracker: nflverse weekly rosters (reserve status) and injury
            # reports, so 2020-25 carry IR / PUP / Out like 2026 does and every injury rule means the same in every year
            t = self._nflv(s); t = t[t.week <= n]
            cur = t[t.week == n].drop_duplicates("gsis").set_index("gsis")
            by_g = pd.Series(d.index, index=d.gsis.astype(str).values)
            by_g = by_g[~by_g.index.duplicated()]
            hit = cur.index.intersection(by_g.index)
            st_.loc[by_g[hit].values] = cur.loc[hit, "injury_status"].values
            bp.loc[by_g[hit].values] = cur.loc[hit, "body_part"].values
            start = {}
            wk = t.groupby("gsis").week.apply(set)
            for g in hit:
                wks = wk[g]; w = n
                while w - 1 in wks: w -= 1
                start[by_g[g]] = w
        else:
            p = self.PW[(self.PW.Year == s) & (self.PW.Week <= n)]; inj = p[p["Injury?"].astype(str).str.lower().isin(["true", "yes", "1"])]
            cur = set(inj[inj.Week == n].Player); start = {}
            hit = [i for i, nm in enumerate(d.name.values) if nm in cur]
            if hit: st_.iloc[hit] = "Out"
            for i in hit:
                sid, nm = d.index[i], d.name.values[i]
                wks = set(inj[inj.Player == nm].Week); w = n
                while w - 1 in wks: w -= 1
                start[sid] = w
        return st_, bp, {k: KO[s] + pd.Timedelta(days=7 * (w - 1) - 3) for k, w in start.items()}

    def _nflv(self, s):
        """one season's weekly injury status from nflverse (gsis, week, injury_status, body_part): IR for reserve/injured
        (R01, R47-R49), PUP for physically unable / non-football injury (R04, R05, R27), else Out / Doubtful from the
        game-week injury report; None without the files"""
        m = self.__dict__.setdefault("_nflv_memo", {})
        if s in m: return m[s]
        from . import faab_data as FD
        try:
            r = pd.read_parquet(FD.CACHE / f"roster_weekly_{s}.parquet", columns=["gsis_id", "week", "status", "status_description_abbr", "game_type", "team"])
        except Exception:
            m[s] = None; return None
        r = r[r.game_type == "REG"].dropna(subset=["gsis_id"])
        byes = bye_weeks(r); r_all = r
        r = r[r.status == "RES"]
        code = reserve_codes(r)
        try:
            rep = pd.read_parquet(FD.CACHE / f"injuries_{s}.parquet", columns=["gsis_id", "week", "report_status", "report_primary_injury", "game_type"])
            rep = rep[rep.game_type == "REG"].dropna(subset=["gsis_id"])
        except Exception:
            rep = None
        if rep is not None: code = coded_by_report(r, code, rep)
        r = r.assign(injury_status=np.select([code.isin(NFLV_IR), code.isin(NFLV_PUP)], ["IR", "PUP"], ""), body_part="")
        r = r[r.injury_status != ""]
        if rep is None:
            i = r.iloc[:0]
        else:
            i = rep[rep.report_status.isin(["Out", "Doubtful"]) | missed_hurt(rep, r_all)]
            i = i.assign(injury_status=i.report_status.where(i.report_status.isin(["Out", "Doubtful"]), "Out"), body_part=i.report_primary_injury.fillna("").astype(str))
        t = pd.concat([r[["gsis_id", "week", "injury_status", "body_part"]], i[["gsis_id", "week", "injury_status", "body_part"]]], ignore_index=True)
        t["rk"] = t.injury_status.map({"IR": 0, "PUP": 1, "Out": 2, "Doubtful": 3})
        t = t.sort_values(["gsis_id", "week", "rk"]).drop_duplicates(["gsis_id", "week"]).rename(columns={"gsis_id": "gsis"})
        t["gsis"] = t.gsis.astype(str); t["week"] = t.week.astype(int)
        t = carry_through_byes(t, r_all, byes)
        m[s] = t[["gsis", "week", "injury_status", "body_part"]]
        return m[s]

    def frame_at(self, date, stats_date=None):
        date = pd.Timestamp(date); sd = pd.Timestamp(stats_date) if stats_date is not None else date
        g = max(x for x in self.GRID if x <= sd); g_now = max(x for x in self.GRID if x <= date)
        d = self._by_date[g].drop_duplicates("sid").set_index("sid").copy()
        if g_now != g:
            nowr = self._by_date[g_now].drop_duplicates("sid").set_index("sid")
            for c in ["Lf", "a_y", "a_date", "age"]: d[c] = nowr[c].reindex(d.index).values
        # a rookie is valued from his NFL draft on, not only from the league's rookie draft (Oliver, 2026-11-10: a
        # value is calculable for any player at any time); a player not yet drafted into the NFL has no value
        dy = d.dyear.fillna(0).astype(int)
        nfl = pd.to_datetime(dy.map(lambda y: NFL_DRAFT.get(y, f"{max(y, 1900)}-05-01"))).values
        d = d[(dy < date.year) | ((dy == date.year) & (np.datetime64(date) >= nfl))]
        d["st"] = np.minimum(d.exp.fillna(0), 3)
        dp = self._draft_prices(date)
        d["dprice"] = d.index.map(dp)
        # this year's rookies before the league's rookie draft: the price their NFL draft capital predicts
        dd_ = self.DRAFT_DAY.get(date.year)
        pre = (d.dyear.fillna(0).astype(int).values == date.year) & d.dprice.isna().values & (dd_ is None or date < dd_)
        # (2026-12-31) the startup was one board with every veteran, where the 100th pick is worth little, so its prices are not rookie
        # prices. The class of 2020 had no other: Justin Jefferson, CeeDee Lamb and Tee Higgins started at a base of $58 to $275,
        # first-round receivers of every later class near $400 to $850. T.J. Hockenson (8th pick, 2019) had the same trouble in his second
        # year. Anyone last drafted in the startup takes the price his NFL draft capital predicts, like a rookie the league has not
        # drafted yet, so the same player is worth the same in every year (the price only matters in a player's first three seasons)
        pre = pre | d.dprice.notna().values & d.index.isin(self._startup_priced(date))
        d["dp_est"] = pre
        if pre.any(): d.loc[pre, "dprice"] = self.expected_dprice(date, d.dovr.values[pre])
        inj, bp, start = self.injuries_at(sd, d); d["injury"] = inj.reindex(d.index).fillna("")
        s_ko = KO[weeks_done(sd)[0]]
        if start:                       # injured: the best of now, just before the injury and preseason
            # (Oliver 2026-12-04, Justin Herbert: a concussion after 10 games of a falling season sent his base from
            # $262 to his $1,112 preseason) the preseason value counts in full up to PRE_FULL games played this season
            # and fades out linearly by PRE_NONE: no step from one game to the next, all current value from 8
            lf = d.Lf; new = {}
            for sid, t0 in start.items():
                hd, hl = self._hist.get(sid, (np.array([], "datetime64[ns]"), None)); v0 = v = lf.loc[sid]
                for k, t_ in enumerate((t0, s_ko - pd.Timedelta(days=1))):
                    j = np.searchsorted(hd, np.datetime64(t_), side="right") - 1
                    if j < 0: continue
                    if k == 1:
                        g = float(np.nan_to_num(d.c_gp.get(sid, 0.0)))
                        wpre = float(np.clip((PRE_NONE - g) / (PRE_NONE - PRE_FULL), 0, 1))
                        v = max(v, v0 + wpre * max(hl[j] - v0, 0.0))
                    else:
                        v = max(v, hl[j])
                new[sid] = v
            for sid, v in new.items(): d.loc[sid, "Lf"] = v
        d["c_ppg_raw"], d["c_gp_raw"] = d.c_ppg, d.c_gp
        d.loc[(d.injury != "") & ~(d.c_gp.fillna(0) >= INJ_SEASON_G), ["c_ppg", "c_gp"]] = np.nan
        d["bp"] = bp.reindex(d.index).fillna(""); d["a_y"] = d.a_y.astype(float)
        return d

    def _draft_prices(self, date):
        """each player's latest league rookie-draft price on or before the date (DR is sorted by date: the rows on or
        before it are its first k, so each k once)"""
        k = int(np.searchsorted(self.DR.d.values, np.datetime64(pd.Timestamp(date)), side="right"))
        memo = self.__dict__.setdefault("_dpm", {})
        if k not in memo:
            memo[k] = self.DR[self.DR.d <= date].drop_duplicates("sid", keep="last").set_index("sid")["Price paid (FAAB)"]
        return memo[k]

    def _startup_priced(self, date):
        """the players whose last league draft by `date` was the startup"""
        q = self.DR[self.DR.d <= date].drop_duplicates("sid", keep="last")
        return set(q.sid[q.Season.astype(int) == STARTUP_SEASON])

    def _slot_dict(self):
        if "_slotd" not in self.__dict__: self._slotd = self.SLOT_OF.to_dict()
        return self._slotd

    def expected_dprice(self, date, dovr):
        """the league price a rookie at NFL overall pick `dovr` (NaN = undrafted) is expected to go for: an isotonic
        (later pick, lower price) fit of the rookie drafts held before `date` (not the 2020 startup), or the first
        one before any was held"""
        rk = self.ROOKIE_DR[self.ROOKIE_DR.d < pd.Timestamp(date)]
        if not len(rk): rk = self.ROOKIE_DR[self.ROOKIE_DR.Season == self.ROOKIE_DR.Season.min()]
        key = (len(rk), rk.Season.max() if len(rk) else None)
        if key not in self._xdp:
            iso = IsotonicRegression(increasing=False, out_of_bounds="clip").fit(rk.dovr.values, np.log1p(rk["Price paid (FAAB)"].values.astype(float)))
            self._xdp[key] = iso
        x = np.nan_to_num(np.asarray(dovr, dtype=float), nan=UNDRAFTED_PICK)
        return np.expm1(self._xdp[key].predict(x))

    @staticmethod
    def holding_map(E_ALL, TL):
        """the holding-value map (base -> league price), fit ONCE (the frozen base stores it, 2026-11-10; it was
        refit at each quarterly snapshot on the evidence before it): isotonic on every owned-player evidence row
        (trades, drafts, the chat's valuations x4) against the smoothed base that day, never below the base,
        smoothed so it has no flat steps. Returns {"xs": [...], "ys": [...]}"""
        E = E_ALL.copy(); E["date"] = pd.to_datetime(E.date); E["sid"] = E.sid.astype(str)
        T = TL[["sid", "date", "Lf"]].copy(); T["date"] = pd.to_datetime(T.date); T["sid"] = T.sid.astype(str)
        e = E.merge(T, on=["sid", "date"], how="inner").dropna(subset=["Lf", "y"])
        xs = np.linspace(0, 9, 91)
        if len(e) < 40: ys = xs.copy()
        else:
            w = e.w.values * np.where(e.typ.isin(["accepted", "valuation", "offer", "ask"]), 4.0, 1.0)
            iso = IsotonicRegression(out_of_bounds="clip").fit(e.Lf, e.y, sample_weight=w)
            ys = np.maximum.accumulate(np.maximum(iso.predict(xs), xs))
        ys = np.convolve(np.pad(ys, 2, mode="edge"), np.ones(5) / 5, mode="valid"); ys = np.maximum.accumulate(ys) + 0.01 * np.arange(len(ys)) / len(ys)
        return dict(xs=[float(x) for x in xs], ys=[float(y) for y in ys], n=int(len(e)))

    def recal(self):
        """the holding-value map as a function (the stored one, else fit on all evidence)"""
        if self._hold is None: self._hold = self.holding_map(self.E_ALL, self.TL)
        xs, ys = np.array(self._hold["xs"]), np.array(self._hold["ys"])
        return lambda b: np.interp(b, xs, ys)

    def slotv_at(self, date):
        m = self.m.dropna(subset=["Price paid (FAAB)"]); held = m.Year.astype(int).map(lambda y: self.DRAFT_DAY.get(y, pd.Timestamp(f"{y}-07-15")))
        k = held.values < pd.Timestamp(date)
        return self._memo("slotv", k.tobytes(), lambda: m[k].groupby("Number")["Price paid (FAAB)"].median())

    # ---- the formula pieces
    @staticmethod
    def robust_now(d, ROB):
        rob = d.index.map(d.gsis.to_dict()).map(ROB).values.astype(float); c = d.c_ppg.values.astype(float)
        return np.where(~np.isnan(rob) & ~np.isnan(c), rob, c)

    @staticmethod
    def breakout(d, Lb, beta, top_lo, top_hi, ROB):
        l0, l1 = d.n_ppg_l0.values.astype(float), d.n_ppg_l1.values.astype(float); g0, g1 = np.nan_to_num(d.n_gp_l0.values.astype(float)), np.nan_to_num(d.n_gp_l1.values.astype(float))
        inj = np.where(g0 >= 8, l0, np.where(g1 >= 8, l1, l0)); mx = np.where((g0 >= 8) & (g1 >= 8), np.fmax(l0, l1), inj)
        base = np.where(d.age.values >= 27, mx, inj)
        cg = np.nan_to_num(d.c_gp.values.astype(float)); rob = d.index.map(d.gsis.to_dict()).map(ROB).values.astype(float)
        cp = np.where(~np.isnan(rob) & ~np.isnan(d.c_ppg.values.astype(float)), rob, np.nan_to_num(d.c_ppg.values.astype(float)))
        with np.errstate(all="ignore"):
            rel = np.where((cg >= 3) & ~np.isnan(base) & (base > 0), np.clip(np.log(np.maximum(cp, 1) / base), -1, 1), 0.0)
        rel = np.where(rel < 0, rel * 0.25, rel) * np.clip(cg / 6, 0, 1) * np.clip((cp - 6) / 6, 0, 1)
        top = np.clip((np.log1p(top_hi) - Lb) / (np.log1p(top_hi) - np.log1p(top_lo)), 0, 1)
        out = beta * np.where(rel > 0, rel * top, rel)
        return out * np.where(d.pos.values == "TE", 0.5, 1.0)          # TE points swing less in value

    def prod_now(self, d, date, off):
        s_, n = weeks_done(date)
        if off: cols = [("n_ppg_l0", "n_gp_l0", s_), ("n_ppg_l1", "n_gp_l1", s_ - 1)]
        else: cols = [("c_ppg_raw", "c_gp_raw", s_), ("n_ppg_l0", "n_gp_l0", s_ - 1), ("n_ppg_l1", "n_gp_l1", s_ - 2)]
        num = np.zeros(len(d)); den = np.zeros(len(d))
        for pc, gc, y in cols:
            if y == s_ and not off: age = n / 2
            else:
                mid = KO.get(y, pd.Timestamp(f"{y}-09-08")) + pd.Timedelta(weeks=9)
                age = float(kp.nfl_weeks_between([mid], [date])[0])
            w = np.exp(-age / TAU); x = d[pc].values.astype(float); g = np.nan_to_num(d[gc].values.astype(float))
            if pc == "c_ppg_raw":
                rob = d.index.map(d.gsis.to_dict()).map(self._ROB).values.astype(float); x = np.where(~np.isnan(rob) & ~np.isnan(x), rob, x)
            ok = ~np.isnan(x) & (g > 0); num += np.where(ok, w * g * np.nan_to_num(x), 0); den += np.where(ok, w * g, 0)
        return np.where(den > 0, num / np.maximum(den, 1e-9), np.nan), den

    def cred_floor(self, d, date, off):
        eff, wg = self.prod_now(d, date, off)
        df = pd.DataFrame({"pos": d.pos.values, "now": np.where(wg >= 2, eff, np.nan)}, index=d.index)
        rk = df.groupby("pos").now.rank(ascending=False).values
        fl = np.where(np.isnan(rk), 0.0, np.interp(np.nan_to_num(rk, nan=99), TIER_R, TIER_V))
        fl = np.where(d.pos.values == "TE", fl * P["te_f"], fl)
        a0 = d.pos.map({k: v[0] for k, v in FADE.items()}).values.astype(float); a1 = d.pos.map({k: v[1] for k, v in FADE.items()}).values.astype(float)
        agef = 1 - (1 - P["age_min"]) * np.clip((d.age.values - a0) / (a1 - a0), 0, 1)
        return np.nan_to_num(fl * agef * np.clip(wg / 6, 0, 1))

    @staticmethod
    def year3(d):
        """0-1: how much of a player's draft price still stands in his third season (see YEAR3_GAMES); 0 outside it"""
        if YEAR3_GAMES <= 0: return np.zeros(len(d))
        f = lambda c: d[c].values.astype(float)
        gp = np.nan_to_num(f("c_gp_raw") if "c_gp_raw" in d else f("c_gp")); cur = f("c_ppg_raw") if "c_ppg_raw" in d else f("c_ppg")
        was = np.where(np.nan_to_num(f("n_gp_l0")) >= 3, f("n_ppg_l0"), np.where(np.nan_to_num(f("n_gp_l1")) >= 3, f("n_ppg_l1"), np.nan))
        lo, hi = (d.pos.map({k: v[n] for k, v in YEAR3_PPG.items()}).values.astype(float) for n in (0, 1))
        made = lambda x: np.nan_to_num(np.clip((x - lo) / (hi - lo), 0, 1))
        played = np.clip(gp / YEAR3_GAMES, 0, 1)
        return (d.st.values == 2) * (1 - played) * ((1 - played) * made(was) + played * made(cur)) * np.where(d.pos.values == "RB", YEAR3_RB, 1.0)

    def final(self, d, date, off, recal, slotv, ROB):
        """final2 + final3 of the research run (prime term off; scale 1.0)"""
        self._ROB = ROB
        w3 = self.year3(d)
        Lf = np.where((d.st.values == 2) & (d.Lf.values >= np.log1p(30)), d.Lf.values - 0.35 * (1 - w3), d.Lf.values)
        now = self.robust_now(d, ROB); elite_now = np.nan_to_num(now) >= d.pos.map(TOP5).values.astype(float)
        Lb = recal(Lf) + yqb_exp(d, -0.5) + oldqb(d, P["oldqb"]) + np.where(elite_now, 0.0, old_rb(d, P["oldrb"]))
        a0 = d.pos.map({k: v[0] for k, v in FADE.items()}).values.astype(float); a1 = d.pos.map({k: v[1] for k, v in FADE.items()}).values.astype(float)
        fade = 1 - np.clip((d.age.values - a0) / (a1 - a0), 0, 1); fade = np.where(elite_now, smax(fade, 0.5), fade)
        leg = self.legacy_t(d, P["h"], date); Lb = Lb + P["leg_cap"] * (1 - np.exp(-leg / P["kappa"])) * fade
        L = Lb + self.breakout(d, Lb, 1.3, P["top_lo"], P["top_hi"], ROB)
        slot = pd.Series(d.index.map(self._slot_dict()), index=d.index); sv = slot.map(slotv.to_dict()).values.astype(float)
        dp = np.where(np.isnan(sv), np.nan_to_num(d.dprice.values.astype(float)), sv)
        LAST = np.expm1(d.a_y.values)
        dp = np.fmax(dp, np.where(d.st.values <= 1, P["last_w"] * np.nan_to_num(LAST), 0.0))
        lo, hi = np.where(d.pos.values == "TE", 3.0, 4.0), np.where(d.pos.values == "TE", 6.0, 9.0)
        cg = np.nan_to_num(d.c_gp.values.astype(float))
        prodf = np.where((cg < 3) | np.isnan(now), 1.0, np.clip((np.nan_to_num(now) - lo) / (hi - lo), 0, 1))
        young = (d.st.values <= 1) & (dp > 0)
        L = np.where(young, smax(L, np.log1p(P["young_floor"] * dp * prodf)), L)
        third = (d.st.values == 2) & (dp > 0) & (w3 > 0)
        L = np.where(third, L + w3 * (smax(L, np.log1p(P["young_floor"] * dp)) - L), L)
        # an estimated (pre-league-draft) price is a floor only: it never pulls a rookie the stats rate higher down
        est = d.dp_est.values.astype(bool) if "dp_est" in d else np.zeros(len(d), dtype=bool)
        r0 = (d.st.values == 0) & (dp > 0) & ~est; L = np.where(r0, (1 - P["rookie_w"]) * L + P["rookie_w"] * np.log1p(dp), L)
        L = L + 0.15 * np.clip((L - np.log1p(1200)) / (np.log1p(2000) - np.log1p(1200)), 0, 1)
        prod = np.where(cg >= 3, d.c_ppg.values.astype(float), d.n_ppg_l0.values.astype(float))
        hold = (d.age.values <= 26.5) & (d.st.values >= 2) & (np.nan_to_num(LAST) >= 2000) & (np.nan_to_num(prod) >= d.pos.map(TOP5).values.astype(float))
        L = np.where(hold, smax(L, np.log1p(LAST * P["hold"])), L)
        qb1 = (d.pos.values == "QB") & (d.d_rank.values == 1) & (d.injury.values == "")
        L = np.where(qb1, smax(L, np.log1p(50)), L)
        inj = d.injury.fillna("").astype(str).values; acl = d.bp.fillna("").astype(str).str.contains("ACL", regex=False).values
        mult = np.where(inj == "", 1.0, np.where(acl, 0.85, np.where(np.isin(inj, ["IR", "PUP"]), 0.95, 0.99)))
        L = np.log1p(np.expm1(L + np.log(mult)) * P["scale"]) - np.log(P["scale"]) if P["scale"] != 1.0 else L + np.log(mult)
        L = smax(L, np.log1p(self.cred_floor(d, date, off)))
        return np.expm1(L) * P["scale"]

    def formula_at(self, date, stats_date=None):
        date = pd.Timestamp(date); sd = pd.Timestamp(stats_date) if stats_date is not None else date
        d = self.frame_at(date, stats_date); rob = self.rob_at(sd); off = d.c_gp.notna().mean() < 0.03 * self.C_MAX
        v = pd.Series(self.final(d, sd, off, self._recal_fn, self.slotv_at(date), rob), index=d.index)
        # rookies: the draft slot's price x how they have played (3+ games); hurt before playing x0.8
        SD = self._slot_dict(); slot = d.index.map(lambda s: SD.get(str(s))); sv = pd.Series(slot, index=d.index).map(self.slotv_at(date).to_dict()) * P["scale"]
        dy = d.dyear.fillna(0).astype(int).values
        end = pd.to_datetime([KO.get(y, pd.Timestamp(f"{max(y, 2000)}-09-08")) + pd.Timedelta(weeks=19) for y in dy]).values
        nxt = pd.to_datetime([self.DRAFT_DAY.get(y + 1, pd.Timestamp(f"{max(y, 2000) + 1}-07-15")) for y in dy]).values
        dt = np.datetime64(date)
        wr = np.clip((nxt - dt) / (nxt - end), 0, 1)
        wr = np.where(sv.notna().values & d.dprice.notna().values, wr, 0.0)
        cur = self.robust_now(d, rob); cg = d.c_gp.fillna(0).values; l0 = d.n_ppg_l0.values.astype(float); g0 = d.n_gp_l0.fillna(0).values
        rnow = np.where(cg >= 3, cur, np.where((g0 >= 3) & (dt > end - np.timedelta64(7, 'D')), l0, np.nan))
        def _k(x):    # overall pick in the rookie draft from "R.PP" (NaN when unknown)
            try: r_, p_ = str(x).split("."); return (int(r_) - 1) * EXP_TEAMS + int(p_)
            except (ValueError, TypeError): return np.nan
        kk = np.array([_k(x) for x in slot], dtype=float); kn = EXP_ROUNDS * EXP_TEAMS
        sh = np.clip((kn - np.nan_to_num(kk, nan=kn)) / (kn - 1), 0, 1)        # 1 at the 1.01, 0 from the end of round EXP_ROUNDS
        ex = d.pos.map(EXP).values.astype(float) + sh * (d.pos.map(EXP_TOP).values.astype(float) - d.pos.map(EXP).values.astype(float))
        f = np.where(~np.isnan(rnow), np.clip(1 + 0.06 * (rnow - ex), 0.75, 1.25), np.where(d.injury.values != "", 0.8, 1.0))
        rv = np.nan_to_num(sv.values * f, nan=1.0)
        v = pd.Series(np.exp((1 - wr) * np.log(np.maximum(v.values, 1)) + wr * np.log(np.maximum(rv, 1))), index=v.index)
        d["V_raw"] = v.values
        s_, n_ = weeks_done(sd)
        off_chart = (d.d_rank.values == 9) & (np.nan_to_num(d.d_stale.values.astype(float)) >= 28) & (d.injury.values == "")
        no_games = np.where(off or n_ == 0, np.nan_to_num(d.n_gp_l0.values.astype(float)) == 0, (n_ >= 3) & (np.nan_to_num(d.c_gp_raw.values.astype(float)) == 0))
        d["un_x"] = (off_chart & no_games).astype(float)       # no NFL team: off every chart, no games, not hurt
        return d

    def season_view_blend(self, date):
        date = pd.Timestamp(date); r = [x for x in self.ROLL if x <= date]
        if not r: return None, 1.0
        r = r[-1]; ko = min(k for k in KO.values() if k > r)
        if date >= ko: return None, 1.0
        return max(x for x in self.GRID if x < r), float((date - r) / (ko - r))

    def at(self, date):
        """V_raw (and the frame) on a date; through the offseason the end-of-season view blends into the new one"""
        ref, w = self.season_view_blend(date)
        d = self.formula_at(date)
        if ref is None: return d
        d0 = self.formula_at(date, ref)
        raw0 = d0.V_raw.reindex(d.index).fillna(d.V_raw)
        d["V_raw"] = np.exp((1 - w) * np.log(np.maximum(raw0, 1)) + w * np.log(np.maximum(d.V_raw, 1)))
        return d
