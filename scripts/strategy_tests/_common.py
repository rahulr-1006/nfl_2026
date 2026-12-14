"""Shared loaders and guards for the 2026-12-14 strategy-test session.

Every script in this package goes through these loaders so that the session's
data rules are enforced in one place instead of re-typed (and eventually
forgotten) per script:

- **2025 is spent.** `load_schedules` drops it before returning, and
  `load_store` refuses to be asked for it.
- **H5 seal.** 2026 Weeks 10-14 moneyline prices above 3.0 belong to the
  sealed H5 holdout (src/clv/seals.py) until 2026-12-15. `load_store` drops
  them at read time, so no script here can aggregate them by accident.
- **Every primary p-value is recorded** in one JSON file, so the BH family is
  "every test run this session" by construction rather than by memory.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

from src.devig.methods import devig_shin

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "data" / "static"
STORE_BASE = ROOT / "data" / "cache" / "pit_store"
RESULTS_JSON = ROOT / "analysis" / "strategy_tests_2026-12-14_results.json"

SPENT_SEASONS = frozenset({2025})
H5_WEEKS = range(10, 15)
H5_PRICE_FLOOR = 3.0
H5_SEAL_LIFTS = datetime(2026, 12, 15, 5, 0, tzinfo=UTC)  # 00:00 ET

EXECUTION_BOOKS = ("draftkings", "fanduel", "betmgm", "betrivers", "williamhill_us")
ANCHOR_BOOK = "pinnacle"


def load_schedules(min_season: int = 1999, max_season: int = 2024) -> pd.DataFrame:
    """nflverse schedules, 1999-2024 by default. 2025 is dropped unconditionally."""
    parts = [pd.read_parquet(STATIC / "schedules_1999_2014.parquet"),
             pd.read_parquet(STATIC / "schedules_2015_2025.parquet")]
    df = pd.concat(parts, ignore_index=True)
    df = df[~df["season"].isin(SPENT_SEASONS)]
    df = df[(df["season"] >= min_season) & (df["season"] <= max_season)]
    assert not df["season"].isin(SPENT_SEASONS).any()
    return df.reset_index(drop=True)


def load_schedule_2026() -> pd.DataFrame:
    return pd.read_parquet(STATIC / "schedules_2026_2026.parquet")


def _store_file() -> Path:
    manifest = json.loads((STORE_BASE / "manifest.json").read_text())
    return STORE_BASE / Path(manifest["base"]).name


def load_store(seasons: list[int], markets: list[str], columns: list[str] | None = None) -> pd.DataFrame:
    """Rows of the deduped point-in-time store for the given seasons/markets.

    Reads the store's own on-disk cache (the same frame `PointInTimeStore`
    builds), filtered at the parquet level so a 17M-row file loads in seconds.
    """
    if SPENT_SEASONS & set(seasons):
        raise ValueError("2025 is spent and must never be read")
    dataset = ds.dataset(_store_file(), format="parquet")
    filt = ds.field("season").isin(seasons) & ds.field("market").isin(markets)
    df = dataset.to_table(filter=filt, columns=columns).to_pandas()
    return apply_h5_guard(df)


def apply_h5_guard(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Drop 2026 Wks 10-14 moneyline prices > 3.0 while H5 is sealed."""
    now = now or datetime.now(UTC)
    if now >= H5_SEAL_LIFTS or df.empty:
        return df
    sealed = ((df["season"] == 2026) & df["week"].isin(H5_WEEKS)
              & (df["market"] == "moneyline") & (df["price_decimal"] > H5_PRICE_FLOOR))
    return df[~sealed]


def event_kickoffs(df: pd.DataFrame) -> pd.Series:
    """Kickoff per event = event_start_time on the event's LATEST capture.

    Not MAX(event_start_time) and not the first row: a game flexed EARLIER keeps
    its stale, later kickoff on old rows, which lets in-game captures pass as
    pre-kickoff (orchestrator alert 2026-12-14; 2026_05_CHI_GB, 2026_11_PIT_PHI,
    2026_12_NE_LAC, 2026_14_KC_CIN). Same rule as bet_log._kickoff_for.
    """
    last = df.sort_values("capture_time").groupby("event_id").tail(1)
    return last.set_index("event_id")["event_start_time"]


def pre_kickoff(df: pd.DataFrame) -> pd.DataFrame:
    kick = df["event_id"].map(event_kickoffs(df))
    return df[df["capture_time"] < kick]


# All services were dark 2026-11-26 18:02 -> 12-03 14:46 UTC: Week 12 has no
# valid closes. Close-based metrics on 2026 must drop it and say so.
NO_CLOSE_WEEKS_2026 = frozenset({12})


def closing_quotes(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Last pre-kickoff quote per `keys` (e.g. event, book, market, side, line)."""
    df = pre_kickoff(df).sort_values("capture_time")
    return df.groupby(keys, dropna=False, observed=True).tail(1)


def shin_pair(q_a: float, q_b: float) -> float:
    """Shin-devigged fair probability of side A from two raw implied probs."""
    return float(devig_shin([q_a, q_b]).probabilities[0])


def american_to_decimal(odds: pd.Series) -> pd.Series:
    o = odds.astype(float)
    return np.where(o > 0, 1 + o / 100.0, 1 + 100.0 / o.abs())


def one_sided_boot_p(values: np.ndarray, n: int = 10000, seed: int = 0) -> tuple[float, float, float]:
    """(ci_lo, ci_hi, p) for mean > 0 with an iid bootstrap. Use only when
    rows are already independent (one per game); otherwise use
    `clv.metrics.clustered_bootstrap`."""
    v = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    means = v[rng.integers(0, v.size, size=(n, v.size))].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)), float((means <= 0).mean())


def record(test_id: str, payload: dict) -> None:
    """Append/overwrite one test's result in the session results file."""
    RESULTS_JSON.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(RESULTS_JSON.read_text()) if RESULTS_JSON.exists() else {}
    data[test_id] = {**payload, "recorded_at": datetime.now(UTC).isoformat()}
    RESULTS_JSON.write_text(json.dumps(data, indent=2, default=float))
