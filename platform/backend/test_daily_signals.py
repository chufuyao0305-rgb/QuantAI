"""Unit tests for Stage E2: daily post-close PIT strategy signal pipeline & webhook digests."""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import hmac
import json
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

import alert_webhooks
import daily_signals
import pit_fundamentals_lake
import pit_lake
import pit_lake_engine
import task_schedules


def _build_mini_lake(tmp_path):
    """Build a tiny 2-stock PIT lake (bars + valuations + fundamentals) for signal testing."""
    days = [date(2025, 10, d) for d in range(1, 31) if date(2025, 10, d).weekday() < 5] + [
        date(2025, 11, d) for d in range(1, 20) if date(2025, 11, d).weekday() < 5
    ]
    for inst, name, base_p, pe, pb, roe_val, debt_val, pub in [
        ("CN:SH:600519", "贵州茅台", 1500.0, 20.0, 6.0, 0.2464, 0.1281, "2025-10-30"),
        ("CN:SZ:000001", "平安银行", 12.0, 5.5, 0.55, 0.0828, 0.9102, "2025-10-25"),
    ]:
        bars, vals = [], []
        p = base_p
        for d in days:
            p = round(p * 1.003, 2)
            bars.append(dict(
                instrument_id=inst, date=d.isoformat(),
                open=p, high=round(p * 1.01, 2), low=round(p * 0.99, 2), close=p,
                volume=100000, amount=round(p * 100000, 2),
            ))
            vals.append(dict(
                instrument_id=inst, date=d.isoformat(), close=p,
                pe_ttm=pe, pb_mrq=pb, ps_ttm=2.0, pcf_ncf_ttm=10.0,
                is_st=False, tradestatus="1",
            ))
        pit_lake.merge_bars(inst, bars, days[0], days[-1])
        pit_lake.merge_valuations(inst, vals, days[0], days[-1], basic=dict(name=name, ipo_date=date(2005, 1, 1)))
        pit_fundamentals_lake.save_quarter_rows(2025, 3, [
            dict(
                instrument_id=inst, report_period="2025-09-30", disclosed_at=pub,
                source="test", roe=roe_val, debt_to_assets=debt_val,
                net_profit_yoy=0.0625 if roe_val > 0.1 else -0.035, cfo_to_np=0.59,
            )
        ], merge=True)
    pit_lake_engine.invalidate_cross_section_cache()
    return days[-1].isoformat()


def test_evaluate_strategy_on_lake_dsl_valuation_and_momentum(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path))
    as_of = _build_mini_lake(tmp_path)

    # 1) Quality-value DSL strategy (PE < 25 AND ROE > 0.15 AND Debt/Assets < 0.50) -> only 600519 passes
    dsl_strat = dict(
        id=str(uuid4()),
        name="QualityValue-DSL",
        kind="dsl_rules",
        params=dict(
            entry_logic="all",
            entry_rules=[
                dict(indicator="pe_ttm", op="lt", value=25.0),
                dict(indicator="roe", op="gt", value=0.15),
                dict(indicator="debt_to_assets", op="lt", value=0.50),
            ],
            exit_rules=[],
            rank_by="roe",
            rank_order="desc",
            top_n=10,
            hold_days=20,
        ),
    )
    res_dsl = daily_signals.evaluate_strategy_on_lake(dsl_strat, as_of=as_of, universe_size=50, top_n=None)
    assert res_dsl["top_n"] == 10
    assert res_dsl["top_n_source"] == "strategy"
    assert res_dsl["as_of"] == as_of
    assert [s["instrument_id"] for s in res_dsl["signals"]] == ["CN:SH:600519"]
    assert abs(res_dsl["signals"][0]["roe"] - 0.2464) < 1e-5
    assert abs(res_dsl["signals"][0]["debt_to_assets"] - 0.1281) < 1e-5

    # 2) Valuation strategy (lowest PE) -> 000001 ranks #1 (PE 5.5 < 20.0)
    val_strat = dict(id=str(uuid4()), name="LowPE", kind="valuation_value", params=dict(field="pe_ttm", top_n=5, hold_days=10))
    res_val = daily_signals.evaluate_strategy_on_lake(val_strat, as_of=as_of, universe_size=50, top_n=5)
    assert res_val["signals"][0]["instrument_id"] == "CN:SZ:000001"
    assert res_val["signals"][1]["instrument_id"] == "CN:SH:600519"

    # 3) Momentum strategy -> both rising, ranked by return desc
    mom_strat = dict(id=str(uuid4()), name="Mom5", kind="close_momentum", params=dict(window=5))
    res_mom = daily_signals.evaluate_strategy_on_lake(mom_strat, as_of=as_of, universe_size=50, top_n=5)
    assert len(res_mom["signals"]) == 2


