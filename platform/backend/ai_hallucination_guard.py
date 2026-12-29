"""GAP-17: Programmatic hallucination and citation guard for AI market reports.

Verifies that dates and price figures cited in free-text LLM analysis actually fall
within the deterministic evidence rows supplied to the model.
"""
import re

DATE_RE = re.compile(r'\b(20\d{2}-\d{2}-\d{2})\b')
TOOL_MARKUP_RE = re.compile(r'(?:DSML|<\s*[｜|]{2}\s*DSML|<\s*invoke\s+name=)', re.IGNORECASE)
# Match price figures following Chinese/English price keywords (allowing optional markdown ** and prepositions like "at"/"of").
# English keywords are word-bounded so "below 70" is not read as "low 70"; a number glued to a date
# ("peak 2022-06-08") or a percentage is not a price.
PRICE_CONTEXT_RE = re.compile(
    r'(?:收盘价?|开盘价?|最高价?|最低价?|前收|股价|价格|报收'
    r'|\bclos(?:e|es|ed)\b(?:\s+(?:was|is|at|of|price))?|\bprevious\s+close(?:\s+(?:was|is|of))?'
    r'|\bopen(?:ed)?\b(?:\s+(?:was|at))?|\bhighs?\b(?:\s+(?:was|of))?|\blows?\b(?:\s+(?:was|of))?'
    r'|\bpeak\b(?:\s+of)?|\btrough\b(?:\s+of)?|\bprice(?:\s+(?:was|of))?\b)'
    r'\s*[:：为是]?\s*\*{0,2}(\d+(?:\.\d{1,4})?)\*{0,2}(?![\d/%-]|\.\d)',
    re.IGNORECASE,
)
# Indicator / range wording right before a number: ATR, RSI, ADX, MACD, Bollinger, daily ranges.
# A number in such a clause is an indicator value or a price range width, not a quoted price.
INDICATOR_CTX_RE = re.compile(
    r'\b(?:ATR\w*|RSI\w*|ADX\w*|MACD\w*|Bollinger|ranges?)\b|布林|波幅|振幅',
    re.IGNORECASE,
)
# Dates cited while explaining a calendar gap (holiday, suspension, closure) are references, not observations.
CALENDAR_CTX_RE = re.compile(
    r'holiday|closure|closed for|non-trading|not a trading|suspen|exchange closed'
    r'|休市|节假日|假期|非交易|停牌|停盘|法定假',
    re.IGNORECASE,
)
# Match price figures preceding English OHLC keywords, e.g. "24.97 open / 24.98 high / 24.70 low", "22.47 close".
PRICE_BEFORE_RE = re.compile(
    r'\*{0,2}(\d+\.\d{1,4})\*{0,2}\s+(?:open|high|low|close)\b',
    re.IGNORECASE,
)
PRICE_UNIT_RE = re.compile(r'\*{0,2}(\d+(?:\.\d{1,4})?)\*{0,2}\s*(?:元|CNY|RMB)', re.IGNORECASE)


def _clause_before(text: str, pos: int, width: int = 400) -> str:
    """The text leading up to `pos` within the same sentence (at most `width` characters)."""
    window = text[max(0, pos - width): pos]
    # A full stop ends a sentence only when whitespace follows, so "0.4935" stays intact.
    return re.split(r'\.\s|[;。；\n]', window)[-1]


def _prices_from(text: str, pattern: re.Pattern, *, skip_indicators: bool = True) -> list[float]:
    """Price figures a pattern picks up, minus numbers inside indicator/range clauses.

    Years inside dates never reach here: the patterns refuse a number glued to "-", "/" or "%".
    The OHLC-labelled pattern ("24.97 open") is explicit about what the number is, so it is not
    filtered by surrounding indicator words such as "session range of ...".
    """
    found: list[float] = []
    for m in pattern.finditer(text):
        raw = m.group(1)
        if skip_indicators and INDICATOR_CTX_RE.search(_clause_before(text, m.start(1))):
            continue
        try:
            found.append(round(float(raw), 4))
        except ValueError:
            continue
    return found


