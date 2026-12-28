from uuid import uuid4

import pytest
from sqlalchemy import text

import analysis_prechecks as a
import research_budgets as b
import snapshots
from test_identity import client, sign_in, engine
from test_snapshots import online_snapshot


URL = '/api/v1/analysis-workflow-versions'
GRAPH = {
    'name': 'Review pipeline',
    'graph': [
        {'id': 'source', 'kind': 'evidence'},
        {'id': 'prompt', 'kind': 'prompt', 'dependencies': ['source'], 'prompt': 'Summarize the evidence'},
        {'id': 'model', 'kind': 'model', 'dependencies': ['prompt']},
        {'id': 'notes', 'kind': 'limitations', 'dependencies': ['model']},
    ],
}
INVALID_GRAPHS = [
    # Cycle between a prompt and its model node.
    [{'id': 'source', 'kind': 'evidence'},
     {'id': 'prompt', 'kind': 'prompt', 'dependencies': ['model'], 'prompt': 'x'},
     {'id': 'model', 'kind': 'model', 'dependencies': ['prompt']}],
    # Model node without a prompt dependency.
    [{'id': 'source', 'kind': 'evidence'}, {'id': 'model', 'kind': 'model', 'dependencies': ['source']}],
    # No model node at all.
    [{'id': 'source', 'kind': 'evidence'}, {'id': 'notes', 'kind': 'limitations', 'dependencies': ['source']}],
    # Unsupported node kind.
    [{'id': 'source', 'kind': 'evidence'}, {'id': 'tool', 'kind': 'web_search', 'dependencies': ['source']},
     {'id': 'model', 'kind': 'model', 'dependencies': ['source']}],
    # Evidence nodes cannot depend on other nodes.
    [{'id': 'source', 'kind': 'evidence'}, {'id': 'second', 'kind': 'evidence', 'dependencies': ['source']},
     {'id': 'prompt', 'kind': 'prompt', 'dependencies': ['second'], 'prompt': 'x'},
     {'id': 'model', 'kind': 'model', 'dependencies': ['prompt']}],
    # Prompt text on a non-prompt node.
    [{'id': 'source', 'kind': 'evidence', 'prompt': 'x'},
     {'id': 'prompt', 'kind': 'prompt', 'dependencies': ['source'], 'prompt': 'x'},
     {'id': 'model', 'kind': 'model', 'dependencies': ['prompt']}],
    # Dependency on an unknown node.
    [{'id': 'source', 'kind': 'evidence'},
     {'id': 'prompt', 'kind': 'prompt', 'dependencies': ['missing'], 'prompt': 'x'},
     {'id': 'model', 'kind': 'model', 'dependencies': ['prompt']}],
    # Duplicate identifiers.
    [{'id': 'source', 'kind': 'evidence'}, {'id': 'source', 'kind': 'limitations', 'dependencies': []},
     {'id': 'model', 'kind': 'model', 'dependencies': ['source']}],
]


def test_publish_rejects_invalid_graphs_and_keeps_versions_append_only(client):
    sign_in(client)
    created = client.post(URL, json=GRAPH)
    assert created.status_code == 201, created.text
    first = created.json()['data']
    assert first['version'] == 1
    assert [node['id'] for node in first['graph']] == ['source', 'prompt', 'model', 'notes']
    for graph in INVALID_GRAPHS:
        assert client.post(URL, json={'name': 'Invalid', 'graph': graph}).status_code == 422, graph
    # Published definitions are immutable: there is no update or delete route for a version.
    for method in ('PUT', 'PATCH', 'DELETE'):
        response = client.request(method, URL + '/' + first['id'], json=GRAPH)
        assert response.status_code in (404, 405), method
    assert client.post(URL, json={**GRAPH, 'name': 'Second'}).json()['data']['version'] == 2
    listed = {row['version']: row for row in client.get('/api/v1/analysis-workflows').json()['data']['items']
              if row.get('graph')}
    assert [node['id'] for node in listed[1]['graph']] == ['source', 'prompt', 'model', 'notes']
    assert listed[1]['graph'][1]['prompt'] == 'Summarize the evidence'


