"""Immutable multi-security dataset definitions (verified real PIT A-share datasets)."""
from hashlib import sha256
import json
import math
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from engines.feature_contract import FACTOR_SPEC
import pit_backtest

FIELDS = ['open', 'high', 'low', 'close', 'volume', 'factor']


class Dataset(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal['pit_real']
    config: dict

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid dataset name')
        return value

    @model_validator(mode='after')
    def clean_config(self):
        value = self.config
        if set(value) - {'pit_dataset_id', 'prefer_adjust'}:
            raise ValueError('Unexpected PIT configuration')
        raw_id = value.get('pit_dataset_id')
        try:
            pit_id = str(UUID(str(raw_id)))
        except (ValueError, TypeError) as error:
            raise ValueError('pit_dataset_id must be a valid UUID') from error
        prefer = value.get('prefer_adjust', 'hfq')
        if prefer not in ('hfq', 'qfq', 'raw'):
            raise ValueError('prefer_adjust must be hfq, qfq or raw')
        self.config = dict(pit_dataset_id=pit_id, prefer_adjust=prefer)
        return self

def _price_source(dataset):
    manifest = dataset['manifest']
    capture = manifest.get('provenance', {}).get('capture', {})
    if (manifest.get('price_source') != 'tencent_public_scraped' or not manifest.get('backtest_allowed')
            or manifest.get('synthetic') or not dataset['bars']):
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    if capture.get('requests_used', 0) > 0:
        return 'tencent_public_scraped'
    if capture.get('cache_hits', 0) > 0:
        return 'tencent_cache'
    # Zero-request recordings must match the locally archived exchange dates and OHLCV.
    import real_bars
    archive = real_bars.load()
    saved = {(r['instrument'],r['date']):r for item in archive['instruments'].values() for r in item['bars']}
    for bar in dataset['bars']:
        recorded = saved.get((bar['instrument'],bar['date']))
        if not recorded or any(float(bar[k]) != float(recorded[k]) for k in ('open','high','low','close','volume_shares')):
            raise ValueError('UNVERIFIED_OFFLINE_BARS')
    if manifest.get('adjust_factors') != {k:archive['instruments'][k]['factors'] for k in dataset['universe'] if k in archive['instruments']}:
        raise ValueError('UNVERIFIED_OFFLINE_ADJUSTMENTS')
    return 'recorded_tencent'


def _dense_pit_bars(dataset, prefer_adjust='hfq'):
    """Build dense, survivorship-filtered, causally adjusted OHLCV rows for Qlib training."""
    adj_bars, price_basis = pit_backtest.prepare_bars(dataset, prefer_adjust=prefer_adjust)
    dates = sorted({str(b['date'])[:10] for b in adj_bars})
    symbols = sorted(dataset['universe'])
    if not symbols or any(not re.fullmatch(r'CN:(SH|SZ|BJ):[0-9]{6}', s) for s in symbols):
        raise ValueError('REAL_A_SHARE_REQUIRED')
    rows = []
    seen = set()
    for bar in adj_bars:
        key = (bar['instrument_id'], str(bar['date'])[:10])
        prices = {k:float(bar[k]) for k in ('open','high','low','close')}
        volume = float(bar.get('volume') or 0)
        if (key in seen or key[0] not in dataset['universe'] or not volume.is_integer() or volume <= 0
                or any(not math.isfinite(v) or v <= 0 for v in prices.values())):
            raise ValueError('PIT_BAR_INVALID')
        seen.add(key)
        rows.append(dict(instrument_id=key[0], date=key[1], **prices, volume=int(volume), factor=1.0))
    if len(seen) != len(symbols)*len(dates):
        raise ValueError('INCOMPLETE_PIT_PANEL')
    rows.sort(key=lambda b:(b['instrument_id'],b['date']))
    return rows, symbols, dates, price_basis


def load_pit_bars_for_training(db, space, dataset):
    """Load dense adjusted OHLCV rows for a registered `pit_real` dataset."""
    cfg = dataset['config']
    raw = pit_backtest.load(db, space, cfg['pit_dataset_id'])
    _price_source(raw)
    rows, _, _, _ = _dense_pit_bars(raw, prefer_adjust=cfg.get('prefer_adjust', 'hfq'))
    return rows


def serialize(row):
    if row.kind != 'pit_real':
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    spec = row.factor_spec
    # Older PIT datasets shared a factor name with the retired generator.
    # Only upgrade provenance labels when the entire calculation is unchanged.
    if dict(spec, name=FACTOR_SPEC['name'], source=FACTOR_SPEC['source']) == FACTOR_SPEC:
        spec = FACTOR_SPEC
    return dict(id=str(row.id), name=row.name, kind=row.kind, config=row.config,
                fields=FIELDS, volume_unit='shares', currency='CNY',
                synthetic=False,
                restrictions=['point_in_time_bounded', 'not_investment_advice'],
                input_hash=row.input_hash, created_at=row.created_at.isoformat(),
                version_id=str(row.id), factor_spec=spec,
                factor_version=sha256(json.dumps(spec, sort_keys=True, separators=(',', ':')).encode()).hexdigest())


def create(db, space, user, body):
    values = dict(body.model_dump(), factor_spec=FACTOR_SPEC)
    if body.kind == 'pit_real':
        pit_id = values['config']['pit_dataset_id']
        prefer = values['config'].get('prefer_adjust', 'hfq')
        raw = pit_backtest.load(db, space, pit_id)
        source = _price_source(raw)
        _, symbols, dates, price_basis = _dense_pit_bars(raw, prefer_adjust=prefer)
        if len(symbols) < 2 or len(dates) < 20:
            raise ValueError('PIT_DATASET_TOO_SMALL')
        values['config'] = dict(
            pit_dataset_id=pit_id, price_source=source, start_date=dates[0], end_date=dates[-1],
            prefer_adjust=prefer,
            price_basis=price_basis,
            securities=len(symbols),
            sessions=len(dates),
            seed=0,
        )
    fingerprint = sha256(json.dumps(values, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    params = dict(space=space, user=user, name=values['name'], kind=values['kind'],
                  config=json.dumps(values['config']), fingerprint=fingerprint, factor=json.dumps(FACTOR_SPEC))
    row = db.execute(text("""INSERT INTO datasets
        (workspace_id,created_by,name,kind,config,input_hash,factor_spec)
        VALUES (:space,:user,:name,:kind,CAST(:config AS jsonb),:fingerprint,CAST(:factor AS jsonb))
        ON CONFLICT (workspace_id,input_hash) DO NOTHING RETURNING *"""), params).first()
    created = row is not None
    if row is None:
        row = db.execute(text('SELECT * FROM datasets WHERE workspace_id=:space AND input_hash=:fingerprint'),
                         params).one()
    return serialize(row), created


def read(db, space):
    return [serialize(row) for row in db.execute(text(
        'SELECT * FROM quant_pit_datasets WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'),
        dict(space=space))]


def get(db, space, dataset_id):
    row = db.execute(text('SELECT * FROM quant_pit_datasets WHERE workspace_id=:space AND id=:id'),
                     dict(space=space, id=dataset_id)).first()
    return serialize(row) if row else None
