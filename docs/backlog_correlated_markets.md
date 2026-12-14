# NFL correlated markets: untested strategies and validation backlog

- Repo: `rahulr-1006/nfl_2026` (nfl-clv)
- Date: 2026-12-14
- Suggested path: `docs/backlog_correlated_markets.md`
- Scope: joint pricing across moneyline (ML), spread, total, and player props. Pure ML forecasting is out of scope.

---

## 0. How to use this file

1. Read Section 1. It lists the work that is done. Do not redo it.
2. Work the cards in the order of Section 2.
3. Before you open the data for a card, write its split, metric, and pass bar into a pre-registration. Use the repo format.
4. Put all confirmatory tests of one pre-registration window into one BH family.
5. Stop a card when its kill rule fires. Record the null in the case study.

Tags:

- `NEW`: not tested in the repo.
- `EXT`: extends a repo module.
- `REPL`: another project reports a null. Replicate only if it is cheap.

Effort: S = one weekend or less. M = two to three weekends. L = more.

---

## 1. Status

### 1.1 Done in the repo (do not redo)

| Area | Module | Result |
|---|---|---|
| ML forecasting (Elo, EPA, GBM, 7 feature attempts) | `src/model/` | Only base Elo survives BH. The market wins. |
| Devig method choice (4 methods) | `src/devig/` | Null on 2,733 games. Shin stays the default. |
| Same-game pair lift: 7 fixed-threshold pairs, by favorite bucket | `correlated_props.py` | Lift 1.07 to 1.48. Underdog and narrow buckets hold out of sample. |
| Team-total yards x ML, market-implied legs | `team_total_props.py` | Underdog bucket holds out of sample. H2 dropped: no SGP price to score. |
| Prop EV, cross-book arb, Pinnacle-lag H1/H1b | `props_ev_backtest.py`, `pinnacle_lag.py` | H1/H1b beat the close. Both failed the random-side null on realized return. |
| Middles (Normal margin model), steam | `middling.py`, `steam.py` | Steam closing EV is negative. |
| H7 home overvaluation, H8 wind unders | `market_bias.py` | H8 failed on 2025. |
| H5 ML longshots, H6 Elo vs early line | prereg scorers | Pending (2026-12-15, after 2027-01-12). |

The 7 tested pairs:

- team_won x {QB 2+ TD, WR1 75+, RB1 100+}
- game_over x QB 2+ TD
- team_covers x {QB 2+ TD, RB1 100+}
- WR1 75+ x QB 2+ TD

### 1.2 Leads in the repo that nobody tested as a strategy

- **Rushing yards.** Pinnacle's prop close failed its calibration gate. Overs hit 3.1 pp below price (2023-24, n = 2,654). Card D1.
- **Short underdogs.** Pinnacle's ML close overrated dogs with fair 33% to 50% by about 6 pp (n = 338). Card B4.
- **H3 prop middles.** The realized hit rate fell below the model, worst for rushing. The margin model is the suspect. Card E1.
- **Spread x total.** `team_covers` and `game_over` exist, but the sweep never paired them. Card A3.
- **Joint sizing.** Case study Section 4.10 says the 2-leg joint Kelly problem is not covered. Card F1.

### 1.3 Known nulls from other projects (skip unless cheap)

| Idea | Finding | Source |
|---|---|---|
| Forecast 3-day spread drift | R^2 near 0 on 804 out-of-sample games | MaddocksJ27/NFL-Market-Efficiency |
| Anytime TD singles | Calibrated after a non-exclusive devig. One-sided market: you cannot lay an overpriced player. | same |
| Blind prop unders | Lines track the median, not the mean. The apparent edge is line shopping. | same |
| Rush attempts vs game script | Lines under-react to the spread by about 11%. Too thin to bet. | same |
| Cross-game parlays | With independent events and small edges, parlays add almost no growth over singles. | Long (2026) |
| Open-to-close momentum | Real, but it reverses at the outcome and does not beat costs. | Moskowitz (2021) |

---

## 2. Order of work