def verify_market_report(
    analysis_text: str,
    evidence_rows: list[dict],
    symbol: str | None = None,
    *,
    as_of: str | None = None,
    financial_disclosures: list[dict] | None = None,
    require_citations: bool = True,
) -> dict:
    text = analysis_text or ''
    known_dates: set[str] = set()
    lows: list[float] = []
    highs: list[float] = []

    ohlc_rows: list[tuple[str, dict[str, float]]] = []
    for row in evidence_rows or []:
        dt = str(row.get('trade_date') or row.get('date') or '')[:10]
        if dt:
            known_dates.add(dt)
        row_ohlc: dict[str, float] = {}
        for key in ('open', 'high', 'low', 'close'):
            val = row.get(key)
            if val is not None:
                try:
                    fv = float(val)
                except (TypeError, ValueError):
                    continue
                if fv > 0:
                    lows.append(fv)
                    highs.append(fv)
                    row_ohlc[key] = fv
        if dt and row_ohlc:
            ohlc_rows.append((dt, row_ohlc))
    for disclosure in financial_disclosures or []:
        for field in ('disclosed_at', 'report_period'):
            value = str(disclosure.get(field) or '')[:10]
            if DATE_RE.fullmatch(value):
                known_dates.add(value)

    min_p = min(lows) if lows else None
    max_p = max(highs) if highs else None
    sorted_dates = sorted(known_dates)
    max_known_date = sorted_dates[-1] if sorted_dates else None

    has_tool_markup = bool(TOOL_MARKUP_RE.search(text))
    cited_dates = sorted(set(DATE_RE.findall(text)))
    unverified_dates: list[str] = []
    calendar_refs: list[str] = []
    for d in cited_dates:
        if d in known_dates:
            continue
        at = text.find(d)
        around = text[max(0, at - 90): at + len(d) + 90]
        # A date named while explaining a calendar gap (holiday, suspension) is a reference, not an observation.
        (calendar_refs if CALENDAR_CTX_RE.search(around) else unverified_dates).append(d)
    # Look-ahead is judged on observations only: a calendar note may name any date.
    observed = [d for d in cited_dates if d not in calendar_refs]
    cutoff = min(value for value in (str(as_of)[:10] if as_of else None, max_known_date) if value) \
        if as_of or max_known_date else None
    future_dates = [d for d in observed if cutoff and d > cutoff]

    cited_prices: list[float] = []
    cited_prices.extend(_prices_from(text, PRICE_CONTEXT_RE))
    cited_prices.extend(_prices_from(text, PRICE_BEFORE_RE, skip_indicators=False))
    cited_prices.extend(_prices_from(text, PRICE_UNIT_RE))
    cited_prices = sorted(set(cited_prices))

    out_of_range_prices: list[float] = []
    if min_p is not None and max_p is not None:
        lo_bound = min_p
        hi_bound = max_p
        for p in cited_prices:
            if p < lo_bound or p > hi_bound:
                out_of_range_prices.append(p)

    citations: list[dict] = []
    for cited in cited_dates:
        date_evidence = [
            dict(source='price_history', date=dt)
            for dt, _ in ohlc_rows if cited == dt
        ]
        date_evidence.extend(
            dict(source='financial_disclosure',
                 field='report_period' if cited == str(d.get('report_period') or '')[:10] else 'disclosed_at',
                 report_period=str(d.get('report_period') or ''),
                 date=cited)
            for d in (financial_disclosures or [])
            if cited in {str(d.get('disclosed_at') or '')[:10], str(d.get('report_period') or '')[:10]}
        )
        citations.append(dict(
            type='date', value=cited, verified=bool(date_evidence) and cited not in future_dates,
            evidence=date_evidence,
        ))
    for price in cited_prices:
        matches = [
            dict(source='price_history', date=dt, fields=[
                field for field, value in values.items() if value == price
            ], ohlc_range=[values.get('low'), values.get('high')])
            for dt, values in ohlc_rows
            if values.get('low') is not None and values.get('high') is not None
            and values['low'] <= price <= values['high']
        ]
        citations.append(dict(type='price', value=price, verified=bool(matches), evidence=matches))

    financial_aliases = {
        'net_profit_yoy': ('净利润同比', '净利润增长', 'net profit growth'),
        'revenue_yoy': ('营收同比', '收入增长', 'revenue growth'),
        'net_profit': ('净利润', '归母净利润', 'net profit', 'net income'),
        'revenue': ('营收', '营业收入', 'revenue', 'sales'),
        'eps_ttm': ('每股收益', 'eps'),
        'roe': ('净资产收益率', 'roe'),
        'np_margin': ('净利率', 'net margin'),
        'gp_margin': ('毛利率', 'gross margin'),
        'debt_to_assets': ('资产负债率', 'debt to assets'),
        'current_ratio': ('流动比率', 'current ratio'),
        'cfo_to_np': ('经营现金流', '经营活动现金流'),
    }
    financial_citations: list[dict] = []
    for field, aliases in financial_aliases.items():
        for alias in aliases:
            pattern = re.escape(alias)
            if alias.isascii() and alias.isalpha():
                pattern = r'\b' + pattern + r'\b'
            for match in re.finditer(pattern, text, re.IGNORECASE):
                cited_periods = DATE_RE.findall(text[max(0, match.start() - 48):match.end()])
                tail = text[match.end():match.end() + 40]
                numeric = re.match(
                    r'\s*(?:is|was|at|为|是|达|约|同比增长|增长|同比|下降|提升|:|=)?\s*'
                    r'([+-]?\d+(?:\.\d+)?)\s*(%)?', tail)
                cited_value = float(numeric.group(1)) if numeric else None
                is_percent = bool(numeric and numeric.group(2))
                matched = None
                field_value = None
                for disclosure in financial_disclosures or []:
                    summary = disclosure.get('summary') or {}
                    if field not in summary:
                        continue
                    try:
                        expected_value = float(summary[field])
                    except (TypeError, ValueError):
                        continue
                    if cited_value is not None and (
                        abs(cited_value - expected_value) <= max(0.0001, abs(expected_value) * 0.0001)
                        or (is_percent and abs(cited_value / 100 - expected_value)
                            <= max(0.0001, abs(expected_value) * 0.0001))
                    ):
                        matched, field_value = disclosure, expected_value
                        break
                financial_citations.append(dict(
                    type='financial', field=field,
                    report_period=(matched or {}).get('report_period'),
                    disclosed_at=(matched or {}).get('disclosed_at'),
                    value=cited_value,
                    verified=bool(matched and numeric and matched.get('disclosed_at')
                                  and str(matched['disclosed_at'])[:10] <= (str(as_of)[:10] if as_of else '9999-12-31')
                                  and (not cited_periods or any(
                                      cited_date in {
                                          str(matched.get('report_period') or '')[:10],
                                          str(matched.get('disclosed_at') or '')[:10],
                                      } for cited_date in cited_periods))),
                    cited_periods=cited_periods,
                    evidence=[dict(source=matched.get('source_dataset_id'), field=field, value=field_value,
                                   report_period=matched.get('report_period'), disclosed_at=matched.get('disclosed_at'))]
                             if matched else [],
                ))
                break
            if any(c.get('field') == field for c in financial_citations):
                break
    citations.extend(financial_citations)
    unverifiable_financial = [c for c in financial_citations if not c['verified']]

    risks: list[str] = []
    if has_tool_markup:
        risks.append('TOOL_MARKUP_LEAK_IN_AI_REPORT')
    if future_dates:
        risks.append('FUTURE_DATE_IN_AI_REPORT')
    if unverified_dates:
        risks.append('UNVERIFIED_DATE_IN_AI_REPORT')
    if out_of_range_prices:
        risks.append('OUT_OF_RANGE_PRICE_IN_AI_REPORT')
    if unverifiable_financial:
        risks.append('UNVERIFIED_FINANCIAL_CITATION')
    if require_citations and sorted_dates and not cited_dates:
        risks.append('NO_DATE_CITED_IN_AI_REPORT')
    if require_citations and min_p is not None and not cited_prices:
        risks.append('NO_PRICE_CITED_IN_AI_REPORT')
    if cited_prices and (min_p is None or max_p is None):
        risks.append('PRICE_EVIDENCE_MISSING')

    return dict(
        passed=(len(risks) == 0),
        symbol=symbol,
        evidence_date_range=[sorted_dates[0], sorted_dates[-1]] if sorted_dates else [],
        evidence_price_range=[round(min_p, 4), round(max_p, 4)] if min_p is not None and max_p is not None else [],
        checked_dates=cited_dates,
        unverified_dates=unverified_dates,
        calendar_refs=calendar_refs,
        future_dates=future_dates,
        checked_prices=cited_prices,
        out_of_range_prices=out_of_range_prices,
        has_tool_markup=has_tool_markup,
        citations=citations,
        unverifiable_citations=[c for c in citations if not c['verified']],
        risks=risks,
    )
