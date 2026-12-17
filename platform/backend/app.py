import hashlib
import asyncio
import json
import os
import secrets
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
import tasks
import snapshots
import pit_data
import market_reference
import bars
import watchlists
import model_configs
import analysis_prechecks
import workflow_versions
import research_budgets
import strategies
import screens
import datasets
import trainings
import strategy_versions
import versioned_runs
import backtest_comparisons
import joint_screens
import paper
import portfolios
import news_alerts
from datetime import date, datetime
from fastapi import Response
from typing import Literal

import operations
operations.validate_config()

app = FastAPI()
engine = create_engine(os.environ["QUANTAI_DATABASE_URL"], pool_pre_ping=True)
origin = os.environ["QUANTAI_ORIGIN"]
hasher = PasswordHasher()
dummy = hasher.hash(secrets.token_hex(32))
SESSION = "__Host-qa"
CSRF = "__Host-qa-csrf"


class Login(BaseModel):
    login: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class Switch(BaseModel):
    workspace_id: UUID


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def reply(req, data=None, status=200, code=None, details=None):
    body = {"meta": {"request_id": str(req.state.rid), "schema_version": 1}}
    if code:
        body["error"] = dict(code=code, message_key="identity." + code, params={}, details=details or {},
                             retryable=status in (429, 503))
    else:
        body["data"] = data
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


@app.exception_handler(RequestValidationError)
async def invalid(req, _):
    return reply(req, status=422, code="invalid")


@app.exception_handler(OperationalError)
async def unavailable(req, _):
    return reply(req, status=503, code="unavailable")


@app.middleware("http")
async def validate_request(req: Request, call_next):
    req.state.rid = uuid4()
    if req.method not in ("GET", "HEAD", "OPTIONS"):
        token = req.headers.get("X-CSRF-Token", "")
        cookie = req.cookies.get(CSRF, "")
        if (req.headers.get("origin") != origin or not token or
                not secrets.compare_digest(token.encode(), cookie.encode())):
            return reply(req, status=403, code="forbidden")
    return await call_next(req)


def set_cookie(response, name, value):
    response.set_cookie(name, value, secure=True, httponly=True, samesite="strict", max_age=28800)


@app.get("/api/v1/auth/csrf")
def csrf(req: Request):
    token = req.cookies.get(CSRF) or secrets.token_urlsafe(32)
    response = reply(req, {"csrf": token})
    set_cookie(response, CSRF, token)
    return response


def audit(db, req, action, user=None, space=None):
    db.execute(text("INSERT INTO audit_events(actor_id,workspace_id,action,request_id) "
                    "VALUES (:user,:space,:action,:rid)"),
               dict(user=user, space=space, action=action, rid=req.state.rid))


def spaces(db, user):
    return db.execute(text("""
        SELECT w.id,w.name,m.role FROM memberships m JOIN workspaces w ON w.id=m.workspace_id
        WHERE m.user_id=:user AND w.active AND m.active ORDER BY w.name,w.id
    """), dict(user=user)).mappings().all()


def context(db, user, login, available, active):
    permissions = db.scalars(text("SELECT permission FROM role_permissions WHERE role=:role ORDER BY permission"),
                             dict(role=active["role"])).all()
    return dict(user=dict(id=str(user), login=login), workspace_id=str(active["id"]),
                workspaces=[dict(id=str(w["id"]), name=w["name"], role=w["role"]) for w in available],
                permissions=permissions)


@app.post("/api/v1/auth/login")
def login(req: Request, body: Login):
    with engine.begin() as db:
        # Atomic, fixed windows shared by all API processes.
        for key, limit in (("ip:" + req.client.host, 40), ("login:" + body.login, 5)):
            attempts = db.scalar(text("""
                INSERT INTO login_limits VALUES (:key, now(), 1)
                ON CONFLICT (bucket) DO UPDATE SET
                  started_at=CASE WHEN login_limits.started_at < now()-interval '1 minute'
                                  THEN now() ELSE login_limits.started_at END,
                  attempts=CASE WHEN login_limits.started_at < now()-interval '1 minute'
                                THEN 1 ELSE login_limits.attempts+1 END
                RETURNING attempts
            """), dict(key=digest(key)))
            if attempts > limit:
                return reply(req, status=429, code="limited")
        account = db.execute(text("SELECT id,password_hash FROM users WHERE login=:login AND active"),
                             dict(login=body.login)).first()
        try:
            hasher.verify(account.password_hash if account else dummy, body.password)
        except VerifyMismatchError:
            account = None
        available = spaces(db, account.id) if account else []
        if not available:
            audit(db, req, "login_denied")
            return reply(req, status=401, code="denied")
        active = available[0]
        token = secrets.token_urlsafe(32)
        db.execute(text("UPDATE sessions SET revoked_at=now() WHERE token_digest=:old AND revoked_at IS NULL"),
                   dict(old=digest(req.cookies.get(SESSION, ""))))
        db.execute(text("""INSERT INTO sessions(token_digest,csrf_digest,user_id,workspace_id)
                           VALUES (:token,:csrf,:user,:space)"""),
                   dict(token=digest(token), csrf=digest(req.cookies[CSRF]), user=account.id, space=active["id"]))
        audit(db, req, "login", account.id, active["id"])
        response = reply(req, context(db, account.id, body.login, available, active))
        set_cookie(response, SESSION, token)
        set_cookie(response, CSRF, req.cookies[CSRF])
        return response


def authenticated(req, action, target=None, task_handler=None, permission="audit.summary"):
    with engine.begin() as db:
        if action == "logout_all":
            # Serialize all-session revocations before taking individual session locks.
            owner = db.scalar(text("SELECT user_id FROM sessions WHERE token_digest=:token"),
                              dict(token=digest(req.cookies.get(SESSION, ""))))
            if owner:
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:owner,0))"), dict(owner=str(owner)))
        if action in ("member_role", "member_add", "member_remove", "source_config", "sync"):
            db.execute(text("SELECT w.id FROM workspaces w JOIN sessions s ON s.workspace_id=w.id WHERE s.token_digest=:token FOR UPDATE OF w"), dict(token=digest(req.cookies.get(SESSION, ""))))
        session = db.execute(text("""
            SELECT s.*,u.login FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE token_digest=:token AND revoked_at IS NULL AND expires_at>now() AND u.active
            FOR UPDATE OF s
        """), dict(token=digest(req.cookies.get(SESSION, "")))).first()
        if not session:
            return reply(req, status=401, code="expired")
        if req.method not in ("GET", "HEAD", "OPTIONS") and not secrets.compare_digest(session.csrf_digest, digest(req.cookies[CSRF])):
            return reply(req, status=403, code="forbidden")
        user = session.user_id
        if action in ("logout", "logout_all"):
            if action == "logout_all":
                db.execute(text("UPDATE sessions SET revoked_at=now() WHERE user_id=:user AND revoked_at IS NULL"), dict(user=user))
            else:
                db.execute(text("UPDATE sessions SET revoked_at=now() WHERE id=:id"), dict(id=session.id))
            audit(db, req, action, user, session.workspace_id)
            response = reply(req, {"revoked": True})
            for name in (SESSION, CSRF):
                response.delete_cookie(name, secure=True, httponly=True, samesite="strict")
            return response

        available = spaces(db, user)
        by_id = {w["id"]: w for w in available}
        if session.workspace_id not in by_id:
            return reply(req, status=401, code="expired")
        space = target or session.workspace_id
        if space not in by_id:
            audit(db, req, "switch_denied", user, session.workspace_id)
            return reply(req, status=404, code="missing")
        if action == "switch":
            db.execute(text("UPDATE sessions SET workspace_id=:space WHERE id=:id"),
                       dict(space=space, id=session.id))
            audit(db, req, action, user, space)
        data = context(db, user, session.login, available, by_id[space])
        if task_handler:
            if permission not in data["permissions"]:
                return reply(req, status=403, code="forbidden")
            return task_handler(db, space, user)
        if action == "members":
            if "members.read" not in data["permissions"]:
                return reply(req, status=403, code="forbidden")
            rows = db.execute(text("""SELECT u.id,u.login,m.role FROM memberships m JOIN users u ON u.id=m.user_id
                                      WHERE m.workspace_id=:space AND m.active AND u.active ORDER BY u.login LIMIT 50"""),
                              dict(space=space))
            return reply(req, dict(workspace_id=str(space), items=[
                dict(id=str(row.id), login=row.login, role=row.role) for row in rows]))
        return reply(req, data)


@app.get("/api/v1/auth/me")
def me(req: Request):
    return authenticated(req, "me")


@app.post("/api/v1/auth/workspace")
def switch(req: Request, body: Switch):
    return authenticated(req, "switch", body.workspace_id)


@app.post("/api/v1/auth/logout")
def logout(req: Request):
    return authenticated(req, "logout")


@app.get("/api/v1/members")
def members(req: Request):
    return authenticated(req, "members")


class Summary(BaseModel, extra="forbid"):
    workspace_id: UUID
    days: Literal[1, 7, 30]


@app.post("/api/v1/tasks/login-summary")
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


class ScheduleState(BaseModel, extra="forbid"):
    enabled: bool
    utc_minute: int | None = Field(default=None, ge=0, le=1439)
    iso_weekday: int | None = Field(default=None, ge=0, le=7)


class ScheduleKindState(BaseModel, extra="forbid"):
    enabled: bool
    utc_minute: int | None = Field(default=None, ge=0, le=1439)
    iso_weekday: int | None = Field(default=None, ge=0, le=7)
    days: int | None = Field(default=None, ge=0, le=30)
    params: dict = Field(default_factory=dict)


@app.get("/api/v1/task-schedules")
def list_task_schedules(req: Request):
    import task_schedules
    return authenticated(req, "schedule_read", task_handler=lambda db, space, user: reply(
        req, {"items": task_schedules.list_for_owner(db, space, user)}), permission="audit.summary")


@app.put("/api/v1/task-schedules/by-kind/{kind}")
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


@app.put("/api/v1/task-schedules/{days}")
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


