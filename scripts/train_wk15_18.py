"""Train run for the Weeks 15-18 pre-registration: `team_total_scan` replayed
point-in-time on 2026 Weeks 1-14.

The split this script sits in:

    fit / calibrate   2023-24 history (the lift `team_total_scan` prices with)
    train             2026 Weeks 1-14 (this script)
    test              2026 Weeks 15-18, only if a hypothesis is registered
    untouched         none left: 2025 is spent (H8)

**What it reads.** Only `capture_date=2026-*` store partitions, and only
`2026_` events in Weeks 1-14. 2025 is never loaded, not even to be filtered out.
`moneyline_ev` and the shadow log are not read at all; the moneyline quotes used
here are Pinnacle's own, for bucketing.

**What it prints.** The frozen-in-code rule (3% edge, earliest firing per
event/side/stat) settled as the naive-priced parlay the scanner quotes, scored
with `backtest/evaluation.py` (bootstrap CI, random-side null, threshold
sweep), the lift replication by bucket, and a power projection for Weeks 15-18.

    .venv/bin/python -m scripts.train_wk15_18            # replays, ~5 min on 8 cores
    .venv/bin/python -m scripts.train_wk15_18 --cache    # reuse the saved replay
"""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.backtest.correlated_props import bucket_favorite_strength
from src.backtest.evaluation import (
    DEFAULT_THRESHOLDS,
    evaluate_at_threshold,
    random_bet_benchmark,
    sweep_is_monotonic,
)
from src.backtest.team_total_props import (
    build_team_outcomes,
    build_team_total_lines,
    team_total_over_indicator,
)
from src.backtest.team_total_replay import (
    first_firing,
    over_base_rate,
    pre_kickoff,
    replay,
    scanner_rows,
    settle,
    unmatched_players,
)
from src.clv.metrics import clustered_bootstrap
from src.clv.prereg_score import week_of
from src.features.load_static import STATIC_DIR, kickoffs_utc
from src.model.elo import canonical_team
from src.signal.team_total_scan import DEFAULT_EDGE_THRESHOLD, VALIDATED_TEAM_TOTAL_LIFT
from src.store.pit_store import PointInTimeStore

TRAIN_WEEKS = tuple(range(1, 15))
HOLDOUT_WEEKS = (15, 16, 17, 18)
HOLDOUT_GAMES = 64  # 16 games in each of Weeks 15-18 (schedules_2026_2026)
SEASON_PARTITION = "capture_date=2026-"
REPLAY_CACHE = Path("data/analysis/team_total_replay_2026_wk1-14.parquet")
N_BOOT = 10_000
SEED = 0
MIN_BETS, MIN_GAMES = 30, 15  # H5's condition 1


class Season2026Store(PointInTimeStore):
    """Reads 2026 partitions only, so no 2025 row is ever loaded."""

    def _files(self):
        return [f for f in super()._files() if f.parent.name.startswith(SEASON_PARTITION)]


def load_train_rows(now: datetime) -> pd.DataFrame:
    df = Season2026Store().read_as_of(now)
    df = df[df["event_id"].str.startswith("2026_")]
    df = df[df["event_id"].map(week_of).isin(TRAIN_WEEKS)]
    return scanner_rows(df)


def clustered(ret: pd.Series, games: pd.Series) -> dict:
    return clustered_bootstrap(ret.to_numpy(), games.to_numpy(), n_resamples=N_BOOT, random_state=SEED)


def pct(x: float | None) -> str:
    return "  n/a " if x is None or pd.isna(x) else f"{x:+.1%}"


def summary_line(label: str, b: pd.DataFrame) -> str:
    s = b[b["settled"]]
    if len(s) < 2 or s["event_id"].nunique() < 2:
        return f"  {label:<30} n={len(s)}"
    boot = clustered(s["ret"], s["event_id"])
    null = random_bet_benchmark(s[["fair_prob", "price_decimal", "won"]], n_simulations=N_BOOT, random_state=SEED)
    surv = b["survived"].dropna()
    return (f"  {label:<30} n={len(s):<4} games={s['event_id'].nunique():<4} model edge {s['edge'].mean():+.1%}  "
            f"realized ROI {boot['mean']:+.1%} [{boot['ci_lo']:+.1%}, {boot['ci_hi']:+.1%}]  "
            f"hit {s['won'].mean():.1%} vs model {s['model_prob'].mean():.1%} / indep {s['fair_prob'].mean():.1%}  "
            f"null p={null['p_one_sided']:.3f}  surv {surv.mean():.0%} (n={len(surv)})  void {int(b['push'].sum() + b['team_won'].isna().sum())}")


