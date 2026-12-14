"""Isolated PostgreSQL/API/direct-worker baseline; never targets a business database."""
import json
import math
import os
from pathlib import Path
from time import perf_counter
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4


def summarize(samples, elapsed):
    if not samples or not math.isfinite(elapsed) or elapsed <= 0 or any(not math.isfinite(x) or x < 0 for x in samples):
        raise ValueError('Invalid measurements')
    ordered = sorted(samples)
    return dict(count=len(samples), elapsed_seconds=elapsed,
                operations_per_second=len(samples)/elapsed,
                p50_seconds=ordered[math.ceil(len(samples)*.5)-1],
                p95_seconds=ordered[math.ceil(len(samples)*.95)-1])


def main():
    from sqlalchemy import create_engine, text
    engine = create_engine(os.environ['QUANTAI_DATABASE_URL'])
    if engine.url.database != 'qa_test' or engine.url.host != '127.0.0.1':
        raise ValueError('Only isolated loopback qa_test is supported')
    from fastapi.testclient import TestClient
    from app import app, origin
    from bootstrap import create_admin
    import worker
    from datetime import datetime, timezone
    login = 'capacity-' + uuid4().hex
    password = os.environ['QUANTAI_TEST_PASSWORD']
    with engine.begin() as db:
        _, space = create_admin(db, login, password, 'Capacity synthetic')
    report = dict(schema_version=1, scope='local_isolated_postgresql_asgi_direct_worker',
                  measured_at=datetime.now(timezone.utc).isoformat(), concurrency=4,
                  includes_network_http=False, includes_broker=False, production_capacity=None)
    with TestClient(app, base_url='https://testserver', client=(login, 50000)) as client:
        client.headers.update({'Origin':origin, 'X-CSRF-Token':client.get('/api/v1/auth/csrf').json()['data']['csrf']})
        assert client.post('/api/v1/auth/login', json=dict(login=login,password=password)).status_code == 200
        assert client.get('/api/v1/tasks').status_code == 200  # warmup
        def read(_):
            started = perf_counter()
            response = client.get('/api/v1/tasks')
            assert response.status_code == 200
            return perf_counter()-started
        started = perf_counter()
        with ThreadPoolExecutor(4) as pool:
            samples = list(pool.map(read, range(40)))
        report['authenticated_task_list'] = summarize(samples, perf_counter()-started)
        ids = []
        samples = []
        started = perf_counter()
        for _ in range(24):
            tick = perf_counter()
            response = client.post('/api/v1/tasks/login-summary', json=dict(workspace_id=str(space),days=7),
                                   headers={'Idempotency-Key':str(uuid4())})
            assert response.status_code == 202
            ids.append(response.json()['data']['task_id'])
            samples.append(perf_counter()-tick)
        report['task_submission_serial'] = summarize(samples, perf_counter()-started)
        def execute(task):
            tick = perf_counter()
            worker.execute.run(task, 1)
            with engine.connect() as db:
                assert db.scalar(text('SELECT status FROM tasks WHERE id=:id'),dict(id=task)) == 'succeeded'
            return perf_counter()-tick
        started = perf_counter()
        with ThreadPoolExecutor(4) as pool:
            samples = list(pool.map(execute, ids))
        report['direct_worker_execution'] = summarize(samples, perf_counter()-started)
        with engine.connect() as db:
            report['sample'] = dict(tasks=len(ids), audit_rows=db.scalar(text('SELECT count(*) FROM audit_events')))
    destination = Path(os.environ['QUANTAI_ARTIFACT_ROOT']+'-capacity.json')
    with destination.open('x',encoding='utf-8') as output:
        json.dump(report,output,sort_keys=True,indent=2)
    print(json.dumps(report,sort_keys=True))


if __name__ == '__main__':
    main()

