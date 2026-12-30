"""M3-B acceptance: actual engines, frozen manifests and failure boundaries."""
import copy
import json
import math
import statistics
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_identity import client,sign_in,engine
import worker
import backtest_metrics
import backtest_comparisons
import versioned_runs
from strategy_versions import digest,encoded


def post(client,path,body,key=None):
    return client.post('/api/v1/'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})


def family(client,name='Versioned rules'):
    response=post(client,'strategies',dict(name=name))
    assert response.status_code==201,response.text
    return response.json()['data']


def run(client,version,kind='backtest',execution='baseline'):
    path='backtests' if kind=='backtest' else 'prediction-backtests'
    body=dict(strategy_version_id=version)
    if kind=='backtest': body['engine']=execution
    response=post(client,path,body)
    assert response.status_code==202,response.text
    task=response.json()['data']['task_id']
    worker.execute.run(task,1)
    detail=client.get('/api/v1/'+path+'/'+task)
    assert detail.status_code==200,detail.text
    detail=detail.json()['data']
    assert detail['status']=='succeeded',detail
    return dict(kind=kind,run_id=task),detail


def test_versions_immutable_idempotent_and_legacy_compatible(client):
    sign_in(client)
    f=family(client)
    v1=client.get('/api/v1/strategies/'+f['id']+'/versions').json()['data']['items'][0]
    key=str(uuid4())
    body=dict(parent_version_id=v1['id'],params=dict(window=2))
    response=post(client,'strategies/'+f['id']+'/versions',body,key)
    assert response.status_code==201,response.text
    v2=response.json()['data']
    assert v2['ordinal']==2 and v2['parent_version_id']==v1['id'] and v2['sha256']!=v1['sha256']
    assert client.get('/api/v1/strategy-versions/'+v1['id']).json()['data']==v1
    assert post(client,'strategies/'+f['id']+'/versions',body,key).json()['data']==v2
    assert post(client,'strategies/'+f['id']+'/versions',body).status_code==200
    assert post(client,'strategies/'+f['id']+'/versions',dict(params=dict(window=3)),key).status_code==409
    assert post(client,'strategies/'+f['id']+'/versions',dict(params=dict(window=0))).status_code==422
    other=family(client,'Other series')
    assert post(client,'strategies/'+other['id']+'/versions',dict(parent_version_id=v1['id'],params=dict(window=2))).status_code==404
    # Keep old strategy IDs usable, and classify pre-manifest runs explicitly.
    legacy=post(client,'backtests',dict(strategy_id=f['id'])).json()['data']['task_id']
    worker.execute.run(legacy,1)
    old=client.get('/api/v1/backtests/'+legacy).json()['data']
    assert old['result']['strategy']['id']==f['id'] and old['reproducible'] is False
    assert post(client,'backtests/'+legacy+'/reproductions',{}).status_code==409
    assert post(client,'backtests',dict(strategy_id=f['id'],strategy_version_id=v1['id'])).status_code==422


def test_pre_m3b_strategy_fingerprint_is_reused(client):
    space,_=sign_in(client)
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    old=dict(name='Pre-M3-B immutable strategy',kind='close_momentum',params=dict(window=1),source_report_id=None,provenance={})
    with engine.begin() as db:
        identifier=db.scalar(text("INSERT INTO strategies(workspace_id,created_by,name,kind,params,input_hash) VALUES (:space,:user,:name,'close_momentum',CAST(:params AS jsonb),:hash) RETURNING id"),dict(space=space,user=user,name=old['name'],params=encoded(old['params']),hash=digest(old)))
    response=post(client,'strategies',dict(name=old['name']))
    assert response.status_code==200 and response.json()['data']['id']==str(identifier)


