"""Multi-strategy portfolio allocation & correlation analytics engine.

Combines 2..10 strategy equity curves (from backtests or paper accounts), aligns common
trading sessions, computes pairwise return correlations & annualized covariance, and
produces four deterministic allocation schemes powered by `portfolio_optimize`:
  1. `equal_weight` (1/N baseline)
  2. `inverse_vol` (inverse annualized volatility)
  3. `risk_parity` (equal risk contribution via `risk_budget_weights`)
  4. `min_variance` (capped minimum variance via `mean_variance_weights`)

Zero external numeric dependencies; strictly reproducible and free of look-ahead bias.
"""
from __future__ import annotations

import math

import portfolio_optimize

ANNUAL_DAYS = 252.0


def _curve_to_returns(curve: list[dict]) -> dict[str, float]:
    """Convert [{date, equity}] curve into daily simple return map {date: ret}."""
    pts: list[tuple[str, float]] = []
    for p in curve or []:
        dt = str(p.get("date") or p.get("trade_date") or "")[:10]
        eq = p.get("equity")
        if eq is None:
            eq = p.get("nav")
        if not dt or eq is None:
            continue
        val = float(eq)
        if math.isfinite(val) and val > 0:
            pts.append((dt, val))
    pts.sort(key=lambda x: x[0])
    out: dict[str, float] = {}
    for i in range(1, len(pts)):
        prev_eq = pts[i - 1][1]
        cur_dt, cur_eq = pts[i]
        if prev_eq > 0:
            out[cur_dt] = cur_eq / prev_eq - 1.0
    return out


def _perf_stats(daily_rets: list[float]) -> dict:
    n = len(daily_rets)
    if n == 0:
        return dict(
            total_return_pct=0.0,
            annual_return_pct=0.0,
            annual_vol_pct=0.0,
            max_drawdown_pct=0.0,
            sharpe=0.0,
        )
    nav = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in daily_rets:
        nav *= (1.0 + r)
        if nav > peak:
            peak = nav
        dd = (peak - nav) / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    mean_r = sum(daily_rets) / n
    var_r = sum((r - mean_r) ** 2 for r in daily_rets) / max(n - 1, 1)
    sd_r = math.sqrt(max(0.0, var_r))
    ann_vol = sd_r * math.sqrt(ANNUAL_DAYS)
    ann_ret = (nav ** (ANNUAL_DAYS / n) - 1.0) if nav > 0 else -1.0
    sharpe = (mean_r / sd_r * math.sqrt(ANNUAL_DAYS)) if sd_r > 1e-12 else 0.0
    return dict(
        total_return_pct=round((nav - 1.0) * 100.0, 2),
        annual_return_pct=round(ann_ret * 100.0, 2),
        annual_vol_pct=round(ann_vol * 100.0, 2),
        max_drawdown_pct=round(max_dd * 100.0, 2),
        sharpe=round(sharpe, 3),
    )


def _blend_equity_curve(dates: list[str], ret_matrix: list[list[float]], weights: list[float], initial_capital: float) -> tuple[list[float], list[dict]]:
    nav = float(initial_capital)
    port_rets: list[float] = []
    curve: list[dict] = []
    k = len(weights)
    for t, dt in enumerate(dates):
        r_p = sum(weights[i] * ret_matrix[i][t] for i in range(k))
        port_rets.append(r_p)
        nav *= (1.0 + r_p)
        curve.append(dict(date=dt, equity=round(nav, 2)))
    return port_rets, curve


