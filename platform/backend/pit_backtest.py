"""Point-in-time A-share backtest engine on Zhitu / Tencent / Sina / baostock datasets.

Runs `close_momentum` or `valuation_value` with real China A-share rules:
- Causal backward adjustment (`hfq`) from Sina factors when present (zero lookahead), else `raw`
- Listing/delisting survivorship filter
- 100-share board lots (`trade_unit = 100`)
- T+1 settlement (same-session buys cannot be sold until next trading session)
- Board-specific daily price limits (Main ±10%, STAR ±20%, ChiNext ±10%/±20%, ST ±5%, BSE ±30%)
- Historical sell-side stamp duty (0.1% pre-2023-08-28, 0.05% from 2023-08-28),
  commission with minimum 5 CNY ticket fee, and bounded 5 bps slippage
- Suspended holdings marked to last valid close (never zeroed or crashing)
- Full `backtest_metrics` computation and `manifest` for multi-run comparisons
"""
from datetime import date
from hashlib import sha256
import json

from pyarrow import BufferReader
import pyarrow.parquet as pq
from sqlalchemy import text

import backtest_metrics
import cn_market_rules as cn
import snapshots

VALUATION_FIELDS = ("pe_ttm", "pb_mrq", "ps_ttm", "pcf_ncf_ttm")
INITIAL_CASH = 100000.0


def load(db, space, dataset_id):
    row = db.execute(text(
        "SELECT id,version FROM pit_datasets WHERE workspace_id=:space AND id=:id"),
        dict(space=space, id=dataset_id)).first()
    if row is None:
        raise ValueError("PIT_DATASET_MISSING")
    folder = snapshots.ROOT / str(space) / "pit" / str(dataset_id)
    manifest_bytes = (folder / "manifest.json").read_bytes()
    if sha256(manifest_bytes).hexdigest() != row.version:
        raise ValueError("PIT_DATASET_CHANGED")
    manifest = json.loads(manifest_bytes)
    bar_bytes = (folder / "bars.parquet").read_bytes()
    fund_bytes = (folder / "fundamentals.parquet").read_bytes()
    if sha256(bar_bytes).hexdigest() != manifest["files"]["bars"]["sha256"]:
        raise ValueError("PIT_DATASET_CHANGED")
    if sha256(fund_bytes).hexdigest() != manifest["files"]["fundamentals"]["sha256"]:
        raise ValueError("PIT_DATASET_CHANGED")
    bars = pq.read_table(BufferReader(bar_bytes), use_threads=False).to_pylist()
    fundamentals = pq.read_table(BufferReader(fund_bytes), use_threads=False).to_pylist()
    valuations = []
    if "valuations" in manifest["files"]:
        val_bytes = (folder / "valuations.parquet").read_bytes()
        if sha256(val_bytes).hexdigest() != manifest["files"]["valuations"]["sha256"]:
            raise ValueError("PIT_DATASET_CHANGED")
        valuations = pq.read_table(BufferReader(val_bytes), use_threads=False).to_pylist()
    universe = {inst: (date.fromisoformat(d) if d else None)
                for inst, d in manifest["universe"].items()}
    delisting = {inst: (date.fromisoformat(d) if d else None)
                 for inst, d in manifest.get("delisting", {}).items()}
    return dict(bars=bars, fundamentals=fundamentals, valuations=valuations, universe=universe,
                delisting=delisting, manifest=manifest)


def _st_lookup(dataset):
    """Map (instrument, date) -> bool is_st from baostock valuation rows when available."""
    flags = {}
    for row in dataset.get("valuations") or []:
        flags[(row["instrument"], str(row["date"])[:10])] = bool(row.get("is_st"))
    return flags


