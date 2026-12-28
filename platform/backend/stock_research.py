"""Single-security evidence joins for the stock detail page.

Every function filters by one canonical security key and never falls back to
another security, demo data or a synthetic fixture when a match is missing.
"""
from datetime import date
import re
import snapshots

MAX_DATASETS_SCANNED = 10


_EXCHANGE_SUFFIX = {
    'SH': 'SH',
    'SZ': 'SZ',
    'BJ': 'BJ',
    'XSHG': 'SH',
    'XSHE': 'SZ',
    'XBSE': 'BJ',
}


def research_key(local_symbol, market=None):
    """Canonical CN key (CN:SZ:000001) for A-share symbols (SH/SZ/BJ); None otherwise."""
    if not isinstance(local_symbol, str):
        return None
    candidate = local_symbol.strip().upper()
    if '.' not in candidate and market:
        suffix = _EXCHANGE_SUFFIX.get(str(market).strip().upper())
        if suffix:
            candidate = f'{candidate}.{suffix}'
    m = re.fullmatch(r'(\d{6})\.(SH|SZ|BJ)', candidate)
    if m:
        digits, mkt = m.group(1), m.group(2)
        if mkt == 'BJ':
            return f'CN:BJ:{digits}' if digits[0] in ('4', '8') or digits.startswith('92') else None
        try:
            return snapshots.zhitu_identity(candidate)[0]
        except snapshots.InvalidSample:
            return None
    try:
        return snapshots.zhitu_identity(candidate)[0]
    except snapshots.InvalidSample:
        return None


def select_disclosures(fundamentals, key, limit):
    """Rows for one security, newest disclosure first; indicators without a date sort last."""
    rows = []
    for row in fundamentals:
        if row.get('instrument') != key:
            continue
        disclosed = row.get('disclosed_at')
        rows.append(dict(
            kind=str(row.get('kind')),
            report_period=str(row.get('report_period')) if row.get('report_period') is not None else None,
            disclosed_at=str(disclosed) if disclosed is not None else None,
            disclosure_basis='plrq' if disclosed is not None else 'no_disclosure_date',
        ))
    dated = sorted([r for r in rows if r['disclosed_at'] is not None], key=lambda r: r['disclosed_at'], reverse=True)
    undated = [r for r in rows if r['disclosed_at'] is None]
    return (dated + undated)[:limit]


def fundamental_disclosures(db, space, local_symbol, limit, load, market=None, lake_loader=None):
    """Return PIT fundamental disclosures for one security.

    When `lake_loader` is supplied (default in API route: Eastmoney PIT fundamentals lake),
    reads directly from the full-market PIT quarterly fundamentals lake first so every
    listed A-share has disclosure records with authentic `NOTICE_DATE` availability.
    Falls back to legacy workspace `pit_datasets` when lake has no records.
    """
    key = research_key(local_symbol, market)
    base = dict(research_key=key, dataset=None, items=[], reason=None)
    if key is None:
        return dict(base, reason='NOT_CN_LISTED')

    if lake_loader is not None:
        try:
            lake_rows = lake_loader(key, date.today().isoformat(), limit=limit)
        except Exception:
            lake_rows = []
        if lake_rows:
            items = []
            dates = []
            for r in lake_rows[:limit]:
                rp = str(r.get('report_period')) if r.get('report_period') is not None else None
                da = str(r.get('disclosed_at')) if r.get('disclosed_at') is not None else None
                if rp:
                    dates.append(rp)
                items.append(dict(
                    kind='quarterly_report',
                    report_period=rp,
                    disclosed_at=da,
                    disclosure_basis='eastmoney_notice_date' if da else 'no_disclosure_date',
                    source=r.get('source') or 'eastmoney_fundamentals',
                    roe=r.get('roe'),
                    revenue=r.get('revenue'),
                    net_profit=r.get('net_profit'),
                    net_profit_yoy=r.get('net_profit_yoy'),
                    revenue_yoy=r.get('revenue_yoy'),
                    debt_to_assets=r.get('debt_to_assets'),
                ))
            dataset = dict(
                id='pit-fundamentals-lake',
                source_id=str(lake_rows[0].get('source') or 'eastmoney_fundamentals'),
                start_date=min(dates) if dates else None,
                end_date=max(dates) if dates else None,
                restrictions=['scraped_public_unlicensed', 'personal_only'],
            )
            return dict(base, dataset=dataset, items=items, reason=None)

    from sqlalchemy import text
    candidates = db.execute(text(
        "SELECT id FROM pit_datasets WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT :limit"),
        dict(space=space, limit=MAX_DATASETS_SCANNED)).all()
    if not candidates:
        return dict(base, reason='PIT_DATASET_MISSING')
    for candidate in candidates:
        data = load(db, space, candidate.id)
        manifest = data['manifest']
        if key not in manifest.get('universe', {}):
            continue
        dataset = dict(id=str(candidate.id), source_id=manifest.get('source_id'),
                       start_date=manifest.get('start_date'), end_date=manifest.get('end_date'),
                       restrictions=list(manifest.get('restrictions', [])))
        items = select_disclosures(data['fundamentals'], key, limit)
        return dict(base, dataset=dataset, items=items,
                    reason=None if items else 'FUNDAMENTALS_NOT_IN_DATASET')
    return dict(base, reason='INSTRUMENT_NOT_IN_DATASET')
