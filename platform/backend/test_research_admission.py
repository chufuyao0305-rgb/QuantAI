from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import text
import research_budgets as b
import analysis_prechecks as a
import snapshots
from test_identity import client,sign_in,engine
from test_snapshots import execute,online_snapshot


def test_policy_and_atomic_reservations(client):
    space,second=sign_in(client)
    url='/api/v1/budgets'
    unconfigured = client.get(url).json()['data']
    assert not unconfigured['configured']
    assert unconfigured['period'] == 'calendar_month_asia_shanghai'
    assert unconfigured['unified']['binding_cap'] == 'unconfigured'
    assert unconfigured['unified']['effective_remaining'] == '0'
    body=dict(monthly_limit='1',concurrency=4,expected_version=0)
    configured = client.put(url,json=body)
    assert configured.status_code==200
    assert configured.json()['data']['unified']['binding_cap'] == 'workspace'
    assert Decimal(configured.json()['data']['unified']['effective_remaining']) == Decimal('1')
    assert client.put(url,json=body).status_code==409
    assert client.put(url,json={**body,'expected_version':1,'monthly_limit':'NaN'}).status_code==422
    with engine.begin() as db:
        owner=db.scalar(text('SELECT user_id FROM memberships WHERE workspace_id=:space'),dict(space=space))
    def submit(_):
        try:
            with engine.begin() as db:
                return b.reserve(db,space,owner,uuid4(),'same','0.6','synthetic-price-v1')[0]
        except b.BudgetError as error:
            return str(error)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(submit,range(2)))
    assert results.count('BUDGET_EXCEEDED')==1
    reservation=next(r for r in results if r!='BUDGET_EXCEEDED')
    with engine.begin() as db:
        assert b.usage(db,space)['pending']=='0.600000'
        b.finish(db,space,reservation,'0.4')
        b.finish(db,space,reservation,'0.4')
        assert Decimal(b.usage(db,space)['actual'])==Decimal('0.4')
        with pytest.raises(b.BudgetError,match='BUDGET_TERMINAL'):
            b.finish(db,space,reservation)
        key=uuid4()
        new,created=b.reserve(db,space,owner,key,'new','0.5','synthetic-price-v1')
        assert created and b.reserve(db,space,owner,key,'new','0.5','synthetic-price-v1')==(new,False)
        with pytest.raises(b.BudgetError,match='IDEMPOTENCY_CONFLICT'):
            b.reserve(db,space,owner,key,'changed','0.5','synthetic-price-v1')
    assert client.put(url,json=dict(monthly_limit='0.1',concurrency=1,expected_version=1)).status_code==200
    with engine.begin() as db:
        with pytest.raises(b.BudgetError,match='BUDGET_CONCURRENCY'):
            b.reserve(db,space,owner,uuid4(),'zero','0','offline-zero-v1')
        b.finish(db,space,new)
        b.finish(db,space,new)
        with pytest.raises(b.BudgetError,match='BUDGET_EXCEEDED'):
            b.reserve(db,space,owner,uuid4(),'zero','0','offline-zero-v1')
        assert Decimal(b.usage(db,space)['actual'])==Decimal('0.4')
    assert client.post('/api/v1/auth/workspace',json=dict(workspace_id=second)).status_code==200
    assert client.get(url).status_code==403
    assert client.put(url,json=body).status_code==403


