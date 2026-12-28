import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import SESSION, app, digest, engine, origin
from bootstrap import create_admin

assert engine.url.database == "qa_test"
password = os.environ["QUANTAI_TEST_PASSWORD"]


def seed(login):
    with engine.begin() as db:
        user, first = create_admin(db, login, password, "A Research")
        second = db.scalar(text("INSERT INTO workspaces(name) VALUES ('B Review') RETURNING id"))
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:user,:space,'viewer')"), dict(user=user, space=second))
        return str(first), str(second)


@pytest.fixture
def client():
    # Isolate clients across tests; repeated attempts within one test still share the IP bucket.
    c = TestClient(app, base_url="https://testserver", client=("test-" + uuid4().hex, 50000))
    c.headers.update({"Origin": origin, "X-CSRF-Token": c.get("/api/v1/auth/csrf").json()["data"]["csrf"]})
    return c


def sign_in(c):
    login = uuid4().hex
    first, second = seed(login)
    r = c.post("/api/v1/auth/login", json=dict(login=login, password=password))
    assert r.status_code == 200 and r.json()["data"]["workspace_id"] == first
    assert password not in r.text and "password_hash" not in r.text
    return first, second


def test_switch(client):
    first, second = sign_in(client)
    assert len(client.get("/api/v1/members").json()["data"]["items"]) == 1
    url = "/api/v1/auth/workspace"
    assert client.post(url, json=dict(workspace_id=str(uuid4()))).status_code == 404
    assert client.get("/api/v1/auth/me").json()["data"]["workspace_id"] == first
    assert client.post(url, json=dict(workspace_id=second)).status_code == 200
    assert client.get("/api/v1/members").status_code == 403
    assert client.get("/api/v1/auth/me").json()["data"]["workspace_id"] == second
    with engine.begin() as db:
        db.execute(text("DELETE FROM memberships WHERE workspace_id=:id"), dict(id=second))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_csrf_and_logout(client):
    sign_in(client)
    old = client.cookies.get(SESSION)
    url = "/api/v1/auth/logout"
    for headers in [{"Origin": "https://invalid.example"}, {"X-CSRF-Token": ""}]:
        assert client.post(url, headers=headers).status_code == 403
    response = client.post(url)
    assert response.status_code == 200
    client.cookies.set(SESSION, old)
    assert client.get("/api/v1/auth/me").status_code == 401
    with engine.connect() as db:
        assert db.scalar(text("SELECT action FROM audit_events WHERE request_id=:id"),
                         dict(id=response.json()["meta"]["request_id"])) == "logout"
        assert password not in str(db.execute(text("SELECT * FROM audit_events")).all())


def test_expiry(client):
    sign_in(client)
    with engine.begin() as db:
        db.execute(text("UPDATE sessions SET expires_at=now() WHERE token_digest=:key"),
                   dict(key=digest(client.cookies.get(SESSION))))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_limit_and_redaction(client):
    url = "/api/v1/auth/login"
    r = client.post(url, json={"password": password})
    assert r.status_code == 422 and password not in r.text
    for status in [401]*5 + [429]:
        assert client.post(url, json=dict(login="unknown", password=password)).status_code == status


def test_password_policy():
    with pytest.raises(ValueError):
        create_admin(None, "somebody", "short", "Personal")