| # | Card | Data | Effort | Why this position | Status (2026-12-14, SCOPE.md) |
|---|---|---|---|---|---|
| 1 | E1 Key-number margin model | nflverse (free) | S | Infrastructure for A3, B2, B3, B4, E2, middles | Assigned: mainline subagent (strategy-tests-mainline) |
| 2 | A3 Spread x total by stratum | nflverse 1999-2025 (free) | S | Only untested mainline pair. Quick yes or no. | Assigned: mainline subagent. Held-out seasons 2022-2024 (2025 spent) |
| 3 | E2 Wong teasers | nflverse + live store | S | Free backtest. Clear break-even. | Assigned: mainline subagent |
| 4 | B4 ML vs spread coherence | nflverse + Pinnacle 2023-24 | S | Uses your own short-dog gate failure | Assigned: mainline subagent. Replication on 2026 only; waits for the H5 seal (12-15) |
| 5 | A2 Dependence atlas + transport gate | nflverse player stats (free) | M | Gives P_true for every SGP family | Assigned: strategy-tests, screen only (lift vs min_lift 1.13), transport 2010-2017 vs 2018-2024 |
| 6 | B1 Passing identity | your 2023-24 props + live store | S-M | Structure signal. No forecast needed. | Assigned: strategy-tests |
| 7 | C1 Mainline move to prop lag | live PIT store | M | Works around the missing news feed | Assigned: strategy-tests, with C3 from the same store pass. Rushing excluded |
| 8 | D1 Rushing unders (pre-register now) | live store | S | Your own anomaly. Needs a fresh sample. | Assigned: wk15-18-prereg, as a prereg candidate. Fresh sample is Weeks 15+ (2026 Wks 5-14 rushing not clean) |
| 9 | A1 Real SGP prices | one API month or a hand sheet | M + spend | Unblocks H2 and all of Group A | Out of scope tonight: needs a paid SGP API (~$299/mo) or a hand sheet; user's decision |
| 10 | B2, B3, B5, D2 | new Odds API markets | M each | Need new collection | Out of scope tonight: new Odds API markets (collector change + credits); user's decision |
| 11 | F1 Joint Kelly | simulation | S-M | Needed when 2+ correlated bets fire together | Out of scope tonight: nothing bettable fires 2+ correlated legs yet |
| 12 | A5 Kalshi combos | Kalshi API | L | Part of the Sept 2027 Kalshi project | Out of scope: outside bet-execution scope; Sept 2027 project |

Cards not in the table: A4 runs inside A2. E3 runs only if A3 passes. B6 is a leg only. C2 and C3 use the same store as C1, so run them together.

Status of cards not in the table (2026-12-14): A4 runs inside the A2 screen (strategy-tests). C3 runs with C1 (strategy-tests). C2 is out of scope tonight (needs reliable injury-report release timestamps). E3 runs only if A3 passes. B6 is a leg only. §1.3 known nulls are skipped. §5 V1-V3 and V10-V12 are adopted inside A2 only where needed; V4-V6 are deferred infra.

**Project-wide override:** 2025 is spent (H8, 2026-11-11). Every "1999-2025" or "2015-2025" range in this file reads as "...-2024".

---

## 3. Correlation map

Sign: `+` positive, `-` negative, `0` near zero, `?` not known.

| Leg A | Leg B | Sign | Mechanism | Repo status | Outside evidence | Card |
|---|---|---|---|---|---|---|
| Team wins | Team RB1 100+ rush yds | + | Leading teams run to burn clock | Tested, lift 1.475 | | done |
| Game over | QB 2+ pass TD | + | Points come from pass TDs | Tested, lift 1.395 | | done |
| Team wins | WR1 75+ rec yds | + weak | Volume | Tested, lift 1.07, fails vig | | done |
| Dog wins | Dog team rush or pass yds over (market lines) | + | An upset needs a big game | Validated out of sample, no price | | A1 |
| Fav covers | Game over | 0 pooled, ? in strata | A big favorite needs points to cover | Not tested | nfl-sgp-model: joint 0.252 vs 0.250 independent | A3 |
| Fav covers | Fav RB1 rush yds over | + | Clock control | Fixed threshold only | | A4 |
| Fav covers | Dog QB pass attempts over | + | The trailing team throws | Not tested | | A4 |
| Team points over | Own QB pass TDs over | + | Points via pass TDs | Not tested with market lines | nfl-sgp-model primary family | A4 |
| QB A pass yds over | QB B pass yds over | + | Pace, shootout | Not tested | nfl-sgp-model secondary family | A4 |
| RB1 rush yds over | Own QB pass yds under | + | Run-heavy script | Not tested | nfl-sgp-model secondary family | A4 |
| QB pass yds | Own WR1 rec yds | + strong | Part of the same plays | Not tested | Books price this pair best | A4 control |
| QB pass yds | Own RB1 rush yds | 0 | Different play types | Not tested | DFS literature: near zero | A4 control |
| WR1 rec yds | WR2 rec yds, same team | ? | Volume (+) vs target share (-) | Not tested | | A4 |
| Team total over | Team RB1 anytime TD | + | More TDs | Not tested | ATTD calibrated after field devig | A4 |
| Team total over | Opp team total over | + small | Pace, possessions | Not tested | | A4 |
| QB pass yds line | Sum of receiver rec yds lines | identity | The same yards, counted twice | Not tested | Skew: lines are medians | B1 |
| Team total line | (Total +/- margin) / 2 | identity | Arithmetic | Not tested | | B2 |
| ML price | Spread price, same game | identity via margin distribution | The same margin | Not tested | Krieger and Shank (2026) | B4 |
| 1H line | Full-game line | + strong | The same teams | Not tested | PFF: full game explains 0.55 (2H spread) and 0.80 (2H total) of variance | B5 |

### 3.1 Screen any 2-leg family before you buy prices

```
lift      = P(A and B) / (P(A) * P(B))
min_lift  = (1 + vig)^2        # break-even vs a book that multiplies vigged legs
          = 1.130              # at your measured prop vig of 6.29%
```

A book with a correlation model needs an even larger lift. A family below `min_lift` in every stratum is dead. Do not buy prices for it.

---

## 4. Strategy cards

### Group A: same-game joint pricing

#### A1. Capture real SGP prices `NEW` (unblocks H2)

