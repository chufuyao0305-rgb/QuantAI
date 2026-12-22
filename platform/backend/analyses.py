"""Offline report scaffold; deliberately no live model transport."""
from hashlib import sha256
import json
from sqlalchemy import text
import analysis_prechecks as checks
import research_budgets as budgets
import tasks
import workflow_versions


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


def settle(db,task,succeeded):
    row=db.execute(text('SELECT t.workspace_id,r.reservation_id,r.inputs FROM analysis_runs r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id'),dict(id=task)).first()
    if row:
        actual = None
        if succeeded:
            if row.inputs.get('mode') == 'deepseek_live':
                import live_model_budget as live_budget
                actual = live_budget.actual_amount(db, task) or '0'
            else:
                actual = '0'
        budgets.finish(db,row.workspace_id,row.reservation_id,actual)
    else:
        import joint_screens
        joint_screens.settle(db,task,succeeded)


def report(db,task,engine_result=None,workflow_execution=None):
    row=db.execute(text('SELECT t.workspace_id,r.inputs FROM analysis_runs r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id'),dict(id=task)).one()
    body=checks.Input(**{k:row.inputs[k] for k in checks.Input.model_fields})
    _,fingerprint=checks.frozen(db,row.workspace_id,body)
    expected=sha256(json.dumps(row.inputs,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if fingerprint!=expected:
        raise checks.AdmissionError('ANALYSIS_PRECHECK_MISMATCH')
    if body.workflow_version_id=='offline-evidence-v2' and (
        not engine_result or engine_result.get('commit')!=row.inputs['engine_commit']):
        raise checks.AdmissionError('ENGINE_CONTRACT_FAILED')
    if body.mode=='deepseek_live':
        if not engine_result or engine_result.get('mode')!='deepseek_live':
            raise checks.AdmissionError('ENGINE_CONTRACT_FAILED')
        import bars as bars_mod
        import research_evidence
        snap_ref = str(body.dataset_version_id) if body.dataset_version_id else 'pit_lake'
        facts = [dict(code='DATA_REFERENCE',snapshot_id=snap_ref,sha256=row.inputs['dataset_sha256'])]
        citation_audit = None
        history = bars_mod.history(db, row.workspace_id, True, str(body.instrument_id),
                                   str(body.dataset_version_id) if body.dataset_version_id else None,
                                   'raw', None, body.as_of)
        if history and history.get('items'):
            _, extra_facts = research_evidence.enrich_single_stock_evidence(
                db, row.workspace_id, str(body.instrument_id), history, row.inputs['as_of'])
            facts.extend(extra_facts)
            valid_dates = [str(b.get('date') or b.get('trade_date'))[:10] for b in history['items']]
            citation_audit = research_evidence.audit_citations(
                engine_result.get('answer', ''), valid_dates, row.inputs['as_of'])
        out = dict(kind='live_research_report',schema_version=1,synthetic=row.inputs['synthetic'],
                   engine='TradingAgents',engine_result=engine_result,external_calls=1,currency='CNY',
                   estimated_peak_amount=engine_result['estimated_peak_amount'],
                   input_hash=expected,inputs=row.inputs,
                   facts=facts,
                   inferences=[engine_result['answer']],risks=[],uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'],recommendation=None)
        if citation_audit is not None:
            out['citation_audit'] = citation_audit
        return out
    workflow = row.inputs.get("workflow")
    report = dict(kind='offline_research_report',schema_version=1,synthetic=True,
      engine='TradingAgents' if engine_result else 'deterministic-contract-scaffold',engine_result=engine_result,external_calls=0,actual_amount='0',currency='CNY',
      input_hash=expected,inputs=row.inputs,
      facts=[dict(code='SYNTHETIC_DATA_REFERENCE',snapshot_id=str(body.dataset_version_id) if body.dataset_version_id else 'pit_lake',sha256=row.inputs['dataset_sha256'])],
      inferences=[],risks=['SYNTHETIC_ONLY','NOT_INVESTMENT_ANALYSIS'],
      uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'],recommendation=None)
    if workflow:
        report["engine"] = "offline-workflow"
        if workflow.get("graph") and workflow_execution is None:
            raise checks.AdmissionError("ENGINE_CONTRACT_FAILED")
        report["workflow_execution"] = workflow_execution or workflow_versions.execute(workflow, row.inputs)
    return report
