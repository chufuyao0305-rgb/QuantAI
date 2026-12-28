"""Tests for Stage 5: AI+Quant fusion divergence (GAP-10) & real A-share alerts + webhooks (GAP-13)."""
from datetime import date, timedelta
import hashlib
import hmac
import json
from uuid import uuid4

import alert_webhooks
import joint_screens
import pit_data
import worker
from test_identity import client, engine, sign_in


def _post(c, path, body, key=None):
    return c.post("/api/v1/" + path, json=body, headers={"Idempotency-Key": key or str(uuid4())})


def test_webhook_ssrf_guard_and_channel_formatters():
    for bad in (
        "http://hooks.example.com/abc",
        "https://127.0.0.1/hook",
        "https://localhost/hook",
        "https://10.0.0.5/hook",
        "https://192.168.1.10/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://user:pass@hooks.example.com/abc",
        "file:///etc/passwd",
    ):
        try:
            alert_webhooks.validate_webhook_url(bad, allow_local=False)
        except ValueError as err:
            assert str(err) in ("WEBHOOK_URL_INVALID", "WEBHOOK_SSRF_BLOCKED"), (bad, err)
        else:
            raise AssertionError(f"Expected SSRF/URL rejection for {bad}")

    masked = alert_webhooks.mask_url("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=super-secret-token")
    assert "super-secret-token" not in masked
    assert masked.startswith("https://qyapi.weixin.qq.com/")

    event = dict(
        alert_id="a1", rule_name="平安银行突破", metric="price_close",
        instrument="CN:SZ:000001", value="12.50", comparator="gte", threshold="12.00",
        observed_at="2024-03-01T15:00:00+08:00", synthetic=False,
    )
    wc = alert_webhooks.format_payload("wecom", event)
    assert wc["msgtype"] == "markdown"
    assert "**监控对象**：000001（真实 A 股）" in wc["markdown"]["content"]
    assert "CN:SZ:" not in wc["markdown"]["content"]
    fs = alert_webhooks.format_payload("feishu", event)
    assert fs["msgtype"] == "text" and "平安银行突破" in fs["content"]["text"]
    gn = alert_webhooks.format_payload("generic", event)
    assert gn["event"] == "quantai.alert.triggered" and gn["synthetic"] is False


def test_joint_live_validate_output_accepts_independent_ai_stance():
    from engines.tradingagents import COMMIT
    from strategy_versions import digest

    evidence = dict(
        schema_version=1,
        instrument="CN:SZ:000001",
        as_of="2024-02-05",
        available_at="2024-02-05T15:00:00+08:00",
        prediction_id=str(uuid4()),
        prediction_sha256="0" * 64,
        snapshot_version="v1",
        quant_context=dict(raw_score=0.12, quant_rank=1, quant_score=100.0, universe_size=3, quant_stance="bullish"),
        bars=[dict(instrument_id="CN:SZ:000001", date="2024-02-05", open=10.0, close=10.5)],
    )
    ev_hash = digest(evidence)
    citation = dict(
        snapshot_version="v1", instrument="CN:SZ:000001", date="2024-02-05",
        fields=["open", "close"], evidence_sha256=ev_hash,
    )
    answer = dict(
        schema_version=1, instrument="CN:SZ:000001", as_of="2024-02-05",
        label="up_session", ai_stance="bearish",
        assessment="Despite top quant rank, short-term overbought risk warrants bearish caution.",
        evidence_sha256=ev_hash, citations=[citation],
    )
    engine_result = dict(
        commit=COMMIT, transport_calls=1, external_calls=1,
        mode="deepseek_live", estimated_peak_amount="0.01",
        answer=json.dumps(answer),
    )
    out = joint_screens.validate_output(evidence, engine_result)
    assert out["evaluation"]["ai_stance"] == "bearish"
    assert out["synthetic"] is False

    # Invalid ai_stance must be rejected
    bad_answer = dict(answer, ai_stance="invalid_stance")
    bad_engine = dict(engine_result, answer=json.dumps(bad_answer))
    try:
        joint_screens.validate_output(evidence, bad_engine)
    except ValueError as err:
        assert str(err) == "JOINT_LABEL_INVALID"
    else:
        raise AssertionError("Expected JOINT_LABEL_INVALID for invalid ai_stance")


