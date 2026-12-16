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

def test_snapshot_candidate_research_admission(client,monkeypatch,tmp_path):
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
    assert client.put('/api/v1/budgets',json=dict(monthly_limit='0',concurrency=1,expected_version=0)).status_code==200
    response=client.post('/api/v1/analyses/precheck',json=dict(instrument_id=candidate['instrument_id'],dataset_version_id=snapshot,model_config_version_id=model['id'],as_of=result['as_of']))
    assert response.status_code==200,response.text
    assert response.json()['data']['inputs']['dataset_sha256']==candidate['dataset_sha256']
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"),dict(space=other))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=other))
    assert submit_screen(client,dataset_version_id=snapshot).status_code==409
