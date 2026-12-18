"""GAP-21: PIT SW industry exposure, CSI benchmark daily, and Brinson-Fachler attribution."""
import io
import json

import pytest

import official_market_data as omd
import portfolio_attribution as pa


SAMPLE_SW_CSV = """code,start_date,industry_code
000001,1991-04-03,440101
000001,2014-02-21,480101
000001,2021-07-30,480301
600519,2001-08-27,340301
300750,2018-06-11,630401
"""


def test_sw_industry_pit_lookup_avoids_lookahead_bias(tmp_path):
    rows = omd.parse_sw_csv(SAMPLE_SW_CSV)
    omd.save_sw_history(rows, root=tmp_path)
    loaded = omd.load_sw_history(root=tmp_path)

    # Ping An Bank changed from legacy 440000 (金融服务) to 480000 (银行) in 2014.
    old = omd.sw_industry_as_of(loaded, "CN:SZ:000001", as_of="2013-01-01")
    mid = omd.sw_industry_as_of(loaded, "000001.SZ", as_of="2016-01-01")
    now = omd.sw_industry_as_of(loaded, "000001", as_of="2025-01-01")
    assert old["l1_code"] == "440000" and old["l1_name"] == "金融服务"
    assert mid["l1_code"] == "480000" and mid["l1_name"] == "银行" and mid["l2_code"] == "480100"
    assert now["l1_code"] == "480000" and now["l2_code"] == "480300"
    assert omd.sw_industry_as_of(loaded, "300750", as_of="2015-01-01") is None


def test_industry_exposure_aggregates_and_reports_unsynced():
    unsynced = pa.compute_industry_exposure({"CN:SZ:000001": 0.6, "CN:SH:600519": 0.4}, [])
    assert unsynced["status"] == "SW_INDUSTRY_DATA_NOT_SYNCED"
    assert unsynced["unclassified_weight"] == pytest.approx(1.0)

    rows = omd.parse_sw_csv(SAMPLE_SW_CSV)
    exp = pa.compute_industry_exposure(
        {"CN:SZ:000001": 0.5, "CN:SH:600519": 0.3, "CN:SZ:300750": 0.2},
        rows,
        as_of="2025-01-01",
    )
    assert exp["status"] == "OK"
    assert exp["classified_weight"] == pytest.approx(1.0)
    assert exp["unclassified_weight"] == 0.0
    assert [it["l1_name"] for it in exp["items"]] == ["银行", "食品饮料", "电力设备"]
    assert exp["hhi_industry"] == pytest.approx(0.5**2 + 0.3**2 + 0.2**2, abs=1e-6)


def test_brinson_fachler_identity_matches_closed_form():
    # Two sectors: Bank (480000) and Food & Beverage (340000).
    res = pa.brinson_attribution(
        port_weights={"480000": 0.6, "340000": 0.4},
        port_returns={"480000": 0.10, "340000": 0.05},
        bench_weights={"480000": 0.4, "340000": 0.6},
        bench_returns={"480000": 0.08, "340000": 0.04},
    )
    # R_p = 0.6*0.10 + 0.4*0.05 = 0.08
    # R_b = 0.4*0.08 + 0.6*0.04 = 0.056
    # Active = 0.024
    assert res["portfolio_return"] == pytest.approx(0.08, abs=1e-6)
    assert res["benchmark_return"] == pytest.approx(0.056, abs=1e-6)
    assert res["active_return"] == pytest.approx(0.024, abs=1e-6)
    total = res["allocation_effect"] + res["selection_effect"] + res["interaction_effect"]
    assert total == pytest.approx(res["active_return"], abs=1e-6)
    # Allocation: (0.2)*(0.08-0.056) + (-0.2)*(0.04-0.056) = 0.0048 + 0.0032 = 0.008
    assert res["allocation_effect"] == pytest.approx(0.008, abs=1e-6)
    # Selection: 0.4*(0.02) + 0.6*(0.01) = 0.008 + 0.006 = 0.014
    assert res["selection_effect"] == pytest.approx(0.014, abs=1e-6)
    # Interaction: 0.2*(0.02) + (-0.2)*(0.01) = 0.004 - 0.002 = 0.002
    assert res["interaction_effect"] == pytest.approx(0.002, abs=1e-6)


def test_benchmark_comparison_metrics():
    bench = {"2025-01-02": 0.01, "2025-01-03": -0.01, "2025-01-06": 0.02, "2025-01-07": 0.00}
    port = {d: r + 0.002 for d, r in bench.items()}
    cmp = pa.benchmark_comparison(port, bench)
    assert cmp["sessions"] == 4
    assert cmp["excess_return"] > 0
    assert cmp["beta"] == pytest.approx(1.0, abs=1e-4)
    assert cmp["alpha_annual"] == pytest.approx(0.002 * 252.0, abs=1e-4)


def test_csi_index_daily_fetch_slices_range_and_caches(monkeypatch, tmp_path):
    fake_payload = {
        "code": "200",
        "data": [
            {"tradeDate": "20250101", "indexCode": "000300", "indexNameCn": "沪深300", "open": 3900, "high": 3950, "low": 3850, "close": 3880, "changePct": -1.0, "tradingVol": 1000, "tradingValue": 3000.0, "peg": 12.5},
            {"tradeDate": "20250102", "indexCode": "000300", "indexNameCn": "沪深300", "open": 3880, "high": 3920, "low": 3820, "close": 3850, "changePct": -0.77, "tradingVol": 1100, "tradingValue": 3200.0, "peg": 12.4},
            {"tradeDate": "20250103", "indexCode": "000300", "indexNameCn": "沪深300", "open": 3850, "high": 3900, "low": 3800, "close": 3890, "changePct": 1.04, "tradingVol": 1200, "tradingValue": 3500.0, "peg": 12.6},
        ],
    }

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    monkeypatch.setattr(omd, "urlopen", lambda req, timeout=20: FakeResp(json.dumps(fake_payload).encode("utf-8")))
    rows = omd.get_benchmark_daily("000300", "2025-01-02", "2025-01-03", allow_fetch=True, root=tmp_path)
    assert [r["date"] for r in rows] == ["2025-01-02", "2025-01-03"]
    assert rows[0]["amount"] == 3200.0 * 1e8
    # Second call reads from local cache without network.
    cached = omd.get_benchmark_daily("000300", "2025-01-02", "2025-01-03", allow_fetch=False, root=tmp_path)
    assert cached == rows
