"""Local-only price comparisons and follow-up checks. No network fallback."""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from statistics import median

from sqlalchemy import text

import market_reference
import official_market_data
import pit_lake
import research_evidence

SHANGHAI = timezone(timedelta(hours=8))


def now_cn():
    return datetime.now(SHANGHAI)


def eligible_prices(rows, cutoff, symbol):
    prices = {}
    for row in rows:
        if row.get('synthetic') or row.get('instrument') not in (symbol, None):
            continue
        try:
            day = date.fromisoformat(str(row['date'])[:10])
            stamp = datetime.fromisoformat(str(row['available_at']).replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=SHANGHAI)
            close = float(row['close'])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if day > cutoff.date() or stamp > cutoff or stamp.astimezone(SHANGHAI).date() < day:
            continue
        if math.isfinite(close) and close > 0:
            prices[day.isoformat()] = close
    return prices


def prices_for(symbol, cutoff):
    if not symbol:
        return {}
    path = pit_lake.bars_path(symbol)
    if not path.is_file():
        return {}
    import pyarrow.parquet as pq
    try:
        table = pq.read_table(path)
        return eligible_prices(table.to_pylist(), cutoff, symbol)
    except (ValueError, OSError):
        return {}


def align(rows, periods):
    """Use a common calendar. Do not silently shorten the requested interval."""
    candidates = [r for r in rows if len(r['prices']) >= periods + 1]
    for row in rows:
        row['last'] = max(row['prices'], default=None)
    common = sorted(set.intersection(*(set(r['prices']) for r in candidates))) if len(candidates) >= 2 else []
    window = common[-periods-1:] if len(common) > periods else []
    for row in rows:
        prices = row.pop('prices')
        row['metrics'] = None
        if not window or len(prices) <= periods:
            continue
        bars = [dict(date=d, close=prices[d]) for d in window]
        summary = research_evidence.quantitative_summary(bars)
        row['metrics'] = dict(change=summary['period_return'], drawdown=summary['max_drawdown'],
                              close=summary['latest_close'])
        row['sha256'] = hashlib.sha256(json.dumps(bars, sort_keys=True).encode()).hexdigest()
    return window


def summarize(rows):
    values = [r['metrics']['change'] for r in rows if r['metrics']]
    if not values:
        return None
    return dict(count=len(values), positive=sum(v > 0 for v in values),
                median=median(values) if len(values) > 1 else None)


def compare(db, space, ids, day, periods):
    cutoff = min(now_cn(), datetime.combine(day, datetime.max.time(), SHANGHAI))
    instruments = db.execute(text("""SELECT id, exchange, local_symbol, name, industry
        FROM instruments WHERE workspace_id=:space AND id=ANY(CAST(:ids AS uuid[]))
        AND asset_type='stock' AND currency='CNY'"""), dict(space=space, ids=ids)).all()
    if len(instruments) != len(ids):
        return None
    lookup = official_market_data.build_sw_lookup(official_market_data.load_sw_history())
    rows = []
    for inst in instruments:
        symbol = market_reference.lake_instrument_id(inst.exchange, inst.local_symbol)
        if not symbol:
            return None
        _, exchange, code = symbol.split(':')
        industry = lookup(code, day.isoformat())
        rows.append(dict(id=str(inst.id), name=inst.name, code=f'{code}.{exchange}',
                         industry=industry or inst.industry or None,
                         industry_basis='sw_history' if industry else 'catalog',
                         prices=prices_for(symbol, cutoff)))
    if len({r['code'] for r in rows}) != len(rows):
        return None
    rows.sort(key=lambda r: r['code'])
    dates = align(rows, periods)
    summary = summarize(rows)
    groups = {}
    for row in rows:
        if not row['metrics']:
            continue
        if row['industry']:
            groups.setdefault((row['industry_basis'], row['industry']), []).append(row)
        row['metrics']['relative'] = row['metrics']['change'] - summary['median']
    industries = [dict(basis=basis, industry=name, **summarize(group))
                  for (basis, name), group in sorted(groups.items())]
    return dict(as_of=day.isoformat(), dates=dates, periods=periods, items=rows,
                summary=summary, industries=industries, source='pit_lake', price_basis='raw')


def review(db, space, user, instrument):
    row = db.execute(text("""SELECT i.exchange, i.local_symbol,
            (SELECT max(a.inputs->>'as_of') FROM analysis_runs a JOIN tasks t ON t.id=a.task_id
             WHERE t.workspace_id=:space AND t.owner_id=:owner AND t.operation='analysis'
             AND t.status='succeeded' AND a.inputs->>'mode'='deepseek_live'
             AND a.inputs->>'instrument_id'=CAST(:instrument AS text)) AS baseline
        FROM research_tracking w JOIN instruments i ON i.workspace_id=w.workspace_id AND i.id=w.instrument_id
        WHERE w.workspace_id=:space AND w.user_id=:owner AND w.instrument_id=:instrument"""),
        dict(space=space, owner=user, instrument=instrument)).first()
    if not row:
        return None
    clock = now_cn()
    symbol = market_reference.lake_instrument_id(row.exchange, row.local_symbol)
    prices = prices_for(symbol, clock)
    latest = max(prices, default=None)
    filings = research_evidence.lake_disclosures(
        dict(market=row.exchange, local_symbol=row.local_symbol), clock.date().isoformat(), 4)
    disclosure = max((f['disclosed_at'] for f in filings), default=None)
    previous = max((d for d in prices if row.baseline and d <= row.baseline), default=None)
    change = prices[latest] / prices[previous] - 1 if previous and latest > row.baseline else None
    return dict(baseline=row.baseline, latest=latest, disclosure=disclosure,
                previous=previous, change=change, checked_at=clock.isoformat())


