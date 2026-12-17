"""Bounded synthetic joint screening using existing tasks, budgets and engine adapter."""
from datetime import date,datetime,time,timezone,timedelta
from decimal import Decimal,ROUND_HALF_UP
import math
import secrets
from hashlib import sha256
from typing import Literal
from uuid import UUID,uuid4
from pathlib import Path

from pydantic import BaseModel,Field,field_validator
from sqlalchemy import text
import research_budgets as budgets
import prediction_backtests
import tasks
import live_model_budget as live_budget
from strategy_versions import digest,encoded

LABELS=('up_session','down_session','flat_session')
TERMINAL=('succeeded','failed','cancelled')
FORMULA='rank-percentile-weighted-label-v1'
TZ=timezone(timedelta(hours=8))


def engine_manifest():
    root=Path(__file__).resolve().parents[1]/'.tmp/m0-tradingagents/locked-14413379'
    script=Path(__file__).with_name('engines')/'tradingagents_offline.mjs'
    files={p.relative_to(root/'dist').as_posix():sha256(p.read_bytes()).hexdigest() for p in sorted((root/'dist').rglob('*.js'))}
    if not files: raise ValueError('JOINT_ENGINE_UNAVAILABLE')
    return dict(commit='1441337941cfca71085719daa1997cb3a4335694',
                script_sha256=sha256(script.read_bytes()).hexdigest(),adapter_sha256=sha256(script.with_name('tradingagents.py').read_bytes()).hexdigest(),
                dist_sha256=digest(files),dependency_lock_sha256=sha256((root/'package-lock.json').read_bytes()).hexdigest(),
                source_tree_sha256=sha256((root/'pinned-source-tree.json').read_bytes()).hexdigest() if (root/'pinned-source-tree.json').exists() else None)


class Mapping(BaseModel,extra='forbid'):
    name:str=Field(min_length=1,max_length=80)
    quant_weight:Decimal=Field(default=Decimal('0.8'),ge=0,le=1,max_digits=4,decimal_places=3,allow_inf_nan=False)
    up_session:int=Field(default=75,ge=0,le=100,strict=True)
    down_session:int=Field(default=25,ge=0,le=100,strict=True)
    flat_session:int=Field(default=50,ge=0,le=100,strict=True)

    @field_validator('name')
    @classmethod
    def name_valid(cls,value):
        if not value.strip() or any(ord(c)<32 for c in value): raise ValueError('invalid name')
        return value.strip()


class Input(BaseModel,extra='forbid'):
    prediction_id:UUID
    mapping_version_id:UUID
    model_config_version_id:UUID
    as_of:date
    candidate_limit:int=Field(default=3,ge=1,le=5,strict=True)
    language:Literal['zh','en']='zh'
    mode:Literal['offline_contract','deepseek_live']='offline_contract'


class Submission(Input):
    precheck_token:str=Field(min_length=20,max_length=100)


class Draft(BaseModel,extra='forbid'):
    instruments:list[str]=Field(min_length=1,max_length=5)


def create_mapping(db,space,user,body):
    config=dict(body.model_dump(mode='json'),formula_version=FORMULA,rounding='half_up_6_decimals',
                label_definition='synthetic_session_close_vs_open',origin='offline_contract_fixture')
    fingerprint=digest(config)
    row=db.execute(text('INSERT INTO joint_mappings(workspace_id,created_by,config,sha256) VALUES (:space,:user,CAST(:config AS jsonb),:hash) ON CONFLICT(workspace_id,sha256) DO NOTHING RETURNING id'),
                   dict(space=space,user=user,config=encoded(config),hash=fingerprint)).first()
    created=row is not None
    identifier=row.id if row else db.scalar(text('SELECT id FROM joint_mappings WHERE workspace_id=:space AND sha256=:hash'),dict(space=space,hash=fingerprint))
    return mapping(db,space,identifier),created


def mapping(db,space,identifier):
    row=db.execute(text('SELECT * FROM joint_mappings WHERE workspace_id=:space AND id=:id'),dict(space=space,id=identifier)).first()
    if row is None: raise ValueError('JOINT_MAPPING_MISSING')
    if digest(row.config)!=row.sha256: raise ValueError('JOINT_MAPPING_INTEGRITY_FAILED')
    return dict(id=str(row.id),config=row.config,sha256=row.sha256,created_at=row.created_at.isoformat())


