"""Offline contract tests for the point-in-time dataset builder."""
from datetime import date
from hashlib import sha256
import json

from pyarrow import BufferReader
import pyarrow.parquet as pq
import pytest

import pit_data


def test_build_round_trips_and_marks_backtest_allowed():
    bars = [
        dict(instrument="CN:SZ:000001", date="2024-01-02", open=10.0, high=11.0, low=9.5, close=10.5,
             volume_shares=1000, amount_cny=10500.0, available_at="2024-01-02T15:00:00+08:00"),
        dict(instrument="CN:SZ:000001", date="2024-01-03", open=10.5, high=10.8, low=10.2, close=10.6,
             volume_shares=900, amount_cny=9500.0, available_at="2024-01-03T15:00:00+08:00"),
    ]
    fundamentals = [dict(instrument="CN:SZ:000001", kind="income",
                         report_period="2023-12-31", disclosed_at="2024-04-30",
                         payload=json.dumps(dict(jlr=1.0)))]
    universe_rows = [dict(instrument_id="CN:SZ:000001", listing_date=date(1991, 4, 3))]
    factors = {"CN:SZ:000001": dict(qfq=[dict(date="2024-01-01", factor=1.0)], hfq=[])}
    bar_data, fund_data, manifest_bytes = pit_data.build(
        bars, fundamentals, universe_rows, date(2024, 1, 2), date(2024, 1, 3), factors, requests_used=5)
    manifest = json.loads(manifest_bytes)
    assert manifest["source_id"] == "zhitu_pit"
    assert manifest["backtest_allowed"] is True
    assert manifest["price_basis"] == ["raw"]
    assert manifest["unit_evidence"] == "declared"
    assert manifest["price_source"] == "tencent_public_scraped"
    assert "scraped_public_unlicensed" in manifest["restrictions"]
    assert "raw_price_corporate_action_gap_unmodeled" in manifest["restrictions"]
    assert manifest["universe"] == {"CN:SZ:000001": "1991-04-03"}
    assert manifest["adjust_factors"] == factors
    assert manifest["files"]["bars"]["sha256"] == sha256(bar_data).hexdigest()

    bar_rows = pq.read_table(BufferReader(bar_data)).to_pylist()
    assert len(bar_rows) == 2
    fund_rows = pq.read_table(BufferReader(fund_data)).to_pylist()
    assert len(fund_rows) == 1
    assert fund_rows[0]["disclosed_at"] == "2024-04-30"


def test_build_universe_with_unknown_listing_is_none():
    bars = [dict(instrument="CN:SZ:600000", date="2024-01-02", open=1.0, high=1.0, low=1.0, close=1.0,
                 volume_shares=1, amount_cny=1.0, available_at="2024-01-02T15:00:00+08:00")]
    _, _, manifest_bytes = pit_data.build(bars, [], [dict(instrument_id="CN:SZ:600000", listing_date=None)],
                                          date(2024, 1, 2), date(2024, 1, 2), {}, requests_used=1)
    manifest = json.loads(manifest_bytes)
    assert manifest["universe"] == {"CN:SZ:600000": None}


def test_prepare_rejects_empty_or_oversized_universe():
    with pytest.raises(__import__("snapshots").InvalidSample):
        pit_data.prepare([], date(2024, 1, 2), date(2024, 2, 1), token="x", reserve=lambda: None)
    with pytest.raises(__import__("snapshots").InvalidSample):
        pit_data.prepare(["000001.SZ"] * 201, date(2024, 1, 2), date(2024, 2, 1), token="x", reserve=lambda: None)
