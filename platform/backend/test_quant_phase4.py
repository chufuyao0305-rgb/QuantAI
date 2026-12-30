"""Phase 4: source verification, calendar/quality, trading rules, replay."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import pytest
from test_identity import client, sign_in

import cn_market_rules as cn
import dataset_quality
import exchange_calendar
import real_bars
import research_ledger
import source_verify


HALT = Path(__file__).parent / "fixtures" / "real_halt_evidence.json"
IPO = Path(__file__).parent / "fixtures" / "real_ipo_evidence.json"


def _recorded_dataset(sessions=None, drop_day=None, drop_bar=None):
    data = real_bars.load()
    bars = [bar for entry in data["instruments"].values() for bar in entry["bars"]]
    days = sorted({bar["date"] for bar in bars})
    if sessions:
        keep = set(days[:sessions])
        bars = [bar for bar in bars if bar["date"] in keep]
        days = days[:sessions]
    if drop_day:
        bars = [bar for bar in bars if bar["date"] != drop_day]
    if drop_bar:
        inst, day = drop_bar
        bars = [bar for bar in bars if not (bar["instrument"] == inst and bar["date"] == day)]
    start, end = days[0], days[-1]
    universe = {k: date.fromisoformat(v["listing_date"]) for k, v in data["instruments"].items()}
    manifest = dict(
        price_source="tencent_public_scraped", backtest_allowed=True, synthetic=False,
        start_date=start, end_date=end, price_basis=["raw"],
        files=dict(bars=dict(sha256="fixture-bars")),
        adjust_factors={k: v["factors"] for k, v in data["instruments"].items()},
        provenance=dict(capture=dict(requests_used=0)),
    )
    return dict(bars=bars, universe=universe, delisting={}, fundamentals=[], manifest=manifest)


def _halt_dataset():
    pack = json.loads(HALT.read_text(encoding="utf-8"))
    bars, evidence, universe = [], [], {}
    for inst, entry in pack["instruments"].items():
        universe[inst] = date.fromisoformat(entry["listing_date"])
        for row in entry["bars"]:
            item = dict(instrument=inst, date=row["date"], open=float(row["open"] or 0),
                        high=float(row["high"] or 0), low=float(row["low"] or 0),
                        close=float(row["close"] or 0),
                        volume_shares=float(row["volume"] or 0),
                        tradestatus=row["tradestatus"], halt_source=pack["source"])
            if row["tradestatus"] == "0":
                evidence.append(item)
            else:
                bars.append(item)
    days = sorted({b["date"] for b in bars} | {e["date"] for e in evidence})
    manifest = dict(price_source="tencent_public_scraped", backtest_allowed=True,
                    start_date=days[0], end_date=days[-1], files=dict(bars=dict(sha256="halt")),
                    provenance=dict(capture=dict(requests_used=1, provider="baostock",
                                                 captured_at=pack["captured_at"],
                                                 original_ids=sorted(universe),
                                                 content_sha256=pack["content_sha256"])))
    return dict(bars=bars, universe=universe, delisting={}, fundamentals=[], manifest=manifest), evidence


def test_archive_fixture_digest_and_coverage():
    assert source_verify.archive_digest() == source_verify.ARCHIVE_SHA256
    data = real_bars.load()
    assert data["source"].startswith("tencent_public_daily")
    assert len(data["instruments"]) == 5
    days = sorted({bar["date"] for entry in data["instruments"].values() for bar in entry["bars"]})
    assert days[0] == "2024-07-01" and days[-1] == "2024-12-31" and len(days) == 125
    cal = exchange_calendar.load()
    assert exchange_calendar.sessions("SH", "2024-07-01", "2024-12-31", cal) == days
    assert exchange_calendar.sessions("SZ", "2024-07-01", "2024-12-31", cal) == days


def test_source_verify_archive_independent_of_env_and_rejects_tamper():
    dataset = _recorded_dataset()
    same = source_verify.env_independent_conclusion(dataset)
    assert same["same"] is True and same["formal"]["verified"] is True
    assert same["formal"]["channel"] == "archive"
    tampered = deepcopy(dataset)
    tampered["bars"][0] = dict(tampered["bars"][0], close=float(tampered["bars"][0]["close"]) + 1)
    assert source_verify.verify(tampered)["verified"] is False
    counts_only = deepcopy(dataset)
    counts_only["manifest"]["adjust_factors"] = {}
    counts_only["manifest"]["provenance"] = dict(capture=dict(requests_used=99, cache_hits=99))
    record = source_verify.verify(counts_only)
    assert record["verified"] is False
    assert record["request_counts_are_not_proof"] is True
    missing = deepcopy(dataset)
    missing["manifest"] = {}
    assert source_verify.verify(missing)["verified"] is False
    cross = source_verify.verify(dataset, workspace_id="a", expected_workspace="b")
    assert "CROSS_WORKSPACE_REFERENCE" in cross["reasons"]


def test_quality_locates_removed_session_and_single_bar():
    full = _recorded_dataset()
    ready = dataset_quality.classify_dataset(full)
    assert ready["status"] == "ready"
    assert ready["completeness"] == 1
    assert ready["expected_records"] == 5 * 125

    missing_day = "2024-07-02"
    day_gap = dataset_quality.classify_dataset(_recorded_dataset(drop_day=missing_day))
    assert day_gap["status"] == "blocked"
    assert any(g.get("date") == missing_day for g in day_gap["gaps"])
    assert day_gap["unexplained_gaps"] == 5

    one = dataset_quality.classify_dataset(_recorded_dataset(drop_bar=("CN:SH:600519", "2024-07-03")))
    assert one["status"] == "blocked"
    assert any(g.get("instrument_id") == "CN:SH:600519" and g.get("date") == "2024-07-03" for g in one["gaps"])
    assert not any(g.get("instrument_id") == "CN:SZ:000001" and g.get("date") == "2024-07-03" for g in one["gaps"])


def test_confirmed_halt_is_not_tradable_and_peer_still_trades():
    dataset, evidence = _halt_dataset()
    quality = dataset_quality.classify_dataset(dataset, halt_evidence=evidence)
    halt_days = {(h["instrument_id"], h["date"]) for h in quality["halt_days"]}
    assert ("CN:SH:600070", "2024-09-04") in halt_days
    tradable = dataset_quality.tradable_bars(dataset, quality, evidence)
    assert not any(b["instrument"] == "CN:SH:600070" and b["date"] == "2024-09-04" for b in tradable)
    assert any(b["instrument"] == "CN:SZ:000001" and b["date"] == "2024-09-04" for b in tradable)
    missing_without_evidence = deepcopy(dataset)
    quality2 = dataset_quality.classify_dataset(missing_without_evidence, halt_evidence=[])
    assert quality2["status"] == "blocked"
    assert any(g.get("instrument_id") == "CN:SH:600070" and g.get("date") == "2024-09-04" for g in quality2["gaps"])


def test_quality_completeness_undefined_when_denominator_zero():
    dataset = _recorded_dataset()
    dataset["manifest"]["start_date"] = "2024-07-06"
    dataset["manifest"]["end_date"] = "2024-07-07"
    dataset["bars"] = []
    quality = dataset_quality.classify_dataset(dataset)
    assert quality["expected_records"] == 0
    assert quality["completeness"] is None
    assert quality["completeness_label"] == "不可计算"


def test_rules_cover_limit_st_halt_stamp_transfer_and_ipo_window():
    assert cn.stamp_duty_rate("2023-08-27") == 0.001
    assert cn.stamp_duty_rate("2023-08-28") == 0.0005
    assert cn.transfer_fee_rate("2022-04-28") == 0.00002
    assert cn.transfer_fee_rate("2022-04-29") == 0.00001
    data = real_bars.load()
    bars = data["instruments"]["CN:SZ:000001"]["bars"]
    by_day = {b["date"]: b for b in bars}
    assert "2024-10-08" in by_day
    prev_day = max(d for d in by_day if d < "2024-10-08")
    prev, day = by_day[prev_day], by_day["2024-10-08"]
    ratio = cn.price_limit_ratio("CN:SZ:000001", day["date"])
    assert cn.limit_block_reason("buy", day["open"], prev["close"], ratio) == "LIMIT_UP_BLOCKED"
    pack = json.loads(HALT.read_text(encoding="utf-8"))
    st_bars = {r["date"]: r for r in pack["instruments"]["CN:SH:600070"]["bars"]}
    st_prev, st_day = st_bars["2024-08-26"], st_bars["2024-08-27"]
    st_ratio = cn.price_limit_ratio("CN:SH:600070", "2024-08-27", is_st=True)
    assert st_ratio == 0.05
    assert cn.limit_block_reason("buy", float(st_day["open"]), float(st_prev["close"]), st_ratio) == "LIMIT_UP_BLOCKED"
    pack = json.loads(IPO.read_text(encoding="utf-8"))
    ipo_bars = pack["instruments"]["CN:SH:603375"]["bars"]
    listed = pack["instruments"]["CN:SH:603375"]["listing_date"]
    day4, prev = ipo_bars[3], ipo_bars[2]
    sessions = len(exchange_calendar.sessions("SH", listed, day4["date"]))
    assert sessions == 4
    assert cn.ipo_unlimited("CN:SH:603375", day4["date"], sessions) is True
    real_ratio = cn.price_limit_ratio("CN:SH:603375", day4["date"], listing_sessions=sessions)
    assert real_ratio is None
    assert cn.limit_block_reason("buy", float(day4["open"]), float(prev["close"]), real_ratio) is None
    assert cn.limit_block_reason("buy", float(day4["open"]), float(prev["close"]), 0.10) == "LIMIT_UP_BLOCKED"
    day6 = ipo_bars[5]
    sessions6 = len(exchange_calendar.sessions("SH", listed, day6["date"]))
    assert sessions6 == 6
    assert cn.ipo_unlimited("CN:SH:603375", day6["date"], sessions6) is False
    assert cn.price_limit_ratio("CN:SH:603375", day6["date"], listing_sessions=sessions6) == 0.10
    snap = cn.rule_snapshot()
    assert snap["rule_version"] == cn.RULE_VERSION
    assert any(r["id"] == "stamp_duty_halved" for r in snap["rules"])


def test_ledger_replay_matches_fee_rule_precision():
    data = real_bars.load()
    bars = data["instruments"]["CN:SZ:000001"]["bars"][:5]
    day = bars[1]["date"]
    price = float(bars[1]["open"])
    fees = cn.fee_breakdown("buy", price, 100, day, instrument="CN:SZ:000001")
    orders = [dict(side="buy", instrument_id="CN:SZ:000001", date=day, price=price, shares=100)]
    ledger_bars = [dict(instrument_id="CN:SZ:000001", date=b["date"], close=b["close"]) for b in bars]
    replayed = research_ledger.replay(orders, ledger_bars, initial_cash=100000.0)
    buy_day = next(r for r in replayed["equity"] if r["date"] == day)
    expected_cash = 100000.0 - price * 100 - fees["total"]
    assert buy_day["cash"] == pytest.approx(expected_cash, abs=1e-6)
    assert fees["rule_version"] == cn.RULE_VERSION


def test_dense_panel_rejects_unexplained_gap():
    import datasets
    with pytest.raises(ValueError, match="INCOMPLETE_PIT_PANEL|UNEXPLAINED_GAPS|DATASET_QUALITY"):
        datasets._dense_pit_bars(_recorded_dataset(drop_bar=("CN:SH:600519", "2024-07-03")))


def test_dataset_api_quality_and_isolation(client):
    from test_identity import engine
    space, other = sign_in(client)
    with engine.begin() as db:
        pit_id, _ = real_bars.pit_dataset(db, space, sessions=40)
    created = client.post("/api/v1/datasets", json=dict(
        name="Phase4 quality", kind="pit_real", config=dict(pit_dataset_id=pit_id, prefer_adjust="raw")))
    assert created.status_code == 201, created.text
    body = created.json()["data"]
    assert body["verification"]["verified"] is True
    assert body["quality"]["status"] == "ready"
    assert body["quality"]["completeness"] == 1
    detail = client.get("/api/v1/datasets/" + body["id"])
    assert detail.status_code == 200
    assert detail.json()["data"]["quality"]["status"] == "ready"
    listed = client.get("/api/v1/datasets").json()["data"]
    assert listed["items"] and "isolated" in listed
    # Cross-workspace read is hidden.
    client.post("/api/v1/auth/workspace", json=dict(workspace_id=other))
    assert client.get("/api/v1/datasets/" + body["id"]).status_code in (403, 404)
    client.post("/api/v1/auth/workspace", json=dict(workspace_id=space))
    with engine.begin() as db:
        raw_id, _ = real_bars.pit_dataset(db, space, sessions=40)
        # Damage stored bars after registration path: recreate a second PIT and corrupt file.
        folder_root = __import__("snapshots").ROOT / space / "pit" / raw_id
        bars_path = folder_root / "bars.parquet"
        bars_path.write_bytes(bars_path.read_bytes() + b"x")
    broken = client.post("/api/v1/datasets", json=dict(
        name="broken", kind="pit_real", config=dict(pit_dataset_id=raw_id, prefer_adjust="raw")))
    assert broken.status_code in (409, 422)


def test_registered_dataset_isolated_after_source_damage(client):
    from test_identity import engine
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id, _ = real_bars.pit_dataset(db, space, sessions=40)
    created = client.post("/api/v1/datasets", json=dict(
        name="Phase4 isolate", kind="pit_real", config=dict(pit_dataset_id=pit_id, prefer_adjust="raw")))
    assert created.status_code == 201, created.text
    dataset_id = created.json()["data"]["id"]
    with engine.begin() as db:
        folder = __import__("snapshots").ROOT / space / "pit" / pit_id
        bars_path = folder / "bars.parquet"
        bars_path.write_bytes(bars_path.read_bytes() + b"y")
    listed = client.get("/api/v1/datasets").json()["data"]
    assert any(item["id"] == dataset_id for item in listed["isolated"])
    detail = client.get("/api/v1/datasets/" + dataset_id)
    assert detail.status_code == 200
    body = detail.json()["data"]
    assert body["isolated"] is True
    assert body["original_preserved"] is True
    train = client.post("/api/v1/trainings", json=dict(dataset_id=dataset_id),
                        headers={"Idempotency-Key": str(uuid4())})
    assert train.status_code in (404, 409, 422)


def test_missing_calendar_cannot_claim_completeness(monkeypatch):
    def boom(path=None):
        raise ValueError("CALENDAR_UNVERIFIED")
    monkeypatch.setattr(exchange_calendar, "load", boom)
    quality = dataset_quality.classify_dataset(_recorded_dataset())
    assert quality["status"] == "blocked"
    assert quality["completeness"] is None or "CALENDAR_UNVERIFIED" in quality["reasons"]
    assert "CALENDAR_UNVERIFIED" in quality["reasons"]


def test_ex_dividend_uses_real_factor_change_without_double_count():
    data = real_bars.load()
    entry = data["instruments"]["CN:SH:601318"]
    factors = entry["factors"]["hfq"]
    bars = [bar for bar in entry["bars"] if bar["date"] in ("2024-07-25", "2024-07-26")]
    assert [bar["date"] for bar in bars] == ["2024-07-25", "2024-07-26"]
    adjusted, ok = cn.apply_sina_adjust(bars, factors, kind="hfq")
    assert ok is True
    assert adjusted[0]["adj_factor"] != adjusted[1]["adj_factor"]
    raw_drop = bars[1]["close"] / bars[0]["close"] - 1
    adj_drop = adjusted[1]["close"] / adjusted[0]["close"] - 1
    assert raw_drop < 0
    assert abs(adj_drop) < abs(raw_drop)
    # Research prices already embed the corporate action; adding the raw gap again would double-count.
    assert abs(raw_drop - adj_drop) > 1e-4


def test_halt_valuation_marks_stale_price_and_is_not_tradable():
    dataset, evidence = _halt_dataset()
    quality = dataset_quality.classify_dataset(dataset, halt_evidence=evidence)
    tradable = dataset_quality.tradable_bars(dataset, quality, evidence)
    assert not any(b["instrument"] == "CN:SH:600070" and b["date"] == "2024-09-04" for b in tradable)
    bars = [dict(instrument_id=b["instrument"], date=b["date"], close=b["close"]) for b in tradable
            if b["instrument"] == "CN:SH:600070"]
    orders = [dict(side="buy", instrument_id="CN:SH:600070", date="2024-08-26",
                   price=float(next(b["close"] for b in bars if b["date"] == "2024-08-26")), shares=100)]
    calendar_days = exchange_calendar.sessions("SH", "2024-08-26", "2024-09-13")
    replayed = research_ledger.replay(orders, bars, initial_cash=100000.0, calendar_days=calendar_days)
    halt_row = next(r for r in replayed["equity"] if r["date"] == "2024-09-04")
    stale = halt_row["stale"]["CN:SH:600070"]
    assert stale["tradable"] is False
    assert stale["price_date"] < "2024-09-04"
    assert stale["stale_days"] >= 1


def test_fee_rule_effective_dates_change_independent_cash():
    price, shares = 10.0, 1000
    before = cn.fee_breakdown("sell", price, shares, "2023-08-27", instrument="CN:SZ:000001")
    after = cn.fee_breakdown("sell", price, shares, "2023-08-28", instrument="CN:SZ:000001")
    assert before["stamp_duty"] != after["stamp_duty"]
    bars = [dict(instrument_id="CN:SZ:000001", date="2023-08-27", close=price),
            dict(instrument_id="CN:SZ:000001", date="2023-08-28", close=price)]
    first = research_ledger.replay(
        [dict(side="sell", instrument_id="CN:SZ:000001", date="2023-08-27", price=price, shares=shares)],
        bars, initial_cash=0.0)
    # Selling without inventory is still a fee/cash identity check against the rule table.
    expected_before = shares * price - before["total"]
    expected_after = shares * price - after["total"]
    assert expected_before != expected_after
    sell_after = research_ledger.replay(
        [dict(side="sell", instrument_id="CN:SZ:000001", date="2023-08-28", price=price, shares=shares)],
        bars, initial_cash=0.0)
    assert first["final_cash"] == pytest.approx(expected_before, abs=1e-6)
    assert sell_after["final_cash"] == pytest.approx(expected_after, abs=1e-6)


def _trained_prediction(client):
    from test_trainings import submit_training
    import worker
    train = submit_training(client)
    worker.execute.run(train, 1)
    detail = client.get("/api/v1/tasks/" + train).json()["data"]
    assert detail["status"] == "succeeded", detail
    return detail["result"]["prediction_id"]


def test_direct_and_versioned_prediction_runs_match_same_dates(client):
    import worker
    sign_in(client)
    prediction_id = _trained_prediction(client)
    direct = client.post("/api/v1/prediction-backtests", json=dict(prediction_id=prediction_id),
                         headers={"Idempotency-Key": str(uuid4())})
    assert direct.status_code == 202, direct.text
    direct_id = direct.json()["data"]["task_id"]
    worker.execute.run(direct_id, 1)
    direct_run = client.get("/api/v1/prediction-backtests/" + direct_id).json()["data"]
    assert direct_run["status"] == "succeeded", direct_run
    family = client.post("/api/v1/strategies", json=dict(
        name="Phase4 aligned", kind="prediction_topk_dropout", prediction_id=prediction_id,
        params=dict(topk=2, n_drop=1)), headers={"Idempotency-Key": str(uuid4())})
    assert family.status_code == 201, family.text
    version_id = family.json()["data"]["strategy_version_id"]
    versioned = client.post("/api/v1/prediction-backtests", json=dict(strategy_version_id=version_id),
                            headers={"Idempotency-Key": str(uuid4())})
    assert versioned.status_code == 202, versioned.text
    versioned_id = versioned.json()["data"]["task_id"]
    worker.execute.run(versioned_id, 1)
    versioned_run = client.get("/api/v1/prediction-backtests/" + versioned_id).json()["data"]
    assert versioned_run["status"] == "succeeded", versioned_run
    direct_result, versioned_result = direct_run["result"], versioned_run["result"]
    assert [row["date"] for row in direct_result["equity"]] == [row["date"] for row in versioned_result["equity"]]
    assert direct_result["orders"] == versioned_result["orders"]
    assert direct_result["equity"] == versioned_result["equity"]
    first_replay = client.post("/api/v1/prediction-backtests/" + versioned_id + "/reproductions", json={},
                               headers={"Idempotency-Key": str(uuid4())})
    assert first_replay.status_code == 202, first_replay.text
    worker.execute.run(first_replay.json()["data"]["task_id"], 1)
    second_replay = client.post("/api/v1/prediction-backtests/" + versioned_id + "/reproductions", json={},
                                headers={"Idempotency-Key": str(uuid4())})
    assert second_replay.status_code == 202, second_replay.text
    worker.execute.run(second_replay.json()["data"]["task_id"], 1)
    replay_a = client.get("/api/v1/prediction-backtests/" + first_replay.json()["data"]["task_id"]).json()["data"]["result"]
    replay_b = client.get("/api/v1/prediction-backtests/" + second_replay.json()["data"]["task_id"]).json()["data"]["result"]
    assert replay_a["orders"] == replay_b["orders"] == versioned_result["orders"]
    assert replay_a["equity"] == replay_b["equity"] == versioned_result["equity"]
    assert replay_a["metrics"] == replay_b["metrics"] == versioned_result["metrics"]


def test_rule_or_calendar_change_is_visible_and_keeps_original_report(client, monkeypatch):
    import importlib
    import worker
    import cn_market_rules
    import exchange_calendar
    sign_in(client)
    prediction_id = _trained_prediction(client)
    family = client.post("/api/v1/strategies", json=dict(
        name="Phase4 freeze", kind="prediction_topk_dropout", prediction_id=prediction_id,
        params=dict(topk=2, n_drop=1)), headers={"Idempotency-Key": str(uuid4())})
    assert family.status_code == 201, family.text
    version_id = family.json()["data"]["strategy_version_id"]
    first = client.post("/api/v1/prediction-backtests", json=dict(strategy_version_id=version_id),
                        headers={"Idempotency-Key": str(uuid4())})
    assert first.status_code == 202, first.text
    first_id = first.json()["data"]["task_id"]
    worker.execute.run(first_id, 1)
    original = client.get("/api/v1/prediction-backtests/" + first_id).json()["data"]
    assert original["status"] == "succeeded", original
    original_rule = original["result"]["manifest"]["rule_version"]
    original_calendar = original["result"]["manifest"]["calendar_version"]
    original_orders = original["result"]["orders"]
    monkeypatch.setattr(cn_market_rules, "RULE_VERSION", original_rule + "-changed")
    blocked = client.post("/api/v1/prediction-backtests/" + first_id + "/reproductions", json={},
                          headers={"Idempotency-Key": str(uuid4())})
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "RULE_VERSION_INCOMPATIBLE"
    kept = client.get("/api/v1/prediction-backtests/" + first_id).json()["data"]["result"]
    assert kept["orders"] == original_orders
    assert kept["manifest"]["rule_version"] == original_rule
    monkeypatch.setattr(cn_market_rules, "RULE_VERSION", original_rule)
    monkeypatch.setattr(exchange_calendar, "version_id", lambda calendar=None: original_calendar + "-changed")
    blocked_cal = client.post("/api/v1/prediction-backtests/" + first_id + "/reproductions", json={},
                              headers={"Idempotency-Key": str(uuid4())})
    assert blocked_cal.status_code == 409, blocked_cal.text
    assert blocked_cal.json()["error"]["code"] == "CALENDAR_VERSION_INCOMPATIBLE"
    kept_cal = client.get("/api/v1/prediction-backtests/" + first_id).json()["data"]["result"]
    assert kept_cal["orders"] == original_orders
    assert kept_cal["manifest"]["calendar_version"] == original_calendar
    monkeypatch.undo()
    rules_path = Path(cn_market_rules.__file__)
    original_text = rules_path.read_text(encoding="utf-8")
    changed_rule = original_rule + "-changed"
    try:
        rules_path.write_text(
            original_text.replace(f'RULE_VERSION = "{original_rule}"', f'RULE_VERSION = "{changed_rule}"'),
            encoding="utf-8")
        importlib.reload(cn_market_rules)
        changed = client.post("/api/v1/prediction-backtests", json=dict(strategy_version_id=version_id),
                              headers={"Idempotency-Key": str(uuid4())})
        assert changed.status_code == 202, changed.text
        changed_id = changed.json()["data"]["task_id"]
        worker.execute.run(changed_id, 1)
        changed_run = client.get("/api/v1/prediction-backtests/" + changed_id).json()["data"]
        assert changed_run["status"] == "succeeded", changed_run
        assert changed_run["result"]["manifest"]["rule_version"] == changed_rule
        comparison = client.post("/api/v1/backtest-comparisons", json=dict(runs=[
            dict(kind="prediction_backtest", run_id=first_id),
            dict(kind="prediction_backtest", run_id=changed_id),
        ]), headers={"Idempotency-Key": str(uuid4())})
        assert comparison.status_code == 201, comparison.text
        body = comparison.json()["data"]
        assert body["comparability"]["comparable"] is False
        assert "rule_version" in [item["field"] for item in body["comparability"]["differences"]]
        still = client.get("/api/v1/prediction-backtests/" + first_id).json()["data"]["result"]
        assert still["orders"] == original_orders
        assert still["manifest"]["rule_version"] == original_rule
    finally:
        rules_path.write_text(original_text, encoding="utf-8")
        importlib.reload(cn_market_rules)
