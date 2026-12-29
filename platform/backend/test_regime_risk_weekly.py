"""Unit tests for modules A (market regime), B (signal risk screening),
C (weekly paper attribution review), and D (intraday take-profit & auto cost stop-loss).
"""
from types import SimpleNamespace

import pytest

import alert_webhooks
import intraday_monitor
import market_regime
import signal_risk_guard
import task_schedules
import weekly_review


def test_market_regime_bull_and_bear_scoring():
    bull_overview = dict(
        as_of="2026-12-25",
        breadth=dict(
            active_count=5000,
            advancers=4100,
            decliners=800,
            unchanged=100,
            gain_over_5pct=450,
            loss_over_5pct=30,
            avg_return_1=0.021,
            total_turnover=1_600_000_000_000.0,
        ),
        sectors=[
            dict(industry="电子", count=400, advancers=360, decliners=40, avg_return_1=0.038, avg_return_20=0.09),
            dict(industry="通信", count=200, advancers=180, decliners=20, avg_return_1=0.031, avg_return_20=0.08),
            dict(industry="计算机", count=300, advancers=260, decliners=40, avg_return_1=0.025, avg_return_20=0.07),
            dict(industry="银行", count=42, advancers=20, decliners=22, avg_return_1=-0.002, avg_return_20=0.01),
        ],
    )
    bull = market_regime.compute_market_regime(bull_overview)
    assert bull["regime"] == "bull"
    assert "suggested_position_pct" not in bull and "suggested_cash_buffer" not in bull
    assert "仓位" not in bull["summary"]
    assert bull["top_sectors"][0]["industry"] == "电子"

    bear_overview = dict(
        as_of="2026-12-25",
        breadth=dict(
            active_count=5000,
            advancers=700,
            decliners=4200,
            unchanged=100,
            gain_over_5pct=20,
            loss_over_5pct=600,
            avg_return_1=-0.028,
            total_turnover=480_000_000_000.0,
        ),
        sectors=[
            dict(industry="电子", count=400, advancers=30, decliners=370, avg_return_1=-0.04, avg_return_20=-0.11),
            dict(industry="通信", count=200, advancers=20, decliners=180, avg_return_1=-0.035, avg_return_20=-0.09),
            dict(industry="公用事业", count=150, advancers=80, decliners=70, avg_return_1=0.001, avg_return_20=-0.05),
        ],
    )
    bear = market_regime.compute_market_regime(bear_overview)
    assert bear["regime"] == "bear"
    assert "suggested_position_pct" not in bear


def test_signal_risk_guard_screens_news_and_fundamentals():
    signals = [
        dict(instrument_id="CN:SH:600519", name="贵州茅台", industry="食品饮料", pe_ttm=22.0, roe=0.30, debt_to_assets=0.20),
        dict(instrument_id="CN:SZ:300502", name="新易盛", industry="通信", pe_ttm=18.0, roe=0.28, debt_to_assets=0.35),
        dict(instrument_id="CN:SH:601398", name="工商银行", industry="银行", pe_ttm=5.5, roe=0.11, debt_to_assets=0.92),
        dict(instrument_id="CN:SZ:000100", name="高负债股", industry="电子", pe_ttm=-12.0, roe=-0.05, debt_to_assets=0.89),
    ]
    news = [
        dict(title="新易盛：控股股东拟减持不超过2%公司股份", summary="", instruments=["CN:SZ:300502"], published_at="2026-12-23T18:00:00+08:00"),
        dict(title="600519 正常分红实施公告", summary="", instruments=["CN:SH:600519"], published_at="2026-12-23T18:00:00+08:00"),
    ]
    flags = signal_risk_guard.screen_candidates(signals, news)
    assert "CN:SH:600519" not in flags
    assert "CN:SH:601398" not in flags  # Banks exempt from >85% debt-to-assets rule
    assert flags["CN:SZ:300502"]["level"] == "medium"
    assert "股东减持" in flags["CN:SZ:300502"]["tags"]
    assert flags["CN:SZ:000100"]["level"] == "high"
    assert "TTM亏损" in flags["CN:SZ:000100"]["tags"]
    assert any("高负债" in t for t in flags["CN:SZ:000100"]["tags"])


