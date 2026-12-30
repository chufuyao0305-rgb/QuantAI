"""Phase 6: research archives, explainable review, paper admission."""
from uuid import uuid4

from sqlalchemy import text

from test_identity import client, engine, sign_in
from test_trainings import submit_training

import review_rules
import worker


def _post(client, path, body):
    return client.post("/api/v1/" + path, json=body, headers={"Idempotency-Key": str(uuid4())})


def _pipeline(client):
    train = submit_training(client)
    worker.execute.run(train, 1)
    trained = client.get("/api/v1/tasks/" + train).json()["data"]
    assert trained["status"] == "succeeded", trained
    pred = trained["result"]["prediction_id"]
    submitted = _post(client, "prediction-backtests", dict(prediction_id=pred))
    assert submitted.status_code == 202, submitted.text
    task = submitted.json()["data"]["task_id"]
    worker.execute.run(task, 1)
    detail = client.get("/api/v1/tasks/" + task).json()["data"]
    assert detail["status"] == "succeeded", detail
    family = _post(client, "strategies", dict(
        name="Phase6 ranks", kind="prediction_topk_dropout", prediction_id=pred,
        params=dict(topk=2, n_drop=1)))
    assert family.status_code == 201, family.text
    return dict(train=train, pred=pred, backtest=task, strategy=family.json()["data"],
                dataset_id=trained["result"]["lineage"]["dataset_version_id"]
                if trained["result"].get("lineage") else None,
                pit_id=None, trained=trained)


def _paper_account(client, pit_id):
    rule = _post(client, "paper-rules", dict(
        name="Phase6 Rule", fee_rate="0.0003", minimum_fee="5", participation="0.2")).json()["data"]
    acc = _post(client, "paper-accounts", dict(
        name="Phase6 Paper", rule_id=rule["id"], initial_cash="200000",
        pit_dataset_id=pit_id, mode="forward"))
    assert acc.status_code == 201, acc.text
    return acc.json()["data"]


def test_review_rules_are_versioned_and_numeric_gates_pending():
    rules = review_rules.rules()
    assert rules["rule_version"] == "quant-review-v1"
    assert rules["states"] == ["draft", "pending", "passed", "rejected", "archived"]
    assert rules["numeric_gates"]["applied"] is False
    assert rules["numeric_gates"]["status"] == "pending_user_confirmation"
    blocked = review_rules.rate(dict(
        verification=dict(verified=False, reasons=["SOURCE_UNVERIFIED"]),
        quality=dict(status="blocked"),
        overfit_guard={},
        backtest={},
        lineage=dict(matched=False, mismatches=["verification"]),
        paper=dict(live_broker=False, real_capital=False),
    ))
    assert blocked["admission_blocked"] is True
    assert "DATA_VERIFIED" in blocked["blocking_failed"]
    assert "SEALED_OOS" in blocked["blocking_failed"]
    assert all(item["blocking"] is False for item in blocked["observations"])


def test_archive_trace_review_and_paper_admission_on_real_pipeline(client):
    space, _ = sign_in(client)
    pipe = _pipeline(client)
    ds = client.get("/api/v1/datasets").json()["data"]["items"][0]
    archive = _post(client, "quant-archives", dict(
        hypothesis="五日排序在真实样本外可复核",
        prediction_id=pipe["pred"],
        backtest_task_id=pipe["backtest"],
        strategy_version_id=pipe["strategy"]["strategy_version_id"],
    ))
    assert archive.status_code == 201, archive.text
    record = archive.json()["data"]
    assert record["dataset_id"] == ds["id"]
    assert record["prediction_id"] == pipe["pred"]
    assert record["training_task_id"] == pipe["train"]
    assert record["model_id"]
    assert record["factor_spec"]
    trace = client.get("/api/v1/quant-archives/" + record["id"] + "/trace")
    assert trace.status_code == 200, trace.text
    steps = [item["step"] for item in trace.json()["data"]["steps"]]
    assert steps == ["hypothesis", "dataset", "factors", "training", "model",
                     "prediction", "backtest", "model_review", "strategy_review"]
    assert trace.json()["data"]["rating"]["admission_blocked"] is False
    assert trace.json()["data"]["rating"]["numeric_gates"]["applied"] is False

    review = _post(client, "quant-reviews", dict(archive_id=record["id"], reason="建立草稿"))
    assert review.status_code == 201, review.text
    body = review.json()["data"]
    assert body["status"] == "draft" and body["allowed"] == ["pending", "archived"]
    pending = client.post("/api/v1/quant-reviews/" + body["id"] + "/transition",
                          json=dict(version=body["version"], status="pending", reason="提交评审"))
    assert pending.status_code == 200, pending.text
    passed = client.post("/api/v1/quant-reviews/" + body["id"] + "/transition",
                         json=dict(version=pending.json()["data"]["version"], status="passed",
                                   reason="证据齐全，绩效阈值仍待确认"))
    assert passed.status_code == 200, passed.text
    assert passed.json()["data"]["status"] == "passed"
    stale = client.post("/api/v1/quant-reviews/" + body["id"] + "/transition",
                        json=dict(version=1, status="archived", reason="过期版本"))
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "STALE_STRATEGY_REVIEW"

    acc = _paper_account(client, ds["config"]["pit_dataset_id"])
    blocked = client.post("/api/v1/strategy-deployments", json=dict(
        name="No admission", strategy_id=pipe["strategy"]["id"], account_id=acc["id"]))
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PAPER_ADMISSION_REQUIRED"

    admitted = _post(client, "paper-admissions", dict(
        review_id=body["id"], strategy_version_id=pipe["strategy"]["strategy_version_id"],
        account_id=acc["id"], reason="人工确认模拟准入"))
    assert admitted.status_code == 201, admitted.text
    admission = admitted.json()["data"]
    assert admission["status"] == "confirmed"
    assert admission["real_capital"] is False and admission["live_broker"] is False
    assert admission["frozen"]["paper_only"] is True

    deployed = client.post("/api/v1/strategy-deployments", json=dict(
        name="Admitted ranks", strategy_id=pipe["strategy"]["id"], account_id=acc["id"],
        max_orders_per_run=2))
    assert deployed.status_code == 201, deployed.text
    run = _post(client, f"strategy-deployments/{deployed.json()['data']['id']}/run", {})
    assert run.status_code == 200, run.text
    assert run.json()["data"]["status"] == "succeeded"

    paused = client.post("/api/v1/paper-admissions/" + admission["id"] + "/action",
                         json=dict(action="pause", reason="人工暂停"))
    assert paused.status_code == 200 and paused.json()["data"]["status"] == "paused"
    paused_run = _post(client, f"strategy-deployments/{deployed.json()['data']['id']}/run", {})
    assert paused_run.status_code == 409
    assert paused_run.json()["error"]["code"] == "PAPER_ADMISSION_REQUIRED"

    restored = client.post("/api/v1/paper-admissions/" + admission["id"] + "/action",
                           json=dict(action="restore", reason="人工恢复"))
    assert restored.status_code == 200 and restored.json()["data"]["status"] == "restored"
    revoked = client.post("/api/v1/paper-admissions/" + admission["id"] + "/action",
                          json=dict(action="revoke", reason="人工撤销"))
    assert revoked.status_code == 200 and revoked.json()["data"]["status"] == "revoked"
    events = client.get("/api/v1/paper-admissions").json()["data"]["items"]
    assert events[0]["status"] == "revoked"
    with engine.begin() as db:
        actions = [row.action for row in db.execute(text(
            "SELECT action FROM quant_paper_admission_events WHERE admission_id=:id ORDER BY created_at, id"
        ), dict(id=admission["id"]))]
    assert actions == ["confirm", "pause", "restore", "revoke"]
    del space


