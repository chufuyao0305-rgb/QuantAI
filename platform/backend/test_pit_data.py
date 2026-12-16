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
    bar_data, fund_data, manifest_bytes, val_data = pit_data.build(
        bars, fundamentals, universe_rows, date(2024, 1, 2), date(2024, 1, 3), factors, requests_used=5)
    manifest = json.loads(manifest_bytes)
    assert val_data is None and manifest["schema_version"] == 1 and "valuations" not in manifest["files"]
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
    _, _, manifest_bytes, _ = pit_data.build(bars, [], [dict(instrument_id="CN:SZ:600000", listing_date=None)],
                                             date(2024, 1, 2), date(2024, 1, 2), {}, requests_used=1)
    manifest = json.loads(manifest_bytes)
    assert manifest["universe"] == {"CN:SZ:600000": None}


def test_valuations_fill_listing_and_delisting_from_baostock():
    def fetch(codes, start, end):
        assert codes == ["600087.SH"] and start == date(2014, 1, 2)
        return dict(source="baostock_public",
                    basics={"600087.SH": dict(name="退市长油", ipo_date="1997-06-12", out_date="2014-06-05", listed=False)},
                    valuations=[dict(code="600087.SH", date="2014-01-02", close=1.6, pe_ttm=-4.3, pb_mrq=2.0,
                                     ps_ttm=0.7, pcf_ncf_ttm=None, turnover_pct=None, trading=False, is_st=True)])
    used = []
    rows, basics = pit_data.valuations(["600087.SH"], date(2014, 1, 2), date(2014, 1, 15),
                                       lambda: used.append(1), fetch)
    assert len(used) == 2
    assert rows == [dict(instrument="CN:SH:600087", date="2014-01-02", close=1.6, pe_ttm=-4.3, pb_mrq=2.0,
                         ps_ttm=0.7, pcf_ncf_ttm=None, turnover_pct=None, trading=False, is_st=True,
                         available_at="2014-01-02T15:00:00+08:00")]
    assert basics["CN:SH:600087"]["out_date"] == date(2014, 6, 5)
    bars = [dict(instrument="CN:SH:600087", date="2014-01-02", open=1.6, high=1.7, low=1.5, close=1.6,
                 volume_shares=100, amount_cny=160.0, available_at="2014-01-02T15:00:00+08:00")]
    universe = [dict(instrument_id="CN:SH:600087", listing_date=basics["CN:SH:600087"]["ipo_date"],
                     delisting_date=basics["CN:SH:600087"]["out_date"])]
    _, _, manifest_bytes, val_data = pit_data.build(bars, [], universe, date(2014, 1, 2), date(2014, 1, 15),
                                                    {}, requests_used=2, valuation_rows=rows)
    manifest = json.loads(manifest_bytes)
    assert manifest["schema_version"] == 2 and manifest["valuation_source"] == "baostock_public"
    assert manifest["files"]["valuations"]["sha256"] == sha256(val_data).hexdigest()
    assert manifest["universe"] == {"CN:SH:600087": "1997-06-12"}
    assert manifest["delisting"] == {"CN:SH:600087": "2014-06-05"}
    assert pit_data.VALUATION_RESTRICTION in manifest["restrictions"]
    assert pq.read_table(BufferReader(val_data)).to_pylist() == rows


def test_prepare_rejects_empty_or_oversized_universe():
    with pytest.raises(__import__("snapshots").InvalidSample):
        pit_data.prepare([], date(2024, 1, 2), date(2024, 2, 1), token="x", reserve=lambda: None)
    with pytest.raises(__import__("snapshots").InvalidSample):
        pit_data.prepare(["000001.SZ"] * 201, date(2024, 1, 2), date(2024, 2, 1), token="x", reserve=lambda: None)