def mappings(db,space):
    return [mapping(db,space,i) for i in db.scalars(text('SELECT id FROM joint_mappings WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'),dict(space=space))]


def frozen(db,space,body):
    config,row=prediction_backtests.evidence(db,space,body.prediction_id)
    chosen=mapping(db,space,body.mapping_version_id)
    model=db.execute(text('SELECT * FROM model_configs WHERE id=:id AND workspace_id=:space'),dict(id=body.model_config_version_id,space=space)).first()
    if model is None: raise ValueError('JOINT_MODEL_MISSING')
    model_data=dict(name=model.name,provider=model.provider,model=model.model,max_output_tokens=model.max_output_tokens)
    if model.provider!='offline-fixture' or digest(model_data)!=model.input_hash: raise ValueError('JOINT_MODEL_INTEGRITY_FAILED')
    day=body.as_of.isoformat()
    predictions=config['predictions']
    if max(p['datetime'] for p in predictions)!=day: raise ValueError('JOINT_AS_OF_MISMATCH')
    for p in predictions:
        expected=datetime.combine(date.fromisoformat(p['datetime']),time(15),TZ)
        if (datetime.fromisoformat(p['available_at'])!=expected or p['snapshot_version']!=config['snapshot_version']
            or p['model_sha256']!=config['model_sha256'] or p['feature_version']!=config['feature_version']
            or not math.isfinite(p['score'])):
            raise ValueError('JOINT_PREDICTION_LINEAGE_INVALID')
    today=sorted([p for p in predictions if p['datetime']==day],key=lambda p:(-p['score'],p['instrument']))
    if not today or len({p['instrument'] for p in today})!=len(today): raise ValueError('JOINT_COVERAGE_INVALID')
    bars=config['input_snapshot']['bars']
    universe={b['instrument_id'] for b in bars}
    if len(today)!=config['securities'] or {p['instrument'] for p in today}!=universe:
        raise ValueError('JOINT_COVERAGE_INVALID')
    candidates=[]
    for index,p in enumerate(today):
        visible=sorted([b for b in bars if b['instrument_id']==p['instrument'] and b['date']<=day],key=lambda b:b['date'])[-4:]
        if not visible or visible[-1]['date']!=day: raise ValueError('JOINT_COVERAGE_INVALID')
        quant_score=float(Decimal(100)*(len(today)-index-1)/(len(today)-1)) if len(today)>1 else 100.0
        quant_stance='bullish' if quant_score>=60.0 else 'bearish' if quant_score<=40.0 else 'neutral'
        evidence=dict(schema_version=1,instrument=p['instrument'],as_of=day,available_at=p['available_at'],
                      prediction_id=str(body.prediction_id),prediction_sha256=config['prediction_sha256'],
                      snapshot_version=config['snapshot_version'],
                      quant_context=dict(raw_score=p['score'],quant_rank=index+1,quant_score=quant_score,
                                         universe_size=len(today),quant_stance=quant_stance),
                      bars=visible)
        candidates.append(dict(instrument=p['instrument'],raw_score=p['score'],quant_rank=index+1,
                               quant_score=quant_score,quant_stance=quant_stance,
                               selected=index<body.candidate_limit,evidence=evidence,evidence_sha256=digest(evidence)))
    inputs=dict(request=body.model_dump(mode='json'),source=config,mapping=chosen,
                model=dict(id=str(model.id),sha256=model.input_hash,**model_data),candidates=candidates,
                engine=engine_manifest(),
                estimated_amount='0',price_version='offline-zero-v1',currency='CNY',external_calls_enabled=False,
                output_token_upper=sum(c['selected'] for c in candidates)*model.max_output_tokens)
    if body.mode==live_budget.LIVE_MODE:
        estimate=live_budget.maximum_cost(model.max_output_tokens)*sum(c['selected'] for c in candidates)
        inputs.update(estimated_amount=str(estimate),price_version=live_budget.PRICE_VERSION,
                      external_calls_enabled=True,provider_model=live_budget.MODEL)
    return inputs,digest(inputs)