- **Hypothesis:** For some 2-leg families, a book charges for a smaller joint probability than the true joint.
- **Mechanism:** Books start from the leg prices. Then they apply a correlation model and an extra margin. Some books refuse legs that their model cannot price. A coarse model can under-allow for low-volume families.
- **Have:** devigged leg marginals (Pinnacle anchor), team-total and player lines.
- **Need:** the offered SGP price per ticket. Options:
  - OpticOdds Parlay API (`POST /api/v3/parlay/odds`).
  - OddsBlaze SGP endpoint. A 2026 review lists Plan 1 at $299/month with SGP support.
  - A hand sheet. Type one SGP price per ticket in the same sitting as the leg pull. This is the `nfl-sgp-model` method and the repo's parked H2 "manual study".
- **Statistic:**

  ```
  q         = 1 / d               # joint the book charges for (d = decimal SGP price)
  EV        = P_true / q - 1      # P_true from card A2
  allowance = q / (pA * pB)       # the book's correlation allowance (report only)
  ```

- **Pass bar:** family-mean EV with a game-clustered 95% CI fully above 0.
- **Kill rule:** the CI covers 0 or sits below 0 at the pre-registered n.
- **Rules (from `nfl-sgp-model`):** Fix the book set in advance. A maximum over more books grows under fair prices. Use one row per family per game. Do not report per-cell wins.
- **Effort:** M, plus one month of spend if you use an API.

#### A2. Rank-based dependence atlas with a transport gate `EXT` of `correlated_props.py`

- **Why:** Your lifts use fixed thresholds (100 rush yds, 2+ pass TD). Real legs sit at the book line. You need the joint at any line.
- **Method (from `nfl-sgp-model` METHOD.md):**
  1. Standardize each stat within subject-season with a leave-one-out z-score. This removes player level, which the market already prices.
  2. Pool the z-scores. Rank them to uniform scores. Break ties with a seeded jitter.
  3. Read P_true at tonight's devigged marginals. P_true is the share of historical pairs where both legs land in their winning corners.
  4. Stratify by as-of spread bucket and total bucket.
- **Transport gate:**
  1. Fit on 2010-2017. Test on 2018-2025.
  2. Use a grid of marginals (0.3, 0.5, 0.7) and the four direction pairs.
  3. Bootstrap the difference between the joints of the two halves. Resample clusters in both halves.
  4. A family fails if 0 is outside the interval at more than 20% of the grid points.
- **Cross-check:** Fit a Gaussian copula per family. Watts (2026) tested this on NBA box scores. It was equal to or better than the independence product and the empirical joint. The gains were large at high joint thresholds.
- **Score with:** a joint reliability diagram (predicted vs realized P(A and B)), log loss of the 4-cell outcome, and the energy or variogram score (V2).
- **Pass bar:** this is a gate. A family that fails transport is not scored in A1.
- **Effort:** M. The data is free (nflverse player stats 2010-2025).

#### A3. Spread x total by stratum `NEW`

- **Hypothesis:** Cover x over is close to independent when pooled. It is dependent when the spread is large relative to the total.
- **Evidence:**
  - `nfl-sgp-model` measured the pooled joint at 0.252 vs 0.250 under independence, on closing lines since 1999.
  - Books once refused favorite + over parlays because of this correlation (ESPN, 2023).
  - Shank (2019): in divisional games, the home team covers less often and fewer games go over.
- **Data:** nflverse schedules 1999-2025: closing spread, total, result. Free.
- **Test:**
  1. Define r = |spread| / total. Strata: r < 0.10, 0.10 to 0.20, 0.20 to 0.30, r > 0.30.
  2. Cross with the total bucket and a divisional flag.
  3. Per stratum, compute the lift of (fav covers, over) and (dog covers, under). Use a game bootstrap.
  4. Apply BH across strata. Hold out the last 3 seasons.
- **Side check (`REPL`):** Paul and Weinbach (2002) found unders on totals of 47.5+ won 58.7% (1979-2000). Re-run it on the 2015-2025 closes.
- **Pass bar:** at least one stratum with a lift CI above 1 after BH that also holds on the held-out seasons.
- **Kill rule:** no stratum survives. Keep spread x total as a control family in A2.
- **Effort:** S.

#### A4. New game-script families `NEW`

Add these families to the atlas (A2). Use market lines, not fixed thresholds.

1. Fav covers x fav RB1 rush yds over.
2. Fav covers x dog QB pass attempts over.
3. Team points over x own QB pass TDs over.
4. Both QBs pass yds over.
5. RB1 rush yds over x own QB pass yds under.
6. WR1 rec yds x WR2 rec yds, same team (sign unknown).
7. Team total over x team RB1 anytime TD.

Controls: QB pass yds x own RB1 rush yds (near zero); spread x total pooled (near zero).

- **Before prices exist:** report `P_true / (pA * pB)` per family and stratum. This is the largest edge that the family can give.
- **Kill rule (screen):** the ratio is below `min_lift` (about 1.13) in every stratum. Drop the family before you spend on prices.
- **Effort:** M (inside A2).

#### A5. Kalshi combos `NEW` (Sept 2027 project)

