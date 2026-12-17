"""Tests for deterministic cross-sectional factor evaluation (GAP-11)."""
from datetime import date, timedelta
from uuid import uuid4

import factor_eval
import pit_data
from test_identity import client, engine, sign_in


def _make_monotone_momentum_bars():
    """Construct 6 stocks x 30 days where positive drift ordering is persistent."""
    rows = []
    start = date(2024, 1, 2)
    dates = []
    d = start
    while len(dates) < 30:
        if d.weekday() < 5:
            dates.append(d)
        d += timedelta(days=1)
    # Stock k has strictly increasing daily return (0.002 * (k+1)) with tiny deterministic oscillation.
    for k in range(6):
        price = 10.0 + k
        drift = 0.002 * (k + 1)
        for i, dt in enumerate(dates):
            o = price
            c = round(o * (1.0 + drift + (0.0001 if i % 2 == 0 else -0.0001)), 4)
            rows.append(dict(
                instrument_id=f"CN:SZ:00000{k+1}",
                date=dt.isoformat(),
                open=o,
                high=round(max(o, c) * 1.005, 4),
                low=round(min(o, c) * 0.995, 4),
                close=c,
                volume=100000 + k * 5000 + i * 200,
            ))
            price = c
    return rows, dates


def test_factor_eval_pure_math_monotone_and_no_lookahead():
    bars, _ = _make_monotone_momentum_bars()
    res = factor_eval.evaluate_bars(bars, horizon=1, quantiles=3)
    assert res["securities"] == 6
    assert res["sessions"] == 30
    assert res["quantiles"] == 3

    by_name = {f["name"]: f for f in res["factors"]}
    assert "return_1" in by_name
    assert "return_3" in by_name
    assert "volatility_5" in by_name
    assert "volume_ratio_5" in by_name

    r1 = by_name["return_1"]
    assert r1["observations"] >= 20
    assert r1["rank_ic_mean"] > 0.95
    assert r1["ic_mean"] > 0.95
    assert r1["long_short_return"] > 0.0
    assert len(r1["quantiles"]) == 3
    assert r1["quantiles"][-1]["cumulative_return"] > r1["quantiles"][0]["cumulative_return"]
    assert r1["top_turnover"] is not None and 0.0 <= r1["top_turnover"] <= 1.0

    # No-lookahead check: altering the final day's close must not change earlier IC series entries.
    mutated = [dict(b) for b in bars]
    last_date = max(b["date"] for b in mutated)
    for b in mutated:
        if b["date"] == last_date:
            b["close"] = round(b["close"] * 1.5, 4)
    res_mut = factor_eval.evaluate_bars(mutated, horizon=1, quantiles=3)
    orig_series = res["ic_series"]["return_1"]
    mut_series = res_mut["ic_series"]["return_1"]
    assert orig_series[:-1] == mut_series[:-1]


def test_factor_eval_api_synthetic_and_pit_real(client):
    space, _ = sign_in(client)

    # 1. Synthetic multi-security dataset factor evaluation
    ds_syn = client.post("/api/v1/datasets", json=dict(
        name="Factor Eval Synth",
        kind="synthetic_multi",
        config=dict(securities=5, sessions=40, seed=17),
    ))
    assert ds_syn.status_code in (200, 201), ds_syn.text
    syn_id = ds_syn.json()["data"]["id"]

    ev_syn = client.post(f"/api/v1/datasets/{syn_id}/factor-eval", json=dict(horizon=3, quantiles=5))
    assert ev_syn.status_code == 200, ev_syn.text
    body_syn = ev_syn.json()["data"]
    assert body_syn["synthetic"] is True
    assert body_syn["price_basis"] == "synthetic"
    assert body_syn["horizon"] == 3
    assert body_syn["securities"] == 5
    assert len(body_syn["factors"]) == len(factor_eval.EVAL_FACTORS)

    # Validation & 404 checks
    assert client.post(f"/api/v1/datasets/{syn_id}/factor-eval", json=dict(horizon=99)).status_code == 422
    assert client.post(f"/api/v1/datasets/{uuid4()}/factor-eval", json=dict(horizon=1)).status_code == 404

    # 2. Real A-share PIT dataset factor evaluation
    raw_bars, dates = _make_monotone_momentum_bars()
    instruments = sorted({b["instrument_id"] for b in raw_bars})
    pit_bars = [
        dict(
            instrument=b["instrument_id"],
            date=b["date"],
            open=b["open"],
            high=b["high"],
            low=b["low"],
            close=b["close"],
            volume_shares=b["volume"],
            amount_cny=round(b["close"] * b["volume"], 2),
            available_at=f"{b['date']}T15:00:00+08:00",
        )
        for b in raw_bars
    ]
    factors = {inst: dict(hfq=[dict(date=dates[0].isoformat(), factor=1.0)], qfq=[]) for inst in instruments}
    prepared = pit_data.build(
        pit_bars,
        [],
        [dict(instrument_id=inst, listing_date=date(2020, 1, 1)) for inst in instruments],
        dates[0],
        dates[-1],
        factors,
        requests_used=0,
    )
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)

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
    assert body_pit["securities"] == 6
    by_name = {f["name"]: f for f in body_pit["factors"]}
    assert by_name["return_1"]["rank_ic_mean"] > 0.95
    assert by_name["return_1"]["long_short_return"] > 0.0