def test_precheck_frozen_input_and_expiry(client,monkeypatch,tmp_path):
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,second=sign_in(client)
    task=online_snapshot(client,monkeypatch,space)
    snapshot=client.get('/api/v1/snapshots/'+task['result']['snapshot_id']).json()['data']
    model=client.post('/api/v1/model-configs',json=dict(name='DeepSeek')).json()['data']
    body=dict(instrument_id=snapshot['instrument_id'],dataset_version_id=snapshot['id'] if 'id' in snapshot else task['result']['snapshot_id'],model_config_version_id=model['id'],as_of=snapshot['manifest']['end_date'])
    url='/api/v1/analyses/precheck'
    assert client.post(url,json=body).json()['error']['code']=='BUDGET_NOT_CONFIGURED'
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='10',concurrency=1,expected_version=0)).status_code==200
    result=client.post(url,json=body)
    assert result.status_code==200,result.text
    data=result.json()['data']
    assert data['external_calls_enabled'] and not data['inputs']['synthetic']
    assert data['inputs']['mode']=='deepseek_live' and Decimal(data['estimated_amount'])>0
    assert (data['inputs']['provider'],data['inputs']['provider_model'])==('deepseek','deepseek-flash')
    assert client.post(url,json={**body,'as_of':'2020-01-01'}).status_code==422
    assert client.post(url,json={**body,'mode':'strict'}).status_code==422
    for mode,code in (('offline_contract','ANALYSIS_MODE_RETIRED'),('replay','ANALYSIS_REPLAY_MISSING')):
        refused=client.post(url,json={**body,'mode':mode})
        assert refused.status_code==422 and refused.json()['error']['code']==code
    refused=client.post(url,json={**body,'workflow_version_id':'offline-evidence-v1'})
    assert refused.status_code==422 and refused.json()['error']['code']=='ANALYSIS_WORKFLOW_RETIRED'
    fixture=execute(client,space)['result']['snapshot_id']
    fixture_snapshot=client.get('/api/v1/snapshots/'+fixture).json()['data']
    refused=client.post(url,json={**body,'dataset_version_id':fixture,'instrument_id':fixture_snapshot['instrument_id'],
                                  'as_of':fixture_snapshot['manifest']['end_date']})
    assert refused.status_code==422 and refused.json()['error']['code']=='ANALYSIS_DATA_SYNTHETIC'
    assert client.post(url,json={**body,'model_config_version_id':str(uuid4())}).status_code==422
    with engine.begin() as db:
        owner=db.scalar(text('SELECT user_id FROM memberships WHERE workspace_id=:space'),dict(space=space))
        assert not db.scalar(text('SELECT count(*) FROM budget_reservations WHERE workspace_id=:space'),dict(space=space))
        with pytest.raises(a.AdmissionError,match='MISMATCH'):
            a.consume(db,space,owner,data['precheck_token'],a.Input(**{**body,'language':'en'}),uuid4())
        reservation,_=a.consume(db,space,owner,data['precheck_token'],a.Input(**body),uuid4())
        with pytest.raises(a.AdmissionError,match='STALE'):
            a.consume(db,space,owner,data['precheck_token'],a.Input(**body),uuid4())
        b.finish(db,space,reservation)
    data=client.post(url,json=body).json()['data']
    with engine.begin() as db:
        db.execute(text("UPDATE analysis_prechecks SET expires_at=now()-interval '1 second' WHERE workspace_id=:space"),dict(space=space))
        with pytest.raises(a.AdmissionError,match='STALE'):
            a.consume(db,space,owner,data['precheck_token'],a.Input(**body),uuid4())
    assert client.post('/api/v1/auth/workspace',json=dict(workspace_id=second)).status_code==200
    assert client.post(url,json=body).status_code==403

def test_month_rollover_preserves_pending_and_invalid_actual(client):
    space,_=sign_in(client)
    with engine.begin() as db:
        owner=db.scalar(text('SELECT user_id FROM memberships WHERE workspace_id=:space'),dict(space=space))
        b.configure(db,space,b.Policy(monthly_limit='1',concurrency=4,expected_version=0))
        reservation,_=b.reserve(db,space,owner,uuid4(),'old','0.8','synthetic-price-v1')
        db.execute(text("UPDATE budget_reservations SET period=date '2020-01-01' WHERE id=:id"),dict(id=reservation))
        with pytest.raises(b.BudgetError,match='EXCEEDED'):
            b.reserve(db,space,owner,uuid4(),'new','0.3','synthetic-price-v1')
        for actual in ('NaN','-1','0.9','0.0000001'):
            with pytest.raises(b.BudgetError,match='INVALID_ACTUAL'):
                b.finish(db,space,reservation,actual)
        b.finish(db,space,reservation)
        assert Decimal(b.usage(db,space)['pending'])==0