- **Context:** Kalshi launched custom same-game parlays for NFL in Sept 2025. Polymarket US and Robinhood also offer combo products.
- **Evidence:** Moshrefi (2026) studied 23 million Kalshi moneyline trades. Cross-game parlays traded above the product of their contemporaneous leg prices. The markup grew with the number of legs. Leg calibration also drifts in the last minutes before expiry.
- **Test:**
  1. For same-game combos, compute `m = combo price / product of leg prices`.
  2. Compare m with the atlas ratio `P_true / (pA * pB)`.
  3. A combo is cheap in joint terms when m is below the atlas ratio.
- **Kill rule:** m is above the atlas ratio in every family.
- **Effort:** L. Read Nechepurenko (2026) for the structure of Kalshi combo objects.

### Group B: cross-market coherence (structure, no forecast)

Your README says that every result so far fits one split: structure signals can survive, forecast signals do not. This group stays on the structure side.

#### B1. Passing identity `NEW`

- **Identity:** On one team, the receiving yards of all receivers equal the gross passing yards of all passers. Completions equal receptions. Pass TDs equal receiving TDs.
- **Hypothesis:** When the QB passing-yards line and the sum of receiver lines disagree past a calibrated band, one side is mispriced.
- **Complication:** Lines are medians, not means. Receiving yards are right-skewed (skew about +1.5). Passing yards are close to symmetric (MaddocksJ27). So the sum of receiver medians sits below the QB median by a stable amount. Books also do not post every receiver.
- **Test:**
  1. Compute `G = QB line - (sum of posted receiver lines + expected unposted yards)`.
  2. Fit the mean and spread of G on 2023. Use the same idea as `fit_team_total_residual_std`.
  3. On 2024, regress the QB over/under outcome on G.
  4. Bet the QB side that G favors when |G| passes a threshold.
  5. Score on Pinnacle closing EV (passing yards passed the gate) and on realized ROI with a random-side null.
- **Variants:** completions vs receptions; pass TDs vs the receiving-TD market.
- **Pass bar:** closing EV CI above 0 on held-out weeks.
- **Kill rule:** the slope on G has a CI that covers 0.
- **Effort:** S-M. You have the data.

#### B2. Team totals vs spread and total `NEW`

- **Identity:** Let T be the total and s be the home team's expected margin (positive when the home team is favored). The home team total is about (T + s) / 2. The away team total is about (T - s) / 2.
- **Hypothesis:** Soft-book team totals drift from the Pinnacle mainline, or they move late after a mainline move.
- **Need:** `team_totals`, `alternate_team_totals` (Odds API event-odds endpoint, points only).
- **Test:**
  1. Compute `D = book team-total line - implied line` from Pinnacle's current spread and total.
  2. Convert each line and price to a probability with E1.
  3. Bet when |D| passes a threshold.
  4. Score on closing EV vs Pinnacle. Use Pinnacle team totals if posted. Else use the mainline-implied value at the close.
- **Kill rule:** the closing EV CI covers 0.
- **Effort:** M.

#### B3. Alt ladders vs the key-number distribution `NEW`

- **Hypothesis:** Some books price alternate spreads and totals from a smooth curve. Rungs that cross 3, 7, 10, or 14 get the wrong price.
- **Evidence:**
  - OddsPapi measured Pinnacle's alt ladder on 14 Week 1 games. A half point that captured a 3-point margin was worth 4.24 pp. A half point at a non-key margin was worth 1.47 pp.
  - Practitioners say low-handle markets such as alt lines get formula prices (Stokastic).
- **Need:** `alternate_spreads`, `alternate_totals`.
- **Test:**
  1. For each rung, compute the fair p from E1 and from the devigged Pinnacle rung.
  2. Flag rungs with EV above a threshold at key-number crossings.
  3. Score on closing EV vs the same rung at Pinnacle's close.
- **Kill rule:** flagged rungs show a closing EV CI that covers 0.
- **Effort:** M.

#### B4. ML vs spread coherence for short underdogs `EXT`

- **Lead:** Your gate found that Pinnacle's ML close overrated dogs with fair 33% to 50% by about 6 pp (2023-24, n = 338).
- **Evidence:** Krieger and Shank (2026, Journal of Prediction Markets) report a gap in profitability between similar NFL strategies on spreads and on moneylines.
- **Hypothesis:** The bias is specific to the ML market. The spread market for the same games is calibrated.
- **Test:**
  1. In the 33% to 50% region, compare the dog cover rate with the devigged spread price.
  2. Convert the spread into a win probability with E1. Compare it with the devigged ML.
  3. Data: nflverse 2015-2025 consensus ML and spread; Pinnacle 2023-24 and 2026 live.
- **Bet if it passes:** the favorite ML where the spread-implied win probability is above the ML-implied value.
- **Kill rule:** the spread market shows the same miscalibration, or the gap does not replicate in 2025-2026.
- **Notes:**
  - Keep the region disjoint from H5 (longshots, fair dog below 33%).
  - Try the one-parameter favorite-longshot model FL-GLM (Goto et al., 2026) as a fifth devig candidate in this region.
- **Effort:** S.

