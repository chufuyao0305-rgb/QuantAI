from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import os
import json
import subprocess
import sys
import time
from uuid import uuid4

from sqlalchemy import text
import pytest

import tasks
import worker
from test_identity import client, sign_in, engine


def post(client, space, key, days=7):
    return client.post("/api/v1/tasks/login-summary", json=dict(workspace_id=space, days=days),
                       headers={"Idempotency-Key": key})


def new_task(client):
    space, _ = sign_in(client)
    return post(client, space, str(uuid4())).json()["data"]["task_id"]


def test_step_event_metadata_survives_detail_and_replay(client):
    task = new_task(client)
    with engine.begin() as db:
        tasks.event(db, task, 1, 'step.started', {'node_id': 'source', 'kind': 'evidence'})
    detail = client.get(f'/api/v1/tasks/{task}').json()['data']
    event = detail['events'][-1]
    assert event['payload'] == {'node_id': 'source', 'kind': 'evidence'}
    assert isinstance(event['created_at'], str)
    cancel(client, task)
    replay = client.get(f'/api/v1/tasks/{task}/events?after=1').text
    first = json.loads(replay.split('data: ')[1].split('\n')[0])
    assert first['type'] == 'step.started'
    assert first['payload'] == event['payload']


def test_idempotency_and_scope(client):
    space, other = sign_in(client)
    key = str(uuid4())
    first = post(client, space, key)
    assert first.status_code == 202
    task = first.json()["data"]
    assert post(client, space, key).json()["data"] == task
    assert post(client, space, key, 30).status_code == 409
    assert post(client, other, key).status_code == 404
    assert client.get("/api/v1/tasks/" + str(uuid4())).status_code == 404
    assert len(client.get("/api/v1/tasks").json()["data"]["items"]) == 1
    client.post("/api/v1/auth/workspace", json={"workspace_id": other})
    assert client.get(task["links"]["task"]).status_code == 403
    assert post(client, other, key).status_code == 403
    with engine.begin() as db:
        token = tasks.claim(db, task["task_id"], 1, "unit")
        assert tasks.finish(db, task["task_id"], 1, token)  # failure path


def test_daily_schedule_dispatches_once_and_remains_private(client):
    from task_schedules import dispatch_due

    space, other = sign_in(client)
    schedule = "/api/v1/task-schedules"
    assert client.put(schedule + "/7", json={"enabled": True, "utc_minute": 553, "iso_weekday": 3}).status_code == 200
    with engine.begin() as db:
        db.execute(text("""
            UPDATE login_summary_schedules SET next_run_at=now()-interval '2 days'
            WHERE workspace_id=:space
        """), dict(space=space))
        dispatch_due(db)
        dispatch_due(db)
        assert db.scalar(text("""
            SELECT count(*) FROM tasks t JOIN outbox o ON o.task_id=t.id
            WHERE t.workspace_id=:space AND t.operation='login_summary' AND t.days=7
        """), dict(space=space)) == 1
    with engine.connect() as db:
        row = db.execute(text("""
            SELECT last_run_at, next_run_at, utc_minute, iso_weekday
            FROM login_summary_schedules WHERE workspace_id=:space AND kind='login_summary' AND days=7
        """), dict(space=space)).mappings().one()
    assert row["last_run_at"] and row["next_run_at"] > row["last_run_at"]
    assert row["utc_minute"] == 553 and row["next_run_at"].isoformat()[11:16] == "09:13"
    assert row["iso_weekday"] == 3 and row["next_run_at"].isoweekday() == 3
    client.post("/api/v1/auth/workspace", json={"workspace_id": other})
    assert client.get(schedule).status_code == 403
    assert client.put(schedule + "/7", json={"enabled": False}).status_code == 403


def test_fixture_schedule_respects_disabled_source_and_submits_once(client):
    from task_schedules import dispatch_due

    space, _ = sign_in(client)
    assert client.put("/api/v1/task-schedules/0", json={"enabled": True}).status_code == 200
    with engine.begin() as db:
        params = dict(space=space)
        db.execute(text("""INSERT INTO source_settings (workspace_id, source_id, enabled, version)
                           VALUES (:space, 'fixture', false, 1)"""), params)
        due = text("UPDATE login_summary_schedules SET next_run_at=now()-interval '1 minute' "
                   "WHERE workspace_id=:space AND kind='fixture_import'")
        count = text("""SELECT count(*) FROM tasks t JOIN outbox o ON o.task_id=t.id
                        WHERE t.workspace_id=:space AND t.operation='data_sync' AND t.source_id='fixture'""")
        db.execute(due, params)
        dispatch_due(db)
        assert db.scalar(count, params) == 0
        db.execute(text("UPDATE source_settings SET enabled=true WHERE workspace_id=:space"), params)
        db.execute(due, params)
        dispatch_due(db)
        dispatch_due(db)
        assert db.scalar(count, params) == 1


