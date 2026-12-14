# Strategy tests, 2026-12-14 (branch strategy-tests)

Cards: B1 → C1 + C3 → A2/A4 screen, per the orchestrator's SCOPE.md. The frozen rules are in REPORT.md's Ledger, written before each run. Every number below is reproducible from `scripts/strategy_tests/`.

| Card | Verdict | Key number | Command |
|---|---|---|---|
| B1 passing identity (QB line vs Σ receiver lines) | **KILLED** | 2024 slope +0.015 per SD [−0.057, +0.083], n = 447 / 268 games. Wrong sign. MDE80 ≈ 10pp per SD | `python -m scripts.strategy_tests.b1_passing_identity` |
| C1 mainline move → QB prop lag | **KILLED** | Close EV −4.15% [−5.20, −3.04], n = 74 / 24 games, n_eff ≈ 67. MDE80 ≈ 1.5pp. Realized −4.6%, null p = 0.49 | `python -m scripts.strategy_tests.c1_mainline_prop_lag` |
| C3 edge-decay curve | Descriptive | Best soft price at Pinnacle close: −3.4% to −6.1% in every bin 0-96h; worse at 96h+. Early is not softer | same as C1 |
| A2/A4 dependence screen (lift vs 1.13) | **F1, F3 survive** (screen only, no price) | F1 fav cover × fav RB1 rush over 1.180 [1.135, 1.228]; F3 team pts over × own QB pass TD over 1.371 [1.335, 1.410]. Transport 0/36 for both | `python -m scripts.strategy_tests.a2_dependence_screen [--planted]` |
| A2/A4 killed | F5, F6 | F5 1.045, F6 0.996 pooled (test 2018-24) | same |
| A2/A4 not surviving BH | F2, F4; F7 fails transport | F2 p = 0.135, F4 p = 0.054; F7 2/3 transport points differ | same |

- **BH (m = 9, q = 0.05):** rejects only F1, F3 and F7 (lift > 1.13). See `python -m scripts.strategy_tests.bh_family`.
- **No prereg candidates.** Screen survivors have no SGP price to settle against.
- **Data rules:**
  - 2025 never read.
  - H5 seal enforced.
  - Kickoff = latest-capture `event_start_time`.
  - 2026 Week 12 excluded from closes.
  - V8: one consensus price per player-game.
  - V9: fixed book set, Pinnacle + DK/FD/BetMGM/BetRivers/Caesars.
- **Raw outputs:**
  - `analysis/strategy_tests_2026-12-14_results.json`
  - `analysis/c1_bets_2026-12-14.csv`
  - `analysis/c3_edge_decay_2026-12-14.csv`
  - `analysis/a2_screen_strata_2026-12-14.csv`
