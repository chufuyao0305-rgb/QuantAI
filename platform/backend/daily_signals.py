"""Stage E2: Daily post-close automated PIT strategy signal pipeline & digest storage."""
from __future__ import annotations

from datetime import date, timedelta
import json
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, Field
from sqlalchemy import text

import alert_webhooks
import pit_backtest
import pit_lake_engine
import strategies
import strategy_deployments
import strategy_dsl


class DailySignalRunRequest(BaseModel, extra="forbid"):
    strategy_ids: list[UUID] | None = Field(default=None, max_length=5)
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    top_n: int = Field(default=10, ge=1, le=50)
    universe_size: int = Field(default=300, ge=30, le=1500)
    run_deployments: bool = True
    push_webhook: bool = True


def _serialize_digest(row) -> dict:
    def _j(v, default):
        if v is None:
            return default
        return v if isinstance(v, (list, dict)) else json.loads(v)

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
        signals=_j(row.signals, []),
        added=_j(row.added, []),
        dropped=_j(row.dropped, []),
        deployments_triggered=_j(row.deployments_triggered, []),
        webhook_results=_j(row.webhook_results, []),
        status=row.status,
        created_at=row.created_at.isoformat() if row.created_at else None,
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
    limit = int(top_n or params.get("top_n") or 10)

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
        if kind == "dsl_rules" and validated_dsl is not None:
            rank_by = validated_dsl["rank_by"]
            reverse = validated_dsl["rank_order"] == "desc"
            for row in pool:
                if strategy_dsl._matches(row, validated_dsl["entry_rules"], validated_dsl["entry_logic"]):
                    val = row.get(rank_by)
                    if val is None:
                        continue
                    signals.append(_enrich(
                        row["instrument_id"], float(val),
                        f"dsl:{validated_dsl['entry_logic']}:rank={rank_by}", row,
                    ))
            signals.sort(key=lambda s: (s["score"], s["instrument_id"]), reverse=reverse)
        elif kind == "valuation_value":
            field = params.get("field", "pe_ttm")
            for row in pool:
                val = row.get(field)
                if val is None or float(val) <= 0:
                    continue
                signals.append(_enrich(row["instrument_id"], float(val), f"valuation:{field}_asc", row))
            signals.sort(key=lambda s: (s["score"], s["instrument_id"]))
        else:
            win = int(params.get("window", 5))
            ret_key = f"return_{win}"
            for row in pool:
                val = row.get(ret_key)
                if val is not None and float(val) > 0:
                    signals.append(_enrich(row["instrument_id"], float(val), f"momentum:{win}d", row))
            signals.sort(key=lambda s: (s["score"], s["instrument_id"]), reverse=True)
        return dict(as_of=resolved_as_of, universe_size=scanned, top_n=limit, signals=signals[:limit])

    # Fallback: load multi-day series via pit_backtest.load_from_lake
    end_dt = date.fromisoformat(resolved_as_of)
    start_dt = end_dt - timedelta(days=110)
    dataset = pit_backtest.load_from_lake(
        start_dt.isoformat(),
        end_dt.isoformat(),
        universe_size=universe_size,
    )
    bars_by_inst: dict[str, list[dict]] = {}
    for b in dataset.get("bars") or []:
        sym = b.get("instrument_id") or b.get("instrument")
        if sym:
            bars_by_inst.setdefault(sym, []).append(b)
    for sym in bars_by_inst:
        bars_by_inst[sym].sort(key=lambda r: str(r["date"])[:10])

    val_by_inst: dict[str, dict[str, dict]] = {}
    for v in dataset.get("valuations") or []:
        sym = v.get("instrument") or v.get("instrument_id")
        if sym:
            val_by_inst.setdefault(sym, {})[str(v["date"])[:10]] = v

    fund_by_inst: dict[str, list[dict]] = {}
    for f in dataset.get("fundamentals") or []:
        sym = f.get("instrument") or f.get("instrument_id")
        if sym:
            fund_by_inst.setdefault(sym, []).append(f)

    if kind == "dsl_rules" and validated_dsl is not None:
        rank_by = validated_dsl["rank_by"]
        reverse = validated_dsl["rank_order"] == "desc"
        for sym in sorted(bars_by_inst.keys()):
            series = bars_by_inst[sym]
            if len(series) < 2:
                continue
            meta = cs_by_inst.get(sym) or {}
            if meta.get("is_st") or meta.get("suspended"):
                continue
            inds = strategy_dsl._compute_symbol_indicators(
                series, val_by_inst.get(sym, {}), fund_by_inst.get(sym, [])
            )
            latest = inds[-1]
            if strategy_dsl._matches(latest, validated_dsl["entry_rules"], validated_dsl["entry_logic"]):
                val = latest.get(rank_by)
                if val is None:
                    continue
                signals.append(_enrich(
                    sym, float(val), f"dsl:{validated_dsl['entry_logic']}:rank={rank_by}",
                    latest, series[-1].get("close"),
                ))
        signals.sort(key=lambda s: (s["score"], s["instrument_id"]), reverse=reverse)
    else:
        win = max(1, int(params.get("window", 5)))
        for sym, series in bars_by_inst.items():
            if len(series) <= win:
                continue
            meta = cs_by_inst.get(sym) or {}
            if meta.get("is_st") or meta.get("suspended"):
                continue
            prev_c = float(series[-1 - win]["close"])
            cur_c = float(series[-1]["close"])
            if prev_c > 0 and cur_c > prev_c:
                signals.append(_enrich(sym, cur_c / prev_c - 1.0, f"momentum:{win}d", None, cur_c))
        signals.sort(key=lambda s: (s["score"], s["instrument_id"]), reverse=True)

    return dict(
        as_of=resolved_as_of,
        universe_size=len(dataset.get("universe") or []),
        top_n=limit,
        signals=signals[:limit],
    )


