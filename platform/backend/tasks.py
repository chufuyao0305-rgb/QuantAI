"""PostgreSQL owns task state. Every transition locks the logical task first."""
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy import text


def event(db, task, attempt, status, payload=None):
    db.execute(text("""
        WITH next_event AS (
            UPDATE tasks SET event_seq=event_seq+1 WHERE id=:id RETURNING id,event_seq
        )
        INSERT INTO task_events(task_id,attempt,seq,type,payload)
        SELECT id,:n,event_seq,:status,CAST(:payload AS jsonb) FROM next_event
    """), dict(id=task, n=attempt, status=status, payload=json.dumps(payload or {})))


def enqueue(db, task, attempt):
    params = dict(id=task, n=attempt)
    db.execute(text("INSERT INTO task_attempts(task_id,attempt,status) VALUES (:id,:n,'queued')"), params)
    db.execute(text("INSERT INTO outbox(task_id,attempt) VALUES (:id,:n)"), params)
    event(db, task, attempt, "queued")


def submit(db, space, owner, key, days, source=None, input_version=None):
    operation = "data_sync" if source else "login_summary"
    fingerprint = sha256(f"{operation}:v1:{source or days}".encode()).hexdigest()
    if input_version:
        fingerprint = sha256(f"{fingerprint}:{input_version}".encode()).hexdigest()
    params = dict(space=space, owner=owner, key=key, days=days, fingerprint=fingerprint,
                  operation=operation, source=source)
    task = db.scalar(text("""
        INSERT INTO tasks(workspace_id,owner_id,operation,idempotency_key,days,input_hash,source_id)
        VALUES (:space,:owner,:operation,:key,:days,:fingerprint,:source)
        ON CONFLICT (workspace_id,owner_id,operation,idempotency_key) DO NOTHING RETURNING id
    """), params)
    if task:
        enqueue(db, task, 1)
        return task, True
    existing = db.scalar(text("""
        SELECT id FROM tasks WHERE workspace_id=:space AND owner_id=:owner AND operation=:operation
        AND idempotency_key=:key AND input_hash=:fingerprint
    """), params)
    return existing, False


def submit_batch(db, space, owner, key):
    params = dict(space=space, owner=owner, key=key)
    batch = db.scalar(text("""
        INSERT INTO task_batches(workspace_id,owner_id,idempotency_key) VALUES (:space,:owner,:key)
        ON CONFLICT DO NOTHING RETURNING id
    """), params)
    if batch is None:
        return db.scalar(text("""SELECT id FROM task_batches WHERE workspace_id=:space
                                 AND owner_id=:owner AND idempotency_key=:key"""), params), False
    for days in (1, 7, 30):
        task, _ = submit(db, space, owner, uuid4(), days)
        db.execute(text("UPDATE tasks SET batch_id=:batch,created_at=now() WHERE id=:task"),
                   dict(batch=batch, task=task))
    return batch, True


