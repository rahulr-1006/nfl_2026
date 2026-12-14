# Season review, Weeks 1-14 (2026-12-14)

**Summary**
1. No unsealed strategy shows positive CLV with a CI above zero. prop_ev and steam are significantly negative. moneyline_ev (Weeks 1-9 only) is negative with a CI that spans 0.
2. prop_arb is the only GO. It is scored on capturability (expected capture +0.0044), not CLV. 42.5% of its alerts could only be filled on one leg, which leaves naked exposure.
3. A live bug fired steam/middle alerts on **in-game prices** for 4 games moved to an earlier kickoff: 55 legs. Fixed on this branch.
4. All 3 services were dark **164.7h (11-26 18:02 → 12-03 14:46 UTC)**. 14 of 16 Week 12 games have no capture in their final 48h, so 31 alert legs are scored against a "close" more than 6h stale.
5. No realized ROI beats the random-side null (every p ≥ 0.29). Every CI on realized ROI spans 0.

Command: `make season-review-alerts`. It reads the local store only, takes ~2.5 min, and gives the same n as `make decision-report`.
Conventions: flat 1u per alert leg, earliest leg per contract. Sealed legs are excluded: **moneyline_ev Weeks 10-14 stays sealed until 12-15 00:00 ET**, so moneyline_ev below covers Weeks 1-9. CLV CIs are game-clustered bootstraps; ROI CIs are iid bootstraps. The null is the random side at the no-vig fair price (conservative).

## Per strategy

| strategy | legs / games | mean CLV [95% CI] | beat close | realized ROI [95% CI] (graded) | null ROI, p | CUSUM decay | season_review | decision verdict |
|---|---|---|---|---|---|---|---|---|
| moneyline_ev (Wk1-9) | 182 / 73 | −0.0055 [−0.0144, +0.0023] | 36.3% | +3.8% [−20.7, +29.5] (182) | +2.5%, p=0.44 | yes | retire | NO |
| prop_arb | 190 / 72 | −0.0000 [−0.0000, +0.0000]* | 42.1% | +3.7% [−11.5, +18.7] (188) | +0.4%, p=0.33 | yes | monitor | **GO** (capturability) |
| prop_ev | 537 / 174 | −0.0079 [−0.0125, −0.0035] | 28.3% | −4.0% [−13.6, +5.6] (516) | +2.6%, p=0.92 | yes | retire | NO |
| steam | 206 / 79 | −0.0120 [−0.0205, −0.0041] | 37.4% | +13.9% [−9.2, +44.0] (206) | +8.3%, p=0.29 | yes | retire | NO |
| middle | 34 / 7 | −0.0099 [−0.0243, +0.0058] | 50.0% | +74.0% [−16.4, +220.3] (34) | +51.0%, p=0.29 | no | insufficient_data | NO |

\* An arb is market-neutral by construction, so CLV ≈ 0 is the expected value. decision-report scores it on capture: both legs 45.0%, one leg only 42.5%, expected capture +0.0044 (an upper bound, because naked one-leg fills are not costed).

**Pregame-only sensitivity (legs priced after kickoff removed):**
- steam: 172 legs, −0.0066 [−0.0153, +0.0012], beat 38.4%. Still negative, but the CI now spans 0.
- middle: 14 legs, +0.0040 [−0.0005, +0.0169]. That is fewer than 15 games, where a clustered CI can't be trusted. Not a finding.
- Other strategies: no legs priced after kickoff.

## Alerts per week (distinct SMS spots, by alert_key; −1 = sealed)

| wk | middle | moneyline_ev | prop_arb | prop_ev | steam |
|---|---|---|---|---|---|
| 1 | 0 | 7 | 6 | 32 | 7 |
| 2 | 0 | 26 | 13 | 45 | 17 |
| 3 | 3 | 28 | 10 | 29 | 8 |
| 4 | 0 | 22 | 9 | 37 | 11 |
| 5 | 2 | 21 | 5 | 36 | 19 |
| 6 | 0 | 19 | 9 | 42 | 19 |
| 7 | 1 | 15 | 10 | 40 | 5 |
| 8 | 3 | 18 | 11 | 41 | 14 |
| 9 | 0 | 26 | 7 | 33 | 21 |
| 10 | 0 | −1 | 10 | 49 | 19 |
| 11 | 3 | −1 | 8 | 33 | 23 |
| 12 | 0 | −1 | 8 | 16 | 9 |
| 13 | 0 | −1 | 18 | 62 | 6 |
| 14 | 5 | −1 | 11 | 52 | 36 |

