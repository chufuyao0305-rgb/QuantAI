"""M3-A local Qlib/LightGBM training -> prediction -> backtest bridge.

Runs inside the isolated Qlib venv and reuses the verified M0 model pipeline
(verify_qlib_model_backtest). No application credentials, no live data, no
network. Output is isolated per invocation and written only after the engine
finishes, so a failed run never publishes partial artifacts.
"""
import argparse
import json
from hashlib import sha256 as _digest
from pathlib import Path
import sys

import numpy as np
import pandas as pd

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLATFORM / 'experiments' / 'm0'))

import verify_qlib_pipeline as pipeline
import verify_qlib_model_backtest as m0
from feature_contract import FACTOR_VERSION, FEATURES as CONTRACT_FEATURES
from verify_qlib_pipeline import encoded, sha256

FEATURES = m0.FEATURES
LABEL = m0.LABEL


def to_qlib_symbol(symbol: str) -> str:
    """Convert canonical `CN:SZ:000001` to NTFS/Qlib-safe `SZ000001` (synthetic IDs unchanged)."""
    parts = str(symbol).split(':')
    if len(parts) == 3 and parts[0] == 'CN' and parts[1] in ('SH', 'SZ', 'BJ') and len(parts[2]) == 6:
        return parts[1] + parts[2]
    return str(symbol)


def from_qlib_symbol(symbol: str) -> str:
    """Convert Qlib `SZ000001` back to canonical `CN:SZ:000001` (synthetic IDs unchanged)."""
    s = str(symbol)
    if len(s) == 8 and s[:2] in ('SH', 'SZ', 'BJ') and s[2:].isdigit():
        return f'CN:{s[:2]}:{s[2:]}'
    return s


def validate_selected(features, label_dates, cal, segments, selected):
    """Independent guard against a regressed splitter admitting crossing labels."""
    days = features.index.get_level_values('datetime')
    actual_labels = days.map(pd.Series(cal[1:], index=cal[:-1]))
    if not pd.DatetimeIndex(label_dates).equals(pd.DatetimeIndex(actual_labels)):
        raise ValueError('LABEL_AVAILABILITY_MISMATCH')
    for name, (start, end) in segments.items():
        mask = (days >= start) & (days <= end) & (days >= cal[3]) & actual_labels.notna() & (actual_labels <= end)
        if not features.index[mask].equals(selected[name]):
            raise ValueError('LABEL_BOUNDARY_LEAKAGE')


def fit_predict(features, targets, selected, run_dir, params):
    """Train LightGBM with the requested parameters (not the M0 global defaults)."""
    from lightgbm import Booster
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.workflow import R
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler().fit(features.loc[selected['train']])
    schema = pd.MultiIndex.from_product([['feature'], features.columns])

    def transformed(index):
        return pd.DataFrame(scaler.transform(features.loc[index]), index=index, columns=schema)

    def dates(index):
        day = index.get_level_values('datetime')
        return day.min(), day.max()

    fit_frame = pd.concat([transformed(selected['train']), transformed(selected['valid'])])
    fit_labels = targets.loc[fit_frame.index].to_frame()
    if not np.isfinite(fit_labels.to_numpy()).all():
        raise ValueError('FIT_LABELS_INVALID')
    fit_labels.columns = pd.MultiIndex.from_tuples([('label', 'next_session_intraday_return')])
    learning = DatasetH(handler=DataHandlerLP.from_df(pd.concat([fit_frame, fit_labels], axis=1)),
                        segments={name: dates(selected[name]) for name in ('train', 'valid')})
    inference = DatasetH(handler=DataHandlerLP.from_df(transformed(selected['test'])),
                         segments={'test': dates(selected['test'])})
    model_file = run_dir / 'model.txt'
    with R.start(experiment_name='m3a-training'):
        recorder_id = R.get_recorder().id
        model = LGBModel(**params)
        model.fit(learning, verbose_eval=False)
        scores = model.predict(inference).rename('score')
        model.model.save_model(str(model_file))
    pd.testing.assert_index_equal(scores.index, selected['test'])
    if not np.isfinite(scores.to_numpy()).all() or scores.nunique() < 2:
        raise AssertionError('MODEL_SCORE_COVERAGE_INVALID')
    model.model = Booster(model_file=str(model_file))
    pd.testing.assert_series_equal(model.predict(inference).rename('score'), scores, rtol=1e-8, atol=1e-8)
    # The persisted model must reflect the requested boosting rounds, not a default.
    persisted = Booster(model_file=str(model_file))
    actual_rounds = int(persisted.params.get('num_iterations', -1))
    requested_rounds = int(params.get('num_boost_round', -1))
    if actual_rounds < 1 or requested_rounds < 1 or actual_rounds > requested_rounds:
        raise AssertionError('MODEL_PARAMS_MISMATCH')
    preprocessing = {'features': list(features.columns), 'mean': scaler.mean_.tolist(),
                     'scale': scaler.scale_.tolist(), 'fit_rows': int(scaler.n_samples_seen_)}
    (run_dir / 'preprocessing.json').write_bytes(encoded(preprocessing))
    return scores, recorder_id, actual_rounds