@app.get("/api/v1/tasks")
def list_tasks(req: Request,
               status: Literal['queued', 'running', 'cancel_requested', 'succeeded', 'failed', 'cancelled'] | None = None,
               operation: Literal['login_summary','data_sync','pit_prepare','analysis','backtest','screen','train','predict_backtest','joint_screen','joint_evaluate','paper_step','news_import','alert_evaluate','notification_deliver'] | None = None,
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


@app.get("/api/v1/tasks/{task_id}")
def get_task(req: Request, task_id: UUID):
    def detail(db, space, user):
        rows = tasks.read(db, space, user, task_id)
        if not rows:
            return reply(req, status=404, code="missing")
        events = db.execute(text("SELECT seq,attempt,type,payload,created_at FROM task_events WHERE task_id=:id AND seq<=:seq ORDER BY seq"),
                            dict(id=task_id, seq=rows[0]["last_event_id"]))
        return reply(req, dict(**rows[0], events=[dict(row._mapping, created_at=row.created_at.isoformat()) for row in events]))
    return authenticated(req, "task", task_handler=detail)


class Batch(BaseModel, extra="forbid"):
    workspace_id: UUID


@app.post("/api/v1/tasks/login-summary-batch")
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


class RetryTask(BaseModel, extra="forbid"):
    expected_attempt: int = Field(ge=1, le=3, strict=True)


@app.post("/api/v1/tasks/{task_id}/retries")
def retry_task(req: Request, task_id: UUID, body: RetryTask):
    def retry(db, space, user):
        outcome = tasks.retry(db, space, user, task_id, body.expected_attempt)
        if outcome != 'queued':
            return reply(req, status=404 if outcome == 'missing' else 409, code=outcome)
        audit(db, req, 'task_retry', user, space)
        return reply(req, tasks.read(db, space, user, task_id)[0], 202)
    return authenticated(req, 'summary', task_handler=retry)

class Cancel(BaseModel, extra="forbid"):
    reason: Literal["user_request", "duplicate"]


@app.post("/api/v1/tasks/{task_id}/cancel")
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


@app.get("/api/v1/tasks/{task_id}/events")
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


class DataSync(BaseModel, extra="forbid"):
    workspace_id: UUID
    source_id: Literal["fixture", "zhitu"]
    fixture_version: Literal["fixture-v1", "fixture-v2"] = "fixture-v1"


def sample_access(space):
    return str(space) == os.environ.get("QUANTAI_ZHITU_WORKSPACE")


@app.post("/api/v1/data-syncs")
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


def access_snapshots(req, snapshot=None, artifact=None):
    def lookup(db, space, user):
        query = snapshots.QUERY
        params = dict(space=space, authorized=sample_access(space))
        query += " AND (s.source_id='fixture' OR :authorized)"
        if snapshot or artifact:
            query += " AND s.id=:id" if snapshot else " AND s.artifact_id=:id"
            params["id"] = snapshot or artifact
        rows = db.execute(text(query + " ORDER BY s.created_at DESC LIMIT 50"), params)
        items = []
        for row in rows:
            try:
                manifest, content = snapshots.verified(row)
            except (OSError, ValueError, KeyError):
                if snapshot or artifact:
                    return reply(req, status=409, code="ARTIFACT_INVALID")
                manifest = None
            if artifact:
                audit(db, req, "sample_download", user, space)
                return Response(content, media_type="application/octet-stream", headers={
                    "Content-Disposition": f'attachment; filename="{artifact}.parquet"', "Cache-Control": "no-store"})
            items.append(dict(id=str(row.id), version=row.version, source_id=row.source_id,
                              instrument_id=str(row.instrument_id) if row.instrument_id else None,
                              alias_id=str(row.alias_id) if row.alias_id else None,
                              calendar_version_id=str(row.calendar_version_id) if row.calendar_version_id else None,
                              artifact_id=str(row.artifact_id), task_id=str(row.task_id),
                              current=bool(row.current and manifest), manifest=manifest,
                              created_at=row.created_at.isoformat()))
        if snapshot or artifact:
            return reply(req, items[0]) if items else reply(req, status=404, code="missing")
        return reply(req, dict(workspace_id=str(space), zhitu=params["authorized"], items=items))
    return authenticated(req, "snapshots", task_handler=lookup, permission="snapshots.manage")


@app.get("/api/v1/snapshots")
def list_snapshots(req: Request):
    return access_snapshots(req)


@app.get("/api/v1/snapshots/{snapshot_id}")
def snapshot_detail(req: Request, snapshot_id: UUID):
    return access_snapshots(req, snapshot=snapshot_id)


@app.get("/api/v1/artifacts/{artifact_id}/download")
def download(req: Request, artifact_id: UUID):
    return access_snapshots(req, artifact=artifact_id)


@app.get("/api/v1/instruments")
def search_instruments(req: Request, query: str = Query("", max_length=64), market: str | None = None,
                       asset_type: str = "stock", include_delisted: bool = False, trade_date: date | None = None):
    def search(db, space, user):
        items = market_reference.instruments(db, space, sample_access(space), query.strip(), market,
                                             include_delisted, trade_date) if asset_type == "stock" else []
        return reply(req, dict(workspace_id=str(space), items=items))
    return authenticated(req, "instruments", task_handler=search, permission="snapshots.manage")


@app.get("/api/v1/instruments/daily-quotes")
def daily_quotes(req: Request, ids: list[UUID] = Query(min_length=1, max_length=20)):
    def lookup(db, space, user):
        items = {}
        for instrument_id in dict.fromkeys(ids):
            try:
                history = bars.history(db, space, sample_access(space), instrument_id, None, "raw", None, None)
            except (snapshots.InvalidSample, OSError, ValueError, KeyError):
                continue
            if history and history["items"]:
                latest = max(history["items"], key=lambda row: row["trade_date"])
                items[str(instrument_id)] = dict(latest, source_id=history["source_id"],
                                                 currency=history["currency"])
        return reply(req, {"items": items})
    return authenticated(req, "daily-quotes", task_handler=lookup, permission="snapshots.manage")


@app.get("/api/v1/instruments/{instrument_id}")
def instrument_detail(req: Request, instrument_id: UUID):
    def detail(db, space, user):
        rows = market_reference.instruments(db, space, sample_access(space), include_delisted=True,
                                           identity=instrument_id)
        return reply(req, rows[0]) if rows else reply(req, status=404, code="missing")
    return authenticated(req, "instrument", task_handler=detail, permission="snapshots.manage")


@app.get("/api/v1/instruments/{instrument_id}/realtime")
def realtime_quote(req: Request, instrument_id: UUID):
    import zhitu_realtime

    def lookup(db, space, user):
        if not sample_access(space):
            return reply(req, status=403, code="forbidden")
        rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
        codes = [m["provider_symbol"] for row in rows for m in row["mappings"] if m["provider"] == "zhitu"]
        if not codes:
            return reply(req, status=404, code="REALTIME_UNAVAILABLE")
        return codes[-1], space, user

    found = authenticated(req, "realtime", task_handler=lookup, permission="snapshots.manage")
    if not isinstance(found, tuple):
        return found
    provider_code, space, user = found
    try:
        data = zhitu_realtime.quote(provider_code)
    except snapshots.InvalidSample as exc:
        return reply(req, status=503 if str(exc) == "ONLINE_TOKEN_MISSING" else 502, code=str(exc))
    with engine.begin() as db:
        audit(db, req, "realtime_quote_read", user, space)
    return reply(req, dict(data, instrument_id=str(instrument_id)))


@app.get("/api/v1/instruments/{instrument_id}/fundamental-disclosures")
def fundamental_disclosures(req: Request, instrument_id: UUID, limit: int = Query(default=20, ge=1, le=50)):
    import pit_backtest
    import stock_research

    def lookup(db, space, user):
        if not sample_access(space):
            return reply(req, status=403, code="forbidden")
        rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
        if not rows:
            return reply(req, status=404, code="missing")
        try:
            data = stock_research.fundamental_disclosures(db, space, rows[0]["local_symbol"], limit, pit_backtest.load)
        except (ValueError, OSError) as error:
            code = str(error) if str(error).startswith("PIT_") else "PIT_DATASET_CHANGED"
            return reply(req, status=409, code=code)
        return reply(req, dict(data, instrument_id=str(instrument_id)))
    return authenticated(req, "fundamental_disclosures", task_handler=lookup, permission="snapshots.manage")


@app.get("/api/v1/calendars/{version_id}")
def calendar_detail(req: Request, version_id: UUID, start_date: date | None = None,
                    end_date: date | None = None, as_of: datetime | None = None):
    def detail(db, space, user):
        if (start_date and end_date and end_date < start_date) or (as_of and not as_of.tzinfo):
            return reply(req, status=422, code="invalid")
        params = dict(space=space, authorized=sample_access(space), id=version_id, start=start_date, end=end_date)
        version = db.execute(text("""SELECT market,timezone,source,hash FROM calendar_versions
            WHERE id=:id AND workspace_id=:space AND (source='fixture' OR :authorized)"""), params).first()
        if not version:
            return reply(req, status=404, code="missing")
        rows = db.execute(text("""SELECT trade_date,kind,segments FROM calendar_sessions
            WHERE calendar_version_id=:id AND (CAST(:start AS date) IS NULL OR trade_date>=:start)
            AND (CAST(:end AS date) IS NULL OR trade_date<=:end) ORDER BY trade_date"""), params)
        sessions = [dict(trade_date=r.trade_date.isoformat(), kind=r.kind, segments=r.segments) for r in rows]
        return reply(req, dict(**version._mapping, calendar_version_id=str(version_id), sessions=sessions,
                              instant=market_reference.at_instant(db, space, version_id, as_of) if as_of else None))
    return authenticated(req, "calendar", task_handler=detail, permission="snapshots.manage")


@app.get("/api/v1/instruments/{instrument_id}/bars")
def daily_bars(req: Request, instrument_id: UUID, snapshot_id: UUID | None = None,
               start: date | None = None, end: date | None = None,
               frequency: Literal["1d"] = "1d", price_basis: Literal["raw", "br"] = "raw",
               adjustment_version_id: UUID | None = None):
    def lookup(db, space, user):
        if (start and end and start > end) or adjustment_version_id is not None:
            return reply(req, status=422, code="invalid")
        try:
            data = bars.history(db, space, sample_access(space), instrument_id, snapshot_id, price_basis, start, end)
        except snapshots.InvalidSample as exc:
            return reply(req, status=409, code=str(exc))
        except (OSError, ValueError, KeyError):
            return reply(req, status=409, code="ARTIFACT_INVALID")
        return reply(req, data) if data else reply(req, status=404, code="missing")
    return authenticated(req, "bars", task_handler=lookup, permission="snapshots.manage")


class DeepSeekEvidenceInput(BaseModel, extra="forbid"):
    instrument_id: UUID
    snapshot_id: UUID
    start: date
    end: date
    price_basis: Literal["raw", "br"]


@app.post("/api/v1/deepseek-evidence")
def analyze_deepseek_evidence(req: Request, body: DeepSeekEvidenceInput):
    import deepseek_evidence
    import live_model_budget

    def load_evidence(db, space, user):
        if not sample_access(space) or body.start > body.end:
            return reply(req, status=403, code="forbidden")
        try:
            data = bars.history(db, space, True, body.instrument_id, body.snapshot_id,
                                body.price_basis, body.start, body.end)
        except (ValueError, OSError, KeyError):
            return reply(req, status=409, code="ARTIFACT_INVALID")
        if not data or data["source_id"] != "zhitu" or not 1 <= len(data["items"]) <= 8:
            return reply(req, status=422, code="invalid")

        return data, space, user

    evidence = authenticated(req, "deepseek_evidence", task_handler=load_evidence, permission="snapshots.manage")
    if not isinstance(evidence, tuple):
        return evidence
    data, space, user = evidence
    call_id = uuid4()
    try:
        deepseek_evidence.require_enabled()
        # Commit the reservation before sending data or incurring any charge.
        with engine.begin() as budget_db:
            live_model_budget.reserve(budget_db, call_id, deepseek_evidence.OUTPUT_LIMIT)
        report = deepseek_evidence.analyze(data)
        usage = report["usage"]
        if not isinstance(usage, dict):
            raise ValueError("LIVE_MODEL_INVALID_USAGE")
        with engine.begin() as budget_db:
            amount = live_model_budget.settle(budget_db, call_id, {
                "inputTokens": usage.get("prompt_tokens"),
                "outputTokens": usage.get("completion_tokens"),
            }, deepseek_evidence.OUTPUT_LIMIT)
    except ValueError as exc:
        with engine.begin() as budget_db:
            live_model_budget.release(budget_db, call_id)
        code = str(exc)
        status = {"DEEPSEEK_DISABLED": 503, "LIVE_MODEL_BUDGET_EXCEEDED": 422}.get(code, 502)
        return reply(req, status=status, code=code)
    report.update(estimated_peak_amount=amount, currency="CNY", price_version=live_model_budget.PRICE_VERSION)
    with engine.begin() as db:
        audit(db, req, "deepseek_evidence_analyzed", user, space)
    return reply(req, report)



class GroupInput(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=64)
    workspace_id: UUID | None = None


class ItemInput(BaseModel, extra="forbid"):
    note: str = Field(default="", max_length=500)


@app.get("/api/v1/watchlists")
def list_groups(req: Request):
    def read(db, space, user):
        return reply(req, dict(workspace_id=str(space), items=watchlists.groups(db, space, user, sample_access(space))))
    return authenticated(req, "watchlists", task_handler=read, permission="snapshots.manage")


@app.post("/api/v1/watchlists")
def create_group(req: Request, body: GroupInput):
    def create(db, space, user):
        if body.workspace_id and body.workspace_id != space:
            return reply(req, status=404, code="missing")
        if not body.name.strip() or "\x00" in body.name:
            return reply(req, status=422, code="invalid")
        group = watchlists.create(db, space, user, body.name.strip())
        if not group:
            return reply(req, status=409, code="GROUP_EXISTS")
        audit(db, req, "watchlist_create", user, space)
        return reply(req, group, 201)
    return authenticated(req, "watchlists", task_handler=create, permission="snapshots.manage")


def change_member(req, group, instrument, note, expected):
    def change(db, space, user):
        if note and "\x00" in note:
            return reply(req, status=422, code="invalid")
        action, tag = watchlists.change(db, space, user, sample_access(space), group, instrument, note, expected)
        if action in ("missing", "VERSION_CONFLICT"):
            return reply(req, status=404 if action == "missing" else 409, code=action)
        if action != "unchanged":
            audit(db, req, "watchlist_" + action, user, space)
        if note is None:
            return Response(status_code=204, headers={"Cache-Control": "no-store"})
        response = reply(req, dict(instrument_id=str(instrument), note=note, etag=tag))
        response.headers["ETag"] = f'"{tag}"'
        return response
    return authenticated(req, "watchlists", task_handler=change, permission="snapshots.manage")


@app.put("/api/v1/watchlists/{group_id}/items/{instrument_id}")
def put_member(req: Request, group_id: UUID, instrument_id: UUID, body: ItemInput, if_match: str | None = Header(None)):
    return change_member(req, group_id, instrument_id, body.note.strip(), if_match)


@app.delete("/api/v1/watchlists/{group_id}/items/{instrument_id}")
def remove_member(req: Request, group_id: UUID, instrument_id: UUID, if_match: str | None = Header(None)):
    return change_member(req, group_id, instrument_id, None, if_match)


@app.get("/api/v1/data-quality")
def data_quality(req: Request, limit: int = Query(20, ge=1, le=50),
                 outcome: Literal["succeeded", "failed"] | None = None,
                 source: Literal["fixture", "zhitu"] | None = None,
                 cursor: str | None = Query(None, max_length=200)):
    before, task, attempt = None, None, None
    if cursor:
        try:
            stamp, identifier, number = cursor.split("|")
            before, task, attempt = datetime.fromisoformat(stamp), UUID(identifier), int(number)
            if before.tzinfo is None or not 1 <= attempt <= 2147483647:
                raise ValueError()
        except (ValueError, OverflowError):
            return reply(req, status=422, code="INVALID_CURSOR")
    def lookup(db, space, user):
        rows = list(db.execute(text("""SELECT q.*,t.source_id FROM sync_quality q
            JOIN tasks t ON t.id=q.task_id
            WHERE t.workspace_id=:space AND t.owner_id=:user
            AND (t.source_id='fixture' OR :authorized)
            AND (CAST(:outcome AS text) IS NULL OR q.outcome=:outcome)
            AND (CAST(:source AS text) IS NULL OR t.source_id=:source)
            AND (CAST(:before AS timestamptz) IS NULL OR
                 (q.created_at,q.task_id,q.attempt) <
                 (CAST(:before AS timestamptz),CAST(:task AS uuid),CAST(:attempt AS integer)))
            ORDER BY q.created_at DESC,q.task_id DESC,q.attempt DESC LIMIT :count"""),
            dict(space=space,user=user,authorized=sample_access(space), outcome=outcome,
                 source=source,before=before,task=task,attempt=attempt,count=limit+1)).mappings())
        more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1] if rows else None
        next_cursor = (f"{last['created_at'].isoformat()}|{last['task_id']}|{last['attempt']}"
                       if more else None)
        return reply(req, dict(items=[dict(task_id=str(r['task_id']),attempt=r['attempt'],
            outcome=r['outcome'],code=r['code'],source_id=r['source_id'],rule_version=r['rule_version'],diagnostic=r['diagnostic'],
            snapshot_id=str(r['snapshot_id']) if r['snapshot_id'] else None,
            created_at=r['created_at'].isoformat()) for r in rows], next_cursor=next_cursor))
    return authenticated(req, "quality", task_handler=lookup, permission="snapshots.manage")


