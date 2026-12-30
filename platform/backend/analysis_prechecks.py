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
import model_configs
import model_replay
import snapshots
import workflow_versions
import live_model_budget as live_budget
import research_budgets as budgets


WORKFLOWS = (
    {"id": "offline-evidence-v2", "engine": "TradingAgents", "version": 2,
     "modes": [live_budget.LIVE_MODE, live_budget.REPLAY_MODE]},
)
RETIRED_WORKFLOWS = ("offline-evidence-v1",)
ADMISSION_MODES = (live_budget.LIVE_MODE, live_budget.REPLAY_MODE)
REPLAY_KEY_FIELDS = ('instrument_id', 'dataset_version_id', 'as_of', 'language', 'workflow_version_id',
                     'dataset_sha256', 'workflow', 'engine_commit', 'output_token_limit', 'provider',
                     'provider_model', 'execution_mode', 'max_calls')
LEGACY_REPLAY_KEY_FIELDS = REPLAY_KEY_FIELDS[:-2]


class Comparison(BaseModel, extra='forbid'):
    instruments: list[UUID] = Field(min_length=2, max_length=12)
    periods: Literal[5, 20, 60, 120]
    fingerprint: str = Field(pattern='^[a-f0-9]{64}$')


class Input(BaseModel, extra='forbid'):
    comparison: Comparison | None = None
    instrument_id: UUID
    dataset_version_id: UUID | None = None
    model_config_version_id: UUID
    as_of: date
    language: Literal['zh','en'] = 'zh'
    workflow_version_id: str = Field(default='offline-evidence-v2', max_length=36)
    # offline_contract is accepted only so runs queued before its retirement fail with a clear code.
    mode: Literal['offline_contract','deepseek_live','replay'] = 'deepseek_live'
    execution_mode: Literal['single_agent', 'multi_agent'] = 'single_agent'
    focus: Literal['general','earnings','risk','trend'] = 'general'
    max_calls: int = Field(default=6, ge=2, le=8)


class AdmissionError(ValueError):
    pass


