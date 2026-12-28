from hashlib import sha256
import os
from uuid import uuid4

import pytest
from sqlalchemy import text

import snapshots
import tasks
import worker
from test_identity import client, engine, sign_in


def submit(client, space, source="fixture", key=None):
    return client.post("/api/v1/data-syncs", json=dict(source_id=source, workspace_id=space),
                       headers={"Idempotency-Key": key or str(uuid4())})


def execute(client, space, source="fixture", key=None):
    response = submit(client, space, source, key)
    assert response.status_code == 202
    task = response.json()["data"]["task_id"]
    worker.execute.run(task, 1)
    return client.get("/api/v1/tasks/" + task).json()["data"]


def online_snapshot(client, monkeypatch, space, sessions=3, code='600519.SH'):
    """Publish a zhitu-sourced snapshot through the real sync path, replaying recorded real bars as the vendor response."""
    from datetime import date
    import real_bars
    import zhitu_online
    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE', str(space))
    monkeypatch.setenv('ZHITU_API_TOKEN', 'offline-test-token')
    instrument, _, _ = snapshots.zhitu_identity(code)
    recorded = real_bars.load()['instruments'][instrument]
    history = recorded['bars']
    chosen = history[-sessions:]
    previous = {bar['date']: history[i - 1]['close'] if i else bar['open'] for i, bar in enumerate(history)}

    def factor(day):
        return next(f['factor'] for f in recorded['factors']['hfq'] if f['date'] <= day)

    def fetch(basis, start, stop, token, provider_code=None):
        assert provider_code == code
        records = []
        for bar in chosen:
            scale = factor(bar['date']) if basis == 'br' else 1
            records.append(dict(t=bar['date'], sf=0, o=bar['open'] * scale, h=bar['high'] * scale, l=bar['low'] * scale,
                                c=bar['close'] * scale, pc=previous[bar['date']] * scale, v=bar['volume_shares'],
                                a=bar['amount_cny']))
        return records, snapshots.digest(snapshots.encode(records))
    original = zhitu_online.prepare
    monkeypatch.setattr(zhitu_online, 'prepare', lambda start, stop, reserve, existing=None, provider_code=None:
                        original(start, stop, reserve, fetch, existing, provider_code=provider_code))
    response = client.post('/api/v1/data-syncs/online', json=dict(
        provider_code=code, start_date=chosen[0]['date'], end_date=chosen[-1]['date']),
        headers={'Idempotency-Key': str(uuid4())})
    assert response.status_code == 202, response.text
    task = response.json()['data']['task_id']
    worker.execute.run(task, 1)
    return client.get('/api/v1/tasks/' + task).json()['data']


