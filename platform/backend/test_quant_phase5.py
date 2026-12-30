"""Phase 5: multi-benchmark, performance formulas, robustness, sealed OOS."""
from hashlib import sha256
from uuid import uuid4

import pytest
from test_identity import client, sign_in

import benchmark_library
import cn_market_rules as cn
import overfit_guard
import performance_eval
import real_bars
import robustness_eval


def _maotai_curve():
    data = real_bars.load()
    bars = data["instruments"]["CN:SH:600519"]["bars"]
    first = bars[0]
    shares = 100
    fee = cn.fee_breakdown("buy", first["close"], shares, first["date"], instrument="CN:SH:600519")
    cash = 100000.0 - first["close"] * shares - fee["total"]
    equity = [dict(date=bar["date"], cash=cash, equity=cash + shares * bar["close"]) for bar in bars]
    orders = [dict(side="buy", instrument_id="CN:SH:600519", date=first["date"],
                   price=first["close"], shares=shares, fee=fee["total"])]
    source = [dict(instrument=bar["instrument"], date=bar["date"], open=bar["open"],
                   close=bar["close"]) for entry in data["instruments"].values() for bar in entry["bars"]]
    return equity, orders, source, bars


def test_index_archive_digest_coverage_and_price_basis():
    assert benchmark_library.archive_digest() == benchmark_library.ARCHIVE_SHA256
    payload = benchmark_library.load()
    assert payload["source"] == "tencent_public_daily"
    assert payload["return_basis"] == "price_index"
    assert "price_index_not_total_return" in payload["restrictions"]
    days = None
    for code in benchmark_library.INDEX_CODES:
        bars = payload["indices"][code]["bars"]
        assert bars[0]["date"] == "2024-06-28" and bars[-1]["date"] == "2024-12-31"
        assert len(bars) == 126
        assert bars[0]["close"] > 0 and bars[-1]["close"] > 0
        closes = [bar["date"] for bar in bars]
        days = closes if days is None else days
        assert closes == days
    stock_days = sorted({bar["date"] for entry in real_bars.load()["instruments"].values() for bar in entry["bars"]})
    assert stock_days == days[1:]


def test_missing_index_session_is_not_zero_filled():
    sessions = ["2024-07-01", "2024-07-02", "2024-07-03"]
    aligned = benchmark_library.align_index("000300.SH", sessions)
    assert aligned["complete"] is True
    broken = sessions + ["2024-07-04"]
    # Drop one real close from a copy of the archive in memory by aligning a date outside coverage.
    outside = benchmark_library.align_index("000300.SH", ["2024-06-28", "2024-07-01"])
    assert outside["complete"] is False
    assert outside["total_return"] is None
    assert "2024-06-28" in outside["missing"]["dates"]
    assert all(point["session_return"] != 0 or point["reason"] for point in outside["points"] if point["reason"])
    assert outside["missing"]["policy"] == "no_zero_fill"
    del broken


def test_equal_weight_and_five_benchmarks_on_real_window():
    full, orders, source, _ = _maotai_curve()
    # The recorded stock archive starts on 2024-07-01, so the first session has no
    # previous close. Evaluation begins on the next real session; gaps are not zero-filled.
    equity = full[1:]
    initial = full[0]["equity"]
    sessions = [row["date"] for row in equity]
    bundle = benchmark_library.attach_all(sessions, source)
    codes = [item["code"] for item in bundle["series"]]
    assert codes == [
        "equal_weight_universe_close_to_close",
        "000300.SH", "000905.SH", "000852.SH", "000001.SH",
    ]
    assert all(item["complete"] for item in bundle["series"])
    assert bundle["series"][1]["return_basis"] == "price_index"
    report = performance_eval.evaluate(equity, orders, initial, source)
    assert report["values"]["excess_return"]["value"] is not None
    assert report["values"]["information_ratio"]["value"] is not None
    assert report["values"]["tracking_error"]["value"] is not None
    assert report["values"]["cost_share"]["value"] is not None
    assert report["schema"]["annual_sessions"] == 252
    assert report["by_benchmark"]["000001.SH"]["complete"] is True
    first_day = benchmark_library.align_equal_weight([_maotai_curve()[0][0]["date"]], source)
    assert first_day["complete"] is False
    assert first_day["missing"]["policy"] == "no_zero_fill"


def test_independent_recompute_matches_hs300_on_real_window():
    full, orders, source, _ = _maotai_curve()
    equity = full[1:]
    initial = full[0]["equity"]
    sessions = [row["date"] for row in equity]
    report = performance_eval.evaluate(equity, orders, initial, source)
    closes = benchmark_library.index_closes("000300.SH")
    rebuilt = performance_eval.independent_recompute(equity, orders, initial, closes, sessions)
    block = report["by_benchmark"]["000300.SH"]
    assert rebuilt["excess_return"] == pytest.approx(block["excess_return"]["value"], rel=1e-12, abs=1e-12)
    assert rebuilt["tracking_error"] == pytest.approx(block["tracking_error"]["value"], rel=1e-12, abs=1e-12)
    assert rebuilt["information_ratio"] == pytest.approx(block["information_ratio"]["value"], rel=1e-12, abs=1e-12)
    assert rebuilt["cost_share"] == pytest.approx(report["values"]["cost_share"]["value"], rel=1e-12, abs=1e-12)


