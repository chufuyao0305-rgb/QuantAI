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
    assert 'FUTURE_DATE_IN_AI_REPORT' in v['risks']
    assert '2099-01-01' in v['future_dates']
    assert 'OUT_OF_RANGE_PRICE_IN_AI_REPORT' in v['risks']


def test_hallucination_guard_rejects_dsml_and_vacuous_reports():
    dsml = '<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="quote"></｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>'
    v = ai_hallucination_guard.verify_market_report(dsml, SAMPLE_ROWS, '000001.SZ')
    assert v['passed'] is False
    assert v['has_tool_markup'] is True
    assert 'TOOL_MARKUP_LEAK_IN_AI_REPORT' in v['risks']
    assert 'NO_DATE_CITED_IN_AI_REPORT' in v['risks']
    assert 'NO_PRICE_CITED_IN_AI_REPORT' in v['risks']

    empty_prose = 'No data could be retrieved for this instrument.'
    v2 = ai_hallucination_guard.verify_market_report(empty_prose, SAMPLE_ROWS, '000001.SZ')
    assert v2['passed'] is False
    assert 'NO_DATE_CITED_IN_AI_REPORT' in v2['risks']
    assert 'NO_PRICE_CITED_IN_AI_REPORT' in v2['risks']


def test_hallucination_guard_ignores_indicator_and_date_numbers():
    text = (
        'ADX(14) 22.1, below 25 since 2026-10-01. RSI(14) 45.7268, below 70 since 2026-10-29. '
        'Deepest close-based drawdown −56.26%, peak 2024-06-03 to trough 2024-06-04. '
        'ATR14 at 0.4935 is up from its 2025 low of 0.3485 on 2025-05-26. '
        'Intraday range of 0.3–0.5 CNY. The close was 10.95.'
    )
    v = ai_hallucination_guard.verify_market_report(text, SAMPLE_ROWS, '000001.SZ')
    assert 25.0 not in v['checked_prices']
    assert 70.0 not in v['checked_prices']
    assert 0.3485 not in v['checked_prices']
    assert 0.5 not in v['checked_prices']
    assert 2024.0 not in v['checked_prices']
    assert 10.95 in v['checked_prices']
    assert v['out_of_range_prices'] == []


def test_hallucination_guard_exempts_calendar_gap_dates_only():
    gap = (
        'Holiday gaps (e.g. 2024-10-01 to 2024-10-07) are genuine exchange closures, not missing data. '
        'The close was 10.95 on 2024-06-04.'
    )
    v = ai_hallucination_guard.verify_market_report(gap, SAMPLE_ROWS, '000001.SZ')
    assert v['unverified_dates'] == []
    assert set(v['calendar_refs']) == {'2024-10-01', '2024-10-07'}
    assert v['passed'] is True

    observed = 'On 2024-10-01 the stock closed at 10.95.'
    v2 = ai_hallucination_guard.verify_market_report(observed, SAMPLE_ROWS, '000001.SZ')
    assert v2['unverified_dates'] == ['2024-10-01']
    assert v2['passed'] is False


def test_hallucination_guard_keeps_non_trading_day_observation_flagged():
    text = 'The stock was 10.65 on 2024-06-02 (a Sunday) before rising to a close of 10.95 on 2024-06-04.'
    v = ai_hallucination_guard.verify_market_report(text, SAMPLE_ROWS, '000001.SZ')
    assert '2024-06-02' in v['unverified_dates']
    assert v['passed'] is False


def test_hallucination_guard_extracts_sentence_final_price():
    text = 'On 2024-06-04 the close was 10.95.'
    v = ai_hallucination_guard.verify_market_report(text, SAMPLE_ROWS, '000001.SZ')
    assert 10.95 in v['checked_prices']


def test_hallucination_guard_extracts_english_ohlc_prose():
    en_text = (
        'On 2024-06-04 the stock closed at **10.95**, up from a previous close of 10.65, '
        'on a session range of 10.65 open / 11.10 high / 10.50 low.'
    )
    v = ai_hallucination_guard.verify_market_report(en_text, SAMPLE_ROWS, '000001.SZ')
    assert v['passed'] is True
    assert set(v['checked_prices']) >= {10.5, 10.65, 10.95, 11.1}
    assert v['out_of_range_prices'] == []


def test_hallucination_guard_structures_citations_and_rejects_unverifiable_claims():
    disclosures = [{
        'report_period': '2024-03-31',
        'disclosed_at': '2024-04-25',
        'source_dataset_id': 'pit-fundamentals',
        'summary': {'net_profit': 123.0},
    }]
    valid = ai_hallucination_guard.verify_market_report(
        'On 2024-06-04 the close was 10.95; the 2024-03-31 report net profit was 123.',
        SAMPLE_ROWS,
        '000001.SZ',
        as_of='2024-06-04',
        financial_disclosures=disclosures,
    )
    assert valid['passed'] is True
    financial = next(item for item in valid['citations'] if item['type'] == 'financial')
    assert financial['verified'] is True
    assert financial['field'] == 'net_profit'
    assert financial['report_period'] == '2024-03-31'

    invalid = ai_hallucination_guard.verify_market_report(
        'On 2024-06-04 the close was 10.95; observed on 2099-01-01; net profit is 999.',
        SAMPLE_ROWS,
        '000001.SZ',
        as_of='2024-06-04',
        financial_disclosures=disclosures,
    )
    assert invalid['passed'] is False
    assert 'FUTURE_DATE_IN_AI_REPORT' in invalid['risks']
    assert 'UNVERIFIED_FINANCIAL_CITATION' in invalid['risks']
    assert any(item['type'] == 'financial' and not item['verified'] for item in invalid['citations'])
