from uuid import uuid4

import pytest
from sqlalchemy import text

import worker
from test_identity import client, sign_in, engine


def make_strategy(client):
    return client.post('/api/v1/strategies',
                       json=dict(name='Momentum baseline', kind='close_momentum', params=dict(window=1)))


def submit_backtest(client, strategy_id, key=None):
    return client.post('/api/v1/backtests', json=dict(strategy_id=str(strategy_id)),
                       headers={'Idempotency-Key': key or str(uuid4())})


def test_strategy_crud_and_permissions(client):
    space, _ = sign_in(client)
    url = '/api/v1/strategies'
    assert client.get(url).json()['data']['items'] == []
    created = make_strategy(client)
    assert created.status_code == 201
    strategy = created.json()['data']
    assert strategy['params'] == dict(window=1)
    assert strategy['kind'] == 'close_momentum'
    duplicate = make_strategy(client)
    assert duplicate.json()['data']['id'] == strategy['id']  # same input reuses the immutable version
    assert len(client.get(url).json()['data']['items']) == 1
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"), dict(space=space))
    assert client.get(url).status_code == 200
    assert client.post(url, json=dict(name='x')).status_code == 403
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:space"), dict(space=space))
    assert client.get(url).status_code == 403


def test_backtest_run_result_and_idempotency(client, monkeypatch, tmp_path):
    space, _ = sign_in(client)
    strategy = make_strategy(client).json()['data']
    response = submit_backtest(client, strategy['id'])
    assert response.status_code == 202
    task = response.json()['data']['task_id']
    worker.execute.run(task, 1)
    detail = client.get('/api/v1/tasks/' + task).json()['data']
    assert detail['status'] == 'succeeded'
    result = detail['result']
    assert result['kind'] == 'rule_baseline_backtest' and result['synthetic'] is True
    assert result['metrics']['orders'] > 0
    assert len(result['orders']) == result['metrics']['orders']
    assert len(result['equity']) == result['metrics']['sessions']
    assert result['external_calls'] == 0
    assert 'SYNTHETIC_ONLY' in result['risks']
    # Idempotent submission reuses the same logical task.
    key = str(uuid4())
    first = submit_backtest(client, strategy['id'], key).json()['data']['task_id']
    assert submit_backtest(client, strategy['id'], key).json()['data']['task_id'] == first
    # Listed under the backtest operation.
    items = client.get('/api/v1/backtests').json()['data']['items']
    assert {row['task_id'] for row in items} >= {task, first}
    # Unknown strategy is invisible (404).
    assert client.post('/api/v1/backtests', json=dict(strategy_id=str(uuid4())),
                       headers={'Idempotency-Key': str(uuid4())}).status_code == 404


def test_backtest_strategy_is_workspace_scoped(client):
    space, other = sign_in(client)
    strategy = make_strategy(client).json()['data']
    # Grant the same user a submit-capable role in the other workspace, so the only
    # thing blocking the cross-workspace strategy is workspace scoping.
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"), dict(space=other))
    client.post('/api/v1/auth/workspace', json=dict(workspace_id=other))
    assert client.post('/api/v1/backtests', json=dict(strategy_id=strategy['id']),
                       headers={'Idempotency-Key': str(uuid4())}).status_code == 404

def test_qlib_worker_result_and_engine_idempotency(client):
    sign_in(client)
    strategy = make_strategy(client).json()['data']
    key = str(uuid4())
    body = dict(strategy_id=strategy['id'], engine='qlib')
    response = client.post('/api/v1/backtests', json=body, headers={'Idempotency-Key': key})
    assert response.status_code == 202
    task = response.json()['data']['task_id']
    assert client.post('/api/v1/backtests', json=body, headers={'Idempotency-Key': key}).status_code == 200
    assert client.post('/api/v1/backtests', json=dict(strategy_id=strategy['id']),
                       headers={'Idempotency-Key': key}).status_code == 409
    worker.execute.run(task, 1)
    detail = client.get('/api/v1/tasks/' + task).json()['data']
    assert detail['status'] == 'succeeded', detail
    result = detail['result']
    assert result['kind'] == 'qlib_baseline_backtest'
    assert result['strategy']['id'] == strategy['id']
    assert result['metrics']['orders'] > 0 and result['replay_runs'] == 2
    assert result['metrics']['final_equity'] == result['equity'][-1]['equity']
    assert result['external_calls'] == 0 and result['synthetic'] is True
    assert len(result['artifact_sha256']) == 64


