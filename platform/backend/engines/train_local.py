"""Formal Qlib local training -> prediction -> backtest bridge (decoupled from experiments/m0).

Supports:
- Feature sets: `basic_4` (default, backward compatible), `alpha36`, `alpha158`, plus safe custom AST expressions.
- Models: `lightgbm` (Qlib LGBModel), `ridge` (sklearn Ridge), `mlp` (sklearn MLPRegressor).
- Out-of-sample IC / Rank IC metrics and top feature importances.
"""
import argparse
import json
import sys
from hashlib import sha256 as _digest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import numpy as np
import pandas as pd

import feature_library as fl
import research_features as research
import qlib_pipeline as pipeline
from feature_contract import FACTOR_VERSION, FEATURES as CONTRACT_FEATURES
from qlib_pipeline import encoded, sha256

FEATURES = fl.BASIC_4_FEATURES
LABEL = fl.LABEL


def to_qlib_symbol(symbol: str) -> str:
    """Convert canonical `CN:SZ:000001` to NTFS/Qlib-safe `SZ000001`."""
    parts = str(symbol).split(':')
    if len(parts) == 3 and parts[0] == 'CN' and parts[1] in ('SH', 'SZ', 'BJ') and len(parts[2]) == 6:
        return parts[1] + parts[2]
    return str(symbol)


def from_qlib_symbol(symbol: str) -> str:
    """Convert Qlib `SZ000001` back to canonical `CN:SZ:000001`."""
    s = str(symbol)
    if len(s) == 8 and s[:2] in ('SH', 'SZ', 'BJ') and s[2:].isdigit():
        return f'CN:{s[:2]}:{s[2:]}'
    return s


def validate_selected(features, label_dates, cal, segments, selected, warmup=3):
    """Independent guard against a regressed splitter admitting crossing labels."""
    days = features.index.get_level_values('datetime')
    actual_labels = days.map(pd.Series(cal[1:], index=cal[:-1]))
    if not pd.DatetimeIndex(label_dates).equals(pd.DatetimeIndex(actual_labels)):
        raise ValueError('LABEL_AVAILABILITY_MISMATCH')
    min_session = cal[min(warmup, len(cal) - 1)]
    for name, (start, end) in segments.items():
        mask = (days >= start) & (days <= end) & (days >= min_session) & actual_labels.notna() & (actual_labels <= end)
        if not features.index[mask].equals(selected[name]):
            raise ValueError('LABEL_BOUNDARY_LEAKAGE')


def _predict_frozen_segment(features, selected, name, run_dir, model_type):
    """Score a sealed train/valid segment with the already frozen model. Evaluation only."""
    prep = json.loads((run_dir / 'preprocessing.json').read_text(encoding='utf-8'))
    frame = features.loc[selected[name]]
    mean = np.asarray(prep['mean'], dtype='float64')
    scale = np.asarray(prep['scale'], dtype='float64')
    scaled = (frame.to_numpy(dtype='float64') - mean) / scale
    if model_type == 'lightgbm':
        from lightgbm import Booster
        booster = Booster(model_file=str(run_dir / 'model.txt'))
        values = booster.predict(scaled)
    elif model_type == 'ridge':
        payload = json.loads((run_dir / 'model.txt').read_text(encoding='utf-8'))
        values = scaled @ np.asarray(payload['coef'], dtype='float64') + float(payload['intercept'])
    else:
        return None
    return pd.Series(values, index=frame.index, name='score', dtype='float64')


def _oos_ic_metrics(scores: pd.Series, targets: pd.Series) -> dict:
    df = pd.DataFrame({'score': scores, 'target': targets.loc[scores.index]}).dropna()
    if df.empty:
        return dict(ic_mean=None, rank_ic_mean=None, icir=None, days=0)
    ics, rics = [], []
    for _, grp in df.groupby(level='datetime'):
        if len(grp) < 3 or grp['score'].nunique() < 2 or grp['target'].nunique() < 2:
            continue
        ic = float(grp['score'].corr(grp['target'], method='pearson'))
        ric = float(grp['score'].corr(grp['target'], method='spearman'))
        if np.isfinite(ic):
            ics.append(ic)
        if np.isfinite(ric):
            rics.append(ric)
    if not ics:
        return dict(ic_mean=None, rank_ic_mean=None, icir=None, days=0)
    ic_mean = float(np.mean(ics))
    ic_std = float(np.std(ics, ddof=1)) if len(ics) > 1 else 0.0
    ric_mean = float(np.mean(rics)) if rics else None
    icir = (ic_mean / ic_std) if ic_std > 1e-12 else None
    return dict(
        ic_mean=round(ic_mean, 6),
        rank_ic_mean=round(ric_mean, 6) if ric_mean is not None else None,
        icir=round(icir, 6) if icir is not None else None,
        days=len(ics),
    )