def seed_report_history(db, space, owner, count=23):
    """Synthetic persisted reports for cursor/permission tests, no engine claims."""
    import hashlib
    import json
    payload=json.dumps(dict(kind='offline_research_report',synthetic=True,
        inputs=dict(dataset_version_id='pagination-fixture',model_config_version_id='offline-fixture',as_of='2024-01-02'),
        facts=[],inferences=[],risks=['SYNTHETIC_ONLY'],uncertainties=[]),sort_keys=True,separators=(',',':'))
    identifiers=[]
    for _ in range(count):
        identifier=db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,idempotency_key,input_hash,status,created_at)
            VALUES (:space,:owner,'analysis',:key,'pagination-fixture','succeeded','2024-01-02T00:00:00Z') RETURNING id"""),
            dict(space=space,owner=owner,key=uuid4()))
        identifiers.append(str(identifier))
        db.execute(text("INSERT INTO task_attempts(task_id,attempt,status) VALUES (:id,1,'succeeded')"),dict(id=identifier))
        db.execute(text('INSERT INTO task_results(task_id,attempt,payload,sha256) VALUES (:id,1,CAST(:payload AS jsonb),:hash)'),
                   dict(id=identifier,payload=payload,hash=hashlib.sha256(payload.encode()).hexdigest()))
    return sorted(identifiers)


if __name__ == "__main__":
    import tasks
    import real_bars
    spaces = [seed(login)[0] for login in ("browser-data", "browser-m2", "browser-m3b", "browser-m3c",
                                           "browser-m4a", "browser-m4b", "browser-m4c", "browser-session",
                                           "browser-alerts")]
    paging_space,_=seed('browser-report-pages')
    with engine.begin() as db:
        owner=db.scalar(text('SELECT user_id FROM memberships WHERE workspace_id=:space'),dict(space=paging_space))
        seed_report_history(db,paging_space,owner)
    research_space, _ = seed("browser-research-admin")
    with engine.begin() as db:
        researcher, _ = create_admin(db, "browser-researcher", password, "Researcher personal")
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:user,:space,'researcher')"),
                   dict(user=researcher, space=research_space))
    space, _ = seed("browser")
    # AI research and joint screening accept only real data: recorded A-share bars, never synthetic prices.
    with engine.begin() as db:
        real_bars.seed_lake(db, spaces + [research_space, space])
        # Quant datasets, paper accounts and portfolios default to the workspace's real PIT dataset.
        for pit_space in (spaces[1], spaces[2], spaces[3], spaces[5]):
            real_bars.pit_dataset(db, pit_space)
    # Hold one real queued delivery for the browser's cancel/reconnect exercise.
    with engine.begin() as db:
        owner = db.scalar(text("SELECT user_id FROM memberships WHERE workspace_id=:space"), dict(space=space))
        task, _ = tasks.submit(db, space, owner, uuid4(), 30)
        db.execute(text("UPDATE outbox SET due_at=now()+interval '10 minutes' WHERE task_id=:id"), dict(id=task))


def test_audit_history_isolation_and_paging(client):
    from urllib.parse import urlencode
    space, other = sign_in(client)
    actor = client.get('/api/v1/auth/me').json()['data']['user']['id']
    identifiers = {str(uuid4()) for _ in range(3)}
    with engine.begin() as db:
        for event_id in identifiers:
            db.execute(text("INSERT INTO audit_events(id,actor_id,workspace_id,action,request_id,created_at) VALUES (:id,:actor,:space,'audit_fixture',:request,'2024-01-01T00:00:00Z')"),dict(id=event_id,actor=actor,space=space,request=uuid4()))
    url = '/api/v1/audit-events?'
    first = client.get(url + 'action=audit_fixture&limit=1').json()['data']
    seen = {first['items'][0]['id']}
    assert first['items'][0]['actor_id'] == actor
    assert set(first['items'][0]) == {'id','actor_id','action','request_id','created_at'}
    cursor = first['next_cursor']
    while cursor:
        page = client.get(url + urlencode(dict(action='audit_fixture',limit=1,cursor=cursor))).json()['data']
        ids = {r['id'] for r in page['items']}
        assert not seen.intersection(ids)
        seen.update(ids)
        cursor = page['next_cursor']
    assert seen == identifiers
    assert client.get(url+'action=unknown').json()['data']['items'] == []
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=other))
    assert client.get(url).status_code == 403
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='admin' WHERE workspace_id=:space AND user_id=:user"),dict(space=other,user=actor))
    assert client.get(url+urlencode(dict(action='audit_fixture',cursor=first['next_cursor']))).json()['data']['items'] == []
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space AND user_id=:user"),dict(space=other,user=actor))
    assert client.get(url).status_code == 403
    sign_in(client)
    assert client.get(url+'action=audit_fixture').json()['data']['items'] == []
    for query in ('limit=0','limit=51','cursor=bad','action=', 'cursor=2024-01-01%7C00000000-0000-0000-0000-000000000000'):
        assert client.get(url+query).status_code == 422
    client.post('/api/v1/auth/logout')
    assert client.get(url).status_code == 401


def test_logout_all_sessions(client):
    space, _ = sign_in(client)
    login = client.get('/api/v1/auth/me').json()['data']['user']['login']
    second = TestClient(app, base_url='https://testserver', client=('second',50000))
    second.headers.update({'Origin':origin,'X-CSRF-Token':second.get('/api/v1/auth/csrf').json()['data']['csrf']})
    assert second.post('/api/v1/auth/login',json=dict(login=login,password=password)).status_code == 200
    other = TestClient(app, base_url='https://testserver', client=('other',50000))
    other.headers.update({'Origin':origin,'X-CSRF-Token':other.get('/api/v1/auth/csrf').json()['data']['csrf']})
    sign_in(other)
    assert client.post('/api/v1/auth/logout-all',headers={'X-CSRF-Token':'bad'}).status_code == 403
    assert second.get('/api/v1/auth/me').status_code == 200
    assert client.post('/api/v1/auth/logout-all').status_code == 200
    assert client.get('/api/v1/auth/me').status_code == second.get('/api/v1/auth/me').status_code == 401
    assert other.get('/api/v1/auth/me').status_code == 200
    with engine.begin() as db:
        assert db.scalar(text("SELECT count(*) FROM audit_events WHERE workspace_id=:space AND action='logout_all'"),dict(space=space)) == 1


def test_member_role_protection(client):
    space, other = sign_in(client)
    user = client.get('/api/v1/auth/me').json()['data']['user']['id']
    url = '/api/v1/members/' + user + '/role'
    body = dict(role='viewer',expected_role='admin')
    assert client.put(url,json=body).status_code == 409
    assert client.put(url,json=dict(role='viewer',expected_role='viewer')).status_code == 409
    assert client.put(url,json=body,headers={'X-CSRF-Token':'bad'}).status_code == 403
    with engine.begin() as db:
        second = db.scalar(text("INSERT INTO users(login,password_hash) VALUES (:login,'unused') RETURNING id"),dict(login=uuid4().hex))
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:user,:space,'admin')"),dict(user=second,space=space))
    assert client.put(url,json=body).status_code == 200
    assert client.get('/api/v1/members').status_code == 403
    assert client.put(url,json=dict(role='admin',expected_role='viewer')).status_code == 403


def test_member_add_remove_and_reactivation(client):
    space, _ = sign_in(client)
    owner = client.get('/api/v1/auth/me').json()['data']['user']['id']
    assert client.delete('/api/v1/members/'+owner).status_code == 409
    login = uuid4().hex
    with engine.begin() as db:
        target, _ = create_admin(db,login,password,'Other')
    assert client.post('/api/v1/members',json=dict(login=login)).status_code == 200
    assert client.post('/api/v1/members',json=dict(login=login)).status_code == 409
    second = TestClient(app,base_url='https://testserver',client=('member-test',50000))
    second.headers.update({'Origin':origin,'X-CSRF-Token':second.get('/api/v1/auth/csrf').json()['data']['csrf']})
    assert second.post('/api/v1/auth/login',json=dict(login=login,password=password)).status_code == 200
    assert second.post('/api/v1/auth/workspace',json=dict(workspace_id=space)).status_code == 200
    assert second.get('/api/v1/members').status_code == 403
    assert client.delete('/api/v1/members/'+str(target)).status_code == 204
    assert second.get('/api/v1/auth/me').status_code == 401
    assert client.post('/api/v1/members',json=dict(login=login)).status_code == 200
    assert second.get('/api/v1/auth/me').status_code == 401
    assert client.delete('/api/v1/members/'+str(uuid4())).status_code == 404


def test_local_user_create_is_audited_and_password_is_never_echoed(client):
    space, _ = sign_in(client)
    login = 'local-' + uuid4().hex
    body = dict(login=login, password=password, role='researcher')
    created = client.post('/api/v1/users', json=body)
    assert created.status_code == 201, created.text
    data = created.json()['data']
    assert data['login'] == login and data['role'] == 'researcher'
    assert password not in created.text and 'password' not in created.json()['data']
    # Duplicate login is refused; the existing add-member path remains for already-created accounts.
    assert client.post('/api/v1/users', json=body).status_code == 409
    assert client.post('/api/v1/users', json=dict(login=login, password='short')).status_code == 422
    members = {row['login']: row['role'] for row in client.get('/api/v1/members').json()['data']['items']}
    assert members[login] == 'researcher'
    with engine.begin() as db:
        actions = [row.action for row in db.execute(text(
            "SELECT action FROM audit_events WHERE workspace_id=:space ORDER BY created_at"), dict(space=space))]
        assert 'local_user_created' in actions
        assert password not in str(db.execute(text("SELECT * FROM audit_events WHERE workspace_id=:space"),
                                              dict(space=space)).all())
    # The new account can sign in and is limited to this workspace membership.
    other = TestClient(app, base_url='https://testserver', client=('local-user', 50000))
    other.headers.update({'Origin': origin, 'X-CSRF-Token': other.get('/api/v1/auth/csrf').json()['data']['csrf']})
    assert other.post('/api/v1/auth/login', json=dict(login=login, password=password)).status_code == 200
    me = other.get('/api/v1/auth/me').json()['data']
    assert me['workspace_id'] == space and me['user']['login'] == login
    # Researchers cannot create accounts.
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space AND user_id=:user"),
                   dict(space=space, user=client.get('/api/v1/auth/me').json()['data']['user']['id']))
    assert client.post('/api/v1/users', json=dict(login='x'+uuid4().hex, password=password)).status_code == 403


def test_health_and_configuration(client,monkeypatch,tmp_path):
    import operations
    import snapshots
    assert client.get('/api/v1/health/live').json()['data']=={'alive':True}
    assert client.get('/api/v1/health/ready').status_code==401
    space,other=sign_in(client)
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    monkeypatch.setattr(operations,'broker_ready',lambda:True)
    import process_health
    with engine.begin() as db:
        process_health.pulse(db,'worker',uuid4()); process_health.pulse(db,'coordinator',uuid4())
    ready=client.get('/api/v1/health/ready')
    assert ready.status_code==200 and ready.json()['data']['ready']
    monkeypatch.setattr(operations,'broker_ready',lambda:False)
    assert client.get('/api/v1/health/ready').status_code==503
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=other))
    assert client.get('/api/v1/health/ready').status_code==403
    monkeypatch.setenv('QUANTAI_ORIGIN','http://unsafe')
    with pytest.raises(RuntimeError,match='INVALID_SERVICE_CONFIGURATION'): operations.validate_config()


def test_configuration_errors_are_redacted(monkeypatch,tmp_path):
    import operations
    original={key:os.environ[key] for key in ('QUANTAI_DATABASE_URL','QUANTAI_ORIGIN','QUANTAI_BROKER_URL')}
    cases=[('QUANTAI_DATABASE_URL','not-a-url-with-secret'),('QUANTAI_ORIGIN','https://user:secret@example.com'),('QUANTAI_ORIGIN','https://example.com:bad'),('QUANTAI_BROKER_URL','redis://user:secret@localhost:bad')]
    for key,value in cases:
        monkeypatch.setenv(key,value)
        with pytest.raises(RuntimeError) as caught: operations.validate_config()
        assert str(caught.value)=='INVALID_SERVICE_CONFIGURATION'
        monkeypatch.setenv(key,original[key])


def test_ready_database_failure_is_redacted(client,monkeypatch):
    import routers.ops_routes as service
    from sqlalchemy.exc import SQLAlchemyError
    def fail(*args,**kwargs): raise SQLAlchemyError('private-database-detail')
    monkeypatch.setattr(service,'authenticated',fail)
    response=client.get('/api/v1/health/ready')
    assert response.status_code==503 and 'private-database-detail' not in response.text


def test_process_heartbeat_expiry(client,monkeypatch,tmp_path):
    import operations
    import snapshots
    import process_health
    space,_=sign_in(client)
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    monkeypatch.setattr(operations,'broker_ready',lambda:True)
    with engine.begin() as db:
        db.execute(text('DELETE FROM process_heartbeats'))
        process_health.pulse(db,'worker',uuid4()); process_health.pulse(db,'coordinator',uuid4())
    assert client.get('/api/v1/health/ready').status_code==200
    with engine.begin() as db:
        db.execute(text("UPDATE process_heartbeats SET seen_at=clock_timestamp()-interval '31 seconds' WHERE kind='worker'"))
    response=client.get('/api/v1/health/ready')
    assert response.status_code==503 and response.json()['data']['checks']['worker'] is False
    with engine.begin() as db: process_health.pulse(db,'worker',uuid4())
    assert client.get('/api/v1/health/ready').status_code==200