def test_snapshot_reuse_and_integrity(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    space, _ = sign_in(client)
    key = str(uuid4())
    task = execute(client, space, key=key)
    assert task["status"] == "succeeded"
    assert submit(client, space, key=key).json()["data"]["task_id"] == task["task_id"]
    assert execute(client, space)["result"] == task["result"]
    url = "/api/v1/snapshots/" + task["result"]["snapshot_id"]
    item = client.get(url).json()["data"]
    assert item["current"] and item["manifest"]["rows"] == 3
    download = f'/api/v1/artifacts/{item["artifact_id"]}/download'
    assert sha256(client.get(download).content).hexdigest() == item["manifest"]["sha256"]
    folder = snapshots.files(space, item["artifact_id"])
    bars = f'/api/v1/instruments/{item["instrument_id"]}/bars'
    for name in ("bars.parquet", "manifest.json"):
        path = folder / name
        original = path.read_bytes()
        path.write_bytes(original + b"x")
        assert client.get(url).status_code == 409
        assert client.get(download).status_code == 409
        assert client.get(bars).status_code == 409
        assert not client.get("/api/v1/snapshots").json()["data"]["items"][0]["current"]
        path.unlink()
        assert client.get(bars).status_code == 409
        assert client.get(download).status_code == 409
        path.write_bytes(original)
    sign_in(client)
    assert client.get(url).status_code == client.get(download).status_code == 404
    assert client.get(bars).status_code == 404


def test_failed_publish_preserves_head(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    space, _ = sign_in(client)
    first = execute(client, space)["result"]
    original = snapshots.fixture
    def changed():
        import pyarrow as pa
        import pyarrow.parquet as pq
        table = pq.read_table(pa.BufferReader(original()))
        rows = table.to_pylist()
        rows[-1]["raw_close"] = 11
        output = pa.BufferOutputStream()
        pq.write_table(pa.Table.from_pylist(rows), output)
        return output.getvalue().to_pybytes()
    monkeypatch.setattr(snapshots, "fixture", changed)
    second = execute(client, space)["result"]
    assert second["version"] != first["version"]
    monkeypatch.setattr(snapshots, "prepare", lambda _: (b"broken", b"{}"))
    assert execute(client, space)["status"] == "failed"
    items = client.get("/api/v1/snapshots").json()["data"]["items"]
    assert len(items) == 2
    assert [r["id"] for r in items if r["current"]] == [second["snapshot_id"]]
    url = f'/api/v1/instruments/{items[0]["instrument_id"]}/bars'
    assert client.get(url).json()["data"]["items"][-1]["close"] == "11"
    assert client.get(url, params={"snapshot_id": first["snapshot_id"]}).json()["data"]["items"][-1]["close"] == "10"
    assert client.get("/api/v1/snapshots/" + first["snapshot_id"]).status_code == 200


def test_units_and_cancel(client):
    with pytest.raises(snapshots.InvalidSample, match="UNKNOWN_VOLUME_UNIT"):
        snapshots.validate(snapshots.fixture(), "SYNTH_01", None, 3)
    space, _ = sign_in(client)
    task = submit(client, space).json()["data"]["task_id"]
    with engine.begin() as db:
        token = tasks.claim(db, task, 1, "test")
    assert client.post(f"/api/v1/tasks/{task}/cancel", json={"reason":"user_request"}).status_code == 202
    with engine.begin() as db:
        assert not tasks.finish(db, task, 1, token, publish=lambda: pytest.fail("late publish"))
        assert not db.scalar(text("SELECT count(*) FROM artifacts WHERE task_id=:id"), dict(id=task))


@pytest.mark.skipif(not snapshots.SOURCE.exists(), reason="local personal sample unavailable")
def test_personal_sample(client, monkeypatch, tmp_path):
    space, _ = sign_in(client)
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    assert submit(client, space, "zhitu").status_code == 404
    monkeypatch.setenv("QUANTAI_ZHITU_WORKSPACE", space)
    result = execute(client, space, "zhitu")["result"]
    item = client.get("/api/v1/snapshots/" + result["snapshot_id"]).json()["data"]
    manifest = item["manifest"]
    instrument = "/api/v1/instruments/" + item["instrument_id"]
    calendar = "/api/v1/calendars/" + item["calendar_version_id"]
    assert client.get(instrument).json()["data"]["mappings"][0]["provider_symbol"] == "000001.SZ"
    observed = client.get(calendar+"?as_of=2025-06-09T02:00:00Z").json()["data"]
    assert len(observed["sessions"]) == 8 and observed["instant"]["kind"] == "observed"
    assert observed["instant"]["in_session"] is None
    assert manifest["rows"] == 8 and manifest["unit_evidence"] == "sample_inferred"
    assert manifest["backtest_allowed"] is False
    raw, br = [client.get(instrument+"/bars", params=dict(price_basis=b)).json()["data"] for b in ("raw","br")]
    assert len(raw["items"]) == len(br["items"]) == 8
    assert raw["source_sha256"] != br["source_sha256"]
    assert raw["available_at"] is None and not br["backtest_allowed"]
    assert any(a["close"] != b["close"] for a,b in zip(raw["items"], br["items"]))
    for a,b in zip(raw["items"], br["items"]):
        for field in ("trade_date", "volume_shares", "turnover_amount"):
            assert a[field] == b[field]
    monkeypatch.delenv("QUANTAI_ZHITU_WORKSPACE")
    assert client.get(instrument+"/bars").status_code == 404
    assert client.get(instrument).status_code == client.get(calendar).status_code == 404
    assert client.get("/api/v1/snapshots/" + result["snapshot_id"]).status_code == 404


def test_bar_filters(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    space, other = sign_in(client)
    result = execute(client, space)["result"]
    item = client.get("/api/v1/snapshots/"+result["snapshot_id"]).json()["data"]
    url = f'/api/v1/instruments/{item["instrument_id"]}/bars'
    data = client.get(url+"?start=2024-01-03&end=2024-01-03").json()["data"]
    assert data["version"] == item["version"] and len(data["items"]) == 1
    assert data["items"][0]["volume_shares"] == "100"
    assert client.get(url+"?start=2024-01-05").json()["data"]["items"] == []
    for invalid in ("price_basis=qfq", "frequency=1m", "start=2024-02-01&end=2024-01-02",
                    "adjustment_version_id="+str(uuid4())):
        assert client.get(url+"?"+invalid).status_code == 422
    assert client.get(url+"?snapshot_id="+str(uuid4())).status_code == 404
    client.post("/api/v1/auth/workspace", json={"workspace_id": other})
    assert client.get(url).status_code == 403

@pytest.mark.parametrize('field,value,code', [
    ('raw_close', True, 'INVALID_BARS'),
    ('raw_close', '十', 'INVALID_BARS'),
    ('amount_cny', float('nan'), 'INVALID_VOLUME'),
    ('source_volume', True, 'INVALID_VOLUME'),
    ('date', None, 'INVALID_BAR_SCHEMA'),
])
def test_quality_rejection_preserves_snapshot(client, monkeypatch, tmp_path, field, value, code):
    import pyarrow as pa
    import pyarrow.parquet as pq
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, _ = sign_in(client)
    first = execute(client, space)['result']
    rows = pq.read_table(pa.BufferReader(snapshots.fixture())).to_pylist()
    for row in rows:
        row[field] = value
    output = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows), output)
    monkeypatch.setattr(snapshots, 'fixture', lambda: output.getvalue().to_pybytes())
    failed = execute(client, space)
    assert failed['status'] == 'failed'
    assert code in str(failed)
    reports = client.get('/api/v1/data-quality').json()['data']['items']
    assert reports[0]['code'] == code and reports[0]['snapshot_id'] is None
    detail_url = '/api/v1/data-quality/' + reports[0]['task_id'] + '/' + str(reports[0]['attempt'])
    detail = client.get(detail_url).json()['data']
    assert client.get(detail_url + '/download').json() == detail
    assert detail['diagnostic'] == reports[0]['diagnostic']
    assert detail['code'] == code
    assert reports[0]['rule_version'] == 'local-bars-v3'
    assert reports[0]['diagnostic']['row'] == 1
    assert field in reports[0]['diagnostic']['fields']
    assert set(reports[0]['diagnostic']) == {'row', 'fields'}
    assert reports[1]['diagnostic'] is None
    assert reports[1]['outcome'] == 'succeeded'
    assert reports[1]['snapshot_id'] == first['snapshot_id']
    current = client.get('/api/v1/snapshots').json()['data']['items']
    assert len(current) == 1 and current[0]['current']
    assert current[0]['version'] == first['version']


def test_quality_scope_and_authorization(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, viewer = sign_in(client)
    execute(client, space)
    assert len(client.get('/api/v1/data-quality').json()['data']['items']) == 1
    assert client.post('/api/v1/auth/workspace', json=dict(workspace_id=viewer)).status_code == 200
    assert client.get('/api/v1/data-quality').status_code == 403
    sign_in(client)
    assert client.get('/api/v1/data-quality').json()['data']['items'] == []


@pytest.mark.parametrize('empty', [True, False])
def test_quality_empty_and_missing_fields(empty):
    import pyarrow as pa
    import pyarrow.parquet as pq
    table = pq.read_table(pa.BufferReader(snapshots.fixture()))
    table = table.slice(0, 0) if empty else table.drop(['raw_close'])
    out = pa.BufferOutputStream()
    pq.write_table(table, out)
    with pytest.raises(snapshots.InvalidSample, match='EMPTY_BARS' if empty else 'MISSING_BAR_FIELDS') as caught:
        snapshots.validate(out.getvalue().to_pybytes(), 'SYNTH_01', 1, 3)

    assert caught.value.diagnostic == dict(row=None, fields=[] if empty else ['raw_close'])


def test_quality_second_row_location():
    import pyarrow as pa
    import pyarrow.parquet as pq
    rows = pq.read_table(pa.BufferReader(snapshots.fixture())).to_pylist()
    rows[1]['raw_close'] = -1
    out = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows), out)
    with pytest.raises(snapshots.InvalidSample) as caught:
        snapshots.validate(out.getvalue().to_pybytes(), 'SYNTH_01', 1, 3)
    assert caught.value.diagnostic['row'] == 2
    assert 'raw_close' in caught.value.diagnostic['fields']
    assert '-1' not in str(caught.value.diagnostic)