def test_wecom_digest_renders_market_regime_and_risk_flags():
    payload = alert_webhooks.format_digest_payload("wecom", dict(
        as_of="2026-12-25",
        strategy_name="E1-QualityValue",
        universe_size=500,
        market_regime=dict(
            regime="neutral",
            label="震荡均衡",
            score=58.0,
            breadth=dict(advancers=2600, decliners=2300, adv_ratio_pct=52.0, turnover_yi=11200.0),
            top_sectors=[dict(industry="电子", avg_return_1_pct=2.1)],
            bottom_sectors=[dict(industry="煤炭", avg_return_1_pct=-1.4)],
            timing=dict(
                target_position_pct=60.0,
                cash_buffer_ratio=0.40,
                pe_5y_pct=18.5,
                slow_trend_pct=20.0,
                rationale="沪深300/中证500慢趋势 20% · PE 5年分位 18.5%（低估托底区）→ 执行仓位 60%",
            ),
        ),
        signals=[dict(
            instrument_id="CN:SZ:300502",
            name="新易盛",
            industry="通信",
            close=120.0,
            pe_ttm=18.0,
            roe=0.30,
            risk_flags=dict(level="medium", tags=["股东减持"]),
        )],
        rebalance_plan=dict(
            reference_equity=1_000_000.0,
            target_weight_pct=75.0,
            turnover_pct=15.0,
            est_total_cost=120.0,
            orders=[dict(
                instrument_id="CN:SZ:300502",
                name="新易盛",
                side="BUY",
                delta_qty=1000,
                notional=120000.0,
                risk_flags=dict(level="medium", tags=["股东减持"]),
            )],
        ),
    ))
    md = payload["markdown"]["content"]
    assert "大盘风向标" in md and "震荡均衡" in md and "仅作行情描述" in md
    assert "慢变量择时（周频）" in md and "**60%**" in md
    assert "⚠股东减持" in md


def test_weekly_review_summary_and_wecom_payload():
    acct = SimpleNamespace(
        id="11111111-1111-1111-1111-111111111111",
        name="D5-Brinson-Paper",
        session=2,
        initial_cash=100000.0,
        snapshot=dict(
            dates=["2026-12-21", "2026-12-23", "2026-12-25"],
            bars=[
                dict(date="2026-12-21", instrument_id="CN:SH:600519", close=100.0),
                dict(date="2026-12-23", instrument_id="CN:SH:600519", close=105.0),
                dict(date="2026-12-25", instrument_id="CN:SH:600519", close=110.0),
                dict(date="2026-12-21", instrument_id="CN:SZ:300502", close=50.0),
                dict(date="2026-12-23", instrument_id="CN:SZ:300502", close=48.0),
                dict(date="2026-12-25", instrument_id="CN:SZ:300502", close=45.0),
            ],
        ),
    )
    entries = [
        dict(kind="deposit", session=0, cash_delta="100000", quantity_delta=0, instrument=None),
        dict(kind="fill", session=0, cash_delta="-50000", quantity_delta=500, instrument="CN:SH:600519"),
        dict(kind="fill", session=0, cash_delta="-25000", quantity_delta=500, instrument="CN:SZ:300502"),
        dict(kind="session_close", session=0, cash_delta="0", quantity_delta=0, instrument=None),
        dict(kind="session_close", session=1, cash_delta="0", quantity_delta=0, instrument=None),
        dict(kind="session_close", session=2, cash_delta="0", quantity_delta=0, instrument=None),
    ]
    summary = weekly_review.summarize_account(
        acct,
        entries,
        lookback_sessions=5,
        industry_lookup=lambda inst, _: "食品饮料" if "600519" in inst else "通信",
        name_lookup={"CN:SH:600519": "贵州茅台", "CN:SZ:300502": "新易盛"},
    )
    # 25000 cash + 500*110 (55000) + 500*45 (22500) = 102500 -> +2.5%
    assert summary["equity"] == pytest.approx(102500.0)
    assert summary["cum_return_pct"] == pytest.approx(2.5)
    assert summary["top_contributors"][0]["instrument_id"] == "CN:SH:600519"
    assert summary["bottom_contributors"][0]["instrument_id"] == "CN:SZ:300502"
    assert summary["sector_exposure"][0]["industry"] == "食品饮料"

    wecom = alert_webhooks.format_weekly_review_payload("wecom", dict(
        generated_at="2026-12-25 18:45",
        lookback_sessions=5,
        benchmark_code="000300",
        accounts=[summary],
    ))
    md = wecom["markdown"]["content"]
    assert "QuantAI 模拟盘周度复盘与归因" in md
    assert "D5-Brinson-Paper" in md and "+2.50%" in md and "600519贵州茅台" in md


