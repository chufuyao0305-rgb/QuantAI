"""End-to-end tests for GAP-12: AI strategy draft -> confirm -> backtest -> AI diagnose -> optimize -> re-backtest."""
from uuid import uuid4

import worker
from test_identity import client, engine, sign_in
from test_stage6_dsl_portfolio_risk import _make_pit_dataset


def _post(c, path, body, key=None):
    return c.post('/api/v1/' + path, json=body, headers={'Idempotency-Key': key or str(uuid4())})


def test_gap12_ai_strategy_draft_diagnose_optimize_loop(client):
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id = _make_pit_dataset(db, space, n_days=40)

    before_count = len(client.get('/api/v1/strategies').json()['data']['items'])

    # 1. Generate AI strategy draft from natural language (must NOT auto-persist)
    draft_res = client.post('/api/v1/strategies/ai-draft', json=dict(
        prompt='低估值 PE<25 且动量上涨，均线多头，选前3只股票，持有5天，止损8%，止盈20%',
        name='AI Value Momentum V1',
        mode='offline',
    ))
    assert draft_res.status_code == 200, draft_res.text
    draft = draft_res.json()['data']
    assert draft['kind'] == 'dsl_rules'
    assert draft['requires_confirmation'] is True
    assert draft['validation']['valid'] is True
    assert draft['validation']['safe_no_exec'] is True
    assert draft['params']['top_n'] == 3
    assert draft['params']['hold_days'] == 5
    assert draft['params']['stop_loss_pct'] == 0.08
    assert draft['params']['take_profit_pct'] == 0.2
    assert len(client.get('/api/v1/strategies').json()['data']['items']) == before_count

    # Live mode must fail closed when DEEPSEEK_API_KEY / QUANTAI_LIVE_MODELS_ENABLED is unset
    live_res = client.post('/api/v1/strategies/ai-draft', json=dict(
        prompt='动量策略',
        mode='live',
    ))
    assert live_res.status_code == 409
    assert live_res.json()['error']['code'] == 'DEEPSEEK_DISABLED'

    # 2. Human explicitly confirms and saves strategy V1
    save_v1 = client.post('/api/v1/strategies', json=dict(
        name=draft['name'],
        kind=draft['kind'],
        params=draft['params'],
    ))
    assert save_v1.status_code == 201, save_v1.text
    v1_id = save_v1.json()['data']['id']

    # 3. Run PIT backtest V1
    bt1 = _post(client, 'backtests', dict(strategy_id=v1_id, engine='pit', pit_dataset_id=pit_id))
    assert bt1.status_code == 202, bt1.text
    bt1_task = bt1.json()['data']['task_id']
    worker.execute.run(bt1_task, 1)
    bt1_detail = client.get(f'/api/v1/tasks/{bt1_task}').json()['data']
    assert bt1_detail['status'] == 'succeeded', bt1_detail

    # 4. AI diagnoses backtest V1 and proposes validated optimized DSL draft
    diag_res = client.post(f'/api/v1/backtests/{bt1_task}/ai-diagnose', json=dict(mode='offline'))
    assert diag_res.status_code == 200, diag_res.text
    diag = diag_res.json()['data']
    assert diag['backtest_task_id'] == bt1_task
    assert diag['observed_metrics']['orders'] == bt1_detail['result']['metrics']['orders']
    assert diag['observed_metrics']['return_rate'] == bt1_detail['result']['metrics']['return_rate']
    assert len(diag['diagnosis']) >= 1
    opt = diag['suggested_draft']
    assert opt['kind'] == 'dsl_rules'
    assert opt['requires_confirmation'] is True
    assert opt['validation']['safe_no_exec'] is True
    assert opt['source_backtest_id'] == bt1_task

    # 5. Human confirms optimized V2 and runs second round PIT backtest
    save_v2 = client.post('/api/v1/strategies', json=dict(
        name=opt['name'],
        kind=opt['kind'],
        params=opt['params'],
    ))
    assert save_v2.status_code == 201, save_v2.text
    v2_id = save_v2.json()['data']['id']

    bt2 = _post(client, 'backtests', dict(strategy_id=v2_id, engine='pit', pit_dataset_id=pit_id))
    assert bt2.status_code == 202, bt2.text
    bt2_task = bt2.json()['data']['task_id']
    worker.execute.run(bt2_task, 1)
    bt2_detail = client.get(f'/api/v1/tasks/{bt2_task}').json()['data']
    assert bt2_detail['status'] == 'succeeded', bt2_detail
