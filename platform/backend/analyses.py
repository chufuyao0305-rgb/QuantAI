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
    row=db.execute(text('SELECT t.workspace_id,r.reservation_id FROM analysis_runs r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id'),dict(id=task)).first()
    if row:
        budgets.finish(db,row.workspace_id,row.reservation_id,'0' if succeeded else None)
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
        return dict(kind='live_research_report',schema_version=1,synthetic=row.inputs['synthetic'],
                    engine='TradingAgents',engine_result=engine_result,external_calls=1,currency='CNY',
                    estimated_peak_amount=engine_result['estimated_peak_amount'],
                    input_hash=expected,inputs=row.inputs,
                    facts=[dict(code='DATA_REFERENCE',snapshot_id=str(body.dataset_version_id),sha256=row.inputs['dataset_sha256'])],
                    inferences=[engine_result['answer']],risks=[],uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'],recommendation=None)
    workflow = row.inputs.get("workflow")
    report = dict(kind='offline_research_report',schema_version=1,synthetic=True,
      engine='TradingAgents' if engine_result else 'deterministic-contract-scaffold',engine_result=engine_result,external_calls=0,actual_amount='0',currency='CNY',
      input_hash=expected,inputs=row.inputs,
      facts=[dict(code='SYNTHETIC_DATA_REFERENCE',snapshot_id=str(body.dataset_version_id),sha256=row.inputs['dataset_sha256'])],
      inferences=[],risks=['SYNTHETIC_ONLY','NOT_INVESTMENT_ANALYSIS'],
      uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'],recommendation=None)
    if workflow:
        report["engine"] = "offline-workflow"
        if workflow.get("graph") and workflow_execution is None:
            raise checks.AdmissionError("ENGINE_CONTRACT_FAILED")
        report["workflow_execution"] = workflow_execution or workflow_versions.execute(workflow, row.inputs)
    return report
