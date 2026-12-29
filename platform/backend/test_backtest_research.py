"""Research UI context keeps run settings and ownership across list/detail reads."""
from uuid import uuid4

from test_identity import client, sign_in, engine
import worker


def post(client, path, body):
    return client.post('/api/v1/' + path, json=body, headers={'Idempotency-Key': str(uuid4())})


def test_run_context_pins_version_and_preserves_owner_boundary(client):
    space, _ = sign_in(client)
    family = post(client, 'strategies', dict(name='Research context')).json()['data']
    v1 = client.get('/api/v1/strategies/' + family['id'] + '/versions').json()['data']['items'][0]
    v2 = post(client, 'strategies/' + family['id'] + '/versions', dict(
        parent_version_id=v1['id'], params=dict(window=3))).json()['data']
    submitted = post(client, 'backtests', dict(strategy_version_id=v2['id'], engine='baseline'))
    assert submitted.status_code == 202, submitted.text
    identifier = submitted.json()['data']['task_id']
    queued = client.get('/api/v1/backtests').json()['data']['items'][0]
    assert queued['strategy_id'] == family['id']
    assert queued['strategy_ordinal'] == 2
    assert queued['strategy_params'] == dict(window=3)
    assert queued['config'] == dict(engine='baseline', strategy_version_id=v2['id'])
    detail = client.get('/api/v1/backtests/' + identifier).json()['data']
    assert detail['config'] == queued['config']
    assert detail['strategy_name'] == v2['config']['name']
    # The context query itself must enforce owner/workspace boundaries.
    import backtests
    with engine.connect() as db:
        assert backtests.input_context(db, space, uuid4(), [identifier]) == {}
        assert backtests.input_context(db, uuid4(), uuid4(), [identifier]) == {}
    worker.execute.run(identifier, 1)
    complete = client.get('/api/v1/backtests/' + identifier)
    assert complete.status_code == 200, complete.text
    complete = complete.json()['data']
    assert complete['status'] == 'succeeded'
    assert complete['config'] == queued['config']
    assert complete['result']['strategy_version_id'] == v2['id']


def test_strategy_submission_exposes_server_pinned_version(client):
    sign_in(client)
    family = post(client, 'strategies', dict(name='Server pinned research')).json()['data']
    task = post(client, 'backtests', dict(strategy_id=family['id'], engine='baseline')).json()['data']['task_id']
    detail = client.get('/api/v1/backtests/' + task).json()['data']
    assert detail['strategy_ordinal'] == 1
    assert detail['config']['strategy_version_id'] == family['strategy_version_id']
    assert detail['config']['engine'] == 'baseline'
    assert detail['strategy_id'] == family['id']
