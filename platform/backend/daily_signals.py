"""Stage E2: Daily post-close automated PIT strategy signal pipeline & digest storage."""
from __future__ import annotations

from datetime import date, timedelta
import json
import logging
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, Field
from sqlalchemy import text

import alert_webhooks
import pit_backtest
import pit_lake_engine
import strategies
import strategy_deployments
import strategy_dsl
import strategy_eval

LOG = logging.getLogger(__name__)


class DailySignalRunRequest(BaseModel, extra="forbid"):
    strategy_ids: list[UUID] | None = Field(default=None, max_length=5)
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    top_n: int | None = Field(default=None, ge=1, le=50)
    universe_size: int = Field(default=300, ge=30, le=1500)
    run_deployments: bool = True
    push_webhook: bool = True
    include_ai_brief: bool = False


_DAILY_AI_SYSTEM_PROMPT = (
    "你是 QuantAI 盘后量化策略简评助手。仅依据输入 JSON 中的当日入选信号、调仓清单、慢变量择时与风险拦截统计，"
    "输出精炼中文简评，严禁编造任何未出现的股票代码、价格或财务数据，不构成投资建议。"
    "严格返回 JSON 对象，字段：summary（字符串，<=48字）、action_note（字符串，<=55字）、risk_note（字符串，<=55字）。"
)


def _offline_daily_ai_brief(digest_payload: dict) -> dict:
    """Deterministic fallback brief anchored strictly on computed signal & rebalance metrics."""
    sname = str(digest_payload.get("strategy_name") or "策略")
    sigs = digest_payload.get("signals") or []
    added = digest_payload.get("added") or []
    dropped = digest_payload.get("dropped") or []
    rb = digest_payload.get("rebalance_plan") or {}
    orders = rb.get("orders") or []
    regime = digest_payload.get("market_regime") or {}
    timing = regime.get("timing") if isinstance(regime.get("timing"), dict) else None

    if timing and timing.get("target_position_pct") is not None:
        t_pos = float(timing["target_position_pct"])
        pos_txt = f"慢变量择时目标仓位 {t_pos:.0f}%"
    else:
        pos_txt = f"大盘景气度 {float(regime.get('score') or 0):.0f}/100"

    summary = f"{sname} 入选 {len(sigs)} 只（新进 {len(added)} / 移出 {len(dropped)}），{pos_txt}。"
    if orders:
        buy_cnt = sum(1 for o in orders if str(o.get("side") or "").upper() == "BUY")
        sell_cnt = sum(1 for o in orders if str(o.get("side") or "").upper() == "SELL")
        action_note = (
            f"生成 {len(orders)} 笔调仓单（卖 {sell_cnt} / 买 {buy_cnt}），"
            f"换手约 {float(rb.get('turnover_pct') or 0):.1f}%、预估费用 ¥{float(rb.get('est_total_cost') or 0):.0f}。"
        )
    else:
        action_note = "当日无需调仓操作，维持现有持仓/现金配置。"

    high_r = int(rb.get("high_risk_orders") or 0)
    med_r = int(rb.get("medium_risk_orders") or 0)
    if high_r or med_r:
        risk_note = f"盘前风控检出高风险 {high_r} 只、中风险 {med_r} 只，执行前请核对公告与财报提示。"
    else:
        risk_note = "盘前风控未检出高/中风险异常信号（仅作量化研究参考，不构成投资建议）。"

    return dict(
        mode="offline_fallback",
        summary=summary,
        action_note=action_note,
        risk_note=risk_note,
    )


