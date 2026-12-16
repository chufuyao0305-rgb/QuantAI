"""Real loopback HTTPS metadata/submit latency under the 06:57 profile.

Starts a real uvicorn listening on loopback and measures authenticated API
latency across the three profile tiers:
  - metadata read GET /api/v1/tasks            (10 active users)
  - submit      POST /api/v1/tasks/login-summary (2 heavy compute)
  - light read  GET /api/v1/data-quality        (5 light AI/data)
Cold and hot cache are reported separately, >=300 samples per operation per
phase. Submission latency is the HTTP 202 round-trip only; it does not include
broker dispatch, worker execution or SSE propagation.
"""
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from check_capacity import summarize


def main():
    import httpx
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from bootstrap import create_admin
    engine = create_engine(os.environ['QUANTAI_DATABASE_URL'])
    if (engine.url.database != 'qa_test' or engine.url.host != '127.0.0.1'
            or make_url(os.environ['QUANTAI_BROKER_URL']).host != '127.0.0.1'):
        raise ValueError('Isolated loopback services required')
    if 'QA_DEV_CERT' not in os.environ or 'QA_DEV_KEY' not in os.environ:
        raise RuntimeError('Run ". ./dev-https.ps1" first to provide QA_DEV_CERT/QA_DEV_KEY')
    login = 'http-capacity-' + uuid4().hex
    password = os.environ['QUANTAI_TEST_PASSWORD']
    with engine.begin() as db:
        _, space = create_admin(db, login, password, 'HTTP capacity synthetic')
    child = None
    try:
        with TemporaryDirectory(prefix='http-capacity-') as temporary:
            root = Path(temporary)
            (root/'cert.pem').write_text(os.environ['QA_DEV_CERT'])
            (root/'key.pem').write_text(os.environ['QA_DEV_KEY'])
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            child = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app:app',
                                      '--host', '127.0.0.1', '--port', str(port),
                                      '--ssl-certfile', str(root/'cert.pem'),
                                      '--ssl-keyfile', str(root/'key.pem'), '--no-access-log'],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            context = ssl.create_default_context(cafile=str(root/'cert.pem'))
            with httpx.Client(base_url=f'https://127.0.0.1:{port}', verify=context,
                              trust_env=False, timeout=10) as client:
                deadline = perf_counter() + 30
                while True:
                    if child.poll() is not None or perf_counter() > deadline:
                        raise RuntimeError('HTTP_CAPACITY_START_FAILED')
                    try:
                        if client.get('/api/v1/health/live').status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    sleep(.1)
                client.headers.update({'Origin': os.environ['QUANTAI_ORIGIN'],
                                       'X-CSRF-Token': client.get('/api/v1/auth/csrf').json()['data']['csrf']})
                assert client.post('/api/v1/auth/login',
                                   json=dict(login=login, password=password)).status_code == 200

                def metadata_read(_):
                    tick = perf_counter()
                    response = client.get('/api/v1/tasks')
                    assert response.status_code == 200
                    return perf_counter() - tick

                def submit(_):
                    tick = perf_counter()
                    response = client.post('/api/v1/tasks/login-summary',
                                           json=dict(workspace_id=str(space), days=7),
                                           headers={'Idempotency-Key': str(uuid4())})
                    assert response.status_code == 202
                    return perf_counter() - tick

                def light_read(_):
                    tick = perf_counter()
                    response = client.get('/api/v1/data-quality')
                    assert response.status_code == 200
                    return perf_counter() - tick

                def run(operation, concurrency, count):
                    started = perf_counter()
                    with ThreadPoolExecutor(concurrency) as pool:
                        samples = list(pool.map(operation, range(count)))
                    return summarize(samples, perf_counter() - started)

                cold = dict(
                    metadata_read=run(metadata_read, 10, 300),
                    submit=run(submit, 2, 300),
                    light_read=run(light_read, 5, 300))
                # Warm the buffer, then measure the hot phase against a populated table.
                run(metadata_read, 10, 30)
                run(submit, 2, 30)
                run(light_read, 5, 30)
                hot = dict(
                    metadata_read=run(metadata_read, 10, 300),
                    submit=run(submit, 2, 300),
                    light_read=run(light_read, 5, 300))

                report = dict(
                    schema_version=1,
                    scope='local_isolated_https_metadata_submit',
                    measured_at=datetime.now(timezone.utc).isoformat(),
                    profile='10_active_users/2_heavy_compute/5_light_ai_data',
                    metadata_read_concurrency=10,
                    submit_concurrency=2,
                    light_read_concurrency=5,
                    includes_network_https=True,
                    tls_certificate_verified=True,
                    includes_broker=False,
                    includes_worker=False,
                    submission_latency='HTTP 202 round-trip only',
                    production_capacity=None,
                    cold=cold,
                    hot=hot)
                with Path(os.environ['QUANTAI_ARTIFACT_ROOT'] + '-http-capacity.json').open(
                        'x', encoding='utf-8') as output:
                    json.dump(report, output, sort_keys=True, indent=2)
                print(json.dumps({k: v for k, v in report.items()
                                  if k not in ('cold', 'hot')}, sort_keys=True))
                print(json.dumps(report['cold'], sort_keys=True))
                print(json.dumps(report['hot'], sort_keys=True))
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10)
        engine.dispose()


if __name__ == '__main__':
    main()