def precheck(db,space,user,body):
    inputs,fingerprint=frozen(db,space,body)
    selected_count=sum(c['selected'] for c in inputs['candidates'])
    if body.mode==live_budget.LIVE_MODE:
        live_budget.require_enabled()
        live_budget.check_available(db,inputs['model']['max_output_tokens'],count=max(1,selected_count))
    policy=budgets.lock(db,space)
    if policy is None: raise budgets.BudgetError('BUDGET_NOT_CONFIGURED')
    usage=budgets.usage(db,space)
    if usage['active']>=policy.concurrency: raise budgets.BudgetError('BUDGET_CONCURRENCY')
    if Decimal(usage['actual'])+Decimal(usage['pending'])+Decimal(inputs['estimated_amount'])>policy.monthly_limit: raise budgets.BudgetError('BUDGET_EXCEEDED')
    token=secrets.token_urlsafe(32)
    db.execute(text('INSERT INTO joint_prechecks(token_hash,workspace_id,owner_id,input_hash,inputs,budget_version) VALUES (:token,:space,:user,:hash,CAST(:inputs AS jsonb),:version)'),
               dict(token=sha256(token.encode()).hexdigest(),space=space,user=user,hash=fingerprint,inputs=encoded(inputs),version=policy.version))
    return dict(precheck_token=token,expires_in_seconds=600,input_hash=fingerprint,
                candidates=[{k:v for k,v in c.items() if k not in ('evidence','evidence_sha256')} for c in inputs['candidates']],
                mapping=inputs['mapping'],
                as_of=body.as_of.isoformat(),candidate_count=sum(c['selected'] for c in inputs['candidates']),
                estimated_amount=inputs['estimated_amount'],currency='CNY',output_token_upper=inputs['output_token_upper'],external_calls_enabled=inputs['external_calls_enabled'])


def submit(db,space,user,key,token,body):
    policy=budgets.lock(db,space)
    inputs,fingerprint=frozen(db,space,body)
    previous=db.execute(text("SELECT id,input_hash FROM tasks WHERE workspace_id=:space AND owner_id=:user AND operation='joint_screen' AND idempotency_key=:key"),dict(space=space,user=user,key=key)).first()
    if previous:
        if previous.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(previous.id),False
    row=db.execute(text('SELECT * FROM joint_prechecks WHERE token_hash=:token AND workspace_id=:space AND owner_id=:user AND expires_at>now() FOR UPDATE'),dict(token=sha256(token.encode()).hexdigest(),space=space,user=user)).first()
    if not row or row.consumed_at or policy is None or row.budget_version!=policy.version: raise ValueError('JOINT_PRECHECK_STALE')
    if row.input_hash!=fingerprint or digest(row.inputs)!=fingerprint: raise ValueError('JOINT_PRECHECK_MISMATCH')
    # Capacity is rechecked now; actual per-child reservations happen on dispatch.
    usage=budgets.usage(db,space)
    if usage['active']>=policy.concurrency: raise budgets.BudgetError('BUDGET_CONCURRENCY')
    if Decimal(usage['actual'])+Decimal(usage['pending'])+Decimal(inputs['estimated_amount'])>policy.monthly_limit: raise budgets.BudgetError('BUDGET_EXCEEDED')
    parent=db.scalar(text("INSERT INTO tasks(workspace_id,owner_id,operation,input_hash,idempotency_key) VALUES (:space,:user,'joint_screen',:hash,:key) RETURNING id"),dict(space=space,user=user,hash=fingerprint,key=key))
    db.execute(text('INSERT INTO joint_runs VALUES (:id,CAST(:inputs AS jsonb),:hash)'),dict(id=parent,inputs=encoded(inputs),hash=fingerprint))
    db.execute(text("INSERT INTO task_attempts(task_id,attempt,status) VALUES (:id,1,'queued')"),dict(id=parent))
    tasks.event(db,parent,1,'queued')
    for candidate in inputs['candidates']:
        if not candidate['selected']: continue
        child=db.scalar(text("INSERT INTO tasks(workspace_id,owner_id,operation,input_hash,idempotency_key) VALUES (:space,:user,'joint_evaluate',:hash,:key) RETURNING id"),dict(space=space,user=user,hash=candidate['evidence_sha256'],key=uuid4()))
        db.execute(text('INSERT INTO joint_children(task_id,parent_id,position,evidence,sha256) VALUES (:id,:parent,:n,CAST(:evidence AS jsonb),:hash)'),dict(id=child,parent=parent,n=candidate['quant_rank'],evidence=encoded(candidate['evidence']),hash=candidate['evidence_sha256']))
        tasks.enqueue(db,child,1)
    db.execute(text('UPDATE joint_prechecks SET consumed_at=now() WHERE token_hash=:token'),dict(token=row.token_hash))
    return str(parent),True


