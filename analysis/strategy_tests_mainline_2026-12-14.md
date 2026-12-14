# Strategy tests, mainline: E1 -> A3 -> E2 -> B4 (2026-12-14)

The ledger (split, metric, pass bar, kill rule) is in REPORT.md and was written before any outcome was read.
All nflverse lines are a **consensus close**, not a Pinnacle or bettable price. 2025 was never loaded.

## E1: key-number margin model

`src/model/margin_dist.py`. It uses a discretised Normal(mu = spread, sigma by total bucket) times symmetric
per-|k| key multipliers, fit by iterative scaling, with each total bucket shrunk toward the pooled ratio
(pseudo-count 50, the declared default, not tuned).
Fit 2015-2021 (n = 1,889), test 2022-2024 (n = 854). Run it with `.venv/bin/python -m scripts.strategy_tests.e1_key_number_margin`.

- sigma by total bucket (<41, 41-47.5, >=48): 13.24 / 12.90 / 12.74. Pre-2015: 13.12 / 13.72 / 13.70.
- Multipliers (41-47.5 bucket): |k| = 3 -> 2.10, 7 -> 1.50, 6 -> 1.21, 10 -> 0.92, 14 -> 1.31, 0 (tie) -> 0.26.
  Pre-2015: 3 -> 2.46, 7 -> 1.82. The key spikes were sharper before the 2015 PAT move.

| Favourite margin == k (test) | Observed | E1 predicted [95% PB interval] | Normal predicted | |
|---|---|---|---|---|
| 3 | 84 | 66.7 [51.3, 82.1] **OUT (just above)** | 25.3 [15.6, 35.0] OUT | |
| 7 | 48 | 44.9 [32.1, 57.7] inside | 25.2 OUT | |
| 6 | 42 | 34.0 inside | 25.4 OUT | |
| 14 | 29 | 31.9 inside | 20.2 OUT | |
| 10 | 26 | 30.6 inside | 23.7 inside | |

- Alt-rung Brier (15 rungs, fav margin > |s| + d, d = -7..+7): E1 0.22516 vs Normal 0.22568.
  The diff is -0.00051 [-0.00169, +0.00062] (paired game bootstrap): **the CI includes 0.**
- Exact-margin log loss: E1 3.834 vs Normal 3.944, diff -0.110 nats [-0.147, -0.073]. E1 is clearly better on the shape.
- Era check: the pre-2015 fit applied to 2022-24 is worse than the 2015-21 fit by +0.00068 Brier [-0.00000, +0.00138],
  which is borderline.
- Rung calibration: **both** models under-predict favourites at the negative offsets on 2022-24.
  At d = -7 the realised rate is 0.741, E1 predicts 0.698 and Normal 0.699. That is a location effect (favourites beat
  the consensus spread by more than it implied in 2022-24), not a shape effect. E1 matches the positive offsets better
  (d = +4: realised 0.327, E1 0.339, Normal 0.371).

**Verdict: KILLED as a drop-in replacement under the ledger bar.** (a) misses at 3 (84 observed vs upper 82.1) and
(b) has a CI that includes 0. Power: the rung-Brier SE is ~0.00058, so the MDE at 80% power is ~0.0016 Brier. The
rung test cannot see a shape fix this small, because most rungs are not on a key number.
**Honest nuance:** on push probabilities the Normal is badly wrong (25 predicted vs 84 observed pushes at 3), and E1
is far better on every key number and on exact-margin log loss. For anything that prices a push or a window touching
3 or 7 (middles, half-point buys, Wong legs crossing 3 and 7), E1 is the better tool. The ledger's metric (b) was the
wrong primary metric for that use, and I record that rather than re-scoring. Downstream cards report Normal as primary
(per the ledger) and E1 as a sensitivity. Live middling pricing is untouched.

## A3: spread x total by stratum

Run it with `.venv/bin/python -m scripts.strategy_tests.a3_spread_total_strata`. Dev 1999-2021 (6,106 games with a non-zero spread);
holdout 2022-2024 (854). Pushes on either leg are dropped per pair. One row per game, so n_eff = n.

- Pooled (fav covers & over): dev lift 1.009 [0.982, 1.036] (n = 5,847). Holdout 0.982 [0.910, 1.055].
  This replicates nfl-sgp-model's "near independent" result.
