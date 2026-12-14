from concurrent.futures import ThreadPoolExecutor
import os
import json
import subprocess
import sys
import time
from uuid import uuid4

from sqlalchemy import text

import tasks
import worker
from test_identity import client, sign_in, engine


def post(client, space, key, days=7):
    return client.post("/api/v1/tasks/login-summary", json=dict(workspace_id=space, days=days),
                       headers={"Idempotency-Key": key})


def new_task(client):
    space, _ = sign_in(client)
    return post(client, space, str(uuid4())).json()["data"]["task_id"]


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
                             "--pool=solo", "--concurrency=1", "--without-gossip", "--without-mingle",
                             "--loglevel=WARNING"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def wait_for(task, status):
    for _ in range(240):
        with engine.connect() as db:
            if db.scalar(text("SELECT status FROM tasks WHERE id=:id"), dict(id=task)) == status:
                return
        time.sleep(.125)
    raise AssertionError("Task did not reach " + status)


def test_outbox_crash_recovery(client):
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


def test_worker_stops_blocked_query(client):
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
