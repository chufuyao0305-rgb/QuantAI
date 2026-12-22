"""tasks routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.post("/api/v1/tasks/login-summary")
def submit_summary(req: Request, body: Summary, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        if space != body.workspace_id:
            return reply(req, status=404, code="missing")
        task, created = tasks.submit(db, space, user, idempotency_key, body.days)
        if task is None:
            return reply(req, status=409, code="IDEMPOTENCY_CONFLICT")
        if created:
            audit(db, req, "login_summary", user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, "summary", task_handler=submit)

@router.get("/api/v1/task-schedules")
def list_task_schedules(req: Request):
    import task_schedules
    return authenticated(req, "schedule_read", task_handler=lambda db, space, user: reply(
        req, {"items": task_schedules.list_for_owner(db, space, user)}), permission="audit.summary")

@router.put("/api/v1/task-schedules/by-kind/{kind}")
def set_task_schedule_kind(req: Request, kind: str, body: ScheduleKindState):
    import task_schedules
    if kind not in task_schedules.KINDS:
        return reply(req, status=422, code="SCHEDULE_KIND_INVALID")

    def save(db, space, user):
        needed = task_schedules.permission_for(kind)
        role = db.scalar(text(
            "SELECT role FROM memberships WHERE workspace_id=:space AND user_id=:user AND active"),
            dict(space=space, user=user))
        allowed = set(db.scalars(text("SELECT permission FROM role_permissions WHERE role=:role"),
                                  dict(role=role)))
        if needed not in allowed:
            return reply(req, status=403, code="forbidden")
        try:
            task_schedules.set_kind(db, space, user, kind, body.enabled, body.utc_minute, body.iso_weekday,
                                    body.params, body.days)
        except ValueError as error:
            return reply(req, status=422, code=str(error))
        audit(db, req, "schedule_update", user, space)
        return reply(req, {"items": task_schedules.list_for_owner(db, space, user)})
    return authenticated(req, "schedule_kind_update", task_handler=save, permission="audit.summary")

@router.put("/api/v1/task-schedules/{days}")
def set_task_schedule(req: Request, days: int, body: ScheduleState):
    import task_schedules

    if days not in (0, 1, 7, 30):
        return reply(req, status=422, code="invalid")

    def save(db, space, user):
        try:
            task_schedules.set_enabled(db, space, user, days, body.enabled, body.utc_minute, body.iso_weekday)
        except ValueError as error:
            return reply(req, status=422, code=str(error))
        audit(db, req, "schedule_update", user, space)
        return reply(req, {"items": task_schedules.list_for_owner(db, space, user)})
    return authenticated(req, "schedule_update", task_handler=save, permission="audit.summary")

@router.get("/api/v1/tasks")
def list_tasks(req: Request,
               status: Literal['queued', 'running', 'cancel_requested', 'succeeded', 'failed', 'cancelled'] | None = None,
               operation: Literal['login_summary','data_sync','pit_prepare','analysis','backtest','screen','train','predict_backtest','joint_screen','joint_evaluate','paper_step','news_import','alert_evaluate','notification_deliver','lake_research'] | None = None,
               cursor: str | None = Query(None, max_length=200)):
    before, after_id = None, None
    if cursor is not None:
        try:
            stamp, identifier = cursor.split('|')
            before, after_id = datetime.fromisoformat(stamp), UUID(identifier)
            if before.utcoffset() is None:
                raise ValueError()
        except ValueError:
            return reply(req, status=422, code='invalid')
    def listing(db, space, user):
        rows = tasks.read(db, space, user, status=status, operation=operation,
                          before=before, after_id=after_id, limit=21)
        more = len(rows) > 20
        rows = rows[:20]
        next_cursor = f"{rows[-1]['created_at']}|{rows[-1]['task_id']}" if more else None
        return reply(req, dict(workspace_id=str(space), items=rows, next_cursor=next_cursor))
    return authenticated(req, "tasks", task_handler=listing)

@router.get("/api/v1/tasks/{task_id}")
def get_task(req: Request, task_id: UUID):
    def detail(db, space, user):
        rows = tasks.read(db, space, user, task_id)
        if not rows:
            return reply(req, status=404, code="missing")
        events = db.execute(text("SELECT seq,attempt,type,payload,created_at FROM task_events WHERE task_id=:id AND seq<=:seq ORDER BY seq"),
                            dict(id=task_id, seq=rows[0]["last_event_id"]))
        return reply(req, dict(**rows[0], events=[dict(row._mapping, created_at=row.created_at.isoformat()) for row in events]))
    return authenticated(req, "task", task_handler=detail)

@router.post("/api/v1/tasks/login-summary-batch")
def submit_batch(req: Request, body: Batch, idempotency_key: UUID = Header()):
    def create(db, space, user):
        if space != body.workspace_id:
            return reply(req, status=404, code="missing")
        batch, created = tasks.submit_batch(db, space, user, idempotency_key)
        if created:
            audit(db, req, "login_summary_batch", user, space)
        return reply(req, dict(batch_id=str(batch), items=tasks.read(db, space, user, batch=batch)),
                     202 if created else 200)
    return authenticated(req, "batch", task_handler=create)

@router.post("/api/v1/tasks/{task_id}/retries")
def retry_task(req: Request, task_id: UUID, body: RetryTask):
    def retry(db, space, user):
        outcome = tasks.retry(db, space, user, task_id, body.expected_attempt)
        if outcome != 'queued':
            return reply(req, status=404 if outcome == 'missing' else 409, code=outcome)
        audit(db, req, 'task_retry', user, space)
        return reply(req, tasks.read(db, space, user, task_id)[0], 202)
    return authenticated(req, 'summary', task_handler=retry)

@router.post("/api/v1/tasks/{task_id}/cancel")
def cancel_task(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
        operation=db.scalar(text('SELECT operation FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user'),dict(id=task_id,space=space,user=user))
        if operation=='joint_screen':
            try: outcome=joint_screens.cancel(db,space,user,task_id,body.reason)
            except ValueError as error: return joint_error(req,error)
        else:
            if operation=='joint_evaluate': joint_screens.lock_parent(db,task_id)
            outcome = tasks.cancel(db, space, user, task_id, body.reason)
        if outcome == "missing":
            return reply(req, status=404, code="missing")
        if outcome == "terminal":
            return reply(req, status=409, code="TASK_TERMINAL")
        if outcome != "pending":
            audit(db, req, "task_cancel", user, space)
        return reply(req, tasks.read(db, space, user, task_id)[0], 200 if outcome == "cancelled" else 202)
    return authenticated(req, "cancel", task_handler=cancel)

@router.get("/api/v1/tasks/{task_id}/events")
def stream_events(req: Request, task_id: UUID, after: int = Query(default=0, ge=0, le=2147483647),
                  last_event_id: int | None = Header(default=None, ge=0, le=2147483647)):
    cursor = after if last_event_id is None else last_event_id

    def fetch(db, space, user):
        state = db.execute(text("""SELECT status,event_seq FROM tasks
            WHERE id=:id AND workspace_id=:space AND owner_id=:user"""),
            dict(id=task_id, space=space, user=user)).first()
        if not state:
            return reply(req, status=404, code="missing")
        rows = db.execute(text("""SELECT seq,attempt,type,payload,created_at FROM task_events
            WHERE task_id=:id AND seq>:cursor AND seq<=:end ORDER BY seq"""),
            dict(id=task_id, cursor=cursor, end=state.event_seq)).all()
        if len(rows) != state.event_seq - cursor:
            return reply(req, status=409, code="EVENT_HISTORY_EXPIRED",
                         details={"snapshot": f"/api/v1/tasks/{task_id}"})
        return rows, state.status in {"succeeded", "failed", "cancelled"}

    def read_events():
        return authenticated(req, "events", task_handler=fetch)

    initial = read_events()
    if isinstance(initial, JSONResponse):
        return initial

    async def generate():
        nonlocal cursor
        page = initial
        idle = 0
        while not await req.is_disconnected():
            if isinstance(page, JSONResponse):
                yield "event: reset\ndata: {}\n\n"
                return
            rows, done = page
            for row in rows:
                cursor = row.seq
                data = dict(schema_version=1, task_id=str(task_id), seq=cursor, attempt=row.attempt,
                            type=row.type, payload=row.payload, occurred_at=row.created_at.isoformat())
                yield f"id: {cursor}\ndata: {json.dumps(data)}\n\n"
            if done:
                return
            if not rows and idle % 10 == 0:
                yield ": keep-alive\n\n"
            idle += 1
            await asyncio.sleep(1)
            page = await run_in_threadpool(read_events)

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

@router.post("/api/v1/data-syncs")
def sync(req: Request, body: DataSync, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        if body.workspace_id != space or (body.source_id == "zhitu" and not sample_access(space)):
            return reply(req, status=404, code="missing")
        enabled = db.scalar(text("SELECT enabled FROM source_settings WHERE workspace_id=:space AND source_id=:source"),dict(space=space,source=body.source_id))
        if enabled is False:
            return reply(req,status=409,code="SOURCE_DISABLED")
        if body.source_id != 'fixture' and body.fixture_version != 'fixture-v1':
            return reply(req,status=422,code='SOURCE_INVALID')
        task, created = tasks.submit(db, space, user, idempotency_key, None, body.source_id,
                                     input_version='fixture-v2' if body.fixture_version=='fixture-v2' else None)
        if created and body.fixture_version=='fixture-v2':
            db.execute(text("INSERT INTO fixture_inputs VALUES (:task,'fixture-v2')"),dict(task=task))
        if task and not created and db.scalar(text("SELECT EXISTS(SELECT 1 FROM online_syncs WHERE task_id=:task)"),dict(task=task)):
            return reply(req,status=409,code="IDEMPOTENCY_CONFLICT")
        if not task:
            return reply(req, status=409, code="IDEMPOTENCY_CONFLICT")
        if created:
            audit(db, req, "data_sync", user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, "sync", task_handler=submit, permission="snapshots.manage")

@router.post('/api/v1/data-syncs/online')
def online_sync(req: Request, body: OnlineSync, idempotency_key: UUID = Header()):
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    today=datetime.now(ZoneInfo('Asia/Shanghai')).date()
    if body.end_date >= today:
        return reply(req,status=422,code='invalid')
    start = body.start_date
    if body.provider_code is None:
        if body.end_date < today - timedelta(days=14):
            return reply(req,status=422,code='invalid')
        start = start or body.end_date - timedelta(days=13)
    max_days = 13 if body.provider_code is None else snapshots.MAX_HISTORY_DAYS - 1
    if start is None or not start <= body.end_date or (body.end_date - start).days > max_days:
        return reply(req,status=422,code='invalid')
    def submit(db,space,user):
        if not sample_access(space): return reply(req,status=404,code='missing')
        if db.scalar(text("SELECT enabled FROM source_settings WHERE workspace_id=:space AND source_id='zhitu'"),dict(space=space)) is False:
            return reply(req,status=409,code='SOURCE_DISABLED')
        task,created=tasks.submit(db,space,user,idempotency_key,None,'zhitu')
        if not created:
            existing = db.execute(text("SELECT start_date,end_date,provider_code FROM online_syncs WHERE task_id=:task"),
                                  dict(task=task)).first()
            if existing is None or tuple(existing) != (start, body.end_date, body.provider_code):
                return reply(req,status=409,code='IDEMPOTENCY_CONFLICT')
            return reply(req,dict(task_id=str(task)),status=202)
        db.execute(text("INSERT INTO online_syncs(task_id,start_date,end_date,provider_code) VALUES (:task,:start,:end,:code)"),
                   dict(task=task,start=start,end=body.end_date,code=body.provider_code))
        audit(db,req,'online_sync',user,space)
        return reply(req,dict(task_id=str(task)),status=202)
    return authenticated(req,'sync',task_handler=submit,permission='snapshots.manage')
