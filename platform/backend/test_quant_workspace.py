from uuid import uuid4

from test_identity import client, sign_in
import worker
from test_trainings import make_dataset


def test_overlapping_windows_and_signal_history(client, monkeypatch):
    monkeypatch.setenv('QUANTAI_ARTIFACT_EXTERNALIZE_BYTES', '1024')
    sign_in(client)
    dataset = make_dataset(client,'Overlap').json()['data']
    response = client.post('/api/v1/trainings', headers={'Idempotency-Key': str(uuid4())}, json=dict(
        dataset_id=dataset['id'], project='Alpha group', model_type='ridge',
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
        assert scores['synthetic'] is False and scores['prediction_id'] == w['prediction_id']
        assert all(s['available_at'] and s['instrument'] for s in scores['items'])
        dates.update(s['date'] for s in scores['items'])
        count += w['oos_metrics']['days']
    assert result['combined_oos']['days'] == len(dates) < count
    assert client.get(f'/api/v1/predictions/{uuid4()}/scores').status_code == 404

    assert result['lineage']['project'] == 'Alpha group'
    model = result['model_id']
    path = f'/api/v1/models/{model}/review'
    assert client.post(path, json=dict(version=0, stage='paper', reason='skip')).status_code == 409
    change = dict(version=0, stage='review', reason='independent review')
    assert client.post(path, json=change).json()['data']['version'] == 1
    assert client.post(path, json=change).status_code == 409
    registered = next(m for m in client.get('/api/v1/models').json()['data']['items'] if m['id']==model)
    assert registered['review']['events'][0]['reason'] == change['reason']
    assert registered['drift']['status'] == 'insufficient'
    assert client.post(path, json=dict(version=1, stage='retired', reason='done')).status_code == 200
    assert client.post(path, json=dict(version=2, stage='review', reason='retry')).status_code == 409
    report = client.post(f'/api/v1/trainings/{task}/diagnose', json={}).json()['data']
    assert 'synthetic' not in report['flags'] and report['note'] is None
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='50', concurrency=2, expected_version=0)).status_code == 200
    ai = client.post(f'/api/v1/trainings/{task}/diagnose', json={'mode':'live'})
    assert ai.status_code == 200 and ai.json()['data']['note'], ai.text
    response = client.post('/api/v1/datasets/'+dataset['id']+'/factor-eval',
                           json=dict(weights=dict(return_1=-1, return_5=2)))
    assert response.json()['data']['factors'][-1]['name'] == 'composite'


def test_factor_matrix_and_neutralization(tmp_path,monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path))
    import factor_eval as f
    import pytest
    from math import log
    import real_bars
    bars = real_bars.training_rows(40)
    options = f.FactorEvalRequest(weights={'return_1':-1, 'return_5':2})
    report = f.evaluate_bars(bars, options=options)
    matrix = report['correlations']
    assert matrix['return_1']['return_1']['mean'] == 1
    assert matrix['return_1']['composite'] == matrix['composite']['return_1']
    assert report['factors'][-1]['observations'] == 34
    with pytest.raises(ValueError):
        f.FactorEvalRequest(size=True, caps=[])
    with pytest.raises(ValueError, match='INSUFFICIENT_EXPOSURES'):
        f.evaluate_bars(bars, options=f.FactorEvalRequest(industry=True))
    groups = {i:i//4 for i in range(8)}
    size = {i:log(i+1) for i in groups}
    residuals = f._residuals({i:i*i for i in groups}, groups, size)
    assert len(residuals) == 8
    assert abs(sum(residuals[i]*size[i] for i in groups)) < 1e-10
    for group in (0, 1):
        assert abs(sum(v for i,v in residuals.items() if groups[i]==group)) < 1e-10


def test_drift_sign_change():
    from model_research import drift
    import real_bars
    from collections import defaultdict
    series = defaultdict(list)
    for bar in real_bars.training_rows(80):
        series[bar['instrument_id']].append(bar)
    daily = defaultdict(list)
    for prices in series.values():
        prices.sort(key=lambda b: b['date'])
        for prev, cur, nxt in zip(prices,prices[1:],prices[2:]):
            daily[cur['date']].append(dict(datetime=cur['date'], score=cur['close']/prev['close']-1,
                                          realized_return=nxt['close']/cur['close']-1))
    days = sorted(daily)
    assert drift([r for d in days[:9] for r in daily[d]])['status'] == 'insufficient'
    assert any(drift([r for d in days[i:i+10] for r in daily[d]])['status'] == 'review'
               for i in range(len(days)-9))


def test_control_study_replay(client):
    sign_in(client)
    ds = make_dataset(client,'Control').json()['data']
    config = dict(dataset_id=ds['id'], project='research', model_type='ridge',
                  rolling=dict(window_size=30, step=3, num_windows=2))
    key = str(uuid4())

    def submit(controls):
        return client.post('/api/v1/training-studies', headers={'Idempotency-Key': key},
                           json=dict(training=config, controls=controls))

    assert submit(['ridge']).status_code == 422
    first = submit(['mlp','lightgbm'])
    assert first.status_code == 202, first.text
    second = submit(['lightgbm','mlp'])
    assert second.status_code == 200
    assert [x['task_id'] for x in first.json()['data']['items']] == [
        x['task_id'] for x in second.json()['data']['items']]
    assert submit(['mlp']).status_code == 409
    assert len(client.get('/api/v1/trainings').json()['data']['items']) == 3
