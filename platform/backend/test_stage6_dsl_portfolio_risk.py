"""Tests for Stage 6: Declarative DSL strategies (GAP-12) and portfolio risk analytics (GAP-21)."""
from datetime import date, timedelta
import math
from uuid import uuid4

import pit_data
import portfolio_risk
import strategy_dsl
import worker
from test_identity import client, engine, sign_in
from test_paper import advance as advance_paper


def _post(c, path, body, key=None):
    return c.post("/api/v1/" + path, json=body, headers={"Idempotency-Key": key or str(uuid4())})


def _make_pit_dataset(db, space, n_days=40):
    dates = []
    cur = date(2024, 1, 2)
    while len(dates) < n_days:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)

    bars = []
    # 3 real A-share stocks with distinct trajectories (uptrend, downtrend/stop-loss, oscillating)
    specs = [
        ("CN:SZ:000001", date(1991, 4, 3), 10.0, 0.012, 0.004),
        ("CN:SH:600519", date(2001, 8, 27), 100.0, -0.008, 0.006),
        ("CN:SZ:300750", date(2018, 6, 11), 40.0, 0.005, 0.015),
    ]
    for s_idx, (inst, _, base, drift, amp) in enumerate(specs):
        prev = base
        for i, d in enumerate(dates):
            # Force a mid-series drop on stock 2 to exercise stop-loss & negative correlation
            step = drift + amp * math.sin(i * 0.6 + s_idx * 2.1)
            if s_idx == 2 and i in (18, 19, 20):
                step = -0.045
            o = round(prev, 4)
            c = round(max(1.0, o * (1.0 + step)), 4)
            h = round(max(o, c) * 1.01, 4)
            l = round(min(o, c) * 0.99, 4)
            vol = 200000 + i * 3000 + s_idx * 10000
            bars.append(dict(
                instrument=inst, date=d.isoformat(), open=o, high=h, low=l, close=c,
                volume_shares=vol, amount_cny=round(c * vol, 2),
                available_at=f"{d.isoformat()}T15:00:00+08:00",
            ))
            prev = c
    factors = {inst: dict(hfq=[dict(date=dates[0].isoformat(), factor=1.0)], qfq=[]) for inst, *_ in specs}
    prepared = pit_data.build(
        bars, [],
        [dict(instrument_id=inst, listing_date=ipo) for inst, ipo, *_ in specs],
        dates[0], dates[-1], factors, requests_used=0,
    )
    return pit_data.store(db, space, prepared)


def test_dsl_validation_rejects_arbitrary_code_or_extra_fields():
    # Extra/arbitrary code field must be rejected strictly
    for bad in (
        dict(entry_rules=[]),
        dict(entry_rules=[dict(indicator="eval('1+1')", op="gt", value=0)]),
        dict(entry_rules=[dict(indicator="return_5", op="gt", value=float("nan"))]),
        dict(entry_rules=[dict(indicator="return_5", op="gt", value=0.0)], code="import os"),
    ):
        try:
            strategy_dsl.validate_params(bad)
        except Exception:
            pass
        else:
            raise AssertionError(f"Expected validation rejection for {bad}")


def test_portfolio_risk_pure_math_invariants():
    # Perfectly anti-correlated 2-asset 50/50 portfolio must show correlation == -1.0 and high diversification ratio
    prices = {"A": {}, "B": {}}
    pa, pb = 100.0, 100.0
    for i in range(30):
        dt = f"2024-01-{i+1:02d}"
        prices["A"][dt] = pa
        prices["B"][dt] = pb
        r = 0.02 if i % 2 == 0 else -0.02
        pa = round(pa * (1.0 + r), 6)
        pb = round(pb * (1.0 - r), 6)
    res = portfolio_risk.analyze_weights(prices, {"A": 0.5, "B": 0.5})
    assert res["sessions"] == 30
    assert abs(res["metrics"]["hhi"] - 0.5) < 1e-6
    assert abs(res["metrics"]["effective_n"] - 2.0) < 1e-2
    assert res["metrics"]["annual_volatility"] < 1e-6
    corr_a = next(r for r in res["correlation_matrix"] if r["instrument"] == "A")["correlations"]
    assert corr_a["A"] == 1.0 and corr_a["B"] == -1.0


