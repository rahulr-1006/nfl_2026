"""Score H5 (moneyline longshots) against preregistration_wk10-14.md.

**A separate module on purpose.** `prereg_score.py` is the scorer the Weeks 5-9
pre-registration names; changing it after that commit would be a scoring-code
deviation. This one reuses its pass-bar arithmetic (`score_strategy`, conditions
1-5) unchanged and adds only what a moneyline needs: the opposite side's real
same-book quote for the random-side null, and the > 3.0 price region where
Pinnacle's moneyline close passed calibration.

**Blinded by date**, like the Weeks 5-9 scorer: holdout weeks (10-14) raise
before 2026-12-15 ET, with no override flag.

**Fails closed on a stale cache** (added 2026-12-14, `src/clv/coverage.py`):
after the blind check, every game carrying an H5 leg in the scored weeks must
have a final score in the schedules cache, or it refuses and names the games.
`--coverage-only` runs just those two checks and prints no result.

**What "close" means here:** the store's own kickoff, i.e. the Odds API
`commence_time` on the event's most recent capture (`bet_log._kickoff_for`),
not nflverse's `gameday`/`gametime`. nflverse supplies only the final score.

Condition 6 (BH) runs over H5 plus whichever of H1/H1b pass on 11-10; their
Weeks 10-14 p-values are passed in as `family_p` once they exist.

**Counting, as coded vs as written** (§6, 2026-12-14). §4 says one bet per
(game, side), but the code it names (`shadow_alerts_as_bets`) keeps one per
alert key, `event|side|book`, so the same side alerted at two books counts
twice. Train's 67 bets used the code, so the primary score is as coded. After
the verdict an EXPLORATORY block recomputes conditions 1-5 at one bet per
(game, side) (`one_per_game_side`). It never feeds the verdict, `family_p` or
BH, following the Weeks 5-9 rushing-inclusive line.

**Pre-declared exclusion rules K and S** (§6, 2026-12-14, before unblinding).
They change the PRIMARY bet set and apply after the > 3.0 region filter,
alongside the bad-quote exclusion, so the exploratory block sees them too:
- K: drop a leg alerted at or after the game's real kickoff (`_kickoff_for`:
  `event_start_time` on the event's latest capture). The live scanners read
  stale pre-flex kickoffs and alerted in-game on games flexed earlier.
- S: drop a leg whose entry quote was captured more than 24h before its alert.
- C (stale close): a leg's close is valid only if Pinnacle's last two-sided
  moneyline quote at or before the real kickoff is within 3h of it (H6's
  `MAX_CLOSE_STALENESS`, reused). The 11-26 -> 12-03 outage left most Week 12
  closes 3.5h-103h old. Rule C doesn't drop the leg: it blanks the leg's close,
  so the leg leaves every condition that reads the close and stays in the rest.
An EXCLUSIONS line reports all three counts (including zeros) and their games.

**Condition -> leg set under rule C** (all after K, S and the > 3.0 filter;
bad quotes are excluded everywhere, as coded):
  1 n >= 30 from >= 15 games ......... valid-close legs (n counts measurable legs, as coded)
  2 mean closing EV > 0 .............. valid-close legs
  3 clustered-bootstrap CI / p ....... valid-close legs
  4 random-side null on realized ROI . valid-close legs. The null is not close-free:
                                       `random_bet_benchmark` takes each side's win
                                       probability from `fair_prob` = close_prob_fair.
  5 survival at first re-check ....... ALL legs (entry price only, no close)
  6 BH ............................... valid-close legs (it reads condition 3's p)
  reported only: realized ROI over ALL settled legs, stale-close ones included
  (the outcome needs no close), printed after the EXCLUSIONS line.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from src.backtest.clv_portfolio import bets_to_frame
from src.backtest.opener_movement import MAX_CLOSE_STALENESS, _latest_two_sided_time
from src.backtest.validation import benjamini_hochberg
from src.clv.coverage import CoverageError, require_coverage
from src.clv.decision_report import first_recheck_frame
from src.clv.prereg_score import (
    ALPHA,
    BAD_QUOTE_EV,
    BlindedError,
    _fmt,
    score_strategy,
    week_of,
)
from src.clv.seals import WK10_14_OPENS, WK10_14_WEEKS
from src.clv.shadow_clv import earliest_alert_rows, shadow_alerts_as_bets
from src.features.load_static import STATIC_DIR
from src.signal.shadow_log import SHADOW_LOG_PATH
from src.store.bet_log import _kickoff_for, settle_bets, to_backtest_bets
from src.store.pit_store import PointInTimeStore, kickoffs_from_store

TRAIN_WEEKS = tuple(range(1, 10))
HOLDOUT_WEEKS = WK10_14_WEEKS
SCORE_NOT_BEFORE = WK10_14_OPENS  # one date, shared with the report seal

H5 = "moneyline_ev"
LONGSHOT_MIN_PRICE = 3.0  # strict: the gate passed for fair decimal > 3.0
KEY = ["event_id", "decision_time", "market", "side", "book"]
MAX_ENTRY_STALENESS = pd.Timedelta(hours=24)  # rule S
RULE_K = "K_post_kickoff"
RULE_S = "S_stale_entry_quote"
RULE_C = "C_stale_close"
# Every column derived from the close. Rule C blanks these, nothing else.
CLOSE_COLUMNS = ["close_prob_fair", "close_price_decimal", "clv_price", "clv_probability", "close_ev"]


def check_blind(weeks: Sequence[int], now: datetime | None = None) -> None:
    holdout = sorted(set(weeks) & set(HOLDOUT_WEEKS))
    if holdout and (now or datetime.now(UTC)) < SCORE_NOT_BEFORE:
        raise BlindedError(
            f"weeks {holdout} are the Weeks 10-14 holdout; scoring opens "
            f"{SCORE_NOT_BEFORE.isoformat()} (preregistration_wk10-14.md §2)"
        )


def moneyline_opposite_prices(frame: pd.DataFrame, snapshots: pd.DataFrame) -> pd.Series:
    """The other side's decimal price at the same book and capture. NaN where the
    book had no quote then; the null then falls back to the no-vig fair price."""
    ml = snapshots[snapshots["market"] == "moneyline"][["event_id", "book", "side", "capture_time", "price_decimal"]]
    flip = {"home": "away", "away": "home"}
    want = frame.reset_index()[["index", "event_id", "book", "side", "decision_time"]]
    want = want.assign(side=want["side"].map(flip), capture_time=pd.to_datetime(want["decision_time"], utc=True))
    m = want.merge(ml, on=["event_id", "book", "side", "capture_time"], how="left")
    m = m.drop_duplicates("index", keep="last").set_index("index")
    return m["price_decimal"].reindex(frame.index)


def _logged_h5(weeks: Sequence[int], path: Path, now: datetime | None):
    """H5's alerted legs in `weeks`, through the sealed door (`clv.seals`)."""
    return [b for b in shadow_alerts_as_bets(path, now=now) if b.strategy == H5 and week_of(b.event_id) in set(weeks)]


