"""Scorer for preregistration_wk15-18.md (2026 Weeks 15-18).

**Blinded by date**, like every other scorer here: Weeks 15-18 raise before
2027-01-12 ET (the Tuesday after Week 18), with no override flag.

**Registers nothing as drafted.** The doc's §4 outcome is "no hypothesis
registered": the one candidate, the team-total parlay (`TT1` below), did not
clear train and has a 2.9% chance of passing in four weeks even if its quoted
edge is exactly true (`scripts/train_wk15_18.py`). `REGISTERED` is therefore
empty and `score` returns without reading any data. The candidate's frozen rule
and the pass bar stay here, written down, so that:

- a hypothesis added before the commit (the doc's §4 is structured for it) has
  a bar to plug into, and
- if the user overrides the recommendation and registers TT1, the scoring code
  already exists and is the code that was reviewed, not code written after the
  holdout was seen.

No live strategy feeds this scorer, so `seals.py` needs no new seal: TT1 would be
scored by replaying the store after Week 18, and nothing logs it in the
meantime. If a live, shadow-logged strategy is ever added to §4, add its seal in
`seals.py` before Week 15 kicks off.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from src.backtest.evaluation import random_bet_benchmark
from src.backtest.team_total_replay import first_firing, replay, settle
from src.backtest.validation import benjamini_hochberg
from src.clv.metrics import clustered_bootstrap
from src.clv.prereg_score import ALPHA, BlindedError, week_of

TRAIN_WEEKS = tuple(range(1, 15))
HOLDOUT_WEEKS = (15, 16, 17, 18)
SCORE_NOT_BEFORE = datetime(2027, 1, 12, 0, 0, tzinfo=ZoneInfo("America/New_York"))

# preregistration_wk15-18.md §4. Empty = no hypothesis registered. Adding an id
# here after the doc's commit is a deviation and goes in the doc's §6 log.
REGISTERED: tuple[str, ...] = ()

# TT1's rule, frozen from the Weeks 1-14 train run so nothing is re-fit on the
# holdout: the scanner as in code at commit (3% edge, validated buckets), the
# earliest firing per (event, side, stat), and the over leg priced at its
# measured train marginal rather than the scanner's 0.5 (see
# `team_total_replay.settle`).
TT1 = "team_total_parlay"
TT1_THRESHOLD = 0.03
TT1_P_OVER = {"passing_yards": 0.57, "rushing_yards": 0.6467661691542289}

# D1's rule (preregistration_wk15-18.md §4, a [DECIDE] option): for every
# player-game with a two-sided Pinnacle rushing_yards line at its last capture
# before the schedule kickoff, take the UNDER at the best decimal price among
# these books, quoting Pinnacle's exact line no more than D1_MAX_STALENESS
# before Pinnacle's capture. One bet per player-game (V8). Pinnacle itself is
# the sharp reference, never the execution book.
D1 = "rushing_unders"
D1_BOOKS = ("draftkings", "fanduel", "betmgm", "betrivers", "williamhill_us")  # = live_scan.EXECUTION_BOOKS on 2026-12-14
D1_MAX_STALENESS = pd.Timedelta(minutes=60)
# Option (b) in the doc: no look until this many settled contracts exist. None
# means option (a), Weeks 15-18 only. Counting priced contracts reads no outcome.
D1_PLANNED_N: int | None = None
# Within-game ICC of rushing-under outcomes, 2023-24 Pinnacle (fit set):
# -0.026 [-0.05, 0.00]. Floored at 0 for n_eff, the conservative direction.
D1_ICC = 0.0

# The H5 bar (preregistration_wk10-14.md §1) minus survival: a replayed spot has
# no executable quote to survive, so condition 5 is not applicable.
MIN_BETS, MIN_GAMES = 30, 15
N_BOOT, SEED = 10_000, 0


def check_blind(weeks: Sequence[int], now: datetime | None = None) -> None:
    holdout = sorted(set(weeks) & set(HOLDOUT_WEEKS))
    if holdout and (now or datetime.now(UTC)) < SCORE_NOT_BEFORE:
        raise BlindedError(
            f"weeks {holdout} are the Weeks 15-18 holdout; scoring opens "
            f"{SCORE_NOT_BEFORE.isoformat()} (preregistration_wk15-18.md §2)"
        )


def pass_bar(bets: pd.DataFrame) -> dict:
    """Conditions 1-4 on settled bets with `ret`, `event_id`, `fair_prob`
    (no-vig market joint), `price_decimal`, `won`. Condition 6 (BH) is applied
    across the family in `score`."""
    n, games = len(bets), bets["event_id"].nunique() if len(bets) else 0
    out: dict = {"n": n, "games": games}
    if n < 2 or games < 2:
        out.update(mean_roi=None, ci_lo=None, ci_hi=None, p_one_sided=None, null_p=None)
    else:
        boot = clustered_bootstrap(bets["ret"].to_numpy(), bets["event_id"].to_numpy(),
                                   n_resamples=N_BOOT, random_state=SEED)
        # The opposite side at its real same-book quote where one exists (D1);
        # otherwise the null prices it at no-vig fair, the harder null.
        cols = ["fair_prob", "price_decimal", "won"] + (
            ["opposite_price_decimal"] if "opposite_price_decimal" in bets.columns else [])
        null = random_bet_benchmark(bets[cols], n_simulations=N_BOOT, random_state=SEED)
        out.update(mean_roi=boot["mean"], ci_lo=boot["ci_lo"], ci_hi=boot["ci_hi"],
                   p_one_sided=boot["p_one_sided"], null_p=null["p_one_sided"])
    out["conditions"] = {
        "1_n_and_games": n >= MIN_BETS and games >= MIN_GAMES,
        "2_mean_positive": out["mean_roi"] is not None and out["mean_roi"] > 0,
        "3_ci_excludes_zero": out["ci_lo"] is not None and out["ci_lo"] > 0,
        "4_beats_random_null": out["null_p"] is not None and out["null_p"] < ALPHA,
    }
    return out


def prepare_tt1(snapshots: pd.DataFrame, schedule: pd.DataFrame, player_stats: pd.DataFrame,
                weeks: Sequence[int], workers: int = 1) -> pd.DataFrame:
    """TT1's settled bets in `weeks`, replayed point-in-time from `snapshots`."""
    snaps = snapshots[snapshots["event_id"].str.startswith("2026_")
                      & snapshots["event_id"].map(week_of).isin(set(weeks))]
    # COVERAGE GUARD (orchestrator wires at merge): fail closed before settling,
    # e.g. require_coverage(sorted(snaps["event_id"].unique()), schedule,
    #                       prop_game_ids=..., player_stats=player_stats)
    # from src/clv/coverage.py (built on the h5-scoring-readiness branch).
    from src.features.load_static import kickoffs_utc

    kickoffs = dict(zip(schedule["game_id"], kickoffs_utc(schedule), strict=True))
    obs = replay(snaps, player_stats, workers=workers, kickoffs=kickoffs)
    if obs.empty:
        return obs
    bets = settle(first_firing(obs, TT1_THRESHOLD), schedule, player_stats, base_rate=TT1_P_OVER)
    return bets[bets["settled"]].reset_index(drop=True)


