"""Research run admission and live or replayed report assembly."""
from hashlib import sha256
from decimal import Decimal
import json
from uuid import UUID, uuid5
from sqlalchemy import text
import analysis_prechecks as checks
import live_model_budget as live_budget
import model_replay
import research_budgets as budgets
import tasks


def submit(db,space,user,key,token,body):
    # Serialize same-workspace admission before inspecting idempotent submissions.
    budgets.lock(db,space)
    existing=db.execute(text("SELECT id,input_hash FROM tasks WHERE workspace_id=:space AND owner_id=:user AND operation='analysis' AND idempotency_key=:key"),dict(space=space,user=user,key=key)).first()
    if existing:
        _,fingerprint=checks.frozen(db,space,body)
        if existing.input_hash!=fingerprint:
            raise checks.AdmissionError('IDEMPOTENCY_CONFLICT')
        return str(existing.id),False
    reservation,inputs=checks.consume(db,space,user,token,body,key)
    fingerprint=sha256(json.dumps(inputs,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    task=db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
      VALUES (:space,:user,'analysis',NULL,:fingerprint,:key) RETURNING id"""),dict(space=space,user=user,key=key,fingerprint=fingerprint))
    db.execute(text('INSERT INTO analysis_runs VALUES (:task,:reservation,CAST(:inputs AS jsonb))'),dict(task=task,reservation=reservation,inputs=json.dumps(inputs)))
    tasks.enqueue(db,task,1)
    return str(task),True


def model_call_id(task,inputs,node_id=None):
    """Ledger key of one model call: the task id for the run's first model node, a derived id for later ones."""
    graph=(inputs.get('workflow') or {}).get('graph') or []
    model_nodes=[n['id'] for n in graph if n.get('kind')=='model']
    if node_id is None or not model_nodes or node_id==model_nodes[0]:
        return task
    if node_id not in model_nodes:
        raise ValueError('ENGINE_CONTRACT_FAILED')
    return uuid5(UUID(str(task)),node_id)


def model_call_ids(task,inputs):
    graph=(inputs.get('workflow') or {}).get('graph') or []
    nodes=[n['id'] for n in graph if n.get('kind')=='model'] or [None]
    return [model_call_id(task,inputs,node) for node in nodes]


def settle(db,task,succeeded):
    row=db.execute(text('SELECT t.workspace_id,t.attempt,r.reservation_id,r.inputs FROM analysis_runs r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id'),dict(id=task)).first()
    if row:
        actual = None
        if row.inputs.get('mode') == live_budget.LIVE_MODE:
            total = live_budget.actual_total(db, model_call_ids(task, row.inputs), row.attempt)
            # A failed run that already settled provider usage must keep its workspace charge too.
            if succeeded or Decimal(total) > 0:
                actual = total
        elif succeeded:
            actual = '0'
        budgets.finish_bounded(db,row.workspace_id,row.reservation_id,actual)
    else:
        import joint_screens
        joint_screens.settle(db,task,succeeded)


def replayed(db,task):
    """Recorded result for a replay run, verified against its immutable recording."""
    row=db.execute(text('SELECT t.workspace_id,r.inputs FROM analysis_runs r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id'),dict(id=task)).one()
    recording=model_replay.get(db,row.workspace_id,row.inputs['replay_recording_id'])
    return recording


def report(db,task,engine_result=None,workflow_execution=None,recording=None):
    row=db.execute(text('SELECT t.workspace_id,t.owner_id,r.inputs FROM analysis_runs r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id'),dict(id=task)).one()
    body=checks.Input(**{k:row.inputs[k] for k in checks.Input.model_fields if k in row.inputs})
    values,fingerprint=checks.frozen(db,row.workspace_id,body)
    if 'execution_mode' not in row.inputs:
        values.pop('execution_mode', None)
    if 'max_calls' not in row.inputs:
        values.pop('max_calls', None)
    fingerprint=sha256(json.dumps(values,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    expected=sha256(json.dumps(row.inputs,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if fingerprint!=expected:
        raise checks.AdmissionError('ANALYSIS_PRECHECK_MISMATCH')
    replay=body.mode==live_budget.REPLAY_MODE
    if replay:
        if recording is None or recording['id']!=row.inputs['replay_recording_id']:
            raise checks.AdmissionError('ENGINE_CONTRACT_FAILED')
        engine_result=recording['result'].get('engine_result')
        workflow_execution=recording['result'].get('workflow_execution')
    workflow=row.inputs.get('workflow')
    expected_engine_mode = 'deepseek_multi' if body.execution_mode == 'multi_agent' else live_budget.LIVE_MODE
    if body.workflow_version_id=='offline-evidence-v2':
        if (not engine_result or engine_result.get('commit')!=row.inputs['engine_commit']
                or engine_result.get('mode')!=expected_engine_mode):
            raise checks.AdmissionError('ENGINE_CONTRACT_FAILED')
    elif not workflow or workflow_execution is None:
        raise checks.AdmissionError('ENGINE_CONTRACT_FAILED')
    if replay:
        # Legacy recordings lack this field. Never enrich them with newer predictions.
        quant_link = recording['result'].get('quant_link')
    else:
        import quant_research_links
        quant_link = quant_research_links.build(
            db, row.workspace_id, str(body.instrument_id), row.inputs['as_of'],
            engine_result.get('answer') if isinstance(engine_result, dict) else None,
        )
        if engine_result and isinstance(engine_result.get('answer'), str):
            answer = engine_result['answer'].rstrip()
            prose, separator, _ = answer.rpartition('\n')
            if separator and prose.strip() and quant_research_links.structured_stance(answer):
                engine_result = {**engine_result, 'answer': prose.rstrip()}
        model_replay.record(db,row.workspace_id,'analysis',checks.replay_key(values),
                            dict(engine_result=engine_result,workflow_execution=workflow_execution,
                                 quant_link=quant_link),
                            model=row.inputs['provider_model'],source_task=task,user=row.owner_id)
    snap_ref=str(body.dataset_version_id) if body.dataset_version_id else 'pit_lake'
    facts=[dict(code='DATA_REFERENCE',snapshot_id=snap_ref,sha256=row.inputs['dataset_sha256'])]
    import bars as bars_mod
    import research_evidence
    if body.comparison:
        evidence = row.inputs['comparison_packet']
        facts.append(dict(code='PEER_COMPARISON', sha256=body.comparison.fingerprint))
    else:
        history=bars_mod.history(db,row.workspace_id,True,str(body.instrument_id),
                                 str(body.dataset_version_id) if body.dataset_version_id else None,
                                 'raw',None,body.as_of)
        evidence = {'bars': [], 'fundamental_disclosures': []}
        if history and history.get('items'):
            evidence, extra_facts = research_evidence.enrich_single_stock_evidence(
                db,row.workspace_id,str(body.instrument_id),history,row.inputs['as_of'])
            facts.extend(extra_facts)
    guard = None
    if engine_result:
        import ai_hallucination_guard
        guard = ai_hallucination_guard.verify_market_report(
            engine_result.get('answer') or '', evidence.get('bars') or [],
            symbol=evidence.get('instrument'), as_of=row.inputs['as_of'],
            financial_disclosures=evidence.get('fundamental_disclosures') or [],
        )
    uncertainties = [
        'HISTORICAL_AVAILABILITY_UNVERIFIED',
        'MODEL_CONCLUSIONS_REMAIN_UNVERIFIED_INFERENCES',
    ]
    if body.comparison:
        # The existing numerical verifier only checks the primary security.
        uncertainties.append('PEER_METRICS_REQUIRE_REVIEW')
    if guard and guard.get('unverifiable_citations'):
        uncertainties.append('UNVERIFIED_CITATIONS_REQUIRE_REVIEW')
    if guard and not guard.get('passed'):
        uncertainties.append('CITATION_GUARD_REQUIRES_REVIEW')
    out=dict(kind='live_research_report',schema_version=1,synthetic=False,
             engine='TradingAgents' if engine_result else 'model-workflow',
             engine_result=engine_result,
             external_calls=0 if replay else (engine_result.get('external_calls', 0) if engine_result else 0),
             currency='CNY', input_hash=expected,inputs=row.inputs,facts=facts,risks=[],
             uncertainties=uncertainties,recommendation=None,
             inferences=[engine_result['answer']] if engine_result else [],
             citations=guard.get('citations', []) if guard else [],
             citation_audit=guard,
             as_of=row.inputs['as_of'], data_hash=row.inputs['dataset_sha256'],
             model_version=dict(provider=row.inputs.get('provider'), model=row.inputs.get('provider_model'),
                                config_id=row.inputs.get('model_config_version_id')),
             capabilities=engine_result.get('capabilities') if engine_result else None,
             quant_link=quant_link,
             engine_version=dict(name='TradingAgents' if engine_result else 'model-workflow',
                                 commit=row.inputs.get('engine_commit'),
                                 workflow_id=body.workflow_version_id),
             report_status='guard_passed' if not body.comparison and guard and guard.get('passed') else 'review_required',
             reproducibility=dict(input_hash=expected, dataset_version_id=row.inputs.get('dataset_version_id'),
                                  dataset_sha256=row.inputs['dataset_sha256'],
                                  model_config_version_id=row.inputs.get('model_config_version_id'),
                                  engine_commit=row.inputs.get('engine_commit'),
                                  workflow_version_id=body.workflow_version_id,
                                  execution_mode=body.execution_mode, max_calls=body.max_calls))
    if guard:
        out['risks'] = guard['risks']
    if replay:
        out.update(actual_amount='0',estimated_peak_amount='0',replay=model_replay.provenance(recording),
                   original_amount=(engine_result or {}).get('estimated_peak_amount'))
    elif engine_result:
        out['estimated_peak_amount']=engine_result['estimated_peak_amount']
    if not replay:
        db.execute(text("""UPDATE research_tracking SET next_scan=now(), signal=NULL
            WHERE workspace_id=:space AND user_id=:owner AND instrument_id=:instrument"""),
            dict(space=row.workspace_id, owner=row.owner_id, instrument=body.instrument_id))
    if workflow:
        out['workflow_execution']=workflow_execution
        return out
    return out