Week 12 is low because of the outage, not the market.

## Data-quality audit

### Pre-kickoff collection gaps > 3h, by week (mainline; gap measured inside each game's final 48h, up to its kickoff)

| wk | games | games with a gap > 3h | worst gap |
|---|---|---|---|
| 1 | 16 | 1 (NE_SEA 3.3h) | 3.3h |
| 2-6, 8, 10, 11, 13 | — | 0 | ≤ 1.6h |
| 7 | 14 | 1 (DAL_PHI 4.0h, global gap 10-26 00:49-04:50 UTC) | 4.0h |
| 9 | 15 | 1 (JAX_BAL TNF, 11-03 outage, already known) | 45.6h |
| 12 | 16 | **14** | 48h (no data at all) |
| 14 | 15 | 0 played (PIT_JAX is MNF tonight) | — |

Global mainline capture gaps > 3h since 9-08: 10-26 (4.0h), 11-04 → 11-06 (49.8h, known), **11-26 18:02 → 12-03 14:46 (164.7h, new)**. The Sep 1-8 gaps of ~3.3-3.6h were the free-key cadence (already fixed).
Props run gaps of ~3-4.5h overnight on every game. That is the props polling schedule working as designed, not a fault.

**The 11-26 outage.** collector.err.log, monitor.err.log and props.err.log all stop at 11-26 ~13:13 EST, with no error and no shutdown message, and all resume at 12-03 09:46 EST. That pattern fits the Mac being asleep or powered off, not a crash. The health check could not have alerted, because it runs inside the dark machine.
- 14 of 16 Week 12 games have no capture in the 48h before kickoff. Their last quote is 3-4.5 days pre-kickoff.
- 31 unsealed alert legs are on games whose last mainline capture is more than 6h before kickoff: steam 12, prop_ev 8, prop_arb 8, moneyline_ev 3 (the 3 are Wk9 JAX_BAL). `_close_price_decimal` takes the last quote ≤ kickoff, however old, so these legs' "CLV" is measured against a stale quote.

### The 6 games flexed while the static cache was stale (11-11 → 12-14)

| game | stale → real kickoff (UTC) | dense cadence vs REAL kickoff | valid close? | in-game quotes stored | alerts on in-game prices |
|---|---|---|---|---|---|
| 11_JAX_NYG | 18:00 → 21:25 (later) | yes: 11 captures in final 6h, max gap 35 min | yes, 14 min pre | 784 rows, tagged with actual start 21:25:20 | 0 |
| 11_PIT_PHI | 21:25 → 18:00 (earlier) | yes: 11 in final 6h, max gap 35 min | yes, 4 min pre | 680 rows | **19 (steam 13, middle 6)** |
| 12_LV_CLE | 18:00 → 01:20 Mon | no: outage | no (last 79h pre) | 0 | 0 |
| 12_TEN_JAX | 21:05 → 18:00 | no: outage | no (last 72h pre) | 0 | 0 |
| 12_NE_LAC | 01:20 Mon → 21:05 | no: outage | no (last 75h pre) | 0 | 0 |
| 14_KC_CIN | 21:25 → 18:00 (earlier) | yes: 10 in final 6h, max gap 35 min | yes: 18:00:07 capture, before the actual 18:02:49 start | 796 rows | **22 (steam 12, middle 10)** |