- 24 strata were declared; 16 had >= 100 dev games, giving **32 tests**. **0 BH rejections.** The smallest p was 0.131;
  the largest lift was 1.098 [0.889, 1.317] (0.20-0.30 | T<41 | div). No dev survivor means no holdout test.
- Per-stratum MDE at 80% power ranges from 0.09 to 0.32 lift. The best-powered strata (n of about 900) can rule out
  lifts above ~1.10, which is about the 1.098 a -110 2-leg parlay needs. Thin strata cannot.
- **Design flaw, recorded:** crossing r with total bucket and the div flag left every r >= 0.30 cell under 100 games,
  so the hypothesis's own target stratum was never tested. A post-hoc r-only view (exploratory, **not** a pass route,
  not in the BH family) shows dev r >= 0.30: lift 1.053 [0.922, 1.190], n = 240, p = 0.25. Holdout: 1.385
  [0.81, 2.18], n = 27. That is noise-level, and the direction is the hypothesised one.
- **Side check (Paul & Weinbach REPL):** unders on totals >= 47.5 in 2015-2024 went 441/855 = 51.6% [48.2, 54.9]
  against a 52.38% break-even (P&W 1979-2000: 58.7%). **Does not replicate** (MDE80 is 4.8 pp, so a 58.7% rate would
  have been visible). The split was 2015-21 50.8%, 2022-24 54.1% [47.1, 61.0].

**Verdict: KILLED.** No stratum survives. Spread x total stays a control family in A2, and E3 is not run.

## E2: Wong teasers (2-team, 6 pt)

Run it with `.venv/bin/python -m scripts.strategy_tests.e2_wong_teasers`. Legs: fav -7.5/-8/-8.5 -> -1.5..-2.5, and dog
+1.5/+2/+2.5 -> +7.5..+8.5, on nflverse **consensus** closes. That is not the line you can actually tease. A push on
the teased number counts as a loss. A game yields at most one Wong leg, so legs are independent and n_eff = n.
EV = p^2 x d - 1. Per-leg break-even: -110 0.7237, -120 0.7385, -130 0.7518.

| Era | n | Per-leg win [Wilson 95%] | EV -110 / -120 / -130 |
|---|---|---|---|
| 1999-2014 | 648 | 0.725 [0.690, 0.758] | +0.4% / -3.6% / -6.9% |
| **2015-2021 dev** | 427 | **0.780 [0.738, 0.817]** | +16.1% / +11.5% / +7.6% |
| **2022-2024 holdout** | 223 | **0.735 [0.674, 0.789]** | +3.3% / -0.8% / -4.3% |
| 2026 Wk 1-9, nflverse close | 42 | 0.762 [0.615, 0.865] | +10.8% / +6.4% / +2.7% |
| 2026 Wk 1-9, execution books (DK/FD/MGM/BR/CZR close, 1 per game-side, from 189 book-legs) | 53 | 0.736 [0.604, 0.836] | +3.4% / -0.7% / -4.2% |

- Holdout fav legs: 0.645 [0.521, 0.753] (n = 62). Dog legs: 0.770 [0.699, 0.828] (n = 161).
  Dev showed fav 0.781 and dog 0.779. The fav-leg drop is in the holdout only, and it is noisy (MDE80 0.17).
- By total bucket (dev): T<41 0.733 (n = 45), T41-47.5 0.811 (n = 244), T>=48 0.739 (n = 138). The practitioner claim
  that "low totals are better" does **not** show up in 2015-2024. It did hold in 1999-2014 (0.752 vs 0.655 at T>=48).
- E1 calibration of the leg probability on the holdout: E1 predicted 0.714 (Brier 0.1932) and Normal predicted 0.676
  (Brier 0.1982), against 0.735 realised. E1 is closer because the teased windows cross 3 and 7, which is exactly
  where Normal under-counts. Both under-predict.
- **Verdict per price (ledger rule):**
  - **-110: PASS.** The dev CI lower bound is 0.738, above 0.7237, and the holdout is 0.735, at or above 0.7237.
  - -120: INCONCLUSIVE. The dev CI lower bound is 0.738, just under 0.7385, and the holdout is 0.735, under it.
  - -130: INCONCLUSIVE. Not killed: the CI upper bound is 0.817, above the break-even.