def build_daily_ai_brief(digest_payload: dict, *, db=None, use_live: bool = True, space=None, user=None) -> dict:
    """Generate concise post-close strategy signal brief via DeepSeek with safe offline fallback."""
    if not use_live:
        return _offline_daily_ai_brief(digest_payload)
    try:
        import strategy_ai_draft

        rb = digest_payload.get("rebalance_plan") or {}
        regime = digest_payload.get("market_regime") or {}
        compact = dict(
            as_of=digest_payload.get("as_of"),
            strategy_name=digest_payload.get("strategy_name"),
            strategy_kind=digest_payload.get("strategy_kind"),
            selected_count=len(digest_payload.get("signals") or []),
            top_signals=[
                {
                    "code": str(s.get("instrument_id") or "").split(":")[-1],
                    "name": s.get("name"),
                    "industry": s.get("industry"),
                    "pe_ttm": s.get("pe_ttm"),
                    "roe": s.get("roe"),
                }
                for s in (digest_payload.get("signals") or [])[:5]
            ],
            added_count=len(digest_payload.get("added") or []),
            dropped_count=len(digest_payload.get("dropped") or []),
            rebalance_orders_count=len(rb.get("orders") or []),
            turnover_pct=rb.get("turnover_pct"),
            high_risk_orders=rb.get("high_risk_orders", 0),
            medium_risk_orders=rb.get("medium_risk_orders", 0),
            market_regime=(
                {
                    "label": regime.get("label"),
                    "score": regime.get("score"),
                    "timing_target_pct": (regime.get("timing") or {}).get("target_position_pct")
                    if isinstance(regime.get("timing"), dict)
                    else None,
                    "pe_5y_pct": (regime.get("timing") or {}).get("pe_5y_pct")
                    if isinstance(regime.get("timing"), dict)
                    else None,
                }
                if isinstance(regime, dict)
                else None
            ),
        )
        parsed, usage, cost = strategy_ai_draft._call_deepseek_json(
            _DAILY_AI_SYSTEM_PROMPT, compact, db=db, space=space, user=user, source="daily_signal_brief"
        )
        summary = str(parsed.get("summary") or "").strip()
        action_note = str(parsed.get("action_note") or "").strip()
        risk_note = str(parsed.get("risk_note") or "").strip()
        if not summary:
            raise ValueError("AI_EMPTY_SUMMARY")
        return dict(
            mode="deepseek_live",
            summary=summary[:80],
            action_note=action_note[:90],
            risk_note=risk_note[:90],
            usage=usage,
            cost_cny=cost,
        )
    except Exception as exc:  # noqa: BLE001
        LOG.info("Daily signal AI live brief fell back to offline rules: %s", exc)
        fb = _offline_daily_ai_brief(digest_payload)
        fb["fallback_reason"] = str(exc)[:80]
        return fb


def _serialize_digest(row) -> dict:
    def _j(v, default):
        if v is None:
            return default
        return v if isinstance(v, (list, dict)) else json.loads(v)

    plan = _j(getattr(row, "rebalance_plan", None), {}) or {}
    return dict(
        id=str(row.id),
        workspace_id=str(row.workspace_id),
        owner_id=str(row.owner_id),
        as_of=row.as_of.isoformat() if hasattr(row.as_of, "isoformat") else str(row.as_of),
        strategy_id=str(row.strategy_id) if row.strategy_id else None,
        strategy_name=row.strategy_name,
        strategy_kind=row.strategy_kind,
        universe_size=int(row.universe_size),
        top_n=int(row.top_n),
        strategy_version_id=plan.get("strategy_version_id"),
        strategy_ordinal=plan.get("strategy_ordinal"),
        top_n_source=plan.get("top_n_source"),
        hold_days=plan.get("hold_days"),
        hold_reuse=plan.get("hold_reuse"),
        signals=_j(row.signals, []),
        added=_j(row.added, []),
        dropped=_j(row.dropped, []),
        rebalance_plan=plan,
        deployments_triggered=_j(row.deployments_triggered, []),
        webhook_results=_j(row.webhook_results, []),
        status=row.status,
        created_at=row.created_at.isoformat() if row.created_at else None,
    )


