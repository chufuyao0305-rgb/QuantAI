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
    started = False
    input_limit = live_model_budget.CONTEXT_TOKENS * body.max_calls
    try:
        live_model_budget.require_enabled()
        with engine.begin() as budget_db:
            reservation_id = research_budgets.reserve_live_call(
                budget_db, space, user, call_id, MULTI_AGENT_OUTPUT_LIMIT * body.max_calls,
                f"multi-agent:{body.instrument_id}:{evidence.get('as_of')}:{body.max_calls}",
                input_limit=input_limit, source="multi_agent_research",
            )
        started = True
        result = tradingagents.run_multi_agent(
            lambda: True, evidence, output_limit=MULTI_AGENT_OUTPUT_LIMIT, max_calls=body.max_calls,
            timeout_seconds=55,
        )
        usage = result.get("usage") or {}
        with engine.begin() as budget_db:
            amount = research_budgets.settle_live_call(
                budget_db, space, reservation_id, call_id, usage, MULTI_AGENT_OUTPUT_LIMIT * body.max_calls,
                input_limit=input_limit,
            )
            result["actual_amount"] = amount
            result["currency"] = "CNY"
    except ValueError as exc:
        if started:
            # Calls already issued may be billed; keep the conservative peak charge in both ledgers.
            with engine.begin() as budget_db:
                research_budgets.settle_live_call(
                    budget_db, space, reservation_id, call_id, {}, MULTI_AGENT_OUTPUT_LIMIT * body.max_calls,
                    input_limit=input_limit,
                )
        elif reservation_id is not None:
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

def _can_read_reports(db, space, user):
    return bool(db.scalar(text("""SELECT EXISTS(SELECT 1 FROM memberships m JOIN role_permissions p ON p.role=m.role
        WHERE m.workspace_id=:space AND m.user_id=:user AND p.permission='models.read')"""),
        dict(space=space, user=user)))


@router.get('/api/v1/analyses')
def analysis_tasks(req: Request):
    def lookup(db,space,user):
        rows=tasks.read(db,space,user,operation='analysis')
        if not _can_read_reports(db,space,user):
            # Listing requires only analyses.submit; report bodies stay behind models.read.
            for row in rows:
                row['result']=None
        return reply(req,dict(items=rows))
    return authenticated(req,'analysis_tasks',task_handler=lookup,permission='analyses.submit')

@router.get('/api/v1/analyses/{task_id}')
def analysis_task_detail(req: Request, task_id: UUID):
    def detail(db,space,user):
        rows=tasks.read(db,space,user,task_id,operation='analysis')
        if not rows:
            return reply(req,status=404,code='missing')
        if not _can_read_reports(db,space,user):
            rows[0]['result']=None
        events=db.execute(text("SELECT seq,attempt,type,payload,created_at FROM task_events WHERE task_id=:id AND seq<=:seq ORDER BY seq"),
                          dict(id=task_id,seq=rows[0]['last_event_id']))
        return reply(req,dict(**rows[0],events=[dict(row._mapping,created_at=row.created_at.isoformat()) for row in events]))
    return authenticated(req,'analysis_task_detail',task_handler=detail,permission='analyses.submit')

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

class ResearchTrackingInput(BaseModel, extra='forbid'):
    expected_version: str | None = Field(default=None, max_length=48)
    date: str = Field(default='', max_length=10)
    note: str = Field(default='', max_length=500)

    @model_validator(mode='after')
    def valid_date(self):
        from datetime import datetime
        if self.expected_version and not datetime.fromisoformat(self.expected_version).tzinfo:
            raise ValueError('invalid version')
        if self.date and date.fromisoformat(self.date).isoformat() != self.date:
            raise ValueError('invalid date')
        return self


class ResearchTrackingImportItem(BaseModel, extra='forbid'):
    instrument_id: UUID
    date: str = Field(default='', max_length=10)
    note: str = Field(default='', max_length=500)


class ResearchTrackingImport(BaseModel, extra='forbid'):
    items: list[ResearchTrackingImportItem] = Field(default_factory=list, max_length=500)


def _tracking_item(row):
    return dict(
        instrument_id=str(row.instrument_id),
        date=row.review_date.isoformat() if row.review_date else '',
        note=row.note,
        updated_at=row.updated_at.isoformat(),
    )


