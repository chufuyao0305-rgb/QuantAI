"""Independent prediction-driven backtest bridge (Qlib venv, decoupled from experiments/m0).

Reconstructs a frozen registered prediction and drives the verified Qlib
backtest with it, rather than regenerating a signal from fresh bars.
"""
import argparse
import json
from hashlib import sha256 as digest
from pathlib import Path

import numpy as np
import pandas as pd

import feature_library as fl
import qlib_pipeline as pipeline
from qlib_pipeline import encoded, sha256
import train_local


def run(output, config):
    output = Path(output).resolve()
    rows = config['predictions']
    if digest(json.dumps(rows, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest() != config['prediction_sha256']:
        raise ValueError('PREDICTION_INTEGRITY_FAILED')
    if not rows or any(not str(r.get('instrument','')).startswith('CN:') for r in rows):
        raise ValueError('REAL_A_SHARE_REQUIRED')
    qlib_rows = [dict(r, instrument=train_local.to_qlib_symbol(r['instrument'])) for r in rows]
    index = pd.MultiIndex.from_tuples(
        [(pd.Timestamp(r['datetime']), r['instrument']) for r in qlib_rows],
        names=['datetime', 'instrument'])
    score = pd.Series([float(r['score']) for r in qlib_rows], index=index).sort_index()
    frame = pd.DataFrame(config['input_snapshot']['bars'])
    frame['instrument_id'] = frame['instrument_id'].map(train_local.to_qlib_symbol)
    frame['date'] = pd.to_datetime(frame['date'])
    snapshot, manifest, bars, cal = pipeline.load_snapshot(output, 'm3a-predict-backtest', frame, allow_cn=True)
    # Prior PIT runs used the shared adapter's old config in the snapshot identity.
    original = config['input_snapshot']['manifest']
    if original['config'] == pipeline.CONFIG and config.get('verified_pit') is True:
        identity = {k:manifest[k] for k in ('input_sha256','dump_script_sha256','pyqlib')}
        manifest['version'] = digest(encoded(dict(identity, config=original['config']))).hexdigest()
    if manifest['version'] != config['snapshot_version']:
        raise ValueError('PREDICTION_SNAPSHOT_MISMATCH')
    if manifest['input_sha256'] != config['input_snapshot']['manifest']['input_sha256']:
        raise ValueError('PREDICTION_SNAPSHOT_MISMATCH')
    import research_features
    features, _, label_dates, warmup = research_features.build(bars, cal, config)
    expected_feature_version = research_features.version(features, config)
    if config['feature_version'] != expected_feature_version:
        raise ValueError('PREDICTION_FEATURE_MISMATCH')
    segments = {name: (cal[idx[0]], cal[idx[1]]) for name, idx in config['segments'].items()}
    selected, _ = fl.split_rows(features, label_dates, cal, segments, warmup=warmup)
    expected_index = selected['test']
    if index.has_duplicates or not index.equals(expected_index) or not np.isfinite(score.to_numpy()).all():
        raise ValueError('PREDICTION_COVERAGE_INVALID')
    forecast = pd.DataFrame(qlib_rows)
    forecast['datetime'] = pd.to_datetime(forecast['datetime'])
    forecast['available_at'] = pd.to_datetime(forecast['available_at'], utc=True).dt.tz_convert('Asia/Shanghai')
    forecast = forecast.set_index(['datetime', 'instrument'])
    path = output / 'frozen-predictions.parquet'
    forecast.to_parquet(path)
    pipeline.replay_scores(path, bars, cal, expected_version=config['snapshot_version'],
                           expected_features=config['feature_version'],
                           expected_model=config['model_sha256'], expected_index=expected_index)
    from qlib.backtest.signal import SignalWCache
    signal_days = score.index.get_level_values('datetime').unique()
    trade_days = cal[cal.get_indexer(signal_days) + 1]
    strategy = config.get('strategy', {'topk': 2, 'n_drop': 1})
    topk, drop = strategy.get('topk'), strategy.get('n_drop')
    if type(topk) is not int or type(drop) is not int or not 1 <= topk <= len(bars.index.get_level_values('instrument').unique()) or not 0 <= drop <= topk:
        raise ValueError('STRATEGY_PARAMETERS_INVALID')
    curve, orders, equity = pipeline.run_backtest(SignalWCache(score), bars, cal, trade_days[0], trade_days[-1], repeats=2, strategy_params=strategy, pit=True)
    pipeline.verify_snapshot(snapshot)
    orders = [dict(o, instrument=train_local.from_qlib_symbol(o['instrument'])) for o in orders]
    for day in equity:
        day['quantities'] = {train_local.from_qlib_symbol(k):v for k,v in day['quantities'].items()}
    source = bars.reset_index()
    source['instrument'] = source['instrument'].map(train_local.from_qlib_symbol)
    source['datetime'] = source['datetime'].dt.strftime('%Y-%m-%d')
    result = dict(engine='Qlib', mode='point_in_time',
                  synthetic=False, external_calls=0,
                  kind='prediction_backtest', prediction_sha256=config['prediction_sha256'],
                  snapshot_version=manifest['version'], feature_version=config['feature_version'],
                  model_sha256=config['model_sha256'],
                  benchmark_return=float((1 + curve['bench']).prod() - 1),
                  actual_strategy=dict(topk=topk, n_drop=drop),
                  replay_runs=2, orders=orders, equity=equity, sessions=len(curve),
                  source_bars=json.loads(source.to_json(orient='records')),
                  input_evidence=dict(snapshot_version=manifest['version'],
                                      prediction_sha256=config['prediction_sha256']),
                  execution={**manifest['config'], 'topk':topk, 'n_drop':drop,
                             'signal': 'frozen prediction ranking; next session open'})
    artifact = output / 'result.json'
    artifact.write_bytes(encoded(result))
    return dict(result_path=str(artifact), sha256=sha256(artifact))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    print(json.dumps(run(args.output, config), indent=2))