#### B5. First-half and quarter derivatives `NEW`

- **Hypothesis:** 1H lines follow full-game lines through fixed ratios, and they move later.
- **Evidence:**
  - PFF: full-game numbers explain about 0.55 of the variance of second-half spreads and about 0.80 of second-half totals.
  - PFF: a 1H spread on a key number is worse value. This happens more often when the full-game spread is not on a key number.
- **Need:** `spreads_h1`, `totals_h1`, `team_totals_h1`, `alternate_spreads_h1`, `totals_q1`.
- **Test 1 (coherence):** Fit 1H line = f(full-game spread, total) on history. Flag books that deviate.
- **Test 2 (lag):** After a Pinnacle full-game move, measure the time until soft-book 1H lines move.
- **Kill rule:** the closing EV CI covers 0 for both tests.
- **Effort:** M.

#### B6. Anytime TD field `REPL` (low priority)

- **Prior result (MaddocksJ27):** ATTD prices are well calibrated after a non-exclusive devig. The per-leg margin is the sum of implied probabilities divided by the expected number of distinct scorers (about 1.18). The market is one-sided.
- **Use:** only as a leg in A4 family 7. Do not run a single-market ATTD strategy.

### Group C: information propagation (lags)

#### C1. Mainline move to prop lag `NEW`

- **Hypothesis:** After a large Pinnacle move in the spread or the total, player props at soft books (and at Pinnacle) adjust late.
- **Mechanism:** Practitioners say books build props from the team total that the spread and total imply (Stokastic). A mainline move is a timestamped proxy for news. This works around the README item "injury cascades, blocked on a timestamped news source".
- **Test:**
  1. Event: between two captures, the Pinnacle total moves 1.5+ points, or the spread moves 1.5+ points or crosses 3 or 7.
  2. Map each prop to a sign. QB pass yds follows the total. RB1 rush yds follows a spread move toward that team.
  3. Take the best soft price on the implied side at the next capture.
  4. Score on Pinnacle prop closing EV. Exclude rushing yards (gate failure). Add the random-side null.
- **Compare:** H1 (prop-to-prop lag) beat the close but failed the realized-return null. Choose the primary metric before you look.
- **Kill rule:** the closing EV CI covers 0, or the effect is not larger than H1.
- **Effort:** M. The data is in the store.

#### C2. Injury-report release to prop lag `NEW`

- **Hypothesis:** Teammate props adjust late after the official injury report rules a player out.
- **Data:** nflverse injury reports by week, the scheduled release times, and the live store.
- **Test:** Do an event study around the release time. Compare WR2, TE, and RB2 line changes in the first 0 to 6 hours with the full change to the close.
- **Kill rule:** lines finish their move within the first capture after the release.
- **Risk:** timing precision. Use the release time as the event, not a news feed.
- **Effort:** M.

#### C3. Edge decay curve `NEW` (descriptive, no bet)

- **What:** the closing EV of the best soft price as a function of hours to kickoff, by prop market.
- **Why:** MaddocksJ27 measured closes only. They left "are early prop prices softer?" as the open question. Your store has intraday data. The curve shows when to poll and when to bet.
- **Effort:** S.

### Group D: distribution shape

#### D1. Rushing-yards unders `NEW` (pre-register now)

- **Lead:** Pinnacle rushing-yards overs hit 3.1 pp below price (2023-24, n = 2,654). The gate failed with 2 of 10 bins outside the CI.
- **Counter-evidence:** MaddocksJ27 saw rushing unders at about 53.6% at soft books. The apparent edge disappeared at one consensus price per player-game. Their verdict: line shopping, not mispricing.
- **Test:**
  1. Pre-register "Pinnacle rushing under at the best available price".
  2. Use a sample that you have not scored. Use 2026 Weeks 5-14 rushing contracts only if you never looked at their outcomes. Else use Weeks 15-18, the playoffs, and 2027.
  3. Metric: realized ROI with a game-clustered bootstrap and a random-side null. Use one consensus price per player-game.
- **Power:** a 3 pp edge needs about 1,100 independent contracts, and more with clustering. Plan for a full season.
- **Kill rule:** the realized under-rate CI covers the devigged price.
- **Effort:** S. The code exists.

#### D2. Milestone and alt player ladders `NEW`

- **Hypothesis:** Books price milestone props (for example 100+ receiving yards) from a simple shape around the main line. Real tails differ: right skew, and mass near zero from injury exits.
- **Need:** milestone markets (`player_*_alternate` keys in the Odds API).
- **Model:** distributional regression per stat, conditional on the main line and game context. Options: NGBoost, LightGBMLSS, or a quantile regression forest. Calibrate the intervals with conformalized quantile regression (Romano et al., 2019).
- **Evaluate:** CRPS, PIT histogram, tail reliability.
- **Test:** EV of each rung vs the model's tail probability. Score on the closing EV of the same rung at Pinnacle if posted. Else use realized ROI.
- **Kill rule:** flagged rungs show no closing EV.
- **Effort:** M-L.

### Group E: key numbers and teasers

#### E1. Key-number margin model `NEW` (infrastructure)

