"""Point-in-time replay of team_total_scan. Fixtures use a PAST kickoff on
purpose: three CLV bugs once hid behind green tests whose games never closed."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from src.backtest.team_total_replay import (
    FrameStore,
    first_firing,
    over_base_rate,
    pre_kickoff,
    replay,
    replay_event,
    settle,
)

EVENT = "2026_01_NE_SEA"
KICKOFF = datetime(2026, 9, 13, 17, 0, tzinfo=UTC)  # in the past


def _row(t, market, side, price, player=None, stat=None, line=np.nan, event=EVENT, kickoff=KICKOFF):
    dec = 1 + (price / 100 if price > 0 else 100 / -price)
    return {"capture_time": t, "event_id": event, "season": 2026, "week": 1, "home_team": "SEA",
            "away_team": "NE", "event_start_time": kickoff, "book": "pinnacle", "market": market,
            "side": side, "line": line, "player_name": player, "prop_stat": stat,
            "price_american": price, "price_decimal": dec, "implied_prob_raw": 1 / dec}


def _snapshots(late_line: float = 250.5) -> pd.DataFrame:
    """SEA is a home underdog (+150). One QB line per team; SEA's QB line
    moves AFTER kickoff, which no bet may ever see."""
    t0 = KICKOFF - timedelta(days=3)
    rows = []
    for i, t in enumerate([t0, t0 + timedelta(hours=6), t0 + timedelta(hours=12)]):
        rows += [_row(t, "moneyline", "home", 150), _row(t, "moneyline", "away", -170)]
        if i >= 1:  # props post after the first moneyline capture
            for player, line in (("Sam Darnold", 220.5), ("Drake Maye", 230.5)):
                rows += [_row(t, "player_prop", "over", -112, player, "passing_yards", line),
                         _row(t, "player_prop", "under", -108, player, "passing_yards", line)]
    after = KICKOFF + timedelta(minutes=30)
    rows += [_row(after, "player_prop", "over", -112, "Sam Darnold", "passing_yards", late_line),
             _row(after, "player_prop", "under", -108, "Sam Darnold", "passing_yards", late_line)]
    return pd.DataFrame(rows)


def _stats(sea_yards: float = 240.0, other_game_yards: float = 999.0) -> pd.DataFrame:
    return pd.DataFrame([
        {"game_id": EVENT, "player_display_name": "Sam Darnold", "team": "SEA", "passing_yards": sea_yards,
         "rushing_yards": 10.0},
        {"game_id": EVENT, "player_display_name": "Drake Maye", "team": "NE", "passing_yards": 200.0,
         "rushing_yards": 5.0},
        # Same team, a different game: must never leak into this game's settlement.
        {"game_id": "2026_02_SEA_ARI", "player_display_name": "Sam Darnold", "team": "SEA",
         "passing_yards": other_game_yards, "rushing_yards": 0.0},
    ])


def _schedule(home=24, away=20) -> pd.DataFrame:
    return pd.DataFrame([{"game_id": EVENT, "home_team": "SEA", "away_team": "NE",
                          "home_score": home, "away_score": away, "season": 2026, "week": 1}])


def test_frame_store_never_returns_rows_after_decision_time():
    snaps = _snapshots()
    store = FrameStore(snaps)
    t = KICKOFF - timedelta(days=2)
    assert (store.read_as_of(t)["capture_time"] <= t).all()
    assert len(store.read_as_of(t)) < len(snaps)


def test_replay_has_no_look_ahead():
    """Every priced observation: all quotes behind it captured at or before
    the decision time, and the decision time strictly before kickoff."""
    snaps = _snapshots(late_line=999.5)
    obs = replay_event(snaps, "passing_yards", _stats())
    assert not obs.empty
    assert (obs["decision_time"] < obs["kickoff"]).all()
    # The post-kickoff 999.5 line must never become the team total.
    assert (obs["team_total_line"] == 220.5).all()
    first_prop = snaps.loc[snaps["market"] == "player_prop", "capture_time"].min()
    assert (obs["decision_time"] >= first_prop).all()
    for t in obs["decision_time"].unique():
        seen = FrameStore(snaps).read_as_of(t)
        assert seen["capture_time"].max() <= t


def test_only_the_validated_underdog_side_is_priced():
    obs = replay_event(_snapshots(), "passing_yards", _stats())
    assert set(obs["side"]) == {"home"}  # NE at -170 is a favourite: gated
    assert set(obs["bucket"]) == {"underdog"}


def test_first_firing_takes_earliest_and_never_backfills_a_missing_line():
    t = [KICKOFF - timedelta(hours=h) for h in (10, 5, 1)]
    obs = pd.DataFrame({
        "event_id": EVENT, "side": "home", "prop_stat": "passing_yards", "decision_time": t,
        "edge": [0.01, 0.05, 0.06], "team_total_line": [200.5, np.nan, 230.5],
    })
    fired = first_firing(obs, 0.03)
    assert len(fired) == 1
    assert fired["decision_time"].iloc[0] == t[1]
    assert np.isnan(fired["team_total_line"].iloc[0])  # not 230.5 from the future
    assert fired["survived"].iloc[0] == 1.0


def test_first_firing_survival_fails_when_edge_drops():
    t = [KICKOFF - timedelta(hours=h) for h in (10, 5)]
    obs = pd.DataFrame({"event_id": EVENT, "side": "home", "prop_stat": "passing_yards",
                        "decision_time": t, "edge": [0.05, 0.01], "team_total_line": 220.5})
    assert first_firing(obs, 0.03)["survived"].iloc[0] == 0.0


def _one_bet(line=220.5):
    return pd.DataFrame([{"event_id": EVENT, "side": "home", "team": "SEA", "prop_stat": "passing_yards",
                          "decision_time": KICKOFF - timedelta(hours=1), "team_market_prob": 0.4,
                          "vig": 0.05, "edge": 0.08, "team_total_line": line}])


def test_settle_uses_only_this_games_stats_row():
    out = settle(_one_bet(), _schedule(), _stats(sea_yards=240.0, other_game_yards=999.0))
    assert out["actual_team_total"].iloc[0] == 240.0
    assert bool(out["won"].iloc[0])
    lost = settle(_one_bet(), _schedule(), _stats(sea_yards=200.0, other_game_yards=999.0))
    assert not bool(lost["won"].iloc[0])


def test_settle_voids_ties_and_pushes():
    tie = settle(_one_bet(), _schedule(20, 20), _stats())
    assert not tie["settled"].iloc[0]
    push = settle(_one_bet(line=240.0), _schedule(), _stats(sea_yards=240.0))
    assert not push["settled"].iloc[0]


def test_settle_prices_the_over_leg_at_the_given_base_rate():
    half = settle(_one_bet(), _schedule(), _stats())
    measured = settle(_one_bet(), _schedule(), _stats(), base_rate={"passing_yards": 0.6})
    # A likelier over leg is a shorter price: the 0.5 assumption overpays it.
    assert measured["price_decimal"].iloc[0] == pytest.approx(half["price_decimal"].iloc[0] * 0.5 / 0.6)
    assert measured["fair_prob"].iloc[0] == pytest.approx(0.4 * 0.6)
    with pytest.raises(ValueError):
        settle(_one_bet(), _schedule(), _stats(), base_rate={"rushing_yards": 0.6})


def test_replay_end_to_end_settles_one_bet_per_side_and_stat():
    obs = replay(_snapshots(), _stats(), stats=("passing_yards",))
    bets = settle(first_firing(obs, 0.03), _schedule(), _stats())
    assert len(bets) == 1
    assert bets["decision_time"].iloc[0] < KICKOFF
    assert bool(bets["won"].iloc[0])  # SEA won and 240 > 220.5


def test_over_base_rate_ignores_post_kickoff_lines():
    r = over_base_rate(_snapshots(late_line=999.5), _stats(), "passing_yards")
    assert r["n"] == 2
    assert r["rate"] == pytest.approx(0.5)  # SEA 240 > 220.5, NE 200 < 230.5


def test_schedule_kickoff_cuts_off_captures_the_store_still_calls_pre_game():
    """The Odds API nudges event_start_time past the real kickoff once a game
    is under way. A capture between the two is in-game and must never price."""
    snaps = _snapshots()
    early_kick = KICKOFF - timedelta(days=3) + timedelta(hours=9)  # after the 2nd capture, before the 3rd
    obs = replay_event(snaps, "passing_yards", _stats(), kickoff=early_kick)
    assert (obs["decision_time"] < early_kick).all()
    assert obs["decision_time"].nunique() == 1
    via_replay = replay(snaps, _stats(), stats=("passing_yards",), kickoffs={EVENT: early_kick})
    assert (via_replay["decision_time"] < early_kick).all()


def test_pre_kickoff_uses_the_schedule_when_given():
    snaps = _snapshots()
    early_kick = KICKOFF - timedelta(days=3) + timedelta(hours=9)
    assert (pre_kickoff(snaps, {EVENT: early_kick})["capture_time"] < early_kick).all()
    assert len(pre_kickoff(snaps)) > len(pre_kickoff(snaps, {EVENT: early_kick}))