def _a_share_target_qty(instrument_id: str, budget: float, price: float) -> int:
    """Compute A-share compliant lot-rounded share count (100-share board lot; STAR 688 min 200)."""
    if price <= 0 or budget <= 0:
        return 0
    raw_lots = int(budget // (price * 100.0))
    qty = raw_lots * 100
    digits = str(instrument_id).split(":")[-1]
    if digits.startswith("688") and 0 < qty < 200:
        return 0
    return qty


def _estimate_trade_fees(side: str, notional: float) -> tuple[float, float, float]:
    """A-share 2026 standard fee schedule: 0.025% commission (min 5 CNY), 0.05% sell stamp duty, 0.001% transfer."""
    if notional <= 0:
        return 0.0, 0.0, 0.0
    commission = max(5.0, notional * 0.00025)
    stamp_duty = notional * 0.0005 if side == "SELL" else 0.0
    transfer_fee = notional * 0.00001
    return round(commission, 2), round(stamp_duty, 2), round(transfer_fee, 2)


def build_rebalance_plan(
    signals: list[dict],
    *,
    as_of: str,
    reference_equity: float = 1_000_000.0,
    current_positions: dict[str, int] | None = None,
    dropped_meta: dict[str, dict] | None = None,
    reference_mode: str = "model_1m",
    account_name: str | None = None,
    cash_buffer_ratio: float = 0.05,
    hold_book: bool = False,
) -> dict:
    """Generate an actionable A-share rebalance checklist with target weights, lot-rounded orders, turnover & fees."""
    equity = max(0.0, float(reference_equity or 0.0))
    investable = equity * max(0.0, min(1.0, 1.0 - float(cash_buffer_ratio)))
    priced_signals = [s for s in (signals or []) if s.get("instrument_id") and (s.get("close") or 0) > 0]
    n_targets = len(priced_signals)
    target_weight = round((1.0 - cash_buffer_ratio) / n_targets, 6) if n_targets > 0 else 0.0
    per_budget = investable / n_targets if n_targets > 0 else 0.0

    cur_pos = {str(k): int(v) for k, v in (current_positions or {}).items() if int(v) > 0}
    target_by_id: dict[str, dict] = {}
    for s in priced_signals:
        inst = str(s["instrument_id"])
        close = float(s["close"])
        t_qty = cur_pos.get(inst, 0) if hold_book else _a_share_target_qty(inst, per_budget, close)
        target_by_id[inst] = dict(
            instrument_id=inst,
            name=str(s.get("name") or ""),
            industry=str(s.get("industry") or ""),
            close=round(close, 4),
            target_qty=t_qty,
            target_weight=target_weight,
        )

    orders: list[dict] = []
    buy_notional = 0.0
    sell_notional = 0.0
    total_comm = 0.0
    total_stamp = 0.0
    total_transfer = 0.0

    # 1. Sells first (dropped positions or trimmed holdings)
    extra_meta = dropped_meta or {}
    for inst, cur_qty in sorted(cur_pos.items()):
        tgt = target_by_id.get(inst)
        if hold_book and tgt is None and inst not in extra_meta:
            continue
        t_qty = tgt["target_qty"] if tgt is not None else 0
        if t_qty < cur_qty:
            delta = cur_qty - t_qty
            meta = tgt or extra_meta.get(inst) or {}
            close = float(meta.get("close") or 0.0)
            notional = round(delta * close, 2)
            comm, stamp, xfer = _estimate_trade_fees("SELL", notional)
            sell_notional += notional
            total_comm += comm
            total_stamp += stamp
            total_transfer += xfer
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
                notional=notional,
                est_cost=round(comm + stamp + xfer, 2),
            ))

    # 2. Buys (new entries or top-ups)
    for s in priced_signals:
        inst = str(s["instrument_id"])
        tgt = target_by_id[inst]
        cur_qty = cur_pos.get(inst, 0)
        t_qty = tgt["target_qty"]
        if t_qty > cur_qty:
            delta = t_qty - cur_qty
            close = tgt["close"]
            notional = round(delta * close, 2)
            comm, stamp, xfer = _estimate_trade_fees("BUY", notional)
            buy_notional += notional
            total_comm += comm
            total_stamp += stamp
            total_transfer += xfer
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
                notional=notional,
                est_cost=round(comm + stamp + xfer, 2),
            ))

    turnover_ratio = ((buy_notional + sell_notional) / (2.0 * equity)) if equity > 0 else 0.0
    est_total = round(total_comm + total_stamp + total_transfer, 2)
    return dict(
        as_of=as_of,
        reference_mode=reference_mode,
        account_name=account_name,
        reference_equity=round(equity, 2),
        cash_buffer_pct=round(cash_buffer_ratio * 100.0, 2),
        target_count=n_targets,
        target_weight_pct=round(target_weight * 100.0, 2),
        buy_orders=sum(1 for o in orders if o["side"] == "BUY"),
        sell_orders=sum(1 for o in orders if o["side"] == "SELL"),
        buy_notional=round(buy_notional, 2),
        sell_notional=round(sell_notional, 2),
        turnover_pct=round(turnover_ratio * 100.0, 2),
        est_commission=round(total_comm, 2),
        est_stamp_duty=round(total_stamp, 2),
        est_transfer_fee=round(total_transfer, 2),
        est_total_cost=est_total,
        orders=orders,
    )


_CS_NATIVE_INDICATORS = frozenset({
    "return_1", "return_5", "return_20", "ma_ratio_5_20",
    "volatility_5", "volume_ratio_5", "rsi_14", "turnover",
    "pe_ttm", "pb_mrq", "ps_ttm", "pcf_ncf_ttm",
    "roe", "net_profit_yoy", "debt_to_assets", "cfo_to_np",
})