def insert_pit_dataset(space):
    with engine.begin() as db:
        return str(db.scalar(text("""INSERT INTO pit_datasets(workspace_id,version,size_bytes,instrument_count,start_date,end_date)
            VALUES (:space,:version,1,1,'2024-01-01','2024-01-31') RETURNING id"""),
            dict(space=space, version='pit-' + str(uuid4()))))


def test_pit_engine_submission_boundaries(client):
    space, _ = sign_in(client)
    momentum = make_strategy(client).json()['data']
    valuation = client.post('/api/v1/strategies', json=dict(name='Value', kind='valuation_value',
                                                            params=dict(field='pe_ttm', top_n=1, hold_days=5))).json()['data']
    dataset_a = insert_pit_dataset(space)
    dataset_b = insert_pit_dataset(space)

    def post(body, key=None):
        return client.post('/api/v1/backtests', json=body, headers={'Idempotency-Key': key or str(uuid4())})

    # A PIT dataset is only meaningful for the pit engine; it must not be silently recorded on other engines.
    assert post(dict(strategy_id=momentum['id'], engine='baseline', pit_dataset_id=dataset_a)).status_code == 422
    assert post(dict(strategy_id=momentum['id'], engine='qlib', pit_dataset_id=dataset_a)).status_code == 422
    # The pit engine cannot run through the versioned (strategy_version_id) path.
    assert post(dict(strategy_version_id=str(uuid4()), engine='pit', pit_dataset_id=dataset_a)).status_code == 422
    # Valuation strategies are refused unless the pit engine is selected.
    refused = post(dict(strategy_id=valuation['id'], engine='baseline'))
    assert refused.status_code == 409 and refused.json()['error']['code'] == 'PIT_ENGINE_REQUIRED'
    # The pit engine requires an existing dataset in this workspace.
    missing = post(dict(strategy_id=momentum['id'], engine='pit'))
    assert missing.status_code == 409 and missing.json()['error']['code'] == 'PIT_DATASET_REQUIRED'
    unknown = post(dict(strategy_id=momentum['id'], engine='pit', pit_dataset_id=str(uuid4())))
    assert unknown.status_code == 409 and unknown.json()['error']['code'] == 'PIT_DATASET_MISSING'
    # Same idempotency key with a different dataset is a conflict, not a silent reuse.
    key = str(uuid4())
    first = post(dict(strategy_id=momentum['id'], engine='pit', pit_dataset_id=dataset_a), key)
    assert first.status_code == 202
    task = first.json()['data']['task_id']
    assert post(dict(strategy_id=momentum['id'], engine='pit', pit_dataset_id=dataset_a), key).json()['data']['task_id'] == task
    conflict = post(dict(strategy_id=momentum['id'], engine='pit', pit_dataset_id=dataset_b), key)
    assert conflict.status_code == 409 and conflict.json()['error']['code'] == 'IDEMPOTENCY_CONFLICT'
    # Valuation strategies run on the pit engine when a dataset is bound.
    valued = post(dict(strategy_id=valuation['id'], engine='pit', pit_dataset_id=dataset_b))
    assert valued.status_code == 202

