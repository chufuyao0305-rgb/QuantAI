"""Market regime indicator & validated slow-variable timing signal.

Two clearly separated layers:
1. Descriptive market breadth & SW L1 sector rotation from the local PIT lake
   (0-100 breadth/momentum score, descriptive only — never drives position sizing).
2. Validated slow-variable timing model (`Guard(PE_5Y) + SlowTrend_Ens5`, weekly-anchored):
   - Backtested over 11 years (2016-2026, IS 2016-2021 / OOS 2022-2026) across
     HS300, CSI500, SSE50, and CSI1000 (+2.36%/yr mean alpha vs same-weight static
     with weekly rebalance, 4/4 positive IS & OOS, broad parameter plateau).
   - Combines 5 slow trend indicators (MA120/200/250 + MOM120/240) with 5-year rolling
     PE_TTM valuation guardrails (cheap <25% -> >=60% floor; expensive >75% -> <=70% cap),
     weekly anchor to keep turnover ~3.3x/yr, and hard [0%, 95%] equity position bounds
     (no forced equity floor; 5% cash buffer at the cap).
"""
from __future__ import annotations

from datetime import date as _date
import logging
import math
import os
from pathlib import Path
import threading
import time

LOG = logging.getLogger(__name__)

_REGIME_CACHE_TTL = float(os.environ.get("QUANTAI_REGIME_CACHE_TTL_SEC", "3600"))
_regime_lock = threading.Lock()
_regime_cache: dict[tuple, tuple[float, dict]] = {}


def clear_cache() -> None:
    with _regime_lock:
        _regime_cache.clear()

TIMING_BENCHMARKS = (("000300", "沪深300"), ("000905", "中证500"))
TIMING_MIN_EQUITY_POS = 0.0    # No forced equity floor (validated by 11y backtest: 0..95% outperforms 25..95%)
TIMING_MAX_EQUITY_POS = 0.95   # Maximum equity position cap (keeps 5% cash buffer)
PE_LOOKBACK_DAYS = 1210        # ~5 trading years
PE_MIN_PERIODS = 240
PE_CHEAP_PCT = 0.25
PE_EXPENSIVE_PCT = 0.75
PE_CHEAP_FLOOR = 0.60
PE_EXPENSIVE_CAP = 0.70