def load(db,parent,verify=True,verify_engine=False):
    row=db.execute(text('SELECT j.*,t.workspace_id,t.owner_id,t.status FROM joint_runs j JOIN tasks t ON t.id=j.task_id WHERE j.task_id=:id'),dict(id=parent)).one()
    if digest(row.inputs)!=row.sha256: raise ValueError('JOINT_INPUT_INTEGRITY_FAILED')
    if verify:
        current,_=frozen(db,row.workspace_id,Input(**row.inputs['request']))
        if verify_engine and current['engine']!=row.inputs['engine']: raise ValueError('JOINT_ENGINE_VERSION_UNAVAILABLE')
        if {k:v for k,v in current.items() if k!='engine'}!={k:v for k,v in row.inputs.items() if k!='engine'}:
            raise ValueError('JOINT_SOURCE_CHANGED')
    return row


def lock_parent(db,task):
    parent=db.scalar(text('SELECT parent_id FROM joint_children WHERE task_id=:id'),dict(id=task))
    if parent: db.execute(text('SELECT id FROM tasks WHERE id=:id FOR UPDATE'),dict(id=parent))
    return parent


def child_input(db,task):
    child=db.execute(text('SELECT c.*,t.owner_id,t.workspace_id FROM joint_children c JOIN tasks t ON t.id=c.task_id WHERE c.task_id=:id'),dict(id=task)).one()
    parent=load(db,child.parent_id,verify_engine=True)
    if parent.status!='queued': raise ValueError('JOINT_PARENT_STOPPED')
    if digest(child.evidence)!=child.sha256: raise ValueError('JOINT_EVIDENCE_INTEGRITY_FAILED')
    expected=next((c for c in parent.inputs['candidates'] if c['quant_rank']==child.position and c['selected']),None)
    if expected is None or expected['evidence']!=child.evidence: raise ValueError('JOINT_EVIDENCE_INTEGRITY_FAILED')
    live=parent.inputs['request'].get('mode')==live_budget.LIVE_MODE
    child_amount=str(live_budget.maximum_cost(parent.inputs['model']['max_output_tokens'])) if live else '0'
    child_price=live_budget.PRICE_VERSION if live else 'offline-zero-v1'
    reservation,_=budgets.reserve(db,child.workspace_id,child.owner_id,task,child.sha256,child_amount,child_price)
    db.execute(text('UPDATE joint_children SET reservation_id=:res WHERE task_id=:id'),dict(id=task,res=reservation))
    return child,parent


def settle(db,task,succeeded):
    row=db.execute(text('SELECT c.reservation_id,t.workspace_id,j.inputs FROM joint_children c JOIN tasks t ON t.id=c.task_id JOIN joint_runs j ON j.task_id=c.parent_id WHERE c.task_id=:id'),dict(id=task)).first()
    if row and row.reservation_id:
        actual = None
        if succeeded:
            if row.inputs.get('request', {}).get('mode') == live_budget.LIVE_MODE:
                actual = live_budget.actual_amount(db, task) or '0'
            else:
                actual = '0'
        budgets.finish(db,row.workspace_id,row.reservation_id,actual)