def test_intraday_take_profit_and_schedule_validation():
    quotes = [
        dict(instrument_id="CN:SH:600519", name="贵州茅台", price=1650.0, prev_close=1600.0, change_pct=3.12, amount_wan=30000.0),
    ]
    hits = intraday_monitor.detect_anomalies(
        quotes, drop_pct=4.0, surge_pct=5.0, take_profit_prices={"600519.SH": 1620.0}
    )
    assert len(hits) == 1 and hits[0]["event_kind"] == "take_profit"
    wecom = alert_webhooks.format_intraday_payload("wecom", hits, scanned_at="2026-12-25 10:30")
    assert "[触及止盈]" in wecom["markdown"]["content"] and "止盈 ¥1620.00" in wecom["markdown"]["content"]

    cleaned_im, _ = task_schedules.validate_params(
        "intraday_monitor",
        dict(interval_minutes=15, drop_pct=4.0, surge_pct=5.0, auto_cost_stop_loss_pct=8.0, take_profit_prices={"600519.SH": 1620}),
        enabled=True,
    )
    assert cleaned_im["auto_cost_stop_loss_pct"] == 8.0
    assert cleaned_im["take_profit_prices"] == {"600519.SH": 1620.0}

    cleaned_wk, _ = task_schedules.validate_params(
        "weekly_review",
        dict(lookback_sessions=5, benchmark_code="000300", push_webhook=True),
        enabled=True,
    )
    assert cleaned_wk["benchmark_code"] == "000300"


def _make_bars(n: int, *, start_close: float, step: float, pe_start: float, pe_end: float) -> list[dict]:
    from datetime import date, timedelta
    bars = []
    d = date(2024, 1, 2)
    i = 0
    while len(bars) < n:
        if d.weekday() < 5:
            frac = i / max(1, n - 1)
            bars.append(dict(
                date=d.isoformat(),
                close=round(start_close + step * i, 2),
                pe_ttm=round(pe_start + (pe_end - pe_start) * frac, 3),
            ))
            i += 1
        d += timedelta(days=1)
    return bars


def test_slow_timing_guard_pe5y_and_weekly_anchor(tmp_path):
    import official_market_data as omd

    # 1) Downtrend + Cheap PE (<25% pct) -> Valuation floor lifts target to 60%
    cheap_down = _make_bars(320, start_close=5000.0, step=-3.0, pe_start=20.0, pe_end=9.0)
    res_cheap = market_regime.compute_index_timing(cheap_down, weekly_anchor=False)
    assert res_cheap is not None
    assert res_cheap["slow_trend_pct"] == 0.0
    assert res_cheap["valuation_zone"] == "cheap"
    assert res_cheap["anchored_target_pct"] == 60.0

    # 2) Uptrend + Expensive PE (>75% pct) -> Valuation cap limits target to 70%
    exp_up = _make_bars(320, start_close=3000.0, step=4.0, pe_start=10.0, pe_end=25.0)
    res_exp = market_regime.compute_index_timing(exp_up, weekly_anchor=False)
    assert res_exp is not None
    assert res_exp["slow_trend_pct"] == 100.0
    assert res_exp["valuation_zone"] == "expensive"
    assert res_exp["anchored_target_pct"] == 70.0

    # 3) Downtrend + Neutral PE -> Composite stays at 0% defensive cash (no forced floor)
    neu_down = _make_bars(320, start_close=5000.0, step=-3.0, pe_start=12.0, pe_end=18.0)
    # Set last 10 bars PE to exact midpoint 15.0 (~50% percentile)
    for b in neu_down[-10:]:
        b["pe_ttm"] = 15.0
    omd.save_benchmark_daily("000300", neu_down, root=tmp_path)
    omd.save_benchmark_daily("000905", neu_down, root=tmp_path)
    comp = market_regime.compute_slow_timing(root=tmp_path, weekly_anchor=True)
    assert comp is not None
    assert comp["floor_triggered"] is False
    assert comp["target_position_pct"] == 0.0
    assert comp["cash_buffer_ratio"] == pytest.approx(1.0)
    assert comp["min_floor_pct"] == 0.0
    assert comp["bound_note"] == "空仓防守"
    assert "空仓防守" in comp["rationale"]
    assert "25%" not in comp["rationale"]

    # 4) Weekly anchor stays strictly on prior ISO week (not latest mid-week bar)
    latest_dt = neu_down[-1]["date"]
    assert comp["anchor_date"] < latest_dt

    # 5) Strong uptrend + Neutral PE -> Composite caps at 95% (keeps 5% cash buffer)
    neu_up = _make_bars(320, start_close=3000.0, step=4.0, pe_start=12.0, pe_end=18.0)
    for b in neu_up[-10:]:
        b["pe_ttm"] = 15.0
    omd.save_benchmark_daily("000300", neu_up, root=tmp_path)
    omd.save_benchmark_daily("000905", neu_up, root=tmp_path)
    comp_up = market_regime.compute_slow_timing(root=tmp_path, weekly_anchor=True)
    assert comp_up is not None
    assert comp_up["cap_triggered"] is True
    assert comp_up["target_position_pct"] == 95.0
    assert comp_up["cash_buffer_ratio"] == pytest.approx(0.05)
    assert comp_up["bound_note"] == "保留5%现金缓冲"


