from uuid import uuid4

from sqlalchemy import text

import worker
from test_identity import client, sign_in, engine


def submit_screen(client, key=None, **rules):
    body = dict(min_momentum=0.0, min_volume=0)
    body.update(rules)
    return client.post('/api/v1/screens', json=body, headers={'Idempotency-Key': key or str(uuid4())})


def run_result(client, task):
    worker.execute.run(task, 1)
    return client.get('/api/v1/tasks/' + task).json()['data']['result']


def test_screen_run_result_and_subset(client):
    space, _ = sign_in(client)
    response = submit_screen(client)
    assert response.status_code == 202
    task = response.json()['data']['task_id']
    result = run_result(client, task)
    assert result['kind'] == 'rule_screen' and result['synthetic'] is True
    assert result['total'] == len(result['candidates'])
    assert 0 <= result['total'] <= 4
    assert result['external_calls'] == 0
    # A stricter momentum threshold can only narrow the candidate set.
    strict_task = submit_screen(client, min_momentum=0.5).json()['data']['task_id']
    strict = run_result(client, strict_task)
    assert strict['total'] <= result['total']
    # Idempotent resubmission reuses the same task; a different input conflicts.
    key = str(uuid4())
    first = submit_screen(client, key).json()['data']['task_id']
    assert submit_screen(client, key).json()['data']['task_id'] == first
    assert submit_screen(client, key, min_momentum=0.5).status_code == 409


def test_screen_permissions(client):
    space, _ = sign_in(client)
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"), dict(space=space))
    assert submit_screen(client).status_code == 202
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:space"), dict(space=space))
    assert submit_screen(client).status_code == 403

def test_synthetic_snapshot_candidates_cannot_enter_ai_research(client,monkeypatch,tmp_path):
    import snapshots
    from test_snapshots import execute
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,other=sign_in(client)
    snapshot=execute(client,space)['result']['snapshot_id']
    task=submit_screen(client,dataset_version_id=snapshot,min_momentum=-0.01).json()['data']['task_id']
    result=run_result(client,task)
    assert result['total']==1
    candidate=result['candidates'][0]
    assert candidate['dataset_version_id']==snapshot
    model=client.post('/api/v1/model-configs',json=dict(name='Candidate model')).json()['data']
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='10',concurrency=1,expected_version=0)).status_code==200
    response=client.post('/api/v1/analyses/precheck',json=dict(instrument_id=candidate['instrument_id'],dataset_version_id=snapshot,model_config_version_id=model['id'],as_of=result['as_of']))
    assert response.status_code==422 and response.json()['error']['code']=='ANALYSIS_DATA_SYNTHETIC',response.text
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"),dict(space=other))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=other))
    assert submit_screen(client,dataset_version_id=snapshot).status_code==409


def test_cross_section_rejects_invalid_weights_and_ranges_without_creating_task(client):
    sign_in(client)
    before = client.get('/api/v1/screens').json()['data']['items']
    bad_weights = client.post(
        '/api/v1/screens',
        json=dict(mode='cross_section', factor_weights={'pe_ttm': 0.0, 'pb_mrq': 0.0}),
        headers={'Idempotency-Key': str(uuid4())},
    )
    assert bad_weights.status_code == 422
    bad_range = client.post(
        '/api/v1/screens/preview',
        json=dict(mode='cross_section', pe_ttm_min=40, pe_ttm_max=0, factor_weights={'return_20': 1.0}),
    )
    assert bad_range.status_code == 422
    bad_preview_weights = client.post(
        '/api/v1/screens/preview',
        json=dict(mode='cross_section', factor_weights={'pe_ttm': 0.0, 'return_20': 0.0}),
    )
    assert bad_preview_weights.status_code == 422
    bad_submit_range = client.post(
        '/api/v1/screens',
        json=dict(mode='cross_section', pe_ttm_min=40, pe_ttm_max=0, factor_weights={'return_20': 1.0}),
        headers={'Idempotency-Key': str(uuid4())},
    )
    assert bad_submit_range.status_code == 422
    after = client.get('/api/v1/screens').json()['data']['items']
    assert len(after) == len(before)


def test_legacy_screen_fingerprint_omits_coverage_field(client):
    sign_in(client)
    key = str(uuid4())
    body = dict(mode='cross_section', factor_weights={'return_20': 1.0}, top_n=5)
    first = client.post('/api/v1/screens', json=body, headers={'Idempotency-Key': key})
    assert first.status_code == 202
    again = client.post('/api/v1/screens', json=body, headers={'Idempotency-Key': key})
    assert again.status_code == 200
    assert again.json()['data']['task_id'] == first.json()['data']['task_id']
