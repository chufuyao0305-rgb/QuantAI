"""Offline contract tests for Zhitu point-in-time fundamentals normalization."""
import pytest

import snapshots
from zhitu_fundamentals import _normalize_indicators, _normalize_statement


def _statement_row(jzrq="2024-12-31", plrq="2025-04-30", jlr=1.0):
    return {"jzrq": jzrq, "plrq": plrq, "jlr": jlr, "yysr": 100.0}


def test_statement_normalizes_and_sorts():
    rows = _normalize_statement([
        _statement_row("2024-12-31", "2025-04-30"),
        _statement_row("2023-12-31", "2024-04-30"),
    ], "income")
    assert [r["report_period"] for r in rows] == ["2023-12-31", "2024-12-31"]
    assert [r["disclosed_at"] for r in rows] == ["2024-04-30", "2025-04-30"]
    assert rows[0]["kind"] == "income"


def test_statement_rejects_missing_dates():
    with pytest.raises(snapshots.InvalidSample):
        _normalize_statement([{"jzrq": "2024-12-31"}], "income")
    with pytest.raises(snapshots.InvalidSample):
        _normalize_statement([{"plrq": "2025-04-30"}], "income")


def test_statement_rejects_disclosure_before_report():
    with pytest.raises(snapshots.InvalidSample):
        _normalize_statement([_statement_row("2024-12-31", "2024-01-01")], "income")


def test_statement_rejects_duplicate_report():
    with pytest.raises(snapshots.InvalidSample):
        _normalize_statement([
            _statement_row("2024-12-31", "2025-04-30"),
            _statement_row("2024-12-31", "2025-04-30"),
        ], "income")


def test_indicators_normalize_and_mark_disclosed_at_none():
    rows = _normalize_indicators([
        {"date": "2024-12-31", "jlr": 1.0},
        {"date": "2024-09-30", "jlr": 0.8},
    ])
    assert [r["report_period"] for r in rows] == ["2024-09-30", "2024-12-31"]
    assert all(r["disclosed_at"] is None for r in rows)


def test_indicators_reject_duplicate_report():
    with pytest.raises(snapshots.InvalidSample):
        _normalize_indicators([
            {"date": "2024-12-31", "jlr": 1.0},
            {"date": "2024-12-31", "jlr": 2.0},
        ])
