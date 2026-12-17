"""Pure portfolio optimizers (GAP-21): risk contributions, risk budgeting / risk parity, capped mean-variance.

Inputs are plain Python lists: `cov` is a k x k covariance matrix of returns in one consistent unit.
No I/O and no randomness, so results are reproducible. Outputs are suggested weights, not orders.
"""
import math


def _matvec(matrix, vector):
    return [sum(row[j] * vector[j] for j in range(len(vector))) for row in matrix]


def _check_cov(cov):
    k = len(cov)
    if any(len(row) != k for row in cov):
        raise ValueError("COVARIANCE_NOT_SQUARE")
    if any(cov[i][i] <= 0 for i in range(k)):
        raise ValueError("COVARIANCE_NOT_POSITIVE")
    return k


def portfolio_volatility(weights, cov):
    sigma_w = _matvec(cov, weights)
    return math.sqrt(max(0.0, sum(w * s for w, s in zip(weights, sigma_w))))


def risk_contributions(weights, cov):
    """Fractional risk contribution per asset; sums to 1 when portfolio variance is positive."""
    sigma_w = _matvec(cov, weights)
    total = sum(w * s for w, s in zip(weights, sigma_w))
    if total <= 1e-18:
        return [0.0 for _ in weights]
    return [w * s / total for w, s in zip(weights, sigma_w)]


def risk_budget_weights(cov, budgets=None, iterations=2000, tolerance=1e-12):
    """Long-only weights whose risk contributions are proportional to `budgets` (default: equal = risk parity).

    Minimizes 0.5 y'Sy - sum(b_i ln y_i) by exact cyclic coordinate updates (each step solves a quadratic
    in y_i), then returns w = y / sum(y). At the optimum y_i (Sy)_i = b_i, so the risk contributions equal b.
    """
    k = _check_cov(cov)
    if k == 0:
        return []
    if k == 1:
        return [1.0]
    if budgets is None:
        b = [1.0 / k] * k
    else:
        if len(budgets) != k or any(float(x) <= 0 for x in budgets):
            raise ValueError("BUDGET_INVALID")
        total_b = float(sum(budgets))
        b = [float(x) / total_b for x in budgets]
    y = [1.0 / math.sqrt(k)] * k
    for _ in range(iterations):
        largest_change = 0.0
        for i in range(k):
            c = sum(cov[i][j] * y[j] for j in range(k) if j != i)
            a = cov[i][i]
            updated = (-c + math.sqrt(c * c + 4.0 * a * b[i])) / (2.0 * a)
            largest_change = max(largest_change, abs(updated - y[i]) / max(y[i], 1e-18))
            y[i] = updated
        if largest_change < tolerance:
            break
    total = sum(y)
    return [v / total for v in y]


def project_capped_simplex(values, cap):
    """Euclidean projection onto {w : 0 <= w_i <= cap, sum(w) = 1} by bisection on the shift tau."""
    k = len(values)
    if k == 0:
        return []
    if cap * k < 1 - 1e-12:
        raise ValueError("CAP_TOO_TIGHT")

    def total(tau):
        return sum(min(cap, max(0.0, x - tau)) for x in values)

    low = min(values) - cap - 1.0
    high = max(values) + 1.0
    for _ in range(200):
        mid = (low + high) / 2.0
        if total(mid) > 1.0:
            low = mid
        else:
            high = mid
    tau = (low + high) / 2.0
    return [min(cap, max(0.0, x - tau)) for x in values]


def mean_variance_weights(cov, mu=None, risk_aversion=1.0, max_weight=1.0, iterations=20000, tolerance=1e-12):
    """Maximize mu'w - (risk_aversion/2) w'Sw over long-only weights summing to 1 with w_i <= max_weight.

    Projected gradient ascent with step 1/(risk_aversion * trace(S)), which bounds the Lipschitz constant
    because the largest eigenvalue is at most the trace. mu=None gives the global minimum-variance portfolio.
    """
    k = _check_cov(cov)
    if k == 0:
        return []
    gamma = float(risk_aversion)
    if gamma <= 0:
        raise ValueError("RISK_AVERSION_INVALID")
    if max_weight <= 0 or max_weight > 1:
        raise ValueError("MAX_WEIGHT_INVALID")
    expected = [0.0] * k if mu is None else [float(x) for x in mu]
    if len(expected) != k:
        raise ValueError("EXPECTED_RETURN_LENGTH_INVALID")
    trace = sum(cov[i][i] for i in range(k))
    step = 1.0 / (gamma * trace)
    w = project_capped_simplex([1.0 / k] * k, max_weight)
    for _ in range(iterations):
        sw = _matvec(cov, w)
        candidate = project_capped_simplex(
            [w[i] + step * (expected[i] - gamma * sw[i]) for i in range(k)], max_weight)
        change = max(abs(candidate[i] - w[i]) for i in range(k))
        w = candidate
        if change < tolerance:
            break
    return w