def test_metrics_independent_formulas_and_null_reasons():
    curve=[dict(date=f'2024-01-0{i+2}',cash=0,equity=e) for i,e in enumerate([110,99,121])]
    orders=[dict(date='2024-01-02',shares=2,price=10,fee=1),dict(date='2024-01-03',shares=1,price=20,fee=2)]
    result=backtest_metrics.compute(curve,orders,100)
    m=result['values']
    assert m['total_return']['value']==pytest.approx(.21,abs=1e-8)
    assert m['max_drawdown']['value']==pytest.approx(.1,abs=1e-8)
    returns=[.1,-.1,121/99-1]
    std=statistics.stdev(returns)
    assert m['volatility']['value']==pytest.approx(std*math.sqrt(252),abs=1e-8)
    assert m['sharpe']['value']==pytest.approx(statistics.mean(returns)/std*math.sqrt(252),abs=1e-8)
    assert m['turnover_total']['value']==pytest.approx(.2+20/110,abs=1e-8)
    assert m['turnover_mean']['value']==pytest.approx((.2+20/110)/3,abs=1e-8)
    assert m['total_fees']['value']==3
    assert m['annual_return']['value']==pytest.approx(1.21**84-1,rel=1e-8)
    assert result['initial_point']['equity']==100 and result['observations']==3
    flat=backtest_metrics.compute([dict(date='2024-01-02',equity=100),dict(date='2024-01-03',equity=100)],[],100)
    assert flat['values']['sharpe']['reason']=='ZERO_VOLATILITY'
    assert backtest_metrics.compute(curve[:1],[],100)['values']['sharpe']['reason']=='INSUFFICIENT_OBSERVATIONS'
    assert backtest_metrics.compute(curve,[],100,None)['values']['relative_return']['reason']=='BENCHMARK_UNAVAILABLE'
    assert all(v['value'] is None for v in backtest_metrics.compute([],[],None)['values'].values())
    assert 'NaN' not in encoded(result) and 'Infinity' not in encoded(result)


@pytest.mark.parametrize('field',backtest_comparisons.FIELDS)
def test_comparability_all_material_differences(field):
    manifest={k:'same' for k in backtest_comparisons.FIELDS}
    changed=dict(manifest,**{field:'different'})
    result=backtest_comparisons.comparability([dict(manifest=manifest),dict(manifest=changed)])
    assert result['comparable'] is False
    assert [d['field'] for d in result['differences']]==[field]


def test_comparison_validation_integrity_permissions_and_recovery(client,monkeypatch):
    space,_=sign_in(client)
    f=family(client)
    version=f['strategy_version_id']
    a,_=run(client,version)
    b,_=run(client,version)
    refs=[a,b]
    key=str(uuid4())
    response=post(client,'backtest-comparisons',dict(runs=refs),key)
    assert response.status_code==201,response.text
    report=response.json()['data'];identifier=report['comparison_id']
    assert report['comparability']['comparable'] is True
    assert post(client,'backtest-comparisons',dict(runs=refs),key).status_code==200
    assert post(client,'backtest-comparisons',dict(runs=refs[::-1]),key).status_code==409
    for invalid in ([a],[a,a],refs*5): assert post(client,'backtest-comparisons',dict(runs=invalid)).status_code==422
    missing=dict(kind='backtest',run_id=str(uuid4()))
    assert post(client,'backtest-comparisons',dict(runs=[a,missing])).status_code==404
    queued=post(client,'backtests',dict(strategy_version_id=version)).json()['data']['task_id']
    assert post(client,'backtest-comparisons',dict(runs=[a,dict(kind='backtest',run_id=queued)])).status_code==422
    url='/api/v1/backtest-comparisons/'+identifier
    assert client.get(url+'/export').json()==report
    actual_environment=versioned_runs.environment
    with monkeypatch.context() as context:
        context.setattr(versioned_runs,'environment',lambda:dict(actual_environment(),application_python='unsupported'))
        historical=client.get('/api/v1/backtests/'+a['run_id'])
        assert historical.status_code==200 and historical.json()['data']['reproducible'] is False
        assert client.get(url).status_code==200  # Intact reports remain readable across runtime upgrades.
        assert post(client,'backtests/'+a['run_id']+'/reproductions',{}).status_code==409
    assert client.get('/api/v1/backtest-comparisons?limit=1').json()['data']['next_cursor']
    # Restore bytes after each corruption; verified reports become readable again.
    with engine.begin() as db:
        original=db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),dict(id=a['run_id']))
        db.execute(text("UPDATE task_results SET payload=jsonb_set(payload,'{metrics,orders}','999') WHERE task_id=:id"),dict(id=a['run_id']))
    assert client.get(url).status_code==409 and client.get(url+'/export').status_code==409
    assert client.get('/api/v1/backtest-comparisons').json()['data']['items'][0]['integrity_valid'] is False
    with engine.begin() as db: db.execute(text('UPDATE task_results SET payload=CAST(:p AS jsonb) WHERE task_id=:id'),dict(id=a['run_id'],p=encoded(original)))
    assert client.get(url).json()['data']==report
    with engine.begin() as db:
        db.execute(text("UPDATE backtest_comparisons SET payload=jsonb_set(payload,'{schema_version}','99') WHERE id=:id"),dict(id=identifier))
    assert client.get(url).status_code==409
    with engine.begin() as db:
        db.execute(text('UPDATE backtest_comparisons SET payload=CAST(:p AS jsonb) WHERE id=:id'),dict(id=identifier,p=encoded(report)))
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=space))
    assert client.get(url).status_code==200
    assert post(client,'strategies/'+f['id']+'/versions',dict(params=dict(window=3))).status_code==403
    assert post(client,'backtest-comparisons',dict(runs=refs)).status_code==201
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"),dict(id=space))
    assert post(client,'backtest-comparisons',dict(runs=refs)).status_code==403
    assert client.get(url+'/export').status_code==403
    sign_in(client)
    assert client.get(url).status_code==404 and client.get('/api/v1/backtests/'+a['run_id']).status_code==404
    new_user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db:
        db.execute(text("INSERT INTO memberships(workspace_id,user_id,role) VALUES (:space,:user,'researcher')"),dict(space=space,user=new_user))
    assert client.post('/api/v1/auth/workspace',json=dict(workspace_id=space)).status_code==200
    assert client.get('/api/v1/strategy-versions/'+version).status_code==200
    assert client.get(url).status_code==404 and client.get('/api/v1/backtests/'+a['run_id']).status_code==404
    assert post(client,'backtest-comparisons',dict(runs=refs)).status_code==404