def evaluate_strategy_on_lake(
    strategy: dict,
    *,
    as_of: str | None = None,
    universe_size: int = 300,
    top_n: int | None = None,
    track_held: bool = False,
) -> dict:
    """Evaluate a strategy on the local PIT lake strictly up to `as_of` (zero lookahead).

    Fast-path uses full-market DuckDB+Polars `query_lake_cross_section(as_of)` (sub-second across
    5,500+ A-shares) whenever all required indicators are present on the cross-section; falls back
    to `pit_backtest.load_from_lake` for custom-window indicators.
    """
    import market_overview
    cs = pit_lake_engine.query_lake_cross_section(
        as_of=as_of,
        industry_lookup=market_overview._get_sw_lookup(),
    )
    resolved_as_of = str(cs.get("as_of") or as_of or "")[:10]
    if not resolved_as_of:
        raise ValueError("PIT_LAKE_EMPTY")

    items = [x for x in (cs.get("items") or []) if x.get("instrument_id")]
    cs_by_inst = {item["instrument_id"]: item for item in items}
    kind = strategy["kind"]
    params = strategy.get("params") or {}
    limit, top_n_source = strategy_eval.resolve_top_n(strategy, top_n)

    def _enrich(sym: str, score: float, reason: str, ind: dict | None = None, close_fb: float | None = None) -> dict:
        meta = cs_by_inst.get(sym) or {}
        ind = ind or {}
        close = meta.get("close") if meta.get("close") is not None else close_fb
        return dict(
            instrument_id=sym,
            name=meta.get("name") or sym,
            industry=meta.get("industry"),
            side="buy",
            score=round(float(score), 6),
            close=round(float(close), 4) if close is not None else None,
            return_5=round(float(meta["return_5"]), 6) if meta.get("return_5") is not None else None,
            pe_ttm=round(float(meta["pe_ttm"]), 4) if meta.get("pe_ttm") is not None else (
                round(float(ind["pe_ttm"]), 4) if ind.get("pe_ttm") is not None else None
            ),
            pb_mrq=round(float(meta["pb_mrq"]), 4) if meta.get("pb_mrq") is not None else None,
            roe=round(float(meta["roe"]), 6) if meta.get("roe") is not None else (
                round(float(ind["roe"]), 6) if ind.get("roe") is not None else None
            ),
            debt_to_assets=round(float(meta["debt_to_assets"]), 6) if meta.get("debt_to_assets") is not None else (
                round(float(ind["debt_to_assets"]), 6) if ind.get("debt_to_assets") is not None else None
            ),
            fundamental_disclosed_at=meta.get("fundamental_disclosed_at"),
            reason=reason,
            signal_date=resolved_as_of,
        )

    # Determine whether full-market cross-section fast-path covers this strategy cleanly.
    can_fast_path = False
    validated_dsl = None
    if kind == "dsl_rules":
        validated_dsl = strategy_dsl.validate_params(params)
        needed = {r["indicator"] for r in validated_dsl["entry_rules"]} | {validated_dsl["rank_by"]}
        can_fast_path = needed.issubset(_CS_NATIVE_INDICATORS)
    elif kind == "valuation_value":
        can_fast_path = True
    elif kind == "close_momentum" and int(params.get("window", 5)) in (1, 5, 20):
        can_fast_path = True

    signals: list[dict] = []
    if can_fast_path:
        # Sort by liquidity/amount when universe_size caps the scanned pool
        pool = [x for x in items if not x.get("is_st") and not x.get("suspended")]
        if universe_size and len(pool) > universe_size:
            pool.sort(key=lambda x: float(x.get("amount") or x.get("volume") or 0.0), reverse=True)
            pool = pool[:universe_size]
        scanned = len(pool)
        picked = strategy_eval.select_from_rows(strategy, pool, limit)
        for item in picked:
            row = item.get("row") or cs_by_inst.get(item["instrument_id"]) or {}
            signals.append(_enrich(item["instrument_id"], float(item["score"]), item["reason"], row))
        result = dict(
            as_of=resolved_as_of, universe_size=scanned, top_n=limit,
            top_n_source=top_n_source, signals=signals,
        )
        if track_held:
            result["held_rows"] = cs_by_inst
        return result

    # Fallback: load multi-day series via pit_backtest.load_from_lake
    end_dt = date.fromisoformat(resolved_as_of)
    start_dt = end_dt - timedelta(days=110)
    dataset = pit_backtest.load_from_lake(
        start_dt.isoformat(),
        end_dt.isoformat(),
        universe_size=universe_size,
    )
    bars_by_inst, val_by_inst, fund_by_inst = strategy_eval.bars_maps_from_dataset(dataset)
    skip_flags = {
        sym: dict(is_st=bool(meta.get("is_st")), suspended=bool(meta.get("suspended")), name=meta.get("name"), industry=meta.get("industry"))
        for sym, meta in cs_by_inst.items()
    }
    picked = strategy_eval.select_from_series(
        strategy, bars_by_inst, val_by_inst, fund_by_inst, top_n=limit, skip_flags=skip_flags,
    )
    for item in picked:
        row = item.get("row") or {}
        series = bars_by_inst.get(item["instrument_id"]) or []
        close_fb = series[-1].get("raw_close") if series else None
        signals.append(_enrich(item["instrument_id"], float(item["score"]), item["reason"], row, close_fb))

    result = dict(
        as_of=resolved_as_of,
        universe_size=len(dataset.get("universe") or []),
        top_n=limit,
        top_n_source=top_n_source,
        signals=signals,
    )
    if track_held:
        result["held_rows"] = cs_by_inst
    return result


def _previous_digest(db, space, strategy_id: UUID, current_as_of: str) -> dict | None:
    prev = db.execute(
        text("""
            SELECT as_of, signals, rebalance_plan FROM daily_signal_digests
            WHERE workspace_id=:s AND strategy_id=:sid AND as_of < CAST(:as_of AS date)
            ORDER BY as_of DESC, created_at DESC
            LIMIT 1
        """),
        dict(s=space, sid=strategy_id, as_of=current_as_of),
    ).first()
    if not prev:
        return None
    raw = prev.signals if isinstance(prev.signals, list) else json.loads(prev.signals or "[]")
    rows = [x for x in raw if isinstance(x, dict) and x.get("instrument_id")]
    as_of = prev.as_of.isoformat() if hasattr(prev.as_of, "isoformat") else str(prev.as_of)
    plan = prev.rebalance_plan if isinstance(prev.rebalance_plan, dict) else json.loads(prev.rebalance_plan or "{}")
    return dict(as_of=as_of[:10], signals=rows, plan=plan or {})


