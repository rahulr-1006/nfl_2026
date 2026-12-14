"""Re-pull the in-season static cache (schedule + player stats), backing up first.

This is the command the prereg coverage guard (`src/clv/coverage.py`) prints
when it refuses. The two in-season files are what settlement reads; the other
cached files are past seasons and never change during the season.

Each existing file is copied to `<name>.bak-YYYYMMDD` before it is overwritten,
the convention `data/static/` already uses. A second pull on the same day gets
`.bak-YYYYMMDD-HHMMSS` instead, so no backup is ever overwritten.

After the pull it prints three things, diffed against the file it replaced:
which weeks gained final results, which kickoffs moved (flexes: six reached the
cache late in 2026, see docs/runbook_h5_scoring.md), and which kicked-off games
still have no final score. That last list is the one to read: empty means the
cache is current.
"""

from __future__ import annotations

import argparse
import shutil
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from src.features.load_static import (
    CURRENT_SEASON,
    STATIC_DIR,
    kickoffs_utc,
    load_player_stats,
    load_schedules,
)


def backup(path: Path, now: datetime) -> Path | None:
    """Copy `path` aside without ever overwriting an earlier backup."""
    if not path.exists():
        return None
    target = path.with_name(f"{path.name}.bak-{now:%Y%m%d}")
    if target.exists():
        target = path.with_name(f"{path.name}.bak-{now:%Y%m%d-%H%M%S}")
    shutil.copy2(path, target)
    return target


def unsettled_games(schedule: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Games that have kicked off but carry no final score: still in progress,
    or a stale pull. Sorted by kickoff."""
    s = schedule.assign(kickoff=kickoffs_utc(schedule))
    started = s[s["kickoff"] <= pd.Timestamp(now)]
    open_ = started[started["home_score"].isna() | started["away_score"].isna()]
    return open_.sort_values("kickoff")[["game_id", "week", "kickoff"]]


def schedule_changes(old: pd.DataFrame | None, new: pd.DataFrame) -> dict:
    """What a re-pull changed: {week: games newly final} and moved kickoffs.

    With no previous file, every final game counts as gained and nothing moved.
    """
    old = old if old is not None and not old.empty else new.iloc[0:0]
    was_final = set(old.loc[old["home_score"].notna() & old["away_score"].notna(), "game_id"])
    now_final = new[new["home_score"].notna() & new["away_score"].notna()]
    gained = now_final[~now_final["game_id"].isin(was_final)]
    by_week = {int(w): sorted(g["game_id"]) for w, g in gained.groupby("week")}

    before = pd.Series(kickoffs_utc(old).to_numpy(), index=old["game_id"]) if len(old) else pd.Series(dtype=object)
    after = pd.Series(kickoffs_utc(new).to_numpy(), index=new["game_id"])
    both = before.index.intersection(after.index)
    moved = [(g, before[g], after[g]) for g in sorted(both) if before[g] != after[g]]
    return {"gained": by_week, "moved": moved}


def refresh(season: int = CURRENT_SEASON, out_dir: Path = STATIC_DIR, now: datetime | None = None,
            pull_schedules: Callable[..., Path] = load_schedules,
            pull_player_stats: Callable[..., Path] = load_player_stats) -> dict:
    """Back up, re-pull, and report. Loaders are injectable so tests stay offline."""
    now = now or datetime.now(UTC)
    names = (f"schedules_{season}_{season}.parquet", f"player_stats_{season}_{season}.parquet")
    old_path = out_dir / names[0]
    old = pd.read_parquet(old_path) if old_path.exists() else None
    backups = [backup(out_dir / n, now) for n in names]
    sched_path = pull_schedules([season], out_dir=out_dir)
    stats_path = pull_player_stats([season], out_dir=out_dir)
    schedule = pd.read_parquet(sched_path)
    return {"backups": [b for b in backups if b is not None], "written": [sched_path, stats_path],
            "unsettled": unsettled_games(schedule, now), **schedule_changes(old, schedule),
            "final_games": int(schedule["home_score"].notna().sum()), "games": len(schedule)}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--season", type=int, default=CURRENT_SEASON)
    args = parser.parse_args(argv)
    r = refresh(args.season)
    for b in r["backups"]:
        print(f"backed up  {b}")
    for w in r["written"]:
        print(f"wrote      {w}")
    print(f"{r['final_games']} of {r['games']} games final")
    for week, games in r["gained"].items():
        print(f"week {week}: {len(games)} game(s) gained a final result")
    if not r["gained"]:
        print("no game gained a final result since the last pull")
    for g, before, after in r["moved"]:
        print(f"kickoff moved  {g:<20} {before:%Y-%m-%d %H:%M} -> {after:%Y-%m-%d %H:%M} UTC")
    if r["unsettled"].empty:
        print("every kicked-off game has a final score: cache is current")
    else:
        print("kicked off but NOT final (in progress, or nflverse hasn't published yet):")
        for g in r["unsettled"].itertuples():
            print(f"  {g.game_id:<20} week {g.week}  kickoff {g.kickoff:%Y-%m-%d %H:%M} UTC")


if __name__ == "__main__":
    main()
