"""Report-side stale-cache WARNING (`coverage.stale_cache_warning`): warns, never refuses.

Synthetic, past-kickoff fixtures only; nothing reads data/.
"""

from datetime import UTC, datetime, timedelta

import pandas as pd

from src.backtest import season_review
from src.clv import coverage
from src.clv.coverage import (
    REPULL_COMMAND,
    alert_stale_warning,
    stale_cache_warning,
    stale_games,
)
from src.signal.shadow_log import ShadowObservation, append
from src.store.bet_log import LoggedBet
from src.store.pit_store import PointInTimeStore
from src.store.schema import Market, OddsSnapshot, Side

NOW = datetime(2026, 12, 15, 14, tzinfo=UTC)
MNF = datetime(2026, 12, 15, 1, 15, tzinfo=UTC)  # 12h45m before NOW


def _sched(rows):
    """rows: (game_id, gameday, gametime ET, home_score, away_score)."""
    return pd.DataFrame([{"game_id": g, "gameday": d, "gametime": t, "home_score": h, "away_score": a}
                         for g, d, t, h, a in rows])


SCHED = _sched([
    ("2026_14_KC_CIN", "2026-12-13", "13:00", 27, 24),          # final
    ("2026_14_PIT_JAX", "2026-12-14", "20:15", None, None),     # MNF, 12h45m ago, no score
    ("2026_14_LAR_SEA", "2026-12-15", "03:00", None, None),     # 6h ago: inside the grace window
    ("2026_15_A_B", "2026-12-20", "13:00", None, None),         # not played yet
])


def test_only_games_past_the_12h_grace_window_without_a_score_are_stale():
    ids = ["2026_14_KC_CIN", "2026_14_PIT_JAX", "2026_14_LAR_SEA", "2026_15_A_B"]
    assert stale_games(ids, SCHED, {}, NOW) == [("2026_14_PIT_JAX", pd.Timestamp(MNF))]


def test_store_kickoff_wins_over_a_stale_nflverse_time():
    # nflverse (stale) says Sunday 13:00; the store saw the flex to Monday night.
    sched = _sched([("2026_14_PIT_JAX", "2026-12-14", "13:00", None, None)])
    assert stale_games(["2026_14_PIT_JAX"], sched, {"2026_14_PIT_JAX": NOW - timedelta(hours=2)}, NOW) == []
    assert stale_games(["2026_14_PIT_JAX"], sched, {}, NOW) != []


def test_a_game_missing_from_the_schedule_but_seen_by_the_store_is_stale():
    out = stale_games(["2026_13_X_Y"], SCHED, {"2026_13_X_Y": NOW - timedelta(days=5)}, NOW)
    assert [g for g, _ in out] == ["2026_13_X_Y"]


def test_other_seasons_are_skipped():
    # 2023-24 residue in the shadow log can never be covered by the in-season file.
    assert stale_games(["2024_05_KC_LV"], SCHED, {"2024_05_KC_LV": datetime(2024, 10, 6, tzinfo=UTC)}, NOW) == []


def test_warning_text_names_games_and_the_refresh_command(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    SCHED.to_parquet(static / "schedules_2026_2026.parquet")
    text = stale_cache_warning(["2026_14_PIT_JAX", "2026_14_KC_CIN"], None, static, NOW)
    assert text.startswith("WARNING stale static cache: 1 game(s)")
    assert "2026_14_PIT_JAX" in text and "2026_14_KC_CIN" not in text and REPULL_COMMAND in text
    assert stale_cache_warning(["2026_14_KC_CIN"], None, static, NOW) is None


def test_a_missing_schedule_file_warns_for_every_old_game_the_store_saw(tmp_path):
    store = PointInTimeStore(root=tmp_path / "snaps")
    store.write([OddsSnapshot.from_american(
        capture_time=MNF - timedelta(hours=1), event_id="2026_14_PIT_JAX", season=2026, week=14,
        home_team="JAX", away_team="PIT", event_start_time=MNF, book="pinnacle", market=Market.MONEYLINE,
        side=Side.HOME, price_american=-150)])
    assert "2026_14_PIT_JAX" in stale_cache_warning(["2026_14_PIT_JAX"], store, tmp_path / "none", NOW)


def _alert(path, strategy, event_id, t, market=Market.MONEYLINE, side=Side.AWAY):
    append([ShadowObservation(
        alert_key=f"{event_id}|{side.value}|draftkings", strategy=strategy, leg="single", alerted_at=t,
        observed_at=t, is_alert=True, event_id=event_id, market=market, side=side, book="draftkings",
        price_american=250, capture_time=t)], path=path)


def test_alert_warning_goes_through_the_seal(tmp_path):
    """A sealed holdout's games must not surface in a report before its date."""
    log = tmp_path / "shadow.jsonl"
    static = tmp_path / "static"
    static.mkdir()
    SCHED.to_parquet(static / "schedules_2026_2026.parquet")
    _alert(log, "moneyline_ev", "2026_14_PIT_JAX", datetime(2026, 12, 12, tzinfo=UTC))  # H5, sealed until 12-15
    sealed_now = datetime(2026, 12, 14, 23, tzinfo=UTC)
    assert alert_stale_warning(None, log, static, now=sealed_now) is None
    assert "2026_14_PIT_JAX" in alert_stale_warning(None, log, static, now=NOW)  # unsealed


def test_alert_warning_covers_unsealed_strategies(tmp_path):
    log = tmp_path / "shadow.jsonl"
    static = tmp_path / "static"
    static.mkdir()
    SCHED.to_parquet(static / "schedules_2026_2026.parquet")
    _alert(log, "steam", "2026_14_PIT_JAX", datetime(2026, 12, 12, tzinfo=UTC), market=Market.SPREAD)
    assert "2026_14_PIT_JAX" in alert_stale_warning(None, log, static, now=NOW)


def test_season_review_prints_the_warning_for_its_logged_bets(tmp_path, monkeypatch, capsys):
    bet = LoggedBet(placed_at=datetime(2026, 12, 12, tzinfo=UTC), event_id="2026_14_PIT_JAX",
                    market=Market.MONEYLINE, side=Side.AWAY, book="draftkings", price_american=250,
                    stake=1.0, strategy="moneyline_ev")
    monkeypatch.setattr("src.store.bet_log.active_bets", lambda: [bet])
    monkeypatch.setattr("src.store.bet_log.load_settlement_inputs", lambda: (pd.DataFrame(), pd.DataFrame()))
    seen = {}

    def fake_warning(event_ids, store, *a, **k):
        seen["ids"] = list(event_ids)
        return "WARNING stale static cache: synthetic"

    monkeypatch.setattr(coverage, "stale_cache_warning", fake_warning)
    season_review.run(store_root=str(tmp_path / "snaps"))
    assert seen["ids"] == ["2026_14_PIT_JAX"]
    assert "WARNING stale static cache: synthetic" in capsys.readouterr().out
