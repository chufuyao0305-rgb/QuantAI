from uuid import uuid4

import pytest
from sqlalchemy import text

import worker
from test_identity import client, sign_in, engine


def make_dataset(client, name='Training dataset'):
    import real_bars
    space = client.get('/api/v1/auth/me').json()['data']['workspace_id']
    with engine.begin() as db:
        pit_id, _ = real_bars.pit_dataset(db, space, sessions=60)
    return client.post('/api/v1/datasets', json=dict(name=name, kind='pit_real',
                        config=dict(pit_dataset_id=pit_id,prefer_adjust='raw')))


def test_dataset_crud_and_permissions(client):
    space, _ = sign_in(client)
    assert client.get('/api/v1/datasets').json()['data']['items'] == []
    created = make_dataset(client)
    assert created.status_code == 201
    ds = created.json()['data']
    assert ds['config']['securities']==5 and ds['config']['sessions']==60
    assert ds['config']['price_source']=='recorded_tencent'
    for payload in [dict(name='missing'),dict(name='reject',kind='synthetic_multi',config={})]:
        assert client.post('/api/v1/datasets',json=payload).status_code==422
    assert ds['fields'] == ['open', 'high', 'low', 'close', 'volume', 'factor']
    assert ds['restrictions'] == ['point_in_time_bounded', 'not_investment_advice']
    assert make_dataset(client).json()['data']['id'] == ds['id']  # immutable version reuse
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"), dict(space=space))
    assert client.get('/api/v1/datasets').status_code == 200
    assert client.post('/api/v1/datasets', json=dict(name='x',kind='pit_real',config=dict(pit_dataset_id=ds['config']['pit_dataset_id']))).status_code == 403


