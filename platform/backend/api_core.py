"""Shared API infrastructure split out of app.py (no routes here)."""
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

def set_cookie(response, name, value):
    response.set_cookie(name, value, secure=True, httponly=True, samesite="strict", max_age=28800)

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

class Summary(BaseModel, extra="forbid"):
    workspace_id: UUID
    days: Literal[1, 7, 30]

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

class Batch(BaseModel, extra="forbid"):
    workspace_id: UUID

class RetryTask(BaseModel, extra="forbid"):
    expected_attempt: int = Field(ge=1, le=3, strict=True)

class Cancel(BaseModel, extra="forbid"):
    reason: Literal["user_request", "duplicate"]

class DataSync(BaseModel, extra="forbid"):
    workspace_id: UUID
    source_id: Literal["fixture", "zhitu"]
    fixture_version: Literal["fixture-v1", "fixture-v2"] = "fixture-v1"

def sample_access(space):
    return str(space) == os.environ.get("QUANTAI_ZHITU_WORKSPACE")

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

class DeepSeekEvidenceInput(BaseModel, extra="forbid"):
    instrument_id: UUID
    snapshot_id: UUID
    start: date
    end: date
    price_basis: Literal["raw", "br"]

class GroupInput(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=64)
    workspace_id: UUID | None = None

class ItemInput(BaseModel, extra="forbid"):
    note: str = Field(default="", max_length=500)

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
    return authenticated(req, "watchlists", task_handler=change, permission="watchlists.manage")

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

class MemberRole(BaseModel):
    role: Literal["admin", "researcher", "viewer"]
    expected_role: Literal["admin", "researcher", "viewer"]

class MemberAdd(BaseModel):
    login: str = Field(min_length=1, max_length=128)
    role: Literal["admin", "researcher", "viewer"] = "viewer"

class LocalUser(BaseModel):
    """Create a local account and add it to the current workspace. No email invite."""
    login: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=12, max_length=256)
    role: Literal["admin", "researcher", "viewer"] = "viewer"

class SourceSetting(BaseModel):
    enabled: bool
    expected_version: int = Field(ge=0)

class OnlineSync(BaseModel, extra="forbid"):
    end_date: date
    start_date: date | None = None
    provider_code: str | None = Field(default=None, pattern=snapshots.ZHITU_CODE_PATTERN)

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

def available_workflows(db, space):
    selected = db.scalar(text("SELECT workflow_id FROM workspace_analysis_workflows WHERE workspace_id=:space"),
                         dict(space=space))
    if selected in analysis_prechecks.RETIRED_WORKFLOWS:
        selected = None
    return {"items": [*analysis_prechecks.WORKFLOWS, *workflow_versions.list_for_workspace(db, space)], "active": selected or "offline-evidence-v2"}

class PublishWorkflow(BaseModel, extra="forbid"):
    workflow_id: Literal["offline-evidence-v2"]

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

class AnalysisSubmit(analysis_prechecks.Input):
    precheck_token: str = Field(min_length=20,max_length=128)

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

class BacktestSubmit(BaseModel, extra='forbid'):
    strategy_id: UUID | None = None
    strategy_version_id: UUID | None = None
    engine: Literal["baseline", "qlib", "pit", "pit_lake"] = "baseline"
    pit_dataset_id: UUID | None = None
    lake_config: dict | None = None

    @model_validator(mode='after')
    def selection(self):
        if (self.strategy_id is None)==(self.strategy_version_id is None): raise ValueError('choose one strategy reference')
        if self.pit_dataset_id is not None and self.engine!='pit': raise ValueError('PIT_DATASET_NOT_ALLOWED')
        if self.lake_config is not None and self.engine!='pit_lake': raise ValueError('LAKE_CONFIG_NOT_ALLOWED')
        return self

class PredictionBacktestSubmit(BaseModel, extra='forbid'):
    prediction_id: UUID | None = None
    strategy_version_id: UUID | None = None

    @model_validator(mode='after')
    def selection(self):
        if (self.prediction_id is None)==(self.strategy_version_id is None): raise ValueError('choose one prediction or strategy version')
        return self

def m3b_error(req,error):
    code=str(error)
    status=404 if code.endswith('_MISSING') else (422 if code in ('RUN_NOT_SUCCEEDED','STRATEGY_PARAMETERS_INVALID','STRATEGY_TYPE_MISMATCH') else 409)
    return reply(req,status=status,code=code)

def read_backtest_run(req,run_id,kind):
    def lookup(db,space,user):
        try: return reply(req,versioned_runs.read(db,space,user,run_id,kind))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'backtest_run_read',task_handler=lookup,permission='backtests.submit' if kind=='backtest' else 'prediction_backtests.submit')

class Reproduction(BaseModel,extra='forbid'):
    pass

def reproduce_run(req,run_id,kind,key):
    def save(db,space,user):
        try: task,created=versioned_runs.reproduce(db,space,user,run_id,key,kind)
        except ValueError as error: return m3b_error(req,error)
        if created: audit(db,req,'backtest_reproduced',user,space)
        return reply(req,tasks.read(db,space,user,task)[0],202 if created else 200)
    return authenticated(req,'backtest_reproduce',task_handler=save,permission='backtests.submit' if kind=='backtest' else 'prediction_backtests.submit')

def access_comparison(req,identifier,download=False):
    def lookup(db,space,user):
        try: payload=backtest_comparisons.get(db,space,user,identifier)
        except ValueError as error: return m3b_error(req,error)
        if download:
            return Response(strategy_versions.encoded(payload),media_type='application/json',
                            headers={'Content-Disposition':'attachment; filename="backtest-comparison.json"','Cache-Control':'no-store'})
        return reply(req,payload)
    return authenticated(req,'comparison_export' if download else 'comparison_read',task_handler=lookup,permission='comparisons.manage')

