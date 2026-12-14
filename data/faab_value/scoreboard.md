```
FAAB readiness: 32/43 metric targets met, 39/117 column targets met; all calls pass: yes; ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.222  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.222  target <=0.225
  ok     3 Trades: Spearman of the two sides: 0.929  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.687  target >=0.6667
  --     6 Picks-only trades (held out of the fit): normalized error: 0.205  target <=0.185
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.570  target <=0.58
  ok    9a Summer (May-Jul) trades: normalized error: 0.223  target <=0.225
  ok    9b August trades: normalized error: 0.223  target <=0.225
  ok    10 Players-for-picks trades: normalized error: 0.223  target <=0.225
  --    13 Depth bias: side with more pieces (+ = rated too high): 0.122  target |x|<=0.075
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.122  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: 0.036  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.198  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.184  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.255  target >=0.25  [pooled/unweighted 0.312]
  --    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.218  target >=0.25  [pooled/unweighted 0.241]
  --    19 Highest failed bid vs value (Spearman, within season-phase): 0.261  target >=0.33  [pooled/unweighted 0.338]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.153  target >=0.15  [pooled/unweighted 0.158]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.234  target >=0.225  [pooled/unweighted 0.283]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.675  target >=0.625  [pooled/unweighted 0.516]
  ok    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.025
  ok    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.151  target <=0.25
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.045  target <=0.05
  ok    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.875  target <=1.125  [pooled/unweighted 1.071]
  --    26 Add-for-drop swaps: added worth more than dropped: 0.532  target >=0.6

[cuts]
  ok    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.665  target >=0.65
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.157  target <=0.1
  ok    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.008  target <=0.025

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.960  target >=0.9
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.813  target >=0.8
  --    33 2021 vet draft: Spearman of order with value the day before: 0.475  target >=0.6

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.804  target >=0.88
  ok   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.722  target >=0.6
  ok   34b Vote items with two votes in agreement: share FAAB agrees: 0.771  target >=0.75
  ok   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.652  target >=0.65
   ?   35a Votes A/B: share agreeing, unweighted: 0.748  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.766  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.393  target >=0.75  [pooled/unweighted 0.244]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.811  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.250  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.893  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.645  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.533  target >=0.6

[calls]
  ok 42_all Every league call passes (MUST): yes  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.777  target >=0.83
  --    44 League chat valuations only (Spearman): 0.757  target >=0.79

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.994  target >=0.98
  ok    46 Share of player-weeks moving 10+ rank-percentile points: 0.017  target <=0.0175

[columns] 39/117 met; misses: c10 -0.007 (target >=0.046); c15 0.531 (target >=0.572); c18 0.510 (target >=0.559); c19 0.281 (target >=0.291); c21 0.548 (target >=0.597); c22 0.269 (target >=0.287); c24 0.463 (target >=0.494); c26 0.220 (target >=0.221); c27 0.260 (target >=0.335); c30 0.497 (target >=0.541); c32 0.562 (target >=0.581); c33 0.526 (target >=0.548); c35 0.374 (target >=0.379); c39 0.213 (target >=0.248); c40 0.110 (target >=0.114); c41 0.162 (target >=0.171); c43 0.071 (target >=0.108); c44 -0.085 (target >=-0.070); c45 -0.016 (target >=0.000); c46 -0.239 (target >=-0.210); c48 0.524 (target >=0.565); c49 0.592 (target >=0.624); c50 0.183 (target <=0.172); c52 0.066 (target >=0.150); c53 0.764 (target >=0.852); c54 0.807 (target >=0.849); c55 0.635 (target >=0.675); c56 0.538 (target >=0.705); c57 0.759 (target >=0.833); c58 0.815 (target >=0.878); c60 0.528 (target >=0.627); c61 0.872 (target >=0.946); c62 0.845 (target >=0.900); c63 0.639 (target >=0.688); c64 0.578 (target >=0.792); c65 0.891 (target >=0.946); c66 0.779 (target >=0.815); c67 0.596 (target >=0.626); c68 0.542 (target >=0.864); c69 0.870 (target >=0.934); c70 0.616 (target >=0.714); c72 0.542 (target >=0.857); c73 0.443 (target >=0.486); c74 0.630 (target >=0.728); c75 0.650 (target >=0.740); c77 0.265 (target >=0.328); c78 0.308 (target >=0.443); c79 0.766 (target >=0.826); c80 0.758 (target >=0.827); c81 0.593 (target >=0.691); c82 0.552 (target >=0.598); c83 0.749 (target >=0.825); c84 0.719 (target >=0.790); c85 0.474 (target >=0.561); c86 0.478 (target >=0.647); c87 0.802 (target >=0.863); c88 0.657 (target >=0.718); c89 0.497 (target >=0.586); c90 0.557 (target >=0.679); c91 0.803 (target >=0.830); c92 0.613 (target >=0.622); c93 0.333 (target >=0.400); c94 0.524 (target >=0.611); c97 0.258 (target >=0.375); c98 0.486 (target >=0.632); c101 0.596 (target >=0.601); c102 0.597 (target >=0.600); c103 0.310 (target >=0.318); c105 0.323 (target >=0.329); c107 0.514 (target >=0.547); c108 0.661 (target >=0.726); c109 0.268 (target >=0.294); c110 0.264 (target >=0.290); c111 0.269 (target >=0.295); c112 0.262 (target >=0.288); c113 0.807 (target >=0.884); c114 0.673 (target >=0.719); c116 0.581 (target >=0.641)
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #3; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(20s)
```