def test_training_admission_rejects_invalid_segments(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    overlap = dict(dataset_id=ds['id'], segments=dict(train=[3, 29], valid=[29, 39], test=[40, 58]))
    assert client.post('/api/v1/trainings', json=overlap, headers={'Idempotency-Key': str(uuid4())}).status_code == 422
    out_of_range = dict(dataset_id=ds['id'], segments=dict(train=[3, 29], valid=[30, 39], test=[40, 70]))
    assert client.post('/api/v1/trainings', json=out_of_range,
                       headers={'Idempotency-Key': str(uuid4())}).status_code == 409
    missing = dict(dataset_id=str(uuid4()), segments=dict(train=[3, 29], valid=[30, 39], test=[40, 58]))
    assert client.post('/api/v1/trainings', json=missing,
                       headers={'Idempotency-Key': str(uuid4())}).status_code == 404


def test_training_run_and_registration(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    body = dict(dataset_id=ds['id'], segments=dict(train=[3, 29], valid=[30, 39], test=[40, 58]))
    response = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': str(uuid4())})
    assert response.status_code == 202
    task = response.json()['data']['task_id']
    worker.execute.run(task, 1)
    detail = client.get('/api/v1/tasks/' + task).json()['data']
    assert detail['status'] == 'succeeded', detail
    result = detail['result']
    assert result['kind'] == 'training_run' and result['synthetic'] is False
    assert result['model_id'] and result['prediction_id']
    assert result['metrics']['train_rows'] > 0 and result['metrics']['test_rows'] > 0
    assert result['metrics']['orders'] > 0 and result['metrics']['fills'] > 0
    assert result['replay_runs'] == 2
    assert result['lineage']['snapshot_version']
    assert result['lineage']['feature_version']
    assert result['artifacts']['model_text'] and result['artifacts']['predictions']
    import hashlib
    assert hashlib.sha256(result['artifacts']['model_text'].encode()).hexdigest() == result['artifacts']['predictions'][0]['model_sha256']
    # Registered model and prediction are readable.
    models = client.get('/api/v1/models').json()['data']['items']
    assert any(m['id'] == result['model_id'] for m in models)
    preds = client.get('/api/v1/predictions').json()['data']['items']
    assert any(p['id'] == result['prediction_id'] and p['model_id'] == result['model_id'] for p in preds)
    # Idempotent resubmission reuses the task.
    key = str(uuid4())
    first = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': key}).json()['data']['task_id']
    assert client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': key}).json()['data']['task_id'] == first


def test_segment_type_validation_returns_422(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    bad = dict(dataset_id=ds['id'], segments=dict(train=[None, 29], valid=[30, 39], test=[40, 58]))
    assert client.post('/api/v1/trainings', json=bad, headers={'Idempotency-Key': str(uuid4())}).status_code == 422


def test_researcher_can_cancel_own_training(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"), dict(space=space))
    body = dict(dataset_id=ds['id'], segments=dict(train=[3, 29], valid=[30, 39], test=[40, 58]))
    task = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    assert client.post('/api/v1/trainings/' + task + '/cancel', json=dict(reason='user_request')).status_code == 200
    items = client.get('/api/v1/trainings').json()['data']['items']
    assert any(r['task_id'] == task and r['status'] == 'cancelled' for r in items)


def test_training_params_take_effect(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    body = dict(dataset_id=ds['id'], params=dict(num_boost_round=5),
                segments=dict(train=[3, 29], valid=[30, 39], test=[40, 58]))
    task = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    worker.execute.run(task, 1)
    result = client.get('/api/v1/tasks/' + task).json()['data']['result']
    assert result['metrics']['requested_boost_rounds'] == 5
    assert result['metrics']['actual_boost_rounds'] == 5


def test_rolling_window_training(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    body = dict(dataset_id=ds['id'], rolling=dict(window_size=24, step=10, num_windows=2))
    task = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    worker.execute.run(task, 1)
    result = client.get('/api/v1/tasks/' + task).json()['data']['result']
    assert result['num_windows'] == 2
    assert len(result['windows']) == 2
    assert len(client.get('/api/v1/models').json()['data']['items']) == 2
    assert len(client.get('/api/v1/predictions').json()['data']['items']) == 2


def test_prediction_backtest_run(client):
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    body = dict(dataset_id=ds['id'], segments=dict(train=[3, 29], valid=[30, 39], test=[40, 58]))
    train_task = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    worker.execute.run(train_task, 1)
    prediction_id = client.get('/api/v1/tasks/' + train_task).json()['data']['result']['prediction_id']
    bt = client.post('/api/v1/prediction-backtests', json=dict(prediction_id=prediction_id),
                     headers={'Idempotency-Key': str(uuid4())})
    assert bt.status_code == 202, bt.text
    bt_task = bt.json()['data']['task_id']
    worker.execute.run(bt_task, 1)
    result = client.get('/api/v1/tasks/' + bt_task).json()['data']['result']
    assert result['kind'] == 'prediction_backtest'
    assert result['execution']['data_kind'] == 'pit_real_ohlcv'
    assert result['execution']['benchmark'] == 'equal_weight_universe_close_to_close'
    assert result['prediction_id'] == prediction_id
    assert result['metrics']['orders'] > 0 and result['metrics']['sessions'] > 0
    # Reconcile outside Qlib using only the frozen platform report inputs/fills.
    import math
    bars = {(r['datetime'], r['instrument']): r for r in result['source_bars']}
    cash, holdings = 100000.0, {}
    for row in result['equity']:
        for order in result['orders']:
            if order['date'][:10] != row['date']:
                continue
            sign = 1 if order['side'] == 'buy' else -1
            symbol, shares = order['instrument_id'], order['shares']
            assert order['signal_available_at'] < order['date']
            assert math.isclose(order['price'], bars[(row['date'], symbol)]['open'], rel_tol=1e-8, abs_tol=1e-8)
            fee = max(shares * order['price'] * (0.0005 if sign == 1 else 0.0015), 5.0) if shares else 0
            assert math.isclose(order['fee'], fee, rel_tol=1e-8, abs_tol=1e-8)
            cash -= sign * shares * order['price'] + order['fee']
            holdings[symbol] = holdings.get(symbol, 0) + sign * shares
        assert math.isclose(cash, row['cash'], rel_tol=1e-8, abs_tol=1e-8)
        assert holdings == {s:q for s,q in row['quantities'].items() if s in holdings}
        equity = cash + sum(q * bars[(row['date'], s)]['close'] for s,q in holdings.items())
        assert math.isclose(equity, row['equity'], rel_tol=1e-8, abs_tol=1e-8)
    assert result['replay_runs'] == 2
    key = str(uuid4())
    replay = client.post('/api/v1/prediction-backtests', json=dict(prediction_id=prediction_id), headers={'Idempotency-Key':key})
    replay_task = replay.json()['data']['task_id']
    assert replay_task != bt_task
    assert client.post('/api/v1/prediction-backtests', json=dict(prediction_id=prediction_id), headers={'Idempotency-Key':key}).status_code == 200
    with engine.begin() as db:
        another=db.scalar(text('INSERT INTO predictions(workspace_id,model_id,artifact_sha256,as_of) SELECT workspace_id,model_id,artifact_sha256,as_of FROM predictions WHERE id=:id RETURNING id'),dict(id=prediction_id))
    assert client.post('/api/v1/prediction-backtests',json=dict(prediction_id=str(another)),headers={'Idempotency-Key':key}).status_code==409
    worker.execute.run(replay_task, 1)
    replay_result = client.get('/api/v1/tasks/'+replay_task).json()['data']['result']
    assert replay_result['orders'] == result['orders'] and replay_result['equity'] == result['equity']
    cancel_task=client.post('/api/v1/prediction-backtests',json=dict(prediction_id=prediction_id),headers={'Idempotency-Key':str(uuid4())}).json()['data']['task_id']
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=space))
    assert client.post('/api/v1/prediction-backtests/'+cancel_task+'/cancel',json=dict(reason='user_request')).status_code==200
    # Missing prediction is invisible.
    assert client.post('/api/v1/prediction-backtests', json=dict(prediction_id=str(uuid4())),
                       headers={'Idempotency-Key': str(uuid4())}).status_code == 404


def test_model_integrity_failure_on_tamper(client):
    import json
    space, _ = sign_in(client)
    ds = make_dataset(client).json()['data']
    body = dict(dataset_id=ds['id'], segments=dict(train=[3, 29], valid=[30, 39], test=[40, 58]))
    task = client.post('/api/v1/trainings', json=body, headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    worker.execute.run(task, 1)
    assert len(client.get('/api/v1/models').json()['data']['items']) == 1
    with engine.begin() as db:
        payload = db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'), dict(id=task))
        payload = dict(payload)
        payload['windows'][0]['artifacts']['model_text'] = 'tampered'
        db.execute(text("UPDATE task_results SET payload=CAST(:payload AS jsonb) WHERE task_id=:id"),
                   dict(id=task, payload=json.dumps(payload)))
    assert client.get('/api/v1/models').status_code == 409


def submit_training(client):
    ds = make_dataset(client).json()['data']
    return client.post('/api/v1/trainings',json=dict(dataset_id=ds['id'],segments=dict(train=[3,29],valid=[30,39],test=[40,58])),
                       headers={'Idempotency-Key':str(uuid4())}).json()['data']['task_id']


def test_prediction_consumer_rejects_corrupt_and_missing_evidence(client):
    import copy
    import json
    sign_in(client)
    task = submit_training(client)
    worker.execute.run(task,1)
    original = client.get('/api/v1/tasks/'+task).json()['data']['result']
    for corruption in ('score', 'missing_prediction', 'model'):
        bt = client.post('/api/v1/prediction-backtests',json=dict(prediction_id=original['prediction_id']),
                         headers={'Idempotency-Key':str(uuid4())}).json()['data']['task_id']
        payload = copy.deepcopy(original)
        artifacts = payload['windows'][0]['artifacts']
        if corruption == 'score': artifacts['predictions'][0]['score'] += 100
        elif corruption == 'model': artifacts['model_text'] = 'tampered'
        else: del artifacts['predictions']
        with engine.begin() as db:
            db.execute(text('UPDATE task_results SET payload=CAST(:p AS jsonb) WHERE task_id=:id'),dict(id=task,p=json.dumps(payload)))
        worker.execute.run(bt,1)
        detail = client.get('/api/v1/tasks/'+bt).json()['data']
        assert detail['status'] == 'failed' and detail['result'] is None
    # Scope checks use a distinct authenticated owner/workspace.
    sign_in(client)
    assert client.post('/api/v1/prediction-backtests',json=dict(prediction_id=original['prediction_id']),
                       headers={'Idempotency-Key':str(uuid4())}).status_code == 404


def test_prediction_engine_rejects_future_availability_and_lineage(client):
    import copy
    import hashlib
    import json
    import prediction_backtests
    from engines.predict_backtest_process import run
    sign_in(client)
    task = submit_training(client)
    worker.execute.run(task,1)
    pred = client.get('/api/v1/tasks/'+task).json()['data']['result']['prediction_id']
    bt = client.post('/api/v1/prediction-backtests',json=dict(prediction_id=pred),headers={'Idempotency-Key':str(uuid4())}).json()['data']['task_id']
    with engine.connect() as db: config, _ = prediction_backtests.load(db,bt)
    for field, value in [('available_at','2099-01-01T15:00:00+08:00'),('snapshot_version','wrong'),('model_sha256','wrong'),('feature_version','wrong')]:
        changed=copy.deepcopy(config)
        changed['predictions'][0][field]=value
        changed['prediction_sha256']=hashlib.sha256(json.dumps(changed['predictions'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
        with pytest.raises(ValueError,match='PREDICT_BACKTEST_FAILED'):
            run(lambda:True,changed)


@pytest.mark.parametrize('stop', ['cancel','lease'])
def test_running_training_stops_actual_child_without_registration(client,monkeypatch,stop):
    import tasks
    from engines import train_process
    sign_in(client)
    task = submit_training(client)
    original_run, original_popen = train_process.run, train_process.subprocess.Popen
    processes=[]
    def spawn(*args,**kwargs):
        process=original_popen(*args,**kwargs);processes.append(process);return process
    monkeypatch.setattr(train_process.subprocess,'Popen',spawn)
    def interrupted(check_live,config):
        checks=0
        def live():
            nonlocal checks
            checks+=1
            if checks==3:
                if stop=='cancel':
                    assert client.post('/api/v1/trainings/'+task+'/cancel',json=dict(reason='user_request')).status_code==202
                else:
                    with engine.begin() as db:
                        db.execute(text("UPDATE task_attempts SET lease_until=clock_timestamp()-interval '1 second' WHERE task_id=:id"),dict(id=task))
                        tasks.recover(db)
            return check_live()
        return original_run(live,config)
    monkeypatch.setattr(train_process,'run',interrupted)
    worker.execute.run(task,1)
    detail=client.get('/api/v1/tasks/'+task).json()['data']
    assert detail['status']==('cancelled' if stop=='cancel' else 'queued') and detail['result'] is None
    assert processes and all(p.poll() is not None for p in processes)
    assert client.get('/api/v1/models').json()['data']['items']==[]
    assert client.get('/api/v1/predictions').json()['data']['items']==[]
    with engine.connect() as db:
        assert db.scalar(text('SELECT count(*) FROM task_results WHERE task_id=:id'),dict(id=task))==0


@pytest.mark.parametrize('stop',['cancel','lease'])
def test_training_late_result_cannot_publish(client,monkeypatch,stop):
    import tasks
    import trainings
    from engines import train_process
    sign_in(client)
    task=submit_training(client)
    def late(check_live,config):
        if stop=='cancel': client.post('/api/v1/trainings/'+task+'/cancel',json=dict(reason='user_request'))
        else:
            with engine.begin() as db:
                db.execute(text("UPDATE task_attempts SET lease_until=clock_timestamp()-interval '1 second' WHERE task_id=:id"),dict(id=task))
                tasks.recover(db)
        return {'engine':'Qlib'}
    def forbidden_publish(*args): raise AssertionError('stale training attempted publication')
    monkeypatch.setattr(train_process,'run',late)
    monkeypatch.setattr(trainings,'result',forbidden_publish)
    worker.execute.run(task,1)
    assert client.get('/api/v1/tasks/'+task).json()['data']['result'] is None
    assert client.get('/api/v1/models').json()['data']['items']==[]


def test_training_engine_guards():
    import subprocess
    from pathlib import Path
    import os
    import tempfile
    platform=Path(__file__).resolve().parents[1]
    env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','PATHEXT','SYSTEMDRIVE'}}
    with tempfile.TemporaryDirectory(prefix='m3a-guard-') as directory:
        env['USERPROFILE']=directory
        result=subprocess.run([str(platform/'.venv-m0-qlib/Scripts/python.exe'),str(platform/'backend/engines/training_guard_checks.py')],
                              env=env,capture_output=True,text=True,timeout=90)
    assert result.returncode==0,result.stdout+result.stderr


def test_training_timeout_and_inactive_lease_cleanup(monkeypatch):
    from engines import train_process
    import trainings
    processes=[]
    popen=train_process.subprocess.Popen
    def spawn(*args,**kwargs):
        assert not any('KEY' in k or 'DATABASE' in k for k in kwargs['env'])
        process=popen(*args,**kwargs);processes.append(process);return process
    monkeypatch.setattr(train_process.subprocess,'Popen',spawn)
    import real_bars
    config=dict(securities=5,sessions=60,seed=0,params=trainings.DEFAULT_PARAMS,bars_rows=real_bars.training_rows(60),
                segments=[dict(train=[3,29],valid=[30,39],test=[40,58])])
    with pytest.raises(ValueError,match='TRAIN_STOPPED'): train_process.run(lambda:False,config)
    assert not processes
    with pytest.raises(ValueError,match='TRAIN_TIMEOUT'): train_process.run(lambda:True,config,timeout_seconds=0.1)
    assert processes and all(p.poll() is not None for p in processes)