def quality_report(req, task_id, attempt, download=False):
    def lookup(db, space, user):
        row = db.execute(text("""SELECT q.*,t.source_id FROM sync_quality q
            JOIN tasks t ON t.id=q.task_id
            WHERE q.task_id=:id AND q.attempt=:attempt
            AND t.workspace_id=:space AND t.owner_id=:user
            AND (t.source_id='fixture' OR :authorized)"""),
            dict(id=task_id,attempt=attempt,space=space,user=user,
                 authorized=sample_access(space))).mappings().first()
        if row is None:
            return reply(req, status=404, code="missing")
        report = dict(schema_version=1, task_id=str(row['task_id']), attempt=row['attempt'],
            source_id=row['source_id'], outcome=row['outcome'], code=row['code'],
            rule_version=row['rule_version'], diagnostic=row['diagnostic'],
            snapshot_id=str(row['snapshot_id']) if row['snapshot_id'] else None,
            created_at=row['created_at'].isoformat(), coverage="first_failure_only")
        if download:
            audit(db, req, "quality_report_download", user, space)
            return Response(content=json.dumps(report, sort_keys=True, separators=(",", ":")),
                media_type="application/json", headers={"Cache-Control":"no-store",
                "Content-Disposition":f'attachment; filename="quality-{task_id}-{attempt}.json"',
                "X-Content-Type-Options":"nosniff"})
        return reply(req, report)
    return authenticated(req, "quality_report", task_handler=lookup, permission="snapshots.manage")


@app.get("/api/v1/data-quality/{task_id}/{attempt}")
def quality_detail(req: Request, task_id: UUID, attempt: int):
    return quality_report(req, task_id, attempt)


@app.get("/api/v1/data-quality/{task_id}/{attempt}/download")
def quality_download(req: Request, task_id: UUID, attempt: int):
    return quality_report(req, task_id, attempt, download=True)


@app.get("/api/v1/audit-events")
def audit_history(req: Request, limit: int = Query(20, ge=1, le=50),
                  action: str | None = Query(None, min_length=1, max_length=80),
                  cursor: str | None = Query(None, max_length=150)):
    before, identifier = None, None
    if cursor:
        try:
            stamp, event_id = cursor.split("|")
            before, identifier = datetime.fromisoformat(stamp), UUID(event_id)
            if before.tzinfo is None:
                raise ValueError()
        except (ValueError, OverflowError):
            return reply(req, status=422, code="INVALID_CURSOR")
    def lookup(db, space, user):
        rows = list(db.execute(text("""SELECT id,actor_id,action,request_id,created_at
            FROM audit_events WHERE workspace_id=:space
            AND (CAST(:action AS text) IS NULL OR action=:action)
            AND (CAST(:before AS timestamptz) IS NULL OR (created_at,id) <
                 (CAST(:before AS timestamptz),CAST(:identifier AS uuid)))
            ORDER BY created_at DESC,id DESC LIMIT :count"""),
            dict(space=space, action=action, before=before, identifier=identifier,count=limit+1)).mappings())
        more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1] if rows else None
        return reply(req, dict(items=[dict(id=str(r['id']),actor_id=str(r['actor_id']) if r['actor_id'] else None,
            action=r['action'],request_id=str(r['request_id']),created_at=r['created_at'].isoformat()) for r in rows],
            next_cursor=f"{last['created_at'].isoformat()}|{last['id']}" if more else None))
    return authenticated(req, "audit_read", task_handler=lookup, permission="audit.read")


@app.post("/api/v1/auth/logout-all")
def logout_all(req: Request):
    return authenticated(req, "logout_all")


class MemberRole(BaseModel):
    role: Literal["admin", "researcher", "viewer"]
    expected_role: Literal["admin", "researcher", "viewer"]


@app.put("/api/v1/members/{member_id}/role")
def change_member_role(req: Request, member_id: UUID, body: MemberRole):
    def change(db, space, user):
        old = db.scalar(text("SELECT role FROM memberships WHERE workspace_id=:space AND user_id=:member AND active"),dict(space=space,member=member_id))
        if old is None:
            return reply(req,status=404,code="missing")
        if old != body.expected_role:
            return reply(req,status=409,code="VERSION_CONFLICT")
        if old == 'admin' and body.role != 'admin':
            count = db.scalar(text("SELECT count(*) FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=:space AND m.role='admin' AND m.active AND u.active"),dict(space=space))
            if count <= 1:
                return reply(req,status=409,code="LAST_ADMIN")
        if old != body.role:
            db.execute(text("UPDATE memberships SET role=:role WHERE workspace_id=:space AND user_id=:member"),dict(role=body.role,space=space,member=member_id))
            audit(db,req,"member_role_changed",user,space)
        return reply(req,dict(id=str(member_id),role=body.role))
    return authenticated(req,"member_role",task_handler=change,permission="members.manage")


class MemberAdd(BaseModel):
    login: str = Field(min_length=1, max_length=128)
    role: Literal["admin", "researcher", "viewer"] = "viewer"


@app.post("/api/v1/members")
def add_member(req: Request, body: MemberAdd):
    def change(db, space, user):
        member = db.scalar(text("SELECT id FROM users WHERE login=:login AND active"),dict(login=body.login.strip()))
        if member is None:
            return reply(req,status=404,code="missing")
        existing = db.execute(text("SELECT role,active FROM memberships WHERE workspace_id=:space AND user_id=:member"),dict(space=space,member=member)).first()
        if existing and existing.active:
            return reply(req,status=409,code="MEMBER_EXISTS")
        if existing:
            # Old sessions remain unusable after reactivation.
            db.execute(text("UPDATE sessions SET revoked_at=now() WHERE user_id=:member AND workspace_id=:space"),dict(member=member,space=space))
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:member,:space,:role) ON CONFLICT(user_id,workspace_id) DO UPDATE SET role=EXCLUDED.role,active=true"),dict(member=member,space=space,role=body.role))
        audit(db,req,"member_added",user,space)
        return reply(req,dict(id=str(member),role=body.role))
    return authenticated(req,"member_add",task_handler=change,permission="members.manage")


class LocalUser(BaseModel):
    """Create a local account and add it to the current workspace. No email invite."""
    login: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=12, max_length=256)
    role: Literal["admin", "researcher", "viewer"] = "viewer"


@app.post("/api/v1/users")
def create_local_user(req: Request, body: LocalUser):
    def change(db, space, user):
        login = body.login.strip()
        if not login or any(ord(c) < 32 for c in login):
            return reply(req, status=422, code="LOGIN_INVALID")
        if db.scalar(text("SELECT 1 FROM users WHERE login=:login"), dict(login=login)):
            return reply(req, status=409, code="LOGIN_EXISTS")
        try:
            member = db.scalar(text("INSERT INTO users(login,password_hash) VALUES (:login,:pw) RETURNING id"),
                               dict(login=login, pw=hasher.hash(body.password)))
        except IntegrityError:
            return reply(req, status=409, code="LOGIN_EXISTS")
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:member,:space,:role)"),
                   dict(member=member, space=space, role=body.role))
        audit(db, req, "local_user_created", user, space)
        return reply(req, dict(id=str(member), login=login, role=body.role), 201)
    return authenticated(req, "user_create", task_handler=change, permission="members.manage")


