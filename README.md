# nfl-clv: Probabilistic Modeling and Market-Efficiency Testing on NFL Prices

An end-to-end data science system that collects point-in-time NFL market prices,
converts them into calibrated probabilities, and tests whether any model or signal
carries information the market does not already have. Every claim is scored
against held-out data, and hypotheses are pre-registered before they are tested.

**Highlights**

- **Live data pipeline**: three always-on services have collected intraday prices from
  six bookmakers since August 2026 into an append-only, point-in-time store, and
  sent 900+ alerts over Weeks 1–9 of the season.
- **Leakage-free by construction**: every read goes through a guard that returns only
  data captured before the decision time, and the test suite fails if any query can
  see the future.
- **Statistical rigor**: game-clustered bootstrap CIs, permutation tests,
  Benjamini–Hochberg FDR control, walk-forward validation, calibration curves and
  CUSUM drift monitoring.
- **Pre-registration**: hypotheses, parameters and pass bars are frozen in writing
  and scored once on unseen weeks by date-locked scorers. Null results stay in the record.
- **Tested**: about 17k lines of Python with 1,076 pytest tests.

---

## The problem

The NFL closing price at a sharp bookmaker (Pinnacle) is one of the most efficient
probability forecasts in sports. That makes realized profit and loss a poor metric:
over a season it is mostly variance. A better yardstick is **closing line value
(CLV)**: did a decision get a better price than the market's final, best-informed
estimate? CLV has far less noise than P&L, so it can tell a real edge from luck
with a sample orders of magnitude smaller (quantified in
[`notebooks/alert_clv_analysis.ipynb`](notebooks/alert_clv_analysis.ipynb) §8).

The project asks one question: **which models and signals beat the closing
probability, and which only look like they do?**

## Pipeline

```mermaid
flowchart LR
    A[The Odds API<br/>6 bookmakers, intraday] --> B[Collector<br/>budget-aware scheduler]
    B --> C[(Point-in-time store<br/>append-only Parquet)]
    N[nflverse<br/>play-by-play, schedules,<br/>player stats 2015-2026] --> F[Features<br/>EPA, Elo family,<br/>weather, rest/travel]
    F --> M[Models<br/>logistic, GBM, Elo<br/>+ isotonic calibration]
    C --> D[Devig<br/>Shin, power,<br/>additive, multiplicative]
    D --> S[Signal scanners]
    S --> L[Alert log<br/>+ SMS]
    C --> BT[Backtester<br/>no look-ahead]
    M --> BT
    L --> E[Evaluation<br/>CLV, clustered bootstrap,<br/>BH-FDR, pre-registered scorers]
    BT --> E
```

1. **Collect**: a cost-aware scheduler polls a paid odds API, polling more densely
   near kickoff, and writes immutable snapshots partitioned by capture date.
2. **Devig**: removes the bookmaker margin to recover fair probabilities. Four methods
   are implemented (multiplicative, additive, power, Shin) and compared empirically.
3. **Model**: team and player Elo variants, EPA-based features, logistic regression
   and gradient boosting baselines, isotonic/Platt calibration, and margin/total
   regressions. All of them are benchmarked against the devigged market probability.
4. **Signal**: scanners flag prices that disagree with the fair probability or with
   other books (cross-book price gaps, correlated props, line movement).
5. **Evaluate**: each alert is logged as a notional $1 decision at its quoted price and
   scored against the close. Strategies go through a fixed go/no-go table and
   pre-registered holdout tests.

## Results

All numbers below come from files in this repo. Most hypotheses failed, and the
failures are reported alongside the successes.

### Historical research (2015–2024 data)

Sources: [`notebooks/model_backtest_results.ipynb`](notebooks/model_backtest_results.ipynb),
[`docs/nfl_clv_case_study.md`](docs/nfl_clv_case_study.md),
[`docs/architecture.md`](docs/architecture.md) §7.