def test_custom_graph_runs_live_per_model_node_and_definition_stays_reproducible(client, monkeypatch, tmp_path):
    import worker
    from decimal import Decimal
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, _ = sign_in(client)
    task = online_snapshot(client, monkeypatch, space)
    snapshot_id = task['result']['snapshot_id']
    snapshot = client.get('/api/v1/snapshots/' + snapshot_id).json()['data']
    model = client.post('/api/v1/model-configs', json=dict(name='DeepSeek')).json()['data']
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='10', concurrency=1, expected_version=0)).status_code == 200
    workflow_id = client.post(URL, json=GRAPH).json()['data']['id']
    body = dict(instrument_id=snapshot['instrument_id'], dataset_version_id=snapshot_id,
                model_config_version_id=model['id'], as_of=snapshot['manifest']['end_date'],
                workflow_version_id=workflow_id)
    precheck = '/api/v1/analyses/precheck'

    for mode, code in (('offline_contract', 'ANALYSIS_MODE_RETIRED'), ('replay', 'ANALYSIS_REPLAY_MISSING')):
        refused = client.post(precheck, json={**body, 'mode': mode})
        assert refused.status_code == 422 and refused.json()['error']['code'] == code

    result = client.post(precheck, json=body)
    assert result.status_code == 200, result.text
    data = result.json()['data']
    assert data['inputs']['workflow']['graph'][1]['prompt'] == 'Summarize the evidence'
    assert data['external_calls_enabled'] and data['inputs']['mode'] == 'deepseek_live'

    two_nodes = {'name': 'Two model review', 'graph': [
        {'id': 'source', 'kind': 'evidence'},
        {'id': 'ask', 'kind': 'prompt', 'dependencies': ['source'], 'prompt': 'List observations'},
        {'id': 'first', 'kind': 'model', 'dependencies': ['ask']},
        {'id': 'check', 'kind': 'prompt', 'dependencies': ['first'], 'prompt': 'Check the observations'},
        {'id': 'second', 'kind': 'model', 'dependencies': ['check']}]}
    graph_body = {**body, 'workflow_version_id': client.post(URL, json=two_nodes).json()['data']['id']}
    single = Decimal(data['estimated_amount'])
    quote = client.post(precheck, json=graph_body).json()['data']
    assert Decimal(quote['estimated_amount']) == 2 * single
    submitted = client.post('/api/v1/analyses', json={**graph_body, 'precheck_token': quote['precheck_token']},
                            headers={'Idempotency-Key': str(uuid4())})
    assert submitted.status_code == 202, submitted.text
    run = submitted.json()['data']['task_id']
    worker.execute.run(run, 1)
    report = client.get('/api/v1/tasks/' + run).json()['data']
    assert report['status'] == 'succeeded', report
    assert report['result']['external_calls'] == 2 and report['result']['engine'] == 'model-workflow'
    with engine.connect() as db:
        settled = db.execute(text("SELECT settlement FROM live_model_calls WHERE workspace_id=:space"),
                             dict(space=space)).scalars().all()
    assert settled == ['usage', 'usage']

    # A newer version with a different prompt must not change the frozen definition of the earlier version.
    changed = {**GRAPH, 'name': 'Review pipeline v2',
               'graph': [{**GRAPH['graph'][0]}, {**GRAPH['graph'][1], 'prompt': 'Changed prompt'}, *GRAPH['graph'][2:]]}
    assert client.post(URL, json=changed).json()['data']['version'] == 3
    with engine.begin() as db:
        owner = db.scalar(text('SELECT user_id FROM memberships WHERE workspace_id=:space'), dict(space=space))
        reservation, inputs = a.consume(db, space, owner, data['precheck_token'], a.Input(**body), uuid4())
        b.finish(db, space, reservation)
    assert inputs['workflow']['graph'][1]['prompt'] == 'Summarize the evidence'
    assert inputs['workflow']['version'] == 1
