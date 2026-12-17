"""Unit tests for research_evidence quantitative summary, PIT disclosure filter, and citation audit."""
from types import SimpleNamespace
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


def test_pit_disclosures_strictly_filters_future_disclosures(monkeypatch):
    fake_inst = SimpleNamespace(local_symbol="000001", market="XSHE", name="平安银行")
    fake_db = SimpleNamespace(execute=lambda *a, **kw: SimpleNamespace(first=lambda: fake_inst))

    def fake_fund(db, space, sym, market=None):
        assert sym == "000001" and market == "XSHE"
        return dict(items=[
            dict(kind="income", report_period="2023-12-31", disclosed_at="2024-03-15", dataset_id="d1", summary={"jlr": 460}),
            dict(kind="income", report_period="2024-03-31", disclosed_at="2024-04-20", dataset_id="d1", summary={"jlr": 149}),
        ])

    monkeypatch.setattr(research_evidence.stock_research, "fundamental_disclosures", fake_fund)
    # As of 2024-04-01: ONLY 2024-03-15 disclosure is visible (2024-04-20 MUST be excluded!)
    visible = research_evidence.pit_disclosures(fake_db, "w1", "inst-1", "2024-04-01")
    assert len(visible) == 1
    assert visible[0]["disclosed_at"] == "2024-03-15"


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
