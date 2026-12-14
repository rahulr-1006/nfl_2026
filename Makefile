.PHONY: venv install test lint demo collect collect-once props-poll prereg-score \
	collector-service-install collector-service-uninstall collector-service-status \
	monitor-scan-once monitor-service-install monitor-service-uninstall monitor-service-status \
	middle-scan-once steam-scan-once \
	props-collect props-collect-once \
	props-service-install props-service-uninstall props-service-status clean shadow-report \
	data audit sync-arch prereg-score-wk10 mainline-timeseries team-total-scan-once \
	log-bet clv-report decision-report season-review \
	opener-dev market-bias-dev prereg-score-opener prereg-score-2025 \
	store-cache-status store-cache-clear

VENV := .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

venv:
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip

install: venv
	$(PIP) install -e ".[dev]"

test:
	$(PY) -m pytest -q

# nflverse schedules, play-by-play, player stats etc. into data/static/ (not
# tracked in git). Re-run weekly in season so the current season's results settle.
data:
	$(PY) -m src.features.load_static

# Which src/ modules are actually reachable, and from what (launchd service,
# make target, notebook, tests, or nothing). Run this before believing any
# claim about what is or isn't wired -- see scripts/audit_integration.py.
audit:
	$(PY) scripts/audit_integration.py

# Regenerate docs/architecture.md's Reach column from the audit. Run after any
# wiring change; idempotent, so it is safe to run any time.
sync-arch:
	$(PY) scripts/sync_architecture.py

# Buy a historical mainline TIME SERIES -- real line movement, real credits.
# ALWAYS --dry-run first. Manual and deliberate; never scheduled.
#   make mainline-timeseries ARGS="--dry-run"
#   make mainline-timeseries ARGS="--probe"
#   make mainline-timeseries ARGS="--games 105"
mainline-timeseries:
	$(PY) -m src.collect.mainline_historical $(ARGS)

lint:
	$(PY) -m ruff check src tests

# Walks the whole live pipeline (pull -> store -> compare -> decide ->
# notify) on made-up odds -- no API call, no credits spent, sends a real
# (clearly-labeled DEMO) text if ALERT_PHONE_NUMBER is set in .env. See
# src/demo_pipeline.py for what to tweak.
demo:
	$(PY) -m src.demo_pipeline

collect:
	$(PY) -m src.collect.run

collect-once:
	$(PY) -m src.collect.run --once

# Player props (src/collect/props.py): PREPPED, NOT ACTIVE as of 2026-08-17
# -- live-checked and confirmed NFL props aren't posted this far before
# kickoff (only DraftKings, one market, no Pinnacle). Don't run this on a
# schedule; it's here so it's ready once props actually start filling in.
# Defaults to games in the next 7 days; pass a different day count as an
# arg, e.g. `make props-poll ARGS=3`.
props-poll:
	$(PY) -m src.collect.props $(ARGS)

# Automated, budget-aware live props polling (src/collect/props_scheduler.py) --
# unlike props-poll above (manual, polls everything in the window at once),
# this schedules two real polls per event (entry near when props post, close
# near kickoff) and persists per-event state so it never re-polls a finished
# event. Uses ODDS_API_KEY_PAID, NOT ODDS_API_KEY -- a separate credit pool
# from the mainline collector's free tier, deliberately, so props polling
# can never starve the collector's own dense pre-kickoff CLV polling. See
# src/collect/props_budget.py's module docstring for the full reasoning.
props-collect:
	$(PY) -m src.collect.props_run

props-collect-once:
	$(PY) -m src.collect.props_run --once

# Real-season collector as a persistent background service (macOS launchd),
# so it survives terminal closes, sleep, and reboots -- `make collect` alone
# blocks in the foreground and dies with the terminal. Source of truth for
# the plist is ops/com.nflclv.collector.plist (checked into git); these
# targets just install/remove the copy launchd actually reads from.
COLLECTOR_AGENT := $(HOME)/Library/LaunchAgents/com.nflclv.collector.plist

collector-service-install:
	mkdir -p logs
	cp ops/com.nflclv.collector.plist $(COLLECTOR_AGENT)
	launchctl bootstrap gui/$$(id -u) $(COLLECTOR_AGENT)
	@echo "installed and started -- check with 'make collector-service-status'"

collector-service-uninstall:
	launchctl bootout gui/$$(id -u)/com.nflclv.collector || true
	rm -f $(COLLECTOR_AGENT)

collector-service-status:
	launchctl list | grep com.nflclv.collector || echo "not running"
	@echo "--- last 20 log lines ---"
	tail -n 20 logs/collector.log 2>/dev/null || echo "(no log yet)"

