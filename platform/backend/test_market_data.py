"""Market browsing service: unified lake quotes, local adjustment, lifecycle and key resolution."""
from datetime import date, timedelta
import json

import pytest
from sqlalchemy import text

import market_data
import official_market_data as omd
import pit_lake
import pit_lake_engine
import pit_lake_reference
import pit_moneyflow_lake
from test_identity import client, engine, sign_in

DAYS = [date(2026, 3, 2) + timedelta(days=i) for i in range(30)]


def _bar(inst, day, name, prev, close, volume=1000.0):
    return dict(instrument_id=inst, date=day.isoformat(), name=name, prev_close=prev, open=prev,
                high=max(prev, close), low=min(prev, close), close=close, volume=volume, amount=close * volume)


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    monkeypatch.setenv("QUANTAI_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    (pit_lake.lake_root() / "bars").mkdir(parents=True)
    (pit_lake.lake_root() / "meta").mkdir(parents=True)
    price = 20.0
    for i, day in enumerate(DAYS):
        prev = price / 2 if i == 10 else price  # 2:1 split
        price = round(prev * 1.01, 4)
        bj = "CN:BJ:430047" if i < 15 else "CN:BJ:920047"
        rows = [_bar("CN:SH:600000", day, "浦发银行", prev, price, 5000.0),
                _bar("CN:SZ:000001", day, "平安银行", 10.0, 10.0),
                _bar(bj, day, "诺思兰德", 5.0 + i * 0.1, 5.1 + i * 0.1)]
        if i < 20:
            rows.append(_bar("CN:SZ:000099", day, "退市股", 2.0, 2.0))
        pit_lake._write_parquet(pit_lake.lake_root() / "bars" / f"_tdx_day_{day:%Y%m%d}.parquet", rows)
    meta = {k: {"name": n, "industry": ind} for k, n, ind in (
        ("CN:SH:600000", "浦发银行", "银行"), ("CN:SZ:000001", "平安银行", "银行"),
        ("CN:BJ:430047", "诺思兰德", "医药"), ("CN:BJ:920047", "诺思兰德", "医药"), ("CN:SZ:000099", "退市股", "综合"))}
    (pit_lake.lake_root() / "meta" / "_market_meta.json").write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    pit_lake_reference.build()
    pit_moneyflow_lake.save_moneyflow_snapshot([
        dict(instrument_id="CN:SH:600000", name="浦发银行", price=price, main_net_wan=1200.0, mcap_yi=3000.0, turnover_pct=1.5),
        dict(instrument_id="CN:SZ:000001", name="平安银行", price=10.0, main_net_wan=-300.0, mcap_yi=2000.0, turnover_pct=0.8)],
        DAYS[-1])
    pit_lake_engine.save_snapshot_valuations([dict(instrument_id="CN:SH:600000", price=price, pe_ttm=6.0, pb=0.5)], DAYS[-1])
    pit_lake_engine.invalidate_cross_section_cache()
    market_data.invalidate_catalog()


def test_local_adjustment_and_predecessor_splice(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    qfq = market_data.kline("CN:SH:600000", "qfq")
    raw = market_data.kline("CN:SH:600000", "raw")
    hfq = market_data.kline("CN:SH:600000", "hfq")
    assert qfq["items"][-1]["close"] == raw["items"][-1]["close"]
    assert hfq["items"][0]["close"] == raw["items"][0]["close"]
    assert qfq["items"][0]["close"] == pytest.approx(raw["items"][0]["close"] / 2, rel=1e-4)
    assert qfq["items"][10]["change"] == pytest.approx(0.01, abs=1e-3)
    assert qfq["events"][0]["kind"] == "ex_rights" and qfq["events"][0]["date"] == DAYS[10].isoformat()
    spliced = market_data.kline("CN:BJ:920047", "raw")
    assert len(spliced["items"]) == 30 and spliced["predecessor"] == "CN:BJ:430047"
    assert market_data.lifecycle("CN:BJ:430047")["status"] == "migrated"
    assert market_data.lifecycle("CN:SZ:000099")["status"] == "delisted"


def test_benchmark_refresh_extends_cache(tmp_path, monkeypatch):
    omd.save_benchmark_daily("000300", [dict(date="2026-03-02", close=100.0)], root=tmp_path)
    monkeypatch.setattr(omd, "fetch_csi_index_daily", lambda *a, **k: [dict(date="2026-03-03", close=101.0)])
    rows = omd.refresh_benchmark_daily("000300", "2026-03-01", "2026-03-03", root=tmp_path)
    assert [r["date"] for r in rows] == ["2026-03-02", "2026-03-03"]


def test_moneyflow_sync_refuses_other_session(tmp_path, monkeypatch):
    import astock_market
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(astock_market, "market_snapshot", lambda board="all": [dict(instrument_id="CN:SZ:000001", price=11.0)])
    with pytest.raises(ValueError, match="MONEYFLOW_SESSION_MISMATCH"):
        pit_moneyflow_lake.sync_daily_moneyflow(DAYS[0])


def test_market_endpoints_and_watchlist(client, tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    space, _ = sign_in(client)
    assert client.post("/api/v1/instruments/sync-catalog", json={"source": "lake"}).status_code == 200

    quotes = client.get("/api/v1/market/quotes").json()["data"]
    assert quotes["total"] == 3
    top = quotes["items"][0]
    assert top["lake_id"] == "CN:SH:600000" and top["main_net_wan"] == 1200.0
    assert quotes["as_of"] == DAYS[-1].isoformat()
    asc = client.get("/api/v1/market/quotes?sort=close&order=asc").json()["data"]["items"]
    assert asc[0]["close"] <= asc[-1]["close"]
    assert client.get("/api/v1/market/quotes?include_delisted=true").json()["data"]["total"] == 5
    assert client.get("/api/v1/instruments").json()["data"]["total"] == 3

    iid = client.get("/api/v1/market/resolve?key=CN:SH:600000").json()["data"]["instrument_id"]
    assert iid == top["instrument_id"]
    summary = client.get("/api/v1/market/summary").json()["data"]
    assert summary["moneyflow"]["available"] and summary["top_turnover"][0]["catalog_id"] == iid

    profile = client.get(f"/api/v1/market/stocks/{iid}").json()["data"]
    assert profile["quote"]["close"] == top["close"] and profile["percentiles"]["pe_ttm"]["value"] == 6.0
    assert profile["moneyflow"][0]["main_net_wan"] == 1200.0
    kline = client.get(f"/api/v1/market/stocks/{iid}/kline?basis=hfq").json()["data"]
    assert kline["price_basis"] == "hfq" and len(kline["items"]) == 30

    other = quotes["items"][1]["instrument_id"]
    cmp = client.get(f"/api/v1/market/compare?ids={iid}&ids={other}").json()["data"]
    assert len(cmp["items"]) == 2 and cmp["items"][0]["points"][0]["value"] == 0
    assert client.get(f"/api/v1/market/live-quotes?ids={iid}").json()["data"]["available"] is False

    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"), dict(id=space))
    group = client.post("/api/v1/watchlists", json={"name": "核心"}).json()["data"]["id"]
    assert client.put(f"/api/v1/watchlists/{group}/items/{iid}", json={"note": ""}).status_code == 200
    member = client.get("/api/v1/watchlists").json()["data"]["items"][0]["items"][0]
    assert member["name"] == "浦发银行" and member["quote"]["source_id"] == "pit_lake"