def primary(bets: pd.DataFrame, title: str) -> list[str]:
    out = [f"{title}: rule as coded (edge >= {DEFAULT_EDGE_THRESHOLD:.0%}, earliest firing per event/side/stat)",
           ("  ROI CI resamples games; null = evaluation.random_bet_benchmark with fair_prob = "
            "p_team x p_over (no-vig joint under independence)")]
    out.append(summary_line("all", bets))
    for (stat, bucket), b in bets.groupby(["prop_stat", "bucket"]):
        out.append(summary_line(f"{stat} / {bucket}", b))
    for name, weeks in (("Weeks 1-9", range(1, 10)), ("Weeks 10-14", range(10, 15))):
        out.append(summary_line(f"all | {name}", bets[bets["week"].isin(weeks)]))
    return out


def sweep(obs: pd.DataFrame, schedule: pd.DataFrame, stats: pd.DataFrame,
          p_over: dict[str, float]) -> tuple[list[str], pd.DataFrame]:
    """One row per threshold, each with its OWN earliest-firing bets. `fair_prob`
    is the scanner's modelled joint here, so `evaluate_at_threshold`'s edge
    equals the scanner's edge; the null above keeps the no-vig market fair."""
    rows = []
    for t in DEFAULT_THRESHOLDS:
        b = settle(first_firing(obs, t), schedule, stats, base_rate=p_over)
        b = b[b["settled"]].assign(fair_prob=lambda d: d["model_prob"])
        r = evaluate_at_threshold(b[["fair_prob", "price_decimal", "won"]], t, random_state=SEED)
        rows.append({**r, "games": b["event_id"].nunique()})
    table = pd.DataFrame(rows)
    out = ["THRESHOLD SWEEP, corrected price (each threshold re-replayed: earliest firing at >= threshold;",
           "  evaluate_at_threshold's CI resamples bets, not games, so it is narrower than the clustered CI above)"]
    for r in table.itertuples():
        out.append(f"  >= {r.threshold:>5.1%}  n={r.n_bets:<4} games={r.games:<4} ROI {pct(r.roi)} "
                   f"[{pct(r.roi_ci_lo)}, {pct(r.roi_ci_hi)}]  hit {pct(r.win_rate)}")
    out.append(f"  monotonic (rows with n >= 30): {sweep_is_monotonic(table)}")
    return out, table


def _lift(won: np.ndarray, over: np.ndarray, idx: np.ndarray) -> float:
    pa, pb = won[idx].mean(), over[idx].mean()
    return (won[idx] & over[idx]).mean() / (pa * pb) if pa * pb > 0 else np.nan


def lift_replication(rows: pd.DataFrame, schedule: pd.DataFrame, stats: pd.DataFrame,
                     kickoffs: dict) -> list[str]:
    """The mechanism at Pinnacle's close: lift by bucket on 2026 Weeks 1-14,
    game-resampled CI. One team per game per bucket, so team-games are independent."""
    pre = pre_kickoff(rows, kickoffs)
    outcomes = build_team_outcomes(pre, schedule)
    outcomes = outcomes[outcomes["event_id"].map(lambda e: e in set(schedule.loc[
        schedule["home_score"] != schedule["away_score"], "game_id"]))]  # ties: build_team_outcomes scores them as an away win
    rng = np.random.default_rng(SEED)
    out = ["LIFT REPLICATION at Pinnacle's close, 2026 Weeks 1-14 (team wins AND clears summed line)"]
    for stat in ("passing_yards", "rushing_yards"):
        t = build_team_total_lines(pre, stats, stat)
        t = t.assign(over=team_total_over_indicator(t).to_numpy()).merge(outcomes, on=["event_id", "team"])
        t["bucket"] = t["team_market_prob"].map(bucket_favorite_strength)
        for bucket in ("underdog", "narrow", "favorite", "heavy_favorite"):
            d = t[t["bucket"] == bucket].reset_index(drop=True)
            if len(d) < 10:
                out.append(f"  {stat:<14} {bucket:<15} n={len(d)}")
                continue
            w, o = d["team_won"].to_numpy().astype(bool), d["over"].to_numpy().astype(bool)
            boots = np.array([_lift(w, o, rng.integers(0, len(d), len(d))) for _ in range(N_BOOT)])
            lo, hi = np.nanpercentile(boots, [2.5, 97.5])
            ref = VALIDATED_TEAM_TOTAL_LIFT[stat].get(bucket)
            out.append(f"  {stat:<14} {bucket:<15} n={len(d):<4} lift {_lift(w, o, np.arange(len(d))):.3f} "
                       f"[{lo:.3f}, {hi:.3f}]  priced-with (2024) {ref if ref is not None else 'gated'}")
    return out