| Result | Finding |
|---|---|
| Survives | **Team Elo** beats an EPA-only win-probability model (Brier 0.221 vs. 0.232). Combining Elo and EPA closes about 57% of the Brier gap between EPA-only and the market. It is the only model comparison that survives Benjamini–Hochberg correction. |
| Survives | **Team-total props**: an underdog-bucket effect that survives a chi-square test, a permutation test and an out-of-sample split. The bet is a same-game parlay no book quotes, so its +7.1% (passing) is the lift net of two legs of vig, not a graded bet. |
| Null | **Out-predicting the market on props**: no detectable edge on 823 real 2024 bets at a 2% EV threshold (48.0% win rate, +0.9% return, 95% CI −6.2% to +8.2%), reproduced bet for bet by the point-in-time backtester. |
| Null | **Feature engineering**: 7 attempts to improve the moneyline model failed, including garbage-time filtering, weather, rest/travel and game-level player Elo. |
| Null | **Devig method choice**: no method beats another on 2,733 games, so Shin stays the default for theoretical reasons. |

**Main takeaway:** the market's built-in margin on props averages 6.29%, and even the
best price across five books has a median expected value of −4.74%. A model has to
out-forecast the market by more than that just to break even, and nothing in the
historical research did.
Signals that exploit *structure* (two books disagreeing, correlated outcomes priced
as independent) don't need a forecasting edge, and every result so far fits that split.

### Live 2026 season: alerts scored against the close (run of 2026-11-03)

Source: [`notebooks/alert_clv_analysis.ipynb`](notebooks/alert_clv_analysis.ipynb).
**Closing EV** = `p_close × price − 1`, the expected return if the devigged close is
the true probability. CIs are game-clustered 95% bootstrap intervals.

| Strategy | Weeks | n | Closing EV [95% CI] | Line moved our way |
|---|---|---:|---|---:|
| prop EV | 1–4\* | 137 | **+2.9%** [+1.6, +4.1] | 27% |
| prop cross-book | 1–4\* | 65 | **+1.2%** [+0.8, +1.6] | n/a (legs cancel) |
| moneyline EV | 1–9 | 121 | +1.9% [−1.2, +4.8] | 36% |
| steam (line movement) | 1–9 | 93 | **−3.4%** [−5.8, −0.9] | 37% |
| middles | 3–8 | 15 | +3.2% [−0.9, +6.7] | 67% |

\* Weeks 5–9 props were sealed for the pre-registered holdout below. Decisions where
the close failed its calibration check, and bad quotes, are excluded.

- **The two CLV measures disagree, and that is the finding.** The market moved away
  from most alerts, but prop alerts started about 5% ahead of fair value and kept
  roughly half of that through the close.
- **Steam signals are reliably negative**: they fire with no edge and lose about 3.5% to the market.
- **P&L is noise.** Detecting a +2% edge takes 3–37 weeks of data on closing EV
  (depending on the strategy) versus more than 50 seasons on realized P&L.

### Pre-registered holdout tests

| Hypothesis | Holdout | Result | Record |
|---|---|---|---|
| H1 / H1b: soft books lag the sharp book's prop moves | 2026 Weeks 5–9 | **FAIL** (both). Each beat the close (H1 +2.22% [+1.62, +2.84]; H1b +1.31% [+0.90, +1.67]) but failed the random-side null on realized return. | [prereg](docs/preregistration_wk5-9.md) §6 |
| H8: wind-driven unders | 2025 season | **FAIL**: +4.4% [−23.7, +31.9], n=48, p=0.354 | [prereg](docs/preregistration_2025_market_bias.md) |
| H5: moneyline longshots | 2026 Weeks 10–14 | Pending, scored on or after 2026-12-15 | [prereg](docs/preregistration_wk10-14.md) |
| H6: Elo vs. the early-week line | 2026 Weeks 11–18 | Pending, scorer locked until 2027-01-12 | [prereg](docs/preregistration_opener_wk11-18.md) |

