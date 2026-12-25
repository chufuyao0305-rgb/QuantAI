"""Market regime indicator & dynamic position sizing powered by the local PIT lake.

Computes A-share market breadth, turnover level, SW L1 sector rotation (top/bottom 3),
and a deterministic 0-100 regime score that maps to actionable target equity exposure:
- bull     (>= 68): 95% target position (5% cash buffer)
- neutral  (48-67): 75% target position (25% cash buffer)
- cautious (32-47): 50% target position (50% cash buffer)
- bear     (<  32): 30% target position (70% cash buffer)
"""
from __future__ import annotations

import logging
import math

LOG = logging.getLogger(__name__)

REGIME_LEVELS = (
    (68, "bull", "多头强势", 95.0, 0.05),
    (48, "neutral", "震荡均衡", 75.0, 0.25),
    (32, "cautious", "偏弱防守", 50.0, 0.50),
    (0, "bear", "弱势空头", 30.0, 0.70),
)


def compute_market_regime(overview: dict) -> dict:
    """Compute market regime score, breadth digest, SW sector rotation, and suggested position."""
    breadth = overview.get("breadth") or {}
    sectors = [s for s in (overview.get("sectors") or []) if s.get("industry") and s.get("industry") != "UNKNOWN"]

    active = max(1, int(breadth.get("active_count") or 0))
    adv = int(breadth.get("advancers") or 0)
    dec = int(breadth.get("decliners") or 0)
    unch = int(breadth.get("unchanged") or 0)
    gain_5 = int(breadth.get("gain_over_5pct") or 0)
    loss_5 = int(breadth.get("loss_over_5pct") or 0)
    avg_ret_1 = breadth.get("avg_return_1")
    total_turnover = float(breadth.get("total_turnover") or 0.0)
    turnover_yi = round(total_turnover / 1e8, 1)

    adv_ratio = adv / active
    panic_ratio = loss_5 / active
    euphoria_ratio = gain_5 / active

    # Weighted 20-day trend across SW L1 sectors (already computed from PIT lake bars)
    w_sum = 0.0
    w_cnt = 0
    for s in sectors:
        r20 = s.get("avg_return_20")
        cnt = int(s.get("count") or 0)
        if r20 is not None and math.isfinite(float(r20)) and cnt > 0:
            w_sum += float(r20) * cnt
            w_cnt += cnt
    avg_ret_20 = (w_sum / w_cnt) if w_cnt > 0 else 0.0

    # 1) Breadth component (0..40): centered at 50% advancers -> 20 pts
    breadth_score = max(0.0, min(40.0, adv_ratio * 40.0))
    # 2) 20-day medium-term trend component (0..35): -10% -> 0, 0% -> 17.5, +10% -> 35
    trend_score = max(0.0, min(35.0, (avg_ret_20 + 0.10) / 0.20 * 35.0))
    # 3) Liquidity / turnover level (0..15): 5000亿 -> 5, 10000亿 -> 10, >=15000亿 -> 15
    liq_score = max(0.0, min(15.0, turnover_yi / 1000.0))
    # 4) Tail risk adjustment (-10..+10): reward strong gainers, penalize heavy >5% drops
    tail_score = max(-10.0, min(10.0, (euphoria_ratio - panic_ratio * 1.4) * 120.0))

    score = round(max(0.0, min(100.0, breadth_score + trend_score + liq_score + tail_score)), 1)

    regime = "bear"
    label = "弱势空头"
    suggested_pos = 30.0
    suggested_cash_buffer = 0.70
    for floor, r_key, r_lbl, pos_pct, cbuf in REGIME_LEVELS:
        if score >= floor:
            regime, label, suggested_pos, suggested_cash_buffer = r_key, r_lbl, pos_pct, cbuf
            break

    ranked_sectors = [s for s in sectors if s.get("avg_return_1") is not None]
    ranked_sectors.sort(key=lambda s: float(s["avg_return_1"]), reverse=True)

    def _fmt_sec(s: dict) -> dict:
        return dict(
            industry=s["industry"],
            avg_return_1_pct=round(float(s["avg_return_1"]) * 100.0, 2),
            avg_return_20_pct=round(float(s["avg_return_20"]) * 100.0, 2) if s.get("avg_return_20") is not None else None,
            advancers=int(s.get("advancers") or 0),
            decliners=int(s.get("decliners") or 0),
        )

    top_sectors = [_fmt_sec(s) for s in ranked_sectors[:3]]
    bottom_sectors = [_fmt_sec(s) for s in reversed(ranked_sectors[-3:])] if len(ranked_sectors) >= 3 else []

    top_txt = "、".join(f"{s['industry']}({s['avg_return_1_pct']:+.2f}%)" for s in top_sectors)
    bot_txt = "、".join(f"{s['industry']}({s['avg_return_1_pct']:+.2f}%)" for s in bottom_sectors)
    summary = (
        f"市场景气度 {score:.0f}/100（{label}），建议目标总仓位 ≤ {suggested_pos:.0f}%。"
        f"上涨 {adv} / 下跌 {dec}（涨比 {adv_ratio * 100:.1f}%），两市成交约 ¥{turnover_yi:,.0f}亿，"
        f"20日均值 {avg_ret_20 * 100:+.2f}%。"
    )
    if top_txt:
        summary += f" 领涨：{top_txt}；"
    if bot_txt:
        summary += f" 领跌：{bot_txt}。"

    return dict(
        as_of=overview.get("as_of"),
        regime=regime,
        label=label,
        score=score,
        suggested_position_pct=suggested_pos,
        suggested_cash_buffer=suggested_cash_buffer,
        breadth=dict(
            active_count=active,
            advancers=adv,
            decliners=dec,
            unchanged=unch,
            adv_ratio_pct=round(adv_ratio * 100.0, 1),
            gain_over_5pct=gain_5,
            loss_over_5pct=loss_5,
            avg_return_1_pct=round(float(avg_ret_1) * 100.0, 2) if avg_ret_1 is not None else None,
            avg_return_20_pct=round(avg_ret_20 * 100.0, 2),
            turnover_yi=turnover_yi,
        ),
        components=dict(
            breadth_score=round(breadth_score, 1),
            trend_score=round(trend_score, 1),
            liquidity_score=round(liq_score, 1),
            tail_score=round(tail_score, 1),
        ),
        top_sectors=top_sectors,
        bottom_sectors=bottom_sectors,
        summary=summary,
    )


def get_market_regime(as_of: str | None = None) -> dict | None:
    """Fetch full-market overview from the local PIT lake and compute today's regime indicator."""
    try:
        from datetime import date as _date
        import market_overview
        as_of_dt = _date.fromisoformat(str(as_of)[:10]) if as_of else None
        overview = market_overview.lake_overview(as_of=as_of_dt, top_n=5)
        if not overview or not (overview.get("breadth") or {}).get("active_count"):
            return None
        return compute_market_regime(overview)
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Failed to compute market regime: %s", exc)
        return None
