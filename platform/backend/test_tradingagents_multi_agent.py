"""Tests for activated TradingAgents multi-agent collaboration and local read-only PIT tools."""
import ai_hallucination_guard
from engines import tradingagents


def test_tradingagents_multi_agent_tools_and_delegation():
    evidence = {
        "kind": "single_stock",
        "instrument": "CN:SZ:000001",
        "name": "平安银行",
        "as_of": "2025-01-15",
        "bars": [
            {"instrument_id": "CN:SZ:000001", "date": "2025-01-13", "open": 10.2, "high": 10.4, "low": 10.1, "close": 10.3, "volume": 1200000},
            {"instrument_id": "CN:SZ:000001", "date": "2025-01-14", "open": 10.3, "high": 10.6, "low": 10.25, "close": 10.5, "volume": 1500000},
            {"instrument_id": "CN:SZ:000001", "date": "2025-01-15", "open": 10.5, "high": 10.8, "low": 10.4, "close": 10.75, "volume": 1800000},
        ],
        "quantitative_summary": {
            "sessions": 3,
            "start_date": "2025-01-13",
            "end_date": "2025-01-15",
            "latest_close": 10.75,
            "period_return": 0.043689,
            "max_drawdown": 0.0,
        },
        "fundamental_disclosures": [
            {"kind": "income", "report_period": "2024-09-30", "disclosed_at": "2024-10-25", "summary": {"net_profit": 39729000000.0}},
        ],
        "news": [
            {"id": "n1", "title": "平安银行发布三季报", "published_at": "2024-10-25", "source": "cninfo", "summary": "净利润稳健增长"},
        ],
    }

    res = tradingagents.run_multi_agent(lambda: True, evidence, max_calls=6)
    assert res["engine"] == "TradingAgents"
    assert res["mode"] == "deepseek_multi"
    assert res["external_calls"] == res["transport_calls"] <= 6
    # Report only experts and skills that actually started in this run.
    started_agents = {item["agent"] for item in res["delegation_trace"]
                      if item["type"] == "agent.started" and item.get("agent")}
    assert set(res["active_agents"]) == started_agents
    assert res["active_skills_count"] == len(res["active_skills"])
    # Multi-turn transport (> 1 call) with real local PIT tool invocations
    assert res["transport_calls"] >= 3
    called_caps = {c["capability"] for c in res["tool_calls"]}
    assert "quotes" in called_caps
    assert "priceHistory" in called_caps
    # Existing engine tool events are surfaced as an auditable evidence and expert trace.
    agents_by_name = {item["agent"]: item for item in res["agent_trace"]}
    assert {"main", "quant"} <= set(agents_by_name)
    assert agents_by_name["quant"]["status"] == "completed"
    assert "Quant Specialist" in agents_by_name["quant"]["report_excerpt"]
    tools_by_name = {item["name"]: item for item in res["evidence_trace"]}
    assert {"quote", "run_agent", "price_history"} <= set(tools_by_name)
    price_tool = tools_by_name["price_history"]
    assert price_tool["status"] == "completed"
    assert price_tool["as_of"] == "2025-01-15"
    assert price_tool["source"] == "quantai-local-pit"
    assert price_tool["run"] == "t1.quant.1"
    assert res["events"][-1]["type"] == "turn.completed"
    assert any(event.get("tool") == "quote" for event in res["events"])
    assert "2025-01-15" in res["answer"]
    assert "10.75" in res["answer"]

    # Verify hallucination guard accepts verified multi-agent report
    guard = ai_hallucination_guard.verify_market_report(res["answer"], evidence["bars"], symbol=evidence["instrument"])
    assert guard["passed"] is True


def test_tradingagents_multi_agent_accepts_dot_suffix_symbol():
    """Online research_evidence passes dot-suffix symbols like 600009.SH; provider must serve them."""
    evidence = {
        "kind": "single_stock",
        "instrument": "600009.SH",
        "name": "上海机场",
        "as_of": "2026-12-17",
        "bars": [
            {"instrument_id": "600009.SH", "date": "2026-12-16", "open": 25.0, "high": 25.2, "low": 24.9, "close": 25.01, "volume": None},
            {"instrument_id": "600009.SH", "date": "2026-12-17", "open": 24.97, "high": 24.98, "low": 24.7, "close": 24.77, "volume": None},
        ],
    }
    res = tradingagents.run_multi_agent(lambda: True, evidence, max_calls=6)
    assert res["external_calls"] >= 3
    assert "2026-12-17" in res["answer"]
    assert "24.77" in res["answer"]
    guard = ai_hallucination_guard.verify_market_report(res["answer"], evidence["bars"], symbol=evidence["instrument"])
    assert guard["passed"] is True
    assert 24.77 in guard["checked_prices"]