def test_review_blocks_failed_verification_and_missing_oos(client):
    sign_in(client)
    train = submit_training(client)
    worker.execute.run(train, 1)
    trained = client.get("/api/v1/tasks/" + train).json()["data"]
    pred = trained["result"]["prediction_id"]
    ds = dict(id=trained["result"]["lineage"]["dataset_version_id"])
    archive = _post(client, "quant-archives", dict(
        hypothesis="缺少回测时不得通过", prediction_id=pred)).json()["data"]
    review = _post(client, "quant-reviews", dict(archive_id=archive["id"], reason="草稿")).json()["data"]
    pending = client.post("/api/v1/quant-reviews/" + review["id"] + "/transition",
                          json=dict(version=review["version"], status="pending", reason="提交")).json()["data"]
    blocked = client.post("/api/v1/quant-reviews/" + review["id"] + "/transition",
                          json=dict(version=pending["version"], status="passed", reason="强行通过"))
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "OOS_EVIDENCE_INSUFFICIENT"

    submitted = _post(client, "prediction-backtests", dict(prediction_id=pred))
    worker.execute.run(submitted.json()["data"]["task_id"], 1)
    with engine.begin() as db:
        db.execute(text("""
            UPDATE datasets SET config = jsonb_set(config, '{verification,verified}', 'false')
            WHERE id=:id
        """), dict(id=ds["id"]))
    failed = client.post("/api/v1/quant-reviews/" + review["id"] + "/transition",
                         json=dict(version=pending["version"], status="passed", reason="核验失败仍通过"))
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "DATA_VERIFICATION_FAILED"


def test_synthetic_paper_account_cannot_be_admitted(client):
    sign_in(client)
    pipe = _pipeline(client)
    archive = _post(client, "quant-archives", dict(
        hypothesis="模拟准入只用真实 PIT 账户", prediction_id=pipe["pred"],
        strategy_version_id=pipe["strategy"]["strategy_version_id"])).json()["data"]
    review = _post(client, "quant-reviews", dict(archive_id=archive["id"], reason="草稿")).json()["data"]
    pending = client.post("/api/v1/quant-reviews/" + review["id"] + "/transition",
                          json=dict(version=1, status="pending", reason="提交")).json()["data"]
    passed = client.post("/api/v1/quant-reviews/" + review["id"] + "/transition",
                         json=dict(version=pending["version"], status="passed", reason="通过"))
    assert passed.status_code == 200, passed.text
    rule = _post(client, "paper-rules", dict(name="Synth Rule")).json()["data"]
    synth = _post(client, "paper-accounts", dict(name="Synth Paper", rule_id=rule["id"]))
    assert synth.status_code == 201, synth.text
    denied = _post(client, "paper-admissions", dict(
        review_id=review["id"], strategy_version_id=pipe["strategy"]["strategy_version_id"],
        account_id=synth.json()["data"]["id"], reason="不应准入合成账户"))
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "PAPER_REAL_PIT_REQUIRED"
