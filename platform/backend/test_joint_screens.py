"""M3-C joint screening acceptance: real Node engine calls against the loopback DeepSeek test double."""
import copy
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import text
from test_identity import client,sign_in,engine
import worker
import tasks
import joint_screens as joint
import research_budgets as budgets
from strategy_versions import digest,encoded
from test_tasks import isolated_dispatch,consumer,wait_for
import deepseek_test_double


def post(client,path,body,key=None):
    return client.post('/api/v1/'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})


@pytest.fixture(scope='module')
def real_training():
    # Train once with actual Qlib on recorded real A-share daily bars (AI admission refuses synthetic
    # instruments). Each test registers a copy of these immutable artifacts in its own workspace.
    import real_bars
    import trainings
    from engines.train_process import run
    return run(lambda:True,dict(securities=5,sessions=60,seed=42,params=trainings.DEFAULT_PARAMS,
                               segments=[dict(train=[3,29],valid=[30,39],test=[40,58])],bars_rows=real_bars.training_rows(60)))


def setup(client,monkeypatch,real_training,policy=True):
    from test_trainings import submit_training
    from engines import train_process
    space,_=sign_in(client)
    with monkeypatch.context() as patch:
        patch.setattr(train_process,'run',lambda *_:copy.deepcopy(real_training))
        train=submit_training(client);worker.execute.run(train,1)
    result=client.get('/api/v1/tasks/'+train).json()['data']['result']
    mapping=post(client,'joint-mappings',dict(name='Contract labels v1')).json()['data']
    model=post(client,'model-configs',dict(name='Joint DeepSeek config')).json()['data']
    if policy: assert client.put('/api/v1/budgets',json=dict(monthly_limit='1',concurrency=1,expected_version=0)).status_code==200
    body=dict(prediction_id=result['prediction_id'],mapping_version_id=mapping['id'],model_config_version_id=model['id'],
              as_of=result['as_of'],candidate_limit=3)
    return space,train,result,body


def submit(client,body,key=None):
    response=post(client,'joint-screens/precheck',body)
    assert response.status_code==200,response.text
    quote=response.json()['data']
    response=post(client,'joint-screens',dict(body,precheck_token=quote['precheck_token']),key)
    assert response.status_code==202,response.text
    return response.json()['data'],quote


def complete(client,task):
    detail=client.get('/api/v1/joint-screens/'+task).json()['data']
    for child in detail['children']:
        if child['status']=='queued': worker.execute.run(child['task_id'],1)
    worker.execute.run(task,1)
    response=client.get('/api/v1/joint-screens/'+task)
    assert response.status_code==200,response.text
    return response.json()['data']


def test_joint_real_engine_evidence_formula_limits_and_export(client,monkeypatch,real_training):
    space,train,original,body=setup(client,monkeypatch,real_training)
    body['candidate_limit']=2
    admission,quote=submit(client,body)
    assert quote['candidate_count']==2 and Decimal(quote['estimated_amount'])>0 and quote['external_calls_enabled'] is True
    assert quote['output_token_upper']==1024
    task=admission['task_id']
    worker.execute.run(task,1)  # Early aggregation must not fail/complete the parent.
    assert client.get('/api/v1/joint-screens/'+task).json()['data']['status']=='queued'
    from engines import tradingagents
    actual=tradingagents.run;evidence=[]
    def observed(check_live,limit,**kwargs):
        evidence.append(copy.deepcopy(kwargs['evidence']))
        return actual(check_live,limit,**kwargs)
    monkeypatch.setattr(tradingagents,'run',observed)
    detail=complete(client,task)
    assert detail['status']=='succeeded',detail
    report=detail['result']
    assert report['completion']=='complete' and report['counts']==dict(total=5,selected=2,evaluated=2,unassessed=0,not_selected=3)
    assert report['as_of']==body['as_of'] and report['external_calls']==2 and report['synthetic'] is False
    assert len(evidence)==2
    for ev in evidence:
        assert all(b['date']<=body['as_of'] for b in ev['bars'])
        assert len(ev['bars'])<=4 and 'evaluation' not in ev and 'label' not in ev
    raw=sorted([p for p in original['artifacts']['predictions'] if p['datetime']==body['as_of']],key=lambda p:(-p['score'],p['instrument']))
    for index,candidate in enumerate(report['candidates']):
        assert candidate['raw_score']==raw[index]['score'] and candidate['quant_rank']==index+1
        assert candidate['quant_score']==pytest.approx(100*(4-index)/4,abs=1e-8)
        if index<2:
            assert candidate['score_source']=='ai_score'
            expected=Decimal('0.8')*Decimal(str(candidate['quant_score']))+Decimal('0.2')*Decimal(str(candidate['ai_score']))
            assert candidate['joint_score']==pytest.approx(float(expected),abs=1e-8)
            assert candidate['citations'][0]['evidence_sha256']==candidate['evidence_sha256']
        else:
            assert candidate['joint_score'] is None and candidate['reason']=='TOP_N_LIMIT'
    assert client.get('/api/v1/joint-screens/'+task+'/export').json()==detail
    with engine.connect() as db:
        rows=db.execute(text('SELECT b.status,b.actual FROM joint_children c JOIN budget_reservations b ON b.id=c.reservation_id WHERE c.parent_id=:id'),dict(id=task)).all()
        assert len(rows)==2 and all(r.status=='settled' and 0<r.actual<=Decimal(quote['estimated_amount'])/2 for r in rows)
        for child in admission['children']:
            payload=db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),dict(id=child['task_id']))
            assert payload['engine_result']['engine']=='TradingAgents' and payload['origin']=='deepseek-flash'
            assert payload['engine_result']['events'][-1]['type']=='turn.completed'


