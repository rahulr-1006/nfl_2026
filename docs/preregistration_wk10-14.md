# Pre-registration — 2026 Weeks 10–14 holdout

**Status: FINAL (committed 2026-11-11; drafted from 2026-10-17).** Deadline was
**Thu 2026-11-12 20:15 ET** (first Week 10 kickoff, `2026_10_WAS_NYG`). The target
was **before Tue 11-10**, when the Weeks 5–9 result is scored, so that result
can't shape anything here except the two H1/H1b branches written out in advance
in §4. That target was missed by a day. The hypotheses and pass bar have been
committed since 2026-10-17 (last content change 10-23). The only edits made after
the Weeks 5–9 result are this status line, the §6 branch row and §7 step 4. Commit drafts as they change: an earlier git timestamp is stronger
evidence, and the Weeks 5–9 doc lost its timestamp by sitting staged.

Items marked **[DECIDE]** are yours. Everything else is a proposal you can edit
until the commit, and not afterwards (see §6).

---

## 1. What carries over from the Weeks 5–9 pre-registration

Unchanged and incorporated by reference (`preregistration_wk5-9.md`):

- **§3 primary metric:** closing EV = p_close_fair(side) × d_paid − 1 against
  Pinnacle's Shin-devigged close, computed through `bet_log.to_backtest_bets`.
