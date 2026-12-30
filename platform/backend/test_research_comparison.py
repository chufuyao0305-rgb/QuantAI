from datetime import datetime
from uuid import uuid4

from sqlalchemy import text
from test_identity import client, sign_in, engine
import real_bars
import research_comparison as rc


def test_filter_excludes_late_synthetic_and_missing():
    cutoff = datetime.fromisoformat('2024-12-30T23:59:59+08:00')
    bar = dict(date='2024-12-30', close=11, available_at='2024-12-30T15:00:00+08:00')
    for patch in [dict(synthetic=True), dict(available_at=None), dict(close=float('nan')),
                  dict(available_at='2024-12-30T16:00:00Z'), dict(instrument='other')]:
        assert rc.eligible_prices([{**bar, **patch}], cutoff, 'a') == {}
    assert rc.eligible_prices([bar], cutoff, 'a') == {'2024-12-30': 11}


def test_alignment_keeps_exact_common_dates_and_marks_gaps():
    rows = [dict(prices={'a': 10, 'b': 50, 'c': 12, 'd': 9}),
            dict(prices={'a': 10, 'c': 11, 'd': 12}), dict(prices={'d': 1})]
    assert rc.align(rows, 2) == ['a', 'c', 'd']
    assert rows[0]['metrics']['change'] == -0.1
    assert rows[0]['metrics']['drawdown'] == -0.25
    assert not rows[2]['metrics']
    assert rc.summarize(rows) == dict(count=2, positive=1, median=0.05)
    rows = [dict(prices={'a': 2, 'b': 3}), dict(prices={'b': 2, 'c': 1})]
    assert not rc.align(rows, 1)
    assert not rc.summarize(rows)


def test_compare_and_follow_up(client, tmp_path, monkeypatch):
    space, other = sign_in(client)
    monkeypatch.setenv('QUANTAI_PIT_LAKE_ROOT', str(tmp_path / 'lake'))
    monkeypatch.setattr(rc.official_market_data, 'load_sw_history', lambda: [
        dict(code=code, start_date='2024-01-02', l1_name='group') for code in ('600519','000858')
    ] + [dict(code='600519', start_date='2025-01-01', l1_name='future')])
    with engine.begin() as db:
        real_bars.seed_lake(db, [space])
        ids = [str(v) for v in db.scalars(text("""SELECT id FROM instruments
          WHERE workspace_id=:space AND local_symbol IN ('600519','000858') ORDER BY local_symbol"""),
          dict(space=space))]
    assert len(ids) == 2
    url = '/api/v1/research-comparison'
    body = dict(instruments=ids, as_of='2024-12-27', periods=20)
    resp = client.post(url, json=body)
    assert resp.status_code == 200, resp.text
    data = resp.json()['data']
    assert data['dates'][-1] == body['as_of'] and len(data['dates']) == 21
    assert data['summary']['count'] == 2
    assert data['industries'][0]['industry'] == 'group' and len(data['industries']) == 1
    assert all(len(row['sha256']) == 64 for row in data['items'])
    review = client.post(url, json={**body, 'validation_periods':5, 'fingerprint':data['fingerprint']})
    assert review.json()['data']['validation']['status'] == 'incomplete'
    assert client.post(url, json={**body, 'validation_periods':5, 'fingerprint':'f'*64}).status_code == 409
    earlier = {**body, 'as_of':'2024-11-29'}
    initial = client.post(url, json=earlier).json()['data']
    validated = client.post(url, json={**earlier, 'validation_periods':5, 'fingerprint':initial['fingerprint']}).json()['data']
    outcome = validated.pop('validation')
    assert validated == initial
    assert outcome['status'] == 'ok' and outcome['start'] > earlier['as_of']
    assert outcome['end'] > outcome['start']
    assert sum(row['leader'] for row in outcome['items']) == 1
    for row in outcome['items']:
        assert row['after'] == row['last']/row['first'] - 1
    assert client.post(url, json={**body, 'instruments':ids[:1]*2}).status_code == 422
    assert client.post(url, json={**body, 'instruments':[ids[0],str(uuid4())]}).status_code == 404
    assert client.post(url, json={**body, 'as_of':'2999-01-01'}).status_code == 422
    plan = '/api/v1/research-tracking/' + ids[0]
    assert client.get(plan + '/review').status_code == 404
    assert client.put(plan, json={'note':'review'}).status_code == 200
    state = client.get(plan + '/review')
    assert state.status_code == 200, state.text
    assert state.json()['data']['baseline'] is None
    assert client.post('/api/v1/auth/workspace', json={'workspace_id':other}).status_code == 200
    assert client.post(url, json=body).status_code == 403
    assert client.get(plan + '/review').status_code == 403
