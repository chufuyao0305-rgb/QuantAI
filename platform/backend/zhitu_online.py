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

def request(basis, start, end, token):
    url = 'https://api.zhituapi.com/hs/history/000001.SZ/d/' + basis + '?' + urlencode(dict(token=token,st=start.strftime('%Y%m%d'),et=end.strftime('%Y%m%d'),limit=8))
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

def _prepare(start,end,reserve,fetch=request):
    token=os.environ.get('ZHITU_API_TOKEN','').strip()
    if not token: raise snapshots.InvalidSample('ONLINE_TOKEN_MISSING')
    payloads={}; hashes={}; fetched={}
    for basis in ('n','br'):
        reserve()
        payloads[basis],hashes[basis]=fetch(basis,start,end,token)
        fetched[basis]=datetime.now(timezone.utc).isoformat()
    normalized={}
    for basis,payload in payloads.items():
        if not isinstance(payload,list) or not 1<=len(payload)<=14: raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
        rows={}
        for row in payload:
            day=date.fromisoformat(row['t'])
            if day in rows or not start<=day<=end or type(row.get('sf')) not in (int,float) or row.get('sf')!=0: raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
            values=[row[k] for k in ('o','h','l','c','pc','v','a')]
            if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in values): raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
            if not row['l'] <= min(row['o'], row['c']) <= max(row['o'], row['c']) <= row['h']:
                raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED')
            rows[day]=row
        normalized[basis]=rows
    left,right=normalized['n'],normalized['br']
    if left.keys()!=right.keys(): raise snapshots.InvalidSample('ONLINE_ALIGNMENT_FAILED')
    scales=[scale for scale in (1,100) if all(r['l']<=r['a']/(r['v']*scale)<=r['h'] for r in left.values())]
    if len(scales)!=1: raise snapshots.InvalidSample('ONLINE_UNIT_UNKNOWN')
    scale=scales[0]; rows=[]
    # Validate the entire response before retaining the eight most recent dates.
    for day in sorted(left):
        a,b=left[day],right[day]
        if a['v']!=b['v'] or a['a']!=b['a'] or not float(a['v']*scale).is_integer(): raise snapshots.InvalidSample('ONLINE_ALIGNMENT_FAILED')
        item=dict(date=datetime.combine(day,datetime.min.time()),market_instrument_id='CN:SZ:000001',source_volume=a['v'],volume_shares=int(a['v']*scale),amount_cny=a['a'])
        for basis,row in (('raw',a),('br',b)):
            for key,name in dict(o='open',h='high',l='low',c='close',pc='previous_close').items(): item[basis+'_'+name]=row[key]
        rows.append(item)
    rows = rows[-8:]
    import pyarrow as pa
    import pyarrow.parquet as pq
    out=pa.BufferOutputStream(); pq.write_table(pa.Table.from_pylist(rows),out); data=out.getvalue().to_pybytes()
    first,last=snapshots.validate(data,'CN:SZ:000001',scale,len(rows))
    meta=dict(schema_version=1,source_id='zhitu',instrument='CN:SZ:000001',currency='CNY',price_basis=['raw','br'],volume_unit='shares',source_multiplier=scale,unit_evidence='sample_inferred',start_date=first,end_date=last,rows=len(rows),sha256=snapshots.digest(data),size_bytes=len(data),available_at=None,backtest_allowed=False,restrictions=['personal_only','volume_unit_inferred_from_this_sample','no_backtest'],provenance=dict(capture=dict(provider_code='000001.SZ',window=dict(start=start.isoformat(),end=end.isoformat()),responses={basis:dict(sha256=hashes[basis],fetched_at=fetched[basis]) for basis in hashes})))
    return data,snapshots.encode(meta)


def prepare(start,end,reserve,fetch=request):
    try:
        return _prepare(start,end,reserve,fetch)
    except snapshots.InvalidSample:
        raise
    except (ValueError,KeyError,TypeError,OverflowError,AttributeError):
        raise snapshots.InvalidSample('ONLINE_RESPONSE_REJECTED') from None
