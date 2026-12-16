"""Bounded manual daily history provider. No retries or redirects."""
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import math
import os
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
import snapshots

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise snapshots.InvalidSample('ONLINE_REDIRECT')

def request(basis, start, end, token, *, provider_code=None):
    code = provider_code or snapshots.DEFAULT_ZHITU_CODE
    snapshots.zhitu_identity(code)
    limit = snapshots.MAX_HISTORY_DAYS if provider_code else 8
    query = urlencode(dict(token=token, st=start.strftime('%Y%m%d'), et=end.strftime('%Y%m%d'), limit=limit))
    url = f'https://api.zhituapi.com/hs/history/{code}/d/{basis}?{query}'
    try:
        with build_opener(NoRedirect()).open(Request(url,headers={'Accept':'application/json'}),timeout=20) as response:
            raw=response.read(4*1024*1024+1)
    except snapshots.InvalidSample:
        raise
    except Exception:
        raise snapshots.InvalidSample('ONLINE_NETWORK_FAILED') from None
    if len(raw)>4*1024*1024 or token.lower().encode() in raw.lower():
        raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
    try: payload=json.loads(raw)
    except (ValueError,UnicodeError): raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED') from None
    if token.lower() in json.dumps(payload,ensure_ascii=False).lower():
        raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
    if not isinstance(payload,list):
        raise snapshots.InvalidSample('ONLINE_PROVIDER_ERROR')
    # Preserve credential-checked responses locally so failures can be replayed offline.
    from pathlib import Path
    root=Path(os.environ.get('QUANTAI_ONLINE_CAPTURE_ROOT',str(snapshots.BASE/'zhitu-online-captures')))
    root.mkdir(parents=True,exist_ok=True)
    digest=sha256(raw).hexdigest()
    (root/(digest+'.json')).write_bytes(raw)
    return payload,digest

def _fetch_window(start, end, reserve, fetch, provider_code):
    token = os.environ.get('ZHITU_API_TOKEN', '').strip()
    if not token: raise snapshots.InvalidSample('ONLINE_TOKEN_MISSING')
    payloads = {}; hashes = {}; fetched = {}
    options = {'provider_code': provider_code} if provider_code is not None else {}
    row_limit = (end - start).days + 1 if provider_code is not None else 14
    instrument, _, _ = snapshots.zhitu_identity(provider_code or snapshots.DEFAULT_ZHITU_CODE)
    for basis in ('n', 'br'):
        reserve()
        payloads[basis], hashes[basis] = fetch(basis, start, end, token, **options)
        fetched[basis] = datetime.now(timezone.utc).isoformat()
    normalized = {}
    for basis, payload in payloads.items():
        if not isinstance(payload, list) or not 1 <= len(payload) <= row_limit: raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
        rows = {}
        for row in payload:
            day = date.fromisoformat(row['t'])
            if day in rows or not start <= day <= end or type(row.get('sf')) not in (int, float) or row.get('sf') != 0:
                raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
            values = [row[k] for k in ('o', 'h', 'l', 'c', 'pc', 'v', 'a')]
            if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in values):
                raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
            if not row['l'] <= min(row['o'], row['c']) <= max(row['o'], row['c']) <= row['h']:
                raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
            rows[day] = row
        normalized[basis] = rows
    left, right = normalized['n'], normalized['br']
    if left.keys() != right.keys(): raise snapshots.InvalidSample('ONLINE_ALIGNMENT_FAILED')
    scales = [scale for scale in (1, 100) if all(r['l'] <= r['a']/(r['v']*scale) <= r['h'] for r in left.values())]
    if len(scales) != 1: raise snapshots.InvalidSample('ONLINE_UNIT_UNKNOWN')
    scale = scales[0]; items = []
    for day in sorted(left):
        a, b = left[day], right[day]
        if a['v'] != b['v'] or a['a'] != b['a'] or not float(a['v']*scale).is_integer():
            raise snapshots.InvalidSample('ONLINE_ALIGNMENT_FAILED')
        item = dict(date=datetime.combine(day, datetime.min.time()), market_instrument_id=instrument,
                    source_volume=a['v'], volume_shares=int(a['v']*scale), amount_cny=a['a'])
        for basis, row in (('raw', a), ('br', b)):
            for key, name in dict(o='open', h='high', l='low', c='close', pc='previous_close').items():
                item[basis+'_'+name] = row[key]
        items.append(item)
    return items, scale, hashes, fetched


def _read_items(data):
    import pyarrow as pa
    import pyarrow.parquet as pq
    return pq.read_table(pa.BufferReader(data), use_threads=False).to_pylist()


def _build(items, scale, hashes, fetched, window_start, window_end, merged=False, base_sha256=None,
           provider_code=snapshots.DEFAULT_ZHITU_CODE):
    import pyarrow as pa
    import pyarrow.parquet as pq
    out = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(items), out)
    data = out.getvalue().to_pybytes()
    instrument, _, _ = snapshots.zhitu_identity(provider_code)
    first, last = snapshots.validate(data, instrument, scale, len(items))
    capture = dict(provider_code=provider_code,
                   window=dict(start=window_start.isoformat(), end=window_end.isoformat()),
                   responses={basis: dict(sha256=hashes[basis], fetched_at=fetched[basis]) for basis in hashes})
    if merged:
        capture['merged'] = True
        capture['base_sha256'] = base_sha256
    meta = dict(schema_version=1, source_id='zhitu', instrument=instrument, currency='CNY',
                price_basis=['raw', 'br'], volume_unit='shares', source_multiplier=scale,
                unit_evidence='sample_inferred', start_date=first, end_date=last, rows=len(items),
                sha256=snapshots.digest(data), size_bytes=len(data), available_at=None, backtest_allowed=False,
                restrictions=['personal_only', 'volume_unit_inferred_from_this_sample', 'no_backtest'],
                provenance=dict(capture=capture))
    return data, snapshots.encode(meta)


def _prepare(start, end, reserve, fetch, existing, provider_code):
    if provider_code is not None and not 0 <= (end - start).days < snapshots.MAX_HISTORY_DAYS:
        raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
    items, scale, hashes, fetched = _fetch_window(start, end, reserve, fetch, provider_code)
    if provider_code is not None:
        return _build(items, scale, hashes, fetched, start, end, provider_code=provider_code)
    if existing is not None:
        existing_manifest, existing_data = existing
        if existing_manifest.get('source_multiplier') != scale:
            raise snapshots.InvalidSample('ONLINE_UNIT_MISMATCH')
        by_date = {row['date'].date(): row for row in _read_items(existing_data)}
        for row in items:
            by_date.setdefault(row['date'].date(), row)
        items = [by_date[day] for day in sorted(by_date)]
        window_start = min(date.fromisoformat(existing_manifest['start_date']), start)
        window_end = max(date.fromisoformat(existing_manifest['end_date']), end)
        return _build(items, scale, hashes, fetched, window_start, window_end, merged=True,
                      base_sha256=existing_manifest['sha256'])
    # A fresh single-window refresh retains the most recent eight observations.
    return _build(items[-8:], scale, hashes, fetched, start, end)


def prepare(start, end, reserve, fetch=None, existing=None, *, provider_code=None):
    try:
        return _prepare(start, end, reserve, fetch or request, existing, provider_code)
    except snapshots.InvalidSample:
        raise
    except snapshots.InvalidSample:
        raise
    except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
        raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED') from None
