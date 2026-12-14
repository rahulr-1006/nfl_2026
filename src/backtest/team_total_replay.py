"""Point-in-time replay of `signal/team_total_scan` over the snapshot store.

**Why a replay and not the shadow log.** `team_total_scan` was never wired into
`notify/monitor_run`; it only runs by hand (`make team-total-scan-once`), so
`data/shadow_log.jsonl` holds zero team-total rows. The store, though, kept
every Pinnacle quote the scanner would have read.

**Why the replay is exact up to one monitor tick.** The scanner reads only
Pinnacle rows: the moneyline (bucket), one prop stat's over lines (team total)
and that stat's two-sided quotes (vig). Its output can only change when one of
those rows lands. So running the real `find_team_total_spots`, unchanged, at
every such capture time gives exactly what a monitor tick would have seen, a
few minutes earlier than the tick itself would have.

**What the "bet" is, and why the price is hypothetical.** The scanner's edge is
`lift / (1 + vig)^2 - 1`, the EV of a same-game parlay (team ML + team clears
its summed player lines) priced as if a book multiplied the two vigged legs
(`correlated_props.naive_parlay_price`). No book posts a team passing/rushing
yards total, and books' SGP engines price correlation themselves
(preregistration_wk10-14.md §4, H2). Realized ROI here measures the
*mechanism* at that naive price. It is not evidence of a bet anyone can place.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

import numpy as np
import pandas as pd

from src.backtest.correlated_props import naive_parlay_price
from src.backtest.team_total_props import build_team_total_lines
from src.model.elo import canonical_team
from src.signal.team_total_scan import (
    DEFAULT_EDGE_THRESHOLD,
    DEFAULT_TEAM_TOTAL_BASE_RATE,
    PINNACLE_BOOK,
    available_stats,
    find_team_total_spots,
)

# Price everything the gate allows, so one replay serves every threshold in a
# sweep. The real threshold is applied afterwards, per threshold.
PRICE_ALL = -1.0

SPOT_KEY = ["event_id", "side", "prop_stat"]


class FrameStore:
    """Stands in for `PointInTimeStore` over one pre-filtered frame, so the
    real scanner runs unchanged on a slice small enough to call thousands of
    times. Keeps the store's one contract: nothing captured after
    `decision_time` is ever returned."""

    def __init__(self, frame: pd.DataFrame):
        self._frame = frame.sort_values("capture_time", kind="stable").reset_index(drop=True)

    def read_as_of(self, decision_time: datetime, event_id: str | None = None, dedupe: bool = True) -> pd.DataFrame:
        mask = self._frame["capture_time"] <= decision_time
        if event_id is not None:
            mask &= self._frame["event_id"] == event_id
        return self._frame.loc[mask].reset_index(drop=True)


def scanner_rows(snapshots: pd.DataFrame, stats: Sequence[str] = ()) -> pd.DataFrame:
    """The only rows `find_team_total_spots` can read: Pinnacle moneyline plus
    Pinnacle player props for the scanned stats."""
    stats = tuple(stats) or tuple(available_stats())
    pin = snapshots[snapshots["book"] == PINNACLE_BOOK]
    return pin[(pin["market"] == "moneyline")
               | ((pin["market"] == "player_prop") & pin["prop_stat"].isin(stats))]


def replay_event(event_rows: pd.DataFrame, prop_stat: str, player_stats: pd.DataFrame,
                 kickoff: datetime | None = None) -> pd.DataFrame:
    """Every (decision_time, side) the scanner priced for one event and stat,
    with the side's summed Pinnacle line at that moment.

    `event_rows` must already be one event's `scanner_rows`. Decision times are
    the Pinnacle capture times before kickoff, from the first prop line for
    `prop_stat` on (the scanner returns nothing before one exists).

    **Pass `kickoff` from the schedule.** The cutoff is the earlier of it and
    the store's earliest `event_start_time`. The store's own start time can't
    be trusted alone: the Odds API keeps nudging it past the real kickoff
    (17:00 becomes 17:05 on captures taken once the game is under way), and a
    game flexed earlier carries its old, later time on its early rows.
    """
    rows = event_rows[(event_rows["market"] == "moneyline") | (event_rows["prop_stat"] == prop_stat)]
    props = rows[rows["market"] == "player_prop"]
    if props.empty or (rows["market"] == "moneyline").sum() == 0:
        return pd.DataFrame()

    kickoff = min(rows["event_start_time"].min(), kickoff) if kickoff is not None else rows["event_start_time"].min()
    times = rows.loc[(rows["capture_time"] >= props["capture_time"].min())
                     & (rows["capture_time"] < kickoff), "capture_time"].drop_duplicates().sort_values()
    home, away = canonical_team(rows["home_team"].iloc[0]), canonical_team(rows["away_team"].iloc[0])
    store = FrameStore(rows)

    out = []
    for t in times:
        spots = find_team_total_spots(store, prop_stat=prop_stat, as_of=t, threshold=PRICE_ALL)
        if spots.empty:
            continue
        # The team total is the summed latest over line per player, mapped to a
        # team through the game's own player_stats -- the construction the lift
        # was measured with on 2023-24. See `unmatched_players` for its cost.
        totals = build_team_total_lines(store.read_as_of(t), player_stats, prop_stat)
        line_by_team = dict(zip(totals["team"], totals["implied_team_total_line"], strict=True))
        for s in spots.itertuples():
            team = home if s.side == "home" else away
            out.append({
                "event_id": s.event_id, "side": s.side, "team": team, "prop_stat": prop_stat,
                "decision_time": t, "kickoff": kickoff, "bucket": s.bucket,
                "team_market_prob": s.team_market_prob, "lift": s.lift, "vig": s.vig, "edge": s.edge,
                "team_total_line": line_by_team.get(team, np.nan),
            })
    return pd.DataFrame(out)


def _replay_one(args: tuple[pd.DataFrame, str, pd.DataFrame, datetime | None]) -> pd.DataFrame:
    return replay_event(*args)


def replay(snapshots: pd.DataFrame, player_stats: pd.DataFrame, stats: Sequence[str] = (),
           workers: int = 1, kickoffs: Mapping[str, datetime] | None = None) -> pd.DataFrame:
    """`replay_event` over every event in `snapshots` and every scanned stat.

    Each event gets only its own game's player_stats rows: the team mapping
    needs nothing else, and `build_team_total_lines` walks every row it is
    given on every call (the whole season made one event take ~20s).
    `workers > 1` runs events in parallel processes; results are identical.
    """
    stats = tuple(stats) or tuple(available_stats())
    rows = scanner_rows(snapshots, stats)
    by_game = dict(tuple(player_stats.groupby("game_id")))
    empty = player_stats.iloc[0:0]
    kickoffs = kickoffs or {}
    jobs = [(ev, stat, by_game.get(event_id, empty), kickoffs.get(event_id))
            for event_id, ev in rows.groupby("event_id", sort=True) for stat in stats]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=workers) as pool:
            frames = list(pool.map(_replay_one, jobs, chunksize=4))
    else:
        frames = [_replay_one(j) for j in jobs]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).sort_values(SPOT_KEY + ["decision_time"]).reset_index(drop=True)


def first_firing(observations: pd.DataFrame, threshold: float = DEFAULT_EDGE_THRESHOLD) -> pd.DataFrame:
    """The bet a person acting on alerts would hold: the earliest decision time
    each (event, side, stat) clears `threshold`, as `shadow_alerts_as_bets`
    takes the earliest alert per key.

    `survived` is whether the scanner still cleared `threshold` at the next
    decision time (NaN when kickoff came first): the replay's analogue of
    survival at first re-check.
    """
    if observations.empty:
        return observations
    obs = observations.sort_values(SPOT_KEY + ["decision_time"]).reset_index(drop=True)
    obs["fires"] = obs["edge"] >= threshold
    # Next decision time for the same event and stat, whether or not this side
    # was priced then: a side dropping out of the scan is a failed survival.
    nxt = (obs[["event_id", "prop_stat", "decision_time"]].drop_duplicates()
           .sort_values("decision_time")
           .assign(next_time=lambda d: d.groupby(["event_id", "prop_stat"])["decision_time"].shift(-1)))
    obs = obs.merge(nxt, on=["event_id", "prop_stat", "decision_time"], how="left")

    # drop_duplicates, not groupby().first(): `first()` skips NaN column by
    # column, so a missing line at the firing time would be back-filled from a
    # later decision time -- a look-ahead.
    fired = obs[obs["fires"]].drop_duplicates(SPOT_KEY, keep="first")
    still = obs[obs["fires"]][SPOT_KEY + ["decision_time"]].rename(columns={"decision_time": "next_time"})
    fired = fired.merge(still.assign(survived=True), on=SPOT_KEY + ["next_time"], how="left")
    fired["survived"] = np.where(fired["next_time"].isna(), np.nan,
                                 fired["survived"].fillna(False).astype(float))
    return fired.drop(columns=["fires"])


def settle(bets: pd.DataFrame, schedule: pd.DataFrame, player_stats: pd.DataFrame,
           base_rate: float | Mapping[str, float] = DEFAULT_TEAM_TOTAL_BASE_RATE) -> pd.DataFrame:
    """Settle replayed spots as the parlay the scanner priced.

    `won` = team won AND its summed actual yards beat the summed line. Ties in
    the game and exact pushes on the summed line are voided (`void`), not
    scored as losses: a real book voids a pushed leg. `price_decimal` is the
    naive parlay price the scanner's edge is quoted against; `model_prob` is
    the scanner's lift-adjusted joint probability and `fair_prob` is the
    market's own no-vig joint under independence (p_team x base_rate).

    **`base_rate` decides whether the ROI means anything.** The scanner assumes
    a team clears its summed line half the time. On 2026 it clears it far more
    often (`over_base_rate`), because the line sums only players Pinnacle
    priced while the actual total counts every player's yards (QB scrambles,
    backup backs, receiver carries). Settling at a price built on 0.5 then pays
    for that gap, not for the correlation. Pass a per-stat mapping of the
    measured rate to price the over leg at its true marginal; what is left is
    the lift.
    """
    if bets.empty:
        return bets
    played = schedule.dropna(subset=["home_score", "away_score"])
    result = {r.game_id: (r.home_score, r.away_score) for r in played.itertuples()}

    stats = player_stats.assign(team=player_stats["team"].map(canonical_team))
    out = bets.copy()
    actual = {}
    for stat in out["prop_stat"].unique():
        sums = stats.groupby(["game_id", "team"])[stat].sum()
        actual.update({(g, t, stat): float(v) for (g, t), v in sums.items()})
    out["actual_team_total"] = [actual.get((e, t, s), np.nan)
                                for e, t, s in zip(out["event_id"], out["team"], out["prop_stat"], strict=True)]

    def team_won(event_id: str, side: str) -> float:
        if event_id not in result:
            return np.nan
        h, a = result[event_id]
        if h == a:
            return np.nan
        return float((h > a) if side == "home" else (a > h))

    out["team_won"] = [team_won(e, s) for e, s in zip(out["event_id"], out["side"], strict=True)]
    out["over"] = (out["actual_team_total"] > out["team_total_line"]).astype(float)
    out["push"] = out["actual_team_total"] == out["team_total_line"]
    unsettled = out["team_won"].isna() | out["actual_team_total"].isna() | out["team_total_line"].isna()
    out["void"] = out["push"] | out["team_won"].isna()
    out["settled"] = ~unsettled & ~out["push"]
    out["won"] = (out["team_won"] == 1) & (out["over"] == 1)

    p_over = (out["prop_stat"].map(dict(base_rate)) if isinstance(base_rate, Mapping)
              else pd.Series(float(base_rate), index=out.index))
    if p_over.isna().any():
        raise ValueError(f"no base rate for {sorted(set(out.loc[p_over.isna(), 'prop_stat']))}")
    out["p_over"] = p_over
    out["price_decimal"] = [naive_parlay_price(p, b, v)
                            for p, b, v in zip(out["team_market_prob"], p_over, out["vig"], strict=True)]
    out["fair_prob"] = out["team_market_prob"] * p_over
    out["model_prob"] = (out["edge"] + 1) / out["price_decimal"]
    out["ret"] = np.where(out["won"], out["price_decimal"] - 1.0, -1.0)
    return out


def unmatched_players(snapshots: pd.DataFrame, player_stats: pd.DataFrame, prop_stat: str) -> dict:
    """How many Pinnacle-priced players never appear in the game's
    player_stats, and so drop out of the summed line.

    The team total maps players to teams through the game's own box score, so
    a priced player who records no stat (inactive, or no touches) silently
    leaves the line. That lowers the line and tilts toward the over. It is the
    same construction as the 2023-24 lift, so the comparison is like for like,
    but a bettor before kickoff could not have done it. This counts it.
    """
    from src.store.prop_settlement import normalize_player_name

    pin = snapshots[(snapshots["book"] == PINNACLE_BOOK) & (snapshots["market"] == "player_prop")
                    & (snapshots["prop_stat"] == prop_stat) & (snapshots["side"] == "over")]
    players = pin.drop_duplicates(["event_id", "player_name"])
    known = {(r.game_id, normalize_player_name(r.player_display_name))
             for r in player_stats.itertuples(index=False) if pd.notna(r.player_display_name)}
    miss = [(e, n) for e, n in zip(players["event_id"], players["player_name"], strict=True)
            if (e, normalize_player_name(n)) not in known]
    return {"priced_players": len(players), "unmatched": len(miss),
            "events_affected": len({e for e, _ in miss})}


def pre_kickoff(snapshots: pd.DataFrame, kickoffs: Mapping[str, datetime] | None = None) -> pd.DataFrame:
    """Rows captured before kickoff. With `kickoffs` (from the schedule) the
    cutoff is the real kickoff; without it, each row's own `event_start_time`,
    which lets in-game captures through (see `replay_event`)."""
    if kickoffs is None:
        return snapshots[snapshots["capture_time"] < snapshots["event_start_time"]]
    cut = snapshots["event_id"].map(kickoffs)
    cut = cut.where(cut.notna(), snapshots["event_start_time"])
    cut = pd.concat([pd.to_datetime(cut, utc=True), snapshots["event_start_time"]], axis=1).min(axis=1)
    return snapshots[snapshots["capture_time"] < cut]


def over_base_rate(snapshots: pd.DataFrame, player_stats: pd.DataFrame, prop_stat: str,
                   kickoffs: Mapping[str, datetime] | None = None) -> dict:
    """Share of team-games whose actual total beat the summed latest
    pre-kickoff Pinnacle line, over every bucket. The marginal the over leg
    really has under this construction (see `settle`)."""
    t = build_team_total_lines(pre_kickoff(snapshots, kickoffs), player_stats, prop_stat)
    t = t[t["actual_team_total"] != t["implied_team_total_line"]]
    resid = t["actual_team_total"] - t["implied_team_total_line"]
    return {"rate": float((resid > 0).mean()), "n": len(t), "mean_residual": float(resid.mean())}