def check_coverage(weeks: Sequence[int], now: datetime | None = None, path: Path = SHADOW_LOG_PATH,
                   static_dir: Path = STATIC_DIR) -> int:
    """The blind check, then the coverage guard, and nothing else. Returns how
    many bet-carrying games were checked. Every logged H5 leg in `weeks` counts,
    not only those > 3.0: a superset can't let a scored game slip through."""
    check_blind(weeks, now)
    schedule = pd.read_parquet(static_dir / "schedules_2026_2026.parquet")
    return require_coverage({b.event_id for b in _logged_h5(weeks, path, now)}, schedule)


def prepare_h5(store: PointInTimeStore, weeks: Sequence[int], as_of: datetime | None = None,
               path: Path = SHADOW_LOG_PATH, static_dir: Path = STATIC_DIR,
               now: datetime | None = None) -> pd.DataFrame:
    """H5's legs in `weeks`: earliest alert per (game, side), priced, settled,
    restricted to the > 3.0 region. Bad quotes are left in for `score_strategy`
    to exclude and count. Raises `CoverageError` before pricing anything if a
    bet-carrying game has no final score in the cache."""
    logged = _logged_h5(weeks, path, now)
    if not logged:
        return pd.DataFrame()
    schedule = pd.read_parquet(static_dir / "schedules_2026_2026.parquet")
    require_coverage({b.event_id for b in logged}, schedule)

    priced = to_backtest_bets(logged, store, as_of=as_of)
    keys = bets_to_frame(priced).assign(alert_key=[b.alert_key for b in logged])[KEY + ["alert_key"]]

    frame = bets_to_frame(settle_bets(priced, schedule, kickoffs_from_store(store, as_of)))
    frame = frame.merge(keys.drop_duplicates(KEY), on=KEY, how="left", validate="many_to_one")
    frame = frame[frame["price_decimal"] > LONGSHOT_MIN_PRICE].reset_index(drop=True)

    frame["close_ev"] = frame["close_prob_fair"] * frame["price_decimal"] - 1
    frame["entry_ev"] = frame["entry_prob_fair"] * frame["price_decimal"] - 1
    snapshots = store.read_as_of(as_of or datetime.now(UTC))
    frame["opposite_price_decimal"] = moneyline_opposite_prices(frame, snapshots)
    rows = {o.alert_key: o for o in earliest_alert_rows(path, now) if o.strategy == H5}
    return attach_rule_inputs(frame, rows, snapshots)


