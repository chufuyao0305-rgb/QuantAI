"""Measure the managed built-release HTTPS proxy, never a development server."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
from sqlalchemy import create_engine
from bootstrap import create_admin
from check_capacity import summarize


def main():
    engine=create_engine(os.environ['QUANTAI_DATABASE_URL'])
    if engine.url.database!='qa_test' or engine.url.host!='127.0.0.1': raise ValueError('ISOLATED_DATABASE_REQUIRED')
    login='release-capacity-'+uuid4().hex
    with engine.begin() as db: _,space=create_admin(db,login,os.environ['QUANTAI_TEST_PASSWORD'],'Synthetic capacity')
    with httpx.Client(base_url=os.environ['QUANTAI_ORIGIN'],verify=False,timeout=60,trust_env=False) as client:
        client.headers.update({'Origin':os.environ['QUANTAI_ORIGIN'],'X-CSRF-Token':client.get('/api/v1/auth/csrf').json()['data']['csrf']})
        assert client.post('/api/v1/auth/login',json=dict(login=login,password=os.environ['QUANTAI_TEST_PASSWORD'])).status_code==200
        def submit():
            response=client.post('/api/v1/tasks/login-summary',json=dict(workspace_id=str(space),days=7),headers={'Idempotency-Key':uuid4().hex})
            assert response.status_code==202;return response.json()['data']['task_id']
        samples=[];last=None
        for _ in range(30):
            started=perf_counter();task=submit();last=task
            with client.stream('GET',f'/api/v1/tasks/{task}/events') as response:
                assert response.status_code==200
                for line in response.iter_lines():
                    if line.startswith('data: '):
                        payload=json.loads(line[6:])
                        if payload.get('type') in ('succeeded','failed','cancelled'):
                            assert payload['type']=='succeeded';samples.append(perf_counter()-started);break
        assert len(samples)==30
        replay=[]
        with client.stream('GET',f'/api/v1/tasks/{last}/events',headers={'Last-Event-ID':'1'}) as response:
            for line in response.iter_lines():
                if line.startswith('data: '):
                    payload=json.loads(line[6:]);replay.append(payload['seq'])
                    if payload.get('type') in ('succeeded','failed','cancelled'): break
        assert replay and replay==list(range(2,replay[-1]+1))
        def measure(kind,concurrency):
            def one(_):
                started=perf_counter()
                if kind=='submit': submit()
                else: assert client.get('/api/v1/tasks' if kind=='metadata' else '/api/v1/data-quality').status_code==200
                return perf_counter()-started
            started=perf_counter()
            with ThreadPoolExecutor(concurrency) as pool: values=list(pool.map(one,range(300)))
            return summarize(values,perf_counter()-started)
        cold={k:measure(k,c) for k,c in (('metadata',10),('submit',2),('light',5))}
        hot={k:measure(k,c) for k,c in (('metadata',10),('submit',2),('light',5))}
        sse=summarize(samples,sum(samples))
        report=dict(scope='local_managed_release_https_proxy_synthetic',measured_at=datetime.now(timezone.utc).isoformat(),
                    samples_per_phase_operation=300,request_samples=1800,sse_samples=30,sse=sse,replay_verified=True,cold=cold,hot=hot,
                    tls_encrypted=True,tls_certificate_verified=False,production_capacity=None)
        destination=Path(os.environ['QUANTAI_ARTIFACT_ROOT']+'-release-capacity.json');destination.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,sort_keys=True));assert sse['p95_seconds']<=3
    engine.dispose()


if __name__=='__main__': main()
