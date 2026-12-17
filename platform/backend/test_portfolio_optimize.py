"""GAP-21: pure optimizer math (risk contributions, risk parity / budgets, capped mean-variance)."""
import math

import pytest

import portfolio_optimize as po

DIAG = [[0.01, 0.0], [0.0, 0.04]]
CORR = [
    [0.04, 0.012, 0.006],
    [0.012, 0.09, 0.018],
    [0.006, 0.018, 0.0225],
]


def test_risk_contributions_sum_to_one():
    rc = po.risk_contributions([0.5, 0.3, 0.2], CORR)
    assert abs(sum(rc) - 1.0) < 1e-12
    assert all(x > 0 for x in rc)


def test_risk_parity_on_diagonal_is_inverse_volatility():
    w = po.risk_budget_weights(DIAG)
    # Uncorrelated assets: equal risk needs w_i proportional to 1/sigma_i = (10, 5).
    assert w[0] == pytest.approx(2 / 3, rel=1e-6)
    assert w[1] == pytest.approx(1 / 3, rel=1e-6)
    assert sum(w) == pytest.approx(1.0)


def test_risk_parity_equalizes_risk_contributions_on_correlated_cov():
    w = po.risk_budget_weights(CORR)
    rc = po.risk_contributions(w, CORR)
    for x in rc:
        assert x == pytest.approx(1 / 3, abs=1e-6)


def test_custom_budgets_are_matched():
    budgets = [0.5, 0.3, 0.2]
    w = po.risk_budget_weights(CORR, budgets)
    rc = po.risk_contributions(w, CORR)
    for got, want in zip(rc, budgets):
        assert got == pytest.approx(want, abs=1e-6)


def test_budget_validation():
    with pytest.raises(ValueError, match="BUDGET_INVALID"):
        po.risk_budget_weights(CORR, [0.5, 0.5])
    with pytest.raises(ValueError, match="BUDGET_INVALID"):
        po.risk_budget_weights(CORR, [0.5, 0.0, 0.5])


def test_covariance_validation():
    with pytest.raises(ValueError, match="COVARIANCE_NOT_POSITIVE"):
        po.risk_budget_weights([[0.0, 0.0], [0.0, 0.01]])
    with pytest.raises(ValueError, match="COVARIANCE_NOT_SQUARE"):
        po.mean_variance_weights([[0.01, 0.0]])


def test_min_variance_matches_closed_form_for_uncorrelated_assets():
    w = po.mean_variance_weights(DIAG)
    # Minimum variance with no correlation: w_i proportional to 1/var_i = (100, 25) -> (0.8, 0.2).
    assert w[0] == pytest.approx(0.8, abs=1e-6)
    assert w[1] == pytest.approx(0.2, abs=1e-6)


def test_cap_is_respected_and_weights_sum_to_one():
    w = po.mean_variance_weights(DIAG, max_weight=0.5)
    assert w[0] == pytest.approx(0.5, abs=1e-6)
    assert w[1] == pytest.approx(0.5, abs=1e-6)
    assert sum(w) == pytest.approx(1.0)


def test_expected_return_tilts_toward_the_higher_return_asset():
    w_flat = po.mean_variance_weights(CORR, mu=[0.0, 0.0, 0.0], risk_aversion=1.0)
    w_tilt = po.mean_variance_weights(CORR, mu=[0.0, 0.2, 0.0], risk_aversion=1.0)
    assert w_tilt[1] > w_flat[1]
    assert all(0.0 <= x <= 1.0 for x in w_tilt)
    assert sum(w_tilt) == pytest.approx(1.0)


def test_projection_onto_capped_simplex():
    projected = po.project_capped_simplex([0.9, 0.5, -0.3, 0.1], 0.4)
    assert sum(projected) == pytest.approx(1.0, abs=1e-9)
    assert all(-1e-12 <= x <= 0.4 + 1e-12 for x in projected)
    assert po.project_capped_simplex([0.2, 0.3, 0.5], 1.0) == pytest.approx([0.2, 0.3, 0.5], abs=1e-9)


def test_cap_too_tight_is_rejected():
    with pytest.raises(ValueError, match="CAP_TOO_TIGHT"):
        po.mean_variance_weights(CORR, max_weight=0.3)


def test_volatility_matches_manual_calculation():
    w = [0.6, 0.4]
    expected = math.sqrt(0.36 * 0.01 + 0.16 * 0.04)
    assert po.portfolio_volatility(w, DIAG) == pytest.approx(expected)
