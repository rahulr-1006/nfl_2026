"""Fail-closed coverage guard shared by every pre-registered scorer.

**The defect this closes.** Settlement treats a game with no final score as
"not graded yet", which is the right call for a live report and the wrong one
for a one-shot holdout score. The first Weeks 5-9 run (2026-11-10) read a
static cache last pulled before Week 9 was played: Week 9's legs silently
didn't settle, the run looked normal, and it had to be repeated and disclosed.
The cache then sat at Week 9 again from 11-11 until the 12-14 re-pull. Nothing
in any scorer would have noticed either time.

**Rule.** Before any number is computed, every game in the scored weeks that
carries a bet must have a final result in the schedules cache. A game carrying
a player-prop leg must also have player_stats rows. Otherwise the scorer
refuses, names every missing game, and prints the re-pull command. There is no
override: the only way past it is a fresh cache.

**Order relative to the date blinding.** Every scorer calls this *after* its
`check_blind`, and the bet-carrying games come from the same sealed door the
scorer itself uses (`shadow_alerts_as_bets` honours `clv.seals`). So the guard
can't be used to learn anything about a holdout before its scoring date.

**Reports warn instead** (`stale_cache_warning`): season-review, clv-report,
decision-report and shadow-report print the games that kicked off more than
12h ago with no final result, plus the refresh command. They never refuse.

**What it does not check.** Per-player completeness: a player with no stats
row usually didn't play, and settlement already leaves that leg ungraded
rather than calling it a loss. Requiring stats rows for the *game* is what
catches a stale player_stats pull.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from src.features.load_static import CURRENT_SEASON, STATIC_DIR, kickoffs_utc
from src.store.pit_store import kickoffs_from_store

REPULL_COMMAND = "make refresh-static"


class CoverageError(RuntimeError):
    """A scored game that carries a bet has no final result (or no prop stats)."""


@dataclass(frozen=True)
class Gap:
    event_id: str
    reason: str


def coverage_gaps(game_ids: Iterable[str], schedule: pd.DataFrame,
                  prop_game_ids: Iterable[str] = (), player_stats: pd.DataFrame | None = None) -> list[Gap]:
    """Every bet-carrying game the static cache can't settle, sorted by game id.

    `game_ids` are all games carrying any bet; `prop_game_ids` the subset (or
    any games) carrying a player-prop leg, which also need player_stats rows.
    """
    games = sorted({str(g) for g in game_ids} | {str(g) for g in prop_game_ids})
    if not games:
        return []

    sched = schedule.set_index("game_id") if not schedule.empty else pd.DataFrame(columns=["home_score", "away_score"])
    gaps: list[Gap] = []
    for g in games:
        if g not in sched.index:
            gaps.append(Gap(g, "not in the schedules cache"))
            continue
        row = sched.loc[g]
        if pd.isna(row["home_score"]) or pd.isna(row["away_score"]):
            gaps.append(Gap(g, "no final score in the schedules cache"))

    props = sorted({str(g) for g in prop_game_ids})
    if props:
        have = set() if player_stats is None or player_stats.empty else set(player_stats["game_id"].astype(str))
        gaps += [Gap(g, "no player_stats rows for this game") for g in props if g not in have]
    return sorted(gaps, key=lambda x: (x.event_id, x.reason))


def require_coverage(game_ids: Iterable[str], schedule: pd.DataFrame,
                     prop_game_ids: Iterable[str] = (), player_stats: pd.DataFrame | None = None,
                     repull: str = REPULL_COMMAND) -> int:
    """Raise `CoverageError` naming every gap; otherwise return the number of
    games checked, so a caller can print what was actually covered."""
    games = {str(g) for g in game_ids} | {str(g) for g in prop_game_ids}
    gaps = coverage_gaps(games, schedule, prop_game_ids, player_stats)
    if gaps:
        n_games = len({x.event_id for x in gaps})
        lines = [f"refusing to score: {len(gaps)} gap(s) across {n_games} bet-carrying game(s) in the static cache"]
        lines += [f"  {x.event_id:<20} {x.reason}" for x in gaps]
        lines += ["Re-pull the cache (it backs up the current files first), then re-run:", f"  {repull}"]
        raise CoverageError("\n".join(lines))
    return len(games)


# --- report-side warning (never a refusal) -----------------------------------
# The scorers refuse; everyday reports only warn. A report that silently shows
# fewer settled bets than exist is how a stale cache went unnoticed twice.

STALE_AFTER = timedelta(hours=12)  # nflverse usually publishes a final within hours


def stale_games(event_ids: Iterable[str], schedule: pd.DataFrame, kickoffs: Mapping[str, datetime],
                now: datetime, season: int = CURRENT_SEASON,
                after: timedelta = STALE_AFTER) -> list[tuple[str, datetime]]:
    """(game, kickoff) for current-season games that kicked off more than
    `after` ago and still have no final score (or no schedule row).

    Other seasons are skipped: the shadow log still carries 2023-24 residue
    that the in-season file can never cover. Kickoffs come from `kickoffs`
    (the store's) first, falling back to nflverse's for games the store never saw.
    """
    games = sorted({str(g) for g in event_ids if str(g).startswith(f"{season}_")})
    if not games:
        return []
    sched = schedule.drop_duplicates("game_id", keep="last").set_index("game_id") if not schedule.empty \
        else pd.DataFrame(columns=["home_score", "away_score"])
    nflverse = pd.Series(kickoffs_utc(schedule).to_numpy(), index=schedule["game_id"]) if not schedule.empty \
        else pd.Series(dtype=object)
    nflverse = nflverse[~nflverse.index.duplicated(keep="last")]
    cutoff = pd.Timestamp(now) - after
    out = []
    for g in games:
        ko = kickoffs.get(g)
        ko = pd.Timestamp(ko) if ko is not None else (nflverse.get(g) if g in nflverse.index else None)
        if ko is None or pd.isna(ko) or ko > cutoff:
            continue
        if g not in sched.index or pd.isna(sched.loc[g, "home_score"]) or pd.isna(sched.loc[g, "away_score"]):
            out.append((g, ko))
    return out


def format_stale_warning(stale: list[tuple[str, datetime]], repull: str = REPULL_COMMAND) -> str:
    hours = f"{STALE_AFTER.total_seconds() / 3600:g}h"
    lines = [(f"WARNING stale static cache: {len(stale)} game(s) with a bet or alert kicked off more than "
              f"{hours} ago and have no final result (left unsettled here):")]
    lines += [f"  {g:<20} kicked off {pd.Timestamp(ko):%Y-%m-%d %H:%M} UTC" for g, ko in stale]
    lines.append(f"Refresh with: {repull}")
    return "\n".join(lines)


def stale_cache_warning(event_ids: Iterable[str], store, static_dir: Path = STATIC_DIR,
                        now: datetime | None = None, season: int = CURRENT_SEASON) -> str | None:
    """The warning text for these games, or None when the cache covers them.

    Reads only the in-season schedule file, never older seasons.
    """
    path = static_dir / f"schedules_{season}_{season}.parquet"
    schedule = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    now = now or datetime.now(UTC)
    kickoffs = kickoffs_from_store(store, now) if store is not None else {}
    stale = stale_games(event_ids, schedule, kickoffs, now, season)
    return format_stale_warning(stale) if stale else None


def alert_stale_warning(store, path: Path | None = None, static_dir: Path = STATIC_DIR,
                        now: datetime | None = None) -> str | None:
    """`stale_cache_warning` over the shadow log's alerted games.

    Reads alerts only through `shadow_alerts_as_bets`, the sealed door, so a
    holdout's games never surface here before its scoring date.
    """
    # Lazy: shadow_log's own report imports this module.
    from src.clv.shadow_clv import shadow_alerts_as_bets
    from src.signal.shadow_log import SHADOW_LOG_PATH

    bets = shadow_alerts_as_bets(path or SHADOW_LOG_PATH, now=now)
    return stale_cache_warning([b.event_id for b in bets], store, static_dir, now)
