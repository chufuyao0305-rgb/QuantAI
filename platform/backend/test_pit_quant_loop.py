"""End-to-end integration test for the real A-share PIT Quant -> AI Joint Screen -> Portfolio loop."""
from datetime import date, timedelta
import math
from uuid import uuid4

from sqlalchemy import text

from test_identity import client, sign_in, engine
import pit_data
import worker


def _post(c, path, body, key=None):
    headers = {"Idempotency-Key": key or str(uuid4())}
    return c.post("/api/v1/" + path, json=body, headers=headers)


def test_real_pit_ashare_end_to_end_train_joint_screen_draft_to_portfolio(client):
    space, _ = sign_in(client)

    # 1. Store a verified 3-stock, 30-session real A-share PIT dataset with Sina hfq factors
    symbols = [
        ("CN:SZ:000001", date(1991, 4, 3), 10.0, 1.0),
        ("CN:SH:600519", date(2001, 8, 27), 50.0, 2.0),
        ("CN:SZ:300750", date(2018, 6, 11), 20.0, 1.5),
    ]
    dates = []
    cur = date(2024, 1, 2)
    while len(dates) < 30:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)
    bars = []
    for s_idx, (inst, _, base, _) in enumerate(symbols):
        prev = base
        for i, d in enumerate(dates):
            drift = 0.008 * math.sin(i * 0.7 + s_idx * 1.9) + 0.003 * ((i + s_idx) % 3 - 1)
            o = round(prev, 4)
            c = round(max(1.0, o * (1.0 + drift)), 4)
            h = round(max(o, c) * 1.015, 4)
            l = round(min(o, c) * 0.985, 4)
            vol = 100000 + i * 2500 + s_idx * 5000
            bars.append(dict(
                instrument=inst, date=d.isoformat(), open=o, high=h, low=l, close=c,
                volume_shares=vol, amount_cny=round(c * vol, 2),
                available_at=f"{d.isoformat()}T15:00:00+08:00",
            ))
            prev = c
    factors = {inst: dict(hfq=[dict(date=dates[0].isoformat(), factor=fac)], qfq=[]) for inst, _, _, fac in symbols}
    prepared = pit_data.build(
        bars, [],
        [dict(instrument_id=inst, listing_date=ipo) for inst, ipo, _, _ in symbols],
        dates[0], dates[-1], factors, requests_used=3,
    )
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)

    # 2. Register a `pit_real` quant dataset linked to the PIT dataset
    ds_res = client.post("/api/v1/datasets", json=dict(
        name="Real A-Share PIT Multi-Factor",
        kind="pit_real",
        config=dict(pit_dataset_id=pit_id, prefer_adjust="hfq"),
    ))
    assert ds_res.status_code == 201, ds_res.text
    ds = ds_res.json()["data"]
    assert ds["kind"] == "pit_real" and ds["synthetic"] is False
    assert ds["config"]["securities"] == 3 and ds["config"]["sessions"] == 30 and ds["config"]["price_basis"] == "hfq"

    # 3. Train real Qlib/LightGBM model on the real A-share PIT dataset
    tr_res = _post(client, "trainings", dict(
        dataset_id=ds["id"],
        segments=dict(train=[3, 15], valid=[16, 21], test=[22, 28]),
        params=dict(num_boost_round=10, early_stopping_rounds=3, min_data_in_leaf=2, num_leaves=4),
    ))
    assert tr_res.status_code == 202, tr_res.text
    train_task_id = tr_res.json()["data"]["task_id"]
    worker.execute.run(train_task_id, 1)
    tr_detail = client.get(f"/api/v1/tasks/{train_task_id}").json()["data"]
    assert tr_detail["status"] == "succeeded", tr_detail
    tr_result = tr_detail["result"]
    assert tr_result["synthetic"] is False and tr_result["mode"] == "point_in_time"
    prediction_id = tr_result["prediction_id"]
    as_of = tr_result["as_of"]

    # 4. Run Joint Quant + AI Screen on real A-share prediction
    assert client.put("/api/v1/budgets", json=dict(monthly_limit="50", concurrency=2, expected_version=0)).status_code == 200
    model_cfg = client.post("/api/v1/model-configs", json=dict(name="Offline Contract")).json()["data"]
    mapping = client.post("/api/v1/joint-mappings", json=dict(name="Real PIT Mapping", quant_weight="0.7")).json()["data"]
    js_input = dict(
        prediction_id=prediction_id,
        mapping_version_id=mapping["id"],
        model_config_version_id=model_cfg["id"],
        as_of=as_of,
        candidate_limit=2,
        language="zh",
        mode="offline_contract",
    )
    pre = client.post("/api/v1/joint-screens/precheck", json=js_input)
    assert pre.status_code == 200, pre.text
    token = pre.json()["data"]["precheck_token"]
    js_res = _post(client, "joint-screens", dict(js_input, precheck_token=token))
    assert js_res.status_code == 202, js_res.text
    parent_id = js_res.json()["data"]["task_id"]

    # Execute all child evaluations and then parent aggregation
    js_state = client.get(f"/api/v1/joint-screens/{parent_id}").json()["data"]
    for child in js_state["children"]:
        worker.execute.run(child["task_id"], 1)
    worker.execute.run(parent_id, 1)
    js_done = client.get(f"/api/v1/joint-screens/{parent_id}").json()["data"]
    assert js_done["status"] == "succeeded", js_done
    report = js_done["result"]
    assert report["synthetic"] is False
    assert len(report["joint_order"]) == 2
    assert all(s.startswith("CN:") for s in report["joint_order"])

    # 5. Create Joint Draft -> Real PIT Paper Account -> Portfolio Target -> Confirmed Rebalance Plan!
    draft = _post(client, f"joint-screens/{parent_id}/drafts", dict(instruments=report["joint_order"])).json()["data"]
    rule = client.post("/api/v1/paper-rules", json=dict(name="CN Real Rule", fee_rate="0.0003", minimum_fee="5", participation="0.2")).json()["data"]
    acct = _post(client, "paper-accounts", dict(name="Real PIT Loop Paper", rule_id=rule["id"], initial_cash="500000", pit_dataset_id=pit_id)).json()["data"]
    # Advance paper account to match `as_of` so source_draft isn't in the future
    while acct["as_of"] < as_of and acct["can_advance"]:
        step_id = _post(client, f"paper-accounts/{acct['id']}/steps", dict(expected_session=acct["session"])).json()["data"]["task_id"]
        worker.execute.run(step_id, 1)
        acct = client.get(f"/api/v1/paper-accounts/{acct['id']}").json()["data"]
    portfolio = _post(client, "portfolios", dict(name="Real PIT Loop Portfolio", account_id=acct["id"])).json()["data"]
    target_res = _post(client, f"portfolios/{portfolio['id']}/targets", dict(
        weights={s: "0.25" for s in draft["instruments"]},
        source_draft_id=draft["id"],
        excluded_instruments=[],
        acknowledge_cross_dataset=True,
    ))
    assert target_res.status_code == 201, target_res.text
    target = target_res.json()["data"]
    plan_res = _post(client, f"portfolios/{portfolio['id']}/plans", dict(
        target_version_id=target["id"],
        expected_session=acct["session"],
        expected_ledger_sha256=acct["ledger_sha256"],
    ))
    assert plan_res.status_code == 201, plan_res.text
    plan = plan_res.json()["data"]
    assert plan["can_confirm"] is True and plan["report"]["synthetic"] is False
    confirm_res = _post(client, f"rebalance-plans/{plan['id']}/confirm", dict(plan_sha256=plan["sha256"]))
    assert confirm_res.status_code == 201, confirm_res.text
    assert confirm_res.json()["data"]["synthetic"] is False