def _session_dates() -> list[str]:
    try:
        import pit_lake_reference
        dates = pit_lake_reference.load_calendar()
        if dates:
            return [str(d)[:10] for d in dates]
    except Exception:
        pass
    return []


def _strategy_version(strategy: dict) -> str | None:
    return strategy.get("latest_version_id") or strategy.get("version_id")


def _apply_hold_and_exits(strategy: dict, eval_res: dict, previous: dict | None, dates: list[str] | None = None) -> dict:
    """Inside a rebalance cycle keep the prior book, dropping names that hit DSL exits or stops."""
    held_rows = eval_res.pop("held_rows", None) or {}
    prev_plan = (previous or {}).get("plan") or {}
    anchor = prev_plan.get("rebalance_anchor")
    same_book = (
        bool(anchor)
        and prev_plan.get("strategy_version_id") == _strategy_version(strategy)
        and prev_plan.get("top_n") == eval_res.get("top_n")
    )
    eval_res["hold_reuse"] = False
    eval_res["rebalance_anchor"] = eval_res["as_of"]
    eval_res["exits"] = []

    def _stamp(rows: list[dict]) -> list[dict]:
        prior = {str(r["instrument_id"]): r for r in (previous or {}).get("signals") or []} if same_book else {}
        out = []
        for row in rows:
            item = dict(row)
            old = prior.get(str(item["instrument_id"]))
            entry = (old.get("entry_close") or old.get("close")) if old else item.get("close")
            if entry is not None:
                item["entry_close"] = entry
            out.append(item)
        return out

    hold = strategy_eval.hold_days(strategy)
    if not same_book or hold <= 1:
        eval_res["signals"] = _stamp(eval_res.get("signals") or [])
        return eval_res
    sessions = _session_dates() if dates is None else dates
    if strategy_eval.session_gap(sessions, anchor, eval_res["as_of"]) >= hold:
        eval_res["signals"] = _stamp(eval_res.get("signals") or [])
        return eval_res

    current_by_id = {str(s["instrument_id"]): s for s in eval_res.get("signals") or []}
    kept = []
    for row in previous.get("signals") or []:
        inst = str(row["instrument_id"])
        live = held_rows.get(inst) or current_by_id.get(inst) or {}
        item = dict(row)
        item.pop("risk_flags", None)
        for key in ("close", "return_5", "pe_ttm", "pb_mrq", "roe", "debt_to_assets"):
            value = strategy_eval._finite(live.get(key))
            if value is not None:
                item[key] = round(value, 4 if key in ("close", "pe_ttm", "pb_mrq") else 6)
        entry = row.get("entry_close") or row.get("close")
        reason = strategy_eval.exit_reason(strategy, live or None, strategy_eval._finite(live.get("close")), entry)
        if reason:
            eval_res["exits"].append(dict(instrument_id=inst, reason=reason, close=item.get("close")))
            continue
        item["signal_date"] = eval_res["as_of"]
        base_reason = str(row.get("reason") or "")
        item["reason"] = base_reason if base_reason.startswith("hold:") else "hold:" + base_reason
        kept.append(item)
    eval_res["signals"] = _stamp(kept)
    eval_res["hold_reuse"] = True
    eval_res["rebalance_anchor"] = anchor
    return eval_res


def _resolve_rebalance_context(db, space, user, strategy_id: UUID, prev_rows: list[dict]) -> dict:
    """Resolve real linked paper account equity & holdings, or fall back to 1M CNY model portfolio."""
    try:
        dep = db.execute(
            text("""
                SELECT account_id FROM strategy_deployments
                WHERE workspace_id=:s AND owner_id=:u AND strategy_id=:sid AND status='active'
                ORDER BY created_at DESC LIMIT 1
            """),
            dict(s=space, u=user, sid=strategy_id),
        ).first()
        if dep is not None:
            import paper
            acct = paper.read(db, space, user, dep.account_id)
            cur_pos = {
                str(p["instrument"]): int(p["quantity"])
                for p in (acct.get("positions") or [])
                if int(p.get("quantity") or 0) > 0
            }
            return dict(
                reference_equity=float(acct.get("equity") or 1_000_000.0),
                current_positions=cur_pos,
                reference_mode="linked_account",
                account_name=str(acct.get("name") or ""),
            )
    except Exception:
        pass

    # Model 1M CNY portfolio: assume prior session's signals were held at equal 95%/N weight
    model_equity = 1_000_000.0
    model_pos: dict[str, int] = {}
    priced_prev = [r for r in prev_rows if (r.get("close") or 0) > 0]
    if priced_prev:
        per_budget = (model_equity * 0.95) / len(priced_prev)
        for r in priced_prev:
            inst = str(r["instrument_id"])
            qty = _a_share_target_qty(inst, per_budget, float(r["close"]))
            if qty > 0:
                model_pos[inst] = qty
    return dict(
        reference_equity=model_equity,
        current_positions=model_pos,
        reference_mode="model_1m",
        account_name=None,
    )