- **Problem:** `middling.py` prices windows with Normal(mu, sigma). NFL margins spike at 3 and 7. A Normal model misprices every window that contains a key number. H3 prop middles also failed calibration.
- **Build:**
  1. Estimate P(margin = k | spread bucket, total bucket) from nflverse 1999-2025.
  2. Shrink each bucket toward its neighbors.
  3. Baselines: Stern (1991) Normal margin. Altmann (2004) models NFL scores as a "threes and sevens" distribution.
- **Validate:** On held-out seasons, check P(push at 3), P(push at 7), and P(cover) at each alt rung. Split eras at 2015 (extra-point distance change). Recent rule changes also shift key-number frequencies.
- **Use:** A3, B2, B3, B4, E2, middles, half-point buys.
- **Effort:** S-M.

#### E2. Wong teasers `NEW`

- **Legs:** Favorites -7.5 to -8.5 teased to -1.5 to -2.5. Underdogs +1.5 to +2.5 teased to +7.5 to +8.5.
- **Break-even per leg:**

| Teaser | Price | Joint break-even | Per-leg break-even |
|---|---|---|---|
| 2-team, 6 pt | -110 | 52.38% | 72.37% |
| 2-team, 6 pt | -120 | 54.55% | 73.85% |
| 2-team, 6 pt | -130 | 56.52% | 75.18% |
| 2-team, 6 pt | -140 | 58.33% | 76.38% |
| 3-team, 6 pt | +160 | 38.46% | 72.72% |
| 3-team, 6 pt | +140 | 41.67% | 74.69% |

- **Context:** Practitioners say books repriced teasers and removed most of the old edge (OddsShopper). Games with lower totals are better candidates (BettingPros).
- **Test:**
  1. Compute the leg win rate by era and by total bucket on nflverse closes.
  2. Use E1 to predict each leg's probability. Check calibration.
  3. Compute EV at the price that you can get.
- **Caveat:** nflverse lines are a consensus close, not the line that you can tease. Use the live store for real teaser-eligible lines.
- **Kill rule:** the per-leg win-rate CI sits below break-even at your price.
- **Effort:** S.

#### E3. Same-game side + total teaser `NEW` (only if A3 passes)

- **Hypothesis:** If A3 finds dependence in a stratum, a same-game side + total teaser has a joint above the product of its legs.
- **Check first:** many books do not allow it.
- **Effort:** S after A3.

### Group F: sizing

#### F1. Joint Kelly for correlated bets `NEW`

- **Problem:** Sizing is single-outcome fractional Kelly with a cap. Case study Section 4.10 says the joint 2-leg problem is not covered.
- **Method:**
  1. Simulate joint outcomes for all open bets in a slate (atlas A2 or margin model E1).
  2. Choose stakes that maximize mean log wealth under a drawdown constraint. Busseti, Ryu, and Boyd (2016) give a convex form. Solve it with cvxpy.
  3. Use a fraction of the result (0.25 to 0.5).
- **Theory:** For independent events with multiplicative parlay prices, the optimal portfolio factors into one-event Kelly bets. A singles-only rule loses growth only at fourth order in the edge (Long, 2026). So cross-game parlays add almost nothing at small edges. Same-game correlated legs are the open case.
- **Test:** Replay the 2026 alerts. Compare log growth and max drawdown for joint vs independent sizing.
- **Effort:** S-M.

---

## 5. ML validation and anti-overfitting additions

The repo already has these tools:

- a point-in-time guard, season splits, and walk-forward folds
- permutation tests, paired permutation, and BH-FDR
- a game-clustered bootstrap and CUSUM drift
- pre-registration with date-locked scorers

Add these:

| ID | Tool | What it catches | How to add |
|---|---|---|---|
| V1 | Transport validation for dependence | A correlation that does not carry over to new seasons | Bootstrap the difference of joints between the early and late halves (A2) |
| V2 | Multivariate proper scores: energy score, variogram score (Scheuerer and Hamill, 2015) | A joint model with the right marginals but the wrong dependence | Score the 4-cell joint and simulated multi-leg outcomes |
| V3 | Log opinion pool weight vs the close (Pitcan, 2026) | A model that adds no information over the closing price | Fit w by log loss (formula in Section 9). If w = 0, drop the model. |
| V4 | Anytime-valid confidence sequences, e-values (Howard et al.; Waudby-Smith and Ramdas) | False positives from weekly looks at live CLV | Use them for the live CLV log. The bounds come from betting martingales. |
| V5 | Reality Check (White, 2000), SPA (Hansen, 2005), Romano-Wolf stepdown | Best-of-many grid selection with dependent variants | Use them on threshold grids. Keep BH for distinct hypotheses. |
| V6 | PBO with CSCV, deflated Sharpe (Bailey and Lopez de Prado) | Backtest overfit across parameter sets | Run them on every card with a tuned threshold |
| V7 | Effective sample size, design effect | Props from one game counted as independent | Report `n_eff = n / (1 + (m - 1) * rho)`. Brill et al. show that dependence lowers the effective n. |
| V8 | One consensus price per player-game | n inflated by about 7x when each book quote counts (MaddocksJ27) | Deduplicate before every CI |
| V9 | Fixed book set and line rule (`nfl-sgp-model`) | Max-over-books inflation; high load on tail rungs | Pre-register the books. Pick the rung closest to p = 0.50. |
| V10 | Calibration-first model selection (Walsh and Joshi, 2024) | A model picked on accuracy | Select on log loss, ECE, and reliability slope |
| V11 | Market-decorrelation loss (Hubacek and Sir) | A model that copies the book | Add a penalty on correlation with the devigged price |
| V12 | Bounded LLM research loop (Zhang, 2026) | Claude-driven tuning that finds false edges | Declarative proposals, a single-use holdout with a receipt, a conjunction of gates, an append-only ledger |