@app.delete("/api/v1/members/{member_id}")
def remove_workspace_member(req: Request, member_id: UUID):
    def change(db, space, user):
        role = db.scalar(text("SELECT role FROM memberships WHERE user_id=:member AND workspace_id=:space AND active"),dict(member=member_id,space=space))
        if role is None:
            return reply(req,status=404,code="missing")
        if role == 'admin' and db.scalar(text("SELECT count(*) FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=:space AND m.active AND m.role='admin' AND u.active"),dict(space=space)) <= 1:
            return reply(req,status=409,code="LAST_ADMIN")
        db.execute(text("UPDATE memberships SET active=false WHERE user_id=:member AND workspace_id=:space"),dict(member=member_id,space=space))
        audit(db,req,"member_removed",user,space)
        return Response(status_code=204)
    return authenticated(req,"member_remove",task_handler=change,permission="members.manage")


class SourceSetting(BaseModel):
    enabled: bool
    expected_version: int = Field(ge=0)


@app.get("/api/v1/data-sources")
def data_sources(req: Request):
    def lookup(db,space,user):
        settings = {r.source_id:r for r in db.execute(text("SELECT source_id,enabled,version FROM source_settings WHERE workspace_id=:space"),dict(space=space))}
        return reply(req,dict(items=[dict(source_id=s,enabled=settings[s].enabled if s in settings else True,
            version=settings[s].version if s in settings else 0,authorized=s=='fixture' or sample_access(space),mode='local_sample') for s in ('fixture','zhitu')]))
    return authenticated(req,'source_read',task_handler=lookup,permission='snapshots.manage')


@app.put("/api/v1/data-sources/{source_id}")
def set_source(req: Request, source_id: Literal['fixture','zhitu'], body: SourceSetting):
    def change(db,space,user):
        if source_id=='zhitu' and not sample_access(space):
            return reply(req,status=404,code='missing')
        old = db.execute(text("SELECT version FROM source_settings WHERE workspace_id=:space AND source_id=:source"),dict(space=space,source=source_id)).first()
        if (old.version if old else 0) != body.expected_version:
            return reply(req,status=409,code='VERSION_CONFLICT')
        version = body.expected_version+1
        db.execute(text("INSERT INTO source_settings VALUES (:space,:source,:enabled,:version) ON CONFLICT(workspace_id,source_id) DO UPDATE SET enabled=EXCLUDED.enabled,version=EXCLUDED.version"),dict(space=space,source=source_id,enabled=body.enabled,version=version))
        audit(db,req,'source_configured',user,space)
        return reply(req,dict(source_id=source_id,enabled=body.enabled,version=version))
    return authenticated(req,'source_config',task_handler=change,permission='snapshots.manage')


class OnlineSync(BaseModel, extra="forbid"):
    end_date: date
    start_date: date | None = None
    provider_code: str | None = Field(default=None, pattern=snapshots.ZHITU_CODE_PATTERN)

@app.post('/api/v1/data-syncs/online')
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


class PitDatasetSubmit(BaseModel, extra='forbid'):
    codes: list[str] = Field(min_length=1, max_length=pit_data.MAX_UNIVERSE)
    start_date: date
    end_date: date

    @model_validator(mode='after')
    def valid(self):
        if self.start_date > self.end_date or (self.end_date - self.start_date).days >= pit_data.MAX_PIT_DAYS:
            raise ValueError('invalid window')
        import re
        for code in self.codes:
            if not re.fullmatch(snapshots.ZHITU_CODE_PATTERN, code):
                raise ValueError('invalid symbol')
        return self


@app.post('/api/v1/pit-datasets')
def submit_pit_dataset(req: Request, body: PitDatasetSubmit, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        try:
            task, created = pit_data.submit(db, space, user, idempotency_key, body.codes, body.start_date, body.end_date)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        if created:
            audit(db, req, 'pit_prepare_submit', user, space)
        return reply(req, dict(task_id=task), 202 if created else 200)
    return authenticated(req, 'pit_prepare', task_handler=submit, permission='pit.manage')


@app.get('/api/v1/pit-datasets')
def list_pit_datasets(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text(
            "SELECT id,version,instrument_count,start_date,end_date,requests_used,created_at "
            "FROM pit_datasets WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50"),
            dict(space=space))
        return reply(req, dict(items=[dict(id=str(r.id), version=r.version, instrument_count=r.instrument_count,
                                           start_date=r.start_date.isoformat(), end_date=r.end_date.isoformat(),
                                           requests_used=r.requests_used, created_at=r.created_at.isoformat()) for r in rows]))
    return authenticated(req, 'pit_list', task_handler=lookup, permission='pit.manage')


@app.get('/api/v1/health/live')
def liveness(req: Request):
    return reply(req,dict(alive=True))


@app.get('/api/v1/health/ready')
def readiness(req: Request):
    def inspect(db,space,user):
        result=operations.readiness(db,snapshots.ROOT)
        return reply(req,dict(ready=all(result.values()),checks=result),status=200 if all(result.values()) else 503)
    try:
        return authenticated(req,'readiness',task_handler=inspect,permission='audit.read')
    except SQLAlchemyError:
        return reply(req,status=503,code='unavailable')




@app.get('/api/v1/model-configs')
def list_models(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=model_configs.read(db, space)))
    return authenticated(req, 'model_read', task_handler=lookup, permission='models.read')


@app.post('/api/v1/model-configs')
def create_model(req: Request, body: model_configs.ModelConfig):
    def save(db, space, user):
        result, created = model_configs.create(db, space, user, body)
        if created:
            audit(db, req, 'model_config_created', user, space)
        return reply(req, result, status=201 if created else 200)
    return authenticated(req, 'model_create', task_handler=save, permission='models.manage')

@app.get('/api/v1/budgets')
def get_budget(req: Request):
    import research_budgets as budgets
    def lookup(db,space,user):
        return reply(req,budgets.read(db,space))
    return authenticated(req,'budget_read',task_handler=lookup,permission='budgets.read')


@app.get('/api/v1/model-usage')
def model_usage(req: Request, model: UUID | None = None, member: UUID | None = None,
                task: UUID | None = None, offset: int = Query(default=0, ge=0, le=100000)):
    import model_management
    def lookup(db, space, user):
        return reply(req, model_management.usage(db, space, str(model) if model else None, member, task, offset))
    return authenticated(req, 'model_usage', task_handler=lookup, permission='budgets.read')


@app.post('/api/v1/model-connectivity/{provider}')
def model_connectivity(req: Request, provider: str):
    import model_management
    def check(db, space, user):
        if provider not in ('offline-fixture', 'deepseek'):
            return reply(req, status=422, code='INVALID_PROVIDER')
        result = model_management.connectivity(provider)
        audit(db, req, 'model_connectivity_checked', user, space)
        return reply(req, result)
    return authenticated(req, 'model_connectivity', task_handler=check, permission='models.manage')


@app.put('/api/v1/budgets')
def put_budget(req: Request, body: research_budgets.Policy):
    import research_budgets as budgets
    def save(db,space,user):
        try:
            result=budgets.configure(db,space,body)
        except budgets.BudgetError as error:
            return reply(req,status=409,code=str(error))
        audit(db,req,'budget_configured',user,space)
        return reply(req,result)
    return authenticated(req,'budget_config',task_handler=save,permission='budgets.manage')

def available_workflows(db, space):
    selected = db.scalar(text("SELECT workflow_id FROM workspace_analysis_workflows WHERE workspace_id=:space"),
                         dict(space=space))
    return {"items": [*analysis_prechecks.WORKFLOWS, *workflow_versions.list_for_workspace(db, space)], "active": selected or "offline-evidence-v2"}


@app.get('/api/v1/analysis-workflows')
def list_analysis_workflows(req: Request):
    return authenticated(req, 'workflow_read', permission='models.read',
                         task_handler=lambda db, space, user: reply(req, available_workflows(db, space)))


@app.post('/api/v1/analysis-workflow-versions')
def create_workflow_version(req: Request, body: workflow_versions.GraphDefinition | workflow_versions.Definition):
    def publish(db, space, user):
        identifier = workflow_versions.publish(db, space, user, body)
        audit(db, req, 'workflow_version_published', user, space)
        return reply(req, workflow_versions.get(db, space, identifier), 201)
    return authenticated(req, 'workflow_version_publish', permission='models.manage', task_handler=publish)


class PublishWorkflow(BaseModel, extra="forbid"):
    workflow_id: Literal["offline-evidence-v1", "offline-evidence-v2"]


@app.put('/api/v1/analysis-workflows')
def publish_analysis_workflow(req: Request, body: PublishWorkflow):
    def publish(db, space, user):
        db.execute(text("""
            INSERT INTO workspace_analysis_workflows (workspace_id, workflow_id) VALUES (:space, :workflow)
            ON CONFLICT (workspace_id) DO UPDATE SET workflow_id=EXCLUDED.workflow_id
        """), dict(space=space, workflow=body.workflow_id))
        audit(db, req, 'workflow_publish', user, space)
        return reply(req, available_workflows(db, space))
    return authenticated(req, 'workflow_publish', permission='models.manage', task_handler=publish)


@app.get('/api/v1/maintenance/backups')
def list_maintenance_backups(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text("""SELECT release_id, source_revision, target_revision,
            backup_manifest_sha256, applied_at FROM release_history ORDER BY id DESC LIMIT 50""")).mappings()
        return reply(req, {"items": [dict(row, applied_at=row["applied_at"].isoformat()) for row in rows]})
    return authenticated(req, 'backup_history_read', permission='members.manage', task_handler=lookup)


@app.get('/api/v1/maintenance/backup-rehearsals')
def list_backup_rehearsals(req: Request):
    import backup_rehearsal
    def list_items(db, space, user):
        configured = bool(backup_rehearsal.configured_container())
        return reply(req, {
            "configured": configured,
            "enabled": configured,
            "items": backup_rehearsal.list_bundles(space),
        })
    return authenticated(req, 'backup_rehearsal_list', permission='members.manage', task_handler=list_items)


def run_backup_rehearsal(req, action, handler):
    import subprocess

    def execute(db, space, user):
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(5141572206)")):
            return reply(req, status=409, code='BACKUP_REHEARSAL_BUSY')
        try:
            result = handler(space)
        except FileNotFoundError:
            return reply(req, status=404, code='missing')
        except ValueError as error:
            code = str(error)
            return reply(req, status=409, code=code if code.startswith('BACKUP_REHEARSAL_') else 'BACKUP_REHEARSAL_FAILED')
        except (OSError, subprocess.SubprocessError):
            return reply(req, status=409, code='BACKUP_REHEARSAL_FAILED')
        audit(db, req, action, user, space)
        return reply(req, result)
    return authenticated(req, action, permission='members.manage', task_handler=execute)


@app.post('/api/v1/maintenance/backup-rehearsals')
def create_backup_rehearsal(req: Request):
    import backup_rehearsal
    return run_backup_rehearsal(req, 'backup_rehearsal_created', backup_rehearsal.create)


@app.post('/api/v1/maintenance/backup-rehearsals/{identifier}/restore')
def restore_backup_rehearsal(req: Request, identifier: UUID):
    import backup_rehearsal
    return run_backup_rehearsal(req, 'backup_rehearsal_verified', lambda space: backup_rehearsal.restore(space, identifier))


def application_backup_request(req, action, handler, mutation=True):
    import subprocess
    import application_backup

    def execute(db, space, user):
        try:
            state = application_backup.status(db, user)
            if not mutation:
                return reply(req, {
                    **state,
                    "items": application_backup.list_bundles() if state["enabled"] else [],
                })
            if not state["enabled"]:
                return reply(req, status=403, code="forbidden")
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(5141572206)")):
                return reply(req, status=409, code="BACKUP_APPLICATION_BUSY")
            result = handler(db)
            audit(db, req, action, user, space)
            return reply(req, result)
        except FileNotFoundError:
            return reply(req, status=404, code="missing")
        except (ValueError, OSError, subprocess.SubprocessError, SQLAlchemyError):
            return reply(req, status=409, code="BACKUP_APPLICATION_FAILED")
    return authenticated(req, action, permission="members.manage", task_handler=execute)


