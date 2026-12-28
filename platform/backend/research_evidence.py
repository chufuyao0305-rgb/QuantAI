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


LAKE_FIELDS = ("roe", "np_margin", "gp_margin", "net_profit", "revenue", "eps_ttm",
               "net_profit_yoy", "revenue_yoy", "equity_yoy", "debt_to_assets", "current_ratio", "cfo_to_np")


def lake_symbol(inst) -> str:
    raw_market = str(inst.get("market") or "").upper()
    sym = str(inst.get("local_symbol") or "").strip()
    if raw_market in ("SH", "SSE", "XSHG", "CN_SH", "SHANGHAI"):
        ex = "SH"
    elif raw_market in ("SZ", "SZSE", "XSHE", "CN_SZ", "SHENZHEN"):
        ex = "SZ"
    elif raw_market in ("BJ", "BSE", "CN_BJ", "BEIJING"):
        ex = "BJ"
    elif len(sym) == 6 and sym.isdigit():
        ex = "SH" if sym.startswith(("60", "68")) else ("SZ" if sym.startswith(("00", "30")) else ("BJ" if sym.startswith(("43", "83", "87", "92")) else ""))
    else:
        ex = ""
    return f"CN:{ex}:{sym}" if ex and len(sym) == 6 else str(inst.get("provider_symbol") or sym)


def lake_disclosures(inst, as_of_iso: str, limit: int) -> list[dict]:
    """Strictly PIT quarterly statements with figures from the PIT fundamentals lake."""
    try:
        import pit_fundamentals_lake
        lake_rows = pit_fundamentals_lake.read_history_pit(lake_symbol(inst), as_of_iso, limit=limit)
    except Exception:
        return []
    return [dict(
        kind="quarterly_pit",
        report_period=r.get("report_period"),
        disclosed_at=str(r.get("disclosed_at"))[:10],
        source_dataset_id=f"pit_fundamentals_lake:{r.get('source') or 'unknown'}",
        summary={k: round(float(r[k]), 6) for k in LAKE_FIELDS
                 if r.get(k) is not None and math.isfinite(float(r[k]))},
    ) for r in lake_rows if r.get("disclosed_at") and str(r.get("disclosed_at"))[:10] <= as_of_iso]


def pit_disclosures(db, space, instrument_id, as_of: str, limit: int = 4) -> list[dict]:
    """Load strictly point-in-time (`disclosed_at <= as_of`) financial disclosures.

    The fundamentals lake carries the reported figures; workspace PIT datasets only list which
    statements were disclosed, so they are the fallback.
    """
    import market_reference
    import pit_backtest

    rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
    if not rows:
        return []
    inst = rows[0]
    as_of_iso = str(as_of)[:10]
    items = lake_disclosures(inst, as_of_iso, limit)
    if items:
        return items[:limit]
    try:
        bundle = stock_research.fundamental_disclosures(
            db, space, inst["local_symbol"], max(limit, 8), pit_backtest.load, market=inst.get("market")
        )
    except Exception:
        bundle = {}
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

    # Fallback: read strictly PIT quarterly statements from the local PIT fundamentals lake (`disclosed_at <= as_of`).
    try:
        import pit_fundamentals_lake
        raw_market = str(inst.get("market") or "").upper()
        sym = str(inst.get("local_symbol") or "").strip()
        if raw_market in ("SH", "SSE", "CN_SH", "SHANGHAI"):
            ex = "SH"
        elif raw_market in ("SZ", "SZSE", "CN_SZ", "SHENZHEN"):
            ex = "SZ"
        elif raw_market in ("BJ", "BSE", "CN_BJ", "BEIJING"):
            ex = "BJ"
        elif len(sym) == 6 and sym.isdigit():
            ex = "SH" if sym.startswith(("60", "68")) else ("SZ" if sym.startswith(("00", "30")) else ("BJ" if sym.startswith(("43", "83", "87", "92")) else ""))
        else:
            ex = ""
        canon = f"CN:{ex}:{sym}" if ex and len(sym) == 6 else str(inst.get("provider_symbol") or sym)
        lake_rows = pit_fundamentals_lake.read_history_pit(canon, as_of_iso, limit=limit)
        for r in lake_rows:
            items.append(dict(
                kind="quarterly_pit",
                report_period=r.get("report_period"),
                disclosed_at=r.get("disclosed_at"),
                source_dataset_id=f"pit_fundamentals_lake:{r.get('source') or 'unknown'}",
                summary={
                    k: round(float(r[k]), 6)
                    for k in ("roe", "np_margin", "gp_margin", "net_profit", "revenue", "eps_ttm",
                              "net_profit_yoy", "revenue_yoy", "equity_yoy", "debt_to_assets", "current_ratio", "cfo_to_np")
                    if r.get(k) is not None and math.isfinite(float(r[k]))
                },
            ))
    except Exception:
        pass
    return items[:limit]


def finite(value):
    """Replace NaN/inf (missing values in lake Parquet) with None so evidence stays strict JSON."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(v) for v in value]
    return value


# Full PIT histories (5+ years) exceed the engine's 64K-token context window; 120 sessions stay well within it.
EVIDENCE_SESSIONS = 120


def enrich_single_stock_evidence(db, space, instrument_id, history: dict, as_of: str) -> tuple[dict, list[dict]]:
    """Build enriched single-stock AI evidence packet + structured audit facts."""
    ordered = sorted(history.get("items") or [], key=lambda b: str(b.get("date") or b.get("trade_date") or ""))
    bars = finite(ordered[-EVIDENCE_SESSIONS:])
    qsum = finite(quantitative_summary(bars))
    disclosures = finite(pit_disclosures(db, space, instrument_id, as_of))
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
