```
FAAB readiness: 44/49 metric targets met, 108/133 column targets met; all calls pass: yes; ready: no

[trades]
  ok     1 Trades: mean |log ratio| / random pairings (normalized error): 0.214  target <=0.225
  ok     2 Trades: median |log ratio| / random median: 0.205  target <=0.225
  ok     3 Trades: Spearman of the two sides: 0.934  target >=0.929
  ok     4 Trades: share one side over 2x the other (+$25 pad): 0.097  target <=0.1
  ok     5 Trades: share within 50%: 0.683  target >=0.6667
  ok     6 Picks-only trades (held out of the fit): normalized error: 0.180  target <=0.185
  ok     7 Multi-team trades (held out): mean |log ratio| per team: 0.519  target <=0.58
  ok    9a Summer (May-Jul) trades: normalized error: 0.200  target <=0.225
  ok    9b August trades: normalized error: 0.207  target <=0.225
  ok    10 Players-for-picks trades: normalized error: 0.198  target <=0.225
  --    13 Depth bias: side with more pieces (+ = rated too high): 0.104  target |x|<=0.075
  ok    14 Star bias: side with KTC's best asset (+ = rated too high): 0.111  target |x|<=0.125
  ok    15 Youth bias: side with a 0-1 year player: -0.009  target |x|<=0.05
  ok   16a Hindsight: value diff 1 year later vs Net points (Spearman): 0.210  target >=0.19
  ok   16b Hindsight: value diff 2 years later vs Net points (Spearman): 0.191  target >=0.17

[waivers]
  ok    17 Winning bids incl. $0 vs value (Spearman, within season-phase): 0.258  target >=0.25  [pooled/unweighted 0.292]
  ok    18 Winning bids > $0 vs value (Spearman, within season-phase): 0.260  target >=0.25  [pooled/unweighted 0.258]
  --    19 Highest failed bid vs value (Spearman, within season-phase): 0.266  target >=0.33  [pooled/unweighted 0.340]
  ok    20 Number of bidders vs value (Spearman, within season-phase): 0.223  target >=0.15  [pooled/unweighted 0.223]
  ok    21 Top bid incl. failed vs value (Spearman, within season-phase): 0.239  target >=0.225  [pooled/unweighted 0.272]
  ok    22 AUC: paid waiver add worth more than a $0 pickup (same season-phase): 0.661  target >=0.625  [pooled/unweighted 0.488]
  ok    23 $0 pickups valued over $100 (2022+, FAAB seasons): 0.010  target <=0.025
  ok    24 $0 pickups valued over $25 (2022+, FAAB seasons): 0.090  target <=0.25
  ok   24b $0 pickups valued over $50 (2022+, FAAB seasons): 0.038  target <=0.05
  ok   24c Unowned players valued over $25: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.024  target <=0.025  [pooled/unweighted 0.012]
  ok   24d Unowned players valued over $10: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.049  target <=0.05  [pooled/unweighted 0.042]
  ok   24e Unowned quarterbacks valued over $25: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.026  target <=0.05  [pooled/unweighted 0.016]
  ok   24f Unowned quarterbacks valued over $10: worst season since 2022, adjusted for roster size (NFL active roster or reserve, weeks 1-17): 0.075  target <=0.08  [pooled/unweighted 0.055]
  ok   24g Players over $50 and unowned for two weeks in season (three Tuesdays in a row): worst season since 2022, adjusted for roster size: 2.000  target <=2
  ok    25 Level error |log value/bid|, bids > $0, each season-phase's typical ratio removed: 0.813  target <=1.125  [pooled/unweighted 0.983]
  ok    26 Add-for-drop swaps: added worth more than dropped: 0.600  target >=0.6

[cuts]
  ok    27 Cuts within the roster's bottom 4 (to 2022) / 6 (2023-24) / 7 (2025+); NFL-injured mates count half: 0.728  target >=0.65
  --    28 Cuts: mean percentile within the roster (NFL-injured mates count half): 0.139  target <=0.1
  ok    29 Cuts valued over $100 the day before (2022+, FAAB seasons): 0.008  target <=0.025
  ok   29b Drops valued over $200 on the drop day (count, 2020+, every drop): 22.000  target <=22

[drafts]
  ok    30 Rookie drafts: Spearman of league order with value the day before (mean of years): 0.962  target >=0.9
  ok    32 2020 startup draft: Spearman of order with draft-day value: 0.841  target >=0.8
  ok    33 2021 vet draft: Spearman of order with value the day before: 0.647  target >=0.6

[votes]
   ?    34 Votes A/B: share agreeing (each voter 1 unit per board, single-voter boards x0.5): 0.783  target >=0.88
  ok   34a Vote items with one vote (A/B pairs + price checks): share FAAB agrees: 0.717  target >=0.6
  ok   34b Vote items with two votes in agreement: share FAAB agrees: 0.805  target >=0.75
  ok   34c Vote items won 2-1 / 3-2: share FAAB agrees with the winner: 0.652  target >=0.65
   ?   35a Votes A/B: share agreeing, unweighted: 0.768  target >=0.88
   ?   35b Votes A/B: share agreeing, each team weighs the same: 0.787  target >=0.88
  --    36 Votes where FAAB and KTC disagree: share FAAB is right (weighted as 34): 0.362  target >=0.75  [pooled/unweighted 0.259]
   ?    37 Votes with 2+ teams: share agreeing with the majority: 0.861  target >=0.95
  --    38 Votes 'even': mean |log ratio| of the pair: 0.268  target <=0.2
   ?    39 Verdict 'lower than shown': share now lower (weighted): 0.884  target >=0.8
   ?    40 Verdict 'higher than shown': share now higher (weighted): 0.693  target >=0.8
   ?    41 Verdict 'about right': share within 15% of shown (weighted): 0.453  target >=0.6

[calls]
  ok 42_all Every league call passes (MUST): yes  
  ok   42b O-Score must: Jefferson (shmuel256), McBride (stevenb123), Hill (LWebs53), Dalvin Cook (AceMatthew) trades in the FAAB O-Score top X, X >= 6; the Cook trade may sit anywhere in the top 10 (MUST): yes  

[chat]
  ok    43 League chat prices vs value (Spearman): 0.831  target >=0.83
  ok    44 League chat valuations only (Spearman): 0.843  target >=0.79

[stability]
  ok    45 Week-to-week rank stability (Spearman): 0.995  target >=0.98
  ok    46 Share of player-weeks moving 10+ rank-percentile points: 0.016  target <=0.0175

[columns] 108/133 met; misses: c30 0.474 (target >=0.541); c43 0.086 (target >=0.108); c44 -0.071 (target >=-0.070); c53 0.825 (target >=0.852); c61 0.922 (target >=0.946); c62 0.872 (target >=0.900); c65 0.945 (target >=0.946); c74 0.669 (target >=0.728); c75 0.650 (target >=0.740); c79 0.766 (target >=0.826); c80 0.758 (target >=0.827); c83 0.778 (target >=0.825); c84 0.742 (target >=0.790); c87 0.829 (target >=0.863); c88 0.683 (target >=0.718); c101 0.595 (target >=0.601); c103 0.312 (target >=0.318); c105 0.325 (target >=0.329); c107 0.524 (target >=0.547); c108 0.662 (target >=0.726); c113 0.809 (target >=0.884); c114 0.671 (target >=0.719); c116 0.581 (target >=0.641); c117 129.606 (target <=128.820); c124 0.337 (target >=0.342)
O-Score must (X = 6): Sam's (shmuel256) Justin Jefferson trade, 2020-09-15 KTC #2 FAAB #2; Steve's (stevenb123) Trey McBride trade, 2023-03-14 KTC #1 FAAB #1; Luke's (LWebs53) Tyreek Hill trade, 2022-07-15 KTC #3 FAAB #2; Matthew's (AceMatthew) Dalvin Cook trade (sold Cook for picks), 2020-11-29 KTC #4 FAAB #7

(43s)
```
