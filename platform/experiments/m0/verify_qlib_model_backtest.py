"""Replay a Qlib/LightGBM model through prediction export and Qlib execution."""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
from hashlib import sha256 as digest
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

import verify_qlib_pipeline as pipeline
from verify_qlib_pipeline import ROOT, encoded, sha256

FEATURES = {
    'return_1': 'close[t] / close[t-1] - 1',
    'return_3': 'close[t] / close[t-3] - 1',
    'intraday': 'close[t] / open[t] - 1',
    'range': '(high[t] - low[t]) / open[t]',
}
LABEL = 'close[t+1] / open[t+1] - 1'
MODEL = {'num_boost_round': 30, 'early_stopping_rounds': 5, 'learning_rate': 0.15,
         'num_leaves': 7, 'min_data_in_leaf': 5, 'num_threads': 1,
         'seed': 42, 'deterministic': True, 'force_col_wise': True}
LABEL_SCHEMA = pd.MultiIndex.from_tuples([('label', 'next_session_intraday_return')])


def build_inputs(bars: pd.DataFrame, sessions: pd.DatetimeIndex):
    ordered = bars.reorder_levels(['datetime', 'instrument']).sort_index().astype('float64')
    grouped = ordered.groupby(level='instrument', sort=False)
    features = pd.DataFrame({
        'return_1': grouped.close.pct_change(fill_method=None),
        'return_3': grouped.close.pct_change(periods=3, fill_method=None),
        'intraday': ordered.close / ordered.open - 1,
        'range': (ordered.high - ordered.low) / ordered.open,
    })
    # Targets and their availability are independent of the feature frame.
    targets = grouped.close.shift(-1) / grouped.open.shift(-1) - 1
    next_session = pd.Series(sessions[1:], index=sessions[:-1])
    label_dates = features.index.get_level_values('datetime').map(next_session)
    return features, targets, label_dates


def split_rows(features, label_dates, sessions, segments):
    """Require ordered disjoint windows, and purge any label crossing its window."""
    used = {}
    purged = {}
    prior_end = None
    day = features.index.get_level_values('datetime')
    for name in ('train', 'valid', 'test'):
        start, end = segments[name]
        if start not in sessions or end not in sessions or start > end or (prior_end is not None and start <= prior_end):
            raise ValueError('INVALID_OR_OVERLAPPING_SEGMENTS')
        prior_end = end
        in_window = (day >= start) & (day <= end)
        crossing = in_window & (label_dates.isna() | (label_dates > end))
        # The first three fixture sessions cannot supply a three-session return.
        mask = in_window & ~crossing & (day >= sessions[3])
        if not mask.any() or not np.isfinite(features.loc[mask].to_numpy()).all():
            raise ValueError('FEATURE_COVERAGE_INVALID')
        used[name] = features.index[mask]
        purged[name] = int(crossing.sum())
    return used, purged


def fit_predict(features, targets, selected, run_dir):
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
    fit_labels.columns = LABEL_SCHEMA
    learning = DatasetH(handler=DataHandlerLP.from_df(pd.concat([fit_frame, fit_labels], axis=1)),
                        segments={name: dates(selected[name]) for name in ('train', 'valid')})
    inference = DatasetH(handler=DataHandlerLP.from_df(transformed(selected['test'])),
                         segments={'test': dates(selected['test'])})
    model_file = run_dir / 'model.txt'
    with R.start(experiment_name='m0-model-backtest'):
        recorder_id = R.get_recorder().id
        model = LGBModel(**MODEL)
        model.fit(learning, verbose_eval=False)
        scores = model.predict(inference).rename('score')
        model.model.save_model(str(model_file))
    pd.testing.assert_index_equal(scores.index, selected['test'])
    if not np.isfinite(scores.to_numpy()).all() or scores.nunique() < 2:
        raise AssertionError('MODEL_SCORE_COVERAGE_INVALID')
    model.model = Booster(model_file=str(model_file))
    pd.testing.assert_series_equal(model.predict(inference).rename('score'), scores, rtol=1e-8, atol=1e-8)
    preprocessing = {'features': list(features.columns), 'mean': scaler.mean_.tolist(),
                     'scale': scaler.scale_.tolist(), 'fit_rows': int(scaler.n_samples_seen_)}
    (run_dir / 'preprocessing.json').write_bytes(encoded(preprocessing))
    return scores, recorder_id