def allocate_strategy_portfolio(
    series: list[dict],
    *,
    max_weight: float = 0.65,
    initial_capital: float = 1_000_000.0,
) -> dict:
    """Compute correlation matrix and 4 portfolio allocations across multiple strategy equity curves."""
    if not isinstance(series, list) or len(series) < 2:
        raise ValueError("AT_LEAST_TWO_STRATEGIES_REQUIRED")
    if len(series) > 10:
        raise ValueError("TOO_MANY_STRATEGIES")

    cleaned: list[tuple[str, str, dict[str, float]]] = []
    for idx, item in enumerate(series):
        sid = str(item.get("id") or f"strategy_{idx + 1}")
        sname = str(item.get("name") or sid)
        rmap = _curve_to_returns(item.get("equity_curve") or [])
        if not rmap:
            raise ValueError(f"EMPTY_EQUITY_CURVE:{sid}")
        cleaned.append((sid, sname, rmap))

    common_dates = sorted(set.intersection(*(set(rmap.keys()) for _, _, rmap in cleaned)))
    if len(common_dates) < 10:
        raise ValueError("INSUFFICIENT_COMMON_SESSIONS")

    k = len(cleaned)
    n = len(common_dates)
    eff_cap = max(float(max_weight), 1.0 / k + 1e-6)
    eff_cap = min(1.0, eff_cap)

    ret_matrix: list[list[float]] = [
        [rmap[d] for d in common_dates]
        for _, _, rmap in cleaned
    ]
    means = [sum(row) / n for row in ret_matrix]

    # Sample annualized covariance and pairwise correlation matrices
    cov: list[list[float]] = [[0.0] * k for _ in range(k)]
    corr: list[list[float]] = [[0.0] * k for _ in range(k)]
    stds: list[float] = []
    for i in range(k):
        v = sum((ret_matrix[i][t] - means[i]) ** 2 for t in range(n)) / max(n - 1, 1)
        stds.append(math.sqrt(max(v, 0.0)))

    for i in range(k):
        for j in range(k):
            c_ij = sum(
                (ret_matrix[i][t] - means[i]) * (ret_matrix[j][t] - means[j])
                for t in range(n)
            ) / max(n - 1, 1)
            ann_c = c_ij * ANNUAL_DAYS
            if i == j:
                ann_c = max(ann_c, 1e-8)
            cov[i][j] = ann_c
            denom = stds[i] * stds[j]
            corr[i][j] = round((c_ij / denom) if denom > 1e-12 else (1.0 if i == j else 0.0), 4)

    strategies_summary = []
    for i, (sid, sname, _) in enumerate(cleaned):
        strategies_summary.append(dict(
            id=sid,
            name=sname,
            **_perf_stats(ret_matrix[i]),
        ))

    # 1. Equal weight
    w_eq = [1.0 / k] * k

    # 2. Inverse volatility
    ann_vols = [math.sqrt(cov[i][i]) for i in range(k)]
    inv_v = [1.0 / max(v, 1e-6) for v in ann_vols]
    sum_inv = sum(inv_v)
    w_iv = [x / sum_inv for x in inv_v]

    # 3. Risk parity
    w_rp = portfolio_optimize.risk_budget_weights(cov)

    # 4. Capped minimum variance
    w_mv = portfolio_optimize.mean_variance_weights(cov, mu=None, risk_aversion=1.0, max_weight=eff_cap)

    schemes_raw = [
        ("equal_weight", "等权配置 (1/N)", w_eq),
        ("inverse_vol", "逆波动率配权", w_iv),
        ("risk_parity", "风险平价 (ERC)", w_rp),
        ("min_variance", f"最小方差 (上限 {eff_cap * 100:.0f}%)", w_mv),
    ]

    eq_mdd = None
    allocations: dict[str, dict] = {}
    for key, label, weights in schemes_raw:
        port_rets, curve = _blend_equity_curve(common_dates, ret_matrix, weights, initial_capital)
        stats = _perf_stats(port_rets)
        rc = portfolio_optimize.risk_contributions(weights, cov)
        port_vol = portfolio_optimize.portfolio_volatility(weights, cov)
        weighted_vol = sum(weights[i] * ann_vols[i] for i in range(k))
        div_ratio = round(weighted_vol / port_vol, 3) if port_vol > 1e-12 else 1.0
        if key == "equal_weight":
            eq_mdd = stats["max_drawdown_pct"]
        allocations[key] = dict(
            scheme=key,
            label=label,
            weights={cleaned[i][0]: round(weights[i], 4) for i in range(k)},
            risk_contributions={cleaned[i][0]: round(rc[i], 4) for i in range(k)},
            diversification_ratio=div_ratio,
            mdd_reduction_vs_equal_pp=round((eq_mdd - stats["max_drawdown_pct"]), 2) if eq_mdd is not None else 0.0,
            metrics=stats,
            equity_curve=curve,
        )

    # Recommend the scheme with highest Sharpe among risk-managed methods
    best_scheme = max(
        ("risk_parity", "min_variance", "inverse_vol", "equal_weight"),
        key=lambda k_name: (allocations[k_name]["metrics"]["sharpe"], -allocations[k_name]["metrics"]["max_drawdown_pct"]),
    )

    return dict(
        start_date=common_dates[0],
        end_date=common_dates[-1],
        common_sessions=n,
        max_weight=round(eff_cap, 4),
        recommended_scheme=best_scheme,
        strategies=strategies_summary,
        correlation_matrix=dict(
            ids=[sid for sid, _, _ in cleaned],
            names=[sname for _, sname, _ in cleaned],
            values=corr,
        ),
        allocations=allocations,
    )
