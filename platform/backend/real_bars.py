"""Recorded real A-share daily bars for checks and browser suites that must not use synthetic prices.

`python real_bars.py record` refreshes the fixture through the same public fetchers the PIT sync uses.
"""
import json
import sys
from datetime import date
from pathlib import Path

FIXTURE = Path(__file__).parent / 'fixtures' / 'real_daily_bars.json'
START, END = date(2024, 7, 1), date(2024, 12, 31)
UNIVERSE = {
    '600519.SH': ('贵州茅台', '白酒', date(2001, 8, 27)),
    '000001.SZ': ('平安银行', '银行', date(1991, 4, 3)),
    '601318.SH': ('中国平安', '保险', date(2007, 3, 1)),
    '000858.SZ': ('五粮液', '白酒', date(1998, 4, 27)),
    '600036.SH': ('招商银行', '银行', date(2002, 4, 9)),
}


def record():
    import pit_data
    import snapshots
    out = dict(source='tencent_public_daily+sina_adjust_factors', start=START.isoformat(), end=END.isoformat(),
               recorded_at=date.today().isoformat(), instruments={})
    for code, (name, industry, listed) in UNIVERSE.items():
        instrument, _, _ = snapshots.zhitu_identity(code)
        bars = pit_data.daily(code, START, END, lambda: None)
        factors = pit_data.adjust_factors(code, lambda: None)
        factors = {kind: [f for f in rows if str(f['date'])[:10] <= END.isoformat()] for kind, rows in factors.items()}
        out['instruments'][instrument] = dict(code=code, name=name, industry=industry, listing_date=listed.isoformat(),
                                              bars=bars, factors=factors)
    FIXTURE.parent.mkdir(exist_ok=True)
    FIXTURE.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    return out


def load():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def training_rows(sessions):
    """Raw-basis rows for the first `sessions` recorded sessions of every instrument, in trainer input shape."""
    data = load()
    days = sorted({bar['date'] for entry in data['instruments'].values() for bar in entry['bars']})[:sessions]
    keep = set(days)
    return [dict(instrument_id=bar['instrument'], date=bar['date'], open=bar['open'], high=bar['high'], low=bar['low'],
                 close=bar['close'], volume=bar['volume_shares'], factor=1.0)
            for entry in data['instruments'].values() for bar in entry['bars'] if bar['date'] in keep]


def pit_dataset(db, space, instruments=None, start=None, sessions=None):
    """Store the recorded bars from `start` on as a PIT dataset in `space`; returns (pit_dataset_id, session_count)."""
    import pit_data
    data = load()
    start = start or date.fromisoformat(data['start'])
    chosen = {k: v for k, v in data['instruments'].items() if instruments is None or k in instruments}
    bars = [bar for entry in chosen.values() for bar in entry['bars'] if bar['date'] >= start.isoformat()]
    universe = [dict(instrument_id=k, listing_date=date.fromisoformat(v['listing_date'])) for k, v in chosen.items()]
    end = date.fromisoformat(data['end'])
    if sessions:
        end = date.fromisoformat(sorted({bar['date'] for bar in bars})[sessions-1])
        bars = [bar for bar in bars if bar['date'] <= end.isoformat()]
    prepared = pit_data.build(bars, [], universe, start, end,
                              {k: v['factors'] for k, v in chosen.items()}, requests_used=0,
                              captured_at=data.get('recorded_at'))
    sessions = len({str(bar['date'])[:10] for bar in bars})
    return pit_data.store(db, space, prepared), sessions


def seed_lake(db, spaces):
    """Write the recorded bars into the PIT lake and register them in each workspace's catalog."""
    import market_reference
    import pit_lake
    data = load()
    meta_dir = pit_lake.lake_root() / 'meta'
    meta_dir.mkdir(parents=True, exist_ok=True)
    meta = {k: dict(name=v['name'], industry=v['industry']) for k, v in data['instruments'].items()}
    (meta_dir / '_market_meta.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
    for instrument, entry in data['instruments'].items():
        pit_lake.merge_bars(instrument, entry['bars'], date.fromisoformat(data['start']), date.fromisoformat(data['end']))
    for space in spaces:
        market_reference.sync_catalog(db, space, source='lake')


if __name__ == '__main__' and sys.argv[1:] == ['record']:
    result = record()
    print({k: len(v['bars']) for k, v in result['instruments'].items()})