Two more checks:

- Plant a known edge in `synthetic_market.py` for each new card. Confirm that the card recovers it at the planned n before you score real data.
- In Zhang (2026), an LLM-proposed strategy had a Sharpe near 3 on discovery and validation. It fell to 0.26 on its single holdout use. Treat every Claude-found edge the same way.

---

## 6. Data sources

| Need | Source | Notes |
|---|---|---|
| Stats, schedules, closing lines | nflverse via `nflreadpy` | `nfl_data_py` is deprecated. Its repo was archived on 2025-09-25. |
| Alt spreads and totals | Odds API `alternate_spreads`, `alternate_totals` | Event-odds endpoint. Each market costs credits. |
| Team totals | `team_totals`, `alternate_team_totals` | Points only |
| 1H and quarter lines | `spreads_h1`, `totals_h1`, `team_totals_h1`, `alternate_spreads_h1`, `totals_q1` | |
| Milestone props | `player_*_alternate` (for example `player_pass_yds_alternate`) | |
| Featured-market history | Odds API historical | From mid-2020 |
| SGP prices | OpticOdds Parlay API, OddsBlaze SGP endpoint, or a hand sheet | OddsBlaze Plan 1 listed at $299/month |
| Combos | Kalshi public API | Sept 2027 project |

Budget rule: you pay for one month only. If you buy a month, use it for SGP prices (A1). The other cards run on free data or on the live store.

---

## 7. Literature

`NEW` = published or revised in 2025-2026.

| Paper | Use here | Link |
|---|---|---|
| Watts (2026). Joint distribution of box-score statistics: a Gaussian copula approach. `NEW` | A2, A4, 3-leg joints | https://arxiv.org/abs/2611.10152 |
| Moshrefi (2026). Prices, probabilities, and parlays: systematic bias in sports prediction markets. `NEW` | A5, time-to-expiry calibration | https://arxiv.org/abs/2607.14430 |
| Moshrefi, Rana, Viswanath (2026). LOPMM: a low-order parlay market maker. `NEW` | A5, Kalshi parlay order flow | https://arxiv.org/abs/2607.18299 |
| Rana, Nadkarni, Moshrefi, Viswanath (2026). ParlayMarket. `NEW` | One pairwise distribution for all leg and parlay prices | https://arxiv.org/abs/2603.22596 |
| Nechepurenko (2026). On-demand combinatorial event markets on Kalshi. `NEW` | A5 data structure | https://arxiv.org/abs/2609.17610 |
| Long (2026). Optimal parlay wagering and Whitrow asymptotics. `NEW` | F1 | https://arxiv.org/abs/2603.26620 |
| Pitcan (2026). Does a structural model add anything to the closing price? `NEW` | V3 | https://arxiv.org/abs/2608.11505 |
| Zhang (2026). Hard to fool: a bounded LLM research loop for quantitative finance. `NEW` | V12 | https://arxiv.org/abs/2611.06607 |
| Dmochowski (2026). The profit-bias identity in sports betting. `NEW` | Context for D1: a public lean pays only with book shading | https://arxiv.org/abs/2609.06739 |
| Goto, Takeishi, Yairi (2026). Odds-only and GLM conversion of odds (OO-EPC, FL-GLM). `NEW` | B4 devig candidate | https://arxiv.org/abs/2604.17194 |
| Krieger, Shank (2026). Do sportsbooks accurately price money line odds? J. Prediction Markets 19(2). `NEW` | B4 | https://ircommons.uwf.edu/esploro/outputs/journalArticle/Do-Sportsbooks-Accurately-Price-Money-Line/99381657153406600 |
| Brill, Yurko, Wyner (2024, rev. 2025). Exploring the difficulty of estimating win probability. | V7 | https://arxiv.org/abs/2406.16171 |
| Walsh, Joshi (2024). ML for sports betting: accuracy or calibration? MLWA 16. | V10 | https://arxiv.org/abs/2303.06021 |
| Hubacek, Sir (2020). Beating the market with a bad predictive model. | V11 | https://arxiv.org/abs/2010.12508 |
| Kaunitz, Zhong, Kreiner (2017). Beating the bookies with their own numbers. | Consensus-vs-outlier baseline | https://arxiv.org/abs/1710.02824 |
| Uhrin et al. (2021). Optimal sports betting strategies in practice. | F1 | https://arxiv.org/abs/2107.08827 |
| Busseti, Ryu, Boyd (2016). Risk-constrained Kelly gambling. | F1 | https://arxiv.org/abs/1603.06183 |
| Howard, Ramdas, McAuliffe, Sekhon. Time-uniform, nonparametric, nonasymptotic confidence sequences. | V4 | https://arxiv.org/abs/1810.08240 |
| Waudby-Smith, Ramdas. Estimating means of bounded random variables by betting. | V4 | https://arxiv.org/abs/2010.09686 |
| Romano, Patterson, Candes (2019). Conformalized quantile regression. | D2 | https://arxiv.org/abs/1905.03222 |
| Moskowitz (2021). Asset pricing and sports betting. J. Finance 76(6). | Context for the steam null | https://doi.org/10.1111/jofi.13082 |
| Paul, Weinbach (2002). Market efficiency and a profitable betting rule. J. Sports Economics 3(3). | A3 side check | https://doi.org/10.1177/1527002502003003003 |
| Shank (2019). NFL betting market efficiency, divisional rivals, and profitable strategies. | A3 strata | https://doi.org/10.1108/SEF-11-2018-0354 |
| Altmann (2004). A statistical approach to sports betting. PhD thesis, City University, ch. 5. | E1 | https://openaccess.city.ac.uk/id/eprint/8431 |

