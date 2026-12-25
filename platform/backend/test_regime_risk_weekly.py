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
    assert bull["suggested_position_pct"] == 95.0
    assert bull["suggested_cash_buffer"] == 0.05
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
    assert bear["suggested_position_pct"] == 30.0
    assert bear["suggested_cash_buffer"] == 0.70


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
            suggested_position_pct=75.0,
            breadth=dict(advancers=2600, decliners=2300, adv_ratio_pct=52.0, turnover_yi=11200.0),
            top_sectors=[dict(industry="电子", avg_return_1_pct=2.1)],
            bottom_sectors=[dict(industry="煤炭", avg_return_1_pct=-1.4)],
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
    assert "大盘风向标" in md and "震荡均衡" in md and "≤ 75%" in md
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