Each scorer refuses to run before its scoring date (or, for H8, before the document was
marked final), and every change made after a pre-registration was committed is
disclosed in that document's deviations log.

## Tech stack

- **Language**: Python 3.11+
- **Data**: pandas, NumPy, PyArrow/Parquet, Pydantic schemas, nflreadpy (nflverse)
- **Modeling and stats**: scikit-learn, SciPy, custom bootstrap/permutation/FDR toolkit
- **Ops**: APScheduler, requests, macOS launchd services, SMS alerting via Messages.app
- **Quality**: pytest (1,076 tests), ruff, Jupyter and matplotlib for analysis

## Repository layout

| Path | Contents |
|---|---|
| `src/store/` | Point-in-time store and leakage guard, settlement for games and player props, decision log |
| `src/devig/` | Odds conversion and the four devig methods |
| `src/model/` | Elo family, EPA features, logistic/GBM training, calibration, margin and total regressions |
| `src/backtest/` | Backtest engine, strategy modules, and the validation toolkit (season splits, walk-forward folds, permutation tests, BH-FDR, clustered bootstrap) |
| `src/clv/` | CLV metrics, go/no-go report, date-locked pre-registration scorers, holdout seals |
| `src/collect/`, `src/signal/`, `src/notify/` | Live collection, scanners, alerting |
| `src/drift/` | CUSUM and rolling-calibration drift monitor |
| `docs/` | [Architecture map](docs/architecture.md), [project blueprint](docs/nfl_clv_case_study_blueprint.md), [case study (working draft)](docs/nfl_clv_case_study.md), pre-registrations, train-split results |
| `notebooks/` | Live alert analysis, model and backtest results, CLV-tracker validation on a synthetic market |
| `ops/` | launchd service definitions |

## How to run

Requires Python 3.11+ and `make`.

```bash
make install   # creates .venv and installs the package with dev extras
make test      # full test suite; 6 real-data checks skip until `make data` has run
make demo      # end-to-end pipeline (collect -> store -> devig -> decide -> notify)
               # on synthetic prices; no API key or network needed
make data      # pull nflverse data into data/static/ (needed for the notebooks)
```

Other useful targets: `make decision-report` (go/no-go table), `make clv-report`,
`make prereg-score WEEKS=train`, `make audit` (which modules are actually reachable
from a live service). See the `Makefile` for the full list.

**Live collection** needs an [Odds API](https://the-odds-api.com) key in `.env`
(`ODDS_API_KEY`, plus `ODDS_API_KEY_PAID` for props and historical pulls).
`ALERT_PHONE_NUMBER` enables SMS alerts on macOS. The services install with
`make collector-service-install`, `make monitor-service-install` and
`make props-service-install`. The plists in `ops/` contain absolute paths, so edit
them for your machine first.

## Limitations

- **Small samples.** One live season gives dozens of games per holdout window, so most
  confidence intervals are wide and several tests are explicitly underpowered.
- **The close is assumed to be calibrated.** Closing EV is only valid where the close
  is a good probability. Where it failed a calibration check (rushing-yard props,
  short-underdog moneylines) those decisions are excluded rather than corrected.
- **Historical prices are not the sharp book.** 2015–2024 nflverse lines are a
  market-consensus close, so historical work measures calibration, not true CLV.
- **Execution is not modeled.** Alerts are scored at the quoted price. Fills and
  limits are not modeled; a shadow log only checks whether alerted prices survived
  the roughly 35-minute detection latency.
- **Single-machine ops.** The services run under macOS launchd and had about 49 hours
  of downtime during one holdout window (disclosed in the pre-registration).

## Next steps

- Score H5 (2026-12-15) and H6 (after 2027-01-12) exactly as pre-registered.
- Finish the case-study write-up in [`docs/nfl_clv_case_study.md`](docs/nfl_clv_case_study.md).
- Injury cascades (whether related lines lag when a player is ruled out) are a
  documented candidate hypothesis, blocked on a timestamped news source.