def _previous_signal_ids(db, space, strategy_id: UUID, current_as_of: str) -> list[str]:
    prev = db.execute(
        text("""
            SELECT signals FROM daily_signal_digests
            WHERE workspace_id=:s AND strategy_id=:sid AND as_of < CAST(:as_of AS date)
            ORDER BY as_of DESC, created_at DESC
            LIMIT 1
        """),
        dict(s=space, sid=strategy_id, as_of=current_as_of),
    ).first()
    if not prev or not prev.signals:
        return []
    raw = prev.signals if isinstance(prev.signals, list) else json.loads(prev.signals)
    return [str(x.get("instrument_id")) for x in raw if isinstance(x, dict) and x.get("instrument_id")]


def run_pipeline(
    db,
    space,
    user,
    *,
    strategy_ids: list[UUID] | None = None,
    top_n: int = 10,
    universe_size: int = 300,
    as_of: str | None = None,
    run_deployments: bool = True,
    push_webhook: bool = True,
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

    digests: list[dict] = []
    for strat in targets:
        eval_res = evaluate_strategy_on_lake(
            strat, as_of=as_of, universe_size=universe_size, top_n=top_n
        )
        cur_ids = [x["instrument_id"] for x in eval_res["signals"]]
        prev_ids = _previous_signal_ids(db, space, UUID(strat["id"]), eval_res["as_of"])
        prev_set, cur_set = set(prev_ids), set(cur_ids)
        added = [x for x in cur_ids if x not in prev_set] if prev_ids else []
        dropped = [x for x in prev_ids if x not in cur_set] if prev_ids else []

        digest_payload = dict(
            as_of=eval_res["as_of"],
            strategy_id=strat["id"],
            strategy_name=strat["name"],
            strategy_kind=strat["kind"],
            universe_size=eval_res["universe_size"],
            top_n=eval_res["top_n"],
            signals=eval_res["signals"],
            added=added,
            dropped=dropped,
            deployments_triggered=deployments_triggered,
        )

        webhook_results: list[dict] = []
        if push_webhook:
            webhook_results = alert_webhooks.dispatch_digest(db, space, digest_payload, opener=opener)

        saved = db.execute(
            text("""
                INSERT INTO daily_signal_digests
                    (workspace_id, owner_id, as_of, strategy_id, strategy_name, strategy_kind,
                     universe_size, top_n, signals, added, dropped, deployments_triggered,
                     webhook_results, status)
                VALUES
                    (:space, :user, CAST(:as_of AS date), :sid, :sname, :skind,
                     :usize, :top_n, CAST(:signals AS jsonb), CAST(:added AS jsonb),
                     CAST(:dropped AS jsonb), CAST(:deps AS jsonb),
                     CAST(:wh AS jsonb), :status)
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
