"""Stage H unit tests: PIT fundamental factor decay + webhook alerts + multi-strategy combo rebalance."""
from __future__ import annotations

from datetime import date, timedelta

import alert_webhooks
import factor_eval
import strategy_portfolio


def _make_bars_and_fundamentals(n_syms: int = 8, n_days: int = 65):
    dates = []
    cur = date(2025, 1, 2)
    while len(dates) < n_days:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += timedelta(days=1)

    bars = []
    fundamentals = []
    for j in range(n_syms):
        sym = f"CN:SH:600{100 + j:03d}"
        price = 15.0 + j * 2.5
        # High-j stocks have higher ROE & EPS, and higher drift so ROE/EP Rank IC is positive
        drift = 0.0005 + (j - n_syms / 2.0) * 0.0006
        for i, dt in enumerate(dates):
            o = price
            c = max(1.0, o * (1.0 + drift + (0.003 if (i + j) % 2 == 0 else -0.002)))
            bars.append(dict(
                instrument_id=sym,
                date=dt,
                open=round(o, 4),
                high=round(max(o, c) * 1.01, 4),
                low=round(min(o, c) * 0.99, 4),
                close=round(c, 4),
                volume=100_000 + j * 5000 + i * 200,
            ))
            price = c

        # Strictly PIT disclosure: Q3 disclosed before start, Q4 disclosed mid-window, future Q1 disclosed after end
        fundamentals.append(dict(
            instrument_id=sym,
            report_period="2024-09-30",
            disclosed_at="2024-10-28",
            roe=0.05 + j * 0.025,
            net_profit_yoy=0.02 + j * 0.06,
            debt_to_assets=0.65 - j * 0.04,
            eps_ttm=0.8 + j * 0.45,
        ))
        fundamentals.append(dict(
            instrument_id=sym,
            report_period="2024-12-31",
            disclosed_at=dates[30],
            roe=0.06 + j * 0.026,
            net_profit_yoy=0.03 + j * 0.065,
            debt_to_assets=0.64 - j * 0.04,
            eps_ttm=0.9 + j * 0.48,
        ))
        # Future report that must NEVER leak into dates[-1]
        fundamentals.append(dict(
            instrument_id=sym,
            report_period="2025-03-31",
            disclosed_at="2026-04-30",
            roe=0.99 - j * 0.1,
            net_profit_yoy=-0.9,
            debt_to_assets=0.99,
            eps_ttm=-5.0,
        ))
    return bars, fundamentals


def test_pit_fundamental_factors_decay_and_strict_anti_lookahead():
    bars, fund_rows = _make_bars_and_fundamentals()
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
        assert row["status"] in ("healthy", "warning", "decayed")
        # Future inverted ROE=0.99-j*0.1 disclosed in 2026 must NOT leak -> positive IC preserved
        assert row["recent_rank_ic"] is not None and row["recent_rank_ic"] > 0.2

    # Format WeCom / Feishu alert payload cleanly under 4096 bytes
    wecom = alert_webhooks.format_factor_decay_payload("wecom", report)
    assert wecom["msgtype"] == "markdown"
    assert len(wecom["markdown"]["content"].encode("utf-8")) < 4096
    feishu = alert_webhooks.format_factor_decay_payload("feishu", report)
    assert feishu["msgtype"] == "text"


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