@app.get('/api/v1/maintenance/application-backups')
def list_application_backups(req: Request):
    return application_backup_request(req, "application_backup_list", None, mutation=False)


@app.post('/api/v1/maintenance/application-backups')
def create_application_backup(req: Request):
    import application_backup
    return application_backup_request(req, "application_backup_created", application_backup.create)


@app.post('/api/v1/maintenance/application-backups/{identifier}/restore')
def restore_application_backup(req: Request, identifier: UUID):
    import application_backup
    return application_backup_request(req, "application_backup_restored", lambda db: application_backup.restore(db, identifier))


@app.post('/api/v1/analyses/precheck')
def analysis_precheck(req: Request, body: analysis_prechecks.Input):
    def check(db,space,user):
        try:
            result=analysis_prechecks.precheck(db,space,user,body)
        except (analysis_prechecks.AdmissionError,research_budgets.BudgetError) as error:
            return reply(req,status=422,code=str(error))
        except snapshots.InvalidSample:
            return reply(req,status=409,code='ARTIFACT_INVALID')
        audit(db,req,'analysis_prechecked',user,space)
        return reply(req,result)
    return authenticated(req,'analysis_precheck',task_handler=check,permission='analyses.submit')

class AnalysisSubmit(analysis_prechecks.Input):
    precheck_token: str = Field(min_length=20,max_length=128)


@app.post('/api/v1/analyses')
def submit_analysis(req: Request, body: AnalysisSubmit, idempotency_key: UUID = Header(alias='Idempotency-Key')):
    import analyses
    def submit(db,space,user):
        # Nested transaction ensures rejected admission cannot consume a token or budget.
        try:
            with db.begin_nested():
                task,created=analyses.submit(db,space,user,idempotency_key,body.precheck_token,
                    analysis_prechecks.Input(**body.model_dump(exclude={'precheck_token'})))
        except (analysis_prechecks.AdmissionError,research_budgets.BudgetError) as error:
            return reply(req,status=409 if str(error)=='IDEMPOTENCY_CONFLICT' else 422,code=str(error))
        except snapshots.InvalidSample:
            return reply(req,status=409,code='ARTIFACT_INVALID')
        if created:
            audit(db,req,'analysis_submitted',user,space)
        return reply(req,dict(task_id=task,created=created),status=202)
    return authenticated(req,'analysis_submit',task_handler=submit,permission='analyses.submit')

@app.get('/api/v1/reports')
def report_history(req: Request, cursor: str | None = Query(None,max_length=200),
                   instrument_id: UUID | None = None):
    import reports
    before,after_id=None,None
    if cursor is not None:
        try:
            stamp,identifier=cursor.split('|')
            before,after_id=datetime.fromisoformat(stamp),UUID(identifier)
            if before.utcoffset() is None:
                raise ValueError()
        except ValueError:
            return reply(req,status=422,code='invalid')
    def listing(db,space,user):
        try:
            rows=reports.read(db,space,user,before=before,after_id=after_id,instrument_id=instrument_id)
        except reports.InvalidReport:
            return reply(req,status=409,code='REPORT_INTEGRITY_FAILED')
        more=len(rows)>20
        rows=rows[:20]
        next_cursor=f"{rows[-1]['created_at']}|{rows[-1]['id']}" if more else None
        return reply(req,dict(items=[{k:v for k,v in r.items() if k!='report'} for r in rows],next_cursor=next_cursor))
    return authenticated(req,'report_read',task_handler=listing,permission='models.read')


def access_report(req,report_id,download=False):
    import reports
    def lookup(db,space,user):
        try:
            rows=reports.read(db,space,user,identifier=report_id,limit=1)
        except reports.InvalidReport:
            return reply(req,status=409,code='REPORT_INTEGRITY_FAILED')
        if not rows:
            return reply(req,status=404,code='missing')
        if download:
            audit(db,req,'research_report_download',user,space)
            return JSONResponse(rows[0],headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
              'Content-Disposition':f'attachment; filename="research-report-{report_id}.json"'})
        return reply(req,rows[0])
    return authenticated(req,'report_read',task_handler=lookup,permission='models.read')


@app.get('/api/v1/reports/{report_id}')
def report_detail(req: Request, report_id: UUID):
    return access_report(req,report_id)


@app.get('/api/v1/reports/{report_id}/download')
def report_download(req: Request, report_id: UUID):
    return access_report(req,report_id,True)


@app.get('/api/v1/strategies')
def list_strategies(req: Request):
    import strategies
    def lookup(db, space, user):
        return reply(req, dict(items=strategies.read(db, space)))
    return authenticated(req, 'strategy_read', task_handler=lookup, permission='strategies.read')


@app.post('/api/v1/strategies')
def create_strategy(req: Request, body: strategies.Strategy):
    import strategies
    def save(db, space, user):
        try:
            row, created = strategies.create(db, space, user, body)
        except ValueError as error:
            return reply(req,status=422 if str(error)=='STRATEGY_PARAMETERS_INVALID' else (404 if str(error)=='PREDICTION_MISSING' else 409),code=str(error))
        if created: audit(db, req, 'strategy_created', user, space)
        return reply(req, row, 201 if created else 200)
    return authenticated(req, 'strategy_create', task_handler=save, permission='strategies.manage')


class BacktestSubmit(BaseModel, extra='forbid'):
    strategy_id: UUID | None = None
    strategy_version_id: UUID | None = None
    engine: Literal["baseline", "qlib", "pit"] = "baseline"
    pit_dataset_id: UUID | None = None

    @model_validator(mode='after')
    def selection(self):
        if (self.strategy_id is None)==(self.strategy_version_id is None): raise ValueError('choose one strategy reference')
        if self.pit_dataset_id is not None and self.engine!='pit': raise ValueError('PIT_DATASET_NOT_ALLOWED')
        if self.engine=='pit' and self.strategy_version_id is not None: raise ValueError('PIT_ENGINE_STRATEGY_ID_REQUIRED')
        return self


@app.post('/api/v1/backtests')
def submit_backtest(req: Request, body: BacktestSubmit, idempotency_key: UUID = Header()):
    import backtests
    def submit(db, space, user):
        try:
            if body.strategy_version_id:
                if strategy_versions.get(db,space,body.strategy_version_id)['config']['kind']!='close_momentum':
                    return reply(req,status=422,code='STRATEGY_TYPE_MISMATCH')
                task,created=versioned_runs.submit(db,space,user,idempotency_key,body.strategy_version_id,body.engine)
            else:
                task, created = backtests.submit(db, space, user, idempotency_key, body.strategy_id, body.engine, body.pit_dataset_id)
        except ValueError as error:
            return reply(req, status=404 if str(error) in ('STRATEGY_MISSING','STRATEGY_VERSION_MISSING') else 409, code=str(error))
        if created: audit(db, req, 'backtest_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'backtest_submit', task_handler=submit, permission='backtests.submit')


@app.get('/api/v1/backtests')
def list_backtests(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=tasks.read(db, space, user, operation='backtest')))
    return authenticated(req, 'backtest_list', task_handler=lookup, permission='backtests.submit')


@app.post('/api/v1/screens')
def submit_screen(req: Request, body: screens.Screen, idempotency_key: UUID = Header()):
    import screens as screens_mod
    def submit(db, space, user):
        try:
            task, created = screens_mod.submit(db, space, user, idempotency_key, body)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        if created: audit(db, req, 'screen_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'screen_submit', task_handler=submit, permission='screens.submit')


@app.get('/api/v1/screens')
def list_screens(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=tasks.read(db, space, user, operation='screen')))
    return authenticated(req, 'screen_list', task_handler=lookup, permission='screens.submit')


@app.get('/api/v1/datasets')
def list_datasets(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=datasets.read(db, space)))
    return authenticated(req, 'dataset_read', task_handler=lookup, permission='datasets.read')


@app.post('/api/v1/datasets')
def create_dataset(req: Request, body: datasets.Dataset):
    def save(db, space, user):
        row, created = datasets.create(db, space, user, body)
        if created: audit(db, req, 'dataset_created', user, space)
        return reply(req, row, 201 if created else 200)
    return authenticated(req, 'dataset_create', task_handler=save, permission='datasets.manage')


