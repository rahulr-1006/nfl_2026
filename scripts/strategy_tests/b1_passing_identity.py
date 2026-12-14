"""B1: does the passing-yards identity expose a mispriced QB line?

On one team, receivers' receiving yards sum to the passers' gross passing
yards. Books price the QB line and each receiver line separately, and lines
are medians of skewed distributions, so the sum of receiver lines sits below
the QB line by a roughly stable amount plus the yards of receivers nobody
posted. Fit that amount on 2023; on 2024 ask whether the *residual* gap
predicts the QB over/under. Structural: no forecast of yards at all.

Rules are frozen in REPORT.md's ledger (B1-slope, B1-bet) before this ran.

    .venv/bin/python -m scripts.strategy_tests.b1_passing_identity
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.strategy_tests._common import (
    ANCHOR_BOOK,
    EXECUTION_BOOKS,
    NO_CLOSE_WEEKS_2026,
    STATIC,
    closing_quotes,
    load_store,
    record,
    shin_pair,
)
from src.backtest.evaluation import random_bet_benchmark
from src.clv.metrics import clustered_bootstrap
from src.store.prop_settlement import normalize_player_name

FIXED_BOOKS = (ANCHOR_BOOK, *EXECUTION_BOOKS)
Z_THRESHOLD = 1.0
STATS = ["passing_yards", "receiving_yards"]


def main_lines(props: pd.DataFrame) -> pd.DataFrame:
    """One row per (event, player, stat, book): the line whose sides are closest to even."""
    wide = props.pivot_table(index=["event_id", "season", "week", "home_team", "away_team", "player_name",
                                    "prop_stat", "book", "line"],
                             columns="side", values="price_decimal", aggfunc="last").reset_index()
    wide = wide.dropna(subset=["over", "under"])
    wide["imbalance"] = (1 / wide["over"] - 1 / wide["under"]).abs()
    wide = wide.sort_values("imbalance")
    return wide.groupby(["event_id", "player_name", "prop_stat", "book"]).head(1)


def attach_team(df: pd.DataFrame, rosters: pd.DataFrame) -> pd.DataFrame:
    """Team from the weekly roster (a pre-game input), restricted to the event's two teams."""
    r = rosters[["season", "week", "team", "full_name"]].dropna().copy()
    r["norm"] = r["full_name"].map(normalize_player_name)
    r = r.drop_duplicates(["season", "week", "norm", "team"])
    df = df.copy()
    df["norm"] = df["player_name"].map(normalize_player_name)
    m = df.merge(r[["season", "week", "norm", "team"]], on=["season", "week", "norm"], how="left")
    m = m[(m["team"] == m["home_team"]) | (m["team"] == m["away_team"])]
    # A name on both rosters that week is ambiguous; drop rather than guess.
    dup = m.duplicated(["event_id", "player_name", "prop_stat", "book"], keep=False)
    return m[~dup]