def read(db, space, owner, task=None, batch=None, status=None, operation=None, before=None, after_id=None, limit=20):
    rows = db.execute(text("""
        SELECT t.*,r.payload,r.sha256,b.totals FROM tasks t LEFT JOIN task_results r ON t.id=r.task_id
        LEFT JOIN LATERAL (
            SELECT jsonb_build_object('total',count(*),
                'succeeded',count(*) FILTER (WHERE status='succeeded'),
                'failed',count(*) FILTER (WHERE status='failed'),
                'cancelled',count(*) FILTER (WHERE status='cancelled')) AS totals
            FROM tasks WHERE batch_id=t.batch_id
        ) b ON t.batch_id IS NOT NULL
        WHERE t.workspace_id=:space AND t.owner_id=:owner AND (CAST(:id AS uuid) IS NULL OR t.id=:id)
        AND (t.operation <> 'train' OR EXISTS (
            SELECT 1 FROM quant_pit_trainings tr WHERE tr.task_id=t.id AND tr.workspace_id=t.workspace_id))
        AND (t.operation <> 'predict_backtest' OR EXISTS (
            SELECT 1 FROM prediction_backtests pb JOIN quant_pit_predictions p ON p.id=pb.prediction_id
            WHERE pb.task_id=t.id AND p.workspace_id=t.workspace_id AND (r.task_id IS NULL OR r.payload->>'synthetic'='false')))
        AND (CAST(:batch AS uuid) IS NULL OR t.batch_id=:batch)
        AND (CAST(:status AS text) IS NULL OR t.status=:status)
        AND (CAST(:operation AS text) IS NULL OR t.operation=:operation)
        AND (CAST(:before AS timestamptz) IS NULL OR t.created_at<:before
             OR (t.created_at=:before AND t.id>CAST(:after_id AS uuid)))
        ORDER BY t.created_at DESC,t.id LIMIT :limit
    """), dict(space=space, owner=owner, id=task, batch=batch, status=status, operation=operation, before=before, after_id=after_id, limit=limit))
    return [dict(task_id=str(r.id), run_id=str(r.run_id), workspace_id=str(space),
                 operation=r.operation, source_id=r.source_id, days=r.days, input_hash=r.input_hash, status=r.status,
                 batch_id=str(r.batch_id) if r.batch_id else None, batch_counts=r.totals,
                 last_event_id=r.event_seq, can_cancel=r.status in ("queued", "running"), can_retry=r.status == "failed" and r.operation == 'login_summary' and r.attempt < 3,
                 created_at=r.created_at.isoformat(), attempt=r.attempt, error_code=r.error_code,
                 result=r.payload, sha256=r.sha256, links=dict(task=f"/api/v1/tasks/{r.id}")) for r in rows]


def claim(db, task, attempt, worker):
    params = dict(id=task, n=attempt, worker=worker)
    if not db.scalar(text("""
        UPDATE tasks SET status='running' WHERE id=:id AND attempt=:n AND status='queued' RETURNING id
    """), params):
        return None
    token = db.scalar(text("""
        UPDATE task_attempts SET status='running',worker_id=:worker,heartbeat_at=clock_timestamp(),
        lease_until=clock_timestamp()+interval '30 seconds' WHERE task_id=:id AND attempt=:n
        RETURNING fencing_token
    """), params)
    event(db, task, attempt, "running")
    return token


def live(db, task, attempt, token, renew=False):
    params = dict(id=task, n=attempt, token=token)
    if not db.scalar(text("""
        SELECT id FROM tasks WHERE id=:id AND attempt=:n AND status='running' FOR UPDATE
    """), params):
        return False
    statement = ("UPDATE task_attempts SET heartbeat_at=clock_timestamp(), "
                 "lease_until=clock_timestamp()+interval '30 seconds'" if renew else "SELECT 1 FROM task_attempts")
    condition = """ WHERE task_id=:id AND attempt=:n AND fencing_token=:token
                    AND status='running' AND lease_until>clock_timestamp()"""
    return bool(db.scalar(text(statement + condition + (" RETURNING 1" if renew else "")), params))


def mark_cancelled(db, task, attempt):
    import analyses
    analyses.settle(db,task,False)
    params = dict(id=task, n=attempt)
    db.execute(text("UPDATE task_attempts SET status='cancelled' WHERE task_id=:id AND attempt=:n"), params)
    db.execute(text("UPDATE tasks SET status='cancelled',ended_at=clock_timestamp() WHERE id=:id"), params)
    event(db, task, attempt, "cancelled")


def cancel(db, space, owner, task, reason):
    params = dict(id=task, space=space, owner=owner, reason=reason)
    row = db.execute(text("""SELECT status,attempt FROM tasks WHERE id=:id AND workspace_id=:space
                             AND owner_id=:owner FOR UPDATE"""), params).first()
    if not row:
        return "missing"
    if row.status not in ("queued", "running"):
        return "pending" if row.status == "cancel_requested" else "terminal"
    db.execute(text("UPDATE tasks SET cancel_reason=:reason WHERE id=:id"), params)
    if row.status == "queued":
        mark_cancelled(db, task, row.attempt)
        return "cancelled"
    db.execute(text("UPDATE tasks SET status='cancel_requested' WHERE id=:id"), params)
    event(db, task, row.attempt, "cancel_requested")
    return "cancel_requested"