- **Planted-edge recovery** (`common.planted_leg_recovery`, leg probabilities from
  `synthetic_market.simulate_true_probability_path`, n = 427 + 223, 400 reps): the same pass rule fires 0.25% of the
  time at p = BE (false positive), 24% at BE + 3 pp, and 73% at p = 0.78 (the dev rate). The rule recovers an edge of
  the dev size and seldom fires on none.
- Power: holdout MDE80 is 8.3 pp per leg. The holdout cannot distinguish 0.735 from the 0.724 break-even. The pass
  rests on dev 2015-21, a period whose Wong results were publicly known before this test. It was not a blind sample.

**Verdict: PASS at -110 only, and thin. It is a PREREG CANDIDATE, not a bet.** Big caveats: (1) a 2-team 6-pt at -110
must actually be on offer at one of the five books, which I could not check here. Most US books price it at
-120 or worse, where the card is INCONCLUSIVE. (2) Consensus close is not the teasable line. The execution-book
replication (0.736, n = 53) is the honest 2026 number, and it sits at break-even.

## B4: ML vs spread coherence, short dogs (fair dog ML 0.333-0.50)

Run it with `.venv/bin/python -m scripts.strategy_tests.b4_short_dog_coherence`. Shin devig on both ML and spread odds. Ties are
dropped. One row per game, so n_eff = n. Spread-implied win probability = P(dog margin > 0 | no tie) from the margin
model: Normal is primary (E1 was killed as a drop-in) and E1 is the sensitivity. Dev is scored with margin models fit on
1999-2014, so it stays out of sample. Store reads use the latest-capture kickoff (see the ledger note).

**Pipeline check:** Pinnacle 2023-24 reproduces the 10-04 gate exactly: 338 games, fair 0.413, realised 0.349.
(A first run had the home-dog win flag inverted. The reproduction check caught it before any verdict was read.)

| Set | n | Fair dog ML | Dog win | (i) ML - win [95%] | (ii-a) cover - fair cover | (ii-b) win - spread-implied (Normal) | spread-implied - ML |
|---|---|---|---|---|---|---|---|
| **DEV nflverse 2015-22** | 1,154 | 0.412 | 0.445 | **-0.033 [-0.062, -0.004]** | +0.033 [+0.003, +0.062] | +0.027 [-0.002, +0.056] | +0.006 [+0.005, +0.007] |
| nflverse 2023-24 (confirm) | 333 | 0.415 | 0.357 | +0.058 [+0.007, +0.109] | -0.039 [-0.093, +0.014] | -0.054 [-0.105, -0.003] | -0.004 |
| Pinnacle 2023-24 (discovery) | 338 | 0.413 | 0.349 | +0.064 [+0.015, +0.115] | -0.047 [-0.102, +0.006] | **-0.066 [-0.117, -0.017]** | +0.002 [-0.000, +0.004] |
| Pinnacle 2026 Wk 1-9 | 84 | 0.408 | 0.357 | +0.051 [-0.054, +0.150] | -0.107 [-0.208, +0.002] | -0.055 [-0.154, +0.050] | +0.004 |

(iii) Fav ML when spread-implied fav > ML fair fav:
- Dev: n = 497, ROI -5.6% [-13.4, +2.1], random-side null percentile 0.24.
- 2023-24 Pinnacle: n = 157, ROI +6.7% [-6.7, +20.2], percentile 0.88.
- 2026: n = 37, ROI +12.2% [-15.3, +37.8].

**Verdict: KILLED, on two independent kill rules.**
1. **(i) fails on dev.** On 2015-2022 the ML close *under*-rated short dogs by 3.3 pp (CI excludes 0 the other way).
   The 2023-24 "overrated by 6 pp" result is a period effect, not a stable ML bias. MDE80 on dev is 4.1 pp.
2. **The spread market shows the same miscalibration.** Spread-implied and ML-fair probabilities agree to within 0.2-0.6 pp
   in every set (the CI on that difference is about +/-0.2 pp), so the two markets are *coherent*. Wherever the ML
   is off (2023-24), the spread-implied probability is off by the same amount (-6.6 pp). Krieger-Shank's ML-specific gap
   does not appear on NFL closes. The "bet the fav ML where spread > ML" rule picks on a ~0.5 pp discrepancy, well
   below the vig.

2026 Weeks 1-9 has the same sign as 2023-24 (dogs 0.357 vs 0.408 fair), but the CI spans 0 (MDE80 15 pp), and the
spread-implied probability is just as wrong there, so it is market-wide either way. FL-GLM was not tried: the card died
before that step.
