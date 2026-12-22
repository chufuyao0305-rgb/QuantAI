"""Lease-aware subprocess boundary for lake-backed Qlib research runs."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

MAX_TIMEOUT_SECONDS = 4 * 3600
MAX_RESULT_BYTES = 4_000_000


def run(check_live, input_dir: Path, output_dir: Path, *, timeout_seconds=3 * 3600):
    if not 0 < timeout_seconds <= MAX_TIMEOUT_SECONDS:
        raise ValueError('LAKE_RESEARCH_INVALID_INPUT')
    if not check_live():
        raise ValueError('LAKE_RESEARCH_STOPPED')
    from engines import qlib_env
    python = qlib_env.resolve_qlib_python()
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATHEXT', 'SYSTEMDRIVE'}}
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='quantai-lake-') as home:
        env['USERPROFILE'] = home
        env['HOME'] = home
        log_path = output_dir / 'engine.log'
        with log_path.open('wb') as logs:
            process = subprocess.Popen([str(python), str(Path(__file__).with_name('lake_qlib_local.py')),
                                        '--input', str(input_dir), '--output', str(output_dir)],
                                       stdout=logs, stderr=subprocess.STDOUT, env=env,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            deadline = time.monotonic() + timeout_seconds
            try:
                while process.poll() is None:
                    if not check_live():
                        raise ValueError('LAKE_RESEARCH_STOPPED')
                    if time.monotonic() >= deadline:
                        raise ValueError('LAKE_RESEARCH_TIMEOUT')
                    time.sleep(2)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        if process.returncode or not check_live():
            raise ValueError('LAKE_RESEARCH_FAILED')
    artifact = output_dir / 'result.json'
    if not artifact.exists() or artifact.stat().st_size > MAX_RESULT_BYTES:
        raise ValueError('LAKE_RESEARCH_INVALID_RESULT')
    result = json.loads(artifact.read_bytes())
    if (result.get('kind') != 'lake_research_run' or result.get('engine') != 'Qlib'
            or result.get('external_calls') != 0 or not result.get('windows')
            or not isinstance(result.get('reconciliation'), dict)):
        raise ValueError('LAKE_RESEARCH_INVALID_RESULT')
    return result
