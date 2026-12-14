"""A3: spread x total joint by stratum (fav covers & over, dog covers & under).

Dev 1999-2021, holdout 2022-2024, BH across every dev stratum-pair.

    .venv/bin/python -m scripts.strategy_tests.a3_spread_total_strata
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.strategy_tests.common import SEED, load_history, mde_80, wilson
from src.backtest.validation import benjamini_hochberg, permutation_test_lift
from src.model.margin_dist import total_bucket

R_EDGES = (0.10, 0.20, 0.30)
R_LABELS = ("r<0.10", "0.10-0.20", "0.20-0.30", "r>=0.30")
T_LABELS = ("T<41", "T41-47.5", "T>=48")
MIN_DEV_GAMES = 100
N_BOOT = 4000


def legs(df: pd.DataFrame) -> pd.DataFrame:
    df = df[df["abs_spread"] > 0].copy()
    df["r"] = df["abs_spread"] / df["total_line"]
    df["r_bin"] = np.searchsorted(np.asarray(R_EDGES), df["r"].to_numpy(), side="right")
    df["t_bin"] = total_bucket(df["total_line"].to_numpy())
    df["div"] = df["div_game"].fillna(0).astype(int)
    df["fav_cover"] = df["fav_margin"] > df["abs_spread"]
    df["dog_cover"] = df["fav_margin"] < df["abs_spread"]
    df["over"] = df["total"] > df["total_line"]
    df["under"] = df["total"] < df["total_line"]
    df["side_push"] = df["fav_margin"] == df["abs_spread"]
    df["total_push"] = df["total"] == df["total_line"]
    return df


def lift_with_ci(a: np.ndarray, b: np.ndarray, seed: int) -> tuple[float, float, float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a), (N_BOOT, len(a)))
    pa, pb, pab = a[idx].mean(1), b[idx].mean(1), (a & b)[idx].mean(1)
    boots = pab / (pa * pb)
    obs = (a & b).mean() / (a.mean() * b.mean())
    return float(obs), float(np.nanpercentile(boots, 2.5)), float(np.nanpercentile(boots, 97.5))


def test_cell(sub: pd.DataFrame, pair: str, seed: int) -> dict:
    s = sub[~sub["side_push"] & ~sub["total_push"]]
    a, b = (s["fav_cover"], s["over"]) if pair == "fav_cover&over" else (s["dog_cover"], s["under"])
    a, b = a.to_numpy(bool), b.to_numpy(bool)
    lift, lo, hi = lift_with_ci(a, b, seed)
    p = permutation_test_lift(pd.Series(a), pd.Series(b), n_permutations=10_000, random_state=seed)["p_value_empirical"]
    # SE of the lift by delta method ~ bootstrap width / 3.92
    return {"n": len(s), "pA": a.mean(), "pB": b.mean(), "pAB": (a & b).mean(), "lift": lift, "lo": lo, "hi": hi,
            "p": p, "mde": mde_80((hi - lo) / 3.92)}


def main() -> None:
    df = legs(load_history())
    dev, hold = df[df["season"] <= 2021], df[df["season"] >= 2022]
    print(f"dev 1999-2021 n={len(dev)}  holdout 2022-2024 n={len(hold)}")
    for name, d in (("dev pooled", dev), ("holdout pooled", hold)):
        r = test_cell(d, "fav_cover&over", SEED)
        print(f"{name}: fav_cover&over lift {r['lift']:.3f} [{r['lo']:.3f}, {r['hi']:.3f}] n={r['n']}")

    rows = []
    for (rb, tb, dv), sub in dev.groupby(["r_bin", "t_bin", "div"]):
        if len(sub) < MIN_DEV_GAMES:
            rows.append({"stratum": f"{R_LABELS[rb]}|{T_LABELS[tb]}|div={dv}", "pair": "skipped", "n": len(sub)})
            continue
        for k, pair in enumerate(("fav_cover&over", "dog_cover&under")):
            r = test_cell(sub, pair, SEED + 7 * rb + 3 * tb + dv + 100 * k)
            rows.append({"stratum": f"{R_LABELS[rb]}|{T_LABELS[tb]}|div={dv}", "pair": pair, "key": (rb, tb, dv), **r})
    res = pd.DataFrame(rows)
    tested = res[res["pair"] != "skipped"].copy()
    tested["bh"] = benjamini_hochberg(tested["p"].to_numpy(), q=0.05)
    pd.set_option("display.width", 200)
    print(f"\n{len(tested)} dev tests, {int((res['pair'] == 'skipped').sum())} strata skipped (<{MIN_DEV_GAMES} games)")
    print(tested[["stratum", "pair", "n", "pAB", "lift", "lo", "hi", "p", "bh", "mde"]].round(3).to_string(index=False))
    print(res[res["pair"] == "skipped"][["stratum", "n"]].to_string(index=False))

    survivors = tested[tested["bh"] & (tested["lo"] > 1)]
    print(f"\ndev survivors (BH and CI lo > 1): {len(survivors)}")
    if not survivors.empty:
        hold_rows = []
        for _, s in survivors.iterrows():
            rb, tb, dv = s["key"]
            sub = hold[(hold["r_bin"] == rb) & (hold["t_bin"] == tb) & (hold["div"] == dv)]
            r = test_cell(sub, s["pair"], SEED + 999)
            hold_rows.append({"stratum": s["stratum"], "pair": s["pair"], **r})
        h = pd.DataFrame(hold_rows)
        h["bh"] = benjamini_hochberg(h["p"].to_numpy(), q=0.05)
        print("holdout:\n", h.round(3).to_string(index=False))

    # Paul & Weinbach side check: unders on totals >= 47.5, 2015-2024
    pw = df[(df["season"] >= 2015) & (df["total_line"] >= 47.5) & ~df["total_push"]]
    k, n = int(pw["under"].sum()), len(pw)
    lo, hi = wilson(k, n)
    se = np.sqrt(0.25 / n)
    print(f"\nP&W unders on totals >= 47.5, 2015-2024: {k}/{n} = {k / n:.3f} [{lo:.3f}, {hi:.3f}]  "
          f"(BE 0.5238, P&W 0.587; MDE80 {mde_80(se):.3f})")
    for era, sub in (("2015-2021", pw[pw["season"] <= 2021]), ("2022-2024", pw[pw["season"] >= 2022])):
        k2, n2 = int(sub["under"].sum()), len(sub)
        l2, h2 = wilson(k2, n2)
        print(f"  {era}: {k2}/{n2} = {k2 / n2:.3f} [{l2:.3f}, {h2:.3f}]")


if __name__ == "__main__":
    main()
