"""The alert scoreboard: alerts are the bets of record, so the season review has
to read them (through the seals), not the empty bet log.

Fixture kickoffs and alert times are all in the past, and `now` is pinned so the
Weeks 10-14 moneyline_ev seal is deterministically active.
"""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from src.backtest.season_review import alert_counts_by_week, alert_scoreboard
from src.signal.shadow_log import ShadowObservation, append
from src.store.schema import Market, Side

SEALED_NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)   # before WK10_14_OPENS
OPEN_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)     # after it


def _obs(key: str, strategy: str, event_id: str, alerted: datetime) -> ShadowObservation:
    return ShadowObservation(
        alert_key=key, strategy=strategy, leg="single", alerted_at=alerted, observed_at=alerted,
        is_alert=True, event_id=event_id, market=Market.MONEYLINE, side=Side.HOME, book="draftkings",
        price_american=150, capture_time=alerted,
    )


def test_alert_counts_seal_moneyline_ev_weeks_10_14_and_dedupe_by_alert_key(tmp_path):
    log = tmp_path / "shadow.jsonl"
    t = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    append([
        _obs("a", "moneyline_ev", "2026_09_KC_LV", t),
        _obs("a", "moneyline_ev", "2026_09_KC_LV", t + timedelta(minutes=5)),  # re-alert, same spot
        _obs("b", "moneyline_ev", "2026_11_PIT_PHI", t),                      # sealed
        _obs("c", "steam", "2026_11_PIT_PHI", t),                             # not sealed
    ], log)

    sealed = alert_counts_by_week(log, now=SEALED_NOW)
    assert sealed.loc[9, "moneyline_ev"] == 1
    assert sealed.loc[11, "moneyline_ev"] == -1
    assert sealed.loc[11, "steam"] == 1

    assert alert_counts_by_week(log, now=OPEN_NOW).loc[11, "moneyline_ev"] == 1


def _frame(n: int, strategy: str, inplay_every: int = 0) -> pd.DataFrame:
    start = datetime(2026, 10, 1, tzinfo=UTC)
    rng = np.random.default_rng(0)
    clv = rng.normal(0.0, 0.01, n)
    won = rng.random(n) < 0.4
    return pd.DataFrame({
        "event_id": [f"2026_0{1 + i % 9}_G{i % 20}" for i in range(n)],
        "decision_time": [start + timedelta(hours=i) for i in range(n)],
        "strategy": strategy,
        "stake": 1.0,
        "price_decimal": 2.5,
        "fair_prob": 0.4,
        "won": won,
        "payout": np.where(won, 1.5, -1.0),
        "clv_probability": clv,
        "priced_after_kickoff": [bool(inplay_every) and i % inplay_every == 0 for i in range(n)],
    })


def test_scoreboard_reports_pregame_numbers_without_inplay_legs():
    frame = _frame(60, "steam", inplay_every=3)
    # Make every in-play leg a big loser so excluding them must raise mean CLV.
    frame.loc[frame["priced_after_kickoff"], "clv_probability"] = -0.05

    row = alert_scoreboard(frame, {"steam": "NO"}).iloc[0]

    assert row["n_legs"] == 60 and row["n_inplay"] == 20
    assert row["mean_clv_pregame"] > row["mean_clv"]
    assert row["ci_lo"] <= row["mean_clv"] <= row["ci_hi"]
    assert row["decision_verdict"] == "NO"
    assert row["n_graded"] == 60
    assert np.isclose(row["roi"], frame["payout"].mean())
    assert 0.0 <= row["p_vs_null"] <= 1.0


def test_scoreboard_one_row_per_strategy_and_empty_frame():
    frame = pd.concat([_frame(40, "steam"), _frame(40, "prop_ev")], ignore_index=True)
    assert sorted(alert_scoreboard(frame)["strategy"]) == ["prop_ev", "steam"]
    assert alert_scoreboard(pd.DataFrame()).empty