def replay_scores(path, bars, sessions, *, expected_version, expected_features, expected_model, expected_index):
    from qlib.backtest.signal import SignalWCache

    predictions = pd.read_parquet(path)
    for column, expected in (('snapshot_version', expected_version), ('feature_version', expected_features),
                             ('model_sha256', expected_model)):
        if not predictions[column].eq(expected).all():
            raise ValueError('PREDICTION_LINEAGE_MISMATCH')
    pd.testing.assert_index_equal(predictions.index, expected_index)
    score = predictions.score
    if not np.isfinite(score.to_numpy()).all():
        raise ValueError('PREDICTION_SCORE_INVALID')
    observed = predictions.index.get_level_values('datetime')
    available = (observed + pd.Timedelta(hours=15)).tz_localize('Asia/Shanghai')
    if not pd.DatetimeIndex(predictions.available_at).equals(available):
        raise ValueError('PREDICTION_AVAILABILITY_INVALID')

    class AuditedSignal(SignalWCache):
        def __init__(self):
            super().__init__(score)
            self.reads = []

        def get_signal(self, start_time, end_time):
            expected = score.xs(start_time, level='datetime').sort_index()
            found = super().get_signal(start_time, end_time)
            pd.testing.assert_series_equal(found.sort_index(), expected)
            self.reads.append(start_time)
            return found

    signal_days = score.index.get_level_values('datetime').unique()
    trade_days = sessions[sessions.get_indexer(signal_days) + 1]
    signal = AuditedSignal()
    curve, orders, positions = pipeline.run_backtest(signal, bars, sessions, trade_days[0], trade_days[-1])
    pd.testing.assert_index_equal(pd.DatetimeIndex(signal.reads, name='datetime'), signal_days)
    pd.testing.assert_index_equal(curve.index, trade_days, check_names=False)
    fills = 0
    for order in orders:
        executed = pd.Timestamp(order['executed_at'])
        traded = executed.tz_localize(None).normalize()
        previous = sessions[sessions.get_loc(traded) - 1]
        row = predictions.loc[(previous, order['instrument'])]
        if not row.available_at < executed or row.available_at != pd.Timestamp(order['signal_available_at']):
            raise AssertionError('PREDICTION_LOOKAHEAD')
        order['score'] = float(row.score)
        fills += order['filled'] > 0
    if not fills:
        raise AssertionError('NO_ACTUAL_FILLS')
    return curve, orders, positions, fills


