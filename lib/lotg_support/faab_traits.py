"""FAAB value, last stage: broad football traits of a player, each a small raise or cut (readiness targets, 2026-12-30).

One rule = a raise or cut (log scale) for players who have one or two traits (a long contract, a first-round pick, a third-stringer), in one part of the
year, optionally at one position, one stage of a career and one price range. Every rule carries its football reason beside it in RULES.

 - Point in time: only the player's own inputs of that day. No names, no KTC, and nothing about trades.
 - Every trait, price range and part of the year is a ramp, never a cutoff.
 - Last season's numbers and years of experience roll over in late January, contracts and four-year finishes in early March, and depth charts are blank from February to
   early August in most years. So a rule on any of those is at zero in those weeks and fades in over 60 days from March 1, and no price steps overnight.
 - The rules were chosen on the readiness targets, and only among sets that do not make prices order every player's points over the next two seasons any worse. That
   limit applied to all players, so it is not a held-out test (plan/notes/FAAB_VALUE_SYSTEM.md, "Trait rules").
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ON = True
MOST = 0.25                 # all rules together move a price by no more than this (log scale: +28%, -22%), approached smoothly
TOP = (1800.0, 3500.0)      # a raise fades out between these prices: Oliver holds the top of the board at about $4,300

#  (strength, position, part of the year, stage of career, trait, second trait, price range), reason
#  a strength of 0.10 is a raise of 10.5% at full weight, -0.10 a cut of 9.5%
RULES: list[tuple[tuple, str]] = [
    ((0.25, "WR", "season", "any", "big", "downtrend", "<150"),
     "a receiver with many big games behind him and one poor season: he is still thrown to, and the league still starts him"),
    ((-0.25, "RB", "all", "any", "yprrlo", "any", "<10"),
     "a back who gives nothing as a receiver and is worth nothing as a runner has no way onto the field"),
    ((0.25, "all", "off", "yr3", "uptrend", "any", "*"),
     "his scoring rose in year two and he is going into year three, the year most players peak or get paid"),
    ((0.245, "TE", "all", "any", "cap", "any", "<150"),
     "a tight end his team pays like a starter: teams do not pay a tight end who will not play"),
    ((0.236, "RB", "off", "any", "uptrend", "xfp0", "*"),
     "a back whose scoring rose last season and who already had a big share of his team's work"),
    ((0.223, "TE", "all", "any", "r1", "any", "40-150"),
     "tight ends break out late, so a first-round one keeps his chance longer than this price says"),
    ((-0.189, "all", "all", "any", "downtrend", "r1", "<150"),
     "a first-round pick whose scoring fell and who is cheap already: the draft slot is no longer a reason to wait"),
    ((0.188, "all", "pre", "any", "long", "late", "<30"),
     "a late pick with years left on his deal survives the August cuts"),
    ((-0.168, "all", "pre", "any", "end", "notop", "<150"),
     "never near a startable season and in the last year of his deal: the first to be cut or passed in August"),
    ((0.163, "all", "off", "any", "uptrend", "r1", "*"),
     "a first-round pick whose scoring rose last season: his team gives him the job again"),
    ((-0.139, "all", "pre", "any", "end", "any", "<30"),
     "a cheap player in the last year of his deal costs his team nothing to cut in August"),
    ((-0.139, "RB", "off", "any", "end", "any", "<10"),
     "a back worth nothing in the last year of his deal has no reason to be kept through the summer"),
    ((0.126, "WR", "all", "any", "t12x2", "end", "*"),
     "two top-12 seasons in six years: he gets another contract and a starting job, so the end of his deal costs him less"),
    ((0.109, "all", "off", "any", "young", "long", "<10"),
     "young and signed for years: he has a roster place and time to earn a role"),
    ((0.101, "all", "off", "4-6", "top24", "any", "<150"),
     "in his prime with a top-24 season behind him: one poor year does not end that"),
    ((-0.077, "WR", "pre", "any", "moved", "smallcap", "<150"),
     "a cheap receiver who changed teams on a small deal has to win a place in August"),
    ((-0.064, "all", "all", "any", "comp", "any", "40-150"),
     "a team that just drafted at his position has chosen the man to replace him"),
    ((0.06, "WR", "off", "any", "big", "any", "150-500"),
     "a receiver with many big games keeps a starting job through the offseason"),
    ((0.056, "all", "off", "any", "big", "downtrend", "500+"),
     "many big games behind him and one poorer season: he goes back into the same job"),
    ((-0.031, "all", "season", "any", "end", "any", "<150"),
     "no team is tied to him after this season, which counts more as it goes on"),
    ((-0.013, "RB", "all", "any", "late", "any", "<30"),
     "cheap backs drafted late are replaced sooner than any other players"),
]

RAISE = {"top12", "top24", "l0hi", "curhi", "big", "t12x2", "r1", "dc1", "cap", "long", "young", "win", "snap0", "tgt0", "yprr0", "xfp0", "unlucky0", "missed0", "uptrend"}
STAY = {"any", "r1", "late", "young", "OLD", "moved", "unsigned", "free"}     # do not roll over between late January and early March
CHARTS = {"dc1", "dc2", "dc3", "injured"}                                                                              # blank from February to early August
HIGH = {"QB": (18, 22), "RB": (12, 16), "WR": (12, 16), "TE": (9, 13)}       # points a game that count as a good season
LOW = {"QB": (14, 10), "RB": (7, 4), "WR": (7, 4), "TE": (5.5, 3)}           # and as a poor one
OLD_AGE = {"QB": (33, 37), "RB": (26.5, 29), "WR": (28.5, 31), "TE": (30, 33)}


def _r(x, a, b):
    return np.nan_to_num(np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0, 1))


class Traits:
    """the weights (0 to 1) of every trait, part of the year, career stage and price range for the rows of R"""

    def __init__(self, V, R):
        n = self.n = len(R); self.R = R; self.pos = R["pos"].values; self._t = {}
        d = pd.to_datetime(R["date"]); from .faab_features import KO_ALL
        y = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
        ko = pd.to_datetime(pd.Series(y).map(lambda q: KO_ALL.get(int(q), f"{int(q)}-09-08"))).values
        self.days = days = (d.values - ko) / np.timedelta64(1, "D")          # since that season's first game; March 1 is about -190
        self.exp = self.c("exp") - self.c("x_rolled") - self.c("x_rook_over")
        self.lv = np.log(np.maximum(np.nan_to_num(np.asarray(V, dtype=float), nan=1.0), 0.5))
        spring = (d - pd.to_datetime(pd.Series(y).astype(str) + "-03-01").values).dt.days.values                 # by the calendar: kickoff moves by up to six days a year
        off = _r(spring, 0, 60)                                                          # from March 1 to April 30
        into, gone, end = _r(days, -10, 40), 1 - _r(days, -10, 70), 1 - _r(days, 100, 146)   # the season takes over from its first weeks to mid-November
        self.parts = {"all": np.ones(n), "dip": np.where(days < 60, np.maximum(into, off), end), "season": into * end, "early": into * (1 - _r(days, 40, 100)), "late": _r(days, 40, 100) * end,
                      "off": off * gone, "spring": off * (1 - _r(days, -90, -30)), "pre": _r(days, -90, -30) * gone}
        self.camp = _r(days, 0, 40) * (1 - _r(days, 120, 146))

    def c(self, name, nan=0.0):
        return np.nan_to_num(np.asarray(self.R[name], dtype=float), nan=nan) if name in self.R else np.full(self.n, float(nan))

    def by_pos(self, x, ok, D):
        o = np.zeros(self.n)
        for p, (a, b) in D.items(): o = np.where(self.pos == p, _r(x, a, b) * ok, o)
        return o

    def part(self, name, stage, a, b):
        """a part of the year; 'all' pauses around February and March for anything that rolls over then"""
        w = self.parts["all" if name == "all" and stage == "any" and a in STAY and b in STAY else "dip" if name == "all" else name]
        return w * self.camp if a in CHARTS or b in CHARTS else w

    def stage(self, s):
        e = self.exp
        return {"any": lambda: 1.0, "rook": lambda: 1 - _r(e, 0, 1), "yr2": lambda: (e == 1) * 1.0, "yr3": lambda: (e == 2) * 1.0, "4-6": lambda: _r(e, 2, 3) * (1 - _r(e, 6, 7)), "7+": lambda: _r(e, 5, 7)}[s]()

    def price(self, b):
        """price ranges on the log scale. The ramps are wide, so a rule never puts a dearer player below a cheaper one with the same traits"""
        up = lambda a, z: _r(self.lv, np.log(a), np.log(z)); dn = lambda a, z: 1 - up(a, z)
        return {"*": lambda: 1.0, "<10": lambda: dn(8, 28), "<30": lambda: dn(20, 65), "<150": lambda: dn(100, 300), "10-40": lambda: up(4, 12) * dn(30, 90), "40-150": lambda: up(18, 50) * dn(130, 350),
                "150-500": lambda: up(80, 200) * dn(420, 1100), "500+": lambda: up(300, 750)}[b]()

    def trait(self, k):
        if k not in self._t: self._t[k] = getattr(self, "t_" + k)() * np.ones(self.n)
        return self._t[k]

    # ---- traits
    def t_any(s): return 1.0
    def t_top24(s): return _r(s.c("e_x_best_rank_4y", 150), 36, 24)                    # best finish at his position in four seasons (none at 36th)
    def t_top12(s): return _r(s.c("e_x_best_rank_4y", 150), 20, 12)
    def t_notop(s): return _r(s.c("e_x_best_rank_4y", 150), 48, 80)                    # never near a startable season (from 48th, full at 80th)
    def t_t12x2(s): return _r(s.c("e_x_top12_6y"), 0, 2)                               # two top-12 seasons in six years
    def t_big(s): return _r(s.c("e_x_big_games"), 20, 45)                              # big games over his career
    def t_r1(s): return _r(s.c("e_x_draft_pick", 260), 45, 32)                         # first-round pick (none at 45th)
    def t_late(s): return _r(s.c("e_x_draft_pick", 260), 90, 130)                      # drafted after round 3, or not at all
    def t_long(s): return _r(s.c("e_x_contract_left"), 1, 3)                           # three seasons left on his deal
    def t_end(s): return 1 - _r(s.c("e_x_contract_left"), 0, 1.01)                     # last season of his deal, or none
    def t_cap(s): return _r(s.c("e_x_vet_deal_cap"), 0.03, 0.08)
    def t_smallcap(s): x = s.c("e_x_vet_deal_cap"); return (x > 0) * (1 - _r(x, 0.01, 0.025))
    def t_young(s): return 1 - _r(s.c("age", 25), 23.5, 25.5)
    def t_OLD(s): return s.by_pos(s.c("age", 25), 1.0, OLD_AGE)
    def t_win(s): return _r(s.c("e_x_team_win_l0"), 0.5, 0.7)
    def t_lose(s): return 1 - _r(s.c("e_x_team_win_l0", 0.5), 0.25, 0.4)
    def t_moved(s): return s.c("e_x_moved_off")
    def t_unsigned(s): return s.c("e_x_unsigned")
    def t_free(s): return s.c("e_x_free_agent")
    def t_comp(s): return _r(s.c("e_x_rb_comp") + s.c("e_x_draft_comp"), 0, 1)
    def _dc(s): return np.asarray(s.R["e_x_dc_rank"], dtype=float) if "e_x_dc_rank" in s.R else np.full(s.n, np.nan)
    def t_dc1(s): return _r(s._dc(), 2, 1)
    def t_dc2(s): return _r(s._dc(), 1, 2)
    def t_dc3(s): return _r(s._dc(), 2, 3)
    def t_injured(s): return np.isin(s.R["injury"].values, ("IR", "PUP", "Out", "Sus", "NFI")) * 1.0 if "injury" in s.R else 0.0
    def _l0(s): return s.c("e_x_ppg_l0"), (~np.isnan(np.asarray(s.R["e_x_ppg_l0"], dtype=float)) if "e_x_ppg_l0" in s.R else np.zeros(s.n, bool)), s.c("e_x_l0_games")
    def t_l0hi(s): x, has, g = s._l0(); return s.by_pos(x, has * _r(g, 3, 7), HIGH)     # last season's points a game
    def t_l0lo(s): x, has, g = s._l0(); return s.by_pos(x, has * _r(g, 3, 7), LOW)
    def t_curhi(s): return s.by_pos(s.c("e_x_ppg_cur"), _r(s.c("e_x_gp_cur"), 2, 6), HIGH)   # this season's
    def t_curlo(s): return s.by_pos(s.c("e_x_ppg_cur"), _r(s.c("e_x_gp_cur"), 2, 6), LOW)
    def t_missed(s): x, has, g = s._l0(); return has * (1 - _r(g, 6, 11))
    def t_missed0(s): return s.t_missed() * _r(s.c("e_x_ppg_l1"), 8, 12)
    def t_uptrend(s): x, has, g = s._l0(); b = s.c("e_x_ppg_l1"); return has * _r(x - b, 1.5, 4) * (b > 0)
    def t_downtrend(s): x, has, g = s._l0(); return has * _r(s.c("e_x_ppg_l1") - x, 1.5, 4)
    def t_snap0(s): return _r(s.c("e_x_l0_off_pct"), 0.6, 0.8)                         # share of his team's snaps last season
    def t_snaplo(s): x, has, g = s._l0(); return has * (1 - _r(s.c("e_x_l0_off_pct", 1), 0.35, 0.5))
    def t_tgt0(s): return _r(s.c("e_x_l0_tgt_share"), 0.17, 0.24)
    def t_xfp0(s): return _r(s.c("e_x_l0_xfp_share"), 0.14, 0.2)
    def t_yprr0(s): return _r(s.c("e_x_l0_yprr"), 1.6, 2.2)
    def t_yprrlo(s): x = s.c("e_x_l0_yprr"); return (x > 0) * (1 - _r(x, 0.9, 1.3))
    def t_unlucky0(s): return 1 - _r(s.c("e_x_l0_fpoe_pg"), -2, -0.7)                  # scored below what his chances were worth last season (2 points a game)
    def t_lucky0(s): return _r(s.c("e_x_l0_fpoe_pg"), 1, 3)
    def t_ypc(s): return (s.c("e_x_ypc_2y") > 0) * (1 - _r(s.c("e_x_ypc_2y", 9), 3.7, 4.2))

    def weight(self, key):
        pos, part, stage, a, b, price = key
        return (1.0 if pos == "all" else (self.pos == pos) * 1.0) * self.part(part, stage, a, b) * self.stage(stage) * self.trait(a) * self.trait(b) * self.price(price)


def trait_rules(V, R, rules=None):
    """V after every trait rule; a row without a value keeps none"""
    rules = [k for k, _ in RULES] if rules is None else rules
    if not rules or "date" not in R or "pos" not in R: return V
    T = Traits(V, R); f = np.zeros(len(R))
    for k in rules: f = f + k[0] * T.weight(tuple(k[1:]))
    f = MOST * np.tanh(f / MOST)
    f = np.where(f > 0, f * (1 - _r(T.lv, *np.log(TOP))), f)
    return np.asarray(V, dtype=float) * np.exp(f)