def lake_bars_sha256(items: list[dict]) -> str:
    return sha256(json.dumps(items, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def replay_key(values):
    key = {k: values.get(k) for k in REPLAY_KEY_FIELDS}
    if values.get('focus', 'general') != 'general':
        key['focus'] = values['focus']
    return model_replay.request_key('analysis', key)


def frozen(db,space,body):
    if body.mode not in ADMISSION_MODES:
        raise AdmissionError('ANALYSIS_MODE_RETIRED')
    if body.workflow_version_id in RETIRED_WORKFLOWS:
        raise AdmissionError('ANALYSIS_WORKFLOW_RETIRED')
    model=db.execute(text('SELECT * FROM model_configs WHERE workspace_id=:space AND id=:id'),dict(space=space,id=body.model_config_version_id)).first()
    if model is None:
        raise AdmissionError('ANALYSIS_INPUT_MISSING')
    if model_configs.is_legacy(model.provider):
        raise AdmissionError('MODEL_CONFIG_LEGACY')
    workflow = None
    if body.workflow_version_id not in {entry["id"] for entry in WORKFLOWS}:
        workflow = workflow_versions.get(db, space, body.workflow_version_id)
        if workflow is None:
            raise AdmissionError('ANALYSIS_INPUT_MISSING')
        if body.mode not in workflow["modes"]:
            raise AdmissionError('ANALYSIS_WORKFLOW_RETIRED')
    if body.comparison:
        import research_comparison
        packet = research_comparison.freeze_comparison(db, space, body)
        dataset_sha256 = lake_bars_sha256(packet)
    elif body.dataset_version_id is not None:
        row=db.execute(text(snapshots.QUERY+' AND s.id=:id AND alias.instrument_id=:instrument'),dict(space=space,id=body.dataset_version_id,instrument=body.instrument_id)).first()
        if row is None:
            raise AdmissionError('ANALYSIS_INPUT_MISSING')
        if row.source_id=='fixture':
            raise AdmissionError('ANALYSIS_DATA_SYNTHETIC')
        if str(space)!=os.environ.get('QUANTAI_ZHITU_WORKSPACE'):
            raise AdmissionError('ANALYSIS_DATA_NOT_AUTHORIZED')
        manifest,_=snapshots.verified(row)
        # Analyze the selected snapshot through its end date; historical availability is unverified.
        if body.as_of.isoformat()!=manifest['end_date']:
            raise AdmissionError('ANALYSIS_AS_OF_MISMATCH')
        dataset_sha256 = row.sha256
    else:
        import bars as bars_mod
        history = bars_mod.history(db, space, True, body.instrument_id, None, 'raw', None, body.as_of)
        if not history or not history.get('items'):
            raise AdmissionError('ANALYSIS_INPUT_MISSING')
        if history.get('source_id') == 'fixture':
            raise AdmissionError('ANALYSIS_DATA_SYNTHETIC')
        dataset_sha256 = history.get('artifact_sha256') or lake_bars_sha256(history['items'])
    values=body.model_dump(mode='json')
    if body.comparison:
        values['comparison_packet'] = packet
    else:
        values.pop('comparison', None)
    if body.focus == 'general':
        values.pop('focus')
    elif workflow:
        raise AdmissionError('ANALYSIS_WORKFLOW_INVALID')
    values.update(dataset_sha256=dataset_sha256,model_input_hash=model.input_hash,
                  provider=model.provider,provider_model=model.model,currency='CNY',
                  synthetic=False,available_at_verified=False)
    if workflow:
        from engines.tradingagents import COMMIT
        values.update(workflow=workflow, engine_commit=COMMIT, output_token_limit=model.max_output_tokens)
    if body.workflow_version_id=='offline-evidence-v2':
        values.update(engine_commit='1441337941cfca71085719daa1997cb3a4335694',output_token_limit=model.max_output_tokens)
    if body.execution_mode == 'multi_agent' and body.workflow_version_id != 'offline-evidence-v2':
        raise AdmissionError('ANALYSIS_EXECUTION_MODE_UNSUPPORTED')
    if body.mode==live_budget.LIVE_MODE:
        model_nodes = len([n for n in workflow['graph'] if n.get('kind') == 'model']) if workflow else 1
        call_count = body.max_calls if body.execution_mode == 'multi_agent' else 1
        values.update(estimated_amount=str(
            live_budget.maximum_cost(model.max_output_tokens * call_count,
                                     input_limit=live_budget.CONTEXT_TOKENS * call_count) * model_nodes),
                      price_version=live_budget.PRICE_VERSION)
    else:
        recording = model_replay.find(db, space, 'analysis', replay_key(values))
        if recording is None and not body.comparison and body.focus == 'general' and body.execution_mode == 'single_agent':
            legacy_key = model_replay.request_key(
                'analysis', {k: values.get(k) for k in LEGACY_REPLAY_KEY_FIELDS})
            recording = model_replay.find(db, space, 'analysis', legacy_key)
        if recording is None:
            raise AdmissionError('ANALYSIS_REPLAY_MISSING')
        values.update(estimated_amount='0', price_version='replay-zero-v1', replay_recording_id=recording['id'])
    fingerprint=sha256(json.dumps(values,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return values,fingerprint


def precheck(db,space,user,body):
    if model_configs.is_disabled(db,space,body.model_config_version_id):
        raise AdmissionError('MODEL_CONFIG_DISABLED')
    values,fingerprint=frozen(db,space,body)
    if body.mode==live_budget.LIVE_MODE:
        try:
            live_budget.require_enabled()
            call_count = body.max_calls if body.execution_mode == 'multi_agent' else 1
            live_budget.check_available(
                db, values['output_token_limit'] * call_count,
                input_limit=live_budget.CONTEXT_TOKENS * call_count)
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
    replay = body.mode == live_budget.REPLAY_MODE
    capabilities = dict(
        available=['price_history', 'ohlc', 'technical_summary'],
        data_domains=['point_in_time_price_history'],
        unsupported=['news', 'macro_series', 'ownership', 'filings'],
    )
    import bars as bars_mod
    if body.comparison:
        capabilities['available'].append('peer_comparison')
        history = None
    elif body.dataset_version_id is None:
        history = bars_mod.history(db, space, True, body.instrument_id, None, 'raw', None, body.as_of)
    else:
        history = bars_mod.history(db, space, True, body.instrument_id, body.dataset_version_id, 'raw', None, body.as_of)
    if history and history.get('items'):
        import research_evidence
        evidence, _ = research_evidence.enrich_single_stock_evidence(
            db, space, body.instrument_id, history, body.as_of.isoformat())
        if evidence.get('fundamental_disclosures'):
            capabilities['available'].append('financial_disclosures')
            capabilities['data_domains'].append('point_in_time_financials')
            capabilities['unsupported'].remove('filings')
    return dict(precheck_token=token,input_hash=fingerprint,inputs=values,expires_in_seconds=600,
                estimated_amount=values['estimated_amount'],currency='CNY',external_calls_enabled=not replay,
                capabilities=capabilities,
                limitations=['no_historical_availability_proof','no_investment_analysis']+(['replayed_recording'] if replay else []))


def consume(db,space,user,token,body,key):
    """Internal submission hook: transaction caller must persist task or roll back."""
    policy=budgets.lock(db,space)
    row=db.execute(text("""SELECT * FROM analysis_prechecks WHERE token_hash=:token
      AND workspace_id=:space AND owner_id=:user AND expires_at>now() FOR UPDATE"""),
      dict(token=sha256(token.encode()).hexdigest(),space=space,user=user)).first()
    if not row or row.consumed_at is not None or not policy or row.budget_version!=policy.version:
        raise AdmissionError('ANALYSIS_PRECHECK_STALE')
    if model_configs.is_disabled(db,space,body.model_config_version_id):
        raise AdmissionError('MODEL_CONFIG_DISABLED')
    _,fingerprint=frozen(db,space,body)
    if fingerprint!=row.input_hash:
        raise AdmissionError('ANALYSIS_PRECHECK_MISMATCH')
    reservation,_=budgets.reserve(db,space,user,key,fingerprint,row.inputs['estimated_amount'],row.inputs['price_version'])
    db.execute(text('UPDATE analysis_prechecks SET consumed_at=now() WHERE token_hash=:token'),dict(token=row.token_hash))
    return reservation,row.inputs