def test_partial_failure_keeps_null_scores_and_draft_lineage(client,monkeypatch,real_training):
    _,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,body);task=admission['task_id']
    from engines import tradingagents
    actual=tradingagents.run;calls=0
    def failure(check_live,limit,**kwargs):
        nonlocal calls
        calls+=1
        if calls==1: raise ValueError('ENGINE_CONTRACT_FAILED')
        return actual(check_live,limit,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(tradingagents,'run',failure)
        detail=complete(client,task)
    report=detail['result']
    assert report['completion']=='partial' and report['counts']['unassessed']==1
    failed=report['candidates'][0]
    assert failed['ai_status']=='unassessed' and failed['joint_score'] is None and failed['joint_rank'] is None
    assert failed['raw_score'] is not None and failed['quant_rank']==1 and failed['reason']=='ENGINE_CONTRACT_FAILED'
    selected=report['joint_order'][::-1]
    key=str(uuid4())
    draft=post(client,'joint-screens/'+task+'/drafts',dict(instruments=selected),key)
    assert draft.status_code==201,draft.text
    draft=draft.json()['data']
    assert draft['executable'] is False and draft['instruments']==selected
    assert draft['parent_task_id']==task and draft['report_sha256']==digest(report)
    assert post(client,'joint-screens/'+task+'/drafts',dict(instruments=selected),key).status_code==200
    assert post(client,'joint-screens/'+task+'/drafts',dict(instruments=selected[::-1]),key).status_code==409
    assert post(client,'joint-screens/'+task+'/drafts',dict(instruments=[failed['instrument']])).status_code==422
    post(client,'joint-mappings',dict(name='Changed weights',quant_weight='0.3'))
    assert client.get('/api/v1/joint-screens/'+task).json()['data']['result']==report
    assert client.get('/api/v1/joint-drafts/'+draft['id']).json()['data']==draft


def test_precheck_idempotency_expiry_and_input_binding(client,monkeypatch,real_training):
    _,_,_,body=setup(client,monkeypatch,real_training)
    quote=post(client,'joint-screens/precheck',body).json()['data']
    key=str(uuid4())
    request=dict(body,precheck_token=quote['precheck_token'])
    first=post(client,'joint-screens',request,key)
    assert first.status_code==202
    assert post(client,'joint-screens',request,key).status_code==200
    assert post(client,'joint-screens',request).status_code==409
    assert post(client,'joint-screens',dict(request,candidate_limit=2),key).status_code==409
    quote=post(client,'joint-screens/precheck',body).json()['data']
    with engine.begin() as db: db.execute(text("UPDATE joint_prechecks SET expires_at=now()-interval '1 second' WHERE token_hash=:id"),dict(id=__import__('hashlib').sha256(quote['precheck_token'].encode()).hexdigest()))
    assert post(client,'joint-screens',dict(body,precheck_token=quote['precheck_token'])).status_code==409
    for n in (0,21,True): assert post(client,'joint-screens/precheck',dict(body,candidate_limit=n)).status_code==422
    assert post(client,'joint-screens/precheck',dict(body,as_of='2099-01-01')).status_code==422


def test_budget_policy_change_and_outstanding_liability(client,monkeypatch,real_training):
    space,_,_,body=setup(client,monkeypatch,real_training,policy=False)
    assert post(client,'joint-screens/precheck',body).status_code==422
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='1',concurrency=2,expected_version=0)).status_code==200
    quote=post(client,'joint-screens/precheck',body).json()['data']
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='1',concurrency=2,expected_version=1)).status_code==200
    assert post(client,'joint-screens',dict(body,precheck_token=quote['precheck_token'])).status_code==409
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db: reservation,_=budgets.reserve(db,space,user,uuid4(),'liability','1','test-price-v1')
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='0',concurrency=2,expected_version=2)).status_code==200
    response=post(client,'joint-screens/precheck',body)
    assert response.status_code==422 and response.json()['error']['code']=='BUDGET_EXCEEDED'
    with engine.begin() as db: budgets.finish(db,space,reservation,None)
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='0',concurrency=1,expected_version=3)).status_code==200
    with engine.begin() as db: budgets.reserve(db,space,user,uuid4(),'occupied','0','test-price-v1')
    response=post(client,'joint-screens/precheck',body)
    assert response.status_code==422 and response.json()['error']['code']=='BUDGET_CONCURRENCY'