@router.get('/api/v1/research-tracking')
def research_tracking(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text("""SELECT instrument_id, review_date, note, updated_at FROM research_tracking
            WHERE workspace_id=:space AND user_id=:user ORDER BY updated_at DESC, instrument_id"""),
            dict(space=space, user=user)).mappings()
        return reply(req, dict(scope=f'{space}:{user}', items=[_tracking_item(row) for row in rows]))
    return authenticated(req, 'research_tracking_read', task_handler=lookup, permission='analyses.submit')


@router.put('/api/v1/research-tracking/{instrument_id}')
def save_research_tracking(req: Request, instrument_id: UUID, body: ResearchTrackingInput):
    def save(db, space, user):
        exists = db.scalar(text('SELECT 1 FROM instruments WHERE id=:id AND workspace_id=:space'),
                           dict(id=instrument_id, space=space))
        if not exists:
            return reply(req, status=404, code='missing')
        params = dict(space=space, user=user, instrument=instrument_id,
                      review_date=date.fromisoformat(body.date) if body.date else None, note=body.note)
        if body.expected_version:
            query = """UPDATE research_tracking SET review_date=:review_date, note=:note,
                       signal=CASE WHEN review_date IS DISTINCT FROM :review_date THEN NULL ELSE signal END,
                       next_scan=now(),
                       updated_at=greatest(clock_timestamp(), updated_at + interval '1 microsecond')
                       WHERE workspace_id=:space AND user_id=:user AND instrument_id=:instrument
                         AND updated_at=CAST(:version AS timestamptz)"""
            params['version'] = body.expected_version
        else:
            query = """INSERT INTO research_tracking(workspace_id,user_id,instrument_id,review_date,note)
                       VALUES (:space,:user,:instrument,:review_date,:note) ON CONFLICT DO NOTHING"""
        row = db.execute(text(query + ' RETURNING instrument_id, review_date, note, updated_at'),
                         params).mappings().first()
        if row is None:
            return reply(req, status=409, code='TRACKING_CONFLICT')
        audit(db, req, 'research_tracking_saved', user, space)
        return reply(req, _tracking_item(row))
    return authenticated(req, 'research_tracking_save', task_handler=save, permission='analyses.submit')


@router.delete('/api/v1/research-tracking/{instrument_id}')
def delete_research_tracking(req: Request, instrument_id: UUID, expected_version: str | None = None):
    def remove(db, space, user):
        params = dict(space=space, user=user, instrument=instrument_id)
        query = """DELETE FROM research_tracking
            WHERE workspace_id=:space AND user_id=:user AND instrument_id=:instrument"""
        if expected_version is None:
            return reply(req, status=409, code='TRACKING_CONFLICT')
        from datetime import datetime
        try:
            params['version'] = datetime.fromisoformat(expected_version)
            if not params['version'].tzinfo:
                raise ValueError
        except ValueError:
            return reply(req, status=422, code='invalid')
        query += ' AND updated_at=:version'
        result = db.execute(text(query), params)
        if expected_version and not result.rowcount:
            return reply(req, status=409, code='TRACKING_CONFLICT')
        if result.rowcount:
            audit(db, req, 'research_tracking_deleted', user, space)
        return Response(status_code=204)
    return authenticated(req, 'research_tracking_delete', task_handler=remove, permission='analyses.submit')


@router.post('/api/v1/research-tracking/import')
def import_research_tracking(req: Request, body: ResearchTrackingImport):
    def run(db, space, user):
        owned = set(db.scalars(text('SELECT id FROM instruments WHERE workspace_id=:space'), dict(space=space)))
        imported = skipped = 0
        seen = set()
        for item in body.items:
            if item.instrument_id in seen or item.instrument_id not in owned:
                skipped += 1
                continue
            seen.add(item.instrument_id)
            try:
                review_date = date.fromisoformat(item.date) if item.date else None
            except ValueError:
                skipped += 1
                continue
            result = db.execute(text("""INSERT INTO research_tracking(workspace_id,user_id,instrument_id,review_date,note)
                VALUES (:space,:user,:instrument,:review_date,:note)
                ON CONFLICT (workspace_id,user_id,instrument_id) DO NOTHING"""),
                dict(space=space, user=user, instrument=item.instrument_id,
                     review_date=review_date, note=item.note))
            if result.rowcount:
                imported += 1
            else:
                skipped += 1
        if imported:
            audit(db, req, 'research_tracking_imported', user, space)
        return reply(req, dict(imported=imported, skipped=skipped))
    return authenticated(req, 'research_tracking_import', task_handler=run, permission='analyses.submit')