def joint_error(req,error):
    code=str(error)
    refused=('JOINT_AS_OF_MISMATCH','JOINT_DRAFT_SELECTION_INVALID','JOINT_INVALID_MODE','JOINT_MODE_RETIRED',
             'JOINT_REPLAY_MISSING','JOINT_DATA_SYNTHETIC','MODEL_CONFIG_LEGACY','MODEL_CONFIG_DISABLED')
    status=422 if code.startswith('BUDGET_') or code in refused else 404 if code.endswith('_MISSING') else 409
    return reply(req,status=status,code=code)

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

def paper_response(req,action,*,write=False,rules=False,download=False):
    def handle(db,space,user):
        try:
            with db.begin_nested():
                result,status=action(db,space,user)
                if write or download: audit(db,req,'paper_write' if write else 'paper_export',user,space)
        except ValueError as error:
            code=str(error)
            if not code.startswith(('PAPER_','IDEMPOTENCY_')): code='PAPER_INTEGRITY_FAILED'
            status=404 if code.endswith('_MISSING') else 422 if code in ('PAPER_INSUFFICIENT_CASH','PAPER_INSUFFICIENT_SELLABLE','PAPER_END_OF_DATA','PAPER_ORDER_LIMIT','PAPER_ACCOUNT_LIMIT','PAPER_UNSUPPORTED_INSTRUMENT','PAPER_PIT_DATASET_INVALID','PAPER_LIMIT_PRICE_BAND','PAPER_INSTRUMENT_HALTED','PAPER_ST_RESTRICTED','PAPER_FORWARD_REQUIRES_PIT','PAPER_SYNC_UNAVAILABLE','PAPER_MODE_NOT_FORWARD','PAPER_ASOF_MISMATCH','PAPER_SYNTHETIC_NOT_LIVE') else 409
            return reply(req,status=status,code=code)
        if download:
            return Response(strategy_versions.encoded(result),media_type='application/json',headers={'Content-Disposition':'attachment; filename="paper-account.json"','Cache-Control':'no-store'})
        return reply(req,result,status)
    return authenticated(req,'paper',task_handler=handle,permission='paper.rules.manage' if rules else 'paper.manage')

class PaperCancel(BaseModel,extra='forbid'):
    pass

def portfolio_response(req,action,write=False,download=False):
    def handle(db,s,u):
        try:
            with db.begin_nested():
                result,status=action(db,s,u)
                if write or download: audit(db,req,'portfolio_write' if write else 'portfolio_export',u,s)
        except (ValueError,OSError) as error:
            code=str(error)
            if not code.startswith(('PORTFOLIO_','PAPER_','JOINT_','IDEMPOTENCY_')): code='PORTFOLIO_INTEGRITY'
            status=404 if code.endswith('_MISSING') or code=='PORTFOLIO_MISSING' else 422 if code in ('PORTFOLIO_WEIGHT_LIMIT','PORTFOLIO_LIMIT','PORTFOLIO_VERSION_LIMIT','PORTFOLIO_SOURCE_SELECTION_INVALID','PORTFOLIO_CROSS_DATASET_ACK_REQUIRED','PORTFOLIO_UNSUPPORTED_INSTRUMENT') else 409
            return reply(req,status=status,code=code)
        if download: return Response(strategy_versions.encoded(result),media_type='application/json',headers={'Content-Disposition':'attachment; filename="rebalance-plan.json"','Cache-Control':'no-store'})
        return reply(req,result,status)
    return authenticated(req,'portfolios',task_handler=handle,permission='portfolios.manage')

def m4c_response(req,action,write=False,news=False,download=False):
    def handle(db,s,u):
        try:
            with db.begin_nested():
                result,status=action(db,s,u)
                if write or download: audit(db,req,'news_alert_write' if write else 'news_alert_export',u,s)
        except (ValueError,OSError) as error:
            code=str(error)
            if not code.startswith(('NEWS_','ALERT_','NOTIFICATION_','PAPER_','IDEMPOTENCY_')): code='M4C_INTEGRITY_FAILED'
            status=404 if code.endswith('_MISSING') else 422 if code in ('NEWS_AS_OF_INVALID','ALERT_RULE_LIMIT','ALERT_VERSION_LIMIT','ALERT_ACCOUNT_MISMATCH','ALERT_INSTRUMENT_MISMATCH') else 409
            return reply(req,status=status,code=code)
        if download: return Response(strategy_versions.encoded(result),media_type='application/json',headers={'Content-Disposition':'attachment; filename="news-alert-evidence.json"','Cache-Control':'no-store'})
        return reply(req,result,status)
    return authenticated(req,'news_alerts',task_handler=handle,permission='news.manage' if news else 'alerts.manage')

class M4CEmpty(BaseModel,extra='forbid'):
    pass

def _webhook_response(req, action, write=False):
    def handle(db, s, u):
        try:
            with db.begin_nested():
                result, status = action(db, s, u)
                if write:
                    audit(db, req, 'alert_webhook_write', u, s)
        except ValueError as error:
            code = str(error)
            status = 404 if code == 'WEBHOOK_MISSING' else 422 if code.startswith('WEBHOOK_') else 409
            return reply(req, status=status, code=code)
        return reply(req, result, status)
    return authenticated(req, 'alert_webhooks', task_handler=handle, permission='alerts.manage')
