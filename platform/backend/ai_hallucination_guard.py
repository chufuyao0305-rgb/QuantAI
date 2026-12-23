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
    require_citations: bool = True,
) -> dict:
    text = analysis_text or ''
    known_dates: set[str] = set()
    lows: list[float] = []
    highs: list[float] = []

    for row in evidence_rows or []:
        dt = str(row.get('trade_date') or row.get('date') or '')[:10]
        if dt:
            known_dates.add(dt)
        for key in ('open', 'high', 'low', 'close', 'previous_close'):
            val = row.get(key)
            if val is not None:
                try:
                    fv = float(val)
                except (TypeError, ValueError):
                    continue
                if fv > 0:
                    lows.append(fv)
                    highs.append(fv)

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
    future_dates = [d for d in observed if max_known_date and d > max_known_date]

    cited_prices: list[float] = []
    cited_prices.extend(_prices_from(text, PRICE_CONTEXT_RE))
    cited_prices.extend(_prices_from(text, PRICE_BEFORE_RE, skip_indicators=False))
    cited_prices.extend(_prices_from(text, PRICE_UNIT_RE))
    cited_prices = sorted(set(cited_prices))

    out_of_range_prices: list[float] = []
    if min_p is not None and max_p is not None:
        lo_bound = min_p * 0.99
        hi_bound = max_p * 1.01
        for p in cited_prices:
            if p < lo_bound or p > hi_bound:
                out_of_range_prices.append(p)

    risks: list[str] = []
    if has_tool_markup:
        risks.append('TOOL_MARKUP_LEAK_IN_AI_REPORT')
    if future_dates:
        risks.append('FUTURE_DATE_IN_AI_REPORT')
    if unverified_dates:
        risks.append('UNVERIFIED_DATE_IN_AI_REPORT')
    if out_of_range_prices:
        risks.append('OUT_OF_RANGE_PRICE_IN_AI_REPORT')
    if require_citations and sorted_dates and not cited_dates:
        risks.append('NO_DATE_CITED_IN_AI_REPORT')
    if require_citations and min_p is not None and not cited_prices:
        risks.append('NO_PRICE_CITED_IN_AI_REPORT')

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
        risks=risks,
    )
