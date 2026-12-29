"""Weekly paper-trading performance & attribution review report.

Replays each user paper account's immutable `paper_ledger` across the lookback window
(default 5 trading sessions), computes weekly & cumulative return, HS300 benchmark alpha,
current drawdown, top/bottom stock PnL contributors, and SW L1 industry exposure.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal as D
import logging
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import text

import alert_webhooks

LOG = logging.getLogger(__name__)
SH_TZ = ZoneInfo("Asia/Shanghai")


class WeeklyReviewRequest(BaseModel, extra="forbid"):
    lookback_sessions: int = Field(default=5, ge=1, le=30)
    benchmark_code: str = Field(default="000300", pattern=r"^(000300|000905|000016|000852)$")
    push_webhook: bool = True
    include_ai_summary: bool = False


_AI_WEEKLY_SYSTEM_PROMPT = (
    "你是 QuantAI 量化投研复盘助手。仅依据输入 JSON 中的模拟盘账本与大盘择时数据，输出简洁中文周度复盘点评，"
    "严禁编造任何未出现的股票代码、收益率或回撤数字，不构成投资建议。"
    "严格返回 JSON 对象，字段：headline（字符串，<=45字）、highlights（字符串数组，2-3条，每条<=55字）、"
    "next_week_focus（字符串数组，1-2条，每条<=55字）。"
)


def _offline_ai_commentary(report: dict) -> dict:
    """Deterministic Chinese weekly commentary anchored strictly on observed ledger metrics."""
    accts = report.get("accounts") or []
    regime = report.get("market_regime") or {}
    timing = regime.get("timing") if isinstance(regime.get("timing"), dict) else None

    if not accts:
        return dict(
            mode="offline_fallback",
            headline="本周暂无活跃模拟盘账户记录，建议完成策略部署后跟踪归因。",
            highlights=["当前工作区无模拟盘持仓或交易记录。"],
            next_week_focus=["确认盘后策略信号与模拟盘绑定后观察下周表现。"],
        )

    avg_wk = sum(float(a.get("week_return_pct") or 0.0) for a in accts) / len(accts)
    alphas = [float(a["alpha_pct"]) for a in accts if a.get("alpha_pct") is not None]
    avg_alpha = (sum(alphas) / len(alphas)) if alphas else None
    max_dd = max(float(a.get("drawdown_pct") or 0.0) for a in accts)
    best = max(accts, key=lambda a: float(a.get("week_return_pct") or 0.0))

    alpha_note = f"、平均超额 {avg_alpha:+.2f}%" if avg_alpha is not None else ""
    headline = f"本周 {len(accts)} 个模拟盘平均收益 {avg_wk:+.2f}%{alpha_note}，最大回撤 {max_dd:.2f}%。"

    highlights = [
        f"领跑账户「{best.get('account_name')}」本周 {float(best.get('week_return_pct') or 0.0):+.2f}%（仓位 {float(best.get('position_ratio_pct') or 0.0):.0f}%）。",
    ]
    if max_dd >= 8.0:
        highlights.append(f"风险提示：最高回撤达 {max_dd:.2f}%，建议核查持仓集中度与止损纪律。")
    else:
        highlights.append(f"回撤控制平稳（最高 {max_dd:.2f}%），账本与仓位运行正常。")

    if timing and timing.get("target_position_pct") is not None:
        t_pos = float(timing["target_position_pct"])
        highlights.append(
            f"慢变量择时目标仓位 {t_pos:.0f}%（PE5Y {float(timing.get('pe_5y_pct') or 0.0):.0f}% / {timing.get('valuation_label') or '中性'}）。"
        )
        next_focus = [
            f"下周优先对齐慢变量择时仓位上限（{t_pos:.0f}%），避免在估值偏高区间过度加仓。",
            "结合盘后调仓手数清单与盘中止损线执行纪律，不构成投资建议。",
        ]
    else:
        next_focus = ["下周持续跟踪高贡献行业与拖累个股，按既定策略纪律执行（仅作研究参考）。"]

    return dict(
        mode="offline_fallback",
        headline=headline,
        highlights=highlights[:3],
        next_week_focus=next_focus[:2],
    )


def build_ai_commentary(report: dict, *, db=None, use_live: bool = True, space=None, user=None) -> dict:
    """Generate structured Chinese weekly review commentary via DeepSeek with safe offline fallback."""
    if not use_live:
        return _offline_ai_commentary(report)
    try:
        import strategy_ai_draft

        compact_payload = dict(
            generated_at=report.get("generated_at"),
            benchmark_code=report.get("benchmark_code"),
            lookback_sessions=report.get("lookback_sessions"),
            market_regime=(
                {
                    "label": (report.get("market_regime") or {}).get("label"),
                    "score": (report.get("market_regime") or {}).get("score"),
                    "timing": (report.get("market_regime") or {}).get("timing"),
                }
                if isinstance(report.get("market_regime"), dict)
                else None
            ),
            accounts=[
                {
                    "name": a.get("account_name"),
                    "week_return_pct": a.get("week_return_pct"),
                    "alpha_pct": a.get("alpha_pct"),
                    "cum_return_pct": a.get("cum_return_pct"),
                    "drawdown_pct": a.get("drawdown_pct"),
                    "position_ratio_pct": a.get("position_ratio_pct"),
                    "top_contributors": [
                        {"code": x.get("instrument_id"), "name": x.get("name"), "ret_pct": x.get("period_return_pct")}
                        for x in (a.get("top_contributors") or [])[:2]
                    ],
                    "bottom_contributors": [
                        {"code": x.get("instrument_id"), "name": x.get("name"), "ret_pct": x.get("period_return_pct")}
                        for x in (a.get("bottom_contributors") or [])[:2]
                    ],
                }
                for a in (report.get("accounts") or [])[:5]
            ],
        )
        parsed, usage, cost = strategy_ai_draft._call_deepseek_json(
            _AI_WEEKLY_SYSTEM_PROMPT, compact_payload, db=db, space=space, user=user, source="weekly_review"
        )
        headline = str(parsed.get("headline") or "").strip()
        highlights = [str(x).strip() for x in (parsed.get("highlights") or []) if str(x).strip()][:3]
        next_focus = [str(x).strip() for x in (parsed.get("next_week_focus") or []) if str(x).strip()][:2]
        if not headline:
            raise ValueError("AI_EMPTY_HEADLINE")
        return dict(
            mode="deepseek_live",
            headline=headline[:80],
            highlights=[h[:90] for h in highlights],
            next_week_focus=[n[:90] for n in next_focus],
            usage=usage,
            cost_cny=cost,
        )
    except Exception as exc:  # noqa: BLE001
        LOG.info("Weekly review AI live commentary fell back to offline rules: %s", exc)
        fb = _offline_ai_commentary(report)
        fb["fallback_reason"] = str(exc)[:80]
        return fb


def _benchmark_period_return(benchmark_code: str, start_date: str, end_date: str) -> float | None:
    """Compute benchmark return (%) between start_date and end_date from local CSI cache."""
    if not start_date or not end_date or start_date >= end_date:
        return None
    try:
        import official_market_data as omd
        rows = omd.load_benchmark_daily(benchmark_code)
        if not rows:
            return None
        by_date = sorted(
            ((str(r.get("trade_date") or r.get("date") or "")[:10], float(r["close"])) for r in rows if r.get("close")),
            key=lambda x: x[0],
        )
        start_c = None
        end_c = None
        for dt, c in by_date:
            if dt <= start_date:
                start_c = c
            if dt <= end_date:
                end_c = c
        if start_c and end_c and start_c > 0:
            return round((end_c / start_c - 1.0) * 100.0, 2)
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Benchmark return lookup skipped: %s", exc)
    return None


def summarize_account(
    account_row,
    entries: list[dict],
    *,
    lookback_sessions: int = 5,
    benchmark_code: str = "000300",
    industry_lookup=None,
    name_lookup: dict[str, str] | None = None,
) -> dict:
    """Pure deterministic weekly attribution summary for one paper account."""
    snapshot = account_row.snapshot or {}
    dates = snapshot.get("dates") or []
    bars = snapshot.get("bars") or []
    cur_s = int(account_row.session)
    init_cash = D(str(account_row.initial_cash))

    marks_by_date: dict[str, dict[str, D]] = defaultdict(dict)
    for b in bars:
        marks_by_date[str(b["date"])[:10]][str(b["instrument_id"])] = D(str(b["close"]))

    cash = D(0)
    held: dict[str, int] = defaultdict(int)
    avg_cost: dict[str, D] = {}
    session_equities: dict[int, D] = {0: init_cash}
    session_positions: dict[int, dict[str, int]] = {0: {}}

    for p in entries:
        c_delta = D(str(p.get("cash_delta") or 0))
        q_delta = int(p.get("quantity_delta") or 0)
        inst = p.get("instrument")
        cash += c_delta
        if inst and q_delta != 0:
            prev_q = held[inst]
            new_q = prev_q + q_delta
            if q_delta > 0:
                trade_cost = abs(c_delta)
                prev_val = avg_cost.get(inst, D(0)) * prev_q
                avg_cost[inst] = (prev_val + trade_cost) / D(new_q) if new_q > 0 else D(0)
            held[inst] = new_q
            if new_q <= 0:
                avg_cost.pop(inst, None)
        if p.get("kind") == "session_close":
            s = int(p["session"])
            if 0 <= s < len(dates):
                day_marks = marks_by_date.get(str(dates[s])[:10], {})
                eq = cash + sum(D(q) * day_marks.get(i, D(0)) for i, q in held.items() if q > 0)
                session_equities[s] = eq
                session_positions[s] = {i: q for i, q in held.items() if q > 0}

    cur_date = str(dates[cur_s])[:10] if 0 <= cur_s < len(dates) else ""
    cur_marks = marks_by_date.get(cur_date, {})
    cur_pos = {i: q for i, q in held.items() if q > 0}
    cur_equity = cash + sum(D(q) * cur_marks.get(i, D(0)) for i, q in cur_pos.items())
    session_equities[cur_s] = cur_equity

    base_s = max(0, cur_s - max(1, int(lookback_sessions)))
    base_date = str(dates[base_s])[:10] if 0 <= base_s < len(dates) else ""
    base_equity = session_equities.get(base_s, init_cash)
    base_marks = marks_by_date.get(base_date, {})

    peak_equity = max((eq for s, eq in session_equities.items() if s <= cur_s), default=init_cash)
    drawdown_pct = float(max(D(0), (peak_equity - cur_equity) / peak_equity) * D(100)) if peak_equity > 0 else 0.0
    cum_return_pct = float((cur_equity / init_cash - D(1)) * D(100)) if init_cash > 0 else 0.0
    week_return_pct = float((cur_equity / base_equity - D(1)) * D(100)) if base_equity > 0 else 0.0

    bench_ret_pct = _benchmark_period_return(benchmark_code, base_date, cur_date)
    alpha_pct = round(week_return_pct - bench_ret_pct, 2) if bench_ret_pct is not None else None

    # Per-stock contribution (period mark-to-market change or unrealized PnL vs avg cost)
    names = name_lookup or {}
    contributors: list[dict] = []
    sector_mv: dict[str, float] = defaultdict(float)
    total_mv = 0.0
    winners = 0
    for inst, qty in cur_pos.items():
        cur_p = float(cur_marks.get(inst, D(0)))
        mv = qty * cur_p
        total_mv += mv
        ref_p = float(base_marks.get(inst) or avg_cost.get(inst) or cur_p)
        pnl = (cur_p - ref_p) * qty
        ret_pct = ((cur_p / ref_p - 1.0) * 100.0) if ref_p > 0 else 0.0
        cost_p = float(avg_cost.get(inst) or ref_p)
        if cur_p >= cost_p:
            winners += 1
        ind = ""
        if industry_lookup is not None:
            try:
                ind = str(industry_lookup(inst, None) or "")
            except Exception:
                ind = ""
        if ind and ind.upper() != "UNKNOWN":
            sector_mv[ind] += mv
        contributors.append(dict(
            instrument_id=inst,
            name=names.get(inst) or "",
            industry=ind,
            quantity=qty,
            price=round(cur_p, 4),
            market_value=round(mv, 2),
            period_pnl=round(pnl, 2),
            period_return_pct=round(ret_pct, 2),
            contribution_pct=round((pnl / float(base_equity)) * 100.0, 2) if base_equity > 0 else 0.0,
        ))

    contributors.sort(key=lambda c: c["period_pnl"], reverse=True)
    top_contributors = [c for c in contributors if c["period_pnl"] > 0][:3]
    bottom_contributors = [c for c in reversed(contributors) if c["period_pnl"] < 0][:3]

    sector_exposure = []
    if float(cur_equity) > 0:
        for ind, mv in sorted(sector_mv.items(), key=lambda kv: -kv[1])[:5]:
            sector_exposure.append(dict(
                industry=ind,
                weight_pct=round((mv / float(cur_equity)) * 100.0, 1),
            ))

    position_ratio_pct = round((total_mv / float(cur_equity)) * 100.0, 1) if cur_equity > 0 else 0.0
    win_rate_pct = round((winners / len(cur_pos)) * 100.0, 1) if cur_pos else None

    return dict(
        account_id=str(account_row.id),
        account_name=account_row.name,
        period_start=base_date,
        period_end=cur_date,
        sessions_in_period=max(0, cur_s - base_s),
        equity=round(float(cur_equity), 2),
        initial_cash=round(float(init_cash), 2),
        position_ratio_pct=position_ratio_pct,
        holdings_count=len(cur_pos),
        win_rate_pct=win_rate_pct,
        week_return_pct=round(week_return_pct, 2),
        cum_return_pct=round(cum_return_pct, 2),
        drawdown_pct=round(drawdown_pct, 2),
        benchmark_code=benchmark_code,
        benchmark_return_pct=bench_ret_pct,
        alpha_pct=alpha_pct,
        top_contributors=top_contributors,
        bottom_contributors=bottom_contributors,
        sector_exposure=sector_exposure,
    )


def generate_weekly_review(
    db,
    space,
    user,
    *,
    lookback_sessions: int = 5,
    benchmark_code: str = "000300",
    push_webhook: bool = False,
    include_ai_summary: bool = False,
    opener=None,
) -> dict:
    """Build weekly attribution review across all paper accounts of this user, optionally pushing webhook."""
    accounts = db.execute(
        text("""
            SELECT * FROM paper_accounts
            WHERE workspace_id=:s AND owner_id=:u
            ORDER BY created_at DESC LIMIT 20
        """),
        dict(s=space, u=user),
    ).all()

    ind_lookup = None
    try:
        import official_market_data as omd
        ind_lookup = omd.get_cached_industry_lookup()
    except Exception:
        ind_lookup = None

    name_lookup: dict[str, str] = {}
    try:
        import pit_lake_engine
        snap = pit_lake_engine.query_lake_cross_section(limit=6000)
        for row in snap.get("items") or []:
            if row.get("instrument_id") and row.get("name"):
                name_lookup[str(row["instrument_id"])] = str(row["name"])
    except Exception:
        pass

    summaries: list[dict] = []
    for acct in accounts:
        snapshot = acct.snapshot or {}
        if isinstance(snapshot, str):
            import json
            snapshot = json.loads(snapshot)
        if snapshot.get("synthetic", True) or (snapshot.get("mode") or "replay") != "forward":
            continue
        rows = db.execute(
            text("SELECT payload FROM paper_ledger WHERE account_id=:id ORDER BY seq"),
            dict(id=acct.id),
        ).all()
        entries = [r.payload for r in rows]
        summaries.append(
            summarize_account(
                acct,
                entries,
                lookback_sessions=lookback_sessions,
                benchmark_code=benchmark_code,
                industry_lookup=ind_lookup,
                name_lookup=name_lookup,
            )
        )

    import market_regime
    regime = market_regime.get_market_regime()
    generated_at = datetime.now(SH_TZ).strftime("%Y-%m-%d %H:%M")

    report = dict(
        generated_at=generated_at,
        lookback_sessions=lookback_sessions,
        benchmark_code=benchmark_code,
        account_count=len(summaries),
        accounts=summaries,
        market_regime=regime,
    )

    if include_ai_summary:
        report["ai_commentary"] = build_ai_commentary(report, db=db, use_live=True, space=space, user=user)

    webhook_results: list[dict] = []
    if push_webhook and summaries:
        webhook_results = alert_webhooks.dispatch_weekly_review(db, space, report, opener=opener)
    report["webhook_results"] = webhook_results
    return report