def _joined_oos(windows):
    # Ordered rolling splits: retain the latest fitted window for each whole session.
    frames = []
    seen = set()
    for window in reversed(windows):
        frame = window['_evaluation']
        dates = frame.index.get_level_values('datetime')
        frames.append(frame[~dates.isin(seen)])
        seen.update(dates)
    return pd.concat(frames).sort_index()


def _combined_oos(windows):
    joined = _joined_oos(windows)
    return _oos_ic_metrics(joined['score'], joined['realized_return'])


def regime_report(windows, bars):
    # Classify with information available by the signal close, never the next session's return.
    joined = _joined_oos(windows)
    close = bars.close.unstack('instrument').sort_index()
    trailing = close.pct_change(periods=20, fill_method=None).mean(axis=1)
    trend = joined.index.get_level_values('datetime').map(trailing)
    masks = {'up':trend > .03, 'down':trend < -.03, 'flat':(trend >= -.03) & (trend <= .03)}
    return {k:_oos_ic_metrics(joined.loc[mask,'score'], joined.loc[mask,'realized_return'])
            for k, mask in masks.items()}


def fit_predict(features, targets, selected, run_dir, params, model_type='lightgbm'):
    """Train requested model family (`lightgbm`, `ridge`, `mlp`) with strict determinism."""
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler().fit(features.loc[selected['train']])
    feature_names = list(features.columns)
    model_file = run_dir / 'model.txt'
    importance: list[dict] = []

    if model_type == 'lightgbm':
        from lightgbm import Booster
        from qlib.contrib.model.gbdt import LGBModel
        from qlib.data.dataset import DatasetH
        from qlib.data.dataset.handler import DataHandlerLP
        from qlib.workflow import R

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
        persisted = Booster(model_file=str(model_file))
        actual_rounds = int(persisted.params.get('num_iterations', -1))
        requested_rounds = int(params.get('num_boost_round', -1))
        if actual_rounds < 1 or requested_rounds < 1 or actual_rounds > requested_rounds:
            raise AssertionError('MODEL_PARAMS_MISMATCH')
        gains = persisted.feature_importance(importance_type='gain').tolist()
        importance = sorted(
            [dict(feature=f, importance=round(float(g), 6)) for f, g in zip(feature_names, gains)],
            key=lambda x: -x['importance'],
        )[:20]
    elif model_type == 'ridge':
        from sklearn.linear_model import Ridge

        X_tr = scaler.transform(features.loc[selected['train']])
        y_tr = targets.loc[selected['train']].to_numpy(dtype='float64')
        X_te = scaler.transform(features.loc[selected['test']])
        alpha = float(params.get('alpha', 1.0))
        reg = Ridge(alpha=alpha, random_state=int(params.get('seed', 42)))
        reg.fit(X_tr, y_tr)
        preds = reg.predict(X_te)
        scores = pd.Series(preds, index=selected['test'], name='score', dtype='float64')
        if not np.isfinite(scores.to_numpy()).all():
            raise AssertionError('MODEL_SCORE_COVERAGE_INVALID')
        model_payload = dict(model_type='ridge', alpha=alpha, coef=reg.coef_.tolist(), intercept=float(reg.intercept_), features=feature_names)
        model_file.write_bytes(encoded(model_payload))
        recorder_id = f"ridge-{_digest(model_file.read_bytes()).hexdigest()[:12]}"
        actual_rounds = 1
        importance = sorted(
            [dict(feature=f, importance=round(abs(float(c)), 6)) for f, c in zip(feature_names, reg.coef_.tolist())],
            key=lambda x: -x['importance'],
        )[:20]
    elif model_type == 'mlp':
        from sklearn.neural_network import MLPRegressor

        X_tr = scaler.transform(features.loc[selected['train']])
        y_tr = targets.loc[selected['train']].to_numpy(dtype='float64')
        X_te = scaler.transform(features.loc[selected['test']])
        mlp = MLPRegressor(
            hidden_layer_sizes=(32, 16),
            max_iter=int(params.get('max_iter', 150)),
            random_state=int(params.get('seed', 42)),
            learning_rate_init=float(params.get('learning_rate', 0.01)),
        )
        mlp.fit(X_tr, y_tr)
        preds = mlp.predict(X_te)
        scores = pd.Series(preds, index=selected['test'], name='score', dtype='float64')
        if not np.isfinite(scores.to_numpy()).all():
            raise AssertionError('MODEL_SCORE_COVERAGE_INVALID')
        model_payload = dict(
            model_type='mlp',
            hidden_layer_sizes=[32, 16],
            n_iter=int(mlp.n_iter_),
            coefs=[c.tolist() for c in mlp.coefs_],
            intercepts=[b.tolist() for b in mlp.intercepts_],
            features=feature_names,
        )
        model_file.write_bytes(encoded(model_payload))
        recorder_id = f"mlp-{_digest(model_file.read_bytes()).hexdigest()[:12]}"
        actual_rounds = int(mlp.n_iter_)
        w0 = np.abs(mlp.coefs_[0]).mean(axis=1).tolist()
        importance = sorted(
            [dict(feature=f, importance=round(float(w), 6)) for f, w in zip(feature_names, w0)],
            key=lambda x: -x['importance'],
        )[:20]
    else:
        raise ValueError(f'UNSUPPORTED_MODEL_TYPE:{model_type}')

    preprocessing = {'features': feature_names, 'mean': scaler.mean_.tolist(),
                     'scale': scaler.scale_.tolist(), 'fit_rows': int(scaler.n_samples_seen_)}
    (run_dir / 'preprocessing.json').write_bytes(encoded(preprocessing))
    return scores, recorder_id, actual_rounds, importance


