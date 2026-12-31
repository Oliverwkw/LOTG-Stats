```
FAAB readiness: 29/49 metric targets met, 106/133 column targets met; all calls pass: yes; ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.214  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.200  target <=0.2044 (KTC's score)
  ok     3 Trades: Spearman of the two sides: 0.933  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.691  target >=0.6667
  ok     6 Picks-only trades (held out of the fit): normalized error: 0.170  target <=0.1818 (KTC's score)
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.462  target <=0.5128 (KTC's score)
  ok    9a Summer (May-Jul) trades: normalized error: 0.186  target <=0.1859 (KTC's score)
  ok    9b August trades: normalized error: 0.201  target <=0.2032 (KTC's score)
  ok    10 Players-for-picks trades: normalized error: 0.199  target <=0.2202 (KTC's score)
  ok    13 Depth bias: side with more pieces (+ = rated too high): 0.069  target |x|<=0.07003 (KTC's score)
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.120  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: 0.010  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.234  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.210  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.259  target >=0.25  [pooled/unweighted 0.292]
  ok    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.259  target >=0.25  [pooled/unweighted 0.261]
  ok    19 Highest failed bid vs value (Spearman, within season-phase): 0.333  target >=0.33  [pooled/unweighted 0.377]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.214  target >=0.1551 (KTC's score)  [pooled/unweighted 0.222]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.250  target >=0.225  [pooled/unweighted 0.278]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.661  target >=0.625  [pooled/unweighted 0.498]
  --    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.003205 (KTC's score)
  --    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.093  target <=0.0641 (KTC's score)
  --   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.035  target <=0.02244 (KTC's score)
  --   24c Unowned players valued over $25: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.020  target <=0.00453 (KTC's score)  [pooled/unweighted 0.011]
  --   24d Unowned players valued over $10: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.058  target <=0.02123 (KTC's score)  [pooled/unweighted 0.051]
  --   24e Unowned quarterbacks valued over $25: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.024  target <=0.007075 (KTC's score)  [pooled/unweighted 0.015]
  --   24f Unowned quarterbacks valued over $10: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.069  target <=0.05088 (KTC's score)  [pooled/unweighted 0.051]
  --   24g Players over $50 and unowned for two weeks in season (three Tuesdays in a row): worst season since 2022, adjusted for roster size: 2.000  target <=0 (KTC's score)
  --    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.823  target <=0.7448 (KTC's score)  [pooled/unweighted 0.982]
  ok    26 Add-for-drop swaps: added worth more than dropped: 0.601  target >=0.6

[cuts]
  --    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.726  target >=0.7804 (KTC's score)
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.136  target <=0.1
  --    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.010  target <=0.001297 (KTC's score)
  --   29b Drops valued over $200 on the drop day (count, 2020+, every drop): 23.000  target <=18 (KTC's score)

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.961  target >=0.9344 (KTC's score)
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.840  target >=0.8381 (KTC's score)
  ok    33 2021 vet draft: Spearman of order with value the day before: 0.639  target >=0.6184 (KTC's score)

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.840  target >=0.88
  --   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.764  target >=0.7702 (KTC's score)
  ok   34b Vote items with two votes in agreement: share FAAB agrees: 0.835  target >=0.8268 (KTC's score)
  ok   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.739  target >=0.6957 (KTC's score)
   ?   35a Votes A/B: share agreeing, unweighted: 0.830  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.856  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.470  target >=0.75  [pooled/unweighted 0.367]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.910  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.246  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.906  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.749  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.518  target >=0.6

[calls]
  ok 42_all Every league call passes (MUST): yes  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.834  target >=0.8682 (KTC's score)
  --    44 League chat valuations only (Spearman): 0.847  target >=0.8552 (KTC's score)

[stability]
  --    45 Week-to-week rank stability (Spearman): 0.996  target >=0.9959 (KTC's score)
  --    46 Share of player-weeks moving 10+ rank-percentile points: 0.014  target <=0.01268 (KTC's score)

[columns] 106/133 met; misses: c30 0.471 (target >=0.541); c43 0.106 (target >=0.108); c45 0.050 (target >=0.073, KTC); c46 -0.186 (target >=-0.163, KTC); c53 0.826 (target >=0.852); c61 0.927 (target >=0.946); c62 0.873 (target >=0.900); c74 0.666 (target >=0.728); c75 0.653 (target >=0.740); c79 0.764 (target >=0.826); c80 0.755 (target >=0.827); c83 0.782 (target >=0.825); c84 0.760 (target >=0.790); c87 0.838 (target >=0.863); c88 0.688 (target >=0.718); c101 0.595 (target >=0.601); c103 0.312 (target >=0.323, KTC); c104 0.317 (target >=0.323, KTC); c105 0.325 (target >=0.336, KTC); c106 0.332 (target >=0.336, KTC); c107 0.524 (target >=0.547); c108 0.662 (target >=0.726); c113 0.809 (target >=0.884); c114 0.671 (target >=0.719); c116 0.581 (target >=0.641); c125 0.036 (target >=0.087, KTC); c126 -0.236 (target >=-0.212, KTC)
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #2; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(23s)
```