def test_quality_legacy_version_is_unknown(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, _ = sign_in(client)
    task = execute(client, space)
    with engine.begin() as db:
        db.execute(text('UPDATE sync_quality SET rule_version=NULL WHERE task_id=:id'), dict(id=task['task_id']))
    report = client.get('/api/v1/data-quality').json()['data']['items'][0]
    assert report['rule_version'] is None and report['diagnostic'] is None


def test_quality_pagination_and_filters(client, monkeypatch, tmp_path):
    from urllib.parse import urlencode
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, _ = sign_in(client)
    expected = {execute(client, space)['task_id'] for _ in range(3)}
    # Equal timestamps must still produce deterministic, disjoint pages.
    with engine.begin() as db:
        db.execute(text("UPDATE sync_quality SET created_at='2024-01-01T00:00:00Z' WHERE task_id IN (SELECT id FROM tasks WHERE workspace_id=:space)"), dict(space=space))
    first = client.get('/api/v1/data-quality?limit=1').json()['data']
    assert len(first['items']) == 1 and first['next_cursor']
    inserted = execute(client, space)['task_id']
    seen = {first['items'][0]['task_id']}
    cursor = first['next_cursor']
    while cursor:
        page = client.get('/api/v1/data-quality?' + urlencode(dict(limit=1, cursor=cursor))).json()['data']
        ids = {r['task_id'] for r in page['items']}
        assert not seen.intersection(ids)
        seen.update(ids)
        cursor = page['next_cursor']
    assert seen == expected and inserted not in seen
    assert client.get('/api/v1/data-quality?outcome=failed').json()['data']['items'] == []
    assert len(client.get('/api/v1/data-quality?source=fixture&outcome=succeeded').json()['data']['items']) == 4
    assert client.get('/api/v1/data-quality?source=zhitu').json()['data']['items'] == []
    sign_in(client)
    assert client.get('/api/v1/data-quality?' + urlencode(dict(cursor=first['next_cursor']))).json()['data']['items'] == []


def test_quality_invalid_queries(client):
    sign_in(client)
    queries = ['limit=0', 'limit=51', 'outcome=unknown', 'source=unknown',
    'cursor=bad', 'cursor=2024-01-01%7C00000000-0000-0000-0000-000000000000%7C1',
    'cursor=2024-01-01T00:00:00Z%7C00000000-0000-0000-0000-000000000000%7C-1']
    for query in queries:
        assert client.get('/api/v1/data-quality?' + query).status_code == 422


def test_quality_report_detail_export_and_access(client, monkeypatch, tmp_path):
    import api_core
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, viewer = sign_in(client)
    task = execute(client, space)
    url = '/api/v1/data-quality/' + task['task_id'] + '/1'
    detail = client.get(url).json()['data']
    exported = client.get(url + '/download')
    assert exported.status_code == 200 and exported.json() == detail
    assert detail['schema_version'] == 1 and detail['coverage'] == 'first_failure_only'
    assert detail['snapshot_id'] == task['result']['snapshot_id']
    assert exported.headers['cache-control'] == 'no-store'
    assert exported.headers['content-disposition'].endswith('-1.json"')
    assert exported.headers['x-content-type-options'] == 'nosniff'
    assert set(detail) == {'schema_version','coverage','task_id','attempt','source_id','outcome','code','rule_version','diagnostic','snapshot_id','created_at'}
    with engine.begin() as db:
        assert db.scalar(text("SELECT count(*) FROM audit_events WHERE action='quality_report_download' AND workspace_id=:space"), dict(space=space)) == 1
    assert client.get(url.rsplit('/',1)[0] + '/99').status_code == 404
    client.post('/api/v1/auth/workspace', json=dict(workspace_id=viewer))
    assert client.get(url).status_code == client.get(url+'/download').status_code == 403
    client.post('/api/v1/auth/workspace', json=dict(workspace_id=space))
    with engine.begin() as db:
        db.execute(text("UPDATE tasks SET source_id='zhitu' WHERE id=:id"), dict(id=task['task_id']))
    monkeypatch.setattr(api_core, 'sample_access', lambda _: False)
    assert client.get(url).status_code == client.get(url+'/download').status_code == 404
    sign_in(client)
    assert client.get(url).status_code == client.get(url+'/download').status_code == 404
    client.post('/api/v1/auth/logout')
    assert client.get(url).status_code == client.get(url+'/download').status_code == 401


def test_source_configuration(client):
    space, other = sign_in(client)
    url='/api/v1/data-sources/fixture'
    items=client.get('/api/v1/data-sources').json()['data']['items']
    assert items[0]['version']==0 and items[0]['enabled']
    assert client.put(url,json=dict(enabled=False,expected_version=0)).status_code==200
    assert submit(client,space).status_code==409
    assert client.put(url,json=dict(enabled=True,expected_version=0)).status_code==409
    assert client.put(url,json=dict(enabled=True,expected_version=1)).status_code==200
    assert submit(client,space).status_code==202
    assert client.put('/api/v1/data-sources/zhitu',json=dict(enabled=True,expected_version=0)).status_code==404
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=other))
    assert client.get('/api/v1/data-sources').status_code==403
    assert client.put(url,json=dict(enabled=False,expected_version=2)).status_code==403
    sign_in(client)
    assert client.get('/api/v1/data-sources').json()['data']['items'][0]['version']==0