def attach_rule_inputs(frame: pd.DataFrame, rows: dict, snapshots: pd.DataFrame) -> pd.DataFrame:
    """Add `alerted_at`, `entry_capture_time` and `kickoff` for rules K and S.

    `alerted_at` is the shadow row's own: the first moment a human could act.
    `entry_capture_time` is the shadow row's `capture_time` when present. That
    is the market's clock for the exact quote the scanner alerted on, so a stale
    August row that became the scanner's "latest" quote shows its August
    timestamp here. Only rows logged without one fall back to the store: the
    latest capture <= alerted_at for the same (event, book, moneyline, side).
    `kickoff` uses `bet_log._kickoff_for`, the event's LATEST capture, never
    the MAX `event_start_time`: a game flexed earlier would otherwise keep its
    stale later kickoff, which is the bug these rules exist for.
    """
    if frame.empty:
        return frame.assign(alerted_at=pd.Series(dtype="datetime64[ns, UTC]"),
                            entry_capture_time=pd.Series(dtype="datetime64[ns, UTC]"),
                            kickoff=pd.Series(dtype="datetime64[ns, UTC]"))
    ml = snapshots[snapshots["market"] == "moneyline"] if not snapshots.empty else snapshots

    def entry_time(r) -> pd.Timestamp | None:
        o = rows.get(r.alert_key)
        if o is None:
            return None
        if o.capture_time is not None:
            return pd.Timestamp(o.capture_time)
        if ml.empty:
            return None
        m = ml[(ml["event_id"] == r.event_id) & (ml["book"] == r.book) & (ml["side"] == r.side)
               & (ml["capture_time"] <= o.alerted_at)]
        return m["capture_time"].max() if not m.empty else None

    alerted = [rows[k].alerted_at if k in rows else None for k in frame["alert_key"]]
    kickoffs = {e: _kickoff_for(snapshots, e) for e in frame["event_id"].unique()}
    pin = ml[ml["book"] == "pinnacle"] if not ml.empty else ml
    close_times = {e: (_latest_two_sided_time(pin[pin["event_id"] == e], pd.Timestamp(ko))
                       if ko is not None and not pin.empty else None) for e, ko in kickoffs.items()}
    return frame.assign(
        alerted_at=pd.to_datetime(alerted, utc=True),
        entry_capture_time=pd.to_datetime([entry_time(r) for r in frame.itertuples()], utc=True),
        kickoff=pd.to_datetime([kickoffs[e] for e in frame["event_id"]], utc=True),
        close_capture_time=pd.to_datetime([close_times[e] for e in frame["event_id"]], utc=True),
    )