def test_webhook_crud_hmac_and_real_pit_paper_alert_fanout(client, monkeypatch):
    space, _ = sign_in(client)

    # SSRF rejected via API
    bad = client.post("/api/v1/alert-webhooks", json=dict(
        name="Bad SSRF", channel="generic", url="https://127.0.0.1/internal", enabled=True,
    ))
    assert bad.status_code == 422, bad.text

    # Create valid webhooks (skip live DNS resolution in offline test environment)
    monkeypatch.setattr(alert_webhooks, "validate_webhook_url", lambda u, allow_local=None: u)
    w_res = client.post("/api/v1/alert-webhooks", json=dict(
        name="Ops Generic", channel="generic", url="https://hooks.example.com/v1/secret-token-1234",
        secret="top-secret-key", enabled=True,
    ))
    assert w_res.status_code == 201, w_res.text
    wh = w_res.json()["data"]
    assert "secret-token-1234" not in wh["url_masked"]
    assert wh["has_secret"] is True and "secret" not in wh

    # Mock HTTP opener to inspect outgoing payloads & HMAC signature
    sent = []

    class _Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_opener(req, timeout=5.0):
        raw = req.data
        sent.append(dict(url=req.full_url, headers=dict(req.header_items()), body=json.loads(raw.decode("utf-8")), raw=raw))
        return _Resp()

    monkeypatch.setattr(alert_webhooks, "urlopen", fake_opener)

    # Test send endpoint
    with engine.begin() as db:
        test_out = alert_webhooks.send_test(db, space, wh["id"], opener=fake_opener)
    assert test_out["ok"] is True
    assert len(sent) == 1
    expected_sig = "sha256=" + hmac.new(b"top-secret-key", sent[0]["raw"], hashlib.sha256).hexdigest()
    assert sent[0]["headers"].get("X-quantai-signature") == expected_sig

    # Toggle disable -> enable via PUT
    t1 = client.put(f"/api/v1/alert-webhooks/{wh['id']}", json=dict(enabled=False))
    assert t1.status_code == 200 and t1.json()["data"]["enabled"] is False
    t2 = client.put(f"/api/v1/alert-webhooks/{wh['id']}", json=dict(enabled=True))
    assert t2.status_code == 200 and t2.json()["data"]["enabled"] is True

    # Build a real A-share PIT paper account and bind a real CN:SZ:000001 alert rule!
    dates = [date(2024, 2, 1) + timedelta(days=i) for i in range(6)]
    bars = []
    for inst, base in (("CN:SZ:000001", 12.0), ("CN:SH:600519", 1600.0)):
        for i, d in enumerate(dates):
            c = round(base + i * 0.5, 2)
            bars.append(dict(
                instrument=inst, date=d.isoformat(), open=c, high=c + 0.2, low=c - 0.2, close=c,
                volume_shares=100000, amount_cny=c * 100000, available_at=f"{d.isoformat()}T15:00:00+08:00",
            ))
    prepared = pit_data.build(
        bars, [],
        [dict(instrument_id="CN:SZ:000001", listing_date=date(1991, 4, 3)),
         dict(instrument_id="CN:SH:600519", listing_date=date(2001, 8, 27))],
        dates[0], dates[-1],
        {"CN:SZ:000001": dict(hfq=[dict(date=dates[0].isoformat(), factor=1.0)], qfq=[]),
         "CN:SH:600519": dict(hfq=[dict(date=dates[0].isoformat(), factor=1.0)], qfq=[])},
        requests_used=0,
    )
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)

    p_rule = client.post("/api/v1/paper-rules", json=dict(
        name="CN Alert Rule", fee_rate="0.0003", minimum_fee="5", participation="0.2",
    )).json()["data"]
    acc_res = _post(client, "paper-accounts", dict(
        name="Real CN Alert Account", rule_id=p_rule["id"], initial_cash="500000", pit_dataset_id=pit_id,
    ))
    assert acc_res.status_code in (200, 201), acc_res.text
    acc = acc_res.json()["data"]
    assert acc["synthetic"] is False

    # Synthetic symbol must be rejected for real PIT paper account
    wrong_sym = _post(client, "alert-rules", dict(
        name="Wrong Synth", account_id=acc["id"], kind="price_close", instrument="SYNTH_0", threshold="1",
    ))
    assert wrong_sym.status_code == 422, wrong_sym.text

    # Real CN:SZ:000001 alert rule succeeds, evaluates, delivers in-app AND fans out to webhook!
    rule = _post(client, "alert-rules", dict(
        name="平安银行价格监控", account_id=acc["id"], kind="price_close",
        instrument="CN:SZ:000001", comparator="gte", threshold="10",
    ))
    assert rule.status_code == 201, rule.text
    r_data = rule.json()["data"]
    ev = _post(client, "alert-evaluations", dict(
        account_id=acc["id"],
        rule_version_ids=[r_data["versions"][0]["id"]],
        expected_session=acc["session"],
        expected_ledger_sha256=acc["ledger_sha256"],
    ))
    assert ev.status_code == 202, ev.text
    worker.execute.run(ev.json()["data"]["task_id"], 1)

    alerts = client.get("/api/v1/alerts").json()["data"]["items"]
    assert len(alerts) == 1
    entry = alerts[0]["alert"]
    assert entry["payload"]["synthetic"] is False
    assert entry["payload"]["observation"]["instrument"] == "CN:SZ:000001"

    sent.clear()
    worker.execute.run(entry["delivery"]["task_id"], 1)
    inbox = client.get("/api/v1/notifications").json()["data"]["items"]
    assert len(inbox) == 1
    assert inbox[0]["notification"]["payload"]["synthetic"] is False
    assert len(sent) == 1
    assert sent[0]["body"]["event"] == "quantai.alert.triggered"
    assert sent[0]["body"]["instrument"] == "CN:SZ:000001"
    assert sent[0]["body"]["synthetic"] is False

    # Delete webhook cleanly
    d_res = client.delete(f"/api/v1/alert-webhooks/{wh['id']}")
    assert d_res.status_code == 200
    assert client.get("/api/v1/alert-webhooks").json()["data"]["items"] == []
