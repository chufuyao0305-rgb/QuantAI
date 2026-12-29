from uuid import uuid4

from test_identity import client, sign_in
import worker


def test_overlapping_windows_and_signal_history(client, monkeypatch):
    monkeypatch.setenv('QUANTAI_ARTIFACT_EXTERNALIZE_BYTES', '1024')
    sign_in(client)
    dataset = client.post('/api/v1/datasets', json=dict(
        name='Overlap', kind='synthetic_multi', config=dict(securities=6, sessions=50, seed=17)
    )).json()['data']
    response = client.post('/api/v1/trainings', headers={'Idempotency-Key': str(uuid4())}, json=dict(
        dataset_id=dataset['id'], model_type='ridge',
        rolling=dict(window_size=30, step=3, num_windows=2)))
    assert response.status_code == 202, response.text
    task = response.json()['data']['task_id']
    worker.execute.run(task, 1)
    items = client.get('/api/v1/trainings?compact=true').json()['data']['items']
    row = next(item for item in items if item['task_id'] == task)
    assert row['status'] == 'succeeded', row.get('error_code')
    result = row['result']
    assert 'input_snapshot' not in result and 'artifacts' not in result
    assert result['lineage']['model_type'] == 'ridge'
    dates = set()
    count = 0
    for w in result['windows']:
        assert 'artifacts' not in w
        scores = client.get('/api/v1/predictions/' + w['prediction_id'] + '/scores').json()['data']
        assert scores['synthetic'] and scores['prediction_id'] == w['prediction_id']
        assert all(s['available_at'] and s['instrument'] for s in scores['items'])
        dates.update(s['date'] for s in scores['items'])
        count += w['oos_metrics']['days']
    assert result['combined_oos']['days'] == len(dates) < count
    assert client.get(f'/api/v1/predictions/{uuid4()}/scores').status_code == 404
