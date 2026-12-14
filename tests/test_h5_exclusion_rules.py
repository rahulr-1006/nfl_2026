"""Pre-declared H5 exclusion rules K (post-kickoff) and S (stale entry quote).

Synthetic only: tmp stores, tmp shadow logs, past kickoffs. Rule (a), "no
affected legs leaves the primary output unchanged", is the golden-prefix test
in test_h5_dry_run.py.
"""

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from src.clv import prereg_score_wk10 as h5
from src.clv.shadow_clv import earliest_alert_rows
from src.signal.shadow_log import ShadowObservation, append
from src.store.pit_store import PointInTimeStore
from src.store.schema import Market, OddsSnapshot, Side

KO = pd.Timestamp("2026-11-29 18:00", tz="UTC")
AFTER_UNSEAL = datetime(2026, 12, 15, 6, tzinfo=UTC)


def _frame(rows):
    """rows: (event_id, alerted_at, entry_capture_time, kickoff)."""
    return pd.DataFrame([{"event_id": e, "alerted_at": a, "entry_capture_time": c, "kickoff": k}
                         for e, a, c, k in rows])


# --- (b) rule K: alerted at or after the real kickoff ------------------------


def test_k_drops_an_in_game_leg_and_keeps_one_a_second_before():
    kept, ex = h5.apply_exclusion_rules(_frame([
        ("2026_12_NE_LAC", KO + pd.Timedelta(minutes=40), KO + pd.Timedelta(minutes=39), KO),  # in-game
        ("2026_12_LV_CLE", KO, KO - pd.Timedelta(minutes=1), KO),                              # at kickoff
        ("2026_12_TEN_JAX", KO - pd.Timedelta(seconds=1), KO - pd.Timedelta(minutes=5), KO),   # 1s before
    ]))
    assert kept["event_id"].tolist() == ["2026_12_TEN_JAX"]
    assert ex[h5.RULE_K] == {"legs": 2, "games": ["2026_12_LV_CLE", "2026_12_NE_LAC"]}
    assert ex[h5.RULE_S] == {"legs": 0, "games": []}


# --- (c) rule S: entry quote more than 24h older than the alert --------------


def test_s_drops_a_25h_old_entry_quote_and_keeps_a_23h_old_one():
    alert = KO - pd.Timedelta(days=2)
    kept, ex = h5.apply_exclusion_rules(_frame([
        ("2026_12_PIT_NYG", alert, alert - pd.Timedelta(hours=25), KO),
        ("2026_12_BUF_MIA", alert, alert - pd.Timedelta(hours=23), KO),
        ("2026_12_DAL_ARI", alert, alert - pd.Timedelta(hours=24), KO),  # exactly 24h: not MORE than 24h
    ]))
    assert kept["event_id"].tolist() == ["2026_12_BUF_MIA", "2026_12_DAL_ARI"]
    assert ex[h5.RULE_S] == {"legs": 1, "games": ["2026_12_PIT_NYG"]}


def test_a_leg_hit_by_both_rules_counts_under_both_and_drops_once():
    kept, ex = h5.apply_exclusion_rules(_frame([
        ("2026_14_KC_CIN", KO + pd.Timedelta(hours=1), KO - pd.Timedelta(days=100), KO),
    ]))
    assert kept.empty and ex[h5.RULE_K]["legs"] == ex[h5.RULE_S]["legs"] == 1


def test_unresolvable_times_keep_the_leg():
    kept, ex = h5.apply_exclusion_rules(_frame([("2026_12_A_B", KO - pd.Timedelta(days=1), pd.NaT, pd.NaT)]))
    assert len(kept) == 1 and ex[h5.RULE_K]["legs"] == ex[h5.RULE_S]["legs"] == 0


def test_zero_legs_still_reports_both_rules():
    _, ex = h5.apply_exclusion_rules(pd.DataFrame())
    assert ex == {h5.RULE_K: {"legs": 0, "games": []}, h5.RULE_S: {"legs": 0, "games": []}}
    assert "K_post_kickoff 0 leg(s) []; S_stale_entry_quote 0 leg(s) []" in h5._format_exclusions(ex)[0]


# --- (d) K reads the LATEST-capture kickoff, not the MAX ---------------------


def _snap(event_id, capture, kickoff, book="draftkings", side=Side.AWAY, price=280):
    return OddsSnapshot.from_american(
        capture_time=capture, event_id=event_id, season=2026, week=14, home_team="CIN", away_team="KC",
        event_start_time=kickoff, book=book, market=Market.MONEYLINE, side=side, price_american=price)


def _alert(log, event_id, alerted_at, capture_time):
    append([ShadowObservation(
        alert_key=f"{event_id}|away|draftkings", strategy="moneyline_ev", leg="single", alerted_at=alerted_at,
        observed_at=alerted_at, is_alert=True, event_id=event_id, market=Market.MONEYLINE, side=Side.AWAY,
        book="draftkings", price_american=280, edge=0.03, capture_time=capture_time)], path=log)


