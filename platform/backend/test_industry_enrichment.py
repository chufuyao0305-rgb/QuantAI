"""Unit tests for full-market SW 2021 + Eastmoney fallback industry enrichment."""
from pathlib import Path

import official_market_data as omd
import pit_lake
import pit_lake_engine
import portfolio_attribution


def test_map_eastmoney_to_sw_l1_covers_major_subindustries():
    assert omd.map_eastmoney_to_sw_l1("汽车零部件") == "汽车"
    assert omd.map_eastmoney_to_sw_l1("半导体") == "电子"
    assert omd.map_eastmoney_to_sw_l1("光通信") == "通信"
    assert omd.map_eastmoney_to_sw_l1("化学制药") == "医药生物"
    assert omd.map_eastmoney_to_sw_l1("贵金属") == "有色金属"
    assert omd.map_eastmoney_to_sw_l1("软件开发") == "计算机"
    assert omd.map_eastmoney_to_sw_l1("光伏设备") == "电力设备"
    assert omd.map_eastmoney_to_sw_l1("银行") == "银行"
    assert omd.map_eastmoney_to_sw_l1("UNKNOWN") == ""
    assert omd.map_eastmoney_to_sw_l1("-") == ""


def test_sync_missing_industries_and_pit_lookup_semantics(tmp_path: Path):
    sw_rows = [
        omd.normalize_sw_record("000001", "2021-12-13", "480101"),  # 银行
        omd.normalize_sw_record("300502", "2021-12-13", "730201"),  # 通信
    ]
    omd.save_sw_history(sw_rows, root=tmp_path)

    fetched_calls: list[str] = []

    def fake_fetch(code: str) -> str | None:
        fetched_calls.append(code)
        return {"920097": "汽车零部件", "688825": "半导体"}.get(code)

    res = omd.sync_missing_industries(
        ["CN:SZ:000001", "CN:SZ:300502", "CN:BJ:920097", "CN:SH:688825"],
        root=tmp_path,
        fetcher=fake_fetch,
    )
    assert fetched_calls == ["920097", "688825"]
    assert res["fallback_added"] == 2
    assert res["unknown_remaining"] == 0
    assert res["coverage_pct"] == 100.0

    # Second run must hit cache and make zero fetch calls
    res2 = omd.sync_missing_industries(
        ["CN:SZ:000001", "CN:BJ:920097", "CN:SH:688825"],
        root=tmp_path,
        fetcher=fake_fetch,
    )
    assert res2["fallback_added"] == 0
    assert len(fetched_calls) == 2

    lookup = omd.get_cached_industry_lookup(root=tmp_path)
    assert lookup is not None
    # Official SW stocks honour PIT strictly
    assert lookup("CN:SZ:000001", "2026-12-24") == "银行"
    assert lookup("CN:SZ:000001", "2019-01-01") is None
    # Fallback stocks resolve to mapped SW L1 names
    assert lookup("CN:BJ:920097", "2026-12-24") == "汽车"
    assert lookup("CN:SH:688825", "2026-12-24") == "电子"


def test_query_lake_cross_section_auto_applies_cached_industry_lookup(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("QUANTAI_ARTIFACT_ROOT", str(tmp_path))
    pit_lake_engine.clear_cross_section_cache()

    sw_rows = [omd.normalize_sw_record("600519", "2021-12-13", "340501")]  # 食品饮料
    omd.save_sw_history(sw_rows, root=tmp_path)
    omd.save_fallback_industries({"920097": "汽车"}, root=tmp_path)

    from datetime import date

    pit_lake.merge_bars(
        "CN:SH:600519",
        [
            dict(instrument="CN:SH:600519", date="2026-12-23", open=1500.0, high=1520.0, low=1490.0, close=1510.0, volume=10000.0, amount=1.5e7),
            dict(instrument="CN:SH:600519", date="2026-12-24", open=1510.0, high=1530.0, low=1505.0, close=1525.0, volume=12000.0, amount=1.8e7),
        ],
        date(2026, 12, 23),
        date(2026, 12, 24),
    )
    pit_lake.write_meta("CN:SH:600519", dict(name="贵州茅台", industry="UNKNOWN"))

    pit_lake.merge_bars(
        "CN:BJ:920097",
        [
            dict(instrument="CN:BJ:920097", date="2026-12-23", open=20.0, high=21.0, low=19.8, close=20.5, volume=50000.0, amount=1.0e6),
            dict(instrument="CN:BJ:920097", date="2026-12-24", open=20.5, high=21.2, low=20.2, close=21.0, volume=60000.0, amount=1.2e6),
        ],
        date(2026, 12, 23),
        date(2026, 12, 24),
    )
    pit_lake.write_meta("CN:BJ:920097", dict(name="泓毅股份"))

    # Call WITHOUT passing industry_lookup — must automatically resolve both SW & fallback
    panel = pit_lake_engine.query_lake_cross_section(as_of="2026-12-24")
    by_id = {x["instrument_id"]: x for x in panel["items"]}
    assert by_id["CN:SH:600519"]["industry"] == "食品饮料"
    assert by_id["CN:BJ:920097"]["industry"] == "汽车"


def test_portfolio_attribution_uses_fallback_without_breaking_pit(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("QUANTAI_ARTIFACT_ROOT", str(tmp_path))
    sw_rows = [omd.normalize_sw_record("300750", "2018-06-11", "630401")]  # 电力设备
    omd.save_sw_history(sw_rows, root=tmp_path)
    omd.save_fallback_industries({"920097": "汽车"}, root=tmp_path)

    exp = portfolio_attribution.compute_industry_exposure(
        {"CN:SZ:300750": 0.6, "CN:BJ:920097": 0.4},
        sw_rows,
        as_of="2026-12-24",
    )
    assert exp["status"] == "OK"
    assert exp["unclassified_weight"] == 0.0
    names = {it["l1_name"]: it["weight"] for it in exp["items"]}
    assert names == {"电力设备": 0.6, "汽车": 0.4}