def run(output: Path, mode: str) -> dict:
    pipeline.require_mode(mode)
    snapshot, manifest, bars, sessions = pipeline.load_snapshot(output, 'm0-model-backtest')
    segments = {'train': (sessions[0], sessions[23]), 'valid': (sessions[24], sessions[33]),
                'test': (sessions[34], sessions[-2])}
    features, targets, label_dates = build_inputs(bars, sessions)
    selected, purged = split_rows(features, label_dates, sessions, segments)
    feature_version = digest(encoded(list(FEATURES.items()))).hexdigest()
    version = manifest['version']
    destination = output / 'runs' / uuid4().hex
    summaries, repeats = [], []
    for attempt in (1, 2):
        run_dir = destination / str(attempt)
        run_dir.mkdir(parents=True, exist_ok=False)
        scores, recorder_id = fit_predict(features, targets, selected, run_dir)
        model_sha = sha256(run_dir / 'model.txt')
        predicted = scores.to_frame().assign(snapshot_version=version, feature_version=feature_version,
                                            model_sha256=model_sha)
        times = scores.index.get_level_values('datetime') + pd.Timedelta(hours=15)
        predicted['available_at'] = times.tz_localize('Asia/Shanghai')
        forecast = run_dir / 'predictions.parquet'
        predicted.to_parquet(forecast)
        curve, orders, positions, fills = replay_scores(forecast, bars, sessions, expected_version=version,
                                                       expected_features=feature_version, expected_model=model_sha,
                                                       expected_index=selected['test'])
        # Test targets are exposed only in evaluation after fit, prediction and signal replay.
        evaluation = pd.DataFrame({'realized_return': targets.loc[scores.index], 'score': scores})
        if not np.isfinite(evaluation.to_numpy()).all():
            raise AssertionError('EVALUATION_INVALID')
        evaluation.to_parquet(run_dir / 'evaluation.parquet')
        curve.to_csv(run_dir / 'curve.csv')
        (run_dir / 'orders.json').write_bytes(encoded(orders))
        (run_dir / 'positions.json').write_bytes(encoded(positions))
        summaries.append({'recorder_id': recorder_id, 'directory': str(attempt), 'fills': fills,
                          'orders': len(orders), 'sessions': len(curve), 'files': pipeline.file_hashes(run_dir)})
        repeats.append((scores, curve, orders, model_sha))
    first, second = repeats
    pd.testing.assert_series_equal(first[0], second[0], rtol=1e-8, atol=1e-8)
    pd.testing.assert_frame_equal(first[1], second[1], rtol=1e-8, atol=1e-8)
    if first[3] != second[3] or encoded(first[2]) != encoded(second[2]):
        raise AssertionError('MODEL_OR_ORDER_REPLAY_MISMATCH')
    pipeline.verify_snapshot(snapshot)
    report = {
        'status': 'passed', 'schema_version': 1, 'mode': mode, 'data_kind': 'synthetic_ohlcv',
        'snapshot_version': version, 'snapshot_manifest_sha256': sha256(snapshot / 'manifest.json'),
        'feature_version': feature_version, 'features': FEATURES, 'label': LABEL, 'label_horizon_sessions': 1,
        'requested_segments': {key: [str(day.date()) for day in window] for key, window in segments.items()},
        'rows': {key: len(index) for key, index in selected.items()}, 'purged_rows': purged,
        'warmup_sessions': 3, 'model': MODEL, 'preprocessing': 'StandardScaler fit on train',
        'score_semantics': 'regression output for ranking, not a probability',
        'execution': {'signal_available': '15:00 Asia/Shanghai on synthetic session',
                      'fill_at': '09:30 Asia/Shanghai on next synthetic session',
                      'strategy': 'TopkDropoutStrategy', 'topk': pipeline.CONFIG['topk'],
                      'n_drop': pipeline.CONFIG['n_drop'], 'exchange': pipeline.CONFIG['exchange']},
        'runs': summaries, 'network_used': False,
        'packages': {name: importlib.metadata.version(name) for name in ('pyqlib', 'lightgbm', 'pandas', 'scikit-learn')},
        'python': platform.python_version(), 'adapter_sha256': sha256(Path(__file__)),
        'shared_pipeline_sha256': sha256(Path(pipeline.__file__)),
        'dependency_lock_sha256': pipeline.runtime_lock_sha256(),
        'restrictions': pipeline.RESTRICTIONS[:-1] + ['synthetic_model_experiment_no_external_validity'],
    }
    (destination / 'verification.json').write_bytes(encoded(report))
    return {**report, 'artifact_directory': str(destination.relative_to(ROOT))}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['exploratory', 'strict'], default='exploratory')
    args = parser.parse_args()
    print(json.dumps(run(ROOT / '.tmp' / 'm0-qlib-model-backtest', args.mode), indent=2))
