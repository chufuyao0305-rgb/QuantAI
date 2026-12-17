"""Single-security evidence joins for the stock detail page.

Every function filters by one canonical security key and never falls back to
another security, demo data or a synthetic fixture when a match is missing.
"""
import snapshots

MAX_DATASETS_SCANNED = 10


_EXCHANGE_SUFFIX = {
    'SH': 'SH',
    'SZ': 'SZ',
    'XSHG': 'SH',
    'XSHE': 'SZ',
}


def research_key(local_symbol, market=None):
    """Canonical CN key (CN:SZ:000001) for A-share symbols (suffixed or bare+exchange); None otherwise."""
    if not isinstance(local_symbol, str):
        return None
    candidate = local_symbol.strip().upper()
    if '.' not in candidate and market:
        suffix = _EXCHANGE_SUFFIX.get(str(market).strip().upper())
        if suffix:
            candidate = f'{candidate}.{suffix}'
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


def fundamental_disclosures(db, space, local_symbol, limit, load, market=None):
    """Find the newest workspace PIT dataset that covers this security and return its disclosure rows.

    `load` is injected (pit_backtest.load) so the selection logic can be tested without files.
    """
    key = research_key(local_symbol, market)
    base = dict(research_key=key, dataset=None, items=[], reason=None)
    if key is None:
        return dict(base, reason='NOT_CN_LISTED')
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
