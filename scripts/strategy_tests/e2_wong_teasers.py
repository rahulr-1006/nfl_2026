"""E2: Wong teaser legs (2-team, 6 pt) on nflverse consensus closes.

Fav -7.5..-8.5 teased to -1.5..-2.5; dog +1.5..+2.5 teased to +7.5..+8.5.
A push on the teased number is counted as a loss (conservative).

    .venv/bin/python -m scripts.strategy_tests.e2_wong_teasers
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.strategy_tests.common import (
    load_history,
    load_store_closes,
    mde_80,
    wilson,
)
from src.features.load_static import STATIC_DIR
from src.model.margin_dist import fit_margin_model, total_bucket

TEASE = 6.0
FAV_LINES = (7.5, 8.0, 8.5)
DOG_LINES = (1.5, 2.0, 2.5)
PRICES = {"-110": 1 + 100 / 110, "-120": 1 + 100 / 120, "-130": 1 + 100 / 130}
T_LABELS = ("T<41", "T41-47.5", "T>=48")
EXECUTION_BOOKS = ("draftkings", "fanduel", "betmgm", "betrivers", "williamhill_us")


def per_leg_be(d: float) -> float:
    return (1 / d) ** 0.5


def wong_legs(df: pd.DataFrame) -> pd.DataFrame:
    """One Wong leg per qualifying game (a spread is either 7.5-8.5 or 1.5-2.5, never both)."""
    s = df["abs_spread"]
    fav = df[s.isin(FAV_LINES)].assign(leg="fav", teased=lambda d: d["abs_spread"] - TEASE)
    fav["won"] = fav["fav_margin"] > fav["teased"]
    dog = df[s.isin(DOG_LINES)].assign(leg="dog", teased=lambda d: d["abs_spread"] + TEASE)
    dog["won"] = dog["fav_margin"] < dog["teased"]
    out = pd.concat([fav, dog], ignore_index=True)
    out["t_bin"] = total_bucket(out["total_line"].to_numpy())
    return out


def leg_prob(model, legs: pd.DataFrame) -> np.ndarray:
    mu, tot, thr = legs["abs_spread"].to_numpy(), legs["total_line"].to_numpy(), legs["teased"].to_numpy()
    p_fav = model.prob_greater(mu, tot, thr)
    p_dog = 1 - model.prob_greater(mu, tot, thr) - model.prob_equal(mu, tot, thr)
    return np.where(legs["leg"].to_numpy() == "fav", p_fav, p_dog)


def row(label: str, legs: pd.DataFrame) -> str:
    k, n = int(legs["won"].sum()), len(legs)
    if n == 0:
        return f"  {label:<28} n=0"
    lo, hi = wilson(k, n)
    p = k / n
    evs = "  ".join(f"EV{name} {p * p * d - 1:+.3f}" for name, d in PRICES.items())
    return f"  {label:<28} n={n:<4} win {p:.3f} [{lo:.3f}, {hi:.3f}]  MDE80 {mde_80(np.sqrt(p * (1 - p) / n)):.3f}  {evs}"


def verdict(dev: pd.DataFrame, hold: pd.DataFrame) -> None:
    k, n = int(dev["won"].sum()), len(dev)
    lo, hi = wilson(k, n)
    ph = hold["won"].mean()
    for name, d in PRICES.items():
        be = per_leg_be(d)
        if lo > be and ph >= be:
            v = "PASS"
        elif hi < be:
            v = "KILLED (CI upper below BE)"
        else:
            v = "INCONCLUSIVE"
        print(f"  {name}: per-leg BE {be:.4f}  dev CI [{lo:.3f}, {hi:.3f}]  holdout {ph:.3f}  -> {v}")


def main() -> None:
    hist = load_history()
    legs = wong_legs(hist[hist["abs_spread"] > 0])
    print("Per-leg break-evens:", {k: round(per_leg_be(d), 4) for k, d in PRICES.items()})
    for era, (a, b) in {"1999-2014": (1999, 2014), "2015-2021 dev": (2015, 2021), "2022-2024 holdout": (2022, 2024)}.items():
        e = legs[legs["season"].between(a, b)]
        print(f"\n{era}")
        print(row("all legs", e))
        for leg in ("fav", "dog"):
            print(row(f"{leg} legs", e[e["leg"] == leg]))
        for tb, lab in enumerate(T_LABELS):
            print(row(lab, e[e["t_bin"] == tb]))

    dev = legs[legs["season"].between(2015, 2021)]
    hold = legs[legs["season"].between(2022, 2024)]
    print("\nVerdict (all Wong legs, 2015-2021 dev / 2022-2024 holdout):")
    verdict(dev, hold)
    print("Low-total sub-bucket (T<41), reported, same rule:")
    verdict(dev[dev["t_bin"] == 0], hold[hold["t_bin"] == 0])

    # E1 vs Normal calibration of the leg probability on the holdout
    train = hist[hist["season"].between(2015, 2021)]
    e1 = fit_margin_model(train["abs_spread"].to_numpy(), train["total_line"].to_numpy(), train["fav_margin"].to_numpy())
    for name, model in (("E1", e1), ("Normal", e1.as_normal())):
        p = leg_prob(model, hold)
        y = hold["won"].to_numpy(float)
        print(f"  {name}: holdout mean predicted {p.mean():.3f} vs realised {y.mean():.3f}  Brier {np.mean((p - y) ** 2):.4f}"
              f"  | fav legs pred {p[hold['leg'] == 'fav'].mean():.3f}  dog legs pred {p[hold['leg'] == 'dog'].mean():.3f}")

    # 2026 Weeks 1-9: nflverse consensus close, plus execution-book closes from the store
    s26 = pd.read_parquet(STATIC_DIR / "schedules_2026_2026.parquet")
    s26 = s26[(s26["week"] <= 9) & s26["result"].notna() & s26["spread_line"].notna()].copy()
    s26["abs_spread"], s26["fav_margin"] = s26["spread_line"].abs(), np.sign(s26["spread_line"]) * s26["result"]
    l26 = wong_legs(s26[s26["abs_spread"] > 0])
    print("\n2026 Weeks 1-9 (descriptive):")
    print(row("nflverse consensus close", l26))

    store = load_store_closes((2026,), books=EXECUTION_BOOKS)
    sp = store[store["market"] == "spread"].merge(s26[["game_id", "result", "total_line"]], left_on="event_id", right_on="game_id")
    sp["side_margin"] = np.where(sp["side"] == "home", sp["result"], -sp["result"])
    # side line is the posted handicap: side covers if side_margin + line > 0
    fav = sp[(-sp["line"]).isin(FAV_LINES)].assign(won=lambda d: d["side_margin"] + d["line"] + TEASE > 0)
    dog = sp[sp["line"].isin(DOG_LINES)].assign(won=lambda d: d["side_margin"] + d["line"] + TEASE > 0)
    ex = pd.concat([fav, dog])
    # V8: one leg per game-side: a game counts once even if several books post a Wong number
    one = ex.groupby(["event_id", "side"], as_index=False)["won"].first()
    print(row("execution books (1 per game-side)", one))
    print(f"    book-legs before dedupe: {len(ex)}; games: {ex['event_id'].nunique()}")


if __name__ == "__main__":
    main()
