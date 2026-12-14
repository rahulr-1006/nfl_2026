"""End-to-end dry run of the H6 scorer (opener movement, Weeks 11-18) on a synthetic world.

Nothing here reads data/. The world: 8 teams with fixed strengths play
2015-2022 (Elo burn-in and the Platt calibration seasons) and 2026 Weeks 11-18,
4 games a week (32 holdout games >= MIN_GAMES 30). Pinnacle moneyline
snapshots sit in a tmp `PointInTimeStore`: an early quote 1h before T-120h and
a close 20 min before kickoff. Kickoffs are all in the past; the scorer runs
with `now` = 2027-01-13, after its 01-12 unlock.

Built in two passes because H6's signal is relative to the model: pass 1 writes
only early prices and runs the production `build_frame` to learn each game's
d = p_model - p_early. Pass 2 writes the close, either moving halfway toward
the model (**edge** -> PASS) or moving at random (**null** -> FAIL).
"""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from src.backtest.opener_movement import build_frame, fit_elo_calibration
from src.clv import prereg_score_opener as h6
from src.clv.coverage import CoverageError
from src.features.load_static import kickoffs_utc
from src.model.elo import compute_team_elo_ratings
from src.store.pit_store import PointInTimeStore
from src.store.schema import Market, OddsSnapshot, Side

NOW = datetime(2027, 1, 13, 12, tzinfo=UTC)
TEAMS = ["KC", "BUF", "BAL", "CIN", "PIT", "CLE", "JAX", "NYG"]
STRENGTH = dict(zip(TEAMS, np.linspace(-0.9, 0.9, len(TEAMS)), strict=True))
WEEK11 = datetime(2026, 11, 22, 18, tzinfo=UTC)


def _result(rng, home, away):
    p_home = 1 / (1 + np.exp(-(STRENGTH[home] - STRENGTH[away] + 0.15)))
    return (24.0, 17.0) if rng.random() < p_home else (17.0, 24.0)


def _row(season, week, home, away, kickoff_utc, score):
    et = pd.Timestamp(kickoff_utc).tz_convert("America/New_York")
    return {"game_id": f"{season}_{week:02d}_{away}_{home}", "season": season, "week": week,
            "game_type": "REG", "home_team": home, "away_team": away,
            "gameday": et.strftime("%Y-%m-%d"), "gametime": et.strftime("%H:%M"),
            "home_score": score[0], "away_score": score[1]}


