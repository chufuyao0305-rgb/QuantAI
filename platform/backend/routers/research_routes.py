"""research routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.post("/api/v1/deepseek-evidence")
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
        if not data or data["source_id"] == "fixture" or not 1 <= len(data["items"]) <= 8:
            return reply(req, status=422, code="invalid")

        return data, space, user

    evidence = authenticated(req, "deepseek_evidence", task_handler=load_evidence, permission="snapshots.manage")
    if not isinstance(evidence, tuple):
        return evidence
    data, space, user = evidence
    call_id = uuid4()
    reservation_id = None
    try:
        deepseek_evidence.require_enabled()
        # Commit unified workspace + global safety-cap reservation before calling external provider.
        with engine.begin() as budget_db:
            reservation_id = research_budgets.reserve_live_call(
                budget_db, space, user, call_id, deepseek_evidence.OUTPUT_LIMIT,
                f"deepseek-evidence:{body.instrument_id}:{body.start}:{body.end}",
                source="deepseek_evidence",
            )
        report = deepseek_evidence.analyze(data)
        with engine.begin() as budget_db:
            amount = research_budgets.settle_live_call(
                budget_db, space, reservation_id, call_id,
                deepseek_evidence.usage_tokens(report), deepseek_evidence.OUTPUT_LIMIT)
    except deepseek_evidence.ProviderBilledError as exc:
        with engine.begin() as budget_db:
            research_budgets.settle_live_call(budget_db, space, reservation_id, call_id, exc.usage,
                                              deepseek_evidence.OUTPUT_LIMIT)
        return reply(req, status=502, code=str(exc))
    except ValueError as exc:
        with engine.begin() as budget_db:
            research_budgets.release_live_call(budget_db, space, reservation_id, call_id)
        code = str(exc)
        status = {
            "DEEPSEEK_DISABLED": 503,
            "LIVE_MODEL_BUDGET_EXCEEDED": 422,
            "BUDGET_EXCEEDED": 422,
            "BUDGET_CONCURRENCY": 422,
        }.get(code, 502)
        return reply(req, status=status, code=code)
    report.update(estimated_peak_amount=amount, currency="CNY", price_version=live_model_budget.PRICE_VERSION)
    with engine.begin() as db:
        audit(db, req, "deepseek_evidence_analyzed", user, space)
    return reply(req, report)

class MultiAgentResearchRequest(BaseModel, extra="forbid"):
    instrument_id: UUID
    as_of: date | None = None
    mode: Literal["deepseek_multi", "replay"] = "deepseek_multi"
    max_calls: int = Field(default=6, ge=2, le=8)

MULTI_AGENT_OUTPUT_LIMIT = 1536

@router.post("/api/v1/ai-research/multi-agent")
def run_multi_agent_research(req: Request, body: MultiAgentResearchRequest):
    import ai_hallucination_guard
    from engines import tradingagents
    import live_model_budget
    import research_evidence

    def prepare(db, space, user):
        authorized = sample_access(space)
        try:
            history = bars.history(db, space, authorized, body.instrument_id, None, "raw", None, body.as_of)
        except (ValueError, OSError, KeyError):
            return reply(req, status=409, code="ARTIFACT_INVALID")
        if not history or not history.get("items"):
            return reply(req, status=404, code="EVIDENCE_MISSING")
        as_of_iso = (body.as_of or date.fromisoformat(str(history["items"][-1]["trade_date"])[:10])).isoformat()
        evidence, _ = research_evidence.enrich_single_stock_evidence(db, space, body.instrument_id, history, as_of_iso)
        return evidence, space, user

    prepared = authenticated(req, "multi_agent_research", task_handler=prepare, permission="analyses.submit")
    if not isinstance(prepared, tuple):
        return prepared
    evidence, space, user = prepared
    import model_replay
    replay_key = model_replay.request_key("multi_agent", dict(
        evidence=evidence, max_calls=body.max_calls, output_limit=MULTI_AGENT_OUTPUT_LIMIT,
        engine_commit=tradingagents.COMMIT, model="deepseek-chat"))
    if body.mode == "replay":
        with engine.connect() as db:
            recording = model_replay.find(db, space, "multi_agent", replay_key)
        if recording is None:
            return reply(req, status=404, code="MULTI_AGENT_REPLAY_MISSING")
        result = dict(recording["result"], mode="replay", external_calls=0, actual_amount="0",
                      original_amount=recording["result"].get("actual_amount"), currency="CNY",
                      replay=model_replay.provenance(recording))
        with engine.begin() as db:
            audit(db, req, "multi_agent_research_replayed", user, space)
        return reply(req, result)
    call_id = uuid4()
    reservation_id = None
    try:
        live_model_budget.require_enabled()
        with engine.begin() as budget_db:
            reservation_id = research_budgets.reserve_live_call(
                budget_db, space, user, call_id, MULTI_AGENT_OUTPUT_LIMIT * body.max_calls,
                f"multi-agent:{body.instrument_id}:{evidence.get('as_of')}:{body.max_calls}",
                source="multi_agent_research",
            )
        result = tradingagents.run_multi_agent(
            lambda: True, evidence, output_limit=MULTI_AGENT_OUTPUT_LIMIT, max_calls=body.max_calls,
            timeout_seconds=55,
        )
        usage = result.get("usage") or {}
        with engine.begin() as budget_db:
            amount = research_budgets.settle_live_call(
                budget_db, space, reservation_id, call_id, usage, MULTI_AGENT_OUTPUT_LIMIT * body.max_calls,
            )
            result["actual_amount"] = amount
            result["currency"] = "CNY"
    except ValueError as exc:
        with engine.begin() as budget_db:
            research_budgets.release_live_call(budget_db, space, reservation_id, call_id)
        code = str(exc)
        status = {
            "DEEPSEEK_DISABLED": 503,
            "LIVE_MODEL_BUDGET_EXCEEDED": 422,
            "BUDGET_EXCEEDED": 422,
            "BUDGET_CONCURRENCY": 422,
        }.get(code, 502)
        return reply(req, status=status, code=code)
    result["hallucination_guard"] = ai_hallucination_guard.verify_market_report(
        result.get("answer") or "", evidence.get("bars") or [], symbol=evidence.get("instrument"),
        as_of=evidence.get("as_of"),
        financial_disclosures=evidence.get("fundamental_disclosures") or [],
    )
    result["citations"] = result["hallucination_guard"].get("citations", [])
    with engine.begin() as db:
        model_replay.record(db, space, "multi_agent", replay_key, result, model="deepseek-chat", user=user)
        audit(db, req, "multi_agent_research_completed", user, space)
    return reply(req, result)

@router.post('/api/v1/analyses/precheck')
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

@router.post('/api/v1/analyses')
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

@router.get('/api/v1/reports')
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

@router.get('/api/v1/reports/{report_id}')
def report_detail(req: Request, report_id: UUID):
    return access_report(req,report_id)

@router.get('/api/v1/reports/{report_id}/download')
def report_download(req: Request, report_id: UUID):
    return access_report(req,report_id,True)

@router.get('/api/v1/research-inputs')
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

@router.get('/api/v1/analyses')
def analysis_tasks(req: Request):
    def lookup(db,space,user):
        return reply(req,dict(items=tasks.read(db,space,user,operation='analysis')))
    return authenticated(req,'analysis_tasks',task_handler=lookup,permission='analyses.submit')

@router.post('/api/v1/analyses/{task_id}/cancel')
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

@router.get('/api/v1/research-summary')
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

@router.get('/api/v1/research-evidence/{snapshot_id}')
def research_evidence(req: Request,snapshot_id: UUID):
    def lookup(db,space,user):
        authorized=sample_access(space)
        row=db.execute(text(snapshots.QUERY+" AND s.id=:id AND (s.source_id='fixture' OR :authorized)"),dict(space=space,id=snapshot_id,authorized=authorized)).first()
        if row is None or row.instrument_id is None:
            return reply(req,status=404,code='missing')
        try:
            data=bars.history(db,space,authorized,row.instrument_id,snapshot_id,'raw',None,None)
        except (ValueError,OSError,KeyError):
            return reply(req,status=409,code='ARTIFACT_INVALID')
        return reply(req,data) if data else reply(req,status=404,code='missing')
    return authenticated(req,'research_evidence',task_handler=lookup,permission='analyses.submit')

@router.get('/api/v1/research-archive')
def research_archive(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text("""
            SELECT t.id AS task_id, t.status, t.created_at,
                   a.inputs->>'instrument_id' AS instrument_id, i.local_symbol, i.name,
                   a.inputs->>'as_of' AS as_of, a.inputs->>'focus' AS focus,
                   a.inputs->>'mode' AS mode, a.inputs->>'execution_mode' AS execution_mode,
                   CASE WHEN EXISTS (SELECT 1 FROM memberships m JOIN role_permissions p ON m.role=p.role
                       WHERE m.workspace_id=:space AND m.user_id=:owner AND p.permission='models.read')
                   THEN left(r.payload #>> '{inferences,0}', 320) END AS excerpt,
                   r.payload->>'report_status' AS review
            FROM tasks t JOIN analysis_runs a ON a.task_id=t.id
            LEFT JOIN instruments i ON i.workspace_id=t.workspace_id
                AND i.id=CAST(a.inputs->>'instrument_id' AS uuid)
            LEFT JOIN task_results r ON r.task_id=t.id
            WHERE t.workspace_id=:space AND t.owner_id=:owner AND t.operation='analysis'
            ORDER BY t.created_at DESC, t.id
        """), dict(space=space, owner=user)).mappings()
        return reply(req, dict(scope=f'{space}:{user}', items=[
            dict(row, task_id=str(row.task_id), created_at=row.created_at.isoformat()) for row in rows
        ]))
    return authenticated(req, 'analysis_tasks', task_handler=lookup, permission='analyses.submit')
