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


def _a_share_lot_qty(instrument_id: str, budget: float, price: float) -> int:
    """Round target share count to A-share tradable lots (STAR 688xxx >= 200 shares, others 100-share lots)."""
    if budget <= 0 or price <= 0:
        return 0
    raw = int(budget // price)
    code = str(instrument_id or "").split(":")[-1]
    if code.startswith("688"):
        return raw if raw >= 200 else 0
    return (raw // 100) * 100


def _est_cn_fees(side: str, notional: float) -> tuple[float, float, float]:
    """Estimate A-share commission (0.025%, min 5 CNY), stamp duty (0.05% sell-only), transfer fee (0.001%)."""
    if notional <= 0:
        return 0.0, 0.0, 0.0
    comm = max(5.0, notional * 0.00025)
    stamp = notional * 0.0005 if side.upper() == "SELL" else 0.0
    xfer = notional * 0.00001
    return round(comm, 2), round(stamp, 2), round(xfer, 2)


def synthesize_portfolio_rebalance(
    strategy_signals: list[dict],
    *,
    as_of: str,
    reference_equity: float = 1_000_000.0,
    current_positions: dict[str, int] | None = None,
    dropped_meta: dict[str, dict] | None = None,
    cash_buffer_ratio: float = 0.05,
    max_positions: int = 20,
    scheme_label: str = "多策略风险配权",
    account_name: str | None = None,
) -> dict:
    """Blend multiple strategy signal lists via risk-budget weights into a unified A-share rebalance plan."""
    if not isinstance(strategy_signals, list) or not strategy_signals:
        raise ValueError("STRATEGY_SIGNALS_REQUIRED")

    raw_items: list[tuple[str, str, float, list[dict]]] = []
    for idx, item in enumerate(strategy_signals):
        sid = str(item.get("id") or f"strategy_{idx + 1}")
        sname = str(item.get("name") or sid)
        w = float(item.get("weight") or 0.0)
        sigs = [
            s for s in (item.get("signals") or [])
            if isinstance(s, dict) and s.get("instrument_id") and float(s.get("close") or 0.0) > 0
        ]
        if w > 0 and sigs:
            raw_items.append((sid, sname, w, sigs))

    if not raw_items:
        raise ValueError("NO_ACTIVE_STRATEGY_SIGNALS")

    total_w = sum(w for _, _, w, _ in raw_items)
    norm_items = [(sid, sname, w / total_w, sigs) for sid, sname, w, sigs in raw_items]

    # Aggregate target raw weights per instrument across all sub-strategies
    agg: dict[str, dict] = {}
    for sid, sname, sw, sigs in norm_items:
        per_stock_w = sw / len(sigs)
        for s in sigs:
            inst = str(s["instrument_id"])
            close = float(s["close"])
            entry = agg.get(inst)
            if entry is None:
                entry = dict(
                    instrument_id=inst,
                    name=str(s.get("name") or ""),
                    industry=str(s.get("industry") or ""),
                    close=round(close, 4),
                    raw_weight=0.0,
                    sources=[],
                )
                agg[inst] = entry
            elif not entry["name"] and s.get("name"):
                entry["name"] = str(s.get("name"))
            entry["raw_weight"] += per_stock_w
            entry["sources"].append(dict(
                strategy_id=sid,
                strategy_name=sname,
                contribution_pct=round(per_stock_w * 100.0, 2),
            ))

    ranked = sorted(
        agg.values(),
        key=lambda x: (-x["raw_weight"], -len(x["sources"]), x["instrument_id"]),
    )[: max(1, min(int(max_positions), 50))]

    equity = max(0.0, float(reference_equity or 0.0))
    buf = max(0.0, min(0.5, float(cash_buffer_ratio)))
    investable_ratio = 1.0 - buf
    sum_ranked_w = sum(x["raw_weight"] for x in ranked) or 1.0

    cur_pos = {str(k): int(v) for k, v in (current_positions or {}).items() if int(v) > 0}
    target_by_id: dict[str, dict] = {}
    targets: list[dict] = []
    for x in ranked:
        t_weight = (x["raw_weight"] / sum_ranked_w) * investable_ratio
        budget = equity * t_weight
        t_qty = _a_share_lot_qty(x["instrument_id"], budget, x["close"])
        t_obj = dict(
            instrument_id=x["instrument_id"],
            name=x["name"],
            industry=x["industry"],
            close=x["close"],
            target_weight=round(t_weight, 6),
            target_weight_pct=round(t_weight * 100.0, 2),
            target_qty=t_qty,
            consensus_count=len(x["sources"]),
            sources=x["sources"],
        )
        target_by_id[x["instrument_id"]] = t_obj
        targets.append(t_obj)

    orders: list[dict] = []
    buy_notional = 0.0
    sell_notional = 0.0
    total_comm = 0.0
    total_stamp = 0.0
    total_xfer = 0.0
    extra_meta = dropped_meta or {}

    # 1. SELL orders first
    for inst, cur_qty in sorted(cur_pos.items()):
        tgt = target_by_id.get(inst)
        t_qty = tgt["target_qty"] if tgt is not None else 0
        if t_qty < cur_qty:
            delta = cur_qty - t_qty
            meta = tgt or extra_meta.get(inst) or {}
            close = float(meta.get("close") or 0.0)
            notional = round(delta * close, 2)
            comm, stamp, xfer = _est_cn_fees("SELL", notional)
            sell_notional += notional
            total_comm += comm
            total_stamp += stamp
            total_xfer += xfer
            orders.append(dict(
                instrument_id=inst,
                name=str(meta.get("name") or ""),
                industry=str(meta.get("industry") or ""),
                side="SELL",
                close=round(close, 4) if close else None,
                current_qty=cur_qty,
                target_qty=t_qty,
                delta_qty=-delta,
                target_weight=tgt["target_weight"] if tgt is not None else 0.0,
                target_weight_pct=tgt["target_weight_pct"] if tgt is not None else 0.0,
                consensus_count=tgt["consensus_count"] if tgt is not None else 0,
                sources=tgt["sources"] if tgt is not None else [],
                notional=notional,
                est_cost=round(comm + stamp + xfer, 2),
            ))

    # 2. BUY orders next
    for tgt in targets:
        inst = tgt["instrument_id"]
        cur_qty = cur_pos.get(inst, 0)
        t_qty = tgt["target_qty"]
        if t_qty > cur_qty:
            delta = t_qty - cur_qty
            close = tgt["close"]
            notional = round(delta * close, 2)
            comm, stamp, xfer = _est_cn_fees("BUY", notional)
            buy_notional += notional
            total_comm += comm
            total_stamp += stamp
            total_xfer += xfer
            orders.append(dict(
                instrument_id=inst,
                name=tgt["name"],
                industry=tgt["industry"],
                side="BUY",
                close=close,
                current_qty=cur_qty,
                target_qty=t_qty,
                delta_qty=delta,
                target_weight=tgt["target_weight"],
                target_weight_pct=tgt["target_weight_pct"],
                consensus_count=tgt["consensus_count"],
                sources=tgt["sources"],
                notional=notional,
                est_cost=round(comm + stamp + xfer, 2),
            ))

    turnover_ratio = ((buy_notional + sell_notional) / (2.0 * equity)) if equity > 0 else 0.0
    consensus_picks = [t for t in targets if t["consensus_count"] >= 2]

    return dict(
        as_of=as_of,
        scheme_label=scheme_label,
        account_name=account_name,
        reference_equity=round(equity, 2),
        cash_buffer_pct=round(buf * 100.0, 2),
        strategy_weights=[
            dict(id=sid, name=sname, weight=round(sw, 4), weight_pct=round(sw * 100.0, 2), signal_count=len(sigs))
            for sid, sname, sw, sigs in norm_items
        ],
        target_count=len(targets),
        consensus_count=len(consensus_picks),
        buy_orders=sum(1 for o in orders if o["side"] == "BUY"),
        sell_orders=sum(1 for o in orders if o["side"] == "SELL"),
        buy_notional=round(buy_notional, 2),
        sell_notional=round(sell_notional, 2),
        turnover_pct=round(turnover_ratio * 100.0, 2),
        est_commission=round(total_comm, 2),
        est_stamp_duty=round(total_stamp, 2),
        est_transfer_fee=round(total_xfer, 2),
        est_total_cost=round(total_comm + total_stamp + total_xfer, 2),
        targets=targets,
        consensus_picks=consensus_picks,
        orders=orders,
    )


def execute_combo_rebalance_on_paper(
    db,
    space,
    user,
    *,
    plan: dict,
    account_id,
    advance_session: bool = False,
    price_slippage_pct: float = 1.0,
) -> dict:
    """Submit a synthesized multi-strategy rebalance plan to a paper account (sell-first, idempotent)."""
    from decimal import Decimal, ROUND_HALF_UP
    from uuid import NAMESPACE_URL, uuid5
    import paper

    acct = paper.read(db, space, user, account_id)
    as_of = str(plan.get("as_of") or "latest")
    if acct.get("synthetic") is False or acct.get("mode"):
        paper.assert_live_signal_account(
            acct,
            as_of,
            [str(o.get("instrument_id") or "") for o in raw_orders if isinstance(o, dict)],
        )
    slip = float(price_slippage_pct) / 100.0
    scheme = str(plan.get("scheme_label") or "combo")
    raw_orders = [o for o in (plan.get("orders") or []) if isinstance(o, dict)]
    ordered = sorted(
        raw_orders,
        key=lambda o: (0 if str(o.get("side") or "").upper() == "SELL" else 1, -float(o.get("notional") or 0.0)),
    )

    submitted: list[dict] = []
    skipped: list[dict] = []
    for o in ordered:
        inst = str(o.get("instrument_id") or "").strip()
        side = str(o.get("side") or "").strip().lower()
        if side not in ("buy", "sell") or not inst:
            continue
        raw_qty = abs(int(o.get("delta_qty") or 0))
        qty = min(100000, (raw_qty // 100) * 100)
        ref_price = float(o.get("close") or o.get("ref_price") or 0.0)
        if qty < 100 or ref_price <= 0:
            skipped.append(dict(instrument_id=inst, side=side.upper(), quantity=raw_qty, code="INVALID_QTY_OR_PRICE"))
            continue
        adj_price = ref_price * (1.0 + slip if side == "buy" else max(0.01, 1.0 - slip))
        limit_price = Decimal(str(adj_price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if limit_price <= 0:
            limit_price = Decimal("0.01")
        code_short = inst.split(":")[-1]
        client_key = uuid5(NAMESPACE_URL, f"combo-rb:{account_id}:{as_of}:{scheme}:{side}:{code_short}:{qty}")
        try:
            order_req = paper.Order(instrument=inst, side=side, quantity=qty, limit_price=limit_price, tif="DAY")
            order_id, created = paper.submit_order(db, space, user, account_id, client_key, order_req)
            submitted.append(dict(
                instrument_id=inst,
                name=str(o.get("name") or ""),
                side=side.upper(),
                quantity=qty,
                limit_price=float(limit_price),
                order_id=order_id,
                created=created,
            ))
        except ValueError as exc:
            skipped.append(dict(
                instrument_id=inst,
                name=str(o.get("name") or ""),
                side=side.upper(),
                quantity=qty,
                code=str(exc),
            ))

    step_task_id: str | None = None
    step_error: str | None = None
    if advance_session and submitted:
        try:
            latest_acct = paper.read(db, space, user, account_id)
            cur_sess = int(latest_acct.get("session") or 0)
            step_key = str(uuid5(NAMESPACE_URL, f"combo-rb-step:{account_id}:{as_of}:s{cur_sess}"))
            step_task_id, _ = paper.submit_step(
                db, space, user, account_id, step_key, paper.Step(expected_session=cur_sess)
            )
        except ValueError as exc:
            step_error = str(exc)

    return dict(
        account_id=str(account_id),
        account_name=acct.get("name"),
        submitted_count=len(submitted),
        skipped_count=len(skipped),
        submitted=submitted,
        skipped=skipped,
        step_task_id=step_task_id,
        step_error=step_error,
    )