def test_analysis_task_budget_report_and_cancel(client,monkeypatch,tmp_path):
    import worker
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,_=sign_in(client)
    sid=online_snapshot(client,monkeypatch,space)['result']['snapshot_id']
    snapshot=client.get('/api/v1/snapshots/'+sid).json()['data']
    model=client.post('/api/v1/model-configs',json=dict(name='Report model')).json()['data']
    body=dict(instrument_id=snapshot['instrument_id'],dataset_version_id=sid,model_config_version_id=model['id'],as_of=snapshot['manifest']['end_date'])
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='10',concurrency=1,expected_version=0)).status_code==200
    def submit(mode='deepseek_live'):
        token=client.post('/api/v1/analyses/precheck',json={**body,'mode':mode}).json()['data']['precheck_token']
        key=str(uuid4());payload={**body,'mode':mode,'precheck_token':token}
        r=client.post('/api/v1/analyses',json=payload,headers={'Idempotency-Key':key})
        assert r.status_code==202,r.text
        return r.json()['data']['task_id'],key,payload
    task,key,payload=submit()
    again=client.post('/api/v1/analyses',json=payload,headers={'Idempotency-Key':key})
    assert again.json()['data']['task_id']==task and not again.json()['data']['created']
    assert client.get('/api/v1/budgets').json()['data']['usage']['active']==1
    worker.execute.run(task,1)
    result=client.get('/api/v1/tasks/'+task).json()['data']
    assert result['status']=='succeeded' and not result['can_retry']
    assert result['result']['kind']=='live_research_report' and not result['result']['synthetic']
    assert result['result']['external_calls']==1 and result['result']['engine_result']['mode']=='deepseek_live'
    assert result['result']['engine']=='TradingAgents'
    archive = client.get('/api/v1/research-archive').json()['data']['items']
    assert len(archive) == 1 and archive[0]['task_id'] == task
    assert archive[0]['instrument_id'] == body['instrument_id']
    assert archive[0]['excerpt'] == result['result']['inferences'][0][:320]
    assert a.replay_key(body) != a.replay_key({**body, 'focus': 'risk'})
    with engine.connect() as db:
        assert db.scalar(text("SELECT settlement FROM live_model_calls WHERE task_id=:id"),dict(id=task))=='usage'
    spent=Decimal(client.get('/api/v1/budgets').json()['data']['usage']['actual'])
    replay,_,_=submit('replay')
    worker.execute.run(replay,1)
    replayed=client.get('/api/v1/tasks/'+replay).json()['data']
    assert replayed['status']=='succeeded',replayed
    assert replayed['result']['external_calls']==0 and replayed['result']['actual_amount']=='0'
    assert replayed['result']['replay']['source_task_id']==task
    assert replayed['result']['engine_result']==result['result']['engine_result']
    assert Decimal(client.get('/api/v1/budgets').json()['data']['usage']['actual'])==spent
    with engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM live_model_calls WHERE task_id=:id"),dict(id=replay))
    report_id=task
    listing=client.get('/api/v1/reports').json()['data']
    assert {item['id'] for item in listing['items']}=={task,replay} and listing['next_cursor'] is None
    detail=client.get('/api/v1/reports/'+task)
    assert detail.status_code==200 and detail.json()['data']['report']==result['result']
    download=client.get('/api/v1/reports/'+task+'/download')
    assert download.status_code==200 and download.json()==detail.json()['data']
    assert download.headers['cache-control']=='no-store'
    assert 'attachment' in download.headers['content-disposition']
    assert client.get('/api/v1/reports?cursor=invalid').status_code==422
    assert client.get('/api/v1/reports/'+str(uuid4())).status_code==404
    assert client.get('/api/v1/budgets').json()['data']['usage']['active']==0
    assert [i['task_id'] for i in client.get('/api/v1/tasks?operation=analysis').json()['data']['items'][:2]]==[replay,task]
    task,_,_=submit()
    assert client.post('/api/v1/tasks/'+task+'/cancel',json=dict(reason='user_request')).status_code==200
    assert client.get('/api/v1/budgets').json()['data']['usage']['active']==0
    worker.execute.run(task,1)
    assert client.get('/api/v1/tasks/'+task).json()['data']['status']=='cancelled'
    import tasks
    task,_,_=submit()
    with engine.begin() as db:
        token=tasks.claim(db,task,1,'test')
    assert client.post('/api/v1/tasks/'+task+'/cancel',json=dict(reason='user_request')).status_code==202
    with engine.begin() as db:
        assert not tasks.finish(db,task,1,token,{'must_not_publish':True})
    assert client.get('/api/v1/budgets').json()['data']['usage']['active']==0
    assert client.get('/api/v1/tasks/'+task).json()['data']['result'] is None
    task,_,_=submit()
    folder=snapshots.files(space,snapshot['artifact_id'])
    (folder/'bars.parquet').write_bytes(b'corrupt')
    worker.execute.run(task,1)
    detail=client.get('/api/v1/tasks/'+task).json()['data']
    assert detail['status']=='failed' and detail['result'] is None and not detail['can_retry']
    assert client.get('/api/v1/budgets').json()['data']['usage']['active']==0
    with engine.begin() as db:
        db.execute(text("UPDATE task_results SET payload=jsonb_set(payload,'{synthetic}','true') WHERE task_id=:id"),dict(id=report_id))
    assert client.get('/api/v1/reports/'+report_id).status_code==409
    assert client.get('/api/v1/reports/'+report_id+'/download').status_code==409
    assert client.get('/api/v1/reports').status_code==409
    sign_in(client)
    assert client.get('/api/v1/reports').json()['data']['items']==[]
    assert client.get('/api/v1/reports/'+report_id).status_code==404