def test_manual_online_sync_contract(client,monkeypatch,tmp_path):
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    import zhitu_online
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,_=sign_in(client)
    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE',space)
    monkeypatch.setenv('ZHITU_API_TOKEN','offline-test-token')
    end=datetime.now(ZoneInfo('Asia/Shanghai')).date()-timedelta(days=1)
    calls=[]
    def fetch(basis,start,end,token):
        calls.append(basis)
        records = [dict(t=(end-timedelta(days=i)).isoformat(),sf=0,o=10,h=11,l=9,c=10,pc=10,v=100,a=1000)
                   for i in range(3)]
        return records, snapshots.digest(snapshots.encode(records))
    original=zhitu_online.prepare
    def fake_prepare(start,end,reserve,existing=None):
        return original(start,end,reserve,fetch,existing)
    monkeypatch.setattr(zhitu_online,'prepare',fake_prepare)
    key=str(uuid4())
    response=client.post('/api/v1/data-syncs/online',json=dict(end_date=end.isoformat()),headers={'Idempotency-Key':key})
    assert response.status_code==202
    task=response.json()['data']['task_id']
    assert submit(client,space,'zhitu',key).status_code==409
    assert client.post('/api/v1/data-syncs/online',json=dict(end_date=end.isoformat()),headers={'Idempotency-Key':key}).json()['data']['task_id']==task
    assert client.post('/api/v1/data-syncs/online',json=dict(end_date=(end-timedelta(days=1)).isoformat()),headers={'Idempotency-Key':key}).status_code==409
    worker.execute.run(task,1)
    assert calls==['n','br']
    assert client.get('/api/v1/tasks/'+task).json()['data']['status']=='succeeded'
    with engine.connect() as db:
        assert db.scalar(text('SELECT requests_used FROM online_syncs WHERE task_id=:id'),dict(id=task))==2
    worker.execute.run(task,1)
    assert len(calls)==2
    first = client.get('/api/v1/snapshots').json()['data']['items'][0]
    assert first['source_id'] == 'zhitu'
    second = client.post('/api/v1/data-syncs/online', json=dict(end_date=(end-timedelta(days=1)).isoformat()),
                         headers={'Idempotency-Key': str(uuid4())})
    assert second.status_code == 202
    worker.execute.run(second.json()['data']['task_id'], 1)
    newest, previous = client.get('/api/v1/snapshots').json()['data']['items']
    assert newest['current'] and previous['id'] == first['id'] and not previous['current']
    assert newest['alias_id'] == first['alias_id'] and newest['instrument_id'] == first['instrument_id']
    assert newest['calendar_version_id'] != first['calendar_version_id']
    assert newest['manifest']['rows'] == 4
    assert newest['manifest']['provenance']['capture']['merged'] is True
    assert newest['manifest']['provenance']['capture']['base_sha256'] == first['manifest']['sha256']
    url = f"/api/v1/instruments/{first['instrument_id']}/bars"
    assert client.get(url, params={'snapshot_id': first['id']}).json()['data']['items'][-1]['trade_date'] == end.isoformat()
    assert client.get(url).json()['data']['snapshot_id'] == newest['id']


