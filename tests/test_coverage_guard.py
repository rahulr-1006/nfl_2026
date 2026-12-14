"""The prereg coverage guard (`src/clv/coverage.py`) and its wiring into every scorer.

Synthetic fixtures only: tmp static dirs, tmp shadow logs, tmp stores. Every
kickoff is in the past (2026-11/12), because a fixture without a past kickoff
is how three CLV bugs once hid behind green tests.
"""

from datetime import UTC, datetime

import pandas as pd
import pytest

from src.clv import (
    prereg_score,
    prereg_score_2025,
    prereg_score_opener,
    prereg_score_wk10,
)
from src.clv.coverage import (
    REPULL_COMMAND,
    CoverageError,
    coverage_gaps,
    require_coverage,
)
from src.clv.prereg_score import BlindedError
from src.features.refresh_static import (
    backup,
    refresh,
    schedule_changes,
    unsettled_games,
)
from src.signal.shadow_log import ShadowObservation, append
from src.store.pit_store import PointInTimeStore
from src.store.schema import Market, Side

AFTER_H5_OPENS = datetime(2026, 12, 15, 6, tzinfo=UTC)
BEFORE_H5_OPENS = datetime(2026, 12, 14, 23, tzinfo=UTC)


def _schedule(rows: list[tuple[str, float | None, float | None]], season: int = 2026) -> pd.DataFrame:
    return pd.DataFrame([{
        "game_id": g, "season": season, "week": int(g.split("_")[1]), "game_type": "REG",
        "home_team": g.split("_")[3], "away_team": g.split("_")[2],
        "gameday": "2026-11-15", "gametime": "13:00", "home_score": h, "away_score": a,
    } for g, h, a in rows])


def _stats(game_ids: list[str]) -> pd.DataFrame:
    return pd.DataFrame({"game_id": game_ids, "player_display_name": "P", "receptions": 4.0})


# --- the guard itself --------------------------------------------------------


def test_a_fully_settled_cache_passes_and_counts_the_games():
    sched = _schedule([("2026_10_WAS_NYG", 20, 17), ("2026_14_PIT_JAX", 24, 21)])
    assert coverage_gaps(["2026_10_WAS_NYG", "2026_14_PIT_JAX"], sched) == []
    assert require_coverage(["2026_10_WAS_NYG", "2026_14_PIT_JAX"], sched) == 2


def test_no_bets_means_nothing_to_cover():
    assert require_coverage([], _schedule([("2026_14_PIT_JAX", None, None)])) == 0


def test_unplayed_and_unknown_games_are_both_named():
    sched = _schedule([("2026_10_WAS_NYG", 20, 17), ("2026_14_PIT_JAX", None, None)])
    gaps = coverage_gaps(["2026_10_WAS_NYG", "2026_14_PIT_JAX", "2026_13_XXX_YYY"], sched)
    assert [(g.event_id, g.reason) for g in gaps] == [
        ("2026_13_XXX_YYY", "not in the schedules cache"),
        ("2026_14_PIT_JAX", "no final score in the schedules cache"),
    ]


def test_one_missing_score_side_is_still_unsettled():
    gaps = coverage_gaps(["2026_12_LV_CLE"], _schedule([("2026_12_LV_CLE", 27, None)]))
    assert [g.event_id for g in gaps] == ["2026_12_LV_CLE"]


def test_prop_games_also_need_player_stats_rows():
    sched = _schedule([("2026_10_WAS_NYG", 20, 17), ("2026_11_JAX_NYG", 13, 10)])
    gaps = coverage_gaps(["2026_10_WAS_NYG", "2026_11_JAX_NYG"], sched,
                         prop_game_ids=["2026_11_JAX_NYG"], player_stats=_stats(["2026_10_WAS_NYG"]))
    assert [(g.event_id, g.reason) for g in gaps] == [("2026_11_JAX_NYG", "no player_stats rows for this game")]
    # a mainline-only game never needs stats rows
    assert coverage_gaps(["2026_11_JAX_NYG"], sched, player_stats=_stats([])) == []