def test_queued_parent_cancel_releases_and_preserves_task_events(client,monkeypatch,real_training):
    _,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,body);task=admission['task_id']
    assert post(client,'joint-screens/'+task+'/cancel',dict(reason='user_request')).status_code==200
    for child in admission['children']: worker.execute.run(child['task_id'],1)
    worker.execute.run(task,1)
    detail=client.get('/api/v1/joint-screens/'+task).json()['data']
    assert detail['status']=='cancelled' and detail['result'] is None
    assert all(c['status']=='cancelled' for c in detail['children'])
    assert post(client,'joint-screens/'+task+'/cancel',dict(reason='user_request')).status_code==409


def test_concurrent_child_budget_limit_and_partial_outcome(client,monkeypatch,real_training):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from engines import tradingagents
    space,_,_,body=setup(client,monkeypatch,real_training)
    body['candidate_limit']=2
    admission,_=submit(client,body)
    first,second=[c['task_id'] for c in admission['children']]
    entered,released=threading.Event(),threading.Event()
    actual=tradingagents.run
    def waiting(check_live,limit,**kwargs):
        entered.set()
        assert released.wait(10)
        return actual(check_live,limit,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(tradingagents,'run',waiting)
        with ThreadPoolExecutor(1) as pool:
            running=pool.submit(worker.execute.run,first,1)
            try:
                assert entered.wait(10)
                with engine.connect() as db: assert budgets.usage(db,space)['active']==1
                worker.execute.run(second,1)
                state=client.get('/api/v1/tasks/'+second).json()['data']
                assert state['status']=='failed' and state['error_code']=='BUDGET_CONCURRENCY'
            finally: released.set()
            running.result(timeout=20)
    worker.execute.run(admission['task_id'],1)
    report=client.get('/api/v1/joint-screens/'+admission['task_id']).json()['data']['result']
    assert report['completion']=='partial' and report['counts']['evaluated']==1
    with engine.connect() as db: assert budgets.usage(db,space)['active']==0


@pytest.mark.parametrize('stop',['cancel','lease','late_cancel','late_lease'])
def test_actual_joint_process_cancel_lease_and_late_result(client,monkeypatch,real_training,stop):
    from engines import tradingagents
    space,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,body)
    parent=admission['task_id'];child=admission['children'][0]['task_id']
    actual,spawn=tradingagents.run,tradingagents.subprocess.Popen
    processes=[]
    def tracked(*args,**kwargs):
        assert [k for k in kwargs['env'] if 'KEY' in k]==['DEEPSEEK_API_KEY']
        assert not any('DATABASE' in k for k in kwargs['env'])
        process=spawn(*args,**kwargs);processes.append(process);return process
    def trigger():
        if 'cancel' in stop:
            assert post(client,'joint-screens/'+parent+'/cancel',dict(reason='user_request')).status_code==200
        else:
            with engine.begin() as db:
                db.execute(text("UPDATE task_attempts SET lease_until=clock_timestamp()-interval '1 second' WHERE task_id=:id AND status='running'"),dict(id=child))
                tasks.recover(db)
    def interrupted(check_live,limit,**kwargs):
        if stop.startswith('late'):
            result=actual(check_live,limit,**kwargs);trigger();return result
        calls=0
        def live():
            nonlocal calls
            calls+=1
            if calls==3: trigger()
            return check_live()
        deepseek_test_double.behave(stall=True)
        return actual(live,limit,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(tradingagents.subprocess,'Popen',tracked)
        patch.setattr(tradingagents,'run',interrupted)
        worker.execute.run(child,1)
    deepseek_test_double.behave()
    assert processes and all(p.poll() is not None for p in processes)
    with engine.connect() as db: assert db.scalar(text('SELECT count(*) FROM task_results WHERE task_id=:id'),dict(id=child))==0
    if 'lease' in stop:
        assert client.get('/api/v1/tasks/'+child).json()['data']['attempt']==2
        worker.execute.run(child,2)
        result=complete(client,parent)
        assert result['result']['completion']=='complete'
        with engine.connect() as db: assert db.scalar(text('SELECT attempt FROM task_results WHERE task_id=:id'),dict(id=child))==2
    else:
        result=client.get('/api/v1/joint-screens/'+parent).json()['data']
        assert result['status']=='cancelled' and result['result'] is None
    with engine.connect() as db: assert budgets.usage(db,space)['active']==0


def test_invalid_ai_reference_is_unassessed_and_never_gets_score(client,monkeypatch,real_training):
    from engines import tradingagents
    import json
    _,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,body)
    actual=tradingagents.run
    def fabricated(*args,**kwargs):
        result=actual(*args,**kwargs)
        answer=json.loads(result['answer']);answer['citations'][0]['evidence_sha256']='wrong'
        result['answer']=json.dumps(answer)
        return result
    with monkeypatch.context() as patch:
        patch.setattr(tradingagents,'run',fabricated)
        detail=complete(client,admission['task_id'])
    report=detail['result']
    assert report['completion']=='unassessed' and report['joint_order']==[]
    assert all(c['joint_score'] is None for c in report['candidates'])
    assert report['counts']['unassessed']==3


