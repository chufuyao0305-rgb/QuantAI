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
    assert pit_data.MAX_UNIVERSE >= 6000
    with pytest.raises(__import__("snapshots").InvalidSample):
        pit_data.prepare([], date(2024, 1, 2), date(2024, 2, 1), token="x", reserve=lambda: None)
    with pytest.raises(__import__("snapshots").InvalidSample):
        pit_data.prepare(
            [f"{i:06d}.SZ" for i in range(pit_data.MAX_UNIVERSE + 1)],
            date(2024, 1, 2), date(2024, 2, 1), token="x", reserve=lambda: None,
        )


def test_prepare_stops_when_lease_lost():
    with pytest.raises(ValueError, match="PIT_PREPARE_STOPPED"):
        pit_data.prepare(["000001.SZ"], date(2024, 1, 2), date(2024, 2, 1),
                         token="x", with_valuations=False, check_live=lambda: False)


def test_pit_lake_incremental_gap_fill_and_zero_request_cache_hit(tmp_path, monkeypatch):
    import pit_lake

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    bar_calls = []
    factor_calls = []
    fund_calls = []
    val_calls = []

    def fake_daily(code, start, end, reserve):
        reserve()
        bar_calls.append((code, start, end))
        inst = "CN:SZ:000001"
        rows = []
        d = start
        from datetime import timedelta
        while d <= end:
            if d.weekday() < 5:
                rows.append(dict(
                    instrument=inst, date=d.isoformat(), open=10.0, high=10.5, low=9.8, close=10.2,
                    volume_shares=10000, amount_cny=102000.0, available_at=f"{d.isoformat()}T15:00:00+08:00",
                ))
            d += timedelta(days=1)
        return rows

    def fake_factors(code, reserve):
        reserve()
        factor_calls.append(code)
        return dict(qfq=[dict(date="2024-01-01", factor=1.0)], hfq=[dict(date="2024-01-01", factor=1.0)])

    def fake_fundamentals(code, token, reserve):
        reserve()
        fund_calls.append(code)
        return [dict(instrument="CN:SZ:000001", kind="income", report_period="2023-12-31",
                     disclosed_at="2024-04-30", payload=json.dumps(dict(jlr=100.0)))]

    def fake_listing(code, token, reserve):
        reserve()
        return date(1991, 4, 3)

    def fake_val_fetch(codes, start, end):
        val_calls.append((tuple(codes), start, end))
        return dict(
            source="baostock_public",
            basics={"000001.SZ": dict(name="平安银行", ipo_date="1991-04-03", out_date=None, listed=True)},
            valuations=[dict(code="000001.SZ", date=start.isoformat(), close=10.2, pe_ttm=5.0,
                             pb_mrq=0.6, ps_ttm=1.1, pcf_ncf_ttm=2.0, turnover_pct=0.5,
                             trading=True, is_st=False)],
        )

    monkeypatch.setattr(pit_data, "daily", fake_daily)
    monkeypatch.setattr(pit_data, "adjust_factors", fake_factors)
    monkeypatch.setattr(pit_data, "fundamentals", fake_fundamentals)
    monkeypatch.setattr(pit_data, "listing_date", fake_listing)

    # Run 1: cold lake -> fetches everything
    _, _, m1_bytes, _ = pit_data.prepare(
        ["000001.SZ"], date(2024, 1, 2), date(2024, 1, 5), token="x", valuation_fetch=fake_val_fetch
    )
    m1 = json.loads(m1_bytes)
    assert m1["provenance"]["capture"]["requests_used"] > 0
    assert len(bar_calls) == 1 and len(factor_calls) == 1 and len(fund_calls) == 1 and len(val_calls) == 1

    # Run 2: exact same window -> 100% cache hit, ZERO network requests
    _, _, m2_bytes, _ = pit_data.prepare(
        ["000001.SZ"], date(2024, 1, 2), date(2024, 1, 5), token="x", valuation_fetch=fake_val_fetch
    )
    m2 = json.loads(m2_bytes)
    assert m2["provenance"]["capture"]["requests_used"] == 0
    assert m2["provenance"]["capture"]["cache_hits"] >= 5
    assert len(bar_calls) == 1 and len(factor_calls) == 1 and len(fund_calls) == 1 and len(val_calls) == 1

    # Run 3: extend window to 2024-01-10 -> bars ONLY fetch the missing tail [2024-01-06..2024-01-10]
    bar_data3, _, m3_bytes, _ = pit_data.prepare(
        ["000001.SZ"], date(2024, 1, 2), date(2024, 1, 10), token="x", valuation_fetch=fake_val_fetch
    )
    assert bar_calls[-1] == ("000001.SZ", date(2024, 1, 6), date(2024, 1, 10))
    rows3 = pq.read_table(BufferReader(bar_data3)).to_pylist()
    assert rows3[0]["date"] == "2024-01-02" and rows3[-1]["date"] == "2024-01-10"
    st = pit_lake.stats()
    assert st["instrument_count"] == 1 and st["total_bar_rows"] == len(rows3)


def test_pit_lake_resumes_after_mid_batch_interruption(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    fetched_codes = []

    def fake_daily(code, start, end, reserve):
        reserve()
        fetched_codes.append(code)
        inst = "CN:SZ:000001" if code.startswith("000001") else "CN:SH:600519"
        return [dict(instrument=inst, date="2024-01-02", open=10.0, high=10.5, low=9.8, close=10.2,
                     volume_shares=10000, amount_cny=102000.0, available_at="2024-01-02T15:00:00+08:00")]

    monkeypatch.setattr(pit_data, "daily", fake_daily)
    monkeypatch.setattr(pit_data, "adjust_factors", lambda code, reserve: (reserve(), dict(qfq=[], hfq=[]))[1])
    monkeypatch.setattr(pit_data, "fundamentals", lambda code, token, reserve: (reserve(), [])[1])
    monkeypatch.setattr(pit_data, "listing_date", lambda code, token, reserve: (reserve(), date(2001, 8, 27))[1])

    # Interrupt right before stock #2 starts
    calls = {"n": 0}
    def live_then_stop():
        calls["n"] += 1
        return calls["n"] <= 2  # allow initial check + stock #1, stop at stock #2

    with pytest.raises(ValueError, match="PIT_PREPARE_STOPPED"):
        pit_data.prepare(["000001.SZ", "600519.SH"], date(2024, 1, 2), date(2024, 1, 2),
                         token="x", with_valuations=False, check_live=live_then_stop)
    assert fetched_codes == ["000001.SZ"]

    # Retry: stock #1 served from lake, ONLY stock #2 fetched!
    _, _, manifest_bytes, _ = pit_data.prepare(
        ["000001.SZ", "600519.SH"], date(2024, 1, 2), date(2024, 1, 2),
        token="x", with_valuations=False,
    )
    assert fetched_codes == ["000001.SZ", "600519.SH"]
    assert json.loads(manifest_bytes)["instrument_count"] == 2