def _inputs(tmp_path, log, now):
    store = PointInTimeStore(root=tmp_path / "snaps")
    return store, lambda frame: h5.attach_rule_inputs(
        frame, {o.alert_key: o for o in earliest_alert_rows(log, now)}, store.read_as_of(now))


def test_k_uses_the_latest_capture_kickoff_for_a_game_flexed_earlier(tmp_path):
    """KC@CIN, scheduled SNF 01:20 UTC Monday, flexed to Sunday 18:00 UTC. Early
    captures still carry the later time, so MAX(event_start_time) says the game
    hadn't started when the alert fired at 19:00. The latest capture says it had."""
    g = "2026_14_KC_CIN"
    old_ko = datetime(2026, 12, 14, 1, 20, tzinfo=UTC)
    new_ko = datetime(2026, 12, 13, 18, tzinfo=UTC)
    alert = datetime(2026, 12, 13, 19, tzinfo=UTC)  # one hour into the real game
    log = tmp_path / "shadow.jsonl"
    _alert(log, g, alert, alert - timedelta(minutes=1))
    now = datetime(2026, 12, 15, 6, tzinfo=UTC)
    store, attach = _inputs(tmp_path, log, now)
    store.write([_snap(g, datetime(2026, 12, 6, tzinfo=UTC), old_ko)])            # pre-flex rows
    store.write([_snap(g, datetime(2026, 12, 13, 17, 30, tzinfo=UTC), new_ko)])   # latest capture: post-flex

    frame = attach(pd.DataFrame([{"event_id": g, "book": "draftkings", "side": "away",
                                  "alert_key": f"{g}|away|draftkings"}]))
    assert frame["kickoff"].iloc[0] == pd.Timestamp(new_ko)
    assert store.read_as_of(now)["event_start_time"].max() == pd.Timestamp(old_ko)  # what MAX would have said
    kept, ex = h5.apply_exclusion_rules(frame)
    assert kept.empty and ex[h5.RULE_K]["games"] == [g]


def test_s_takes_the_entry_time_from_the_shadow_row_first(tmp_path):
    """A stale August quote the scanner treated as "latest": the shadow row's own
    capture_time is the August one, so S sees it even though the store holds newer rows."""
    g = "2026_12_NE_LAC"
    alert = datetime(2026, 11, 27, 15, tzinfo=UTC)
    log = tmp_path / "shadow.jsonl"
    _alert(log, g, alert, datetime(2026, 8, 20, tzinfo=UTC))
    store, attach = _inputs(tmp_path, log, AFTER_UNSEAL)  # before 12-15 the seal hides wk10-14 H5 rows
    store.write([_snap(g, alert - timedelta(minutes=5), alert + timedelta(days=2))])
    frame = attach(pd.DataFrame([{"event_id": g, "book": "draftkings", "side": "away", "alert_key": f"{g}|away|draftkings"}]))
    assert frame["entry_capture_time"].iloc[0] == pd.Timestamp("2026-08-20", tz="UTC")
    assert h5.apply_exclusion_rules(frame)[1][h5.RULE_S]["legs"] == 1


def test_s_falls_back_to_the_store_when_the_row_has_no_capture_time(tmp_path):
    g = "2026_12_LV_CLE"
    alert = datetime(2026, 11, 27, 15, tzinfo=UTC)
    log = tmp_path / "shadow.jsonl"
    _alert(log, g, alert, None)
    store, attach = _inputs(tmp_path, log, AFTER_UNSEAL)  # before 12-15 the seal hides wk10-14 H5 rows
    store.write([_snap(g, alert - timedelta(hours=30), alert + timedelta(days=2))])   # the quote it saw
    store.write([_snap(g, alert + timedelta(hours=1), alert + timedelta(days=2))])    # after the alert: ignored
    frame = attach(pd.DataFrame([{"event_id": g, "book": "draftkings", "side": "away", "alert_key": f"{g}|away|draftkings"}]))
    assert frame["entry_capture_time"].iloc[0] == pd.Timestamp(alert - timedelta(hours=30))
    assert h5.apply_exclusion_rules(frame)[1][h5.RULE_S]["games"] == [g]


def test_score_applies_k_to_the_primary_bet_set_end_to_end(tmp_path):
    """Wiring: an in-game alert added to the dry-run world is dropped by K inside
    score(); the primary n stays at the 40 pre-kickoff legs and the line names the game."""
    from src.signal.shadow_log import record_alert
    from tests.test_h5_dry_run import ML_KEY, NOW, _games, _score, build_world

    world = build_world(tmp_path, edge=True)
    g = _games()[1]
    t = g["kickoff"] + timedelta(minutes=30)
    world[0].write([_snap(g["event_id"], t, g["kickoff"], book="betrivers", price=400)])
    record_alert(pd.DataFrame([{"event_id": g["event_id"], "side": "away", "book": "betrivers",
                                "price_american": 400, "edge": 0.2, "capture_time": t}]),
                 "moneyline_ev", ML_KEY, now=t, path=world[1])
    r = _score(world)
    assert r["exclusions"][h5.RULE_K] == {"legs": 1, "games": [g["event_id"]]}
    assert (r["n"], r["games"]) == (40, 20)
    assert "K_post_kickoff 1 leg(s) ['" + g["event_id"] + "']" in h5.format_result(r, h5.HOLDOUT_WEEKS)
    assert NOW > t