def build_team_games(props: pd.DataFrame, rosters: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    props = props[props["book"].isin(FIXED_BOOKS) & props["prop_stat"].isin(STATS)]
    main = attach_team(main_lines(props), rosters)
    cons = (main.groupby(["event_id", "season", "week", "team", "player_name", "prop_stat"])["line"]
            .median().rename("cons_line").reset_index())
    qb = cons[cons["prop_stat"] == "passing_yards"].sort_values("cons_line")
    qb = qb.groupby(["event_id", "team"]).tail(1)  # rare 2-QB postings: the starter has the higher line
    rec = (cons[cons["prop_stat"] == "receiving_yards"].groupby(["event_id", "team"])["cons_line"]
           .agg(rec_sum="sum", k="size").reset_index())
    tg = qb.merge(rec, on=["event_id", "team"], how="inner").rename(columns={"cons_line": "qb_line"})
    tg["G"] = tg["qb_line"] - tg["rec_sum"]
    return tg, main


def attach_bets(tg: pd.DataFrame, main: pd.DataFrame, stats: pd.DataFrame) -> pd.DataFrame:
    """Pinnacle line + fair prob, best execution price on each side at that exact line, outcome."""
    qbm = main[main["prop_stat"] == "passing_yards"]
    pin = qbm[qbm["book"] == ANCHOR_BOOK][["event_id", "player_name", "line", "over", "under"]]
    pin = pin.rename(columns={"line": "bet_line", "over": "pin_over", "under": "pin_under"})
    out = tg.merge(pin, on=["event_id", "player_name"], how="inner")
    exe = qbm[qbm["book"].isin(EXECUTION_BOOKS)]
    best = (exe.groupby(["event_id", "player_name", "line"])[["over", "under"]].max().reset_index()
            .rename(columns={"line": "bet_line", "over": "best_over", "under": "best_under"}))
    out = out.merge(best, on=["event_id", "player_name", "bet_line"], how="left")
    out["fair_over"] = [shin_pair(1 / o, 1 / u) for o, u in zip(out["pin_over"], out["pin_under"], strict=True)]

    s = stats[["game_id", "player_display_name", "passing_yards"]].dropna(subset=["player_display_name"]).copy()
    s["norm"] = s["player_display_name"].map(normalize_player_name)
    s = s.drop_duplicates(["game_id", "norm"]).rename(columns={"game_id": "event_id", "passing_yards": "actual"})
    out["norm"] = out["player_name"].map(normalize_player_name)
    out = out.merge(s[["event_id", "norm", "actual"]], on=["event_id", "norm"], how="left")
    out["over_hit"] = np.where(out["actual"] > out["bet_line"], 1.0,
                               np.where(out["actual"] < out["bet_line"], 0.0, np.nan))
    return out


def clustered_slope(df: pd.DataFrame, n: int = 5000, seed: int = 0) -> dict:
    """OLS slope of over_hit on z, CI from resampling whole games."""
    d = df.dropna(subset=["over_hit", "z"])
    games = d["event_id"].unique()
    by_game = {g: grp for g, grp in d.groupby("event_id")}
    rng = np.random.default_rng(seed)

    def slope(x: np.ndarray, y: np.ndarray) -> float:
        x = x - x.mean()
        return float((x * (y - y.mean())).sum() / (x * x).sum())

    obs = slope(d["z"].to_numpy(), d["over_hit"].to_numpy())
    boots = np.empty(n)
    for i in range(n):
        pick = pd.concat([by_game[g] for g in rng.choice(games, size=games.size)])
        boots[i] = slope(pick["z"].to_numpy(), pick["over_hit"].to_numpy())
    return {"n": len(d), "games": int(games.size), "slope": obs,
            "ci": (float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))),
            "p_one_sided_neg": float((boots >= 0).mean()), "se": float(boots.std(ddof=1))}


