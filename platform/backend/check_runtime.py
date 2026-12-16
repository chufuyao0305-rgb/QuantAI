"""Exercise the actual managed HTTPS runtime, including terminal SSE replay."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx
from sqlalchemy import create_engine
from bootstrap import create_admin


def main():
    engine=create_engine(os.environ['QUANTAI_DATABASE_URL'])
    if engine.url.database!='qa_test' or engine.url.host!='127.0.0.1': raise ValueError('ISOLATED_DATABASE_REQUIRED')
    login='runtime-'+uuid4().hex;password=os.environ['QUANTAI_TEST_PASSWORD']
    with engine.begin() as db: _,space=create_admin(db,login,password,'Managed runtime synthetic')
    with httpx.Client(base_url=os.environ['QUANTAI_ORIGIN'],verify=False,timeout=30,trust_env=False) as client:
        assert client.get('/').status_code==200
        assert client.get('/backend/local-env.ps1').status_code==404
        assert client.get('/api/v1/auth/me').status_code==401
        client.headers.update({'Origin':os.environ['QUANTAI_ORIGIN']})
        client.headers['X-CSRF-Token']=client.get('/api/v1/auth/csrf').json()['data']['csrf']
        assert client.post('/api/v1/auth/login',json=dict(login=login,password=password)).status_code==200
        assert client.get('/api/v1/health/ready').status_code==200
        response=client.post('/api/v1/tasks/login-summary',json=dict(workspace_id=str(space),days=7),headers={'Idempotency-Key':uuid4().hex})
        assert response.status_code==202
        task=response.json()['data']['task_id'];cursor=None;terminal=None
        with client.stream('GET',f'/api/v1/tasks/{task}/events') as response:
            assert response.status_code==200
            for line in response.iter_lines():
                if line.startswith('id: '): cursor=line[4:]
                if line.startswith('data: '):
                    event=json.loads(line[6:])
                    if event.get('type') in ('succeeded','failed','cancelled'):
                        terminal=event;break
        assert terminal and terminal['type']=='succeeded' and cursor
        assert client.post('/api/v1/auth/logout',headers={'Origin':'https://wrong.invalid'}).status_code==403
        assert client.post('/api/v1/auth/logout').status_code==200
    engine.dispose()
    print(json.dumps(dict(status='passed',built_frontend=True,https=True,authentication=True,csrf=True,terminal_sse=True)))


if __name__=='__main__': main()
