# Runbook: scoring H5 (Weeks 10-14 moneyline longshots), Tue 2026-12-15

Run these from the main repo root, in order. Stop at the first step that fails.
Scoring happens **once** (preregistration_wk10-14.md §2). A refusal is not a
score, so re-running after a refusal is fine. Re-running after a verdict is not.

1. **Wait for MNF to go final.** PIT@JAX (`2026_14_PIT_JAX`) kicks off Mon 12-14
   20:15 ET and should end around 23:30 ET. The scorer stays blind until
   00:00 ET 12-15 anyway. Give nflverse a few hours to publish: morning of 12-15
   is the safe default.
2. **Re-pull the in-season cache** (backs up both files to `.bak-20261215` first):
   `make refresh-static`
   It must end with `every kicked-off game has a final score: cache is current`.
   If it lists `2026_14_PIT_JAX` as not final, nflverse hasn't published yet.
   Wait an hour and re-run. Each run gets its own timestamped backup.
3. **Coverage guard** (blind check + guard only, prints no result):
   `make prereg-coverage-wk10 WEEKS=holdout`
   Expect `coverage OK: all N games carrying an H5 leg ...`. `COVERAGE:` names the
   unsettled games: go back to step 2. `BLINDED:` means it's before 00:00 ET.
4. **Score, once, and keep the output:**
   `make prereg-score-wk10 WEEKS=holdout | tee docs/analysis/h5_holdout_2026-12-15.txt`
   Pass no `--family-p`: the family is {H5}, size 1 (§6, 2026-11-11). Check the
   output says `BH family size 1`, and that all six condition lines print, then
   the `EXCLUSIONS` line (rules K, S, C: counts + games; record them in §6). The
   `EXPLORATORY, not in verdict` block after them (one bet per game and side, §6
   2026-12-14) is reported, never used to decide.
   The scorer runs the guard again internally, so a cache that went stale between
   steps 3 and 4 still refuses.
5. **§6 notes** go in the table in `docs/preregistration_wk10-14.md` §6. The
   counting and coverage-guard rows are already there (2026-12-14). Add:
   (a) the result of record (verdict, n/games, close EV + CI, p, realized ROI vs
   null, survival, and the exploratory line's numbers), with the scoring commit;
   (b) optionally, the flex kickoff audit (draft in this branch's REPORT.md).
   Commit the doc and the tee'd output together, the same day.
6. **What the verdict means for Weeks 15-18** (betting-start rule, decided 10-19):
   - **PASS:** H5 is the one strategy you may bet in Weeks 15-18. Manual only, at
     your 5 accounts (no bots, no exchanges). Only `moneyline_ev` alerts with
     decimal price > 3.0 and entry EV <= 15%, earliest alert per game and side.
     Size from the fixed $100 bankroll at `sizing.py` defaults: max bet $2.00 (2%),
     min $0.10. No top-ups outside your own 2-reload ceiling. Log each bet with
     `make log-bet`. A PASS confirms beating Pinnacle's close. It does not
     confirm realized profit: 2023-24 realized ROI was -21.6% [-59.5, +20.8].
   - **FAIL:** no real bets in Weeks 15-18. That is a valid null result, not a
     reason to re-tune. No new grid and no re-score on Weeks 10-14. H6 (scored
     2027-01-12) is unaffected. Alerts keep logging for CLV as before.

## H6 (opener movement, Weeks 11-18), Tue 2027-01-12

Same shape. H6 takes kickoffs from nflverse (not the store), so step 2 matters
more here: every Weeks 11-18 game needs a final score, or it refuses. Rehearse first:
`.venv/bin/python -m pytest -q tests/test_h6_dry_run.py` (synthetic, scores PASS and FAIL).
1. After the Week 18 games go final: `make refresh-static` (must report current).
2. `make prereg-score-opener | tee docs/analysis/h6_holdout_2027-01-12.txt`
   A `COVERAGE:` refusal lists the games. Re-pull and re-run.
3. §6 of `docs/preregistration_opener_wk11-18.md`: the result row, plus the same
   coverage-guard disclosure as H5.
