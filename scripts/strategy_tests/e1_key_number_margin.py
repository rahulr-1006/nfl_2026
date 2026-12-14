"""E1: key-number margin model vs the Stern Normal, held out on 2022-2024.

    .venv/bin/python -m scripts.strategy_tests.e1_key_number_margin
"""

from __future__ import annotations

import numpy as np

from scripts.strategy_tests.common import SEED, load_history
from src.model.margin_dist import fit_margin_model

RUNG_OFFSETS = np.arange(-7, 8)


def push_check(model, test, k: int) -> str:
    mu = test["abs_spread"].to_numpy()
    p = model.prob_equal(mu, test["total_line"].to_numpy(), k)
    exp, sd = p.sum(), np.sqrt((p * (1 - p)).sum())
    obs = int((test["fav_margin"] == k).sum())
    inside = exp - 1.96 * sd <= obs <= exp + 1.96 * sd
    return f"pred {exp:6.1f} [{exp - 1.96 * sd:5.1f}, {exp + 1.96 * sd:5.1f}]  obs {obs:4d}  {'inside' if inside else 'OUT'}"


def rung_brier(model, test) -> np.ndarray:
    mu = test["abs_spread"].to_numpy()
    tot = test["total_line"].to_numpy()
    fm = test["fav_margin"].to_numpy()
    per_game = np.zeros(len(test))
    for d in RUNG_OFFSETS:
        thr = mu + d
        p = model.prob_greater(mu, tot, thr)
        per_game += (p - (fm > thr)) ** 2
    return per_game / len(RUNG_OFFSETS)


def exact_logloss(model, test) -> np.ndarray:
    p = model.prob_equal(test["abs_spread"].to_numpy(), test["total_line"].to_numpy(), test["fav_margin"].to_numpy())
    return -np.log(np.maximum(p, 1e-12))


def paired(a: np.ndarray, b: np.ndarray, n_boot: int = 10_000) -> tuple[float, float, float]:
    d = a - b
    rng = np.random.default_rng(SEED)
    m = d[rng.integers(0, len(d), (n_boot, len(d)))].mean(axis=1)
    return float(d.mean()), float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def fit(df):
    # Fit in favourite terms (mu = |spread|): the multipliers are symmetric in sign,
    # and every downstream card asks favourite / underdog questions.
    return fit_margin_model(df["abs_spread"].to_numpy(), df["total_line"].to_numpy(), df["fav_margin"].to_numpy())


def main() -> None:
    hist = load_history()
    train = hist[hist["season"].between(2015, 2021)]
    test = hist[hist["season"].between(2022, 2024)]
    old = hist[hist["season"].between(1999, 2014)]
    e1, e1_old = fit(train), fit(old)
    normal = e1.as_normal()
    print(f"train 2015-2021 n={len(train)}  test 2022-2024 n={len(test)}  pre-2015 n={len(old)}")
    print("sigma by total bucket (<41, 41-47.5, >=48):", np.round(e1.sigma, 2), " pre-2015:", np.round(e1_old.sigma, 2))
    print("key multipliers (pooled view, bucket 1) |k|=0..14:", np.round(e1.multipliers[1, :15], 2))
    print("pre-2015 multipliers bucket 1 |k|=0..14:      ", np.round(e1_old.multipliers[1, :15], 2))
    for k in (3, 7, 10, 14, 6, 4, 1):
        print(f"fav margin == {k:2d}: E1 {push_check(e1, test, k)} | Normal {push_check(normal, test, k)} | pre-2015 E1 {push_check(e1_old, test, k)}")

    b_e1, b_n, b_old = rung_brier(e1, test), rung_brier(normal, test), rung_brier(e1_old, test)
    d, lo, hi = paired(b_e1, b_n)
    print(f"alt-rung Brier (15 rungs, d=-7..+7): E1 {b_e1.mean():.5f}  Normal {b_n.mean():.5f}  diff {d:+.5f} [{lo:+.5f}, {hi:+.5f}]")
    d2, lo2, hi2 = paired(b_old, b_e1)
    print(f"  era check: pre-2015 fit minus 2015-21 fit {d2:+.5f} [{lo2:+.5f}, {hi2:+.5f}]")
    ll_e1, ll_n = exact_logloss(e1, test), exact_logloss(normal, test)
    d3, lo3, hi3 = paired(ll_e1, ll_n)
    print(f"exact-margin log loss: E1 {ll_e1.mean():.4f}  Normal {ll_n.mean():.4f}  diff {d3:+.4f} [{lo3:+.4f}, {hi3:+.4f}]")
    # Calibration per rung offset: mean predicted vs realised cover rate
    mu, tot, fm = test["abs_spread"].to_numpy(), test["total_line"].to_numpy(), test["fav_margin"].to_numpy()
    print("rung calibration (offset: realised | E1 | Normal):")
    for dd in RUNG_OFFSETS:
        thr = mu + dd
        print(f"  {dd:+d}: {(fm > thr).mean():.3f} | {e1.prob_greater(mu, tot, thr).mean():.3f} | {normal.prob_greater(mu, tot, thr).mean():.3f}")


if __name__ == "__main__":
    main()
