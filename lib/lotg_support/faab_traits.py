"""FAAB value, last stage: broad football traits of a player, each a small raise or cut (readiness targets, 2026-12-30).

One rule = a raise or cut (log scale) for players who have one or two traits (a long contract, a first-round pick, a third-stringer), in one part of the
year, optionally at one position, one stage of a career and one price range. Every rule carries its football reason beside it in RULES.

 - Point in time: only the player's own inputs of that day. No names, no KTC, and nothing about trades.
 - Every trait, price range and part of the year is a ramp, never a cutoff.
 - Last season's numbers and years of experience roll over in late January, contracts and four-year finishes in early March, and depth charts are blank from February to
   early August in most years. So a rule on any of those is at zero in those weeks and fades in over 60 days from March 1, and no price steps overnight.
 - The rules were chosen on the readiness targets, and only among sets that do not make prices order every player's points over the next two seasons any worse. That
   limit applied to all players, so it is not a held-out test (plan/notes/FAAB_VALUE_SYSTEM.md, "Trait rules" and its second batch).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ON = True
MOST = 0.25                 # all rules together move a price by no more than this (log scale: +28%, -22%), approached smoothly
TOP = (1800.0, 3500.0)      # a raise fades out between these prices: Oliver holds the top of the board at about $4,300
QB_LAST = (39.0, 41.0)      # a passer's raise fades out between these ages: every raise here is about seasons to come, and he may have none (Tom Brady, 2022)

#  (strength, position, part of the year, stage of career, trait, second trait, price range), reason
#  a strength of 0.10 is a raise of 10.5% at full weight, -0.10 a cut of 9.5%
RULES: list[tuple[tuple, str]] = [
    ((-0.25, "all", "all", "any", "downtrend", "r1", "<150"),
     "a first-round pick whose scoring fell and who is cheap already: the draft slot is no longer a reason to wait"),
    ((0.25, "RB", "off", "any", "uptrend", "xfp0", "*"),
     "a back whose scoring rose last season and who already had a big share of his team's work"),
    ((-0.25, "RB", "off", "any", "notop", "any", "40-150"),
     "a back with no startable season behind him, priced on hope through the summer: most never get the lead job"),
    ((0.25, "all", "off", "yr2", "young", "any", "40-150"),
     "a young player going into his second year: his rookie season is a floor more often than a ceiling"),
    ((-0.25, "all", "pre", "any", "notop", "any", "40-150"),
     "no startable season yet and priced on a job he may win: most of these August hopes do not come in"),
    ((0.25, "all", "season", "any", "xfp0", "l0hi", "<150"),
     "he had a big share of his team's work last season and used it well: that work usually comes back"),
    ((-0.25, "all", "all", "any", "end", "notop", "<10"),
     "the same, and stronger for a player already worth nothing: he is the next one dropped"),
    ((0.25, "QB", "season", "any", "top12", "l0hi", "500+"),
     "a top-12 quarterback who scored well again last season: a few plain weeks do not change who he is"),
    ((-0.25, "TE", "off", "any", "end", "any", "<150"),
     "a cheap tight end in the last year of his deal: teams carry few tight ends, and he is the one they replace in the summer"),
    ((-0.25, "all", "off", "any", "moved", "OLD", "150-500"),
     "at an old age for his position he has changed teams: he has to win a new job in the summer with less left in his legs"),
    ((-0.25, "all", "season", "any", "comp", "notop", "<10"),
     "worth nothing, never startable, and his team drafted at his position this year: the last roster place goes to the new man"),
    ((-0.25, "all", "all", "rook", "late", "any", "40-150"),
     "a late-round rookie at a mid price is there on a few good weeks or a summer of praise: few late picks keep a role for a second season"),
    ((0.25, "WR", "all", "rook", "long", "young", "150-500"),
     "a young rookie receiver signed for four years: receivers grow into the job over two or three seasons, and he has the time"),
    ((-0.25, "QB", "all", "7+", "comp", "end", "<150"),
     "a veteran quarterback on an ending deal whose team drafted another one: the team has already picked who comes next"),
    ((0.243, "WR", "all", "yr2", "long", "notop", "*"),
     "a second-year receiver who has not broken out yet: many do so in year two or three, and his team is tied to him until then"),
    ((-0.236, "all", "all", "yr3", "notop", "snaplo", "*"),
     "two seasons without a startable one and hardly on the field in the second: his team has seen enough to look elsewhere"),
    ((-0.233, "all", "off", "yr3", "snaplo", "any", "*"),
     "hardly on the field in his second season: his team has seen two years of him and still did not play him"),
    ((-0.23, "RB", "season", "any", "late", "l0lo", "*"),
     "a late-round back who scored little last season does not get more work in this one"),
    ((-0.228, "all", "all", "yr3", "notop", "snaplo", "<150"),
     "two seasons without a startable one, hardly on the field in the second, and cheap: his team has seen enough to look elsewhere"),
    ((-0.226, "RB", "all", "any", "end", "any", "<10"),
     "a back worth nothing in the last year of his deal: no team waits for him"),
    ((0.225, "WR", "season", "4-6", "uptrend", "tgt0", "500+"),
     "a receiver in his prime whose scoring rose on a big share of the targets: the targets are his now"),
    ((0.213, "all", "pre", "rook", "long", "late", "*"),
     "a late-round rookie signed for four years is stashed, not cut: his team drafted him to wait"),
    ((-0.212, "all", "season", "4-6", "curlo", "end", "*"),
     "past his rookie deal, scoring little this season and not signed beyond it: his role shrinks from here"),
    ((-0.212, "all", "season", "yr3", "snaplo", "any", "<150"),
     "in his third season after hardly playing in the second: each week he stays on the bench says more about him"),
    ((0.201, "WR", "pre", "any", "big", "l0lo", "<10"),
     "a receiver with many big games who had a poor season costs nothing in August and is the first to matter again if he has a job"),
    ((-0.201, "all", "season", "yr2", "end", "smallcap", "<30"),
     "a cheap second-year player on a one-year deal: he can be let go any week, and nothing holds his team to him after the season"),
    ((-0.2, "RB", "all", "7+", "yprrlo", "any", "<30"),
     "a cheap veteran back who gives nothing as a receiver lives on carries alone, and those go to younger backs"),
    ((-0.198, "QB", "pre", "4-6", "end", "any", "*"),
     "past his rookie deal and in a contract year as the season nears: his team has chosen not to commit to him"),
    ((0.196, "RB", "season", "any", "long", "young", "40-150"),
     "a young back signed for years gets another chance when the man ahead of him is hurt, this season or next"),
    ((-0.187, "all", "off", "any", "moved", "any", "150-500"),
     "a mid-priced player who changed teams in the spring has a new role to win over the summer"),
    ((-0.179, "all", "pre", "any", "late", "any", "150-500"),
     "a late pick at this price in August is priced on camp reports, and his team has little tied up in him"),
    ((-0.174, "all", "late", "any", "snaplo", "notop", "*"),
     "hardly on the field last season and never startable: by December no role is coming"),
    ((0.172, "QB", "off", "7+", "snap0", "any", "*"),
     "a veteran who took nearly every snap last season is still his team's starter through the summer"),
    ((-0.158, "WR", "late", "any", "smallcap", "any", "*"),
     "a receiver on a small veteran deal is paid as a depth player, and late in the season nothing holds his team to him for the next one"),
    ((0.156, "TE", "off", "any", "long", "any", "40-150"),
     "a tight end signed for years goes through the summer without having to win his place, and tight ends break out late"),
    ((-0.152, "WR", "season", "any", "end", "notop", "<10"),
     "a receiver worth nothing, never startable, on a deal that is ending: he is the next one cut"),
    ((0.142, "WR", "all", "7+", "r1", "any", "150-500"),
     "a first-round receiver still at this price in his seventh season or later has shown he belongs, and receivers last"),
    ((0.136, "all", "season", "any", "young", "uptrend", "500+"),
     "young and better last season than the one before: such players are still on their way up"),
    ((0.136, "RB", "late", "any", "long", "any", "*"),
     "late in the season a back signed for years keeps next season's job, and most other backs have to win one"),
    ((0.134, "all", "season", "any", "yprr0", "any", "<30"),
     "he gained a lot for each route he ran last season and costs little: when he gets routes he produces"),
    ((0.131, "all", "all", "any", "top24", "l0hi", "<150"),
     "a startable season behind him and good scoring last year: he has done it before, so he is not priced as a guess"),
    ((0.129, "WR", "off", "yr3", "top24", "snap0", "*"),
     "a receiver going into his third year with a top-24 season and nearly every snap behind him: the usual path to his best years"),
    ((-0.126, "all", "pre", "any", "end", "r1", "<150"),
     "a first-round pick this cheap whose deal is ending: his team has passed on keeping him, so the draft slot protects him no longer in August"),
    ((0.12, "RB", "season", "any", "long", "notop", "500+"),
     "a dear back with no startable season yet and years left on his deal: his team has just invested in him, so the work comes to him during the season"),
    ((-0.118, "all", "all", "any", "moved", "any", "150-500"),
     "he changed teams this year: a mid-priced player has to win his role again, and many do not"),
    ((-0.109, "RB", "early", "any", "yprrlo", "any", "500+"),
     "a dear back who gave little as a receiver last season lives on carries and touchdowns, which fall away first when his team trails"),
    ((0.109, "WR", "off", "yr3", "young", "r1", "500+"),
     "a young first-round receiver going into his third year: the year most such receivers have their best season yet"),
    ((0.105, "RB", "season", "any", "xfp0", "l0hi", "<150"),
     "a back who scored well on a big share of his team's work last season and is cheap now: backs get hurt, and the next chance goes to the man who has done it"),
    ((-0.104, "all", "late", "any", "OLD", "any", "*"),
     "at his age the end of this season may be the end of his value, so each week left counts less"),
    ((0.1, "all", "season", "yr2", "xfp0", "any", "150-500"),
     "a big share of his team's work as a rookie, and still a mid price in his second season: teams keep feeding the young player they already trust"),
    ((0.096, "all", "off", "any", "long", "late", "*"),
     "a late pick with years left on his deal has earned that deal, so he keeps his place through the summer"),
    ((0.095, "RB", "off", "any", "big", "snap0", "150-500"),
     "a mid-priced back with many big games behind him who was on the field for nearly every play last season: some team gives such a man a job"),
    ((0.088, "all", "all", "any", "top24", "OLD", "40-150"),
     "an older player who still had a top-24 season in the last four years and is priced low already: his age is in the price"),
    ((0.088, "WR", "all", "yr3", "top12", "any", "*"),
     "a third-year receiver who already has a top-12 season: his best years are the next ones"),
    ((-0.086, "all", "all", "yr3", "comp", "any", "<150"),
     "his team drafted at his position after two seasons of him: a cheap player in year three now has a younger rival"),
    ((-0.083, "all", "all", "any", "notop", "end", "<150"),
     "never near a startable season, cheap and in the last year of his deal: his time to break out is nearly gone"),
    ((0.082, "all", "season", "any", "big", "any", "10-40"),
     "a cheap player with many big games behind him can still win a week, which is what a fill-in is bought for"),
    ((-0.08, "all", "all", "yr3", "l0lo", "notop", "<30"),
     "a poor second season and never near a startable one: by year three teams stop trying him"),
    ((0.072, "all", "all", "any", "snap0", "any", "<10"),
     "he played most of his team's snaps last season and costs nothing: his coaches trust him, so he is one injury away from work"),
    ((0.071, "WR", "all", "any", "long", "notop", "150-500"),
     "a receiver with no startable season yet and years left on his deal: his team is committed to finding out"),
    ((-0.064, "all", "season", "4-6", "yprrlo", "any", "<10"),
     "worth nothing in his prime years and little use as a receiver: he does not get onto the field on passing downs"),
    ((-0.064, "all", "pre", "any", "smallcap", "any", "<30"),
     "a cheap player on a small deal costs his team nothing to cut in August"),
    ((0.063, "TE", "off", "any", "long", "any", "<150"),
     "a cheap tight end signed for years has time to earn the job, and tight ends break out late"),
    ((0.062, "WR", "pre", "4-6", "top24", "any", "150-500"),
     "a receiver in his prime with a top-24 season behind him keeps his starting job through August"),
    ((0.058, "QB", "all", "any", "young", "r1", "150-500"),
     "a young first-round quarterback at a mid price: teams give such a passer several years, whatever his first ones look like"),
    ((-0.052, "all", "late", "any", "lucky0", "any", "*"),
     "he scored more than his chances were worth, and next season's buyers will not pay for that part"),
    ((0.048, "TE", "all", "any", "r1", "any", "<150"),
     "first-round tight ends often need three or four years, so a cheap one is not finished"),
    ((0.045, "all", "all", "any", "long", "young", "<10"),
     "young and with years left on his deal: he has a roster place and time to earn a role"),
    ((-0.045, "all", "season", "7+", "lucky0", "OLD", "*"),
     "an old player who scored more than his chances were worth: that luck does not come back at his age"),
    ((0.045, "RB", "early", "any", "top24", "any", "40-150"),
     "a cheap back with a startable season in the last four years keeps his share of the work until a month of games says otherwise"),
    ((-0.044, "all", "all", "yr3", "yprrlo", "any", "150-500"),
     "in his third year and still little use as a receiver: he comes off the field on passing downs, which keeps him at a part-time role"),
    ((-0.042, "QB", "all", "any", "end", "smallcap", "40-150"),
     "a cheap quarterback on a small deal that is ending is a stopgap: his team is looking for the next one"),
    ((0.04, "RB", "off", "4-6", "top24", "any", "40-150"),
     "a back in his prime with a top-24 season and a low price: teams go back to a man who has done the job"),
    ((0.037, "WR", "season", "7+", "t12x2", "end", "*"),
     "two top-12 seasons in six years: he gets another contract and a starting job, so the end of his deal costs him less"),
    ((-0.034, "RB", "all", "any", "yprrlo", "any", "<10"),
     "a back who gives nothing as a receiver and is worth nothing as a runner has no way onto the field"),
    ((0.034, "TE", "season", "7+", "big", "any", "<30"),
     "a cheap veteran tight end with many big games behind him: his quarterback still looks for him near the goal line"),
    ((0.025, "WR", "season", "4-6", "uptrend", "any", "500+"),
     "a receiver in his prime whose scoring rose last season is the one his team now throws to first"),
    ((-0.01, "RB", "pre", "any", "yprrlo", "any", "<30"),
     "a cheap back who gives little as a receiver has one way onto the team in August, and it is carries"),
    ((-0.007, "WR", "all", "any", "late", "any", "150-500"),
     "a late-round receiver at this price is priced on one hot stretch: his team has the least tied up in him"),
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
    def t_moved(s): return s.c("e_x_moved_off") * np.where(s.days < 150, 1 - _r(s.days, -45, -2), 1.0)      # the input ends with his first game, so this fades out over the six weeks before it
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
    last = _r(np.nan_to_num(pd.to_numeric(R["age"], errors="coerce").to_numpy(float), nan=0.0), *QB_LAST) * (R["pos"] == "QB").to_numpy() if "age" in R else 0.0
    f = np.where(f > 0, f * (1 - last), f)
    return np.asarray(V, dtype=float) * np.exp(f)
