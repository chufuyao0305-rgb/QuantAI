"""Lease-aware subprocess boundary for the local synthetic Qlib adapter."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def run(check_live, window, *, rows=None, timeout_seconds=120):
    if type(window) is not int or not 1 <= window <= 30 or not 0 < timeout_seconds <= 120:
        raise ValueError('QLIB_INVALID_INPUT')
    if not check_live():
        raise ValueError('QLIB_STOPPED')
    platform = Path(__file__).resolve().parents[2]
    python = platform / '.venv-m0-qlib' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATHEXT', 'SYSTEMDRIVE'}}
    with tempfile.TemporaryDirectory(prefix='quantai-qlib-') as directory:
        env['USERPROFILE'] = directory
        env['HOME'] = directory
        arguments=[]
        if rows is not None:
            input_path=Path(directory)/'input.json'
            input_path.write_text(json.dumps(rows,allow_nan=False),encoding='utf-8')
            arguments=['--input',str(input_path)]
        # File-backed logs avoid unbounded pipe buffers while Qlib emits progress.
        with tempfile.TemporaryFile() as logs:
            process = subprocess.Popen([str(python), str(Path(__file__).with_name('qlib_local.py')),
                                        '--output', directory, '--window', str(window),*arguments],
                                       stdout=logs, stderr=logs, env=env,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            deadline = time.monotonic() + timeout_seconds
            try:
                while process.poll() is None:
                    if not check_live():
                        raise ValueError('QLIB_STOPPED')
                    if time.monotonic() >= deadline:
                        raise ValueError('QLIB_TIMEOUT')
                    time.sleep(0.25)
                if process.returncode or not check_live():
                    raise ValueError('QLIB_FAILED')
                artifact = Path(directory) / 'result.json'
                if not artifact.exists() or artifact.stat().st_size > 2_000_000:
                    raise ValueError('QLIB_INVALID_RESULT')
                payload = artifact.read_bytes()
                result = json.loads(payload)
                if (result.get('engine') != 'Qlib' or result.get('synthetic') is not True
                    or result.get('external_calls') != 0 or result.get('mode') != 'exploratory'
                    or result.get('strategy', {}).get('params') != {'window': window}
                    or result.get('replay_runs') != 2 or not result.get('equity')):
                    raise ValueError('QLIB_INVALID_RESULT')
                result['artifact_sha256'] = hashlib.sha256(payload).hexdigest()
                result['kind'] = 'qlib_baseline_backtest'
                result['orders'] = [dict(side='buy' if o['direction'] == 1 else 'sell',
                    instrument_id=o['instrument'], date=o['executed_at'],
                    price=o['price'], shares=o['filled'], fee=o['cost'],
                    signal_available_at=o.get('signal_available_at'),executed_at=o['executed_at']) for o in result['orders']]
                if rows is not None and isinstance(rows,list):
                    symbol=rows[0]['instrument_id']
                    for order in result['orders']:
                        order['instrument_id']=symbol
                    for point in result['equity']:
                        point['quantities']={symbol:sum(point['quantities'].values())}
                    for bar in result.get('source_bars',[]): bar['instrument']=symbol
                final = result['equity'][-1]
                result['metrics'] = dict(orders=len(result['orders']), sessions=len(result['equity']),
                    final_cash=final['cash'], final_equity=final['equity'],
                    return_rate=final['equity'] / 100000.0 - 1)
                result['risks'] = ['SYNTHETIC_ONLY', 'STRICT_UNAVAILABLE']
                return result
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
