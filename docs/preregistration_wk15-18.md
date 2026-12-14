# Pre-registration — 2026 Weeks 15–18 holdout

**Status: FINAL (committed 2026-12-14).** Deadline: **Thu 2026-12-17 20:15 ET**
(first Week 15 kickoff, `2026_15_SF_LAC`). The git timestamp is the evidence, so
commit before then. The Weeks 5–9 doc lost its timestamp by sitting staged.

**Outcome: no hypothesis registered.** The one candidate, the
team-total parlay, did not clear train. Even if its quoted edge were exactly
true, it would have a 2.9% chance of passing in four weeks. A null is a valid
outcome of a pre-registration. This doc records it, and its reasons, before
Weeks 15–18 are played, so a later look at those weeks can't be passed off as a
test.

Decided 2026-12-14: **register nothing.** TT1 and D1 stay below as declined
candidates, so their rules can't be re-tuned later. No H9 was added. Nothing
here changes after this commit except through the §6 log.

---

## 1. What carries over

The pass bar is H5's (`preregistration_wk10-14.md` §1), so any hypothesis added
below is held to the same standard:

1. n ≥ 30 bets from ≥ 15 games
2. mean > 0
3. game-clustered 95% CI lower bound > 0 (10,000 reps, seed 0)
4. random-side null p < 0.05 (`evaluation.random_bet_benchmark`)
5. survival at first re-check ≥ 50% (live-logged strategies only; see §4)
6. BH q < 0.05 across this document's family (§5)

## 2. Data split

| Set | Data | Use |
|---|---|---|
| Fit / calibrate | 2023–24 history | the lift `team_total_scan` prices with (2024 out-of-sample values) |
| **Train** | 2026 Weeks 1–14 | evidence for the freeze (`scripts/train_wk15_18.py`) |
| **Holdout** | Weeks 15–18: Thu 12-17 → Sun 2027-01-03 | scored **once**, on or after **Tue 2027-01-12** |
| Untouched | none | 2025 was spent on H8 (2026-11-11) |

The Weeks 1–14 train data contains no Week 14 MNF (`2026_14_PIT_JAX`, 12-14):
the static cache was re-pulled that morning, before the game.

**Not read for this doc:** `moneyline_ev` rows (Weeks 10–14 sealed until
12-15), the shadow log, any 2025 data. The replay loads only
`capture_date=2026-*` store partitions.

## 3. Exploration already done (disclosed)

### 3.1 Why team_total has no live record

`team_total_scan` is not imported by `notify/monitor_run.py`. It runs only by
hand (`make team-total-scan-once`), and its own docstring keeps it off the
alert channel on purpose. Nothing ever called `shadow_log.record_alert` with
`strategy="team_total"`. It could not have: its spot rows have no `book` or
`price_american`, which `shadow_log.legs_from_spot` needs, because there is no
book quote to record. No book posts a team passing/rushing **yards** total
(`team_totals` in the Odds API are points only, checked 2026-10-17). So zero
rows in `data/shadow_log.jsonl` is the expected state. Nothing failed silently.

### 3.2 Train: team_total_scan replayed on 2026 Weeks 1–14

`src/backtest/team_total_replay.py` runs the real `find_team_total_spots`,
unchanged, at every Pinnacle capture time before kickoff, over a store view
that never returns a later row. The bet is the earliest firing per (game, side,
stat), settled as the parlay the scanner prices: team wins AND the team's
summed actual yards beat its summed Pinnacle player lines. 207 games, 83,167
priced observations, 371 firings, **352 settled bets over 191 games**. Of the
other 19: 2 are void on the tied `2026_05_NYG_WAS`, 1 is a push on the summed
line, and 16 had no summed line for the bet's own team when they fired. The
scanner prices a side whenever either team has player lines, so there was
nothing to settle against. Look-ahead audit on the real replay
(`make train-wk15-18`): 0 firings at or after the schedule kickoff, 0 firing
times that aren't a Pinnacle capture of that game, 0 bets settled on another
game's stats.

**Construction artifact found first.** The scanner assumes the over leg hits
50% of the time. On 2026 the summed line is cleared **64.7%** of the time for
rushing (402 team-games, actual − line +21.0 yds) and **57.0%** for passing
(400, +11.1 yds). The cause: the line sums only the players Pinnacle priced,
while the actual total counts every player's yards (QB scrambles, backup
backs, receivers' carries). Settling at a price built on 0.5 pays for that gap,
not for the correlation. So the honest price uses the measured marginal.

