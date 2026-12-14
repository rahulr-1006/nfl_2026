"""A game flexed EARLIER must stop counting as upcoming at its REAL kickoff.

Regression tests for the 2026-12-14 audit. The store held three kickoffs for
2026_14_KC_CIN: 21:25 UTC (captured before the flex), 18:00 (after it) and
18:02:49 (in-game captures, where the Odds API reports the actual start). The
live steam/middle pre-filter read the FIRST row and `kickoffs_from_store` read
the MAX, so both said 21:25 and the scanners alerted on in-game prices for the
first 3h25m of the game. The collector separately froze the static schedule's
kickoffs at startup and never looked at the API's commence_time.

Every fixture kickoff is in the past relative to a fixed `as_of`, because the
bug only exists after the real kickoff has passed.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pandas as pd

from src.backtest.middling import restrict_to_upcoming_events
from src.collect.client import OddsApiResponse
from src.collect.config import Config
from src.collect.scheduler import (
    CollectorContext,
    effective_kickoffs,
    refresh_kickoffs,
    tick,
)
from src.collect.transform import MatchResult
from src.signal.live_scan import upcoming_only
from src.store.pit_store import (
    PointInTimeStore,
    drop_started_events,
    kickoffs_from_store,
    latest_kickoffs,
)
from src.store.schema import Market, OddsSnapshot, Side

STALE_KO = datetime(2026, 12, 13, 21, 25, tzinfo=UTC)   # pre-flex schedule
REAL_KO = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)     # after the flex
ACTUAL_KO = datetime(2026, 12, 13, 18, 2, 49, tzinfo=UTC)  # API rewrite once live
MID_GAME = datetime(2026, 12, 13, 19, 0, tzinfo=UTC)   # between REAL and STALE


def _snap(capture: datetime, kickoff: datetime, event_id: str = "2026_14_KC_CIN", price: int = -110) -> OddsSnapshot:
    return OddsSnapshot.from_american(
        capture_time=capture, event_id=event_id, season=2026, week=14, home_team="CIN", away_team="KC",
        event_start_time=kickoff, book="pinnacle", market=Market.MONEYLINE, side=Side.HOME,
        price_american=price,
    )


def _flexed_store(tmp_path) -> PointInTimeStore:
    store = PointInTimeStore(root=tmp_path / "snapshots")
    # Written newest-first so file order cannot stand in for capture order.
    store.write([_snap(datetime(2026, 12, 13, 18, 30, tzinfo=UTC), ACTUAL_KO, price=+150)])  # in-game
    store.write([_snap(datetime(2026, 12, 13, 17, 25, tzinfo=UTC), REAL_KO)])                # last pre-game
    store.write([_snap(datetime(2026, 8, 17, 8, 25, tzinfo=UTC), STALE_KO)])                 # pre-flex
    return store


def test_latest_kickoffs_uses_the_most_recent_capture_not_max_or_first(tmp_path):
    df = _flexed_store(tmp_path).read_as_of(MID_GAME)
    assert df["event_start_time"].max() == STALE_KO  # the trap the old code fell into
    assert latest_kickoffs(df)["2026_14_KC_CIN"] == ACTUAL_KO


def test_kickoffs_from_store_reports_the_flexed_kickoff(tmp_path):
    assert kickoffs_from_store(_flexed_store(tmp_path), as_of=MID_GAME)["2026_14_KC_CIN"] == ACTUAL_KO


def test_kickoffs_from_store_before_kickoff_reports_the_api_time_then_known(tmp_path):
    # At 17:30 the newest capture says 18:00 -- the pre-flex 21:25 row must not win.
    as_of = datetime(2026, 12, 13, 17, 30, tzinfo=UTC)
    assert kickoffs_from_store(_flexed_store(tmp_path), as_of=as_of)["2026_14_KC_CIN"] == REAL_KO


def test_live_filters_drop_a_flexed_game_once_it_has_really_started(tmp_path):
    df = _flexed_store(tmp_path).read_as_of(MID_GAME)
    assert upcoming_only(df, MID_GAME).empty
    assert restrict_to_upcoming_events(df, MID_GAME).empty
    assert drop_started_events(df, MID_GAME).empty


def test_live_filters_keep_the_whole_event_before_kickoff(tmp_path):
    as_of = datetime(2026, 12, 13, 17, 30, tzinfo=UTC)
    df = _flexed_store(tmp_path).read_as_of(as_of)
    assert len(df) == 2
    # Whole event kept, the pre-flex row included: per-event logic sees all of it.
    assert len(upcoming_only(df, as_of)) == 2
    assert len(restrict_to_upcoming_events(df, as_of)) == 2


def test_other_events_are_unaffected_by_one_flexed_game(tmp_path):
    store = _flexed_store(tmp_path)
    later = datetime(2026, 12, 14, 1, 15, tzinfo=UTC)
    store.write([_snap(datetime(2026, 12, 13, 12, 0, tzinfo=UTC), later, event_id="2026_14_PIT_JAX")])
    df = store.read_as_of(MID_GAME)
    assert set(upcoming_only(df, MID_GAME)["event_id"]) == {"2026_14_PIT_JAX"}


def test_upcoming_only_on_a_report_frame_still_filters_per_row():
    # Scanner reports carry no capture_time: one row per spot, filtered as before.
    report = pd.DataFrame({
        "event_id": ["a", "b"],
        "event_start_time": [MID_GAME - timedelta(hours=1), MID_GAME + timedelta(hours=1)],
    })
    assert upcoming_only(report, MID_GAME)["event_id"].tolist() == ["b"]


# --- collector pacing --------------------------------------------------------


def _ctx(tmp_path, client) -> CollectorContext:
    config = Config(api_key="key", store_root=tmp_path / "snapshots", state_path=tmp_path / "state.json")
    return CollectorContext(
        config=config,
        client=client,
        store=PointInTimeStore(root=config.store_root),
        schedule_index={
            (2026, "CIN", "KC"): MatchResult(
                event_id="2026_14_KC_CIN", season=2026, week=14, home_abbr="CIN", away_abbr="KC"
            )
        },
        name_to_abbr={"Cincinnati Bengals": "CIN", "Kansas City Chiefs": "KC"},
        upcoming_kickoffs=[STALE_KO],
        kickoffs_by_event={"2026_14_KC_CIN": STALE_KO},
    )


def test_refresh_kickoffs_prefers_the_api_time_and_ignores_unknown_events(tmp_path):
    ctx = _ctx(tmp_path, MagicMock())
    moved = refresh_kickoffs(ctx, {"2026_14_KC_CIN": REAL_KO, "2099_01_X_Y": REAL_KO})
    assert moved == ["2026_14_KC_CIN"]
    assert effective_kickoffs(ctx) == [REAL_KO]
    assert refresh_kickoffs(ctx, {"2026_14_KC_CIN": REAL_KO}) == []  # unchanged -> no repeat


def test_tick_repaces_on_the_api_commence_time(tmp_path):
    client = MagicMock()
    event = {
        "home_team": "Cincinnati Bengals",
        "away_team": "Kansas City Chiefs",
        "commence_time": "2026-12-13T18:00:00Z",
        "bookmakers": [{
            "key": "pinnacle",
            "markets": [{"key": "h2h", "outcomes": [
                {"name": "Kansas City Chiefs", "price": -150}, {"name": "Cincinnati Bengals", "price": 130},
            ]}],
        }],
    }
    client.get_odds.return_value = OddsApiResponse(
        events=[event], remaining_credits=90_000, used_credits=10, last_cost=3,
        fetched_at=datetime(2026, 12, 12, 12, 0, tzinfo=UTC),
    )
    ctx = _ctx(tmp_path, client)

    tick(ctx)

    assert ctx.kickoffs_by_event["2026_14_KC_CIN"] == REAL_KO
    assert effective_kickoffs(ctx) == [REAL_KO]