def validate_output(evidence,result,live=False):
    import json
    from engines.tradingagents import COMMIT
    if result.get('commit')!=COMMIT or result.get('transport_calls')!=1 or result.get('external_calls')!=int(live): raise ValueError('JOINT_ENGINE_CONTRACT_FAILED')
    try: output=json.loads(result['answer'])
    except (ValueError,KeyError,TypeError) as error: raise ValueError('JOINT_LABEL_INVALID') from error
    expected_keys={'schema_version','instrument','as_of','label','evidence_sha256','citations'}
    optional_keys=set()
    if live:
        expected_keys.add('assessment')
        optional_keys.add('ai_stance')
        assessment=output.get('assessment') if isinstance(output,dict) else None
        if not isinstance(assessment,str) or not 1<=len(assessment.strip())<=1500:
            raise ValueError('JOINT_LABEL_INVALID')
        if isinstance(output,dict) and 'ai_stance' in output and output['ai_stance'] not in ('bullish','bearish','neutral'):
            raise ValueError('JOINT_LABEL_INVALID')
    last=evidence['bars'][-1]
    label='up_session' if last['close']>last['open'] else 'down_session' if last['close']<last['open'] else 'flat_session'
    citation=dict(snapshot_version=evidence['snapshot_version'],instrument=evidence['instrument'],date=evidence['as_of'],fields=['open','close'],evidence_sha256=digest(evidence))
    if (not isinstance(output,dict) or not expected_keys.issubset(set(output)) or not set(output).issubset(expected_keys|optional_keys)
        or output.get('schema_version')!=1
        or output.get('instrument')!=evidence['instrument'] or output.get('as_of')!=evidence['as_of']
        or output.get('label')!=label or output.get('evidence_sha256')!=digest(evidence) or output.get('citations')!=[citation]):
        raise ValueError('JOINT_LABEL_INVALID')
    is_synth = str(evidence['instrument']).startswith('SYNTH_')
    if live:
        if result.get('mode')!=live_budget.LIVE_MODE:
            raise ValueError('JOINT_ENGINE_CONTRACT_FAILED')
        return dict(kind='joint_evaluation',schema_version=1,evaluation=output,engine_result=result,
                    origin=live_budget.MODEL,synthetic=is_synth,external_calls=1,
                    estimated_peak_amount=result['estimated_peak_amount'])
    return dict(kind='joint_evaluation',schema_version=1,evaluation=output,engine_result=result,
                origin='offline_contract_fixture',synthetic=is_synth,external_calls=0,actual_amount='0')


def reconcile(db,batch_size=100):
    # Called after recovery/settlement commits. Never lock a parent while holding
    # a child row from tasks.recover: all joint transitions use parent -> child.
    parents=db.scalars(text("SELECT t.id FROM tasks t JOIN joint_runs j ON j.task_id=t.id WHERE t.status='queued' AND NOT EXISTS (SELECT 1 FROM joint_children c JOIN tasks child ON child.id=c.task_id WHERE c.parent_id=t.id AND child.status NOT IN ('succeeded','failed','cancelled')) ORDER BY t.created_at LIMIT :batch FOR UPDATE OF t SKIP LOCKED"),dict(batch=batch_size)).all()
    for parent in parents:
        count=db.scalar(text("SELECT count(*) FROM joint_children c JOIN tasks t ON t.id=c.task_id WHERE c.parent_id=:id AND t.status NOT IN ('succeeded','failed','cancelled')"),dict(id=parent))
        if count==0:
            db.execute(text('INSERT INTO outbox(task_id,attempt) SELECT id,attempt FROM tasks WHERE id=:id ON CONFLICT(task_id,attempt) DO NOTHING'),dict(id=parent))