def test_report_cursor_ties_and_owner_isolation(client):
    from test_identity import seed_report_history
    space,_=sign_in(client)
    with engine.begin() as db:
        owner=db.scalar(text('SELECT user_id FROM memberships WHERE workspace_id=:space'),dict(space=space))
        identifiers=seed_report_history(db,space,owner)
    first=client.get('/api/v1/reports').json()['data']
    assert [r['id'] for r in first['items']]==identifiers[:20]
    second=client.get('/api/v1/reports',params={'cursor':first['next_cursor']}).json()['data']
    assert [r['id'] for r in second['items']]==identifiers[20:]
    assert second['next_cursor'] is None
    assert client.get('/api/v1/reports').json()['data']==first
    sign_in(client)
    assert client.get('/api/v1/reports',params={'cursor':first['next_cursor']}).json()['data']['items']==[]
    assert client.get('/api/v1/reports/'+identifiers[0]).status_code==404


def test_researcher_analysis_permissions(client,monkeypatch,tmp_path):
    import worker
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,_=sign_in(client)
    sid=online_snapshot(client,monkeypatch,space)['result']['snapshot_id']
    snapshot=client.get('/api/v1/snapshots/'+sid).json()['data']
    model=client.post('/api/v1/model-configs',json=dict(name='Researcher model')).json()['data']
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='10',concurrency=1,expected_version=0)).status_code==200
    stats=client.post('/api/v1/tasks/login-summary',json=dict(workspace_id=space,days=1),headers={'Idempotency-Key':str(uuid4())}).json()['data']['task_id']
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"),dict(space=space))
    assert client.get('/api/v1/research-inputs').json()['data']['items'][0]['id']==sid
    assert client.get('/api/v1/tasks').status_code==403
    assert client.get('/api/v1/data-sources').status_code==403
    assert client.post('/api/v1/analyses/'+stats+'/cancel',json=dict(reason='user_request')).status_code==404
    body=dict(instrument_id=snapshot['instrument_id'],dataset_version_id=sid,model_config_version_id=model['id'],as_of=snapshot['manifest']['end_date'])
    def submit():
        token=client.post('/api/v1/analyses/precheck',json=body).json()['data']['precheck_token']
        r=client.post('/api/v1/analyses',json={**body,'precheck_token':token},headers={'Idempotency-Key':str(uuid4())})
        assert r.status_code==202,r.text
        return r.json()['data']['task_id']
    task=submit()
    assert client.get('/api/v1/analyses').json()['data']['items'][0]['task_id']==task
    assert client.post('/api/v1/analyses/'+task+'/cancel',json=dict(reason='user_request')).status_code==200
    task=submit()
    worker.execute.run(task,1)
    assert client.get('/api/v1/reports/'+task).status_code==200
    assert client.get('/api/v1/reports/'+task+'/download').status_code==200
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:space"),dict(space=space))
    for path in ('research-inputs','analyses','reports'):
        assert client.get('/api/v1/'+path).status_code==403


