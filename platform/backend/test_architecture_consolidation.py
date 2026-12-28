"""Unit tests for the three architecture consolidation items:
1. TradingAgents runtime path resolution (vendor + env override, no `.tmp` hard-coding).
2. Joint screening productization (candidate_limit up to 20, live ai_score / confidence / key_risks).
3. Unified A-share matching kernel (`CNBacktestKernel`) + independent ledger reconciliation.
4. Unified live budget coordination (`research_budgets.reserve_live_call` / settle / release).
"""
import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

import backtest_engine_unified as unified
from engines import tradingagents_paths
import joint_screens
import research_budgets


def test_tradingagents_path_resolution_priority(tmp_path, monkeypatch):
    monkeypatch.delenv("QUANTAI_TRADINGAGENTS_DIR", raising=False)
    legacy = tmp_path / ".tmp" / "m0-tradingagents" / "locked-14413379"
    legacy.mkdir(parents=True)
    assert tradingagents_paths.resolve_engine_dir(tmp_path) == legacy.resolve()

    vendor = tmp_path / "vendor" / "tradingagents" / "locked-14413379"
    vendor.mkdir(parents=True)
    assert tradingagents_paths.resolve_engine_dir(tmp_path) == vendor.resolve()

    custom = tmp_path / "custom-engine"
    custom.mkdir(parents=True)
    monkeypatch.setenv("QUANTAI_TRADINGAGENTS_DIR", str(custom))
    assert tradingagents_paths.resolve_engine_dir(tmp_path) == custom.resolve()


def test_joint_screens_productized_limit_and_ai_score_contract():
    # Candidate limit now allows up to 20 (rejects 21)
    ok = joint_screens.Input(
        lake_research_task_id=uuid4(),
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date(2026, 12, 17),
        candidate_limit=20,
    )
    assert ok.candidate_limit == 20
    with pytest.raises(ValueError):
        joint_screens.Input(
            lake_research_task_id=uuid4(),
            mapping_version_id=uuid4(),
            model_config_version_id=uuid4(),
            as_of=date(2026, 12, 17),
            candidate_limit=21,
        )

    evidence = dict(
        schema_version=1,
        snapshot_version="lake:12345678:abcdef12",
        instrument="CN:SH:600009",
        as_of="2026-12-17",
        available_at="2026-12-17T15:00:00+08:00",
        bars=[dict(instrument_id="CN:SH:600009", date="2026-12-17", open=24.5, close=24.77)],
    )
    ev_sha = joint_screens.digest(evidence)
    payload = dict(
        schema_version=1,
        instrument="CN:SH:600009",
        as_of="2026-12-17",
        label="up_session",
        ai_stance="bullish",
        ai_score=78.5,
        confidence="high",
        key_risks=["short-term volatility"],
        assessment="Quant rank and positive close align.",
        evidence_sha256=ev_sha,
        citations=[dict(
            snapshot_version="lake:12345678:abcdef12",
            instrument="CN:SH:600009",
            date="2026-12-17",
            fields=["open", "close"],
            evidence_sha256=ev_sha,
        )],
    )
    from engines.tradingagents import COMMIT
    engine_res = dict(
        commit=COMMIT,
        transport_calls=1,
        external_calls=1,
        mode="deepseek_live",
        estimated_peak_amount="0.01",
        answer=json.dumps(payload),
    )
    validated = joint_screens.validate_output(evidence, engine_res, mode='deepseek_live')
    assert validated["evaluation"]["ai_score"] == 78.5
    assert validated["evaluation"]["confidence"] == "high"
    assert validated["evaluation"]["key_risks"] == ["short-term volatility"]


