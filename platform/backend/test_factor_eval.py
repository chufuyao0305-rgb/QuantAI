from uuid import uuid4
import pytest
import factor_eval
import real_bars
from test_identity import client, sign_in


def test_factor_eval_recorded_no_lookahead():
    bars = real_bars.training_rows(40)
    report = factor_eval.evaluate_bars(bars, horizon=1, quantiles=3)
    short = factor_eval.evaluate_bars(real_bars.training_rows(30), horizon=1, quantiles=3)
    assert report['securities']==5 and report['sessions']==40
    for name, earlier in short['ic_series'].items():
        assert earlier and earlier == report['ic_series'][name][:len(earlier)]
    assert all(len(r['quantiles'])==3 for r in report['factors'])


def test_factor_eval_api_real_only(client):
    from test_identity import engine
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id, _ = real_bars.pit_dataset(db,space)
    assert client.post('/api/v1/datasets',json=dict(name='blocked',kind='synthetic_multi',config={})).status_code==422
    assert client.post(f'/api/v1/datasets/{uuid4()}/factor-eval',json={'horizon':1}).status_code==404
    ds_pit = client.post("/api/v1/datasets", json=dict(
        name="Factor Eval Real PIT",
        kind="pit_real",
        config=dict(pit_dataset_id=pit_id, prefer_adjust="hfq"),
    ))
    assert ds_pit.status_code in (200, 201), ds_pit.text
    pit_ds_id = ds_pit.json()["data"]["id"]

    ev_pit = client.post(f"/api/v1/datasets/{pit_ds_id}/factor-eval", json=dict(horizon=1, quantiles=3))
    assert ev_pit.status_code == 200, ev_pit.text
    body_pit = ev_pit.json()["data"]
    assert body_pit["synthetic"] is False
    assert body_pit["kind"] == "pit_real"
    assert body_pit["price_basis"] == "hfq"
    assert body_pit["securities"] == 5
    assert len(body_pit['factors']) == len(factor_eval.EVAL_FACTORS)
    assert all(r['observations'] > 0 for r in body_pit['factors'])
    assert client.post(f'/api/v1/datasets/{pit_ds_id}/factor-eval',json={'horizon':99}).status_code==422


def test_reject_missing_bars_and_unverified_source(client):
    import datasets
    import pit_backtest
    from test_identity import engine
    space, _ = sign_in(client)
    with engine.begin() as db:
        pit_id, _ = real_bars.pit_dataset(db, space, sessions=40)
        raw = pit_backtest.load(db, space, pit_id)
    assert datasets._price_source(raw) == 'recorded_tencent'
    with pytest.raises(ValueError, match='REAL_PIT_SOURCE_REQUIRED'):
        datasets._price_source(dict(raw, manifest={}))
    with pytest.raises(ValueError, match='INCOMPLETE_PIT_PANEL'):
        datasets._dense_pit_bars(dict(raw, bars=raw['bars'][1:]))
    with pytest.raises(ValueError, match='UNVERIFIED_OFFLINE_ADJUSTMENTS'):
        datasets._price_source(dict(raw, manifest=dict(raw['manifest'], adjust_factors={})))