# --- rule C: the close must be within 3h of the real kickoff -----------------


def _close_frame(rows):
    """rows: (event_id, close_capture_time, won). Every leg priced at 4.0, entry EV +2%."""
    return pd.DataFrame([{
        "strategy": "moneyline_ev", "event_id": e, "side": "away", "book": "draftkings", "alert_key": f"{e}|away|dk",
        "kickoff": KO, "close_capture_time": c, "price_decimal": 4.0, "entry_prob_fair": 0.255,
        "entry_ev": 0.02, "close_prob_fair": 0.28, "close_price_decimal": 3.6, "clv_price": 0.1,
        "clv_probability": 0.025, "close_ev": 0.12, "won": w, "opposite_price_decimal": 1.25, "prop_stat": None,
    } for e, c, w in rows])


def test_c_boundary_2h59_is_valid_and_3h01_is_not():
    out, ex = h5.apply_close_rule(_close_frame([
        ("2026_12_A_B", KO - pd.Timedelta(hours=2, minutes=59), True),
        ("2026_12_C_D", KO - pd.Timedelta(hours=3, minutes=1), False),
        ("2026_12_E_F", KO - pd.Timedelta(hours=3), True),   # exactly 3h: within, valid
        ("2026_12_G_H", pd.NaT, False),                      # Pinnacle never closed: not valid
    ]))
    assert ex == {"legs": 2, "games": ["2026_12_C_D", "2026_12_G_H"]}
    assert out["close_ev"].notna().tolist() == [True, False, True, False]
    assert len(out) == 4  # blanked, never dropped
    assert out.loc[1, h5.CLOSE_COLUMNS].isna().all() and out.loc[1, "entry_ev"] == 0.02


def test_a_stale_close_leg_leaves_close_conditions_but_stays_in_realized_and_survival():
    from src.clv.prereg_score import score_strategy

    fresh = [(f"2026_12_F{i:02d}_X", KO - pd.Timedelta(minutes=20), i % 3 == 0) for i in range(20)]
    stale = [(f"2026_12_S{i:02d}_X", KO - pd.Timedelta(hours=50), True) for i in range(5)]
    out, ex = h5.apply_close_rule(_close_frame(fresh + stale))
    assert ex["legs"] == 5
    survival = pd.DataFrame({"strategy": "moneyline_ev", "alert_key": out["alert_key"],
                             "minutes_to_first": 10.0, "held": True})
    r = score_strategy(out, "moneyline_ev", survival)
    assert r["legs_logged"] == 25 and r["measurable"] == 20            # legs still logged
    assert (r["n"], r["games"]) == (20, 20)                            # conditions 1-3: valid closes only
    assert r["n_settled"] == 20                                        # condition 4's null: valid closes only
    assert r["survival_n"] == 25                                       # condition 5: every leg
    all_legs = h5.realized_all_legs(out)                               # reported-only realized: every leg
    assert all_legs["n_settled"] == 25
    assert all_legs["realized_roi"] == pytest.approx((7 * 3 + 5 * 3 - 13) / 25)


def test_c_measures_staleness_from_the_latest_capture_kickoff(tmp_path):
    """KC@CIN flexed from Monday 01:20 UTC to Sunday 18:00 UTC; Pinnacle's last
    quote is Sunday 17:00. Against the real (latest-capture) kickoff that close
    is 1h old: valid. Against MAX(event_start_time) it would be 8h20m old."""
    g = "2026_14_KC_CIN"
    old_ko = datetime(2026, 12, 14, 1, 20, tzinfo=UTC)
    new_ko = datetime(2026, 12, 13, 18, tzinfo=UTC)
    log = tmp_path / "shadow.jsonl"
    _alert(log, g, datetime(2026, 12, 10, tzinfo=UTC), datetime(2026, 12, 10, tzinfo=UTC))
    store, attach = _inputs(tmp_path, log, AFTER_UNSEAL)
    store.write([_snap(g, datetime(2026, 12, 6, tzinfo=UTC), old_ko, book="pinnacle", side=s, price=pr)
                 for s, pr in ((Side.HOME, -150), (Side.AWAY, 130))])
    store.write([_snap(g, datetime(2026, 12, 13, 17, tzinfo=UTC), new_ko, book="pinnacle", side=s, price=pr)
                 for s, pr in ((Side.HOME, -160), (Side.AWAY, 140))])
    frame = attach(pd.DataFrame([{"event_id": g, "book": "draftkings", "side": "away",
                                  "alert_key": f"{g}|away|draftkings", "close_ev": 0.1}]))
    assert frame["kickoff"].iloc[0] == pd.Timestamp(new_ko)
    assert frame["close_capture_time"].iloc[0] == pd.Timestamp("2026-12-13 17:00", tz="UTC")
    assert pd.Timestamp(old_ko) - frame["close_capture_time"].iloc[0] > h5.MAX_CLOSE_STALENESS  # MAX would fail it
    _, ex = h5.apply_close_rule(frame)
    assert ex["legs"] == 0
