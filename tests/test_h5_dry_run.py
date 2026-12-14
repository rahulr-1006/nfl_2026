"""End-to-end dry run of the H5 scorer on a synthetic world.

Nothing here reads the real shadow log, store or static cache. The world is
built through the production writers so every row is real-shaped:
`shadow_log.record_alert` with the monitor's own moneyline key
(`event|side|book`), `shadow_log.recheck` for the survival rows, and
`OddsSnapshot` batches in a tmp `PointInTimeStore`. Every kickoff is in the
past (Weeks 10-14 of 2026, 11-15 .. 12-13), and the scorer runs with `now`
after the 12-15 unlock, so the seal and the blind both lift the way they will
on the day.

Two worlds:
- **edge**: the soft book's longshot beats Pinnacle's close and wins often
  enough -> all six conditions computed, verdict PASS.
- **adverse**: Pinnacle's close moves away from the longshot (entry EV was
  +2.6%, closing EV about -8%), outcomes near the fair rate -> verdict FAIL.

Plus the golden test the orchestrator asked for: on a fully covered world,
`format_result(score(...))` is byte-identical with and without the guard.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.clv import prereg_score_wk10 as h5
from src.clv.coverage import CoverageError
from src.signal.shadow_log import recheck, record_alert
from src.store.pit_store import PointInTimeStore
from src.store.schema import Market, OddsSnapshot, Side

NOW = datetime(2026, 12, 15, 6, tzinfo=UTC)  # after the 00:00 ET unlock
WEEK10_KICKOFF = datetime(2026, 11, 15, 18, tzinfo=UTC)
TEAMS = ["ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB", "HOU", "IND",
         "JAX", "KC", "LV", "LAC", "LAR", "MIA", "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SEA",
         "SF", "TB", "TEN", "WAS"]


def ML_KEY(r):
    return f"{r['event_id']}|{r['side']}|{r['book']}"


def _games(per_week: int = 4) -> list[dict]:
    out = []
    for wk in range(10, 15):
        for i in range(per_week):
            away, home = TEAMS[(2 * i + wk) % 32], TEAMS[(2 * i + wk + 1) % 32]
            out.append({"event_id": f"2026_{wk}_{away}_{home}", "week": wk, "home": home, "away": away,
                        "kickoff": WEEK10_KICKOFF + timedelta(days=7 * (wk - 10), hours=3 * (i % 2))})
    return out


def _snap(g, t, book, side, price):
    return OddsSnapshot.from_american(
        capture_time=t, event_id=g["event_id"], season=2026, week=g["week"], home_team=g["home"],
        away_team=g["away"], event_start_time=g["kickoff"], book=book, market=Market.MONEYLINE,
        side=side, price_american=price)


def build_world(tmp_path, edge: bool, seed: int = 0, drop_score: str | None = None):
    """(store, shadow log path, static dir, games) for one synthetic Weeks 10-14."""
    rng = np.random.default_rng(seed)
    games = _games()
    store = PointInTimeStore(root=tmp_path / "snaps")
    log = tmp_path / "shadow_log.jsonl"
    close_away = 220 if edge else 300  # edge: Pinnacle moves toward the longshot; adverse: away from it

    for g in games:
        ko = g["kickoff"]
        t_entry, t_recheck, t_close = ko - timedelta(days=3), ko - timedelta(days=3) + timedelta(minutes=15), \
            ko - timedelta(minutes=20)
        store.write([
            _snap(g, t_entry, "pinnacle", Side.HOME, -300), _snap(g, t_entry, "pinnacle", Side.AWAY, 260),
            _snap(g, t_entry, "draftkings", Side.HOME, -360), _snap(g, t_entry, "draftkings", Side.AWAY, 280),
            _snap(g, t_entry, "fanduel", Side.HOME, -360), _snap(g, t_entry, "fanduel", Side.AWAY, 285),
            _snap(g, t_entry, "betmgm", Side.HOME, 140), _snap(g, t_entry, "betmgm", Side.AWAY, -170),
        ])
        # The monitor alerts at the capture, then re-alerts 6h later on a
        # bigger edge: shadow_alerts_as_bets must keep only the earliest.
        spots = pd.DataFrame([
            {"event_id": g["event_id"], "side": "away", "book": "draftkings", "price_american": 280,
             "edge": 0.03, "capture_time": t_entry},
            {"event_id": g["event_id"], "side": "away", "book": "fanduel", "price_american": 285,
             "edge": 0.04, "capture_time": t_entry},
            # a short price (decimal 2.4): outside H5's > 3.0 region, must be dropped
            {"event_id": g["event_id"], "side": "home", "book": "betmgm", "price_american": 140,
             "edge": 0.05, "capture_time": t_entry},
        ])
        record_alert(spots, "moneyline_ev", ML_KEY, now=t_entry + timedelta(minutes=2), path=log)
        store.write([_snap(g, t_recheck, "draftkings", Side.AWAY, 280), _snap(g, t_recheck, "fanduel", Side.AWAY, 275),
                     _snap(g, t_recheck, "draftkings", Side.HOME, -360), _snap(g, t_recheck, "fanduel", Side.HOME, -350)])
        recheck(store, as_of=t_recheck + timedelta(minutes=1), path=log)
        record_alert(spots.iloc[:1].assign(edge=0.06, capture_time=t_entry + timedelta(hours=6)),
                     "moneyline_ev", ML_KEY, now=t_entry + timedelta(hours=6), path=log)
        store.write([
            _snap(g, t_close, "pinnacle", Side.HOME, -250 if edge else -350),
            _snap(g, t_close, "pinnacle", Side.AWAY, close_away),
            _snap(g, t_close, "draftkings", Side.HOME, -300), _snap(g, t_close, "draftkings", Side.AWAY, 240),
        ])

    # One bad quote (entry EV far above 15%) on the first game, plus a Week 9
    # leg and a prop leg that must both stay out of H5.
    g0 = games[0]
    record_alert(pd.DataFrame([{"event_id": g0["event_id"], "side": "away", "book": "caesars",
                                "price_american": 700, "edge": 0.9, "capture_time": g0["kickoff"] - timedelta(days=3)}]),
                 "moneyline_ev", ML_KEY, now=g0["kickoff"] - timedelta(days=3), path=log)
    record_alert(pd.DataFrame([{"event_id": "2026_09_DAL_ARI", "side": "away", "book": "draftkings",
                                "price_american": 300, "edge": 0.03, "capture_time": WEEK10_KICKOFF - timedelta(days=8)}]),
                 "moneyline_ev", ML_KEY, now=WEEK10_KICKOFF - timedelta(days=8), path=log)

    # Results: edge world -> the away longshot wins 45%; adverse world -> ~25%.
    p_away = 0.45 if edge else 0.25
    away_wins = rng.random(len(games)) < p_away
    sched = pd.DataFrame([{
        "game_id": g["event_id"], "season": 2026, "week": g["week"], "game_type": "REG",
        "home_team": g["home"], "away_team": g["away"],
        "gameday": (g["kickoff"] - timedelta(hours=5)).strftime("%Y-%m-%d"),
        "gametime": (g["kickoff"] - timedelta(hours=5)).strftime("%H:%M"),
        "home_score": 17.0 if w else 24.0, "away_score": 24.0 if w else 17.0,
    } for g, w in zip(games, away_wins, strict=True)])
    if drop_score is not None:
        sched.loc[sched["game_id"] == drop_score, ["home_score", "away_score"]] = np.nan
    static = tmp_path / "static"
    static.mkdir()
    sched.to_parquet(static / "schedules_2026_2026.parquet")
    return store, log, static, games


def _score(world):
    store, log, static, _ = world
    return h5.score(store, h5.HOLDOUT_WEEKS, as_of=NOW, now=NOW, path=log, static_dir=static)


def test_edge_world_produces_a_full_six_condition_pass(tmp_path):
    r = _score(build_world(tmp_path, edge=True))
    assert list(r["conditions"]) == ["1_n_and_games", "2_mean_positive", "3_ci_excludes_zero",
                                     "4_beats_random_null", "5_survival", "6_bh_family"]
    # 20 games x {draftkings, fanduel} away legs; the re-alert, the betmgm short
    # price, the Week 9 leg and the bad quote never reach the primary metric.
    assert r["legs_logged"] == 41 and r["excluded_bad_quote"] == 1
    assert (r["n"], r["games"]) == (40, 20)
    assert r["mean_close_ev"] > 0 and r["ci_lo"] > 0
    assert r["survival"] is not None and r["survival"] >= 0.5
    assert r["family_size"] == 1
    assert r["verdict"] == "PASS" and all(r["conditions"].values())


def test_adverse_world_fails(tmp_path):
    r = _score(build_world(tmp_path, edge=False))
    assert len(r["conditions"]) == 6
    assert r["verdict"] == "FAIL"
    assert r["mean_close_ev"] < 0
    assert not r["conditions"]["2_mean_positive"] and not r["conditions"]["3_ci_excludes_zero"]


def test_verdict_is_pass_only_when_every_condition_holds(tmp_path):
    for i, edge in enumerate((True, False)):
        r = _score(build_world(tmp_path / str(i), edge=edge))
        assert (r["verdict"] == "PASS") == all(r["conditions"].values())


def test_format_result_prints_every_condition(tmp_path):
    text = h5.format_result(_score(build_world(tmp_path, edge=True)), h5.HOLDOUT_WEEKS)
    for name in ("1_n_and_games", "2_mean_positive", "3_ci_excludes_zero", "4_beats_random_null",
                 "5_survival", "6_bh_family"):
        assert name in text
    assert text.splitlines()[2] == "H5: PASS"


def test_mnf_not_final_refuses_before_any_number(tmp_path):
    world = build_world(tmp_path, edge=True, drop_score=_games()[-1]["event_id"])
    with pytest.raises(CoverageError, match=_games()[-1]["event_id"]):
        _score(world)


@pytest.mark.parametrize("edge", [True, False])
def test_guard_is_refusal_only_output_is_byte_identical(tmp_path, monkeypatch, edge):
    """Golden test: on a fully covered world the guard changes nothing."""
    world = build_world(tmp_path, edge=edge)
    with_guard = h5.format_result(_score(world), h5.HOLDOUT_WEEKS)
    monkeypatch.setattr(h5, "require_coverage", lambda *a, **k: 0)
    without_guard = h5.format_result(_score(world), h5.HOLDOUT_WEEKS)
    assert with_guard == without_guard


# --- EXPLORATORY one-bet-per-(game, side) line (§6, 2026-12-14) -------------
# tests/golden/h5_dry_run_*.txt are format_result outputs captured from the
# staged scorer BEFORE this block existed. The primary output must still match
# them byte for byte, with the exploratory block only appended after.

GOLDEN = Path(__file__).parent / "golden"


@pytest.mark.parametrize("name,edge", [("edge", True), ("adverse", False)])
def test_primary_output_is_byte_identical_to_before_the_exploratory_block(tmp_path, name, edge):
    golden = (GOLDEN / f"h5_dry_run_{name}.txt").read_text().rstrip("\n")
    text = h5.format_result(_score(build_world(tmp_path, edge=edge)), h5.HOLDOUT_WEEKS)
    assert text.startswith(golden)
    # Appended after the verdict: the rule K/S line (no leg hit in this world), then the exploratory block.
    rest = text[len(golden):].split("\n")
    assert rest[1] == ("  EXCLUSIONS (pre-declared 2026-12-14, applied before scoring): "
                       "K_post_kickoff 0 leg(s) []; S_stale_entry_quote 0 leg(s) []; C_stale_close 0 leg(s) []")
    assert rest[2].startswith("  REPORTED ONLY, not in verdict -- realized ROI incl. stale-close legs: ")
    assert rest[4].startswith("  EXPLORATORY, not in verdict -- one bet per (game, side)")


def test_exploratory_block_never_feeds_the_verdict(tmp_path, monkeypatch):
    """Even a degenerate exploratory frame leaves the primary bytes untouched."""
    world = build_world(tmp_path, edge=True)
    golden = (GOLDEN / "h5_dry_run_edge.txt").read_text().rstrip("\n")
    monkeypatch.setattr(h5, "one_per_game_side", lambda f: f.iloc[0:0])
    r = _score(world)
    assert r["verdict"] == "PASS" and r["per_game_side"]["n"] == 0
    assert h5.format_result(r, h5.HOLDOUT_WEEKS).startswith(golden)


def test_two_books_on_one_side_collapse_to_one_bet_in_the_dry_run(tmp_path):
    r = _score(build_world(tmp_path, edge=True))
    assert (r["n"], r["games"]) == (40, 20)  # as coded: draftkings + fanduel per game
    e = r["per_game_side"]
    # Game 0's caesars bad quote shares the earliest timestamp and would win the
    # A-Z tie, but bad quotes are dropped BEFORE dedup (approved 2026-12-14), so
    # draftkings stands and all 20 (game, side) pairs survive.
    assert e["bad_quotes_dropped_first"] == 1 and e["excluded_bad_quote"] == 0
    assert e["legs_logged"] == 20 and (e["n"], e["games"]) == (20, 20)
    assert list(e["conditions"]) == ["1_n_and_games", "2_mean_positive", "3_ci_excludes_zero",
                                     "4_beats_random_null", "5_survival"]  # no condition 6: not in the family


def _legs(rows):
    return pd.DataFrame([{"event_id": e, "side": s, "book": b, "decision_time": pd.Timestamp(t, tz="UTC"),
                          "price_decimal": d} for e, s, b, t, d in rows])


def test_the_earliest_alert_wins_not_the_best_price():
    legs = _legs([
        ("2026_12_LV_CLE", "away", "betmgm", "2026-11-28 15:00", 4.5),     # best price, but later
        ("2026_12_LV_CLE", "away", "fanduel", "2026-11-28 14:00", 3.6),    # earliest -> kept
        ("2026_12_LV_CLE", "home", "draftkings", "2026-11-28 16:00", 1.3),  # other side: its own bet
    ])
    out = h5.one_per_game_side(legs)
    assert out[["side", "book"]].values.tolist() == [["away", "fanduel"], ["home", "draftkings"]]


def test_same_timestamp_ties_break_by_book_name_deterministically():
    rows = [("2026_12_NE_LAC", "away", b, "2026-11-28 14:00", d)
            for b, d in (("fanduel", 4.2), ("caesars", 3.9), ("draftkings", 4.0))]
    picks = {h5.one_per_game_side(_legs(order)).iloc[0]["book"]
             for order in (rows, rows[::-1], [rows[1], rows[2], rows[0]])}
    assert picks == {"caesars"}  # alphabetical, regardless of input order or price


def test_an_earliest_bad_quote_gives_way_to_the_next_valid_book():
    legs = _legs([
        ("2026_13_TEN_JAX", "away", "caesars", "2026-12-03 14:00", 7.0),     # earliest, but a bad quote
        ("2026_13_TEN_JAX", "away", "fanduel", "2026-12-03 15:00", 3.6),     # next valid book -> kept
        ("2026_13_TEN_JAX", "away", "draftkings", "2026-12-03 16:00", 3.7),
    ]).assign(entry_ev=[0.90, 0.03, 0.04])
    out = h5.one_per_game_side(h5.drop_bad_quotes(legs))
    assert out["book"].tolist() == ["fanduel"]
    # and the old order (dedup first) would have lost the pair entirely
    assert h5.drop_bad_quotes(h5.one_per_game_side(legs)).empty