def power(bets: pd.DataFrame, n_sims: int = 2000) -> list[str]:
    """Projected Weeks 15-18 n from the Weeks 1-14 firing rate, the ROI a 4-week
    sample would need to pass, and the chance of passing if the edge the scanner
    quotes were exactly true."""
    s = bets[bets["settled"]]
    played_games = int(bets.attrs["games_replayed"])
    rate = len(s) / played_games
    n = round(rate * HOLDOUT_GAMES)
    sd = float(s["ret"].std(ddof=1))
    se = sd / np.sqrt(n)
    need_ci = norm.ppf(0.975) * se

    rng = np.random.default_rng(SEED)
    sample = s.sample(n=n, replace=True, random_state=SEED)
    null = random_bet_benchmark(sample[["fair_prob", "price_decimal", "won"]], n_simulations=N_BOOT, random_state=SEED)
    need_null = null["null_mean_roi"] + norm.ppf(0.95) * null["null_std_roi"]

    def sim_pass(prob_col: str) -> float:
        hits = 0
        for _ in range(n_sims):
            d = s.sample(n=n, replace=True, random_state=int(rng.integers(1 << 31)))
            won = rng.random(n) < d[prob_col].to_numpy()
            r = np.where(won, d["price_decimal"].to_numpy() - 1, -1.0)
            m = r.mean()
            hits += (m - norm.ppf(0.975) * r.std(ddof=1) / np.sqrt(n) > 0) and (m > need_null)
        return hits / n_sims

    return [
        "POWER for Weeks 15-18",
        (f"  firing rate {rate:.2f} settled bets per game ({len(s)} over {played_games} games replayed)"
         f" -> projected n = {n} over {HOLDOUT_GAMES} games"),
        f"  per-bet return SD {sd:.2f}  ->  SE of mean ROI at n={n}: {se:.1%}",
        (f"  observed ROI needed: CI lower bound > 0 needs >= {need_ci:+.1%}; beating the random-side null "
         f"(95th pct) needs >= {need_null:+.1%}"),
        f"  P(pass) if the scanner's quoted edge ({s['edge'].mean():+.1%}) is exactly true: {sim_pass('model_prob'):.1%}",
        (f"  P(pass) if there is no correlation (lift = 1, EV {(s['fair_prob'] * s['price_decimal']).mean() - 1:+.1%}): "
         f"{sim_pass('fair_prob'):.1%}  (false-positive rate)"),
    ]


def wind_exploratory(bets: pd.DataFrame, schedule: pd.DataFrame) -> list[str]:
    w = schedule.set_index("game_id")[["wind", "roof"]]
    b = bets[bets["settled"]].join(w, on="event_id")
    have = b["wind"].notna()
    out = ["WIND TILT (exploratory, not gated)",
           (f"  {int(have.sum())} of {len(b)} settled bets have a wind reading "
            f"({schedule['wind'].notna().sum()} of {schedule['home_score'].notna().sum()} played games; max "
            f"{schedule['wind'].max():.0f} mph)")]
    for lo, hi in ((0, 10), (10, 99)):
        d = b[have & b["wind"].between(lo, hi, inclusive="left")]
        out.append(f"  wind {lo}-{hi} mph: n={len(d)} hit {d['won'].mean() if len(d) else float('nan'):.1%} "
                   f"over {d['over'].mean() if len(d) else float('nan'):.1%} ROI {d['ret'].mean() if len(d) else float('nan'):+.1%}")
    return out


