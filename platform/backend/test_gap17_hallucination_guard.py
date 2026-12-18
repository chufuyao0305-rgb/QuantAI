"""Tests for GAP-17: Programmatic hallucination guard on AI market reports."""
import ai_hallucination_guard


SAMPLE_ROWS = [
    dict(trade_date='2024-06-03', open=10.20, high=10.80, low=10.10, close=10.65),
    dict(trade_date='2024-06-04', open=10.65, high=11.10, low=10.50, close=10.95),
]


def test_hallucination_guard_passes_grounded_report():
    text = '2024-06-03 收盘价 10.65 元，2024-06-04 最高价 11.10 元，收盘价 10.95 元，呈温和上行。'
    v = ai_hallucination_guard.verify_market_report(text, SAMPLE_ROWS, '000001.SZ')
    assert v['passed'] is True
    assert v['risks'] == []
    assert v['unverified_dates'] == []
    assert v['out_of_range_prices'] == []


def test_hallucination_guard_flags_fabricated_date_and_price():
    text = '2024-06-04 收盘价 10.95 元，但在 2099-01-01 暴涨至收盘价 99.88 元。'
    v = ai_hallucination_guard.verify_market_report(text, SAMPLE_ROWS, '000001.SZ')
    assert v['passed'] is False
    assert '2099-01-01' in v['unverified_dates']
    assert 99.88 in v['out_of_range_prices']
    assert 'UNVERIFIED_DATE_IN_AI_REPORT' in v['risks']
    assert 'OUT_OF_RANGE_PRICE_IN_AI_REPORT' in v['risks']
