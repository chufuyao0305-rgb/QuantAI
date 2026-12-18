"""Point-in-time research evidence enrichment and citation integrity audit.

Computes deterministic quantitative statistics from verified daily bars,
attaches strictly point-in-time financial disclosures (`disclosed_at <= as_of`)
from `stock_research`, and audits date citations in model-generated answers
to flag fabricated or future-leaking references.
"""
from datetime import date
import math
import re

from sqlalchemy import text

import stock_research

DATE_RE = re.compile(r"\b(20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))\b")


def quantitative_summary(bars: list[dict]) -> dict:
    """Compute auditable price/risk summary from verified daily bars."""
    ordered = sorted(
        [b for b in (bars or []) if b.get("close") is not None and float(b["close"]) > 0],
        key=lambda b: str(b.get("date") or b.get("trade_date") or ""),
    )
    if not ordered:
        return dict(sessions=0)
    closes = [float(b["close"]) for b in ordered]
    dates = [str(b.get("date") or b.get("trade_date"))[:10] for b in ordered]
    first, last = closes[0], closes[-1]
    period_return = round((last - first) / first, 6) if first > 0 else 0.0
    peak = closes[0]
    max_dd = 0.0
    daily_rets = []
    for i, c in enumerate(closes):
        if c > peak:
            peak = c
        dd = (c - peak) / peak if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd
        if i > 0 and closes[i - 1] > 0:
            daily_rets.append((c - closes[i - 1]) / closes[i - 1])
    vol_ann = None
    if len(daily_rets) >= 2:
        mean = sum(daily_rets) / len(daily_rets)
        var = sum((r - mean) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
        vol_ann = round(math.sqrt(max(0.0, var)) * math.sqrt(252.0), 6)
    vols = [float(b["volume"]) for b in ordered if b.get("volume") is not None]
    avg_vol = round(sum(vols) / len(vols), 2) if vols else None
    return dict(
        sessions=len(ordered),
        start_date=dates[0],
        end_date=dates[-1],
        first_close=round(first, 4),
        latest_close=round(last, 4),
        high_close=round(max(closes), 4),
        low_close=round(min(closes), 4),
        period_return=period_return,
        max_drawdown=round(max_dd, 6),
        volatility_annualized=vol_ann,
        avg_volume=avg_vol,
    )


def pit_disclosures(db, space, instrument_id, as_of: str, limit: int = 4) -> list[dict]:
    """Load strictly point-in-time (`disclosed_at <= as_of`) financial disclosures."""
    import market_reference
    import pit_backtest

    rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
    if not rows:
        return []
    inst = rows[0]
    try:
        bundle = stock_research.fundamental_disclosures(
            db, space, inst["local_symbol"], max(limit, 8), pit_backtest.load, market=inst.get("market")
        )
    except Exception:
        return []
    as_of_iso = str(as_of)[:10]
    items = []
    for row in bundle.get("items") or []:
        disclosed = row.get("disclosed_at")
        if not disclosed or str(disclosed)[:10] > as_of_iso:
            continue
        items.append(dict(
            kind=row.get("kind"),
            report_period=row.get("report_period"),
            disclosed_at=str(disclosed)[:10],
            source_dataset_id=row.get("dataset_id"),
            summary=row.get("summary") or {},
        ))
    items.sort(key=lambda x: (x["disclosed_at"], str(x.get("report_period") or "")), reverse=True)
    return items[:limit]


def enrich_single_stock_evidence(db, space, instrument_id, history: dict, as_of: str) -> tuple[dict, list[dict]]:
    """Build enriched single-stock AI evidence packet + structured audit facts."""
    bars = history.get("items") or []
    qsum = quantitative_summary(bars)
    disclosures = pit_disclosures(db, space, instrument_id, as_of)
    evidence = dict(
        kind="single_stock",
        instrument=history.get("provider_symbol"),
        price_basis=history.get("price_basis"),
        as_of=as_of,
        bars=bars,
        quantitative_summary=qsum,
        fundamental_disclosures=disclosures,
    )
    facts = [
        dict(code="QUANTITATIVE_SUMMARY", **qsum),
    ]
    if disclosures:
        facts.append(dict(
            code="PIT_FUNDAMENTAL_DISCLOSURES",
            count=len(disclosures),
            latest_disclosed_at=disclosures[0]["disclosed_at"],
            periods=[d["report_period"] for d in disclosures],
        ))
    return evidence, facts


def audit_citations(answer_text: str, valid_dates: list[str] | set[str], as_of: str) -> dict:
    """Verify date citations in an AI-generated research answer against evidence bars."""
    text_str = str(answer_text or "")
    cited = sorted(set(DATE_RE.findall(text_str)))
    valid_set = {str(d)[:10] for d in (valid_dates or []) if d}
    as_of_iso = str(as_of)[:10]
    verified = [d for d in cited if d in valid_set]
    future = [d for d in cited if d > as_of_iso]
    unverified = [d for d in cited if d not in valid_set]
    return dict(
        cited_dates=cited,
        verified_dates=verified,
        unverified_dates=unverified,
        future_dates=future,
        grounded=bool(verified) and not future,
    )
