"""Tests for GAP-13: Strategy deployment runtime driving paper account orders."""
from uuid import uuid4

from test_identity import client, engine, sign_in
from test_stage6_dsl_portfolio_risk import _make_pit_dataset


def _post(c, path, body, key=None):
    return c.post('/api/v1/' + path, json=body, headers={'Idempotency-Key': key or str(uuid4())})


def test_gap13_strategy_deployment_drives_paper_orders_and_pause(client):
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id = _make_pit_dataset(db, space, n_days=40)

    # 1. Create DSL strategy + real A-share PIT paper account
    strat = client.post('/api/v1/strategies', json=dict(
        name='Live Paper DSL Momentum',
        kind='dsl_rules',
        params=dict(
            entry_logic='any',
            entry_rules=[dict(indicator='return_1', op='gt', value=-0.5)],
            rank_by='return_5',
            rank_order='desc',
            top_n=2,
            hold_days=5,
        ),
    )).json()['data']

    rule = client.post('/api/v1/paper-rules', json=dict(
        name='GAP13 Rule', fee_rate='0.0003', minimum_fee='5', participation='0.2',
    )).json()['data']
    acc = _post(client, 'paper-accounts', dict(
        name='GAP13 Paper Account', rule_id=rule['id'], initial_cash='200000', pit_dataset_id=pit_id, mode='forward',
    )).json()['data']
    assert acc['mode'] == 'forward' and acc['session'] > 0

    # 2. Deploy strategy to paper account
    dep_res = client.post('/api/v1/strategy-deployments', json=dict(
        name='Momentum Deployment',
        strategy_id=strat['id'],
        account_id=acc['id'],
        max_orders_per_run=2,
    ))
    assert dep_res.status_code == 201, dep_res.text
    dep = dep_res.json()['data']
    assert dep['status'] == 'active'

    # 3. Trigger deployment run -> computes causal signals and submits paper orders
    run_res = _post(client, f"strategy-deployments/{dep['id']}/run", {})
    assert run_res.status_code == 200, run_res.text
    run = run_res.json()['data']
    assert run['status'] == 'succeeded'
    assert len(run['signals']) >= 1
    assert any(o.get('order_id') for o in run['orders_submitted'])

    # Verify orders landed in the paper account
    orders = client.get(f"/api/v1/paper-accounts/{acc['id']}/orders").json()['data']['items']
    assert len(orders) >= 1

    # Verify run history is persisted
    runs = client.get(f"/api/v1/strategy-deployments/{dep['id']}/runs").json()['data']['items']
    assert len(runs) == 1 and runs[0]['id'] == run['id']

    again = _post(client, f"strategy-deployments/{dep['id']}/run", {}).json()['data']
    assert again['hold_reuse'] is True and again['orders_submitted'] == []
    assert [s['instrument'] for s in again['signals']] == [s['instrument'] for s in run['signals']]

    # 4. Pause deployment -> subsequent run rejected with 409 DEPLOYMENT_PAUSED
    pause_res = client.patch(f"/api/v1/strategy-deployments/{dep['id']}/status", json=dict(status='paused'))
    assert pause_res.status_code == 200
    assert pause_res.json()['data']['status'] == 'paused'

    blocked = _post(client, f"strategy-deployments/{dep['id']}/run", {})
    assert blocked.status_code == 409
    assert blocked.json()['error']['code'] == 'DEPLOYMENT_PAUSED'