def make_fixture(securities, sessions, seed):
    """Deterministic invented instruments; explicitly not market evidence."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range('2024-01-02', periods=sessions)
    rows = []
    for j in range(securities):
        previous = round(10.0 + j * 3.0 + rng.uniform(0, 5), 4)
        for i, day in enumerate(dates):
            opening = previous
            closing = round(max(0.5, opening * (1 + rng.uniform(-0.03, 0.03))), 4)
            high = round(max(opening, closing) + rng.uniform(0, 0.2), 4)
            low = round(min(opening, closing) - rng.uniform(0, 0.2), 4)
            volume = int(100000 + i * 1000 + rng.integers(0, 1000))
            rows.append(dict(instrument_id=f'SYNTH_{j}', date=day, open=opening, high=high,
                             low=low, close=closing, volume=volume, factor=1.0))
            previous = closing
    return pd.DataFrame(rows)


def _run_window(features, targets, label_dates, bars, cal, version, feature_version, params,
                output, segment_idx, window_index):
    segments = {name: (cal[idx[0]], cal[idx[1]]) for name, idx in segment_idx.items()}
    selected, purged = m0.split_rows(features, label_dates, cal, segments)
    validate_selected(features, label_dates, cal, segments, selected)
    attempts = []
    artifacts = {}
    for attempt in (1, 2):
        run_dir = output / f'window-{window_index}' / f'run-{attempt}'
        run_dir.mkdir(parents=True, exist_ok=True)
        scores, recorder_id, actual_rounds = fit_predict(features, targets, selected, run_dir, params)
        model_sha = sha256(run_dir / 'model.txt')
        predicted = scores.to_frame().assign(snapshot_version=version, feature_version=feature_version,
                                             model_sha256=model_sha)
        predicted['available_at'] = (scores.index.get_level_values('datetime')
                                     + pd.Timedelta(hours=15)).tz_localize('Asia/Shanghai')
        forecast = run_dir / 'predictions.parquet'
        predicted.to_parquet(forecast)
        curve, orders, positions, fills = m0.replay_scores(
            forecast, bars, cal, expected_version=version, expected_features=feature_version,
            expected_model=model_sha, expected_index=selected['test'])
        evaluation = pd.DataFrame({'realized_return': targets.loc[scores.index], 'score': scores})
        evaluation.to_parquet(run_dir / 'evaluation.parquet')
        curve.to_csv(run_dir / 'curve.csv')
        (run_dir / 'orders.json').write_bytes(encoded(orders))
        (run_dir / 'positions.json').write_bytes(encoded(positions))
        attempts.append(dict(recorder_id=recorder_id, directory=f'run-{attempt}', fills=fills,
                             orders=len(orders), sessions=len(curve), model_sha256=model_sha,
                             actual_boost_rounds=actual_rounds))
        if attempt == 1:
            flat = predicted.reset_index()
            flat['instrument'] = flat['instrument'].map(from_qlib_symbol)
            flat['datetime'] = flat['datetime'].dt.strftime('%Y-%m-%d')
            flat['available_at'] = flat['available_at'].astype(str)
            eval_flat = evaluation.reset_index()
            eval_flat['instrument'] = eval_flat['instrument'].map(from_qlib_symbol)
            eval_flat['datetime'] = eval_flat['datetime'].dt.strftime('%Y-%m-%d')
            artifacts = dict(
                # Preserve Windows CRLF bytes: the prediction references the file
                # digest, so universal-newline conversion would change identity.
                model_text=(run_dir / 'model.txt').read_bytes().decode('utf-8'),
                preprocessing=json.loads((run_dir / 'preprocessing.json').read_text(encoding='utf-8')),
                predictions=json.loads(flat.to_json(orient='records', date_format='iso')),
                evaluation=json.loads(eval_flat.to_json(orient='records', date_format='iso')))
    if attempts[0]['model_sha256'] != attempts[1]['model_sha256']:
        raise ValueError('MODEL_REPLAY_MISMATCH')
    run_dir = output / f'window-{window_index}'
    if (run_dir / 'run-1' / 'orders.json').read_bytes() != (run_dir / 'run-2' / 'orders.json').read_bytes():
        raise ValueError('ORDER_REPLAY_MISMATCH')
    pd.testing.assert_frame_equal(pd.read_parquet(run_dir / 'run-1' / 'predictions.parquet'),
                                  pd.read_parquet(run_dir / 'run-2' / 'predictions.parquet'),rtol=1e-8,atol=1e-8)
    pd.testing.assert_frame_equal(pd.read_csv(run_dir / 'run-1' / 'curve.csv'),
                                  pd.read_csv(run_dir / 'run-2' / 'curve.csv'),rtol=1e-8,atol=1e-8)
    for name in ('preprocessing.json','positions.json'):
        if (run_dir / 'run-1' / name).read_bytes() != (run_dir / 'run-2' / name).read_bytes():
            raise ValueError('ARTIFACT_REPLAY_MISMATCH')
    return dict(index=window_index, segments=segment_idx, selected=selected, purged=purged,
                attempts=attempts, artifacts=artifacts)


def run(output, config):
    output = Path(output).resolve()
    securities = config['securities']
    sessions = config['sessions']
    seed = config['seed']
    params = config['params']
    if config.get('factor_version', FACTOR_VERSION) != FACTOR_VERSION or FEATURES != CONTRACT_FEATURES:
        raise ValueError('FACTOR_VERSION_UNSUPPORTED')
    bars_rows = config.get('bars_rows')
    is_pit_real = bool(bars_rows)
    if is_pit_real:
        frame = pd.DataFrame(bars_rows)
        frame['instrument_id'] = frame['instrument_id'].map(to_qlib_symbol)
        frame['date'] = pd.to_datetime(frame['date'])
    else:
        frame = make_fixture(securities, sessions, seed)
    snapshot, manifest, bars, cal = pipeline.load_snapshot(output, 'm3a-training', frame, allow_cn=is_pit_real)
    features, targets, label_dates = m0.build_inputs(bars, cal)
    feature_version = _digest(encoded(list(FEATURES.items()))).hexdigest()
    version = manifest['version']
    windows = [_run_window(features, targets, label_dates, bars, cal, version, feature_version,
                           params, output, segment_idx, i) for i, segment_idx in enumerate(config['segments'])]
    pipeline.verify_snapshot(snapshot)
    frozen_bars = pd.read_parquet(snapshot / 'bars.parquet')
    frozen_bars['instrument_id'] = frozen_bars['instrument_id'].map(from_qlib_symbol)
    frozen_bars['date'] = frozen_bars['date'].dt.strftime('%Y-%m-%d')
    input_snapshot = dict(manifest=manifest, bars=json.loads(frozen_bars.to_json(orient='records', double_precision=15)))
    import importlib.metadata
    import platform
    summary = dict(engine='Qlib',
                   mode='point_in_time' if is_pit_real else 'exploratory',
                   synthetic=not is_pit_real,
                   external_calls=0,
                   schema_version=1,
                   data_kind='pit_real_ohlcv' if is_pit_real else 'synthetic_ohlcv',
                   snapshot_version=version, snapshot_manifest_sha256=sha256(snapshot / 'manifest.json'),
                   input_snapshot=input_snapshot,
                   feature_version=feature_version, features=FEATURES, label=LABEL,
                   label_horizon_sessions=1, securities=securities, sessions=sessions, seed=params['seed'], dataset_seed=seed,
                   warmup_sessions=3, model=params, num_windows=len(windows),
                   preprocessing='StandardScaler fit on train',
                   score_semantics='regression output for ranking, not a probability',
                   replay_runs=2,
                   execution=dict(signal_available='15:00 Asia/Shanghai on trading session' if is_pit_real else '15:00 Asia/Shanghai on synthetic session',
                                  fill_at='09:30 Asia/Shanghai on next trading session' if is_pit_real else '09:30 Asia/Shanghai on next synthetic session'),
                   dependency_lock_sha256=pipeline.runtime_lock_sha256(),
                   adapter_sha256=sha256(Path(__file__)),
                   packages={name: importlib.metadata.version(name) for name in
                             ('pyqlib', 'lightgbm', 'pandas', 'scikit-learn')},
                   python=platform.python_version(),
                   risks=['POINT_IN_TIME_BOUNDED', 'NOT_INVESTMENT_ADVICE'] if is_pit_real else ['SYNTHETIC_ONLY', 'STRICT_UNAVAILABLE'],
                   uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'],
                   windows=[dict(index=w['index'], segments=w['segments'],
                                 rows={name: int(len(w['selected'][name])) for name in ('train', 'valid', 'test')},
                                 purged_rows=w['purged'], attempts=w['attempts'],
                                 artifacts=w['artifacts']) for w in windows])
    artifact = output / 'result.json'
    artifact.write_bytes(encoded(summary))
    return dict(result_path=str(artifact), sha256=sha256(artifact))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    print(json.dumps(run(args.output, config), indent=2))