- **Collector cadence was not hurt by the flexes.** The collector paces on every kickoff within 48h, and a flex swaps games between occupied slots, so the dense window still covered the real kickoff. The gaps above come from the outage, not the stale cache.
- **The CLV close is correct.** `bet_log._kickoff_for` takes the kickoff from the most recent capture, and the Odds API rewrites `commence_time` to the actual start once a game is live.
- **The live scanners were not correct.** `middling.restrict_to_upcoming_events`, used by steam and middle, decided "upcoming" from each event's **first** row: the oldest capture, from Aug-Sep, carrying the pre-flex kickoff. `pit_store.kickoffs_from_store` used `max()`, which also returns the pre-flex time. So for games moved earlier, the scanners treated in-game rows as pre-game for ~3h25m. A 4th game with this pattern, **2026_05_CHI_GB (20:25 → 17:00)**, is outside the list of 6: 16 more alerts.
  - Earliest legs priced in-game: steam 34, middle 20, plus 1 moneyline_ev leg on 2026_04_TEN_BAL. That leg was captured at 17:01:54 against a 17:02:31 actual start, so it was really pre-game. Nothing else was affected.
  - `live_scan.upcoming_only` filtered per row. Stale pre-flex rows survived it after the real kickoff and could become the "latest" quote. moneyline_ev and props use this path. **No unsealed alert on them shows this.** Sealed moneyline_ev Weeks 11 and 14 have not been checked: do that after 12-15 00:00 ET, before H5 is trusted.

### Do the services need a restart to pick up the 12-14 re-pull? (code read only; no service touched)

| service | reads the 2026 schedule | when | kickoff source | restart needed? |
|---|---|---|---|---|
| collector (`collect/run.py`) | yes | once, in `build_context` at startup | static schedule, frozen | **yes**, to pick up the re-pull. It last restarted 12-03 09:46 EST, on the stale 11-11 file. With the fix on this branch it self-corrects from the API on every poll, but only once restarted onto the new code |
| props (`collect/props_run.py`) | yes | once at startup | Odds API `commence_time` per event; the schedule is only used to match teams to game_id | no: flexes don't change teams |
| monitor (`notify/monitor_run.py`) | no | store every tick (`kickoffs_from_store`, `upcoming_only`) | store `event_start_time` | not for the schedule. It needs a restart to pick up the scanner fix on this branch |

### The fix (built, tested)
1. `pit_store.latest_kickoffs`: one rule for every consumer. A game's kickoff is what its **most recent** capture says.
2. `pit_store.drop_started_events`: filters whole events by that rule. It narrows to candidate events first, so it costs 0.3s on the 17M-row store.
3. Used by `kickoffs_from_store`, `middling.restrict_to_upcoming_events` (steam/middle) and `live_scan.upcoming_only` (moneyline_ev, props, team totals, shadow recheck, prereg scan) for store frames.
4. Collector: `CollectorContext.kickoffs_by_event` is seeded from the schedule, then `refresh_kickoffs` overwrites it with the Odds API `commence_time` on every poll, logging a WARNING per moved game.
5. Verified on the real store: at 12-13 17:30 UTC, KC_CIN is kept; at 19:00 it is dropped (before the fix: kept). PIT_PHI is dropped at 11-22 19:00 (before: kept).

## Credits and disk

Paid-key burn per billing cycle. The refill lands on the 1st UTC. Calendar-month sums are wrong because logs are in local time.

| cycle | used | days | per day |
|---|---|---|---|
| 8-23 → 8-31 (pre-refill) | 21.4K | 8 | 2.8K |
| Sep | 30.1K | 30 | 1.0K |
| Oct | 50.4K | 31 | 1.6K |
| Nov (to 11-26, then outage) | 49.9K | 26 | 1.9K |
| Dec (to 12-14) | 24.5K | 11 | 2.3K, which projects to ~70K for December and stays under 100K |

Disk: 11 GB free (54% used by `df` after the orchestrator's cleanup).
- **The store is not what's filling it.** `data/snapshots` is 335 MB and grows ~3.9 MB/day (12 MB on a Sunday slate). That is ~2,900 days to fill 11 GB, ~900 at a Sunday-every-day rate.
- Writes inside the 5 worktrees since cloning total ~97 MB: strategy-tests-mainline 48 MB, strategy-tests 30 MB, h5 12 MB, wk15-18 3 MB, this branch 1.5 MB. My scratch dir is 187 MB.
- **Likely cause of the 3 GB / 15 min drop: swap.** `vm.swapusage` shows 5.9 GB of 7.2 GB used. Swap lives on the same APFS container, so it consumes free space. Each session that loads the full store holds ~2.7 GB RSS, and several sessions are doing it in parallel.
- Also on disk: a pending macOS update snapshot (`com.apple.os.update-MSUPrepareUpdate`) and 11 GB in `~/Library/Caches`.
- I deleted nothing.