def run_pipeline(
    db,
    space,
    user,
    *,
    strategy_ids: list[UUID] | None = None,
    top_n: int | None = None,
    universe_size: int = 300,
    as_of: str | None = None,
    run_deployments: bool = True,
    push_webhook: bool = True,
    include_ai_brief: bool = False,
    opener=None,
) -> dict:
    """Compute post-close PIT signals, optionally trigger active deployments, and push webhooks."""
    targets: list[dict] = []
    if strategy_ids:
        for sid in strategy_ids[:5]:
            s = strategies.get(db, space, sid)
            if s is not None:
                targets.append(s)
    else:
        rows = db.execute(
            text("""
                SELECT id FROM strategies
                WHERE workspace_id=:s AND kind IN ('dsl_rules', 'valuation_value', 'close_momentum')
                ORDER BY created_at DESC
                LIMIT 3
            """),
            dict(s=space),
        ).all()
        for r in rows:
            s = strategies.get(db, space, r.id)
            if s is not None:
                targets.append(s)

    # Trigger active strategy deployments (best-effort, idempotent per calendar day)
    deployments_triggered: list[dict] = []
    if run_deployments:
        active_deps = db.execute(
            text("""
                SELECT id, name FROM strategy_deployments
                WHERE workspace_id=:s AND owner_id=:u AND status='active'
                ORDER BY created_at DESC LIMIT 10
            """),
            dict(s=space, u=user),
        ).all()
        day_tag = as_of or date.today().isoformat()
        for dep in active_deps:
            idem = uuid5(NAMESPACE_URL, f"quantai-daily-deploy:{space}:{dep.id}:{day_tag}")
            try:
                with db.begin_nested():
                    res = strategy_deployments.run_deployment(db, space, user, dep.id, idem)
                deployments_triggered.append(dict(
                    deployment_id=str(dep.id),
                    name=dep.name,
                    status=res.get("status", "ok"),
                    orders=len(res.get("orders_submitted") or []),
                ))
            except Exception as exc:  # noqa: BLE001
                deployments_triggered.append(dict(
                    deployment_id=str(dep.id),
                    name=dep.name,
                    status="skipped",
                    error=str(exc)[:120],
                ))

    import market_regime
    import signal_risk_guard
    regime_cache: dict[str, dict | None] = {}

    digests: list[dict] = []
    for strat in targets:
        eval_res = evaluate_strategy_on_lake(
            strat, as_of=as_of, universe_size=universe_size, top_n=top_n, track_held=True
        )
        previous = _previous_digest(db, space, UUID(strat["id"]), eval_res["as_of"])
        eval_res = _apply_hold_and_exits(strat, eval_res, previous)
        day_key = eval_res["as_of"]
        if day_key not in regime_cache:
            regime_cache[day_key] = market_regime.get_market_regime(as_of=day_key)
        regime = regime_cache[day_key]

        # Pre-trade risk screening (recent 7d announcements + fundamental red flags)
        risk_map = signal_risk_guard.screen_signals_from_db(
            db, space, eval_res["signals"], as_of=day_key, lookback_days=7
        )
        for sig in eval_res["signals"]:
            rf = risk_map.get(str(sig.get("instrument_id")))
            if rf:
                sig["risk_flags"] = rf

        cur_ids = [x["instrument_id"] for x in eval_res["signals"]]
        prev_rows = (previous or {}).get("signals") or []
        prev_ids = [str(x["instrument_id"]) for x in prev_rows]
        prev_set, cur_set = set(prev_ids), set(cur_ids)
        added = [x for x in cur_ids if x not in prev_set] if prev_ids else []
        dropped = [x for x in prev_ids if x not in cur_set] if prev_ids else []

        rb_ctx = _resolve_rebalance_context(db, space, user, UUID(strat["id"]), prev_rows)
        dropped_meta = {str(r["instrument_id"]): dict(r) for r in prev_rows}
        for ex in eval_res.get("exits") or []:
            if ex["instrument_id"] in dropped_meta and ex.get("close"):
                dropped_meta[ex["instrument_id"]]["close"] = ex["close"]
        timing = (regime or {}).get("timing") if isinstance(regime, dict) else None
        cash_buf = (
            float(timing["cash_buffer_ratio"])
            if isinstance(timing, dict) and timing.get("cash_buffer_ratio") is not None
            else 0.05
        )
        rebalance_plan = build_rebalance_plan(
            eval_res["signals"],
            as_of=day_key,
            reference_equity=rb_ctx["reference_equity"],
            current_positions=rb_ctx["current_positions"],
            dropped_meta=dropped_meta,
            reference_mode=rb_ctx["reference_mode"],
            account_name=rb_ctx["account_name"],
            cash_buffer_ratio=cash_buf,
            hold_book=bool(eval_res.get("hold_reuse")),
        )
        rebalance_plan["rebalance_anchor"] = eval_res.get("rebalance_anchor")
        rebalance_plan["exits"] = eval_res.get("exits") or []
        rebalance_plan["strategy_version_id"] = strat.get("latest_version_id") or strat.get("version_id")
        rebalance_plan["strategy_ordinal"] = strat.get("latest_ordinal")
        rebalance_plan["top_n_source"] = eval_res.get("top_n_source")
        rebalance_plan["hold_days"] = strategy_eval.hold_days(strat)
        rebalance_plan["hold_reuse"] = bool(eval_res.get("hold_reuse"))
        rebalance_plan["top_n"] = eval_res["top_n"]
        if regime:
            rebalance_plan["market_regime"] = dict(
                regime=regime["regime"],
                label=regime["label"],
                score=regime["score"],
                breadth=regime["breadth"],
                top_sectors=regime["top_sectors"],
                bottom_sectors=regime["bottom_sectors"],
                timing=timing,
            )
        high_cnt = 0
        med_cnt = 0
        for order in rebalance_plan.get("orders") or []:
            rf = risk_map.get(str(order.get("instrument_id")))
            if rf:
                order["risk_flags"] = rf
                if rf.get("level") == "high":
                    high_cnt += 1
                else:
                    med_cnt += 1
        rebalance_plan["risk_summary"] = dict(
            flagged_signals=len(risk_map),
            high_risk_orders=high_cnt,
            medium_risk_orders=med_cnt,
        )

        dropped_names = {
            inst_id: str((dropped_meta.get(inst_id) or {}).get("name") or "").strip()
            for inst_id in dropped
            if str((dropped_meta.get(inst_id) or {}).get("name") or "").strip()
        }
        digest_payload = dict(
            as_of=day_key,
            strategy_id=strat["id"],
            strategy_name=strat["name"],
            strategy_kind=strat["kind"],
            universe_size=eval_res["universe_size"],
            top_n=eval_res["top_n"],
            top_n_source=eval_res.get("top_n_source"),
            hold_days=strategy_eval.hold_days(strat),
            hold_reuse=bool(eval_res.get("hold_reuse")),
            strategy_version_id=strat.get("latest_version_id") or strat.get("version_id"),
            strategy_ordinal=strat.get("latest_ordinal"),
            signals=eval_res["signals"],
            added=added,
            dropped=dropped,
            dropped_names=dropped_names,
            market_regime=regime,
            rebalance_plan=rebalance_plan,
            deployments_triggered=deployments_triggered,
        )

        if include_ai_brief:
            ai_brief = build_daily_ai_brief(digest_payload, db=db, use_live=True, space=space, user=user)
            digest_payload["ai_brief"] = ai_brief
            rebalance_plan["ai_brief"] = ai_brief

        webhook_results: list[dict] = []
        if push_webhook:
            webhook_results = alert_webhooks.dispatch_digest(db, space, digest_payload, opener=opener)

        saved = db.execute(
            text("""
                INSERT INTO daily_signal_digests
                    (workspace_id, owner_id, as_of, strategy_id, strategy_name, strategy_kind,
                     universe_size, top_n, signals, added, dropped, rebalance_plan,
                     deployments_triggered, webhook_results, status)
                VALUES
                    (:space, :user, CAST(:as_of AS date), :sid, :sname, :skind,
                     :usize, :top_n, CAST(:signals AS jsonb), CAST(:added AS jsonb),
                     CAST(:dropped AS jsonb), CAST(:rb AS jsonb),
                     CAST(:deps AS jsonb), CAST(:wh AS jsonb), :status)
                RETURNING *
            """),
            dict(
                space=space,
                user=user,
                as_of=eval_res["as_of"],
                sid=UUID(strat["id"]),
                sname=strat["name"],
                skind=strat["kind"],
                usize=eval_res["universe_size"],
                top_n=eval_res["top_n"],
                signals=json.dumps(eval_res["signals"], ensure_ascii=False),
                added=json.dumps(added, ensure_ascii=False),
                dropped=json.dumps(dropped, ensure_ascii=False),
                rb=json.dumps(rebalance_plan, ensure_ascii=False),
                deps=json.dumps(deployments_triggered, ensure_ascii=False),
                wh=json.dumps(webhook_results, ensure_ascii=False),
                status="ok",
            ),
        ).one()
        digests.append(_serialize_digest(saved))

    return dict(
        count=len(digests),
        digests=digests,
        deployments_triggered=deployments_triggered,
    )


