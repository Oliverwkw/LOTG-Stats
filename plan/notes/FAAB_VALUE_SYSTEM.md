# FAAB value system and the rating page

What every QB/RB/WR/TE is worth in the league's own FAAB dollars on a date. The values come from stats only and
use only what was known that day, the way the league values players. A 1.05 rookie pick is about $1,050.

## How a value is made

1. **Base value (frozen, 2026-11-10; see "The frozen base" below)**:
   - Production value: projected points above superflex replacement, aged by position curves.
   - A stats translator: stats in, never KTC in. It is fitted to the KTC history only as a training scale, on KTC's
     value at the same position rank (so KTC's scale drift is not learned), plus a supply step (a player's predicted
     rank at his position among every board player that week).
   - A league-price model fitted to LOTG drafts, trades and waivers.
   - Every model is fit ONCE on all history and stored in `data/faab_value/frozen/`; a rebuild applies it to every
     date from the 2020 startup draft on. Values are then smoothed causally across dates.
2. **General rules** (`lib/lotg_support/faab_value.py`): about 45 characteristics, such as:
   - usage (expected points), team share, availability, a sustained elite record, QB passing quality;
   - early-career draft and college pedigree, efficiency, volatility and TD dependence, age cliffs;
   - injury status, off-field events, the replacement line (vets ranked below the line are worth about 0).
   - from Oliver's notes on the worst-fit trades (2026-11-07): a veteran TE whose role is within 2.5 expected PPG
     of TE replacement is near waiver level (`te_line`); the replacement line fades in from age 25 to 28 instead of
     sparing only the first three seasons; an older player's drop in expected PPG fades his record boosts
     (`regress`, fitted to 0 so far); a player on any NFL roster (IR, suspended) is never "no NFL team"
     (`e_x_rostered_recent`).
   - second round of Oliver's notes (2026-11-07): the TE line keys on usage levels, not a rank (how many TEs hold a
     real role changes year to year). It has two tiers on a 4th-season-on TE's expected PPG (this season once he
     has 4+ games, else the blend): a capped light drop below `te_thr` (`te_soft`, fitted 11.25) and a harsher one
     below `te_thr2` (`te_line`, 9.5; held at 10 or under on Oliver's call, since the free fit puts one harsh cut
     at 11.1 for -0.03 total). A proven TE (2 of the last 4 seasons at 15+ / 16+ PPR a game, or last season,
     `e_x_s15_4y` / `e_x_s16_4y` / `e_x_ppg_l0`) can get a softer line (`te_relief`, fitted 0).
     The old-player decline: past an age wall (RB 30, WR 31, TE 32; never QBs) a player whose usage (15% = full)
     AND fantasy points per game (game-log PPR; 5% is noise, 20% = full) both fell loses his record boosts
     (`rec_age`, fitted 1.0) and value (`old_cliff`, fitted -1.5): Kelce May 2024 $3,343 -> $435. Requiring the
     points drop spares an old receiver whose role was trimmed while he still scores (Adams, Evans on a new team);
     the first version (usage only, RB wall 29, QBs too) took Adams to $9 and fought the Stafford/Henry/Kittle calls.
     Third round (Ekeler 2024, Adams 2025, the healthy-player misses): availability's clean-record boost has its own
     strength (`avail_up`); the fit keeps it equal to the missed-games one (without it trades improve 1.115 -> 1.105
     but 8 calls fail). `share_age` (team-share talent fades past the age wall) and `anchor_old` (older players pulled
     toward their current-usage value) both fit 0: each one that fixes Ekeler / Adams also takes Henry, Kittle and
     Jacobs below Oliver's calls. `rookie_day3` (day-3 / undrafted rookies held near their slot) fitted -0.25.
     Offseason signings and YPC (Oliver: "offseason signings def should be included"; Najee's YPC): `e_x_moved_off`
     (`faab_features.offseason_move`) = from March 15 to kickoff, his Week-1 team differs from his last team the
     season before (Week-1 roster as the signing, small hindsight); `vet_move` docks a 27+ non-QB who changed teams
     (fitted -0.17); `ypc_bad` docks an RB from his 4th season with under 4.1 yards per carry over the last two
     seasons (`e_x_ypc_2y`, 100+ carries; fitted -1.67). The refit set old_cliff / rec_age to 0 again, so they are
     held at their earlier fitted -1.5 / 1.0 (Kelce May 2024 $435, Oliver's call).
     Follow-up (2026-11-07, Jonnu / Everett / Osborn / Reed): the move flag stays on past kickoff, up to 5 weeks,
     until his first game is in the stats (`no_cur_team`): between kickoff and that game neither e_x_moved_off nor
     e_x_new_team fired, so Jonnu's MIA -> PIT move missed `vet_move` on 2025-09-07. This season's usage fades in
     over a player's first 4 games (`w4`, a quarter a game) wherever a rule switched from last season's number to
     this season's at 4 games (te_x, peak share, the decline's usage and PPG drops, a QB's PPG); Everett / Gesicki
     2022 709% -> 88% off. No params changed (total 7.691 -> 7.672).
     Then (Oliver's call): a WR in his 4th season on who has not had a starter's role (expected PPG over WR
     replacement) last season, the one before, or this season (2+ games) gets the full replacement line whatever
     his age (`wr_no_role`; Osborn Nov 2023 $80 -> $47; Reed 2025 untouched). Tried and rejected: the line by
     season instead of age (Parker Washington's calls: 8.11-8.86), and holding wr_talent / availability at their
     #559 strengths (refits 8.00 / 7.71, both also zero ypc_bad and peak_share). `boom_week` (raise only): a TE
     under 29 (fading from 27) whose best game in the last two complete seasons and this one (`e_x_max_2y`) is
     28+ PPR (+8 = full), for cheap players (under `boom_hi`); held at 1.0 / $1,000 on Oliver's call for Pitts
     (the fit sets it to 0; TE-only costs ~0.05; for every position it lifts old RBs / WRs with one big game and
     costs 0.1-2.2). The first TE tier (`te_soft`) bound opened to -3 and held at -2.0 on Oliver's call (Henry and
     the 9-11 TEs too high): the fit with it free stays at -1.0, but -2.0 refits best of -1.5 / -2.0 / -2.5
     (total 7.470, calls 102/121, trades 1.039) and takes the harsh tier (`te_line`) to 0. Pitts $155 -> $320,
     Kincaid $331 -> $121, Strange $222 -> $85, Kelce $178 -> $55.
     Last round (Oliver, no refit): `boom_week` now needs a 40+ PPR game (TE under 29); every position at 40+ with
     the age fade scored slightly worse (+0.025), so it stays TE-only. Moving 28 -> 40 costs 3 calls (Kraft and
     Likely "stay near the reviewed" fail; they were held up by the 28+ version): total 7.470 -> 7.805, Pitts $320
     -> $255. `fresh_start` (raise only, held 2.17 on Oliver's call: Likely / Worthy June 2026 964% -> 99% off):
     offseason (e_x_moved_off), a non-QB under 28 who moved and followed his head coach (`e_x_coach_follow`, from
     the schedules' coach columns: the new team's coach in its first game = the old team's in its last), with 3+
     games at 15+ PPR in the last three seasons (`e_x_g15_3y`, 5+ = full); it also lifts the TE line and the
     replacement line for him. It reaches only Likely 2026-06-09 in today's inputs.
     Then limited to a player who would otherwise be worth under $200 (`FRESH_MAX`, Oliver): Likely was $13 without it.
     Next round (Oliver, 2026-11-08, from Rachaad White's Sept 2024 trade, model $1,737 vs $373 of picks):
     `ypc_bad` now starts in an RB's 3rd season (exp >= 2: two complete seasons behind `e_x_ypc_2y`), strength
     unchanged (-1.17). White's 3.67 YPC over 2022-23 gives x0.28 -> $493 (Oliver: $400-700). Total 7.816 -> 7.798,
     trades 1.035 -> 1.029, calls 99/121; 12 other evidence rows move (7 cheap RBs); on the 2026-10-28 board
     Braelon Allen $85 -> $29, Vidal $34 -> $28, Wright $15 -> $8. The -1.17 was fitted on 4th-year-plus RBs: the
     3rd-year reach is an extrapolation (half strength would put White at ~$926).
     `rookie_backup` (lower only) BUILT AT 0: a non-rookie RB (`BACKUP_POS`) whose team added a same-position rookie
     the league paid for this season (`e_x_rookie_backup` = each rookie's largest rookie-draft price or waiver bid,
     a bid in the first 10 days of the season x4 = `ROOKIE_W1_MULT`; $250 = 1, cap 2). Early (his first 4 games,
     gone by 8) a drop in his OWN per-game carries / targets / snaps vs last season (`e_x_rookie_backup_held`
     under 0.9, 0.6 = full) raises it up to 1.5x; later a kept workload (0.75 -> 0.95) fades it out. A rookie's
     low usage never dampens it. Every strength makes trades worse (-0.25: 1.051; -1.0: 1.075; RB+TE same, +QB
     costs calls): Warren / Kaleb Johnson 2025 (held 1.38), Dobbins / RJ Harvey 2025, Tracy / Skattebo 2025,
     Gordon 2021 and White himself (below the $373 paid) all get worse; James Robinson 2021 improves. The inputs
     columns come from `faab_pipeline.backup_columns` (feature store `xf_roster_team` + the game log, which now
     carries targets).
     `draft_comp` (lower only, set to -1.5 on Oliver's call to explain Quentin Johnston, May 2025: model $870 for
     a 4th + $20; Oliver: "around two good 3s" = ~$190-220): same-team, same-position rookies the NFL took in
     rounds 1-2 this season (`e_x_draft_comp`, from NFL draft day until March; a second one counts half), from the
     player's 3rd season, for base values $200-600 (fading 150-200 and 600-800). QJ $870 -> $194 (Tre Harris).
     No other refit. Total 7.798 -> 7.952, trades 1.029 -> 1.056, calls 99 -> 100/121; over 100% off 71 -> 74
     (+$25), 41 -> 40 (+$100). Fixes Mike Williams 2023, Deebo 2025, Reed 2025; breaks Kirk Jul-Aug 2024 (BTJ),
     Claypool 2022, Gordon 2021, Dobbins 2025. Rounds 1-3 from the 2nd season (Oliver's first spec) scored 8.914
     and docked 2nd-year Burden $1,595 -> $356. Board 2026-10-28: Garrett Wilson $1,093 -> $885.
     Exception (Oliver): a rookie does not count when his team lost a same-position player worth replacing that
     offseason (`faab_features.departed`: on the roster in his last week of the season before, not in his first
     week of this one, and `DEPARTED_PPG` PPR/game over 6+ games before: RB/WR 13, TE 10.5, QB 16 ~ a $200 base,
     as base values are not in the inputs for every player). Reaches DeVonta Smith 2026 (A.J. Brown left; $100 ->
     $446 back), Kirk 2024 (Ridley left; BTJ) and DJ Moore 2021. Total 7.952 -> 7.893, trades 1.056 -> 1.044,
     over 100% off 74 -> 72 (+$25), 40 -> 39 (+$100).
     Trade-note rules, 2026-11-08 (Oliver's review of the two far-off lists; each strength set by a one-rule scan,
     no other refit; the objective's parts are in the PR):
     `cheap_deal` (lower only, -2.5): a non-QB who moved (signed / traded since last season) on a veteran deal signed
     this season under 3% of the cap for an RB (1.5% = full), 4% WR (1.5%), 3% TE (1%) (`e_x_vet_deal_cap`, Over The
     Cap via nflverse, `lotg_support.contracts`), for base values from $300 (full by $600). Ekeler 2024 $1,234 -> $141.
     `share_old_cap` / `share_old_age` (1.25, 31): an older WR's share_talent multiplier is capped at x1.25 (full from
     31, fading in from 29). Adams 2025-04 $894 -> $628. At 29-30 it breaks the A.J. Brown call.
     `undrafted` (lower only, -2): a rookie not taken in the league's rookie draft and not a top pre-Week-1 add
     (`e_x_league_undrafted`: 1, less his largest bid from the draft to kickoff + 4 days over that season's 5th-largest
     such bid), fading out over his first 4 games. Luke McCaffrey 2024 $197 -> ~$30, LeQuint Allen 2025 $99 -> ~$20.
     `te_one_off` (lower only, -1): a TE whose last season was his one big year (11+ PPR a game) on a team he had just
     joined, after 2+ mid seasons (under 10, 8+ games) in the five before (3 = full), now on the move again; fades over
     4 games. Jonnu Smith 2025 $167 -> $61.
     `team_q_lo` (raise-only strength 0.5 on the negative side only): a bad team counts extra for base values under
     $75 (fading out by $150). Tre Tucker 2025 $111 -> $79. Trades and cuts better; the "Michael Wilson up (>= $500)"
     call fails (the objective is +0.04 worse, all calls). Both directions scored worse (cuts).
     `qb_paid` (raise only, 0.75): a QB a new team just signed to a veteran deal at 8%+ of the cap (15% = full), until
     he plays (fading over 4 games); the replacement line is lifted for him. Carr 2023-03 $71 -> $337 (Wilson 2022 and
     Garoppolo 2023 are the others it reaches). Without the in-season fade it broke the Carr 2023-11 trade.
     `avail_young_floor` / `avail_young_age` (0.5, 24): the availability multiplier is floored at x0.5 under 24, fading
     out by 26. Dobbins 2023 $78 -> $104.
     ypc_bad now reads `e_x_ypc_3s` (the last two complete seasons and this season's games known by the date) where it
     has 100+ carries: Mixon 2021-12 $1,872 -> $2,132, Akers, White 2024, Najee 2024 better.
     Tested and NOT kept (the numbers are in the PR): a 2.5x cap on the value 4 weeks earlier (needs grid rows the
     committed inputs don't have), spike reset after 3 games on a new team (17 rows, one trade worse), early exits
     counted as missed games (with or without a missed-next-game check: calls break; the version that improves trades
     is really a low-snap-games penalty), a 3-good-game streak on spike (no trade moves), a vacated-role boost (more
     trades worse than better), a young-elite boost and an award age fade (both blocked by the top-end and veteran
     calls), a rushing-share WR dock (Deebo 2022 and 2025 trades worse), a lighter usage prior for young players.
     Defect found (fixed in round 3, below): `wr_talent` was `clip(raw - usage)` with raw = 0 for QBs / RBs, so a QB or RB with usage
     under replacement gets wr_talent = -usage (Mac Jones 2022 x1.07, Fields 2021 x1.48). Fixing it moves trades
     0.987 -> 0.982 and cuts better but fails two calls (Henderson, Love > Egbuka); waiting on Oliver.
     Trade-note rules round 3, 2026-11-08 (Oliver's 16 items; one-rule strength scans, no other refit):
     the 2025 2.09 toilet-reward hop 2 moved from the 2025-04-15 Adams trade to the 2025-06-25 Roschon Johnson /
     Jerry Jeudy trade (data/commissioner_pick_trades.csv, a build change). Calls are dated (`faab_calls.CALL_DATES`:
     first review 2026-10-24, second 2026-10-25, chat consensus 2026-10-26, chat 2026-11-03 (TLaw >= Lamar), the
     unanimous 3-team votes of 2026-11-18, chat 2026-11-20 (top-WR order, Ladd's tier)) and each group is scored on the latest
     board on or before its date; the Michael Wilson call is now >= $400. Kept:
     `overtaken` (lower only, -1.5): a player 29+ outscored last season by a same-team, same-position rookie
     (`faab_features.overtaken_by_rookie`, by PPR/game gap over 4), fading over 8 games of this season (Kupp 2024
     $1,225 -> $288; with no age gate the Coker and Doubs calls break).
     `wr_pair` (lower only, -2, a post-rule): when two WRs on one team are both over $1,750, the lesser is docked by
     the other's target share (`wr_mates` rows in the export; Waddle $2,205 -> $1,171).
     `wr_talent` is WR/TE only (the QB/RB defect above, fixed), with `young_upside` (0.45) for QBs/RBs in their first
     two seasons by how far production lags usage.
     `young_elite` (raise only, 1.0): an RB/WR under 24 (gone by 25) at 18-22+ PPG (Jefferson 2022 $3,027 -> $3,562).
     `te_top3` (0.5): a top-3 TE by this-season PPG keeps more of the TE-line relief (Schultz $121 -> $314; flag:
     Pitts on the board $255 -> $694).
     `rookie_r1` (lower only, -1.5): a non-rookie RB whose team just drafted an RB in NFL round 1 (`e_x_draft_comp_r1`),
     when he himself was a pick after 64 or undrafted (Robinson $2,246 -> $910). `r1_wr` (-0.3): the WR version for 2+ year WRs (Deebo 2024
     $2,183 -> $2,079).
     `ROOKIE_PRIOR` RB 0.25: a second-year RB's rookie usage counts a quarter in the usage prior (Kyren 2023; the
     Monangai call now passes; at WR/TE it breaks "Nabers > Tet").
     `lag_cap` (a cap at a multiple of the value 28 days earlier, from the export's `lag_rows`) is built and off (99)
     until a rebuild provides the lag rows. Result on the local inputs: over 100% off 67 -> 61 (+$25), 32 -> 26 (+$100).
     Tested, NOT kept: season-start ages (Deebo 2025, Gainwell worse), a cuff role that ends in season, injury-report
     weeks over two seasons (trades better, 10 calls break), ACL-recovery forgiveness, a lower alpha floor, a vacated
     12-PPG role boost, faster award decay, an award cap, NFL round-3 draft capital for WRs (Cooper).
     Investigated, nothing to change: Tannehill vs Carr (the base model's prior PPG), Sutton (the Burrow side),
     Adams/Rodgers 2022 (a 4-for-1 consolidation).
     From the game log (`faab_features.game_form`), built on Oliver's call; `duds` and `slump` are fitted to 0:
     - `duds` (lower only): a WR/TE's full-role games (50%+ of snaps) under 5 PPR in the last two complete seasons,
       past 2.
     - `slump` (lower only): a non-QB in his first four seasons whose last 10 games fell 10%+ below the 10 before,
       across seasons.
     - `peak_share` (raise only): a WR/TE under 25 (fading from 24) whose best season's share of team expected
       points is 26.5%+. It is narrow on purpose: on the 2026-10-24 board it reaches 1 player (JSN at 26.2% and
       Puka at 25 are outside it). Oliver allows stat rules that reach
       one or two players today.
   - the summer (2026-11-04): one level shift for every player against picks and FAAB from June 1 to 3 days
     before kickoff (`e_x_offseason`, either sign, 0 on every in-season board). Before this, the "unsigned from
     June 1" flag fired for every player on a Week-1 roster too (the weekly rosters start at Week 1), so the
     off-field rule (x0.435) did this job by accident, on 77 of 214 fitted trades. `e_x_unsigned` now marks only
     players off the Week-1 roster (signed in-season or never).
   - QBs (#531): draft capital fading over four seasons; an established starter (usage over the line, 2+ top-12
     seasons, fading 30-34); an opening (a QB who has played well, ahead only of an aging backup holding the
     snaps; an early-career bet since 2026-11-07: full in a QB's first two seasons, fading to 0 by his fifth). Its
     strength (0.6) is the one the rating-page votes pick: trades, cuts and calls don't move with it (it reaches one
     trade row), so the plain fit's small pull toward 0 had zeroed it in #558. On IR, a player's usage and availability read his seasons before the injury, since the IR rule already
     charges for this one.

   Each characteristic's strength is one number, used the same way on every date and for every player. There
   are no names and no pins. Sign locks keep each rule pointing the only plausible way: an injury can only lower
   a value, an award can only raise it.
3. **Fit**: all strengths are fitted jointly. Trades and cuts count for more than one person's calls.

   | Term | Weight |
   |---|---|
   | Completed trades (both sides on the trade day's own board; see "Evidence timing") | 3 |
   | Cuts (worth under ~$100 on the cut day's board) | 3 |
   | The league's calls (`faab_calls.py`, tests on the 2026-10-24 board) | 1 |
   | Rating-page votes, capped (below) | ≤ 1.5 |
   | Pull of every strength toward 0 | small |

Results on 2026-10-24:

| | Rules off | Fitted |
|---|---|---|
| Trade error (median + mean \|log side ratio\|) | higher | 1.125 |
| Cuts valued over $100 | 8.7% | 5.6% |
| League calls passing | – | 89 / 116 |

The remaining misses are mostly young mid-tier receivers the league likes more than the stats do: Ladd,
P. Washington, Coker, J. Price. Addison and Jamo are also on the list.

## Round 4 rules: the final stage (2026-11-09)

Ten rules act on the value the other rules produce, after the usage anchor and top compression
(`faab_value.final_terms`; `explain` lists them with the rest, and its stages now include `top`, the value before
them). Each one passed the noise bar below on the committed inputs, or was kept on Oliver's call where marked, and
each has its reason in the code beside it.

| Rule | Strength | What it does | Why |
|---|---|---|---|
| `vet_floor` | 0.8 | A QB/RB/WR/TE in his 5th season or later, 60%+ of the snaps and 9+ PPR a game (this season from 3 games, else last season), is pulled 0.8 of the way (in log) toward $40 | A team starting a scoring veteran would not cut him for a waiver body. The PPR floor keeps out a blocking TE who plays the snaps without the points. Tested without TEs (trades -0.048) and with them (-0.055), and PPR floors 0-12: 9 is best |
| `rb_duds` | -0.2 | An RB's full-role games under 5 PPR in the last two seasons, before his 3rd game | A low floor the league prices in until this season shows otherwise (the WR/TE `duds` rule's RB side) |
| `wr_band` | -0.25 | WRs valued $1,300-2,300, fading out to $900 / $3,000 | How the league values WRs (Oliver): it pays less for that tier than the base does |
| `qb_band` | -0.1 | The same band for QBs | Fixes the Nix / Dak / Love "low first" calls; -0.1 keeps Purdy's call (-0.15 loses it) |
| `rb_band` | +0.2 | RBs valued $45-90, fading out to $25 / $160 | A cheap RB with a path is worth a bit more than the base gives |
| `rb_inj` | -0.2 | An RB 26+ with injuries to several body parts (3 seasons; 2 = full), unless he has averaged 19+ PPR a game over 3+ games since his last week out (0.25 less per game past 3, down to 14) | Wear the league discounts; a back who has played like a star since he returned has answered it (Oliver: Walker 2026, 14.8 over 23 games) |
| `spike_vet_rb` | -0.2 | A 4th-season-on RB's big-week spike bonus, before his 3rd game | A veteran's big weeks are last season's, already in his price |
| `qb_inj` | -0.1 | A QB's out-or-doubtful share of his weeks (2 seasons; 25% = full) | Superflex needs the QB every week (Oliver: Lamar's injuries) |
| `wr_backup` | -0.1 | A non-rookie WR whose team's league owner spent $100+ of FAAB on a same-team rookie WR ($250 = full, cap 2) | The league expects the rookie's role to come out of his. **Kept on Oliver's call: it fails the late-half bar** (late -0.0006) |
| `wr_clean_old` | -0.1 | A WR 26+: the clean-record boost (`avail_up`) is trimmed | Consistent on trades (16 better / 5 worse, 5/5 folds) and keeps CeeDee > Kyren and Jefferson top 12, Oliver's condition |

All ten together on the committed inputs: trade error 0.953 -> 0.816 (early half -0.061, late -0.042; 86 trades
better, 30 worse; 5/5 folds; bootstrap P(worse) < 0.001), far-off trades 61 -> 50 (+$25 per side) and 26 -> 23
(+$100), calls 108 -> 110 of 121 (under the tolerances below). Not done: the late-season WR discount (Oliver: noise),
exempting held rules from the strength pull (Oliver: cheating), the starter-seasons and separation rules.

**The calls' tolerances** (`faab_calls`): a range call passes within 5% of its bounds and a player-over-player call
only when it misses by under 1% (3% random noise on the board flipped about 8 passing calls). One call's loss is
capped at 0.5 (log units), so no single call outweighs the trades. The Rice call is ">= $800" (Oliver; Boston's
call unchanged).

## Round 5: Oliver's notes on the failing calls (2026-11-09)

Calls changed (`faab_calls`): McConkey is a low first / top-2 second ($453-1,200, was a low first), Coker at least
a mid second (>= $222; his breakout call is folded into it), Kraft's "stays near the reviewed" call centres on $800
(was $918), Henderson's low-first call is dropped (it was Oliver's, not the league's; his league-chat call stays), and
the replacement-level bubble is a mid-late second to an early third, $93-222 (2.05 to 3.03 on the pick board; was
$50-300). Prices are the 2026 pick board's slots.

New rules, all in `final_terms`, each the smallest strength that fixed its call. Their inputs are computed at
export from the game log (`faab_features.round5_columns`, `faab_pipeline.qb_base`), so they are off until a rebuild
writes the columns. None moves trades by more than the noise bar, so they are judgment rules held on Oliver's notes.

| Rule | Strength | What it does | Call it fixes |
|---|---|---|---|
| `tgt_lead` | +0.5 | A WR/TE (base $50-1,000) who led his team in season-to-date targets (18%+ of them, 4+ games in) and has since lost the lead, fading over his next 17 games, with a team QB of base $600+ | McConkey, Kraft. A current leader is left out (his usage already prices him; with leaders in, Golden / Egbuka / Parker Washington calls broke) |
| `rb_touch` | -0.4 | An RB in his 2nd or 3rd season with fewer than 3 career games over 20 touches (2 = 1/3 off, 0 = full) | Tuten (1 such game). Oliver's "by snap count" read as touches: Tuten had 8 games over 20 snaps but 1 over 20 touches. Every season: trades +0.008; with a snap-share gate: no better |
| `te_slide` | -0.1 | A TE whose last two seasons both finished outside the top 7 by total PPR (x2 if the last was outside the top 20), who had a top-7 season before them, unless 3 of his last 4 games were top-5 TE weeks | LaPorta. The OC change Oliver named is not in the data, so the earlier-top-7 gate stands in for it: without it the rule also hits Kraft (never top 7) and breaks his and Loveland's calls |
| `qb_tough` | +0.2 | A QB whose last 2+ complete seasons were each either top 5 in PPR a game (6+ games) or hurt (under 12 games), with at least one of each (4 = full) | Burrow > Mendoza. Without the "one of each" condition it lifted Allen (top 5 every year) and broke the top-3 calls |
| `snap_cap` | on | A QB with under 2 career games on half the snaps is worth at most his league rookie-draft price | Burrow > Mendoza (Mendoza $2,062 -> $1,235). At every position: trades +0.005 |
| `qb_ypg` | -0.1 | A QB worth $1,000+ with low passing volume: passing yards a game (this season from 4 games, else last) under 230, full 40 below | Hurts < Caleb, Hurts <= $1,800 (186.6 a game). Time to throw (Hurts 98th percentile in 2024) also docked Allen, Lamar and Purdy and broke their calls |
| `young_boom` | 0 | A 2nd-3rd season RB/WR/TE under $1,000 with 12+ PPR a game and a 30+ game in his last 3 healthy games (half the snaps) | Built, held at 0: Coker's call passes without it and trades were slightly worse with it |

On inputs with these columns computed from the committed game logs (the QB gate approximated from the nearest
board): calls 112 -> 119 of 119, trades +0.002 (10 better / 13 worse, both halves down), far-off trades 50 -> 50.

### Round 5b: the Aug 2025 Conner trade and the summer shift (Oliver 2026-11-09)

The 2025-08-02 trade (Conner $54, Pollard $46, Dobbins $24 for $292 of picks/FAAB) was 2.1x off. Most of the gap is
the summer level shift (x0.43 on every player from June 1 to 3 days before kickoff, a date-only flag): with it off the
side is $247. No rule reads whether a player was traded; every value is the player's on the day before.

| Rule | Strength | What it does | Result |
|---|---|---|---|
| `rb_hold` | +0.6 | An RB who was a top-15 RB (total PPR) last season, whose team added no proven RB (13+ PPR a game over 6+ games in either of the two seasons before, joining that offseason) and no rounds 1-2 rookie; base $400-1,000 (fading over the 25% past each end), only while his value at that stage is under $600 (fading from $450) | Conner $54 -> $98, the trade 2.1x -> 1.6x. Uncapped it lifted Henry and broke both his calls (trades +0.009) |
| `draft_comp` new-arrival cut | `DRAFT_COMP_NEW` 0.5 | draft_comp is halved for a player who joined the team that offseason (`e_x_moved_off` / `e_x_new_team`), unless the rookie is a first-rounder | Dobbins (RJ Harvey, round 2) $24 -> $28 with rb_hold |

Together: trades -0.0019 (early -0.0021, late -0.0018; 4 better / 3 worse), far-off 50 -> 49, calls 119 of 119.
Under the -0.007 bar; in on Oliver's call. Today rb_hold reaches Henry (x1.38, his calls pass) and Etienne (x1.02).

Tried and left off: ending the summer shift at the league rookie draft (`SUMMER_TO_DRAFT`, column
`e_x_league_draft_done`): trades +0.075 and far-off 49 -> 55; with its own strength after the draft the trades still
want -0.75 to -0.83, so the shift does not end with the draft. Raising picks and FAAB in summer instead of cutting
players (best x1.4): trade error 0.883 vs 0.819, far-off 54 vs 49, because the shift acts before the final-stage
rules (vet floor, bands, the $25 pad), so cheap players drop only to ~x0.77. try-rule now clears its cached
characteristics for `F.` constants (it reported trades +0.0000 for SUMMER_TO_DRAFT before).

### Round 5c: catch rate on the target lead, a smaller post-draft summer shift (Oliver 2026-11-10)

- `tgt_lead` now needs a typical catch rate: receptions / targets over the last two complete seasons and this one
  (`e_x_catch3`, 30+ targets) at or above the position median (WR 0.64, TE 0.69, from 2018-26 seasons with 50+
  targets), fading to 0 at 2 points below. McConkey 0.682 and Kraft 0.709 keep it; Quentin Johnston 0.601 (Oct 2025)
  loses it. With the column: trades -0.0012, far-off 51 -> 50, calls 119 of 119.
- Summer: `summer` -0.7 before the league draft (x0.50) and `SUMMER_TO_DRAFT` 0.524 lifts about half of it after
  (-0.33, x0.72), on Oliver's football reasoning (after the draft the picks are players). The Aug 2025 Conner trade
  goes from $172 vs $292 to $276 vs $292 (near even). Oliver accepted the cost: on the committed inputs trades +0.038
  and far-off 51 -> 54 (with `e_x_catch3`: 50 -> 53), calls unchanged.

### Round 5d: the summer window (Oliver 2026-11-10)

Grid on the committed inputs (start = NFL draft -30/0/+14 days, Mar 1, May 1, Jun 1, Jul 1; end = kickoff -17/-3/+0/+4/
+7/+10/+14 days; fade-in 0-90 days, fade-out 0-14; strength -0.5 to -0.9; post-draft lift 0.25-0.8). Kept:
`summer_weight` rises from 0 at 90 days before the NFL draft (late January, the season over) to full at the draft
(rookies have teams), and runs through Week 1 (kickoff + 7 days); no fade-out (every fade-out scored worse). Strength
-0.7; `SUMMER_TO_DRAFT` 0.5 of it lifts after the league draft (Oliver's pick): the Aug 2025 Conner trade $271 vs
$292. Trades 0.863 -> 0.847 vs round 5c; far-off 54 -> 53. Lift 0.6: trades 0.856, Conner $292 (even); 0.25: 0.829, $230.
The window is computed from the date in `faab_value`, so it needs no rebuild.

### Round 5e: old RBs at first-round prices (Oliver 2026-11-10)

After the 2026-11-10 rebuild, Henry's "low first" call failed at $1,269 (the 1.02 on the 2026 pick board). Oliver: the call
is a mid-low first, so it is now its own call, 1.07-1.04 ($783-1,135). New final-stage rule `rb_old_hi` -0.1: an RB 32+
valued $1,000+ (fading in from $750) is docked, because the league won't pay first-round money for a back that old
however well he runs (the drop comes without warning). -0.1 is the smallest strength that passes the call. Today it
reaches only Henry's 9 vote/call-board rows (no trade or cut row moves), so it is a judgment rule like `boom_week`.
Calls 128 -> 129 of 129.

### Top-end WR fade (Oliver 2026-11-18)

Oliver: "JSN jumped Gibbs & Bijan. He's in the convo but it's probably wrong. Increase the fade on WRs in that range."
The fade is the existing top end of the WR position curve, `wr_hi`: a log multiplier on the post-vet value that is 0 at
$3,000 and full from $5,000. It was fitted to -0.083 inside a narrow (-0.1, 0.1) bound. It is now lower only, bound
(-0.6, 0), held at **-0.5** on Oliver's call. The reason: an elite RB stands further above a flex-level starter than an
elite WR does. Top-3 PPG over the 24th at the position (rostered, weeks 1-14, 6+ games) was RB 1.75-2.20 vs WR
1.66-1.85 in 2021-25, with RB higher in 4 of 5 seasons. The league's own fit already pays up for top RBs too (`rb_hi`
sits at its +0.6 bound). The rule sits before the top compression (`top_g` 0.16), so -0.5 is about x0.93 on a $3,500+
WR's final value. A WR whose post-injury value stays under $2,000 takes it uncompressed (Nabers x0.97 today).

try-rule against -0.083: calls 125 -> 126 (the "Gibbs above everyone outside the top 3" call now passes); trades
-0.0001 (3 better / 1 worse; Jefferson Sept 2022 worse, Jefferson May 2024 better); far-off 58 / 25 unchanged. Scan:
-0.3 / -0.4 also pass the same call, -0.75 breaks CeeDee > Kyren and -1.0 also breaks Nabers > Tet. Across all
history it reaches 17 WRs on 271 grid rows (Jefferson, JSN, Chase, Puka, Lamb, Adams, ARSB, Hill, Kupp, ...).
Board 2026-11-18: JSN $3,950 (#2) -> $3,692 (#4), Puka $3,345 -> $3,126, Chase $3,292 -> $3,077, ARSB $3,209 ->
$3,034, Lamb $2,974 -> $2,746. Bijan $3,949 and Gibbs $3,869 do not move.

## Votes that count as calls (2026-11-10)

Oliver's rule: a rating-page vote that is unanimous, with 3+ teams agreeing, counts as a call. A team is one person;
each team's latest answer counts. As of the 2026-11-10 pull, 29 items (a price check on one player on one board, or
one pair) had 3+ teams answering, and 10 were unanimous (`faab_calls.VOTE_CALLS`). "About right" = within 15% of the
value shown (the vote page's band), then the usual 5% call tolerance. On the committed inputs 7 pass and 3 fail:
DJ Moore about $266 (board $126), Tyler Warren about $909 (board $745), Eli Stowers below $142 (board $213).

Rules for those three (module constants; Oliver approved these strengths on 2026-11-10):

| Constant | Strength | What | Why |
|---|---|---|---|
| `OUT_CLEAN` | 0.5 | Spare this share of `inj_out` (x0.55) for a player who missed no games over two seasons and has played | An Out tag on a durable player is most likely a short absence. Today `inj_out` (x0.55) is harsher than `inj_ir` (x0.69) |
| `OUT_LONG` | 1.0 | ... and grow the spare up to the whole discount with 34+ games since his last absence | The longer his run without missing time, the more likely the tag is a one-off (Moore: 92 games) |
| `ROOKIE_LOST` | -0.4 | A rookie on IR/PUP with at most 1 NFL game who has missed 75%+ of his team's games | He loses his rookie year: no role and no tape, so he is worth less than his draft price alone |

Together: calls 126 -> 129 of 129. No trade or cut row moves, so the trades can't test these. They are judgment
rules, like `boom_week`. Softening `inj_out` for everyone fails: it loses Addison, Hunter > Addison, Monangai and the
Hurts calls.

## Rookies from the NFL draft, picks before the first rookie draft (Oliver 2026-11-10)

"FAAB value should be calculable for any player at any time."
- **Rookies** are valued from their NFL draft day (`faab_features.NFL_DRAFT`), not from the league's rookie draft (`faab_formula.frame_at`). Players not yet drafted into the NFL still have no value.
- **Before the league's rookie draft**, a rookie's draft price is estimated from his NFL draft capital (`Formula.expected_dprice`). The estimate is an isotonic fit of league price against NFL overall pick, over the rookie drafts held before that date. Before any had been held it uses the first one; the 2020 startup board is excluded. The estimate is a floor only: it lifts thin rookies, for example Michael Carter 2021 from $2 to $43, and never pulls a rookie the stats rate higher down (Javonte Williams stays $1,297).
- **Picks before the first rookie draft (2021-08-29)** took that draft's slot prices (Oliver's choice); since 2026-11-11 every pick reads the one fixed weekly schedule (below).
- **Effect, rebuilt from the cached models with no refit:**
  - 5,915 new history rows.
  - 5 newly fitted trades: 4 on 2021-08-29 and Jayden Reed 2023-06-11.
  - On the 214 trades fitted before: mean error 0.4769 to 0.4793; far-off 52 to 52.
  - Calls 129/129. Cuts and votes unchanged.
- **Interim measure.** The league's draft and trade prices are still KTC money-curve prices (`acquisition.py`), so this estimate inherits them until the KTC-free redesign replaces them.

## The frozen base (2026-11-10)

Oliver: "if KTC were to completely vanish from reality, the faab values of any player at any time should not change";
a 100% identical player (team and league context included) in 2021 and 2026 gets the same value; differences between
years only from football context. So the quarterly walk-forward refits are gone (`lotg_support.faab_frozen`):

- **Fit once** on all history (`--refreeze`): the aging curves (seasons through 2025), the stats translator (5 player
  folds x 5 bags), the supply step, the KTC-scale -> league maps, the league-price models, their curves and position
  quantile maps, and one holding-value map (1,511 evidence rows). Stored in `data/faab_value/frozen/`: `manifest.json`
  (feature lists, library versions, the training data's sha256, the freeze date, each model file's sha256) is
  committed, and so are the five `bag*.joblib` (51.8 MB, about 10 MB each, xz, with training-only tree fields
  zeroed: predictions identical; committed 2026-11-14 when the base shipped, so CI and every session read the same
  files). `faab_frozen.ensure` checks each against the manifest's sha256 and can restore one from `asset_url` /
  `$FAAB_FROZEN_URL`. A refreeze is a reviewed PR that replaces them.
- **Shipped 2026-11-14** (Oliver's card: "Ship at 125/129, keep fixing"): the 2026-11-10 freeze with params refit
  on it (no Oliver-held rule moved). Committed params, all 234 fitted trades: total 3.993, calls 125/129, trade error
  0.831, far-off 56 / 24; on the 220 trades shared with the old evidence 0.824 and 52 / 22 (old base 0.851, 52 / 24).
  Cuts 0.018 -> 0.042 and votes 0.093 -> 0.112 got worse. Failing calls, still being worked: Mayfield "just under a
  first", P. Washington "a low first", Tuten 2.01-2.03, the unanimous Coker vote (~$367, model $259). Report:
  /mnt/project-files/faab/frozen_base_fixes_2026-11-11.md.
- **No calendar or drift inputs**: no `e_t`, no recency weight, no era weight, no "2022 on" / "last 3 years" windows.
  Time of year (month, day of year) stays. `k_gtd` is guaranteed money / that league year's cap (`faab_frame.NFL_CAP`;
  `k_apy` already was a cap share). The replacement level is each row's last five complete seasons (context, `ctx_repl`).
- **Translator target**: KTC's value at the same position rank, pooled over months (`KtcScale`); past QB40 / RB70 /
  WR100 / TE35 the pooled curve continues by rank (past-cap SD of quarterly mean residuals 0.360 raw, 0.138 with a
  ratio extension, 0.064 by rank; all rows 0.100 -> 0.051).
- **Supply**: each row's predicted rank at his position among every board player that Tuesday (`u_rank`), leak-free
  (ranked against the universe as his own fold's model sees it), then a small model of the remaining residual.
- **Applying** reads no KTC file: a rebuild with the KTC loaders patched to raise wrote byte-identical inputs, evidence
  and history, and changed no stored file. Values now start at the 2020 startup draft (2020-09-09).
- `smooth_route` (causal smoothing and routing to the last league price) is unchanged.

Known gaps: league draft / trade prices are still the KTC money curve (`acquisition.py`), and they feed the league
models, the holding map and the routing; `faab_inputs.player_additions_sid` breaks 32 ambiguous-name rows (9
players) by KTC at pickup (the exports' `Player ID` would remove it). `tests/test_faab_frozen.py` holds the
invariance, KTC-removed, audit and stability checks.

## One fixed weekly pick schedule (Oliver 2026-11-11)

"For picks/faab, choose a standard value that they are worth at each time as is currently based on KTC (ex 1.01 in
June vs in January the year before are different etc), and keep that standard across all years." / "Do weeks not
months. As close to current values as possible."

`lotg_support.faab_pick_schedule`: a rounds 1-4 pick's price on date d is `base[slot] × exp(shape(overall pick, w))`,
w = whole weeks from d to the NFL draft of the pick's class. It replaces the per-draft slot medians (which moved as
each draft was added: the 1.01 went $1,889 -> $1,754 between the 2021 and 2026 blocks) and the flat 5%-a-draft
future discount. `faab_inputs.Picks.value`, `FaabIndex.pick` and the rating page's pick prices all read it; the
slot fade-in (`faab_pick_slots`) weights the schedule's slot prices exactly as before.
- `base` (data/faab_value/pick_schedule_base.csv): today's draft-day slot prices (the median over the 2021-26
  drafts, the block faab_inputs used after the 2026 draft), frozen. shape = 0 at NFL draft + 11 weeks (mid-July,
  the league's usual draft week), so at the league draft a pick costs exactly what it does now.
- `shape` (data/faab_value/pick_schedule_weeks.csv, w -156..+20): from KTC's weekly pick history (Early/Mid/Late
  1st-4th, classes 2021-2029), band A = overall 1-12, band B = 13-32, interpolated between. Within a year of the
  draft: the class's own series, de-trended by its tier's KTC drift across classes. Further out: chained from
  same-day quotes of the next class (so KTC's year-to-year drift cancels). Non-decreasing up to the NFL draft.
- What it says (1.01): $1,383 three years out, $1,513 two years out, $1,727 a year out, $1,782 in November-January,
  peak $1,795 at the NFL draft, $1,754 at the league draft. A 3.04: $75 / $81 / $92 / $92 / $95 / $91. Old rule:
  $1,754 flat for the next class, x0.95 per draft beyond it.
- KTC is read only by `fit_shape` (scripts/faab_pick_schedule.py fit). If KTC vanished no price would change. A refit
  is a reviewed PR.
- Result (no refit, committed params, evidence repriced): 217 of 219 trades' pick sides move, median |change| 7%
  (2021-22 sides fall most: the old 2021 block priced the 1.08 / 2.01 at $860, the base at $615); calls 129/129,
  far-off trades 53 -> 52 at +$25 and 24 -> 24 at +$100, trade error 0.8454 -> 0.8516, total 3.669 -> 3.688.
- Football reason: a pick far from its draft is an unknown class at an unknown slot and a long wait; the NFL draft
  fixes landing spots and the value peaks; it then settles to the drafted player's price by the league draft.
- **Strictly decreasing board** (2026-11-14, Oliver: "a second can't be worth a first"; the FAAB page showed a 2027 2nd
  locked at 2.01 for $626, the same as the 1.08): the slot medians tied where the old non-increasing fix flattened them
  (1.08 = 2.01, 2.08 = 3.01, 4.02 = 4.03, 4.04 = 4.05). `strict_board` keeps the first of a tied run and steps the rest
  geometrically toward the next lower price (2.01 $615 -> $528, 3.01 $160 -> $134, 4.03 $41 -> $36, 4.05 $32 -> $28);
  the 2.09 is priced as the 2.08 ($184 -> $160). Committed params, evidence repriced: calls 125/129, trade error
  0.836 -> 0.845, far-off 56/24 -> 58/25 (the round-2 and round-3 averages fall with it).
- **Mid-season picks were read as locked** (2026-11-14, Oliver: "its not locked at 2.01"): `faab_pick_slots` took the
  season's last regular week from the weeks played so far, so after week 9 of 2026 every 2027 pick looked post-season
  and took the bottom four's exact order (plehv79's 2nd = 2.01 at 100%). It now uses the league settings' scheduled
  regular season (playoff_week_start - 1, as the build does): plehv79 44% 2.01 / 34% 2.02 / 16% 2.03 ..., its 2nd
  $626 -> $478, its 1st $1,782 -> $1,488. No fitted trade moves (none is a next-year pick in an unfinished season).
- Classes 2027+: the NFL draft date is the Thursday in Apr 23-29 (every draft 2020-26 fits); `NFL_DRAFT` overrides.

## Young players who have shown too little (PR #651, Oliver 2026-11-23)

Fixes for TreVeyon Henderson, the 2026 first-round rookies and Emmett Johnson being priced above what they had shown.
Base (`faab_formula.py`, needs a rebuild):
- `INJ_SEASON_G = 4`: an injured player keeps this season's PPG once he has 4+ games. Before, an Out/IR tag NaN'd
  the season and production fell back to last season (Henderson: $220 -> $1,036 on the Out tag alone).
- `EXP_TOP`: the rookie PPG expectation scales with draft slot, from `EXP_TOP` at 1.01 down to `EXP` by the end of
  round 2. QB 16 and TE 7 are lower than RB 14 / WR 12 because QBs and TEs take longer to adjust and break out.
Rule layer (`faab_value.py`):
- `SHOWN` / `CAP_SHOWN`: once the team has played 7-10 games and the player 3+, low production stops counting as
  upside (`young_upside`, `wr_talent`) and draft capital fades. Applies only to stats-base $150-300+ (cheap backups
  keep their lottery value) and not to efficient scorers (13+ PPG).
- `CUFF_SHORT`: the handcuff raise needs the lead RB on IR/PUP. A short Out tag is not a job opening.
  The raise is kept, even for a short absence, as far as the lead was bad before he went down: the mean of three 0-1
  scores, PPR/g under `CUFF_BAD_PPG` 10, yards a carry under `CUFF_BAD_YPC` 4.0 (20+ carries), actual / expected PPR
  under `CUFF_BAD_EFF` 0.9 (inputs `e_x_cuff_lead_ppg/_ypc/_eff`). A backup to a bad starter has a better chance of
  taking the job (Dameon Pierce 2023: 8.0 PPG, 3.0 YPC, 0.64 of xFP -> 0.83).
- `ROOKIE_OUT` / `ROOKIE_UP`: a rookie outplayed by another rookie at the same team and position (in PPR/g and
  xFP/g) is docked. The one outplaying a better-drafted same-team rookie is raised.
- `RET_BAD`: an RB/WR/TE in his first 1-3 games back from injury who scores well under his pre-injury PPG is docked.
- Calls dated 2026-11-23 (each "less than"): Henderson < $500; Makai Lemon, Jadarian Price, KC Concepcion and
  Kenyon Sadiq under their league slot prices; Emmett Johnson < $625. On 2026-11-24: Kyle Monangai around $360.

## Round 7: injury cuts, lost jobs, bad depth WRs, cuffs (Oliver 2026-11-24)

Rule layer only (`faab_value.py`), with loose calls dated 2026-11-24 in `faab_calls.py`:
- `IR_EASE` 0.5 / `IR_CONTRACT` 0.25: on IR with a proven role (50%+ snaps last season) and not fading before it (3+ games
  under 60% of last season's PPR/g), the IR, missed-games, severity, not-back, lost-rookie-year and replacement-line docks
  all charge for the same lost season, so half is lifted, plus a quarter with 2+ contract years left (Alec Pierce's deal).
- `RET_GOOD` 0.6: back from a lost season (under 4 games, not a suspension), 3+ games and 9+ PPR/g: the availability dock eases (Tank Dell).
- `QB_DC1` 0.3: a healthy young (under 26) first-round QB first on the depth chart: the availability dock eases (Anthony Richardson).
- `WR_BAD` 1.5: a 3rd-year+ WR/TE, 4th+ on the depth chart, under 40% of snaps, under 6 PPR/g now and 7 last season (Xavier Legette).
- `JOB_DC` 2: `xfp_jump` and `RB_JOB_FLOOR` need the back still 1st or 2nd on the depth chart (Dameon Pierce, now 5th).
- `CUFF_PROVEN_FLOOR` $60: a top-24 RB finisher in 4 seasons, under 29, now RB2/RB3 behind a $1,000+ lead (Brian Robinson Jr. behind Bijan Robinson).
- `VET_RB_SINCE` / `VET_RB_CAP` 50: the veteran RB floor reads the better of this season's PPR/g and his healthy stretch since
  his last missed week, capped at $50 (Rhamondre Stevenson's game played hurt).

Top end, same round (final-stage unless noted):
- `RB_OLD_TOP` 0.7: an RB past 27 keeps 70% of his final value above $1,500 (Jonathan Taylor, James Cook, Christian McCaffrey).
- `RB_CEDE` 0.15: a $1,500+ RB whose younger teammate holds 40%+ of his share of the team's expected points (4+ games each),
  fading in over the next 0.2 (Kyren Williams / Blake Corum). Expected points stand in for carries (no carry-share input yet).
- `NYG_TOP` 0.15: the Giants premium on a $1,500+ final value (Malik Nabers; the NYG_UP band fades out at a $600 base).
- `IR_QB` 1: the IR relief reaches QBs (Lamar Jackson > Drake Maye); `QB_PRE_BAD` 1.25 (rule layer): a QB on IR whose pre-injury
  PPR/g (3+ games) ran under 87% of last season's, full 4 points of ratio under it, is docked and gets no IR relief (Jalen Hurts).
- `CEIL_YOUNG_PTS` 30 (rule layer): a TE in his first 3 seasons is judged against a 30-point best game, not 28 (Harold Fannin Jr.).

Middle tier, same round (rule layer; the volatility rules read this season's games, 4+):
- `RB_INJ_CUR_PPG` 16: a star season (6+ games at 16+ PPR/g) spares rb_inj through a short non-IR absence (Kenneth Walker III, Chuba Hubbard).
- `RB_PASS_YPC` 0.1: an RB on a pass-first offense (run share under 18%) with under 4.5 yards a carry over 2 seasons (Chase Brown).
- `VOL_SPIKE` 0.75: a 4th-year+ WR/TE with 5+ duds in 2 seasons and weekly PPR variation past 0.5 keeps less big-game bonus (Jameson Williams).
- `TE_INCONS` 0.4: a TE past his rookie year, 4+ duds, swinging weeks, under a 22% target share (Sam LaPorta, Kyle Pitts; not Isaiah Likely).
- `WR_LAPPED` 0.5: a WR outscored 30%+ by a younger teammate WR with more expected points keeps half his big-game bonus (Rome Odunze / Luther Burden III).
- `AW_SNAP` 0.3: the college-award bonus fades under 30% of the offensive snaps (Travis Hunter).
- `CUFF_SMALL` 0.3: a backup RB with 3 or fewer big games keeps less spike / efficiency raise (Emmett Johnson).
- `WR_SHOWN` 0.5: a rookie WR with 60%+ snaps over 6+ games and under 9 PPR/g keeps half his talent / big-game / opening raises (Antonio Williams).

### Round 7, part 4: middle tier, second pass (Oliver 2026-11-24)

- `TWO_BAD` 0.5 / `TWO_BAD_DOCK` 0.5: a 4th-year+ WR under 10 PPR/g this season (5+ games) and last (8+) loses half his spike bonus plus a log dock (Jordan Addison $300 -> $154).
- `WR_TOP_TGT` 1 / `WR_TOP_TGT_UP` 0.2: a WR with a 24%+ target share and 12+ PPR/g last season sheds the team docks; if his team's implied points are under `WR_TOP_IMPL` 21 (about the bottom third; record is not used, a defense can carry it) he gets a raise (Michael Wilson $451 -> $712). Not Wan'Dale Robinson 2025 (10.7 PPR/g the year before).
- `QB_LOST` 1: a QB who started (e_x_dc_prev 1), now off the top of the chart and not on IR, whose team's new starter came in an in-season trade (Kyler Murray $199 -> $73). The existing `QB_BENCH` (healthy only) is not doubled.
- `YU_DC` 1: the young-upside raise is dropped for a QB 3rd+ / RB or WR 4th+ on the chart, 6+ team games in, not on IR (Singleton, Milroe, LeQuint Allen Jr.).
- New input `e_x_moved_cur` (faab_features): team now differs from his team in his first game this season. `MID_TRADE` 1 + `MID_TRADE_FLOOR` $90 for a WR under 30 traded in season to a 65%+ team (Josh Downs $45 -> $90). `e_x_new_team` alone also caught summer signings (Kalif Raymond, Greg Dortch).
- `OLD_CAP` $90 (non-QB 36+, Travis Kelce), `QB_PAID_FLOOR` $300 (starter, 2+ contract years, under 34, top-6 in 4 seasons; not Derek Carr 2023), `QB_YOUNG_FLOOR` $75 (J.J. McCarthy), `WR_ROLE_FLOOR` $140 (Jalen Coker), `RB_PROD_FLOOR` $350 for a healthy lead RB under 30 at 15+ PPR/g over 8+ games, faded at 29+ by `RB_PROD_OLD` 0.7 x team games / 17 (Jaylen Warren $350, Tony Pollard $206), `DC1_TE_FLOOR` $25, `HEIR_SHOWN` (Trevor Etienne / Corey Kiner), `TE_R1_BOOM` 0.15 (top-10 pick TE with a 35+ game in 2 seasons: Kyle Pitts Sr. $548), `RB_INJ_CUR_PPG` 15.
- Antonio Williams' "< $320" call retired (22 points on MNF); WR_SHOWN kept.
- Result: calls 205/205, far-off 20.
- `ROOKIE_SMALL_CAP` (follow-up PR): a rookie with 4 or fewer NFL games, 4+ team games into the season, is worth at most the next class's 1.01 that day (`faab_pick_schedule`). Fernando Mendoza $2,204 -> $1,782 (Oliver: about the 1.01, no more). 6 evidence rows move, no trade or call changes.

## The noise bar, and every rule needs a reason

FAAB formula changes are build changes (they go in a PR) but are exempt from the 3-part audit in
`plan/MASTER_TODO.md` (Oliver, 2026-11-09). This section is their check instead: keep editing the formula this way.

`python scripts/faab_value.py try-rule "name=value ..."` (`lotg_support.faab_trials`) scores a change against the
current params in about 3 seconds: the objective's parts, the calls lost and gained, trade error in each half of the
trades (split at the median date), trades better / worse, far-off trades, 5 folds and a paired bootstrap.
`F.NAME=value` changes a rule's fixed shape (`F.VET_FLOOR_PPG=9`); `--base` applies changes to both sides (testing a
rule on top of others); `--data DIR` reads another inputs folder. Put its output in the rule's PR.

A rule passes when trade error drops by 0.007+, each half by 0.003+, more trades get better than worse, and the total
drops. In a shuffled-feature null run (1,372 random features, 2026-11-08) 0 passed this bar; about 1 in 40 passed
the old one (trade error and total down).

**Every rule needs a logical football or league reason as well (Oliver, 2026-11-09).** Passing the bar shows the
evidence supports a rule; it does not explain it. A rule with no reason is not added; ask Oliver for one.

**Rules that only calls or votes support** (they touch 0-1 trade or cut rows, so trades cannot test them; they are
judgment rules, held on Oliver's calls): `boom_week`, `peak_share` (0 rows); `qb_opening`, `two_way`, `qb_paid`,
`fresh_start`, `wr_pair`, `te_one_off`, `severe`, `inj_ir` (1 each). `overtaken` touches 19 rows with trades
neutral (2 better, 1 worse). Counts from 2026-11-08 on the committed inputs.

## Evidence timing (2026-11-09)

A trade is valued on its own day's board (`faab_pipeline.board_day`). Every board reads only what was known before
its day: league prices strictly before it, KTC the day before, weekly stats from the Tuesday after the games. Two
same-day events are counted by date only, so a trade made earlier that day could see them: the NFL draft (a trade
before that day's round starts, from the exact trade time: Thursday 8pm, Friday 7pm, Saturday noon ET, reads the day
before's board) and the league's rookie draft (its picks have no time, so a trade that day reads the day before's).
Cuts follow the same rule by day. Offseason trade days that are not Tuesdays are added to the grid as full boards
(`evidence_dates`); in a cached snapshot the model's output for those rows is carried from each player's latest
earlier row (`refresh_block`), and the rows are smoothed after the regular grid so no other day's value moves.
A player missing from the chosen board is read from the latest board up to 7 days before it. Before this, every
row was the latest board strictly before the trade: 86 of 214 trades were 2-7 days stale.

**Cached blocks re-read the stats** (`refresh_block`). Before 2026-11-09 a cached snapshot block kept the `e_x_*`
columns of the run that fit it, so a column added since was empty on every cached row: the 2026-11-08 rebuild lost
14 game-log columns (`e_x_ppg_l0`, `e_x_duds_2y`, `e_x_rostered_recent`, ...) on every pre-2026 row and its trade
error went 0.95 -> 1.12. The rebuild now refreshes every cached block's `e_x_*` columns from today's features.

## Daily swings (2026-12-04)

Oliver asked why values swing so much day to day (Herbert $412 -> $1,559 while hurt, Hubbard $789 -> $1,857, Loveland
$1,621 -> $333 -> $1,131). A daily dump of every stage found three sources, none in the smoothed base, so a cap on the
base (or on V_raw, or on the final value via lag_cap) only fought real breakouts the league's trades price in fast.

- **Injured player's preseason value** (Herbert): an injured player's base is the best of now, just before the injury
  and preseason. After 10 games of a falling season, the preseason term took Herbert's base from $262 to $1,112. It
  now counts fully to PRE_FULL = 5 games, fades linearly to none at PRE_NONE = 8 (5, not 4: McLaurin, hurt after 5
  games, keeps his "up from $40" call). Free on trades, cuts, calls and far-off.
- **exit_early** (Loveland): an untagged early exit was docked x0.22, harder than the Out tag (x0.72) that replaced it
  four days later. Eased to x0.29 (EXIT -1.25), the gentlest free dock: an Out-sized dock moves the Jonathon Brooks
  2024-12-09 trade (sold the day after his ACL) far off, so the league does price an early exit that hard.
  2026-12-23: the dock now fades from one to five days after the game is known (`EXIT_DAYS`, new input `e_x_last_opp_days`).
  It used to stay until his next game (CeeDee Lamb $1,000 for 44 days after week 18 of 2025) and return when an Out tag cleared.
- **Production floor steps** (Hubbard): his PPG rank lifts the floor $251 -> $500 -> $750 -> $1,000 -> $1,125 in weekly
  steps and the rules multiply each step. Still open: floor-after-rules (with or without the negative rules) and a
  floor growth cap each cost calls or trades.

The study also found sportsdataverse's college usage files switched to float ids (2026-12-04), which silently dropped
all college usage and moved 588 of 714 past board rows on any rebuild that re-downloaded them: fixed in #675, and the
feature store now refuses to build below COLLEGE_MIN matched players.

## No cliffs: every line is a ramp (2026-11-24)

Oliver: "no arbitrary steep drops/cutoffs; everything that can fade in/out should", keeping today's order as far as
possible. Every rule line on a continuous input (age, PPR/g, snap / target / xFP share, win %, implied points, a base
or value band) is now a ramp: `ge(x, c, w, at)` / `le(...)` in `faab_value.py`, 0 to 1 over width `w`; `at` places the
old line on the ramp (`RAMP_AT = 1`: the ramp ends at the line, so everyone who passed still fully passes and a near
miss gets part of it). Whole-number counts (games, duds) use `gec` / `lec`: 0 at the old first failing count, rising
over `w` counts. Dollar floors and caps apply with a weight (`flo` / `cap`), so a floor half-earned lifts a value half
way. A season stat phased in by games (`_rowmean`, `blend`) moves from last season's number to this season's, never
jumping when a player reaches the 3rd or 4th game. `SMOOTH = 0` restores the old hard steps (a check, not for use).

Choices, with their evidence:
- Near misses are lifted (Oliver, 2026-11-24, "lift near misses"). The floors were set on players just past their
  lines (Jalen Coker's 18.1% targets for WR_ROLE), so centring the ramps would have cut those players instead.
- WR_ROLE also needs 11+ expected PPR/g (`WR_ROLE_XFP`). The role is measured by usage, not TD-padded points:
  Tre Tucker 2025 was traded for $2 with 9.6, and Coker has 12.6.
- Some ramps are narrow on purpose, because a call or a trade sits right beside the line:
  - vet_floor PPR/g (0.5; Tyler Lockett 2024, D'Onta Foreman 2023).
  - two_bad (0.6; Jordan Addison 9.65 against Romeo Doubs 10.3).
  - prod_lo (0.3 / 0.5; Quentin Johnston 2025).
  - VET_RB peak share (0.01; Oliver ruled out Devin Singletary 2024 at 14.7%).
  - The HEIR_SHOWN snap / PPR gates (Corey Kiner).
- Results:
  - Rank correlation against the pre-change board: 0.998 (players worth $30+).
  - 10 players moved more than 15%.
  - Calls: 206/206.
  - Far-off trades: 22 (main had 20).
  - True step cliffs in the nudge audit fell from 312 to 12. A step cliff is an all-or-nothing jump when the nudge is
    cut to a quarter or a half; the 12 left are the narrow ramps above.
  - One more game played can still move a value, because a game is a whole number.

## Readiness scoreboard (Oliver 2026-12-10)

Oliver set a target for every metric of the 2026-12-10 FAAB-vs-KTC study. **Review every rule change and refit
against them, in addition to the existing tests** (calls, try-rule bar). Missing a few targets does not by itself
block a change, but meeting all of them is the end goal: FAAB is "ready to go" when every target is met. Two checks
are musts after every refit or edit:

- **42: every league call passes.**
- **42b: the O-Score must.** Top the trade board by O-Score with FAAB values in place of KTC. Its top X must include
  the trades: Sam's (shmuel256) Justin Jefferson trade on 2020-09-15, Steve's (stevenb123) Trey McBride trade on
  2023-03-14, and Luke's (LWebs53) Tyreek Hill trade on 2022-07-15. X is the worst rank any of the three holds on the
  current KTC O-Score board, and never less than 6. Matthew's (AceMatthew) 2020-11-29 Dalvin Cook trade (Cook to Luke for five firsts and more) was added to the group the same day (Oliver, 2026-12-10).
  (Oliver, 2026-12-14) The Cook trade alone may sit anywhere in the top 10 (`max_rank` in the targets file).

```bash
python scripts/faab_scoreboard.py                                   # committed history.csv vs every target (~20 s)
python scripts/faab_scoreboard.py --side DIR                        # + 42b and the derived columns (DIR = exports/raw/faab_derived
                                                                    #   of a LOTG_outputs artifact)
python scripts/faab_scoreboard.py --rule-rows rule_rows.parquet --params cand.json --base-params data/faab_value/params.json
                                                                    # a candidate's whole history re-valued (~15 s) and scored, beside the base
```

- **Targets and directions.** They are in `data/faab_value/scoreboard_targets.json`. `ge` means higher is better,
  `le` means lower is better, `abs_le` means within that distance of 0, and `eq_all` marks a must. Each row also
  carries the study's FAAB value and this scoreboard's 12-10 baseline.
- **Targets KTC beats (Oliver, 2026-12-31).** "All targets stay at current unless KTC beats, then target becomes beat ktc."
  The number in the targets file holds unless KTC's own score on the same data is better; then the target is to beat KTC, and the
  scoreboard marks it "KTC's score" (`ktc_target`). c117 (a total of season points, which rises every week for both) is marked
  `"ktc": "follow"`: its target is KTC's number either way. This replaces the looser numbers set on Dec 14 for c45 and c46 and on
  Dec 27 for 24c-24f wherever KTC does better. Columns score KTC live on the same rows. The other metrics read
  `scoreboard_ktc_metrics.json`, refreshed by `ktc-refs` in every rebuild: each player gets the FAAB value of his KTC rank among that
  day's board and each pick the FAAB value its KTC price sits at, because KTC's own scale is far flatter than league dollars. So
  KTC's scores there move a little when our dollar curve does. A player KTC does not list counts as last, which makes its shares of
  cheap players over $X (23, 24-24g, 29, 29b) very low. 36 and the calls have no KTC side. On the Dec 29 data KTC beats the old number of 30 metrics
  and 14 columns; main went from 158 to 130 of 182 (24/49, 106/133) with no price changed. KTC feeds targets only.
- **Targets excused from KTC (Oliver, 2026-12-31).** "Excuse the unowned players ones from KTC and any others that are similarly a
  function of KTCs limits." 24c-24g (unowned players: KTC lists only a quarter of those rows) and 20 (number of bidders) are marked
  `"ktc": "excused"` and keep their own numbers. How the others were tested: KTC scored again with every player it does not list given
  our price instead of last place. Only 20 then drops under its old number (.155 to .138, target .15). The $0-pickup, cut and drop
  shares (23, 24, 24b, 29, 29b) do not depend on the missing players: KTC still beats their numbers, so they stay on "beat KTC". The
  4- and 5-year value changes (c45, c46, c125, c126) stay too: on the rows where KTC lists the player at both ends it still does better.
- **The 134 column targets.** Each is one test of a build FAAB Value column (47/48). Where FAAB led the study, the
  target is the baseline +10% in the good direction. Where KTC led, it is KTC's value +5%. c47 (rookie draft order
  vs draft-day value) is skipped while circular, like #31: a rookie's draft-day value is his slot price.
- **One more year of KTC columns (Oliver, 2026-12-24): c119-c134.** The tests of the "3 years later" (trades, add_drops) and
  "5 years after" (pick sheets, player_additions) columns repeat the last year's tests one checkpoint later, under the same
  rule: FAAB's 12-10 history +10% where it led, else KTC +5%. c125 / c126 follow c45 / c46. c127-c130 rest on one rookie
  class (2021, 28-32 picks), so one player moves them a lot. No O-Score reads these columns, so c99-c108, c113 and c114
  do not move. They read n/a until the committed exports carry the KTC columns.
- **Slot-adjusted pick columns on a log scale (Oliver, 2026-12-21).** The 28 Spearman columns built on a
  "Pick-adjusted Difference" of a FAAB value (rookie_picks / non_rookie_picks; c51-c98 and c129, c130, c133, c134, `"scale": "log_vs_ktc"`)
  pass when FAAB beats KTC with both on a log scale. Each value goes through log1p before the build's own pick
  adjustment, and both are scored against the same outcome on the same rows; the target shown is KTC's log-scale
  score. The reason: on FAAB's steep dollar curve the slot-adjusted difference is dominated by the top picks, and
  even a perfect hindsight order could not reach the old targets. The exported columns themselves are unchanged.
- **Waiver dollars.** They are not one scale through the year or across seasons. So bid metrics 17-22 and 25 are
  computed within each (season, phase) stratum and pooled by count. The phases are Aug-Sep, Oct-Nov, Dec-Jan and
  Feb-Jul. The pooled-over-all-time number is printed beside each.
- **Unowned players (Oliver, 2026-12-26): 24c-24g.** Few unowned players may be worth real money. The pool is every QB /
  RB / WR / TE on an NFL active roster or reserve list that no league team held, on the Tuesday after NFL weeks 1-17 from
  2022. Practice squads are left out: they add fringe players who only dilute the share.
  - Targets: at most 2.5% over $25 (24c) and 5% over $10 (24d). Quarterbacks alone: 5% and 8% (24e, 24f), looser because
    only about 46 are unowned at a time. At most 2 players a season over $50 and unowned for two weeks (24g).
  - Every season has to pass. The number shown is the worst season. Smaller rosters get a looser target (`by_season` in the
    targets file): 2022 had 23 spots a team and 2023 had 25, against 28 since (taxi counted, IR and the supertaxi not). So
    24d is 7.1% / 5.2%, 24f is 8.9% in 2022 and 24g is 3 in 2022. The over-$25 targets do not move, because the last men
    on a 28-man roster are almost never over $25. A test fails when a season's roster size changes without a target.
  - The weekly rebuild refreshes the pool (`unowned_pool.parquet`) and the rule rows of the unowned players no league team
    ever rostered (`unowned_rows/<season>.parquet`; they are not in history.csv), in a separate pass that cannot move a
    published value (`lotg_support.faab_unowned`). They are re-valued with whatever params are being scored. Past seasons are
    rewritten only when a rule reads a new input column, on a refreeze, or with the workflow's `unowned_full` input. After
    changing how an existing column is computed, run it with that input.
- **Votes.** Each voter counts as 1 unit per board, and a board only one team voted on counts x0.5 again (34, 36,
  39-41). 35 is unweighted and team-equal; "without Ben" was dropped. 36 is flipped: FAAB must be right on 75%+ of
  the pairs where FAAB and KTC disagree.
- **Target changes (Oliver, 2026-12-14).** Votes are scored per item and class: an item is an A/B pair or a price
  check on one board, and FAAB agrees with its winning answer. 34a: one vote, 60%. 34b: two votes in agreement, 75%.
  34c: 2-1 / 3-2 wins, 65%. 3-0 / 3-1 items are calls (`faab_calls.VOTE_CALLS`); ties are left out. 34, 35a, 35b,
  37 and 39-41 are kept as information only. Chat 43/44 targets are 0.83/0.79. Cut band (27) widened by
  `CUT_BAND_EXTRA` 2 to bottom 4/6/7, still 65%: 60% on the old band was past what a model trained on the cuts reaches from every FAAB input (55.3%, held out by season).
  c10 target 0.046 and metric 3 target 0.929 (Oliver: a sampling-error allowance only while the target stays better than KTC; 6 stays 0.185). c45 >= 0 and c46 >= -0.21: a raw-dollar change
  Spearman punishes accurate pickup prices, so KTC +5% was out of reach.
  The derived trade columns c99-c106 (O-Score, Trade impact, Wins added with FAAB values) barely move with values,
  so their targets are KTC's value on the current frame + 0.001 (Oliver 2026-12-14).
  The same holds for c115 (trade-channel price paid) and the PAE residuals c117 / c118: targets just better than KTC.
- **KTC.** It is read for two fixed references only, never for a value: which side holds KTC's best asset (14) and
  KTC's order of a vote pair (36). Both are in `scoreboard_ktc.csv`, refreshed by `faab_scoreboard.py ktc-refs`.
- **The weekly rebuild.** It runs the scoreboard after publishing and commits `scoreboard.md` / `scoreboard.json`.
  It also uploads `faab_rule_rows`: every rule row the history was valued from, as a 21 MB parquet kept 14 days. With
  it, `faab_history.values_of(E, params)` reproduces history.csv exactly (checked 2026-12-10: all 700,973 values) in
  ~14 s. So a refit candidate is scored on its real full history without the grid frame.

## Commands

```bash
python scripts/faab_value.py board -n 40
python scripts/faab_value.py value "bucky irving" "Jaxon Dart"         # current value + rank; any spelling (exact, part of a name, typo)
python scripts/faab_value.py explain "Bucky Irving" "Bhayshul Tuten"   # every rule's multiplier (exact names; suggests close ones)
python scripts/faab_value.py calls
python scripts/faab_value.py votes                                     # votes vs the board
python scripts/faab_value.py try-rule "vet_floor=0.8" "wr_band=-0.25"  # a change vs the current params: the noise bar's numbers
python scripts/faab_value.py fit --out data/faab_value/params.json     # deliberate refit, reviewed in a PR
python scripts/faab_value.py publish                                   # rewrite the page's board/questions
```

## How the inputs are rebuilt (self-sustaining)

`scripts/faab_rebuild.py` (`lotg_support.faab_pipeline`) rebuilds `data/faab_value/inputs.csv` and `evidence.json`
from public data and the repo's own exports. `.github/workflows/faab_rebuild.yml` runs it weekly (Wednesdays) and
commits the inputs and the page data. It never refits the rule strengths.

| Stage | Module | What it does |
|---|---|---|
| Downloads | `faab_data` | nflverse / ffopportunity / college stats / Wikipedia awards / dynasty-daddy KTC histories into `.cache/` (git-ignored) |
| Features | `faab_features` | dated `e_x_*` stats, each counted from when it was known |
| Frame | `faab_frame` | per (player, date) stats frame (the KTC-proxy feature builder, moved into lib) |
| Inputs | `faab_inputs` | Sleeper ids, trades, cuts, pick prices, KTC training panel, valuation grid, evidence |
| Base | `faab_base`, `faab_frozen` | the frozen base: fit once on all history, stored in `data/faab_value/frozen/`, applied to every grid date |
| Formula | `faab_formula` | base -> `V_raw` on any date (floors, legacy, breakout, rookie slot, injuries, offseason blend) |

The weekly run only applies the stored base (it reads no KTC file). `--refreeze` (or `--full`) fits it again on all
history and rewrites `data/faab_value/frozen/`: a reviewed change, like a params refit.

**Speed (2026-11-10, PR #575; outputs byte-identical to before, checked old vs new on the same cache):** the weekly
rebuild takes ~37 min on a 4-core runner (was ~113), the history-only rebuild ~3 min (was ~25), the 1-bag smoke
window ~13 min (was ~29). The fold-bag fits run one per core in spawned processes (one BLAS/OpenMP thread each:
sklearn's results do not depend on the thread count), the formula's grid dates over forked processes, and
`faab_value.py fit` scores its candidates in parallel with the same search path. `FAAB_WORKERS=1` runs everything in
one process. Most of the weekly run (~26 of 37 min) is the current quarter's 5 fold bags.

(The speed numbers and the reproduction below describe the quarterly walk-forward base the frozen base replaced.)

**Speed, frozen base (2026-11-15, PR #598; outputs byte-identical to main, checked old vs new on the same cache, with
the prediction cache cold and warm):** the weekly rebuild takes ~9 min on CI with a warm prediction cache (533 s; 858 s
cold; main 1269 s on the same runner; locally ~7 / ~12 / ~19 min), and the history-only rebuild 88 s on CI (main 198 s). What changed, none of it a value change:
- `FrozenBase.apply` runs the universe's 25 translator predictions, the league history and then quarter-sized row
  chunks over forked processes (one tree thread each; tree predictions do not depend on the thread count), and puts
  the rows back in the one-process order. A worker that dies (out of memory) reruns the stage in one process.
- `faab_predict_cache`: every tree model's prediction for a row is stored under a 128-bit hash of exactly the columns
  it reads, in `.cache/faab/pipeline/predict/` (in the Actions cache, ~400 MB). Next week a row whose inputs are
  byte-identical gets the stored float back; anything changed is predicted. The store is tagged with the frozen
  base's manifest, the library versions and the compiled code of the cached functions, so a refreeze or a code change
  starts it empty. `FAAB_PREDICT_CACHE=0` turns it off.
- `backup_columns` computes its 12 independent features side by side; `game_form` / `since_injury` memoise each row
  on the inputs that determine it; the frames' and backup columns' per-row loops read numpy arrays instead of arrow
  columns; the aging curves' `np.polyval` runs per position on arrays (the same Horner steps, the same floats).
- Frames (2026-11-15, second PR): the grid's `faab_frame.build` and `add_x` run split by player over forked processes
  (`build_parallel` / `add_x_parallel`: each row's features read only its player and the shared tables; parts are
  put back in order), and `_tables` builds its per-player week / depth arrays without a DataFrame per group. Frames
  ~135 -> ~60 s locally; the weekly rebuild ~5 min warm / ~8 min cold locally, byte-identical to main.
- Checks: `tests/test_faab_speed.py` (memo vs row alone, jobs serial vs parallel, chunk order, polyval, the cache,
  frames split by player vs one process).
  Peak memory ~13 GB of the runner's 16.

The port reproduces the research run exactly: every feature table, the base at two snapshots, and `V_raw` on five
dates, all with zero difference. Two research-era behaviours changed on purpose (`faab_base.REPRO` restored them for
reproduction until the frozen base removed it):

- **Aging curve:** it kept seasons ≤ 2024 regardless of the snapshot. That counted the last complete season as all
  drop-offs at the 2021–23 snapshots, and would have frozen the curve from 2027. It now uses seasons before the
  last complete one.
- **Folds:** players outside the stored fold map were assigned folds with Python's `hash()`, which changes between
  runs. Folds are now a stable hash of the Sleeper id.

Points over expected also count only the best game's excess at half, the definition the rules already used.

**The build's FAAB Value columns** (2026-11-09): the rebuild also writes `history.csv` (every rostered player on
every grid date, valued with every rule and the committed `params.json`, sorted by date so git stores each week as
a small delta) and `pick_prices.csv` (the slot medians `faab_inputs.Picks` prices picks with, one block per league
draft day). `lotg_support.faab_history.FaabIndex` reads them for the build: every column in KTC value units has a
"FAAB Value" twin beside it (73 on add_drops, trades, both pick sheets and player_additions), same dates, FAAB moved at $1 = $1, a pick at its FAAB pick price until its draft and then the drafted player.
The trades sheet's `FAAB Value difference` columns sum each side straight (Oliver 2026-11-29), where the KTC
columns beside them keep their 0.6 depth tax: the fit scores trades as straight sums, so a tax on top counted
consolidation twice (Dalvin Cook 2020-11-29: Luke +$1,039 taxed, Matthew +$1,777 straight; over 260 league trades a
0.6 tax under-rated the deeper side ~19% and took trades over 2x off from 25 to 35).
The "now" columns ("KTC now", "FAAB Value difference now", ...; `lotg_support.now_values`) are the undated member of each
family: today's value on every row, a pick already used read as the player drafted. FAAB "now" takes the board's value
(`docs/rate/board.json`), not the history's last day: the two can differ (on 2026-12-30, 79 of 724 players by more than $1).
The site re-prices them on each deploy, so they follow the Wednesday rebuild. No O-Score, digest item or readiness target reads them.
Blank before 2021. A merged refit re-values the history with `scripts/faab_rebuild.py --history-only` (the
workflow runs it on a push that changes `params.json`; a manual dispatch can too). A draftee's first value lands on
the grid date after the league draft, so the draft-day columns take it (`FaabIndex.player_entering`).

**One valuation path** (2026-11-23): a column change made when the inputs are loaded must reach the history too.
Round 6's `TEAM_NOW` swap (last season's team quality from his current team) lived only in `load_inputs`, so
`faab_history.finished_values` kept the old columns and 582 history rows drifted from the board after #636. The swap
is now `faab_value.team_now`, called by both; `tests/test_faab_history.py::test_history_path_values_rows_like_load_inputs`
values the committed inputs through the history path offline and must match `with_links(load_inputs())` exactly.

**Pick slots fade in** (2026-11-10, Oliver: "pick number is not known until the end of the season"):
`faab_inputs.Picks.value` and `FaabIndex.pick` (so the fit's trade evidence, the build's FAAB Value twins and the
off-build columns alike) price a pick through `lotg_support.faab_pick_slots`. Before, a pick was its round's average
until January of its draft year and its exact slot after, so an in-season trade of next year's pick never saw the
standings and a January trade saw the slot before the final. Now, while its deciding season is next up or under way,
it is the slot prices weighted by its original team's projected odds that day: the KTC Price paid's model
(`acquisition.project_slot_odds` / `post_season_slot_odds`), with roster strength = the team's best 15 FAAB values
from the history, blended toward record (Max PF within the bottom four from the 2026 draft) by week 8, the spread
narrowing from 2.75 slots to 1.0; after the regular season the bottom four by the rule and the playoff block by the
bracket; the exact slot once the final is played. Two or more drafts out: still the round average. Original team: a
future label's "(team)", else rookie_picks' Original Team for the slot (or for the player later taken with it, since
the build masks a pick to "2026 3.??" before its season). A pick the build shows as "2027 4.??" with no drafted
player has no original team and stays at the round average. Result on main at 54bc73c (no refit): 81 of 214 trades'
pick sides move, trade error 0.842 -> 0.832, far-off trades 52 -> 52 at +$25 (two off, two on), 25 -> 23 at +$100.
`scripts/faab_rebuild.py --reprice-picks` re-derives evidence.json's pick values on the committed inputs (the full
rebuild does it anyway). `faab_pick_slots.FADE_IN = False` restores the old rule for comparisons.

**Slot certainty drives the fade-in** (2026-12-10, Oliver: "peter at this point is like 99% locked in 1.01 and has
been for a bit, why isn't his FRP valued as the 1.01. Same with Luke and 1.02"). The odds above put each team at its
projected RANK and spread it by a width set by the week alone (1.00 slot in week 13), whatever the gaps: with one week
left Peter (1-12, Max PF 240 under Luke's) was 57% 1.01 / 35% 1.02 and Luke 26% 1.01, so Peter's 2027 1st read $1,562
against the 1.01's $1,783 and Luke's $1,391 against the 1.02's $1,277. Now (`faab_pick_slots.SIM`, both the fit's
evidence and `FaabIndex.pick`) the next-up / in-progress season's odds come from 4,000 simulated finishes of its
remaining regular-season weeks on the real schedule (team_week's Opponent, the snapshot's matchups for weeks not yet
played): each team's weekly points = its average so far shrunk toward a roster-strength prior (16 weeks of prior, weekly
spread 17% of the league average, Max PF correlated 0.85), each finish placed by the draft's rule
(`post_season_slot_odds`). A slot nobody can take from a team is ~100% its own; a close race stays split. The roster
prior's pull ramps 0 on Jan 1 -> 0.2 by Feb 1 -> 0.5 from Jun 1 to kickoff (winter rosters still change; fitted by
date). Calibration on 2020-25 (log loss of each team's own 1st-round slot, weeks 0 to the last regular-season week):
1.504 -> 1.399; week 13 1.147 -> 1.086; offseason dates 1.90-2.04 -> 1.82-2.02. Worse only for the 2020 and 2024
seasons (1.566 -> 1.629, 1.515 -> 1.529). Peter's 2027 1st now $1,783 (1.01), Luke's $1,277 (1.02). Evidence (no
refit): 85 of 233 trades' pick sides move (36 closer to even, 30 further), trade error 0.7000 -> 0.7004, far-off
22 -> 23 at +$25 (Metcalf for the 2023 1.06 and Mac Jones/Ferguson off; Ekeler/Reed for the 2026 2.07, Najee Harris
for three picks and Rachaad White for three picks on, each by under 0.21), 5 -> 4 at +$100; calls unchanged.
`SIM = False` restores the rank-and-width projection. The KTC Price paid (`acquisition.project_slot_odds`) keeps the
old projection.
Draft-order rules by year (Oliver 2026-12-10, checked on rookie_picks): drafts 2021-24 put the bottom four in order of the
FULL season's record, toilet-bowl games included, ties on points (16 games in 2020, 17 after); this reproduces every one
of those drafts, while the regular season alone misses 2022-24. The simulation now plays the toilet bowl (1 v 4, 2 v 3 by
regular-season record, then winners and losers meet; weeks already played are read from team_week) instead of the old
0.75-slot spread around the regular-season rank, which gave the real 2022 order 0%. The 2025 draft fits both full-season
and regular-season record (kept: regular season); 2026 on is Max PF. The playoff block is 3rd, 4th, runner-up, champion
(1.05-1.08) from the 2023 draft and 4th, 3rd, 2nd, 1st in 2021-22; the model only needs semifinal losers 5-6 / winners
7-8, since the 3rd-place game and the final are played in the same week the order is set. With the toilet bowl:
calibration 1.504 -> 1.413 (the 2023 draft gets worse, 1.598 -> 1.690, because the old spread happened to bet on
record order and the toilet bowl went that way); trades 0.7000 -> 0.7004, far-off 22 -> 22 at +$25, 5 -> 4 at +$100.

**FAAB versions of the KTC-derived columns, off the build** (2026-11-09, Oliver: keep them out of the sheets): the
build writes `exports/raw/faab_derived/` (artifact only, `.gitignore`): O-Score on trades / add_drops / picks (pure
drops, both pick pools, the non-rookie de-trend), Trade impact score, the three manager skills, Wins added with the
lineage shares in FAAB values, Price paid (every traded asset at its FAAB value; a rookie pick at the FAAB slot
price) and Points above expectation refit on those prices. Each file holds the KTC column, its `(FAAB values)`
version and every component the scores read. `scripts/faab_derived.py check` recomputes all of them from those
components (0 differing rows = the offline recompute is exact); `compare` sets each column against its FAAB
version. `lotg_support.faab_derived.Search` recomputes the FAAB versions under one global transform of every FAAB
value (v -> a * v ** b) for the transform search; Wins added keeps its identity lineage there. `scripts/faab_derived.py search --dir <artifact>/raw/faab_derived
--today <build date>` runs it (the side output's `_fd_pk_recv` / `_fd_pk_sent` give each pick's label and drafted
player, so a no-transform run reproduces the build exactly). Finding (2026-11-09, report only, nothing adopted): a power
of about 0.25 (v -> 50 * (v / 50) ** 0.25) brings trades, picks and the per-season drafting / trading skills 27-43%
closer to today's KTC columns, leaves add/drop unchanged, and moves Price paid / Points above expectation further away
(they sit beside waiver bids in real dollars). log KTC on log FAAB over player-days has slope 0.27-0.29.

**Committed data the pipeline reads:**

- `chat_evidence.csv`: the league chat's valuations (player, date, log price, weight, kind), with no names or text;
- `offfield_events.csv`: retirements, legal and left-the-team events, dated;
- `awards.csv`: the parsed awards, the fallback when Wikipedia is not cached;
- `../suspensions.csv`.

**Votes and calls keep their dates.** The inputs keep the 2026-10-24 board, which the league's calls are judged on,
and every player a vote was about, on the board he was shown on (`evidence.json` `vote_dates`).

## The rating page

`docs/rate/` is a static page on GitHub Pages. Every question shows two players the board values about the
same, each with its board value and the nearest useful rookie-pick comparison. A comparison is either one
slot ("about the 2.03") or, for players worth more than the 1.01, a package ("about the 1.01 + 1.03 + 1.05").
Slot prices are the league's median draft prices for each slot, from drafts held before the board date.
Every part of an answer is optional, and nothing advances until Submit:

- which player is worth more, or "too close to call";
- for each player: too high / about right / too low;
- for each player: what you would pay;
- why.

One submission therefore gives up to three signals: the pick, plus a price check on each player. The pairs are
aimed where they teach the rules the most:

- close calls across positions;
- each player the rules moved most, against his nearest neighbour;
- pairs the rules pulled in opposite directions;
- random near pairs.

Every answer records:

- the voter's **team** (people value their own players more, so own-player answers count half; non-members count a quarter);
- the **board date** and the **values shown**, so an answer is judged against what was known then;
- the client time.

**Votes are signals, not edits.** They never set or move a player's value. They enter the fit as one capped
term, so they can only change how much a general rule weighs:

- its weight = 1.5 × min(1, teams answering / 4) × n / (n + 100);
- one team alone reaches at most a quarter of that;
- one team's share of the vote weight is capped at 35%;
- the term is always below the trades and cuts terms.

**How a price answer is scored** (#531): "too low" / "too high" only say the value shown is not right in that
direction, with no cap and no minimum (any higher / lower value agrees). "About right" is within 15% of the
value shown. A typed amount is a target, within 15%. Each answer is scored on its own; none is turned into a
point estimate (before #531 a bare "too low" counted as exactly x4/3, which held Jaxson Dart near $375 when
every voter said he was worth far more).

`votes` lists where the board and the votes disagree, and which rule terms put each side where it is, followed
by every "why" note. Those are the leads for a missing characteristic. Uneven participation is expected and handled by the caps.

### One-time setup (owner)

1. **Google Form** (forms.google.com), titled "LOTG value check".
   - Settings: *do not collect email addresses*, no sign-in required, allow more than one response. The repo is
     public, and the responses become a public CSV.
   - Add 17 **Short answer** questions, none required, titled exactly:
     `team`, `question_id`, `kind`, `board_date`, `player_a`, `player_b`, `shown_a`, `shown_b`, `answer`,
     `verdict_a`, `verdict_b`, `amount_a`, `amount_b`, `why`, `own`, `client_time`, `page_version`.
     `why` can be Short answer too; it holds a sentence or two.
2. **Entry ids**: ⋮ → *Get pre-filled link*.
   - Type each question's own title into its box, then *Get link* → copy.
   - The link holds `entry.NNNN=team&entry.MMMM=question_id…`. Put those ids into `docs/rate/config.json`.
   - Set `form_action` to the form URL with `viewform` replaced by `formResponse`.
3. **Responses sheet**: Responses → *Link to Sheets*.
   - In the sheet: File → Share → *Publish to web* → the responses tab → **CSV** → Publish → copy the URL.
   - Add it as the repo **variable** (Settings → Secrets and variables → Actions → Variables) `FAAB_VOTES_CSV_URL`.
4. **Pages**: Settings → Pages → *Deploy from a branch* → `main` / `/docs`. The page is then at
   `https://oliverwkw.github.io/LOTG-Stats/rate/`.

`.github/workflows/faab_votes.yml` runs daily (and on demand). It pulls the sheet into
`data/votes/responses.csv` and writes `data/votes/report.md`. It never refits.

**Three targeted call fixes** (Oliver 2026-12-10; after the #683 rebuild the 11-24 board missed three 11-24 calls):
- `AT_SOPH_DEEP` 0.5 (LeQuint Allen Jr. "< $40"): a 2nd-year RB (exp 1) 3rd or lower on his depth chart, base under ~$150.
  Also hits Jaydon Blue, Trevor Etienne, Brashard Smith, Jordan James, Tahj Brooks, DJ Giddens (all under $20).
- `AT_RB_EMPTY` 0.7 (Chase Brown "< $1,120"; then "keeps falling as the low production continues, esp late": about $1,000 by
  11-24, $850-900 by 12-10, new calls on both boards; 2026-12-10 added to CALL_DATES). The weight grows with games
  ((games - 3) / 11) ^ 1.5, full at 14: Brown $1,345 -> $943 on 11-24, $1,360 -> $872 today: an RB (4+ games) under his touches' expected points (this season, -1.5/g
  starts, -3/g full) on a good offense (implied 23+, full at 25), base $300-$1,200. Also Josh Jacobs/D'Andre Swift by ~1%.
- `SCRATCH_MORE` 0.4 (Nicholas Singleton "< $140"): more healthy-scratch dock, ramping in from 3 to 8 scratches this season.
  Also Elijah Sarratt ($128 -> $85 today) and eight players under $20.
- Result: calls 204 -> 209/209 (2 new Brown calls), far-off 22 / 4 unchanged, trades +0.0002 (1 slightly worse), cuts -0.0006, votes -0.0005.

## Swap review rules (2026-12-23)

Oliver judged the 50 widest add-for-drop swaps since 2021: in 43 FAAB's order was right (some gaps too wide), in 7 the added
player was worth more. `swap_review` (after the smoothers, before `qb_last_year`) holds eleven narrow rules from his notes, each
documented above its constants: `TE_ROPE`, `WR_ROPE`, `RB_STALLED`, `RB_FILLIN`, `RB_STOPGAP`, `QB_BACKUP`, `QB_JOURNEY`, `QB_MID`,
`QB_IR`, `JAILED`, `UNSIGNED_PRE`.

- New inputs `e_x_line` and `e_x_lead_out` (`faab_pipeline.rb_line`): a back's place in line, and whether the best other back is out.
- His verdicts are soft pair calls (`faab_calls.PAIR_CALLS`, 20% leeway). `PAIR_OPEN` holds the ones no rule reaches; they are
  listed by `faab_value.py calls` but not counted.
- His review of every drop over $200 the same day: 22 of the 24 are acceptable. Scoreboard metric 29b (at most 22 drops over $200
  on the drop day) holds that line; `QB_IR` (Carson Wentz Nov 2022) and `JAILED` (Henry Ruggs, new input `e_x_jailed` from
  `offfield_events.csv` kind "legal") price the other two. Seven of the 22 are rows the build infers from the ESPN-to-Sleeper
  move. Ruggs' price cost c32 a hair; `SEASON_LEAN` `TE:snaps` 0.5 -> 0.7 wins it back.
- Tried and dropped: a floor for the next back up behind a good or injury-prone lead. Managers drop those backs about as often
  as they add them (94 vs 111 of 819 swaps); it cost metric 26 twelve swaps, and c15, c21, c40, c42, c45 and 46.
- Tried and dropped: a floor for a tight end who runs the ball and has 20-point games (Taysom Hill); it lost c15.
- `QB_MID` eases with the season ahead because trades say so: Ryan Tannehill was traded at about $1,650 of FAAB in October 2021
  and for a 2nd in June 2022.

## Targets a few rows short (2026-12-23)

Oliver asked which failing targets were held back by five or fewer rows, then gave notes on those players. What changed:

- **Unplayed-QB cap** (`SNAP_CAP_LAST` 0.8, `snap_cap_last`): the cap at the league's rookie-draft price was a rule term, so every
  later markdown came off the cap again. Jayden Daniels went $1,447 -> $721 the day after the league paid $1,202 for him, Bryce
  Young $1,311 -> $620, Fernando Mendoza $1,433 -> $719. It now caps the finished value at 80% of the price. 0.9 costs 16b and
  c7 through one trade (July 2022, the pick that became Drake Maye).
- **`SIT_QB`** $90 floor: a first-round QB who has barely played behind a multiple MVP (new input `e_x_qb_ahead`,
  `faab_features.qb_ahead`). Reaches Jordan Love 2020-22; half weight behind one MVP (Ty Simpson 2026, already above it).
- **`TE:te_share`**, **`RB:aw_r1`**, **`RB:bk_boom`**: see the notes above `READY`.
- **Chat file**: two misread prices removed on Oliver's word (Brock Purdy about $5 on 2025-03-12, Justin Herbert about $90 on 2025-11-02).
  Metric 44 .764 -> .791. The frozen base was fitted with them in; the next refreeze drops them.
- Tried and left out: a Pollard/Dillon mark-up strong enough to matter (0.8 loses 10, 15 and 29b, and c88 wants them lower, not higher); a
  college-award lift for receivers (loses c52); a cut for backs in a contract year (costs c44 and c66 for 2% of c88); a floor for former first-round QBs
  handed a new job (helps c73, 33 and 44 get worse); a larger tight end lift (2.0+ loses 4, 6, 9b and 10).

### Oliver's targeted fixes (same day)

- **`STEP_IN`** (metric 33, c46): a floor for a back or receiver who kept a real role on the same team and is next in line when
  the lead ahead of him opens the season on IR or PUP. RB $46, up to double on a run-heavy team (Gus Edwards 2021, J.K. Dobbins
  hurt on 2021-08-28: $10 -> $92). WR $60, +40% each for a 15-point game and for weak competition (Marquez Callaway 2021, Michael Thomas
  on PUP: $4.50 -> $108). Oliver found $200 for Gus Edwards too high; metric 33 passes from about $87 and fails at $50 (.578 of .6).
  New inputs `e_x_lead_down`, `e_x_lead_rest` (`faab_features.lead_down`), read from the week-1 roster from 12 days before kickoff.
  Without the "same team" and "weak competition" gates it lost 10, 15 and c78 (Sony Michel, Denzel Mims).
- **`ROOKIE_OPEN`** (c10, c48): a rookie drafted into an open room. RB $675 (De'Von Achane), WR $150 (Rashee Rice, Oliver's maximum),
  QB $63 (Tyler Shough, Will Levis; from $64 metric 4 is lost on the 2025-08-11 Cam Skattebo trade), first-overall QB $1,000 (Cam Ward),
  first-round WR +12% where the #1 receiver left unreplaced (Treylon Burks). New inputs `e_x_room_best`, `e_x_room_age`,
  `e_x_room_no1` (`rookie_room`), `e_x_vac_open` (`vacated_open`) and `e_x_c_last_tgt_share` (college target share). The passer gate
  on the $1,000 holds Joe Burrow to $413 (a 13th-round startup pick in 2020; at $1,000 c76 is lost). Oliver's "expected offensive
  improvement" for Achane has no input here.
- **`SIT_CUT`**: a young first-round QB behind an MVP loses up to 20%, never below $230 (Ty Simpson $276 -> $230; Oliver: above $225).
- **`TOP_PEAK`** (`faab_pick_schedule`): the 1.01 x1.15 and the 1.02 x1.2 in the weeks around the league draft, so the rookie floors do not
  cost metric 10. All year, a 1.01 premium makes c10 worse at every size tried, and a 1.02 premium costs c100.

### c46 and Terry McLaurin (2026-12-24)

- **c46** was one row short. 351 of the 775 pickups could flip it alone at some price; the cause worth fixing was Terry McLaurin,
  whose value fell $840 -> $140 overnight on 2024-09-02. The boost for a rookie passer's top target (`rqb_wr`) stopped on a date.
  **`RQB_FADE`**: behind a top-two pick (half at pick 3, none from pick 4) it now fades over four team games. Without the pick limit it lifted
  Miami's 2020 receivers (Tua Tagovailoa sat) and cost 4, c76 and c117. c46 -.2083 (goal -.21); a fade of 1 or 4 games both pass.
- **`FLOOR_CALLS`** (`faab_calls`): a new kind of call, "never under $X between two dates", judged on the player's lowest row, with one
  input row every 14 days (`faab_pipeline.row_call_rows`). First one: Terry McLaurin at $350+ from 2020-09-09 to his trade on 2024-10-16.
- **`LEAD_WR`** $360: the floor that meets it, for a receiver who has been a durable #1 for years on a bad offense. He read $59-200 from
  May 2022 (Washington drafted Jahan Dotson) to February 2023. Oliver's review: too high for Michael Pittman Jr. and Jakobi Meyers, and
  Garrett Wilson belongs in it. So in season it also needs 70-80% of last season's scoring, a late or undrafted receiver gets a third, and
  a receiver under about 27 is forgiven one lost year. Garrett Wilson reads $360 instead of $107-315 (Omar Cooper Jr.'s arrival cut him 78%).
  It also lifts Brandin Cooks 2022 ($297 at most), DJ Moore 2025, DK Metcalf 2026, Sterling Shepard 2020 and Jamison Crowder 2021.

- **`LONE_WR1`** 0.5 (Oliver: "a lesser cut for Cooper/Jahan situations where there are zero other options on the team"): the cuts for a
  drafted receiver (`draft_comp`, `r1_wr`, `wr_backup`) are halved for a true #1 whose team has nobody else. New input
  `e_x_other_option` (`faab_features.other_options`): the best other receiver's share of the team's expected points last season, a tight
  end at three quarters. Full at .10, gone by .13. Terry McLaurin 2022 .077, Garrett Wilson 2026 .103. At .75 metric 34c is lost.
- **`PAIR_NEAR`** 0.1 (Oliver: "Yes, smooth"): two receivers of one team both worth about $1,750 used to have the whole pair cut on
  whichever read lower that day, so it jumped between them. Now it is shared while they are within 10% of each other. Travis Hunter
  in September 2025 went $793 -> $1,522 -> $789; now $794 -> $1,038 -> $789. It averages pairs that kept swapping: DeVonta Smith and
  A.J. Brown, Mike Evans and Chris Godwin Jr., DK Metcalf and Tyler Lockett, George Pickens and CeeDee Lamb.

### c73: passers before a season (2026-12-24)

c73 compares the value on draft day with the draft order of the 2020 startup and the 2021 vet draft. Oliver's guesses: Jared Goff $500,
Matt Ryan $200, Aaron Rodgers $400, Matthew Stafford $450 (2020), Sam Darnold $35, Jameis Winston $25 (2021), "not calls". Alone they take
it from .468 to .480 of .486. `preseason_roles` (all fading over the first four team games):

- **`QB_SLIDE`**: a cut for a passer whose EPA per dropback fell (Matt Ryan .186 -> .027, Jared Goff .200 -> .094). Without the limits on
  experience, price and team record it also cut Patrick Mahomes, Lamar Jackson and Justin Herbert, and lost 4, c46 and c100 (metric 4 on Ryan
  Tannehill's June 2022 trade). It also cuts Russell Wilson 2022 and Baker Mayfield 2026 (about -60%
  before the season). It fades out by $2,600 on a log scale (by $1,300, Baker Mayfield tripled in two weeks) and spares a recent MVP.
- **`QB_PROVEN`** $430: a very efficient passer (Matthew Stafford .222) or a recent MVP on a winner (Aaron Rodgers).
- **`QB_JOB`** $35: an early pick whose team's starter left (Sam Darnold, Jameis Winston, Marcus Mariota 2022, Baker Mayfield 2023).
- **`QB_DEAL`** $60: a new passer on under 1% of the cap with no open job is a backup (Jameis Winston behind Drew Brees read $943 in 2020).
- **`TE_JOB`** $60: a starting tight end whose partner left (Tyler Higbee 2021). It is the row that takes c73 over the line.
- **Bug**: `vacated_role` counted retired and cut players still on the week-1 list as on the team (Drew Brees 2021). Fixed; about 25 backs and
  receivers a season move by .01-.04, and no target changes with it alone.

### Metric 43: league chat prices (2026-12-24)

43 is the rank correlation of our values with 785 prices the league named in chat. It was .798 of .83; pricing about ten rows right passes it.
Oliver's rough prices: Isaiah Likely about $10 before the Giants signed him and a late 2nd after, Alexander Mattison 2023 $400 at most, Rachaad
White 2026 $180 at most, Rashid Shaheed 2025 and Treylon Burks 2024 under $200, Saquon Barkley 2022 at least $1,500, Joe Mixon 2021 a bit less.

- **`preseason_backs`**: `RB_TAKE` $400, `RB_WORK` $400, `RB_STAR` $1,900 to $1,500, `RB_MOVED` $125. **`young_wrs`**: `WR_AGAIN` $140, `WR_HOPE` $130.
- **`hot_young_qb`** `QB_HOT` $600: Jordan Love read $58 in September 2023 at 22 points a game. `TE_JOB` now reaches Mark Andrews 2026.
- **Free agency**: a signing counts from the day free agency opens (`faab_features.FA_OPEN`, the Monday before the league year) instead of March 15.
  That day is on the valuation grid, and the winter blend and smoothing let a new team through at once.
- **Left out**: Austin Ekeler 2024 at $25 (Oliver) costs 16b, c7 and c100 through one July 2022 trade. Jake Ferguson, April 2026 ("$25 max", ours $340)
  has no stat reason yet: he had just finished as the TE5.

### A limit on single rules, and summer price errors (2026-12-24)

Oliver: "95% cut from the YPC rule is concerning." `RULE_MAX_CUT` limits what one rule may take off a price: 70% for bad yards per carry
(it reached 95%) and 75% for the tight end production line (86%). On prices of $300 or more, the other scored rules peak at 78%. A 70% limit on
every rule loses 3, 10 and c31; 80% on every rule loses 10 (.2255 vs .225).

- Star back floor: "Breece too high, CMC prob higher". A healthy back who scored less loses the floor (`RB_STAR`); an elite pass catcher gets 30% more (`RB_STAR_PASS`).
- **Left out**: an $800 floor for Breece Hall in June 2026 ("low FRP ... age plus previous top 2 season plus retained role"). At any size from $660 up it costs
  c100 (.7144 vs .7155) through one trade (July 10, 2026), and Oliver chose to keep about $460.
- `AW_NFL_OLD` .6: a back's All-Pro bonus loses 60% between 30 and 31.5. Derrick Henry read $2,024 in July 2025 (Oliver: "Maybe 1500?"), now about $1,450.
- `RB_YOUNG_LEAD`, `CUFF_THIRD`: a lead back is no longer cut for a young teammate (Kenneth Walker III 2025); a third back gets no proven-handcuff floor (Dameon Pierce 2025).
- **`summer_roles`** (`WR_NEXT`, `RB_OPEN`, `TE_STAR`, `RB_DONE`, `QB_CROWD`) and `AW_NFL_YR` fix prices that KTC and the player's career both
  contradicted: Nico Collins 2023, Javonte Williams 2025, Sam LaPorta 2026, Jaret Patterson 2024, Justin Fields 2024, Travis Hunter 2026. Meets c66.
- **Left out**: a floor for every early-drafted young tight end (T.J. Hockenson 2020, Kyle Pitts Sr. 2025). At $80 to $160 it loses 3, 4, 9b, 10 and 15; at $50 to $100 it loses 3, 4 and 15.

### Playoff injuries, players without a job, and column c65 (2026-12-24)

- **`e_x_post_ir`** (`post_ir`): `ended_ir` read only regular-season rosters, so a player hurt in the playoffs looked healthy until September: Zach Charbonnet (torn
  ACL), George Kittle and Bo Nix in January 2026. They now take the same "not back yet" cut from the Monday after that round, half for a passer.
- `RULE_MAX_CUT` for the bad-team cut on cheap players: 50% (it reached 67%). This meets c65 (.94567, target .9456); 60% does not.
- `RB_DONE` $1, `QB_NEVER` $1, `RB_FOURTH` $2: players without a job. `RB_STAR_WELL`: the star floor is 25% lower after a full season that was no worse.
- **Left out**: ending the "not back yet" cut at roster cutdown. It lifts c65 to its target, but it acts only in the two weeks around the draft-day reading and moves about 150 players.
  A cut for an inefficient receiver on a team that added another one (Elijah Moore 2024) makes c65 worse.

### Players without a job, penny prices, and columns c69 and c70 (2026-12-24)

All in `summer_roles`, for the months before the season:

- Caps: `WRTE_DONE` $1 (receivers and tight ends without a job); `RB_FOURTH_PRE` (the $2 cap on a deep back now also reads last season's snaps before the August charts
  exist: Trey Sermon 2025).
- Floors: `TE_YOUNG` $100 (a young former top-15 pick with a top-6 finish who still starts: Kyle Pitts Sr., summers of 2024 and 2025), `RB_PAST` $5 (Elijah Mitchell 2025) and
  `QB2_PAST` $3 (Kenny Pickett 2026), for a back or a No. 2 passer with a good season in the last four.
- c70 goes from .684 to .740 (target .7138), c69 from .913 to .9343 (target .934). At $70 for `TE_YOUNG` c69 misses by .0003. Only Pitts moves by more than $10. The earlier
  wide floor for early-drafted tight ends lost up to five targets; this one needs a top-9 finish and the starting job.
- **Left out**: letting the no-job caps last into the season until the player plays. It changes no target.

### Second-year players, and columns c57 and c58 (2026-12-24)

These columns read a rookie pick one year after the draft. Most of the gap was second-year players whose rookie year was misread. All act before the season except `QB_FILL_IN`.

- Floors in `summer_roles`: `QB_YOUNG_JOB` $300 (Tyler Shough 2026), `RB_R1_BACK` $400 (Travis Etienne Jr. 2022), `RB_NEXT_JOB` $120 (Chase Brown 2024, Bhayshul Tuten 2026),
  `WRTE_STARTED` $20 (Nico Collins 2022, Elic Ayomanor 2026).
- Caps in `summer_roles`: `QB_SAT` $5 (Jalen Milroe 2026), `QB_FILL_IN` $25 (Aidan O'Connell 2023; also helps metrics 3, 10 and 19).
- Rule terms: `SOPH_IDLE` with `SOPH_UP` (Trey Sermon 2022, Jonathon Brooks 2025, Skyy Moore 2023) and `TWO_WAY_DEEP` (Travis Hunter 2026).
- c57 goes from .776 to .837 (target .833), c58 from .829 to .880 (target .8783).
- **Left out**: `WRTE_STARTED` above $20 (metric 15, trade bias toward young players, fails from $25); the quarterback floor for third- and fourth-year starters (loses c31 and
  c46); the Travis Hunter cut in season (fails "Hunter over Addison"); a cut for late-round backs whose team adds a veteran (hits Keaton Mitchell and Gus Edwards, moves nothing).

### Oliver's six summer prices, and the summer tight end lift (2026-12-24)

Oliver: KTC is "roughly right for all of those (w/in 200 or so not strict)". KTC-rank price = our price at the player's KTC rank that day (design check only, never an input).

| Player and day | Before | After | KTC-rank price given to Oliver |
|---|---|---|---|
| Travis Etienne Jr., Aug 29, 2023 | $211 | $450 | $631 |
| Isiah Pacheco, Aug 25, 2024 | $835 | $502 | $410 |
| Sam LaPorta, June 10, 2025 | $2,149 | $863 | $705 |
| Josh Downs, June 10, 2025 | $752 | $436 | $211 |
| Christian Watson, Aug 27, 2024 | $76 | $76 | $204 |
| Trey McBride, Aug 27, 2024 | $228 | $228 | $835 |

- Rules: `SPIKE_OFF`, `TE_SLIDE`, `RB_LEAD_Y`, and `THIRD_IDLE` (columns c61 and c62). See the comments at each.
- `CAL_RAMP`: the June 1 and August 1 calendar terms were steps (+38% and -44% for every tight end). They now ramp over 30 days.
- `TE_OFF_HI`: the summer tight end lift was sized on cheap players and put proven stars at 1.5 to 6 times their KTC-rank price (George Kittle June 2023: $3,050 against $528, now $2,150).
- **Left out**: a floor for Trey McBride. $500 to $675 costs 16b, c7, c8 and c100: the 4.06 pick that became him changed hands in five August 2022 trades, and he was sold for a late pick in
  March 2023, before he broke out, so his right price two years on ranks those trades wrongly. Also left out: a cap on the college-award lift for rookies (fails "Hunter over Addison", loses c48).

### What a finished rookie year says, and column c54 (2026-12-24)

c53 and c54 read rookie picks on February 1 after their rookie year. Five players were 73% of c54's gap, all plain misreads: Hendon Hooker $138 without a snap, Quentin Johnston $442 and Skyy Moore $198 after poor
years, Travis Hunter $1,311 on injured reserve.

- New stage `rookie_year` (after `summer_roles`), from November of the rookie year to the third game of the second season. Cuts and floors are listed at `ROOK_POOR`.
- `TE_PGY_HI` fades the winter lift for expensive tight ends, and `TWO_WAY_IR` keeps the two-way dock on injured reserve.
- c54 goes from .810 to .849 (target .8485), c53 from .780 to .820 (target .8515). Of the prices that moved over 12%, 69% moved toward the player's KTC rank, and the mean miss fell by a quarter.
- **Left out**: a $14 floor for every drafted backup back (loses metric 15 and lowers c56 to c60); cutting low-usage backs who ran well (loses metric 33: A.J. Dillon and Chase Brown went on to produce);
  the scoring floor for backs without the efficiency condition (Elijah Mitchell, James Robinson and Dameon Pierce overshoot, and 16a, c5, c59 and c60 fall).

### Young receivers whose injuries hid a good season (2026-12-24)

Two receivers read far below their market rank before their third season, both after missed games. `WR_FLASH` ($170) covers the efficient one (Christian Watson, August 2024), and a wider `WR_HOPE`
(`HOPE_PPG`, `HOPE_SNAP`) covers the first-rounder who had played little (Jameson Williams, August 2024). Neither meets a target on its own. c61 and c62 are the columns they were built for and both stay short.

- **Left out**: a deeper third-year cut for low-scoring receivers. It lost nothing, but its gains were too small to carry a rule.

### Five years on: columns c125 to c128 (2026-12-24)

These columns read a player five years after a pickup or a pick, so September 2025 to December 2026. Setting each price to our price at the player's KTC rank that day showed which ones hold them back. Most were plain misreads:

- `RB_KEEP` ($110 floor): a listed starter who keeps the job after a solid season (Rhamondre Stevenson September 2026 $16, Tony Pollard September 2025 $50).
- `RB_AWAY` ($10 cap): a back who missed the whole last season and is third or lower on the chart (A.J. Dillon 2025 $57).
- `WR_STILL` ($80 floor, new stage `still_wrs` after the form stages): a proven receiver in a quieter season with the same role (Jakobi Meyers November 2025 $9, Calvin Ridley 2024 $42).
- `VET_FLOOR_CHART`, `VET_FLOOR_QB2`: the veteran starter floor no longer lifts deep receivers or veteran backup quarterbacks. 85% of those prices move toward the market.
- `QB_NOW` ($350 floor, new stage `qb_now`): the listed starter who scores 19 a game this season (Daniel Jones 2025 $274, Sam Darnold 2024 $195).

On top of PR #780, c126 is met (target -.26) and c125 goes from -.0162 to -.0043 (target 0), so it stays just short: #780 rightly raised backs who took over a job (Darrel Williams 2021-10-13, Justin Jackson 2020-10-07), and a dearer pickup has more to lose over five years. c127 and c128 read 32 picks of one draft class, half of them within a few dollars of zero, and stay short.

- **Left out**: no starter's floor for young backups (Mac Jones 2026 is priced right with it, and c69 falls short without it); `QB_NOW` at $700 (loses c31).

### Older tight ends, hurt rookies and rookie years (2026-12-24)

Prices found by listing the votes ours get wrong and the rows that hold back c43, c44 and c53.

- `TE_VET` ($120 floor before a season): a proven tight end listed first (Darren Waller 2023 $28, Mark Andrews 2025 $49).
- `RB_SPENT` (up to 35% off): a back whose breakout follows two poor seasons (Javonte Williams 2025 $1,432 to $931, D'Andre Swift 2024).
- `AW_NFL_AGES`: the All-Pro bonus now fades for a tight end from 32.5 to 35, as it did for backs. Travis Kelce in February 2025, at 35, went from $1,178 to $588.
- `RB_TOP_HURT` ($1,300 floor): a top-10 rookie back on Out or IR keeps his price until his team has played 11 to 14 games. Three teams voted Jeremiyah Love above players at $1,100-1,650 in November 2026, when he read $742-883.
- `OUT_CLEAN_TO`: the relief an Out tag gives a player with a clean record vanished the day his first missed game was recorded (Tyler Warren $981 to $705 on October 27, 2026). It now fades out over about three missed games.
- `QB_LIVE` ($80 floor): a quarterback who starts most weeks and scores 14 a game (Baker Mayfield 2023 $48).
- `WR_YOUNG1` ($400 floor before a season): a receiver of 25 or younger who led his team in targets and scored 14 a game (Courtland Sutton September 2020 $180). `RB_PROD` ($90 floor): a back who scored 15 a game and stayed (Mark Ingram September 2020 $15). Together they meet c125.
- `THIRD_UP`: a third-year back who has hardly played loses the lift for young players (up to 2.4x), and so does a third-year quarterback who was traded away after a few games (Trey Sermon 2023 $21 to $9, Trey Lance 2023 $48 to $24). Former top-36 backs and backs playing now keep it. c61 goes from .913 to .916 and metric 19 from .260 to .269.
- Rookie years: `ROOK_WR_HI`, `ROOK_QB_SPOT` (floors) and `ROOK_POOR_AT` / `ROOK_POOR_YPRR` (the cut for low scorers now reaches cheap receivers who also gained little per route).

c125 is met (-.004 to .002, target 0) and nothing is lost. Metric 34 goes from .801 to .821, 36 from .378 to .418, 38 from .269 to .261, c44 from -.083 to -.079 and c53 from .8195 to .8209. Oliver (2026-12-24): Derrick Henry's September 2020 and July 2023 prices are right, so c44 cannot be met through them.

- **Left out**: not counting a healthy backup quarterback's bench weeks as missed games (it lifts third-stringers and loses 4, 15, c26 and c54); a full healthy season easing the older missed games (votes down); an age fade on receivers' All-Pro bonus (fails "Hunter over Addison"); Out relief for young tight ends (fails two Tyler Warren calls); a floor for every weekly starting quarterback without the points test (loses 15, then 4 and c46).

### Third-year players and young quarterbacks before a season (2026-12-24)

Aimed at c61 and c62, which read a draft pick two years on.

- `SPIKE_OFF` .6 to .3: a third-year player picked after 75 keeps less of last year's big weeks (Josh Downs June 2025 $436 to about $300, where Oliver called $211 roughly right; Isiah Pacheco 2024, Rhamondre Stevenson 2023).
- `HOPE_MOVED`: the floor for first-round receivers does not follow one his team traded away (Jahan Dotson 2024 $95 to $31, Jalen Reagor 2022 $92 to $10).
- `QB_YOUNG_PROD` ($550 floor): a quarterback of 26 or younger who started and scored 16 a game. Jared Goff September 2020 $238 to $453 and Trevor Lawrence 2023 $407 to $550. Oliver's guesses for Goff were $500 and, for fall 2021, $250-500.
- `QB_PAID` ($80 floor in season): a listed quarterback signed for 13% of the cap who scores 11 a game keeps his job through a poor stretch (Derek Carr October 2023 $13).

c61 goes from .916 to .920 (target .946), c87 from .822 to .829, c39 from .2284 to .2299. Nothing is lost.

- **Left out**: a harder cut for idle third-year players (60%; fails "Will Shipley over Tank Bigsby"); a stricter scoring test for `WR_FLASH` (takes Christian Watson 2024 to $121, away from the $204 Oliver called roughly right).

### Bit-part players on ending deals, leaving a game early (2026-12-24)

No new target; c44 moves -.0864 to -.0786 (target -.0705) and c43 .0738 to .0805 (target .1084). Nothing lost.

- `RENTAL` (toward $25 over the first six games): a quarterback, back or (at half strength) tight end below a starter's scoring whose NFL deal ends this season
  has no job after it. December 2020: Mitchell Trubisky $70 to $28, Jeff Wilson $74 to $30. It fades out through February. The contract table counts an extension from
  the year it was signed and has no fifth-year options, so a first-round quarterback who still starts (Jared Goff 2022, Baker Mayfield 2021) and other first-round
  picks in their fourth year are spared.
- `EXIT` -1.25 to -0.8: leaving a game early cuts 55%, not 71% (Drake London, November 5, 2024: $923 to $992 after smoothing).
- `PAID_LAST`: a paid starter's floor blends four games of last season's scoring, so a slow start does not switch it off (Derek Carr, October 3, 2023: $14 to $56).

Tried and left out: the ending-deal rule for receivers and for veterans with a year left on small deals (both lose c26); a ceiling for every fill-in quarterback (loses 26).

### Injured reserve in camp, receivers on small deals (2026-12-24)

These two meet c39 (.2445 to .2491, target .2484).

- `CAMP_IR` (-45% for backs, -20% for others) and its input `e_x_camp_ir` (faab_features.camp_ir): the injury tag starts with week 1's games, so a player
  lost in camp read as healthy until mid-September. J.K. Dobbins $1,184 to about $650 and Travis Etienne Jr. $1,062 to about $585 in September 2021. It runs from nine days
  before kickoff and is read from the week-1 roster, as `pup_open` is. One flat -40% cut met c39 too, but lost 46 and c65.
- `WR_CHEAP` (up to -50% before a season): JuJu Smith-Schuster summer 2021 $906 to $615, Antonio Brown September 2020 $546 to $320.

Tried and left out: a $1,200 floor for a young quarterback whose last season was cut short (Joe Burrow 2021 $794, Jayden Daniels 2026 $973); it loses metric 15 by .00003.

### Older backs who move, an open case, top rookie quarterbacks (2026-12-24)

- `RB_MOVED_CAP` ($200 at age 27 to $125 at 29): Oliver called Austin Ekeler ($440) and Tony Pollard ($365) too high for summer 2024, Ekeler "max
  100-150". Now $125 and $192. Dalvin Cook summer 2023 $330 to $265. Derrick Henry 2024 (14.5 points a game) is spared.
- `CASE_OPEN` (-50%) reads `data/faab_value/open_cases.csv`, a dated list like the suspensions file: Deshaun Watson from the first suits (March 17, 2021)
  to the grand jury's decision (March 11, 2022). He read about $1,900 through a season Houston held him out of. A new case needs a line there.
- `QB_TOP_ROOK` ($300): Tua Tagovailoa read $30 for most of fall 2020. At $500 metric 15 is lost; reaching pick 8 loses c100 (Michael Penix Jr.).

c39 goes from .241 to .244 (target .248). Tried and left out: a trim for receivers of 26 and older (Justin Jefferson 2026 -35%, loses 15), a cut for
late-round quarterbacks (halves Brock Purdy 2024), more than $900 for a first overall quarterback's second season (loses c46).

### New deals, draft picks and lost years before a season (2026-12-24)

Aimed at c39 (value change a year after a pickup, .230 to .241, target .248; KTC .236). It also meets c120.

- `RB_CHEAP` (up to -60%): a back who changes teams on 1.5% of the cap or less is one of several there; from $600 up, 2.5% is enough. Leonard
  Fournette September 2020 $888 to about $315, James Conner 2021 $626 to $252, Austin Ekeler summer 2024 $910 to about $440, Tony Pollard 2024 $673 to $365,
  Todd Gurley 2020 $1,174 to $575. Derrick Henry and David Montgomery (2-3% deals, under $300) stay.
- `RB_LOST` ($400): an early-round back of 24 or younger who missed a year. J.K. Dobbins summer 2022 $76.
- `QB_SOPH` ($900): a top-4 quarterback who scored 13 a game as a rookie. Drake Maye summer 2025 $504 on average.
- `WR_YOUNG2` ($700): an early-round receiver of 24 or younger at 15 points a game. DJ Chark September 2020 $149 to about $350.
- `TE_PAID` ($80, in season): a starting tight end on a real contract who scored 10.5 a game last season. Dawson Knox fall 2022 $22. This one meets c120.

Tried and left out: a 2-4.5% deal cut at every price (cut Derrick Henry, David Montgomery and Miles Sanders, all already under KTC), an $80 floor for any
back on a third of the snaps at 10 points a game (loses c46, and lifts about 30 committee backs), second-year quarterback floors down to pick 20
(Daniel Jones 2020 above $650 loses c46).

### Young players after a lost or down year (2026-12-24)

Aimed at c53 (end of the rookie year, .821 to .825, target .852) and c62 (two years after the draft, .873 to .875, target .900). Neither is met.

- `QB_ONCE` ($600) and `TE_ONCE` ($450), before a season: a young starter still in his job who was a top-10 quarterback, or a top-7 tight end, the
  year before a down one. C.J. Stroud August 2025 was $268, Kyle Pitts Sr. August 2023 $227.
- `ROOK_HURT` ($90, up to $390 for a top-12 pick): an early receiver whose rookie year was cut to 6 games. Jameson Williams 2023 was $236,
  Wan'Dale Robinson $44, John Metchie III $7.
- `ROOK_RB_CUT` ($500): a top-110 back at 15 points a game when he got hurt. Cam Skattebo early 2026 was $343.
- `FLASH_RANK`: the $170 floor for efficient young receivers now needs a top-45 season (none at 60). Rondale Moore 2023 $169 to $63.

Tried and left out: deeper cuts for weak rookie receivers from $15 up (loses metric 4 and c54, and cut Nico Collins and Khalil Shakir), a cut for
inefficient first-round receivers (Xavier Legette; loses 4), a $400 floor for productive young tight ends (T.J. Hockenson; c43 and c44 go down).

## Swaps, third round: form, workload and jumps (2026-12-23)

Oliver: "Max it out losing only the 5 hindsight columns, then win those back" (metric 26, target 60% of 819 add-for-drop swaps). The
most any mix reached with c21, c32, c40, c42 and c45 given up was 59.0%. New stages after `last_game_adjust`, cheap players only:

- **`fringe_form`**: `FRINGE_FORM` (role and last game: work above or below his average, snaps up, luck, age, hurt, new team) and
  `EXPECTED_FORM` (his expected points against what the experts expected of him that week). In season, gone at $200 / $120.
- **New input** `e_x_lg_exp` (`faab_features.pregame_points`): FantasyPros' weekly rank, scraped before the day of his game (blank for most
  Thursday games, since the scrapes are Fridays), turned
  into points by a fixed curve per position. From DynastyProcess's `db_fpecr.parquet`. Never Sleeper's archived projections: they are
  revised after the games.
- **`open_job`** (Oliver: "a big spike in opportunity and production at the beginning of the season for a team without an entrenched
  starter at the position is worth a lot"): raises such a back up to 60% and lets the whole rise through at once. Malcolm Brown after
  week 1 of 2020, Devin Singletary 2022, David Montgomery 2023, Chuba Hubbard 2024. New input `e_x_lead_ppg`: the team's best other
  back's points a game.
- **`jump_ramp`**: only the extreme part of a cheap player's weekly move waits, about a week. This is what pays for the rest: every
  signal that follows last week's game moves more players 10+ rank points (metric 46), and slows c21, c40 and c42.
- **`idle_cap`** $5: a back 27 or older signed in midseason who has not played, or played a little and done nothing (Leonard Fournette was $102 in November 2023).
  "Signed in midseason" reads `e_x_signed_week`, the week he first joins a roster: `e_x_new_team` is blank until his first game there.
- Lessons: gains of single rules do not add up, so a linear solve over all of them is noise; re-measure every step. KTC gets 385 of the 819
  swaps right, fewer than FAAB. Trusting a back's last game against the experts (`RB:su`) costs c40 and c42, so it is left out.

### fringe_roles: Oliver's notes on 29 swaps (2026-12-24)
Oliver marked 29 of the 93 swaps KTC had right and FAAB had wrong. Each note became a general rule in the last stage, `fringe_roles`
(constants `ROLES`, each explained above it in `faab_value.py`): 16 small floors and 12 caps by role, all ramps, no names, inputs known that day.
- 27 of the 29 now read the right way, and metric 26 goes from .586 (480 of 819) to .619 (507), target .60, on the same rule rows, with nothing lost.
- Still wrong: Kyren Williams $12 / Robert Tonyan $20 (2022-10-26; he had not played yet, so no usage to read) and Jalen Guyton $5.50 /
  Anthony Schwartz $12.60 (2022-01-06; Schwartz was $50).
- Caps are full under $55 and gone at $115 (`FRINGE_JOB_TOP`) and take off at most 75% (`FRINGE_MAX_CUT`; 92% only for a third back who plays special
  teams only). `QB_LATE_PICK` is the one that reaches dearer players (Gardner Minshew II, December 2020: $756 -> $212). Without the 75% limit c46 fails or
  sits on its edge: the price of a pickup that busts is what that column reads.
- New input `e_x_new_team_days` (`faab_features.new_team_days`): days since a player joined another team in season, known before his first game there.
- Thin: 46 clears by about .0003, and it is the sum of many small moves, not one rule.
- Players on the wrong side of swaps most often: Jared Goff (Oliver: rightly $250-500 in fall 2021, a unique case, no rule), Samaje Perine, Jameis Winston, Mike Gesicki, Gus Edwards, Jeff Wilson.

### A $0 pickup is not a price (2026-12-24)
Found from Darrel Williams's swaps. The base pulls a player toward his last league price, and a free pickup counted as a price of $0, so
his value collapsed the day after he was added (Justin Herbert $1,202 -> $89 on 2020-09-24; Jared Goff $425 -> $42 on 2021-10-16).
- `faab_pipeline.FREE_PRICES` False drops $0 pickups from the base's prices; real bids and draft prices still count, trades already did not.
  Of about 460 pickups worth $20+, falls of 20%+ on the next day go from 94 to 26. Dropping real bids too (tested) fails 9 calls and loses 8 targets.
- `faab_formula.reserve_codes`: 48 players' 2020 stays on IR had no reserve code in nflverse and read as healthy (Christian McCaffrey, Saquon
  Barkley, Dak Prescott, Marlon Mack). They take the code of the same stay's first coded week.
- `RB_NEXT_MAN` $35 (in `ROLES`) on the new input `e_x_lead_left` (`faab_pipeline.rb_line`): the back behind a lead who left his last game
  hurt. IR tags show about a week late in the history, so Darrel Williams read $7.50 when Clyde Edwards-Helaire went on IR.
- `WR_CROWD` 25%: a veteran receiver whose team added more targets than it lost this summer. `WR_PART` $80: a part-time receiver under 10 points a game.
- Costs: 33 (Jared Goff, August 2021: $279, Oliver's own price is $250-500; the target needs under about $95), 43 by .0004 (mostly Quentin
  Johnston, 2025-09-23) and c69 (mostly Alec Pierce, August 2026).

### Winning back what the $0 pickup fix cost (2026-12-24)

The $0 pickup fix left three targets just short: 33 (2021 vet draft), 43 (chat prices) and c69 (value four years after the draft). The stage
`job_notes` (`JOBS`, after `rookie_year`) brings them back and loses nothing in local scoring. It has no rule on Jared Goff.

| Rule | What it says | Example |
|---|---|---|
| `RB_STARTS` $250 floor | last season's backup who is now the starter keeps a starter's price for his team's first weeks | Alexander Mattison, September 2023: $25 |
| `RB_WAITING` $140 floor | a second-round back before year two whose team let another back go | A.J. Dillon 2021: $81 |
| `TE_THIRD` $60 floor | a second-round tight end before year three, already his team's first tight end | Irv Smith 2021: $16 |
| `WR_KEPT` $220 floor | a receiver his team just paid, first on the chart, after another receiver left | Christian Watson 2026: $110 |
| `PICK_PAST` $1 cap | year four or later and hardly on the field, on a small deal | Skyy Moore 2026: $3 |
| `QB_THIRD` $2 cap | a third-string quarterback in year four or later | Trey Lance 2025: $5 |

`RB_STARTS` also fixes a cliff: the preseason floor reads the touches a team lost, and that input goes blank at kickoff, so Alexander Mattison
fell from $360 to $35 overnight on September 8, 2023.

The same blank stopped every preseason job rule at kickoff instead of fading it over the first games (`QB_JOB`, `TE_JOB`, `RB_TAKE`, `RB_OPEN`,
`RB_NEXT_JOB`, `QB_CROWD`, `WR_CROWD`). They now read `vacated()`, which carries the number 35 days past kickoff on the new input
`e_x_vacated_on`. The base rules
still read `e_x_vacated`.

Tried and left out: a cap on receivers' hot starts (Quentin Johnston 2025; it cost metric 4 and also hit Nico Collins 2023 and Deebo Samuel Sr. 2021),
a floor for efficient young lead backs (Damien Harris 2021; it cost metric 15), and a cap on aging quarterbacks on one-year deals (Cam Newton 2021; it
also hit Matthew Stafford 2021).

### Values five years later (2026-12-24)

Three more `JOBS` lines, aimed at the 5-year columns (c124, c127, c128). Local scoring meets c124 and loses nothing.

| Rule | What it says | Example |
|---|---|---|
| `BUST` $0.10 cap | year four or later, no useful season in the last four years, small deal, not first on the chart: the draft hope is gone | Kyle Trask and Dee Eskridge 2026: about $0.50 |
| `RB_AGAIN` $160 floor | a lead back under about 28 his team kept over another back, with a 15-point season in the last two | Chuba Hubbard 2026: $47 |
| `TE_PRIME` $450 floor | a top-3 tight end of the last four years, still the starter, 29 or younger | Darren Waller, September 2020: $128 |

`BUST` moves only prices of a few dollars, but many players in the "years later" columns are worth that little by then, so their order counts. It
leaves alone anyone with a price that says he was just handed work (over $6 in season, over $12 before it) and second-string quarterbacks.
It costs metric 26 about three swaps of 819 and uses most of the room in 46, so it grows over the summer and fades over the season instead of
switching.

c127 (.898 of .911) and c128 (.807 of .860) rest on one class, 2021, with 32 and 28 players. What is left is mostly hindsight (Najee Harris, who
was third on the chart in August 2026, and Kenny Gainwell).

Tried and left out:
- A floor for lead backs aged 28 (Rhamondre Stevenson 2026). It meets neither column and costs metric 4: the league traded Tony Pollard, the same
  kind of back, for less in August 2025.
- Floors for every producing tight end ($45 and $120: the higher one costs 4, 26 and 43), for second-year tight ends (costs c126) and for top-64
  rookies at the September 2020 startup (costs 15, 32, c10 and c73).
- The 2020-21 veteran draft columns (c74, c75, c79, c80, c83, c84, c87, c88) miss by .04 to .09 over about 180 picks. No single player's price moves one
  by more than about .012.
- c119 and c120 (trades three years later): the rows that hurt most are trades whose result nobody could know, such as Justin Jefferson's in 2022.

### Values five years later, second round (2026-12-24)

Meets c127 (.916, target .9107) and c128 (.8609, target .8602: thin). Nothing is lost locally.

| Rule | What it says | Example |
|---|---|---|
| `RB_KEEP` $110 -> $165 | the listed starter who keeps a job he did well enough. He should not read below a back whose last good season is two years old (`RB_AGAIN`, $160) | Rhamondre Stevenson 2026 |
| `TE_WORKS` $60 floor | a signed starting tight end under 30, by his points a game over the last two seasons; gone after two team games | Pat Freiermuth 2026: $6 -> about $30 |
| `QB_BEEN` $4 floor | a second- or third-string quarterback under 33 who held a job for a full season in the last four years | Zach Wilson 2026: $1 -> about $3 |
| `QB_NEVER` $0.80 cap | a backup quarterback in his sixth season or later who never held one; same fades and price range as `BUST` | Trey Lance 2026: $3 -> $1 |
| `QB_SITS` $25 cap | before the season, a quarterback in his sixth season or later listed behind another and not on a starter's deal; never more than a 55% cut, and none for a hurt player or one priced over $160 (Joe Burrow, September 2025) | Justin Fields 2026: $52; Mac Jones 2026: $30 |

Tried and left out: a preseason floor for every proven veteran. At $120 for starters and backups up to age 40 it loses 15 met targets, mostly through
Alvin Kamara (2026), Adam Thielen, Jonnu Smith and Austin Ekeler (2025), whom the league gave away. Limited to listed starters under an age line
(running backs 28, receivers and tight ends 30, quarterbacks 35) it still loses six and meets none of the veteran draft columns (c84 .727 of .790, c88 .673 of .718), so only the
tight end part stays. A narrower "useful season" line for running backs in `BUST` costs c65.

### Committed quarterbacks and hurt star backs (2026-12-24)

Meets c44 (the summer after a trade, vets: -.0704, target -.0705: thin). Nothing is lost locally. Both sit in the new last stage, `late_review`.

| Rule | What it says | Example |
|---|---|---|
| `QB_COMMIT` $220, 40% | a quarterback past his third season, drafted in rounds 1-3, whose deal runs three or more seasons past this one, moves 40% of the way (log scale) up to $220. Full from $40, nothing under $20 | Derek Carr 2023: $54 -> $94; Daniel Jones 2023: $64 -> $105 |
| `RB_HURT_STAR` 10% | a back of $800+ (none under $500), past his rookie year, while he is Out or on injured reserve | Christian McCaffrey, October 2020: $3,763 -> $3,386 |
| `QB_PAID` $80 -> $100, `PAID_LAST` 4 -> 10 | the floor for a listed quarterback on a big deal; last season's scoring counts as ten games in its test instead of four | Derek Carr after a poor start to 2023 |

How they were found: replace each price by our own price at the player's KTC rank that day (a design check, never an input), and keep only groups where at least
eight players read off in the same direction. That second test matters: a 30% cut for third-year backs met c44 through two men (Saquon Barkley, Jonathan Taylor) whose
prices already matched, so it was thrown out.

Known issue, left alone: `contract_left` counts an extension from the year it was signed, so an extended veteran reads as if in his final season (Jared Goff 2022,
George Kittle 2024, Terry McLaurin 2025). Counting it from the end of the old deal costs 4, 29b, c26, c31 and c120, and only 41% of the moved prices get closer to KTC's order.

Tried and left out: a lift for receivers in years 3-4 who lead their team (x1.2 loses 4, 15, 29b, 34c and c120); a floor for young first-round quarterbacks and backs
coming off a lost season (c61 and c62 move by under .001).

### Prime receivers who start (2026-12-24)

Meets c119 (trades three years later: .0757, target .0746). Nothing is lost locally and all calls pass.

| Rule | What it says | Example |
|---|---|---|
| `WR_PRIME` 25% | a listed starting receiver in his seventh to ninth season, 29 or younger (none at 31), on an offense that scores 20.5+ points a game (none at 18). $400 up, fading from $1,800 to $3,000 | DK Metcalf, June 2025: $818 -> about $1,020 |
| `PAID_FADE` 4 -> 12 games | last season stops counting in `QB_PAID`'s test as this season's games add up | Daniel Jones 2026 fades from $100 in November instead of holding it through eleven games at 8 points a game |

Before a depth chart exists (February to August until 2025) last season's snap share says who starts. Without that every such receiver would jump 25% on the day the first
chart appears. Jerry Jeudy (June 2025, on a 3-14 team) is why the offense matters: the league paid about half our price. A sixth-season lift (Nico Collins, July 2026) costs c100.

The three rules in `late_review` count a new season of experience over 90 days from February 1 (`EXP_DAYS`). Counted at once, it moved prices up to 25% overnight.

### Cheap players with a job, in season (2026-12-24)

Meets c27 (value of the player dropped, against the points he had scored: .3354, target .3346: thin). Nothing is lost locally, and metric 46 (overnight rank moves) gains room
(.0171 -> .0161, limit .0175). Metric 9b is thinner (.22497, limit .225): its scale is the spread of all trades, which this narrows. Last stage, `cheap_review`; no price
moves by more than $20.

| Rule | What it says | Example |
|---|---|---|
| `TE_ONE` x2.2, `WR_ONE` x1.8, `WR_TWO` x1.55 | in season, a healthy tight end listed first, or receiver listed first or second. Full under $8, none at $20, so two of them never swap places | Dalton Schultz, December 2020: $8 -> $18; Cooper Kupp, December 2025: $8 -> $12 |
| `QB_EARLY` x0.5 | a quarterback in his third to eighth season at $16-40 (none at $8 or $80), from kickoff to about day 60. A listed starter scoring 14-18 points a game or more is spared | Mitchell Trubisky, September 2021: $30 -> $15 |

Neither applies to anyone unsigned, suspended, retired or off the field (Henry Ruggs was still listed first the day after his arrest).

How they were found: group every dated price by position, depth chart place, price and part of the season, and compare it with our own typical price at the player's KTC rank
in the same year (a design check, never an input). Cheap listed starters read 2.3 to 2.9 times too low in every season, 2020 to 2026. Of the moved prices that can be checked,
79% get closer.

Tried and left out: a set of eight rules picked by searching for c27 itself. It gained the same target, but only two of the eight clearly moved prices closer to KTC, three moved more of them away, and one put Mike Evans and Amari Cooper at exactly $500 for the week of the 2023 opener. Meeting a target is not enough: check
the direction and print who moves.

### Cheap late-career players, and how far this method goes (2026-12-24)

| Rule | What it says | Example |
|---|---|---|
| `WR_LATE_CAREER` 0.6 | a receiver in his ninth season or later priced $16-40 loses 40% unless he still scores 11-14 points a game | Tyler Lockett 2024: about $25 -> $15 |
| `RB_LATE_YEAR` 0.6 | the same for a back in his sixth to ninth season from week 8 to the end of the season (out at 10-13 points a game) | Kareem Hunt, December 2025: about $31 -> $19 |

No new target; nothing is lost, and metrics 4, 15 and 19 get slack.

**The ceiling.** Take every group of players (position, seasons, one or two traits, price band) whose KTC order says we misprice them in the same direction across at least eight
players: 2,872 groups. Move them one after the other toward the KTC order and ignore every other target. Share of each open column's gap that closes at best:
c27 119% (met), c43 115%, c87 104%, c62 100%, c53 93%, c88 93%, c74 69%, c61 65%, c84 57%, c79 54%, c83 50%, c80 48%, c75 38%. The last seven cannot be met this way at any cost.
The others reach their line only by giving up five to nine targets that are met now. c43's best honest stack gets to about .100 of .108: its one strong lever is cheap young backs,
and lifting them breaks the youth-bias target (15), c27 and 9b first. Metric 38 gets from .260 to .232 of .200 (third-year and first-round receivers who start) and costs metric 4.

### Unowned players: a steeper scale for the last dollars (2026-12-26)

Oliver, on players nobody owned who were worth $50 or more: idle backup passers "def too high", little-used young receivers "way too high"; at most 2.5% of unowned players over $25 and 5% over $10, in
every season (24c-24f). `low_curve`, the last stage, puts every price under `EDGE_LINE` ($40, passers $60) on a steeper scale: $10 becomes about $6, $20 about $10, $30 about $20. It keeps the order
within a position, so tests that rank players hardly move, and it has no jumps. `EDGE_CLEAR` does it again, up to $120, for backup passers who have not just stepped in (`edge_score`).

| Worst season since 2022 | Before | After | Goal |
|---|---|---|---|
| Unowned over $25 | 5.0% | 2.6% | 2.5% |
| Unowned over $10 | 18.0% | 8.0% | 5% |
| Unowned passers over $25 | 14.2% | 5.4% | 2.5% |
| Unowned passers over $10 | 32.6% | 14.9% | 5% |

Tried and left out: a cut by role for backs, receivers and tight ends (same score idea; most unowned players over $10 are small-role players with no top-36 season): costs c44 (value change three years after
a pickup) in every form, and 26. A stronger curve (`EDGE_POW` 3) meets 24c but costs metric 4 by two trades: K.J. Osborn, January 21, 2023, and Emanuel Wilson for Brian Robinson Jr., March 24, 2026.

### The price review, second round (2026-12-26)

Oliver: "the offseason variance is suspect", and a scan for calendar flaws over all positions and months. What changed:

| Problem | Fix |
|---|---|
| **Prices knew the future each summer**: from March 1 every player read as on his week-1 team, with that team's openings, coach and his next contract | `faab_features.offseason_teams`: the day he left and the day he joined, from the FantasyPros weekly ranking archive (already downloaded for the rebuild; `data/faab_value/team_log.csv` is its log of team changes) and nflverse's trades. In between he is a free agent. A contract counts from the day he joined; an extension's date is unknown, so it counts from June 15 (`EXTENDED`) |
| Free agents were cut only from June 2 | `UNSIGNED_OFF`, Oliver's schedule: nothing to April 15, a quarter by April 25, half from June 1, until he signs |
| February to April dip: the floors for next season came in over March and April while everything else fell | `PRE_IN`: January 22 to March 3. `season_over`: a drafted rival's cut and a rookie's own class stop counting once their season is over |
| The summer cut ended for everyone one week after kickoff (tight ends +40% overnight, whatever they had done) | `SUMMER_GAMES`: it ends over his team's first games, `SUMMER_SLOW`: up to twice as slowly after a bad start |
| Every tight end rose 35% on October 1 and fell up to 45% from July to August | `AUG_GAMES`: the August term fades by games; `TE:off`, `TE:aug`, `TE:aug0` are each 0.2, from 0.35 / 0.3 / 0.3 |
| Hurt players swung with their team's results (Zach Ertz, November 2020: $386, $517, $300) | `IDLE_STEP`: 1% a day at most while nothing about him changes |
| A back paid to fill an open role was cut for the young backs he was hired over (Derrick Henry 2024) | `hired_role` spares him from `rb_young_comp` and `RB_CHEAP` |

New floors and caps in `NOTES`: `RB_LET_GO`, `RB_THIRD`, `RB_IDLE`, `QB_STEP`, `QB_LAPPED`. Trade-level calls are `TRADE_CALLS`, checked by a test on the committed history.

Known and left: before 2025 depth charts are blank until kickoff, and a blank one still reads as "not a starter" (`AUG0_GAMES`, `CHART_BLANK`; either costs c44 and c46). The cut for a player on no chart also
reaches hurt starters three weeks in (`NODC_HURT`; costs c44); `IDLE_STEP` now spreads it out. The summer term still ends three days before kickoff (`OFF_GAMES`; costs 3, 29b, c73). `ROLL_LATE`, `UPSIDE_GAMES`: tried, off. `ROOK_OVER` smooths rookies' late January (moves a fifth smaller) but costs c54.

### The price review, first round (2026-12-26)

Oliver went through the price list one by one (27 new calls that pass, 8 still open: `REVIEW_CALLS` / `REVIEW_OPEN` in `faab_calls.py`). What his answers showed was wrong
with the rules, and what changed:

| Problem | Fix |
|---|---|
| Team games counted the day after a Thursday to Saturday game, a player's own on Tuesday, so everyone who had just played looked like he missed one | `faab_features.stats_known`: both on the same day |
| A young player's draft price ended the February before year 3 (Marvin Harrison Jr., Trevor Lawrence) | `YEAR3_*`: it fades over his first seven games of year 3, for players who have produced; backs keep 30% of it |
| Prices fell after good games and rose after bad ones (730 of 5,834 clear games) | `GAME_GUARD` holds such a move until his next game counts, unless there is news (injury tag, team, depth chart). It is the last stage; fixes to single rules come first |
| The left-hurt cut read touches only and took 55% | `EXIT` -0.25 over 12 days, `EXIT_SNAP` needs a snap drop, `EXIT_OLD` 2.4 times for old backs |
| `tgt_lead` paid a receiver for losing the target lead by his own bad game | `LEAD_MISSED`, `LEAD_TEAM_G`, `LEAD_OPP`: he must have lost it to an absence or a teammate |
| `td_spike` cut more after each big game | 70% -> 30% at most |
| `te_line` switched on in February before year 4 and read three games as a season (Tucker Kraft) | `TE_LINE_GAMES`: last season counts until he has played as much this season |
| Rules stepped on January 1, May 1 and at kickoff | `WINTER_RAMP`, `VAC_GAMES`, `AGE_BY_GAMES`: ramps |
| `WR_PRIME` too big | +25% -> +12%, gone by season nine |
| `qb_prime_slump` raised star quarterbacks after bad games | `QB_SLUMP_V`: only passers who have lost value |
| Injury tags missing in the middle of an absence (Deebo Samuel 2020, Brock Purdy 2025) | `coded_by_report`, `missed_hurt` |
| The Raiders' move to Las Vegas read as a new team | `TEAM_FIX` applied to every team table |

`NOTES` (stage `review_notes`) holds the floors and caps behind his new calls, each with its reason next to it in the code. `CANCER_BACK` is the lift he asked for on players who
came back from cancer: a dated list with public sources (`data/faab_value/cancer_comebacks.csv`), open to anyone.

Tried and left out: sparing a back listed first from `RENTAL` (Jeff Wilson 2022 at about $100) loses metric 18; counting contract seasons from the day the old deal ends (see above);
holding falls after good games for players under $60 loses c31 (free pickups over $100).

### The price review, fourth round (2026-12-26)

Oliver's calls from the afternoon of December 26, plus the unowned targets from PR 800 (24c-24g). 154 of 182, nothing lost: 24e (unowned passers over $25) and 24g (over $50 and unowned for two weeks) are met.

| Problem | Fix |
|---|---|
| Aaron Jones Sr. $301 in September 2022: the wear cut at its maximum after 15.2 a game | `RB_INJ_GOOD`: 80% waived for a back under 28 with two full, good seasons in a row -> $627. Dalvin Cook, Alvin Kamara, Christian McCaffrey and Saquon Barkley rise with him |
| One big game made Allen Lazard $355 | `WR_HOT` -> $117 (call: about $109) |
| Joshua Dobbs $222 as Minnesota's fill-in | `QB_DEALT` -> $142 |
| Devin Singletary below the back he replaced | `RENTAL_LEAD`, `RB_BENCHED` |
| Najee Harris $121 on the camp injury list behind a first-round rookie | `RB_RENT` -> $97 |
| A rookie who had not played lost his draft price after two weeks (Denzel Mims) | `ROOK_WAIT` |
| Cam Akers $201 before and $71-125 after the July 2021 injury | `RB_SOPH2` -> $650, `RB_LOST_YEAR` -> $190 |
| Joshua Kelley $164 after another back took the work | `CUFF_PASSED` -> $80 |
| Flat minimums: Daniel Jones exactly $600 for a month, Chase Claypool, CeeDee Lamb and Brandon Aiyuk all exactly $810 | `QB_HOT_GIVE`, `FLOOR_GIVE`: part of the floor follows the player's own price |
| Idle young backup passers doubled for being the next man up | `LAST_GAME` idle 0.7 -> 0.45, the rest (`next`) only once he plays |

Prices of his that rounds one and two had moved away from:

| Problem | Fix |
|---|---|
| Jordan Love, January 2026: a concussion cost a third of his price ($593; Oliver $850 to $1,100) | `OUT_QB1` -> $824 |
| Mike Davis, October 2020: $449 as a fill-in (Oliver $150 to $250) | `XFP_JUMP_VET` -> $208 |
| A.J. Brown, November 2022: the teammate cut flipped onto him ($1,072; Oliver about $2,034) | `PAIR_NEAR` 10% -> 20% -> about $1,240. More loses c48 |
| A.J. Brown, December 2025: $2,527 on an old All-Pro season (Oliver: a mid-low first at best) | `AW_WR_FORM` -> $2,339, still far too high: his base doubles after two good games |
| Isiah Pacheco, March 2025: $71 -> $391 -> $94 in two weeks on teammates whose deals had lapsed for a few days | `TAKE_IN`, `VAC_MARCH` -> a high of $147 |
| J.J. McCarthy, spring 2025: $322 -> $26 while Minnesota handed him the job | `QB_HEIR_IN` -> $150 from April |
| Mike Boone, May 2022: $134 for two weeks | `TAKE_SNAP` -> $1 |

| Season-ending camp injuries did nothing until cutdown (Cam Akers healthy for eight weeks after July 20, 2021; Travis Etienne Jr. $952 four days after he was ruled out) | `camp_season_enders.csv`, a dated list with public sources, feeds `e_x_camp_ir`; `CAMP_ROOKIE` spares first-round rookies most of it |
| Joshua Kelley $22 the day after Austin Ekeler was hurt | `CUFF_FIRST` -> $91 |
| Joshua Dobbs, December 2023: right at $34, $20 after round three | `EDGE_ROLE` -> $26 |

Not on the camp list because the report day was not confirmed: Justice Hill 2021, Tim Patrick 2022. Still off: George Pickens, January 2026 ($1,011; he said $1,200 to $2,300), Darrell Henderson, September 2022 ($506; he said $200 to $300: no input says that Cam Akers was coming back).

Open: Allen Lazard on September 27 ($16, he said about $50) and from November 8 ($45, he said about $75). Tried and left out: a smaller lift for rookie receivers (`FRINGE_FORM` WR:rook, helps 24c) costs
metric 26 by two swaps.

### The price review, fifth round (2026-12-26)

155 of 182, nothing lost: 24c (at most 2.5% of unowned players over $25) is met, with no room to spare.

| Problem | Fix |
|---|---|
| Jakobi Meyers $984 in October 2023 (undrafted, never a top-12 season) | `WR_UDFA` -> $352 |
| Devin Singletary $425 in January 2023 and $389 in November 2022, on an ending deal behind a drafted successor | `RB_REPLACED` -> $195, $190 |
| Christian Kirk $691 in September 2021 on a few good games (call: never above about $483 in Arizona) | `NO15_GAMES`, `NO15_SHARE`, `NO15_YEARS` -> $479. Still over in September ($573) and November 2020 ($828 -> $549) |
| Todd Gurley $930 in September 2020: round four's `RB_INJ_GOOD` also spared a back released with a bad knee | not for backs who changed teams -> $578 |
| Courtland Sutton $92 in December 2020, on injured reserve behind a drafted rookie | `COMP_HURT` -> $264 |
| Amon-Ra St. Brown $1,004 in October 2022: the game he left hurt was cut twice | `RET_LEFT` -> $1,290 |
| Khalil Herbert $555 in October 2022 while David Montgomery was out | `JOB_RENTED` -> $335 |
| Tony Pollard $792 in December 2022, cut as a spent veteran at 25 | `SPENT_AGE` -> $975 |
| Rookie receivers and tight ends who play a little, do not score and are on no roster | `ROOK_QUIET` |
| Travis Etienne Jr. $597 -> $1,483 -> $554 in the last two weeks of 2021 | `faab_formula.reserve_codes`: a COVID week inside a stay on injured reserve is still injured reserve (about 30 skill players, 2020-21) |

Tried and left out: `RB_INJ_FULL` (the wear cut waived for any back after a full season; Jaylen Warren 2025) costs 26, c31 and c128. `ROOK_QUIET` starting at 45% of the snaps
misses 24c; starting at 55% costs metric 26. Applying it from pick 32 costs c46 (Skyy Moore).

### The price review, sixth round (2026-12-26): the late January jump, and calls that cover a stretch of days

156 of 182, nothing lost, c50 is met.

| Problem | Fix |
|---|---|
| Every January, for the ten days between the inputs rolling over and February 1, prices jumped and fell back (Brock Bowers 2025 $2,709, $3,948, $3,339; Justin Herbert 2021 $3,256, $3,876, $2,961) | `ROLL_EXP`: the year of experience counts from the rollover. Large cases, 2021-26: 49 -> 10 |
| Tight ends up in June and down about 30% from mid July to mid August every year with no football behind it (Mark Andrews 2022 $2,202 -> $1,515, George Kittle $1,430 -> $973) | `TE_FLAT`: both calendar terms shrink in the offseason, more for the pricey ones -> $2,232 to $1,850, $1,449 to $1,189. The rest is `TE:aug0`, no game played yet |
| Quentin Johnston up to $840 in winter 2024-25 and $853 in winter 2025-26 (call: never more than about a second after his rookie year) | `WR_SLOW` -> $424 to $436 |
| Curtis Samuel $255 to $279, summer 2021 (call: at most three thirds, about $250) | `WR_NO15_MOVED` .5 -> .46 -> $236 to $260 |

A call over a stretch of days is only tested on a few of them. Read on every day, these still miss: Christian Kirk (September 11-14 and November 10-16, 2020), Curtis Samuel (March 15-23, 2021, $487,
before he signed with Washington counts), Wan'Dale Robinson (January 1-5, 2026, $950), Allen Lazard (November 8-16, 2020), Najee Harris (July 12-19, 2025, $121), Quentin Johnston (January 22 to
February 24, 2026, $480), Shedeur Sanders (November 6-8, 2026).

Tried and left out: `ROLL_LATE` (the 60-day handover after the calendar rules; 6 cases left) costs c54. Sparing receivers with 28% of the targets less in `WR_NO15` (Wan'Dale Robinson) halves Zay
Flowers. Removing `TE:aug` alone costs nine targets, and lifting both August
cuts from tight ends over $600 costs c10, c44, c46 and c100 (`TE_AUG_HI`, off).

### The price review, seventh round (2026-12-26): offseason moves with no news

156 of 182, nothing lost.

| Problem | Fix |
|---|---|
| Josh Rosen $150 and Dwayne Haskins $109 in April 2022: round three brought the first-round heir's floor into the spring | `HEIR_TRIED`: gone for one who has had a job and lost it, or whose career is over |
| Sam Howell, 2024: $80 in January, $385 on March 5, $60 on March 19 | `QB_YOUNG_LATE`: a late-round passer needs two more points a game for the young starter's floor |
| Terry McLaurin, 2025: $397 to $586 around March 1, like every veteran whose deal enters its last year | `CONTRACT_OUT`: the final-year cut fades from the end of the season to March 1 |
| Russell Wilson, 2025: $25 to $98 in February | `RENTAL_END`: the bit-part cap holds until mid March and ends by mid April |
| Joshua Dobbs, January 2025: $13 to $122 | `QB_L1`: with too few games last season, the season before speaks for him |

Tried and left out: holding the final-year cut through mid March (the contract table is wrong for some of them, such as DeAndre Hopkins in 2023, and it moved the jump instead of ending it).

### The price review, eighth round (2026-12-26): injuries and releases everybody knew about

156 of 182, nothing lost.

| Problem | Fix |
|---|---|
| JuJu Smith-Schuster rose from $451 to $688 on the news of season-ending surgery (October 19, 2021): the base reads a tagged player as his preseason self and forgets this season's games | `faab_pipeline.hurt_hold`: on injured reserve the base stays within 15% of its best level of the 8 days before ($371) |
| Rookies hurt in camp were cut a second time overnight when week 1 was recorded: Jordyn Tyson $1,189 to $721, Travis Etienne Jr. $928 to $506, Jonathon Brooks $384 to $176 | `LOST_BUILD`: the cut for a lost rookie year builds over six weeks (Jordyn Tyson $985 that day), for early picks (`LOST_PICK`) |
| Daniel Jones $61 on November 28, 2024, a week after his release (Oliver: $20-35) | `QB_LIVE_SAT`: the working starter's floor goes once he has sat two to three weeks ($21) |
| Dalvin Cook $787 to $255 within days of his release in June 2023 (Oliver: $225-350 on July 11, by time as a free agent) | `FREE_BUILD`: the unsigned cut builds over 30 days without a team (new input `e_x_free_days`; $269 on July 11), at once for a retired player (Darren Waller 2024 added to `offfield_events.csv`) |

Tried and left out: `hurt_hold` for players listed as out (the cut for being out already takes about 30% on a typical day, and it fails Ladd McConkey, Terry McLaurin and DJ Moore, whom Oliver prices on who they were); `LOST_BUILD` for every rookie (Tyquan Thornton, unowned, would be over $25 and cost 24c).

### The price review, ninth round (2026-12-26): the last game, two receivers on one team, and quarterbacks on the bench

157 of 182 (24f met), nothing lost.

| Problem | Fix |
|---|---|
| A bad game still raised a price: Marvin Harrison Jr. went from $1,177 to $1,511 the morning after a scoreless December 28, 2025. The rules read a game's points and snaps a day before it joins his season line, and `game_guard` watched only the second day | `GAME_GUARD_DAY`: it watches both. Playoff games do not count. What it holds is let go between 14 and 42 days without a next game (`GAME_FADE`). Clear wrong-way moves: 896 before round one, 538 after round eight, about 455 now |
| Being cleared to play lowered a price, because a player listed as out is held near his earlier price (DJ Moore, Ladd McConkey, November 2026) | `TAG_LIFTED`: no fall on that day from September to December; his next game decides |
| The receiver-teammate cut started at $1,500 and grew so fast that playing better made a player cheaper (George Pickens, November 2026: $1,179 to $676 after 43.5 points) | `PAIR_LEAST` $1,100: the cut stops there. `PAIR_EVEN`: 60% of it is waived when the two see as many targets (A.J. Brown, November 5, 2022: $1,252 to $1,692; Oliver about $2,034) |
| Travis Etienne Jr. fell from $928 to $654 when he was tagged on September 14, 2021, though he had been out for the year since August 24 | `CAMP_ROOKIE` 0.6 to 0.45: more of the cut comes with the news. All of it (0.15) loses c48 and c50 |
| 14% of the quarterbacks nobody owned were worth over $10 (Oliver: at most 8%) | `BENCH_QB`: a passer behind a healthy starter goes to about $9 from September to December; `BENCH_QB_VET`: so does a fill-in starter on an ending deal, from his third game. 7.5% now |

Tried and left out: `PAIR_LEAST` $1,200 or more (c48, c100); `BENCH_QB` for a passer who came in within days (Joe Flacco, Jake Browning and others are picked up right then; loses 26), up to $110 for listed starters (Michael Penix Jr. falls under the third Oliver set) and for starters on longer deals (Matthew Stafford 2023; loses 43).

### The price review, tenth round (2026-12-27): bench players, a narrow lost lead, and flat minimums

158 of 182 (24d met: all of the unowned-player targets now are), nothing lost.

| Problem | Fix |
|---|---|
| 5.6% of the players nobody owned were worth over $10 (Oliver: at most 5%); most were late-round rookies and third-stringers at $10-20 who hardly played | `BENCH`: listed behind others, healthy and barely used, they go to about $9 over the first four games, through December. 4.8% now |
| A.J. Brown, November 18, 2025: $1,538 to $2,172 for falling one week behind in his team's target lead, and back to $1,716 when he led again (Oliver on December 3: a mid-low first at best) | `LEAD_WEEKS`, `LEAD_MISSED`: the lift for a lead lost by a week's fluke is gone at three weeks behind, and one missed game is not an absence. $1,713 on December 3 |
| Minimums hold several players at one exact price for weeks | `SOFT_FLOOR` for the `still_wrs` stage: a fifth of what the minimum adds is left out (Daniel Jones, October 2026: exactly $100 to $84). `QB_TOP_ROOK` goes from $300 to $370 so that Tua Tagovailoa 2020 stays near $300 |

Tried and left out: `SOFT_FLOOR` in the other stages (each costs a target, listed at the constant); `BENCH` up to $35 (loses 26). Still flat: Travis Etienne Jr. 2022 ($400), Kyle Pitts Sr. 2023 ($450), Tua Tagovailoa 2022 ($126), Jameson Williams 2023 ($390).

### The price review, eleventh round (2026-12-27): prices Oliver gave that no rule reached

158 of 182, nothing lost. Nine more of his prices are standing calls.

| Problem | Fix |
|---|---|
| Josh Jacobs $1,100 on November 9, 2026, after leaving hurt in his second game back (Oliver: about $800) | `OLD_OUT_AGAIN`: the limit for an older back who has missed half a season drops by 35% while he has just left a game hurt. $814 |
| Chuba Hubbard, November 2024: $220, $382, $382 (Oliver: about $148, $203, then $415 once extended on November 7). His extension counted from June 15, because the contract table gives only the year | `data/faab_value/extension_dates.csv`: extensions signed during a season count from the day they were announced (six so far, each with a source). `REPLACED_HOT`: a good half season is not enough to lift a back on an ending deal out of the limit for backs whose replacement is drafted. $173, $234, $382 |
| Allen Lazard fell from $87 to $44 while hurt in fall 2020 (Oliver: about $75 the whole time) | `LUCKY_OUT`: the cut for scoring more than his chances were worth lets go of a receiver who is out for weeks. $61 on November 10 |
| Christian Kirk $549 on November 10, 2020 (Oliver: never over $483 in Arizona) and Wan'Dale Robinson $912 in January 2026 (at most $800) | `NO15_PPG`: the limit for receivers without a season at 15 points a game is full up to 14.25, not 14. `NO15_LEAST`: a large target share lifts three quarters of it, not all. $492 and $780 |

Still open: Allen Lazard on September 27, 2020 ($16; Oliver about $50); Darrell Henderson in September 2022 ($506; Oliver $200-300), which needs an input for a lead back returning from injury. Side effect of the extension dates: Alvin Kamara ($1,084 instead of $1,717 in August 2024), James Conner, Courtland Sutton and Dallas Goedert read as on ending deals until they signed.

### The price review, twelfth round (2026-12-27): causes shared by the cards still off

158 of 182, nothing lost. Each of Oliver's prices still off was traced to the rule that sets it; two causes were shared by several.

| Problem | Fix |
|---|---|
| Young starters lost 22% the day they left a game hurt: Travis Etienne Jr. $739 (Oliver: $900-1,100), Antonio Gibson $629 (about $900), Amon-Ra St. Brown $1,297 ($1,500-1,900), Nico Collins $1,543 ($1,700-2,000) | `EXIT_YOUNG`: a fifth of the cut stays for them. $896, $768, $1,340, $1,601 |
| Veterans who were never near the top 24 were lifted to two or three times their own numbers by a few big games: Jakobi Meyers $293 and $251 (two 3rds), Jamison Crowder $255 ($90-130), Darrell Henderson $506 ($200-300), Devin Singletary 2021 $313 ($150-200), Chuba Hubbard January 2024 $245 ($150-200) | `WR_PLAIN`, `RB_PLAIN`: a limit of $120 and $190 with a quarter of the excess kept. $169 and $174, $151, $243, $266, $202 |

Tried and left out: cutting the lift for big games itself for third-year and older players (metric 4, c44, c65, c128, and two Parker Washington calls); `RB_PLAIN` $160 (c44). Still off, each for a reason of its own: Stefon Diggs December 2022, Austin Ekeler October 2020, Jaylen Warren September 2025, Hunter Renfrow September 2022, Daniel Jones September 2020, Jonathon Brooks September 2024.

### The price review, thirteenth round (2026-12-27): cheap lead backs

158 of 182, nothing lost.

| Problem | Fix |
|---|---|
| Backs who led their backfield all season stayed near $30-50, because the cuts for wear, an ending deal and last season add up: Jeff Wilson $50 on November 19, 2022 (Oliver: about $100), Jaylen Warren $31 on September 18, 2025 ($100-150); now $105 and $98 | `LEAD_BACK`: a proven, healthy back to age 27.5 who scores 11.5 a game on half the snaps, and still holds the job, is pulled most of the way to $145 |

c44 has no room left: it sits at its target (-.0705), and the rule without the "still holds the job" test loses it through Zack Moss, October 2024.

### The price review, fourteenth round (2026-12-27): out for the season

158 of 182, nothing lost. Oliver's call on Travis Etienne Jr.: any first before the August 24, 2021 injury, a lower first after it, not going back up while hurt.

| Problem | Fix |
|---|---|
| Calendar rules moved a player who could not play: Travis Etienne Jr. $712 to $918 in the week after he was ruled out, $654 to $753 in September, then $392 in February | `OUT_CEILING` (`out_hold`, new input `e_x_year_out` from camp_season_enders.csv): no rise from the day he is ruled out to the end of that season, only falls |
| A first-round rookie who never played lost most of his price with nothing learned about him | `OUT_KEEP`: floor at 85% of the price before the injury, easing to 68% by May, gone after his first four games. Travis Etienne Jr. $937, then $796 all season, $637 in summer 2022 |

Only players in camp_season_enders.csv are read. Tried and left out: the same ceiling for everyone on injured reserve (loses c44, the A.J. Brown and Omar Cooper Jr. calls; Rashee Rice and Cooper Kupp were expected back), and
for every camp injured-reserve stay (loses c44).

### The price review, fifteenth round (2026-12-27): one game at a time

158 of 182, nothing lost.

| Problem | Fix |
|---|---|
| One late game could double a price overnight, because it counts in the average, the best recent game and the team's points: Darnell Mooney $341 to $512 on January 11, 2022, Bucky Irving $248 to $1,056 on December 3, 2024 | `ONE_GAME` (`one_game`): the day a game counts, a price rises at most by 1 + 6 / games played; the rest comes in over four weeks or with the next games. Mooney $422, Irving $372. News (tags, depth chart, starter out) still counts at once |
| The young breakout lift was a hard line at 12.0 points a game and never aged: Khalil Herbert $211 to $391 on November 1, 2022, on a game from September 25 | `YOUNG_BOOM_RAMP`, `YOUNG_BOOM_AGO` (new input `e_x_recent_max_ago`): ramps, and gone five games after the big one. $227 to $299, then $315 to $183 after his 2.3-point game (Oliver's call: down) |
| A game a returning player left hurt counted as a bad return: Garrett Wilson $1,495 to $921 on November 11, 2025 | `RET_SNAP`: waived as his snaps fall from 70% to 50% of his usual. $1,387, then $1,174 on injured reserve |

Tried and left out: `ONE_GAME` 5 or lower (loses c54, c117); a lift for a lead receiver whose top teammate leaves (Darnell Mooney after Allen Robinson, March 2022: +30% at most; loses 4 and is mostly undone when Byron Pringle signs).

### The price review, sixteenth round (2026-12-27): proven tight ends

158 of 182, nothing lost. Oliver on George Kittle in November 2022: 29 is not old for a tight end, and his record beats T.J. Hockenson's even in a down year.

| Problem | Fix |
|---|---|
| The tight end scoring line swung him on single games: $1,014 to $1,865 on October 25, $1,668 to $750 on November 15, 2022, below Hockenson ($1,066) | `TE_LINE_LAST`, `TE_LINE_HALF`: for a top-6 tight end with 14 points a game in both of the last two seasons, last season's expected points count as six more games and the line is less than half as steep. $1,459 to $1,807, then $1,762 to $1,249 |

About six tight ends move (Kittle, Hockenson 2024-25, Zach Ertz 2020-21, Mark Andrews 2024). Tried and left out: the same for anyone with 10 points a game last season (Austin Hooper 2020 to $500; loses 16b, 29b, c7, c31, c100).

### The price review, seventeenth round (2026-12-27): repairs to the one-game limit, backs who split the work

158 of 182, nothing lost.

| Problem | Fix |
|---|---|
| `ONE_GAME` delayed some jumps instead of smoothing them: James Conner $137 to $870 on November 17, 2021, Travis Kelce $802 to $1,282 after 2.8 points in November 2024 | A game that lowers a player lets nothing more in, a held rise never takes him under his price before the game, a later tag does not release it, and it is in after two weeks, not four |
| Jaylen Warren $56 after his 15.4-point game of November 21, 2024 (Oliver's call: over $75) | `SHARE_BACK`: a proven back to age 26.5 with 39% of the snaps and 8 points a game is pulled most of the way to $95. $86 to $90, and $80 after the next game |
| Leonard Fournette kept the lift for holding his job on 13% of the snaps in September 2020 | `RB_HOLD_SNAP`: it needs 20-40% of the snaps. $492 on September 21, not $874 |
| Cam Newton $71 to $772 on January 5, 2021, on a backup's one-year deal | `QB_STOPGAP`: a limit falling from $420 to $200 over the season. $200 all January |

Tried and left out: Newton at Oliver's $50-120 all January (loses c32 by .0001, through his own two pickups: 2020-09-09 and 2020-12-06, AceMatthew); no ending-deal cut for restricted free agents (undrafted, third season: loses 24e through
Gus Edwards 2020, and c44 through Jeff Wilson 2021).

### The price review, eighteenth round (2026-12-27): jumps with no news

158 of 182, nothing lost. Oliver: "start working on these no news jumps". Counted on every player worth $100+ and every pair of days with no game, injury, signing, trade or chart change: before, 27 days since 2020 had 20 or more
players moving over 10% at once.

| Problem | Fix |
|---|---|
| Late January, 20 weeks after kickoff: Davante Adams 2024 $1,553 to $347 overnight, Brock Purdy $691 to $1,487, Drake Maye 2026 $2,296 to $3,370 | `ROLL_END`: the finished price is blended over 75 days, not only the one before the later stages. From $100, in full at $250; not rookies |
| The day after the league draft: about 75 of 126 players up 10% or more (Amari Cooper 2023 $174 to $317) | `DRAFT_EASE` (faab_features): the cut comes off over ten days, quickest at first |
| Three days before kickoff: about 40 players, tight ends down 20% and backs 15% | `OFF_LEAD`: over the six days before that |
| Ronald Jones $826 on August 31, 2021, on two big games ten months before | `SPIKE_SHARE`: the big-weeks lift fades from February to June for a back who shares his job. $385 |
| Nyheim Miller-Hines $175 to $254 while unsigned in 2021 (Oliver's call: at most $150) | `RB_SPIKY`: $132 to $144 |
| Devin Singletary lifted in October 2024 after Tyrone Tracy Jr. took his job | `SHARE_BACK` needs his touches to have held up in his last game |

Tried and left out: starting the draft ramp before the draft (loses 8 to 16 targets) or over 14 to 30 days (c117, then 4 and c39); the January blend for rookies (c54), for prices under $100 (c32), over 60 days (c117). Still open: the day after
kickoff through 2024, when depth charts appear in our data; rookies and players under $100 in late January.

### The price review, nineteenth round (2026-12-27): injured reserve is not good news

158 of 182, nothing lost.

| Problem | Fix |
|---|---|
| Prices jumped up the day a player went on injured reserve, because the cut for being Out is deeper: Kyler Murray $900 to $1,430 (November 2025), Jaxson Dart $581 to $1,066 (October 2026), Brandon Aiyuk $151 to $302 | `IR_ENTRY`: the rise is let in over 90 days, or up to 90% of his price before the injury when it is new. $900, $628, $160 |
| Receiver rules "in the offseason" started overnight on June 1 (Jamison Crowder 2021 $93 to $135, Hunter Renfrow 2022 $265 to $173) | `season_off`: in over the 30 days around June 1, out over the week before kickoff |

Round 18's `SPIKE_SHARE` had taken Tony Pollard from $1,000 to $957 in August 2023, so Steve lost that trade by $164, under the $200 Oliver called (TRADE_CALLS: not part of the scoreboard, only a test). It now needs a back under 51.5% of the snaps, not 53%: $208.

Tried and left out: no way back to the price before a new injury (loses c44 on one trade, Joe Burrow, picked up September 28, 2022); a wider `DRAFT_COMP_BAND` (130 to 235 loses c31 and a vote call on Michael Pittman Jr.; an upper end at $1,200 loses c73,
c100, c117). Of the 661 moves over 25% with no recorded news left after the eighteenth round, most are the morning after a game, which our data counts two days later.

### The price review, twentieth round (2026-12-27): no news, no jump

158 of 182, nothing lost, both trade calls pass. Oliver: "Make sure it's a low % ability to move without news until the next news, so in a full week without news, it's not changing 1.5-6% every day."

| Problem | Fix |
|---|---|
| In-season prices still moved with nothing behind it (Joshua Palmer down every day in Christmas week 2022, players around the byes) | `CALM_TOTAL`: from the first game to the end of the season a price stays within 3% of where the last news left it, however many days pass. News is a game, an injury tag, a chart place, a team, a contract, a suspension, a drafted rival, or a teammate leaving, arriving or hurt; it has four days to work through. In full from $90, none under $30 |
| The rules for a new season all arrive on kickoff night. Through 2024 the first depth charts do too, and about half of the players over $100 moved 10% or more that night | `CALM_KICK`: within 14% in all until his own team has played |
| David Montgomery $70 through August 2024, $450 the day the first chart came out | `RB_LEAD2` counts a proven lead back as listed until there is a chart |
| Chris Godwin Jr. $12 in September 2025, on a new three-year deal, because Tampa Bay drafted Emeka Egbuka | `DRAFT_COMP_PAID`: the drafted-rival cut is up to 40% smaller for a veteran on 6% of the cap a year with two more seasons to run |
| Nyheim Miller-Hines up to $154 while unsigned (Oliver's call: at most $150) | `RB_SPIKY` $130 to $125: $151 on February 1, $146 or less from February 11 |
| Kenny Gainwell $185 in December 2025 (Oliver: "around $100, and that is a peak") | `SPIKE_SECOND`: a second back past his third season loses 90% of the big-weeks lift. $138 at his peak |
| Jakobi Meyers $353 in October 2023 (Oliver: never worth more than two 3rds) | `WR_UDFA` $250 to $200 |

Tried and left out: a limit per day (it adds up over a quiet week); the limit all year (loses 17, 33, c32, c42, c46, c54, c73, c117: summer news such as a camp job is not in our inputs); 3% at kickoff too (c46); 2% in season or two days for the
news to work through (Michael Penix Jr.'s and Bo Nix's calls); `WR_UDFA` $170 (the vote call on Jalen Coker); `DRAFT_COMP_PAID` 0.6 (c100, by 0.00005). Still open: prices before kickoff do not know who won the job through 2024, so his team's first game
now carries the correction; the offseason still moves week by week without news.

### The price review, twenty-first round (2026-12-27): kickoff week and late January

158 of 182, nothing lost, both trade calls pass.

| Problem | Fix |
|---|---|
| Through 2024 our depth charts are blank until kickoff, and the August cut for men who are not starters read a blank as "not a starter": about 45 of 125 players over $100 moved 10% or more on kickoff night | `CHART_BLANK`: a blank reads last season's snaps (`BLANK_SNAPS`: a starter at 85%, not one at 50%). About 25 a year now, as many as a chart really tells. Not for quarterbacks (c31, Daniel Jones August 27, 2021) nor in 2020 (c44, c46) |
| `CALM_TOTAL` let go the night the season's numbers roll over, and held prices caught up at once (Darnell Mooney January 26 to 27, 2022, $526 to $644) | `CALM_OUT`: the limit widens by 1% a day after the season. Moves over 10% that night: 22, 14, 9, 13, 14, 11 players a year to 10, 6, 5, 8, 8, 7 |

Tried and left out: dating the first chart from the Monday to the day before kickoff (it moves the step to that day; and the file holds the game-day chart, so Justin Fields would be listed first before Russell Wilson was hurt); a starter at 60% of the
snaps (puts Trey McBride at $284 in late August 2024, Oliver: leave him at $228; $259 now); the slow release for rookies (c54) and under $100 (c32).

### The price review, twenty-second round (2026-12-27): the new star beside him

158 of 182, nothing lost, both trade calls pass.

| Problem | Fix |
|---|---|
| Hunter Renfrow $242 to $449 in the nine days before kickoff 2022 with no news (Oliver: $250 to $350). The cut for a receiver whose team added a star (Davante Adams) ended just before kickoff | `CROWD_GAMES`: it ends over the team's first four games, and at once for a man who still scores as he did (`CROWD_FORM`). He opens the season at about $250. Also Nico Collins 2024, Chris Olave 2026, DJ Moore 2020 and 2024 |

Checked and left: the jumps still on the review thread's list are mostly news its check cannot see (a depth chart change, a roster cut, Ezekiel Elliott joining Rhamondre Stevenson in August 2023) or the league's own rookie draft, after which half of the summer cut lifts
(Oliver 2026-11-10; Russell Gage and Jakobi Meyers late August 2022, Courtland Sutton July 2026). Tried and left out: the lead-back floor `RB_LEAD2` built up from July instead of mid-August (D'Andre Swift 2026 $216 to $450 in two weeks): loses c128 through one
row, Javonte Williams, the 1.05 of 2021, five years on ($294 to $379).

### The price review, twenty-third round (2026-12-27): one missed game

158 of 182, nothing lost, both trade calls pass.

| Problem | Fix |
|---|---|
| 72 of 309 players worth $250 or more lost over 40% overnight when ruled out for the first time in a season's stretch (Leonard Fournette October 6, 2020, $948 to $534, Oliver: "suspect"; Garrett Wilson November 2026, $792 to $357, $621 a week later) | `OUT_FALL`: at most 40% off, fading over eight more missed games (`OUT_GAMES`). Injured reserve keeps its own rules |
| Some fell further the week they came back (Kenyan Drake 2020, $336 to $161) | `OUT_BACK`: the limit fades over three games after the return |
| 18 players who are not quarterbacks rose for missing a game (Travis Etienne Jr. October 2024, James Cook III October 2024 $609 to $764) | `OUT_RISE`: no rise while out |

Tried and left out: at most 35% off (34c, by two split votes); no rise for quarterbacks either (Baker Mayfield's call), so Justin Fields still rises while out in November 2022 and October 2024.

### The price review, twenty-fourth round (2026-12-27): March

158 of 182, nothing lost, both trade calls pass. Every year 23 to 37 of about 150 players over $40 moved more than 15% in one week of late March, most of them down.

| Problem | Fix |
|---|---|
| An extension was counted from the day it was signed, not from the end of the deal it extends, so veterans entered their "final year" too early each March (Cooper Kupp, signed through 2026, and George Kittle, through 2025, both in March 2024; Derrick Henry 2026) | New input `e_x_deal_left`: the true end (`_deal_ends` in faab_features). Used by `contract_old`, `contract_boom`, `RENTAL`, `RB_RENT` and `RB_REPLACED` |
| With no cut at all A.J. Brown (1 call) and Derrick Henry (2) fail | `CONTRACT_SOFT`: once the years counted from the signing are gone, an aging player takes 80% of the final-year cut. The guarantees are mostly gone by then and his team can walk away |
| `CALM_OUT` stopped on March 20 and a price still held fell at once (Rachaad White 2024, $796 to $535 in a week) | `CALM_OUT_END`: it runs to mid-July, at 1.5% a day instead of 1%. Drops over 15% in that week of 2021, 2024 and 2026: 29, 29 and 28 players to 17, 12 and 16 |

Tried and left out: the true contract years for quarterbacks' rules too (24f, 29b and c31: `QB_PAID` holds up more of them, among them four Jared Goff drops over $200); a smaller `CONTRACT_SOFT` of 0.7, 0.6 or 0.4 (A.J. Brown's call); 1% or 1.2% a day (c100 by
.00004, through one trade: George Kittle on April 30, 2024).

### The price review, twenty-fifth round (2026-12-27): veterans without a job

158 of 182, nothing lost, both trade calls pass.

| Problem | Fix |
|---|---|
| Round 24's longer `CALM_OUT` also held up men who were cut or unsigned: Joe Mixon $39 on April 14, 2026 (Oliver's call: $10 to $25), Dalvin Cook $468 on July 11, 2023 (Oliver: $225 to $350) | `CALM_JOBLESS`: the limit on falls is let go over a player's first 14 days without a team ($16 and $269). Only those two and Ezekiel Elliott in 2023 move by more than $15 |
| The Joe Mixon call broke on the published prices while the score said every call passes: calls are scored on the inputs, about one row a month per player | A test reads every dated call on the daily history as well. All 97 pass |

Known and left: team changes come from a weekly archive, so a release can count up to about a week late (Dalvin Cook, cut in early June 2023, counts from June 16).

### The price review, twenty-sixth round (2026-12-28): moves against the game, small deals, big deals

158 of 182, nothing lost, both trade calls pass. A scan of 5,932 clearly good or bad games since 2020 (players at $60 or more): 182 still moved the price the wrong way by more than 3% within three days, about 112 now.

| Problem | Fix |
|---|---|
| The guard skipped a player's second game when he had no season before (Jayden Daniels 2024, Mac Jones 2021, TreVeyon Henderson 2025 all rose after a bad one), and read a missing scoring average as zero (Deebo Samuel Sr. September 2021, $299 to $1,001 after 10 points) | `GAME_FIRST` |
| It watched only the two mornings after a game (Cooper Kupp January 2025, $99 to $184 after 3.9 points; Javonte Williams September 2025, $1,621 to $365 after 25) | `GAME_REST`: until his next game; with none, let go over 7 to 21 days |
| Any chart change let any move through (Marvin Harrison Jr. January 1, 2026: scoreless, demoted, $1,228 to $1,525) | `GAME_NEWS`: a promotion explains only a rise, a demotion only a fall |
| A star back's floor after a lost year ended by his third game, the docks for that year only by his fifth (Christian McCaffrey September 2022, $609 without the guard's old error) | `RB_STAR_HOLD` |
| The lift for a back who won the job stopped overnight after two games | `WON_JOB_G` |
| Older backs on small deals paid for the deal twice (Ezekiel Elliott September 1, 2023, $41; Oliver: $75 to $110), and so did one hired into an open job (Zack Moss May 14, 2024, $55; Oliver: $100 to $125) | `RB_CHEAP_ONCE`: $99 and about $109 |
| Sam Darnold over J.J. McCarthy in December 2024 (call: under him through McCarthy's rookie year; "like a lucky spot starter") | `QB_NOW_SPOT`, `QB_LOST_HOLD`, `BELOW_CALLS` (tested on the daily prices) |
| Alec Pierce fell from $276 to $122 after four years and $114 million in March 2026 (calls: around the 2.01, down to about $350, until he was hurt in week 2; around the 2.06 after) | `WR_PAID`, `WR_PAID_HURT` |

Tried and left out: easing the cap on a passer who has hardly played over three or more games instead of two (Fernando Mendoza's call); a gentler start of the yards-per-carry cut (c65 or c117), so Ezekiel Elliott still falls from $748 to $508 on January 3, 2023;
the guard in full from $80 instead of $150 (c31); `GAME_REST` of 14 to 42 or 10 to 28 days (c54 through one row, Anthony Richardson Sr.'s 2023); a second, lower `WR_PAID` of $275 from 8% of the cap (c100 by .000003, Christian Kirk 2022).

`OUT_FALL` went from 40% to 42%: Alec Pierce's price today counts in the May 13, 2024 trade and tipped c100 by .000003.

### The price review, twenty-seventh round (2026-12-28): the first week of prices, September 2020

| Problem | Fix |
|---|---|
| 82 of the 174 players over $20 moved more than 20% overnight on September 9 to 10, 2020 (0 to 2 on kickoff day in 2021 to 2023). The base was pulled to each player's 2020 startup draft price the morning after, then let go over two weeks: Adam Thielen $108, $744, $363, $195; Kenyan Drake $531, $1,882, $788 | `STARTUP_DAY` in `faab_base.py`: those prices no longer pull a value. They stay known, because the floors under young players read them |
| Half of the summer cut lifted the same night, because our own draft was done | `CALM_START`: the first priced day is no news, so prices stay within 3% of it until the first game |
| Gus Edwards $41 to $60 (call: under $10 that September) had 2.4 times his price from the lift for young players | `THIRD_LATE`: gone for a third-year back who went late or undrafted and has only been a spare |

Overnight moves over 20% on September 10 and 11, 2020: none. On September 15, after the first games, 115 players move over 20% (75 to 90 in other years), because the summer cut lifts then.

Tried and left out: `THIRD_LATE` from round four on (Will Shipley over Tank Bigsby, a soft call), or for backs who hardly played the year before (26 by one row, Eno Benjamin 2022); the startup prices gone altogether, floors included (same score, but Dalvin Cook and Saquon Barkley lose a tenth or more for two years).

### The price review, twenty-eighth round (2026-12-28): one big game early in a season

| Problem | Fix |
|---|---|
| Since 2020 one game raised a price by 80% or more, to over $120, 116 times, and most of it was gone within two weeks (DJ Moore October 5, 2021 $1,594, $2,886, $2,054). `ONE_GAME` only starts late in a season | `ONE_GAME_KNOWN`: a player with last season behind him, in the same role, counts as 12 games known from his second game on (a rise of 50% at most, the rest over 14 days or with his next games). In full from $300, none at $150, and never under his own price of the last four weeks |
| Alec Pierce sat at exactly $480 all summer, then slid from $154 to $130 on injured reserve because he turned 26 and a half in November | `WR_PAID_SOFT`: 12% of what the floor adds is left out, so he follows his own price; his age is read on September 1 |
| Todd Gurley September 11, 2020 went from $578 to $1,122 in round 27 (Oliver: $450 to $650) | `RB_LET_GO_PRE`: the cap on a back his team let go starts at about half and rises as he shows something over five games; one big first game no longer lifts it (Joe Mixon September 10, 2024) |

Tried and left out: the same limit for cheap players (c117: Courtland Sutton 2022, William Fuller 2020 and Kyren Williams 2023 really broke out on one game); a limit on how fast a price falls on injured reserve, six ways (c44, c46, Terry McLaurin and Jalen McMillan's
votes), because it only moves the fall to February. Known and left: Jared Goff November 11, 2020 is $1,743 since round 27 ($1,399 before, which Oliver called fine); Oliver asked that no rule be based on him.

### The price review, twenty-ninth round (2026-12-28): one big game by a journeyman quarterback

| Problem | Fix |
|---|---|
| Taylor Heinicke went from $35 to $196 and back to $76 within eight days of one 27.9-point game in October 2021. The limit from round 28 starts at $150 and needs last season's snaps, which a career backup does not have | `ONE_GAME_QB`: a quarterback with four years in the league (none of it at two) counts as 12 games known whatever last season was, from $35 up. The rest of a rise still comes in over 14 days or with his next games |

It only lowers prices, for about two weeks each time, for 14 quarterbacks since 2020: Marcus Mariota September 30, 2025 $276 to $63, Jared Goff October 4, 2022 $466 to $181, Cam Newton September 22, 2020 $1,168 to $748.
The cost is a real breakout seen later: Baker Mayfield October 8, 2024 $670 to $320, then $1,464 by October 22; Geno Smith October 11, 2022 $287 to $98, then $290 by November 1.

Tried and left out: from the second year on (Tua Tagovailoa 2022 and Jordan Love 2023, who were still showing what they were). Same score. Heinicke's $67 on October 26, 2021 is unchanged: it follows his season average ($84 before the rules).

### The price review, thirtieth round (2026-12-28): one bad game

| Problem | Fix |
|---|---|
| Since 2020 one game took more than half off the price of a healthy player worth $150 or more 170 times, and 33 of those were back above 60% of it two weeks later. The base is a steep curve, so a small step in an average falls down it: Tank Dell went from $900 to $14 on October 3 to 4, 2023 after one bad game | `GAME_FALL`: from a player's second game on, one game takes at most 40% off on the day; the rest comes in over 10 days or with his next games. In full from $300, none at $150. A tag, a new team or a move on the depth chart counts at once |

Falls of more than half: 170 to 82. What is left is mostly first games, depth chart moves, older passers and prices near $150. Good games followed by a lower price: 81 before, 82 after.
Examples: Marquise Brown December 14, 2021 $953 to $572 (was $220), Aaron Jones Sr. November 21, 2023 $668 to $401 (was $200), Antonio Gibson December 8, 2020 $900 (was $760; Oliver: about $900).

It does not hold older passers (none of it from age 33): Ryan Tannehill was dropped five days after a bad game in December 2021. First games are left out for the same reason (Austin Hooper, September 2020). With both held, 29b goes from 22 to 24.

Slightly worse: Jameis Winston November 19, 2020 $73 to $115 (Oliver: fine at $73), Cam Newton December 26, 2020 $160 to $182 (Oliver: $50 to $120).
Only what the game itself took off is held. A first version held the price at a level, so it also kept up a player who fell for another reason (Henry Ruggs, released on November 2, 2021) and moved three times as many days; its branch rebuild failed two tests and was not merged.

### The price review, thirty-first round (2026-12-28): quiet weeks, poor first games, proven backups

| Problem | Fix |
|---|---|
| Round 30 let the rest of a fall in a bit every night: 126 more overnight falls of 5% or more with no game behind them, on 1,026. It also left Jameson Williams (January 14, 2023), Cam Newton (December 26, 2020) and Jameis Winston (November 19, 2020) further from Oliver's prices | `GAME_FALL_GOOD`, `GAME_FALL_WAIT`: the rest comes in with his next game, up to 40% again, unless he plays well in it. `GAME_FALL_QB_V`: passers from $250 to $400 up, and not a backup who came in. 18 more falls instead of 126; the three prices are back at $390, $160 and $73 |
| The summer cuts end with a player's first game, however he played: 60 poor first games since 2020 raised a price by 15% or more (James Cook III September 13, 2022, $322 to $750 after a fumble and -1.8 points) | `DEBUT`: after a first game of 3 points or fewer (none of it at 6) he keeps his price; the rise comes in over three weeks or with a better game. 60 to 22 |
| Alexander Mattison, November 24, 2021, $16 (Oliver: too low): a backup with 23.1 and 26.3 points in his two starts counted as a barely used bench player | `HANDCUFF`: a healthy second back, to age 26.5, with two big games this season is pulled 80% of the way up to $110. $75 now. Also Tank Bigsby 2024, D'Ernest Johnson 2021 and Tyjae Spears 2024 |

Good games followed by a lower price: 82 to 77. Tried and left out: the rest of a fall over 28 days (Jameson Williams $555) or 40 and 56 (c54); the limit for cheap passers (26 and c31, both through Gardner Minshew II in November 2020).

Known and left: Bucky Irving 2024 and Kaelon Black 2026, one day each before kickoff (the cut for a rookie nobody drafted ends a day before his base falls); Emari Demercado December 7 to 8, 2023 ($163 to $6 when the depth chart no longer counts him as having passed the backup).

### The price review, thirty-second round (2026-12-28): two overnight cliffs with no news

| Problem | Fix |
|---|---|
| Calvin Ridley, banned for the 2022 season with a year left on his Atlanta deal, counted as unsigned and as a player with no NFL team: $825 on September 13, about $6 in October, $1,044 on the day he was traded | `BANNED_SIGNED`: a suspended player has a team. $966 to $1,414 through October |
| Javonte Williams, September 17 to 19, 2025, $1,286 to $590 with no news: the lift for a back who won the job from a rookie ended between a base of $82 and $100, and his base rose through it | `WON_JOB_V`: it ends between $75 and $250. $1,190 the next day. Also James Cook III and Jordan Mason, late September 2024 |

Tried and left out: the credit for a rookie nobody drafted over a week after he is picked up (Bucky Irving September 2024, Kaelon Black September 2026; loses ten targets, among them 17, 18 and 21, because their prices on the day of the pickup count there); keeping Emari Demercado's floor after the beaten teammate is cut (December 8, 2023; c32 by .0004).

### The price review, thirty-third round (2026-12-28): the end of the season for a proven backup

`HANDCUFF` (round 31) ended in one night in late January, when the season's games become last season's: Zack Moss January 25, 2024 $104 to $56, Darrel Williams January 27, 2022 $57 to $16. `HANDCUFF_DAYS`: it now fades from day 110 to day 137 after kickoff (late December to late January), because his worth is the weeks the starter could still miss. From day 95 it costs 26 by one row. Still there from before: Zack Moss $78 to $54 that night, and Darrel Williams $17 to $48 on February 5, 2022, when he drops off the depth chart.

### The price review, thirty-fourth round (2026-12-28): what was still open

(Oliver: "Any open fixes? If so, work on them until everything so far is addressed.") Prices are the ones around the review date, before and after.

| Problem | Fix |
|---|---|
| Receivers past their best years kept the price of those years: Chris Godwin Jr. September 17, 2023, A.J. Brown December 3, 2025, DeAndre Hopkins December 6, 2021, Keenan Allen November 6, 2020 | `PAST_WR`: a ceiling by points a game from age 26.5 on, only while he scores less than the year before or as games pile up, not for the best (over $2,600). $1,518 to about $1,140, $1,711 to $1,270, $1,468 to $1,360, $1,950 to $1,800 |
| Receivers whose season was made by injuries or touchdowns: Christian Kirk November 2022, Joshua Palmer December 2022, Quentin Johnston spring 2026 | `LATE_WR`, `FILL_WR`, `TD_WR`: $996 to $794, $277 to $214, $403 to $324 |
| Young receivers too low: Tee Higgins October 28, 2020, Luther Burden III spring 2026, Darnell Mooney after Allen Robinson left (March 17, 2022) | `ROOK_LEAD_WR`, `SOPH_WR`, `ALONE_WR`: $250 to $450, $450 to $550, and Mooney now rises to about $480 instead of falling to $205 |
| A.J. Brown, November 5, 2022, $1,689: cut for playing next to a star, though he was the better one | `PAIR_BEST`: $2,065 (Oliver $2,034) |
| Khalil Herbert October 7, 2022, a stand-in while David Montgomery was hurt | `FILL_RB`: $352 to $292 |
| Daniel Jones, September 9, 2020, $675 | `QB_BAD_TEAM`: $493 |
| Shedeur Sanders, November 6 to 8, 2026, $9 (a call: $55 or more): named the starter, but Deshaun Watson's concussion is missing from the injury data | `NAMED_QB` and a dated list with sources, `data/faab_value/named_starters.csv` (input `e_x_named_start`): $60. Add a passer there only when the injury list misses the one ahead of him |
| Prices that moved with no news: Justin Fields September 27, 2024 (chart behind the games), Tyler Allgeier October 29, 2022 (the hurt starter leaves the chart), Zack Moss January 25, 2024 (the season rolls over), Bucky Irving September 3, 2024 and Kaelon Black September 8, 2026 (one day before kickoff) | `STARTED2` ($1,574 stays), `IR_LEAD_KEPT` ($138 to $185), `RENTAL_ROLL`, `PICKED_UP` (at most $50) |

Tried and left out: `PAST_WR` at 0.7 and 0.8 (c39, c3); an earlier end for the stand-in backs' limit, which would stop Darrel Williams's rise on February 5, 2022 (26 and c32); carrying the last chart into February (c54); a smaller
big-game lift for a back whose snaps fall (Devin Singletary October 5, 2021, $266, Oliver $150 to $200: it also cuts Isiah Pacheco by 40%, Rhamondre Stevenson and Javonte Williams, and fails Bucky Irving's call).
Still open: Emari Demercado December 8, 2023 (c32 by .0004), Tank Dell September 26, 2023 (his base jumps on his third game).

### The price review, thirty-fifth round (2026-12-28): "never worth more than two 3rds"

| Problem | Fix |
|---|---|
| Jakobi Meyers $227 on December 6, 2022 and $298 on October 18, 2023 (Oliver: two 3rds, about $110 to $190) | `UDFA_LATE`: $174 and $227 |
| Curtis Samuel $428 on February 12, 2021 (Oliver: a couple of 3rds) | `NO15_NEVER`: $336. Also Christian Kirk in 2021 ($471 to $376, nearer his call) |

Tried and left out: a lower `WR_UDFA` ($140 or $165) or `NO15_NEVER` for younger receivers (both fail the votes' call on Jalen Coker, about $367), `WR_NO15` at $330 for everyone (c46, c65, c100, Terry McLaurin's call).

### The price review, thirty-sixth round (2026-12-28): the prices rounds 34 and 35 had not tried

| Problem | Fix |
|---|---|
| Austin Ekeler, October 5, 2020, $2,270 and then $1,362 the next day (Oliver: about $1,750 through the injury) | `LEFT_RB`, `LEFT_STAR`: $1,747 both days and on injured reserve, easing to about $1,300 by late November. Twelve of the sixteen backs worth $1,000 or more who left a game early since 2020 were out within two weeks |
| Amon-Ra St. Brown, October 25, 2022, $1,356 after leaving a game hurt (Oliver $1,500 to $1,900) | `LEFT_FALL`: $1,519 |
| Nico Collins, October 8, 2024, $1,601 (Oliver $1,700 to $2,000) | `TWO_YEARS`: $1,736 |
| Tank Dell, September 26, 2023, $51 to $898 on one big game | `ROOK_BURST`: at most $550 |
| Jamison Crowder, January 20, 2021, $150 (Oliver $90 to $130) | `WR_PLAIN_KEEP`: $135 |
| Devin Singletary behind James Cook III, $171 in November 2022 and $193 in January 2023 (Oliver about $137) | `REPLACED_PLAIN`: about $140 |
| Darnell Mooney climbed from $341 to $626 in January and February 2022 with no game | `ONE_GAME_LAST`: he stops near $490 |

Tried and left out: `RB_REPLACED` lower for every back ($90 or $115: c39, .2467 and .2469 of .2484); `PAST_WR` at 0.7 for A.J. Brown, December 2025 ($1,266 to $1,218: c39 by .0002). Cam Newton, December 2020, stays at $170 (round 17: Oliver's
price loses c32 by .0001, through his own two pickups).

### The price review, thirty-seventh round (2026-12-29): rule-level problems left

Oliver: "Any content-based rather than card-based fixes left?" The calendar scan of December 26 was run again on the prices of round 36. The steps on October 1, January 1, the day after kickoff and the week
after it are gone (median move under 1% for receivers and backs, base flat). What was left:

| Problem | Fix |
|---|---|
| Tight ends fell 11 to 18% in the last week before every kickoff from 2022 on: the relief from the August cut ended with the offseason | `TE_FLAT_DAYS`: it goes out over 60 days instead. That week now takes 0 to 15%, a few points less each year (Brock Bowers 2026: $2,275 in July, $1,934 on September 1, $2,022 after the first game; it was $2,287, $1,898, $2,022) |
| 215 stretches of 30 days or more on one exact price | `STUCK`: a quarter of what his games do to his own numbers comes through, 12% at most (Terry McLaurin autumn 2024: $360 every day, now $350 to $419 with his games) |
| 108 of about 5,950 clearly good or bad games moved a price the wrong way | `GAME_LOW`: the guard against falls is in full from $110 instead of $150: 94 left. Most of them are players whose last season says the game was not a good one for them (Justin Herbert November 17, 2026) |
| A bad start could still raise a price as the summer cut ended | `SUMMER_SLOW` .25, from .5: the cut ends up to four times as slowly (Dak Prescott autumn 2022 $781 to $684). About a quarter of the bad starters still rise: this changes how much, not how many |

Left out: quarterbacks fall 28% between April 20 and June 1 on a flat base (`QB:winter`; .27 instead of .3 already loses 26, by one swap) and rise 7 to 11% in the week before kickoff (`QB:off` over 45 days
loses c31, c48 and c128; without it c31, c48, c65 and c128). Keeping 35% of the tight ends' relief until the first game lost c46
by .0001 in the rebuild (Mark Andrews, 2020 startup draft), and ending `TE:off` over 25 or 45 days loses 4, c48 and c50. 158 of 182, all calls, both trade calls ($208, $477).

### The price review, thirty-eighth round (2026-12-29): the quarterbacks' winter lift

Oliver, offered a cut by a third at no cost or all of it for one target: "Remove it fully". `QB:winter` 0.3 to 0: the fall from April 20 to June 1 goes from about 28% to 7%, on a flat base. Quarterbacks are cheaper from
January to April (Jordan Love January 2, 2026 $824 to $704; Oliver had said $850 to $1,100). Alone
that loses c100 (.7141, target .7155) through one trade, December 16, 2020: LWebs53 sent T.J. Hockenson to stevenb123 for Kenyan Drake, Cole Kmet and the 2021 2.01, Justin Fields, who two years later came out $19 short of
T.J. Hockenson. Oliver: "Win back the targets".

`SOPH_PROVEN`: every quarterback in his second year is cut 26% (`QB:soph`), because one season says little about who keeps the job. A first-round pick who scores like a top starter (16 to 20 points a game over 6 to 11
games) now gets half of that cut back: Justin Fields December 2022 $1,022 to $1,187, Justin Herbert December 2021 $1,531 to $1,778, Kyler Murray autumn 2020 $1,865 to $2,107, Drake Maye autumn 2025 $1,386 to $1,609.
c100 is .7165, more room than before. 158 of 182, all calls, both trade calls ($208, $477).

### The price review, thirty-ninth round (2026-12-29): cheap players from the Super Bowl to the draft

Three held quarterback cards still moved with nobody playing (Mitchell Trubisky January 28, 2021 $27 to $15; Matthew Stafford February 21, 2023 $60 to $89, then $69; Carson Wentz spring 2023 $24 to $55 to $23).
The late-winter limit of `calm` (3%, plus 1.5% a day) began at $100 and was full only at $250, so it never held them.
- `CALM_OUT_V` (100, 250) to (10, 30): it now holds nearly everyone. An earlier test of this for prices under $100 lost c32; it no longer does (.5813, target .5805).
- `CALM_TAG`: the injury tags stop for everyone in mid February. A tag that goes away in February is not news.
- `CALM_TICK`: a year coming off a contract in February or March, with years left, is not news. Losing the contract is.

Nights from late January to April 20 with a move of 25% up or 20% down and no change of tag, team, contract or chart, for players worth $20 or more: 284 to 181 since 2020. Most of the rest are the first weeks of free
agency. Rookies are still left out (c54): Kenny Gainwell January 29, 2022, $115 to $17 and back, when his team's lead back is marked out for a few days. 1% a day also scores the same and leaves 198 such nights.
158 of 182, all calls, both trade calls ($208, $477).

### The price review, fortieth round (2026-12-29): no climb without a team

`CALM_JOBLESS_UP`: after round 39 Carson Wentz still climbed 1.5% a day while nobody signed him ($26 to $45, March 7 to April 11, 2023). The days without a team no longer widen the late-winter limit on rises; falls
were already let go (`CALM_JOBLESS`). It moves six players worth $10 or more by over 5%: Carson Wentz, Zach Ertz and David Njoku (April 2026), Nick Mullens (April 2021), Leonard Fournette (June 2023, $84 to $75),
Brian Robinson Jr. 158 of 182, all calls, both trade calls.

### The price review, forty-first round (2026-12-30): one weak month, one cut

Chase Claypool was $11 on October 4, 2022, on the field for 88% of the snaps (Oliver: "Look into that $11"). The scoring rules had him at $81; four later stages (`COLD_STARTER`, `READY`, `LAST_GAME`, `FRINGE_FORM`)
each cut him again for the same weak weeks.
- `ONE_CUT`: a healthy receiver who plays every down (75% of the snaps over three games, none of it at 65%) keeps only the deepest of the four. To age 28 (none at 31), for a price of $80 after the scoring rules (none
  at $40: without that line 24d, 26, c32 and c39 go).
- `GAME_FALL_WR`: for the same receivers the limit on one bad game (40%) counts from $50, in full from $100, not $150 and $300. Chase Claypool October 4, 2022: $11 to $59.
- 135 player-seasons move by $5 or more, 128 of them up: Courtland Sutton November 1, 2022 $68 to $142, Jonathan Mingo November 25, 2023 $58 to $131, Tutu Atwell October 17, 2023 $11 to $58. Romeo Doubs
  now goes $164 to $202 after his 16 points of October 30, 2022 (it was $138 to $275).
- `BACK_SIGNED`: the preseason minimums for backs need a team. The contract table still listed James Robinson's deal after the Giants waived him, so he went from $5 to a flat $40 (September 4 to 25, 2023). Now $5 to $6.

Nothing lost against main on the same day's data. All calls and both trade calls ($208, $477) hold.

Main itself went from 158 to 152 with the data refresh of December 29, before this change (the same prices, scored again on the new files): lost c44, c65, c101, c103, c105, c117 and c124, gained c111. The players'
outcomes moved with week 16, and pickups from December 2021 reached five years (c124). To compare a variant, score it on the side files of the latest main build (LOTG_outputs), as the rebuild does: old ones hide this.
(Corrected in round 43: c101, c103 and c105 do depend on our prices, through how a trade's wins are shared out down its line, but the scoreboard reads them from the last main build, so a change
shows up there only after the next one. c117 is computed afresh.) On the new data KTC itself scores .5933, .3228, .3357 and 131.6 there; ours .5952, .3116, .3251 and 129.6.

### The price review, forty-second round (2026-12-30): the veteran minimum for old third-stringers

`FRINGE_OLD`, `FRINGE_DEEP`: `fringe_floor` keeps a veteran at up to $9 for what he scored a year or two ago. That part now goes between ages 26 and 30 for a player third in line or lower (in full from fourth;
quarterbacks left out). It wins back c124 (.3423, target .3422: little room), brings c65 to .9455 (target .9456) and c44 to -.0710 (target -.0705), and loses nothing: 153 of 182. Ameer Abdullah $5 to about nothing
(autumn 2026), Austin Ekeler January 2026 $10 to $1, Allen Lazard August 2025 $29 to $21.
Left out: any age line lower or steeper, or third place counting in full (metric 26 by one swap, c128); the fade with no look at the chart (26, c27, c32); half the unsigned minimum (c65); $0.50 for an unsigned man who
did not play last season (26; wins c44 but costs c65 and c124).
Two side effects of round 41, found by the price review:
- `GAME_GUARD_WR`: Chase Claypool fell from $74 to $48 after his best game of the fall (10 points, October 11, 2022): with last season in the average it did not count as good. For a receiver who plays every down a game
  above his average of this season is enough, and he is held from $30 (in full from $60), not $50 and $110. He now keeps $74.
- `GAME_FALL_WR` counts for the first bad game only, not for a second in a row: Alec Pierce, October 22, 2024, after 0.0 and 3.5 points, $105 to $90 (Oliver: $40 to $75, not a call; $79 before round 41).

### The price review, forty-third round (2026-12-30): the lost targets, and who is a starter

Oliver: "Keep all unmet, but work on fixes so they can be met again", "back to at least 158". Main was at 153. No target was changed.

Minimums, each with RB_LED_OWN (15%) of the player's own price on top so none is flat:
- `RB_LED` (backs who led their teams last season, January to the third game), `WORK_RB` (a back with 75% of the snaps in season), `WR_LOST` (a young proven receiver after a season lost to injury), `WR_FIRST` (a first-round
  receiver who was good per route), `WR_DEAL` (a receiver of 27 and under on a starter's deal), `YOUNG_QB` / `YOUNG_QB_NEXT` (a young passer who won the job and plays well: Brock Purdy), `QB_HEIR_NEW`.
Limits:
- `HOT_WR` (a veteran receiver's first good season: Zay Jones), `FADED_WR` (a receiver of 28 in a poor season: Jarvis Landry 2020), `OLD_THIRD`, `TE_LIMIT`, `WAIT_BACK` (a backup back in his last year: A.J. Dillon 2023),
  `MOVED_SPARE`, `KEPT_SPARE`, `QB_LET_GO`, `BENCH_QB_SAT` (backup passers), `AWAY` (a player who left his team: Calvin Ridley, November 2021), `ONE_LEAP` (one game multiplies a price by 6.2 at most: Nico Collins, October 3, 2023).
Rules about news:
- `MISSED_RISE`, `MISSED_QB`: no price climbs on games the man himself missed. What is held comes back when he plays.
- A passer who signs elsewhere carries nothing of his old price over (`backup_smooth`): Mitchell Trubisky is under $20 the day he signs with Buffalo.
Eased: `OLD_QB_HOT` (no age cut for a passer of 38 and under in a season like Aaron Rodgers's 2020), `CHEAP_YOUNG` (D'Andre Swift 2024), `NO15_SHARE_G` and `role_up` (Courtland Sutton, September 2022), `NODC_STAR` (Jonathan
Taylor, October 2023).

New calls: Carson Wentz, Mitchell Trubisky, Zay Jones, Brock Purdy (`FLOOR_CALLS`), Jake Browning (`OVER_SELF_CALLS`, read on the daily prices).

What moves the targets:
- c44: Jordan Love's price on July 17, 2023 is worth .003 for every $100 (he returned little): $350 is the most it can be. c117 wants him higher.
- c103 and c105 were lost for a while through Wan'Dale Robinson, April 30, 2024 ($25 to $44 from `WR_FIRST`, pick 43): the pick now ends at 40.
- Metric 26 has one swap of room: Mack Hollins for Robbie Chosen, September 28, 2022. `ONE_LEAP` without `ONE_LEAP_V` (leaps to under $400) loses it; so does `GAME_FALL_V` from $60.

### The price review, forty-fourth round (2026-12-30): limits that phase in

Oliver on Devaughn Vele: limits "should be phased in/out. No sharp cutoffs".
- `GAME_FALL_LOW`, `GAME_FALL_PLAY`: the limit on one bad game (40%) began at $150. For backs and receivers who play it now comes in from $25 to $100: Rashid Shaheed September 19, 2023, $69 to $37 (was $21); Devaughn Vele
  December 3, 2024, $93 to $54 (was $34). Left out: tight ends (one swap, Tyler Higbee for Robert Tonyan, October 15, 2020, loses 26; Dalton Schultz, October 8, 2020, loses c44) and backs who no longer play (Ronald Jones for
  Davis Mills, October 13, 2021, loses 26).
- `GAME_GUARD_PART`: a receiver with half the snaps and a real share of the throws does not fall after a game better than his average (Khalil Shakir, October 13, 2026, $70 to $42 after 11.0 points, now $70).
- `MISSED_NEW`: a man on the physically-unable list who has not played does not climb back to his price before the tag (Jameson Williams, September 13 to 25, 2022, $819 to $982, now $844 to $854).
- `spare_qb(again=True)`: the smoothing stages carried Jake Browning's old price over the day he re-signed as the spare (March 11, 2024, $19 to $65; now $7).
- `BENCH_QB_HOT`: a passer in his first starts who has just scored 25 does not fall because he is listed first (Jake Browning, December 8, 2023, $18 to $11; now $25). For everyone who just played well it loses 24f and c44
  (Jimmy Garoppolo, November 2021; Joshua Dobbs, October 2023).
- `CHEAP_YOUNG` is a little smaller: D'Andre Swift, August 18, 2024 had gone to $611 (Oliver: $450 to $600).
Left out: `WR_DEAL` to age 30.5 (Chris Godwin Jr., April to September 2025, $425 to $61 with no games) loses c117.

Same 156 of 182 locally, nothing lost, all calls hold. Still open: Bryce Young, $1,183 in February 2025 to $289 in July with no news. That one is the base itself, not a rule: his base goes 1,154, 662, 321.

### The price review, forty-fifth round (2026-12-31): playoff games, and paid receivers

- `PLAYOFF_GAMES`: every scoring input stops with the regular season, so a great NFL playoff game moved nothing. Oliver: "Good playoff performances should move guys after fantasy season ends (ex: Loveland last year)". Points over
  his season's average in those games, shared over one game more than he played, now add up to 20%: Colston Loveland, January 11, 2026, $1,175 to $1,410 after 23.7 points. It only raises (a poor game takes back what an earlier good one
  gave), ends for the priciest stars ($1,800 to $3,500) and for men near 30 (Mike Evans, January 2025; passers seven years later), and fades from early March to the end of August. The last regular week is told from the playoffs by the calendar (Labor Day), not by `e_x_lg_left`, which counted
  January 9, 2022 as a playoff game.
- `WR_DEAL_BUSY`: the minimum for a receiver his team pays also holds, at 65%, up to age 30.5 when he was thrown to like a leading receiver (13 to 15 expected points a game). Chris Godwin Jr. fell from $425 to $61 between April and
  September 2025 without a game; he now ends that summer near $102. In full it loses c117 by .004.
- `CALM_OUT` 1.5% to 1.1% a day: the late-winter and spring limit on moves without news widens more slowly. From March to late April, nights that move a price of $60 and up by 8% or more go from 1,311 to about 1,000 (2021 to 2026).
  At .75% nothing is lost either, but more prices then move 20% in one night when the limit lets go.
- `CALM_TICK` also covers last year's rookie passer no longer being a rookie on March 1: that date counted as news for 65 players in 2022.
- `QB_KEPT_JOB`: a first-round passer in his first three seasons who started, scored 13.9 a game (none at 13) and still has his job keeps part of his mid-February price: he falls evenly to 55% of it by July 1, and it ends over his team's
  first three games. Bryce Young went from $1,204 in February 2025 to $285 in July with no news, because the base itself slid (1,154 to 321). From 12 points a game it reached Daniel Jones 2021 and Mac Jones 2022 and lost c31.
- `MISSED_EVE`: the ceiling for a man who has not played is his price the evening before the tag, when lower. The round 44 version (`MISSED_NEW`) read it on the day itself and let Chris Godwin Jr. go from $69 to $190 on
  September 9, 2025, after an opener he missed.
- `CAMP_HOLD`: one put on a reserve list in camp does not climb towards a season he will not start (Jameson Williams, August 30 to September 12, 2022, $805 to $980). Not passers or suspended players.
- `GAME_GOOD_NOW`: a receiver under $150 (none at $300) who plays does not fall after an average game for this season (Khalil Shakir, November 10, 2026, $65 to $40 after 9.8 points against 9.5). At every price it fails KC Concepcion's call.
Darnell Mooney, winter 2022: the rise from $167 to $473 follows two real games (19.9 and 24.6 points, 22 and 26 expected). The slide from $475 in mid-February to $378 on March 14 is still there (his base says about $220 by then) and still open: Oliver
called it a lot of offseason movement.

Same 156 of 182 locally, nothing lost, all calls hold.

### The price review, forty-sixth round (2026-12-31): the third game

A check of every rule for sharp cutoffs (Oliver: "phased in/out. No sharp cutoffs").
- `SWITCH_G`, `SWITCH_V`: the readiness terms and the season lean read last season's points a game until the third game of this one, then switched in one go. The new season now takes over from game 1 to game 4, for prices from $25 (in
  full from $75). For cheaper players the switch stays: those rows are waiver bodies and metric 26 is lost by one or two swaps without it. (2, 4) loses 26, (1, 5) leaves c117 .003 of room.
- `GAME_FALL_SEEN`: the limit on one bad game started when the game joined the season line, a day after other inputs had read it. Khalil Shakir, November 15 to 17, 2026, $72 to $21 after 7.5 points against 9.5 a game; now $43.
- `QB_KEPT_JOB`: any drafted passer ended it; now an early pick does and a late one (from 140) does not.
- `PLAYOFF_POOR`: any NFL playoff game opened the limits on moves without news, also upwards after a poor one. Matthew Stafford, January 18 to 19, 2026, $260 to $428 after 10.2 points against 20.9 a game; now $268. Colston Loveland, the
  same night, $1,410 to $1,801 after 9.6 against 10.5; now $1,453. What came with the game then comes in by 1.1% a day, or with other news; a later rise has its own cause and counts (Brock Purdy, February 4, 2023).
- `missed_rise`: the weekly injury tag taking over from the camp list counted as news (Jameson Williams, September 13 to 21, 2022, $819 to $911 on the non-football injury list; now $819 to $846).
- `QB_KEPT_JOB` .55 to .75: Bryce Young, February 10 to July 1, 2025, $1,197 to $668 with no news; now about $920.
Darnell Mooney, February 11 to March 14, 2022 ($505 to $385): this is the `summer` cut, which starts 90 days before the NFL draft for everyone. Starting it 60 or 30 days before keeps 156 or 155 targets but only moves the same fall into
March and April (about 13% to 17% and 26% in April), so it was left.

156 of 182 locally, nothing lost, all calls hold.

### The price review, forty-seventh round (2026-12-31): winter climbs without a game

Found by the review's check of round 46.
- `PLAYOFF_LIFT`: after a good NFL playoff game a price may rise by `PLAYOFF_GAMES` (20%) at once, not more. What came with the game beyond that comes in by .4% a day (`PLAYOFF_DAY`), freed between day 45 and day 90. Matthew Stafford,
  January 25 to 26, 2026, $286 to $350 after 28.6 points (was $428).
- `PLAYOFF_ALL`: from $300 (in full from $800) any later rise without news in those weeks waits too. Colston Loveland, 2026: $1,410 on January 25 to $1,795 at most on March 9 (was $2,539 on March 3), $1,319 on April 28 as before.
- `one_game`: its limit ended when prices go from daily to weekly in late February (gaps over 4 days), a jump of 24% for him on February 24. Gaps up to 10 days now count as the same run.
- `DEBUT_WAIT`: what a poor first game held comes in with the next game, not a bit every night. Jameson Williams, December 13 to 19, 2022, stays at $928 (was $1,003 the day before a second game without points).
- Left out: the late-winter limit for rookies, upwards only. It holds Brock Purdy ($22 to $371 in February 2023) and Tee Higgins (February 7, 2021), two of Oliver's calls: rookies are priced again when the season's numbers roll over.

156 of 182 locally, nothing lost, all calls hold.

### Trait rules (2026-12-31): a last stage for the remaining targets

`lib/lotg_support/faab_traits.py` runs after every other stage of `post_rules`. It holds a list of small raises and cuts on broad football traits (a long contract, a first-round pick, scoring that rose or fell last season, a
tight end his team pays), each in one part of the year, optionally at one position, one stage of a career and one price range, and each with its football reason beside it.

- **What it may do**: all rules together move a price by at most `MOST` (.35 on the log scale: +42%, -30%; .25 until the fourth batch). Raises fade out from $1,800 to $3,500, so the top of the board stays where Oliver put it. Every trait, price range and part
  of the year is a ramp. A dearer player never ends below a cheaper one with the same traits (tests).
- **Winter**: last season's numbers, contracts, rivals and experience roll over between late January and early March. Rules on any of them are at zero then and fade in over 60 days from March 1. The calendar date is used, not days to
  kickoff: in years with an early kickoff that was a step of 2% to 5% on March 1.
- **No spring-only raises**: an earlier set lifted men with a top-24 season behind them by 25% from March to June. That works against the yearly `summer` cut, which is Oliver's to decide, so it was left out.
- **How the rules were chosen**: 31,500 candidates with a plain reason were scored on the targets, the calls and the answered price cards, and on a check the targets do not contain: how well prices on 19 dates order every player's
  points over the next two seasons. The players were split into two halves, and neither may get worse, over all players or under $40. Both halves were limits during the tuning, so this is not a held-out test: it says the set does no
  harm on that measure, not that the gains would repeat for other players. (The first version of this note called one half "kept out". That was wrong.) Changes for this set: rank correlation +.007 and +.027, +.002 and +.009.
- **Rejected on the way**: 41 rules that met 13, 19 and 38 with nothing lost but ordered the next seasons worse on 18 of 19 dates; a set that put Justin Jefferson at $6,710 in May 2023; a set that lost 24d, 24f, 26 and c117 on the full
  scoreboard, because the fast scorer rounded the cheapest prices and did not reprice players nobody owned; and one that moved 10 players by up to 18% in the first week of March.

Meets 13 (multi-team trades, .075) and 19 (failed bids, .330). 158 of 182 locally (46 of 49, 112 of 133), nothing lost, all calls and both trade calls hold. c117 has .008 of room and 26 one swap.
- **Held-out tests (2026-12-31)**: the whole search was repeated from nothing with half of the evidence hidden. Of the gain made on the tuned half, this much reached the hidden half: 13 about 3% (4 splits of the trades), 19 about 21%
  (6 splits, a player's bids all on one side; better in 4, flat in 1, worse in 1). The order of next seasons' points for hidden players moved by about zero. So 13 is met mostly by fitting the trades it was tuned on, and 19 is partly real.
  Any later batch should be read the same way before it merges. Tables: `faab/readiness_loop/held_out_2026-12-31/README.md` in the project files.

### The price review, forty-eighth round (2026-12-31): a slower winter

- `PLAYOFF_DAY` .4% to .2% a day and `PLAYOFF_WAIT` 90 to 130 days: Colston Loveland, 2026, still climbed from $1,410 on January 18 to $1,795 in March with no games; now $1,628 at most on March 17, most of it from his two playoff games.
- Oliver on the yearly cut before the NFL draft (`summer`), 2026-12-31: "Keep it". The slide it causes from February to April is meant.
- New call: Chris Godwin Jr. at least $100 on September 6, 2025 (`FLOOR_CALLS`), read on the published daily history.
- `CONCUSSIONS`, `CONC_GAMES` (new inputs `e_x_conc`, `e_x_conc_games`): Oliver on Chris Olave, October 16, 2024: "Multiple concussions is a big concern for a player". The second separate concussion within three years takes 5% off, a
  third 15%, in full until he has played two games since and none from twelve. $722 to $615 for him that day. 57 players have two or more since 2020, nine have three. The weekly injury report misses a man who goes straight to injured
  reserve: those are in `data/faab_value/concussions.csv` with sources (Chris Olave and Tua Tagovailoa 2024).
- `CALM_ROOK`: the late-winter limit now holds a rookie from $500 (in full from $1,000), and last spring's draft pick at his position is not news when it expires in January. Jerry Jeudy, January 28 to 29, 2021, $1,040 to $947 (was $1,054
  to $795).
- `CALM_V` $30-90 to $15-45 and `MISSED_V` $15-40 to $8-20: the limits on moves without news start at lower prices.
- `MISSED_DAYS`: while a cheap player is out, the ceiling on his price follows it down (KJ Hamler, October 20, 2020, $17 to $21 on being ruled out, was $39; J.D. McKissic, December 28, 2021, $15 to $16, was $34). At every price it
  loses 13 and drops DJ Moore, October 2026, from $252 to $26.
- `MISSED_CHART`: dropping on the depth chart while hurt is no news that lets a price rise.
- Left out: treating every expired draft pick as no news loses c32 by .0003.

157 of 182 locally on top of the trait rules, the same as the baseline on the same data, nothing lost, all calls hold.

### The price review, forty-ninth round (2026-12-31): moves on held cards that no news explains

- `LEAD_W`: the lift for a cheap receiver who leads his team in targets needed the lead in every one of his last 17 weeks, so one game behind a teammate ended it. It now fades from 90% of them to 60%. Jakobi Meyers, September 10 to 13,
  2022, $122 to $93 after 10.2 points (was $65).
- `CALM_TICK_LEFT`: a contract that runs out on March 1 is on the calendar, not news. Darrel Williams, March 1, 2022, $21 to $22 (was $58).
- `CALM_WAY`, `CALM_SHIFT`: a teammate's move is news in its own direction only (touches that open up for a rise, touches that close for a fall), and after the season it moves the price by what it is worth that day, without letting go of
  all that had been held back. Rashid Shaheed 2025, $109 on February 18 to $36 on April 1 (was $15).
- `GAME_LOW_BIG`, `GAME_ONE`: after 14 to 20 points or more a back's, receiver's or tight end's price is held from $20-45 on (was $50-110), also after his first game of the season and with no average to compare it with. J.K. Dobbins,
  September 9, 2024, stays at $50 the day after 22.9 points (was $42), then $311.
- `WR_CROWD_DAYS`: the cut for a receiver whose room filled up comes in from May 1 to June 15; it was all there on May 1.
- By design: Courtland Sutton 2026, $198 in early March to $65 in July, is the yearly cut plus his age.
- Found, not in this round: `offseason_teams` gives a man on no week-1 roster his later team from three days before kickoff, so the unsigned cut ended that day and his later contract was read early (Leonard Fournette, September 4, 2023,
  $14 to $35; Joe Mixon, September 7, 2026, $6 to $38; 104 players). Corrected, it loses 26 by two swaps (Leonard Fournette for Isaiah Hodgins, October 18, 2023; Joe Mixon for Bryce Lance, October 5, 2026) and c46 by .0001. Built in the fiftieth round.
- Left out: the share of runs of a new team taking over by the game (`e_x_team_run`): over four games it takes room from most pickup targets, from the second to the fifth it loses 26 and c46, and it put J.K. Dobbins at $723 after one game.

157 of 182 locally, the same as the baseline on the same data, nothing lost, all calls hold.

### The price review, fiftieth round (2026-12-31): players without a team at kickoff

- `offseason_teams(first_week=)`: a man on no week-1 roster joined his next team from three days before kickoff, so his later team, deal and touches were read early and the cut for being unsigned stopped. He now joins in the week he first is on a
  roster (Leonard Fournette, September 4, 2023, stayed near $10 instead of $14 to $35; Joe Mixon, September 7, 2026, $6 instead of $38; 104 players since 2020). `e_x_free_agent` and `e_x_free_days` run on after kickoff, and a man without a
  team has no years left on a deal (`e_x_contract_left`, `e_x_deal_left`). `e_x_moved_off` is an input of the frozen base, so a few bases move in September too (Calvin Ridley 2022, Antonio Brown 2020).
- `UNSIGNED_BACK`: Oliver, on the two pickups the correction got wrong: "Agreed higher ceiling for proven backs". Up to $9 instead of $4 for a back with a top-6 season within four years (none at 12th) who led a backfield within three, to age
  31 (none at 33). From three weeks after kickoff it shrinks to $4 at twelve: each week without a team makes a job less likely. `low_curve` leaves him alone by the same share, or he would end below his ceiling. Joe Mixon and Leonard Fournette
  2023 are the main ones; AceMatthew picked Leonard Fournette up and dropped him again the same day (October 18, 2023), so $8 without the shrinking gets the drop wrong.

### Trait rules, second batch (2026-12-31): 85 rules replace the first 21

Tuned from scratch on round 50's prices and on the "beat KTC" targets. Same stage, same limits (`MOST`, `TOP`, ramps, winter pause); see "Trait rules" above.

- **Result**: 135 of 182 (29 of 49, 106 of 133), and 140 (34 of 49) once the unowned-player targets were excused from KTC and 45 came in by a hair, with every call, both trade calls and 42b passing. Against round 50 alone it gains 2 (.200 of .204), 9a (.1855 of .1859), 13 (.069 of .070), 34b (.836 of .823), 34c (.739 of .696) and
  c31 (.055 of .057), and loses nothing.
- **Reviewed prices**: the first batch moved 14 of Oliver's 168 usable answers further from what Oliver said. All 173 now sit inside the range Oliver gave or no further outside it than before this stage.
- **No depth-chart or injury-tag traits**: they moved prices by about 12% from one day to the next. `moved` (changed teams) now fades out over the six weeks before kickoff, because its input ends with the first game (Davante Adams,
  September 8 to 9, 2025, went from $267 to $317).
- **Two limits the full tests asked for**: a passer gets no raise from 41 on (fading from 39, `QB_LAST`), because these raises are about seasons to come (Tom Brady stood at $104 in January 2022, over Oliver's $100); and `out_hold` runs
  again after this stage, so a rule that grows through the season cannot lift a man who is out for all of it (Travis Etienne Jr., 2021).
- **How it was chosen**: about 15,900 candidates with a plain reason, scored on every target, the calls on the evidence boards, the reviewed prices, room in typical weekly moves, and the order of the next seasons' points (both halves
  of the players may not get worse). Nothing was held out, on Oliver's decision of 2026-12-31 ("whatever maximizes targets across all the data"), and the held-out tests of the first batch say to expect most of the gain to be fit to
  these trades, votes and bids.
- **Room is still thin** on 9a, 19, 26, c9, c27, c109, c110, c111, c128: less than one typical weekly move.
- **Tried and left out**: a price that goes only part of the way to the new one after each game. At 40% held back it meets 45 and 46 but breaks 14 calls and 4, c44.
- **KTC's side of the scoreboard**: KTC's order was priced on our live dollar curve, so every change to our prices also moved KTC's score (metric 2 went from .2045 to .1991 with this batch). The curve is now stored as it stood on
  2026-12-31 (`scoreboard_ktc_curve.csv.gz`; later days use the average for that week of the year). At the time of the change no target that KTC sets moved by more than .002 (19 and 26, whose own numbers stand, by .002 and .004).

### A cheap player's rise waits for a second good week, and the third batch of trait rules (2026-12-31)

- **`faab_confirm.py`, just before the trait stage.** Over half of the jumps of 10 or more places in 100 within a week (46) belonged to players under $10, mostly after one game. In season a rise of a player under about $20 now goes part of the
  way at once (`WAIT`: 40% to 45% for backs, receivers and quarterbacks, 25% for tight ends), and the next news brings the rest if it still holds. A fall counts at once. A better place on the depth chart or an injury tag is news of its
  own and does not wait. Waits of under 5% are let go: kept, they flipped a dozen waiver swaps (26) by a few cents.
- **Tried and left out**: waiting on falls too (unowned players stay too dear: 24d, 24f, and Henry Ruggs' call), waiting at every price (8 to 14 calls), and storing cents instead of dimes (46 gains more than half of its gap, but the
  worthless rookies no longer tie at $0 and c128 is lost).
- **79 trait rules replace the 85**, searched on top of that stage. **Result on round 51's rows**: 143 of 182 (37 of 49, 106 of 133). New: 24d (.047 of .050), 34a (.775 of .770) and 46 (.0124 of .0127). 45 is safe now (.9962 of
  .9959). Nothing lost, all calls pass.
- **Reviewed prices** are now held to the better of two prices: the one before the trait stage and the one on main before PR 862. The second batch had only looked at the first, and let Dalvin Cook (July 11, 2023, $259 to $216) and
  Jaylen Warren (September 18, 2025, $104 to $97) slip out of Oliver's ranges. Both are back. Jamison Crowder (January 20, 2021) stays at $136, over Oliver's $130.
- **No room**: 26 is met exactly. 9a, 17, 19, c9, c27, c100, c109, c110, c111, c128 have less than one typical weekly move.

### The price review, fifty-first round (2026-12-31): too much for a few big games, and a lost season

- `UDFA_LOW`: Oliver on Rashid Shaheed: "The October prices are too high" ($160 on October 1, 2024, $263 on October 13, on a base of $33 to $59). A third-year undrafted receiver gets the limit an older one has (`WR_UDFA` less `UDFA_LATE`) while his
  own base is low: all of it at $70, none at $120. October 13 is now about $174; November 3, which he called right at $128, stays about the same. It also lowers Jakobi Meyers in 2021 ($287 to $215 on average; Oliver: never more than two 3rds).
  Jalen Coker's October 2026 call is safe: his base was over $120.
- `CHEAP_UPSIDE`: J.K. Dobbins, August 4, 2024, $46 to about $72 (Oliver: a mid third, "still seen as an upside player then"). The cut for backs who move on a small deal is 35% smaller for a young, efficient early pick who lost the season before to injury.
- `WR_OLD_WINTER`: Oliver on Courtland Sutton: "He wasn't worth a second in the offseason I'd say 2 thirds". A receiver of 30 (none at 29.7) at 13.2 points or less (none at 14.5) without a season better than 14th at his position in four years (none
  at 10th) has a limit of $125 (a quarter of what is above it stays) from his team's last games to the draft: $210 to $148 from January to March 2026.
- `QB3_KEEP`, `QB3_EXIT`: Oliver on Jerry Jeudy, December 1, 2020 ($834 after one target with a practice-squad receiver at quarterback): "Consider a rule that lowers skill position players' value loss from third and lower string QBs". New input
  `e_x_qb3` (`faab_features.third_qb`): the share of his team's passes in his last game thrown by men who were not among its first two passers at kickoff of the season, so before any injury. It is gone by the team's fourth game led by such
  passers (then it is the real situation), and fades for a man with four to eight such games in the last three years, and for a pick in the first 100. A back, receiver or tight end gets half of the loss back, never more than 10%, fading over his next four games, and few
  chances in such a game no longer read as an injury. It starts at $25 and is full at $60 (without that it loses 26 by two swaps of $6 to $11 players). A good game counts in full. Jerry Jeudy: $899.
- Left: Jakobi Meyers, July 4, 2022, $112 (Oliver: $100 at most, not a call). Mike Evans for Amari Cooper, a 2025 2.06 and 4.04 on November 30, 2023: Mike Evans's side loses $200, which Oliver finds defensible. Closed.
- By design: Darrel Williams, November 30 to December 13, 2021, $82 to $101 though nobody added him: `HANDCUFF` (Oliver on Alexander Mattison, November 2021: $16 was too low) holds a healthy backup with two big games this season near $75. Without it he is at about $25 on
  December 8. A limit on stand-ins once the starter is back was tried and does nothing, because `HANDCUFF` comes after it.
- Found: the contract data can say a deal has ended while the man still plays on it (Mike Evans 2023) or has years left (Christian McCaffrey 2026), so "ended" cannot be read as "last year".

### The price review, fifty-second round (2026-12-31): prices that moved the wrong way, or without news

- `CALM_OUT_FADE`: the limit on moves without news after the season ended for everyone on July 19, so a price it had held jumped that week (Leonard Fournette, July 18 to 25, 2023, $57 to $70, unsigned; Cooper Kupp, July 2024, $117 to $64).
  It now lets go over 28 days: $57, $59, $61, $62. 39 players move, all between July 20 and mid-August. No target is lost.
- The July weeks in which 50 to 90 players rise together (2024, 2025, 2026) are our own rookie draft being held (`e_x_league_draft_done`), which ends part of the summer cut: by design.
- `MISSED_OVER`: on the night the season's numbers roll over (late January) a man's games fall from 15 to 0, and the hold for missed games counted its cut many times over: Tyreek Hill, January 28, 2021, $2,367, $808, $2,926. 38 such one-day dips are gone.
- `GAME_DAY`: a game is news, so every limit let go that day and a held price went where it had been held back from, then returned (James Conner, October 11 to 13, 2020, 15.3 points on an average of 16.2: $1,503, $2,418, $1,825). Now a price rises only after more points
  than his average and falls only after fewer, in full from 3 points off. It starts at $60 and is full at $140: from $15 it loses c19 by .0006.
- `GOOD_KEEP`: after a good game (`GOOD_PTS`, and above his average) half of any fall before the next news is given back (J.D. McKissic, September 17 to 22, 2021, $44 to $10, now $47 to $19). In full it takes room from c44.
- `GAME_FALL_BACK`: a tag that ends because he played is no news that lifts the limit on what one game takes: George Kittle, October 21, 2025, $990 to $282 for a first game back without a catch, now about $660.
- `GAME_FALL_TE`: that limit for tight ends who play, from $140 (none at $90), if the game before was not a bad one too: Dallas Goedert, October 15, 2024, $140 to $18 after leaving early, now $87. Without that last part 26 loses one pair (Robert Tonyan for Tyler Higbee,
  October 15, 2020).
- `BAD_NEWS`: an injury tag or a drop on the depth chart never lifts a price. Tyreek Hill climbed from $354 to $622 after the knee injury that ended his 2025 season, Emari Demercado from $4 to $181 on becoming the second back (December 1, 2023), Kyler Murray from $10 to $107 on being ruled out
  (November 10, 2026). He stays at his highest price of the last week while he is out; after a drop on the chart the hold fades over six weeks. Rules that cut a cold starter had stopped counting that day.
- Left out: the limit on one game's fall for quarterbacks from $80 (loses 19). By design: Zack Moss, March 2024 (Joe Mixon left), and Jamison Crowder, June 2021 (the cut for a rookie quarterback's receivers ends over the summer).
- Open: Donovan Peoples-Jones, November 13 to 16, 2022, $11 to $91 after one 14.9-point game (`WR_ROLE_FLOOR`); Jakobi Meyers, August 23 to September 2, 2022, $113 to $139 with no game.

### The price review, fifty-third round (2026-12-31): moves without news, and retired players

- `BAD_NEWS_GAME`: bad news within three days after a game came out of that game, so he is held at what he was worth before it. Tyreek Hill, whose season ended with a knee injury on September 29, 2025, went $333 to $514 a day later, and stayed there; now he is back near $350 from October 1.
- `CALM_SETTLE`: in the first days after news a price was free to move, and it could swing back on days when no input about the player changed. Now by at most 8% in those days, from $60 and in full from $140, except further the way the news took him (`CALM_SETTLE_ON`): other rules spread a big move over some days, and
  the first version stopped those halfway (Romeo Doubs, October 2023, $440 instead of $683; Josh Jacobs, September 2026, $1,038 instead of $1,296). The branch rebuild's `test_committed_history_matches_the_inputs` showed it. Moves of 20% without a new input (players over $40) fall from 356 to 305, many of the rest second and third
  days of a real move. From $15 it loses 26 (Robert Tonyan for Tyler Higbee) and Tank Dell's call; at 5% Bo Nix's call fails.
- `RQB_FROM`: the lift for a rookie passer's top target ran out at the end of August and its slower fade began on September 1, which left a hole of a week (Calvin Ridley, August 25 to September 1, 2025, $223, $52, $216).
- `GONE_V`: new input `e_x_retired` (`offfield_events.csv`, kind "retired"; added Tom Brady 2023, Rob Gronkowski 2022, Drew Brees 2021, Derek Carr 2025). A retired man falls to $4 over 45 days, whatever the month; the cut for that came only once the season had begun (Tom Brady, $168 on September 12, 2023). Half at once loses c26:
  two teams picked Tom Brady up on January 29, 2022, the day of his first retirement.
- Tried and left out: a daily limit on moves from February to July (2%, 2.5% and 3% a day). It loses 9a by .0002, and it holds back real news the inputs do not flag (Jordan Love, April 25, 2023, the day after the Aaron Rodgers trade). Wider ramps for `WR_ROLE_FLOOR` (Donovan Peoples-Jones, November 2022) break Jalen Coker's call.
- By design: Drake London, August 27 to September 3, 2024, $1,413 to $620: the lift for Michael Penix Jr.'s top target ends as Kirk Cousins starts.

### The price review, fifty-fourth round (2026-12-31): players away from their team

- `CALM_AWAY`: the in-season limit on moves without news asks for his team's games this season, and a banned man has none. Calvin Ridley, out for all of 2022, went $1,000, $1,365, $1,021 and $1,434 between October 3 and 11; now $1,010 throughout, until his trade on November 1.
- `CALM_JOBLESS_DAYS`: the kickoff-week limit let go of an unsigned man in one night (Antonio Brown, September 16, 2020, $442 to $12). It now runs out over 35 days, the five weeks after which an unsigned man is worth very little.

### Injuries in the NFL playoffs, eight more retirements, and the fourth batch of trait rules (2026-12-31)

- **Playoff injuries (`POST_IR`, `faab_features.post_ir`)**: found by asking which chat prices hold 44 back. Zach Charbonnet tore his ACL in the January 2026 playoffs; on January 21 the league put him near $90 and we had him at $428. Three
  things were wrong. The flag began a round late for everyone (a man is on reserve for the first game he misses, so he was hurt the round before). The cut asked for "no games this season", which only comes true when the numbers roll over in
  February. And the limit on moves without news did not count the injury as news. All three now start the Monday after the game: $479 to $270, and no second fall later. 17 players since 2021. This alone met 44 (.8520 to .8554 of .8552).
- **Retirements**: Ben Roethlisberger, Julian Edelman, Ryan Fitzpatrick, Chris Carson, James White, Emmanuel Sanders, Matt Ryan and Amari Cooper join the dated list `GONE_V` reads. The trait stage leaves a retired player alone.
  Tried: a ceiling of $2 instead of $4 loses 26, c26 and c91, because retired men then tie below the deep bench.
- **`MOST` .25 to .35**: all trait rules together may now move a price by +42% / -30%. At .25 the search had flattened at 92% of c43.
- **Reviewed prices**: the third batch had lifted Antonio Gibson (December 8, 2020, $1,080, Oliver about $900), Austin Ekeler (October 5, 2020, $2,025, Oliver $1,750) and Jameson Williams (January 14, 2023, $438, Oliver agreed with $390). The
  search now holds them at $1,000, $1,950 and $430 at most.
- **Tried and left out**: a linear solver from two starting points (no better, and it loses 4).
- **Out of reach with Oliver's prices kept**: 23 (pickups over $100) counts Jakobi Meyers twice, at $118 and $126 in September 2022. Oliver has him at two 3rds, and the late August rise is our own rookie draft being held.
- **24b by one rule**: with the search done, Tutu Atwell (November 11, 2023, $50.60) was the only pickup too many over $50. Every rule in the pools that lowers him was tried alone at the strength needed: a third-year player without a
  startable season who barely played the year before meets 24b with nothing lost. It moves about 25 players by 2 to 7%.

Result: 115 rules, 146 of 182 on the full scoreboard (39 of 49 metrics, 107 of 133 columns), up from 143. New: 24b, 44
and c43, all with very little room (24b is met exactly, .85525 against .85521, .10855 against .1084). Nothing lost, every
call passes.

### The price review, fifty-fifth round (2026-12-31): hurt in the playoffs is not benched

- `BENCH_FULL`: a passer off the top of his team's chart with no injury tag counted as benched (`QB_BENCH`). Teams file no tag for a player hurt in the playoffs, so Bo Nix, who broke his ankle on January 17, 2026 and was listed third two days later, fell from $1,532 to $852. From January to March the cut now does not count for one who started
  every game of the season (full below 94% of them: Russell Wilson, sat down for the last games of 2023, still takes it). It moves nobody else since 2020. How long a playoff injury keeps him out is `NOT_BACK`'s part.

### The price review, fifty-sixth round (2026-12-31): the day of a release

- `RELEASES` (`data/faab_value/releases.csv`): the day a man left his team came from an archive that is weekly at best and misses weeks, so his backup's price waited for it (Alexander Mattison, June 13 to 20, 2023, $6 to $227; Dalvin Cook's release was reported on June 8 and the archive has it on June 16). Players with a real role now have the day of the news, each with a public
  source: Dalvin Cook, DeAndre Hopkins (May 26, 2023; June 2 in the archive), Leonard Fournette (August 31, 2020) and Cam Newton (August 31, 2021). The first two are the only releases among men worth $50 or more whom the archive drops between late March and mid September since 2020 (the other six had contracts that ran out); the last two were let go days before a kickoff. Add a row only for a release with a source.
- `FREE_BUILD` 30 to 45 days: the cut for being without a team was set on the archive's late date for Dalvin Cook. With the true one he fell to $200 on July 11, 2023 (Oliver: $225 to $350); at 45 days he is $262. Only Dalvin Cook, DeAndre Hopkins (2023) and Cam Newton (2021) move, no target changes.

### Undrafted receivers from their fourth season, and the fifth batch of trait rules (2026-12-31)

- **`UDFA_LATE` .3 to .47**: 23 (pickups over $100) hung on Jakobi Meyers, picked up twice in September 2022 at $115 and $122. Oliver on his price of July 4, 2022: "$100 max"; at any time: never more than two 3rds. The limit on undrafted
  receivers without a season of 15.5 points a game now takes 47% off from the fourth season. October 18, 2023: $217 to about $176 (Oliver: about $110 to $190). At .5 he is $107 on February 27, 2024, under two 3rds, so .47. The third-year part for
  a low base keeps its .3 (`UDFA_LOW_CUT`): Rashid Shaheed is right at $128 on November 3, 2024.
- **No trait rule could do this**: he was $142 to $148 before the trait stage, which takes 30% off at most.
- **23 and ties**: KTC has one pickup over $100 (1 of 312), stored rounded down, so the same one counts as a miss for us. Donovan Peoples-Jones (November 18, 2022, $103) also goes under $100, which beats KTC outright.
- **29** (cuts over $100): two of the six were there because earlier trait rules lifted them (Chuba Hubbard, September 10, 2022, $92 to $117; John Metchie III, September 5, 2023, $99 to $108). LESSON: after a batch, check which rows of the unmet
  counting targets the trait stage itself put over the line.
- **24** (pickups over $25): 28 against KTC's 20. Eleven of the 28 were between $25 and $36, and the search had never been given credit for progress on it. Each of the nearest was then lowered by the one rule that costs no other target
  (`near6.py` in the fast scorer folder): Corey Davis, Deon Jackson, Taysom Hill twice, Robert Tonyan, Jelani Woods, Kendrick Bourne. LESSON: for a counting target, list the rows just over the line first; it is quicker than a blind search.
- **The COVID-19 list is not injured reserve (`no_covid`)**: `ended_ir` read every player with roster status RES in the last regular-season week as ending the year on injured reserve, and `not_back` then took 26% off all spring and summer. In
  2020 and 2021 that status also covers the COVID list (code R59). 22 player-seasons, such as Alvin Kamara, Keenan Allen, Cooper Kupp, Hunter Henry (2021), Joe Mixon and Dallas Goedert (2022). Mixon played in the Super Bowl that season.
- **`SECOND_ROOK`**: `draft_comp` cut a veteran by up to 78% when his team took a rookie at his position in the first two rounds, and pick 57 counted as much as pick 5. For a receiver on the field for 82% of the snaps (none at 70%) with 20% of the
  targets (none at 15%), 70% of that cut is spared when no first-rounder came: teams play three receivers, and the rookie starts as the third. Cooper Kupp $450 to $199 and Robert Woods $599 to $158 on May 4, 2021 (Tutu Atwell). Also
  Tyler Lockett, DJ Moore, Michael Pittman Jr., Chase Claypool, Jerry Jeudy. It helps 9a, 44, c43, c45, c46, c83 and c84 and loses nothing.
- Both were found from the rows behind c84 where KTC ranks a player far better than we do (`cmis.py`), then by listing every fall of 35% in a week between March and August with a steady base (`hunt.py`). The falls after a change of team
  stay: Oliver called Tony Pollard's price in September 2024 defensible.
- **Tried and left out: startup prices as rookie prices.** Young players' bases in 2020 start from the 2020 startup draft, one board with every veteran, not from a rookie draft, so first-round receivers had a median base of $186 in September 2020
  against $366 to $864 in later years (Justin Jefferson and CeeDee Lamb went for $238, Tee Higgins for $49). Two versions took the price their NFL draft slot predicts instead. For everyone (branch rebuild): 4, 32, c73 and c76 lost, 144 of 182.
  Only where it is higher (scored on the rebuilt bases): the same four lost. Neither helped the startup columns it was meant for (c74 .662 to .661 and .657): it also raised Henry Ruggs, Jalen Reagor and Cam Akers. The league's own order in the startup says more.

Result: 126 rules, 148 of 182 on the full scoreboard (41 of 49 metrics, 107 of 133 columns), up from 146. New: 23 (0 pickups over $100, KTC 1) and 24 (20 over $25, KTC 20: a tie). 24b now beats KTC (6 against 7), and c43
(.10909 of .1084) and 44 (.85553 of .85521) have more room. Nothing lost, every call passes.

### The price review, fifty-seventh round (2026-12-31): the COVID list is no injury

- `covid_status`: a week on the reserve list for COVID-19 (2020 and 2021) has the same roster status as injured reserve, so it raised a man's injury rate for two years, counted as a stay on injured reserve and restarted his record since the last injury (Keenan Allen, week 14 of 2021; Austin Ekeler, week 16). It is now its own status. In the middle of a stay
  on injured reserve it is still that stay. The input feeds the frozen base, so a few hundred prices from fall 2020 to 2023 move a little.
