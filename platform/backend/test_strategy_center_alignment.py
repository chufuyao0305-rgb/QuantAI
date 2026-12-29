"""Strategy-center alignment: GET by id, DSL versions, copy, unified evaluation."""
from uuid import uuid4

from test_identity import client, sign_in
import strategy_eval


def _post(c, path, body, key=None):
    return c.post('/api/v1/' + path, json=body, headers={'Idempotency-Key': key or str(uuid4())})


def test_select_from_rows_matches_valuation_and_dsl_ranking():
    valuation = dict(kind='valuation_value', params=dict(field='pe_ttm', top_n=1, hold_days=5))
    picked = strategy_eval.select_from_rows(valuation, [
        dict(instrument_id='B', pe_ttm=20.0),
        dict(instrument_id='A', pe_ttm=5.5),
        dict(instrument_id='C', pe_ttm=-1),
    ], top_n=1)
    assert [row['instrument_id'] for row in picked] == ['A']

    dsl = dict(kind='dsl_rules', params=dict(
        entry_logic='all',
        entry_rules=[dict(indicator='roe', op='gt', value=0.15)],
        rank_by='roe', rank_order='desc', top_n=1, hold_days=5,
    ))
    ranked = strategy_eval.select_from_rows(dsl, [
        dict(instrument_id='LOW', roe=0.16),
        dict(instrument_id='HIGH', roe=0.40),
        dict(instrument_id='SKIP', roe=0.10),
    ], top_n=1)
    assert [row['instrument_id'] for row in ranked] == ['HIGH']
    assert strategy_eval.default_top_n(dict(kind='valuation_value', params=dict(field='pe_ttm', top_n=15, hold_days=5))) == 15
    assert strategy_eval.resolve_top_n(dsl, None) == (1, 'strategy')
    assert strategy_eval.resolve_top_n(dsl, 10) == (10, 'override')


def test_strategy_get_copy_and_dsl_version(client):
    sign_in(client)
    created = client.post('/api/v1/strategies', json=dict(
        name='DSL Family',
        kind='dsl_rules',
        params=dict(
            entry_logic='all',
            entry_rules=[dict(indicator='return_5', op='gt', value=0.0)],
            rank_by='return_5', rank_order='desc', top_n=3, hold_days=5,
        ),
    ))
    assert created.status_code == 201, created.text
    family = created.json()['data']
    got = client.get('/api/v1/strategies/' + family['id'])
    assert got.status_code == 200, got.text
    assert got.json()['data']['id'] == family['id']
    assert got.json()['data']['params']['top_n'] == 3

    version = _post(client, f"strategies/{family['id']}/versions", dict(params=dict(top_n=5, hold_days=10)))
    assert version.status_code == 201, version.text
    body = version.json()['data']
    assert body['ordinal'] == 2
    assert body['config']['params']['top_n'] == 5
    latest = client.get('/api/v1/strategies/' + family['id']).json()['data']
    assert latest['params']['top_n'] == 5
    assert latest['latest_ordinal'] == 2

    copied = client.post('/api/v1/strategies/' + family['id'] + '/copies', json={})
    assert copied.status_code == 201, copied.text
    clone = copied.json()['data']
    assert clone['id'] != family['id']
    assert clone['params']['top_n'] == 5
    assert client.get('/api/v1/strategies/' + str(uuid4())).status_code == 404

    bad = client.post('/api/v1/strategies', json=dict(
        name='Bad Rank', kind='prediction_topk_dropout', prediction_id=str(uuid4()), params=dict(topk=3, n_drop=9),
    ))
    assert bad.status_code == 422, bad.text


def test_hold_cycle_counts_from_rebalance_anchor_and_applies_exits():
    import daily_signals
    strat = dict(id='s', kind='dsl_rules', latest_version_id='v1', params=dict(
        entry_rules=[dict(indicator='return_5', op='gt', value=0.0)],
        exit_rules=[dict(indicator='rsi_14', op='gt', value=80.0)],
        stop_loss_pct=0.1, top_n=3, hold_days=3,
    ))
    dates = ['2026-11-02', '2026-11-03', '2026-11-04', '2026-11-05']

    def run(day, previous, rows=None):
        res = daily_signals._apply_hold_and_exits(strat, dict(
            as_of=day, top_n=3, held_rows=rows or {},
            signals=[dict(instrument_id=s, close=10.0, reason='dsl') for s in ('A', 'B', 'C')],
        ), previous, dates)
        assert 'held_rows' not in res
        return res, dict(as_of=day, signals=res['signals'], plan=dict(
            rebalance_anchor=res['rebalance_anchor'], strategy_version_id='v1', top_n=3))

    first, prev = run(dates[0], None)
    assert not first['hold_reuse']
    second, prev = run(dates[1], prev, {'A': dict(close=10.5, rsi_14=50.0), 'B': dict(close=10.0, rsi_14=85.0)})
    assert second['hold_reuse'] and second['rebalance_anchor'] == dates[0]
    assert [s['instrument_id'] for s in second['signals']] == ['A', 'C']
    assert second['exits'][0]['reason'] == 'exit_rule'
    third, prev = run(dates[2], prev, {'A': dict(close=8.9, rsi_14=40.0), 'C': dict(close=10.0)})
    assert third['hold_reuse'] and third['exits'][0]['reason'] == 'stop_loss'
    fourth, _ = run(dates[3], prev)
    assert not fourth['hold_reuse'] and fourth['rebalance_anchor'] == dates[3]

    plan = daily_signals.build_rebalance_plan(
        [dict(instrument_id='CN:SZ:000001', close=11.0)], as_of=dates[1],
        current_positions={'CN:SZ:000001': 1000, 'CN:SZ:000002': 500},
        dropped_meta={'CN:SZ:000002': dict(close=5.0)}, hold_book=True,
    )
    assert [(o['instrument_id'], o['side']) for o in plan['orders']] == [('CN:SZ:000002', 'SELL')]


def test_daily_pipeline_persists_hold_cycle(client, tmp_path, monkeypatch):
    from test_daily_signals import _build_mini_lake

    monkeypatch.setenv('QUANTAI_PIT_LAKE_ROOT', str(tmp_path))
    as_of = _build_mini_lake(tmp_path)
    sign_in(client)
    family = client.post('/api/v1/strategies', json=dict(
        name='Cycle DSL', kind='dsl_rules', params=dict(
            entry_rules=[dict(indicator='return_5', op='gt', value=0.0)],
            rank_by='return_5', top_n=2, hold_days=5,
        ),
    )).json()['data']
    for day, reuse in (('2025-11-17', False), (as_of, True)):
        res = client.post('/api/v1/signals/daily/run', json=dict(
            strategy_ids=[family['id']], as_of=day, run_deployments=False, push_webhook=False,
        ))
        assert res.status_code == 200, res.text
        digest = res.json()['data']['digests'][0]
        assert digest['signals'], digest
        assert digest['hold_reuse'] is reuse, digest
        assert digest['top_n_source'] == 'strategy'
        assert digest['rebalance_plan']['rebalance_anchor'] == '2025-11-17'
        if reuse:
            assert digest['rebalance_plan']['orders'] == []