def prepare_bars(dataset, prefer_adjust="hfq"):
    """Survivorship-filtered bars with causal Sina adjustment when factors exist.

    Returns `(rows, price_basis)` where `price_basis` is `'hfq'`, `'qfq'`, or `'raw'`.
    """
    listing = dataset["universe"]
    delisting = dataset.get("delisting", {})
    by_instrument = {}
    for bar in dataset["bars"]:
        listed = listing.get(bar["instrument"])
        delisted = delisting.get(bar["instrument"])
        day = date.fromisoformat(bar["date"])
        if listed is not None and day < listed or delisted is not None and day > delisted:
            continue  # outside the as-of listing window
        by_instrument.setdefault(bar["instrument"], []).append(dict(
            instrument_id=bar["instrument"], date=bar["date"],
            open=bar["open"], high=bar["high"], low=bar["low"], close=bar["close"],
            volume=bar["volume_shares"],
        ))

    factors_map = (dataset.get("manifest") or {}).get("adjust_factors") or {}
    kinds_order = (prefer_adjust, "qfq" if prefer_adjust == "hfq" else "hfq") if prefer_adjust in ("hfq", "qfq") else ()

    chosen_basis = "raw"
    if by_instrument and kinds_order:
        for candidate in kinds_order:
            if all(factors_map.get(inst, {}).get(candidate) for inst in by_instrument):
                chosen_basis = candidate
                break

    rows = []
    for instrument in sorted(by_instrument):
        series = sorted(by_instrument[instrument], key=lambda r: r["date"])
        if chosen_basis in ("hfq", "qfq"):
            adjusted, _ = cn.apply_sina_adjust(series, factors_map[instrument][chosen_basis], kind=chosen_basis)
            rows.extend(adjusted)
        else:
            for item in series:
                item.update(raw_open=float(item["open"]), raw_high=float(item["high"]),
                            raw_low=float(item["low"]), raw_close=float(item["close"]), adj_factor=1.0)
                rows.append(item)
    return rows, chosen_basis


def bars_for_strategy(dataset):
    """Survivorship-filtered bars in standard strategy row shape."""
    rows, _ = prepare_bars(dataset)
    return rows


def _to_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        value = value.strip()
        if not value or value in ("-", "--", "N/A", "None"):
            return None
        try:
            return float(value)
        except ValueError:
            return None
    return None


def fundamental_growth(dataset, as_of):
    """Disclosure-aligned net-profit (jlr) YoY growth, only rows with disclosed_at <= as_of."""
    records = []
    for row in dataset["fundamentals"]:
        if row["kind"] != "income":
            continue
        payload = json.loads(row["payload"])
        jlr = _to_number(payload.get("jlr"))
        if jlr is None:
            continue
        records.append(dict(instrument=row["instrument"],
                            report_period=date.fromisoformat(row["report_period"]),
                            disclosed_at=date.fromisoformat(row["disclosed_at"]),
                            jlr=jlr))
    records.sort(key=lambda r: (r["instrument"], r["report_period"], r["disclosed_at"]))

    latest = {}
    for row in records:
        if row["disclosed_at"] > as_of:
            continue  # point-in-time: not yet known at as_of
        previous = latest.get(row["instrument"])
        if previous is None or (row["report_period"], row["disclosed_at"]) >= (previous["report_period"], previous["disclosed_at"]):
            latest[row["instrument"]] = row

    growth = {}
    for instrument, cur in latest.items():
        prior_period = date(cur["report_period"].year - 1, cur["report_period"].month, cur["report_period"].day)
        prior_candidates = [r for r in records
                            if r["instrument"] == instrument and r["report_period"] == prior_period
                            and r["disclosed_at"] <= as_of]
        prior = prior_candidates[-1] if prior_candidates else None
        if prior is None or prior["jlr"] == 0:
            growth[instrument] = None
        else:
            growth[instrument] = round((cur["jlr"] - prior["jlr"]) / abs(prior["jlr"]), 6)
    return growth


def valuation_as_of(dataset, as_of, field="pe_ttm"):
    """Latest known valuation per instrument with bar date <= as_of; skip ST / halted / non-positive."""
    if field not in VALUATION_FIELDS:
        raise ValueError("PIT_VALUATION_FIELD_INVALID")
    latest = {}
    for row in dataset.get("valuations") or []:
        day = date.fromisoformat(row["date"])
        if day > as_of:
            continue
        previous = latest.get(row["instrument"])
        if previous is None or day > date.fromisoformat(previous["date"]):
            latest[row["instrument"]] = row
    scores = {}
    for instrument, row in latest.items():
        if not row.get("trading") or row.get("is_st"):
            scores[instrument] = None
            continue
        value = row.get(field)
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            scores[instrument] = None
        else:
            scores[instrument] = float(value)
    return scores