@router.get('/api/v1/research-archive')
def research_archive(req: Request, latest: bool = False, page: int | None = Query(None, ge=1),
                     page_size: int = Query(10, ge=1, le=50),
                     query: str | None = Query(None, max_length=100),
                     instrument_id: UUID | None = None):
    def lookup(db, space, user):
        conditions = ["t.workspace_id=:space", "t.owner_id=:owner", "t.operation='analysis'"]
        params = dict(space=space, owner=user)
        if instrument_id is not None:
            conditions.append("a.inputs->>'instrument_id'=:instrument")
            params['instrument'] = str(instrument_id)
        search = (query or '').strip().lower()
        if search:
            conditions.append("position(:search in lower(coalesce(i.local_symbol,'') || ' ' || coalesce(i.name,''))) > 0")
            params['search'] = search
        where = ' AND '.join(conditions)
        joins = """FROM tasks t JOIN analysis_runs a ON a.task_id=t.id
            LEFT JOIN instruments i ON i.workspace_id=t.workspace_id
                AND i.id=CAST(a.inputs->>'instrument_id' AS uuid)
            LEFT JOIN task_results r ON r.task_id=t.id"""
        distinct = "DISTINCT ON (a.inputs->>'instrument_id')" if latest else ''
        order_prefix = "a.inputs->>'instrument_id'," if latest else ''
        statement = f"""SELECT {distinct} t.id AS task_id, t.status, t.created_at,
                   a.inputs->>'instrument_id' AS instrument_id, i.local_symbol, i.name,
                   a.inputs->>'as_of' AS as_of, CASE WHEN a.inputs->'comparison' IS NOT NULL THEN 'comparison' ELSE a.inputs->>'focus' END AS focus,
                   a.inputs->>'mode' AS mode, a.inputs->>'execution_mode' AS execution_mode,
                   CASE WHEN EXISTS (SELECT 1 FROM memberships m JOIN role_permissions p ON m.role=p.role
                       WHERE m.workspace_id=:space AND m.user_id=:owner AND p.permission='models.read')
                   THEN left(r.payload #>> '{{inferences,0}}', 320) END AS excerpt,
                   r.payload->>'report_status' AS review
            {joins} WHERE {where} ORDER BY {order_prefix} t.created_at DESC, t.id"""
        if latest:
            statement = f'SELECT * FROM ({statement}) latest ORDER BY created_at DESC, task_id'
        if page is None:
            rows = db.execute(text(statement), params).mappings().all()
            total = len(rows)
        else:
            count = "count(DISTINCT a.inputs->>'instrument_id')" if latest else 'count(*)'
            total = db.scalar(text(f'SELECT {count} {joins} WHERE {where}'), params) or 0
            rows = db.execute(text(statement + ' LIMIT :limit OFFSET :offset'),
                              dict(params, limit=page_size, offset=(page - 1) * page_size)).mappings().all()
        stats = db.execute(text("""SELECT count(*) AS total,
                   count(DISTINCT a.inputs->>'instrument_id') AS instruments,
                   count(*) FILTER (WHERE t.status IN ('queued','running','cancel_requested','retry_wait')) AS active
            FROM tasks t JOIN analysis_runs a ON a.task_id=t.id
            WHERE t.workspace_id=:space AND t.owner_id=:owner AND t.operation='analysis'"""),
            dict(space=space, owner=user)).mappings().one()
        return reply(req, dict(scope=f'{space}:{user}', items=[
            dict(row, task_id=str(row.task_id), created_at=row.created_at.isoformat()) for row in rows
        ], total=total, page=page, page_size=page_size if page is not None else None,
            stats=dict(total=stats.total, instruments=stats.instruments, active=stats.active)))
    return authenticated(req, 'analysis_tasks', task_handler=lookup, permission='analyses.submit')


