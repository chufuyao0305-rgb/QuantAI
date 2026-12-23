"""Lake research pipeline: export from TDX day partitions, then the isolated Qlib run."""
from datetime import date, timedelta
import json
import random

import pytest

import pit_lake


def _synthetic_lake(n_inst=130, n_days=330, seed=7):
    rng = random.Random(seed)
    days, d = [], date(2024, 1, 2)
    while len(days) < n_days:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    codes = [f"CN:SH:6{i:05d}" for i in range(n_inst // 2)] + [f"CN:SZ:00{i:04d}" for i in range(n_inst - n_inst // 2)]
    close = [rng.uniform(5, 50) for _ in codes]
    drift = [rng.gauss(0, 0.0015) for _ in codes]
    amount_scale = [rng.uniform(1e6, 1e8) for _ in codes]
    special = dict(ex=codes[0], halt=codes[1], limit=codes[2], st=codes[3])
    ex_day, halt_days, limit_days = days[150], {days[200], days[201]}, {days[220], days[240]}
    for day in days:
        rows = []
        for i, inst in enumerate(codes):
            prev = round(close[i], 2)
            if inst == special["ex"] and day == ex_day:
                prev = round(prev - 1.0, 2)
            if inst == special["halt"] and day in halt_days:
                rows.append(dict(instrument_id=inst, date=day.isoformat(), name="停牌样本", prev_close=prev,
                                 open=0.0, high=0.0, low=0.0, close=prev, volume=0.0, amount=0.0))
                continue
            if inst == special["limit"] and day in limit_days:
                o = c = round(prev * 1.1, 2)
            else:
                o = round(prev * (1 + rng.gauss(0, 0.005)), 2)
                c = round(max(prev * (1 + drift[i] + rng.gauss(0, 0.02)), 0.5), 2)
            close[i] = c
            name = "*ST样本" if inst == special["st"] else f"样本{i}"
            rows.append(dict(instrument_id=inst, date=day.isoformat(), name=name, prev_close=prev, open=o,
                             high=max(o, c) * 1.01, low=min(o, c) * 0.99, close=c,
                             volume=amount_scale[i] / c, amount=amount_scale[i] * rng.uniform(0.5, 1.5)))
        pit_lake._write_parquet(pit_lake.lake_root() / "bars" / f"_tdx_day_{day.strftime('%Y%m%d')}.parquet", rows)
    return days, special, ex_day, halt_days, limit_days


def test_lake_export_and_qlib_rolling_backtest_reconciles(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    import lake_dataset_export
    import lake_research
    import pit_lake_reference

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    days, special, ex_day, halt_days, limit_days = _synthetic_lake()
    pit_lake_reference.build()

    out = tmp_path / "run" / "input"
    manifest = lake_dataset_export.export(out, days[0], days[-1], universe_size=100,
                                          liquidity_window=20, min_history=10)
    assert manifest["restrictions"] == ["scraped_public_unlicensed", "personal_only", "not_investment_advice"]
    bars = pq.read_table(out / "bars.parquet").to_pylist()
    universe = pq.read_table(out / "universe.parquet").to_pylist()
    sym = lake_dataset_export.qlib_symbol
    by_inst = {}
    for r in bars:
        by_inst.setdefault(r["instrument"], {})[r["date"]] = r

    assert not set(by_inst[sym(special["halt"])]) & halt_days, "suspended sessions must be absent"
    ex = by_inst[sym(special["ex"])]
    assert ex[days[149]]["factor"] == pytest.approx(1.0) and ex[ex_day]["factor"] > 1.0
    assert all(r["close"] / r["factor"] == pytest.approx(round(r["close"] / r["factor"], 2), abs=1e-6)
               for r in ex.values()), "raw price recoverable from hfq price and factor"
    lim = by_inst[sym(special["limit"])]
    assert {d for d, r in lim.items() if r["limit_buy"] > 0.5} == limit_days
    members = {r["instrument"] for r in universe}
    assert sym(special["st"]) not in members, "ST names are excluded from the universe"
    active = [sum(r["start_date"] <= d <= r["end_date"] for r in universe) for d in days]
    assert max(active) == 100 and len(members) >= 100, "monthly rotation, never more than N at once"
    assert active[:20] == [0] * 20, "no membership before the first month-end rebalance"

    from engines import qlib_env
    try:
        qlib_env.resolve_qlib_python()
    except Exception:
        pytest.skip("isolated Qlib interpreter unavailable")
    assert lake_research.DUMP_SCRIPT.exists()
    (out / "config.json").write_text(json.dumps(dict(
        train_sessions=120, valid_sessions=30, test_sessions=30, warmup_sessions=60, topk=20, n_drop=3,
        kernels=2, dump_workers=2, lgbm=dict(num_boost_round=60, num_leaves=15, num_threads=2, early_stopping_rounds=10),
        dump_script=str(lake_research.DUMP_SCRIPT))), encoding="utf-8")
    from engines.lake_research_process import run
    output = tmp_path / "run" / "output"
    result = run(lambda: True, out, output, timeout_seconds=900)

    assert result["dataset"]["version"] == manifest["version"]
    assert len(result["windows"]) >= 3 and result["features"]["count"] == 158
    recon = result["reconciliation"]
    assert recon["passed"], recon
    assert recon["fills"] > 0 and recon["equity_max_rel_diff"] < 1e-6 and recon["lot_violations"] == 0
    tests = [w["test"] for w in result["windows"]]
    assert all(a[1] < b[0] for a, b in zip(tests, tests[1:])), "test windows must not overlap"
    assert result["backtest"]["sessions"] > 60
    limit_sym = sym(special["limit"])
    bought_at_limit = [o for o in pq.read_table(output / "orders.parquet").to_pylist()
                       if o["filled"] > 0 and o["direction"] == 1 and o["instrument"] == limit_sym
                       and o["date"].date() in limit_days]
    assert not bought_at_limit
    summary = lake_research.result(result, output)
    assert len(json.dumps(summary)) < 200_000 and summary["artifacts"]


def test_diagnose_lake_research_identifies_cost_drag_and_suggests_tuning():
    from types import SimpleNamespace
    import lake_research
    import strategy_ai_draft

    fake_result = dict(
        dataset=dict(start_date="2021-12-20", end_date="2026-12-21", universe=dict(size=1500)),
        config=dict(train_sessions=250, valid_sessions=60, test_sessions=60, topk=50, n_drop=5, lgbm=dict(num_boost_round=1000)),
        oos=dict(rank_ic_mean=0.0529, rank_icir=0.3223, ic_positive_ratio=0.566),
        backtest=dict(
            total_return=-0.2236, benchmark_total_return=-0.0886,
            net=dict(annualized_return=-0.0374, max_drawdown=-0.5016),
            excess=dict(annualized_return=-0.0523, information_ratio=-0.35),
            turnover_mean=0.2008, cost_total_ratio=0.1662,
        ),
        reconciliation=dict(passed=True, equity_max_rel_diff=1.2e-8, lot_violations=0, fills=8260),
        windows=[
            dict(index=0, oos=dict(rank_ic_mean=0.063), top_features=[dict(feature="KLEN", gain=10.0)]),
            dict(index=1, oos=dict(rank_ic_mean=0.048), top_features=[dict(feature="KLEN", gain=9.0)]),
        ],
    )

    class _FakeDB:
        def execute(self, *_a, **_kw):
            return SimpleNamespace(first=lambda: SimpleNamespace(
                id="a496da27-491e-4760-8cd1-5d087c73ebf1", status="succeeded", result=fake_result, run_config=None
            ))

    diag = strategy_ai_draft.diagnose_lake_research(
        _FakeDB(), "ws-1", "u-1", "a496da27-491e-4760-8cd1-5d087c73ebf1",
        strategy_ai_draft.DiagnoseRequest(mode="offline"),
    )
    codes = {d["code"] for d in diag["diagnosis"]}
    assert "COST_DRAG_ALPHA" in codes and "HIGH_DRAWDOWN" in codes
    assert diag["observed_metrics"]["oos_rank_ic"] == pytest.approx(0.0529)
    assert diag["observed_metrics"]["reconciliation_passed"] is True
    assert diag["auto_persisted"] is False and diag["confirmation_required"] is True
    sc = diag["suggested_config"]
    assert sc["n_drop"] < 5 and sc["topk"] > 50
    validated = lake_research.LakeResearch.model_validate(sc)
    assert validated.n_drop < validated.topk

