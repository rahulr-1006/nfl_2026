import numpy as np
import pytest
from scipy.stats import norm

from src.model.margin_dist import SUPPORT, MarginModel, fit_margin_model, total_bucket


def _normal_model(sigma=13.5):
    return MarginModel(sigma=np.array([sigma, sigma, sigma]))


def test_total_bucket_edges():
    assert total_bucket([40.5, 41.0, 47.5, 48.0]).tolist() == [0, 1, 1, 2]


def test_pmf_sums_to_one_and_unit_multipliers_match_discretised_normal():
    m = _normal_model()
    p = m.pmf([3.0, -7.5], [44.0, 50.0])
    assert np.allclose(p.sum(axis=1), 1.0)
    # P(margin > 3.5) on a half-point line equals the continuous Normal tail
    assert m.prob_greater(3.0, 44.0, 3.5)[0] == pytest.approx(1 - norm.cdf(0.5 / 13.5), abs=1e-6)


def test_integer_threshold_excludes_push_mass():
    m = _normal_model()
    greater = m.prob_greater(3.0, 44.0, 3)[0]
    push = m.prob_equal(3.0, 44.0, 3)[0]
    less = 1 - m.prob_greater(3.0, 44.0, 2)[0]
    assert greater + push + less == pytest.approx(1.0)


def test_fit_recovers_planted_key_number_spike():
    rng = np.random.default_rng(0)
    n = 20000
    mu = rng.choice([-6.5, -3.0, 1.0, 3.0, 7.0], n)
    total = rng.uniform(38, 52, n)
    truth = _normal_model()
    truth.multipliers[:, 3] = 3.0  # planted: margins of +/-3 three times as likely
    p = truth.pmf(mu, total)
    margin = np.array([rng.choice(SUPPORT, p=row) for row in p])
    fit = fit_margin_model(mu, total, margin)
    assert fit.sigma == pytest.approx(np.full(3, fit.sigma.mean()), rel=0.15)
    assert np.all(fit.multipliers[:, 3] > 2.0)
    assert np.all(np.abs(fit.multipliers[:, 10] - 1.0) < 0.35)
    # The fitted model matches the planted push rate at 3 far better than Normal
    planted = truth.prob_equal(3.0, 44.0, 3)[0]
    assert abs(fit.prob_equal(3.0, 44.0, 3)[0] - planted) < abs(fit.as_normal().prob_equal(3.0, 44.0, 3)[0] - planted)


def test_fit_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        fit_margin_model(np.zeros(3), np.zeros(2), np.zeros(3))
