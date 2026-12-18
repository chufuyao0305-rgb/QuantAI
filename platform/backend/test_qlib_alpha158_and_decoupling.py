"""Tests for Qlib decoupling from experiments/m0, Alpha158 factor library, safe AST expressions, and multi-model training."""
import json
from pathlib import Path
import subprocess
import pytest

from engines import qlib_env


def test_formal_engines_decoupled_from_experiments_m0():
    engines_dir = Path(__file__).resolve().parent / "engines"
    for name in ("qlib_local.py", "train_local.py", "predict_backtest_local.py", "qlib_pipeline.py", "feature_library.py"):
        src = (engines_dir / name).read_text(encoding="utf-8")
        assert "sys.path.insert" not in src, f"{name} still mutates sys.path for experiments/m0"
        assert "verify_qlib_pipeline" not in src, f"{name} still imports verify_qlib_pipeline"
        assert "verify_qlib_model_backtest" not in src, f"{name} still imports verify_qlib_model_backtest"


def test_qlib_env_resolver_and_override(tmp_path, monkeypatch):
    resolved = qlib_env.resolve_qlib_python()
    assert resolved.is_file()

    fake_py = tmp_path / "custom-python.exe"
    fake_py.write_text("stub", encoding="utf-8")
    monkeypatch.setenv("QUANTAI_QLIB_PYTHON", str(fake_py))
    assert qlib_env.resolve_qlib_python() == fake_py


def test_alpha158_custom_expr_and_multimodel_in_qlib_venv(tmp_path):
    qlib_py = qlib_env.resolve_qlib_python()
    script = Path(__file__).resolve().parent / "engines" / "train_local.py"

    # 1. Alpha158 + custom safe AST expression + LightGBM
    cfg = dict(
        securities=4,
        sessions=80,
        seed=42,
        feature_set="alpha158",
        custom_expressions={"mom_vol": "(close / Ref(close, 5) - 1) * Log(volume + 1)"},
        model_type="lightgbm",
        segments=[{"train": [30, 58], "valid": [59, 68], "test": [69, 78]}],
        params=dict(
            num_boost_round=15, early_stopping_rounds=5, learning_rate=0.15,
            num_leaves=7, min_data_in_leaf=5, num_threads=1, seed=42,
            deterministic=True, force_col_wise=True,
        ),
    )
    cfg_path = tmp_path / "cfg_alpha158.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    out_dir = tmp_path / "out_alpha158"
    out_dir.mkdir()
    proc = subprocess.run(
        [str(qlib_py), str(script), "--output", str(out_dir), "--config", str(cfg_path)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr[-1000:]}"
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert res["feature_set"] == "alpha158"
    assert res["feature_count"] >= 50
    assert "custom_mom_vol" in res["features"]
    assert res["model_type"] == "lightgbm"
    win = res["windows"][0]
    assert len(win["feature_importance"]) > 0
    assert "oos_metrics" in win

    # 2. Ridge model with alpha36
    cfg_ridge = dict(cfg, feature_set="alpha36", model_type="ridge", custom_expressions=None)
    cfg_ridge["segments"] = [{"train": [10, 28], "valid": [29, 36], "test": [37, 46]}]
    cfg_ridge_path = tmp_path / "cfg_ridge.json"
    cfg_ridge_path.write_text(json.dumps(cfg_ridge), encoding="utf-8")
    out_ridge = tmp_path / "out_ridge"
    out_ridge.mkdir()
    proc_r = subprocess.run(
        [str(qlib_py), str(script), "--output", str(out_ridge), "--config", str(cfg_ridge_path)],
        capture_output=True, text=True, timeout=180,
    )
    assert proc_r.returncode == 0, f"stderr: {proc_r.stderr[-1000:]}"
    res_r = json.loads((out_ridge / "result.json").read_text(encoding="utf-8"))
    assert res_r["model_type"] == "ridge"
    assert len(res_r["windows"][0]["feature_importance"]) > 0

    # 3. Reject lookahead negative lag and arbitrary code injection in custom expressions
    guard_code = """
import sys
sys.path.insert(0, r'""" + str(Path(__file__).resolve().parent / "engines") + """')
import pandas as pd
import feature_library as fl
idx = pd.MultiIndex.from_product([pd.bdate_range('2024-01-02', periods=10), ['SYNTH_0']], names=['datetime', 'instrument'])
df = pd.DataFrame({'open': 10.0, 'high': 11.0, 'low': 9.0, 'close': 10.5, 'volume': 1000.0}, index=idx)
for bad in ["__import__('os').system('echo x')", "Ref(close, -1)", "open.__class__"]:
    try:
        fl.eval_custom_expression(df, bad)
        raise SystemExit(1)
    except ValueError:
        pass
print('GUARDS_OK')
"""
    proc_g = subprocess.run([str(qlib_py), "-c", guard_code], capture_output=True, text=True, timeout=30)
    assert proc_g.returncode == 0 and "GUARDS_OK" in proc_g.stdout, proc_g.stderr