def finish(db, task, attempt, token, result=None, *, publish=None, error="SUMMARY_FAILED", diagnostic=None):
    # Hold the same row lock as cancel through the final result transaction.
    state = db.scalar(text("""
        SELECT t.status FROM tasks t JOIN task_attempts a ON a.task_id=t.id AND a.attempt=t.attempt
        WHERE t.id=:id AND t.attempt=:n AND a.fencing_token=:token AND a.lease_until>clock_timestamp()
        FOR UPDATE OF t
    """), dict(id=task, n=attempt, token=token))
    if state == "cancel_requested":
        mark_cancelled(db, task, attempt)
        return False
    if not live(db, task, attempt, token):
        return False
    if publish:
        result = publish()
        if not live(db, task, attempt, token):
            raise TimeoutError("Lease expired while publishing")
    params = dict(id=task, n=attempt, status="failed" if result is None else "succeeded",
                  error=error if result is None else None)
    if result is not None:
        payload = json.dumps(result, sort_keys=True, separators=(",", ":"))
        db.execute(text("""
            INSERT INTO task_results(task_id,attempt,payload,sha256) VALUES (:id,:n,CAST(:payload AS jsonb),:hash)
        """), dict(**params, payload=payload, hash=sha256(payload.encode()).hexdigest()))
    db.execute(text("UPDATE task_attempts SET status=:status WHERE task_id=:id AND attempt=:n"), params)
    db.execute(text("UPDATE tasks SET status=:status,error_code=:error,ended_at=clock_timestamp() WHERE id=:id"), params)
    db.execute(text("""INSERT INTO sync_quality(task_id,attempt,outcome,code,snapshot_id,rule_version,diagnostic)
        SELECT id,:n,:status,:error,CAST(:snapshot AS uuid),'local-bars-v3',CAST(:diagnostic AS jsonb) FROM tasks
        WHERE id=:id AND source_id IS NOT NULL"""),
        dict(**params, snapshot=result.get("snapshot_id") if result else None, diagnostic=json.dumps(diagnostic) if diagnostic else None))
    import analyses
    analyses.settle(db,task,result is not None)
    event(db, task, attempt, params["status"])
    return True


def recover(db):
    expired = db.execute(text("""
        SELECT t.id,t.attempt,t.status FROM tasks t JOIN task_attempts a ON a.task_id=t.id AND a.attempt=t.attempt
        WHERE t.status IN ('running','cancel_requested') AND a.lease_until<=clock_timestamp()
        ORDER BY a.lease_until LIMIT 50 FOR UPDATE OF t SKIP LOCKED
    """)).all()
    for task, n, status in expired:
        if status == "cancel_requested":
            mark_cancelled(db, task, n)
            continue
        params = dict(id=task, n=n)
        # Recheck after locking, since a heartbeat may have raced the scan.
        if not db.scalar(text("""
            UPDATE task_attempts SET status='lost' WHERE task_id=:id AND attempt=:n
            AND status='running' AND lease_until<=clock_timestamp() RETURNING 1
        """), params):
            continue
        event(db, task, n, "lost")
        if n >= 3:
            import analyses
            analyses.settle(db,task,False)
            db.execute(text("""UPDATE tasks SET status='failed',error_code='LEASE_EXHAUSTED',
                               ended_at=clock_timestamp() WHERE id=:id"""), params)
            event(db, task, n, "failed")
        else:
            db.execute(text("UPDATE tasks SET attempt=attempt+1,status='queued' WHERE id=:id"), params)
            enqueue(db, task, n+1)


def retry(db, space, owner, task, expected_attempt):
    params = dict(id=task, space=space, owner=owner)
    row = db.execute(text('SELECT status,attempt,source_id,operation FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:owner FOR UPDATE'), params).first()
    if row is None:
        return 'missing'
    # Online and sample sync retain their existing no-manual-retry boundary.
    if row.operation != 'login_summary' or row.source_id is not None or row.status != 'failed' or row.attempt != expected_attempt or row.attempt >= 3:
        return 'TASK_RETRY_UNAVAILABLE'
    db.execute(text("UPDATE tasks SET attempt=attempt+1,status='queued',error_code=NULL,ended_at=NULL WHERE id=:id"),params)
    enqueue(db, task, row.attempt+1)
    return 'queued'
