"""Stage H unit tests: PIT fundamental factor decay + webhook alerts + multi-strategy combo rebalance."""
from __future__ import annotations

import real_bars

import alert_webhooks
import factor_eval
import strategy_portfolio


def test_pit_fundamental_factors_without_disclosed_data():
    bars = real_bars.training_rows(80)
    fund_rows = []
    report = factor_eval.compute_factor_decay(
        bars,
        horizon=5,
        recent_window=15,
        min_history=25,
        fundamental_rows=fund_rows,
        include_fundamentals=True,
    )
    assert report["include_fundamentals"] is True
    by_name = {f["name"]: f for f in report["factors"]}
    assert set(factor_eval.FUNDAMENTAL_FACTORS.keys()).issubset(by_name.keys())
    assert len(by_name) == len(factor_eval.EVAL_FACTORS) + len(factor_eval.FUNDAMENTAL_FACTORS)

    for fname in factor_eval.FUNDAMENTAL_FACTORS:
        row = by_name[fname]
        assert row["category"] == "fundamental_pit"
        assert row["status"] == "insufficient_data"
        assert row["recent_rank_ic"] is None

    # Format WeCom / Feishu alert payload cleanly under 4096 bytes
    wecom = alert_webhooks.format_factor_decay_payload("wecom", report)
    assert wecom["msgtype"] == "markdown"
    assert len(wecom["markdown"]["content"].encode("utf-8")) < 4096
    feishu = alert_webhooks.format_factor_decay_payload("feishu", report)
    assert feishu["msgtype"] == "text"


def test_real_filings_do_not_leak_before_disclosure(monkeypatch):
    import os
    import pytest
    import pit_fundamentals_lake
    root = os.getenv("QUANTAI_TEST_REAL_LAKE_ROOT")
    if not root:
        pytest.skip("Real archived PIT filings required")
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", root)
    bars = real_bars.training_rows(125)
    days = sorted({b["date"] for b in bars})
    syms = {b["instrument_id"] for b in bars}
    filings = pit_fundamentals_lake.read_range_pit(days[-1], syms)
    later = [r for r in filings if days[30] < str(r["disclosed_at"])[:10] <= days[-1] and r.get("roe") is not None]
    if not later:
        pytest.skip("No archived ROE disclosures in the recorded trading window")
    cutoff = str(later[0]["disclosed_at"])[:10]
    available = [r for r in filings if str(r["disclosed_at"])[:10] < cutoff]
    history = [b for b in bars if b["date"] < cutoff]
    def evaluate(rows):
        return factor_eval.compute_factor_decay(history, horizon=5, recent_window=15, min_history=25,
                                                fundamental_rows=rows, include_fundamentals=True)["factors"]
    assert evaluate(filings) == evaluate(available)


def test_synthesize_portfolio_rebalance_consensus_and_sell_first():
    strat_signals = [
        dict(
            id="s1",
            name="质量价值",
            weight=0.6,
            signals=[
                dict(instrument_id="CN:SH:600519", name="贵州茅台", industry="白酒", close=1500.0),
                dict(instrument_id="CN:SZ:000858", name="五粮液", industry="白酒", close=140.0),
            ],
        ),
        dict(
            id="s2",
            name="慢变量择时",
            weight=0.4,
            signals=[
                dict(instrument_id="CN:SZ:000858", name="五粮液", industry="白酒", close=140.0),
                dict(instrument_id="CN:SH:601318", name="中国平安", industry="保险", close=50.0),
            ],
        ),
    ]
    plan = strategy_portfolio.synthesize_portfolio_rebalance(
        strat_signals,
        as_of="2026-12-24",
        reference_equity=1_000_000.0,
        current_positions={"CN:SZ:000002": 5000, "CN:SH:601318": 1000},
        dropped_meta={"CN:SZ:000002": {"name": "万科A", "close": 8.0}},
        cash_buffer_ratio=0.05,
        scheme_label="风险平价 (ERC)",
    )
    assert plan["target_count"] == 3
    assert plan["consensus_count"] == 1
    assert plan["consensus_picks"][0]["instrument_id"] == "CN:SZ:000858"
    # 000858 receives 0.6/2 + 0.4/2 = 0.50 raw weight -> highest target weight (~47.5%)
    assert plan["targets"][0]["instrument_id"] == "CN:SZ:000858"
    assert abs(plan["targets"][0]["target_weight_pct"] - 47.5) < 0.05

    # Orders must be sell-first, 100-share lots
    orders = plan["orders"]
    assert orders[0]["side"] == "SELL"
    assert orders[0]["instrument_id"] == "CN:SZ:000002"
    assert orders[0]["delta_qty"] == -5000
    for o in orders:
        assert abs(o["delta_qty"]) % 100 == 0

    # WeCom / Feishu combo rebalance card formatting
    wecom = alert_webhooks.format_combo_rebalance_payload("wecom", plan)
    assert wecom["msgtype"] == "markdown"
    assert "五粮液" in wecom["markdown"]["content"]
    assert len(wecom["markdown"]["content"].encode("utf-8")) < 4096
    feishu = alert_webhooks.format_combo_rebalance_payload("feishu", plan)
    assert feishu["msgtype"] == "text"
