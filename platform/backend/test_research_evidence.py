"""Unit tests for research_evidence quantitative summary, PIT disclosure filter, and citation audit."""
import research_evidence


def test_quantitative_summary_computes_return_drawdown_and_volatility():
    bars = [
        dict(date="2024-01-02", close=10.0, volume=10000),
        dict(date="2024-01-03", close=12.0, volume=20000),
        dict(date="2024-01-04", close=9.0, volume=30000),
        dict(date="2024-01-05", close=11.0, volume=20000),
    ]
    summary = research_evidence.quantitative_summary(bars)
    assert summary["sessions"] == 4
    assert summary["start_date"] == "2024-01-02"
    assert summary["end_date"] == "2024-01-05"
    assert summary["period_return"] == 0.1
    assert summary["max_drawdown"] == -0.25  # 12 -> 9
    assert summary["volatility_annualized"] > 0
    assert summary["avg_volume"] == 20000.0


def _single_instrument(monkeypatch):
    import market_reference
    monkeypatch.setattr(market_reference, "instruments",
                        lambda *a, **kw: [dict(local_symbol="000001", market="XSHE", provider_symbol="000001.SZ")])


def test_pit_disclosures_prefers_lake_figures_and_hides_future_disclosures(monkeypatch):
    import pit_fundamentals_lake
    _single_instrument(monkeypatch)
    calls = []

    def fake_lake(symbol, as_of, limit):
        calls.append((symbol, as_of))
        return [dict(report_period="2024-03-31", disclosed_at="2024-04-20", roe=3.1, source="em"),
                dict(report_period="2023-12-31", disclosed_at="2024-03-15", roe=12.5, net_profit=float("nan"), source="em")]

    monkeypatch.setattr(pit_fundamentals_lake, "read_history_pit", fake_lake)
    monkeypatch.setattr(research_evidence.stock_research, "fundamental_disclosures",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("dataset fallback must not run")))
    visible = research_evidence.pit_disclosures(None, "w1", "inst-1", "2024-04-01")
    assert calls == [("CN:SZ:000001", "2024-04-01")]
    assert [d["disclosed_at"] for d in visible] == ["2024-03-15"]
    assert visible[0]["summary"] == {"roe": 12.5}


def test_pit_disclosures_falls_back_to_dataset_and_hides_future_disclosures(monkeypatch):
    import pit_fundamentals_lake
    _single_instrument(monkeypatch)
    monkeypatch.setattr(pit_fundamentals_lake, "read_history_pit", lambda *a, **kw: [])
    monkeypatch.setattr(research_evidence.stock_research, "fundamental_disclosures", lambda *a, **kw: dict(items=[
        dict(kind="income", report_period="2023-12-31", disclosed_at="2024-03-15", dataset_id="d1"),
        dict(kind="income", report_period="2024-03-31", disclosed_at="2024-04-20", dataset_id="d1"),
    ]))
    visible = research_evidence.pit_disclosures(None, "w1", "inst-1", "2024-04-01")
    assert [d["disclosed_at"] for d in visible] == ["2024-03-15"]


def test_single_stock_evidence_is_strict_json_when_lake_values_are_missing(monkeypatch):
    import json
    nan = float("nan")
    monkeypatch.setattr(research_evidence, "pit_disclosures", lambda *a: [
        dict(kind="quarterly_pit", report_period="2024-09-30", disclosed_at="2024-10-26", summary={"roe": nan, "eps_ttm": 1.5})])
    history = dict(provider_symbol="600519.SH", price_basis="raw", items=[
        dict(date="2024-10-30", open=1500.0, high=1510.0, low=1490.0, close=1505.0, volume=nan),
        dict(date="2024-10-31", open=1505.0, high=1520.0, low=1500.0, close=1515.0, volume=float("inf"))])
    evidence, facts = research_evidence.enrich_single_stock_evidence(None, "w1", "inst-1", history, "2024-10-31")
    json.dumps(evidence, allow_nan=False)
    json.dumps(facts, allow_nan=False)
    assert evidence["fundamental_disclosures"][0]["summary"] == {"roe": None, "eps_ttm": 1.5}
    assert evidence["bars"][0]["volume"] is None and evidence["bars"][1]["close"] == 1515.0


def test_single_stock_evidence_keeps_only_latest_sessions(monkeypatch):
    from datetime import date, timedelta
    monkeypatch.setattr(research_evidence, "pit_disclosures", lambda *a: [])
    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(1300)]
    items = [dict(date=d.isoformat(), open=10.0, high=10.0, low=10.0, close=10.0 + i / 100, volume=1000)
             for i, d in enumerate(reversed(days))]
    evidence, facts = research_evidence.enrich_single_stock_evidence(
        None, "w1", "inst-1", dict(provider_symbol="600519.SH", items=items), days[-1].isoformat())
    kept = [b["date"] for b in evidence["bars"]]
    assert len(kept) == research_evidence.EVIDENCE_SESSIONS and kept[-1] == days[-1].isoformat() and kept == sorted(kept)
    assert evidence["quantitative_summary"]["sessions"] == research_evidence.EVIDENCE_SESSIONS


def test_audit_citations_flags_grounded_vs_unverified_and_future_dates():
    valid = ["2024-01-02", "2024-01-03", "2024-01-04"]
    good = research_evidence.audit_citations(
        "On 2024-01-02 close was 10.0 and by 2024-01-04 it reached 10.8.", valid, "2024-01-04"
    )
    assert good["grounded"] is True
    assert good["verified_dates"] == ["2024-01-02", "2024-01-04"]
    assert good["unverified_dates"] == [] and good["future_dates"] == []

    bad = research_evidence.audit_citations(
        "On 2024-01-02 price rose and by 2024-06-01 earnings doubled.", valid, "2024-01-04"
    )
    assert bad["grounded"] is False
    assert bad["future_dates"] == ["2024-06-01"]
    assert bad["unverified_dates"] == ["2024-06-01"]
