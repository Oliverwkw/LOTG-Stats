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
MOST = 0.35                 # all rules together move a price by no more than this (log scale: +42%, -30%), approached smoothly
TOP = (1800.0, 3500.0)      # a raise fades out between these prices: Oliver holds the top of the board at about $4,300
QB_LAST = (39.0, 41.0)      # a passer's raise fades out between these ages: every raise here is about seasons to come, and he may have none (Tom Brady, 2022)

#  (strength, position, part of the year, stage of career, trait, second trait, price range), reason
#  a strength of 0.10 is a raise of 10.5% at full weight, -0.10 a cut of 9.5%
RULES: list[tuple[tuple, str]] = [
    ((-0.35, "all", "pre", "any", "notop", "any", "40-150"),
     "no startable season yet and priced on a job he may win: most of these August hopes do not come in"),
    ((-0.35, "all", "off", "any", "moved", "OLD", "150-500"),
     "at an old age for his position he has changed teams: he has to win a new job in the summer with less left in his legs"),
    ((-0.35, "all", "early", "4-6", "end", "downtrend", "10-40"),
     "scoring less than before in the last year of his deal: early in the season his team already plays the men it will keep"),
    ((-0.35, "TE", "all", "4-6", "end", "downtrend", "10-40"),
     "a tight end in his middle years whose scoring is falling as his deal ends: nobody is in a hurry to sign him again"),
    ((-0.35, "TE", "season", "rook", "notop", "win", "40-150"),
     "a rookie tight end on a winning team fills in for a veteran, and gives the place back when that man returns"),
    ((-0.326, "WR", "season", "any", "end", "notop", "<10"),
     "a receiver worth nothing, never startable, on a deal that is ending: he is the next one cut"),
    ((-0.325, "all", "all", "any", "moved", "any", "150-500"),
     "he changed teams this year: a mid-priced player has to win his role again, and many do not"),
    ((-0.325, "RB", "all", "yr2", "notop", "dc2", "40-150"),
     "a back in his second season who has never been startable and is still behind someone: one start does not make him the starter"),
    ((-0.323, "RB", "all", "7+", "yprrlo", "any", "<30"),
     "a cheap veteran back who gives nothing as a receiver lives on carries alone, and those go to younger backs"),
    ((-0.322, "TE", "season", "4-6", "late", "dc2", "10-40"),
     "a tight end his team took late or not at all and lists second: after four years that is his role"),
    ((0.319, "RB", "season", "any", "long", "young", "40-150"),
     "a young back signed for years gets another chance when the man ahead of him is hurt, this season or next"),
    ((-0.317, "TE", "off", "any", "end", "any", "<150"),
     "a cheap tight end in the last year of his deal: teams carry few tight ends, and he is the one they replace in the summer"),
    ((-0.311, "QB", "all", "any", "comp", "any", "10-40"),
     "a cheap quarterback whose team just drafted one: he is there until the new man is ready"),
    ((-0.311, "WR", "early", "any", "comp", "notop", "<150"),
     "never startable, and his team just drafted a receiver: the rookie gets the first look when the season opens"),
    ((-0.308, "all", "all", "rook", "late", "any", "40-150"),
     "a late-round rookie at a mid price is there on a few good weeks or a summer of praise: few late picks keep a role for a second season"),
    ((-0.299, "QB", "pre", "4-6", "end", "any", "*"),
     "past his rookie deal and in a contract year as the season nears: his team has chosen not to commit to him"),
    ((0.299, "all", "all", "4-6", "t12x2", "end", "40-150"),
     "two top-12 seasons and still in his prime: the end of his deal brings him a new one, not the bench"),
    ((-0.296, "all", "season", "yr3", "snaplo", "notop", "<150"),
     "in his third season without one startable year, and he barely played last season: his team has stopped waiting for him"),
    ((-0.294, "TE", "season", "4-6", "OLD", "dc2", "10-40"),
     "past 30 and listed behind another tight end: his good weeks come and go and his job does not grow"),
    ((-0.291, "RB", "all", "any", "end", "r1", "<150"),
     "a first-round back this cheap in the last year of his deal: his own team did not extend him"),
    ((-0.285, "all", "all", "yr3", "notop", "l0lo", "<150"),
     "third season, never startable, and a poor last year: most players who will break out have done it by now"),
    ((-0.273, "all", "all", "any", "downtrend", "r1", "<150"),
     "a first-round pick whose scoring fell and who is cheap already: the draft slot is no longer a reason to wait"),
    ((0.27, "all", "off", "yr2", "young", "any", "40-150"),
     "a young player going into his second year: his rookie season is a floor more often than a ceiling"),
    ((0.269, "WR", "all", "any", "missed0", "any", "*"),
     "a receiver who lost much of last season to injury: his poor totals say little about what he does when he plays"),
    ((0.268, "RB", "all", "any", "uptrend", "any", "<30"),
     "his scoring rose last season though he costs almost nothing: his team is giving him more, which is how cheap backs become starters"),
    ((-0.263, "RB", "all", "any", "end", "notop", "<150"),
     "a back who was never startable, in the last year of his deal: teams draft his replacement instead of paying him"),
    ((-0.26, "all", "pre", "yr3", "l0lo", "any", "*"),
     "a poor second season going into August of the third: the new rookies are ahead of him in camp"),
    ((-0.255, "all", "pre", "any", "late", "any", "150-500"),
     "a late pick at this price in August is priced on camp reports, and his team has little tied up in him"),
    ((0.251, "all", "off", "any", "big", "l0lo", "<30"),
     "many big games and one poor season: in the offseason he gets a fresh start for next to nothing"),
    ((-0.249, "all", "all", "yr3", "notop", "snaplo", "<150"),
     "two seasons without a startable one, hardly on the field in the second, and cheap: his team has seen enough to look elsewhere"),
    ((-0.24, "RB", "pre", "yr2", "ypc", "yprrlo", "*"),
     "a second-year back who neither ran well nor got open last season loses out in camp to the men around him"),
    ((0.237, "WR", "all", "yr2", "long", "notop", "*"),
     "a second-year receiver who has not broken out yet: many do so in year two or three, and his team is tied to him until then"),
    ((0.233, "RB", "late", "any", "young", "long", "<150"),
     "young, signed for years, and late in the season: his team tries him out for next year's job"),
    ((0.214, "QB", "season", "any", "top12", "l0hi", "500+"),
     "a top-12 quarterback who scored well again last season: a few plain weeks do not change who he is"),
    ((-0.213, "all", "season", "4-6", "curlo", "end", "*"),
     "past his rookie deal, scoring little this season and not signed beyond it: his role shrinks from here"),
    ((0.208, "QB", "off", "7+", "snap0", "any", "*"),
     "a veteran who took nearly every snap last season is still his team's starter through the summer"),
    ((-0.205, "RB", "season", "yr3", "snaplo", "late", "*"),
     "a late pick in his third season who hardly played in his second: backs who last are on the field by then"),
    ((0.201, "WR", "off", "yr3", "top24", "snap0", "*"),
     "a receiver going into his third year with a top-24 season and nearly every snap behind him: the usual path to his best years"),
    ((-0.195, "all", "all", "yr2", "smallcap", "end", "<150"),
     "a second-year player on a small deal that is ending: his team can let him go for nothing"),
    ((0.19, "WR", "season", "4-6", "uptrend", "tgt0", "500+"),
     "a receiver in his prime whose scoring rose on a big share of the targets: the targets are his now"),
    ((0.187, "WR", "all", "7+", "r1", "any", "150-500"),
     "a first-round receiver still at this price in his seventh season or later has shown he belongs, and receivers last"),
    ((-0.176, "all", "late", "any", "snaplo", "notop", "*"),
     "hardly on the field last season and never startable: by December no role is coming"),
    ((0.17, "all", "season", "yr2", "xfp0", "any", "150-500"),
     "a big share of his team's work as a rookie, and still a mid price in his second season: teams keep feeding the young player they already trust"),
    ((-0.168, "all", "season", "4-6", "yprrlo", "any", "<10"),
     "worth nothing in his prime years and little use as a receiver: he does not get onto the field on passing downs"),
    ((0.163, "all", "season", "4-6", "t12x2", "end", "<150"),
     "two top-12 seasons and in his prime: he plays for his next deal and stays a starter"),
    ((0.155, "all", "season", "any", "yprr0", "any", "<30"),
     "he gained a lot for each route he ran last season and costs little: when he gets routes he produces"),
    ((-0.152, "all", "all", "any", "end", "r1", "<10"),
     "a first-round pick worth nothing in the last year of his deal: his team has given up on him"),
    ((0.148, "all", "season", "4-6", "top24", "OLD", "<150"),
     "a startable season behind him and still in his first six years: he keeps the job this season even at an older age"),
    ((0.142, "all", "pre", "rook", "long", "late", "*"),
     "a late-round rookie signed for four years is stashed, not cut: his team drafted him to wait"),
    ((-0.135, "all", "early", "any", "notop", "end", "*"),
     "never startable and in the last year of his deal as the season opens: nobody is planning around him"),
    ((0.134, "WR", "all", "rook", "long", "young", "150-500"),
     "a young rookie receiver signed for four years: receivers grow into the job over two or three seasons, and he has the time"),
    ((-0.133, "WR", "all", "any", "comp", "any", "40-150"),
     "his team just drafted a receiver, and at this price he is the one who loses the targets"),
    ((0.13, "all", "all", "any", "top24", "OLD", "40-150"),
     "an older player who still had a top-24 season in the last four years and is priced low already: his age is in the price"),
    ((0.126, "RB", "off", "any", "uptrend", "xfp0", "*"),
     "a back whose scoring rose last season and who already had a big share of his team's work"),
    ((0.124, "RB", "early", "any", "top24", "any", "40-150"),
     "a cheap back with a startable season in the last four years keeps his share of the work until a month of games says otherwise"),
    ((0.121, "all", "off", "any", "long", "late", "<30"),
     "the same, and a little more for the cheapest, for whom a roster place is all of the value"),
    ((0.119, "all", "season", "any", "t12x2", "OLD", "<150"),
     "two top-12 seasons: an older player like that keeps a starting job this season, even if not for long"),
    ((-0.115, "RB", "late", "yr2", "notop", "dc2", "10-40"),
     "late in his second season and still a backup who has never been startable: his next chance is a year away"),
    ((-0.114, "all", "all", "4-6", "lose", "r1", "10-40"),
     "a former first-round pick nobody pays for on a losing team: the draft price is long spent and the offense does not help"),
    ((0.113, "all", "pre", "any", "big", "top24", "<10"),
     "many big games and a top-24 season behind him: in August he costs nothing and is the first to matter again if he wins a job"),
    ((0.113, "TE", "all", "any", "long", "any", "<150"),
     "a tight end signed for years has time, and tight ends break out late"),
    ((0.109, "TE", "all", "any", "young", "any", "<10"),
     "tight ends rarely score before their third season, so a young one who costs nothing is not a failure yet"),
    ((-0.108, "all", "pre", "any", "notop", "end", "<150"),
     "never startable and on an expiring deal in camp: he plays for a place on the roster first"),
    ((-0.107, "RB", "early", "any", "yprrlo", "any", "500+"),
     "a dear back who gave little as a receiver last season lives on carries and touchdowns, which fall away first when his team trails"),
    ((0.105, "all", "all", "any", "top24", "l0hi", "<150"),
     "a startable season behind him and good scoring last year: he has done it before, so he is not priced as a guess"),
    ((-0.105, "QB", "all", "any", "notop", "any", "10-40"),
     "a cheap quarterback with no startable season in four years: his team is looking for a better one"),
    ((-0.103, "WR", "all", "yr3", "late", "uptrend", "<150"),
     "a late pick in his third season with a few better weeks: teams have seen three years and rarely change their mind"),
    ((0.101, "RB", "season", "rook", "r1", "long", "500+"),
     "a first-round rookie back carries the ball from the first week, and his team controls his best years"),
    ((-0.098, "all", "all", "any", "curlo", "late", "<30"),
     "a late pick who is not scoring this season has no draft slot to keep him on the field"),
    ((0.098, "RB", "all", "yr3", "uptrend", "any", "*"),
     "a back whose scoring rose in his second season is in the best years a back has"),
    ((-0.087, "all", "off", "yr2", "notop", "any", "40-150"),
     "a second-year player who was never startable: a summer of waiting is worth less than a role"),
    ((0.086, "all", "season", "yr3", "xfp0", "r1", "150-500"),
     "a first-round pick in his third season whose team gave him a big share of the work: that is when such players break out"),
    ((0.08, "all", "season", "any", "young", "uptrend", "500+"),
     "young and better last season than the one before: such players are still on their way up"),
    ((0.08, "WR", "all", "any", "long", "notop", "150-500"),
     "a receiver with no startable season yet and years left on his deal: his team is committed to finding out"),
    ((-0.08, "all", "all", "yr3", "snaplo", "any", "*"),
     "in his third season after hardly playing in his second: his team has not found a use for him"),
    ((0.079, "RB", "pre", "any", "unlucky0", "xfp0", "*"),
     "a big share of the work last season for fewer points than it was worth: the work returns in September and the luck evens out"),
    ((0.077, "RB", "late", "any", "long", "any", "*"),
     "late in the season a back signed for years keeps next season's job, and most other backs have to win one"),
    ((-0.073, "all", "season", "yr3", "snaplo", "l0lo", "<30"),
     "in his third season after playing little and scoring little: teams stop waiting at this point"),
    ((0.073, "QB", "off", "any", "big", "top24", "<30"),
     "a quarterback with many big games and a startable season costs next to nothing in the offseason: any job makes him useful in this league"),
    ((0.071, "all", "all", "any", "snap0", "any", "<10"),
     "he played most of his team's snaps last season and costs nothing: his coaches trust him, so he is one injury away from work"),
    ((0.071, "QB", "all", "any", "top24", "snap0", "<10"),
     "a startable quarterback who took nearly every snap last season is still somebody's starter, whatever this price says"),
    ((0.07, "all", "off", "any", "long", "late", "*"),
     "a late pick with years left on his deal has earned that deal, so he keeps his place through the summer"),
    ((-0.07, "all", "season", "any", "comp", "end", "<30"),
     "his team drafted at his position and his deal is ending: he is only holding the place"),
    ((-0.067, "QB", "all", "any", "end", "smallcap", "40-150"),
     "a cheap quarterback on a small deal that is ending is a stopgap: his team is looking for the next one"),
    ((-0.066, "all", "season", "7+", "lucky0", "OLD", "*"),
     "an old player who scored more than his chances were worth: that luck does not come back at his age"),
    ((0.066, "WR", "pre", "4-6", "top24", "any", "150-500"),
     "a receiver in his prime with a top-24 season behind him keeps his starting job through August"),
    ((-0.064, "all", "late", "any", "OLD", "any", "*"),
     "at his age the end of this season may be the end of his value, so each week left counts less"),
    ((0.064, "WR", "early", "any", "long", "late", "*"),
     "a late pick his team has signed for years earned that deal, so he has a role when the season opens"),
    ((-0.06, "all", "late", "any", "lucky0", "any", "*"),
     "he scored more than his chances were worth, and next season's buyers will not pay for that part"),
    ((-0.06, "all", "all", "yr3", "snaplo", "any", "<30"),
     "hardly played in his second season and cheap in his third: his team has not found a use for him"),
    ((0.058, "all", "season", "any", "tgt0", "yprr0", "<150"),
     "a big share of the targets and a lot gained for each route last season: too cheap for a role like that"),
    ((-0.057, "all", "season", "any", "comp", "end", "<10"),
     "his team drafted at his position and his deal is ending: he is only holding the place"),
    ((-0.053, "all", "late", "any", "curlo", "late", "*"),
     "a late pick who has scored little all season is not going to be given next season's job"),
    ((-0.053, "all", "all", "yr3", "end", "any", "*"),
     "a third-year player whose deal is already running out was let go or signed for little: his first team did not wait for him"),
    ((-0.052, "all", "season", "yr2", "late", "smallcap", "<150"),
     "a late pick on a small deal in his second season: his team has little to lose by letting him go"),
    ((0.051, "WR", "pre", "yr3", "unlucky0", "snap0", "*"),
     "going into his third season after playing nearly every snap for fewer points than his targets were worth: the year receivers break out"),
    ((0.049, "QB", "all", "any", "young", "r1", "150-500"),
     "a young first-round quarterback at a mid price: teams give such a passer several years, whatever his first ones look like"),
    ((0.048, "all", "off", "any", "big", "top24", "<10"),
     "many big games and a startable season behind him: he is worth more than nothing until he has no team"),
    ((-0.048, "WR", "all", "7+", "notop", "any", "*"),
     "seven seasons in without a startable one lately: he is a third receiver at best"),
    ((0.046, "RB", "all", "any", "uptrend", "any", "<150"),
     "a back whose scoring rose last season and who is not dear yet: his team is giving him more work"),
    ((0.045, "all", "all", "any", "tgt0", "yprr0", "10-40"),
     "a big share of the targets and a lot gained for each route last season: at a bench price that is worth holding"),
    ((0.045, "all", "season", "any", "curhi", "any", "<150"),
     "he is scoring like a starter this season and is still cheap: the price has not caught up with him"),
    ((-0.045, "WR", "all", "any", "smallcap", "moved", "<10"),
     "a worthless receiver who joined a new team for little money is there to fill a camp or a practice squad"),
    ((-0.043, "all", "off", "any", "end", "notop", "*"),
     "at the end of his deal with no startable season: he has nothing to bargain with in the spring"),
    ((0.042, "WR", "all", "any", "t12x2", "end", "*"),
     "two top-12 seasons in six years: he gets another contract and a starting job, so the end of his deal costs him less"),
    ((-0.04, "RB", "all", "7+", "OLD", "any", "*"),
     "a back past his seventh season and in the ages when backs fall off: his carries go to someone younger"),
    ((0.04, "TE", "off", "any", "long", "any", "40-150"),
     "a tight end signed for years goes through the summer without having to win his place, and tight ends break out late"),
    ((-0.04, "WR", "season", "yr3", "snaplo", "notop", "<150"),
     "a receiver in his third season who has neither played much nor been startable: the next draft brings his replacement"),
    ((0.035, "all", "all", "any", "long", "late", "<10"),
     "a late pick his team has signed for years has a safer place on the roster than his price says"),
    ((0.035, "all", "pre", "rook", "long", "late", "<30"),
     "a late-round rookie has four years on his deal, so his team keeps him to develop"),
    ((-0.033, "all", "off", "any", "OLD", "end", "<30"),
     "old, cheap and at the end of his deal: many like him do not get another one"),
    ((0.03, "all", "all", "7+", "xfp0", "any", "10-40"),
     "a veteran who had a big share of his team's work last season does not lose all of it at once"),
    ((0.029, "TE", "all", "any", "young", "any", "<30"),
     "a cheap young tight end is still learning the position that takes longest, so little scoring is no verdict yet"),
    ((0.029, "all", "season", "any", "top24", "cap", "<30"),
     "a startable season and real money in his deal: he plays when healthy, so he should cost more than a bench place"),
    ((-0.028, "all", "season", "any", "yprrlo", "any", "150-500"),
     "he gained little for each route he ran last season, which seldom improves by itself"),
    ((-0.027, "all", "early", "any", "notop", "any", "<150"),
     "no startable season in four years: the first weeks settle most of the hope left from the summer"),
    ((-0.025, "all", "all", "any", "OLD", "end", "<150"),
     "old for his position and in the last year of his deal: this could be his last job"),
    ((0.025, "QB", "pre", "rook", "long", "any", "*"),
     "a rookie quarterback with four years on his deal gets his chance sooner or later, and camp is when hope is highest"),
    ((-0.024, "WR", "all", "any", "late", "any", "150-500"),
     "a late-round receiver at this price is priced on one hot stretch: his team has the least tied up in him"),
    ((-0.022, "all", "off", "4-6", "comp", "any", "*"),
     "his team brought in more help at his position over the summer, in the years when players get replaced"),
    ((0.02, "all", "early", "any", "long", "late", "150-500"),
     "a late pick his team has signed for years earned that deal, so his role is safe when the season opens"),
    ((-0.015, "all", "off", "any", "notop", "end", "*"),
     "never startable and in the last year of his deal: a summer passes without a better role in sight"),
    ((-0.015, "all", "pre", "any", "notop", "end", "*"),
     "never startable and in the last year of his deal: camp is where he loses his place"),
    ((0.014, "all", "early", "any", "curhi", "late", "*"),
     "a late pick scoring well in the first weeks has won a job, and his price is slow to believe it"),
    ((0.014, "all", "all", "4-6", "top12", "win", "150-500"),
     "a player with a top season in his prime years on a winning team is priced for less than he has already shown"),
    ((0.003, "TE", "season", "any", "long", "any", "<150"),
     "a tight end signed for years keeps his snaps through a quiet season, and tight ends break out late"),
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
    if "e_x_retired" in R: f = np.where(np.nan_to_num(R["e_x_retired"].to_numpy(float)) > 0, 0.0, f)      # nothing about him matters any more
    return np.asarray(V, dtype=float) * np.exp(f)
