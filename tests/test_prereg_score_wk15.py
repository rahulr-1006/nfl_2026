from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from src.clv import prereg_score_wk15 as wk15
from src.clv.prereg_score import BlindedError


def test_holdout_weeks_are_blinded_until_2027_01_12_et():
    # 2027-01-12 00:00 ET is 05:00 UTC
    with pytest.raises(BlindedError):
        wk15.check_blind(wk15.HOLDOUT_WEEKS, datetime(2027, 1, 12, 4, 59, tzinfo=UTC))
    with pytest.raises(BlindedError):
        wk15.check_blind([18], datetime(2026, 12, 17, tzinfo=UTC))
    wk15.check_blind(wk15.HOLDOUT_WEEKS, datetime(2027, 1, 12, 5, 0, tzinfo=UTC))


def test_train_weeks_are_never_blinded():
    wk15.check_blind(wk15.TRAIN_WEEKS, datetime(2026, 12, 14, tzinfo=UTC))


def test_score_refuses_before_the_date_even_when_nothing_is_registered():
    with pytest.raises(BlindedError):
        wk15.score(wk15.HOLDOUT_WEEKS, now=datetime(2026, 12, 20, tzinfo=UTC))


def test_unregistered_doc_scores_nothing_and_reads_no_data():
    assert wk15.REGISTERED == ()

    def load():
        raise AssertionError("no data should be read when nothing is registered")

    r = wk15.score(wk15.HOLDOUT_WEEKS, now=datetime(2027, 1, 13, tzinfo=UTC), load=load)
    assert r["verdict"] == "NOTHING REGISTERED"


def _bets(n: int, hit: float, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    price, fair = 5.0, 0.2  # a fair 1-in-5 parlay at 5.0
    won = rng.random(n) < hit
    return pd.DataFrame({"event_id": [f"2026_15_G{i}" for i in range(n)], "won": won,
                         "price_decimal": price, "fair_prob": fair,
                         "ret": np.where(won, price - 1, -1.0)})


def test_pass_bar_passes_a_large_real_edge_and_fails_noise_and_small_samples():
    strong = wk15.pass_bar(_bets(400, 0.40))
    assert all(strong["conditions"].values())
    noise = wk15.pass_bar(_bets(400, 0.20))
    assert not noise["conditions"]["3_ci_excludes_zero"]
    small = wk15.pass_bar(_bets(20, 0.40))
    assert not small["conditions"]["1_n_and_games"]


def test_frozen_tt1_rule_matches_the_train_run():
    from src.signal.team_total_scan import DEFAULT_EDGE_THRESHOLD

    assert wk15.TT1_THRESHOLD == DEFAULT_EDGE_THRESHOLD
    assert set(wk15.TT1_P_OVER) == {"passing_yards", "rushing_yards"}


# --- D1 (rushing unders), a [DECIDE] option: rule frozen before any look ---

def _quote(t, book, side, price, player="Kenneth Walker", line=60.5, event="2026_15_SF_LAC"):
    dec = 1 + (price / 100 if price > 0 else 100 / -price)
    return {"capture_time": t, "event_id": event, "event_start_time": KICK, "book": book,
            "market": "player_prop", "prop_stat": "rushing_yards", "side": side, "line": line,
            "player_name": player, "price_american": price, "price_decimal": dec, "implied_prob_raw": 1 / dec}


KICK = datetime(2026, 12, 18, 1, 15, tzinfo=UTC)


def _d1_snaps():
    from datetime import timedelta
    t = KICK - timedelta(hours=1)
    return pd.DataFrame([
        _quote(t, "pinnacle", "under", -110), _quote(t, "pinnacle", "over", -110),
        _quote(t, "fanduel", "under", -105), _quote(t, "fanduel", "over", -115),
        _quote(t, "draftkings", "under", -112), _quote(t, "draftkings", "over", -108),
        _quote(t, "betmgm", "under", +120, line=59.5),  # different line: not comparable
        _quote(t - timedelta(hours=3), "betrivers", "under", +150),  # stale vs Pinnacle
        _quote(KICK + timedelta(minutes=10), "williamhill_us", "under", +200),  # in-game
    ])


def test_d1_prices_best_fresh_under_at_pinnacles_line_once_per_player_game():
    priced = wk15.price_d1(_d1_snaps(), {"2026_15_SF_LAC": KICK})
    assert len(priced) == 1
    row = priced.iloc[0]
    assert row["book"] == "fanduel" and row["line"] == 60.5
    assert row["fair_prob"] == pytest.approx(0.5)
    assert row["opposite_price_decimal"] == pytest.approx(1 + 100 / 115)
    assert row["capture_time"] < KICK


def test_d1_settlement_voids_inactive_players_and_pushes():
    priced = wk15.price_d1(_d1_snaps(), {"2026_15_SF_LAC": KICK})
    stats = pd.DataFrame({"game_id": ["2026_15_SF_LAC", "2026_14_SEA_X"],
                          "player_display_name": ["Kenneth Walker", "Kenneth Walker"],
                          "rushing_yards": [40.0, 999.0]})
    out = wk15.settle_d1(priced, stats)
    assert bool(out["won"].iloc[0]) and out["actual"].iloc[0] == 40.0  # own game's row only
    assert wk15.settle_d1(priced, stats.iloc[1:]).empty  # inactive: void


def test_d1_n_eff_and_planned_n_gate(monkeypatch):
    bets = pd.DataFrame({"event_id": ["a", "a", "b", "b"]})
    assert wk15.n_eff(bets, icc=0.0) == 4
    assert wk15.n_eff(bets, icc=1.0) == pytest.approx(2)
    assert wk15.n_eff(bets, icc=-0.5) == 4  # floored at 0, never inflated
    monkeypatch.setattr(wk15, "D1_PLANNED_N", 1100)
    sched = pd.DataFrame({"game_id": ["2026_15_SF_LAC"], "gameday": ["2026-12-17"], "gametime": ["20:15"]})
    with pytest.raises(BlindedError):
        wk15.prepare_d1(_d1_snaps(), sched, pd.DataFrame(columns=["game_id", "player_display_name", "rushing_yards"]),
                        wk15.HOLDOUT_WEEKS)
