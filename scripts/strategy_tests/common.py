"""Shared loaders for the 2026-12-14 strategy tests (cards E1, A3, E2, B4).

2025 is a spent holdout and is never loaded: the 1999-2024 file was pulled
without it, and `load_history` asserts that no season > 2024 is present.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.features.load_static import STATIC_DIR

HISTORY_FILE = STATIC_DIR / "schedules_1999_2024.parquet"
MAX_HISTORY_SEASON = 2024
SEED = 20261214


def load_history(first: int = 1999, last: int = MAX_HISTORY_SEASON) -> pd.DataFrame:
    """Completed games with a closing spread and total, one row per game."""
    if last > MAX_HISTORY_SEASON:
        raise ValueError("2025 is spent; history stops at 2024")
    df = pd.read_parquet(HISTORY_FILE)
    assert df["season"].max() <= MAX_HISTORY_SEASON
    df = df[df["season"].between(first, last) & df["result"].notna()]
    df = df[df["spread_line"].notna() & df["total_line"].notna()].copy()
    df["fav_sign"] = np.sign(df["spread_line"])  # +1 home favoured, -1 away favoured, 0 pick'em
    df["abs_spread"] = df["spread_line"].abs()
    df["fav_margin"] = df["fav_sign"] * df["result"]
    return df.reset_index(drop=True)


def wilson(k: float, n: float, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (centre - half, centre + half)


def boot_mean_ci(x: np.ndarray, n_boot: int = 10_000, seed: int = SEED) -> tuple[float, float]:
    x = np.asarray(x, float)
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), (n_boot, len(x)))].mean(axis=1)
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))


def mde_80(se: float) -> float:
    """Effect detectable at 80% power, two-sided alpha 0.05."""
    return 2.8 * se


SNAPSHOT_ROOT = "data/snapshots"
MAINLINE_MARKETS = ("moneyline", "spread", "total")
MAX_2026_WEEK = 9  # Weeks 10-14 moneyline_ev are sealed until 2026-12-15 00:00 ET; mainline cards use 1-9


def load_store_closes(seasons: tuple[int, ...], books: tuple[str, ...] | None = None,
                      max_week_2026: int = MAX_2026_WEEK) -> pd.DataFrame:
    """Last pre-kickoff mainline quote per (event, book, market, side) from the
    live/historical store, read with a pyarrow filter so 2025 rows and sealed
    2026 weeks are never materialised.

    **Kickoff = event_start_time on the event's LATEST capture** (as
    `bet_log._kickoff_for`), not `kickoffs_from_store`'s max: a game flexed
    earlier (2026_05_CHI_GB) keeps a stale later start on old rows, which would
    let in-game quotes pass as the close.
    """
    import pyarrow.dataset as ds

    if 2025 in seasons:
        raise ValueError("2025 is spent")
    dataset = ds.dataset(SNAPSHOT_ROOT, format="parquet", partitioning="hive")
    flt = ds.field("season").isin(list(seasons)) & ds.field("market").isin(list(MAINLINE_MARKETS))
    if 2026 in seasons:
        flt = flt & ((ds.field("season") != 2026) | (ds.field("week") <= max_week_2026))
    if books is not None:
        flt = flt & ds.field("book").isin(list(books))
    cols = ["capture_time", "event_id", "season", "week", "home_team", "away_team", "event_start_time",
            "book", "market", "side", "line", "price_american", "price_decimal"]
    df = dataset.to_table(columns=cols, filter=flt).to_pandas()
    assert not (df["season"] == 2025).any()
    assert not ((df["season"] == 2026) & (df["week"] > max_week_2026)).any()
    latest = df.sort_values("capture_time").groupby("event_id")["event_start_time"].last().rename("kickoff")
    df = df.join(latest, on="event_id")
    df = df[df["capture_time"] < df["kickoff"]]
    last_t = df.groupby(["event_id", "book", "market"])["capture_time"].transform("max")
    df = df[df["capture_time"] == last_t]
    return df.drop_duplicates(["event_id", "book", "market", "side"], keep="last").reset_index(drop=True)


def planted_leg_recovery(n_dev: int, n_hold: int, p_planted: float, break_even: float,
                         n_reps: int = 500, seed: int = SEED) -> float:
    """Share of synthetic replications where the card's own pass rule fires
    (dev Wilson CI lower > BE and holdout rate >= BE) when every leg's true win
    probability is drawn from `synthetic_market.simulate_true_probability_path`
    around a planted mean. p_planted == break_even gives the false-positive rate."""
    from src.backtest.synthetic_market import simulate_true_probability_path

    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(n_reps):
        p = np.array([simulate_true_probability_path(p_planted, 4, 1.0, 0.05, random_state=rng)[-1]
                      for _ in range(n_dev + n_hold)])
        won = rng.random(len(p)) < p
        k_dev = int(won[:n_dev].sum())
        lo, _ = wilson(k_dev, n_dev)
        hits += bool(lo > break_even and won[n_dev:].mean() >= break_even)
    return hits / n_reps