def test_report_child_mapping_source_and_draft_integrity(client,monkeypatch,real_training):
    _,train,original,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,body);task=admission['task_id']
    detail=complete(client,task);report=detail['result']
    url='/api/v1/joint-screens/'+task
    draft=post(client,'joint-screens/'+task+'/drafts',dict(instruments=report['joint_order'])).json()['data']
    with engine.begin() as db:
        db.execute(text("UPDATE task_results SET payload=payload-'input_snapshot' WHERE task_id=:id"),dict(id=train))
    assert client.get(url).status_code==409 and client.get(url+'/export').status_code==409
    assert client.get('/api/v1/joint-drafts/'+draft['id']).status_code==409
    with engine.begin() as db: db.execute(text('UPDATE task_results SET payload=CAST(:p AS jsonb) WHERE task_id=:id'),dict(id=train,p=encoded(original)))
    child=admission['children'][0]['task_id']
    with engine.begin() as db:
        payload=db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),dict(id=child))
        db.execute(text("UPDATE task_results SET payload=jsonb_set(payload,'{origin}','\"tampered\"') WHERE task_id=:id"),dict(id=child))
    assert client.get(url).status_code==409
    with engine.begin() as db: db.execute(text('UPDATE task_results SET payload=CAST(:p AS jsonb) WHERE task_id=:id'),dict(id=child,p=encoded(payload)))
    assert client.get(url).status_code==200
    with engine.begin() as db:
        mapping=db.scalar(text('SELECT config FROM joint_mappings WHERE id=:id'),dict(id=body['mapping_version_id']))
        db.execute(text("UPDATE joint_mappings SET config=jsonb_set(config,'{quant_weight}','\"0.1\"') WHERE id=:id"),dict(id=body['mapping_version_id']))
    assert client.get(url).status_code==409
    with engine.begin() as db: db.execute(text('UPDATE joint_mappings SET config=CAST(:p AS jsonb) WHERE id=:id'),dict(id=body['mapping_version_id'],p=encoded(mapping)))
    assert client.get(url).json()['data']==detail


def test_future_availability_rejected_even_with_updated_prediction_digest(client,monkeypatch,real_training):
    from datetime import datetime
    _,train,original,body=setup(client,monkeypatch,real_training)
    payload=copy.deepcopy(original)
    predictions=payload['windows'][0]['artifacts']['predictions']
    predictions[-1]['available_at']='2099-01-01T15:00:00+08:00'
    with engine.begin() as db:
        db.execute(text('UPDATE task_results SET payload=CAST(:p AS jsonb) WHERE task_id=:id'),dict(id=train,p=encoded(payload)))
        db.execute(text('UPDATE predictions SET artifact_sha256=:hash WHERE id=:id'),dict(id=body['prediction_id'],hash=digest(predictions)))
    response=post(client,'joint-screens/precheck',body)
    assert response.status_code==409 and response.json()['error']['code']=='JOINT_PREDICTION_LINEAGE_INVALID'