def test_online_merge_failure_preserves_head(client, monkeypatch, tmp_path):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    import zhitu_online
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, _ = sign_in(client)
    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE', space)
    monkeypatch.setenv('ZHITU_API_TOKEN', 'offline-test-token')
    end = datetime.now(ZoneInfo('Asia/Shanghai')).date() - timedelta(days=1)
    state = {'corrupt': False}

    def fetch(basis, start, end, token):
        rows = [dict(t=(end - timedelta(days=i)).isoformat(), sf=0, o=10, h=11, l=9, c=10, pc=10, v=100, a=1000)
                for i in range(3)]
        if state['corrupt'] and basis == 'br':
            rows[0]['v'] = 99
        return rows, snapshots.digest(snapshots.encode(rows))

    original = zhitu_online.prepare
    def fake_prepare(start, end, reserve, existing=None):
        return original(start, end, reserve, fetch, existing)
    monkeypatch.setattr(zhitu_online, 'prepare', fake_prepare)

    first = client.post('/api/v1/data-syncs/online', json=dict(end_date=end.isoformat()),
                        headers={'Idempotency-Key': str(uuid4())})
    worker.execute.run(first.json()['data']['task_id'], 1)
    head_before = client.get('/api/v1/snapshots').json()['data']['items'][0]
    assert head_before['manifest']['rows'] == 3

    state['corrupt'] = True
    second = client.post('/api/v1/data-syncs/online', json=dict(end_date=(end - timedelta(days=1)).isoformat()),
                         headers={'Idempotency-Key': str(uuid4())})
    worker.execute.run(second.json()['data']['task_id'], 1)
    task = client.get('/api/v1/tasks/' + second.json()['data']['task_id']).json()['data']
    assert task['status'] == 'failed' and 'ONLINE' in (task['error_code'] or '')
    head_after = client.get('/api/v1/snapshots').json()['data']['items'][0]
    assert head_after['id'] == head_before['id']
    assert head_after['version'] == head_before['version']


