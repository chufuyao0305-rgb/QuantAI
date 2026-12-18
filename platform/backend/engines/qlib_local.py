"""Local Qlib bridge using the formal qlib_pipeline (decoupled from experiments/m0).

No application credentials are required. Output is isolated per invocation.
"""
import argparse
import json
from pathlib import Path

import qlib_pipeline as pipeline


def run(output, window=1, mode='exploratory', input_path=None):
    pipeline.require_mode(mode)
    if type(window) is not int or not 1 <= window <= 30:
        raise ValueError('INVALID_WINDOW')
    output = Path(output).resolve()
    frame = None
    if input_path:
        import pandas as pd
        payload = json.loads(Path(input_path).read_text(encoding='utf-8'))
        frozen = isinstance(payload, dict)
        bars = payload['bars'] if frozen else payload
        frame = pd.DataFrame([{**{k: b[k] for k in ('date', 'open', 'high', 'low', 'close', 'volume')},
                               'instrument_id': b['instrument_id'] if frozen else 'SYNTH_01', 'factor': 1.0} for b in bars])
    snapshot, manifest, actual, dates = pipeline.load_snapshot(output, 'quantai-local-backtest', frame)
    if len(dates) < window + 3:
        raise ValueError('BACKTEST_EVIDENCE_TOO_SHORT')
    signal = actual.close.groupby(level='instrument').pct_change(periods=window).dropna()
    signal = signal.reorder_levels(['datetime', 'instrument']).sort_index()
    curve, orders, positions = pipeline.run_backtest(signal, actual, dates, dates[window + 1], dates[-2], repeats=2)
    result = dict(engine='Qlib', mode=mode, synthetic=True, external_calls=0,
                  strategy=dict(kind='close_momentum', params=dict(window=window)),
                  snapshot_version=manifest['version'],
                  snapshot_manifest_sha256=pipeline.sha256(snapshot / 'manifest.json'),
                  dependency_lock_sha256=pipeline.runtime_lock_sha256(),
                  adapter_sha256=pipeline.sha256(Path(__file__)),
                  execution=pipeline.CONFIG, replay_runs=2, orders=orders, equity=positions)
    flat = actual.reset_index()
    flat['datetime'] = flat['datetime'].dt.strftime('%Y-%m-%d')
    result['source_bars'] = json.loads(flat.to_json(orient='records', double_precision=15))
    result['execution'] = {**pipeline.CONFIG, 'signal': f'close[t] / close[t-{window}] - 1; trade next session open'}
    artifact = output / 'result.json'
    artifact.write_bytes(pipeline.encoded(result))
    return dict(result_path=str(artifact), sha256=pipeline.sha256(artifact), sessions=len(curve), orders=len(orders))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--window', type=int, default=1)
    parser.add_argument('--mode', choices=['exploratory', 'strict'], default='exploratory')
    parser.add_argument('--input', type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.output, args.window, args.mode, args.input)))