def test_cn_backtest_kernel_enforces_t1_lots_and_reconciles():
    rows = [
        dict(instrument_id="CN:SH:600009", date="2026-12-15", open=20.0, high=20.5, low=19.8, close=20.2, raw_open=20.0, raw_close=20.2),
        dict(instrument_id="CN:SH:600009", date="2026-12-16", open=20.4, high=20.8, low=20.1, close=20.6, raw_open=20.4, raw_close=20.6),
        dict(instrument_id="CN:SH:600009", date="2026-12-17", open=20.5, high=20.9, low=20.3, close=20.8, raw_open=20.5, raw_close=20.8),
    ]
    kernel = unified.CNBacktestKernel(["CN:SH:600009"], initial_cash=100000.0)
    # Day 1: buy + attempt same-day sell (must be T+1 blocked)
    bought = kernel.try_buy("CN:SH:600009", rows[0], "2026-12-15", budget_cap=50000.0)
    assert bought > 0 and bought % 100 == 0
    sold_same_day = kernel.try_sell("CN:SH:600009", bought, rows[0], "2026-12-15", record_t1_block=True)
    assert sold_same_day == 0
    assert any(b["reason"] == "T_PLUS_1_BLOCKED" for b in kernel.blocked)
    kernel.mark_to_market({"CN:SH:600009": rows[0]}, "2026-12-15")

    # Day 2: hold
    kernel.mark_to_market({"CN:SH:600009": rows[1]}, "2026-12-16")

    # Day 3: sell all
    sold = kernel.try_sell("CN:SH:600009", bought, rows[2], "2026-12-17")
    assert sold == bought
    kernel.mark_to_market({"CN:SH:600009": rows[2]}, "2026-12-17")

    recon = unified.reconcile_ledger(kernel.orders, kernel.equity, rows, 100000.0)
    assert recon["passed"] is True
    assert recon["lot_violations"] == 0
    assert recon["t1_violations"] == 0
    assert recon["equity_max_rel_diff"] < 1e-6


def test_strategy_dsl_runs_through_unified_kernel_and_reconciles():
    import strategy_dsl
    bars = []
    price = 10.0
    for i in range(1, 25):
        day = f"2026-06-{i:02d}"
        nxt = round(price * (1.015 if i % 4 != 0 else 0.99), 2)
        bars.append(dict(
            instrument="CN:SH:600009", date=day,
            open=price, high=max(price, nxt) + 0.1, low=min(price, nxt) - 0.1, close=nxt, volume_shares=1000000,
        ))
        price = nxt
    dataset = dict(
        manifest=dict(start_date="2026-06-01", end_date="2026-06-24"),
        universe={"CN:SH:600009": date(2010, 1, 1)},
        bars=bars,
        fundamentals=[],
        valuations=[],
        factors=[],
    )
    strategy = dict(
        kind="dsl_rules",
        params=dict(
            entry_rules=[dict(indicator="return_5", op="gt", value=0.0)],
            entry_logic="all",
            exit_rules=[],
            rank_by="return_5",
            rank_order="desc",
            top_n=1,
            hold_days=2,
            max_position_weight=0.95,
            stop_loss_pct=0.08,
            take_profit_pct=0.20,
        ),
    )
    orders, equity, cash, blocked, price_basis = strategy_dsl.run_dsl(strategy, dataset, 100000.0)
    assert len(orders) >= 1
    assert len(equity) == len(bars)
    reconcile_rows = [dict(instrument_id=b["instrument"], date=b["date"], close=b["close"]) for b in bars]
    recon = unified.reconcile_ledger(orders, equity, reconcile_rows, 100000.0)
    assert recon["passed"] is True
    assert recon["lot_violations"] == 0
    assert recon["t1_violations"] == 0