def test_webhook_digest_and_schedule_alert_formatting_and_hmac():
    digest = dict(
        as_of="2026-12-23",
        strategy_name="E1-QualityValue",
        universe_size=300,
        signals=[
            dict(instrument_id="CN:SH:600519", name="贵州茅台", industry="食品饮料", pe_ttm=20.0, roe=0.2464, score=0.2464, close=1580.5),
            dict(instrument_id="CN:SZ:300502", name="新易盛", industry="UNKNOWN", pe_ttm=15.6, roe=0.4922, score=0.4922),
        ],
        added=["CN:SH:600519"],
        dropped=["CN:SZ:000001"],
        dropped_names={"CN:SZ:000001": "平安银行"},
        deployments_triggered=[dict(name="Paper-Auto", status="ok", orders=2)],
    )
    wecom = alert_webhooks.format_digest_payload("wecom", digest)
    assert wecom["msgtype"] == "markdown"
    content = wecom["markdown"]["content"]
    assert "600519 贵州茅台" in content
    assert "ROE 24.6%" in content
    assert "收 ¥1580.50" in content
    assert "UNKNOWN" not in content
    assert "+ 新入选" in content and "600519 贵州茅台" in content
    assert "- 移出" in content and "000001 平安银行" in content

    feishu = alert_webhooks.format_digest_payload("feishu", digest)
    assert feishu["msgtype"] == "text"
    assert "E1-QualityValue" in feishu["content"]["text"]
    assert "移出: 000001 平安银行" in feishu["content"]["text"]

    generic = alert_webhooks.format_digest_payload("generic", digest)
    assert generic["event"] == "quantai.daily_signal.digest"

    sched_alert = alert_webhooks.format_schedule_alert_payload("wecom", "market_lake_sync", "failed:timeout")
    assert "market_lake_sync" in sched_alert["markdown"]["content"]
    assert "failed:timeout" in sched_alert["markdown"]["content"]

    # Verify HMAC signature header when posting via mock opener
    captured = {}

    class _FakeResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _opener(req, timeout=5.0):
        captured["body"] = req.data
        captured["sig"] = req.headers.get("X-quantai-signature") or req.headers.get("X-QuantAI-Signature")
        return _FakeResp()

    ok, detail = alert_webhooks._post_json(
        "https://93.184.216.34/hook", generic, secret="my-secret", opener=_opener
    )
    assert ok and detail == "HTTP 200"
    expected = "sha256=" + hmac.new(b"my-secret", captured["body"], hashlib.sha256).hexdigest()
    assert captured["sig"] == expected


def test_task_schedules_validate_daily_signal_push():
    cleaned, days = task_schedules.validate_params(
        "daily_signal_push",
        dict(strategy_ids=[str(uuid4())], top_n=15, universe_size=200, run_deployments=True, push_webhook=False),
        enabled=True,
    )
    assert days == 0
    assert cleaned["top_n"] == 15
    assert cleaned["universe_size"] == 200
    assert cleaned["push_webhook"] is False
    assert "daily_signal_push" in [s["kind"] for s in task_schedules.catalog()]
    assert task_schedules.permission_for("daily_signal_push") == "strategies.manage"