@app.post('/api/v1/trainings')
def submit_training(req: Request, body: trainings.Training, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        try:
            task, created = trainings.submit(db, space, user, idempotency_key, body)
        except ValueError as error:
            return reply(req, status=404 if str(error) == 'DATASET_MISSING' else 409, code=str(error))
        if created: audit(db, req, 'training_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'training_submit', task_handler=submit, permission='trainings.submit')


@app.get('/api/v1/trainings')
def list_trainings(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=tasks.read(db, space, user, operation='train')))
    return authenticated(req, 'training_list', task_handler=lookup, permission='trainings.submit')


@app.post('/api/v1/trainings/{task_id}/cancel')
def cancel_training(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
        row = db.scalar(text("SELECT id FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user AND operation='train'"),
                        dict(id=task_id, space=space, user=user))
        if not row:
            return reply(req, status=404, code='missing')
        outcome = tasks.cancel(db, space, user, task_id, body.reason)
        if outcome == 'terminal':
            return reply(req, status=409, code='TASK_TERMINAL')
        audit(db, req, 'training_cancel', user, space)
        return reply(req, dict(status=outcome), status=202 if outcome in ('cancel_requested', 'pending') else 200)
    return authenticated(req, 'training_cancel', task_handler=cancel, permission='trainings.submit')


@app.get('/api/v1/models')
def list_models(req: Request):
    def lookup(db, space, user):
        try:
            return reply(req, dict(items=trainings.list_models(db, space)))
        except ValueError as error:
            return reply(req, status=409, code=str(error))
    return authenticated(req, 'model_list', task_handler=lookup, permission='ml_models.read')


@app.get('/api/v1/predictions')
def list_predictions(req: Request):
    def lookup(db, space, user):
        try:
            return reply(req, dict(items=trainings.list_predictions(db, space)))
        except ValueError as error:
            return reply(req, status=409, code=str(error))
    return authenticated(req, 'prediction_list', task_handler=lookup, permission='ml_predictions.read')


class PredictionBacktestSubmit(BaseModel, extra='forbid'):
    prediction_id: UUID | None = None
    strategy_version_id: UUID | None = None

    @model_validator(mode='after')
    def selection(self):
        if (self.prediction_id is None)==(self.strategy_version_id is None): raise ValueError('choose one prediction or strategy version')
        return self


@app.post('/api/v1/prediction-backtests')
def submit_prediction_backtest(req: Request, body: PredictionBacktestSubmit, idempotency_key: UUID = Header()):
    import prediction_backtests
    def submit(db, space, user):
        try:
            if body.strategy_version_id:
                version=strategy_versions.get(db,space,body.strategy_version_id)
                if version['config']['kind']!='prediction_topk_dropout': raise ValueError('STRATEGY_TYPE_MISMATCH')
                task,created=versioned_runs.submit(db,space,user,idempotency_key,body.strategy_version_id,'qlib')
            else:
                task, created = prediction_backtests.submit(db, space, user, idempotency_key, body.prediction_id)
        except ValueError as error:
            return reply(req, status=404 if str(error) in ('PREDICTION_MISSING','STRATEGY_VERSION_MISSING') else 409, code=str(error))
        if created: audit(db, req, 'prediction_backtest_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'prediction_backtest_submit', task_handler=submit, permission='prediction_backtests.submit')


@app.get('/api/v1/prediction-backtests')
def list_prediction_backtests(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=tasks.read(db, space, user, operation='predict_backtest')))
    return authenticated(req, 'prediction_backtest_list', task_handler=lookup, permission='prediction_backtests.submit')


@app.post('/api/v1/prediction-backtests/{task_id}/cancel')
def cancel_prediction_backtest(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
        row = db.scalar(text("SELECT id FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user AND operation='predict_backtest'"),
                        dict(id=task_id, space=space, user=user))
        if not row:
            return reply(req, status=404, code='missing')
        outcome = tasks.cancel(db, space, user, task_id, body.reason)
        if outcome == 'terminal':
            return reply(req, status=409, code='TASK_TERMINAL')
        audit(db, req, 'prediction_backtest_cancel', user, space)
        return reply(req, dict(status=outcome), status=202 if outcome in ('cancel_requested', 'pending') else 200)
    return authenticated(req, 'prediction_backtest_cancel', task_handler=cancel, permission='prediction_backtests.submit')


@app.get('/api/v1/research-inputs')
def research_inputs(req: Request):
    def lookup(db,space,user):
        rows=db.execute(text(snapshots.QUERY+" AND (s.source_id='fixture' OR :authorized) AND h.snapshot_id=s.id ORDER BY s.created_at DESC LIMIT 20"),dict(space=space,authorized=sample_access(space))).all()
        items=[]
        for row in rows:
            try:
                manifest,_=snapshots.verified(row)
            except (snapshots.InvalidSample,OSError):
                continue
            items.append(dict(id=str(row.id),source_id=row.source_id,instrument_id=str(row.instrument_id),manifest=manifest))
        return reply(req,dict(items=items))
    return authenticated(req,'research_inputs',task_handler=lookup,permission='analyses.submit')


@app.get('/api/v1/analyses')
def analysis_tasks(req: Request):
    def lookup(db,space,user):
        return reply(req,dict(items=tasks.read(db,space,user,operation='analysis')))
    return authenticated(req,'analysis_tasks',task_handler=lookup,permission='analyses.submit')


@app.post('/api/v1/analyses/{task_id}/cancel')
def cancel_analysis(req: Request, task_id: UUID, body: Cancel):
    def cancel(db,space,user):
        row=db.scalar(text("SELECT id FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user AND operation='analysis'"),dict(id=task_id,space=space,user=user))
        if not row:
            return reply(req,status=404,code='missing')
        outcome=tasks.cancel(db,space,user,task_id,body.reason)
        if outcome=='terminal':
            return reply(req,status=409,code='TASK_TERMINAL')
        audit(db,req,'analysis_cancel',user,space)
        return reply(req,dict(status=outcome),status=202 if outcome in ('cancel_requested','pending') else 200)
    return authenticated(req,'analysis_cancel',task_handler=cancel,permission='analyses.submit')


@app.get('/api/v1/research-summary')
def research_summary(req: Request):
    def lookup(db,space,user):
        rows=db.execute(text("""SELECT operation,count(*) AS total FROM tasks
            WHERE workspace_id=:space AND owner_id=:user
            AND operation IN ('analysis','backtest','screen') GROUP BY operation"""),dict(space=space,user=user))
        totals={r.operation:r.total for r in rows}
        reports=db.scalar(text("""SELECT count(*) FROM tasks t JOIN task_results r ON r.task_id=t.id
            WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='analysis' AND t.status='succeeded'"""),dict(space=space,user=user))
        return reply(req,dict(reports=reports,backtests=totals.get('backtest',0),screens=totals.get('screen',0),analyses=totals.get('analysis',0)))
    return authenticated(req,'research_summary',task_handler=lookup,permission='analyses.submit')


@app.get('/api/v1/research-evidence/{snapshot_id}')
def research_evidence(req: Request,snapshot_id: UUID):
    def lookup(db,space,user):
        row=db.execute(text(snapshots.QUERY+" AND s.id=:id AND s.source_id='fixture'"),dict(space=space,id=snapshot_id)).first()
        if row is None or row.instrument_id is None:
            return reply(req,status=404,code='missing')
        try:
            data=bars.history(db,space,False,row.instrument_id,snapshot_id,'raw',None,None)
        except (ValueError,OSError,KeyError):
            return reply(req,status=409,code='ARTIFACT_INVALID')
        return reply(req,data) if data else reply(req,status=404,code='missing')
    return authenticated(req,'research_evidence',task_handler=lookup,permission='analyses.submit')


def m3b_error(req,error):
    code=str(error)
    status=404 if code.endswith('_MISSING') else (422 if code in ('RUN_NOT_SUCCEEDED','STRATEGY_PARAMETERS_INVALID','STRATEGY_TYPE_MISMATCH') else 409)
    return reply(req,status=status,code=code)


@app.get('/api/v1/strategies/{family_id}/versions')
def list_strategy_versions(req: Request,family_id: UUID):
    def lookup(db,space,user):
        if strategies.get(db,space,family_id) is None: return reply(req,status=404,code='STRATEGY_MISSING')
        try: return reply(req,dict(items=strategy_versions.read(db,space,family_id)))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'strategy_versions_read',task_handler=lookup,permission='strategies.read')


@app.post('/api/v1/strategies/{family_id}/versions')
def create_strategy_version(req: Request,family_id: UUID,body: strategy_versions.Version,idempotency_key: UUID=Header()):
    def save(db,space,user):
        try: version,created=strategy_versions.create(db,space,user,family_id,idempotency_key,body)
        except ValueError as error: return m3b_error(req,error)
        if created: audit(db,req,'strategy_version_created',user,space)
        return reply(req,version,201 if created else 200)
    return authenticated(req,'strategy_version_create',task_handler=save,permission='strategies.manage')


@app.get('/api/v1/strategy-versions/{version_id}')
def strategy_version(req: Request,version_id: UUID):
    def lookup(db,space,user):
        try: return reply(req,strategy_versions.get(db,space,version_id))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'strategy_version_read',task_handler=lookup,permission='strategies.read')


def read_backtest_run(req,run_id,kind):
    def lookup(db,space,user):
        try: return reply(req,versioned_runs.read(db,space,user,run_id,kind))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'backtest_run_read',task_handler=lookup,permission='backtests.submit' if kind=='backtest' else 'prediction_backtests.submit')


@app.get('/api/v1/backtests/{run_id}')
def backtest_run(req: Request,run_id: UUID):
    return read_backtest_run(req,run_id,'backtest')


@app.get('/api/v1/prediction-backtests/{run_id}')
def prediction_backtest_run(req: Request,run_id: UUID):
    return read_backtest_run(req,run_id,'prediction_backtest')


class Reproduction(BaseModel,extra='forbid'):
    pass


def reproduce_run(req,run_id,kind,key):
    def save(db,space,user):
        try: task,created=versioned_runs.reproduce(db,space,user,run_id,key,kind)
        except ValueError as error: return m3b_error(req,error)
        if created: audit(db,req,'backtest_reproduced',user,space)
        return reply(req,tasks.read(db,space,user,task)[0],202 if created else 200)
    return authenticated(req,'backtest_reproduce',task_handler=save,permission='backtests.submit' if kind=='backtest' else 'prediction_backtests.submit')


@app.post('/api/v1/backtests/{run_id}/reproductions')
def reproduce_backtest(req: Request,run_id: UUID,body: Reproduction,idempotency_key: UUID=Header()):
    return reproduce_run(req,run_id,'backtest',idempotency_key)


@app.post('/api/v1/prediction-backtests/{run_id}/reproductions')
def reproduce_prediction_backtest(req: Request,run_id: UUID,body: Reproduction,idempotency_key: UUID=Header()):
    return reproduce_run(req,run_id,'prediction_backtest',idempotency_key)


@app.post('/api/v1/backtests/{run_id}/cancel')
def cancel_versioned_backtest(req: Request,run_id: UUID,body: Cancel):
    def save(db,space,user):
        try: versioned_runs.read(db,space,user,run_id,'backtest')
        except ValueError as error: return m3b_error(req,error)
        outcome=tasks.cancel(db,space,user,run_id,body.reason)
        if outcome=='terminal': return reply(req,status=409,code='TASK_TERMINAL')
        audit(db,req,'backtest_cancelled',user,space)
        return reply(req,dict(status=outcome),202 if outcome in ('cancel_requested','pending') else 200)
    return authenticated(req,'backtest_cancel',task_handler=save,permission='backtests.submit')


@app.post('/api/v1/backtest-comparisons')
def create_comparison(req: Request,body: backtest_comparisons.Comparison,idempotency_key: UUID=Header()):
    def save(db,space,user):
        try: payload,created=backtest_comparisons.create(db,space,user,idempotency_key,body)
        except ValueError as error: return m3b_error(req,error)
        if created: audit(db,req,'comparison_created',user,space)
        return reply(req,payload,201 if created else 200)
    return authenticated(req,'comparison_create',task_handler=save,permission='comparisons.manage')


@app.get('/api/v1/backtest-comparisons')
def list_comparisons(req: Request,before: UUID | None=None,limit: int=Query(20,ge=1,le=50)):
    def lookup(db,space,user):
        try: return reply(req,backtest_comparisons.listing(db,space,user,before,limit))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'comparison_list',task_handler=lookup,permission='comparisons.manage')


def access_comparison(req,identifier,download=False):
    def lookup(db,space,user):
        try: payload=backtest_comparisons.get(db,space,user,identifier)
        except ValueError as error: return m3b_error(req,error)
        if download:
            return Response(strategy_versions.encoded(payload),media_type='application/json',
                            headers={'Content-Disposition':'attachment; filename="backtest-comparison.json"','Cache-Control':'no-store'})
        return reply(req,payload)
    return authenticated(req,'comparison_export' if download else 'comparison_read',task_handler=lookup,permission='comparisons.manage')


@app.get('/api/v1/backtest-comparisons/{comparison_id}')
def read_comparison(req: Request,comparison_id: UUID):
    return access_comparison(req,comparison_id)


@app.get('/api/v1/backtest-comparisons/{comparison_id}/export')
def export_comparison(req: Request,comparison_id: UUID):
    return access_comparison(req,comparison_id,True)


def joint_error(req,error):
    code=str(error)
    status=404 if code.endswith('_MISSING') else 422 if code.startswith('BUDGET_') or code in ('JOINT_AS_OF_MISMATCH','JOINT_DRAFT_SELECTION_INVALID') else 409
    return reply(req,status=status,code=code)


@app.get('/api/v1/joint-mappings')
def list_joint_mappings(req: Request):
    def lookup(db,space,user):
        try: return reply(req,dict(items=joint_screens.mappings(db,space)))
        except ValueError as error: return joint_error(req,error)
    return authenticated(req,'joint_mapping_read',task_handler=lookup,permission='joint.manage')


@app.post('/api/v1/joint-mappings')
def create_joint_mapping(req: Request,body: joint_screens.Mapping):
    def save(db,space,user):
        row,created=joint_screens.create_mapping(db,space,user,body)
        if created: audit(db,req,'joint_mapping_created',user,space)
        return reply(req,row,201 if created else 200)
    return authenticated(req,'joint_mapping_create',task_handler=save,permission='joint.mapping.manage')


@app.post('/api/v1/joint-screens/precheck')
def joint_precheck(req: Request,body: joint_screens.Input):
    def check(db,space,user):
        try: result=joint_screens.precheck(db,space,user,body)
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        audit(db,req,'joint_precheck',user,space)
        return reply(req,result)
    return authenticated(req,'joint_precheck',task_handler=check,permission='joint.manage')