def test_online_sync_start_date_validation(client, monkeypatch):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    space, _ = sign_in(client)
    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE', space)
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    end = today - timedelta(days=1)

    def post(**body):
        return client.post('/api/v1/data-syncs/online', json=body,
                           headers={'Idempotency-Key': str(uuid4())})

    assert post(end_date=end.isoformat(),
                start_date=(end - timedelta(days=5)).isoformat()).status_code == 202
    assert post(end_date=end.isoformat(),
                start_date=(end + timedelta(days=1)).isoformat()).status_code == 422
    assert post(end_date=end.isoformat(),
                start_date=(end - timedelta(days=20)).isoformat()).status_code == 422
    assert post(end_date=(today + timedelta(days=1)).isoformat()).status_code == 422
    assert post(provider_code='600519.SZ', start_date='2025-01-01', end_date='2025-12-31').status_code == 422
    assert post(provider_code='600519.SH', end_date='2025-12-31').status_code == 422
    assert post(provider_code='600519.SH', start_date='2024-12-30', end_date='2025-12-31').status_code == 422


def test_online_alignment_and_no_network(monkeypatch):
    from datetime import date
    import zhitu_online
    monkeypatch.setenv('ZHITU_API_TOKEN','offline-token')
    calls=[]
    def fetch(basis,*args):
        calls.append(basis)
        return [dict(t='2026-12-11',sf=0,o=10,h=11,l=9,c=10,pc=10,v=100 if basis=='n' else 99,a=1000)],'hash'
    with pytest.raises(snapshots.InvalidSample,match='ONLINE_ALIGNMENT_FAILED'):
        zhitu_online.prepare(date(2026,12,1),date(2026,12,11),lambda:None,fetch)
    assert calls==['n','br']


