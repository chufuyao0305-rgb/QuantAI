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


def test_joint_research_freezes_peer_packet_and_replays(client, monkeypatch, tmp_path):
    import worker
    space, _ = sign_in(client)
    monkeypatch.setenv('QUANTAI_PIT_LAKE_ROOT', str(tmp_path / 'lake'))
    monkeypatch.setattr(worker.live_budget, 'CONTEXT_TOKENS', 4096)
    with engine.begin() as db:
        real_bars.seed_lake(db, [space])
    day = '2024-12-27'
    catalog = client.get('/api/v1/research-industries', params=dict(as_of=day, industry='白酒', basis='catalog'))
    assert catalog.status_code == 200, catalog.text
    members = catalog.json()['data']['members']
    ids = [m['instrument_id'] for m in members]
    assert len(ids) == 2
    config = client.post('/api/v1/model-configs', json=dict(name='Peer analysis')).json()['data']
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='10', concurrency=1, expected_version=0)).status_code == 200
    sample = dict(instruments=ids, periods=20)
    preview = client.post('/api/v1/research-comparison', json=dict(**sample, as_of=day)).json()['data']
    body = dict(instrument_id=ids[0], as_of=day, model_config_version_id=config['id'],
                comparison=dict(**sample, fingerprint=preview['fingerprint']))
    url = '/api/v1/analyses'
    def run(payload):
        pre = client.post(url + '/precheck', json=payload)
        assert pre.status_code == 200, pre.text
        token = pre.json()['data']['precheck_token']
        resp = client.post(url, json=dict(**payload, precheck_token=token), headers={'Idempotency-Key': str(uuid4())})
        assert resp.status_code == 202, resp.text
        task = resp.json()['data']['task_id']
        worker.execute.run(task, 1)
        detail = client.get('/api/v1/tasks/' + task).json()['data']
        assert detail['status'] == 'succeeded', detail
        return detail['result']
    stale = dict(body, comparison=dict(**sample, fingerprint='0'*64))
    assert client.post(url + '/precheck', json=stale).status_code == 422
    assert client.post(url + '/precheck', json=dict(body, instrument_id=str(uuid4()))).status_code == 422
    for mode in ['single_agent', 'multi_agent']:
        request = dict(body, execution_mode=mode)
        result = run(request)
        packet = result['inputs']['comparison_packet']
        assert packet['peer_comparison']['primary'] == '000858.SZ'
        assert len(packet['peer_comparison']['items']) == 2
        assert 'validation' not in packet and packet['bars'][-1]['date'] == day
        assert result['report_status'] == 'review_required'
        replay = run(dict(request, mode='replay'))
        assert replay['external_calls'] == 0
        assert replay['inputs']['comparison_packet'] == packet
        assert replay['engine_result'] == result['engine_result']
    assert client.get('/api/v1/research-archive').json()['data']['items'][0]['focus'] == 'comparison'


def test_local_reminder_scan_deduplicates_and_versions(client, monkeypatch, tmp_path):
    import research_signals
    space, other = sign_in(client)
    monkeypatch.setenv('QUANTAI_PIT_LAKE_ROOT', str(tmp_path / 'lake'))
    with engine.begin() as db:
        real_bars.seed_lake(db, [space])
        instrument = str(db.scalar(text('SELECT id FROM instruments WHERE workspace_id=:s LIMIT 1'), dict(s=space)))
    url = '/api/v1/research-tracking/' + instrument
    saved = client.put(url, json=dict(date='2024-11-01', note='draft')).json()['data']
    evidence = dict(baseline='2024-11-02', latest='2024-11-05', disclosure='2024-11-03')
    monkeypatch.setattr(rc, 'review', lambda *args: evidence)
    def scan():
        with engine.begin() as db:
            db.execute(text('UPDATE research_tracking SET next_scan=now() WHERE workspace_id=:s'), dict(s=space))
        for _ in range(100):
            if not research_signals.scan_one(engine):
                break
    inbox = '/api/v1/research-reminders'
    scan()
    items = client.get(inbox).json()['data']['items']
    assert len(items) == 1 and items[0]['disclosure'] == '2024-11-03'
    mark = inbox + '/' + instrument + '/read'
    key = items[0]['key']
    assert client.post(mark, params=dict(key=key)).status_code == 200
    scan()
    assert not client.get(inbox).json()['data']['items']
    evidence['latest'] = '2024-11-06'
    scan()
    assert client.post(mark, params=dict(key=key)).status_code == 409
    assert client.get(inbox).json()['data']['items'][0]['latest'] == '2024-11-06'
    assert client.put(url, json=dict(expected_version=saved['updated_at'], note='new')).status_code == 200
    assert client.post('/api/v1/auth/workspace', json=dict(workspace_id=other)).status_code == 200
    assert client.get(inbox).status_code == 403