Classics with no link: Stern (1991) Normal margin model; White (2000) Reality Check; Hansen (2005) SPA; Bailey et al. (2017) PBO; Gneiting and Raftery (2007) proper scoring rules; Scheuerer and Hamill (2015) variogram score.

---

## 8. Code and community sources

GitHub. These are small repos. Read their methods. Do not trust their numbers until you replicate them.

| Repo | What to take |
|---|---|
| https://github.com/mattymitch499-sketch/nfl-sgp-model | Rank-based copula atlas, transport gate, pre-registered SGP study, hand SGP sheet. Pooled spread x total near zero. At 50/50 marginals, its part-whole family reads a joint of 0.352 vs 0.250 independent. |
| https://github.com/MaddocksJ27/NFL-Market-Efficiency | Several careful nulls. Four of them are in Section 1.3. Read the bug list: event-ID reissue, postseason roster labels, name matching. |
| https://github.com/haroldbergner-lang/SGP-Lineup-Tracker | Event-study template: FanDuel MLB 2-leg SGP prices around lineup news. Port the idea to C2. |
| https://github.com/chanzer0/NFL-DFS-Tools | Gaussian copula with Iman-Conover rank reordering for correlated player simulation. Reuse it for F1 scenarios. |
| https://github.com/stevopotpie/gridline | nflverse spread, total, and prop model, walk-forward tested vs closing lines. Compare designs only. |
| https://pypi.org/project/nflreadpy/ | Data |

Practitioner articles. Treat them as claims, not evidence.

| Source | Claim | Card |
|---|---|---|
| OddsPapi, "NFL key numbers: what a half point actually costs" | Half-point value on Pinnacle's ladder: 4.24 pp at 3 vs 1.47 pp at non-key margins | B3, E1 |
| Bettoredge alternate lines calculator | Prices alt lines from a real margin distribution | E1 |
| Stokastic, "Simulation betting 101" | Props come from the implied team total. Low-handle markets get formula prices. | C1, B3 |
| Juice Reel, "Same game parlays: the books play dirty" | SGP hold often exceeds what correlation explains | A1 |
| Caesars SGP guide | Leg prices plus a correlation model; ineligible legs | A1 |
| PFF, second-half lines; first-half lines and key numbers | Full-game R^2 for 2H lines; key-number effects on 1H spreads | B5 |
| OddsShopper, Wong teaser guide | Teaser math; books repriced teasers | E2 |
| Covers, Kalshi same-game parlay launch (Sept 2025) | Kalshi combos context | A5 |

Reddit and Google Scholar blocked automated access from this session. Run these searches by hand:

- Google Scholar (2023 onward): `"same-game parlay" pricing`, `"player prop" market efficiency`, `NFL teaser efficiency`, `copula "sports betting"`, `"prediction market" parlay`.
- r/algobetting: `SGP correlation`, `copula props`, `Wong teaser backtest`, `alt lines key numbers`, `Kalshi combos pricing`.
- r/sportsbook: `Wong teaser results`, `SGP pricing by book`.

---

## 9. Math reference

```
# Odds and joints
q          = 1 / d_sgp                        # joint the book charges for
EV         = P_true / q - 1
lift       = P(A and B) / (P(A) * P(B))
edge_mult  = lift / (1 + vig)^2 - 1           # repo formula: book multiplies vigged legs
min_lift   = (1 + vig)^2                      # 1.130 at vig = 6.29%

# Identities
home_tt    ~ (T + s) / 2                      # T = total, s = home expected margin
away_tt    ~ (T - s) / 2
sum(receiver rec yds) = sum(passer gross pass yds)   # same team

# Teaser break-even
per_leg_BE = (1 / d) ** (1 / legs)

# Log opinion pool test (V3)
log p_pool = (1 - w) * log p_mkt + w * log p_model - log Z
# Fit w on validation log loss. w = 0 means the model adds no information.

# Design effect (V7)
deff  = 1 + (m - 1) * rho                     # m = bets per game, rho = within-game correlation
n_eff = n / deff
```