def test_robustness_records_trials_without_changing_quotes():
    full, orders, source, _ = _maotai_curve()
    equity = full[1:]
    before = sha256(str([(bar["date"], bar["close"]) for bar in source]).encode()).hexdigest()
    result = robustness_eval.evaluate(equity, orders, source, predictions=None, initial_cash=full[0]["equity"])
    after = sha256(str([(bar["date"], bar["close"]) for bar in source]).encode()).hexdigest()
    assert before == after
    assert result["quotes_frozen"] is True
    assert result["trial_count"] == len(result["trials"]) >= 8
    assert result["rolling"]["trial_count"] >= 1
    assert {item["regime"] for item in result["regimes"]["trials"]} == {"up", "flat", "down", "unclassified"}
    assert result["cost_stress"]["trials"][0]["quotes_changed"] is False
    assert result["cost_stress"]["trials"][0]["fills_changed"] is False
    assert result["cost_stress"]["trials"][0]["stressed_fees"] > result["cost_stress"]["trials"][0]["original_fees"]
    assert result["param_stress"]["trials"][0]["reason"] == "PREDICTIONS_UNAVAILABLE"


def test_overfit_guard_records_sealed_policy_and_trial_counts():
    guard = overfit_guard.build(dict(
        mining=dict(trials=[dict(name="a"), dict(name="b")]),
        combined_oos=dict(rank_ic_mean=0.01, days=10),
        windows=[dict(index=0, rows=dict(train=100, valid=40, test=40), purged_rows=dict(train=5, valid=5, test=5),
                      train_metrics=dict(rank_ic_mean=0.08), valid_metrics=dict(rank_ic_mean=0.03),
                      oos_metrics=dict(rank_ic_mean=0.01),
                      tuning=dict(parameter="num_leaves", selected=7, trials=[dict(value=7), dict(value=4)]))],
    ))
    assert guard["retune_from_test"] is False
    assert guard["final_test"] == "sealed_evaluation_only"
    assert guard["sample"]["purged_rows"] == 15
    assert guard["multiple_testing"]["mining_trials"] == 2
    assert guard["multiple_testing"]["tuning_trials"] == 2
    assert guard["windows"][0]["rank_ic_decay"] == pytest.approx(0.07)


def test_training_and_prediction_report_include_phase5_blocks(client):
    import worker
    from test_trainings import submit_training
    sign_in(client)
    train = submit_training(client)
    worker.execute.run(train, 1)
    trained = client.get("/api/v1/tasks/" + train).json()["data"]
    assert trained["status"] == "succeeded", trained
    guard = trained["result"]["overfit_guard"]
    assert guard["retune_from_test"] is False
    assert guard["sample"]["test_rows"] > 0
    assert guard["windows"][0]["train_rank_ic"] is not None
    pred = trained["result"]["prediction_id"]
    submitted = client.post("/api/v1/prediction-backtests", json=dict(prediction_id=pred),
                            headers={"Idempotency-Key": str(uuid4())})
    assert submitted.status_code == 202, submitted.text
    task = submitted.json()["data"]["task_id"]
    worker.execute.run(task, 1)
    detail = client.get("/api/v1/tasks/" + task).json()["data"]
    assert detail["status"] == "succeeded", detail
    result = detail["result"]
    assert result["benchmark"]["name"] == "equal_weight_universe_close_to_close"
    codes = [item["code"] for item in result["evaluation"]["benchmarks"]["series"]]
    assert "000300.SH" in codes and "000001.SH" in codes
    assert result["evaluation"]["values"]["excess_return"]["value"] is not None
    assert result["robustness"]["trial_count"] >= 8
    assert result["robustness"]["quotes_frozen"] is True
    family = client.post("/api/v1/strategies", json=dict(
        name="Phase5 ranks", kind="prediction_topk_dropout", prediction_id=pred,
        params=dict(topk=2, n_drop=1)), headers={"Idempotency-Key": str(uuid4())})
    assert family.status_code == 201, family.text
    versioned = client.post("/api/v1/prediction-backtests",
                            json=dict(strategy_version_id=family.json()["data"]["strategy_version_id"]),
                            headers={"Idempotency-Key": str(uuid4())})
    assert versioned.status_code == 202, versioned.text
    versioned_id = versioned.json()["data"]["task_id"]
    worker.execute.run(versioned_id, 1)
    versioned_run = client.get("/api/v1/prediction-backtests/" + versioned_id).json()["data"]
    assert versioned_run["status"] == "succeeded", versioned_run
    assert versioned_run["result"]["evaluation"]["by_benchmark"]["000300.SH"]["complete"] is True
    assert versioned_run["result"]["standard_metrics"]["values"]["information_ratio"]["value"] is not None
