"""Tests for Stage 7: GAP-19 market.read RBAC, CNINFO/news event extraction, SSE quote stream, unified backtest schema."""
from __future__ import annotations

from pathlib import Path
import importlib
import json

import pyarrow as pa
import pyarrow.parquet as pq

import backtest_engine_unified
import market_stream
import news_events
import public_news


def test_gap19_market_read_migration_and_route_guards():
    mig_path = Path(__file__).resolve().parent / "migrations" / "versions" / "052_market_read_permission.py"
    src = mig_path.read_text(encoding="utf-8")
    assert "down_revision = \"051_strategy_deployments\"" in src
    for role in ("admin", "researcher", "viewer"):
        assert f"'{role}', 'market.read'" in src
    assert "DELETE FROM role_permissions WHERE permission = 'market.read'" in src

    routes_src = (Path(__file__).resolve().parent / "routers" / "market_routes.py").read_text(encoding="utf-8")
    assert '"/api/v1/market/quotes/stream"' in routes_src
    assert 'permission="market.read"' in routes_src
    # Write mutations on watchlists require the personal watchlist permission
    assert 'task_handler=create, permission="watchlists.manage"' in routes_src
    assert 'task_handler=rename, permission="watchlists.manage"' in routes_src
    assert 'task_handler=remove, permission="watchlists.manage"' in routes_src


def test_news_events_classification_and_cninfo_batch():
    e1 = news_events.classify_event("贵州茅台：2025年年度业绩预告，净利润预增35.2%", "业绩增长超预期", "cninfo")
    assert e1["event_type"] == "earnings"
    assert e1["sentiment"] == "positive"
    assert e1["impact_level"] == "high"
    assert e1["is_announcement"] is True
    assert e1["magnitude_pct"] == 35.2

    e2 = news_events.classify_event("关于收到证监会立案调查及风险提示公告", "存在行政处罚与违约风险", "cninfo")
    assert e2["event_type"] == "risk_regulatory"
    assert e2["sentiment"] == "negative"
    assert e2["impact_level"] == "high"

    e3 = news_events.classify_event("公司拟集中竞价回购股份方案", "回购并注销股份", "cninfo")
    assert e3["event_type"] == "buyback"
    assert e3["sentiment"] == "positive"

    e4 = news_events.classify_event("公司中标重大合同但部分项目存在延期风险", "增长与下滑并存", "cls")
    assert e4["sentiment"] == "mixed"

    batch = news_events.extract_events_batch(
        [
            {"id": "1", "title": "业绩预告净利润预增20%", "source_id": "cninfo", "instruments": ["CN:SH:600519"]},
            {"id": "2", "title": "收到监管警示函公告", "source_id": "cninfo", "instruments": ["CN:SZ:000001"]},
        ]
    )
    assert batch["total"] == 2
    assert batch["summary"]["high_impact_count"] == 2
    assert batch["summary"]["by_sentiment"]["positive"] == 1
    assert batch["summary"]["by_sentiment"]["negative"] == 1

    # Batch CNINFO helper with injected fetcher + fault isolation
    def fake_cninfo(code, limit):
        if code == "BAD":
            raise ValueError("NEWS_INVALID_SYMBOL")
        return [
            {
                "source_id": "cninfo",
                "external_id": "a1",
                "title": "关于实施年度利润分配及分红派息公告",
                "summary": "每10股派发现金红利",
                "url": "https://www.cninfo.com.cn/new/disclosure/detail?annoId=a1",
                "published_at": "2026-04-01T00:00:00+08:00",
                "instruments": ["CN:SH:600519"],
            }
        ]

    res = public_news.cninfo_announcements_batch(["600519.SH", "BAD"], limit_per_stock=5, fetcher=fake_cninfo)
    assert res["count"] == 1
    assert len(res["errors"]) == 1
    assert res["items"][0]["event"]["event_type"] == "dividend"


def test_market_sse_stream_live_and_lake_fallback():
    lake_rows = [
        {
            "instrument_id": "CN:SH:600519",
            "code": "600519.SH",
            "trade_date": "2026-04-10",
            "open": 1500.0,
            "high": 1530.0,
            "low": 1495.0,
            "close": 1525.0,
            "return_1": 0.0167,
            "volume": 30000.0,
            "turnover": 45750000.0,
        }
    ]

    # 1) Offline fallback mode
    chunks = list(
        market_stream.stream_quotes(
            ["600519.SH"],
            interval_seconds=1.0,
            max_events=2,
            allow_live=False,
            lake_rows=lake_rows,
            sleeper=lambda _: None,
        )
    )
    assert len(chunks) == 3  # 2 quote frames + 1 done frame
    assert "event: quote" in chunks[0]
    assert "event: done" in chunks[-1]
    data_line = [ln for ln in chunks[0].splitlines() if ln.startswith("data: ")][0][6:]
    frame = json.loads(data_line)
    assert frame["mode"] == "lake_snapshot"
    assert frame["seq"] == 1
    assert frame["items"][0]["price"] == 1525.0
    assert frame["items"][0]["change_pct"] == 1.67
    assert frame["items"][0]["live"] is False

    # 2) Live fetcher mode
    def fake_live(provider_code):
        return {
            "provider_code": provider_code,
            "source_id": "zhitu",
            "price": 1538.5,
            "open": 1526.0,
            "high": 1542.0,
            "low": 1520.0,
            "previous_close": 1525.0,
            "change": 13.5,
            "change_pct": 0.8852,
            "volume_shares": 120000,
            "amount_cny": 184620000.0,
            "as_of": "2026-04-11T10:30:00+08:00",
        }

    live_frame = market_stream.build_quote_frame(
        ["CN:SH:600519"], allow_live=True, live_fetcher=fake_live, lake_rows=lake_rows
    )
    assert live_frame["mode"] == "live"
    assert live_frame["items"][0]["live"] is True
    assert live_frame["items"][0]["price"] == 1538.5


def test_unified_backtest_schema_for_synthetic_and_real_pit():
    equity = [
        {"date": "2026-01-02", "cash": 50000.0, "market_value": 50000.0, "equity": 100000.0},
        {"date": "2026-01-03", "cash": 50000.0, "market_value": 52000.0, "equity": 102000.0},
        {"date": "2026-01-06", "cash": 50000.0, "market_value": 51000.0, "equity": 101000.0},
    ]
    orders = [{"date": "2026-01-02", "side": "buy", "price": 10.0, "shares": 5000, "fee": 15.0}]

    synth_out = backtest_engine_unified.enrich_backtest_result(
        {"synthetic": True, "equity": equity, "orders": orders, "execution": {"price_basis": "raw", "trade_unit": 1}},
        engine_name="baseline",
    )
    assert synth_out["unified_summary"]["schema_version"] == 2
    assert synth_out["unified_summary"]["real_a_share"] is False
    assert synth_out["unified_summary"]["execution_profile"]["t_plus_1"] is False
    assert abs(synth_out["unified_summary"]["metrics"]["total_return"] - 0.01) < 1e-9

    pit_out = backtest_engine_unified.enrich_backtest_result(
        {"synthetic": False, "equity": equity, "orders": orders, "execution": {"price_basis": "hfq", "trade_unit": 100}},
        engine_name="pit",
    )
    assert pit_out["unified_summary"]["real_a_share"] is True
    assert pit_out["unified_summary"]["execution_profile"]["market"] == "CN_A"
    assert pit_out["unified_summary"]["execution_profile"]["t_plus_1"] is True
    assert pit_out["unified_summary"]["execution_profile"]["trade_unit"] == 100
    assert pit_out["unified_summary"]["metrics"]["orders_count"] == 1