# Live +EV monitor (src/notify/): scans the real-season store for
# execution-book prices that beat Pinnacle's fair value and texts about
# them. Reads local files only -- no Odds API cost, runs independently of
# and more often than the collector. Needs ALERT_PHONE_NUMBER in .env to
# actually send anything; without it, it scans and logs in dry-run mode.
monitor-scan-once:
	$(PY) -m src.notify.monitor_run

# Middling (src/backtest/): checks the real-season store for spread/total
# lines that have moved enough over time to open a genuine middle window.
# Manual only, deliberately no launchd service yet -- real movement takes
# days to accumulate this early in the pre-season window, and this
# strategy has zero live track record to trust with an unattended alert
# channel yet. Reads local files + the cached 2015-2024 parquet only, no
# Odds API cost.
middle-scan-once:
	$(PY) -m src.backtest.middle_scan

# Steam detection (src/backtest/): checks the real-season store for
# synchronized, same-direction line movement across multiple books at once,
# and flags any real execution book that hasn't joined the move yet. Same
# manual-only reasoning as middle-scan-once -- real synchronized movement
# takes time to accumulate, zero live track record yet.
steam-scan-once:
	$(PY) -m src.backtest.steam_scan

# Team-total O/U vs moneyline (src/signal/): the one correlated-props edge that
# survived an honest out-of-sample split. Manual only, same reasoning as
# middle-scan-once and steam-scan-once -- validated in backtest, zero live
# track record. Local parquet only, no Odds API cost.
team-total-scan-once:
	$(PY) -m src.signal.team_total_scan

# Shadow execution log: did alerted prices survive the ~35min detection latency?
# Store-only, 0 credits. The monitor populates it automatically; this re-checks
# open alerts on demand and prints the survival report.
shadow-report:
	$(PY) -m src.signal.shadow_log

# Record a bet you actually placed. WITHOUT THIS, CLV CANNOT BE COMPUTED FOR
# ANY REAL BET -- CLV needs an entry price and nothing else stores one.
# Append-only; corrections are new rows, never edits. Example:
#   make log-bet ARGS="--event-id 2026_01_KC_LAC --market moneyline --side home \
#       --book draftkings --price -110 --stake 2 --strategy moneyline_ev"
log-bet:
	$(PY) -m src.store.bet_log $(ARGS)

# CLV over ALERTS THAT WERE NEVER BET -- the measurement for a deliberate
# no-bet observation window, when data/bet_log.jsonl is empty and season-review
# therefore has nothing to read. Store-only, 0 credits.
clv-report:
	$(PY) -m src.clv.shadow_clv

# THE GO/NO-GO TABLE: one row per strategy, one verdict each, against a bar
# fixed on 2026-09-14 before the Week 2/3 data existed (n>=30, beat_rate>50%,
# mean_clv>0). This is the artifact the end-of-September decision is made from --
# run it, read the verdict column, and do not re-derive the numbers by hand.
#
# Two things it does that clv-report and shadow-report cannot:
#   - scores prop_arb on CAPTURABILITY, not CLV. An arb is market-neutral by
#     construction so its mean_clv ~ 0 is the predicted value; the CLV bar would
#     retire it for a mathematically guaranteed reason.
#   - measures survival at the FIRST re-check, not the last. shadow-report's
#     number is a 4-6 hour horizon, which is not the actionable question.
# Store-only, 0 credits.
decision-report:
	$(PY) -m src.clv.decision_report

# H1/H1b against preregistration_wk5-9.md's pass bar. `--weeks holdout` refuses to
# run before 2026-11-10; Train (weeks 1-4) is always allowed.
prereg-score:
	$(PY) -m src.clv.prereg_score --weeks $(or $(WEEKS),train)

prereg-score-wk10:
	$(PY) -m src.clv.prereg_score_wk10 --weeks $(or $(WEEKS),train)

# H6 development: Elo vs Pinnacle's T-120h moneyline on 2024 + 2026 Weeks 1-9.
# Store-only, 0 credits. preregistration_opener_wk11-18.md §3.
opener-dev:
	$(PY) -m scripts.opener_dev

# H6 holdout (Weeks 11-18). Refuses before 2027-01-12 ET.
prereg-score-opener:
	$(PY) -m src.clv.prereg_score_opener

# H7/H8 development on 2015-2024 nflverse lines. Never reads 2025.
market-bias-dev:
	$(PY) -m scripts.market_bias_dev

