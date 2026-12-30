"""Lake research pipeline: export from TDX day partitions, then the isolated Qlib run."""
from datetime import datetime
import json
import os
from pathlib import Path
import shutil

import pytest


def test_lake_export_and_qlib_rolling_backtest_reconciles(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    import lake_dataset_export
    import lake_research
    import pit_lake_reference

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    root = os.getenv("QUANTAI_TEST_REAL_LAKE_ROOT")
    if not root:
        pytest.skip("Set QUANTAI_TEST_REAL_LAKE_ROOT to an archived TDX lake for rolling research")
    files = sorted((Path(root) / "bars").glob("_tdx_day_????????.parquet"))[-330:]
    assert len(files) == 330, "Need at least 330 real TDX trading sessions"
    days = [datetime.strptime(f.stem[-8:], "%Y%m%d").date() for f in files]
    dest = tmp_path / "lake" / "bars"
    dest.mkdir(parents=True)
    for f in files:
        shutil.copyfile(f, dest / f.name)
    pit_lake_reference.build()

    out = tmp_path / "run" / "input"
    manifest = lake_dataset_export.export(out, days[0], days[-1], universe_size=100,
                                          liquidity_window=20, min_history=10)
    assert manifest["restrictions"] == ["scraped_public_unlicensed", "personal_only", "not_investment_advice"]
    bars = pq.read_table(out / "bars.parquet").to_pylist()
    universe = pq.read_table(out / "universe.parquet").to_pylist()
    assert bars and all(r["factor"] > 0 and r["close"] > 0 for r in bars)
    assert all(r["close"] / r["factor"] == pytest.approx(round(r["close"] / r["factor"], 2), abs=1e-5)
               for r in bars)
    limits = {(r["instrument"], r["date"]) for r in bars if r["limit_buy"] > 0.5}
    members = {r["instrument"] for r in universe}
    active = [sum(r["start_date"] <= d <= r["end_date"] for r in universe) for d in days]
    assert max(active) == 100 and len(members) >= 100, "monthly rotation, never more than N at once"
    assert active[0] == 0, "no membership before the first month-end rebalance"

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
    bought_at_limit = [o for o in pq.read_table(output / "orders.parquet").to_pylist()
                       if o["filled"] > 0 and o["direction"] == 1 and (o["instrument"], o["date"].date()) in limits]
    assert not bought_at_limit
    summary = lake_research.result(result, output)
    assert len(json.dumps(summary)) < 200_000 and summary["artifacts"]


    from types import SimpleNamespace
    import strategy_ai_draft

    class ResultReader:
        def execute(self, *_a, **_kw):
            return SimpleNamespace(first=lambda: SimpleNamespace(
                id="a496da27-491e-4760-8cd1-5d087c73ebf1", status="succeeded", result=summary, run_config=None
            ))

    diag = strategy_ai_draft.diagnose_lake_research(
        ResultReader(), "ws-1", "u-1", "a496da27-491e-4760-8cd1-5d087c73ebf1",
        strategy_ai_draft.DiagnoseRequest(mode="rules"),
    )
    assert diag["observed_metrics"]["oos_rank_ic"] == pytest.approx(summary["oos"]["rank_ic_mean"])
    assert diag["observed_metrics"]["reconciliation_passed"] is True
    assert diag["auto_persisted"] is False and diag["confirmation_required"] is True
    sc = diag["suggested_config"]
    validated = lake_research.LakeResearch.model_validate(sc)
    assert validated.n_drop < validated.topk