@pytest.mark.skipif(os.environ.get('QUANTAI_ZHITU_YEAR_CHECK') != '1',
                    reason='Explicit live yearly sync only')
def test_live_zhitu_yearly_history(client, monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'experiments' / 'm0'))
    from zhitu_probe import load_token

    monkeypatch.setenv('ZHITU_API_TOKEN', load_token())
    monkeypatch.setenv('QUANTAI_ONLINE_CAPTURE_ROOT', str(tmp_path / 'captures'))
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path / 'artifacts')
    space, _ = sign_in(client)
    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE', space)
    url = '/api/v1/data-syncs/online'
    codes = ('000001.SZ', '600519.SH')
    period = dict(start_date='2025-01-01', end_date='2025-12-31')
    for code in codes:
        headers = {'Idempotency-Key': str(uuid4())}
        payload = dict(**period, provider_code=code)
        response = client.post(url, json=payload, headers=headers)
        assert response.status_code == 202
        task = response.json()['data']['task_id']
        assert client.post(url, json=payload, headers=headers).json()['data']['task_id'] == task
        other_code = codes[1] if code == codes[0] else codes[0]
        assert client.post(url, json=dict(**period, provider_code=other_code), headers=headers).status_code == 409
        worker.execute.run(task, 1)
        state = client.get('/api/v1/tasks/' + task).json()['data']
        assert state['status'] == 'succeeded', state.get('error_code') or state.get('error')
        with engine.connect() as db:
            assert db.scalar(text('SELECT requests_used FROM online_syncs WHERE task_id=:id'), dict(id=task)) == 2

    items = client.get('/api/v1/snapshots').json()['data']['items']
    assert {item['manifest']['provenance']['capture']['provider_code'] for item in items if item['current']} == set(codes)
    for item in items:
        manifest = item['manifest']
        code = manifest['provenance']['capture']['provider_code']
        instrument, _, _ = snapshots.zhitu_identity(code)
        assert manifest['instrument'] == instrument
        path = '/api/v1/instruments/' + item['instrument_id'] + '/bars'
        for basis in ('raw', 'br'):
            response = client.get(path, params=dict(price_basis=basis))
            assert response.status_code == 200
            bars = response.json()['data']['items']
            dates = [bar['trade_date'] for bar in bars]
            assert len(dates) == 243
            assert dates == sorted(set(dates))
            assert (dates[0], dates[-1]) == ('2025-01-02', '2025-12-31')
        print(f'{code}: {manifest["rows"]} daily bars from {manifest["start_date"]} to {manifest["end_date"]} (raw, br)')


