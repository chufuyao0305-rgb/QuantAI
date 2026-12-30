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
    assert client.post('/api/v1/model-connectivity/offline-fixture', json={}).status_code == 422
    assert client.post('/api/v1/model-connectivity/deepseek', json={}).json()['data']['code'] == 'PROVIDER_READY'
    with monkeypatch.context() as scoped:
        scoped.setenv('QUANTAI_DEEPSEEK_BASE_URL', 'https://127.0.0.1:1')
        assert client.post('/api/v1/model-connectivity/deepseek', json={}).json()['data']['code'] == 'DEEPSEEK_ENDPOINT_INVALID'
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    assert client.post('/api/v1/model-connectivity/deepseek', json={}).json()['data']['code'] == 'DEEPSEEK_DISABLED'
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"), {'id': first})
    assert client.get('/api/v1/model-usage').status_code == 403
    assert client.post('/api/v1/model-connectivity/deepseek', json={}).status_code == 403


@pytest.mark.parametrize('status,code', [(200, 'PROVIDER_READY'), (401, 'PROVIDER_AUTH_FAILED'), (500, 'PROVIDER_UNAVAILABLE')])
def test_provider_check_is_bounded_and_redacts(monkeypatch, status, code):
    monkeypatch.delenv('QUANTAI_DEEPSEEK_BASE_URL', raising=False)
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


@pytest.mark.parametrize('dispatched', [False, True])
def test_shared_cap_multiplies_by_candidate_count_and_accounts_for_timeout(client, monkeypatch, dispatched):
    import worker
    import engines.tradingagents as ta

    sign_in(client)
    with engine.begin() as db:
        # 10 candidates * ~2.10 CNY > 20 CNY cap
        with pytest.raises(ValueError, match='LIVE_MODEL_BUDGET_EXCEEDED'):
            live_model_budget.check_available(db, 512, count=10)

    monkeypatch.setenv('QUANTAI_TRADINGAGENTS_LIVE_ENABLED', '1')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret-test-value')
    def timeout(*args, **kwargs):
        if not dispatched:
            raise ta.BeforeDispatchError('ENGINE_TIMEOUT')
        raise ValueError('ENGINE_TIMEOUT')
    monkeypatch.setattr(ta, 'run', timeout)
    task = uuid4()
    with pytest.raises(ValueError, match='ENGINE_TIMEOUT'):
        worker.run_live(task, lambda: True, 512, {'kind': 'single_stock'})
    with engine.connect() as db:
        rows = db.scalars(text('SELECT settlement FROM live_model_calls WHERE task_id=:id'), {'id': task}).all()
        assert rows == (['peak_hold'] if dispatched else [])


def _deepseek_reply(monkeypatch, status, payload):
    import strategy_ai_draft
    monkeypatch.setenv('QUANTAI_LIVE_MODELS_ENABLED', '1')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret-test-value')
    class Transport:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, url, headers, json):
            request = httpx.Request('POST', url)
            if isinstance(payload, str):
                return httpx.Response(status, text=payload, request=request)
            return httpx.Response(status, json=payload, request=request)
    monkeypatch.setattr(strategy_ai_draft.httpx, 'Client', Transport)
    return strategy_ai_draft


def _ledger_rows(space, source):
    with engine.connect() as db:
        return db.execute(text('SELECT task_id,amount,settlement,input_tokens FROM live_model_calls WHERE workspace_id=:s AND source=:src'),
                          dict(s=space, src=source)).all()


def _admin(space):
    with engine.connect() as db:
        return db.scalar(text("SELECT user_id FROM memberships WHERE workspace_id=:s AND role='admin'"), dict(s=space))


def _drop_ledger(space):
    with engine.begin() as db:
        db.execute(text('DELETE FROM live_model_calls WHERE workspace_id=:s'), dict(s=space))


@pytest.mark.parametrize('payload,settlement', [
    ({'choices': [{'message': {'content': 'not json'}}], 'usage': {'prompt_tokens': 100, 'completion_tokens': 50}}, 'usage'),
    ({'choices': []}, 'peak_hold'),
    ('<html>gateway</html>', 'peak_hold'),
])
def test_billed_reply_is_charged_even_when_unusable(client, monkeypatch, payload, settlement):
    space, _ = sign_in(client)
    module = _deepseek_reply(monkeypatch, 200, payload)
    with pytest.raises(RuntimeError):
        with engine.begin() as db:
            with pytest.raises(ValueError, match='AI_DRAFT_INVALID'):
                module._call_deepseek_json('sys', {}, db=db, space=space, source='strategy_draft')
            raise RuntimeError('caller rolls back')
    rows = _ledger_rows(space, 'strategy_draft')
    assert len(rows) == 1 and rows[0].settlement == settlement
    expected = (live_model_budget.peak_cost(100, 50) if settlement == 'usage' else
                live_model_budget.maximum_cost(module.DIAGNOSE_OUTPUT_LIMIT, input_limit=module.DIAGNOSE_INPUT_LIMIT))
    assert rows[0].amount == expected
    with engine.begin() as db:
        live_model_budget.release(db, rows[0].task_id)
    assert len(_ledger_rows(space, 'strategy_draft')) == 1
    _drop_ledger(space)