def test_dsl_strategy_pit_backtest_and_real_portfolio_risk_api(client):
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id = _make_pit_dataset(db, space, n_days=40)

    # 1. Create declarative DSL strategy (multi-condition + stop-loss + take-profit)
    s_res = client.post("/api/v1/strategies", json=dict(
        name="A-Share Momentum + RSI DSL",
        kind="dsl_rules",
        params=dict(
            entry_logic="all",
            entry_rules=[
                dict(indicator="return_5", op="gt", value=0.0),
                dict(indicator="rsi_14", op="lt", value=95.0),
            ],
            exit_rules=[dict(indicator="return_5", op="lt", value=-0.04)],
            rank_by="return_5",
            rank_order="desc",
            top_n=2,
            hold_days=5,
            stop_loss_pct=0.08,
            take_profit_pct=0.25,
            max_position_weight=0.5,
        ),
    ))
    assert s_res.status_code == 201, s_res.text
    strat = s_res.json()["data"]
    assert strat["kind"] == "dsl_rules"

    # Baseline engine must reject dsl_rules (PIT_ENGINE_REQUIRED)
    bad_bt = _post(client, "backtests", dict(strategy_id=strat["id"], engine="baseline"))
    assert bad_bt.status_code in (409, 422), bad_bt.text

    # Run on PIT engine with real A-share CN rules & standard_metrics
    bt_res = _post(client, "backtests", dict(strategy_id=strat["id"], engine="pit", pit_dataset_id=pit_id))
    assert bt_res.status_code == 202, bt_res.text
    bt_task = bt_res.json()["data"]["task_id"]
    worker.execute.run(bt_task, 1)

    bt = client.get(f"/api/v1/tasks/{bt_task}").json()["data"]
    assert bt["status"] == "succeeded", bt
    res = bt["result"]
    assert res["synthetic"] is False
    assert res["mode"] == "point_in_time"
    assert res["execution"]["trade_unit"] == 100
    assert res["execution"]["t_plus_1"] is True
    assert res["metrics"]["orders"] >= 1
    assert "standard_metrics" in res and "max_drawdown" in res["standard_metrics"]["values"]
    assert all(o["shares"] % 100 == 0 for o in res["orders"])

    # 2. Create real A-share PIT paper account + portfolio + target weights -> test /risk endpoint
    p_rule = client.post("/api/v1/paper-rules", json=dict(
        name="CN Risk Rule", fee_rate="0.0003", minimum_fee="5", participation="0.2",
    )).json()["data"]
    acc = _post(client, "paper-accounts", dict(
        name="Real CN Risk Account", rule_id=p_rule["id"], initial_cash="500000", pit_dataset_id=pit_id,
    )).json()["data"]
    port = _post(client, "portfolios", dict(name="Real CN Risk Portfolio", account_id=acc["id"])).json()["data"]
    tgt = _post(client, f"portfolios/{port['id']}/targets", dict(
        weights={"CN:SZ:000001": "0.40", "CN:SH:600519": "0.30", "CN:SZ:300750": "0.30"},
        max_weight="0.50",
        max_turnover="0.80",
    ))
    assert tgt.status_code == 201, tgt.text

    risk_res = client.get(f"/api/v1/portfolios/{port['id']}/risk")
    assert risk_res.status_code == 200, risk_res.text
    risk = risk_res.json()["data"]
    assert risk["synthetic"] is False
    assert risk["weight_source"] == "target"
    assert risk["price_basis"] == "raw"
    assert risk["as_of"] == acc["as_of"]
    assert risk["sessions"] == 1
    assert risk["window_end"] == acc["as_of"]
    assert client.get(f"/api/v1/portfolios/{port['id']}/optimize?method=risk_parity").status_code == 409

    for _ in range(35):
        acc, _ = advance_paper(client, acc)

    risk_res = client.get(f"/api/v1/portfolios/{port['id']}/risk")
    assert risk_res.status_code == 200, risk_res.text
    risk = risk_res.json()["data"]
    assert risk["as_of"] == acc["as_of"]
    assert risk["sessions"] == 36
    assert risk["window_end"] == acc["as_of"]
    assert set(risk["symbols"]) == {"CN:SZ:000001", "CN:SH:600519", "CN:SZ:300750"}
    assert risk["metrics"]["annual_volatility"] is not None and risk["metrics"]["annual_volatility"] > 0
    assert risk["metrics"]["var_95_1d"] is not None
    assert risk["metrics"]["cvar_95_1d"] is not None and risk["metrics"]["cvar_95_1d"] >= risk["metrics"]["var_95_1d"]
    assert 2.5 <= risk["metrics"]["effective_n"] <= 3.0
    assert len(risk["risk_contributions"]) == 3
    assert abs(sum(r["risk_contribution_pct"] for r in risk["risk_contributions"]) - 1.0) < 1e-3
    assert len(risk["correlation_matrix"]) == 3

    # GAP-21: optimization suggestions reuse the same price history and target weights.
    parity = client.get(f"/api/v1/portfolios/{port['id']}/optimize?method=risk_parity").json()["data"]
    assert parity["weight_source"] == "target" and parity["synthetic"] is False
    assert set(parity["symbols"]) == {"CN:SZ:000001", "CN:SH:600519", "CN:SZ:300750"}
    assert abs(sum(parity["proposed"]["weights"].values()) - 1.0) < 1e-4
    parity_rc = parity["proposed"]["risk_contributions"].values()
    assert max(parity_rc) - min(parity_rc) < 1e-3
    minvar = client.get(f"/api/v1/portfolios/{port['id']}/optimize?method=min_variance&max_weight=0.5")
    assert minvar.status_code == 200, minvar.text
    minvar = minvar.json()["data"]
    assert minvar["max_weight_limit"] == 0.5
    assert max(minvar["proposed"]["weights"].values()) <= 0.5 + 1e-6
    assert minvar["proposed"]["annual_volatility"] <= minvar["current"]["annual_volatility"] + 1e-6
    # Brinson must not emit numbers without real benchmark sector inputs (no flat placeholder).
    attr = client.get(f"/api/v1/portfolios/{port['id']}/attribution?benchmark=000300")
    assert attr.status_code == 200, attr.text
    attr = attr.json()["data"]
    assert attr["brinson"] is None
    assert attr["brinson_status"] == "BENCHMARK_SECTOR_DATA_NOT_SYNCED"
    assert attr["benchmark_sector_mode"] == "NOT_AVAILABLE"
    assert attr["as_of"] == acc["as_of"]
    assert attr["window"]["end"] == acc["as_of"]
    assert attr["price_basis"] == "raw"
    assert client.get(f"/api/v1/portfolios/{port['id']}/optimize?method=bogus").status_code == 422
    too_tight = client.get(f"/api/v1/portfolios/{port['id']}/optimize?method=min_variance&max_weight=0.3")
    assert too_tight.status_code == 422, too_tight.text