def aggregate(db,parent):
    frozen_row=load(db,parent)
    children=db.execute(text('SELECT c.*,t.status,t.error_code,r.payload,r.sha256 AS result_sha256 FROM joint_children c JOIN tasks t ON t.id=c.task_id LEFT JOIN task_results r ON r.task_id=t.id WHERE c.parent_id=:id ORDER BY c.position'),dict(id=parent)).all()
    expected=sum(c['selected'] for c in frozen_row.inputs['candidates'])
    if len(children)!=expected or any(c.status not in TERMINAL for c in children): raise ValueError('JOINT_CHILDREN_PENDING')
    by_position={c.position:c for c in children}
    result=[]
    map_config=frozen_row.inputs['mapping']['config']
    mode=frozen_row.inputs['request']['mode']
    live=mode==live_budget.LIVE_MODE
    external_calls=0
    for candidate in frozen_row.inputs['candidates']:
        item=dict(candidate)
        item.update(ai_status='not_selected',reason='TOP_N_LIMIT',label=None,joint_score=None,joint_rank=None,child_task_id=None,citations=[])
        if candidate['selected']:
            child=by_position[candidate['quant_rank']]
            item['child_task_id']=str(child.task_id)
            if child.status=='succeeded':
                if child.payload is None or digest(child.payload)!=child.result_sha256 or digest(child.evidence)!=child.sha256:
                    raise ValueError('JOINT_CHILD_INTEGRITY_FAILED')
                valid=validate_output(child.evidence,child.payload['engine_result'],live)
                external_calls+=valid['external_calls']
                if valid!=child.payload: raise ValueError('JOINT_CHILD_INTEGRITY_FAILED')
                label=valid['evaluation']['label']
                weight=Decimal(map_config['quant_weight'])
                score=weight*Decimal(str(candidate['quant_score']))+(1-weight)*Decimal(map_config[label])
                q_stance=candidate.get('quant_stance') or ('bullish' if candidate['quant_score']>=60.0 else 'bearish' if candidate['quant_score']<=40.0 else 'neutral')
                a_stance=(valid['evaluation'].get('ai_stance') if live else None) or {'up_session':'bullish','down_session':'bearish','flat_session':'neutral'}[label]
                if (q_stance=='bullish' and a_stance=='bearish') or (q_stance=='bearish' and a_stance=='bullish'):
                    divergence='divergent'
                elif q_stance==a_stance:
                    divergence='aligned'
                else:
                    divergence='partial'
                item.update(ai_status='evaluated',reason=None,label=label,quant_stance=q_stance,ai_stance=a_stance,divergence=divergence,
                            joint_score=float(score.quantize(Decimal('0.000001'),rounding=ROUND_HALF_UP)),citations=valid['evaluation']['citations'])
                if live:
                    item['assessment']=valid['evaluation']['assessment']
            else: item.update(ai_status='unassessed',reason=child.error_code or ('CANCELLED' if child.status=='cancelled' else 'JOINT_CHILD_FAILED'))
        result.append(item)
    ordered=sorted([c for c in result if c['ai_status']=='evaluated'],key=lambda c:(-c['joint_score'],c['quant_rank'],c['instrument']))
    for rank,c in enumerate(ordered,1): c['joint_rank']=rank
    success=len(ordered)
    fusion_summary=dict(
        aligned=sum(1 for c in ordered if c.get('divergence')=='aligned'),
        divergent=sum(1 for c in ordered if c.get('divergence')=='divergent'),
        partial=sum(1 for c in ordered if c.get('divergence')=='partial'),
    )
    is_synth=all(str(c['instrument']).startswith('SYNTH_') for c in result)
    base_restrictions=(['SYNTHETIC_ONLY'] if is_synth else ['POINT_IN_TIME_BOUNDED'])
    return dict(kind='joint_screen_report',schema_version=1,parent_task_id=str(parent),synthetic=is_synth,mode=mode,external_calls=external_calls,
                as_of=frozen_row.inputs['request']['as_of'],prediction_id=frozen_row.inputs['request']['prediction_id'],
                input_sha256=frozen_row.sha256,mapping=frozen_row.inputs['mapping'],model=frozen_row.inputs['model'],engine=frozen_row.inputs['engine'],
                candidates=result,joint_order=[c['instrument'] for c in ordered],
                counts=dict(total=len(result),selected=expected,evaluated=success,unassessed=expected-success,not_selected=len(result)-expected),
                fusion_summary=fusion_summary,
                completion='complete' if success==expected else 'partial' if success else 'unassessed',
                child_results=[dict(task_id=str(c.task_id),status=c.status,result_sha256=c.result_sha256) for c in children],
                **{('provider_usage' if live else 'fixture_usage'):[dict(task_id=str(c.task_id),usage=c.payload['engine_result'].get('usage') if c.status=='succeeded' else None,
                                    node_version=c.payload['engine_result'].get('node_version') if c.status=='succeeded' else None) for c in children]},
                price_version=frozen_row.inputs['price_version'],estimated_amount=frozen_row.inputs['estimated_amount'],
                actual_amount=None if live else '0',currency='CNY',
                restrictions=base_restrictions+([] if live else ['OFFLINE_CONTRACT_LABELS_NOT_LIVE_AI'])+
                             ['NOT_INVESTMENT_ADVICE']+(['STRICT_UNAVAILABLE'] if is_synth else []))


