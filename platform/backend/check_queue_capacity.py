"""Bounded real Redis/Celery load probe against isolated loopback qa_test."""
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter, sleep
from uuid import uuid4


def main():
    from sqlalchemy import create_engine, text, bindparam
    from sqlalchemy.engine import make_url
    from bootstrap import create_admin
    from check_capacity import summarize
    from datetime import datetime, timezone
    import tasks
    engine = create_engine(os.environ['QUANTAI_DATABASE_URL'])
    broker = make_url(os.environ['QUANTAI_BROKER_URL'])
    if engine.url.database != 'qa_test' or engine.url.host != '127.0.0.1' or broker.host != '127.0.0.1':
        raise ValueError('Isolated loopback services required')
    import worker
    with engine.begin() as db:
        owner, space = create_admin(db, 'queue-capacity-'+uuid4().hex,
                                   os.environ['QUANTAI_TEST_PASSWORD'], 'Queue capacity synthetic')
    process = subprocess.Popen([sys.executable, '-m', 'celery', '-A', 'worker:queue', 'worker',
                                '-Q', 'quantai,quantai-io,quantai-ai,quantai-compute',
                                '--pool=solo', '--concurrency=1', '--without-gossip', '--without-mingle',
                                '--loglevel=ERROR'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    statement = text('SELECT id,status FROM tasks WHERE id IN :ids').bindparams(bindparam('ids', expanding=True))
    def batch(count):
        submitted = {}
        for _ in range(count):
            tick = perf_counter()
            with engine.begin() as db:
                task, _ = tasks.submit(db, space, owner, uuid4(), 7)
            submitted[task] = tick
        deadline = perf_counter()+30
        completed = {}
        while len(completed) < count:
            if process.poll() is not None or perf_counter() > deadline:
                raise RuntimeError('QUEUE_CAPACITY_TIMEOUT_OR_WORKER_EXIT')
            worker.dispatch()
            with engine.connect() as db:
                rows = db.execute(statement,dict(ids=list(submitted))).all()
            for task, status in rows:
                if status in ('failed','cancelled'):
                    raise RuntimeError('QUEUE_CAPACITY_TASK_FAILED')
                if status == 'succeeded' and task not in completed:
                    completed[task] = perf_counter()-submitted[task]
            sleep(.01)
        with engine.connect() as db:
            results = db.scalar(text('SELECT count(*) FROM task_results WHERE task_id IN :ids').bindparams(bindparam('ids', expanding=True)),dict(ids=list(submitted)))
        assert results == count
        return list(completed.values())
    try:
        batch(1)  # warmup includes process startup, excluded from throughput
        samples, rounds = [], []
        started = perf_counter()
        while perf_counter()-started < 15 and len(samples) < 300:
            tick = perf_counter()
            values = batch(10)
            samples.extend(values)
            rounds.append(summarize(values,perf_counter()-tick))
        report = dict(schema_version=1, scope='local_isolated_redis_celery',
                      measured_at=datetime.now(timezone.utc).isoformat(),
                      worker_pool='solo', worker_concurrency=1, batch_size=10,
                      target_seconds=15, maximum_tasks=300, rounds=rounds,
                      aggregate=summarize(samples,perf_counter()-started),
                      includes_broker=True, includes_network_http=False,
                      latency='database submit start to polled succeeded; includes queue wait',
                      polling_interval_seconds=.01, production_capacity=None)
        destination = Path(os.environ['QUANTAI_ARTIFACT_ROOT']+'-queue-capacity.json')
        with destination.open('x',encoding='utf-8') as output:
            json.dump(report,output,sort_keys=True,indent=2)
        print(json.dumps({key:value for key,value in report.items() if key != 'rounds'},sort_keys=True))
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=10)
        engine.dispose()


if __name__ == '__main__':
    main()
