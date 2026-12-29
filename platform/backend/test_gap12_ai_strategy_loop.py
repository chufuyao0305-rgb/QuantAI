"""End-to-end tests for GAP-12: AI strategy draft -> confirm -> backtest -> AI diagnose -> optimize -> re-backtest."""
from uuid import uuid4

import worker
from test_identity import client, engine, sign_in
from test_stage6_dsl_portfolio_risk import _make_pit_dataset


def _post(c, path, body, key=None):
    return c.post('/api/v1/' + path, json=body, headers={'Idempotency-Key': key or str(uuid4())})


def test_gap12_ai_strategy_draft_diagnose_optimize_loop(client, monkeypatch):
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id = _make_pit_dataset(db, space, n_days=40)

    before_count = len(client.get('/api/v1/strategies').json()['data']['items'])

    # 1. Generate AI strategy draft from natural language (must NOT auto-persist)
    draft_res = client.post('/api/v1/strategies/ai-draft', json=dict(
        prompt='低估值 PE<25 且动量上涨，均线多头，选前3只股票，持有5天，止损8%，止盈20%',
        name='AI Value Momentum V1',
        mode='rules',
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
    with monkeypatch.context() as off:
        off.delenv('QUANTAI_LIVE_MODELS_ENABLED', raising=False)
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
    diag_res = client.post(f'/api/v1/backtests/{bt1_task}/ai-diagnose', json=dict(mode='rules'))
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

    # 5. Human confirms optimized V2 as a new version on the same family
    save_v2 = _post(client, f'strategies/{v1_id}/versions', dict(params=opt['params']))
    assert save_v2.status_code == 201, save_v2.text
    v2 = save_v2.json()['data']
    assert v2['family_id'] == v1_id and v2['ordinal'] == 2

    bt2 = _post(client, 'backtests', dict(strategy_version_id=v2['id'], engine='pit', pit_dataset_id=pit_id))
    assert bt2.status_code == 202, bt2.text
    bt2_task = bt2.json()['data']['task_id']
    worker.execute.run(bt2_task, 1)
    bt2_detail = client.get(f'/api/v1/tasks/{bt2_task}').json()['data']
    assert bt2_detail['status'] == 'succeeded', bt2_detail


def test_diagnose_backtest_unwraps_dict_standard_metrics_and_handles_turnover_and_defensive(monkeypatch):
    """Ensure diagnose_backtest unwraps `{value: ...}` standard_metrics without TypeError."""
    import strategy_ai_draft
    import tasks as tasks_mod

    fake_result = dict(
        metrics=dict(return_rate=-0.1163, orders=246, sessions=484),
        benchmark=dict(total_return=-0.4108),
        reconciliation=dict(passed=True, equity_max_rel_diff=4.7e-10),
        standard_metrics=dict(
            values=dict(
                annual_return=dict(value=-0.0624, status='ok'),
                volatility=dict(value=0.1440, status='ok'),
                max_drawdown=dict(value=0.1501, status='ok'),
                sharpe=dict(value=-0.38, status='ok'),
                turnover_total=dict(value=8.33, status='ok'),
                total_fees=dict(value=1557.56, status='ok'),
            )
        ),
        strategy=dict(id='s1', name='Val-PE-N20-H20', kind='valuation_value', params=dict(field='pe_ttm', top_n=20, hold_days=20)),
        blocked_orders=[],
    )
    monkeypatch.setattr(
        tasks_mod,
        'read',
        lambda db, space, user, tid: [dict(id=str(tid), operation='backtest', status='succeeded', result=fake_result)],
    )
    out = strategy_ai_draft.diagnose_backtest(None, 'sp', 'u', 't1', strategy_ai_draft.DiagnoseRequest(mode='rules'))
    obs = out['observed_metrics']
    assert abs(obs['max_drawdown'] - 0.1501) < 1e-6
    assert abs(obs['sharpe_ratio'] - (-0.38)) < 1e-6
    assert abs(obs['excess_return'] - 0.2945) < 1e-4
    codes = {d['code'] for d in out['diagnosis']}
    assert 'DEFENSIVE_OUTPERFORMANCE' in codes
    assert 'NEGATIVE_RETURN' not in codes
    assert out['suggested_draft']['validation']['valid'] is True

    # High-turnover / fee-drag momentum case
    fake_mom = dict(
        metrics=dict(return_rate=-0.8444, orders=2577, sessions=484),
        benchmark=dict(total_return=-0.4108),
        reconciliation=dict(passed=True, equity_max_rel_diff=3.25e-9),
        standard_metrics=dict(
            values=dict(
                max_drawdown=dict(value=0.8662, status='ok'),
                sharpe=dict(value=-2.34, status='ok'),
                turnover_total=dict(value=947.89, status='ok'),
                total_fees=dict(value=37674.56, status='ok'),
            )
        ),
        strategy=dict(id='s2', name='Mom-W3', kind='close_momentum', params=dict(window=3)),
        blocked_orders=[],
    )
    monkeypatch.setattr(
        tasks_mod,
        'read',
        lambda db, space, user, tid: [dict(id=str(tid), operation='backtest', status='succeeded', result=fake_mom)],
    )
    out2 = strategy_ai_draft.diagnose_backtest(None, 'sp', 'u', 't2', strategy_ai_draft.DiagnoseRequest(mode='rules'))
    codes2 = {d['code'] for d in out2['diagnosis']}
    assert 'HIGH_TURNOVER' in codes2
    assert 'UNDERPERFORM_BENCHMARK' in codes2
    assert out2['suggested_draft']['params']['hold_days'] >= 20


def test_joint_divergence_stats_endpoint_and_forward_return():
    import joint_screens
    ser = [('2025-01-02', 10.0), ('2025-01-03', 10.2), ('2025-01-06', 10.5),
           ('2025-01-07', 10.4), ('2025-01-08', 10.8), ('2025-01-09', 11.0)]
    assert joint_screens._forward_return(ser, '2025-01-02', 5) == 0.1
    assert joint_screens._forward_return(ser, '2025-01-02', 20) is None
    assert joint_screens._forward_return(ser, '2025-01-01', 5) is None