def test_populated_downgrade_refuses_history_loss(client):
    import subprocess
    import sys
    sign_in(client)
    f=family(client)
    with engine.connect() as db: expected=db.scalar(text('SELECT version_num FROM alembic_version'))
    result=subprocess.run([sys.executable,'-m','alembic','downgrade','026_factor_manifest'],capture_output=True,text=True,timeout=30)
    assert result.returncode!=0 and 'preserve history' in result.stderr
    with engine.connect() as db: assert db.scalar(text('SELECT version_num FROM alembic_version'))==expected
    assert client.get('/api/v1/strategy-versions/'+f['strategy_version_id']).status_code==200


def test_rule_qlib_version_parameters_and_fixed_reproduction(client):
    sign_in(client)
    f=family(client)
    v1=f['strategy_version_id']
    v2=post(client,'strategies/'+f['id']+'/versions',dict(params=dict(window=2))).json()['data']['id']
    a,detail=run(client,v1,execution='qlib')
    b,second=run(client,v2,execution='qlib')
    assert detail['result']['strategy']['params']['window']==1
    assert second['result']['strategy']['params']['window']==2
    assert detail['result']['orders']!=second['result']['orders']
    # New versions do not affect a reproduction of the original manifest.
    post(client,'strategies/'+f['id']+'/versions',dict(params=dict(window=3)))
    replay=post(client,'backtests/'+a['run_id']+'/reproductions',{})
    assert replay.status_code==202,replay.text
    task=replay.json()['data']['task_id'];worker.execute.run(task,1)
    result=client.get('/api/v1/backtests/'+task).json()['data']['result']
    assert result['reproduced_from']==a['run_id'] and result['strategy_version_id']==v1
    assert result['orders']==detail['result']['orders'] and result['equity']==detail['result']['equity']
    report=post(client,'backtest-comparisons',dict(runs=[a,b])).json()['data']
    assert report['comparability']['comparable'] is False  # Different effective windows.
    assert 'dates' in [d['field'] for d in report['comparability']['differences']]
    with engine.begin() as db:
        db.execute(text("UPDATE versioned_runs SET frozen_input=jsonb_set(frozen_input,'{environment,application_python}','\"unsupported\"') WHERE task_id=:id"),dict(id=a['run_id']))
    assert post(client,'backtests/'+a['run_id']+'/reproductions',{}).status_code==409


