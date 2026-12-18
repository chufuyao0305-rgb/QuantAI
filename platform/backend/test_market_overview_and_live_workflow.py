"""Tests for market overview (breadth/sectors/rankings) and live-enabled custom DAG workflow graphs."""
from datetime import date, timedelta
from hashlib import sha256
import pytest

import market_overview
import pit_lake
import workflow_versions


def test_market_overview_breadth_sectors_and_rankings(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    days = [date(2025, 2, 10) + timedelta(days=i) for i in range(5)]
    specs = [
        ("CN:SH:600519", "贵州茅台", "食品饮料", 1500.0, 1590.0, 200_000, False),   # +6%
        ("CN:SZ:000858", "五粮液", "食品饮料", 140.0, 144.2, 500_000, False),     # +3%
        ("CN:SZ:000001", "平安银行", "银行", 11.0, 10.45, 2_000_000, False),      # -5%
        ("CN:SZ:300750", "宁德时代", "电力设备", 200.0, 200.0, 800_000, False),   # 0%
        ("CN:SH:600000", "浦发银行", "银行", 9.0, 9.1, 100_000, True),            # suspended
    ]
    for inst, name, ind, p0, p1, vol, suspended in specs:
        use_days = days[:-1] if suspended else days
        bars = [
            dict(instrument_id=inst, date=d.isoformat(), open=p0, high=max(p0, p1), low=min(p0, p1),
                 close=(p1 if idx == len(use_days) - 1 else p0), volume=vol)
            for idx, d in enumerate(use_days)
        ]
        pit_lake.merge_bars(inst, bars, use_days[0], use_days[-1])
        pit_lake.write_meta(inst, dict(name=name, industry=ind))

    ov = market_overview.lake_overview(as_of=days[-1], top_n=10)
    b = ov["breadth"]
    assert b["total_scanned"] == 5
    assert b["active_count"] == 4
    assert b["suspended_count"] == 1
    assert b["advancers"] == 2
    assert b["decliners"] == 1
    assert b["unchanged"] == 1
    assert b["gain_over_5pct"] == 1
    assert b["loss_over_5pct"] == 1

    # Sector ranking: 食品饮料 (+4.5%) should lead over 电力设备 (0%) and 银行 (-5%)
    assert ov["sectors"][0]["industry"] == "食品饮料"
    assert ov["sectors"][0]["count"] == 2
    assert ov["sectors"][0]["leader"]["instrument_id"] == "CN:SH:600519"
    assert ov["top_gainers"][0]["instrument_id"] == "CN:SH:600519"
    assert ov["top_losers"][0]["instrument_id"] == "CN:SZ:000001"
    assert ov["top_turnover"][0]["instrument_id"] == "CN:SH:600519"


def test_live_graph_workflow_definition_and_execution():
    # Default allow_live is False
    g_off = workflow_versions.GraphDefinition(
        name="offline-dag",
        graph=[
            workflow_versions.GraphNode(id="ev", kind="evidence"),
            workflow_versions.GraphNode(id="pr", kind="prompt", dependencies=["ev"], prompt="Analyze:"),
            workflow_versions.GraphNode(id="md", kind="model", dependencies=["pr"]),
        ],
    )
    assert g_off.allow_live is False

    # allow_live=True accepted up to 3 model nodes
    g_live = workflow_versions.GraphDefinition(
        name="live-dag",
        allow_live=True,
        graph=[
            workflow_versions.GraphNode(id="ev", kind="evidence"),
            workflow_versions.GraphNode(id="pr", kind="prompt", dependencies=["ev"], prompt="DeepSeek DAG:"),
            workflow_versions.GraphNode(id="md", kind="model", dependencies=["pr"]),
            workflow_versions.GraphNode(id="lim", kind="limitations", dependencies=["md"]),
        ],
    )
    assert g_live.allow_live is True

    # >3 model nodes with allow_live=True must be rejected
    with pytest.raises(Exception):
        workflow_versions.GraphDefinition(
            name="too-many-live-models",
            allow_live=True,
            graph=[
                workflow_versions.GraphNode(id="ev", kind="evidence"),
                workflow_versions.GraphNode(id="pr", kind="prompt", dependencies=["ev"], prompt="P"),
                workflow_versions.GraphNode(id="m1", kind="model", dependencies=["pr"]),
                workflow_versions.GraphNode(id="m2", kind="model", dependencies=["pr"]),
                workflow_versions.GraphNode(id="m3", kind="model", dependencies=["pr"]),
                workflow_versions.GraphNode(id="m4", kind="model", dependencies=["pr"]),
            ],
        )

    # Verify execute_graph passes live=True cleanly
    calls = []

    def fake_model(check_live, limit, *, evidence, live=False):
        calls.append((live, limit, evidence["kind"]))
        return dict(
            answer="Live DAG verified answer",
            usage=dict(inputTokens=30, outputTokens=15),
            prompt_sha256=sha256(evidence["prompt"].encode("utf-8")).hexdigest(),
            external_calls=1 if live else 0,
        )

    out = workflow_versions.execute_graph(
        g_live.model_dump(),
        dict(instrument_id="inst-1", as_of="2025-02-14", dataset_sha256="abc", output_token_limit=512),
        fake_model,
        lambda: True,
        live=True,
    )
    assert calls == [(True, 512, "workflow_prompt")]
    model_step = next(s for s in out["steps"] if s["id"] == "md")
    assert model_step["output"]["external_calls"] == 1
    assert model_step["output"]["answer"] == "Live DAG verified answer"
