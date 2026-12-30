"""Unified A-share backtest matching kernel, ledger reconciliation, and metrics adapter.

Single source of truth for:
1. `CNBacktestKernel`: real China A-share execution matching kernel (FIFO T+1 lots,
   100-share board lots, board-specific limit-up/limit-down blocking, historical stamp
   duty, commission minimum, bounded slippage, and mark-to-last-close suspension handling),
   shared by `pit_backtest` (momentum / valuation) and `strategy_dsl` (dsl_rules).
2. `reconcile_ledger`: independent cash & mark-to-market replay check from raw fills.
3. `compute_unified_metrics` / `enrich_backtest_result`: consistent auditable summary
   contract across baseline / qlib / pit / pit_lake / prediction engines.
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
            "transfer_fee": "chinaclear_historical",
            "rule_version": cn.RULE_VERSION,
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


class CNBacktestKernel:
    """Shared China A-share execution matching kernel (FIFO T+1, 100-share lots, price limits, fees).

    Used by `pit_backtest` (momentum, valuation) and `strategy_dsl` (dsl_rules) so every
    A-share backtest strategy executes through one audited matching & accounting core.
    """

    def __init__(
        self,
        symbols: list[str],
        initial_cash: float,
        st_flags: dict[tuple[str, str], bool] | None = None,
    ) -> None:
        self.ordered_symbols = sorted(set(symbols))
        self.initial_cash = float(initial_cash)
        self.cash = float(initial_cash)
        self.st_flags = st_flags or {}
        # FIFO lots per symbol: (shares, bought_date, exec_price)
        self.lots: dict[str, list[tuple[int, str, float]]] = {s: [] for s in self.ordered_symbols}
        self.last_close: dict[str, float] = {}
        self.last_raw_close: dict[str, float] = {}
        self.orders: list[dict[str, Any]] = []
        self.blocked: list[dict[str, Any]] = []
        self.equity: list[dict[str, Any]] = []

    def held(self, symbol: str) -> int:
        return sum(q for q, _, _ in self.lots.get(symbol, ()))

    def sellable(self, symbol: str, day: str) -> int:
        return sum(q for q, bought_day, _ in self.lots.get(symbol, ()) if bought_day < day)

    def avg_cost(self, symbol: str) -> float | None:
        total_q = self.held(symbol)
        if total_q <= 0:
            return None
        return sum(q * p for q, _, p in self.lots[symbol]) / total_q

    def _consume_lots(self, symbol: str, count: int, day: str) -> None:
        remaining = count
        kept: list[tuple[int, str, float]] = []
        for qty, bought_day, cost in self.lots[symbol]:
            if remaining > 0 and bought_day < day:
                take = min(qty, remaining)
                remaining -= take
                if qty > take:
                    kept.append((qty - take, bought_day, cost))
            else:
                kept.append((qty, bought_day, cost))
        self.lots[symbol] = kept

    def try_sell(
        self,
        symbol: str,
        want_shares: int,
        bar: dict[str, Any],
        day: str,
        *,
        signal_at: str | None = None,
        record_t1_block: bool = False,
    ) -> int:
        if want_shares <= 0:
            return 0
        can_sell = min(want_shares, self.sellable(symbol, day))
        if can_sell <= 0:
            if record_t1_block:
                self.blocked.append(dict(
                    side="sell", instrument_id=symbol, date=day, shares=want_shares, reason="T_PLUS_1_BLOCKED",
                ))
            return 0
        limit = cn.price_limit_ratio(symbol, day, is_st=self.st_flags.get((symbol, day), False))
        reason = cn.limit_block_reason("sell", bar["raw_open"], self.last_raw_close.get(symbol), limit)
        if reason:
            self.blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=can_sell, reason=reason))
            return 0
        exec_price, commission, tax, total_fee = cn.fill_and_costs(
            "sell", bar["open"], can_sell, day, low=bar["low"], high=bar["high"], instrument=symbol,
        )
        breakdown = cn.fee_breakdown("sell", exec_price, can_sell, day, instrument=symbol)
        self.cash += exec_price * can_sell - total_fee
        self._consume_lots(symbol, can_sell, day)
        self.orders.append(dict(
            side="sell", instrument_id=symbol, date=day, price=exec_price,
            shares=can_sell, commission=commission, tax=tax, transfer_fee=breakdown["transfer_fee"],
            fee=total_fee, rule_version=cn.RULE_VERSION,
            signal_available_at=signal_at, executed_at=day + "T09:30:00+08:00",
        ))
        return can_sell

    def try_buy(
        self,
        symbol: str,
        bar: dict[str, Any],
        day: str,
        *,
        want_shares: int | None = None,
        budget_cap: float | None = None,
        signal_at: str | None = None,
        record_limit_shares: int = 0,
    ) -> int:
        limit = cn.price_limit_ratio(symbol, day, is_st=self.st_flags.get((symbol, day), False))
        reason = cn.limit_block_reason("buy", bar["raw_open"], self.last_raw_close.get(symbol), limit)
        if reason:
            self.blocked.append(dict(
                side="buy", instrument_id=symbol, date=day, shares=record_limit_shares, reason=reason,
            ))
            return 0
        cap = self.cash if budget_cap is None else min(self.cash, budget_cap)
        affordable = cn.max_affordable_lots(cap, bar["open"], day, high=bar["high"], instrument=symbol)
        shares = affordable if want_shares is None else min(want_shares, affordable)
        if shares <= 0:
            return 0
        exec_price, commission, tax, total_fee = cn.fill_and_costs(
            "buy", bar["open"], shares, day, low=bar["low"], high=bar["high"], instrument=symbol,
        )
        breakdown = cn.fee_breakdown("buy", exec_price, shares, day, instrument=symbol)
        if exec_price * shares + total_fee > self.cash + 1e-9:
            return 0
        self.cash -= exec_price * shares + total_fee
        self.lots.setdefault(symbol, []).append((shares, day, exec_price))
        self.orders.append(dict(
            side="buy", instrument_id=symbol, date=day, price=exec_price,
            shares=shares, commission=commission, tax=tax, transfer_fee=breakdown["transfer_fee"],
            fee=total_fee, rule_version=cn.RULE_VERSION,
            signal_available_at=signal_at, executed_at=day + "T09:30:00+08:00",
        ))
        return shares

    def rebalance_equal_weight(
        self,
        selected: list[str],
        today_bars: dict[str, dict[str, Any]],
        day: str,
        *,
        signal_at_by_symbol: dict[str, str] | None = None,
        default_signal_at: str | None = None,
        invest_ratio: float = 0.95,
        record_t1_block: bool = True,
    ) -> None:
        """Net-delta equal-weight rebalance: exit non-selected, trim overweight, top up underweight."""
        selected_set = set(selected)
        sig_map = signal_at_by_symbol or {}

        # 1. Exit holdings leaving selection
        for symbol in self.ordered_symbols:
            held = self.held(symbol)
            if held <= 0 or symbol not in today_bars or symbol in selected_set:
                continue
            self.try_sell(
                symbol, held, today_bars[symbol], day,
                signal_at=sig_map.get(symbol, default_signal_at),
                record_t1_block=record_t1_block,
            )

        if not selected:
            return

        # 2. Equal-weight target lots for selected names
        tradable_value = self.cash + sum(
            self.held(symbol) * today_bars[symbol]["open"]
            for symbol in selected if symbol in today_bars
        )
        target_budget = tradable_value * invest_ratio / len(selected)
        target_shares = {
            symbol: cn.lot_shares(target_budget, today_bars[symbol]["open"])
            for symbol in selected if symbol in today_bars
        }

        # 3. Trim overweight positions
        for symbol in selected:
            if symbol not in today_bars:
                continue
            excess = self.held(symbol) - target_shares[symbol]
            excess = (excess // cn.DEFAULT_TRADE_UNIT) * cn.DEFAULT_TRADE_UNIT
            if excess <= 0:
                continue
            self.try_sell(
                symbol, excess, today_bars[symbol], day,
                signal_at=sig_map.get(symbol, default_signal_at),
                record_t1_block=record_t1_block,
            )

        # 4. Top up underweight positions
        for symbol in selected:
            if symbol not in today_bars:
                continue
            deficit = target_shares[symbol] - self.held(symbol)
            deficit = (deficit // cn.DEFAULT_TRADE_UNIT) * cn.DEFAULT_TRADE_UNIT
            if deficit <= 0:
                continue
            self.try_buy(
                symbol, today_bars[symbol], day,
                want_shares=deficit,
                signal_at=sig_map.get(symbol, default_signal_at),
                record_limit_shares=deficit,
            )

    def mark_to_market(self, today_bars: dict[str, dict[str, Any]], day: str) -> None:
        """Mark portfolio to close; suspended symbols keep their last valid close."""
        for symbol, bar in today_bars.items():
            self.last_close[symbol] = bar["close"]
            self.last_raw_close[symbol] = bar["raw_close"]
        market_value = sum(
            self.held(symbol) * self.last_close[symbol]
            for symbol in self.ordered_symbols
            if self.held(symbol) > 0 and symbol in self.last_close
        )
        self.equity.append(dict(
            date=day,
            cash=round(self.cash, 4),
            market_value=round(market_value, 4),
            equity=round(self.cash + market_value, 4),
        ))


def reconcile_ledger(
    orders: list[dict[str, Any]],
    equity: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    initial_cash: float,
) -> dict[str, Any]:
    """Independent cash and mark-to-market replay from fills and adjusted closes."""
    closes: dict[str, dict[str, float]] = {}
    for row in rows:
        closes.setdefault(row["instrument_id"], {})[row["date"]] = float(row["close"])
    by_day: dict[str, list[dict[str, Any]]] = {}
    for order in orders:
        by_day.setdefault(order["date"], []).append(order)
    cash = float(initial_cash)
    lots: dict[str, list[tuple[int, str]]] = {}
    last_close: dict[str, float] = {}
    lot_violations = 0
    t1_violations = 0
    max_rel = 0.0
    cash_mismatch = 0
    for point in equity:
        day = point["date"]
        for order in by_day.get(day, []):
            shares = int(order["shares"])
            if shares <= 0 or shares % cn.DEFAULT_TRADE_UNIT != 0:
                lot_violations += 1
            sym = order["instrument_id"]
            held = lots.setdefault(sym, [])
            if order["side"] == "buy":
                cash -= order["price"] * shares + order["fee"]
                held.append((shares, day))
            else:
                sellable = sum(q for q, bought in held if bought < day)
                if shares > sellable:
                    t1_violations += 1
                cash += order["price"] * shares - order["fee"]
                remain = shares
                nxt = []
                for q, bought in held:
                    if remain > 0 and bought < day:
                        take = min(remain, q)
                        remain -= take
                        if q > take:
                            nxt.append((q - take, bought))
                    else:
                        nxt.append((q, bought))
                lots[sym] = nxt
        for sym, series in closes.items():
            if day in series:
                last_close[sym] = series[day]
        market = 0.0
        for sym, held in lots.items():
            qty = sum(q for q, _ in held)
            if qty and sym in last_close:
                market += qty * last_close[sym]
        replay_equity = cash + market
        reported = float(point["equity"])
        if reported:
            max_rel = max(max_rel, abs(replay_equity - reported) / abs(reported))
        if abs(cash - float(point["cash"])) > 0.02:
            cash_mismatch += 1
    checks = dict(
        fills=len(orders),
        lot_violations=lot_violations,
        t1_violations=t1_violations,
        cash_mismatch_days=cash_mismatch,
        equity_max_rel_diff=float(max_rel),
        equity_reconciled=bool(max_rel < 1e-6),
        cash_reconciled=cash_mismatch == 0,
        lots_ok=lot_violations == 0,
        t1_ok=t1_violations == 0,
    )
    checks["passed"] = bool(
        checks["equity_reconciled"] and checks["cash_reconciled"] and checks["lots_ok"] and checks["t1_ok"]
    )
    return checks
