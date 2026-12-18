"""GAP-17: Programmatic hallucination and citation guard for AI market reports.

Verifies that dates and price figures cited in free-text LLM analysis actually fall
within the deterministic evidence rows supplied to the model.
"""
import re

DATE_RE = re.compile(r'\b(20\d{2}-\d{2}-\d{2})\b')
PRICE_CONTEXT_RE = re.compile(
    r'(?:收盘价?|开盘价?|最高价?|最低价?|股价|价格|报收|close|open|high|low)\s*[:：为是]?\s*(\d+(?:\.\d{1,4})?)',
    re.IGNORECASE,
)
PRICE_UNIT_RE = re.compile(r'(\d+(?:\.\d{1,4})?)\s*(?:元|CNY|RMB)', re.IGNORECASE)


def verify_market_report(analysis_text: str, evidence_rows: list[dict], symbol: str | None = None) -> dict:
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

    cited_dates = sorted(set(DATE_RE.findall(analysis_text or '')))
    unverified_dates = [d for d in cited_dates if d not in known_dates]

    cited_prices: list[float] = []
    for pat in (PRICE_CONTEXT_RE, PRICE_UNIT_RE):
        for m in pat.findall(analysis_text or ''):
            try:
                cited_prices.append(round(float(m), 4))
            except ValueError:
                continue
    cited_prices = sorted(set(cited_prices))

    out_of_range_prices: list[float] = []
    if min_p is not None and max_p is not None:
        lo_bound = min_p * 0.99
        hi_bound = max_p * 1.01
        for p in cited_prices:
            if p < lo_bound or p > hi_bound:
                out_of_range_prices.append(p)

    risks: list[str] = []
    if unverified_dates:
        risks.append('UNVERIFIED_DATE_IN_AI_REPORT')
    if out_of_range_prices:
        risks.append('OUT_OF_RANGE_PRICE_IN_AI_REPORT')

    return dict(
        passed=(len(risks) == 0),
        symbol=symbol,
        evidence_date_range=[sorted_dates[0], sorted_dates[-1]] if sorted_dates else [],
        evidence_price_range=[round(min_p, 4), round(max_p, 4)] if min_p is not None and max_p is not None else [],
        checked_dates=cited_dates,
        unverified_dates=unverified_dates,
        checked_prices=cited_prices,
        out_of_range_prices=out_of_range_prices,
        risks=risks,
    )