def _execute_momentum_cn(strategy, rows, st_flags):
    """A-share compliant momentum execution (100-share lots, T+1, price limits, stamp duty, slippage)."""
    window = strategy["params"].get("window", 1)
    by_instrument = {}
    for row in rows:
        by_instrument.setdefault(row["instrument_id"], []).append(dict(row))
    ordered_symbols = sorted(by_instrument)
    for symbol in ordered_symbols:
        by_instrument[symbol].sort(key=lambda r: r["date"])
    by_day = {symbol: {r["date"]: (idx, r) for idx, r in enumerate(by_instrument[symbol])} for symbol in ordered_symbols}
    days = sorted({r["date"] for r in rows})

    orders = []
    blocked = []
    equity = []
    cash = INITIAL_CASH
    # Track holdings as list of (shares, bought_date) lots to enforce T+1 strictly.
    lots = {symbol: [] for symbol in ordered_symbols}
    pending_sell = {symbol: 0 for symbol in ordered_symbols}
    last_close = {}
    last_raw_close = {}

    for day in days:
        # 1. Process scheduled next-session sells (respecting T+1 & limit-down).
        for symbol in ordered_symbols:
            entry = by_day[symbol].get(day)
            if entry is None or pending_sell[symbol] <= 0:
                continue
            _, row = entry
            sellable = sum(qty for qty, bought_day in lots[symbol] if bought_day < day)
            want_sell = min(pending_sell[symbol], sellable)
            if want_sell <= 0:
                continue
            limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
            reason = cn.limit_block_reason("sell", row["raw_open"], last_raw_close.get(symbol), limit)
            if reason:
                blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=want_sell, reason=reason))
                continue  # keep pending_sell queued for next tradable session
            exec_price, commission, tax, total_fee = cn.fill_and_costs(
                "sell", row["open"], want_sell, day, low=row["low"], high=row["high"],
            )
            cash += exec_price * want_sell - total_fee
            remaining = want_sell
            new_lots = []
            for qty, bought_day in lots[symbol]:
                if remaining > 0 and bought_day < day:
                    take = min(qty, remaining)
                    remaining -= take
                    if qty > take:
                        new_lots.append((qty - take, bought_day))
                else:
                    new_lots.append((qty, bought_day))
            lots[symbol] = new_lots
            pending_sell[symbol] -= want_sell
            orders.append(dict(
                side="sell", instrument_id=symbol, date=day, price=exec_price,
                shares=want_sell, commission=commission, tax=tax, fee=total_fee,
                signal_available_at=None, executed_at=day + "T09:30:00+08:00",
            ))

        # 2. Evaluate prior-close momentum signals and buy at open (respecting limit-up & 100-share lots).
        for symbol in ordered_symbols:
            series = by_instrument[symbol]
            entry = by_day[symbol].get(day)
            if entry is None:
                continue
            index, buy_row = entry
            if index <= window:
                continue
            signal_day = series[index - 1]
            momentum = signal_day["close"] / series[index - 1 - window]["close"] - 1.0
            if momentum <= 0:
                continue
            limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
            reason = cn.limit_block_reason("buy", buy_row["raw_open"], last_raw_close.get(symbol), limit)
            if reason:
                blocked.append(dict(side="buy", instrument_id=symbol, date=day, shares=0, reason=reason))
                continue
            shares = cn.max_affordable_lots(cash * 0.95, buy_row["open"], day, high=buy_row["high"])
            if shares <= 0:
                continue
            exec_price, commission, tax, total_fee = cn.fill_and_costs(
                "buy", buy_row["open"], shares, day, low=buy_row["low"], high=buy_row["high"],
            )
            if exec_price * shares + total_fee > cash + 1e-9:
                continue
            cash -= exec_price * shares + total_fee
            lots[symbol].append((shares, day))
            pending_sell[symbol] += shares  # eligible from next session onward (T+1)
            orders.append(dict(
                side="buy", instrument_id=symbol, date=day, price=exec_price,
                shares=shares, commission=commission, tax=tax, fee=total_fee,
                signal_available_at=signal_day["date"] + "T15:00:00+08:00",
                executed_at=day + "T09:30:00+08:00",
            ))

        # 3. Mark-to-last-close valuation (suspended holdings keep last valid close).
        for symbol in ordered_symbols:
            entry = by_day[symbol].get(day)
            if entry is not None:
                last_close[symbol] = entry[1]["close"]
                last_raw_close[symbol] = entry[1]["raw_close"]
        market_value = sum(
            sum(qty for qty, _ in lots[symbol]) * last_close[symbol]
            for symbol in ordered_symbols if lots[symbol] and symbol in last_close
        )
        equity.append(dict(date=day, cash=round(cash, 4),
                           market_value=round(market_value, 4),
                           equity=round(cash + market_value, 4)))
    return orders, equity, cash, blocked