def apply_close_rule(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Rule C: blank the close of every leg whose close isn't valid; keep the leg.

    Valid = Pinnacle's last two-sided moneyline capture at or before the
    latest-capture kickoff is no more than `MAX_CLOSE_STALENESS` (3h) before it.
    No such capture at all is not valid either. Blanking `CLOSE_COLUMNS` makes
    `score_strategy` treat the leg as unmeasurable, which removes it from
    conditions 1-4 (and so 6) while survival still counts it.
    """
    if frame.empty:
        return frame, {"legs": 0, "games": []}
    kickoff = pd.to_datetime(frame["kickoff"], utc=True)
    close = pd.to_datetime(frame["close_capture_time"], utc=True)
    valid = ((kickoff - close) <= MAX_CLOSE_STALENESS).fillna(False).astype(bool)
    out = frame.copy()
    out.loc[~valid, [c for c in CLOSE_COLUMNS if c in out.columns]] = float("nan")
    return out, {"legs": int((~valid).sum()), "games": sorted(frame.loc[~valid, "event_id"].unique())}


def realized_all_legs(frame: pd.DataFrame) -> dict:
    """Reported only: realized ROI over every settled non-bad-quote leg, valid
    close or not. Bad quotes are judged on entry EV, which needs no close."""
    legs = drop_bad_quotes(frame)
    settled = legs[legs["won"].notna()]
    ret = [d - 1 if w else -1.0 for d, w in zip(settled["price_decimal"], settled["won"].astype(bool), strict=True)]
    return {"n_settled": len(settled), "realized_roi": float(sum(ret) / len(ret)) if ret else None}


def apply_exclusion_rules(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Drop legs hit by rule K or S; report each rule's legs and games.

    Each rule is evaluated on every leg, so a leg hit by both counts under
    both, and is dropped once. A leg whose kickoff or entry time can't be
    resolved is kept: neither rule can be shown to apply.
    """
    if frame.empty:
        return frame, {RULE_K: {"legs": 0, "games": []}, RULE_S: {"legs": 0, "games": []}}
    alerted, entry, kickoff = (pd.to_datetime(frame[c], utc=True) for c in ("alerted_at", "entry_capture_time", "kickoff"))
    k = (alerted >= kickoff).fillna(False).astype(bool)
    s = ((alerted - entry) > MAX_ENTRY_STALENESS).fillna(False).astype(bool)
    report = {name: {"legs": int(hit.sum()), "games": sorted(frame.loc[hit, "event_id"].unique())}
              for name, hit in ((RULE_K, k), (RULE_S, s))}
    return frame[~(k | s)].reset_index(drop=True), report


def one_per_game_side(frame: pd.DataFrame) -> pd.DataFrame:
    """One leg per (game, side): the EARLIEST alert across books.

    A tie on the same timestamp goes to the book name, alphabetically. That
    rule is deliberately neutral on price: keeping the best-priced book would
    round every tie toward a better entry, which flatters the result.
    Callers pass the scored frame with bad quotes already dropped (see
    `drop_bad_quotes`). Rows keep their original order.
    """
    if frame.empty:
        return frame
    first = frame.sort_values(["decision_time", "book"], kind="mergesort")
    return first.drop_duplicates(["event_id", "side"], keep="first").sort_index()


def drop_bad_quotes(frame: pd.DataFrame) -> pd.DataFrame:
    """The scored frame without bad quotes (entry EV > 15%).

    Runs BEFORE `one_per_game_side` (order approved 2026-12-14: region filter,
    then bad quotes, then dedup). A bad quote is not a bettable alert, so the
    next valid book's alert for that (game, side) stands, matching how the
    primary path treats other books. The exploratory set is then exactly the
    primary bet set collapsed to one per (game, side).
    """
    return frame[~(frame["entry_ev"] > BAD_QUOTE_EV)]


def score(store: PointInTimeStore, weeks: Sequence[int], family_p: Sequence[float] = (),
          as_of: datetime | None = None, now: datetime | None = None,
          path: Path = SHADOW_LOG_PATH, static_dir: Path = STATIC_DIR) -> dict:
    check_blind(weeks, now)
    frame, exclusions = apply_exclusion_rules(prepare_h5(store, weeks, as_of, path, static_dir, now))
    frame, exclusions[RULE_C] = apply_close_rule(frame)
    if frame.empty:
        return {"strategy": H5, "n": 0, "conditions": {}, "verdict": "FAIL", "exclusions": exclusions}
    legs = first_recheck_frame(path)
    legs = legs[legs["alert_key"].isin(set(frame["alert_key"].dropna()))]

    r = score_strategy(frame, H5, legs)
    p = [r["p_one_sided"] if r["p_one_sided"] is not None else 1.0, *family_p]
    r["conditions"]["6_bh_family"] = bool(benjamini_hochberg(p, q=ALPHA)[0])
    r["family_size"] = len(p)
    r["verdict"] = "PASS" if all(r["conditions"].values()) else "FAIL"
    r["exclusions"] = exclusions
    r["realized_all_legs"] = realized_all_legs(frame)

    # EXPLORATORY, computed only after the verdict is fixed: never read by it.
    valid = drop_bad_quotes(frame)
    dedup = one_per_game_side(valid)
    r["per_game_side"] = score_strategy(dedup, H5, legs[legs["alert_key"].isin(set(dedup["alert_key"].dropna()))])
    r["per_game_side"]["bad_quotes_dropped_first"] = len(frame) - len(valid)
    return r


def format_result(r: dict, weeks: Sequence[int]) -> str:
    title = (f"PRE-REGISTERED SCORING  H5 moneyline longshots (>{LONGSHOT_MIN_PRICE})  weeks {list(weeks)}  "
             "(preregistration_wk10-14.md)")
    lines = [title, "", f"H5: {r['verdict']}"]
    if not r.get("n"):
        return "\n".join([*lines, "  no measurable legs", *_format_exclusions(r.get("exclusions"))])
    lines += [
        f"  legs {r['legs_logged']}, measurable {r['measurable']}, bad quotes excluded {r['excluded_bad_quote']}",
        (f"  n={r['n']} over {r['games']} games  close EV {_fmt(r['mean_close_ev'], True)} "
         f"[{_fmt(r['ci_lo'], True)}, {_fmt(r['ci_hi'], True)}]  p={_fmt(r['p_one_sided'])}"),
        (f"  realized ROI {_fmt(r['realized_roi'], True)} on {r['n_settled']} settled vs null "
         f"{_fmt(r['null_mean_roi'], True)} (opposite price: {r['null_opposite_price']}), p={_fmt(r['null_p'])}"),
        (f"  survival {_fmt(r['survival'], True)} (n={r['survival_n']})   clv_probability "
         f"{_fmt(r['mean_clv_probability'])} (reported only)   BH family size {r['family_size']}"),
    ]
    lines += [f"    [{'x' if ok else ' '}] {name}" for name, ok in r["conditions"].items()]
    lines += _format_exclusions(r.get("exclusions"))
    if "realized_all_legs" in r:
        a = r["realized_all_legs"]
        lines.append(f"  REPORTED ONLY, not in verdict -- realized ROI incl. stale-close legs: "
                     f"{_fmt(a['realized_roi'], True)} on {a['n_settled']} settled")
    if "per_game_side" in r:
        lines += _format_per_game_side(r["per_game_side"])
    return "\n".join(lines)


def _format_exclusions(ex: dict | None) -> list[str]:
    """Rules K and S, printed even at zero so 'no legs hit' is visible."""
    if ex is None:
        return []
    parts = [f"{name} {v['legs']} leg(s) {v['games']}" for name, v in ex.items()]
    return [f"  EXCLUSIONS (pre-declared 2026-12-14, applied before scoring): {'; '.join(parts)}"]


def _format_per_game_side(e: dict) -> list[str]:
    lines = ["", ("  EXPLORATORY, not in verdict -- one bet per (game, side), earliest alert across books "
                  "(same-timestamp ties: book name A-Z):")]
    if not e.get("n"):
        return [*lines, "    no measurable legs"]
    lines += [
        (f"    legs {e['legs_logged']} (after dropping {e['bad_quotes_dropped_first']} bad quote(s) first)   "
         f"n={e['n']} over "
         f"{e['games']} games  close EV {_fmt(e['mean_close_ev'], True)} "
         f"[{_fmt(e['ci_lo'], True)}, {_fmt(e['ci_hi'], True)}]  p={_fmt(e['p_one_sided'])}"),
        (f"    realized ROI {_fmt(e['realized_roi'], True)} on {e['n_settled']} settled vs null "
         f"{_fmt(e['null_mean_roi'], True)}, p={_fmt(e['null_p'])}   survival {_fmt(e['survival'], True)} "
         f"(n={e['survival_n']})"),
    ]
    return lines + [f"      [{'x' if ok else ' '}] {name}" for name, ok in e["conditions"].items()]


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weeks", choices=("train", "holdout"), required=True)
    parser.add_argument("--family-p", type=float, nargs="*", default=(),
                        help="Weeks 10-14 one-sided p-values of the H1/H1b replications in the family")
    parser.add_argument("--coverage-only", action="store_true",
                        help="run the blind check and the static-cache coverage guard, then stop")
    args = parser.parse_args(argv)
    weeks = TRAIN_WEEKS if args.weeks == "train" else HOLDOUT_WEEKS
    try:
        if args.coverage_only:
            n = check_coverage(weeks)
            print(f"coverage OK: all {n} games carrying an H5 leg in weeks {list(weeks)} have a final score")
            return
        result = score(PointInTimeStore(), weeks, family_p=args.family_p)
    except BlindedError as exc:
        raise SystemExit(f"BLINDED: {exc}") from None
    except CoverageError as exc:
        raise SystemExit(f"COVERAGE: {exc}") from None
    print(format_result(result, weeks))


if __name__ == "__main__":
    main()
