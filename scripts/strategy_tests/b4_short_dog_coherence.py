"""B4: ML vs spread coherence for short underdogs (fair dog ML prob 0.333-0.50).

Discovery (already seen): Pinnacle 2023-24 ML close overrated these dogs by ~6 pp.
Dev = nflverse consensus 2015-2022. Confirm-only = nflverse 2023-24 and Pinnacle
2023-24 (store). Replication = 2026 Weeks 1-9 (Pinnacle close from the store).

    .venv/bin/python -m scripts.strategy_tests.b4_short_dog_coherence
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.strategy_tests.common import (
    SEED,
    boot_mean_ci,
    load_history,
    load_store_closes,
    mde_80,
)
from src.backtest.evaluation import random_bet_benchmark
from src.devig.convert import american_to_decimal
from src.features.load_static import STATIC_DIR
from src.model.baseline import market_baseline
from src.model.margin_dist import fit_margin_model

LO, HI = 1 / 3, 0.5


def shin_pair(a: float, b: float) -> float:
    """Fair prob of side a from a two-way American pair (Shin, the repo default)."""
    return market_baseline([int(a), int(b)], 0)


def build(df: pd.DataFrame, models: dict) -> pd.DataFrame:
    """One row per game, from home/away ML, spread line and spread odds, all as American."""
    df = df[df["result"] != 0].dropna(subset=["home_ml", "away_ml", "spread_line", "home_sp_odds", "away_sp_odds"]).copy()
    df["p_home_ml"] = [shin_pair(h, a) for h, a in zip(df["home_ml"], df["away_ml"], strict=True)]
    home_dog = df["p_home_ml"] < 0.5
    df["p_dog_ml"] = np.where(home_dog, df["p_home_ml"], 1 - df["p_home_ml"])
    df = df[(df["p_dog_ml"] >= LO) & (df["p_dog_ml"] < HI)].copy()
    home_dog = df["p_home_ml"] < 0.5
    df["dog_win"] = np.where(home_dog, df["result"] > 0, df["result"] < 0)  # result = home - away
    # dog's margin and its spread handicap (+ for a dog getting points, nflverse spread_line = home expected margin)
    df["dog_margin"] = np.where(home_dog, df["result"], -df["result"])
    df["dog_line"] = np.where(home_dog, df["spread_line"], -df["spread_line"])  # dog expected margin (<= 0 usually)
    p_home_cover = [shin_pair(h, a) for h, a in zip(df["home_sp_odds"], df["away_sp_odds"], strict=True)]
    df["p_dog_cover_fair"] = np.where(home_dog, p_home_cover, 1 - np.asarray(p_home_cover))
    push = df["dog_margin"] == df["dog_line"]
    df["dog_cover"] = np.where(push, np.nan, (df["dog_margin"] > df["dog_line"]).astype(float))
    # spread-implied dog win prob, ties excluded (conditional on a decision)
    for name, m in models.items():
        mu, tot = df["dog_line"].to_numpy(), df["total_line"].to_numpy()
        p_win = 1 - m.prob_greater(-mu, tot, 0) - m.prob_equal(-mu, tot, 0)  # P(fav margin < 0)
        p_tie = m.prob_equal(-mu, tot, 0)
        df[f"p_dog_spread_{name}"] = p_win / (1 - p_tie)
    df["fav_dec"] = [american_to_decimal(int(a if hd else h)) for h, a, hd in
                     zip(df["home_ml"], df["away_ml"], home_dog, strict=True)]
    df["dog_dec"] = [american_to_decimal(int(h if hd else a)) for h, a, hd in
                     zip(df["home_ml"], df["away_ml"], home_dog, strict=True)]
    return df


def ci_line(label: str, x: np.ndarray) -> str:
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    lo, hi = boot_mean_ci(x)
    se = x.std(ddof=1) / np.sqrt(len(x))
    return f"    {label:<46} {x.mean():+.4f} [{lo:+.4f}, {hi:+.4f}]  n={len(x)}  MDE80 {mde_80(se):.4f}"


def report(name: str, d: pd.DataFrame, primary: str = "normal") -> dict:
    print(f"\n{name}: n={len(d)} games in region")
    if len(d) < 5:
        return {}
    print(f"    mean fair dog ML {d['p_dog_ml'].mean():.3f}  realised dog win {d['dog_win'].mean():.3f}  "
          f"spread-implied (Normal) {d['p_dog_spread_normal'].mean():.3f}  (E1) {d['p_dog_spread_e1'].mean():.3f}")
    gap = d["p_dog_ml"] - d["dog_win"]
    print(ci_line("(i) ML fair dog - dog win  (>0 = ML overrates)", gap))
    print(ci_line("(ii-a) dog cover - devigged dog spread prob", d["dog_cover"] - d["p_dog_cover_fair"]))
    print(ci_line("(ii-b) dog win - Normal spread-implied", d["dog_win"] - d["p_dog_spread_normal"]))
    print(ci_line("(ii-b') dog win - E1 spread-implied", d["dog_win"] - d["p_dog_spread_e1"]))
    print(ci_line("spread-implied (Normal) - ML fair dog", d["p_dog_spread_normal"] - d["p_dog_ml"]))
    sel = d[(1 - d[f"p_dog_spread_{primary}"]) > (1 - d["p_dog_ml"])]
    out = {"gap": gap.to_numpy(), "n_bets": len(sel)}
    if len(sel) >= 5:
        ret = np.where(~sel["dog_win"], sel["fav_dec"] - 1, -1.0)
        lo, hi = boot_mean_ci(ret)
        bets = pd.DataFrame({"fair_prob": 1 - sel["p_dog_ml"], "price_decimal": sel["fav_dec"],
                             "won": ~sel["dog_win"].astype(bool), "opposite_price_decimal": sel["dog_dec"]})
        null = random_bet_benchmark(bets, n_simulations=2000, random_state=SEED)
        print(f"    (iii) fav ML where {primary} spread-implied fav > ML fair fav: n={len(sel)} "
              f"ROI {ret.mean():+.4f} [{lo:+.4f}, {hi:+.4f}]  null pct {null['percentile']:.3f}  "
              f"MDE80 {mde_80(ret.std(ddof=1) / np.sqrt(len(ret))):.3f}")
        out.update(roi=ret.mean(), roi_lo=lo, null_pct=null["percentile"])
    return out


def nflverse(seasons: tuple[int, int], models: dict) -> pd.DataFrame:
    h = load_history(*seasons).rename(columns={"home_moneyline": "home_ml", "away_moneyline": "away_ml",
                                                "home_spread_odds": "home_sp_odds", "away_spread_odds": "away_sp_odds"})
    return build(h, models)


def store_frame(seasons: tuple[int, ...], schedule: pd.DataFrame, models: dict) -> pd.DataFrame:
    s = load_store_closes(seasons, books=("pinnacle",))
    ml = s[s["market"] == "moneyline"].pivot_table(index="event_id", columns="side", values="price_american", aggfunc="last")
    sp = s[s["market"] == "spread"]
    sp_odds = sp.pivot_table(index="event_id", columns="side", values="price_american", aggfunc="last")
    home_line = sp[sp["side"] == "home"].set_index("event_id")["line"]
    f = pd.DataFrame({"home_ml": ml["home"], "away_ml": ml["away"], "home_sp_odds": sp_odds["home"],
                      "away_sp_odds": sp_odds["away"], "spread_line": -home_line}).dropna()
    sched = schedule.set_index("game_id")[["result", "total_line", "season", "week"]]
    f = f.join(sched, how="inner").dropna(subset=["result"])
    return build(f.reset_index(names="game_id"), models)


def main() -> None:
    old = load_history(1999, 2014)
    recent = load_history(2015, 2021)

    def fit(d):
        return fit_margin_model(d["abs_spread"].to_numpy(), d["total_line"].to_numpy(), d["fav_margin"].to_numpy())

    # Dev is scored with margin models fit strictly before it (1999-2014), so the
    # spread-implied probability is out of sample. Later sets use the 2015-21 fit.
    m_old, m_new = fit(old), fit(recent)
    dev = report("DEV nflverse 2015-2022", nflverse((2015, 2022), {"normal": m_old.as_normal(), "e1": m_old}))
    report("confirm-only nflverse 2023-2024", nflverse((2023, 2024), {"normal": m_new.as_normal(), "e1": m_new}))
    sched_hist = load_history(2023, 2024)
    report("confirm-only Pinnacle 2023-2024 (store)", store_frame((2023, 2024), sched_hist,
                                                                {"normal": m_new.as_normal(), "e1": m_new}))
    s26 = pd.read_parquet(STATIC_DIR / "schedules_2026_2026.parquet")
    s26 = s26[(s26["week"] <= 9)]
    report("replication Pinnacle 2026 Wk 1-9 (store)", store_frame((2026,), s26, {"normal": m_new.as_normal(), "e1": m_new}))

    lo, _ = boot_mean_ci(dev["gap"])
    print(f"\nDEV gate (i) CI lower > 0: {lo > 0}")


if __name__ == "__main__":
    main()
