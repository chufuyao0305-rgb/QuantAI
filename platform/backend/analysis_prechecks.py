"""Freeze approved snapshot and model inputs before research dispatch."""
from datetime import date
from hashlib import sha256
import json
import os
import secrets
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import text
import snapshots
import workflow_versions
import live_model_budget as live_budget
import research_budgets as budgets


WORKFLOWS = (
    {"id": "offline-evidence-v1", "engine": "evidence", "version": 1, "modes": ["offline_contract"]},
    {"id": "offline-evidence-v2", "engine": "TradingAgents", "version": 2,
     "modes": ["offline_contract", "deepseek_live"]},
)


class Input(BaseModel, extra='forbid'):
    instrument_id: UUID
    dataset_version_id: UUID | None = None
    model_config_version_id: UUID
    as_of: date
    language: Literal['zh','en'] = 'zh'
    workflow_version_id: str = Field(default='offline-evidence-v2', max_length=36)
    mode: Literal['offline_contract','deepseek_live'] = 'offline_contract'


class AdmissionError(ValueError):
    pass


def lake_bars_sha256(items: list[dict]) -> str:
    return sha256(json.dumps(items, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def frozen(db,space,body):
    model=db.execute(text('SELECT * FROM model_configs WHERE workspace_id=:space AND id=:id'),dict(space=space,id=body.model_config_version_id)).first()
    if model is None:
        raise AdmissionError('ANALYSIS_INPUT_MISSING')
    live=body.mode==live_budget.LIVE_MODE
    workflow = None
    if body.workflow_version_id not in {entry["id"] for entry in WORKFLOWS}:
        workflow = workflow_versions.get(db, space, body.workflow_version_id)
        if workflow is None:
            raise AdmissionError('ANALYSIS_INPUT_MISSING')
    live_graph = bool(workflow and workflow.get("graph") and workflow.get("allow_live") is True)
    if live and body.workflow_version_id != 'offline-evidence-v2' and not live_graph:
        raise AdmissionError('ANALYSIS_MODE_MISMATCH')
    if body.dataset_version_id is not None:
        row=db.execute(text(snapshots.QUERY+' AND s.id=:id AND alias.instrument_id=:instrument'),dict(space=space,id=body.dataset_version_id,instrument=body.instrument_id)).first()
        if row is None:
            raise AdmissionError('ANALYSIS_INPUT_MISSING')
        if row.source_id!='fixture' and (not live or str(space)!=os.environ.get('QUANTAI_ZHITU_WORKSPACE')):
            raise AdmissionError('ANALYSIS_DATA_NOT_AUTHORIZED')
        manifest,_=snapshots.verified(row)
        # Analyze the selected snapshot through its end date; historical availability is unverified.
        if body.as_of.isoformat()!=manifest['end_date']:
            raise AdmissionError('ANALYSIS_AS_OF_MISMATCH')
        dataset_sha256 = row.sha256
        is_synthetic = row.source_id == 'fixture'
    else:
        import bars as bars_mod
        history = bars_mod.history(db, space, True, body.instrument_id, None, 'raw', None, body.as_of)
        if not history or not history.get('items'):
            raise AdmissionError('ANALYSIS_INPUT_MISSING')
        dataset_sha256 = history.get('artifact_sha256') or lake_bars_sha256(history['items'])
        is_synthetic = history.get('source_id') == 'fixture'
    values=body.model_dump(mode='json')
    values.update(dataset_sha256=dataset_sha256,model_input_hash=model.input_hash,
                  price_version='offline-zero-v1',estimated_amount='0',currency='CNY',
                  synthetic=is_synthetic,available_at_verified=False)
    if workflow:
        values['workflow'] = workflow
        if workflow.get('graph'):
            from engines.tradingagents import COMMIT
            values.update(engine_commit=COMMIT, output_token_limit=model.max_output_tokens)
    if body.workflow_version_id=='offline-evidence-v2':
        values.update(engine_commit='1441337941cfca71085719daa1997cb3a4335694',output_token_limit=model.max_output_tokens)
    if live:
        model_nodes = len([n for n in (workflow or {}).get('graph', []) if n.get('kind') == 'model']) if live_graph else 1
        values.update(estimated_amount=str(live_budget.maximum_cost(model.max_output_tokens) * max(1, model_nodes)),
                      price_version=live_budget.PRICE_VERSION, provider_model=live_budget.MODEL)
    fingerprint=sha256(json.dumps(values,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return values,fingerprint


def precheck(db,space,user,body):
    values,fingerprint=frozen(db,space,body)
    if body.mode==live_budget.LIVE_MODE:
        try:
            live_budget.require_enabled()
            live_budget.check_available(db,values['output_token_limit'])
        except ValueError as error:
            raise AdmissionError(str(error)) from error
    policy=budgets.lock(db,space)
    if not policy:
        raise budgets.BudgetError('BUDGET_NOT_CONFIGURED')
    current=budgets.usage(db,space)
    from decimal import Decimal
    if current['active']>=policy.concurrency:
        raise budgets.BudgetError('BUDGET_CONCURRENCY')
    if Decimal(current['actual'])+Decimal(current['pending'])+Decimal(values['estimated_amount'])>policy.monthly_limit:
        raise budgets.BudgetError('BUDGET_EXCEEDED')
    token=secrets.token_urlsafe(32)
    db.execute(text("""INSERT INTO analysis_prechecks(token_hash,workspace_id,owner_id,input_hash,inputs,budget_version)
        VALUES (:token,:space,:user,:fingerprint,CAST(:inputs AS jsonb),:version)"""),
        dict(token=sha256(token.encode()).hexdigest(),space=space,user=user,fingerprint=fingerprint,
             inputs=json.dumps(values),version=policy.version))
    return dict(precheck_token=token,input_hash=fingerprint,inputs=values,expires_in_seconds=600,
                estimated_amount=values['estimated_amount'],currency='CNY',external_calls_enabled=body.mode==live_budget.LIVE_MODE,
                limitations=['no_historical_availability_proof','no_investment_analysis']+(['synthetic_contract_only'] if body.mode!='deepseek_live' else []))


def consume(db,space,user,token,body,key):
    """Internal submission hook: transaction caller must persist task or roll back."""
    policy=budgets.lock(db,space)
    row=db.execute(text("""SELECT * FROM analysis_prechecks WHERE token_hash=:token
      AND workspace_id=:space AND owner_id=:user AND expires_at>now() FOR UPDATE"""),
      dict(token=sha256(token.encode()).hexdigest(),space=space,user=user)).first()
    if not row or row.consumed_at is not None or not policy or row.budget_version!=policy.version:
        raise AdmissionError('ANALYSIS_PRECHECK_STALE')
    _,fingerprint=frozen(db,space,body)
    if fingerprint!=row.input_hash:
        raise AdmissionError('ANALYSIS_PRECHECK_MISMATCH')
    reservation,_=budgets.reserve(db,space,user,key,fingerprint,row.inputs['estimated_amount'],row.inputs['price_version'])
    db.execute(text('UPDATE analysis_prechecks SET consumed_at=now() WHERE token_hash=:token'),dict(token=row.token_hash))
    return reservation,row.inputs
