"""Pre-build check: does game context (wind, QB Elo, team Elo, implied team
total) predict where Pinnacle's devigged prop price is WRONG?

Target per contract: resid = went_over - pinnacle_over_fair. If Pinnacle already
prices a feature, resid is flat across it. Only a nonzero slope is a lead.
Read-only. Data: 2023+2024 historical Pinnacle prop closes.
"""
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from src.backtest.props_ev_backtest import pinnacle_fair_probs
from src.model.elo import canonical_team, compute_team_elo_ratings
from src.model.qb_elo import compute_qb_elo_ratings
from src.store.pit_store import PointInTimeStore
from src.store.prop_settlement import normalize_player_name

ROOT = Path.cwd()
rng = np.random.default_rng(0)

snaps = PointInTimeStore(root=ROOT / "data" / "snapshots").read_as_of(datetime.now(UTC))
props = snaps[(snaps["market"] == "player_prop") & snaps["event_id"].str[:4].isin(["2023", "2024"])]
fair = pinnacle_fair_probs(props)

stats = pd.read_parquet(ROOT / "data/static/player_stats_2015_2025.parquet")
stats = stats[stats["season"].isin([2023, 2024])].dropna(subset=["player_display_name"])
stats["norm"] = stats["player_display_name"].map(normalize_player_name)
long = stats.melt(id_vars=["game_id", "norm", "team", "position"],
                  value_vars=["passing_yards", "passing_tds", "rushing_yards", "receiving_yards", "receptions"],
                  var_name="prop_stat", value_name="actual")

fair["norm"] = fair["player_name"].map(normalize_player_name)
df = fair.merge(long, left_on=["event_id", "norm", "prop_stat"], right_on=["game_id", "norm", "prop_stat"], how="inner")
df = df[df["actual"] != df["line"]]  # drop pushes
df["resid"] = (df["actual"] > df["line"]).astype(float) - df["over_fair"]

sched = pd.read_parquet(ROOT / "data/static/schedules_2015_2025.parquet")
sched = sched[sched["season"] <= 2024]
team_elo = compute_team_elo_ratings(sched)
qb_elo = compute_qb_elo_ratings(sched, team_elo)
g = sched[["game_id", "home_team", "away_team", "roof", "wind", "temp", "spread_line", "total_line"]].merge(
    team_elo[["game_id", "home_pre_elo", "away_pre_elo"]], on="game_id").merge(
    qb_elo[["game_id", "home_pre_qb_elo", "away_pre_qb_elo"]], on="game_id")
for c in ["home_team", "away_team"]:
    g[c] = g[c].map(canonical_team)
df["team"] = df["team"].map(canonical_team)
df = df.merge(g, on="game_id")
home = df["team"] == df["home_team"]
df["outdoor"] = df["roof"].isin(["outdoors", "open"])
df["wind_out"] = np.where(df["outdoor"], df["wind"].fillna(0), 0.0)
df["high_wind"] = df["outdoor"] & (df["wind"] >= 10)
# nflverse spread_line is home margin (positive = home favoured)
df["implied_team_total"] = df["total_line"] / 2 + np.where(home, 1, -1) * df["spread_line"] / 2
df["own_qb_elo"] = np.where(home, df["home_pre_qb_elo"], df["away_pre_qb_elo"])
df["elo_diff"] = np.where(home, df["home_pre_elo"] - df["away_pre_elo"], df["away_pre_elo"] - df["home_pre_elo"])


def cluster_boot_slope(d, x, n=2000):
    """OLS slope of resid on standardised x, game-clustered bootstrap CI
    (props in one game share weather/script, so rows aren't independent)."""
    d = d.dropna(subset=[x])
    z = (d[x] - d[x].mean()) / d[x].std()
    games = d["game_id"].to_numpy()
    uniq = np.unique(games)
    idx_by_game = {gm: np.flatnonzero(games == gm) for gm in uniq}
    zr, rr = z.to_numpy(), d["resid"].to_numpy()
    est = np.polyfit(zr, rr, 1)[0]
    boots = []
    for _ in range(n):
        pick = np.concatenate([idx_by_game[gm] for gm in rng.choice(uniq, len(uniq))])
        boots.append(np.polyfit(zr[pick], rr[pick], 1)[0])
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return est, lo, hi, len(d)


print(f"graded contracts: {len(df)} ({df['game_id'].nunique()} games)  mean resid {df['resid'].mean():+.4f}\n")
print("slope = change in P(over) - Pinnacle fair, per 1 SD of feature (95% game-clustered CI)")
rows = []
for stat in ["passing_yards", "passing_tds", "rushing_yards", "receiving_yards", "receptions"]:
    d = df[df["prop_stat"] == stat]
    for feat in ["wind_out", "own_qb_elo", "elo_diff", "implied_team_total"]:
        est, lo, hi, n = cluster_boot_slope(d, feat, n=500)
        rows.append((stat, feat, n, est, lo, hi, "*" if lo > 0 or hi < 0 else ""))
print(pd.DataFrame(rows, columns=["stat", "feature", "n", "slope", "lo", "hi", "sig"]).to_string(index=False, float_format="%+.4f"))

print("\nHigh wind (outdoor, >=10 mph) vs rest: mean resid (over rate minus fair)")
for stat in ["passing_yards", "receiving_yards", "rushing_yards"]:
    d = df[df["prop_stat"] == stat]
    for flag, sub in d.groupby("high_wind"):
        print(f"  {stat:16s} high_wind={flag!s:5s} n={len(sub):5d} games={sub['game_id'].nunique():4d} resid={sub['resid'].mean():+.4f}")