| Rule (3% edge, earliest firing) | n / games | realized ROI [game-clustered 95% CI] | null p |
|---|---|---|---|
| As quoted (p_over = 0.5) | 352 / 191 | +29.1% [−2.7, +62.5] | 0.000 (artifact) |
| **Corrected (p_over measured)** | 352 / 191 | **+6.0% [−20.3, +33.3]** | 0.065 |
| — passing / underdog | 178 / 178 | +2.0% [−27.5, +33.2] | 0.228 |
| — rushing / underdog | 174 / 174 | +10.0% [−19.0, +39.9] | 0.075 |
| — Weeks 1–9 | 239 / 128 | +5.0% [−27.0, +39.9] | 0.117 |
| — Weeks 10–14 | 113 / 63 | +7.9% [−36.3, +57.0] | 0.162 |

Corrected hit rate 23.3% vs the scanner's modelled 23.7% vs 19.9% under
independence. The scanner's quoted mean edge is +5.8%, inside the CI. The
"narrow" bucket never fires: its lifts are below 1 + vig.

**Threshold sweep** (corrected price, each threshold re-replayed; bet-level
CIs): 0% +2.4%, 1% +2.4%, 2% +2.7%, 3% +6.0%, 4% +6.1%, 5% +9.8%, 7.5% +0.9%
(n=160), 10% +37.9% [−9.2, +87.6] (n=95). Not monotonic. The threshold selects
only on per-game vig, so a jump at 10% on 95 bets is noise, not a dose
response.

