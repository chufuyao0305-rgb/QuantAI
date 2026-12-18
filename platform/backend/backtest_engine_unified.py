"""Unified backtest schema & metrics adapter across baseline / qlib / pit / prediction engines.

Ensures every backtest engine emits a consistent, auditable `unified_summary`
contract (metrics from `backtest_metrics.compute`, normalized A-share rule metadata
from `cn_market_rules`, and explicit engine provenance) while keeping existing
engine-specific response fields 100% backwards-compatible.
"""
from __future__ import annotations

from typing import Any

import backtest_metrics
import cn_market_rules as cn

UNIFIED_SCHEMA_VERSION = 2


def compute_unified_metrics(
    equity: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    initial_cash: float,
    *,
    benchmark: str = "synthetic_zero_return_series",
    currency: str = "CNY",
) -> dict[str, Any]:
    """Single source of truth for backtest performance metrics."""
    computed = backtest_metrics.compute(
        equity, orders, initial_cash, benchmark=benchmark, currency=currency
    )
    values = computed.get("values", {})
    return {
        "schema_version": UNIFIED_SCHEMA_VERSION,
        "benchmark": benchmark,
        "currency": currency,
        "observations": computed.get("observations", 0),
        "total_return": values.get("total_return", {}).get("value"),
        "annual_return": values.get("annual_return", {}).get("value"),
        "max_drawdown": values.get("max_drawdown", {}).get("value"),
        "volatility": values.get("volatility", {}).get("value"),
        "sharpe": values.get("sharpe", {}).get("value"),
        "turnover_mean": values.get("turnover_mean", {}).get("value"),
        "turnover_total": values.get("turnover_total", {}).get("value"),
        "total_fees": values.get("total_fees", {}).get("value"),
        "relative_return": values.get("relative_return", {}).get("value"),
        "orders_count": len(orders),
        "full_metrics": computed,
    }


def cn_execution_profile(
    *,
    real_a_share: bool,
    price_basis: str = "hfq",
    trade_unit: int = cn.DEFAULT_TRADE_UNIT,
    commission_rate: float = cn.DEFAULT_COMMISSION_RATE,
    min_commission: float = cn.DEFAULT_MIN_COMMISSION,
    slippage_bps: float = cn.DEFAULT_SLIPPAGE_BPS,
) -> dict[str, Any]:
    """Canonical execution rule descriptor attached to unified backtest payloads."""
    if real_a_share:
        return {
            "market": "CN_A",
            "t_plus_1": True,
            "price_limits": "board_specific",
            "stamp_duty": "historical_cn_schedule",
            "trade_unit": trade_unit,
            "commission_rate": commission_rate,
            "min_commission": min_commission,
            "slippage_bps": slippage_bps,
            "price_basis": price_basis,
            "suspension_valuation": "mark_to_last_close",
        }
    return {
        "market": "SYNTHETIC",
        "t_plus_1": False,
        "price_limits": "none",
        "stamp_duty": "none",
        "trade_unit": 1,
        "commission_rate": 0.0005,
        "min_commission": 0.0,
        "slippage_bps": 0.0,
        "price_basis": "raw",
        "suspension_valuation": "mark_to_last_close",
    }


def enrich_backtest_result(
    payload: dict[str, Any],
    *,
    engine_name: str,
    initial_cash: float = 100000.0,
    benchmark: str | None = None,
) -> dict[str, Any]:
    """Attach `unified_summary` to any backtest result without breaking legacy keys."""
    equity = payload.get("equity") or []
    orders = payload.get("orders") or []
    is_real = not bool(payload.get("synthetic", False))
    bench = benchmark or ("000300.SH" if is_real else "synthetic_zero_return_series")
    unified_metrics = compute_unified_metrics(
        equity, orders, initial_cash, benchmark=bench
    )
    execution = payload.get("execution") or {}
    profile = cn_execution_profile(
        real_a_share=is_real,
        price_basis=str(execution.get("price_basis") or ("hfq" if is_real else "raw")),
        trade_unit=int(execution.get("trade_unit") or (cn.DEFAULT_TRADE_UNIT if is_real else 1)),
    )
    out = dict(payload)
    out["unified_summary"] = {
        "schema_version": UNIFIED_SCHEMA_VERSION,
        "engine": engine_name,
        "real_a_share": is_real,
        "execution_profile": profile,
        "metrics": {k: v for k, v in unified_metrics.items() if k != "full_metrics"},
    }
    if "backtest_metrics" not in out:
        out["backtest_metrics"] = unified_metrics["full_metrics"]
    return out