def test_mapping_and_joint_permissions_are_workspace_and_owner_scoped(client,monkeypatch,real_training):
    space,_,_,body=setup(client,monkeypatch,real_training)
    mapping=post(client,'joint-mappings',dict(name='Duplicate')).json()['data']
    assert post(client,'joint-mappings',dict(name='Duplicate')).json()['data']['id']==mapping['id']
    for invalid in (dict(quant_weight='2'),dict(up_session=-1),dict(flat_session=True)):
        assert post(client,'joint-mappings',dict(name='Invalid',**invalid)).status_code==422
    admission,_=submit(client,body);task=admission['task_id']
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=space))
    assert post(client,'joint-mappings',dict(name='Forbidden')).status_code==403
    assert client.get('/api/v1/joint-screens/'+task).status_code==200
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"),dict(id=space))
    assert client.get('/api/v1/joint-screens/'+task).status_code==403
    sign_in(client)
    assert client.get('/api/v1/joint-screens/'+task).status_code==404
    assert client.get('/api/v1/joint-mappings/'+body['mapping_version_id']).status_code==404
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db: db.execute(text("INSERT INTO memberships(workspace_id,user_id,role) VALUES (:space,:user,'researcher')"),dict(space=space,user=user))
    assert client.post('/api/v1/auth/workspace',json=dict(workspace_id=space)).status_code==200
    assert client.get('/api/v1/joint-mappings/'+body['mapping_version_id']).status_code==200
    assert client.get('/api/v1/joint-screens/'+task).status_code==404


def test_real_broker_duplicate_delivery_and_parent_reconciliation(client,monkeypatch,real_training,isolated_dispatch):
    space,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,dict(body,candidate_limit=2));parent=admission['task_id']
    def unavailable(*_): raise ConnectionError('offline broker')
    assert not worker.dispatch(unavailable)
    with engine.begin() as db:
        assert db.scalar(text('SELECT count(*) FROM outbox o JOIN joint_children c ON c.task_id=o.task_id WHERE c.parent_id=:id AND o.retry_count=1'),dict(id=parent))==1
        db.execute(text('UPDATE outbox SET due_at=now() WHERE task_id IN (SELECT task_id FROM joint_children WHERE parent_id=:id)'),dict(id=parent))
    process=consumer()
    try:
        for _ in range(2):
            assert worker.dispatch()
            with engine.connect() as db:
                delivered=db.scalar(text('SELECT c.task_id FROM joint_children c JOIN outbox o ON o.task_id=c.task_id WHERE c.parent_id=:id AND o.published_at IS NOT NULL ORDER BY o.published_at DESC LIMIT 1'),dict(id=parent))
            wait_for(str(delivered),'succeeded')
        # Coordinator reconciliation is idempotent after a lost post-child callback.
        with engine.begin() as db: joint.reconcile(db);joint.reconcile(db)
        # The consumer's own post-child reconcile may still hold the parent row; wait for it to commit.
        assert any(worker.dispatch() or __import__('time').sleep(.125) for _ in range(40))
        wait_for(parent,'succeeded')
        worker.execute.delay(str(delivered),1)
        detail=client.get('/api/v1/joint-screens/'+parent).json()['data']
        assert detail['result']['counts']['evaluated']==2
        with engine.connect() as db:
            assert db.scalar(text('SELECT count(*) FROM budget_reservations WHERE workspace_id=:id'),dict(id=space))==2
            assert db.scalar(text('SELECT count(*) FROM task_results WHERE task_id=:id'),dict(id=parent))==1
            assert budgets.usage(db,space)['active']==0
    finally:
        process.terminate();process.wait(timeout=15)


