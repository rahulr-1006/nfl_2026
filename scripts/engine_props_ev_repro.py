"""Does BacktestEngine reproduce the notebook's 2024 prop-EV result?

Reference: notebooks/model_backtest_results.ipynb cells 60-64 (find_prop_ev_spots
-> settle_prop_snapshots -> drop pushes/ungraded -> mean flat-stake return).
Engine path: the same signal as `prop_ev_strategy`, replayed by BacktestEngine.

The engine is run with a non-binding bankroll and $1 stakes so the comparison
isolates signal + pricing + settlement; the $100-bankroll run is reported
separately because it is what the engine adds, not something to reproduce.

Run: .venv/bin/python scripts/engine_props_ev_repro.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.props_ev_backtest import (
    EXECUTION_BOOKS,
    find_prop_ev_spots,
    prop_ev_strategy,
)
from src.clv.metrics import bootstrap_ci
from src.store.pit_store import PointInTimeStore
from src.store.prop_settlement import settle_prop_snapshots

THRESHOLDS = [0.0, 0.02, 0.04, 0.06, 0.08]
KEY = ["event_id", "player_name", "prop_stat", "line", "side", "book"]
STAT_COLS = ["game_id", "player_display_name", "passing_yards", "passing_tds",
             "rushing_yards", "receiving_yards", "receptions"]
# 2024 only: 2023 history, the spent 2025 holdout and the live 2026 season
# (including sealed weeks) all live in the same store.
SEASON = 2024


def _summary(returns: np.ndarray, wins: np.ndarray) -> dict:
    lo, hi = bootstrap_ci(returns, n_resamples=10000, random_state=0) if len(returns) >= 5 else (np.nan, np.nan)
    return {"n": len(returns), "win_rate": wins.mean() if len(wins) else np.nan,
            "avg_return": returns.mean() if len(returns) else np.nan, "ci_low": lo, "ci_high": hi}


def reference(props: pd.DataFrame, player_stats: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Notebook logic, verbatim in substance."""
    spots = find_prop_ev_spots(props, threshold=0.0, books=EXECUTION_BOOKS)
    graded = settle_prop_snapshots(spots, player_stats).dropna(subset=["outcome"])
    graded = graded[graded["outcome"] != "push"].copy()
    graded["ret"] = np.where(graded["outcome"] == "win", graded["price_decimal"] - 1, -1.0)
    rows = []
    for t in THRESHOLDS:
        g = graded[graded["edge"] >= t]
        rows.append({"threshold": t, **_summary(g["ret"].to_numpy(), (g["outcome"] == "win").to_numpy())})
    return pd.DataFrame(rows), graded


def engine_bets(store, schedule, player_stats, threshold: float, bankroll: float, stake: float) -> pd.DataFrame:
    engine = BacktestEngine(store, schedule, player_stats=player_stats, bankroll=bankroll)
    bets = engine.run(prop_ev_strategy(threshold=threshold, stake=stake))
    df = pd.DataFrame([vars(b) for b in bets])
    if df.empty:
        return df
    # Side/Outcome are str enums; pandas' arrow string dtype may already have
    # flattened them to plain str, so normalise either form.
    df["side"] = df["side"].map(lambda s: getattr(s, "value", s))
    df["outcome"] = df["outcome"].map(lambda o: getattr(o, "value", o))
    # Same EV formula find_prop_ev_spots uses (expected_value = p * d - 1),
    # from the engine's own decision-time Pinnacle fair prob.
    df["edge"] = df["entry_prob_fair"] * df["price_decimal"] - 1
    return df


def engine_sweep(df: pd.DataFrame) -> pd.DataFrame:
    graded = df.dropna(subset=["outcome"])
    graded = graded[graded["outcome"] != "push"]
    rows = []
    for t in THRESHOLDS:
        g = graded[graded["edge"] >= t - 1e-12]
        ret = (g["payout"] / g["stake"]).to_numpy()
        rows.append({"threshold": t, **_summary(ret, (g["outcome"] == "win").to_numpy())})
    return pd.DataFrame(rows)


def main() -> None:
    pd.set_option("display.width", 160)
    store = PointInTimeStore(root="data/snapshots")
    everything = store.read_as_of(datetime.now(UTC))
    props = everything[(everything["market"] == "player_prop")
                       & everything["event_id"].str.startswith(f"{SEASON}_")]

    schedule = pd.read_parquet("data/static/schedules_2015_2025.parquet")
    schedule = schedule[schedule["game_id"].isin(props["event_id"].unique())].copy()
    stats = pd.read_parquet("data/static/player_stats_2015_2025.parquet")
    stats = stats[stats["season"] == SEASON][STAT_COLS]

    # The notebook reads raw parquet (no dedupe); the engine reads the deduped
    # store. Measure the reference both ways so any gap is attributable.
    raw = pd.concat([pd.read_parquet(f) for f in store.root.rglob("*.parquet")], ignore_index=True)
    raw = raw[(raw["market"] == "player_prop") & raw["event_id"].str.startswith(f"{SEASON}_")]
    print(f"prop rows: raw={len(raw):,}  deduped={len(props):,}  games={props['event_id'].nunique()}")

    ref_raw, _ = reference(raw, stats)
    ref, ref_graded = reference(props, stats)
    print("\n== reference (notebook logic), RAW store ==\n", ref_raw.round(4).to_string(index=False))
    print("\n== reference (notebook logic), DEDUPED store ==\n", ref.round(4).to_string(index=False))

    big = 1e12  # non-binding: reproduction mode
    eng0 = engine_bets(store, schedule, stats, threshold=0.0, bankroll=big, stake=1.0)
    print("\n== engine, threshold 0 run, swept by decision-time EV ==\n", engine_sweep(eng0).round(4).to_string(index=False))

    eng2 = engine_bets(store, schedule, stats, threshold=0.02, bankroll=big, stake=1.0)
    print("\n== engine, direct 2% run ==\n", engine_sweep(eng2).round(4).iloc[[0]].to_string(index=False))

    # Bet-level diff at 2%, graded non-push bets on both sides.
    e = eng2.dropna(subset=["outcome"])
    e = e[e["outcome"] != "push"]
    r = ref_graded[ref_graded["edge"] >= 0.02]
    m = r[KEY + ["price_decimal", "outcome"]].merge(
        e[KEY + ["price_decimal", "outcome"]], on=KEY, how="outer", suffixes=("_ref", "_eng"), indicator=True)
    print("\n== bet-level diff @2% ==\n", m["_merge"].value_counts().to_string())
    both = m[m["_merge"] == "both"]
    print("price mismatches:", int((both["price_decimal_ref"] != both["price_decimal_eng"]).sum()),
          " outcome mismatches:", int((both["outcome_ref"] != both["outcome_eng"]).sum()))
    if (m["_merge"] != "both").any():
        print(m[m["_merge"] != "both"].head(10).to_string(index=False))

    print("\nCLV (single snapshot per game, so expected ~0 by construction):",
          f"mean clv_probability={eng2['clv_probability'].mean():.6f}")

    # What the engine adds: the same signal under the real $100, no-reload bankroll.
    real = engine_bets(store, schedule, stats, threshold=0.02, bankroll=100.0, stake=1.0)
    placed = len(real)
    final = real["bankroll_after"].iloc[-1] if placed else 100.0
    low = real["bankroll_after"].min() if placed else 100.0
    print(f"\n== $100 bankroll, $1 flat, 2% threshold ==\nbets placed={placed}  final bankroll=${final:.2f}  low=${low:.2f}")


if __name__ == "__main__":
    main()
