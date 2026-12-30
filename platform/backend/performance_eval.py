"""Public performance formulas for frozen prediction-backtest reports.

Frequency is one exchange session. Annualization uses 252 sessions. Sample
standard deviation uses ddof=1. Nulls carry an explicit reason; missing
benchmark sessions are never replaced with zeros.
"""
import math
import statistics

import backtest_metrics
import benchmark_library

SCHEMA = dict(
    version=1,
    frequency="exchange_session",
    annual_sessions=252,
    risk_free_annual=0,
    std="sample_ddof_1",
    excess_return="strategy_total_return - benchmark_total_return over the aligned window",
    tracking_error="stdev(strategy_session_return - benchmark_session_return, ddof=1) * sqrt(252)",
    information_ratio="mean(active_session_return) / stdev(active_session_return, ddof=1) * sqrt(252)",
    max_drawdown_recovery="sessions from the max-drawdown trough until equity first recovers the prior peak; unrecovered stays null",
    turnover="gross filled notional / previous session equity; mean and sum as in backtest_metrics v1",
    cost_share="total_fees / gross_filled_notional; null if no fills",
    missing="benchmark gaps stay null; zeros are not substituted",
)


def _value(number=None, reason=None, unit="ratio"):
    return backtest_metrics.value(number, reason, unit)


def _finite_price(bar, key):
    if not bar:
        return None
    try:
        number = float(bar.get(key))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def strategy_returns(equity, initial_cash):
    if not equity or initial_cash is None or not math.isfinite(initial_cash) or initial_cash <= 0:
        return None, "MISSING_EQUITY"
    previous = float(initial_cash)
    returns = []
    for row in equity:
        current = float(row["equity"])
        if not math.isfinite(current) or previous <= 0:
            return None, "NON_POSITIVE_EQUITY"
        returns.append(current / previous - 1)
        previous = current
    return returns, None


def max_drawdown_recovery(equity, initial_cash):
    if not equity:
        return _value(reason="MISSING_EQUITY", unit="sessions")
    peak = float(initial_cash)
    max_dd = 0.0
    trough_idx = None
    peak_at_trough = peak
    for idx, row in enumerate(equity):
        current = float(row["equity"])
        peak = max(peak, current)
        drawdown = 1 - current / peak if peak > 0 else 0.0
        if drawdown > max_dd:
            max_dd = drawdown
            trough_idx = idx
            peak_at_trough = peak
    if trough_idx is None or max_dd == 0:
        return _value(0, unit="sessions")
    for later in range(trough_idx + 1, len(equity)):
        if float(equity[later]["equity"]) >= peak_at_trough:
            return _value(later - trough_idx, unit="sessions")
    return _value(reason="DRAWDOWN_NOT_RECOVERED", unit="sessions")


def cost_share(orders):
    fees = sum(float(order.get("fee") or 0) for order in orders or [])
    notional = sum(abs(float(order.get("shares") or 0) * float(order.get("price") or 0))
                   for order in orders or [] if float(order.get("shares") or 0) > 0)
    if notional <= 0:
        return _value(reason="NO_FILLED_NOTIONAL")
    return _value(fees / notional)


def relative_block(strategy_rets, benchmark):
    if strategy_rets is None:
        return dict(excess_return=_value(reason="MISSING_EQUITY"),
                    tracking_error=_value(reason="MISSING_EQUITY"),
                    information_ratio=_value(reason="MISSING_EQUITY", unit="multiple"),
                    benchmark_total_return=_value(reason="MISSING_EQUITY"))
    if not benchmark or not benchmark.get("complete"):
        reason = (benchmark or {}).get("reason") or "BENCHMARK_UNAVAILABLE"
        return dict(excess_return=_value(reason=reason),
                    tracking_error=_value(reason=reason),
                    information_ratio=_value(reason=reason, unit="multiple"),
                    benchmark_total_return=_value(reason=reason))
    bench_rets = [point["session_return"] for point in benchmark["points"]]
    if len(bench_rets) != len(strategy_rets) or any(item is None for item in bench_rets):
        return dict(excess_return=_value(reason="BENCHMARK_SESSION_MISSING"),
                    tracking_error=_value(reason="BENCHMARK_SESSION_MISSING"),
                    information_ratio=_value(reason="BENCHMARK_SESSION_MISSING", unit="multiple"),
                    benchmark_total_return=_value(reason="BENCHMARK_SESSION_MISSING"))
    active = [s - b for s, b in zip(strategy_rets, bench_rets)]
    strategy_total = 1.0
    for item in strategy_rets:
        strategy_total *= 1 + item
    strategy_total -= 1
    excess = strategy_total - float(benchmark["total_return"])
    if len(active) < 2:
        return dict(excess_return=_value(excess),
                    tracking_error=_value(reason="INSUFFICIENT_OBSERVATIONS"),
                    information_ratio=_value(reason="INSUFFICIENT_OBSERVATIONS", unit="multiple"),
                    benchmark_total_return=_value(benchmark["total_return"]))
    std = statistics.stdev(active)
    te = std * math.sqrt(252)
    if std == 0:
        ir = _value(reason="ZERO_TRACKING_ERROR", unit="multiple")
    else:
        ir = _value(statistics.mean(active) / std * math.sqrt(252), unit="multiple")
    return dict(excess_return=_value(excess), tracking_error=_value(te),
                information_ratio=ir, benchmark_total_return=_value(benchmark["total_return"]))