@app.post('/api/v1/joint-screens')
def submit_joint_screen(req: Request,body: joint_screens.Submission,idempotency_key: UUID=Header()):
    def save(db,space,user):
        values=body.model_dump(exclude={'precheck_token'})
        try: task,created=joint_screens.submit(db,space,user,idempotency_key,body.precheck_token,joint_screens.Input(**values))
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        if created: audit(db,req,'joint_screen_submitted',user,space)
        return reply(req,joint_screens.read(db,space,user,task),202 if created else 200)
    return authenticated(req,'joint_screen_submit',task_handler=save,permission='joint.manage')


@app.get('/api/v1/joint-screens')
def list_joint_screens(req: Request,before: UUID | None=None,limit:int=Query(20,ge=1,le=50)):
    def lookup(db,space,user):
        rows=db.execute(text("SELECT t.id,t.status,t.created_at,r.payload,r.sha256 FROM tasks t JOIN joint_runs j ON j.task_id=t.id LEFT JOIN task_results r ON r.task_id=t.id WHERE t.workspace_id=:space AND t.owner_id=:user AND (CAST(:before AS uuid) IS NULL OR t.id<:before) ORDER BY t.id DESC LIMIT :limit"),dict(space=space,user=user,before=before,limit=limit))
        items=[]
        for r in rows:
            valid=True
            try: detail=joint_screens.read(db,space,user,r.id)
            except (ValueError,OSError): valid=False;detail=None
            items.append(dict(task_id=str(r.id),status=r.status,created_at=r.created_at.isoformat(),integrity_valid=valid,
                              phase='evaluating' if detail and r.status=='queued' and any(c['status'] not in joint_screens.TERMINAL for c in detail['children']) else r.status,
                              completion=detail['result']['completion'] if detail and detail['result'] else None,
                              can_cancel=r.status in ('queued','running')))
        return reply(req,dict(items=items,next_cursor=items[-1]['task_id'] if len(items)==limit else None))
    return authenticated(req,'joint_screen_list',task_handler=lookup,permission='joint.manage')


def access_joint_screen(req,identifier,download=False):
    def lookup(db,space,user):
        try: data=joint_screens.read(db,space,user,identifier)
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        if download:
            audit(db,req,'joint_screen_export',user,space)
            return Response(strategy_versions.encoded(data),media_type='application/json',headers={'Content-Disposition':'attachment; filename="joint-screen.json"','Cache-Control':'no-store'})
        return reply(req,data)
    return authenticated(req,'joint_screen_read',task_handler=lookup,permission='joint.manage')


@app.get('/api/v1/joint-screens/{task_id}')
def read_joint_screen(req: Request,task_id: UUID):
    return access_joint_screen(req,task_id)


@app.get('/api/v1/joint-screens/{task_id}/export')
def export_joint_screen(req: Request,task_id: UUID):
    return access_joint_screen(req,task_id,True)


@app.post('/api/v1/joint-screens/{task_id}/cancel')
def cancel_joint_screen(req: Request,task_id: UUID,body: Cancel):
    def save(db,space,user):
        try: status=joint_screens.cancel(db,space,user,task_id,body.reason)
        except ValueError as error: return joint_error(req,error)
        audit(db,req,'joint_screen_cancelled',user,space)
        return reply(req,dict(status=status),202 if status in ('cancel_requested','pending') else 200)
    return authenticated(req,'joint_screen_cancel',task_handler=save,permission='joint.manage')


@app.post('/api/v1/joint-screens/{task_id}/drafts')
def create_joint_draft(req: Request,task_id: UUID,body: joint_screens.Draft,idempotency_key: UUID=Header()):
    def save(db,space,user):
        try: draft,created=joint_screens.draft(db,space,user,task_id,idempotency_key,body)
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        if created: audit(db,req,'joint_draft_created',user,space)
        return reply(req,draft,201 if created else 200)
    return authenticated(req,'joint_draft_create',task_handler=save,permission='joint.manage')