def _due(kind):
    return text("UPDATE login_summary_schedules SET next_run_at=now()-interval '1 minute' "
                "WHERE workspace_id=:space AND kind=:kind")


def test_schedule_list_includes_new_kinds(client):
    sign_in(client)
    items = client.get('/api/v1/task-schedules').json()['data']['items']
    kinds = {(row['kind'], row['days']) for row in items}
    assert kinds == {
        ('market_lake_sync', 0),
        ('benchmark_sync', 0),
        ('news_stream', 0),
        ('news_import', 0),
        ('alert_evaluate', 0),
        ('daily_signal_push', 0),
        ('intraday_monitor', 0),
        ('weekly_review', 0),
    }


def test_news_import_schedule_freezes_focus_codes_and_dispatches_once(client, monkeypatch):
    import news_entity_linker
    from task_schedules import dispatch_due
    space, _ = sign_in(client)
    assert client.put('/api/v1/task-schedules/by-kind/news_import',
                      json=dict(enabled=True, params=dict(source='cls', limit=5))).status_code == 422
    body = dict(enabled=True, params=dict(times_cst=['17:30', '08:30'], per_stock=10, max_stocks=2))
    saved = client.put('/api/v1/task-schedules/by-kind/news_import', json=body)
    assert saved.status_code == 200
    row = next(r for r in saved.json()['data']['items'] if r['kind'] == 'news_import')
    assert row['params'] == dict(times_cst=['08:30', '17:30'], per_stock=10, max_stocks=2)
    assert row['next_run_at'][11:16] in ('00:30', '09:30')
    params = dict(space=space, kind='news_import')
    count = text("""SELECT count(*) FROM tasks t JOIN outbox o ON o.task_id=t.id
        WHERE t.workspace_id=:space AND t.operation='news_import'""")
    outcome = text("""SELECT last_outcome, next_run_at > now() AS later FROM login_summary_schedules
        WHERE workspace_id=:space AND kind=:kind""")
    monkeypatch.setattr(news_entity_linker, 'collect_focus_codes', lambda *args, **kwargs: [])
    with engine.begin() as db:
        db.execute(_due('news_import'), params)
        dispatch_due(db)
        assert db.scalar(count, params) == 0
        assert tuple(db.execute(outcome, params).one()) == ('skipped:NO_FOCUS_STOCKS', True)
    monkeypatch.setattr(news_entity_linker, 'collect_focus_codes',
                        lambda *args, **kwargs: ['600519.SH', '000001.SZ', '300750.SZ'])
    with engine.begin() as db:
        db.execute(_due('news_import'), params)
        dispatch_due(db)
        dispatch_due(db)
        assert db.scalar(count, params) == 1
        assert tuple(db.execute(outcome, params).one()) == ('submitted:2:FOCUS_LIMIT:3', True)
        inputs = db.scalar(text("""SELECT ni.inputs FROM news_imports ni JOIN tasks t ON t.id=ni.task_id
            WHERE t.workspace_id=:space"""), params)
    assert inputs['source'] == 'watchlist_cninfo' and inputs['codes'] == ['600519.SH', '000001.SZ']
    assert inputs['limit'] == 10 and inputs['external_calls'] == 2 and inputs['since']