def evaluate(equity, orders, initial_cash=100000.0, source_bars=None, expected_names=None):
    sessions = [str(row["date"])[:10] for row in equity or []]
    bundle = benchmark_library.attach_all(sessions, source_bars or [], expected_names)
    base = backtest_metrics.compute(equity or [], orders or [], initial_cash,
                                    benchmark="equal_weight_universe_close_to_close")
    strategy_rets, reason = strategy_returns(equity, initial_cash)
    values = dict(base["values"])
    values["max_drawdown_recovery_sessions"] = max_drawdown_recovery(equity, initial_cash)
    values["cost_share"] = cost_share(orders)
    by_benchmark = {}
    for series in bundle["series"]:
        block = relative_block(strategy_rets if reason is None else None, series)
        by_benchmark[series["code"]] = dict(
            name=series["name"], return_basis=series["return_basis"],
            complete=series["complete"], missing=series["missing"],
            alignment=series["alignment"], **block)
        if series["code"] == "equal_weight_universe_close_to_close":
            values["relative_return"] = block["excess_return"]
            values["excess_return"] = block["excess_return"]
            values["tracking_error"] = block["tracking_error"]
            values["information_ratio"] = block["information_ratio"]
    if reason:
        for key in ("excess_return", "tracking_error", "information_ratio"):
            values[key] = _value(reason=reason, unit="multiple" if key == "information_ratio" else "ratio")
    return dict(schema=SCHEMA, observations=len(sessions), values=values,
                curve=base["curve"], initial_point=base.get("initial_point"),
                benchmarks=bundle, by_benchmark=by_benchmark,
                primary_benchmark="equal_weight_universe_close_to_close")


def attach(report, predictions=None, initial_cash=100000.0):
    """Attach multi-benchmark evaluation and robustness trials to a frozen report."""
    import robustness_eval
    equity = report.get("equity") or []
    orders = report.get("orders") or []
    source_bars = report.get("source_bars") or []
    names = sorted({bar.get("instrument") or bar.get("instrument_id") for bar in source_bars
                    if bar.get("instrument") or bar.get("instrument_id")})
    report["evaluation"] = evaluate(equity, orders, initial_cash, source_bars, names)
    report["robustness"] = robustness_eval.evaluate(
        equity, orders, source_bars, predictions=predictions, initial_cash=initial_cash)
    return report


def independent_recompute(equity, orders, initial_cash, closes, sessions):
    """Rebuild excess / TE / IR from raw closes without calling evaluate()."""
    strategy_rets, reason = strategy_returns(equity, initial_cash)
    if reason:
        return dict(reason=reason)
    calendar = sorted(closes)
    bench = []
    for day in sessions:
        if day not in calendar:
            return dict(reason="BENCHMARK_SESSION_MISSING")
        idx = calendar.index(day)
        if idx == 0:
            return dict(reason="BENCHMARK_SESSION_MISSING")
        prev = calendar[idx - 1]
        bench.append(closes[day] / closes[prev] - 1)
    active = [s - b for s, b in zip(strategy_rets, bench)]
    strategy_total = 1.0
    for item in strategy_rets:
        strategy_total *= 1 + item
    strategy_total -= 1
    first_prev = calendar[calendar.index(sessions[0]) - 1]
    bench_total = closes[sessions[-1]] / closes[first_prev] - 1
    std = statistics.stdev(active) if len(active) >= 2 else None
    return dict(
        excess_return=strategy_total - bench_total,
        tracking_error=None if std is None else std * math.sqrt(252),
        information_ratio=None if not std else statistics.mean(active) / std * math.sqrt(252),
        cost_share=cost_share(orders)["value"],
        recovery=max_drawdown_recovery(equity, initial_cash)["value"],
        benchmark_total_return=bench_total,
        strategy_total_return=strategy_total,
    )