def tune(features, targets, selected, directory, params, model_type):
    # Restrict both dataframes to train + validation before any trial is run.
    train, valid = selected['train'], selected['valid']
    available = train.append(valid)
    x, y = features.loc[available], targets.loc[available]
    key, values = {
        'ridge': ('alpha', [1., 0.1, 10.]),
        'mlp': ('learning_rate', [params['learning_rate'], .001, .01]),
        'lightgbm': ('num_leaves', [params['num_leaves'], 4, 12]),
    }[model_type]
    trials = []
    for number, value in enumerate(dict.fromkeys(values)):
        path = directory / f'trial-{number}'
        path.mkdir(parents=True)
        try:
            score, *_ = fit_predict(x, y, dict(train=train, valid=valid, test=valid),
                                    path, {**params, key:value}, model_type)
        except AssertionError as error:
            if str(error) != 'MODEL_SCORE_COVERAGE_INVALID':
                raise
            trials.append(dict(value=value, days=0, rank_ic_mean=None))
            continue
        trials.append(dict(value=value, **_oos_ic_metrics(score, y)))
    eligible = [r for r in trials if r['rank_ic_mean'] is not None and r['days'] >= 3]
    if not eligible:
        raise ValueError('NO_ELIGIBLE_TRIAL')
    winner = max(eligible, key=lambda r:r['rank_ic_mean'])
    return dict(parameter=key, selected=winner['value'], trials=trials, metric='validation_rank_ic')