def run_momentum(strategy, dataset, *, return_details=False):
    rows, price_basis = prepare_bars(dataset)
    orders, equity, cash, blocked = _execute_momentum_cn(strategy, rows, _st_lookup(dataset))
    if return_details:
        return orders, equity, cash, blocked, price_basis
    return orders, equity, cash


def run_valuation(strategy, dataset, *, return_details=False):
    """Cross-sectional A-share value: net-delta rebalance into equal-weight top_n cheapest names."""
    if not dataset.get("valuations"):
        raise ValueError("PIT_VALUATIONS_REQUIRED")
    params = strategy["params"]
    field = params.get("field", "pe_ttm")
    top_n = params.get("top_n", 1)
    hold_days = params.get("hold_days", 5)
    if field not in VALUATION_FIELDS or type(top_n) is not int or type(hold_days) is not int:
        raise ValueError("PIT_VALUATION_PARAMS_INVALID")
    if not 1 <= top_n <= 20 or not 1 <= hold_days <= 20:
        raise ValueError("PIT_VALUATION_PARAMS_INVALID")

    rows, price_basis = prepare_bars(dataset)
    st_flags = _st_lookup(dataset)
    by_instrument = {}
    for row in rows:
        by_instrument.setdefault(row["instrument_id"], []).append(dict(row))
    ordered_symbols = sorted(by_instrument)
    for symbol in ordered_symbols:
        by_instrument[symbol].sort(key=lambda r: r["date"])
    by_day = {symbol: {r["date"]: r for r in by_instrument[symbol]} for symbol in ordered_symbols}
    days = sorted({r["date"] for r in rows})

    orders = []
    blocked = []
    equity = []
    cash = INITIAL_CASH
    lots = {symbol: [] for symbol in ordered_symbols}
    last_close = {}
    last_raw_close = {}
    since_rebalance = hold_days  # force first eligible session to rebalance

    def _held(sym):
        return sum(qty for qty, _ in lots[sym])

    def _sellable(sym, today):
        return sum(qty for qty, bought_day in lots[sym] if bought_day < today)

    def _remove_lots(sym, count, today):
        remaining = count
        kept = []
        for qty, bought_day in lots[sym]:
            if remaining > 0 and bought_day < today:
                take = min(qty, remaining)
                remaining -= take
                if qty > take:
                    kept.append((qty - take, bought_day))
            else:
                kept.append((qty, bought_day))
        lots[sym] = kept

    for index, day in enumerate(days):
        today_bars = {symbol: by_day[symbol][day] for symbol in ordered_symbols if day in by_day[symbol]}
        since_rebalance += 1
        if index > 0 and since_rebalance >= hold_days and today_bars:
            signal_day = days[index - 1]
            scores = valuation_as_of(dataset, date.fromisoformat(signal_day), field)
            ranked = sorted(
                ((inst, value) for inst, value in scores.items() if value is not None and inst in today_bars),
                key=lambda item: (item[1], item[0]),
            )
            selected = [inst for inst, _ in ranked[:top_n]]
            selected_set = set(selected)
            signal_at = signal_day + "T15:00:00+08:00"
            executed_at = day + "T09:30:00+08:00"

            # 1. Sell names leaving selection (respecting T+1 & limit-down).
            for symbol in ordered_symbols:
                held = _held(symbol)
                if held <= 0 or symbol not in today_bars or symbol in selected_set:
                    continue
                can_sell = _sellable(symbol, day)
                if can_sell <= 0:
                    blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=held, reason="T_PLUS_1_BLOCKED"))
                    continue
                bar = today_bars[symbol]
                limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
                reason = cn.limit_block_reason("sell", bar["raw_open"], last_raw_close.get(symbol), limit)
                if reason:
                    blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=can_sell, reason=reason))
                    continue
                exec_price, commission, tax, total_fee = cn.fill_and_costs(
                    "sell", bar["open"], can_sell, day, low=bar["low"], high=bar["high"],
                )
                cash += exec_price * can_sell - total_fee
                _remove_lots(symbol, can_sell, day)
                orders.append(dict(
                    side="sell", instrument_id=symbol, date=day, price=exec_price,
                    shares=can_sell, commission=commission, tax=tax, fee=total_fee,
                    signal_available_at=signal_at, executed_at=executed_at,
                ))

            # 2. Compute equal-weight target lots for selected names, trim overweight, then top up underweight.
            if selected:
                tradable_value = cash + sum(_held(symbol) * today_bars[symbol]["open"] for symbol in selected)
                target_budget = tradable_value * 0.95 / len(selected)
                target_shares = {
                    symbol: cn.lot_shares(target_budget, today_bars[symbol]["open"])
                    for symbol in selected
                }
                for symbol in selected:
                    excess = _held(symbol) - target_shares[symbol]
                    excess = (excess // cn.DEFAULT_TRADE_UNIT) * cn.DEFAULT_TRADE_UNIT
                    if excess <= 0:
                        continue
                    can_sell = min(excess, _sellable(symbol, day))
                    if can_sell <= 0:
                        blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=excess, reason="T_PLUS_1_BLOCKED"))
                        continue
                    bar = today_bars[symbol]
                    limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
                    reason = cn.limit_block_reason("sell", bar["raw_open"], last_raw_close.get(symbol), limit)
                    if reason:
                        blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=can_sell, reason=reason))
                        continue
                    exec_price, commission, tax, total_fee = cn.fill_and_costs(
                        "sell", bar["open"], can_sell, day, low=bar["low"], high=bar["high"],
                    )
                    cash += exec_price * can_sell - total_fee
                    _remove_lots(symbol, can_sell, day)
                    orders.append(dict(
                        side="sell", instrument_id=symbol, date=day, price=exec_price,
                        shares=can_sell, commission=commission, tax=tax, fee=total_fee,
                        signal_available_at=signal_at, executed_at=executed_at,
                    ))

                for symbol in selected:
                    deficit = target_shares[symbol] - _held(symbol)
                    deficit = (deficit // cn.DEFAULT_TRADE_UNIT) * cn.DEFAULT_TRADE_UNIT
                    if deficit <= 0:
                        continue
                    bar = today_bars[symbol]
                    limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
                    reason = cn.limit_block_reason("buy", bar["raw_open"], last_raw_close.get(symbol), limit)
                    if reason:
                        blocked.append(dict(side="buy", instrument_id=symbol, date=day, shares=deficit, reason=reason))
                        continue
                    affordable = cn.max_affordable_lots(cash, bar["open"], day, high=bar["high"])
                    shares = min(deficit, affordable)
                    if shares <= 0:
                        continue
                    exec_price, commission, tax, total_fee = cn.fill_and_costs(
                        "buy", bar["open"], shares, day, low=bar["low"], high=bar["high"],
                    )
                    if exec_price * shares + total_fee > cash + 1e-9:
                        continue
                    cash -= exec_price * shares + total_fee
                    lots[symbol].append((shares, day))
                    orders.append(dict(
                        side="buy", instrument_id=symbol, date=day, price=exec_price,
                        shares=shares, commission=commission, tax=tax, fee=total_fee,
                        signal_available_at=signal_at, executed_at=executed_at,
                    ))
            since_rebalance = 0

        for symbol, bar in today_bars.items():
            last_close[symbol] = bar["close"]
            last_raw_close[symbol] = bar["raw_close"]
        market_value = sum(
            _held(symbol) * last_close[symbol]
            for symbol in ordered_symbols if _held(symbol) > 0 and symbol in last_close
        )
        equity.append(dict(date=day, cash=round(cash, 4),
                           market_value=round(market_value, 4),
                           equity=round(cash + market_value, 4)))
    if return_details:
        return orders, equity, cash, blocked, price_basis
    return orders, equity, cash


def result(db, task):
    row = db.execute(text(
        "SELECT b.strategy_id,b.config,s.kind,s.params,s.provenance,t.workspace_id "
        "FROM backtests b JOIN strategies s ON s.id=b.strategy_id JOIN tasks t ON t.id=b.task_id "
        "WHERE b.task_id=:id"), dict(id=task)).one()
    dataset = load(db, row.workspace_id, row.config["pit_dataset_id"])
    strategy = dict(id=str(row.strategy_id), kind=row.kind, params=row.params, provenance=row.provenance)
    as_of = date.fromisoformat(dataset["manifest"]["end_date"])
    growth = fundamental_growth(dataset, as_of)
    if row.kind == "close_momentum":
        orders, equity, cash, blocked, price_basis = run_momentum(strategy, dataset, return_details=True)
        signal = "previous close momentum; next session open"
        valuation_signal = None
    elif row.kind == "valuation_value":
        orders, equity, cash, blocked, price_basis = run_valuation(strategy, dataset, return_details=True)
        field = row.params.get("field", "pe_ttm")
        signal = (f"valuation {field} top_n={row.params.get('top_n', 1)} "
                  f"hold_days={row.params.get('hold_days', 5)}; prior session close")
        valuation_signal = valuation_as_of(dataset, as_of, field)
    elif row.kind == "dsl_rules":
        import strategy_dsl
        orders, equity, cash, blocked, price_basis = strategy_dsl.run_dsl(strategy, dataset, INITIAL_CASH)
        signal = (f"dsl_rules ({len(row.params.get('entry_rules', []))} entry, "
                  f"rank={row.params.get('rank_by')} {row.params.get('rank_order')}, "
                  f"top_n={row.params.get('top_n')}, hold={row.params.get('hold_days')}d); prior session close")
        valuation_signal = None
    else:
        raise ValueError("STRATEGY_TYPE_MISMATCH")

    final_equity = equity[-1]["equity"] if equity else INITIAL_CASH
    total_commission = round(sum(o.get("commission", 0.0) for o in orders), 6)
    total_tax = round(sum(o.get("tax", 0.0) for o in orders), 6)
    standard_metrics = backtest_metrics.compute(
        equity, orders, INITIAL_CASH, benchmark="none", currency="CNY",
    )
    execution = dict(
        account=int(INITIAL_CASH),
        open_cost=cn.DEFAULT_COMMISSION_RATE,
        close_cost=cn.DEFAULT_COMMISSION_RATE,
        min_cost=cn.DEFAULT_MIN_COMMISSION,
        trade_unit=cn.DEFAULT_TRADE_UNIT,
        t_plus_1=True,
        price_limit_model="cn_board_rules",
        tax_model="cn_stamp_duty_historical",
        slippage_model=f"bps_{int(cn.DEFAULT_SLIPPAGE_BPS)}",
        signal=signal,
        price_basis=price_basis,
    )
    risks = [
        r for r in dataset["manifest"]["restrictions"]
        if not (price_basis != "raw" and r == "raw_price_corporate_action_gap_unmodeled")
    ]
    uncertainties = ["RAW_PRICE_CORPORATE_ACTION_GAP_UNMODELED"] if price_basis == "raw" else []
    manifest = dict(
        data_snapshot=row.config["pit_dataset_id"],
        universe=sorted(dataset["universe"]),
        dates=dict(
            start=dataset["manifest"].get("start_date"),
            end=dataset["manifest"].get("end_date"),
        ),
        currency="CNY",
        initial_cash=int(INITIAL_CASH),
        benchmark="none",
        metric_schema=backtest_metrics.SCHEMA,
        mode="point_in_time",
        price_basis=price_basis,
        execution=execution,
        engine="pit",
        environment="python-pit-cn-v2",
        strategy=strategy,
    )
    payload = dict(
        kind="rule_baseline_backtest", schema_version=2, synthetic=False,
        mode="point_in_time", strategy=strategy, external_calls=0,
        input_evidence=dict(
            pit_dataset_id=row.config["pit_dataset_id"],
            instrument_count=dataset["manifest"]["instrument_count"],
            as_of=dataset["manifest"]["end_date"],
            price_basis=price_basis,
            valuation_source=dataset["manifest"].get("valuation_source"),
        ),
        execution=execution,
        manifest=manifest,
        standard_metrics=standard_metrics,
        metrics=dict(
            orders=len(orders),
            blocked_orders=len(blocked),
            sessions=len(equity),
            final_cash=round(cash, 4),
            final_equity=round(final_equity, 4),
            return_rate=round((final_equity - INITIAL_CASH) / INITIAL_CASH, 6),
            total_commission=total_commission,
            total_tax=total_tax,
            total_fees=round(total_commission + total_tax, 6),
            max_drawdown=standard_metrics["values"]["max_drawdown"]["value"],
            annual_return=standard_metrics["values"]["annual_return"]["value"],
            volatility=standard_metrics["values"]["volatility"]["value"],
            sharpe=standard_metrics["values"]["sharpe"]["value"],
        ),
        orders=orders,
        blocked_orders=blocked,
        equity=equity,
        fundamental_signal=growth,
        risks=risks,
        uncertainties=uncertainties,
    )
    if valuation_signal is not None:
        payload["valuation_signal"] = valuation_signal
    import backtest_engine_unified
    return backtest_engine_unified.enrich_backtest_result(payload, engine_name="pit", initial_cash=INITIAL_CASH)
