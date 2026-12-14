"""In-season strategy review: is each live strategy still working, and when
should one be retired?

**The gap this closes.** Nothing in this project re-checked anything during a
season. Strategies were validated once on historical data and then run
indefinitely -- but books patch inefficiencies, and the whole premise of
`src/drift/monitor.py` (built long ago, wired to nothing until now) is that an
edge dies before the bankroll makes it obvious. Sharp bettors re-evaluate
continuously; this module is that loop.

**A decayed edge is a real finding, not a failure** -- provided the decay is
*recorded*. The failure mode this guards against is quietly continuing to bet a
strategy whose edge is gone, or quietly dropping one without noting that it
worked first.

## What it combines (all existing pieces, nothing reimplemented)

- `src/backtest/evaluation.py` -- is it still *bettable* (ROI, proportion bet,
  bootstrap CI, random-side null)?
- `src/clv/metrics.py` + `src/backtest/clv_portfolio.py` -- CLV level and beat
  rate, segmented so props and mainline are never pooled.
- `src/drift/monitor.py` -- CUSUM on the CLV series: has performance shifted in a
  *sustained* way rather than wobbled?

## Two constraints that shape this, stated plainly

1. **Live data only.** CLV needs an entry price and a close; every historical
   pull in this project is a single near-kickoff snapshot, so there is no
   historical CLV to review. This operates on live 2026 collection as it accrues
   and on synthetic series before then -- it cannot be backfilled.
2. **Early-season verdicts are weak by construction.** A handful of bets cannot
   distinguish a dead edge from variance. `MIN_BETS_FOR_VERDICT` gates the
   recommendation, and `review_strategy` reports `insufficient_data` rather than
   guessing -- deliberately, because the cost of retiring a good strategy on
   noise is symmetric with the cost of keeping a dead one.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.backtest.clv_portfolio import bets_to_frame
from src.backtest.engine import BacktestBet
from src.backtest.evaluation import evaluate_strategy
from src.clv.metrics import beat_rate
from src.drift.monitor import cusum, first_flag_index, rolling_mean_clv
from src.store.pit_store import PointInTimeStore

log = logging.getLogger(__name__)

# Below this, a verdict is noise. Not tuned on data -- chosen so a single bad
# week cannot retire a strategy, since with ~16 games/week a real props strategy
# accumulates this within a few weeks while a cold streak does not reach it.
MIN_BETS_FOR_VERDICT = 50
DEFAULT_CLV_WINDOW = 25
# Bets used to establish the strategy's own baseline CLV before drift detection
# starts. See `_detect_decay` for why a fixed target of 0.0 is wrong here.
DEFAULT_BASELINE_BETS = 30
# CUSUM allowance/threshold in CLV probability units. CLV moves in single-digit
# thousandths per bet, so `drift` absorbs ordinary wobble and `threshold` takes a
# sustained run to cross. See `src/drift/monitor.py::cusum` for the mechanics.
DEFAULT_CUSUM_DRIFT = 0.002
DEFAULT_CUSUM_THRESHOLD = 0.05

CONTINUE, MONITOR, RETIRE, INSUFFICIENT = "continue", "monitor", "retire", "insufficient_data"


@dataclass(frozen=True)
class StrategyReview:
    strategy: str
    n_bets: int
    mean_clv: float | None
    clv_beat_rate: float | None
    recent_mean_clv: float | None
    drift_flagged: bool
    drift_first_index: int | None
    roi: float | None
    bettable: bool
    recommendation: str
    reason: str

    def to_dict(self) -> dict:
        return {**self.__dict__}


def _clv_series(frame: pd.DataFrame, clv_column: str) -> np.ndarray:
    """CLV in decision order, dropping unmeasurable bets.

    Order matters: CUSUM is a *sequential* detector, so feeding it an unsorted
    series would scramble the very thing it looks for.
    """
    ordered = frame.sort_values("decision_time")
    return ordered[clv_column].dropna().to_numpy()


def _detect_decay(
    clv: np.ndarray, baseline_bets: int, drift: float, threshold: float
) -> tuple[bool, int | None, float | None]:
    """Has CLV shifted *downward* from this strategy's OWN established baseline?

    Two design points, both of which a naive implementation gets wrong (and this
    module did, until its tests caught it):

    1. **The CUSUM target is the strategy's own early-period mean CLV, not 0.0.**
       Against a fixed target of zero, a *consistently profitable* strategy
       accumulates upward and trips the detector -- flagging the edge working as
       if it were the edge dying. Drift means "different from how it was", so the
       baseline has to be what it was.
    2. **Only the LOWER arm counts.** `cusum` flags shifts in either direction;
       a sustained move *above* baseline is a strategy improving, which is not a
       retirement signal. Decay is specifically the lower arm crossing.

    Returns `(decayed, first_index_in_full_series, baseline)`. With fewer than
    `baseline_bets + 1` observations there is nothing to compare against yet, so
    it reports no decay rather than guessing.
    """
    if clv.size <= baseline_bets:
        return False, None, (float(clv.mean()) if clv.size else None)

    baseline = float(clv[:baseline_bets].mean())
    _upper, lower, _flagged = cusum(clv[baseline_bets:], target=baseline, threshold=threshold, drift=drift)
    decayed_arr = lower < -threshold
    idx = first_flag_index(decayed_arr)
    return bool(decayed_arr.any()), (idx + baseline_bets if idx is not None else None), baseline


def review_strategy(
    bets: Sequence[BacktestBet] | pd.DataFrame,
    strategy: str = "all",
    clv_column: str = "clv_probability",
    window: int = DEFAULT_CLV_WINDOW,
    min_bets: int = MIN_BETS_FOR_VERDICT,
    baseline_bets: int = DEFAULT_BASELINE_BETS,
    cusum_drift: float = DEFAULT_CUSUM_DRIFT,
    cusum_threshold: float = DEFAULT_CUSUM_THRESHOLD,
    random_state: int | None = 0,
) -> StrategyReview:
    """Full health check on one strategy's live bets.

    The recommendation is deliberately conservative in both directions:
    - `insufficient_data` below `min_bets` -- no verdict is better than a wrong one.
    - `retire` only when CUSUM flags a sustained shift AND recent CLV has actually
      gone negative. Either alone is not enough: a CUSUM flag can fire on an
      *upward* shift, and a negative window can be a cold streak.
    - `monitor` when exactly one of those two is true.
    """
    frame = bets if isinstance(bets, pd.DataFrame) else bets_to_frame(bets)

    if frame.empty:
        return StrategyReview(strategy, 0, None, None, None, False, None, None, False,
                              INSUFFICIENT, "no bets")

    clv = _clv_series(frame, clv_column)
    n = len(frame)

    mean_clv = float(clv.mean()) if clv.size else None
    clv_beat = beat_rate(clv) if clv.size else None
    rolling = rolling_mean_clv(clv, window) if clv.size else np.array([])
    recent = float(rolling[-1]) if rolling.size else None

    flagged, first_flag, _baseline = _detect_decay(clv, baseline_bets, cusum_drift, cusum_threshold)

    # Bettability needs GRADED bets with a usable fair probability. Column
    # presence is not enough: a pending bet carries fair_prob=None (no Pinnacle
    # anchor yet) and won=None (game not played), and `expected_value` raises
    # TypeError comparing None. Found by a paper run 2026-08-23 -- before the
    # columns existed this branch was skipped entirely, so adding them turned a
    # silent no-op into a crash that would have hit `make season-review` the
    # first week a real pending bet was in the log.
    roi, bettable = None, False
    required = {"fair_prob", "price_decimal", "won"}
    if required.issubset(frame.columns):
        scorable = frame.dropna(subset=list(required))
        if len(scorable):
            report = evaluate_strategy(
                scorable, min_bets=min(min_bets, len(scorable)), random_state=random_state
            )
            best = report["best_threshold"]
            roi = float(best["roi"]) if best else None
            bettable = report["verdict"] == "bettable edge"

    if n < min_bets:
        rec, reason = INSUFFICIENT, f"{n} bets < {min_bets} needed for a verdict"
    elif flagged and recent is not None and recent < 0:
        rec, reason = RETIRE, "sustained drift AND recent CLV negative"
    elif flagged:
        rec, reason = MONITOR, "drift flagged but recent CLV still positive"
    elif recent is not None and recent < 0:
        rec, reason = MONITOR, "recent CLV negative but no sustained drift yet"
    else:
        rec, reason = CONTINUE, "no drift, recent CLV holding"

    return StrategyReview(strategy, n, mean_clv, clv_beat, recent, flagged, first_flag, roi, bettable, rec, reason)


def review_all(
    bets: Sequence[BacktestBet] | pd.DataFrame,
    segment_column: str = "market",
    **kwargs,
) -> pd.DataFrame:
    """One review row per strategy segment.

    Segments rather than pools for the same reason `clv_portfolio.clv_by_segment`
    does: this project's validated edges are prop-adjacent, and a pooled verdict
    would let a healthy strategy mask a dying one.

    Selects group rows by position, not `== segment` -- a NaN segment key
    (mainline bets have `prop_stat=None`) never matches itself by equality, which
    silently emptied groups before this was fixed in `clv_portfolio`.
    """
    frame = bets if isinstance(bets, pd.DataFrame) else bets_to_frame(bets)
    if frame.empty:
        return pd.DataFrame(columns=[f.name for f in StrategyReview.__dataclass_fields__.values()])

    rows = []
    for segment, group in frame.groupby(segment_column, dropna=False):
        label = "unknown" if pd.isna(segment) else str(segment)
        rows.append(review_strategy(group, strategy=label, **kwargs).to_dict())
    return pd.DataFrame(rows).sort_values("n_bets", ascending=False).reset_index(drop=True)


def format_review_summary(reviews: pd.DataFrame) -> str:
    """Human-readable digest, ordered so anything needing action is first --
    this is meant to be read weekly, so burying a RETIRE under healthy rows
    would defeat the purpose.
    """
    if reviews.empty:
        return "No live bets to review yet."

    order = {RETIRE: 0, MONITOR: 1, INSUFFICIENT: 2, CONTINUE: 3}
    ordered = reviews.sort_values(by="recommendation", key=lambda s: s.map(order))

    lines = []
    for r in ordered.itertuples():
        # `pd.isna`, not `is not None`: `review_strategy` returns None for an
        # unmeasurable strategy, but `review_all` builds a DataFrame and pandas
        # coerces that None to NaN whenever another strategy in the same report
        # has real floats. NaN passes `is not None`, so a pending-only segment
        # printed "+nan" in the weekly digest. Found by a paper run 2026-08-23.
        clv = "n/a" if pd.isna(r.mean_clv) else f"{r.mean_clv:+.4f}"
        recent = "n/a" if pd.isna(r.recent_mean_clv) else f"{r.recent_mean_clv:+.4f}"
        lines.append(
            f"[{r.recommendation.upper():<17}] {r.strategy:<14} n={r.n_bets:<5} "
            f"mean_clv={clv} recent={recent} drift={'YES' if r.drift_flagged else 'no'} -- {r.reason}"
        )
    return "\n".join(lines)


def run(store_root: str = "data/snapshots", segment_column: str = "strategy") -> pd.DataFrame:
    """Weekly in-season health check over the LIVE bet log.

    Segments on `strategy` rather than `market` because that is what identifies
    the scanner: prop arb and experimental prop EV are both `player_prop` with
    opposite track records, and a pooled verdict would let the validated one
    mask the null one.

    Reads `data/bet_log.jsonl` + the local snapshot store only -- no Odds API
    cost, so it is free to run as often as you like. Meant to be read weekly;
    manual for now, since acting on a RETIRE verdict is a human decision.
    """
    from src.store.bet_log import (
        active_bets,
        kickoffs_from_store,
        load_settlement_inputs,
        settle_bets,
        to_backtest_bets,
    )

    logged = active_bets()
    if not logged:
        log.info("season review: bet log is empty -- nothing placed yet")
        return pd.DataFrame()

    store = PointInTimeStore(root=store_root)
    bets = to_backtest_bets(logged, store)

    # Settle before reviewing, so realized P&L and the running bankroll are real
    # rather than every bet showing as unresolved. Ungraded bets stay ungraded.
    schedule, player_stats = load_settlement_inputs()
    if schedule.empty:
        log.warning("no cached schedule found -- bets cannot be settled, CLV only")
    else:
        bets = settle_bets(bets, schedule, kickoffs_from_store(store), player_stats)
        graded = sum(1 for b in bets if b.outcome is not None)
        log.info("settled %d of %d bet(s); bankroll $%.2f",
                 graded, len(bets), bets[-1].bankroll_after if bets else 0.0)

    reviews = review_all(bets, segment_column=segment_column)
    print(format_review_summary(reviews))
    from src.clv.coverage import stale_cache_warning

    warning = stale_cache_warning([b.event_id for b in logged], store)
    if warning:
        print(warning)
    return reviews


# --- alerts as the bets of record (2026-12-14) --------------------------------
#
# `run()` reviews `data/bet_log.jsonl`, which is empty by design: every SMS alert
# is the bet of record and alert CLV is the evaluation. So `make season-review`
# has printed "nothing placed yet" all season while 1,400+ alert legs went
# unreviewed. The functions below review the shadow alerts instead, through the
# same sealed door every other CLV number uses (`shadow_clv.shadow_alerts_as_bets`).

# Flat notional stake per alert leg, so realized ROI is per unit risked.
ALERT_STAKE = 1.0


def _week_of(event_id: str) -> int | None:
    parts = str(event_id).split("_")
    return int(parts[1]) if len(parts) > 2 and parts[0].isdigit() and parts[1].isdigit() else None


def alert_bets_frame(
    store: PointInTimeStore,
    path=None,
    as_of=None,
    max_week: int = 18,
) -> pd.DataFrame:
    """Every unsealed alert leg as a settled, CLV-scored flat-stake bet.

    Adds `week` and `priced_after_kickoff`: True when the leg's entry price was
    captured at or after the game's real kickoff (latest-capture kickoff, see
    `pit_store.latest_kickoffs`). Such a leg is an in-game price scored against a
    pre-game close -- not a pregame bet. They exist because the live pre-filter
    read stale kickoffs for games flexed earlier; they are flagged, not dropped,
    so a reader can see both versions of every number.
    """
    from src.clv.shadow_clv import shadow_alerts_as_bets
    from src.signal.shadow_log import SHADOW_LOG_PATH
    from src.store.bet_log import load_settlement_inputs, settle_bets, to_backtest_bets
    from src.store.pit_store import kickoffs_from_store

    logged = [b for b in shadow_alerts_as_bets(path or SHADOW_LOG_PATH, notional_stake=ALERT_STAKE, now=as_of)
              if (_week_of(b.event_id) or 99) <= max_week]
    if not logged:
        return pd.DataFrame()
    bets = to_backtest_bets(logged, store, as_of=as_of)
    kickoffs = kickoffs_from_store(store, as_of)
    schedule, player_stats = load_settlement_inputs()
    if not schedule.empty and "season" in schedule.columns:
        schedule = schedule[schedule["season"] == 2026]
    if not player_stats.empty and "season" in player_stats.columns:
        player_stats = player_stats[player_stats["season"] == 2026]
    if not schedule.empty:
        bets = settle_bets(bets, schedule, kickoffs, player_stats, starting_bankroll=0.0)

    frame = bets_to_frame(bets)
    frame["week"] = frame["event_id"].map(_week_of)
    ko = pd.to_datetime(frame["event_id"].map(kickoffs), utc=True)
    frame["priced_after_kickoff"] = (pd.to_datetime(frame["decision_time"], utc=True) >= ko).fillna(False)
    return frame


def _clv_block(frame: pd.DataFrame) -> dict:
    from src.clv.metrics import clustered_bootstrap

    m = frame.dropna(subset=["clv_probability"])
    out = {"n_legs": len(m), "n_games": int(m["event_id"].nunique()),
           "mean_clv": None, "ci_lo": None, "ci_hi": None, "beat_rate": None}
    if len(m):
        out["mean_clv"] = float(m["clv_probability"].mean())
        out["beat_rate"] = beat_rate(m["clv_probability"].to_numpy())
    if out["n_games"] >= 2:
        cb = clustered_bootstrap(m["clv_probability"].to_numpy(), m["event_id"].to_numpy(), random_state=0)
        out["ci_lo"], out["ci_hi"] = cb["ci_lo"], cb["ci_hi"]
    return out


def _realized_block(frame: pd.DataFrame, random_state: int | None = 0) -> dict:
    """Flat-stake realized ROI on graded legs, and where it sits in the
    random-side null (`evaluation.random_bet_benchmark`; opposite side at its
    no-vig fair price, which makes the null conservative)."""
    from src.backtest.evaluation import random_bet_benchmark
    from src.clv.metrics import bootstrap_ci

    graded = frame.dropna(subset=["payout", "fair_prob", "won"])
    out = {"n_graded": len(graded), "roi": None, "roi_ci_lo": None, "roi_ci_hi": None,
           "null_mean_roi": None, "p_vs_null": None}
    if graded.empty:
        return out
    returns = graded["payout"].to_numpy(dtype=float) / graded["stake"].to_numpy(dtype=float)
    out["roi"] = float(returns.mean())
    if returns.size >= 2:
        out["roi_ci_lo"], out["roi_ci_hi"] = bootstrap_ci(returns, random_state=random_state)
    null = random_bet_benchmark(
        graded.assign(won=graded["won"].astype(bool)), random_state=random_state
    )
    out["null_mean_roi"], out["p_vs_null"] = null["null_mean_roi"], null["p_one_sided"]
    return out


def alert_scoreboard(frame: pd.DataFrame, verdicts: dict[str, str] | None = None) -> pd.DataFrame:
    """One row per strategy: CLV [clustered CI], beat rate, realized ROI vs the
    random-side null, CUSUM drift status, and the decision-report verdict.

    `*_pregame` columns repeat the CLV block without legs priced after kickoff.
    """
    if frame.empty:
        return pd.DataFrame()
    rows = []
    for strategy, g in frame.groupby("strategy"):
        review = review_strategy(g, strategy=str(strategy))
        clv, pre = _clv_block(g), _clv_block(g[~g["priced_after_kickoff"]])
        rows.append({
            "strategy": str(strategy),
            **clv,
            **_realized_block(g),
            "n_inplay": int(g["priced_after_kickoff"].sum()),
            "mean_clv_pregame": pre["mean_clv"], "ci_lo_pregame": pre["ci_lo"],
            "ci_hi_pregame": pre["ci_hi"], "beat_rate_pregame": pre["beat_rate"],
            "cusum_decay": review.drift_flagged,
            "season_review": review.recommendation,
            "decision_verdict": (verdicts or {}).get(str(strategy)),
        })
    return pd.DataFrame(rows)


def alert_counts_by_week(path=None, max_week: int = 18, now=None) -> pd.DataFrame:
    """Distinct alerts (SMS spots, by `alert_key`) per strategy per week.

    Sealed cells (`clv.seals`) are reported as -1 and never counted: the count
    is read through `withheld`, the same gate as every CLV number.
    """
    from src.clv.seals import withheld
    from src.signal.shadow_log import SHADOW_LOG_PATH, load

    seen: set[str] = set()
    sealed: set[tuple[int, str]] = set()
    counts: dict[tuple[int, str], int] = {}
    for o in load(path or SHADOW_LOG_PATH):
        week = _week_of(o.event_id)
        if not o.is_alert or week is None or week > max_week:
            continue
        if withheld(o.strategy, o.event_id, now, o.market):
            sealed.add((week, o.strategy))
            continue
        if o.alert_key in seen:
            continue
        seen.add(o.alert_key)
        counts[(week, o.strategy)] = counts.get((week, o.strategy), 0) + 1
    keys = set(counts) | sealed
    if not keys:
        return pd.DataFrame()
    table = pd.DataFrame(0, index=sorted({w for w, _ in keys}), columns=sorted({s for _, s in keys}))
    for (w, st), n in counts.items():
        table.loc[w, st] = n
    for w, st in sealed:
        table.loc[w, st] = -1
    table.index.name = "week"
    return table


def run_alerts(store_root: str = "data/snapshots", max_week: int = 14) -> pd.DataFrame:
    """`make season-review-alerts`: the season scoreboard over alerts, Weeks 1-`max_week`."""
    from src.clv.decision_report import decision_table

    store = PointInTimeStore(root=store_root)
    frame = alert_bets_frame(store, max_week=max_week)
    verdicts = {}
    table = decision_table(store)
    if not table.empty:
        verdicts = dict(zip(table["strategy"], table["verdict"], strict=True))
    board = alert_scoreboard(frame, verdicts)
    with pd.option_context("display.width", 200, "display.max_columns", 40):
        print(f"ALERT SCOREBOARD, Weeks 1-{max_week} (flat 1u per leg; sealed legs excluded)")
        print(board.round(4).to_string(index=False) if not board.empty else "no alert legs")
        print("\nalerts per week (distinct SMS spots; -1 = sealed)")
        print(alert_counts_by_week(max_week=max_week).to_string())
    return board


def main(argv: Sequence[str] | None = None) -> None:
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = list(sys.argv[1:] if argv is None else argv)
    if "--alerts" in args:
        max_week = int(args[args.index("--max-week") + 1]) if "--max-week" in args else 14
        run_alerts(max_week=max_week)
    else:
        run()


if __name__ == "__main__":
    main()
