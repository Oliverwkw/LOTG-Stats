```
FAAB readiness: 29/43 metric targets met, 50/117 column targets met; all calls pass: NO (must); ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.219  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.218  target <=0.225
  --     3 Trades: Spearman of the two sides: 0.928  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.676  target >=0.6667
  ok     6 Picks-only trades (held out of the fit): normalized error: 0.184  target <=0.185
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.527  target <=0.58
  ok    9a Summer (May-Jul) trades: normalized error: 0.208  target <=0.225
  ok    9b August trades: normalized error: 0.218  target <=0.225
  --    10 Players-for-picks trades: normalized error: 0.229  target <=0.225
  --    13 Depth bias: side with more pieces (+ = rated too high): 0.139  target |x|<=0.075
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.120  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: 0.041  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.202  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.177  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.276  target >=0.25  [pooled/unweighted 0.314]
  ok    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.265  target >=0.25  [pooled/unweighted 0.258]
  --    19 Highest failed bid vs value (Spearman, within season-phase): 0.266  target >=0.33  [pooled/unweighted 0.316]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.165  target >=0.15  [pooled/unweighted 0.164]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.248  target >=0.225  [pooled/unweighted 0.278]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.662  target >=0.625  [pooled/unweighted 0.505]
  ok    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.025
  ok    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.176  target <=0.25
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.048  target <=0.05
  ok    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.836  target <=1.125  [pooled/unweighted 1.091]
  --    26 Add-for-drop swaps: added worth more than dropped: 0.520  target >=0.6

[cuts]
  ok    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.660  target >=0.65
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.159  target <=0.1
  ok    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.008  target <=0.025

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.960  target >=0.9
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.821  target >=0.8
  --    33 2021 vet draft: Spearman of order with value the day before: 0.471  target >=0.6

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.790  target >=0.88
  ok   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.726  target >=0.6
  --   34b Vote items with two votes in agreement: share FAAB agrees: 0.740  target >=0.75
  --   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.609  target >=0.65
   ?   35a Votes A/B: share agreeing, unweighted: 0.733  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.752  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.369  target >=0.75  [pooled/unweighted 0.230]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.754  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.254  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.890  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.636  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.493  target >=0.6

[calls]
  -- 42_all Every league call passes (MUST): NO  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.776  target >=0.83
  --    44 League chat valuations only (Spearman): 0.762  target >=0.79

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.994  target >=0.98
  ok    46 Share of player-weeks moving 10+ rank-percentile points: 0.017  target <=0.0175

[columns] 50/117 met; misses: c10 0.014 (target >=0.046); c15 0.525 (target >=0.572); c27 0.294 (target >=0.335); c30 0.493 (target >=0.541); c32 0.560 (target >=0.581); c39 0.204 (target >=0.248); c40 0.103 (target >=0.114); c41 0.161 (target >=0.171); c42 -0.023 (target >=-0.017); c43 0.070 (target >=0.108); c44 -0.087 (target >=-0.070); c45 -0.014 (target >=0.000); c46 -0.240 (target >=-0.210); c48 0.524 (target >=0.565); c50 0.183 (target <=0.172); c52 0.066 (target >=0.150); c53 0.765 (target >=0.852); c54 0.805 (target >=0.849); c56 0.539 (target >=0.705); c57 0.770 (target >=0.833); c58 0.822 (target >=0.878); c60 0.551 (target >=0.627); c61 0.886 (target >=0.946); c62 0.858 (target >=0.900); c63 0.651 (target >=0.688); c64 0.592 (target >=0.792); c65 0.902 (target >=0.946); c66 0.793 (target >=0.815); c67 0.590 (target >=0.626); c68 0.553 (target >=0.864); c69 0.876 (target >=0.934); c70 0.631 (target >=0.714); c72 0.533 (target >=0.857); c73 0.438 (target >=0.486); c74 0.639 (target >=0.728); c75 0.658 (target >=0.740); c78 0.312 (target >=0.443); c79 0.767 (target >=0.826); c80 0.765 (target >=0.827); c81 0.602 (target >=0.691); c82 0.547 (target >=0.598); c83 0.748 (target >=0.825); c84 0.724 (target >=0.790); c85 0.479 (target >=0.561); c86 0.481 (target >=0.647); c87 0.796 (target >=0.863); c88 0.673 (target >=0.718); c89 0.502 (target >=0.586); c90 0.557 (target >=0.679); c93 0.353 (target >=0.400); c94 0.535 (target >=0.611); c97 0.258 (target >=0.375); c98 0.488 (target >=0.632); c101 0.596 (target >=0.601); c102 0.597 (target >=0.600); c103 0.310 (target >=0.318); c105 0.323 (target >=0.329); c107 0.515 (target >=0.547); c108 0.664 (target >=0.726); c109 0.268 (target >=0.294); c110 0.264 (target >=0.290); c111 0.269 (target >=0.295); c112 0.262 (target >=0.288); c113 0.808 (target >=0.884); c114 0.672 (target >=0.719); c115 0.526 (target >=0.527); c116 0.581 (target >=0.641)

failing calls: Loveland > 1.4x Kittle; Justin Herbert a low first; Bowers below Jefferson; votes 2026-10-24: Michael Pittman Jr. about $71; Colston Loveland stays near the reviewed $1,563
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #3; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(29s)
```
