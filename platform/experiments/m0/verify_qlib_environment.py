"""Offline installation smoke: actual Qlib/LightGBM, synthetic non-financial data.

This does NOT verify market data conversion, backtesting, or financial accuracy.
Run with platform/.venv-m0-qlib/Scripts/python.exe from the platform directory.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import sys

import numpy as np
import pandas as pd
import qlib
from qlib.data.dataset import DatasetH
from qlib.data.dataset.handler import DataHandlerLP
from qlib.contrib.model.gbdt import LGBModel
from qlib.workflow import R
from sklearn.metrics import mean_squared_error
from sklearn.preprocessing import StandardScaler


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    output = root / '.tmp' / 'm0-qlib-smoke'
    output.mkdir(parents=True, exist_ok=True)
    provider = output / 'empty-provider'
    provider.mkdir(exist_ok=True)
    qlib.init(
        provider_uri=str(provider), region='cn', expression_cache=None, dataset_cache=None,
        exp_manager={
            'class': 'MLflowExpManager', 'module_path': 'qlib.workflow.expm',
            'kwargs': {'uri': (output / 'mlruns').as_uri(), 'default_exp_name': 'm0-installation-smoke'},
        },
    )
    rng = np.random.default_rng(42)
    dates = pd.bdate_range('2024-01-01', periods=120)
    index = pd.MultiIndex.from_product([dates, ['SYNTH_A', 'SYNTH_B', 'SYNTH_C', 'SYNTH_D']], names=['datetime', 'instrument'])
    features = rng.normal(size=(len(index), 3))
    labels = features @ np.array([2.0, -1.0, 0.5]) + rng.normal(scale=0.05, size=len(index))
    # Fit preprocessing on train only; validation and test do not participate.
    train_end, valid_end = 80 * 4, 100 * 4
    scaler = StandardScaler().fit(features[:train_end])
    transformed = scaler.transform(features)
    columns = pd.MultiIndex.from_tuples([('feature', 'x1'), ('feature', 'x2'), ('feature', 'x3'), ('label', 'target')])
    frame = pd.DataFrame(np.column_stack([transformed, labels]), index=index, columns=columns)
    dataset = DatasetH(handler=DataHandlerLP.from_df(frame), segments={
        'train': (dates[0], dates[79]), 'valid': (dates[80], dates[99]), 'test': (dates[100], dates[-1]),
    })
    with R.start(experiment_name='m0-installation-smoke'):
        model = LGBModel(num_boost_round=30, early_stopping_rounds=5, learning_rate=0.15,
                         num_leaves=7, min_data_in_leaf=5, num_threads=1, seed=42,
                         deterministic=True, force_col_wise=True)
        model.fit(dataset, verbose_eval=False)
        prediction = model.predict(dataset)
        expected = pd.Series(labels[valid_end:], index=index[valid_end:])
        if not prediction.index.equals(expected.index):
            raise RuntimeError('Prediction index mismatch')
        if len(prediction) != 80 or not np.isfinite(prediction.to_numpy()).all():
            raise RuntimeError('Invalid prediction output')
        mse = float(mean_squared_error(expected, prediction))
        baseline = float(mean_squared_error(expected, np.full(len(expected), labels[:train_end].mean())))
        if mse >= baseline:
            raise RuntimeError('Synthetic model did not beat constant baseline')
        pd.DataFrame({'synthetic_prediction': prediction, 'synthetic_target': expected}).to_csv(output / 'synthetic-prediction.csv')
        model.model.save_model(str(output / 'lightgbm-model.txt'))
    report = {
        'status': 'passed', 'scope': 'installation and actual Qlib training/prediction smoke only',
        'data_kind': 'synthetic_non_financial', 'network_required_for_test': False,
        'python': platform.python_version(), 'interpreter': sys.executable,
        'packages': {name: importlib.metadata.version(name) for name in ('pyqlib', 'numpy', 'pandas', 'scikit-learn', 'lightgbm', 'mlflow')},
        'input_sha256': hashlib.sha256(frame.to_csv().encode()).hexdigest(),
        'rows': {'train': train_end, 'valid': valid_end - train_end, 'test': len(expected)},
        'synthetic_test_mse': mse, 'synthetic_constant_baseline_mse': baseline,
        'not_verified': ['historical_market_data_conversion', 'backtest', 'PIT', 'reference_repository_HEAD_compatibility'],
    }
    (output / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