def test_build_slow_timing_schedule_and_dsl_backtest_comparison():
    """Verify causal slow-variable timing schedule & paired A/B DSL backtest comparison."""
    from datetime import date, timedelta

    # Build 280 synthetic weekday bars: steady uptrend for first 255 days, then sharp downtrend
    bars_idx = []
    d = date(2024, 1, 2)
    for i in range(280):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        close = 3000.0 + i * 5.0 if i < 255 else 4275.0 - (i - 255) * 45.0
        pe_val = 15.0 if i >= 250 else (10.0 + (i % 11))
        bars_idx.append(dict(date=d.isoformat(), close=round(close, 2), pe_ttm=pe_val))
        d += timedelta(days=1)

    sample_dates = [bars_idx[252]["date"], bars_idx[-1]["date"]]
    sched = market_regime.build_slow_timing_schedule(
        sample_dates,
        weekly_anchor=False,
        benchmark_bars_override={"000300": bars_idx},
    )
    assert sched[sample_dates[0]] == pytest.approx(0.95)
    assert sched[sample_dates[1]] < sched[sample_dates[0]]

    # Build a 30-session A-share dataset: first 10 days up, next 20 days down
    ds_dates = [b["date"] for b in bars_idx[250:280]]
    rows = []
    for sym, base_px in (("CN:SH:600000", 10.0), ("CN:SZ:000001", 12.0)):
        px = base_px
        for idx_i, dt in enumerate(ds_dates):
            chg = 1.015 if idx_i < 10 else 0.975
            open_px = round(px, 2)
            close_px = round(px * chg, 2)
            rows.append(dict(
                instrument=sym,
                date=dt,
                open=open_px,
                high=round(max(open_px, close_px) * 1.005, 2),
                low=round(min(open_px, close_px) * 0.995, 2),
                close=close_px,
                volume_shares=1_000_000.0,
                adj_factor=1.0,
            ))
            px = close_px

    dataset = dict(
        universe={"CN:SH:600000": date(2020, 1, 1), "CN:SZ:000001": date(2020, 1, 1)},
        bars=rows,
        valuations=[],
        fundamentals=[],
    )
    strategy = dict(
        kind="dsl_rules",
        params=dict(
            entry_logic="all",
            entry_rules=[dict(indicator="return_1", op="gt", value=-0.5)],
            rank_by="return_5",
            rank_order="desc",
            top_n=2,
            hold_days=3,
            max_position_weight=0.5,
        ),
    )
    # Explicit causal schedule: full 95% in uptrend, 0% defensive cash during drawdown
    timing_map = {dt: (0.95 if i < 9 else 0.0) for i, dt in enumerate(ds_dates)}
    cmp_res = market_regime.compare_dsl_regime_timing(
        strategy, dataset, initial_cash=100000.0, regime_timing_schedule=timing_map
    )
    base_m = cmp_res["baseline"]
    timed_m = cmp_res["with_regime_timing"]
    assert timed_m["ending_equity"] > base_m["ending_equity"]
    assert abs(timed_m["max_drawdown_pct"]) < abs(base_m["max_drawdown_pct"])
    assert cmp_res["delta"]["max_drawdown_improvement_pp"] > 0.0
    assert cmp_res["delta"]["total_return_pp"] > 0.0


def test_weekly_review_ai_commentary_offline_fallback_and_wecom_card():
    """Verify weekly review AI commentary offline fallback, WeCom rendering, and schedule validation."""
    report = dict(
        generated_at="2026-12-25 18:00",
        lookback_sessions=5,
        benchmark_code="000300",
        account_count=1,
        accounts=[
            dict(
                account_name="主模拟盘",
                period_start="2026-12-18",
                period_end="2026-12-25",
                equity=108500.0,
                position_ratio_pct=75.0,
                week_return_pct=2.45,
                cum_return_pct=8.50,
                drawdown_pct=1.80,
                alpha_pct=1.10,
                top_contributors=[],
                bottom_contributors=[],
                sector_exposure=[],
            )
        ],
        market_regime=dict(
            label="震荡均衡",
            score=58.0,
            timing=dict(target_position_pct=70.0, pe_5y_pct=48.0, slow_trend_pct=60.0, valuation_label="中性估值区"),
        ),
    )
    ai_c = weekly_review.build_ai_commentary(report, use_live=False)
    assert ai_c["mode"] == "offline_fallback"
    assert "2.45%" in ai_c["headline"]
    assert len(ai_c["highlights"]) >= 2
    assert len(ai_c["next_week_focus"]) >= 1

    report["ai_commentary"] = ai_c
    card = alert_webhooks.format_weekly_review_payload("wecom", report)
    content = card["markdown"]["content"]
    assert "AI 周度复盘点评" in content
    assert ai_c["headline"] in content

    import task_schedules
    cleaned, days = task_schedules.validate_params(
        "weekly_review",
        dict(lookback_sessions=5, benchmark_code="000300", push_webhook=True, include_ai_summary=True),
        enabled=True,
    )
    assert days == 0
    assert cleaned["include_ai_summary"] is True


