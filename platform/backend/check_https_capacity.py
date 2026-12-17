"""Real loopback HTTPS to coordinator/Redis/Celery bounded load rehearsal."""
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


def main():
    import httpx
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from bootstrap import create_admin
    from check_capacity import summarize
    engine = create_engine(os.environ['QUANTAI_DATABASE_URL'])
    if engine.url.database != 'qa_test' or engine.url.host != '127.0.0.1' or make_url(os.environ['QUANTAI_BROKER_URL']).host != '127.0.0.1':
        raise ValueError('Isolated loopback services required')
    login = 'https-capacity-'+uuid4().hex
    password = os.environ['QUANTAI_TEST_PASSWORD']
    with engine.begin() as db:
        _, space = create_admin(db,login,password,'HTTPS capacity synthetic')
    children = []
    try:
        with TemporaryDirectory(prefix='https-capacity-') as temporary:
            root = Path(temporary)
            (root/'cert.pem').write_text(os.environ['QA_DEV_CERT'])
            (root/'key.pem').write_text(os.environ['QA_DEV_KEY'])
            with socket.socket() as listener:
                listener.bind(('127.0.0.1',0)); port = listener.getsockname()[1]
            commands = [
                ['-m','uvicorn','app:app','--host','127.0.0.1','--port',str(port),
                 '--ssl-certfile',str(root/'cert.pem'),'--ssl-keyfile',str(root/'key.pem'),'--no-access-log'],
                ['-m','celery','-A','worker:queue','worker','-Q','quantai,quantai-io,quantai-ai,quantai-compute','--pool=solo','--concurrency=1','--without-gossip','--without-mingle','--loglevel=ERROR'],
                ['worker.py']]
            for command in commands:
                children.append(subprocess.Popen([sys.executable,*command],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)))
            context = ssl.create_default_context(cafile=str(root/'cert.pem'))
            with httpx.Client(base_url=f'https://127.0.0.1:{port}',verify=context,trust_env=False,timeout=5) as client:
                deadline = perf_counter()+30
                while True:
                    if any(child.poll() is not None for child in children) or perf_counter()>deadline:
                        raise RuntimeError('HTTPS_CAPACITY_START_FAILED')
                    try:
                        if client.get('/api/v1/health/live').status_code == 200: break
                    except httpx.TransportError: pass
                    sleep(.1)
                client.headers.update({'Origin':os.environ['QUANTAI_ORIGIN'],
                    'X-CSRF-Token':client.get('/api/v1/auth/csrf').json()['data']['csrf']})
                assert client.post('/api/v1/auth/login',json=dict(login=login,password=password)).status_code == 200
                def batch():
                    submitted = {}
                    for _ in range(5):
                        tick = perf_counter()
                        response = client.post('/api/v1/tasks/login-summary',json=dict(workspace_id=str(space),days=7),headers={'Idempotency-Key':str(uuid4())})
                        assert response.status_code == 202
                        submitted[response.json()['data']['task_id']] = tick
                    values = []
                    deadline = perf_counter()+30
                    while submitted:
                        if perf_counter()>deadline or any(child.poll() is not None for child in children):
                            raise RuntimeError('HTTPS_CAPACITY_TASK_TIMEOUT')
                        for task, tick in list(submitted.items()):
                            response = client.get('/api/v1/tasks/'+task)
                            assert response.status_code == 200
                            data = response.json()['data']
                            if data['status'] in ('failed','cancelled'): raise RuntimeError('HTTPS_CAPACITY_TASK_FAILED')
                            if data['status'] == 'succeeded':
                                assert data['result'] is not None
                                values.append(perf_counter()-tick); del submitted[task]
                        if submitted: sleep(.05)
                    return values
                batch()  # exclude startup warmup
                samples, rounds = [], []
                started = perf_counter()
                while perf_counter()-started < 30 and len(samples)<1000:
                    tick = perf_counter(); values = batch(); samples.extend(values)
                    rounds.append(summarize(values,perf_counter()-tick))
                report = dict(schema_version=1,scope='local_isolated_https_full_queue',
                    aggregate=summarize(samples,perf_counter()-started),rounds=rounds,
                    target_seconds=30,maximum_tasks=1000,batch_size=5,worker_concurrency=1,
                    includes_network_https=True,tls_certificate_verified=True,
                    includes_broker=True,independent_coordinator=True,
                    latency='HTTPS submission start to HTTPS observed successful result',
                    production_capacity=None)
                with Path(os.environ['QUANTAI_ARTIFACT_ROOT']+'-https-capacity.json').open('x',encoding='utf-8') as output:
                    json.dump(report,output,sort_keys=True,indent=2)
                print(json.dumps({k:v for k,v in report.items() if k!='rounds'},sort_keys=True))
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try: child.wait(timeout=10)
                except subprocess.TimeoutExpired: child.kill(); child.wait(timeout=10)
        engine.dispose()


if __name__ == '__main__':
    main()