def test_multi_agent_uses_analysis_tasks_and_persists_structured_report(client,monkeypatch,tmp_path):
    import bars
    import worker
    from engines import tradingagents

    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,_=sign_in(client)
    sid=online_snapshot(client,monkeypatch,space)['result']['snapshot_id']
    snapshot=client.get('/api/v1/snapshots/'+sid).json()['data']
    model=client.post('/api/v1/model-configs',json=dict(name='Multi-agent task model')).json()['data']
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='10',concurrency=4,expected_version=0)).status_code==200
    with engine.connect() as db:
        history=bars.history(db,space,True,snapshot['instrument_id'],sid,'raw',None,
                             date.fromisoformat(snapshot['manifest']['end_date']))
    bar=history['items'][-1]
    answer=f"{str(bar.get('date') or bar.get('trade_date'))[:10]} 收盘价 {bar['close']} 元。"
    should_fail=False

    def fake_multi(check_live,evidence,*,output_limit,max_calls,timeout_seconds):
        if should_fail:
            raise ValueError('ENGINE_CONTRACT_FAILED')
        return {
            'engine':'TradingAgents','commit':tradingagents.COMMIT,'mode':'deepseek_multi',
            'active_agents':['equity','risk'],'active_skills':['price_history'],
            'active_skills_count':1,'transport_calls':3,'external_calls':3,'tool_calls':[],
            'delegation_trace':[],'answer':answer,
            'usage':{'inputTokens':1200,'outputTokens':180},
            'events':[{'seq':1,'type':'turn.completed'}],
            'capabilities':{
                'available':['priceHistory','technicals'],
                'unsupported':['macroSeries','news'],
                'data_domains':['point_in_time_price_history'],
            },
        }

    monkeypatch.setattr(tradingagents,'run_multi_agent',fake_multi)
    body=dict(instrument_id=snapshot['instrument_id'],dataset_version_id=sid,
              model_config_version_id=model['id'],as_of=snapshot['manifest']['end_date'],
              execution_mode='multi_agent',max_calls=3)

    def submit():
        precheck=client.post('/api/v1/analyses/precheck',json=body)
        assert precheck.status_code==200,precheck.text
        assert 'point_in_time_price_history' in precheck.json()['data']['capabilities']['data_domains']
        token=precheck.json()['data']['precheck_token']
        key=str(uuid4())
        payload={**body,'precheck_token':token}
        response=client.post('/api/v1/analyses',
            json=payload,headers={'Idempotency-Key':key})
        assert response.status_code==202,response.text
        return response.json()['data']['task_id'],key,payload

    task,key,payload=submit()
    duplicate=client.post('/api/v1/analyses',json=payload,headers={'Idempotency-Key':key})
    assert duplicate.status_code==202
    assert duplicate.json()['data']=={'task_id':task,'created':False}
    worker.execute.run(task,1)
    detail=client.get('/api/v1/tasks/'+task).json()['data']
    assert detail['status']=='succeeded',detail
    report=detail['result']
    assert report['kind']=='live_research_report'
    assert report['report_status']=='guard_passed'
    assert report['as_of']==body['as_of']
    assert report['data_hash']==report['inputs']['dataset_sha256']
    assert report['engine_version']['commit']==tradingagents.COMMIT
    assert report['model_version']['model']=='deepseek-flash'
    assert report['reproducibility']['execution_mode']=='multi_agent'
    assert report['citations'] and all(citation['verified'] for citation in report['citations'])
    assert report['capabilities']['available']==['priceHistory','technicals']
    assert client.get('/api/v1/reports/'+task).json()['data']['report']==report

    cancelled,_,_=submit()
    assert client.post('/api/v1/analyses/'+cancelled+'/cancel',
                       json=dict(reason='user_request')).status_code==200
    assert client.get('/api/v1/tasks/'+cancelled).json()['data']['status']=='cancelled'

    should_fail=True
    failed,_,_=submit()
    worker.execute.run(failed,1)
    failed_detail=client.get('/api/v1/tasks/'+failed).json()['data']
    assert failed_detail['status']=='failed'
    assert failed_detail['error_code']