def read(db,space,user,parent,verify=True):
    row=db.execute(text("SELECT t.*,r.payload,r.sha256 AS result_sha256 FROM tasks t JOIN joint_runs j ON j.task_id=t.id LEFT JOIN task_results r ON r.task_id=t.id WHERE t.id=:id AND t.workspace_id=:space AND t.owner_id=:user"),dict(id=parent,space=space,user=user)).first()
    if row is None: raise ValueError('JOINT_RUN_MISSING')
    if row.payload:
        if digest(row.payload)!=row.result_sha256: raise ValueError('JOINT_RESULT_INTEGRITY_FAILED')
        if verify and aggregate(db,parent)!=row.payload: raise ValueError('JOINT_RESULT_INTEGRITY_FAILED')
    frozen_row=load(db,parent,verify=verify)
    children=db.execute(text('SELECT t.id,t.status,t.error_code,c.position FROM joint_children c JOIN tasks t ON t.id=c.task_id WHERE c.parent_id=:id ORDER BY c.position'),dict(id=parent)).all()
    return dict(task_id=str(parent),status=row.status,error_code=row.error_code,result=row.payload,
                request=frozen_row.inputs['request'],input_sha256=frozen_row.sha256,
                can_cancel=row.status in ('queued','running'),children=[dict(task_id=str(c.id),status=c.status,reason=c.error_code,quant_rank=c.position) for c in children])


def cancel(db,space,user,parent,reason):
    row=db.execute(text('SELECT t.* FROM tasks t JOIN joint_runs j ON j.task_id=t.id WHERE t.id=:id AND t.workspace_id=:space AND t.owner_id=:user FOR UPDATE OF t'),dict(id=parent,space=space,user=user)).first()
    if row is None: raise ValueError('JOINT_RUN_MISSING')
    if row.status not in ('queued','running','cancel_requested'): raise ValueError('TASK_TERMINAL')
    for child in db.scalars(text('SELECT task_id FROM joint_children WHERE parent_id=:id ORDER BY position'),dict(id=parent)):
        tasks.cancel(db,space,user,child,reason)
    return tasks.cancel(db,space,user,parent,reason)


def draft(db,space,user,parent,key,body):
    db.execute(text('SELECT id FROM workspaces WHERE id=:space FOR UPDATE'),dict(space=space))
    report=read(db,space,user,parent)['result']
    if not report or not report['joint_order']: raise ValueError('JOINT_DRAFT_UNAVAILABLE')
    if len(set(body.instruments))!=len(body.instruments) or any(s not in report['joint_order'] for s in body.instruments): raise ValueError('JOINT_DRAFT_SELECTION_INVALID')
    fingerprint=digest(dict(parent=str(parent),instruments=body.instruments))
    previous=db.execute(text('SELECT id,input_hash FROM joint_drafts WHERE workspace_id=:space AND owner_id=:user AND idempotency_key=:key'),dict(space=space,user=user,key=key)).first()
    if previous:
        if previous.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return read_draft(db,space,user,previous.id),False
    identifier=str(uuid4())
    payload=dict(id=identifier,kind='joint_strategy_draft',executable=False,parent_task_id=str(parent),report_sha256=digest(report),
                 prediction_id=report['prediction_id'],mapping=report['mapping'],as_of=report['as_of'],
                 instruments=body.instruments,candidates=[next(c for c in report['candidates'] if c['instrument']==s) for s in body.instruments],restrictions=report['restrictions'])
    db.execute(text('INSERT INTO joint_drafts(id,workspace_id,owner_id,parent_id,idempotency_key,input_hash,payload,sha256) VALUES (:id,:space,:user,:parent,:key,:input,CAST(:p AS jsonb),:hash)'),dict(id=identifier,space=space,user=user,parent=parent,key=key,input=fingerprint,p=encoded(payload),hash=digest(payload)))
    return payload,True


def read_draft(db,space,user,identifier):
    row=db.execute(text('SELECT * FROM joint_drafts WHERE id=:id AND workspace_id=:space AND owner_id=:user'),dict(id=identifier,space=space,user=user)).first()
    if row is None: raise ValueError('JOINT_DRAFT_MISSING')
    if digest(row.payload)!=row.sha256 or digest(read(db,space,user,row.parent_id)['result'])!=row.payload['report_sha256']:
        raise ValueError('JOINT_DRAFT_INTEGRITY_FAILED')
    return row.payload