def lookahead_audit(fired: pd.DataFrame, rows: pd.DataFrame, schedule: pd.DataFrame,
                    stats: pd.DataFrame, bets: pd.DataFrame) -> list[str]:
    """Violation counts on the real replay; every one should be 0.

    The kickoff check uses the SCHEDULE's kickoff, not the store's
    `event_start_time`: a flexed game's early rows carry its old start time,
    and the replay's own cutoff is built from those rows.
    """
    kick = dict(zip(schedule["game_id"], kickoffs_utc(schedule), strict=True))
    after_kick = int((fired["decision_time"] >= fired["event_id"].map(kick)).sum())

    # The decision time must itself be a Pinnacle capture of this event, i.e. a
    # moment the scanner could have run, and no quote it read can be later.
    captures = set(zip(rows["event_id"], rows["capture_time"], strict=True))
    not_a_capture = int(sum((e, t) not in captures
                            for e, t in zip(fired["event_id"], fired["decision_time"], strict=True)))

    # Settlement must come from this game's own box score and nothing else.
    st = stats.assign(team=stats["team"].map(canonical_team))
    own = {(g, t, stat): float(v) for stat in bets["prop_stat"].unique()
           for (g, t), v in st.groupby(["game_id", "team"])[stat].sum().items()}
    wrong_game = int(sum(own.get((e, t, s)) != a for e, t, s, a in zip(
        bets["event_id"], bets["team"], bets["prop_stat"], bets["actual_team_total"], strict=True)
        if not pd.isna(a)))
    no_line = int(fired["team_total_line"].isna().sum())
    rowwise = rows[rows["capture_time"] < rows["event_start_time"]]
    in_game = rowwise[rowwise["capture_time"] >= rowwise["event_id"].map(kick)]
    wk12 = schedule[schedule["week"] == 12]
    last = rows[rows["capture_time"] < rows["event_id"].map(kick)].groupby("event_id")["capture_time"].max()
    gap_h = (wk12["game_id"].map(kick) - wk12["game_id"].map(last)).dt.total_seconds() / 3600
    wk12_bets = fired[fired["event_id"].isin(set(wk12["game_id"]))]
    return ["LOOK-AHEAD AUDIT (violations; expected 0)",
            f"  firing at/after the schedule kickoff: {after_kick} of {len(fired)}",
            f"  firing time not a Pinnacle capture of that game: {not_a_capture}",
            f"  settled on a stats row other than that game's own: {wrong_game}",
            (f"  in-game Pinnacle rows a row-wise capture < event_start_time filter would admit: {len(in_game)} "
             f"in {in_game['event_id'].nunique()} games (all cutoffs here use the schedule kickoff instead)"),
            (f"  Week 12 (services dark 11-26 18:02 to 12-03 14:46 UTC): {int((gap_h > 48).sum())} of {len(wk12)} "
             f"games have no Pinnacle capture in their last 48h; {len(wk12_bets)} firings, latest-state lines stale"),
            (f"  (not a violation) firings with no summed line for the bet's own team: {no_line}, "
             "left unsettled: the scanner prices a side even when only the opponent has lines")]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", action="store_true", help=f"reuse {REPLAY_CACHE} instead of replaying")
    parser.add_argument("--workers", type=int, default=max((os.cpu_count() or 2) - 1, 1))
    args = parser.parse_args(argv)

    now = datetime.now(UTC)
    schedule = pd.read_parquet(STATIC_DIR / "schedules_2026_2026.parquet")
    stats = pd.read_parquet(STATIC_DIR / "player_stats_2026_2026.parquet")
    kickoffs = dict(zip(schedule["game_id"], kickoffs_utc(schedule), strict=True))
    rows = load_train_rows(now)
    played = set(schedule.loc[schedule["home_score"].notna() & schedule["week"].isin(TRAIN_WEEKS), "game_id"])
    rows = rows[rows["event_id"].isin(played)]

    if args.cache and REPLAY_CACHE.exists():
        obs = pd.read_parquet(REPLAY_CACHE)
    else:
        obs = replay(rows, stats, workers=args.workers, kickoffs=kickoffs)
        REPLAY_CACHE.parent.mkdir(parents=True, exist_ok=True)
        obs.to_parquet(REPLAY_CACHE, index=False)

    rates = {stat: over_base_rate(rows, stats, stat, kickoffs) for stat in VALIDATED_TEAM_TOTAL_LIFT}
    p_over = {stat: r["rate"] for stat, r in rates.items()}
    fired = first_firing(obs, DEFAULT_EDGE_THRESHOLD)
    quoted = settle(fired, schedule, stats)  # the over leg at 0.5, as the scanner assumes
    bets = settle(fired, schedule, stats, base_rate=p_over)
    for b in (quoted, bets):
        b["week"] = b["event_id"].map(week_of)
    bets.attrs["games_replayed"] = rows["event_id"].nunique()

    print(f"TRAIN RUN for Weeks 15-18  (team_total_scan replay)  as of {now:%Y-%m-%d %H:%M} UTC")
    print(f"games played Weeks 1-14: {len(played)}; with Pinnacle scanner rows: {rows['event_id'].nunique()}; "
          f"priced observations: {len(obs)}")
    for stat in ("passing_yards", "rushing_yards"):
        u = unmatched_players(rows, stats, stat)
        print(f"  {stat}: {u['unmatched']} of {u['priced_players']} priced players absent from the box score "
              f"({u['events_affected']} games) and so dropped from the summed line")
    print("\nOVER BASE RATE: share of team-games clearing the summed latest pre-kickoff Pinnacle line (all buckets)")
    for stat, r in rates.items():
        print(f"  {stat:<14} {r['rate']:.1%} of {r['n']}  mean actual - line {r['mean_residual']:+.1f} yds  "
              f"(scanner assumes {0.5:.0%})")
    print()
    print("\n".join(primary(quoted, "AS QUOTED (p_over = 0.5)")))
    print()
    print("\n".join(primary(bets, "CORRECTED (p_over = measured base rate; isolates the lift)")))
    print()
    print("\n".join(sweep(obs, schedule, stats, p_over)[0]))
    print()
    print("\n".join(lift_replication(rows, schedule, stats, kickoffs)))
    print()
    print("\n".join(power(bets)))
    print()
    print("\n".join(wind_exploratory(bets, schedule)))
    print()
    print("\n".join(lookahead_audit(fired, rows, schedule, stats, bets)))


if __name__ == "__main__":
    main()
