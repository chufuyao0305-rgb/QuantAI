"""Lease-aware subprocess boundary for the local synthetic Qlib/LightGBM training."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def run(check_live, config, *, timeout_seconds=300):
    if type(config) is not dict or not 0 < timeout_seconds <= 300:
        raise ValueError('TRAIN_INVALID_INPUT')
    if not check_live():
        raise ValueError('TRAIN_STOPPED')
    platform = Path(__file__).resolve().parents[2]
    python = platform / '.venv-m0-qlib' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATHEXT', 'SYSTEMDRIVE'}}
    with tempfile.TemporaryDirectory(prefix='quantai-train-') as directory:
        env['USERPROFILE'] = directory
        env['HOME'] = directory
        config_path = Path(directory) / 'config.json'
        config_path.write_text(json.dumps(config, allow_nan=False), encoding='utf-8')
        with tempfile.TemporaryFile() as logs:
            process = subprocess.Popen([str(python), str(Path(__file__).with_name('train_local.py')),
                                        '--output', directory, '--config', str(config_path)],
                                       stdout=logs, stderr=logs, env=env,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            deadline = time.monotonic() + timeout_seconds
            try:
                while process.poll() is None:
                    if not check_live():
                        raise ValueError('TRAIN_STOPPED')
                    if time.monotonic() >= deadline:
                        raise ValueError('TRAIN_TIMEOUT')
                    time.sleep(0.25)
                if process.returncode or not check_live():
                    raise ValueError('TRAIN_FAILED')
                artifact = Path(directory) / 'result.json'
                if not artifact.exists() or artifact.stat().st_size > 8_000_000:
                    raise ValueError('TRAIN_INVALID_RESULT')
                payload = artifact.read_bytes()
                result = json.loads(payload)
                if (result.get('engine') != 'Qlib' or type(result.get('synthetic')) is not bool
                        or result.get('external_calls') != 0
                        or result.get('mode') not in ('exploratory', 'point_in_time')
                        or result.get('replay_runs') != 2 or not result.get('windows')):
                    raise ValueError('TRAIN_INVALID_RESULT')
                for window in result['windows']:
                    artifacts = window.get('artifacts', {})
                    if not artifacts.get('model_text') or not artifacts.get('predictions'):
                        raise ValueError('TRAIN_INVALID_RESULT')
                result['artifact_sha256'] = hashlib.sha256(payload).hexdigest()
                result['kind'] = 'training_run'
                return result
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