def test_build_rebalance_plan_and_wecom_checklist_formatting():
    signals = [
        dict(instrument_id="CN:SH:688825", name="长鑫科技", industry="电子", close=37.41, pe_ttm=18.2, roe=0.96),
        dict(instrument_id="CN:SZ:300502", name="新易盛", industry="通信", close=161.8, pe_ttm=15.5, roe=0.49),
    ]
    plan = daily_signals.build_rebalance_plan(
        signals,
        as_of="2026-12-24",
        reference_equity=1_000_000.0,
        current_positions={"CN:SZ:000001": 10000, "CN:SZ:300502": 1000},
        dropped_meta={"CN:SZ:000001": dict(name="平安银行", industry="银行", close=12.0)},
        reference_mode="linked_account",
        account_name="主模拟盘",
    )
    assert plan["target_count"] == 2
    assert plan["target_weight_pct"] == 47.5
    assert plan["sell_orders"] == 1
    assert plan["buy_orders"] == 2
    # All orders must be 100-share A-share board lots
    for o in plan["orders"]:
        assert abs(o["delta_qty"]) % 100 == 0
    # Sell order for 000001: 10000 * 12 = 120,000 -> stamp duty 0.05% = 60.0
    assert plan["sell_notional"] == 120000.0
    assert plan["est_stamp_duty"] == 60.0
    assert plan["est_total_cost"] > 60.0
    assert plan["turnover_pct"] > 0

    # STAR market 688xxx with budget < 200 shares must round down to 0
    small_plan = daily_signals.build_rebalance_plan(
        [dict(instrument_id="CN:SH:688825", name="长鑫科技", industry="电子", close=100.0)],
        as_of="2026-12-24",
        reference_equity=15000.0,
    )
    assert small_plan["orders"] == []

    # WeCom digest formatting includes rebalance checklist
    wecom = alert_webhooks.format_digest_payload("wecom", dict(
        as_of="2026-12-24",
        strategy_name="E1-QualityValue",
        universe_size=500,
        signals=signals,
        added=["CN:SH:688825"],
        dropped=["CN:SZ:000001"],
        rebalance_plan=plan,
    ))
    md = wecom["markdown"]["content"]
    assert "调仓执行清单" in md
    assert "主模拟盘" in md
    assert "卖" in md and "000001 平安银行" in md
    assert "买" in md and "688825 长鑫科技" in md


def test_wecom_rebalance_checklist_shows_all_orders_within_byte_limit():
    orders = [
        dict(
            instrument_id=f"CN:SH:600{i:03d}",
            name=f"样本股{i}",
            side="SELL" if i <= 2 else "BUY",
            delta_qty=-1000 if i <= 2 else 1000,
            notional=95000.0,
        )
        for i in range(1, 13)
    ]
    wecom = alert_webhooks.format_digest_payload("wecom", dict(
        as_of="2026-12-25",
        strategy_name="E1-QualityValue",
        universe_size=500,
        signals=[dict(instrument_id=f"CN:SH:600{i:03d}", name=f"样本股{i}", industry="电子", close=20.0, pe_ttm=15.0, roe=0.25) for i in range(1, 11)],
        added=[],
        dropped=[],
        rebalance_plan=dict(
            reference_equity=1_000_000.0,
            target_weight_pct=9.5,
            turnover_pct=25.0,
            est_total_cost=280.0,
            orders=orders,
        ),
    ))
    md = wecom["markdown"]["content"]
    for i in range(1, 13):
        assert f"600{i:03d} 样本股{i}" in md
    assert "另有" not in md
    assert len(md.encode("utf-8")) <= 4096