def test_rejected_request_releases_both_ledgers(client, monkeypatch):
    space, _ = sign_in(client)
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='10', concurrency=2, expected_version=0)).status_code == 200
    user = _admin(space)
    module = _deepseek_reply(monkeypatch, 429, {'error': 'slow down'})
    with engine.begin() as db:
        with pytest.raises(ValueError, match='DEEPSEEK_RATE_LIMITED'):
            module._call_deepseek_json('sys', {}, db=db, space=space, user=user, source='strategy_draft')
    assert _ledger_rows(space, 'strategy_draft') == []
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM budget_reservations WHERE workspace_id=:s AND status<>'released'"),
                         dict(s=space)) == 0
    module = _deepseek_reply(monkeypatch, 200, {'choices': [{'message': {'content': '{"ok": true}'}}],
                                                'usage': {'prompt_tokens': 10, 'completion_tokens': 5}})
    with engine.begin() as db:
        parsed, usage, cost = module._call_deepseek_json('sys', {}, db=db, space=space, user=user, source='strategy_draft')
    assert parsed == {'ok': True} and cost == str(live_model_budget.peak_cost(10, 5))
    with engine.connect() as db:
        assert db.scalar(text("SELECT actual FROM budget_reservations WHERE workspace_id=:s AND status='settled'"),
                         dict(s=space)) == live_model_budget.peak_cost(10, 5)
    summary = client.get('/api/v1/model-usage/summary').json()['data']
    assert [s['source'] for s in summary['by_source']] == ['strategy_draft']
    assert summary['by_source'][0]['calls'] == 1 and summary['totals']['input_tokens'] == 10
    assert summary['daily'] and summary['stale_pending']['count'] == 0
    _drop_ledger(space)


def test_summary_attributes_tasks_and_flags_stale_holds(client):
    space, other = sign_in(client)
    task = client.post('/api/v1/tasks/login-summary', json={'workspace_id': space, 'days': 7},
                       headers={'Idempotency-Key': str(uuid4())}).json()['data']['task_id']
    with engine.begin() as db:
        live_model_budget.reserve(db, task, 64, input_limit=64)
        db.execute(text("UPDATE live_model_calls SET created_at=greatest(now()-interval '31 minutes',"
                        " date_trunc('month', now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai')"
                        " WHERE task_id=:t"), dict(t=task))
    rows = _ledger_rows(space, 'task:login_summary')
    assert len(rows) == 1 and rows[0].settlement is None
    data = client.get('/api/v1/model-usage/summary').json()['data']
    assert data['by_source'][0]['pending_calls'] == 1
    with engine.connect() as db:
        stale_expected = db.scalar(text("SELECT created_at < now()-interval '30 minutes' FROM live_model_calls WHERE task_id=:t"),
                                   dict(t=task))
        assert model_management.summary(db, other)['by_source'] == []
    assert data['stale_pending']['count'] == (1 if stale_expected else 0)
    with engine.begin() as db:
        live_model_budget.release(db, task)
    assert _ledger_rows(space, 'task:login_summary') == []


def test_disabled_model_blocks_new_admission_only(client):
    space, _ = sign_in(client)
    created = client.post('/api/v1/model-configs', json=dict(name='Disable me', max_output_tokens=512)).json()['data']
    assert created['enabled'] is True and created['analysis_runs'] == 0
    url = f"/api/v1/model-configs/{created['id']}/status"
    assert client.put(url, json={'enabled': 'no'}).status_code == 422
    assert client.put(f'/api/v1/model-configs/{uuid4()}/status', json={'enabled': False}).status_code == 404
    disabled = client.put(url, json={'enabled': False}).json()['data']
    assert disabled['enabled'] is False and disabled['disabled_at']
    listed = {m['id']: m for m in client.get('/api/v1/model-configs').json()['data']['items']}
    assert listed[created['id']]['enabled'] is False
    body = dict(instrument_id=str(uuid4()), model_config_version_id=created['id'], as_of='2026-01-05')
    response = client.post('/api/v1/analyses/precheck', json=body)
    assert response.status_code == 422 and response.json()['error']['code'] == 'MODEL_CONFIG_DISABLED'
    assert client.put(url, json={'enabled': True}).json()['data']['enabled'] is True
    assert client.post('/api/v1/analyses/precheck', json=body).json()['error']['code'] != 'MODEL_CONFIG_DISABLED'
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"), {'id': space})
    assert client.put(url, json={'enabled': False}).status_code == 403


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
