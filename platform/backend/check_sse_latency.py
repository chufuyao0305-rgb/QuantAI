"""Real loopback HTTPS SSE event propagation latency (O-02).

Starts uvicorn + a solo Celery worker + the coordinator, then measures
"task submit (HTTP 202) -> client receives the terminal business event over
SSE" across repeated samples. Reconnect replay via Last-Event-ID is sanity
checked on the live stream (full TASK-04 replay/dedup/expired-cursor coverage
remains in test_tasks.py). Target: normal propagation p95 <= 3s (06:57).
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
    login = 'sse-capacity-' + uuid4().hex
    password = os.environ['QUANTAI_TEST_PASSWORD']
    with engine.begin() as db:
        _, space = create_admin(db, login, password, 'SSE capacity synthetic')
    children = []
    try:
        with TemporaryDirectory(prefix='sse-capacity-') as temporary:
            root = Path(temporary)
            (root/'cert.pem').write_text(os.environ['QA_DEV_CERT'])
            (root/'key.pem').write_text(os.environ['QA_DEV_KEY'])
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            commands = [
                [sys.executable, '-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', str(port),
                 '--ssl-certfile', str(root/'cert.pem'), '--ssl-keyfile', str(root/'key.pem'),
                 '--no-access-log'],
                [sys.executable, '-m', 'celery', '-A', 'worker:queue', 'worker',
                 '-Q', 'quantai,quantai-io,quantai-ai,quantai-compute', '--pool=solo', '--concurrency=1', '--without-gossip', '--without-mingle', '--loglevel=ERROR'],
                [sys.executable, 'worker.py']]
            for command in commands:
                children.append(subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.DEVNULL,
                                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)))
            context = ssl.create_default_context(cafile=str(root/'cert.pem'))
            with httpx.Client(base_url=f'https://127.0.0.1:{port}', verify=context,
                              trust_env=False, timeout=20) as client:
                deadline = perf_counter() + 30
                while True:
                    if any(child.poll() is not None for child in children) or perf_counter() > deadline:
                        raise RuntimeError('SSE_CAPACITY_START_FAILED')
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

                def terminal_latency(task_id, started):
                    url = f'/api/v1/tasks/{task_id}/events'
                    with client.stream('GET', url) as stream:
                        assert stream.status_code == 200
                        for line in stream.iter_lines():
                            if line.startswith('data: '):
                                payload = json.loads(line[6:])
                                if payload.get('type') in ('succeeded', 'failed', 'cancelled'):
                                    return perf_counter() - started, payload
                    raise RuntimeError('SSE stream ended without terminal event')

                def submit_one():
                    started = perf_counter()
                    response = client.post('/api/v1/tasks/login-summary',
                                           json=dict(workspace_id=str(space), days=7),
                                           headers={'Idempotency-Key': str(uuid4())})
                    assert response.status_code == 202
                    return response.json()['data']['task_id'], started

                # Warmup (excluded) then measured samples.
                task, started = submit_one()
                terminal_latency(task, started)
                samples = []
                last_task = None
                loop_started = perf_counter()
                for _ in range(30):
                    task, started = submit_one()
                    latency, payload = terminal_latency(task, started)
                    samples.append(latency)
                    last_task = task
                loop_elapsed = perf_counter() - loop_started

                # Live reconnect replay sanity check on the last task.
                with client.stream('GET', f'/api/v1/tasks/{last_task}/events',
                                   headers={'Last-Event-ID': '1'}) as stream:
                    seqs = []
                    for line in stream.iter_lines():
                        if line.startswith('data: '):
                            payload = json.loads(line[6:])
                            seqs.append(payload['seq'])
                            if payload.get('type') in ('succeeded', 'failed', 'cancelled'):
                                break
                replay_verified = seqs and seqs == list(range(seqs[0], seqs[-1] + 1)) and seqs[0] == 2

                report = dict(schema_version=1,
                              scope='local_isolated_https_sse_event_propagation',
                              measured_at=datetime.now(timezone.utc).isoformat(),
                              includes_network_https=True,
                              tls_certificate_verified=True,
                              includes_broker=True,
                              includes_worker=True,
                              includes_coordinator=True,
                              latency='HTTP 202 submit to SSE terminal business event',
                              sample_count=len(samples),
                              target_seconds=3,
                              replay_verified=replay_verified,
                              aggregate=summarize(samples, loop_elapsed),
                              production_capacity=None)
                with Path(os.environ['QUANTAI_ARTIFACT_ROOT'] + '-sse-latency.json').open(
                        'x', encoding='utf-8') as output:
                    json.dump(report, output, sort_keys=True, indent=2)
                print(json.dumps(report, sort_keys=True, indent=2))
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=10)
        engine.dispose()


if __name__ == '__main__':
    main()
