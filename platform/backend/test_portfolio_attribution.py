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


def test_benchmark_sector_returns_aggregates_and_reports_coverage():
    constituents = [
        {"code": "600519", "weight_pct": 60.0, "l1_code": "340000", "l1_name": "食品饮料"},
        {"code": "000001", "weight_pct": 30.0, "l1_code": "480000", "l1_name": "银行"},
        {"code": "300750", "weight_pct": 10.0, "l1_code": "630000", "l1_name": "电力设备"},
    ]
    closes = {
        "600519": {"2026-01-02": 100.0, "2026-06-30": 120.0},  # +20%
        "000001": {"2026-01-02": 10.0, "2026-06-30": 9.0},     # -10%
        # 300750 has no closes: excluded, weights renormalized over the covered 90%
    }
    agg = pa.benchmark_sector_returns(constituents, closes, "2026-01-02", "2026-06-30")
    assert agg["status"] == "OK"
    assert agg["excluded_codes"] == ["300750"]
    assert agg["covered_weight_ratio"] == pytest.approx(0.9)
    assert agg["sectors"]["340000"]["weight"] == pytest.approx(60.0 / 90.0)
    assert agg["sectors"]["480000"]["return"] == pytest.approx(-0.10)
    # (60 * 0.20 + 30 * -0.10) / 90 = 0.10
    assert agg["benchmark_return"] == pytest.approx(0.10)


def test_benchmark_sector_returns_ignores_closes_outside_window_and_reports_no_coverage():
    constituents = [{"code": "600519", "weight_pct": 100.0, "l1_code": "340000", "l1_name": "食品饮料"}]
    closes = {"600519": {"2025-12-31": 90.0, "2026-07-01": 200.0}}  # only out-of-window dates
    agg = pa.benchmark_sector_returns(constituents, closes, "2026-01-02", "2026-06-30")
    assert agg["status"] == "NO_COVERAGE"
    assert agg["excluded_codes"] == ["600519"]
    assert agg["sectors"] == {}


def test_brinson_block_fails_closed_until_snapshot_is_effective(monkeypatch, tmp_path):
    import official_constituents as oc
    import portfolio_risk as pr

    monkeypatch.setenv("QUANTAI_ARTIFACT_ROOT", str(tmp_path))
    exposure = {"status": "OK", "items": [
        {"l1_code": "340000", "l1_name": "食品饮料", "symbols": ["CN:SH:600519"]},
        {"l1_code": "480000", "l1_name": "银行", "symbols": ["CN:SZ:000001"]},
    ]}
    weights = {"CN:SH:600519": 0.5, "CN:SZ:000001": 0.5}
    cum = {"CN:SH:600519": 0.10, "CN:SZ:000001": 0.05}
    comparison = {"benchmark_cumulative_return": None}

    # 1) No synced benchmark: explicit status, no numbers.
    assert pr._brinson_block(exposure, weights, cum, "000300", ["2026-12-01", "2026-12-18"], comparison)[:2] == (
        None, "BENCHMARK_SECTOR_DATA_NOT_SYNCED")

    snapshot = {
        "index_code": "000300", "weight_date": "2026-11-30", "synced_at": "2026-12-18T10:00:00",
        "constituents": [
            {"code": "600519", "name": "贵州茅台", "weight_pct": 60.0, "l1_code": "340000", "l1_name": "食品饮料"},
            {"code": "000001", "name": "平安银行", "weight_pct": 40.0, "l1_code": "480000", "l1_name": "银行"},
        ],
    }
    oc.save_weight_snapshot("000300", snapshot, root=tmp_path)
    closes = {
        "600519": {"2026-12-01": 100.0, "2026-12-14": 105.0, "2026-12-18": 110.0},
        "000001": {"2026-12-01": 10.0, "2026-12-14": 10.4, "2026-12-18": 9.5},
    }
    oc.save_benchmark_closes("000300", {"index_code": "000300", "synced_through": "2026-12-18", "closes": closes},
                             root=tmp_path)

    # 2) Window starts before the snapshot is effective: fail closed.
    assert pr._brinson_block(exposure, weights, cum, "000300", ["2026-06-01", "2026-12-14"], comparison) == (
        None, "BENCHMARK_WEIGHTS_NOT_EFFECTIVE", None)

    # 3) Closes not synced to the window end: fail closed.
    assert pr._brinson_block(exposure, weights, cum, "000300", ["2026-12-01", "2026-12-31"], comparison)[:2] == (
        None, "BENCHMARK_CLOSES_NOT_SYNCED_TO_WINDOW_END")

    # 4) A later snapshot (2026-12-15) would change holdings inside the window: fail closed.
    oc.save_weight_snapshot("000300", dict(snapshot, weight_date="2026-12-15"), root=tmp_path)
    assert pr._brinson_block(exposure, weights, cum, "000300", ["2026-12-01", "2026-12-18"], comparison)[:2] == (
        None, "BENCHMARK_WEIGHTS_CROSS_SNAPSHOT")

    # 5) Window inside the effective period: Brinson from constituent sectors.
    brinson, status, meta = pr._brinson_block(exposure, weights, cum, "000300", ["2026-12-01", "2026-12-14"], comparison)
    assert status == "OK"
    # Benchmark = 0.6*0.05 + 0.4*0.04 = 0.046; portfolio = 0.5*0.10 + 0.5*0.05 = 0.075; active = 0.029.
    assert brinson["benchmark_return"] == pytest.approx(0.046, abs=1e-6)
    assert brinson["portfolio_return"] == pytest.approx(0.075, abs=1e-6)
    assert brinson["active_return"] == pytest.approx(0.029, abs=1e-6)
    parts = brinson["allocation_effect"] + brinson["selection_effect"] + brinson["interaction_effect"]
    assert parts == pytest.approx(brinson["active_return"], abs=1e-6)
    assert meta["weight_date"] == "2026-11-30" and meta["next_weight_date"] == "2026-12-15"
    assert meta["covered_weight_ratio"] == pytest.approx(1.0)


def test_benchmark_sector_returns_excludes_constituents_not_trading_near_edges():
    constituents = [
        {"code": "600519", "weight_pct": 50.0, "l1_code": "340000", "l1_name": "食品饮料"},
        {"code": "300750", "weight_pct": 50.0, "l1_code": "630000", "l1_name": "电力设备"},
    ]
    closes = {
        "600519": {"2026-01-02": 100.0, "2026-06-30": 120.0},
        # Listed 2026-03: first close is far from the window start, so the return would cover a shorter period.
        "300750": {"2026-03-02": 50.0, "2026-06-30": 60.0},
    }
    agg = pa.benchmark_sector_returns(constituents, closes, "2026-01-02", "2026-06-30")
    assert agg["excluded_codes"] == ["300750"]
    assert agg["benchmark_return"] == pytest.approx(0.20)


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
