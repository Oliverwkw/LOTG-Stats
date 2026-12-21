```
FAAB readiness: 34/43 metric targets met, 56/117 column targets met; all calls pass: yes; ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.218  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.212  target <=0.225
  ok     3 Trades: Spearman of the two sides: 0.930  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.680  target >=0.6667
  ok     6 Picks-only trades (held out of the fit): normalized error: 0.183  target <=0.185
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.531  target <=0.58
  ok    9a Summer (May-Jul) trades: normalized error: 0.209  target <=0.225
  ok    9b August trades: normalized error: 0.214  target <=0.225
  ok    10 Players-for-picks trades: normalized error: 0.224  target <=0.225
  --    13 Depth bias: side with more pieces (+ = rated too high): 0.135  target |x|<=0.075
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.115  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: 0.029  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.213  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.179  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.271  target >=0.25  [pooled/unweighted 0.299]
  ok    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.258  target >=0.25  [pooled/unweighted 0.234]
  --    19 Highest failed bid vs value (Spearman, within season-phase): 0.260  target >=0.33  [pooled/unweighted 0.296]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.154  target >=0.15  [pooled/unweighted 0.154]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.242  target >=0.225  [pooled/unweighted 0.266]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.657  target >=0.625  [pooled/unweighted 0.502]
  ok    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.025
  ok    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.170  target <=0.25
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.048  target <=0.05
  ok    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.848  target <=1.125  [pooled/unweighted 1.085]
  --    26 Add-for-drop swaps: added worth more than dropped: 0.519  target >=0.6

[cuts]
  ok    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.665  target >=0.65
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.158  target <=0.1
  ok    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.008  target <=0.025

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.958  target >=0.9
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.821  target >=0.8
  --    33 2021 vet draft: Spearman of order with value the day before: 0.454  target >=0.6

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.769  target >=0.88
  ok   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.710  target >=0.6
  ok   34b Vote items with two votes in agreement: share FAAB agrees: 0.753  target >=0.75
  ok   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.652  target >=0.65
   ?   35a Votes A/B: share agreeing, unweighted: 0.737  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.758  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.339  target >=0.75  [pooled/unweighted 0.237]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.787  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.255  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.875  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.710  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.493  target >=0.6

[calls]
  ok 42_all Every league call passes (MUST): yes  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.778  target >=0.83
  --    44 League chat valuations only (Spearman): 0.764  target >=0.79

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.994  target >=0.98
  ok    46 Share of player-weeks moving 10+ rank-percentile points: 0.017  target <=0.0175

[columns] 56/117 met; misses: c10 0.016 (target >=0.046); c15 0.524 (target >=0.572); c27 0.295 (target >=0.335); c30 0.490 (target >=0.541); c32 0.562 (target >=0.581); c39 0.203 (target >=0.248); c41 0.160 (target >=0.171); c42 -0.025 (target >=-0.017); c43 0.073 (target >=0.108); c44 -0.085 (target >=-0.070); c45 -0.017 (target >=0.000); c46 -0.239 (target >=-0.210); c48 0.533 (target >=0.565); c50 0.183 (target <=0.172); c52 0.064 (target >=0.150); c53 0.764 (target >=0.852); c54 0.807 (target >=0.849); c56 0.528 (target >=0.705); c57 0.766 (target >=0.833); c58 0.820 (target >=0.878); c60 0.533 (target >=0.627); c61 0.885 (target >=0.946); c62 0.859 (target >=0.900); c63 0.650 (target >=0.688); c64 0.591 (target >=0.792); c65 0.903 (target >=0.946); c66 0.791 (target >=0.815); c67 0.590 (target >=0.626); c68 0.549 (target >=0.864); c69 0.879 (target >=0.934); c70 0.634 (target >=0.714); c72 0.543 (target >=0.857); c73 0.437 (target >=0.486); c74 0.638 (target >=0.728); c75 0.658 (target >=0.740); c78 0.311 (target >=0.443); c79 0.764 (target >=0.826); c80 0.764 (target >=0.827); c81 0.603 (target >=0.691); c82 0.545 (target >=0.598); c83 0.748 (target >=0.825); c84 0.725 (target >=0.790); c85 0.476 (target >=0.561); c86 0.477 (target >=0.647); c87 0.797 (target >=0.863); c88 0.675 (target >=0.718); c89 0.501 (target >=0.586); c90 0.557 (target >=0.679); c93 0.353 (target >=0.400); c94 0.533 (target >=0.611); c97 0.259 (target >=0.375); c98 0.487 (target >=0.632); c103 0.311 (target >=0.318); c105 0.325 (target >=0.329); c107 0.517 (target >=0.547); c108 0.661 (target >=0.726); c110 0.254 (target >=0.290); c112 0.257 (target >=0.288); c113 0.807 (target >=0.884); c114 0.673 (target >=0.719); c116 0.582 (target >=0.641)
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #3; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(21s)
```