**Mechanism (lift at Pinnacle's close, game-resampled CI):**

| Stat | underdog | narrow | favorite | heavy_favorite |
|---|---|---|---|---|
| passing | 1.153 [0.950, 1.358] (2024: 1.216) | 1.000 | 0.986 | 1.051 |
| rushing | **1.297 [1.135, 1.478]** (2024: 1.167) | 1.244 | 1.131 [1.041, 1.237] | 1.123 [1.021, 1.255] |

Rushing replicates, and holds in every bucket: teams that win run more. That
is game script, the correlation every SGP engine already prices. Passing
underdog lift is weaker than the 2024 value it is priced with, and its CI
includes 1.

**Scanner documentation is stale.** `team_total_scan.py` says rushing/underdog
"stops firing" at 6.54% vig. Per-game Pinnacle prop overround is lower, so it
fired 174 times (mean modelled edge +4.6%).

**Unmatched players.** The summed line maps players to teams through the
game's own box score, the construction the 2023–24 lift used. A priced player
with no stat line drops out: 39 of 1,200 rushing players (38 games), 7 of 407
passing (7 games). Excluding those games, as-quoted rushing went +42.3% →
+34.1%. Before kickoff a bettor could not have dropped them. This is look-ahead
in the line, though small next to the base-rate artifact above.

### 3.3 Data quality (disclosed)

- **Kickoff definition.** Every pre-kickoff cutoff here uses the schedule's
  kickoff (`load_static.kickoffs_utc`), capped by the store's earliest
  `event_start_time`. The store alone is not safe. Once a game is under way,
  the Odds API reports a start time a few minutes late (17:00 becomes 17:05),
  so a row-wise `capture_time < event_start_time` filter admits **196 in-game
  Pinnacle rows in 36 games**. `kickoffs_from_store` (max) and first-row
  logic have the same flaw for games flexed earlier; the season-review branch
  is fixing them. An earlier draft of the close-based lift used the row-wise
  filter. Fixing it moved the lift by ≤ 0.06 (table above is the fixed run).
  It changed no replay bet: the replay's cutoff was already the earliest
  start time, and the audit checks it against the schedule.
- **Flagged games** (`2026_05_CHI_GB`, `2026_11_PIT_PHI`, `2026_12_NE_LAC`,
  `2026_14_KC_CIN`): 5 firings, all before the schedule kickoff. None changed
  under the fix. NE–LAC never fired.
- **Collection outage 2026-11-26 18:02 → 12-03 14:46 UTC (164.7h).** 11 of 16
  Week 12 games have no Pinnacle capture in their last 48h. Their 13 firings
  are earliest firings, so they predate the outage. But "latest line" and the
  close-based lift for those games are stale, not closes.

### 3.4 Forking-paths ledger

Every rule, threshold and variant evaluated on 2026 Weeks 1–14 for this doc,
with its result, so a reader can discount for the search:

| # | Variant | Result |
|---|---|---|
| 1 | Scanner as coded, 3%, earliest firing, p_over = 0.5 | +29.1% [−2.7, +62.5] |
| 2 | Same, p_over = measured (primary) | +6.0% [−20.3, +33.3], null p 0.065 |
| 3 | #2 split by stat × bucket (passing/underdog, rushing/underdog) | +2.0%, +10.0%, both CIs span 0 |
| 4 | #2 split Weeks 1–9 / 10–14 | +5.0% / +7.9%, both span 0 |
| 5 | Threshold sweep 0–10% (8 thresholds), corrected | non-monotonic, best +37.9% at 10% (n=95) |
| 6 | #1 by stat, all games vs games with no unmatched player | rushing +42.3% → +34.1%; passing +16.3% → +17.6% |
| 7 | Lift by bucket × stat at the close (8 cells) | §3.2 table |
| 8 | Over base rate by stat, all team-games | 64.7% rushing, 57.0% passing |
| 9 | Wind tilt (exploratory, §3.5) | 23 bets at ≥ 10 mph, uninformative |
| 10 | Firings with no own-team line (16): left unsettled rather than re-timed to the first firing that had one | not evaluated the other way |
| 11 | Close-based lift and base rate, row-wise vs schedule kickoff | lift moved ≤ 0.06; base rates and bets unchanged |
| 12 | D1 contract counts and best-of-5 prices on Weeks 1–14 (no outcomes); 2023–24 ICC | §4 D1 |

None of these was chosen for registration.

### 3.5 Wind tilt: exploratory, not gated

The one idea left over from `props_context_check`. The 2026 schedule has a wind
reading for only 45 of 207 played games (max 13 mph), covering 82 of the 352
bets. At ≥ 10 mph: 23 bets, hit 39.1%, corrected ROI +90.7%. Below 10 mph:
59 bets, −13.6%. Twenty-three bets with no CI is not a finding, and no Weeks
15–18 test of it could reach n ≥ 30 at ≥ 10 mph.

### 3.6 Dead strategies: not re-examined

steam, middle, prop_arb and prop_ev were dead on the 10-17 re-run. This branch
did not re-score them on Weeks 1–14, so nothing here reverses that.

## 4. Hypotheses

### No hypothesis registered

Reasons, in order of weight:

1. **Not a bet.** The team-total edge is a property of the joint outcome,
   priced against a naive same-game-parlay price no book offers. No book posts
   team yards totals, and SGP engines price correlation themselves. Nothing
   since H2 was dropped (2026-10-17, `preregistration_wk10-14.md` §4) has
   changed that. A pass would show only that the mechanism held. It would not
   show money to be made.
2. **Did not clear train.** Corrected ROI +6.0% [−20.3, +33.3]: condition 3
   fails and condition 4 misses (p = 0.065). The sweep is non-monotonic.
3. **Underpowered** (§7). P(pass) = 2.9% if the quoted edge is exactly true.
   A pass in Weeks 15–18 would more likely be noise than signal.

### Candidate considered, not registered: TT1 (team-total parlay)

Written down so it can't be re-tuned later. **Shape:** structural (a book
pricing correlated legs as independent), not probability estimation. **Rule:**
`team_total_scan.find_team_total_spots` as in code on the commit date
(validated buckets, 3% edge, per-game Pinnacle vig), earliest firing per (game,
side, stat), replayed point-in-time after Week 18, settled as the parlay with
the over leg at the train marginal (passing 0.570, rushing 0.6468). Frozen in
`src/clv/prereg_score_wk15.py` (`TT1_*`). Survival (condition 5) can't be
measured: there is no executable quote. **Declined 2026-12-14** for reasons
1–3 above.

### Candidate considered, not registered: D1 (rushing-yards unders)

**Declined 2026-12-14 under option (c) below.** Kept as a record so the rule
can't be re-tuned later.

**Source:** backlog card D1. **Lead:** Pinnacle rushing-yards overs hit 3.1 pp
below price on 2023–24 (n = 2,654), and the calibration gate failed (2 of 10
bins outside the CI). **Counter-evidence:** MaddocksJ27 found the soft-book
under edge vanished at one consensus price per player-game: line shopping, not
mispricing.