def test_execute_rebalance_on_paper_sell_first_and_best_effort(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4
    import pytest
    import paper

    digest_id = uuid4()
    account_id = uuid4()
    fake_row = SimpleNamespace(
        id=digest_id,
        workspace_id=uuid4(),
        owner_id=uuid4(),
        strategy_id=uuid4(),
        strategy_name="E1-QualityValue",
        strategy_kind="dsl_rules",
        as_of="2026-12-25",
        universe_size=300,
        top_n=10,
        signals=[],
        added=[],
        dropped=[],
        rebalance_plan=dict(
            orders=[
                dict(instrument_id="CN:SH:600519", name="贵州茅台", side="BUY", delta_qty=100, price=1500.0, notional=150000.0),
                dict(instrument_id="CN:SZ:000001", name="平安银行", side="SELL", delta_qty=-200, price=12.0, notional=2400.0),
                dict(instrument_id="CN:SZ:300999", name="金龙鱼", side="BUY", delta_qty=300, price=30.0, notional=9000.0),
            ]
        ),
        deployments_triggered=[],
        webhook_results=[],
        status="ok",
        created_at=None,
    )

    class FakeDB:
        def execute(self, *_args, **_kwargs):
            return SimpleNamespace(first=lambda: fake_row)

    monkeypatch.setattr(paper, "read", lambda *_a, **_kw: dict(id=str(account_id), name="测试模拟盘", session=3))
    submitted_calls = []

    def fake_submit_order(_db, _space, _user, _acct, key, body):
        submitted_calls.append((body.side, body.instrument, body.quantity, float(body.limit_price), key))
        if body.instrument == "CN:SZ:300999":
            raise ValueError("PAPER_UNSUPPORTED_INSTRUMENT")
        return f"ord-{len(submitted_calls)}", True

    step_calls = []

    def fake_submit_step(_db, _space, _user, _acct, key, body):
        step_calls.append((key, body.expected_session))
        return "step-task-1", True

    monkeypatch.setattr(paper, "submit_order", fake_submit_order)
    monkeypatch.setattr(paper, "submit_step", fake_submit_step)

    res = daily_signals.execute_rebalance_on_paper(
        FakeDB(), uuid4(), uuid4(),
        digest_id=digest_id,
        account_id=account_id,
        advance_session=True,
        price_slippage_pct=1.0,
    )
    # SELL must be submitted before BUY
    assert submitted_calls[0][0] == "sell" and submitted_calls[0][1] == "CN:SZ:000001"
    assert submitted_calls[0][3] == pytest.approx(11.88)  # 12.0 * (1 - 1%)
    assert submitted_calls[1][0] == "buy" and submitted_calls[1][1] == "CN:SH:600519"
    assert submitted_calls[1][3] == pytest.approx(1515.0)  # 1500.0 * (1 + 1%)
    assert res["submitted_count"] == 2
    assert res["skipped_count"] == 1
    assert res["skipped"][0]["code"] == "PAPER_UNSUPPORTED_INSTRUMENT"
    assert res["step_task_id"] == "step-task-1"
    assert len(step_calls) == 1 and step_calls[0][1] == 3


def test_daily_signal_ai_brief_offline_fallback_wecom_and_schedule():
    """Verify post-close daily AI brief offline fallback, WeCom byte-limit safety, and schedule validation."""
    digest = dict(
        as_of="2026-12-25",
        strategy_name="质量价值 Top10",
        strategy_kind="dsl_rules",
        universe_size=300,
        signals=[
            dict(instrument_id="CN:SH:600519", name="贵州茅台", industry="食品饮料", close=1500.0, pe_ttm=20.1, roe=0.31),
        ],
        added=["CN:SH:600519"],
        dropped=["CN:SZ:000001"],
        market_regime=dict(
            label="震荡均衡",
            score=55.0,
            timing=dict(target_position_pct=60.0, pe_5y_pct=52.0, slow_trend_pct=60.0),
        ),
        rebalance_plan=dict(
            orders=[dict(instrument_id="CN:SH:600519", name="贵州茅台", side="BUY", delta_qty=100, notional=150000.0)],
            turnover_pct=15.2,
            est_total_cost=120.0,
            high_risk_orders=1,
            medium_risk_orders=0,
        ),
    )
    brief = daily_signals.build_daily_ai_brief(digest, use_live=False)
    assert brief["mode"] == "offline_fallback"
    assert "质量价值 Top10" in brief["summary"]
    assert "60%" in brief["summary"]
    assert "高风险 1 只" in brief["risk_note"]

    digest["ai_brief"] = brief
    card = alert_webhooks.format_digest_payload("wecom", digest)
    content = card["markdown"]["content"]
    assert "AI 盘后简评" in content
    assert brief["summary"] in content
    assert len(content.encode("utf-8")) <= 4096

    import task_schedules
    cleaned, days = task_schedules.validate_params(
        "daily_signal_push",
        dict(top_n=10, universe_size=300, run_deployments=True, push_webhook=True, include_ai_brief=True),
        enabled=True,
    )
    assert days == 0
    assert cleaned["include_ai_brief"] is True