- **§3 pass bar:** conditions 1–6 (n ≥ 30 from ≥ 15 games; mean > 0;
  game-clustered 95% CI lower bound > 0 at 10,000 reps, seed 0; random-side null
  p < 0.05 with the opposite side at its real quote; survival at first re-check
  ≥ 50%; BH q < 0.05 across this document's family).
- **Exclusions:** bad quotes (entry EV > 15%); any market or price region that
  failed its calibration gate (rushing yards; moneyline short underdogs, Pinnacle
  fair .333–.5).

## 2. Data split

| Set | Data | Use |
|---|---|---|
| Fit / calibrate | 2023–24 history | calibration gates (`analysis/train_results_2026-10-04.md` §1–2) |
| **Train** | 2026 Weeks 1–9 (mainlines); Weeks 1–4 for props, plus 5–9 only after the 11-10 unseal | evidence for the freeze (`analysis/train_results_2026-10-17.md`) |
| **Holdout** | Weeks 10–14: Thu 11-12 → Mon 12-14 | scored **once**, on or after **Tue 2026-12-15** |
| Untouched | 2025 season | not used |

**No peeking:** no closing EV, realized ROI, beat rate or hit rate is computed on
holdout weeks for any hypothesis below before 12-15. Operational checks (uptime,
credits, whether the scanner fires, survival) are allowed.

**Report seal (decided 2026-10-17):** `moneyline_ev` logs to the shared
`data/shadow_log.jsonl`, so `decision-report` and `clv-report` would otherwise
show H5's CLV week by week through the holdout. `src/clv/seals.py` withholds
`moneyline_ev` alerts in Weeks 10–14 from every CLV number (the filter is in
`shadow_clv.shadow_alerts_as_bets`) until 2026-12-15. `decision-report` prints how
many alerts it is withholding. Survival stays visible, since it's an allowed
operational check.

## 3. Exploration already done (disclosed)

From `analysis/train_results_2026-10-17.md`:

- moneyline_ev, price > 3.0: closing EV **+5.20% [+2.67, +7.63]**, 68 bets / 25
  games (Weeks 1–5). Weeks 1–4: +5.76%; Week 5 alone: +2.82% on 4 games.
- **The same rule on 2023–24, scored on realized results: −21.6% [−59.5, +20.8],
  81 bets.** They won 16.0% against a 21.7% fair probability. That doesn't refute
  the closing-EV result (the CI is ±40pp), but it is the strongest evidence
  against H5 and is written here before the holdout.
- 2026-10-19 update through Week 6: longshots >3.0 at +4.81% [+2.5, +7.1], 83
  bets / 31 games. 73 of the 83 fired more than 3 days before kickoff. Their
  edge was +3.6% when they fired, Pinnacle then moved +1.2pp toward the bet,
  and the book's own price beat its close 76% of the time. Looked at by
  time-to-kickoff and by book (`analysis/train_results_2026-10-17.md`,
  addendum). **The rule was not changed** because of that look.
- Team-total underdog passing lift 1.337 [1.034, 1.724], a third replication.
- steam, middle and prop_arb are dead on Train. They are not registered.

## 4. Hypotheses

### H5 — Moneyline longshot price vs Pinnacle · CONFIRMATORY

**Shape:** price comparison (soft book vs sharp fair), not probability
estimation.

**Rule:**
- **Spot:** `live_scan.find_positive_ev_spots` exactly as in code on the commit
  date: `EXECUTION_BOOKS`, EV ≥ `DEFAULT_EDGE_THRESHOLD` (2%) vs Pinnacle's
  latest Shin fair, Pinnacle captured within 30 min of the book's price.
- **Region:** price_decimal **> 3.0** only, where the moneyline gate passed.
- **One bet per (game, side):** the earliest alert (`shadow_alerts_as_bets`).
- **Excluded:** entry EV > 15%.
- **Logged** by the running monitor to `data/shadow_log.jsonl` as
  `moneyline_ev`. No new code is in the bet path.

**Train:** see §3. **Expected volume:** ~13 bets/week over ~5 games, so ~65 bets
over ~25 games in five weeks. That clears condition 1 if the Week 1–4 rate holds,
but Week 5 alone came in at 4 games.

**Also reported, not gated:** realized ROI with game-clustered CI, next to the
2023–24 history result, and `clv_probability`.

### H1 / H1b — carried forward only if they pass on 11-10

Both branches are written now, so the 11-10 result picks one mechanically:

- **H1 or H1b PASSES Weeks 5–9:** it re-runs unchanged (M=2pp, E=1%, same code,
  `data/shadow_log_prereg.jsonl`) on Weeks 10–14 as a **replication**, in this
  family.
- **FAILS:** dropped. No re-tuning and no new grid on Weeks 5–9.

### H2 — Team-total correlation · DROPPED (decided 2026-10-17)

The H2 edge is priced as a **same-game parlay**: underdog ML + team over, against
a book that multiplies the vigged legs (`correlated_props.bucket_edge =
lift/(1+vig)^2 − 1`). The lift is a property of the *joint* outcome. Neither leg
alone is mispriced.

- **(a) QB-over proxy, as recommended on 10-04: withdrawn.** An over-only bet
  carries none of the joint lift, so by construction its expected closing EV is
  about −vig. The 10-04 Train result (−5.6% on 16 spots, "roughly the soft books'
  vig") is that prediction coming true, not a sign of a weak edge.
- **(b) Book team-yards market: doesn't exist.** The Odds API's NFL
  `team_totals` / `alternate_team_totals` are points only (checked 2026-10-17).
- **(c) Drop from the confirmatory family: CHOSEN.** The mechanism is
  replicated three times but can't be scored with data this pipeline collects:
  SGP prices aren't in the Odds API, and books' SGP engines price correlation
  themselves.
- **Not adopted, kept for later:** a manual study. For the H2 underdog spots
  in Weeks 10–14, record by hand DraftKings' SGP price for (dog ML + QB pass
  yards over) next to the two single-leg prices. If the SGP price is above
  `naive_parlay_price`, books aren't pricing the correlation and a bettable H2
  exists. If it's below, they are, and H2 is closed.

### Not registered

steam, middle, prop_arb (dead on Train); H3 (calibration gate failed); H4 (no
archived-forecast source).

## 5. Family and correction

BH at q = 0.05 across **{H5} ∪ {whichever of H1, H1b pass on 11-10}**. The
family size is fixed once the 11-10 result is in and is recorded in §6 that day.

## 6. Deviations log

| Date | Change | Reason | Changes bets? |
|---|---|---|---|
| 2026-11-11 | **H1/H1b branch: both FAILED Weeks 5–9, so both are dropped** per §4. No re-tuning, no new grid. Scored with `make prereg-score WEEKS=holdout` (result of record in `preregistration_wk5-9.md` §6, 11-11): each beat Pinnacle's close (H1 +2.22% [+1.62, +2.84]; H1b +1.31% [+0.90, +1.67]) and each failed condition 4, the random-side null on realized ROI. **Family size is fixed at 1: {H5}.** BH at q = 0.05 over one hypothesis is plain p < 0.05. | Recording the branch chosen mechanically by the 11-10 result, as §4/§5 require. | No |
| 2026-12-14 | **Bet counting: as coded, not as written.** §4 says one bet per (game, side), the earliest alert, and names `shadow_alerts_as_bets`. That function keeps one bet per alert key `event\|side\|book`, so the same side alerted at two execution books counts as two bets. Train's 67 bets / 25 games (§7.1) were counted by the code. The primary score, all six pass-bar conditions and BH stay as coded. `prereg_score_wk10.py` now also prints an **EXPLORATORY, not in verdict** block that recomputes conditions 1–5 at one bet per (game, side). Its order is: the > 3.0 region filter, then drop bad quotes (entry EV > 15%), then keep the earliest remaining alert across books. Bad quotes go first because a bad quote is not a bettable alert, so the next valid book's alert stands, matching how the primary path treats other books. Same-timestamp ties go to the book name, alphabetically. That tie-break is neutral on price by design: keeping the best-priced book would flatter the result. The block never feeds the verdict, `family_p` or BH, following the Weeks 5–9 rushing-inclusive line. Fixed before the holdout is unblinded (12-15 00:00 ET); the commit timestamp is the evidence. | The text and the code it names disagree. Found in the 12-14 scoring-readiness review and resolved toward the code the Train evidence used. | No |
| 2026-12-14 | **Fail-closed coverage guard added to `prereg_score_wk10.py`** (`src/clv/coverage.py`). It runs after the blind check and before any number is computed. If any game carrying an H5 leg in the scored weeks has no final score in the static cache, it refuses and names the games and the re-pull command (`make refresh-static`). `--coverage-only` runs just those two checks. It is refusal-only: on fully covered synthetic fixtures, `format_result(score(...))` is byte-identical with and without the guard (golden tests, `tests/test_h5_dry_run.py`). No arithmetic, threshold or date changed. Added before unblinding. | The Weeks 5–9 holdout was scored twice because of a stale cache (`preregistration_wk5-9.md` §6, 11-11), and the cache was stale again from 11-11 to 12-14. | No |
| 2026-12-14 | **Two exclusion rules added to the primary H5 bet set: K (post-kickoff) and S (stale entry quote).** They are declared before the holdout is unblinded (12-15 00:00 ET); the commit timestamp is the evidence. Both apply after the > 3.0 region filter, alongside the bad-quote exclusion, so the primary score and the exploratory per-(game, side) line both see them. **K** drops any leg alerted at or after the game's real kickoff. Real kickoff means `event_start_time` on the event's latest capture as of scoring (`bet_log._kickoff_for`), never the maximum. **S** drops any leg whose entry quote was captured more than 24h before its alert. The entry capture time is the shadow row's own `capture_time` (the market clock of the quote the scanner alerted on). Only rows logged without one fall back to the store's latest capture at or before the alert for the same (event, book, moneyline, side). The scorer prints an EXCLUSIONS line after the verdict with each rule's leg count and game_ids, including zeros. A leg hit by both rules counts under both and is dropped once. | `pit_store.kickoffs_from_store` (MAX `event_start_time`) and `middling.restrict_to_upcoming_events` (first row) read stale pre-flex kickoffs. So the live scanners alerted after the real kickoff on games flexed earlier: `2026_05_CHI_GB`, `2026_11_PIT_PHI`, `2026_12_NE_LAC`, `2026_14_KC_CIN`. Stale August rows could also become the scanner's "latest" quote. An in-game or stale quote was never a bettable pre-game price. `bet_log._kickoff_for`, which defines the close, was always correct. Found by the 12-14 season-review session. | **Yes**: removes legs from the primary bet set. Counts are reported at scoring. |
| 2026-12-14 | **Services outage during the holdout: 2026-11-26 18:02 → 2026-12-03 14:46 UTC (164.7h).** The logs stop; the machine was most likely asleep or off. Of the 16 Week 12 games (latest-capture kickoff), 11 have no capture from any book, Pinnacle included, in their final 48h, and 14 have their last pre-kickoff Pinnacle quote more than 3h before kickoff (3.5h to 103h). The close (`bet_log.to_backtest_bets` → `engine.latest_fair_prob`) is Pinnacle's latest two-sided moneyline quote at or before the event's latest-capture kickoff and has no staleness bound of its own, so for those games it would be the last pre-outage quote. **Rule C (row below, same date) handles this:** a close more than 3h before kickoff is not valid, and such legs leave every close-based condition. Its kickoff is also the pre-outage one, so a schedule change during the outage would be invisible to the store. No scanner ran during the outage, so no H5 alert was logged in it. | Disclosure of a data gap inside the holdout. The as-coded treatment is stated in advance, not chosen after seeing results. | No |
| 2026-12-14 | **Rule C (stale close) added to the primary H5 score.** It is declared before the holdout is unblinded (12-15 00:00 ET); the commit timestamp is the evidence. A leg's close is valid only if Pinnacle's last two-sided moneyline quote at or before the real kickoff (latest-capture `event_start_time`, as for rule K) was captured no more than 3h before it. The bound reuses H6's `MAX_CLOSE_STALENESS`. A Pinnacle close that never existed is not valid either. A leg without a valid close is not dropped: its close-derived values are blanked. It applies after rules K and S, to the primary score and the exploratory per-(game, side) line alike. **Condition → leg set** (bad quotes excluded throughout, as coded): (1) n ≥ 30 from ≥ 15 games: valid-close legs (n counts measurable legs). (2) mean closing EV: valid-close legs. (3) clustered-bootstrap CI and p: valid-close legs. (4) random-side null on realized ROI: valid-close legs, because the null is not close-free: `evaluation.random_bet_benchmark` takes each side's win probability from the close's fair probability. (5) survival: all legs (entry price only). (6) BH: valid-close legs (it reads condition 3's p). Reported only, not in the verdict: realized ROI over all settled legs, stale-close ones included, since the outcome needs no close. The EXCLUSIONS line adds `C_stale_close` with its leg count and game_ids, printed even at 0. | The 2026-11-26 → 12-03 outage leaves 14 of 16 Week 12 games with their last pre-kickoff Pinnacle quote 3.5h to 103h before kickoff. A quote that old is not a closing line, and condition 4's null would also price those games off it. | **Yes**: removes stale-close legs from conditions 1–4 and 6. Counts are reported at scoring. |

## 7. Build order (before the commit)

1. ~~Scorer~~ DONE 2026-10-17: `src/clv/prereg_score_wk10.py`, run as `make
   prereg-score-wk10 [WEEKS=holdout]`. It's a separate module so the Weeks 5–9
   scorer stays untouched. It reuses `score_strategy` (conditions 1–5), prices
   the null's opposite side at the real same-book moneyline quote, and refuses
   Weeks 10–14 before 12-15. Train (Weeks 1–5 played): 67 bets / 25 games,
   +5.34% [+2.82, +7.74], all six conditions pass. That is **in-sample**: it's
   the data that selected H5.
2. ~~Report leak~~ DONE 2026-10-17: sealed (§2).
3. ~~H2~~ DECIDED 2026-10-17: dropped, option (c).
4. ~~After 11-10~~ DONE 2026-11-11: H1/H1b both failed and were dropped; family = {H5} (§6).
5. Commit before 11-12 20:15 ET, earlier if possible.