def test_unified_live_budget_coordinates_workspace_and_global(monkeypatch):
    events = []
    monkeypatch.setattr(research_budgets, "lock", lambda db, space: object())
    monkeypatch.setattr(
        research_budgets, "reserve",
        lambda db, space, owner, key, fp, amount, pv: (events.append(("ws_reserve", amount, pv)) or "res-1", True),
    )
    monkeypatch.setattr(
        research_budgets, "finish",
        lambda db, space, res_id, actual=None: events.append(("ws_finish", res_id, actual)),
    )
    import live_model_budget
    monkeypatch.setattr(live_model_budget, "reserve", lambda db, cid, lim, **_: events.append(("gl_reserve", lim)))
    monkeypatch.setattr(live_model_budget, "settle_billed", lambda db, cid, u, lim: (events.append(("gl_settle", lim)) or "0.012345"))
    monkeypatch.setattr(live_model_budget, "release", lambda db, cid: events.append(("gl_release",)))

    cid = uuid4()
    res_id = research_budgets.reserve_live_call(None, "sp", "u", cid, 1536, "fp")
    assert res_id == "res-1"
    amt = research_budgets.settle_live_call(None, "sp", res_id, cid, {"inputTokens": 100, "outputTokens": 50}, 1536)
    assert amt == "0.012345"
    research_budgets.release_live_call(None, "sp", res_id, cid)

    kinds = [e[0] for e in events]
    assert kinds == ["ws_reserve", "gl_reserve", "gl_settle", "ws_finish", "gl_release", "ws_finish"]
    assert events[3][2] == Decimal("0.012345")
    assert events[5][2] is None


def test_unified_budget_summary_and_input_limit_coordination(monkeypatch):
    import research_budgets
    import live_model_budget

    # Unconfigured workspace -> effective_remaining is 0
    u0 = research_budgets.unified_summary(
        False, Decimal("0"),
        {"actual": "0", "pending": "0", "active": 0},
        {"limit": "20", "spent": "1.5", "remaining": "18.5", "timezone": "Asia/Shanghai"},
    )
    assert u0["binding_cap"] == "unconfigured" and u0["effective_remaining"] == "0"
    assert u0["timezone"] == "Asia/Shanghai"

    # Workspace cap (5) tighter than global cap (18.5)
    u1 = research_budgets.unified_summary(
        True, Decimal("5"),
        {"actual": "0.5", "pending": "0.25", "active": 1},
        {"limit": "20", "spent": "1.5", "remaining": "18.5", "timezone": "Asia/Shanghai"},
    )
    assert u1["binding_cap"] == "workspace"
    assert Decimal(u1["workspace_remaining"]) == Decimal("4.25")
    assert Decimal(u1["effective_remaining"]) == Decimal("4.25")

    # Global cap (2.0) tighter than workspace cap (25)
    u2 = research_budgets.unified_summary(
        True, Decimal("30"),
        {"actual": "5", "pending": "0", "active": 0},
        {"limit": "20", "spent": "18.0", "remaining": "2.0", "timezone": "Asia/Shanghai"},
    )
    assert u2["binding_cap"] == "global"
    assert Decimal(u2["effective_remaining"]) == Decimal("2.0")

    # reserve_live_call forwards input_limit to both workspace peak estimate and global reserve
    captured = {}
    monkeypatch.setattr(research_budgets, "lock", lambda db, space: object())
    monkeypatch.setattr(
        research_budgets, "reserve",
        lambda db, space, owner, key, fp, amount, pv: (captured.update(ws_amount=amount) or "res-2", True),
    )
    monkeypatch.setattr(
        live_model_budget, "reserve",
        lambda db, cid, lim, input_limit=live_model_budget.CONTEXT_TOKENS, **_: captured.update(gl_input_limit=input_limit),
    )
    res_id = research_budgets.reserve_live_call(
        None, "sp", "u", uuid4(), 512, "fp", input_limit=live_model_budget.JOINT_INPUT_TOKENS,
    )
    assert res_id == "res-2"
    assert captured["gl_input_limit"] == live_model_budget.JOINT_INPUT_TOKENS
    expected_peak = live_model_budget.maximum_cost(512, input_limit=live_model_budget.JOINT_INPUT_TOKENS)
    assert captured["ws_amount"] == expected_peak.quantize(Decimal("0.000001"))