def test_timeout_and_final_lease_exhaustion_release_budget(client,monkeypatch,real_training):
    space,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,dict(body,candidate_limit=2));parent=admission['task_id']
    children=admission['children']
    from engines import tradingagents
    actual=tradingagents.run
    deepseek_test_double.behave(stall=True)
    with monkeypatch.context() as patch:
        patch.setattr(tradingagents,'run',lambda check,limit,**kw:actual(check,limit,**{**kw,'timeout_seconds':.3}))
        worker.execute.run(children[0]['task_id'],1)
    child=children[1]['task_id']
    for attempt in range(1,4):
        with engine.begin() as db:
            joint.lock_parent(db,child)
            token=tasks.claim(db,child,attempt,'exhaustion')
            assert token
            joint.child_input(db,child)
            db.execute(text("UPDATE task_attempts SET lease_until=now()-interval '1 second' WHERE task_id=:id AND status='running'"),dict(id=child))
        with engine.begin() as db: tasks.recover(db)
    with engine.begin() as db: joint.reconcile(db)
    worker.execute.run(parent,1)
    detail=client.get('/api/v1/joint-screens/'+parent).json()['data']
    assert detail['result']['completion']=='unassessed'
    assert {c['reason'] for c in detail['result']['candidates'] if c['selected']}=={'ENGINE_TIMEOUT','LEASE_EXHAUSTED'}
    with engine.connect() as db:
        assert budgets.usage(db,space)['active']==0
        assert db.scalar(text("SELECT count(*) FROM budget_reservations WHERE workspace_id=:id AND status='released'"),dict(id=space))==2


def test_joint_populated_downgrade_preserves_history(client,monkeypatch,real_training):
    import subprocess,sys
    _,_,_,body=setup(client,monkeypatch,real_training)
    admission,_=submit(client,body)
    with engine.connect() as db: expected=db.scalar(text('SELECT version_num FROM alembic_version'))
    result=subprocess.run([sys.executable,'-m','alembic','downgrade','027_strategy_comparisons'],capture_output=True,text=True,timeout=30)
    assert result.returncode!=0 and 'preserve history' in result.stderr
    with engine.connect() as db: assert db.scalar(text('SELECT version_num FROM alembic_version'))==expected
    assert client.get('/api/v1/joint-screens/'+admission['task_id']).status_code==200


def test_replay_reuses_recorded_evaluations_without_new_calls(client,monkeypatch,real_training):
    space,_,_,body=setup(client,monkeypatch,real_training)
    body['candidate_limit']=2
    for mode,code in (('offline_contract','JOINT_MODE_RETIRED'),('replay','JOINT_REPLAY_MISSING')):
        refused=post(client,'joint-screens/precheck',dict(body,mode=mode))
        assert refused.status_code==422 and refused.json()['error']['code']==code
    live=complete(client,submit(client,body)[0]['task_id'])
    calls=deepseek_test_double.calls()
    admission,quote=submit(client,dict(body,mode='replay'))
    assert quote['estimated_amount']=='0' and quote['external_calls_enabled'] is False
    replayed=complete(client,admission['task_id'])
    assert deepseek_test_double.calls()==calls
    report=replayed['result']
    assert report['external_calls']==0 and report['actual_amount'] in ('0','0.000000') and 'REPLAYED_RECORDING' in report['restrictions']
    assert [c['label'] for c in report['candidates']]==[c['label'] for c in live['result']['candidates']]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM live_model_calls l JOIN joint_children c ON c.task_id=l.task_id WHERE c.parent_id=:id"),
                         dict(id=admission['task_id']))==0


def test_synthetic_candidates_are_refused(client,monkeypatch,real_training):
    space,_,_,body=setup(client,monkeypatch,real_training)
    with engine.connect() as db:
        inputs,_=joint.frozen(db,space,joint.Input(**body))
        joint.admissible(db,space,joint.Input(**body),inputs)
        inputs['candidates'][0]['instrument']='SYNTH_0'
        with pytest.raises(ValueError,match='JOINT_DATA_SYNTHETIC'):
            joint.admissible(db,space,joint.Input(**body),inputs)


def test_pending_parent_cannot_starve_ready_aggregation_batch(client,monkeypatch,real_training):
    _,_,_,body=setup(client,monkeypatch,real_training)
    pending,_=submit(client,dict(body,candidate_limit=1))
    ready,_=submit(client,dict(body,candidate_limit=1))
    worker.execute.run(ready['children'][0]['task_id'],1)
    with engine.begin() as db:
        # Simulate a lost reconciliation callback, with a one-parent batch.
        db.execute(text('DELETE FROM outbox WHERE task_id=:id'),dict(id=ready['task_id']))
        joint.reconcile(db,batch_size=1)
        assert db.scalar(text('SELECT count(*) FROM outbox WHERE task_id=:id'),dict(id=ready['task_id']))==1
        assert db.scalar(text('SELECT count(*) FROM outbox WHERE task_id=:id'),dict(id=pending['task_id']))==0
    worker.execute.run(ready['task_id'],1)
    assert client.get('/api/v1/joint-screens/'+ready['task_id']).json()['data']['result']['completion']=='complete'