def test_news_stream_schedule_submits_one_import_per_source_per_interval(client):
    from task_schedules import dispatch_due
    space, _ = sign_in(client)
    body = dict(enabled=True, params=dict(sources=['cls', 'wallstreetcn'], interval_minutes=5, limit=20, only_a_share=False))
    assert client.put('/api/v1/task-schedules/by-kind/news_stream', json=body).status_code == 200
    assert client.put('/api/v1/task-schedules/by-kind/news_stream',
                      json=dict(enabled=True, params=dict(sources=['cninfo']))).status_code == 422
    with engine.begin() as db:
        params = dict(space=space, kind='news_stream')
        db.execute(_due('news_stream'), params)
        dispatch_due(db)
        dispatch_due(db)
        sources = db.execute(text("""SELECT ni.inputs->>'source' FROM news_imports ni JOIN tasks t ON t.id=ni.task_id
            WHERE t.workspace_id=:space ORDER BY 1"""), params).scalars().all()
        assert sources == ['cls', 'wallstreetcn']
        row = db.execute(text("""SELECT last_outcome, next_run_at > now() + interval '4 minutes' AS later
            FROM login_summary_schedules WHERE workspace_id=:space AND kind='news_stream'"""), params).one()
        assert row.last_outcome == 'submitted:2' and row.later


def test_online_sync_schedule_dispatches_once(client):
    from task_schedules import dispatch_due
    space, _ = sign_in(client)
    assert client.put('/api/v1/task-schedules/by-kind/online_sync', json=dict(enabled=True, params={})).status_code == 200
    with engine.begin() as db:
        params = dict(space=space)
        db.execute(_due('online_sync'), dict(space=space, kind='online_sync'))
        dispatch_due(db)
        dispatch_due(db)
        assert db.scalar(text("""SELECT count(*) FROM tasks t JOIN outbox o ON o.task_id=t.id
            JOIN online_syncs s ON s.task_id=t.id
            WHERE t.workspace_id=:space AND t.operation='data_sync' AND t.source_id='zhitu'"""), params) == 1


def test_pit_prepare_schedule_dispatches_once(client):
    from task_schedules import dispatch_due
    space, _ = sign_in(client)
    body = dict(enabled=True, params=dict(codes=['000001.SZ'], lookback_days=30))
    assert client.put('/api/v1/task-schedules/by-kind/pit_prepare', json=body).status_code == 200
    assert client.put('/api/v1/task-schedules/by-kind/pit_prepare',
                      json=dict(enabled=True, params=dict(codes=[], lookback_days=30))).status_code == 422
    with engine.begin() as db:
        params = dict(space=space)
        db.execute(_due('pit_prepare'), dict(space=space, kind='pit_prepare'))
        dispatch_due(db)
        dispatch_due(db)
        assert db.scalar(text("""SELECT count(*) FROM tasks t JOIN outbox o ON o.task_id=t.id
            WHERE t.workspace_id=:space AND t.operation='pit_prepare'"""), params) == 1


def expire(db, task):
    db.execute(text("UPDATE task_attempts SET lease_until=now()-interval '1 second' "
                    "WHERE task_id=:id AND status='running'"), dict(id=task))


def test_race_and_retry_cap(client):
    task = new_task(client)

    def claim(i):
        with engine.begin() as db:
            return tasks.claim(db, task, 1, str(i))

    with ThreadPoolExecutor(4) as pool:
        tokens = [token for token in pool.map(claim, range(4)) if token]
    assert len(tokens) == 1
    with engine.begin() as db:
        for n in range(1, 4):
            token = tokens[0] if n == 1 else tasks.claim(db, task, n, "retry")
            assert tasks.live(db, task, n, token, renew=True)
            assert not tasks.finish(db, task, n, token+1, {})
            expire(db, task)
            assert not tasks.finish(db, task, n, token, {})
            tasks.recover(db)
    data = client.get("/api/v1/tasks/" + task).json()["data"]
    assert data["error_code"] == "LEASE_EXHAUSTED" and data["result"] is None