def _run_window(features, targets, label_dates, bars, cal, version, feature_version, params,
                output, segment_idx, window_index, warmup=3, model_type='lightgbm', optimize=False):
    segments = {name: (cal[idx[0]], cal[idx[1]]) for name, idx in segment_idx.items()}
    selected, purged = fl.split_rows(features, label_dates, cal, segments, warmup=warmup)
    validate_selected(features, label_dates, cal, segments, selected, warmup=warmup)
    tuning = None
    if optimize:
        tuning = tune(features, targets, selected, output / f'window-{window_index}', params, model_type)
        params = {**params, tuning['parameter']: tuning['selected']}
    attempts = []
    artifacts = {}
    oos_metrics = {}
    top_importance = []
    for attempt in (1, 2):
        run_dir = output / f'window-{window_index}' / f'run-{attempt}'
        run_dir.mkdir(parents=True, exist_ok=True)
        scores, recorder_id, actual_rounds, importance = fit_predict(
            features, targets, selected, run_dir, params, model_type=model_type
        )
        model_sha = sha256(run_dir / 'model.txt')
        predicted = scores.to_frame().assign(snapshot_version=version, feature_version=feature_version,
                                             model_sha256=model_sha)
        predicted['available_at'] = (scores.index.get_level_values('datetime')
                                     + pd.Timedelta(hours=15)).tz_localize('Asia/Shanghai')
        forecast = run_dir / 'predictions.parquet'
        predicted.to_parquet(forecast)
        curve, orders, positions, fills = pipeline.replay_scores(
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
            oos_metrics = _oos_ic_metrics(scores, targets)
            frozen_eval = evaluation
            top_importance = importance
            flat = predicted.reset_index()
            flat['instrument'] = flat['instrument'].map(from_qlib_symbol)
            flat['datetime'] = flat['datetime'].dt.strftime('%Y-%m-%d')
            flat['available_at'] = flat['available_at'].astype(str)
            eval_flat = evaluation.reset_index()
            eval_flat['instrument'] = eval_flat['instrument'].map(from_qlib_symbol)
            eval_flat['datetime'] = eval_flat['datetime'].dt.strftime('%Y-%m-%d')
            artifacts = dict(
                model_text=(run_dir / 'model.txt').read_bytes().decode('utf-8'),
                preprocessing=json.loads((run_dir / 'preprocessing.json').read_text(encoding='utf-8')),
                predictions=json.loads(flat.to_json(orient='records', date_format='iso')),
                evaluation=json.loads(eval_flat.to_json(orient='records', date_format='iso')))
    train_scores = _predict_frozen_segment(features, selected, 'train', output / f'window-{window_index}' / 'run-1', model_type)
    valid_scores = _predict_frozen_segment(features, selected, 'valid', output / f'window-{window_index}' / 'run-1', model_type)
    train_metrics = _oos_ic_metrics(train_scores, targets) if train_scores is not None else dict(ic_mean=None, rank_ic_mean=None, icir=None, days=0)
    valid_metrics = _oos_ic_metrics(valid_scores, targets) if valid_scores is not None else dict(ic_mean=None, rank_ic_mean=None, icir=None, days=0)
    if attempts[0]['model_sha256'] != attempts[1]['model_sha256']:
        raise ValueError('MODEL_REPLAY_MISMATCH')
    run_dir = output / f'window-{window_index}'
    if (run_dir / 'run-1' / 'orders.json').read_bytes() != (run_dir / 'run-2' / 'orders.json').read_bytes():
        raise ValueError('ORDER_REPLAY_MISMATCH')
    pd.testing.assert_frame_equal(pd.read_parquet(run_dir / 'run-1' / 'predictions.parquet'),
                                  pd.read_parquet(run_dir / 'run-2' / 'predictions.parquet'), rtol=1e-8, atol=1e-8)
    pd.testing.assert_frame_equal(pd.read_csv(run_dir / 'run-1' / 'curve.csv'),
                                  pd.read_csv(run_dir / 'run-2' / 'curve.csv'), rtol=1e-8, atol=1e-8)
    for name in ('preprocessing.json', 'positions.json'):
        if (run_dir / 'run-1' / name).read_bytes() != (run_dir / 'run-2' / name).read_bytes():
            raise ValueError('ARTIFACT_REPLAY_MISMATCH')
    return dict(index=window_index, tuning=tuning, segments=segment_idx, selected=selected, purged=purged,
                attempts=attempts, artifacts=artifacts, oos_metrics=oos_metrics,
                train_metrics=train_metrics, valid_metrics=valid_metrics,
                feature_importance=top_importance, _evaluation=frozen_eval)


def run(output, config):
    output = Path(output).resolve()
    securities = config['securities']
    sessions = config['sessions']
    seed = config['seed']
    params = config['params']
    feature_set = config.get('feature_set', 'basic_4')
    custom_expressions = config.get('custom_expressions')
    model_type = config.get('model_type', 'lightgbm')

    if feature_set == 'basic_4' and not custom_expressions:
        if config.get('factor_version', FACTOR_VERSION) != FACTOR_VERSION or FEATURES != CONTRACT_FEATURES:
            raise ValueError('FACTOR_VERSION_UNSUPPORTED')
    bars_rows = config.get('bars_rows')
    if not bars_rows:
        raise ValueError('REAL_PIT_BARS_REQUIRED')
    frame = pd.DataFrame(bars_rows)
    if not frame.instrument_id.str.fullmatch(r'CN:(SH|SZ|BJ):[0-9]{6}').all():
        raise ValueError('REAL_A_SHARE_REQUIRED')
    frame['instrument_id'] = frame.instrument_id.map(to_qlib_symbol)
    frame['date'] = pd.to_datetime(frame['date'])
    snapshot, manifest, bars, cal = pipeline.load_snapshot(output, 'm3a-training', frame, allow_cn=True)
    if config.get('candidates'):
        ordered = bars.reorder_levels(['datetime','instrument']).sort_index().astype('float64')
        returns = ordered.close / ordered.open - 1
        config['mining'] = research.mine(bars, cal, returns.groupby(level='instrument').shift(-1),
                                         config, _oos_ic_metrics)
    features, targets, label_dates, warmup = research.build(bars, cal, config)
    feature_version = research.version(features, config)
    feature_desc = dict(FEATURES) if feature_set == 'basic_4' else {}
    for column in features.columns:
        if column not in feature_desc:
            feature_desc[column] = (custom_expressions or {}).get(column.removeprefix('custom_'), f'{feature_set}:{column}')
    if config.get('mining'):
        feature_desc['mined_' + config['mining']['winner']] = config['mining']['expression']
    composite = {k:v for k,v in (config.get('composite') or {}).items() if k!='frozen'}
    if composite:
        feature_desc['research_composite'] = json.dumps(composite, sort_keys=True)
    version = manifest['version']
    windows = [_run_window(features, targets, label_dates, bars, cal, version, feature_version,
                           params, output, segment_idx, i, warmup=warmup, model_type=model_type,
                           optimize=config.get('optimize', False))
               for i, segment_idx in enumerate(config['segments'])]
    pipeline.verify_snapshot(snapshot)
    frozen_bars = pd.read_parquet(snapshot / 'bars.parquet')
    frozen_bars['instrument_id'] = frozen_bars['instrument_id'].map(from_qlib_symbol)
    frozen_bars['date'] = frozen_bars['date'].dt.strftime('%Y-%m-%d')
    input_snapshot = dict(manifest=manifest, bars=json.loads(frozen_bars.to_json(orient='records', double_precision=15)))
    import importlib.metadata
    import platform
    summary = dict(regimes=regime_report(windows, bars), mining=config.get('mining'), composite=composite or None, combined_oos=_combined_oos(windows), engine='Qlib',
                   mode='point_in_time',
                   synthetic=False,
                   external_calls=0,
                   schema_version=1,
                   data_kind='pit_real_ohlcv',
                   snapshot_version=version, snapshot_manifest_sha256=sha256(snapshot / 'manifest.json'),
                   input_snapshot=input_snapshot,
                   feature_set=feature_set,
                   feature_count=len(features.columns),
                   feature_version=feature_version, features=feature_desc, label=LABEL,
                   model_type=model_type,
                   label_horizon_sessions=1, securities=securities, sessions=sessions, seed=params['seed'], dataset_seed=seed,
                   warmup_sessions=warmup, model=params, num_windows=len(windows),
                   preprocessing='StandardScaler fit on train',
                   score_semantics='regression output for ranking, not a probability',
                   replay_runs=2,
                   execution=dict(signal_available='15:00 Asia/Shanghai on trading session',
                                  fill_at='09:30 Asia/Shanghai on next trading session'),
                   dependency_lock_sha256=pipeline.runtime_lock_sha256(),
                   adapter_sha256=sha256(Path(__file__)),
                   packages={name: importlib.metadata.version(name) for name in
                             ('pyqlib', 'lightgbm', 'pandas', 'scikit-learn')},
                   python=platform.python_version(),
                   risks=['POINT_IN_TIME_BOUNDED', 'NOT_INVESTMENT_ADVICE'],
                   uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'],
                   windows=[dict(index=w['index'], tuning=w['tuning'], segments=w['segments'],
                                 rows={name: int(len(w['selected'][name])) for name in ('train', 'valid', 'test')},
                                 purged_rows=w['purged'], attempts=w['attempts'],
                                 oos_metrics=w['oos_metrics'],
                                 train_metrics=w.get('train_metrics'),
                                 valid_metrics=w.get('valid_metrics'),
                                 feature_importance=w['feature_importance'],
                                 artifacts=w['artifacts']) for w in windows])
    import overfit_guard
    summary['overfit_guard'] = overfit_guard.build(summary, summary.get('mining'))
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