def list_digests(db, space, limit: int = 20) -> list[dict]:
    rows = db.execute(
        text("""
            SELECT * FROM daily_signal_digests
            WHERE workspace_id=:s
            ORDER BY created_at DESC, id DESC
            LIMIT :lim
        """),
        dict(s=space, lim=max(1, min(int(limit), 100))),
    ).all()
    return [_serialize_digest(r) for r in rows]


class ExecuteRebalancePaperRequest(BaseModel, extra="forbid"):
    account_id: UUID
    advance_session: bool = False
    price_slippage_pct: float = Field(default=1.0, ge=0.0, le=10.0)


_PAPER_SKIP_REASONS = {
    "PAPER_UNSUPPORTED_INSTRUMENT": "该股票不在模拟盘历史快照股票池内",
    "PAPER_INSUFFICIENT_CASH": "模拟盘可用现金不足",
    "PAPER_INSUFFICIENT_SELLABLE": "模拟盘可卖持仓不足（含T+1限制）",
    "PAPER_END_OF_DATA": "模拟盘已推进至快照最后一个交易日",
    "PAPER_STEP_PENDING": "模拟盘存在待执行的推进任务",
    "PAPER_ORDER_LIMIT": "模拟盘活跃挂单数量达到上限",
    "IDEMPOTENCY_CONFLICT": "幂等键冲突（同笔订单参数不一致）",
}