def test_prop_games_with_no_player_stats_file_at_all_are_refused():
    sched = _schedule([("2026_10_WAS_NYG", 20, 17)])
    assert len(coverage_gaps([], sched, prop_game_ids=["2026_10_WAS_NYG"], player_stats=None)) == 1


def test_the_refusal_names_every_game_and_the_repull_command():
    sched = _schedule([("2026_14_PIT_JAX", None, None), ("2026_14_KC_CIN", None, None)])
    with pytest.raises(CoverageError) as exc:
        require_coverage(["2026_14_PIT_JAX", "2026_14_KC_CIN"], sched)
    msg = str(exc.value)
    assert "2026_14_PIT_JAX" in msg and "2026_14_KC_CIN" in msg
    assert "2 gap(s) across 2 bet-carrying game(s)" in msg
    assert REPULL_COMMAND in msg


# --- wiring: H1/H1b (prereg_score) -------------------------------------------


def _prop_alert(path, event_id: str, t: datetime, strategy: str = "h1b_stale_price") -> None:
    append([ShadowObservation(
        alert_key=f"{strategy}|{event_id}|P|receptions|4.5|over", strategy=strategy, leg="single",
        alerted_at=t, observed_at=t, is_alert=True, event_id=event_id, market=Market.PLAYER_PROP,
        side=Side.OVER, book="draftkings", price_american=110, line=4.5, player_name="P",
        prop_stat="receptions", edge=0.03, capture_time=t,
    )], path=path)


def _static(tmp_path, schedule: pd.DataFrame, stats: pd.DataFrame | None = None):
    d = tmp_path / "static"
    d.mkdir(exist_ok=True)
    schedule.to_parquet(d / "schedules_2026_2026.parquet")
    (stats if stats is not None else _stats([])).to_parquet(d / "player_stats_2026_2026.parquet")
    return d


