"""Tests for real A-share instrument catalog sync, pagination, SYNTH isolation, and PIT lake bars."""
from datetime import date
import json

import market_reference as ref
import pit_lake
from test_identity import client, sign_in, engine


def _seed_lake(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "_pit_lake"))
    meta_dir = pit_lake.lake_root() / "meta"
    meta_dir.mkdir(parents=True, exist_ok=True)
    (meta_dir / "_market_meta.json").write_text(
        json.dumps({
            "CN:SZ:000001": {"name": "平安银行", "industry": "银行"},
            "CN:SH:600519": {"name": "贵州茅台", "industry": "白酒"},
            "CN:BJ:430047": {"name": "诺思兰德", "industry": "生物医药"},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    pit_lake.merge_bars(
        "CN:SH:600519",
        [
            {"instrument": "CN:SH:600519", "date": "2026-12-16", "open": 1500.0, "high": 1520.0,
             "low": 1490.0, "close": 1510.0, "volume_shares": 100000, "amount_cny": 151000000.0},
            {"instrument": "CN:SH:600519", "date": "2026-12-17", "open": 1512.0, "high": 1550.0,
             "low": 1505.0, "close": 1540.0, "volume_shares": 120000, "amount_cny": 184800000.0},
        ],
        date(2026, 12, 16),
        date(2026, 12, 17),
    )


def test_catalog_sync_pagination_synth_isolation_and_lake_quotes(client, monkeypatch, tmp_path):
    _seed_lake(tmp_path, monkeypatch)
    space, _ = sign_in(client)

    # Seed one synthetic instrument to verify default isolation
    with engine.begin() as db:
        ref.register(db, space, "SYNTH", "SYNTH_01", "fixture", "SYNTH_01",
                     date(2024, 1, 1), date(2024, 12, 31), "sample")

    # Default listing hides SYNTH_01
    res0 = client.get("/api/v1/instruments").json()["data"]
    assert res0["total"] == 0 and res0["items"] == []

    # Explicit include_synthetic=true reveals SYNTH_01
    res_syn = client.get("/api/v1/instruments?include_synthetic=true").json()["data"]
    assert res_syn["total"] == 1 and res_syn["items"][0]["local_symbol"] == "SYNTH_01"

    # Sync from local PIT lake via API
    sync1 = client.post("/api/v1/instruments/sync-catalog", json={"source": "lake"})
    assert sync1.status_code == 200
    d1 = sync1.json()["data"]
    assert d1["source"] == "lake" and d1["total"] == 3 and d1["inserted"] == 3 and d1["updated"] == 0

    # Idempotent re-sync inserts 0 duplicates
    sync2 = client.post("/api/v1/instruments/sync-catalog", json={"source": "lake"}).json()["data"]
    assert sync2["inserted"] == 0 and sync2["updated"] == 0

    # Pagination & markets list
    p1 = client.get("/api/v1/instruments?page=1&page_size=2").json()["data"]
    assert p1["total"] == 3 and len(p1["items"]) == 2
    assert set(p1["markets"]) == {"XBSE", "XSHE", "XSHG"}
    p2 = client.get("/api/v1/instruments?page=2&page_size=2").json()["data"]
    assert p2["total"] == 3 and len(p2["items"]) == 1

    # Search by Chinese stock name
    by_name = client.get("/api/v1/instruments?query=茅台").json()["data"]
    assert by_name["total"] == 1
    moutai = by_name["items"][0]
    assert moutai["local_symbol"] == "600519" and moutai["name"] == "贵州茅台" and moutai["status"] == "listed"

    # Daily quotes falls back to PIT lake seamlessly
    qres = client.get(f"/api/v1/instruments/daily-quotes?ids={moutai['instrument_id']}").json()["data"]
    q = qres["items"][moutai["instrument_id"]]
    assert q["trade_date"] == "2026-12-17"
    assert float(q["close"]) == 1540.0
    assert float(q["previous_close"]) == 1510.0
    assert q["source_id"] == "pit_lake"

    # Daily bars endpoint also serves PIT lake history
    bres = client.get(f"/api/v1/instruments/{moutai['instrument_id']}/bars").json()["data"]
    assert bres["source_id"] == "pit_lake" and len(bres["items"]) == 2
    assert bres["items"][-1]["trade_date"] == "2026-12-17"


def test_ai_precheck_direct_pit_lake_adjusted_cache_and_bj_news_filter(client, monkeypatch, tmp_path):
    import astock_market
    import bars

    _seed_lake(tmp_path, monkeypatch)
    sign_in(client)
    assert client.post("/api/v1/instruments/sync-catalog", json={"source": "lake"}).status_code == 200
    moutai = client.get("/api/v1/instruments?query=600519").json()["data"]["items"][0]

    # Create a model config and run AI precheck directly against PIT lake (dataset_version_id omitted)
    model_res = client.post("/api/v1/model-configs", json={"name": "lake-test-model"})
    assert model_res.status_code in (200, 201)
    model_id = model_res.json()["data"]["id"]
    assert client.put("/api/v1/budgets", json=dict(monthly_limit="10", concurrency=1, expected_version=0)).status_code == 200
    pre = client.post(
        "/api/v1/analyses/precheck",
        json={
            "instrument_id": moutai["instrument_id"],
            "model_config_version_id": model_id,
            "as_of": "2026-12-17",
            "language": "zh",
            "mode": "deepseek_live",
            "workflow_version_id": "offline-evidence-v2",
        },
    )
    assert pre.status_code == 200, pre.text
    assert pre.json()["data"]["precheck_token"] and pre.json()["data"]["inputs"]["synthetic"] is False

    # Adjusted on-demand bars hit in-memory TTL cache on repeated calls
    bars._ADJUSTED_BARS_CACHE.clear()
    calls = {"n": 0}

    def fake_tencent(code, start, end, adjust=""):
        calls["n"] += 1
        return [{
            "date": "2026-12-17",
            "open": 1512.0,
            "high": 1550.0,
            "low": 1505.0,
            "close": 1540.0,
            "volume_shares": 120000,
            "amount_cny": 184800000.0,
        }]

    monkeypatch.setattr(astock_market, "tencent_daily", fake_tencent)
    first = bars._fetch_on_demand_bars("CN:SH:600519", "br", date(2026, 12, 1), date(2026, 12, 17))
    second = bars._fetch_on_demand_bars("CN:SH:600519", "br", date(2026, 12, 1), date(2026, 12, 17))
    assert len(first) == 1 and len(second) == 1 and calls["n"] == 1

    # News endpoint accepts BJ (Beijing Stock Exchange) instrument codes
    bj_news = client.get("/api/v1/news?instrument=CN:BJ:430047")
    assert bj_news.status_code == 200