def execute_rebalance_on_paper(
    db,
    space,
    user,
    *,
    digest_id: UUID,
    account_id: UUID,
    advance_session: bool = False,
    price_slippage_pct: float = 1.0,
) -> dict:
    """Submit a saved rebalance plan's orders to a paper account (sell-first, idempotent, best-effort)."""
    from decimal import Decimal, ROUND_HALF_UP
    import paper

    row = db.execute(
        text("SELECT * FROM daily_signal_digests WHERE id=:id AND workspace_id=:s"),
        dict(id=digest_id, s=space),
    ).first()
    if not row:
        raise ValueError("DIGEST_NOT_FOUND")
    digest = _serialize_digest(row)
    plan = digest.get("rebalance_plan") or {}
    raw_orders = [o for o in (plan.get("orders") or []) if isinstance(o, dict)]

    acct = paper.read(db, space, user, account_id)
    if acct.get("synthetic") is False:
        paper.assert_live_signal_account(
            acct,
            digest.get("as_of"),
            [str(o.get("instrument_id") or "") for o in raw_orders],
        )
    slip = float(price_slippage_pct) / 100.0

    # Submit SELL orders first so freed capacity / sell reserves are registered before BUY orders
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
        ref_price = float(o.get("ref_price") or o.get("price") or o.get("close") or 0.0)
        if qty < 100 or ref_price <= 0:
            skipped.append(dict(instrument_id=inst, side=side.upper(), quantity=raw_qty, code="INVALID_QTY_OR_PRICE", reason="股数不足100股或缺少参考价"))
            continue

        adj_price = ref_price * (1.0 + slip if side == "buy" else max(0.01, 1.0 - slip))
        limit_price = Decimal(str(adj_price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if limit_price <= 0:
            limit_price = Decimal("0.01")

        code_short = inst.split(":")[-1]
        from uuid import NAMESPACE_URL, uuid5
        client_key = uuid5(NAMESPACE_URL, f"rb:{digest_id}:{side}:{code_short}:{qty}")
        try:
            order_req = paper.Order(
                instrument=inst,
                side=side,
                quantity=qty,
                limit_price=limit_price,
                tif="DAY",
            )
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
            err_code = str(exc)
            skipped.append(dict(
                instrument_id=inst,
                name=str(o.get("name") or ""),
                side=side.upper(),
                quantity=qty,
                code=err_code,
                reason=_PAPER_SKIP_REASONS.get(err_code, err_code),
            ))

    step_task_id: str | None = None
    step_error: str | None = None
    if advance_session and submitted:
        try:
            latest_acct = paper.read(db, space, user, account_id)
            cur_sess = int(latest_acct.get("session") or 0)
            from uuid import NAMESPACE_URL, uuid5
            step_key = str(uuid5(NAMESPACE_URL, f"rb-step:{digest_id}:s{cur_sess}"))
            step_task_id, _ = paper.submit_step(
                db, space, user, account_id, step_key, paper.Step(expected_session=cur_sess)
            )
        except ValueError as exc:
            step_error = str(exc)

    return dict(
        digest_id=str(digest_id),
        as_of=digest.get("as_of"),
        strategy_name=digest.get("strategy_name"),
        account_id=str(account_id),
        account_name=str(acct.get("name") or ""),
        total_orders=len(ordered),
        submitted_count=len(submitted),
        skipped_count=len(skipped),
        submitted=submitted,
        skipped=skipped,
        step_task_id=step_task_id,
        step_error=step_error,
    )