def price_d1(snapshots: pd.DataFrame, kickoffs: dict) -> pd.DataFrame:
    """D1's priced contracts, no outcomes: one row per player-game."""
    from src.backtest.team_total_replay import pre_kickoff
    from src.devig.methods import devig_multiplicative

    props = snapshots[(snapshots["market"] == "player_prop") & (snapshots["prop_stat"] == "rushing_yards")]
    props = pre_kickoff(props, kickoffs).sort_values("capture_time", kind="stable")
    key = ["event_id", "player_name"]

    pin = props[props["book"] == "pinnacle"]
    last = pin.groupby(key)["capture_time"].transform("max")
    pin = pin[pin["capture_time"] == last]
    pin = pin.pivot_table(index=key + ["capture_time", "line"], columns="side",
                          values="implied_prob_raw", aggfunc="last").reset_index()
    if not {"over", "under"}.issubset(pin.columns):
        return pd.DataFrame()
    pin = pin.dropna(subset=["over", "under"])
    pin["fair_prob"] = [devig_multiplicative([u, o]).probabilities[0] for u, o in zip(pin["under"], pin["over"], strict=True)]
    pin = pin.rename(columns={"capture_time": "pinnacle_time"})[key + ["pinnacle_time", "line", "fair_prob"]]

    soft = props[props["book"].isin(D1_BOOKS)].drop_duplicates(key + ["book", "side"], keep="last")
    unders = soft[soft["side"] == "under"].merge(pin, on=key + ["line"])
    unders = unders[unders["capture_time"] >= unders["pinnacle_time"] - D1_MAX_STALENESS]
    if unders.empty:
        return pd.DataFrame()
    best = unders.sort_values("price_decimal", kind="stable").drop_duplicates(key, keep="last")
    overs = soft[soft["side"] == "over"][key + ["book", "line", "price_decimal"]].rename(
        columns={"price_decimal": "opposite_price_decimal"})
    best = best.merge(overs, on=key + ["book", "line"], how="left")
    return best[key + ["book", "line", "capture_time", "price_decimal", "opposite_price_decimal", "fair_prob"]]