def bet_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the frozen B1-bet rule. Returns evaluation-harness-shaped rows."""
    sel = df[(df["z"].abs() >= Z_THRESHOLD) & df["over_hit"].notna()].copy()
    under = sel["z"] > 0
    sel["price_decimal"] = np.where(under, sel["best_under"], sel["best_over"])
    sel["opposite_price_decimal"] = np.where(under, sel["best_over"], sel["best_under"])
    sel["fair_prob"] = np.where(under, 1 - sel["fair_over"], sel["fair_over"])
    sel["won"] = np.where(under, sel["over_hit"] == 0, sel["over_hit"] == 1)
    sel = sel.dropna(subset=["price_decimal"])
    sel["ret"] = np.where(sel["won"], sel["price_decimal"] - 1, -1.0)
    sel["clv_vs_fair"] = sel["fair_prob"] * sel["price_decimal"] - 1  # EV at entry vs Pinnacle fair
    return sel


def evaluate_bets(sel: pd.DataFrame, label: str) -> dict:
    if len(sel) < 2 or sel["event_id"].nunique() < 2:
        return {"label": label, "n": len(sel)}
    cb = clustered_bootstrap(sel["ret"].to_numpy(), sel["event_id"].to_numpy())
    null = random_bet_benchmark(sel[["fair_prob", "price_decimal", "won", "opposite_price_decimal"]])
    m = sel.groupby("event_id").size()
    rho_hint = "<=2 legs/game"
    return {"label": label, "n": len(sel), "games": cb["n_clusters"], "roi": cb["mean"],
            "ci": (cb["ci_lo"], cb["ci_hi"]), "p": cb["p_one_sided"],
            "null_p": null["p_one_sided"], "null_mean": null["null_mean_roi"],
            "mean_entry_ev": float(sel["clv_vs_fair"].mean()), "win_rate": float(sel["won"].mean()),
            "mean_legs_per_game": float(m.mean()), "clustering": rho_hint,
            "mde80_roi": 2.8 * (cb["ci_hi"] - cb["ci_lo"]) / 3.92}


def load_season(seasons: list[int]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    cols = ["capture_time", "event_id", "season", "week", "home_team", "away_team", "event_start_time",
            "book", "market", "side", "line", "player_name", "prop_stat", "price_decimal"]
    props = load_store(seasons, ["player_prop"], columns=cols)
    props = props[props["prop_stat"].isin(STATS) & props["book"].isin(FIXED_BOOKS)]
    if 2026 in seasons:
        props = props[(props["week"] <= 14) & ~props["week"].isin(NO_CLOSE_WEEKS_2026)]
        rosters = pd.read_parquet(STATIC / "rosters_weekly_2026_2026.parquet")
        stats = pd.read_parquet(STATIC / "player_stats_2026_2026.parquet")
    else:
        rosters = pd.read_parquet(STATIC / "rosters_weekly_2015_2025.parquet")
        stats = pd.read_parquet(STATIC / "player_stats_2015_2025.parquet")
        rosters = rosters[rosters["season"].isin(seasons)]
        stats = stats[stats["season"].isin(seasons)]
    # Historical pulls are one snapshot; for the live store this is the close.
    props = closing_quotes(props, ["event_id", "book", "player_name", "prop_stat", "side", "line"])
    return props, rosters, stats


def main() -> None:
    props, rosters, stats = load_season([2023, 2024])
    tg, main_df = build_team_games(props, rosters)
    df = attach_bets(tg, main_df, stats)

    fit = df[df["season"] == 2023]
    b, a = np.polyfit(fit["k"], fit["G"], 1)
    df["G_resid"] = df["G"] - (a + b * df["k"])
    sd = float(df.loc[df["season"] == 2023, "G_resid"].std(ddof=1))
    df["z"] = df["G_resid"] / sd
    print(f"2023 fit: G = {a:.1f} + {b:.1f}*k, resid sd = {sd:.1f} (n={len(fit)} team-games); "
          f"mean k = {fit['k'].mean():.1f}, mean G = {fit['G'].mean():.1f}")
    print(f"settlement match: {df['actual'].notna().mean():.1%} of {len(df)} team-games")

    test = df[df["season"] == 2024]
    sl = clustered_slope(test)
    print(f"\nB1-slope (2024): slope={sl['slope']:+.4f} per z, 95% CI [{sl['ci'][0]:+.4f}, {sl['ci'][1]:+.4f}], "
          f"p(slope>=0)={sl['p_one_sided_neg']:.3f}, n={sl['n']} / {sl['games']} games")
    print(f"   power: SE {sl['se']:.4f} -> slope detectable at 80% power ≈ {2.8*sl['se']:.4f} per z "
          f"(≈ {100*2.8*sl['se']:.1f}pp over-rate per 1 SD of gap)")
    sl_in = clustered_slope(df[df["season"] == 2023])
    print(f"   (in-sample 2023 for reference: slope={sl_in['slope']:+.4f} [{sl_in['ci'][0]:+.4f}, {sl_in['ci'][1]:+.4f}])")
    record("B1-slope", {**sl, "bh_p": sl["p_one_sided_neg"], "in_sample_2023": sl_in})

    # Kill rule (ledger B1-slope): CI covering 0 stops the card. The bet rule
    # and the 2026 check run only if the slope survives.
    if sl["ci"][1] >= 0:
        print("\nB1 KILLED: 2024 slope CI covers 0. B1-bet and the 2026 check not run (per ledger).")
        return

    bets24 = bet_frame(test)
    ev24 = evaluate_bets(bets24, "B1-bet 2024")
    print(f"\nB1-bet 2024: {ev24}")
    record("B1-bet_2024", ev24)

    # 2026 further check with the 2023-frozen a, b, sd.
    p26, r26, s26 = load_season([2026])
    tg26, main26 = build_team_games(p26, r26)
    d26 = attach_bets(tg26, main26, s26)
    d26["z"] = (d26["G"] - (a + b * d26["k"])) / sd
    print(f"\n2026 Wks 1-14: {len(d26)} team-games, settlement match {d26['actual'].notna().mean():.1%}, "
          f"mean G_resid {(d26['G'] - (a + b*d26['k'])).mean():+.1f} (2023 sd {sd:.1f})")
    sl26 = clustered_slope(d26)
    print(f"B1-slope 2026: slope={sl26['slope']:+.4f} [{sl26['ci'][0]:+.4f}, {sl26['ci'][1]:+.4f}], n={sl26['n']}")
    ev26 = evaluate_bets(bet_frame(d26), "B1-bet 2026")
    print(f"B1-bet 2026: {ev26}")
    record("B1-slope_2026", sl26)
    record("B1-bet_2026", ev26)


if __name__ == "__main__":
    main()
