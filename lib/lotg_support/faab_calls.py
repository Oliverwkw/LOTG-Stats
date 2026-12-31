"""The league's calls about player value (the 2026-10 league chat and Oliver's reviews), as TESTS on a board.

Nothing here sets a value. The general rules in `faab_value` are fitted so the board passes these, and the same
list is the regression test afterwards: if a later season's data breaks one, it shows up as a failed check,
never as a hand edit. Each test returns a hinge loss in log units (0 = passes). A call names the board it was
made about (2026-10-24); it is a test of that date's board only.

Each group of calls is judged on the board of the day it was made (CALL_DATES: the first review of the 2026-10-24
board, the second review on 2026-10-25, the league chat thread of 2026-10-25/26, dated by its last day), so data
that arrived after a call (a later game, a later KTC move) never counts for or against it. Where the inputs hold no
full board for a call's date, the latest full board before it stands in (see `faab_value.Evidence.call_boards`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CALLS_DATE = "2026-10-24"                                  # the reviewed board (reviewed_board_<date>.csv)
CALL_DATES = ("2026-10-24", "2026-10-25", "2026-10-26", "2026-11-03", "2026-11-18", "2026-11-20", "2026-11-22", "2026-11-23", "2026-11-24", "2026-12-10", "2026-12-13")
# first review, second review, league chat consensus (10-26), chat (TLaw/Lamar, 11-03), votes (11-18), chat (top WRs / Ladd, 11-20)
# Oliver 2026-11-09: McConkey cut to a low first / top-2 second, Coker to at least a mid second (his breakout call folded
# in), Henderson's low-first call dropped (it was Oliver's, not the league's); prices are the 2026 pick board's slots.
LOW_FIRST = ["Dak Prescott", "Justin Herbert", "Jordan Love", "Omarion Hampton", "Denzel Boston",
             "A.J. Brown", "Bo Nix", "Bucky Irving", "Luther Burden", "Emeka Egbuka",
             "Parker Washington", "Bryce Young"]
UNDER_FIRST = ["George Kittle", "Matthew Stafford", "Baker Mayfield", "Jadarian Price"]   # Etienne: left to the system (2026-10-25)
REVIEW_AT = {"Tucker Kraft": 800}      # Oliver 2026-11-09: Kraft's reviewed $918 was a bit high; his call centres on $800
MID_TE = ["Sam LaPorta", "Colston Loveland", "Isaiah Likely", "George Kittle", "Tyler Warren", "Kenyon Sadiq", "Tucker Kraft", "Harold Fannin"]
TOP3 = ["Josh Allen", "Jahmyr Gibbs", "Bijan Robinson"]
# Tolerances (round 4, Oliver 2026-11-09): with 3% random noise on every board value about 8 passing calls flip, so a
# call that misses by a hair is not evidence. A range call ("about $1,000", ">= $900") passes within 5% of its bounds;
# a player-over-player call only when extremely close (within 1%). A call's loss is capped (CALL_CAP, log units: a
# miss by about 65%), so no single call can outweigh the trades (Coker + McConkey were 29% of the objective).
# Rating-page votes that count as calls (Oliver 2026-11-10: "anything unanimous with 3+ people in agreement"): every
# league team that answered (3+ teams, each team's latest answer) said the same thing about the value it was shown on that
# board. (Oliver 2026-12-13: "Votes only calls if 3+ majority in agreement": 3+ teams giving the same answer and more than
# half of the teams that answered; the two 3-of-4 items on 10-24 joined then.) "about right" = within VOTE_BAND of the value shown (the vote page's own band); "too low" / "too high" = above /
# below it; a pick = that player over the other. (date, kind, player, shown value or other player)
VOTE_BAND = 0.15
VOTE_CALLS = (
    ("2026-10-24", "up", "Jaxson Dart", 281), ("2026-10-24", "right", "Omar Cooper Jr.", 806),
    ("2026-10-24", "down", "Eli Stowers", 142), ("2026-10-24", "right", "DJ Moore", 266),
    ("2026-10-24", "down", "Chuba Hubbard", 972), ("2026-10-24", "over", "Michael Pittman Jr.", "Isaac TeSlaa"),
    ("2026-10-24", "over", "Jaxson Dart", "DJ Moore"),
    ("2026-10-26", "right", "Jalen Coker", 367), ("2026-10-26", "right", "Tyler Warren", 909),
    ("2026-10-26", "over", "Isaiah Likely", "TreVeyon Henderson"), ("2026-10-26", "right", "Garrett Wilson", 1037),
    ("2026-11-18", "over", "Garrett Wilson", "Elijah Sarratt"), ("2026-11-18", "over", "Omar Cooper Jr.", "George Kittle"),
    ("2026-11-18", "over", "Tucker Kraft", "Brian Thomas Jr."), ("2026-11-18", "up", "Garrett Wilson", 123),
    ("2026-11-18", "down", "Elijah Sarratt", 146), ("2026-11-18", "down", "Jordyn Tyson", 1667),
    ("2026-11-18", "down", "Javonte Williams", 1332),
    ("2026-10-24", "right", "Jonah Coleman", 128), ("2026-10-24", "right", "Michael Pittman Jr.", 71),   # 3 of 4 teams
)
RANGE_TOL = float(np.log(1.05))
PAIR_TOL = float(np.log(1.01))
CALL_CAP = 0.5

MISSING = set()
SUFFIXES = (" Jr.", " Sr.", " II", " III", " IV", " V")

def resolve(n, index):
    """the board's spelling of a call's name: exact, else the one board name that is it plus a suffix (Jr., II, III:
    Sleeper's names carry them, the calls were written without; a silent miss skipped the call, found 2026-11-22)"""
    if n in index: return n
    m = [n + s for s in SUFFIXES if n + s in index]
    return m[0] if len(m) == 1 else n

def calls(v, ref=None, qbs=()):
    """v: Series name -> value (one board for every call), or {call date: Series} (each group on the board of the
    day it was made; a date with no board uses the latest earlier one). ref: Series of the board Oliver reviewed
    (for 'looks alright'). Returns list of (call, loss)."""
    on = lambda d: v if not isinstance(v, dict) else v[max([k for k in v if k <= d] or [min(v)])]
    B = on(CALL_DATES[0])
    def g(n):
        x = float(B.get(resolve(n, B.index), np.nan))
        if np.isnan(x): MISSING.add(n)     # a call naming a player not on the board is skipped: check_names() lists them
        return x
    def gt(a, b, m=0.03): return max(0.0, np.log(g(b)) - np.log(g(a)) + m - PAIR_TOL) if not (np.isnan(g(a)) or np.isnan(g(b))) else 0.0
    def h(x, tol): return max(0.0, x - tol)          # a hinge with its dead zone
    def rng(n, lo, hi):              # lo=0 is "at most hi": no floor (np.log(0) was -inf, the same 0 hinge, plus a warning)
        x = g(n)
        if np.isnan(x): return 0.0
        return (max(0.0, np.log(lo) - np.log(x) - RANGE_TOL) if lo > 0 else 0.0) + max(0.0, np.log(x) - np.log(hi) - RANGE_TOL)
    t = []
    rest = B.drop([n for n in TOP3 if n in B.index]).max()
    t += [(f"{n} above everyone outside the top 3", h(np.log(rest) - np.log(g(n)) + 0.02, PAIR_TOL)) for n in TOP3]
    hi_, lo_ = max(g(n) for n in TOP3), min(g(n) for n in TOP3)
    t += [("top 3 within 15%", h(np.log(hi_ / lo_) - np.log(1.15), RANGE_TOL)), ("top 3 at most about $4,300 (5 firsts is an overpay; top end lower than the reviewed board)", rng("Josh Allen", 3700, 4300) + rng("Jahmyr Gibbs", 3700, 4300))]
    q = B[[n for n in B.index if n in set(qbs)]].sort_values(ascending=False)
    if len(q) > 10:
        t += [("Allen QB1", h(np.log(q.drop("Josh Allen").max()) - np.log(g("Josh Allen")) + 0.02, PAIR_TOL)),
              ("Lamar QB2", h(np.log(q.drop(["Josh Allen", "Lamar Jackson"]).max()) - np.log(g("Lamar Jackson")) + 0.02, PAIR_TOL)),
              ("Hurts QB4 (out for the year)", h(np.log(g("Jalen Hurts")) - np.log(q.drop("Jalen Hurts").iloc[2]), PAIR_TOL)),
              ("Daniels outside the top 10 QBs", h(np.log(g("Jayden Daniels")) - np.log(q.drop("Jayden Daniels").iloc[9]), PAIR_TOL))]
    t += [("Burrow > Mendoza", gt("Joe Burrow", "Fernando Mendoza")), ("Burrow > Tyson", gt("Joe Burrow", "Jordyn Tyson")),
          ("Lamar - Burrow < Tet", h((g("Lamar Jackson") - g("Joe Burrow")) / g("Tetairoa McMillan") - 1.0, RANGE_TOL)),
          ("Herbert > Stafford", gt("Justin Herbert", "Matthew Stafford"))]
    for a in ["Puka Nacua", "Ja'Marr Chase", "Amon-Ra St. Brown"]:
        t += [(f"{a} > CeeDee", gt(a, "CeeDee Lamb")), (f"{a} > Nabers", gt(a, "Malik Nabers"))]
    jj = B.drop("Justin Jefferson").nlargest(12).iloc[-1]
    t += [("Jefferson top 12", h(np.log(jj) - np.log(g("Justin Jefferson")), PAIR_TOL))]
    t += [("Walker >= Tet", gt("Kenneth Walker", "Tetairoa McMillan", 0.0)), ("Bijan > Tet", gt("Bijan Robinson", "Tetairoa McMillan")),
          ("Bijan > Jeanty", gt("Bijan Robinson", "Ashton Jeanty")), ("Tate > Tyson", gt("Carnell Tate", "Jordyn Tyson")),
          ("Tate > LaPorta", gt("Carnell Tate", "Sam LaPorta")), ("AJ Brown > Ladd", gt("A.J. Brown", "Ladd McConkey")),
          ("Egbuka > Singleton", gt("Emeka Egbuka", "Nicholas Singleton")), ("Likely > Stowers", gt("Isaiah Likely", "Eli Stowers")),
          ("Loveland > 1.4x Kittle", h(np.log(1.4 * g("George Kittle")) - np.log(g("Colston Loveland")), RANGE_TOL)),
          ("Jamo > Hunter", gt("Jameson Williams", "Travis Hunter")), ("Hunter > Addison", gt("Travis Hunter", "Jordan Addison"))]
    t += [("Odunze near Addison", h(np.log(0.8 * g("Jordan Addison")) - np.log(g("Rome Odunze")), RANGE_TOL)),
          ("BTJ below Addison (fell off)", gt("Jordan Addison", "Brian Thomas", 0.0)), ("MHJ below Addison (fell off)", gt("Jordan Addison", "Marvin Harrison", 0.0))]
    t += [("Henry about a first", rng("Derrick Henry", 850, 1250)), ("Golden about $1,000", rng("Matthew Golden", 850, 1250)),
          ("KC about $1,000", rng("KC Concepcion", 850, 1250)),
          ("Lemon below the 1.05", rng("Makai Lemon", 600, 1250)), ("Mixon (no team) cheap", rng("Joe Mixon", 1, 120))]
    t += [(f"{n} a low first", rng(n, 750, 1200)) for n in LOW_FIRST]
    t += [("Derrick Henry a mid-low first (1.07-1.04, $783-1,135)", rng("Derrick Henry", 783, 1135))]   # Oliver 2026-11-10
    t += [("Ladd McConkey a low first / top-2 second ($453-1,200)", rng("Ladd McConkey", 453, 1200)),
          ("Jalen Coker at least a mid second (>= $222)", rng("Jalen Coker", 222, 99999))]
    t += [(f"{n} just under a first", rng(n, 600, 1050)) for n in UNDER_FIRST]
    t += [("McBride below ARSB", gt("Amon-Ra St. Brown", "Trey McBride")), ("Bowers below Jefferson", gt("Justin Jefferson", "Brock Bowers")),
          ("McBride <= $2,700", rng("Trey McBride", 1, 2700)), ("Bowers <= $2,700", rng("Brock Bowers", 1, 2700)),
          ("Stowers <= $300", rng("Eli Stowers", 1, 300)), ("Strange <= $300", rng("Brenton Strange", 1, 300))]
    for n, was in [("Chuba Hubbard", 1500), ("Isaiah Likely", 1252), ("Sam LaPorta", 1286), ("C.J. Stroud", 1252), ("Jordyn Tyson", 1377)]:
        t += [(f"{n} below the ${was:,} flagged as too high", rng(n, 1, 0.85 * was))]
    # second review (2026-10-25)
    B = on(CALL_DATES[1])
    t += [("Walker > CMC", gt("Kenneth Walker", "Christian McCaffrey")), ("Kyren > Tet", gt("Kyren Williams", "Tetairoa McMillan")),
          ("Nabers > Tet", gt("Malik Nabers", "Tetairoa McMillan")), ("London > Olave", gt("Drake London", "Chris Olave")),
          ("London > Golden", gt("Drake London", "Matthew Golden")), ("London > Tate", gt("Drake London", "Carnell Tate", 0.0)),
          ("Jeremiyah Love > Egbuka", gt("Jeremiyah Love", "Emeka Egbuka")), ("Jeremiyah Love > Golden", gt("Jeremiyah Love", "Matthew Golden")),
          ("Zay > AJ Brown", gt("Zay Flowers", "A.J. Brown")), ("Zay > Golden", gt("Zay Flowers", "Matthew Golden")),
          ("Nico up (>= $1,300)", rng("Nico Collins", 1300, 99999)), ("Zay up (>= $1,300)", rng("Zay Flowers", 1300, 99999)),
          ("Jefferson up (>= $2,500)", rng("Justin Jefferson", 2500, 99999)), ("Hurts down (<= $1,800)", rng("Jalen Hurts", 1, 1800)),
          ("Rice up (>= $800)", rng("Rashee Rice", 800, 99999)), ("Michael Wilson up (>= $400)", rng("Michael Wilson", 400, 99999)),
          ("Ollie Gordon down (<= $350)", rng("Ollie Gordon", 1, 350)), ("Etienne down (<= $450)", rng("Travis Etienne", 1, 450)),
          ("Antonio Williams down (<= $300)", rng("Antonio Williams", 1, 300)),
          ("CeeDee > Kyren", gt("CeeDee Lamb", "Kyren Williams")), ("Nabers > London", gt("Malik Nabers", "Drake London")),
          ("Jacobs about a first (>= $900)", rng("Josh Jacobs", 900, 99999)), ("Bucky about a first (>= $900)", rng("Bucky Irving", 900, 99999)),
          ("Addison at best a second (<= $350)", rng("Jordan Addison", 1, 350)), ("Bucky > Tuten", gt("Bucky Irving", "Bhayshul Tuten")),
          ("Jamo down (<= $1,200)", rng("Jameson Williams", 1, 1200)),
          ("Rice down (<= $1,250)", rng("Rashee Rice", 1, 1250)), ("Nico > Rice", gt("Nico Collins", "Rashee Rice")), ("Zay > Rice", gt("Zay Flowers", "Rashee Rice")),
          ("Mahomes > Goff", gt("Patrick Mahomes", "Jared Goff")), ("Mahomes near Lamar (>= 90%)", h(np.log(0.9 * g("Lamar Jackson")) - np.log(g("Patrick Mahomes")), RANGE_TOL)),
          ("Hurts < Mahomes", gt("Patrick Mahomes", "Jalen Hurts")), ("Hurts < Maye", gt("Drake Maye", "Jalen Hurts")), ("Hurts < Caleb", gt("Caleb Williams", "Jalen Hurts")),
          ("Parker Washington like a breakout (>= $700)", rng("Parker Washington", 700, 99999))]
    # league chat consensus (2026-10-25/26, the Bucky/Tuten thread): Tuten ~2.01-2.03, Monangai a mid-low second,
    # Hampton at least Bucky, Henderson at least a high second
    B = on(CALL_DATES[2])
    t += [("Tuten about a 2.01-2.03 ($395-615)", rng("Bhayshul Tuten", 395, 615)), 
          # Monangai a mid-low second ($180-361) retired 2026-11-24 (Oliver): replaced by the 11-24 call below
          ("Hampton >= Bucky", gt("Omarion Hampton", "Bucky Irving", 0.0)), ("Henderson at least a high second (>= $615)", rng("TreVeyon Henderson", 615, 99999)),
          ("Bucky a 1.06-1.07 ($783-875)", rng("Bucky Irving", 783, 875))]                  # Shmuel 1.07, Oliver 1.06, Ben 1.07
    # league chat 2026-11-03 (the TLaw trade-block thread): Lawrence at least Lamar (Ben, Peter, Sam's offer, Oliver)
    B = on(CALL_DATES[3])
    t += [("TLaw >= Lamar (chat 2026-11-03)", gt("Trevor Lawrence", "Lamar Jackson", 0.0))]
    # league chat 2026-11-20 (Ben, Sam, Oliver; Steve on Ladd): JSN, Chase, Puka in that order, a tier above CeeDee,
    # Jefferson and Nabers, Puka above ARSB; Ladd about WR20-25 in dynasty, below Parker Washington, Nico, Pickens, Watson
    B = on(CALL_DATES[5])
    t += [("JSN > Chase (chat 2026-11-20)", gt("Jaxon Smith-Njigba", "Ja'Marr Chase")), ("Chase > Puka (chat 2026-11-20)", gt("Ja'Marr Chase", "Puka Nacua"))]
    nxt = max(g(n) for n in ["CeeDee Lamb", "Justin Jefferson", "Malik Nabers"])
    t += [(f"{n} above CeeDee/Jefferson/Nabers (chat 2026-11-20)", h(np.log(nxt) - np.log(g(n)) + 0.03, PAIR_TOL))
          for n in ["Jaxon Smith-Njigba", "Ja'Marr Chase"]]
    # Puka's lower bounds from that chat (above ARSB, above CeeDee/Jefferson/Nabers) are judged on the 11-24 board below
    # (Oliver 2026-11-24): on 11-20 he carried the Out-tag dock (x0.51), since replaced by IR (x0.83) + his suspension cut
    t += [(f"Ladd below {n} (chat 2026-11-20)", gt(n, "Ladd McConkey")) for n in ["Parker Washington", "Nico Collins", "George Pickens", "Christian Watson"]]
    # Oliver 2026-11-22: Chase Brown is too high: streaks of single-digit games and a pass-first offense; at most $1,500
    B = on(CALL_DATES[6])
    t += [("Chase Brown <= $1,500 (Oliver 2026-11-22)", rng("Chase Brown", 1, 1500))]
    # Oliver 2026-11-22: Kenneth Walker too low: a big year in a new place (Seattle -> Kansas City)
    t += [("Kenneth Walker above the $2,294 flagged as too low (Oliver 2026-11-22)", rng("Kenneth Walker", 1.15 * 2294, 99999))]
    # Oliver 2026-11-22: Penix "worth at least a 3rd or two" (a late 3rd, 3.08, is $58 on the 2026-11-21 board)
    t += [("Penix at least a 3rd (>= $58; Oliver 2026-11-22)", rng("Michael Penix", 58, 99999))]
    # Oliver 2026-11-22: Fannin too high: run-first offense, low ceiling (boom weeks only so big), inconsistent
    t += [("Harold Fannin below the $1,901 flagged as too high (Oliver 2026-11-22)", rng("Harold Fannin Jr.", 1, 0.85 * 1901))]
    # Oliver 2026-11-23 (prices: the 2026-11-23 pick board's slots), loose "less than" calls on purpose: TreVeyon
    # Henderson under $500 (he thinks a low second at best); the 2026 first-round rookies who underperformed are worth less
    # than the slot they went at (Makai Lemon 1.05, Jadarian Price 1.06, KC Concepcion 1.07, Kenyon Sadiq 1.08); Emmett
    # Johnson less than a first (under 1.08, $625; he thinks a good/high second), still Kenneth Walker's backup. The 10-24/10-26 Henderson and Sadiq calls stand (each on its own day's board).
    B = on(CALL_DATES[7])
    t += [("Henderson under $500 (Oliver 2026-11-23)", rng("TreVeyon Henderson", 1, 500)),
          ("Makai Lemon below his 1.05 (< $1,064; Oliver 2026-11-23)", rng("Makai Lemon", 1, 1064)),
          ("Jadarian Price below his 1.06 (< $889; Oliver 2026-11-23)", rng("Jadarian Price", 1, 889)),
          ("KC Concepcion below his 1.07 (< $796; Oliver 2026-11-23)", rng("KC Concepcion", 1, 796)),
          ("Kenyon Sadiq below his 1.08 (< $625; Oliver 2026-11-23)", rng("Kenyon Sadiq", 1, 625)),
          ("Emmett Johnson less than a first (< $625, the 1.08; Oliver 2026-11-23)", rng("Emmett Johnson", 1, 625))]
    # Oliver 2026-11-23 (on the 11-24 board, his first game back): Kyle Monangai around $360 after 1.8 PPR on his return
    B = on(CALL_DATES[8])
    t += [("Monangai around $360 after a bad return (Oliver 2026-11-23)", rng("Kyle Monangai", 1, 360))]
    # Oliver 2026-11-24: Puka back under Chase (expiring contract + conduct suspension), still above ARSB (the 11-20 chat order)
    t += [("Chase > Puka (Oliver 2026-11-24)", gt("Ja'Marr Chase", "Puka Nacua")), ("Puka > ARSB (chat 2026-11-20, judged 11-24)", gt("Puka Nacua", "Amon-Ra St. Brown"))]
    nxt = max(g(n) for n in ["CeeDee Lamb", "Justin Jefferson", "Malik Nabers"])
    t += [("Puka Nacua above CeeDee/Jefferson/Nabers (chat 2026-11-20, judged 11-24)", h(np.log(nxt) - np.log(g("Puka Nacua")) + 0.03, PAIR_TOL))]
    # Oliver 2026-11-24 (round 7, all "fairly loose"): injury cuts too steep on Alec Pierce / Terry McLaurin / Ricky Pearsall /
    # Jalen McMillan; Dameon Pierce and Xavier Legette worthless; Rhamondre Stevenson, Anthony Richardson, Tank Dell higher;
    # Brian Robinson Jr. about a pair of 4ths on IR (Bijan Robinson's long-term handcuff)
    t += [("Alec Pierce up from $40 (> $50)", rng("Alec Pierce", 50, 99999)), ("Terry McLaurin up from $40 (> $45)", rng("Terry McLaurin", 45, 99999)),
          ("Ricky Pearsall up (> $45)", rng("Ricky Pearsall", 45, 99999)), ("Jalen McMillan up (> $45)", rng("Jalen McMillan", 45, 99999)),
          ("Dameon Pierce near worthless (< $20)", rng("Dameon Pierce", 0, 20)), ("Xavier Legette near worthless (< $15)", rng("Xavier Legette", 0, 15)),
          ("Rhamondre Stevenson up (> $40)", rng("Rhamondre Stevenson", 40, 99999)), ("Anthony Richardson up a little (> $20)", rng("Anthony Richardson Sr.", 20, 99999)),
          ("Tank Dell up (> $22)", rng("Tank Dell", 22, 99999)), ("Brian Robinson Jr. about a pair of 4ths on IR ($30-$110)", rng("Brian Robinson Jr.", 30, 110))]
    # Oliver 2026-11-24 (top end, loose): older RBs a bit inflated, Kyren Williams ceding to Blake Corum, Malik Nabers too low,
    # Jalen Hurts and Harold Fannin Jr. still too high (the QB order notes, Caleb > Stroud and Lamar > Maye, are "not calls")
    t += [("Jonathan Taylor down (< $2,350)", rng("Jonathan Taylor", 1, 2350)), ("James Cook down (< $2,430)", rng("James Cook III", 1, 2430)),
          ("Christian McCaffrey down (< $2,350)", rng("Christian McCaffrey", 1, 2350)), ("Kyren Williams down (< $2,240)", rng("Kyren Williams", 1, 2240)),
          ("Malik Nabers up (> $2,330)", rng("Malik Nabers", 2330, 99999)), ("Jalen Hurts down (< $1,580)", rng("Jalen Hurts", 1, 1580)),
          ("Harold Fannin Jr. down (< $1,560)", rng("Harold Fannin Jr.", 1, 1560))]
    # Oliver 2026-11-24 (middle tier, loose)
    t += [("Chase Brown a tad lower (< $1,120)", rng("Chase Brown", 1, 1120)), ("Jameson Williams lower (< $960)", rng("Jameson Williams", 1, 960)),
          ("Sam LaPorta lower (< $830)", rng("Sam LaPorta", 1, 830)), ("Rome Odunze lower (< $760)", rng("Rome Odunze", 1, 760)),
          ("Tyler Warren > Sam LaPorta", gt("Tyler Warren", "Sam LaPorta")), ("Tyler Warren > Kyle Pitts", gt("Tyler Warren", "Kyle Pitts Sr.")),
          ("Kenneth Walker > Kyren Williams", gt("Kenneth Walker III", "Kyren Williams")), ("Travis Hunter down a bit (< $490)", rng("Travis Hunter", 1, 490)),
          ("Emmett Johnson lower on a 2-game sample (< $460)", rng("Emmett Johnson", 1, 460)), 
          # Antonio Williams "lower (< $320)" retired 2026-11-24 (Oliver: 22 points on MNF; WR_SHOWN stays, it applied before the breakout)

          ("Chuba Hubbard way up (> $550)", rng("Chuba Hubbard", 550, 99999))]
    # Oliver 2026-11-24 (middle tier, part 2, loose)
    t += [("Jordan Addison down a peg (< $285)", rng("Jordan Addison", 1, 285)), ("Michael Wilson up (> $500)", rng("Michael Wilson", 500, 99999)),
          ("Kyler Murray a low 3rd at most (< $90)", rng("Kyler Murray", 1, 90)), ("Travis Kelce a 3rd at best (< $137)", rng("Travis Kelce", 1, 137)),
          ("Nicholas Singleton down (< $140)", rng("Nicholas Singleton", 1, 140)), ("Jaylen Warren a mid/high 2nd ($280-$600)", rng("Jaylen Warren", 280, 600)),
          ("Jaylen Warren < Chuba Hubbard", gt("Chuba Hubbard", "Jaylen Warren")), ("Baker Mayfield a big boost (> $200)", rng("Baker Mayfield", 200, 99999)),
          ("Jonathon Brooks > Trevor Etienne", gt("Jonathon Brooks", "Trevor Etienne")), ("Corey Kiner down (< $50)", rng("Corey Kiner", 1, 50)),
          ("Jalen Coker a high 3rd / low 2nd ($120-$300)", rng("Jalen Coker", 120, 300)), ("Jalen Milroe below a 3rd (< $58)", rng("Jalen Milroe", 1, 58)),
          ("LeQuint Allen Jr. down (< $40)", rng("LeQuint Allen Jr.", 1, 40)), ("J.J. McCarthy about a low 3rd ($55-$110)", rng("J.J. McCarthy", 55, 110)),
          ("Josh Downs a mid 3rd ($75-$130)", rng("Josh Downs", 75, 130)), ("Kyle Pitts back up to about $550 ($480-$650)", rng("Kyle Pitts Sr.", 480, 650))]
    t += [(f"{n} a low 4th at best (< $40)", rng(n, 1, 40)) for n in ("Mike Gesicki", "Evan Engram", "Brenton Strange")]
    # Oliver 2026-12-10: Chase Brown keeps falling while he under-produces his touches: about $1,000 at best on the 11-24 board
    t += [("Chase Brown about $1,000 at best (< $1,050; Oliver 2026-12-10, judged 11-24)", rng("Chase Brown", 1, 1050))]
    # Oliver 2026-11-24: Fernando Mendoza too high for two career games; about the 1.01 now (drafted 1.02), no more
    t += [("Fernando Mendoza about the 1.01, no more ($1,500-$1,850)", rng("Fernando Mendoza", 1500, 1850))]
    # Oliver 2026-12-10 (on the 12-10 board): Chase Brown "closer to 850/900 at best" after 12 games under his expected points
    B = on(CALL_DATES[9])
    t += [("Chase Brown $900 at best (Oliver 2026-12-10)", rng("Chase Brown", 1, 900))]
    # Oliver 2026-12-13 (step 1 class B, QBs 31+ age at different rates): Matthew Stafford, MVP last season, is
    # "prob worth a late second" (2.06-2.09 on the 12-13 board: $164-183)
    B = on(CALL_DATES[10])
    t += [("Matthew Stafford about a late 2nd (Oliver 2026-12-13)", rng("Matthew Stafford", 150, 200))]
    # rating-page votes that count as calls (Oliver 2026-11-10: unanimous with 3+ teams agreeing), on the board they were shown
    for d, kind, a, b in VOTE_CALLS:
        B = on(d)
        if kind == "over": t += [(f"votes {d}: {a} > {b}", gt(a, b, 0.0))]
        else:
            lo, hi = {"right": (b / (1 + VOTE_BAND), b * (1 + VOTE_BAND)), "up": (b, 99999), "down": (1, b)}[kind]
            t += [(f"votes {d}: {a} {dict(right='about', up='above', down='below')[kind]} ${b:,.0f}", rng(a, lo, hi))]
    B = on(CALL_DATES[0])
    if ref is not None:
        for n in MID_TE + ["Brock Purdy", "Jared Goff"]:   # "middle TEs good", "Purdy & Goff fine"
            r = REVIEW_AT.get(n, ref[n] if n in ref.index else None)
            m = resolve(n, B.index)   # renamed since (Harold Fannin -> Harold Fannin Jr.)
            if r is not None: t += [(f"{n} stays near the reviewed ${r:,.0f}", rng(m, 0.75 * r, 1.3 * r))]
    return [(n, min(x, CALL_CAP)) for n, x in t]

BUBBLE = (93, 222)   # Oliver 2026-11-09: the bubble is a mid-late second to an early third (2.05 $222 .. 3.03 $93), was $50-300
def vet_bubble(v, exp):
    """'very few guys between a mid-late second and an early third who are not in their first 1-3 years' (replacement level)"""
    e = exp.reindex(v.index); vets = v[e >= 3]
    frac = float(vets.between(*BUBBLE).mean()) if len(vets) else 0.0
    return (f"few veterans valued ${BUBBLE[0]}-{BUBBLE[1]} (replacement level)", max(0.0, frac - 0.03) * 10)
# calls on one player's row on a past date (the inputs keep every trade side's row): (date, name, lo, hi, label). A row
# dated on or up to 7 days before the date stands in (a trade's row is the day before it). Oliver 2026-11-22: Jefferson
# was at his peak at the 2022-09-27 trade ("Chase is worth like 3800 today ... at least 3500 at the time")
ROW_CALLS = (("2022-09-27", "Justin Jefferson", 3500, 99999, "Jefferson >= $3,500 at the 2022-09-27 trade (Oliver 2026-11-22)"),
             # Oliver 2026-12-23: "Make Brady <100 in Jan 2022 a call" (44, "clearly a one year aging 40+ vet"). Judged after the
             # season ended and again on the day his retirement was reported
             ("2022-01-08", "Tom Brady", 1, 100, "Tom Brady under $100 in January 2022 (Oliver 2026-12-23; judged 01-08)"),
             ("2022-01-29", "Tom Brady", 1, 100, "Tom Brady under $100 in January 2022 (Oliver 2026-12-23; judged 01-29)"),
             # "way more than what [Sam] Darnold is worth" now ($169) for "a worse version" of him, at 15.5 points a game
             ("2021-12-05", "Ryan Tannehill", 1, 169, "Ryan Tannehill under Sam Darnold's $169 in December 2021 (Oliver 2026-12-23)"),
             # "Pierce was not worth very much (like $10 max roughly. Call at under 25)": two games as a fill-in
             ("2026-10-22", "Dameon Pierce", 1, 25, "Dameon Pierce under $25 on 2026-10-22 (Oliver 2026-12-23)"),
             # From his list of drops over $250: "28+ journeyman on IR on bad team <30" and "it's <5, so lower is ok" (arrested)
             ("2022-11-06", "Carson Wentz", 1, 30, "Carson Wentz under $30 on 2022-11-06, on IR (Oliver 2026-12-23)"),
             ("2021-11-03", "Henry Ruggs", 0.01, 5, "Henry Ruggs under $5 on 2021-11-03 (Oliver 2026-12-23)"))
# A price a player never fell below over a stretch of time: (first day, last day, player, least $, label). Judged on his lowest
# row in the inputs, which hold one every FLOOR_EVERY days of it (faab_pipeline.row_call_rows).
FLOOR_EVERY = 14
FLOOR_CALLS = (("2020-09-09", "2024-10-16", "Terry McLaurin", 350, "Terry McLaurin never under $350 from the 2020 startup draft to his trade on 2024-10-16 (Oliver 2026-12-24)"),
               ("2023-02-13", "2026-12-29", "Brock Purdy", 275, "Brock Purdy never under $275 since the playoffs of his rookie year (Oliver 2026-12-30)"),
               ("2025-09-06", "2025-09-06", "Chris Godwin Jr.", 100, "Chris Godwin Jr. at least $100 on 2025-09-06 (Oliver 2026-12-31)"))


# Oliver's review (2026-12-23) of the 50 widest add-for-drop swaps since 2021: (date, the player worth more, the other). "Soft
# calls, not hard calls (off by 15-20% is probably fine but aim for correct player higher)": a pair passes until the first is
# more than PAIR_TOL below the second. Will Shipley is judged the day after the swap: Saquon Barkley and Tank Bigsby were
# listed out on 10-07.
PAIR_TOL = float(np.log(1 / 0.8))
PAIR_CALLS = (("2021-09-15", "Cole Kmet", "Ben Roethlisberger"), ("2026-01-13", "Tank Bigsby", "Audric Estime"),
              ("2026-09-29", "Roman Wilson", "Kaleb Johnson"), ("2026-10-07", "Will Shipley", "Tank Bigsby"),
              ("2023-09-05", "Tank Dell", "Leonard Fournette"), ("2024-08-18", "Derrick Henry", "Najee Harris"),
              ("2024-01-05", "Devin Singletary", "Dameon Pierce"), ("2020-09-24", "Denzel Mims", "KJ Hamler"))
# the ones no rule reaches yet; `faab_value.py calls` lists them, but they do not count as calls (Isaiah Likely's case was a
# preseason no input holds). Oliver dropped Jauan Jennings > Dameon Pierce the same day for the Pierce price in ROW_CALLS.
PAIR_OPEN = (("2022-09-08", "Terry McLaurin", "Hunter Renfrow"), ("2022-09-05", "Isaiah Likely", "Van Jefferson"), ("2022-12-22", "Chuba Hubbard", "Ryan Tannehill"))


# (Oliver's one-by-one price review, 2026-12-24 to 26) each price he marked as a call; "very rough" ones carry his 20% either way. A call
# over a stretch of days is read on a few of them. (date, player, low, high, what he said)
REVIEW_CALLS = (("2026-11-08", "Josh Jacobs", 867, 1301, "about $1,084 before the game he left hurt, very rough"),
                ("2021-09-28", "Christian Kirk", 1, 483, "never above about $483 while in Arizona"),
                ("2021-06-15", "Curtis Samuel", 1, 250, "at most three thirds from March 2021 until he played for Washington"),
                ("2024-12-26", "Travis Kelce", 147, 483, "worth a second"),
                ("2023-10-04", "Alexander Mattison", 1, 312, "at most $312: a back must not rise after bad starts"),
                ("2021-12-06", "DeAndre Hopkins", 1006, 1510, "about $1,258 or a bit less, very rough"),
                ("2023-11-23", "De'Von Achane", 600, 1500, "$600 to $1,500"),
                ("2022-10-19", "Gabe Davis", 210, 316, "about $263, very rough"),
                ("2020-10-02", "Justin Herbert", 1171, 1757, "about $1,464, very rough"),
                ("2026-09-12", "Jacory Croskey-Merritt", 80, 120, "about $100"),
                ("2026-09-12", "Kenneth Walker III", 615, 1749, "a first"),
                ("2026-09-12", "Javonte Williams", 440, 660, "two seconds"), ("2026-09-12", "D'Andre Swift", 440, 660, "two seconds"),
                ("2021-02-07", "Tee Higgins", 800, 1560, "$800 to $1,560"),
                ("2020-10-15", "Jameis Winston", 1, 300, "at most about $300 as a Saint"),
                ("2022-07-26", "Jalen Hurts", 900, 1500, "$900 to $1,500"),
                ("2020-09-09", "Josh Allen", 900, 9999, "at least $900"),
                ("2025-02-15", "Mike Evans", 217, 331, "about $271 from January to the draft, very rough"),
                ("2025-06-15", "Mike Evans", 150, 306, "$150 to a middle second after the Emeka Egbuka pick"),
                ("2025-09-26", "Mike Evans", 55, 9999, "at least a third after the September injury"),
                ("2025-01-20", "Xavier Legette", 1, 130, "at most a high third"), ("2025-09-10", "Xavier Legette", 1, 87, "at most a middle third"),
                ("2024-11-08", "Chuba Hubbard", 290, 540, "about the 2.02 after his extension, very rough"),
                ("2020-10-15", "Austin Ekeler", 1000, 9999, "over $1,000 the whole time he was hurt"),
                ("2020-11-15", "Austin Ekeler", 1000, 9999, "over $1,000 the whole time he was hurt"),
                ("2025-12-02", "Tucker Kraft", 750, 9999, "at least $750 from the injury to week 3 of the next season"),
                ("2026-05-12", "Tucker Kraft", 750, 9999, "at least $750 from the injury to week 3 of the next season"),
                ("2026-09-15", "Tucker Kraft", 750, 9999, "at least $750 from the injury to week 3 of the next season"),
                ("2020-11-24", "Chase Claypool", 1035, 1553, "about $1,294, very rough"),
                ("2023-11-23", "Kenny Gainwell", 1, 20, "at most $20"), ("2026-04-14", "Joe Mixon", 10, 25, "$10 to $25: 29, released, unsigned, missed 2025"),
                ("2020-09-22", "Todd Gurley", 1, 1200, "never over $1,200 after he left the Rams"), ("2020-10-13", "Todd Gurley", 1, 1200, "never over $1,200 after he left the Rams"),
                ("2020-11-01", "Todd Gurley", 1, 1200, "never over $1,200 after he left the Rams"), ("2020-11-23", "Todd Gurley", 1, 1200, "never over $1,200 after he left the Rams"),
                ("2026-11-12", "Shedeur Sanders", 55, 9999, "at least a low third from November 6"), ("2026-12-01", "Shedeur Sanders", 55, 9999, "at least a low third from November 6"),
                ("2023-08-24", "Tony Pollard", 793, 9999, "worth more than the picks he was traded for"),
                ("2026-05-26", "Cam Skattebo", 500, 9999, "at least $500"),
                ("2026-10-07", "CJ Donaldson", 1, 10, "under $10 every day through week 14"), ("2026-11-24", "CJ Donaldson", 1, 10, "under $10 every day through week 14"),
                ("2026-12-14", "CJ Donaldson", 1, 10, "under $10 every day through week 14"),
                ("2023-11-09", "Joshua Dobbs", 1, 150, "never over $150 while he started in 2023"), ("2023-11-17", "Joshua Dobbs", 1, 150, "never over $150 while he started in 2023"),
                ("2023-11-23", "Joshua Dobbs", 1, 150, "never over $150 while he started in 2023"), ("2023-11-27", "Joshua Dobbs", 1, 150, "never over $150 while he started in 2023"),
                ("2025-07-30", "Najee Harris", 1, 100, "under $100 after the July 2025 eye injury and the first-round rookie"),
                ("2025-08-25", "Najee Harris", 1, 100, "under $100 after the July 2025 eye injury and the first-round rookie"),
                ("2022-09-08", "Aaron Jones Sr.", 615, 9999, "at least a low first, probably much higher"),
                ("2020-09-29", "Allen Lazard", 71, 147, "about $109 after the 26-point game, within 35%"),
                ("2020-10-15", "Allen Lazard", 49, 101, "about $75 all the time he was hurt, within 35%"),
                ("2021-09-14", "Cam Akers", 186, 9999, "at least the 2.08 all year after the July 2021 injury"),
                ("2021-12-20", "Cam Akers", 186, 9999, "at least the 2.08 all year after the July 2021 injury"),
                ("2021-07-06", "Cam Akers", 558, 1158, "about the 2.01 before the July 2021 injury, very very rough"),
                ("2026-09-06", "Jordyn Tyson", 650, 1150, "about $964: a college injury history and a hamstring"),
                ("2020-10-19", "Joshua Kelley", 1, 130, "never over a third in his career"), ("2020-10-24", "Joshua Kelley", 1, 130, "never over a third in his career"),
                ("2020-10-29", "Joshua Kelley", 1, 130, "never over a third in his career"),
                ("2020-11-10", "Christian Kirk", 1, 483, "never over $483 in Arizona"),
                ("2026-11-09", "Josh Jacobs", 640, 960, "about $800, he left the game hurt, very rough"),
                ("2026-01-13", "Quentin Johnston", 1, 437, "at most $437"), ("2026-01-05", "George Pickens", 1200, 2300, "between $1,200 and $2,300"),
                ("2026-01-02", "Wan'Dale Robinson", 1, 800, "$800 at most in January 2026"),
                ("2024-11-02", "Chuba Hubbard", 104, 192, "about $148, very very rough"), ("2024-11-05", "Chuba Hubbard", 142, 264, "about $203, very very rough"),
                ("2024-11-08", "Chuba Hubbard", 270, 540, "about $415 once extended, very very rough"),
                ("2020-11-10", "Allen Lazard", 49, 101, "about $75 the whole time he was out"),
                # any first before the August 24, 2021 injury ($618: the last first that week), a lower one after it (under his $937 the week before), never rising while hurt
                # (tests/test_faab_value.py reads every day)
                ("2021-08-17", "Travis Etienne Jr.", 618, 9999, "worth a first before the August 2021 injury"),
                ("2021-08-31", "Travis Etienne Jr.", 620, 900, "a lower first after the injury, not going back up while hurt"),
                ("2021-09-28", "Travis Etienne Jr.", 624, 900, "a lower first after the injury, not going back up while hurt"),
                ("2021-11-23", "Travis Etienne Jr.", 625, 900, "a lower first after the injury, not going back up while hurt"),
                ("2022-01-25", "Travis Etienne Jr.", 626, 900, "a lower first after the injury, not going back up while hurt"),
                ("2024-11-22", "Jaylen Warren", 75, 9999, "over $75 after his 15.4-point game"), ("2024-11-26", "Jaylen Warren", 75, 9999, "over $75 after his 15.4-point game"),
                ("2024-12-01", "Jaylen Warren", 75, 9999, "over $75 after his 15.4-point game"),
                *((d, "Nyheim Miller-Hines", 1, 150, "no more than $150 while he was unsigned") for d in ("2021-02-09", "2021-04-20", "2021-06-15", "2021-08-31", "2021-09-14")),
                ("2024-01-09", "Marcus Mariota", 1, 15, "under $15"),
                *((d, "Alec Pierce", 350, 580, "around the 2.01, down to about $350, after the big contract with Michael Pittman Jr. gone, very rough") for d in ("2026-03-17", "2026-05-12", "2026-08-07", "2026-09-07", "2026-09-19")),
                ("2020-09-09", "Gus Edwards", 1, 10, "under $10 that September"),
                ("2020-09-10", "Gus Edwards", 1, 10, "under $10 that September"),
                ("2020-09-15", "Gus Edwards", 1, 10, "under $10 that September"),
                ("2020-09-22", "Gus Edwards", 1, 10, "under $10 that September"),
                ("2020-09-29", "Gus Edwards", 1, 10, "under $10 that September"),
                ("2026-09-26", "Alec Pierce", 131, 197, "around the 2.06 once the injury ended his season, very rough"),
                ("2026-12-22", "Alec Pierce", 131, 197, "around the 2.06 once the injury ended his season, very rough"),
                # Oliver 2026-12-30
                ("2023-02-21", "Carson Wentz", 0.01, 20, "no more than $20, a week before Washington cut him"),
                *((d, "Mitchell Trubisky", 35, 75, "$35 to $75 while he was a free agent") for d in ("2021-01-12", "2021-02-02", "2021-02-23", "2021-03-16")),
                *((d, "Mitchell Trubisky", 0.01, 20, "under $20 once he signed as a backup") for d in ("2021-04-06", "2021-05-25", "2021-07-20", "2021-09-14", "2021-11-09", "2021-12-28")),
                ("2023-01-03", "Zay Jones", 0.01, 30, "under $30, dropped soon after without a fuss"))
# one player worth less than another every day of a stretch, read on the published daily prices (first day, last day, the lesser, the other, what he said)
BELOW_CALLS = (("2024-05-07", "2025-02-09", "Sam Darnold", "J.J. McCarthy", "Sam Darnold under J.J. McCarthy through McCarthy's rookie year (Oliver 2026-12-28; until the Super Bowl is Claude's reading)"),)
# a player worth more on every day of one stretch than on any day of another, read on the published daily prices (first day, last day, first and last day of the other, player, what he said)
OVER_SELF_CALLS = (("2023-11-17", "2024-01-07", "2023-09-01", "2023-11-16", "Jake Browning", "Jake Browning worth more while Joe Burrow was out in 2023 than when he was healthy (Oliver 2026-12-30, 2023 only)"),)
# trades he called: (key in the trade log, the team, the least it loses on trade day, what he said)
TRADE_CALLS = (("2023-08-24 12:20:27|plehv79|stevenb123", "stevenb123", 200, "Tony Pollard for his own 2026 1st: an under-value tanking move"),
               ("2023-08-24 11:41:45|shmuel256|stevenb123", "stevenb123", 200, "Jalin Hyatt for his own 2024 1st: an under-value tanking move"))
# the review's calls no rule reaches yet; they do not count as calls until one does
REVIEW_OPEN = (("2020-09-27", "Allen Lazard", 32, 67),)
ROW_CALLS = ROW_CALLS + tuple((d, n, lo, hi, f"{n} on {d}: {t} (Oliver, price review)") for d, n, lo, hi, t in REVIEW_CALLS)


def row_calls(R, V):
    """[(label, loss)] for ROW_CALLS, FLOOR_CALLS and PAIR_CALLS on the inputs rows R (values V, aligned with R)"""
    at = _row_value(R, V); out = []
    for day, name, lo, hi, label in ROW_CALLS:
        x = at(day, name)
        if x is None: continue
        out.append((label, max(0.0, np.log(lo) - np.log(x) - RANGE_TOL) + max(0.0, np.log(x) - np.log(hi) - RANGE_TOL)))
    d = pd.to_datetime(R.date); names = set(R.name.values)
    for a, b, name, lo, label in FLOOR_CALLS:
        v = np.asarray(V, dtype=float)[((R.name == resolve(name, names)) & (d >= a) & (d <= b)).values]; v = v[~np.isnan(v)]
        if len(v): out.append((label, max(0.0, np.log(lo) - np.log(max(v.min(), 0.01)) - RANGE_TOL)))
    return out + [(n, x) for n, x, *_ in pair_calls(R, V)]


def _row_value(R, V):
    d = pd.to_datetime(R.date); names = set(R.name.values)

    def at(day, name):
        name = resolve(name, names)
        if name not in names: MISSING.add(name)
        t = pd.Timestamp(day); m = np.where((R.name.values == name) & (d <= t) & (d >= t - pd.Timedelta(days=7)))[0]
        return float(V[m[np.argmax(d.values[m])]]) if len(m) else None
    return at


def pair_calls(R, V, pairs=None):
    """[(label, loss, value of the first, value of the second)] for PAIR_CALLS (or `pairs`); a pair without both rows is left out"""
    at = _row_value(R, V); out = []
    for day, a, b in PAIR_CALLS if pairs is None else pairs:
        x, y = at(day, a), at(day, b)
        if x is None or y is None: continue
        out.append((f"{a} > {b} on {day} (soft, Oliver 2026-12-23)", max(0.0, np.log(max(y, 1.0)) - np.log(max(x, 1.0)) - PAIR_TOL), x, y))
    return out


def score(v, ref=None, qbs=(), others_w=0.15, exp=None):
    """sum of call losses + a light pull of everyone else toward the reviewed board ('a lot of the rest looks alright')"""
    t = calls(v, ref, qbs)
    v = v if not isinstance(v, dict) else v[min(v)]      # the first review's board: the bubble and the 'rest looks alright' pull
    if exp is not None: t.append(vet_bubble(v, exp))
    loss = sum(x for _, x in t)
    if ref is not None:
        named = {resolve(n, v.index) for n in LOW_FIRST + UNDER_FIRST + MID_TE + TOP3 + ["Derrick Henry"]}
        o = [n for n in ref.index if n in v.index and n not in named and ref[n] >= 50]
        loss += others_w * float(np.mean(np.abs(np.log(v[o].values) - np.log(ref[o].values))))
    return loss, t