def settle_d1(priced: pd.DataFrame, player_stats: pd.DataFrame) -> pd.DataFrame:
    """Under wins below the line. A player with no box-score row (inactive) is
    void, as books void it; a push is void."""
    from src.store.prop_settlement import normalize_player_name

    stats = player_stats.dropna(subset=["player_display_name"])
    yards = {(g, normalize_player_name(n)): v for g, n, v in
             zip(stats["game_id"], stats["player_display_name"], stats["rushing_yards"], strict=True)}
    out = priced.copy()
    out["actual"] = [yards.get((e, normalize_player_name(n)))
                     for e, n in zip(out["event_id"], out["player_name"], strict=True)]
    out = out[out["actual"].notna() & (out["actual"] != out["line"])].copy()
    out["won"] = out["actual"] < out["line"]
    out["ret"] = np.where(out["won"], out["price_decimal"] - 1.0, -1.0)
    return out.reset_index(drop=True)


def n_eff(bets: pd.DataFrame, icc: float = D1_ICC) -> float:
    """V7: n / (1 + (m - 1) * rho), m = mean contracts per game."""
    if bets.empty:
        return 0.0
    m = len(bets) / bets["event_id"].nunique()
    return len(bets) / (1 + (m - 1) * max(icc, 0.0))


def prepare_d1(snapshots: pd.DataFrame, schedule: pd.DataFrame, player_stats: pd.DataFrame,
               weeks: Sequence[int]) -> pd.DataFrame:
    from src.features.load_static import kickoffs_utc

    in_2026 = snapshots["event_id"].str.startswith("2026_") & snapshots["event_id"].map(week_of).isin(set(weeks))
    # Option (b) keeps collecting into 2027 until D1_PLANNED_N; option (a) is Weeks 15-18 only.
    in_2027 = snapshots["event_id"].str.startswith("2027_") if D1_PLANNED_N is not None else False
    snaps = snapshots[in_2026 | in_2027]
    # COVERAGE GUARD (orchestrator wires at merge): require_coverage(...) here too.
    kickoffs = dict(zip(schedule["game_id"], kickoffs_utc(schedule), strict=True))
    priced = price_d1(snaps, kickoffs)
    if D1_PLANNED_N is not None and len(priced) < D1_PLANNED_N:
        raise BlindedError(f"D1 is registered to be scored once {D1_PLANNED_N} contracts exist; "
                           f"{len(priced)} priced so far (preregistration_wk15-18.md §4, option b)")
    return settle_d1(priced, player_stats) if not priced.empty else priced


def score(weeks: Sequence[int], now: datetime | None = None, family_p: Sequence[float] = (),
          load=None) -> dict:
    """Score every registered hypothesis on `weeks`. `load` returns
    (snapshots, schedule, player_stats) and is only called when something is
    registered, so the unregistered path reads no data at all."""
    check_blind(weeks, now)
    if not REGISTERED:
        return {"registered": (), "verdict": "NOTHING REGISTERED", "results": {}}

    snapshots, schedule, player_stats = load()
    results = {}
    if TT1 in REGISTERED:
        results[TT1] = pass_bar(prepare_tt1(snapshots, schedule, player_stats, weeks))
    if D1 in REGISTERED:
        bets = prepare_d1(snapshots, schedule, player_stats, weeks)
        results[D1] = {**pass_bar(bets), "n_eff": n_eff(bets)}
    p = [r["p_one_sided"] if r["p_one_sided"] is not None else 1.0 for r in results.values()] + list(family_p)
    rejected = benjamini_hochberg(p, q=ALPHA)
    for (_name, r), ok in zip(results.items(), np.asarray(rejected)[: len(results)], strict=True):
        r["conditions"]["6_bh_family"] = bool(ok)
        r["verdict"] = "PASS" if all(r["conditions"].values()) else "FAIL"
    return {"registered": REGISTERED, "family_size": len(p), "results": results}


def _load_store():
    from src.features.load_static import STATIC_DIR
    from src.store.pit_store import PointInTimeStore

    snapshots = PointInTimeStore().read_as_of(datetime.now(UTC))
    schedule = pd.read_parquet(STATIC_DIR / "schedules_2026_2026.parquet")
    player_stats = pd.read_parquet(STATIC_DIR / "player_stats_2026_2026.parquet")
    return snapshots, schedule, player_stats


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weeks", choices=("train", "holdout"), required=True)
    args = parser.parse_args(argv)
    weeks = TRAIN_WEEKS if args.weeks == "train" else HOLDOUT_WEEKS
    try:
        result = score(weeks, load=_load_store)
    except BlindedError as exc:
        raise SystemExit(f"BLINDED: {exc}") from None
    if not result["registered"]:
        print("preregistration_wk15-18.md registers no hypothesis; nothing to score.")
        return
    for name, r in result["results"].items():
        print(f"{name}: {r['verdict']}  n={r['n']} games={r['games']}  ROI {r['mean_roi']}  "
              f"CI [{r['ci_lo']}, {r['ci_hi']}]  null p={r['null_p']}")
        print("\n".join(f"  [{'x' if ok else ' '}] {k}" for k, ok in r["conditions"].items()))


if __name__ == "__main__":
    main()