@app.get('/api/v1/joint-drafts')
def list_joint_drafts(req: Request,before:UUID | None=None,limit:int=Query(20,ge=1,le=50)):
    def lookup(db,space,user):
        rows=db.execute(text('SELECT id,parent_id,created_at FROM joint_drafts WHERE workspace_id=:space AND owner_id=:user AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),dict(space=space,user=user,before=before,limit=limit))
        items=[]
        for r in rows:
            try: joint_screens.read_draft(db,space,user,r.id);valid=True
            except (ValueError,OSError): valid=False
            items.append(dict(id=str(r.id),parent_task_id=str(r.parent_id),created_at=r.created_at.isoformat(),executable=False,integrity_valid=valid))
        return reply(req,dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None))
    return authenticated(req,'joint_draft_list',task_handler=lookup,permission='joint.manage')


@app.get('/api/v1/joint-drafts/{draft_id}')
def read_joint_draft(req: Request,draft_id:UUID):
    def lookup(db,space,user):
        try: return reply(req,joint_screens.read_draft(db,space,user,draft_id))
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
    return authenticated(req,'joint_draft_read',task_handler=lookup,permission='joint.manage')


@app.get('/api/v1/joint-mappings/{mapping_id}')
def read_joint_mapping(req: Request,mapping_id:UUID):
    def lookup(db,space,user):
        try: return reply(req,joint_screens.mapping(db,space,mapping_id))
        except ValueError as error: return joint_error(req,error)
    return authenticated(req,'joint_mapping_read',task_handler=lookup,permission='joint.manage')


def paper_response(req,action,*,write=False,rules=False,download=False):
    def handle(db,space,user):
        try:
            with db.begin_nested():
                result,status=action(db,space,user)
                if write or download: audit(db,req,'paper_write' if write else 'paper_export',user,space)
        except ValueError as error:
            code=str(error)
            if not code.startswith(('PAPER_','IDEMPOTENCY_')): code='PAPER_INTEGRITY_FAILED'
            status=404 if code.endswith('_MISSING') else 422 if code in ('PAPER_INSUFFICIENT_CASH','PAPER_INSUFFICIENT_SELLABLE','PAPER_END_OF_DATA','PAPER_ORDER_LIMIT','PAPER_ACCOUNT_LIMIT') else 409
            return reply(req,status=status,code=code)
        if download:
            return Response(strategy_versions.encoded(result),media_type='application/json',headers={'Content-Disposition':'attachment; filename="paper-account.json"','Cache-Control':'no-store'})
        return reply(req,result,status)
    return authenticated(req,'paper',task_handler=handle,permission='paper.rules.manage' if rules else 'paper.manage')


@app.get('/api/v1/paper-rules')
def paper_rules(req:Request):
    def query(db,s,u):
        return dict(items=[paper.rule(db,s,i) for i in db.scalars(text('SELECT id FROM paper_rules WHERE workspace_id=:s ORDER BY created_at DESC,id LIMIT 50'),dict(s=s))]),200
    return paper_response(req,query)


@app.post('/api/v1/paper-rules')
def paper_create_rule(req:Request,body:paper.Rule):
    def save(db,s,u):
        result,created=paper.create_rule(db,s,u,body)
        return result,201 if created else 200
    return paper_response(req,save,write=True,rules=True)


@app.post('/api/v1/paper-accounts')
def paper_create_account(req:Request,body:paper.Account,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=paper.create_account(db,s,u,idempotency_key,body)
        return result,201 if created else 200
    return paper_response(req,save,write=True)


@app.get('/api/v1/paper-accounts')
def paper_accounts(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id,name FROM paper_accounts WHERE workspace_id=:s AND owner_id=:u AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),dict(s=s,u=u,before=before,limit=limit)):
            try: paper.read(db,s,u,row.id);valid=True
            except ValueError: valid=False
            items.append(dict(id=str(row.id),name=row.name,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return paper_response(req,query)


@app.get('/api/v1/paper-accounts/{account_id}')
def paper_account(req:Request,account_id:UUID):
    return paper_response(req,lambda db,s,u:(paper.read(db,s,u,account_id),200))


@app.get('/api/v1/paper-accounts/{account_id}/ledger')
def paper_ledger(req:Request,account_id:UUID,before:int|None=Query(None,ge=1,le=2147483647),limit:int=Query(50,ge=1,le=100)):
    return paper_response(req,lambda db,s,u:(paper.history(db,s,u,account_id,before,limit),200))


@app.get('/api/v1/paper-accounts/{account_id}/export')
def paper_export(req:Request,account_id:UUID):
    def query(db,s,u):
        report=paper.read(db,s,u,account_id)
        entries=db.execute(text('SELECT payload,sha256 FROM paper_ledger WHERE account_id=:id ORDER BY seq'),dict(id=account_id))
        report['ledger']=[dict(payload=r.payload,sha256=r.sha256) for r in entries]
        report['fills']=[dict(payload=r.payload,sha256=r.sha256) for r in db.execute(text('SELECT payload,sha256 FROM paper_fills WHERE account_id=:id ORDER BY session,id'),dict(id=account_id))]
        report['all_orders']=[dict(id=str(o.id),client_order_id=str(o.client_order_id),sequence=o.sequence,input_hash=o.input_hash,request=o.request,status=o.status,filled=o.filled,
                                  submitted_session=o.submitted_session,reserved_cash=paper.amount(o.reserved_cash)) for o in paper.orders(db,account_id)]
        account=paper.get(db,s,u,account_id)
        report['visible_history']=[b for b in account.snapshot['bars'] if b['date']<=report['as_of']]
        return report,200
    return paper_response(req,query,download=True)


@app.post('/api/v1/paper-accounts/{account_id}/orders')
def paper_order(req:Request,account_id:UUID,body:paper.Order,idempotency_key:UUID=Header()):
    def save(db,s,u):
        identifier,created=paper.submit_order(db,s,u,account_id,idempotency_key,body)
        return dict(order_id=identifier,account=paper.read(db,s,u,account_id)),201 if created else 200
    return paper_response(req,save,write=True)


@app.get('/api/v1/paper-accounts/{account_id}/orders')
def paper_order_history(req:Request,account_id:UUID,before:int|None=Query(None,ge=1,le=9223372036854775807),limit:int=Query(50,ge=1,le=100)):
    def query(db,s,u):
        paper.read(db,s,u,account_id)
        rows=db.execute(text('SELECT * FROM paper_orders WHERE account_id=:a AND (CAST(:before AS bigint) IS NULL OR sequence<:before) ORDER BY sequence DESC LIMIT :limit'),dict(a=account_id,before=before,limit=limit)).all()
        items=[dict(id=str(o.id),sequence=o.sequence,instrument=o.instrument,side=o.side,quantity=o.quantity,filled=o.filled,
                    limit_price=paper.amount(o.limit_price),tif=o.tif,status=o.status,reserved_cash=paper.amount(o.reserved_cash)) for o in rows]
        return dict(items=items,next_cursor=rows[-1].sequence if len(rows)==limit else None),200
    return paper_response(req,query)


class PaperCancel(BaseModel,extra='forbid'):
    pass


@app.post('/api/v1/paper-accounts/{account_id}/orders/{order_id}/cancel')
def paper_cancel(req:Request,account_id:UUID,order_id:UUID,body:PaperCancel):
    def save(db,s,u):
        paper.cancel_order(db,s,u,account_id,order_id)
        return paper.read(db,s,u,account_id),200
    return paper_response(req,save,write=True)


@app.post('/api/v1/paper-accounts/{account_id}/steps')
def paper_step(req:Request,account_id:UUID,body:paper.Step,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=paper.submit_step(db,s,u,account_id,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return paper_response(req,save,write=True)


def portfolio_response(req,action,write=False,download=False):
    def handle(db,s,u):
        try:
            with db.begin_nested():
                result,status=action(db,s,u)
                if write or download: audit(db,req,'portfolio_write' if write else 'portfolio_export',u,s)
        except (ValueError,OSError) as error:
            code=str(error)
            if not code.startswith(('PORTFOLIO_','PAPER_','JOINT_','IDEMPOTENCY_')): code='PORTFOLIO_INTEGRITY'
            status=404 if code.endswith('_MISSING') or code=='PORTFOLIO_MISSING' else 422 if code in ('PORTFOLIO_WEIGHT_LIMIT','PORTFOLIO_LIMIT','PORTFOLIO_VERSION_LIMIT','PORTFOLIO_SOURCE_SELECTION_INVALID','PORTFOLIO_CROSS_DATASET_ACK_REQUIRED') else 409
            return reply(req,status=status,code=code)
        if download: return Response(strategy_versions.encoded(result),media_type='application/json',headers={'Content-Disposition':'attachment; filename="rebalance-plan.json"','Cache-Control':'no-store'})
        return reply(req,result,status)
    return authenticated(req,'portfolios',task_handler=handle,permission='portfolios.manage')


@app.post('/api/v1/portfolios')
def create_portfolio(req:Request,body:portfolios.Portfolio,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.create(db,s,u,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)


@app.get('/api/v1/portfolios')
def list_portfolios(req:Request):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id,name,account_id FROM portfolios WHERE workspace_id=:s AND owner_id=:u ORDER BY created_at DESC,id LIMIT 20'),dict(s=s,u=u)):
            try: portfolios.describe(db,s,u,row.id);valid=True
            except (ValueError,OSError): valid=False
            items.append(dict(id=str(row.id),name=row.name,account_id=str(row.account_id),integrity_valid=valid))
        return dict(items=items),200
    return portfolio_response(req,query)


@app.get('/api/v1/portfolios/{portfolio_id}')
def read_portfolio(req:Request,portfolio_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.describe(db,s,u,portfolio_id),200))


@app.post('/api/v1/portfolios/{portfolio_id}/targets')
def create_portfolio_target(req:Request,portfolio_id:UUID,body:portfolios.Target,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.create_target(db,s,u,portfolio_id,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)


@app.get('/api/v1/portfolios/{portfolio_id}/targets')
def list_portfolio_targets(req:Request,portfolio_id:UUID):
    def query(db,s,u):
        portfolios.get(db,s,u,portfolio_id)
        items=[]
        for row in db.execute(text('SELECT id,ordinal FROM portfolio_targets WHERE portfolio_id=:id ORDER BY ordinal DESC LIMIT 50'),dict(id=portfolio_id)):
            try: v=portfolios.target(db,s,u,row.id);valid=True
            except (ValueError,OSError): v=None;valid=False
            items.append(dict(id=str(row.id),ordinal=row.ordinal,integrity_valid=valid,version=v))
        return dict(items=items),200
    return portfolio_response(req,query)


@app.get('/api/v1/portfolio-targets/{target_id}')
def read_portfolio_target(req:Request,target_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.target(db,s,u,target_id),200))


@app.post('/api/v1/portfolios/{portfolio_id}/plans')
def create_rebalance_plan(req:Request,portfolio_id:UUID,body:portfolios.Proposal,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.create_plan(db,s,u,portfolio_id,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)


@app.get('/api/v1/portfolios/{portfolio_id}/plans')
def list_rebalance_plans(req:Request,portfolio_id:UUID,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    def query(db,s,u):
        portfolios.get(db,s,u,portfolio_id);items=[]
        rows=db.execute(text('SELECT id FROM rebalance_plans WHERE portfolio_id=:p AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),dict(p=portfolio_id,before=before,limit=limit))
        for row in rows:
            try: v=portfolios.read_plan(db,s,u,row.id);valid=True
            except (ValueError,OSError): v=None;valid=False
            items.append(dict(id=str(row.id),status=v['status'] if v else 'invalid',integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return portfolio_response(req,query)


@app.get('/api/v1/rebalance-plans/{plan_id}')
def read_rebalance_plan(req:Request,plan_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.read_plan(db,s,u,plan_id),200))


@app.get('/api/v1/rebalance-plans/{plan_id}/export')
def export_rebalance_plan(req:Request,plan_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.read_plan(db,s,u,plan_id),200),download=True)


@app.post('/api/v1/rebalance-plans/{plan_id}/confirm')
def confirm_rebalance_plan(req:Request,plan_id:UUID,body:portfolios.Confirmation,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.confirm(db,s,u,plan_id,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)


def m4c_response(req,action,write=False,news=False,download=False):
    def handle(db,s,u):
        try:
            with db.begin_nested():
                result,status=action(db,s,u)
                if write or download: audit(db,req,'news_alert_write' if write else 'news_alert_export',u,s)
        except (ValueError,OSError) as error:
            code=str(error)
            if not code.startswith(('NEWS_','ALERT_','NOTIFICATION_','PAPER_','IDEMPOTENCY_')): code='M4C_INTEGRITY_FAILED'
            status=404 if code.endswith('_MISSING') else 422 if code in ('NEWS_AS_OF_INVALID','ALERT_RULE_LIMIT','ALERT_VERSION_LIMIT','ALERT_ACCOUNT_MISMATCH') else 409
            return reply(req,status=status,code=code)
        if download: return Response(strategy_versions.encoded(result),media_type='application/json',headers={'Content-Disposition':'attachment; filename="news-alert-evidence.json"','Cache-Control':'no-store'})
        return reply(req,result,status)
    return authenticated(req,'news_alerts',task_handler=handle,permission='news.manage' if news else 'alerts.manage')


@app.post('/api/v1/news-imports')
def import_synthetic_news(req:Request,body:news_alerts.Import,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=news_alerts.submit_import(db,s,u,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return m4c_response(req,save,True,True)


@app.get('/api/v1/news')
def list_news(req:Request,as_of:datetime|None=None,instrument:str|None=Query(None,pattern=r'^(SYNTH_[0-3]|CN:(SH|SZ):\d{6})$'),
              label:Literal['positive','negative','mixed','unassessed']|None=None,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    return m4c_response(req,lambda db,s,u:(news_alerts.news(db,s,u,as_of,instrument,label,before,limit),200),news=True)


@app.get('/api/v1/news/topics')
def list_news_topics(req: Request, as_of: datetime | None = None):
    return m4c_response(req, lambda db, space, user: (
        news_alerts.topics(db, space, user, as_of), 200), news=True)


@app.get('/api/v1/news/{item_id}')
def read_news(req:Request,item_id:UUID,as_of:datetime|None=None):
    return m4c_response(req,lambda db,s,u:(news_alerts.item(db,s,u,item_id,as_of),200),news=True)


@app.get('/api/v1/news/{item_id}/export')
def export_news(req:Request,item_id:UUID,as_of:datetime|None=None):
    return m4c_response(req,lambda db,s,u:(news_alerts.item(db,s,u,item_id,as_of),200),news=True,download=True)


@app.post('/api/v1/alert-rules')
def create_alert_rule(req:Request,body:news_alerts.NewRule,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=news_alerts.create_rule(db,s,u,idempotency_key,body)
        return result,201 if created else 200
    return m4c_response(req,save,True)


@app.get('/api/v1/alert-rules')
def list_alert_rules(req:Request):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id,name FROM alert_rules WHERE workspace_id=:s AND owner_id=:u ORDER BY created_at DESC,id LIMIT 20'),dict(s=s,u=u)):
            try: value=news_alerts.describe_rule(db,s,u,row.id);valid=True
            except (ValueError,OSError): value=None;valid=False
            items.append(dict(id=str(row.id),name=row.name,rule=value,integrity_valid=valid))
        return dict(items=items),200
    return m4c_response(req,query)


@app.get('/api/v1/alert-rules/{rule_id}')
def read_alert_rule(req:Request,rule_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.describe_rule(db,s,u,rule_id),200))


@app.post('/api/v1/alert-rules/{rule_id}/versions')
def create_alert_version(req:Request,rule_id:UUID,body:news_alerts.Version,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=news_alerts.create_version(db,s,u,rule_id,idempotency_key,body)
        return result,201 if created else 200
    return m4c_response(req,save,True)


@app.put('/api/v1/alert-rules/{rule_id}/control')
def control_alert_rule(req:Request,rule_id:UUID,body:news_alerts.Control):
    return m4c_response(req,lambda db,s,u:(news_alerts.control(db,s,u,rule_id,body),200),True)


@app.post('/api/v1/alert-evaluations')
def create_alert_evaluation(req:Request,body:news_alerts.Evaluation,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=news_alerts.submit_evaluation(db,s,u,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return m4c_response(req,save,True)


@app.get('/api/v1/alert-evaluations')
def list_alert_evaluations(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT t.id,t.status FROM tasks t JOIN alert_evaluations e ON e.task_id=t.id WHERE t.workspace_id=:s AND t.owner_id=:u AND (CAST(:b AS uuid) IS NULL OR t.id<:b) ORDER BY t.id DESC LIMIT :limit'),dict(s=s,u=u,b=before,limit=limit)):
            try: news_alerts.read_evaluation(db,s,u,row.id);valid=True
            except (ValueError,OSError): valid=False
            items.append(dict(task_id=str(row.id),status=row.status,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['task_id'] if len(items)==limit else None),200
    return m4c_response(req,query)


@app.get('/api/v1/alert-evaluations/{task_id}')
def read_alert_evaluation(req:Request,task_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_evaluation(db,s,u,task_id),200))


@app.get('/api/v1/alert-evaluations/{task_id}/export')
def export_alert_evaluation(req:Request,task_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_evaluation(db,s,u,task_id),200),download=True)


@app.get('/api/v1/alerts')
def list_alerts(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50),unacknowledged:bool=False):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id FROM alerts WHERE workspace_id=:s AND owner_id=:u AND (NOT :unread OR acknowledged_at IS NULL) AND (CAST(:b AS uuid) IS NULL OR id<:b) ORDER BY id DESC LIMIT :limit'),dict(s=s,u=u,unread=unacknowledged,b=before,limit=limit)):
            try: value=news_alerts.read_alert(db,s,u,row.id);valid=True
            except (ValueError,OSError): value=None;valid=False
            items.append(dict(id=str(row.id),alert=value,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return m4c_response(req,query)


@app.get('/api/v1/alerts/{alert_id}')
def read_alert(req:Request,alert_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_alert(db,s,u,alert_id),200))


class M4CEmpty(BaseModel,extra='forbid'):
    pass


@app.post('/api/v1/alerts/{alert_id}/acknowledge')
def acknowledge_alert(req:Request,alert_id:UUID,body:M4CEmpty):
    return m4c_response(req,lambda db,s,u:(news_alerts.acknowledge(db,s,u,alert_id),200),True)


@app.post('/api/v1/notification-deliveries/{delivery_id}/retry')
def retry_notification(req:Request,delivery_id:UUID,body:news_alerts.Retry,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=news_alerts.retry_delivery(db,s,u,delivery_id,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return m4c_response(req,save,True)


@app.get('/api/v1/notifications')
def list_notifications(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50),unread:bool=False):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id FROM notifications WHERE workspace_id=:s AND owner_id=:u AND (NOT :unread OR read_at IS NULL) AND (CAST(:b AS uuid) IS NULL OR id<:b) ORDER BY id DESC LIMIT :limit'),dict(s=s,u=u,unread=unread,b=before,limit=limit)):
            try: value=news_alerts.read_notification(db,s,u,row.id);valid=True
            except (ValueError,OSError): value=None;valid=False
            items.append(dict(id=str(row.id),notification=value,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return m4c_response(req,query)


@app.get('/api/v1/notifications/{notification_id}')
def read_notification(req:Request,notification_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_notification(db,s,u,notification_id),200))


@app.post('/api/v1/notifications/{notification_id}/read')
def mark_notification_read(req:Request,notification_id:UUID,body:M4CEmpty):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_notification(db,s,u,notification_id,True),200),True)