@pytest.mark.parametrize('fixture_version',['fixture-v1','fixture-v2'])
def test_report_strategy_backtest_provenance(client,monkeypatch,tmp_path,fixture_version):
    import snapshots
    from test_snapshots import execute
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,other=sign_in(client)
    if fixture_version=='fixture-v2':
        execute(client,space)  # Existing short fixture must extend the same identity, not collide.
    sync=client.post('/api/v1/data-syncs',json=dict(workspace_id=space,source_id='fixture',fixture_version=fixture_version),headers={'Idempotency-Key':str(uuid4())})
    assert sync.status_code==202,sync.text
    sync_id=sync.json()['data']['task_id']
    worker.execute.run(sync_id,1)
    sync_detail=client.get('/api/v1/tasks/'+sync_id).json()['data']
    assert sync_detail['status']=='succeeded',sync_detail
    snapshot_id=sync_detail['result']['snapshot_id']
    snapshot=client.get('/api/v1/snapshots/'+snapshot_id).json()['data']
    evidence_response=client.get('/api/v1/research-evidence/'+snapshot_id)
    assert evidence_response.status_code==200,evidence_response.text
    assert len(evidence_response.json()['data']['items'])==(3 if fixture_version=='fixture-v1' else 48)
    model=client.post('/api/v1/model-configs',json=dict(name='Provenance')).json()['data']
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='0',concurrency=1,expected_version=0)).status_code==200
    body=dict(instrument_id=snapshot['instrument_id'],dataset_version_id=snapshot_id,
              model_config_version_id=model['id'],as_of=snapshot['manifest']['end_date'],workflow_version_id='offline-evidence-v1')
    token=client.post('/api/v1/analyses/precheck',json=body).json()['data']['precheck_token']
    report_id=client.post('/api/v1/analyses',json=dict(**body,precheck_token=token),
                          headers={'Idempotency-Key':str(uuid4())}).json()['data']['task_id']
    worker.execute.run(report_id,1)
    report=client.get('/api/v1/reports/'+report_id).json()['data']
    strategy_body=dict(name='From report',source_report_id=report_id)
    response=client.post('/api/v1/strategies',json=strategy_body)
    assert response.status_code==201,response.text
    strategy=response.json()['data']
    provenance=strategy['provenance']
    assert provenance['report_sha256']==report['sha256']
    assert provenance['dataset_version_id']==snapshot_id
    task=submit_backtest(client,strategy['id']).json()['data']['task_id']
    worker.execute.run(task,1)
    result=client.get('/api/v1/tasks/'+task).json()['data']['result']
    assert result['strategy']['provenance']==provenance
    assert result['input_evidence']['dataset_version_id']==snapshot_id
    assert result['input_evidence']['dataset_sha256']==provenance['dataset_sha256']
    assert result['metrics']['sessions']==(3 if fixture_version=='fixture-v1' else 48)
    assert all(o['instrument_id']==provenance['instrument_id'] for o in result['orders'])
    qlib=client.post('/api/v1/backtests',json=dict(strategy_id=strategy['id'],engine='qlib'),
                     headers={'Idempotency-Key':str(uuid4())})
    if fixture_version=='fixture-v1':
        assert qlib.status_code==409 and qlib.json()['error']['code']=='QLIB_EVIDENCE_COVERAGE_UNAVAILABLE'
    else:
        assert qlib.status_code==202,qlib.text
        qlib_id=qlib.json()['data']['task_id']
        worker.execute.run(qlib_id,1)
        qlib_detail=client.get('/api/v1/tasks/'+qlib_id).json()['data']
        assert qlib_detail['status']=='succeeded',qlib_detail
        qlib_result=qlib_detail['result']
        assert qlib_result['input_evidence']['dataset_sha256']==provenance['dataset_sha256']
        assert qlib_result['strategy']['provenance']==provenance
        assert qlib_result['replay_runs']==2
        assert all(o['instrument_id']==provenance['instrument_id'] for o in qlib_result['orders'])
    assert client.post('/api/v1/strategies',json=strategy_body).json()['data']['id']==strategy['id']
    assert client.post('/api/v1/strategies',json=dict(name='Missing',source_report_id=str(uuid4()))).status_code==409
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='admin' WHERE workspace_id=:space"),dict(space=other))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=other))
    assert client.post('/api/v1/strategies',json=strategy_body).status_code==409