**Shape:** probability estimation borrowed from a calibration miss (the bet
says Pinnacle's own number is wrong). By the backlog's design rule, it has to
say where the > 4.7% comes from. It can't: see power.

**Rule (frozen in `prereg_score_wk15.py`, `D1_*`):** for every player-game
with a two-sided Pinnacle `rushing_yards` line at its last capture before the
schedule kickoff, take the **under** at the best decimal price among
**DraftKings, FanDuel, BetMGM, BetRivers, Caesars (`williamhill_us`)** quoting
Pinnacle's exact line within 60 min of Pinnacle's capture. One bet per
player-game (V8). Inactive players and pushes are void. Scored by replaying
the store: not live-logged, so no seal is needed.

**Metric:** realized ROI, game-clustered bootstrap (10,000, seed 0),
random-side null with the same book's real over quote, conditions 1–4 of §1,
and n_eff reported (V7).

**Sample:** Weeks 15–18 and later only. 2026 Weeks 5–14 rushing outcomes are
not clean. They were seen through the H1 scorer's rushing-inclusive
exploratory line, and this doc's team-total replay summed rushing yards for
Weeks 1–14 (§3.2). Weeks 1–4 were read by the same replay.

**Counts (prices only, no outcomes, 2026 Weeks 1–14):** the rule prices 1,001
contracts in 203 games (4.93 per game; 4.73 in Weeks 10–14). Weeks 15–18
project **n ≈ 303**. Within-game ICC on 2023–24 (fit set) is −0.026 [−0.05,
0.00]: backs on one team split carries. Floored at 0, **n_eff ≈ n**.

**Power, plainly.** The best of the five books pays a median **1.885** on the
under. Its entry EV against Pinnacle's fair is −5.4% (median). At that price,
the lead's under rate (53.1%) gives ROI **+0.09%**, which is break-even. The
chance the CI clears 0 is 2.6% at n = 303, 2.7% at n = 1,100, and 2.8% at
n = 2,200. **No sample size passes**, because the expected ROI is about 0.
The "≈ 1,100 contracts" figure is right only at a vig-free price of 2.00
(ROI +6.2%: 996 for 50% power, 2,032 for 80%). If the counter-evidence is
right (no edge), ROI is −5.75%.

**Options at commit:**

- (a) Register for Weeks 15–18 only. Underpowered: P(pass) ≈ 2.6% even if
  the lead is exactly right.
- (b) Register now, score once 1,100 contracts exist (`D1_PLANNED_N`; about
  2027 Week 11 at ~75 per week), with no interim looks. It costs nothing to
  collect, but it is still ≈ 3% power at the prices you can get.
- **(c) Don't register (recommended).** A realized-ROI test at real prices
  cannot pass, even if the lead is true. If the calibration question itself
  is worth keeping, the honest test is "under rate > Pinnacle's devigged
  fair", a mechanism test and not a bet. It would be a new hypothesis, not D1
  as carded.

Not registered: `REGISTERED` stays empty.

### No H9

The strategy-tests branches (2026-12-14, Rahul's correlated-markets backlog)
produced no prereg candidate. E1, A3, B4, B1 and C1 were killed in dev. E2
(Wong teasers) survived its kill rule only at −110, with a holdout CI that
spans break-even and about 24 legs projected for Weeks 15–18. The two A4
families that pass the lift screen have no executable price.

## 5. Family and correction

BH at q = 0.05 across the registered set, **{ }**, size 0.

| Candidate | Registered? | In family? |
|---|---|---|
| TT1 team-total parlay | no | no |
| D1 rushing unders | no (option (c)) | no |
| H9 | none relayed | no |

The family is fixed at commit. Nothing is added after it.

## 6. Deviations log

| Date | Change | Reason | Changes bets? |
|---|---|---|---|

## 7. Power statement

From the Weeks 1–14 firing rate (352 settled bets / 207 games = 1.70 per game),
Weeks 15–18 (64 games) project **n ≈ 109**. Per-bet return SD is 2.04, so the
SE of mean ROI at n = 109 is **19.6%**. To pass, the observed ROI would need
**≥ +38.4%** for the CI lower bound to clear 0, and ≥ +15.9% to beat the
random-side null. Simulated from train prices: **P(pass) = 2.9%** if the
scanner's quoted +5.8% edge is exactly true, and 0.2% if there is no
correlation. A four-week test of this edge is underpowered, the same verdict
as H8's.

## 8. Build order (before the commit)

1. ~~Train run~~ DONE 2026-12-14: `make train-wk15-18` (`CACHE=1` to reuse the replay).
2. ~~Scorer~~ DONE 2026-12-14: `src/clv/prereg_score_wk15.py`, run as `make
   prereg-score-wk15 [WEEKS=holdout]`. It refuses Weeks 15–18 before
   2027-01-12 ET, and with nothing registered it scores nothing.
3. ~~Decide~~ DONE 2026-12-14: register nothing (TT1 declined, D1 option (c), no H9).
4. ~~Flip Status to FINAL and commit before Thu 12-17 20:15 ET~~ DONE 2026-12-14.