@pytest.mark.skipif(os.environ.get('QUANTAI_ONLINE_PROBE')!='1',reason='Explicit live probe only')
def test_live_online_probe(client,monkeypatch,tmp_path):
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    from pathlib import Path
    # Credentials remain in process memory; never enter assertion output.
    if not os.environ.get('ZHITU_API_TOKEN'):
        for line in (Path(__file__).resolve().parents[1]/'.env.local').read_text(encoding='utf-8-sig').splitlines():
            key,sep,value=line.partition('=')
            if sep and key.strip()=='ZHITU_API_TOKEN': monkeypatch.setenv('ZHITU_API_TOKEN',value.strip().strip(chr(34)+chr(39)))
    monkeypatch.setattr(snapshots,'ROOT',tmp_path)
    space,_=sign_in(client); monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE',space)
    end=datetime.now(ZoneInfo('Asia/Shanghai')).date()-timedelta(days=1)
    result=client.post('/api/v1/data-syncs/online',json=dict(end_date=end.isoformat()),headers={'Idempotency-Key':str(uuid4())})
    assert result.status_code==202
    task=result.json()['data']['task_id']; worker.execute.run(task,1)
    state=client.get('/api/v1/tasks/'+task).json()['data']
    assert state['status']=='succeeded', state.get('error_code','LIVE_PROBE_FAILED')
    with engine.connect() as db:
        assert db.scalar(text('SELECT requests_used FROM online_syncs WHERE task_id=:id'),dict(id=task))==2
    item=client.get('/api/v1/snapshots').json()['data']['items'][0]
    bars=client.get('/api/v1/instruments/'+item['instrument_id']+'/bars')
    assert bars.status_code==200 and 1<=len(bars.json()['data']['items'])<=8
    if os.environ.get('QUANTAI_DEEPSEEK_PROBE') == '1':
        history = bars.json()['data']
        result = client.post('/api/v1/deepseek-evidence', json=dict(
            instrument_id=item['instrument_id'], snapshot_id=history['snapshot_id'], price_basis='raw',
            start=history['items'][0]['trade_date'], end=history['items'][-1]['trade_date']))
        assert result.status_code == 200, result.json().get('error')
        report = result.json()['data']
        assert report['evidence']['snapshot_id'] == history['snapshot_id']
        assert report['analysis'] and report['usage']['total_tokens'] > 0


def test_online_provider_ignores_limit_trim_to_eight(monkeypatch):
    from datetime import date,timedelta
    import json
    import zhitu_online
    monkeypatch.setenv('ZHITU_API_TOKEN','offline-token')
    days=[date(2026,11,30)+timedelta(days=n) for n in range(10)]
    def fetch(*args):
        return [dict(t=d.isoformat(),sf=0,o=10,h=11,l=9,c=10,pc=10,v=100,a=1000) for d in days],'hash'
    _,manifest=zhitu_online.prepare(date(2026,11,30),date(2026,12,13),lambda:None,fetch)
    result=json.loads(manifest)
    assert result['rows']==8 and result['start_date']==days[2].isoformat()
    assert result['backtest_allowed'] is False


def test_online_malformed_response_stable_error(monkeypatch):
    from datetime import date
    import zhitu_online
    monkeypatch.setenv('ZHITU_API_TOKEN','offline-token')
    with pytest.raises(snapshots.InvalidSample,match='ONLINE_RESPONSE_REJECTED'):
        zhitu_online.prepare(date(2026,12,1),date(2026,12,11),lambda:None,lambda *args:([dict(t=None)],'hash'))


def test_online_escaped_credential_echo_rejected(monkeypatch,tmp_path):
    from datetime import date
    from io import BytesIO
    from types import SimpleNamespace
    import zhitu_online
    monkeypatch.setenv('QUANTAI_ONLINE_CAPTURE_ROOT',str(tmp_path))
    raw=b'[{"message":"\\u0061bc-def"}]'
    monkeypatch.setattr(zhitu_online,'build_opener',lambda *args:SimpleNamespace(open=lambda *args,**kw:BytesIO(raw)))
    with pytest.raises(snapshots.InvalidSample,match='ONLINE_RESPONSE_REJECTED'):
        zhitu_online.request('n',date(2026,12,1),date(2026,12,11),'abc-def')
    assert list(tmp_path.iterdir())==[]