def _schedules(rng):
    hist = []
    for season in range(2015, 2023):
        week = 1
        for i, home in enumerate(TEAMS):
            for away in TEAMS[i + 1:]:
                for h, a in ((home, away), (away, home)):
                    ko = datetime(season, 9, 10, 17, tzinfo=UTC) + timedelta(days=7 * (week // 4), hours=week % 4)
                    hist.append(_row(season, week // 4 + 1, h, a, ko, _result(rng, h, a)))
                    week += 1
    cur = []
    for wk in range(11, 19):
        order = TEAMS[wk % 8:] + TEAMS[:wk % 8]
        for i in range(4):
            home, away = order[2 * i], order[2 * i + 1]
            ko = WEEK11 + timedelta(days=7 * (wk - 11), hours=3 * (i % 2))
            cur.append(_row(2026, wk, home, away, ko, _result(rng, home, away)))
    return pd.DataFrame(hist), pd.DataFrame(cur)


def _american(p: float, vig: float = 0.02) -> int:
    dec = 1 / (p * (1 + vig))
    return round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))


def _pin(row, t, p_home):
    kw = {"capture_time": t, "event_id": row["game_id"], "season": 2026, "week": int(row["week"]),
          "home_team": row["home_team"], "away_team": row["away_team"], "event_start_time": row["kickoff"],
          "book": "pinnacle", "market": Market.MONEYLINE}
    return [OddsSnapshot.from_american(side=Side.HOME, price_american=_american(p_home), **kw),
            OddsSnapshot.from_american(side=Side.AWAY, price_american=_american(1 - p_home), **kw)]


def build_world(tmp_path, edge: bool, seed: int = 0):
    rng = np.random.default_rng(seed)
    hist, cur = _schedules(rng)
    static = tmp_path / "static"
    static.mkdir()
    hist.to_parquet(static / "schedules_2015_2025.parquet")  # synthetic: no 2023-2025 rows at all
    cur.to_parquet(static / "schedules_2026_2026.parquet")

    cur = cur.assign(kickoff=kickoffs_utc(cur).to_numpy())
    store = PointInTimeStore(root=tmp_path / "snaps")
    p_early = dict(zip(cur["game_id"], rng.uniform(0.30, 0.70, len(cur)), strict=True))
    for row in cur.to_dict("records"):  # pass 1: early prices only
        store.write(_pin(row, row["kickoff"] - timedelta(hours=121), p_early[row["game_id"]]))

    p_model = _model_probs(tmp_path / "probe", h6.load_schedule(static), cur, p_early)

    for row in cur.to_dict("records"):  # pass 2: the close
        g = row["game_id"]
        d = p_model[g] - p_early[g]
        move = 0.5 * d + rng.normal(0, 0.005) if edge else rng.normal(0, 0.04)
        store.write(_pin(row, row["kickoff"] - timedelta(minutes=20), float(np.clip(p_early[g] + move, 0.05, 0.95))))
    return store, static


def _model_probs(root, schedule, cur, p_early) -> dict:
    """p_model per game, from the production build_frame on a throwaway store
    whose close equals the early price (p_model doesn't depend on the close)."""
    kick = pd.Series(kickoffs_utc(schedule).to_numpy(), index=schedule["game_id"])
    probe = PointInTimeStore(root=root)
    for row in cur.to_dict("records"):
        p = p_early[row["game_id"]]
        probe.write(_pin(row, row["kickoff"] - timedelta(hours=121), p) + _pin(row, row["kickoff"] - timedelta(minutes=30), p))
    ratings = compute_team_elo_ratings(schedule)
    frame, _ = build_frame(probe, schedule, kick, cur["game_id"].tolist(), fit_elo_calibration(schedule, ratings),
                           ratings, now=NOW)
    return dict(zip(frame["event_id"], frame["p_model"], strict=True))


def _score(world):
    store, static = world
    return h6.score(store, now=NOW, static_dir=static)


def test_edge_world_passes_all_three_conditions(tmp_path):
    r, excluded = _score(build_world(tmp_path, edge=True))
    assert r["games"] == 32 and sum(excluded.values()) == 0
    assert list(r["conditions"]) == ["1_n_games", "2_beta_positive", "3_ci_excludes_zero_and_p"]
    assert r["beta"] > 0 and r["ci_lo"] > 0
    assert r["verdict"] == "PASS"


def test_null_world_fails(tmp_path):
    r, _ = _score(build_world(tmp_path, edge=False))
    assert r["games"] == 32
    assert r["verdict"] == "FAIL"
    assert not r["conditions"]["3_ci_excludes_zero_and_p"]


def test_one_unplayed_holdout_game_refuses_before_any_number(tmp_path):
    world = build_world(tmp_path, edge=True)
    _, static = world
    cur = pd.read_parquet(static / "schedules_2026_2026.parquet")
    last = cur["game_id"].iloc[-1]
    cur.loc[cur["game_id"] == last, ["home_score", "away_score"]] = np.nan
    cur.to_parquet(static / "schedules_2026_2026.parquet")
    with pytest.raises(CoverageError, match=last):
        _score(world)


@pytest.mark.parametrize("edge", [True, False])
def test_guard_is_refusal_only_output_is_byte_identical(tmp_path, monkeypatch, edge):
    world = build_world(tmp_path, edge=edge)
    with_guard = h6.format_result(*_score(world))
    monkeypatch.setattr(h6, "require_coverage", lambda *a, **k: 0)
    assert h6.format_result(*_score(world)) == with_guard
