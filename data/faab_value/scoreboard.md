```
FAAB readiness: 21/47 metric targets met, 17/117 column targets met; all calls pass: NO (must); ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.220  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.217  target <=0.225
  --     3 Trades: Spearman of the two sides: 0.929  target >=0.94
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.093  target <=0.1
  --     5 Trades: share within 50%: 0.649  target >=0.6667
  --     6 Picks-only trades (held out of the fit): normalized error: 0.212  target <=0.185
  --     7 Multi-team trades (held out): mean |log ratio| per team: 0.617  target <=0.58
  ok    9a Summer (May-Jul) trades: normalized error: 0.220  target <=0.225
  ok    9b August trades: normalized error: 0.217  target <=0.225
  ok    10 Players-for-picks trades: normalized error: 0.219  target <=0.225
  --    13 Depth bias: side with more pieces (+ = rated too high): 0.117  target |x|<=0.05
  --    14 Star bias: side with KTC's best asset (+ = rated too high): 0.126  target |x|<=0.05
  ok    15 Youth bias: side with a 0-1 year player: 0.032  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.210  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.179  target >=0.17

[waivers]
  --    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.227  target >=0.25  [pooled/unweighted 0.265]
  --    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.166  target >=0.25  [pooled/unweighted 0.175]
  --    19 Highest failed bid vs value (Spearman, within season-phase): 0.227  target >=0.33  [pooled/unweighted 0.319]
  --    20 Number of bidders vs value (Spearman, within season-phase): 0.129  target >=0.15  [pooled/unweighted 0.139]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.226  target >=0.225  [pooled/unweighted 0.253]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.662  target >=0.625  [pooled/unweighted 0.535]
  ok    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.025
  ok    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.160  target <=0.25
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.048  target <=0.05
  ok    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 1.033  target <=1.125  [pooled/unweighted 1.152]
  --    26 Add-for-drop swaps: added worth more than dropped: 0.538  target >=0.6

[cuts]
  --    27 Cuts within the roster's bottom 2 (to 2022) / 4 (2023-24) / 5 (2025+); NFL-injured mates count half: 0.475  target >=0.65
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.160  target <=0.1
  ok    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.019  target <=0.025

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.959  target >=0.9
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.803  target >=0.8
  --    33 2021 vet draft: Spearman of order with value the day before: 0.451  target >=0.6

[votes]
  --    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.750  target >=0.88
  --   35a Votes A/B: share agreeing, unweighted: 0.738  target >=0.88
  --   35b Votes A/B: share agreeing, each team weighs the same: 0.749  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.318  target >=0.75  [pooled/unweighted 0.241]
  --    37 Votes with 2+ teams: share agreeing with the majority: 0.787  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.259  target <=0.2
  ok    39 Verdict 'lower than shown': share now lower (weighted): 0.851  target >=0.8
  --    40 Verdict 'higher than shown': share now higher (weighted): 0.677  target >=0.8
  --    41 Verdict 'about right': share within 15% of shown (weighted): 0.444  target >=0.6

[calls]
  -- 42_all Every league call passes (MUST): NO  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.772  target >=0.88
  --    44 League chat valuations only (Spearman): 0.768  target >=0.8

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.992  target >=0.98
  --    46 Share of player-weeks moving 10+ rank-percentile points: 0.027  target <=0.0175

[columns] 17/117 met; misses: c10 -0.001 (target >=0.042); c12 0.180 (target >=0.235); c15 0.538 (target >=0.572); c16 0.043 (target <=0.036); c18 0.494 (target >=0.559); c19 0.271 (target >=0.291); c20 0.247 (target >=0.252); c21 0.497 (target >=0.597); c22 0.279 (target >=0.287); c23 0.132 (target >=0.147); c24 0.399 (target >=0.494); c25 0.202 (target >=0.220); c26 0.205 (target >=0.221); c27 0.238 (target >=0.335); c30 0.503 (target >=0.541); c31 0.065 (target <=0.057); c32 0.552 (target >=0.581); c33 0.509 (target >=0.548); c34 0.410 (target >=0.432); c35 0.335 (target >=0.379); c36 0.289 (target >=0.353); c37 0.288 (target >=0.299); c39 0.195 (target >=0.248); c40 0.099 (target >=0.114); c41 0.152 (target >=0.171); c42 -0.023 (target >=-0.017); c43 0.068 (target >=0.108); c44 -0.092 (target >=-0.070); c45 -0.032 (target >=0.067); c46 -0.254 (target >=-0.163); c48 0.524 (target >=0.565); c49 0.593 (target >=0.624); c50 0.184 (target <=0.172); c52 0.055 (target >=0.150); c53 0.752 (target >=0.852); c54 0.804 (target >=0.849); c55 0.575 (target >=0.675); c56 0.524 (target >=0.705); c57 0.752 (target >=0.833); c58 0.813 (target >=0.878); c59 0.613 (target >=0.628); c60 0.540 (target >=0.627); c61 0.867 (target >=0.946); c62 0.838 (target >=0.900); c63 0.622 (target >=0.688); c64 0.574 (target >=0.792); c65 0.865 (target >=0.946); c66 0.758 (target >=0.815); c67 0.585 (target >=0.626); c68 0.545 (target >=0.864); c69 0.855 (target >=0.934); c70 0.623 (target >=0.714); c71 0.522 (target >=0.536); c72 0.533 (target >=0.857); c73 0.446 (target >=0.486); c74 0.638 (target >=0.728); c75 0.653 (target >=0.740); c76 0.274 (target <=0.261); c77 0.261 (target >=0.328); c78 0.313 (target >=0.443); c79 0.762 (target >=0.826); c80 0.749 (target >=0.827); c81 0.586 (target >=0.691); c82 0.555 (target >=0.598); c83 0.741 (target >=0.825); c84 0.709 (target >=0.790); c85 0.460 (target >=0.561); c86 0.481 (target >=0.647); c87 0.779 (target >=0.863); c88 0.647 (target >=0.718); c89 0.527 (target >=0.586); c90 0.583 (target >=0.679); c91 0.751 (target >=0.830); c92 0.557 (target >=0.622); c93 0.346 (target >=0.400); c94 0.535 (target >=0.611); c95 0.681 (target >=0.753); c96 0.459 (target >=0.521); c97 0.268 (target >=0.375); c98 0.496 (target >=0.632); c99 0.729 (target >=0.799); c100 0.715 (target >=0.785); c101 0.595 (target >=0.656); c102 0.596 (target >=0.657); c103 0.316 (target >=0.347); c104 0.304 (target >=0.334); c105 0.326 (target >=0.359); c106 0.316 (target >=0.347); c107 0.514 (target >=0.547); c108 0.659 (target >=0.726); c109 0.267 (target >=0.294); c110 0.264 (target >=0.290); c111 0.268 (target >=0.295); c112 0.262 (target >=0.288); c113 0.805 (target >=0.884); c114 0.674 (target >=0.719); c115 0.536 (target >=0.576); c116 0.583 (target >=0.641); c117 126.595 (target <=114.073); c118 3.931 (target <=3.532)

failing calls: Mixon (no team) cheap
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #3; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #6

(19s)
```
