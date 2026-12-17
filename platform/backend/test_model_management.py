from uuid import uuid4
import json
import httpx
import pytest
from sqlalchemy import text
import model_management
import live_model_budget
from test_identity import client, sign_in, engine


def test_management_permissions_and_empty_usage(client, monkeypatch):
    first, second = sign_in(client)
    data = client.get('/api/v1/model-usage').json()['data']
    assert data['items'] == [] and data['live_cap']['limit'] == '20'
    assert client.get('/api/v1/model-usage?member=invalid').status_code == 422
    assert client.post('/api/v1/model-connectivity/unknown', json={}).status_code == 422
    assert client.post('/api/v1/model-connectivity/offline-fixture', json={}).json()['data']['ok']
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    assert client.post('/api/v1/model-connectivity/deepseek', json={}).json()['data']['code'] == 'DEEPSEEK_DISABLED'
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"), {'id': first})
    assert client.get('/api/v1/model-usage').status_code == 403
    assert client.post('/api/v1/model-connectivity/offline-fixture', json={}).status_code == 403


@pytest.mark.parametrize('status,code', [(200, 'PROVIDER_READY'), (401, 'PROVIDER_AUTH_FAILED'), (500, 'PROVIDER_UNAVAILABLE')])
def test_provider_check_is_bounded_and_redacts(monkeypatch, status, code):
    monkeypatch.setenv('QUANTAI_TRADINGAGENTS_LIVE_ENABLED', '1')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret-test-value')
    class Transport:
        def __init__(self, **kwargs):
            assert kwargs == dict(timeout=8, follow_redirects=False, trust_env=False)
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url, headers):
            assert url == 'https://api.deepseek.com/models'
            assert headers['Authorization'] == 'Bearer secret-test-value'
            return httpx.Response(status, text='secret-test-value')
    monkeypatch.setattr(model_management.httpx, 'Client', Transport)
    result = model_management.connectivity('deepseek')
    assert result['code'] == code and result['inference_tested'] is False
    assert 'secret-test-value' not in str(result)


def test_failed_reservation_releases_shared_cap(client):
    sign_in(client)
    task = uuid4()
    with engine.begin() as db:
        live_model_budget.reserve(db, task, 512)
        assert db.scalar(text('SELECT amount FROM live_model_calls WHERE task_id=:id'), {'id': task}) > 0
        live_model_budget.release(db, task)
        assert db.scalar(text('SELECT count(*) FROM live_model_calls WHERE task_id=:id'), {'id': task}) == 0


def test_provider_timeout_is_redacted(monkeypatch):
    monkeypatch.setenv('QUANTAI_TRADINGAGENTS_LIVE_ENABLED', '1')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret-test-value')
    class Transport:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, *args, **kwargs): raise httpx.ReadTimeout('secret-test-value')
    monkeypatch.setattr(model_management.httpx, 'Client', Transport)
    result = model_management.connectivity('deepseek')
    assert result['code'] == 'PROVIDER_UNAVAILABLE' and 'secret-test-value' not in str(result)


def test_shared_cap_still_rejects_excess(client):
    sign_in(client)
    task = uuid4()
    with engine.begin() as db:
        db.execute(text("INSERT INTO live_model_calls(task_id,amount,price_version) VALUES (:id,20,'test')"), {'id': task})
        with pytest.raises(ValueError, match='LIVE_MODEL_BUDGET_EXCEEDED'):
            live_model_budget.check_available(db, 512)
        live_model_budget.release(db, task)


def test_shared_cap_multiplies_by_candidate_count_and_releases_on_run_live_error(client, monkeypatch):
    import worker
    import engines.tradingagents as ta

    sign_in(client)
    with engine.begin() as db:
        # 10 candidates * ~2.10 CNY > 20 CNY cap
        with pytest.raises(ValueError, match='LIVE_MODEL_BUDGET_EXCEEDED'):
            live_model_budget.check_available(db, 512, count=10)

    monkeypatch.setenv('QUANTAI_TRADINGAGENTS_LIVE_ENABLED', '1')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret-test-value')
    monkeypatch.setattr(ta, 'run', lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('ENGINE_TIMEOUT')))
    task = uuid4()
    with pytest.raises(ValueError, match='ENGINE_TIMEOUT'):
        worker.run_live(task, lambda: True, 512, {'kind': 'single_stock'})
    with engine.connect() as db:
        assert db.scalar(text('SELECT count(*) FROM live_model_calls WHERE task_id=:id'), {'id': task}) == 0


def test_usage_filters_and_workspace_isolation(client):
    space, other = sign_in(client)
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='10', concurrency=1, expected_version=0)).status_code == 200
    model = str(uuid4())
    task = client.post('/api/v1/tasks/login-summary', json={'workspace_id': space, 'days': 7},
                       headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    with engine.begin() as db:
        owner = db.scalar(text('SELECT owner_id FROM tasks WHERE id=:id'), {'id': task})
        reservation = db.scalar(text("""INSERT INTO budget_reservations
          (workspace_id,owner_id,idempotency_key,input_hash,period,amount,price_version,status,actual)
          VALUES (:space,:owner,:key,'test',CURRENT_DATE,1,'test','settled',0.25) RETURNING id"""),
          dict(space=space, owner=owner, key=uuid4()))
        db.execute(text('INSERT INTO analysis_runs(task_id,reservation_id,inputs) VALUES (:task,:r,CAST(:inputs AS jsonb))'),
                   dict(task=task, r=reservation, inputs=json.dumps({'model_config_version_id': model})))
    data = client.get(f'/api/v1/model-usage?model={model}&member={owner}&task={task}').json()['data']
    assert len(data['items']) == 1 and data['items'][0]['actual'] == '0.250000'
    assert client.get(f'/api/v1/model-usage?model={uuid4()}').json()['data']['items'] == []
    with engine.connect() as db:
        assert model_management.usage(db, other)['items'] == []
