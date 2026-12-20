```
FAAB readiness: 29/43 metric targets met, 49/117 column targets met; all calls pass: NO (must); ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.218  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.211  target <=0.225
  --     3 Trades: Spearman of the two sides: 0.929  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.680  target >=0.6667
  ok     6 Picks-only trades (held out of the fit): normalized error: 0.183  target <=0.185
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.529  target <=0.58
  ok    9a Summer (May-Jul) trades: normalized error: 0.207  target <=0.225
  ok    9b August trades: normalized error: 0.217  target <=0.225
  --    10 Players-for-picks trades: normalized error: 0.229  target <=0.225
  --    13 Depth bias: side with more pieces (+ = rated too high): 0.135  target |x|<=0.075
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.117  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: 0.041  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.206  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.181  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.275  target >=0.25  [pooled/unweighted 0.304]
  ok    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.265  target >=0.25  [pooled/unweighted 0.243]
  --    19 Highest failed bid vs value (Spearman, within season-phase): 0.265  target >=0.33  [pooled/unweighted 0.302]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.155  target >=0.15  [pooled/unweighted 0.155]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.244  target >=0.225  [pooled/unweighted 0.269]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.661  target >=0.625  [pooled/unweighted 0.504]
  ok    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.025
  ok    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.176  target <=0.25
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.048  target <=0.05
  ok    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.845  target <=1.125  [pooled/unweighted 1.088]
  --    26 Add-for-drop swaps: added worth more than dropped: 0.515  target >=0.6

[cuts]
  ok    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.659  target >=0.65
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.159  target <=0.1
  ok    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.008  target <=0.025

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.960  target >=0.9
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.822  target >=0.8
  --    33 2021 vet draft: Spearman of order with value the day before: 0.471  target >=0.6

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.793  target >=0.88
  ok   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.716  target >=0.6
  --   34b Vote items with two votes in agreement: share FAAB agrees: 0.740  target >=0.75
  --   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.609  target >=0.65
   ?   35a Votes A/B: share agreeing, unweighted: 0.734  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.755  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.375  target >=0.75  [pooled/unweighted 0.237]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.762  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.255  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.851  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.703  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.528  target >=0.6

[calls]
  -- 42_all Every league call passes (MUST): NO  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.775  target >=0.83
  --    44 League chat valuations only (Spearman): 0.762  target >=0.79

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.994  target >=0.98
  ok    46 Share of player-weeks moving 10+ rank-percentile points: 0.017  target <=0.0175

[columns] 49/117 met; misses: c9 0.009 (target >=0.009); c10 0.020 (target >=0.046); c15 0.523 (target >=0.572); c27 0.296 (target >=0.335); c30 0.494 (target >=0.541); c32 0.560 (target >=0.581); c39 0.203 (target >=0.248); c40 0.101 (target >=0.114); c41 0.160 (target >=0.171); c42 -0.024 (target >=-0.017); c43 0.071 (target >=0.108); c44 -0.085 (target >=-0.070); c45 -0.018 (target >=0.000); c46 -0.243 (target >=-0.210); c48 0.532 (target >=0.565); c50 0.183 (target <=0.172); c52 0.061 (target >=0.150); c53 0.762 (target >=0.852); c54 0.803 (target >=0.849); c56 0.528 (target >=0.705); c57 0.768 (target >=0.833); c58 0.819 (target >=0.878); c60 0.531 (target >=0.627); c61 0.885 (target >=0.946); c62 0.858 (target >=0.900); c63 0.650 (target >=0.688); c64 0.593 (target >=0.792); c65 0.902 (target >=0.946); c66 0.790 (target >=0.815); c67 0.590 (target >=0.626); c68 0.549 (target >=0.864); c69 0.878 (target >=0.934); c70 0.632 (target >=0.714); c72 0.543 (target >=0.857); c73 0.439 (target >=0.486); c74 0.640 (target >=0.728); c75 0.659 (target >=0.740); c78 0.312 (target >=0.443); c79 0.767 (target >=0.826); c80 0.765 (target >=0.827); c81 0.602 (target >=0.691); c82 0.546 (target >=0.598); c83 0.749 (target >=0.825); c84 0.724 (target >=0.790); c85 0.478 (target >=0.561); c86 0.479 (target >=0.647); c87 0.797 (target >=0.863); c88 0.674 (target >=0.718); c89 0.501 (target >=0.586); c90 0.557 (target >=0.679); c93 0.353 (target >=0.400); c94 0.533 (target >=0.611); c97 0.259 (target >=0.375); c98 0.486 (target >=0.632); c103 0.311 (target >=0.318); c105 0.325 (target >=0.329); c107 0.517 (target >=0.547); c108 0.661 (target >=0.726); c109 0.260 (target >=0.294); c110 0.254 (target >=0.290); c111 0.264 (target >=0.295); c112 0.257 (target >=0.288); c113 0.807 (target >=0.884); c114 0.673 (target >=0.719); c115 0.525 (target >=0.527); c116 0.582 (target >=0.641); c117 128.473 (target <=127.200); c118 3.952 (target <=3.945)

failing calls: Hurts down (<= $1,800); Jalen Hurts down (< $1,580)
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #3; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(20s)
```