def test_real_prediction_versions_comparable_reports_and_evidence_failure(client):
    from test_trainings import submit_training
    sign_in(client)
    train=submit_training(client);worker.execute.run(train,1)
    trained=client.get('/api/v1/tasks/'+train).json()['data']['result']
    pred=trained['prediction_id']
    f=post(client,'strategies',dict(name='Frozen ranks',kind='prediction_topk_dropout',prediction_id=pred,params=dict(topk=1,n_drop=0)))
    assert f.status_code==201,f.text
    f=f.json()['data'];v1=f['strategy_version_id']
    v2=post(client,'strategies/'+f['id']+'/versions',dict(params=dict(topk=3,n_drop=1))).json()['data']['id']
    assert post(client,'strategies/'+f['id']+'/versions',dict(params=dict(topk=6,n_drop=1))).status_code==422
    a,first=run(client,v1,'prediction_backtest')
    b,second=run(client,v2,'prediction_backtest')
    assert first['result']['actual_strategy']==dict(topk=1,n_drop=0)
    assert second['result']['actual_strategy']==dict(topk=3,n_drop=1)
    for result,cap in ((first['result'],1),(second['result'],3)):
        assert result['synthetic'] is False and result['mode'] == 'point_in_time'
        assert result['manifest']['benchmark'] == 'equal_weight_universe_close_to_close'
        assert result['standard_metrics']['values']['relative_return']['value'] is not None
        assert max(sum(q>0 for q in row['quantities'].values()) for row in result['equity'])<=cap
    assert first['result']['orders']!=second['result']['orders']
    replay=post(client,'prediction-backtests/'+a['run_id']+'/reproductions',{}).json()['data']['task_id']
    worker.execute.run(replay,1)
    third=client.get('/api/v1/prediction-backtests/'+replay).json()['data']
    assert third['status']=='succeeded',third
    assert third['result']['orders']==first['result']['orders']
    report=post(client,'backtest-comparisons',dict(runs=[a,b,dict(kind='prediction_backtest',run_id=replay)])).json()['data']
    assert report['comparability']['comparable'] is True,report['comparability']
    assert len(report['members'])==3 and report['members'][0]['metrics']['initial_point']['equity']==100000
    # Missing frozen training snapshot invalidates existing report reads/exports too.
    with engine.begin() as db:
        db.execute(text("UPDATE task_results SET payload=payload-'input_snapshot' WHERE task_id=:id"),dict(id=train))
    url='/api/v1/backtest-comparisons/'+report['comparison_id']
    assert client.get(url).status_code==409 and client.get(url+'/export').status_code==409
    assert post(client,'prediction-backtests/'+a['run_id']+'/reproductions',{}).status_code==409
    with engine.begin() as db: db.execute(text('UPDATE task_results SET payload=CAST(:p AS jsonb) WHERE task_id=:id'),dict(id=train,p=encoded(trained)))
    assert client.get(url).status_code==200


