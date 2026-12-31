```
FAAB readiness: 39/49 metric targets met, 107/133 column targets met; all calls pass: yes; ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.212  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.195  target <=0.2044 (KTC's score)
  ok     3 Trades: Spearman of the two sides: 0.936  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.683  target >=0.6667
  ok     6 Picks-only trades (held out of the fit): normalized error: 0.172  target <=0.1818 (KTC's score)
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.476  target <=0.5128 (KTC's score)
  ok    9a Summer (May-Jul) trades: normalized error: 0.185  target <=0.1859 (KTC's score)
  ok    9b August trades: normalized error: 0.201  target <=0.2032 (KTC's score)
  ok    10 Players-for-picks trades: normalized error: 0.194  target <=0.2202 (KTC's score)
  ok    13 Depth bias: side with more pieces (+ = rated too high): 0.066  target |x|<=0.07003 (KTC's score)
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.113  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: 0.011  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.238  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.203  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.251  target >=0.25  [pooled/unweighted 0.287]
  ok    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.256  target >=0.25  [pooled/unweighted 0.252]
  ok    19 Highest failed bid vs value (Spearman, within season-phase): 0.331  target >=0.33  [pooled/unweighted 0.407]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.200  target >=0.15  [pooled/unweighted 0.209]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.244  target >=0.225  [pooled/unweighted 0.280]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.660  target >=0.625  [pooled/unweighted 0.493]
  --    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.003205 (KTC's score)
  --    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.090  target <=0.0641 (KTC's score)
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.022  target <=0.02244 (KTC's score)
  ok   24c Unowned players valued over $25: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.020  target <=0.025  [pooled/unweighted 0.010]
  ok   24d Unowned players valued over $10: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.047  target <=0.05  [pooled/unweighted 0.043]
  ok   24e Unowned quarterbacks valued over $25: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.022  target <=0.05  [pooled/unweighted 0.015]
  ok   24f Unowned quarterbacks valued over $10: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.067  target <=0.08  [pooled/unweighted 0.049]
  ok   24g Players over $50 and unowned for two weeks in season (three Tuesdays in a row): worst season since 2022, adjusted for roster size: 2.000  target <=2
  --    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.820  target <=0.7448 (KTC's score)  [pooled/unweighted 0.973]
  ok    26 Add-for-drop swaps: added worth more than dropped: 0.602  target >=0.6

[cuts]
  --    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.717  target >=0.7804 (KTC's score)
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.135  target <=0.1
  --    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.008  target <=0.001297 (KTC's score)
  --   29b Drops valued over $200 on the drop day (count, 2020+, every drop): 21.000  target <=18 (KTC's score)

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.959  target >=0.9344 (KTC's score)
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.841  target >=0.8381 (KTC's score)
  ok    33 2021 vet draft: Spearman of order with value the day before: 0.636  target >=0.6184 (KTC's score)

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.829  target >=0.88
  ok   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.773  target >=0.7702 (KTC's score)
  ok   34b Vote items with two votes in agreement: share FAAB agrees: 0.835  target >=0.8268 (KTC's score)
  ok   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.739  target >=0.6957 (KTC's score)
   ?   35a Votes A/B: share agreeing, unweighted: 0.819  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.845  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.446  target >=0.75  [pooled/unweighted 0.343]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.885  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.239  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.923  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.732  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.476  target >=0.6

[calls]
  ok 42_all Every league call passes (MUST): yes  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  --    43 League chat prices vs value (Spearman): 0.838  target >=0.8682 (KTC's score)
  ok    44 League chat valuations only (Spearman): 0.855  target >=0.8552 (KTC's score)

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.996  target >=0.9959 (KTC's score)
  ok    46 Share of player-weeks moving 10+ rank-percentile points: 0.012  target <=0.01268 (KTC's score)

[columns] 107/133 met; misses: c30 0.470 (target >=0.541); c45 0.053 (target >=0.073, KTC); c46 -0.189 (target >=-0.163, KTC); c53 0.826 (target >=0.852); c61 0.929 (target >=0.946); c62 0.874 (target >=0.900); c74 0.662 (target >=0.728); c75 0.647 (target >=0.740); c79 0.762 (target >=0.826); c80 0.755 (target >=0.827); c83 0.770 (target >=0.825); c84 0.747 (target >=0.790); c87 0.812 (target >=0.863); c88 0.676 (target >=0.718); c101 0.595 (target >=0.601); c103 0.312 (target >=0.323, KTC); c104 0.317 (target >=0.323, KTC); c105 0.325 (target >=0.336, KTC); c106 0.332 (target >=0.336, KTC); c107 0.525 (target >=0.547); c108 0.660 (target >=0.726); c113 0.810 (target >=0.884); c114 0.671 (target >=0.719); c116 0.581 (target >=0.641); c125 0.033 (target >=0.087, KTC); c126 -0.237 (target >=-0.212, KTC)
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #2; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(22s)
```