class ComparisonRequest(BaseModel, extra='forbid'):
    instruments: list[UUID] = Field(min_length=2, max_length=12)
    as_of: date
    periods: Literal[5, 20, 60, 120] = 20
    validation_periods: Literal[5, 20, 60] | None = None
    fingerprint: str | None = Field(default=None, pattern='^[a-f0-9]{64}$')


@router.post('/api/v1/research-comparison')
def research_comparison(req: Request, body: ComparisonRequest):
    import research_comparison as comparison

    def lookup(db, space, user):
        if len(set(body.instruments)) != len(body.instruments) or body.as_of > comparison.now_cn().date():
            return reply(req, status=422, code='invalid')
        data = comparison.compare(db, space, body.instruments, body.as_of, body.periods)
        if data is None:
            return reply(req, status=404, code='missing')
        data['fingerprint'] = comparison.fingerprint(data)
        if body.validation_periods is not None:
            if data['fingerprint'] != body.fingerprint:
                return reply(req, status=409, code='RESEARCH_SAMPLE_CHANGED')
            data['validation'] = comparison.validate_leaders(data, body.validation_periods)
        return reply(req, data)
    return authenticated(req, 'research_comparison', task_handler=lookup, permission='analyses.submit')


@router.get('/api/v1/research-tracking/{instrument_id}/review')
def research_review(req: Request, instrument_id: UUID):
    import research_comparison as comparison

    def lookup(db, space, user):
        result = comparison.review(db, space, user, instrument_id)
        if result is None:
            return reply(req, status=404, code='missing')
        return reply(req, result)
    return authenticated(req, 'research_review', task_handler=lookup, permission='analyses.submit')


@router.get('/api/v1/research-industries')
def research_industries(req: Request, as_of: date, industry: str | None = Query(None, max_length=100),
                        basis: Literal['sw_history','catalog'] = 'sw_history'):
    import research_comparison as comparison

    def lookup(db, space, user):
        if as_of > comparison.now_cn().date():
            return reply(req, status=422, code='invalid')
        if not db.scalar(text("""SELECT 1 FROM memberships m JOIN role_permissions p ON p.role=m.role
                WHERE m.workspace_id=:space AND m.user_id=:owner AND p.permission='market.read'"""),
                dict(space=space, owner=user)):
            return reply(req, status=403, code='forbidden')
        return reply(req, comparison.industry_catalog(db, space, as_of, industry, basis))
    return authenticated(req, 'research_industries', task_handler=lookup, permission='analyses.submit')


@router.get('/api/v1/research-reminders')
def research_reminders(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text("""SELECT w.instrument_id, i.local_symbol, i.name, w.signal
            FROM research_tracking w JOIN instruments i ON i.workspace_id=w.workspace_id AND i.id=w.instrument_id
            WHERE w.workspace_id=:space AND w.user_id=:owner AND w.signal IS NOT NULL
            AND w.seen_key IS DISTINCT FROM w.signal->>'key'
            ORDER BY w.review_date NULLS LAST, i.local_symbol"""), dict(space=space, owner=user))
        return reply(req, dict(items=[dict(instrument_id=str(r.instrument_id), code=r.local_symbol,
                                          name=r.name, **r.signal) for r in rows]))
    return authenticated(req, 'research_reminders', task_handler=lookup, permission='analyses.submit')


@router.post('/api/v1/research-reminders/{instrument_id}/read')
def read_research_reminder(req: Request, instrument_id: UUID, key: str = Query(pattern='^[0-9a-f]{64}$')):
    def mark(db, space, user):
        result = db.execute(text("""UPDATE research_tracking SET seen_key=:key
            WHERE workspace_id=:space AND user_id=:owner AND instrument_id=:instrument
            AND signal->>'key'=:key"""), dict(space=space, owner=user, instrument=instrument_id, key=key))
        if not result.rowcount:
            return reply(req, status=409, code='TRACKING_CONFLICT')
        return reply(req, dict(read=True))
    return authenticated(req, 'research_reminder_read', task_handler=mark, permission='analyses.submit')