def consumer():
    return subprocess.Popen([sys.executable, "-m", "celery", "-A", "worker:queue", "worker",
                             "-Q", "quantai,quantai-io,quantai-ai,quantai-compute",
                             "--pool=solo", "--concurrency=1", "--without-gossip", "--without-mingle",
                             "--loglevel=WARNING"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def wait_for(task, status):
    for _ in range(240):
        with engine.connect() as db:
            if db.scalar(text("SELECT status FROM tasks WHERE id=:id"), dict(id=task)) == status:
                return
        time.sleep(.125)
    raise AssertionError("Task did not reach " + status)


@pytest.fixture
def isolated_dispatch():
    # dispatch intentionally selects globally. Keep earlier tests' outbox rows
    # locked so SKIP LOCKED selects only work created inside this test.
    # Rollback releases the locks without deleting or rescheduling other work.
    with engine.connect() as db:
        transaction = db.begin()
        try:
            db.execute(text("SELECT id FROM outbox FOR UPDATE")).all()
            yield
        finally:
            transaction.rollback()


def test_outbox_crash_recovery(client, isolated_dispatch):
    task = new_task(client)
    params = dict(id=task)
    def offline(*args):
        raise ConnectionError("broker unavailable")

    assert not worker.dispatch(offline)
    with engine.begin() as db:
        assert db.scalar(text("SELECT retry_count FROM outbox WHERE task_id=:id"), params) == 1
        db.execute(text("UPDATE outbox SET due_at=now() WHERE task_id=:id"), params)
    with engine.begin() as lock:
        lock.execute(text("LOCK TABLE audit_events IN ACCESS EXCLUSIVE MODE"))
        process = consumer()
        try:
            assert worker.dispatch()
            wait_for(task, "running")
        finally:
            process.kill()
            process.wait(timeout=10)
    with engine.begin() as db:
        token = db.scalar(text("SELECT fencing_token FROM task_attempts WHERE task_id=:id"), params)
        expire(db, task)
        tasks.recover(db)
        assert not tasks.finish(db, task, 1, token, {"logins": 999})
    process = consumer()
    try:
        worker.execute.delay(task, 1)
        assert worker.dispatch()
        worker.execute.delay(task, 2)
        wait_for(task, "succeeded")
    finally:
        process.kill()
        process.wait(timeout=10)
    with engine.begin() as db:
        assert not tasks.finish(db, task, 1, token, {})
        assert db.scalar(text("SELECT count(*) FROM task_results WHERE task_id=:id"), params) == 1
    data = client.get("/api/v1/tasks/" + task).json()["data"]
    assert data["result"] == dict(logins=1, accounts=1)
    assert [e["type"] for e in data["events"]] == ["queued","running","lost","queued","running","succeeded"]
    assert [e["seq"] for e in data["events"]] == list(range(1, 7))


def cancel(client, task):
    return client.post(f"/api/v1/tasks/{task}/cancel", json={"reason": "user_request"})


def test_cancel_queued_and_replay(client):
    task = new_task(client)
    url = f"/api/v1/tasks/{task}"
    assert cancel(client, task).json()["data"]["status"] == "cancelled"
    assert cancel(client, task).status_code == 409
    with engine.begin() as db:
        assert tasks.claim(db, task, 1, "late") is None
    response = client.get(url + "/events", headers={"Last-Event-ID": "1"})
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.startswith("id: 2\n")
    assert json.loads(response.text.split("data: ")[1])["type"] == "cancelled"
    assert client.get(url + "/events", headers={"Last-Event-ID": "2"}).text == ""
    assert client.get(url + "/events", headers={"Last-Event-ID": "-1"}).status_code == 422
    with engine.begin() as db:
        db.execute(text("DELETE FROM task_events WHERE task_id=:id AND seq=1"), dict(id=task))
    error = client.get(url + "/events").json()["error"]
    assert error["code"] == "EVENT_HISTORY_EXPIRED"
    assert client.get(error["details"]["snapshot"]).json()["data"]["last_event_id"] == 2
    assert client.get(url + "/events?after=2").text == ""
    resumed = client.get(url + "/events?after=0", headers={"Last-Event-ID": "1"})
    assert resumed.text.startswith("id: 2\n")
    sign_in(client)
    assert client.get(url + "/events").status_code == 404
    assert cancel(client, task).status_code == 404


def test_cancel_running_and_lost(client):
    for crash in (False, True):
        task = new_task(client)
        with engine.begin() as db:
            token = tasks.claim(db, task, 1, "test")
        assert cancel(client, task).status_code == 202
        assert cancel(client, task).json()["data"]["status"] == "cancel_requested"
        with engine.begin() as db:
            if crash:
                expire(db, task)
                tasks.recover(db)
            assert not tasks.finish(db, task, 1, token, dict(logins=1, accounts=1))
        data = client.get(f"/api/v1/tasks/{task}").json()["data"]
        assert data["status"] == "cancelled" and data["result"] is None
        assert [e["type"] for e in data["events"]] == ["queued","running","cancel_requested","cancelled"]


def test_batch_partial_and_terminal_protection(client):
    space, _ = sign_in(client)
    key = str(uuid4())
    def batch():
        return client.post("/api/v1/tasks/login-summary-batch", json={"workspace_id": space},
                           headers={"Idempotency-Key": key}).json()["data"]
    items = batch()["items"]
    assert {item["days"] for item in items} == {1,7,30}
    success, failed, cancelled = [i["task_id"] for i in items]
    with engine.begin() as db:
        for task, result in [(success, dict(logins=1, accounts=1)), (failed, None)]:
            token = tasks.claim(db, task, 1, "test")
            assert tasks.finish(db, task, 1, token, result)
            assert not tasks.finish(db, task, 1, token, result)
    assert cancel(client, success).json()["error"]["code"] == "TASK_TERMINAL"
    assert cancel(client, failed).status_code == 409
    assert cancel(client, cancelled).status_code == 200
    replay = batch()
    assert replay["batch_id"] == items[0]["batch_id"]
    assert replay["items"][0]["batch_counts"] == dict(total=3, succeeded=1, failed=1, cancelled=1)


def test_worker_stops_blocked_query(client, isolated_dispatch):
    task = new_task(client)
    with engine.begin() as lock:
        lock.execute(text("LOCK TABLE audit_events IN ACCESS EXCLUSIVE MODE"))
        process = consumer()
        try:
            assert worker.dispatch()
            wait_for(task, "running")
            # Bypass the HTTP audit INSERT because the test holds the audit table lock.
            with engine.begin() as db:
                row = db.execute(text("SELECT workspace_id,owner_id FROM tasks WHERE id=:id"), dict(id=task)).one()
                assert tasks.cancel(db, row.workspace_id, row.owner_id, task, "user_request") == "cancel_requested"
            wait_for(task, "cancelled")
        finally:
            process.kill()
            process.wait(timeout=10)


def test_cancel_commit_race(client):
    from threading import Barrier

    task = new_task(client)
    with engine.begin() as db:
        token = tasks.claim(db, task, 1, "race")
        row = db.execute(text("SELECT workspace_id,owner_id FROM tasks WHERE id=:id"), dict(id=task)).one()
    barrier = Barrier(2, timeout=10)

    def commit():
        with engine.begin() as db:
            barrier.wait()
            return tasks.finish(db, task, 1, token, dict(logins=1, accounts=1))

    with ThreadPoolExecutor(1) as pool:
        success = pool.submit(commit)
        with engine.begin() as db:
            barrier.wait()
            outcome = tasks.cancel(db, row.workspace_id, row.owner_id, task, "user_request")
    data = client.get(f"/api/v1/tasks/{task}").json()["data"]
    if outcome == "terminal":
        assert success.result() and data["status"] == "succeeded" and data["result"]
    else:
        assert outcome == "cancel_requested" and not success.result()
        assert data["status"] == "cancelled" and data["result"] is None
    assert sum(e["type"] in ("succeeded", "cancelled") for e in data["events"]) == 1


def test_manual_summary_retry(client):
    task = new_task(client)
    with engine.begin() as db:
        token = tasks.claim(db,task,1,'retry-test')
        tasks.finish(db,task,1,token)
    before = client.get('/api/v1/tasks/'+task).json()['data']
    assert before['can_retry']
    url = '/api/v1/tasks/'+task+'/retries'
    response = client.post(url,json=dict(expected_attempt=1))
    assert response.status_code == 202
    after = response.json()['data']
    assert after['attempt'] == 2 and after['status'] == 'queued'
    assert after['input_hash'] == before['input_hash']
    assert client.post(url,json=dict(expected_attempt=1)).status_code == 409
    with engine.begin() as db:
        assert not tasks.finish(db,task,1,token,dict(logins=0,accounts=0))
    worker.execute.run(task,2)
    result = client.get('/api/v1/tasks/'+task).json()['data']
    assert result['status'] == 'succeeded' and not result['can_retry']
    assert client.post(url,json=dict(expected_attempt=2)).status_code == 409
    assert client.post('/api/v1/tasks/'+str(uuid4())+'/retries',json=dict(expected_attempt=1)).status_code == 404


def test_renewing_extends_lease_during_outside_transaction_compute(client):
    task = new_task(client)
    with engine.begin() as db:
        token = tasks.claim(db, task, 1, "renew-test")
        claimed_until = db.scalar(text("SELECT lease_until FROM task_attempts WHERE task_id=:id AND attempt=1"),
                                  dict(id=task))
    with engine.connect() as compute:
        with worker.renewing(task, 1, token, compute.connection.driver_connection):
            time.sleep(2.5)  # heartbeat interval is 2s; the renewal must have moved the lease forward
            with engine.begin() as db:
                renewed_until = db.scalar(text("SELECT lease_until FROM task_attempts WHERE task_id=:id AND attempt=1"),
                                          dict(id=task))
                assert tasks.live(db, task, 1, token)
    assert renewed_until > claimed_until
    with engine.begin() as db:
        assert tasks.finish(db, task, 1, token, dict(logins=1, accounts=1))
    assert client.get("/api/v1/tasks/" + task).json()["data"]["status"] == "succeeded"


def test_task_list_filters(client):
    task = new_task(client)
    space = client.get('/api/v1/auth/me').json()['data']['workspace_id']
    with engine.begin() as db:
        owner = db.scalar(text('SELECT owner_id FROM tasks WHERE id=:id'),dict(id=task))
        sync, _ = tasks.submit(db,space,owner,uuid4(),None,source='fixture')
        token = tasks.claim(db,task,1,'filter-test')
        tasks.finish(db,task,1,token)
    def ids(query):
        response = client.get('/api/v1/tasks?'+query)
        assert response.status_code == 200
        return {row['task_id'] for row in response.json()['data']['items']}
    assert ids('status=failed') == {task}
    assert ids('operation=data_sync') == {str(sync)}
    assert ids('operation=login_summary&status=queued') == set()
    assert ids('operation=login_summary&status=failed') == {task}
    assert ids('') == {task,str(sync)}
    for query in ('status=unknown','operation=unknown','status='):
        assert client.get('/api/v1/tasks?'+query).status_code == 422


def test_task_history_cursor(client):
    first = new_task(client)
    with engine.begin() as db:
        row = db.execute(text('SELECT workspace_id,owner_id FROM tasks WHERE id=:id'),dict(id=first)).one()
        for _ in range(24):
            tasks.submit(db,row.workspace_id,row.owner_id,uuid4(),7)
        db.execute(text("UPDATE tasks SET created_at='2026-01-01T00:00:00Z' WHERE workspace_id=:space"),dict(space=row.workspace_id))
    page = client.get('/api/v1/tasks?status=queued').json()['data']
    assert len(page['items']) == 20 and page['next_cursor']
    from urllib.parse import urlencode
    second = client.get('/api/v1/tasks?'+urlencode(dict(status='queued',cursor=page['next_cursor']))).json()['data']
    assert len(second['items']) == 5 and second['next_cursor'] is None
    assert not {r['task_id'] for r in page['items']} & {r['task_id'] for r in second['items']}
    for cursor in ('bad', '', '2026-01-01|'+str(uuid4())):
        assert client.get('/api/v1/tasks?'+urlencode(dict(cursor=cursor))).status_code == 422


def test_manual_retry_guards(client):
    task = new_task(client)
    space = client.get('/api/v1/auth/me').json()['data']['workspace_id']
    with engine.begin() as db:
        owner = db.scalar(text('SELECT owner_id FROM tasks WHERE id=:id'),dict(id=task))
        for attempt in range(1,4):
            token = tasks.claim(db,task,attempt,'guard')
            tasks.finish(db,task,attempt,token)
            if attempt < 3:
                assert tasks.retry(db,space,owner,task,attempt) == 'queued'
        assert tasks.retry(db,space,owner,task,3) == 'TASK_RETRY_UNAVAILABLE'
        sync, _ = tasks.submit(db,space,owner,uuid4(),None,source='fixture')
        token = tasks.claim(db,sync,1,'guard')
        tasks.finish(db,sync,1,token)
        assert tasks.retry(db,space,owner,sync,1) == 'TASK_RETRY_UNAVAILABLE'
        assert tasks.retry(db,uuid4(),owner,task,3) == 'missing'
        assert tasks.retry(db,space,uuid4(),task,3) == 'missing'
    assert client.get('/api/v1/tasks/'+task).json()['data']['can_retry'] is False
    assert client.post('/api/v1/tasks/'+str(sync)+'/retries',json=dict(expected_attempt=1)).status_code == 409
