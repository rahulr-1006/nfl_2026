"""Key-number margin distribution (backlog card E1).

`src/backtest/middling.py` prices windows with a continuous Normal(mu, sigma)
margin -- Stern (1991). NFL margins are integers that pile up on 3 and 7 (and
10, 14, 6, 4...), so a Normal misprices every window, push and alt rung that
touches a key number. This module keeps Stern's location/scale and corrects only
the *shape*:

    P(margin = k | spread s, total T)  propto  Normal_disc(k; s, sigma_T) * m_T(|k|)

- `Normal_disc` is the Normal mass on [k - 0.5, k + 0.5): Stern with a
  continuity correction, so `m == 1` everywhere reproduces the baseline exactly
  (that is the baseline used in the E1 comparison, so the two differ only in m).
- `m_T(j)` is a per-|margin| key multiplier for total bucket T. Symmetric in the
  sign of the margin: a 3-point win and a 3-point loss are both field-goal
  margins. Asymmetry about the spread is carried by the Normal location.
- Multipliers are fit by iterative proportional scaling (observed / expected
  counts per |k|), each total bucket shrunk toward the pooled ratio with a
  pseudo-count, so a thin bucket borrows from the others instead of chasing noise.

Everything is in the margin of whichever team `mu` refers to: pass the home
`spread_line` (nflverse convention: home expected margin) for home margins, or
`abs(spread_line)` for favourite margins. Live pricing is NOT switched to this
model here; that is a separate decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.stats import norm

MAX_MARGIN = 70  # support is [-MAX_MARGIN, MAX_MARGIN]; mass beyond is negligible
KEY_RANGE = 30  # |k| <= KEY_RANGE gets its own multiplier; beyond it m = 1
# Closing-total buckets: "< 41", "41-47.5", ">= 48". Shared with A3/E2 so every
# card stratifies totals the same way.
TOTAL_EDGES = (41.0, 48.0)
SUPPORT = np.arange(-MAX_MARGIN, MAX_MARGIN + 1)


def total_bucket(total: np.ndarray | float) -> np.ndarray:
    """0 for totals < 41, 1 for 41-47.5, 2 for >= 48."""
    return np.searchsorted(np.asarray(TOTAL_EDGES), np.asarray(total, dtype=float), side="right")


def _normal_disc(mu: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    """(n_games, len(SUPPORT)) matrix of Normal mass on each integer, renormalised."""
    mu = np.asarray(mu, dtype=float)[:, None]
    sigma = np.asarray(sigma, dtype=float)[:, None]
    upper = norm.cdf((SUPPORT[None, :] + 0.5 - mu) / sigma)
    lower = norm.cdf((SUPPORT[None, :] - 0.5 - mu) / sigma)
    mass = upper - lower
    return mass / mass.sum(axis=1, keepdims=True)


@dataclass
class MarginModel:
    """Fitted (or baseline) margin model. `multipliers[b, j]` is m for total
    bucket b and |margin| j (j = 0..KEY_RANGE)."""

    sigma: np.ndarray  # one sigma per total bucket
    multipliers: np.ndarray = field(default_factory=lambda: np.ones((len(TOTAL_EDGES) + 1, KEY_RANGE + 1)))

    @property
    def is_normal(self) -> bool:
        return bool(np.allclose(self.multipliers, 1.0))

    def as_normal(self) -> MarginModel:
        """The Stern baseline with this model's own sigmas: same location and
        scale, no key-number shape."""
        return MarginModel(sigma=self.sigma.copy())

    def pmf(self, mu: np.ndarray | float, total: np.ndarray | float) -> np.ndarray:
        """(n, len(SUPPORT)) PMF of the margin for each (mu, total) pair."""
        mu = np.atleast_1d(np.asarray(mu, dtype=float))
        total = np.broadcast_to(np.atleast_1d(np.asarray(total, dtype=float)), mu.shape)
        bucket = total_bucket(total)
        base = _normal_disc(mu, self.sigma[bucket])
        abs_k = np.minimum(np.abs(SUPPORT), KEY_RANGE + 1)
        m = np.concatenate([self.multipliers, np.ones((self.multipliers.shape[0], 1))], axis=1)
        weighted = base * m[bucket][:, abs_k]
        return weighted / weighted.sum(axis=1, keepdims=True)

    def prob_greater(self, mu, total, threshold) -> np.ndarray:
        """P(margin > threshold). A half-point threshold can't push; for an
        integer threshold the push mass (margin == threshold) is excluded."""
        p = self.pmf(mu, total)
        thr = np.broadcast_to(np.atleast_1d(np.asarray(threshold, dtype=float)), (p.shape[0],))
        return (p * (SUPPORT[None, :] > thr[:, None])).sum(axis=1)

    def prob_equal(self, mu, total, k) -> np.ndarray:
        p = self.pmf(mu, total)
        kk = np.broadcast_to(np.atleast_1d(np.asarray(k, dtype=float)), (p.shape[0],))
        return (p * (SUPPORT[None, :] == kk[:, None])).sum(axis=1)


def fit_sigma(mu: np.ndarray, total: np.ndarray, margin: np.ndarray) -> np.ndarray:
    """Residual std of margin around the spread, per total bucket (Stern's sigma).
    A bucket with < 30 games falls back to the pooled std."""
    resid = np.asarray(margin, float) - np.asarray(mu, float)
    bucket = total_bucket(total)
    pooled = float(np.std(resid, ddof=1))
    return np.array([
        float(np.std(resid[bucket == b], ddof=1)) if (bucket == b).sum() >= 30 else pooled
        for b in range(len(TOTAL_EDGES) + 1)
    ])


def fit_margin_model(
    mu: np.ndarray, total: np.ndarray, margin: np.ndarray, prior_strength: float = 50.0, n_iter: int = 25
) -> MarginModel:
    """Fit sigma per total bucket, then key multipliers by iterative scaling.

    Each pass compares observed counts of |margin| == j with the counts the
    current model expects, per bucket. The bucket ratio is shrunk toward the
    pooled ratio: (O_bj + a * R_j) / (E_bj + a), where `a = prior_strength` is a
    pseudo-count in expected-game units. Large `a` -> one shared shape; a = 0 ->
    every bucket on its own. Margins beyond KEY_RANGE keep m = 1.
    """
    mu = np.asarray(mu, float)
    total = np.asarray(total, float)
    margin = np.asarray(margin, float).round().astype(int)
    if not (len(mu) == len(total) == len(margin)):
        raise ValueError("mu, total and margin must be the same length")
    model = MarginModel(sigma=fit_sigma(mu, total, margin))
    bucket = total_bucket(total)
    n_b = model.multipliers.shape[0]
    abs_m = np.abs(margin)
    in_range = abs_m <= KEY_RANGE
    observed = np.zeros((n_b, KEY_RANGE + 1))
    np.add.at(observed, (bucket[in_range], abs_m[in_range]), 1.0)

    fold = np.zeros((len(SUPPORT), KEY_RANGE + 1))  # maps signed support -> |k| column
    for i, k in enumerate(SUPPORT):
        if abs(k) <= KEY_RANGE:
            fold[i, abs(k)] = 1.0

    for _ in range(n_iter):
        p = model.pmf(mu, total)
        per_game_abs = p @ fold  # (n, KEY_RANGE+1)
        expected = np.zeros((n_b, KEY_RANGE + 1))
        np.add.at(expected, bucket, per_game_abs)
        pooled = observed.sum(axis=0) / np.maximum(expected.sum(axis=0), 1e-12)
        ratio = (observed + prior_strength * pooled) / (expected + prior_strength)
        model.multipliers = model.multipliers * ratio
    return model