def test_comparison_rejects_missing_physical_source_and_restores(client,monkeypatch,tmp_path):
    import snapshots
    from test_snapshots import online_snapshot
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,_=sign_in(client)
    synced=online_snapshot(client,monkeypatch,space)['result']
    snapshot=client.get('/api/v1/snapshots/'+synced['snapshot_id']).json()['data']
    model=post(client,'model-configs',dict(name='Source integrity model')).json()['data']
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='10',concurrency=1,expected_version=0)).status_code==200
    inputs=dict(instrument_id=snapshot['instrument_id'],dataset_version_id=synced['snapshot_id'],
                model_config_version_id=model['id'],as_of=snapshot['manifest']['end_date'])
    token=post(client,'analyses/precheck',inputs).json()['data']['precheck_token']
    analysis=post(client,'analyses',dict(inputs,precheck_token=token)).json()['data']['task_id']
    worker.execute.run(analysis,1)
    response=post(client,'strategies',dict(name='Physical source strategy',source_report_id=analysis))
    assert response.status_code==201,response.text
    f=response.json()['data']
    first,_=run(client,f['strategy_version_id'])
    second,_=run(client,f['strategy_version_id'])
    comparison=post(client,'backtest-comparisons',dict(runs=[first,second])).json()['data']
    url='/api/v1/backtest-comparisons/'+comparison['comparison_id']
    old=post(client,'backtests',dict(strategy_id=f['id'])).json()['data']['task_id']
    worker.execute.run(old,1)
    legacy_comparison=post(client,'backtest-comparisons',dict(runs=[first,dict(kind='backtest',run_id=old)])).json()['data']
    assert legacy_comparison['comparability']['comparable'] is False
    legacy_url='/api/v1/backtest-comparisons/'+legacy_comparison['comparison_id']
    for name in ('bars.parquet','manifest.json'):
        path=snapshots.files(space,snapshot['artifact_id'])/name
        raw=path.read_bytes()
        try:
            path.unlink()
            assert client.get(url).status_code==409
            assert client.get(url+'/export').status_code==409
            assert client.get(legacy_url).status_code==409 and client.get(legacy_url+'/export').status_code==409
            assert post(client,'backtests/'+first['run_id']+'/reproductions',{}).status_code==409
        finally: path.write_bytes(raw)
        assert client.get(url).status_code==200
        assert client.get(legacy_url).status_code==200


@pytest.mark.parametrize('stop',['cancel','lease','timeout','late_cancel','late_lease'])
def test_versioned_run_fencing_and_actual_process_cleanup(client,monkeypatch,stop):
    from engines import qlib_process
    import tasks
    sign_in(client)
    f=family(client)
    task=post(client,'backtests',dict(strategy_version_id=f['strategy_version_id'],engine='qlib')).json()['data']['task_id']
    old_run,old_popen=qlib_process.run,qlib_process.subprocess.Popen
    processes=[]
    def spawn(*args,**kwargs):
        p=old_popen(*args,**kwargs);processes.append(p);return p
    monkeypatch.setattr(qlib_process.subprocess,'Popen',spawn)
    def interrupted(check_live,window,**kwargs):
        calls=0
        def stop_now():
            if 'cancel' in stop: assert post(client,'backtests/'+task+'/cancel',dict(reason='user_request')).status_code==202
            else:
                with engine.begin() as db:
                    db.execute(text("UPDATE task_attempts SET lease_until=clock_timestamp()-interval '1 second' WHERE task_id=:id"),dict(id=task));tasks.recover(db)
        if stop.startswith('late'):
            output=old_run(check_live,window,**kwargs);stop_now();return output
        def live():
            nonlocal calls
            calls+=1
            if calls==3 and stop!='timeout': stop_now()
            return check_live()
        if stop=='timeout': kwargs['timeout_seconds']=0.1
        return old_run(live,window,**kwargs)
    monkeypatch.setattr(qlib_process,'run',interrupted)
    worker.execute.run(task,1)
    detail=client.get('/api/v1/tasks/'+task).json()['data']
    assert detail['result'] is None
    assert detail['status']==('failed' if stop=='timeout' else ('cancelled' if 'cancel' in stop else 'queued'))
    assert processes and all(p.poll() is not None for p in processes)


from test_tasks import isolated_dispatch


def test_versioned_outbox_recovery_and_duplicate_delivery(client,isolated_dispatch):
    from test_tasks import consumer,wait_for
    sign_in(client)
    f=family(client,'Broker recovery strategy')
    task=post(client,'backtests',dict(strategy_version_id=f['strategy_version_id'],engine='baseline')).json()['data']['task_id']
    def offline(*args): raise ConnectionError('test broker interruption')
    assert not worker.dispatch(offline)
    with engine.begin() as db:
        assert db.scalar(text('SELECT retry_count FROM outbox WHERE task_id=:id'),dict(id=task))==1
        db.execute(text('UPDATE outbox SET due_at=clock_timestamp() WHERE task_id=:id'),dict(id=task))
    process=consumer()
    try:
        assert worker.dispatch()
        wait_for(task,'succeeded')
    finally:
        process.kill();process.wait(timeout=10)
    worker.execute.run(task,1)
    with engine.connect() as db: assert db.scalar(text('SELECT count(*) FROM task_results WHERE task_id=:id'),dict(id=task))==1
