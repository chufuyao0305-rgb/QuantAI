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
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
import tasks
import snapshots
import market_reference
import bars
import watchlists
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


@app.get("/api/v1/tasks")
def list_tasks(req: Request):
    def listing(db, space, user):
        return reply(req, dict(workspace_id=str(space), items=tasks.read(db, space, user)))
    return authenticated(req, "tasks", task_handler=listing)


@app.get("/api/v1/tasks/{task_id}")
def get_task(req: Request, task_id: UUID):
    def detail(db, space, user):
        rows = tasks.read(db, space, user, task_id)
        if not rows:
            return reply(req, status=404, code="missing")
        events = db.execute(text("SELECT seq,attempt,type FROM task_events WHERE task_id=:id AND seq<=:seq ORDER BY seq"),
                            dict(id=task_id, seq=rows[0]["last_event_id"]))
        return reply(req, dict(**rows[0], events=[dict(row._mapping) for row in events]))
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


class Cancel(BaseModel, extra="forbid"):
    reason: Literal["user_request", "duplicate"]


@app.post("/api/v1/tasks/{task_id}/cancel")
def cancel_task(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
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
        rows = db.execute(text("""SELECT seq,attempt,type,created_at FROM task_events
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
                            type=row.type, payload={}, occurred_at=row.created_at.isoformat())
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
        task, created = tasks.submit(db, space, user, idempotency_key, None, body.source_id)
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


@app.get("/api/v1/instruments/{instrument_id}")
def instrument_detail(req: Request, instrument_id: UUID):
    def detail(db, space, user):
        rows = market_reference.instruments(db, space, sample_access(space), include_delisted=True,
                                           identity=instrument_id)
        return reply(req, rows[0]) if rows else reply(req, status=404, code="missing")
    return authenticated(req, "instrument", task_handler=detail, permission="snapshots.manage")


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

@app.post('/api/v1/data-syncs/online')
def online_sync(req: Request, body: OnlineSync, idempotency_key: UUID = Header()):
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    today=datetime.now(ZoneInfo('Asia/Shanghai')).date()
    if not today-timedelta(days=14)<=body.end_date<today:
        return reply(req,status=422,code='invalid')
    start=body.end_date-timedelta(days=13)
    def submit(db,space,user):
        if not sample_access(space): return reply(req,status=404,code='missing')
        if db.scalar(text("SELECT enabled FROM source_settings WHERE workspace_id=:space AND source_id='zhitu'"),dict(space=space)) is False:
            return reply(req,status=409,code='SOURCE_DISABLED')
        # Different date windows conflict under a reused key, never silently reuse inputs.
        existing=db.execute(text("SELECT o.*,t.idempotency_key FROM online_syncs o JOIN tasks t ON t.id=o.task_id WHERE t.workspace_id=:space AND t.owner_id=:user AND t.idempotency_key=:key"),dict(space=space,user=user,key=idempotency_key)).first()
        if existing:
            if existing.start_date!=start or existing.end_date!=body.end_date: return reply(req,status=409,code='IDEMPOTENCY_CONFLICT')
            return reply(req,dict(task_id=str(existing.task_id)),status=202)
        task,created=tasks.submit(db,space,user,idempotency_key,None,'zhitu')
        if not created: return reply(req,status=409,code='IDEMPOTENCY_CONFLICT')
        db.execute(text("INSERT INTO online_syncs(task_id,start_date,end_date) VALUES (:task,:start,:end)"),dict(task=task,start=start,end=body.end_date))
        audit(db,req,'online_sync',user,space)
        return reply(req,dict(task_id=str(task)),status=202)
    return authenticated(req,'sync',task_handler=submit,permission='snapshots.manage')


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