REGIME_LEVELS = (
    (68, "bull", "多头强势"),
    (48, "neutral", "震荡均衡"),
    (32, "cautious", "偏弱防守"),
    (0, "bear", "弱势空头"),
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
    for floor, r_key, r_lbl in REGIME_LEVELS:
        if score >= floor:
            regime, label = r_key, r_lbl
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
        f"市场景气度 {score:.0f}/100（{label}）。"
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


def _eval_index_at(bars: list[dict], idx: int) -> dict | None:
    """Evaluate Guard(PE_5Y) + SlowTrend_Ens5 strictly using bars[0..idx] (zero lookahead)."""
    if idx < 249 or idx >= len(bars):
        return None
    cur = bars[idx]
    close = cur.get("close")
    if close is None or float(close) <= 0:
        return None
    c = float(close)
    closes = [float(b["close"]) for b in bars[idx - 249: idx + 1]]
    ma120 = sum(closes[-120:]) / 120.0
    ma200 = sum(closes[-200:]) / 200.0
    ma250 = sum(closes) / 250.0
    c_120 = float(bars[idx - 120]["close"])
    c_240 = float(bars[idx - 240]["close"])

    trend_flags = {
        "above_ma120": c > ma120,
        "above_ma200": c > ma200,
        "above_ma250": c > ma250,
        "mom_120_pos": c > c_120,
        "mom_240_pos": c > c_240,
    }
    slow_trend = sum(1.0 for v in trend_flags.values() if v) / 5.0

    # 5-year rolling PE_TTM percentile (strictly backward-looking)
    pe_start = max(0, idx - PE_LOOKBACK_DAYS + 1)
    pe_hist = [float(b["pe_ttm"]) for b in bars[pe_start: idx + 1] if b.get("pe_ttm") is not None and float(b["pe_ttm"]) > 0]
    cur_pe = float(cur["pe_ttm"]) if (cur.get("pe_ttm") is not None and float(cur["pe_ttm"]) > 0) else None
    if cur_pe is not None and len(pe_hist) >= PE_MIN_PERIODS:
        # Rank percentile (same convention as pandas rank(pct=True))
        le_cnt = sum(1 for x in pe_hist if x <= cur_pe)
        pe_pct = le_cnt / float(len(pe_hist))
    else:
        pe_pct = 0.5

    if pe_pct < PE_CHEAP_PCT:
        raw_target = max(slow_trend, PE_CHEAP_FLOOR)
        zone = "cheap"
        zone_label = "低估托底区"
    elif pe_pct > PE_EXPENSIVE_PCT:
        raw_target = min(slow_trend, PE_EXPENSIVE_CAP)
        zone = "expensive"
        zone_label = "高估风控区"
    else:
        raw_target = slow_trend
        zone = "neutral"
        zone_label = "中性估值区"

    return dict(
        date=str(cur.get("date") or "")[:10],
        close=round(c, 2),
        pe_ttm=round(cur_pe, 2) if cur_pe is not None else None,
        pe_5y_pct=round(pe_pct * 100.0, 1),
        valuation_zone=zone,
        valuation_label=zone_label,
        slow_trend_pct=round(slow_trend * 100.0, 1),
        trend_flags=trend_flags,
        raw_target_pct=round(raw_target * 100.0, 1),
    )


def _find_weekly_anchor_idx(bars: list[dict], end_idx: int) -> int:
    """Pick the last trading day of the prior ISO week (weekly rebalance anchor).

    Keeps the active target position stable within each calendar week (~3.3x/yr turnover).
    Falls back to `end_idx` if no prior-week bar with sufficient history exists.
    """
    end_dt = _date.fromisoformat(str(bars[end_idx]["date"])[:10])
    cur_week = end_dt.isocalendar()[:2]
    for j in range(end_idx - 1, 248, -1):
        d = _date.fromisoformat(str(bars[j]["date"])[:10])
        if d.isocalendar()[:2] != cur_week:
            return j
    return end_idx


def compute_index_timing(bars: list[dict], as_of: str | None = None, *, weekly_anchor: bool = True) -> dict | None:
    """Compute slow-variable timing signal for a single index bar series."""
    ordered = sorted(
        (b for b in (bars or []) if b.get("date") and b.get("close") is not None and float(b["close"]) > 0),
        key=lambda b: str(b["date"])[:10],
    )
    if as_of:
        cutoff = str(as_of)[:10]
        ordered = [b for b in ordered if str(b["date"])[:10] <= cutoff]
    if len(ordered) < 250:
        return None
    end_idx = len(ordered) - 1
    spot = _eval_index_at(ordered, end_idx)
    if not spot:
        return None
    anchor_idx = _find_weekly_anchor_idx(ordered, end_idx) if weekly_anchor else end_idx
    anchored = _eval_index_at(ordered, anchor_idx) or spot
    return dict(
        as_of=spot["date"],
        anchor_date=anchored["date"],
        close=spot["close"],
        pe_ttm=spot["pe_ttm"],
        pe_5y_pct=spot["pe_5y_pct"],
        valuation_zone=spot["valuation_zone"],
        valuation_label=spot["valuation_label"],
        slow_trend_pct=spot["slow_trend_pct"],
        spot_target_pct=spot["raw_target_pct"],
        anchored_target_pct=anchored["raw_target_pct"],
        anchored_pe_5y_pct=anchored["pe_5y_pct"],
        anchored_slow_trend_pct=anchored["slow_trend_pct"],
    )


def compute_slow_timing(
    as_of: str | None = None,
    *,
    benchmarks: tuple[tuple[str, str], ...] = TIMING_BENCHMARKS,
    root: str | Path | None = None,
    weekly_anchor: bool = True,
) -> dict | None:
    """Compute composite HS300+CSI500 slow-variable timing signal with [0%, 95%] equity bounds."""
    import official_market_data as omd

    per_index: list[dict] = []
    for code, name in benchmarks:
        bars = omd.load_benchmark_daily(code, root=root)
        res = compute_index_timing(bars, as_of=as_of, weekly_anchor=weekly_anchor)
        if res:
            per_index.append(dict(code=code, name=name, **res))
    if not per_index:
        return None

    avg_anchored = sum(x["anchored_target_pct"] for x in per_index) / (100.0 * len(per_index))
    avg_spot = sum(x["spot_target_pct"] for x in per_index) / (100.0 * len(per_index))
    avg_trend = sum(x["slow_trend_pct"] for x in per_index) / len(per_index)
    avg_pe_pct = sum(x["pe_5y_pct"] for x in per_index) / len(per_index)

    effective_pos = max(TIMING_MIN_EQUITY_POS, min(TIMING_MAX_EQUITY_POS, avg_anchored))
    cash_buf = round(1.0 - effective_pos, 4)

    floor_triggered = TIMING_MIN_EQUITY_POS > 0.0 and avg_anchored < TIMING_MIN_EQUITY_POS
    cap_triggered = avg_anchored > TIMING_MAX_EQUITY_POS
    if avg_pe_pct < PE_CHEAP_PCT * 100.0:
        val_zone, val_lbl = "cheap", "低估托底区"
    elif avg_pe_pct > PE_EXPENSIVE_PCT * 100.0:
        val_zone, val_lbl = "expensive", "高估风控区"
    else:
        val_zone, val_lbl = "neutral", "中性估值区"

    names_str = "/".join(x["name"] for x in per_index)
    bound_note = (
        f"触发{int(TIMING_MIN_EQUITY_POS * 100)}%底仓保护"
        if floor_triggered
        else (
            f"保留{int(round((1.0 - TIMING_MAX_EQUITY_POS) * 100))}%现金缓冲"
            if cap_triggered
            else ("空仓防守" if effective_pos <= 0.0 else "区间内自然生效")
        )
    )
    anchor_date = max(x["anchor_date"] for x in per_index)
    rationale = (
        f"{names_str}慢趋势 {avg_trend:.0f}% · PE 5年分位 {avg_pe_pct:.1f}%（{val_lbl}）· "
        f"周频锚定({anchor_date})目标 {avg_anchored * 100:.0f}% → 执行仓位 {effective_pos * 100:.0f}%（{bound_note}）"
    )

    return dict(
        model="Guard(PE_5Y)+SlowTrend_Ens5",
        rebalance_freq="weekly" if weekly_anchor else "daily",
        anchor_date=anchor_date,
        target_position_pct=round(effective_pos * 100.0, 1),
        cash_buffer_ratio=cash_buf,
        raw_anchored_position_pct=round(avg_anchored * 100.0, 1),
        spot_position_pct=round(avg_spot * 100.0, 1),
        min_floor_pct=round(TIMING_MIN_EQUITY_POS * 100.0, 1),
        max_cap_pct=round(TIMING_MAX_EQUITY_POS * 100.0, 1),
        floor_triggered=floor_triggered,
        cap_triggered=cap_triggered,
        bound_note=bound_note,
        slow_trend_pct=round(avg_trend, 1),
        pe_5y_pct=round(avg_pe_pct, 1),
        valuation_zone=val_zone,
        valuation_label=val_lbl,
        rationale=rationale,
        indices=per_index,
    )


def get_market_regime(as_of: str | None = None) -> dict | None:
    """Fetch full-market overview from the local PIT lake and attach slow-variable timing signal."""
    try:
        import market_overview
        import pit_lake
        import pit_lake_engine

        as_of_key = str(as_of)[:10] if as_of else None
        root = pit_lake.lake_root()
        sig = pit_lake_engine._lake_signature(root)
        cache_key = (str(root), sig, as_of_key)
        if _REGIME_CACHE_TTL > 0:
            with _regime_lock:
                cached = _regime_cache.get(cache_key)
                if cached is not None and (time.monotonic() - cached[0]) < _REGIME_CACHE_TTL:
                    return cached[1]

        as_of_dt = _date.fromisoformat(as_of_key) if as_of_key else None
        overview = market_overview.lake_overview(as_of=as_of_dt, top_n=5)
        if not overview or not (overview.get("breadth") or {}).get("active_count"):
            return None
        res = compute_market_regime(overview)
        try:
            timing = compute_slow_timing(as_of=res.get("as_of") or as_of_key)
            if timing:
                res["timing"] = timing
        except Exception as t_exc:  # noqa: BLE001
            LOG.warning("Failed to compute slow timing signal: %s", t_exc)

        if _REGIME_CACHE_TTL > 0:
            with _regime_lock:
                if len(_regime_cache) > 64:
                    _regime_cache.clear()
                _regime_cache[cache_key] = (time.monotonic(), res)
        return res
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Failed to compute market regime: %s", exc)
        return None


def build_slow_timing_schedule(
    dates: list[str],
    *,
    benchmarks: tuple[tuple[str, str], ...] = TIMING_BENCHMARKS,
    root: str | Path | None = None,
    weekly_anchor: bool = True,
    benchmark_bars_override: dict[str, list[dict]] | None = None,
) -> dict[str, float]:
    """Build a strictly causal `{as_of_date: target_equity_ratio}` map for backtesting.

    For each date `d` in `dates`, computes the composite slow-variable timing equity ratio
    using only index bars on or before `d` (so a backtest at session `t` uses `dates[t-1]`).
    Returns values in `[TIMING_MIN_EQUITY_POS, TIMING_MAX_EQUITY_POS]`.
    """
    if benchmark_bars_override is not None:
        raw_series = {
            code: sorted(
                (b for b in (bars or []) if b.get("date") and b.get("close") is not None and float(b["close"]) > 0),
                key=lambda b: str(b["date"])[:10],
            )
            for code, bars in benchmark_bars_override.items()
        }
    else:
        import official_market_data as omd
        raw_series = {}
        for code, _ in benchmarks:
            bars = omd.load_benchmark_daily(code, root=root)
            if bars:
                raw_series[code] = sorted(
                    (b for b in bars if b.get("date") and b.get("close") is not None and float(b["close"]) > 0),
                    key=lambda b: str(b["date"])[:10],
                )

    if not raw_series:
        return {}

    # Pre-index each series' dates for O(log N) prefix lookup
    from bisect import bisect_right
    date_index = {code: [str(b["date"])[:10] for b in bars] for code, bars in raw_series.items()}
    eval_cache: dict[tuple[str, int], dict | None] = {}

    def _eval_cached(code: str, idx: int) -> dict | None:
        key = (code, idx)
        if key not in eval_cache:
            eval_cache[key] = _eval_index_at(raw_series[code], idx)
        return eval_cache[key]

    schedule: dict[str, float] = {}
    for raw_d in sorted({str(d)[:10] for d in dates if d}):
        vals: list[float] = []
        for code, bars in raw_series.items():
            pos = bisect_right(date_index[code], raw_d) - 1
            if pos < 249:
                continue
            target_idx = _find_weekly_anchor_idx(bars, pos) if weekly_anchor else pos
            ev = _eval_cached(code, target_idx) or _eval_cached(code, pos)
            if ev is not None:
                vals.append(float(ev["raw_target_pct"]) / 100.0)
        if vals:
            avg_pos = sum(vals) / len(vals)
            eff = max(TIMING_MIN_EQUITY_POS, min(TIMING_MAX_EQUITY_POS, avg_pos))
            schedule[raw_d] = round(eff, 4)
    return schedule


def compare_dsl_regime_timing(
    strategy: dict,
    dataset: dict,
    *,
    initial_cash: float = 100000.0,
    regime_timing_schedule: dict[str, float] | None = None,
) -> dict:
    """Run paired A/B DSL backtest (baseline vs slow-variable regime timing) on the same dataset."""
    import backtest_metrics
    import strategy_dsl

    base_params = dict(strategy.get("params") or {})
    base_strat = dict(strategy, params=dict(base_params, regime_timing=False))
    timed_strat = dict(strategy, params=dict(base_params, regime_timing=True))

    b_orders, b_eq, b_cash, b_blocked, _ = strategy_dsl.run_dsl(base_strat, dataset, initial_cash=initial_cash)
    t_orders, t_eq, t_cash, t_blocked, _ = strategy_dsl.run_dsl(
        timed_strat, dataset, initial_cash=initial_cash, regime_timing_schedule=regime_timing_schedule
    )

    def _summarize(orders, eq):
        m = backtest_metrics.compute(eq, orders, float(initial_cash))
        vals = m.get("values") or {}
        def _v(key, default=0.0):
            item = vals.get(key) or {}
            num = item.get("value")
            return float(num) if num is not None else float(default)
        ending = float(eq[-1]["equity"]) if eq else float(initial_cash)
        return dict(
            total_return_pct=round(_v("total_return") * 100.0, 2),
            annual_return_pct=round(_v("annual_return") * 100.0, 2),
            max_drawdown_pct=round(_v("max_drawdown") * 100.0, 2),
            sharpe=round(_v("sharpe"), 3),
            trade_count=len(orders),
            ending_equity=round(ending, 2),
        )

    base_summary = _summarize(b_orders, b_eq)
    timed_summary = _summarize(t_orders, t_eq)
    avg_cap = (
        round(sum(regime_timing_schedule.values()) / len(regime_timing_schedule) * 100.0, 1)
        if regime_timing_schedule
        else None
    )
    return dict(
        baseline=base_summary,
        with_regime_timing=timed_summary,
        delta=dict(
            total_return_pp=round(timed_summary["total_return_pct"] - base_summary["total_return_pct"], 2),
            max_drawdown_improvement_pp=round(
                abs(base_summary["max_drawdown_pct"]) - abs(timed_summary["max_drawdown_pct"]), 2
            ),
            sharpe_delta=round(timed_summary["sharpe"] - base_summary["sharpe"], 3),
            avg_timing_position_pct=avg_cap,
        ),
    )