def test_h1_scorer_refuses_a_prop_game_without_a_final_score(tmp_path):
    log = tmp_path / "prereg.jsonl"
    _prop_alert(log, "2026_02_BUF_MIA", datetime(2026, 9, 20, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_02_BUF_MIA", None, None)]), _stats(["2026_02_BUF_MIA"]))
    with pytest.raises(CoverageError, match="2026_02_BUF_MIA"):
        prereg_score.score(PointInTimeStore(root=tmp_path / "snaps"), (2,), path=log, static_dir=static)


def test_h1_scorer_refuses_a_final_game_whose_player_stats_were_not_pulled(tmp_path):
    log = tmp_path / "prereg.jsonl"
    _prop_alert(log, "2026_02_BUF_MIA", datetime(2026, 9, 20, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_02_BUF_MIA", 21, 14)]), _stats([]))
    with pytest.raises(CoverageError, match="no player_stats rows"):
        prereg_score.score(PointInTimeStore(root=tmp_path / "snaps"), (2,), path=log, static_dir=static)


def test_h1_scorer_runs_once_covered(tmp_path):
    log = tmp_path / "prereg.jsonl"
    _prop_alert(log, "2026_02_BUF_MIA", datetime(2026, 9, 20, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_02_BUF_MIA", 21, 14)]), _stats(["2026_02_BUF_MIA"]))
    results = prereg_score.score(PointInTimeStore(root=tmp_path / "snaps"), (2,), path=log, static_dir=static)
    assert {r["strategy"] for r in results} == {"h1_pinnacle_lag", "h1b_stale_price"}


def test_h1_blinding_still_comes_first(tmp_path):
    """With a stale cache AND a locked holdout, the answer is BLINDED: the guard
    never runs, so it can't become a way to probe a sealed week."""
    with pytest.raises(BlindedError):
        prereg_score.score(PointInTimeStore(root=tmp_path / "snaps"), (5,), path=tmp_path / "none.jsonl",
                           now=datetime(2026, 11, 9, tzinfo=UTC), static_dir=tmp_path / "missing")


# --- wiring: H5 (prereg_score_wk10) ------------------------------------------


def _ml_alert(path, event_id: str, t: datetime, price: int = 250) -> None:
    append([ShadowObservation(
        alert_key=f"{event_id}|away|draftkings", strategy="moneyline_ev", leg="single",
        alerted_at=t, observed_at=t, is_alert=True, event_id=event_id, market=Market.MONEYLINE,
        side=Side.AWAY, book="draftkings", price_american=price, edge=0.04, capture_time=t,
    )], path=path)


def test_h5_coverage_check_refuses_mnf_before_it_is_final(tmp_path):
    log = tmp_path / "shadow.jsonl"
    _ml_alert(log, "2026_10_WAS_NYG", datetime(2026, 11, 10, 15, tzinfo=UTC))
    _ml_alert(log, "2026_14_PIT_JAX", datetime(2026, 12, 12, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_10_WAS_NYG", 20, 17), ("2026_14_PIT_JAX", None, None)]))
    with pytest.raises(CoverageError) as exc:
        prereg_score_wk10.check_coverage(prereg_score_wk10.HOLDOUT_WEEKS, now=AFTER_H5_OPENS, path=log,
                                         static_dir=static)
    assert "2026_14_PIT_JAX" in str(exc.value) and "2026_10_WAS_NYG" not in str(exc.value)


def test_h5_coverage_counts_only_h5_legs_in_the_scored_weeks(tmp_path):
    log = tmp_path / "shadow.jsonl"
    _ml_alert(log, "2026_10_WAS_NYG", datetime(2026, 11, 10, 15, tzinfo=UTC))
    _ml_alert(log, "2026_09_DAL_ARI", datetime(2026, 11, 3, 15, tzinfo=UTC))  # Train week, not scored here
    _prop_alert(log, "2026_11_JAX_NYG", datetime(2026, 11, 20, 15, tzinfo=UTC), strategy="prop_ev")
    static = _static(tmp_path, _schedule([("2026_10_WAS_NYG", 20, 17)]))
    assert prereg_score_wk10.check_coverage(prereg_score_wk10.HOLDOUT_WEEKS, now=AFTER_H5_OPENS, path=log,
                                            static_dir=static) == 1


def test_h5_blinding_still_comes_first(tmp_path):
    log = tmp_path / "shadow.jsonl"
    _ml_alert(log, "2026_14_PIT_JAX", datetime(2026, 12, 12, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_14_PIT_JAX", None, None)]))
    with pytest.raises(BlindedError):
        prereg_score_wk10.check_coverage(prereg_score_wk10.HOLDOUT_WEEKS, now=BEFORE_H5_OPENS, path=log,
                                         static_dir=static)
    with pytest.raises(BlindedError):
        prereg_score_wk10.score(PointInTimeStore(root=tmp_path / "snaps"), prereg_score_wk10.HOLDOUT_WEEKS,
                                now=BEFORE_H5_OPENS, path=log, static_dir=static)


def test_h5_cli_reports_coverage_failures_as_a_clean_exit(tmp_path, monkeypatch, capsys):
    log = tmp_path / "shadow.jsonl"
    _ml_alert(log, "2026_14_PIT_JAX", datetime(2026, 12, 12, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_14_PIT_JAX", None, None)]))

    real = prereg_score_wk10.check_coverage

    def check(weeks, now=None, path=log, static_dir=static):
        return real(weeks, now=AFTER_H5_OPENS, path=log, static_dir=static)

    monkeypatch.setattr(prereg_score_wk10, "check_coverage", check)
    with pytest.raises(SystemExit) as exc:
        prereg_score_wk10.main(["--weeks", "holdout", "--coverage-only"])
    assert str(exc.value).startswith("COVERAGE:") and "2026_14_PIT_JAX" in str(exc.value)


# --- wiring: H6 (prereg_score_opener) and H8 (prereg_score_2025) -------------


def _opener_static(tmp_path, holdout_scores: tuple[float | None, float | None]):
    d = tmp_path / "static"
    d.mkdir()
    _schedule([("2024_01_AAA_BBB", 20, 10)], season=2024).to_parquet(d / "schedules_2015_2025.parquet")
    _schedule([("2026_11_JAX_NYG", *holdout_scores), ("2026_10_WAS_NYG", None, None)]).to_parquet(
        d / "schedules_2026_2026.parquet")
    return d


def test_h6_refuses_any_holdout_game_without_a_score(tmp_path):
    static = _opener_static(tmp_path, (None, None))
    with pytest.raises(CoverageError, match="2026_11_JAX_NYG") as exc:
        prereg_score_opener.score(PointInTimeStore(root=tmp_path / "snaps"), now=datetime(2027, 1, 13, tzinfo=UTC),
                                  static_dir=static)
    assert "2026_10_WAS_NYG" not in str(exc.value)  # Week 10 is not in H6's holdout


def test_h6_blinding_still_comes_first(tmp_path):
    static = _opener_static(tmp_path, (None, None))
    with pytest.raises(BlindedError):
        prereg_score_opener.score(PointInTimeStore(root=tmp_path / "snaps"), now=datetime(2027, 1, 11, tzinfo=UTC),
                                  static_dir=static)


def test_h8_refuses_a_windy_game_without_a_score(tmp_path):
    d = tmp_path / "static"
    d.mkdir()
    sched = _schedule([("2025_05_AAA_BBB", None, None), ("2025_05_CCC_DDD", None, None)], season=2025)
    sched = sched.assign(roof="outdoors", wind=[15.0, 3.0])  # only the first is an H8 game
    sched.to_parquet(d / "schedules_2015_2025.parquet")
    prereg = tmp_path / "prereg.md"
    prereg.write_text("**Status: FINAL (synthetic)**\n")
    with pytest.raises(CoverageError) as exc:
        prereg_score_2025.score(PointInTimeStore(root=tmp_path / "snaps"), static_dir=d, prereg=prereg)
    assert "2025_05_AAA_BBB" in str(exc.value) and "2025_05_CCC_DDD" not in str(exc.value)


# --- the re-pull command the refusal prints ----------------------------------


def test_backup_never_overwrites_an_earlier_backup(tmp_path):
    f = tmp_path / "schedules_2026_2026.parquet"
    f.write_text("v1")
    now = datetime(2026, 12, 15, 9, 30, 5, tzinfo=UTC)
    first = backup(f, now)
    f.write_text("v2")
    second = backup(f, now)
    assert first.name == "schedules_2026_2026.parquet.bak-20261215"
    assert second.name == "schedules_2026_2026.parquet.bak-20261215-093005"
    assert first.read_text() == "v1" and second.read_text() == "v2"
    assert backup(tmp_path / "absent.parquet", now) is None


def test_refresh_backs_up_then_pulls_and_lists_unsettled_games(tmp_path):
    now = datetime(2026, 12, 15, 9, tzinfo=UTC)
    sched = _schedule([("2026_14_KC_CIN", 27, 24), ("2026_14_PIT_JAX", None, None)]).assign(
        gameday=["2026-12-13", "2026-12-14"], gametime=["13:00", "20:15"])
    # the stale file: KC@CIN unplayed at its pre-flex time
    sched.assign(home_score=None, away_score=None, gametime=["16:25", "20:15"]).to_parquet(
        tmp_path / "schedules_2026_2026.parquet")
    _stats([]).to_parquet(tmp_path / "player_stats_2026_2026.parquet")

    def pull_sched(seasons, out_dir):
        p = out_dir / f"schedules_{seasons[0]}_{seasons[0]}.parquet"
        sched.to_parquet(p)
        return p

    def pull_stats(seasons, out_dir):
        p = out_dir / f"player_stats_{seasons[0]}_{seasons[0]}.parquet"
        _stats(["2026_14_KC_CIN"]).to_parquet(p)
        return p

    r = refresh(2026, tmp_path, now, pull_sched, pull_stats)
    assert sorted(b.name for b in r["backups"]) == [
        "player_stats_2026_2026.parquet.bak-20261215", "schedules_2026_2026.parquet.bak-20261215"]
    assert r["unsettled"]["game_id"].tolist() == ["2026_14_PIT_JAX"]  # MNF kicked off 01:15 UTC, no score
    assert (r["final_games"], r["games"]) == (1, 2)
    assert r["gained"] == {14: ["2026_14_KC_CIN"]}
    assert [m[0] for m in r["moved"]] == ["2026_14_KC_CIN"]
    assert pd.read_parquet(r["backups"][0])["home_score"].isna().all()  # the backup is the stale file, intact


def test_unsettled_ignores_games_that_have_not_kicked_off():
    sched = _schedule([("2026_15_A_B", None, None)]).assign(gameday="2026-12-20", gametime="13:00")
    assert unsettled_games(sched, datetime(2026, 12, 15, tzinfo=UTC)).empty
    assert unsettled_games(sched, datetime(2026, 12, 21, tzinfo=UTC))["game_id"].tolist() == ["2026_15_A_B"]


# --- golden: refusal-only, so a covered run prints the same bytes ------------
# H5 and H6 have full-world goldens (test_h5_dry_run.py, test_h6_dry_run.py).
# These two are minimal fixtures: they prove the wiring adds no output path.


def test_h1_output_is_byte_identical_with_and_without_the_guard(tmp_path, monkeypatch):
    log = tmp_path / "prereg.jsonl"
    _prop_alert(log, "2026_02_BUF_MIA", datetime(2026, 9, 20, 15, tzinfo=UTC))
    static = _static(tmp_path, _schedule([("2026_02_BUF_MIA", 21, 14)]), _stats(["2026_02_BUF_MIA"]))

    def run():
        r = prereg_score.score(PointInTimeStore(root=tmp_path / "snaps"), (2,), path=log, static_dir=static)
        return prereg_score.format_results(r, (2,))

    with_guard = run()
    monkeypatch.setattr(prereg_score, "require_coverage", lambda *a, **k: 0)
    assert run() == with_guard


def test_h8_output_is_byte_identical_with_and_without_the_guard(tmp_path, monkeypatch):
    d = tmp_path / "static"
    d.mkdir()
    _schedule([("2025_05_AAA_BBB", 20, 23)], season=2025).assign(
        roof="outdoors", wind=15.0, total_line=41.5, under_odds=-110, over_odds=-110,
    ).to_parquet(d / "schedules_2015_2025.parquet")
    prereg = tmp_path / "prereg.md"
    prereg.write_text("**Status: FINAL (synthetic)**\n")

    def run():
        return prereg_score_2025.format_result(
            prereg_score_2025.score(PointInTimeStore(root=tmp_path / "snaps"), static_dir=d, prereg=prereg))

    with_guard = run()
    monkeypatch.setattr(prereg_score_2025, "require_coverage", lambda *a, **k: 0)
    assert run() == with_guard


def test_schedule_changes_reports_weeks_gained_and_flexed_kickoffs():
    old = _schedule([("2026_14_KC_CIN", None, None), ("2026_14_PIT_JAX", None, None),
                     ("2026_13_A_B", 20, 10)]).assign(gameday="2026-12-13", gametime=["13:00", "20:15", "13:00"])
    new = old.assign(home_score=[27.0, None, 20.0], away_score=[24.0, None, 10.0],
                     gametime=["20:20", "20:15", "13:00"])  # KC@CIN flexed to SNF, then played
    changes = schedule_changes(old, new)
    assert changes["gained"] == {14: ["2026_14_KC_CIN"]}
    assert [m[0] for m in changes["moved"]] == ["2026_14_KC_CIN"]
    assert changes["moved"][0][2] - changes["moved"][0][1] == pd.Timedelta(hours=7, minutes=20)


def test_schedule_changes_with_no_previous_file():
    new = _schedule([("2026_14_KC_CIN", 27, 24)])
    assert schedule_changes(None, new) == {"gained": {14: ["2026_14_KC_CIN"]}, "moved": []}