def fingerprint(report):
    inputs = [report['as_of'], report['periods'],
              [(row['id'], row.get('sha256')) for row in report['items']]]
    return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()


def validate_leaders(report, horizon):
    """Evaluate a fixed relative-strength hypothesis without changing sample membership."""
    eligible = [r for r in report['items'] if r['metrics']]
    if len(eligible) < 2:
        return dict(status='insufficient')
    baseline = report['summary']['median']
    leaders = {r['id'] for r in eligible if r['metrics']['change'] > baseline}
    if not leaders:
        return dict(status='tied')
    now = now_cn()
    future = {}
    for row in eligible:
        code, market = row['code'].split('.')
        future[row['id']] = {d: p for d, p in prices_for(f'CN:{market}:{code}', now).items()
                             if d > report['as_of']}
    sessions = sorted(set.intersection(*(set(prices) for prices in future.values())))
    # The first subsequent shared close is the reference, not the close used for selection.
    if len(sessions) < horizon + 1:
        return dict(status='incomplete', available=len(sessions), required=horizon + 1)
    start, end = sessions[0], sessions[horizon]
    values = []
    for row in eligible:
        prices = future[row['id']]
        values.append(dict(code=row['code'], leader=row['id'] in leaders,
                           before=row['metrics']['change'], after=prices[end] / prices[start] - 1,
                           first=prices[start], last=prices[end]))
    leader_return = sum(v['after'] for v in values if v['leader']) / len(leaders)
    sample_return = sum(v['after'] for v in values) / len(values)
    return dict(status='ok', start=start, end=end, items=values,
                leader_return=leader_return, sample_return=sample_return,
                spread=leader_return - sample_return)


def industry_catalog(db, space, day, industry=None, basis='sw_history'):
    """Local workspace membership. Never backfill a historical SW group with current labels."""
    lookup = official_market_data.build_sw_lookup(official_market_data.load_sw_history())
    groups = {}
    members = []
    for row in db.execute(text("""SELECT id, exchange, local_symbol, name, industry
            FROM instruments WHERE workspace_id=:space AND asset_type='stock' AND currency='CNY'
            ORDER BY local_symbol, exchange, id"""), dict(space=space)):
        symbol = market_reference.lake_instrument_id(row.exchange, row.local_symbol)
        if not symbol:
            continue
        historical = lookup(row.local_symbol, day.isoformat())
        classification = 'sw_history' if historical else 'catalog'
        name = historical or row.industry
        if not name or not name.strip():
            continue
        key = (classification, name)
        groups[key] = groups.get(key, 0) + 1
        if industry == name and basis == classification:
            members.append(dict(instrument_id=str(row.id), local_symbol=row.local_symbol,
                                name=row.name, market=symbol.split(':')[1]))
    return dict(as_of=day.isoformat(), members=members,
                groups=[dict(basis=b, industry=n, count=count)
                        for (b, n), count in sorted(groups.items(), key=lambda x: (-x[1], x[0]))])


def freeze_comparison(db, space, body):
    """Bind every comparison to the previewed price sample, never its forward validation."""
    import pyarrow.parquet as pq
    from analysis_prechecks import AdmissionError
    request = body.comparison
    ids = request.instruments
    if (body.instrument_id not in ids or len(ids) != len(set(ids)) or body.as_of > now_cn().date()
            or body.workflow_version_id != 'offline-evidence-v2' or body.dataset_version_id
            or body.focus != 'general'):
        raise AdmissionError('ANALYSIS_PRECHECK_MISMATCH')
    report = compare(db, space, ids, body.as_of, request.periods)
    if (not report or not report['dates'] or fingerprint(report) != request.fingerprint
            or any(not item['metrics'] for item in report['items'])):
        raise AdmissionError('ANALYSIS_SOURCE_CHANGED')
    primary = next(item for item in report['items'] if item['id'] == str(body.instrument_id))
    code, market = primary['code'].split('.')
    symbol = f'CN:{market}:{code}'
    cutoff = min(now_cn(), datetime.combine(body.as_of, datetime.max.time(), SHANGHAI))
    bars = []
    dates = set(report['dates'])
    for row in pq.read_table(pit_lake.bars_path(symbol)).to_pylist():
        day = str(row.get('date'))[:10]
        if day not in dates or not eligible_prices([row], cutoff, symbol):
            continue
        bar = dict(date=day, instrument_id=symbol, close=float(row['close']))
        for key in ('open', 'high', 'low'):
            value = row.get(key)
            if not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                raise AdmissionError('ANALYSIS_INPUT_MISSING')
            bar[key] = float(value)
        volume = row.get('volume_shares', row.get('volume'))
        if isinstance(volume, (int, float)) and math.isfinite(volume):
            bar['volume'] = volume
        bars.append(bar)
    bars.sort(key=lambda bar: bar['date'])
    closes = [dict(date=b['date'], close=b['close']) for b in bars]
    if hashlib.sha256(json.dumps(closes, sort_keys=True).encode()).hexdigest() != primary['sha256']:
        raise AdmissionError('ANALYSIS_SOURCE_CHANGED')
    peers = dict(primary=primary['code'], start=report['dates'][0], end=report['dates'][-1],
                 periods=request.periods, price_basis='raw', summary=report['summary'],
                 items=[dict(code=item['code'], **item['metrics']) for item in report['items']])
    return dict(kind='single_stock', instrument=symbol, as_of=peers['end'], price_basis='raw',
                bars=bars, quantitative_summary=research_evidence.quantitative_summary(bars),
                peer_comparison=peers, language=body.language)
