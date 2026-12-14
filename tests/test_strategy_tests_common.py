"""Guards for the 2026-12-14 strategy-test scripts (scripts/strategy_tests/).

These pin down the data rules every card relies on: 2025 is never read, the
H5 seal holds until it lifts, and the kickoff for a game flexed EARLIER comes
from its latest capture, so in-game captures never pass as pre-kickoff.
Fixtures use past kickoffs on purpose (3 CLV bugs once hid behind fixtures
that never reached a kickoff).
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from scripts.strategy_tests import _common
from scripts.strategy_tests.a2_dependence_screen import loo_z
from scripts.strategy_tests.b1_passing_identity import main_lines


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def test_load_store_refuses_the_spent_2025_season():
    with pytest.raises(ValueError, match="2025 is spent"):
        _common.load_store([2024, 2025], ["moneyline"])


def test_h5_guard_drops_sealed_longshot_prices_until_the_seal_lifts():
    df = pd.DataFrame({
        "season": [2026, 2026, 2026, 2026],
        "week": [11, 11, 9, 11],
        "market": ["moneyline", "moneyline", "moneyline", "spread"],
        "price_decimal": [3.4, 1.4, 3.4, 3.4],
    })
    before = _common.apply_h5_guard(df, now=datetime(2026, 12, 14, 12, tzinfo=UTC))
    assert list(before.index) == [1, 2, 3]  # only the Wk 11 ML longshot is withheld
    after = _common.apply_h5_guard(df, now=datetime(2026, 12, 15, 6, tzinfo=UTC))
    assert len(after) == 4


def test_kickoff_for_a_game_flexed_earlier_comes_from_the_latest_capture():
    # Scheduled 20:15, flexed to 17:00. The early row still carries 20:15; the
    # 17:30 row is an in-game capture.
    df = pd.DataFrame({
        "event_id": ["2026_05_CHI_GB"] * 3,
        "capture_time": [_ts("2026-10-08 12:00"), _ts("2026-10-11 16:30"), _ts("2026-10-11 17:30")],
        "event_start_time": [_ts("2026-10-11 20:15"), _ts("2026-10-11 17:00"), _ts("2026-10-11 17:00")],
    })
    assert _common.event_kickoffs(df)["2026_05_CHI_GB"] == _ts("2026-10-11 17:00")
    kept = _common.pre_kickoff(df)
    assert kept["capture_time"].tolist() == [_ts("2026-10-08 12:00"), _ts("2026-10-11 16:30")]
    # The buggy MAX(event_start_time) rule would have kept the in-game row.
    assert (df["capture_time"] < df["event_start_time"].max()).sum() == 3


def test_schedules_loader_never_returns_2025():
    if not (_common.STATIC / "schedules_1999_2014.parquet").exists():
        pytest.skip("1999-2014 schedules not pulled in this checkout")
    s = _common.load_schedules(2020, 2030)
    assert 2025 not in set(s["season"])
    assert s["season"].max() == 2024


def test_loo_z_excludes_the_game_itself():
    df = pd.DataFrame({"player_id": ["a"] * 6, "season": [2020] * 6,
                       "x": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]})
    z = loo_z(df, "x")
    others = df["x"].drop(index=0)
    expected = (10.0 - others.mean()) / others.std(ddof=1)
    assert z.iloc[0] == pytest.approx(expected)
    assert np.isnan(loo_z(df.head(4), "x")).all()  # < 4 other games -> undefined


def test_main_line_is_the_one_closest_to_even():
    base = {"event_id": "e", "season": 2023, "week": 1, "home_team": "H", "away_team": "A",
            "player_name": "QB One", "prop_stat": "passing_yards", "book": "pinnacle"}
    rows = [
        {**base, "line": 230.5, "side": "over", "price_decimal": 1.91},
        {**base, "line": 230.5, "side": "under", "price_decimal": 1.91},
        {**base, "line": 250.5, "side": "over", "price_decimal": 2.60},
        {**base, "line": 250.5, "side": "under", "price_decimal": 1.48},
    ]
    out = main_lines(pd.DataFrame(rows))
    assert out["line"].tolist() == [230.5]