# H8 on 2025 at real Pinnacle closes. Refuses until
# preregistration_2025_market_bias.md is FINAL; needs
# `python -m scripts.pull_2025_wind_closes --spend` (~1,029 paid credits) first.
prereg-score-2025:
	$(PY) -m src.clv.prereg_score_2025

# Weekly in-season health check over the live bet log: CLV + drift CUSUM +
# bettability -> continue/monitor/retire, segmented per strategy.
season-review:
	$(PY) -m src.backtest.season_review

MONITOR_AGENT := $(HOME)/Library/LaunchAgents/com.nflclv.monitor.plist

monitor-service-install:
	mkdir -p logs
	cp ops/com.nflclv.monitor.plist $(MONITOR_AGENT)
	launchctl bootstrap gui/$$(id -u) $(MONITOR_AGENT)
	@echo "installed and started -- check with 'make monitor-service-status'"

monitor-service-uninstall:
	launchctl bootout gui/$$(id -u)/com.nflclv.monitor || true
	rm -f $(MONITOR_AGENT)

monitor-service-status:
	launchctl list | grep com.nflclv.monitor || echo "not running"
	@echo "--- last 20 log lines ---"
	tail -n 20 logs/monitor.err.log 2>/dev/null || echo "(no log yet)"

# The monitor's on-disk store cache (src/store/store_cache.py). It maintains
# itself -- these are for inspecting it, or forcing a rebuild on the next tick.
store-cache-status:
	$(PY) -m src.store.store_cache status

store-cache-clear:
	$(PY) -m src.store.store_cache clear

PROPS_AGENT := $(HOME)/Library/LaunchAgents/com.nflclv.props.plist

props-service-install:
	mkdir -p logs
	cp ops/com.nflclv.props.plist $(PROPS_AGENT)
	launchctl bootstrap gui/$$(id -u) $(PROPS_AGENT)
	@echo "installed and started -- check with 'make props-service-status'"

props-service-uninstall:
	launchctl bootout gui/$$(id -u)/com.nflclv.props || true
	rm -f $(PROPS_AGENT)

props-service-status:
	launchctl list | grep com.nflclv.props || echo "not running"
	@echo "--- last 20 log lines ---"
	tail -n 20 logs/props.log 2>/dev/null || echo "(no log yet)"

clean:
	rm -rf $(VENV) .pytest_cache **/__pycache__

# --- season-review-wk14 ---
# Season scoreboard over the SMS alerts (the bets of record), Weeks 1-14 by
# default: CLV [game-clustered CI], realized flat-stake ROI vs the random-side
# null, CUSUM drift, decision-report verdict, and a pregame-only CLV split that
# drops legs priced after kickoff. Sealed legs stay out (src/clv/seals.py).
# Reads the local store only: no Odds API cost. ~2.5 min.
season-review-alerts:
	$(PY) -m src.backtest.season_review --alerts --max-week $(or $(MAX_WEEK),14)
.PHONY: season-review-alerts

# Execute every notebook headless against this checkout (temp copies; outputs
# never written back). Slow; excluded from `make test` by pyproject addopts.
test-notebooks:
	$(PY) -m pytest -q -m notebooks tests/test_notebooks.py
.PHONY: test-notebooks

# --- h5-scoring-readiness ---
.PHONY: refresh-static prereg-coverage-wk10

# In-season only, never scheduled: re-pull schedules_2026_2026 + player_stats_2026_2026,
# each backed up to .bak-YYYYMMDD first, then report which weeks gained results, which
# kickoffs moved, and which kicked-off games still have no final score. Every prereg
# scorer refuses (COVERAGE:) until the cache covers its bet-carrying games.
refresh-static:
	$(PY) -m src.features.refresh_static

# H5 blind check + static-cache coverage guard only; prints no result.
prereg-coverage-wk10:
	$(PY) -m src.clv.prereg_score_wk10 --weeks $(or $(WEEKS),train) --coverage-only

# --- wk15-18-prereg ---
# Train run for preregistration_wk15-18.md: team_total_scan replayed on Weeks 1-14.
# ~7 min on first run; CACHE=1 reuses data/analysis/team_total_replay_2026_wk1-14.parquet.
.PHONY: train-wk15-18 prereg-score-wk15
train-wk15-18:
	$(PY) -m scripts.train_wk15_18 $(if $(CACHE),--cache,)

# Date-blinded: WEEKS=holdout refuses before 2027-01-12 ET. As drafted it registers nothing.
prereg-score-wk15:
	$(PY) -m src.clv.prereg_score_wk15 --weeks $(or $(WEEKS),train)
