"""Subprocess boundary for baostock (needs pandas, which only the Qlib venv has)."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

MAX_RESULT_BYTES = 64 * 1024 * 1024


def run(codes, start, end, *, timeout_seconds=600):
    if not codes or not 0 < timeout_seconds <= 900:
        raise ValueError('BAOSTOCK_INVALID_INPUT')
    platform = Path(__file__).resolve().parents[2]
    python = platform / '.venv-m0-qlib' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATHEXT', 'SYSTEMDRIVE'}}
    with tempfile.TemporaryDirectory(prefix='quantai-baostock-') as directory:
        env['USERPROFILE'] = directory
        env['HOME'] = directory
        with tempfile.TemporaryFile() as logs:
            process = subprocess.Popen(
                [str(python), str(Path(__file__).with_name('baostock_local.py')), '--output', directory,
                 '--start', start.isoformat(), '--end', end.isoformat(), '--codes', ','.join(codes)],
                stdout=logs, stderr=logs, env=env, cwd=directory,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            deadline = time.monotonic() + timeout_seconds
            try:
                while process.poll() is None:
                    if time.monotonic() >= deadline:
                        raise ValueError('BAOSTOCK_TIMEOUT')
                    time.sleep(0.25)
                if process.returncode:
                    logs.seek(0)
                    tail = logs.read()[-200:].decode('utf-8', 'replace')
                    code = next((line.strip() for line in reversed(tail.splitlines())
                                 if line.strip().startswith('BAOSTOCK_')), 'BAOSTOCK_FAILED')
                    raise ValueError(code)
                artifact = Path(directory) / 'result.json'
                if not artifact.exists() or artifact.stat().st_size > MAX_RESULT_BYTES:
                    raise ValueError('BAOSTOCK_INVALID_RESULT')
                result = json.loads(artifact.read_bytes())
                if result.get('source') != 'baostock_public' or set(result.get('basics', {})) != set(codes):
                    raise ValueError('BAOSTOCK_INVALID_RESULT')
                return result
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
