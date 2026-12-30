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
import source_verify
import dataset_quality
import exchange_calendar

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


def _halt_evidence(dataset):
    rows = []
    for bar in dataset.get('bars') or []:
        if str(bar.get('tradestatus', '')) == '0':
            rows.append(bar)
    for row in dataset.get('valuations') or []:
        if row.get('trading') is False:
            rows.append(dict(instrument=row.get('instrument'), date=row.get('date'),
                             tradestatus='0', source='baostock.tradestatus'))
    return rows


def _price_source(dataset):
    record = source_verify.require(dataset)
    return source_verify.price_source_label(record)


def _dense_pit_bars(dataset, prefer_adjust='hfq'):
    """Build dense, survivorship-filtered, causally adjusted OHLCV rows for Qlib training."""
    quality = dataset_quality.classify_dataset(dataset, halt_evidence=_halt_evidence(dataset),
                                               filings=dataset.get('fundamentals'))
    dataset_quality.require_complete(quality, 'train')
    tradable = dataset_quality.tradable_bars(dataset, quality)
    adj_bars, price_basis = pit_backtest.prepare_bars(dict(dataset, bars=tradable), prefer_adjust=prefer_adjust)
    dates = sorted({str(b['date'])[:10] for b in adj_bars})
    symbols = sorted(dataset['universe'])
    if not symbols or any(not re.fullmatch(r'CN:(SH|SZ|BJ):[0-9]{6}', s) for s in symbols):
        raise ValueError('REAL_A_SHARE_REQUIRED')
    rows = []
    seen = set()
    halted = {(h['instrument_id'], h['date']) for h in quality.get('halt_days') or []}
    for bar in adj_bars:
        key = (bar['instrument_id'], str(bar['date'])[:10])
        if key in halted:
            continue
        prices = {k: float(bar[k]) for k in ('open', 'high', 'low', 'close')}
        volume = float(bar.get('volume') or 0)
        if (key in seen or key[0] not in dataset['universe'] or not volume.is_integer() or volume <= 0
                or any(not math.isfinite(v) or v <= 0 for v in prices.values())):
            raise ValueError('PIT_BAR_INVALID')
        seen.add(key)
        rows.append(dict(instrument_id=key[0], date=key[1], **prices, volume=int(volume), factor=1.0))
    if quality['status'] != dataset_quality.STATUS_READY or len(seen) != len(symbols) * len(dates):
        raise ValueError('INCOMPLETE_PIT_PANEL')
    rows.sort(key=lambda b: (b['instrument_id'], b['date']))
    return rows, symbols, dates, price_basis


def inspect(db, space, pit_id, prefer_adjust='hfq'):
    raw = pit_backtest.load(db, space, pit_id)
    verification = source_verify.verify(raw, workspace_id=space, expected_workspace=space)
    quality = dataset_quality.classify_dataset(raw, halt_evidence=_halt_evidence(raw),
                                               filings=raw.get('fundamentals'))
    if not verification['verified']:
        quality = dict(quality, status=dataset_quality.STATUS_BLOCKED,
                       allowed_operations=list(dataset_quality.ALLOWED[dataset_quality.STATUS_BLOCKED]),
                       reasons=sorted(set((quality.get('reasons') or []) + verification['reasons'])))
    try:
        calendar = exchange_calendar.coverage(
            raw['manifest'].get('start_date'), raw['manifest'].get('end_date'))
    except ValueError as error:
        calendar = dict(verified=False, reason=str(error))
    return raw, verification, quality, calendar


def load_pit_bars_for_training(db, space, dataset):
    """Load dense adjusted OHLCV rows for a registered `pit_real` dataset."""
    cfg = dataset['config']
    raw, verification, quality, _ = inspect(db, space, cfg['pit_dataset_id'], cfg.get('prefer_adjust', 'hfq'))
    if not verification['verified']:
        raise ValueError(verification['reasons'][0] if verification['reasons'] else 'REAL_PIT_SOURCE_REQUIRED')
    dataset_quality.require_complete(quality, 'train')
    rows, _, _, _ = _dense_pit_bars(raw, prefer_adjust=cfg.get('prefer_adjust', 'hfq'))
    return rows


def serialize(row, verification=None, quality=None, calendar=None):
    if row.kind != 'pit_real':
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    spec = row.factor_spec
    if dict(spec, name=FACTOR_SPEC['name'], source=FACTOR_SPEC['source']) == FACTOR_SPEC:
        spec = FACTOR_SPEC
    config = dict(row.config)
    payload = dict(id=str(row.id), name=row.name, kind=row.kind, config=config,
                   fields=FIELDS, volume_unit='shares', currency='CNY',
                   synthetic=False,
                   restrictions=['point_in_time_bounded', 'not_investment_advice'],
                   input_hash=row.input_hash, created_at=row.created_at.isoformat(),
                   version_id=str(row.id), factor_spec=spec,
                   factor_version=sha256(json.dumps(spec, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
    if verification is not None:
        payload['verification'] = verification
    if quality is not None:
        payload['quality'] = quality
    if calendar is not None:
        payload['calendar'] = calendar
    return payload


def _enrich(db, space, row):
    try:
        _, verification, quality, calendar = inspect(db, space, row.config['pit_dataset_id'],
                                                     row.config.get('prefer_adjust', 'hfq'))
    except (ValueError, OSError, KeyError) as error:
        verification = dict(verified=False, reasons=[str(error) or 'SOURCE_PROOF_MISSING'])
        quality = dict(status=dataset_quality.STATUS_BLOCKED, reasons=[str(error)],
                       allowed_operations=['inspect_quality'], suggestions=['保留原始记录并隔离出研究入口。'])
        calendar = dict(verified=False, reason=str(error))
    return serialize(row, verification, quality, calendar)


def create(db, space, user, body):
    values = dict(body.model_dump(), factor_spec=FACTOR_SPEC)
    if body.kind == 'pit_real':
        pit_id = values['config']['pit_dataset_id']
        prefer = values['config'].get('prefer_adjust', 'hfq')
        raw, verification, quality, calendar = inspect(db, space, pit_id, prefer)
        if body.config.get('verified') is True:
            raise ValueError('CLIENT_VERIFICATION_FORBIDDEN')
        source_verify.require(raw, workspace_id=space, expected_workspace=space)
        if quality['status'] == dataset_quality.STATUS_BLOCKED:
            raise ValueError(quality['reasons'][0] if quality['reasons'] else 'DATASET_QUALITY_BLOCKED')
        source = source_verify.price_source_label(verification)
        if quality['status'] == dataset_quality.STATUS_READY:
            _, symbols, dates, price_basis = _dense_pit_bars(raw, prefer_adjust=prefer)
        else:
            symbols = sorted(raw['universe'])
            dates = exchange_calendar.sessions('SH', raw['manifest']['start_date'], raw['manifest']['end_date'])
            price_basis = prefer
        if len(symbols) < 2 or len(dates) < 20:
            raise ValueError('PIT_DATASET_TOO_SMALL')
        values['config'] = dict(
            pit_dataset_id=pit_id, price_source=source, start_date=dates[0], end_date=dates[-1],
            prefer_adjust=prefer,
            price_basis=price_basis,
            securities=len(symbols),
            sessions=len(dates),
            seed=0,
            verification=verification,
            quality_status=quality['status'],
            calendar_version=calendar.get('version'),
        )
    fingerprint = sha256(json.dumps(values, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()
    params = dict(space=space, user=user, name=values['name'], kind=values['kind'],
                  config=json.dumps(values['config'], default=str), fingerprint=fingerprint, factor=json.dumps(FACTOR_SPEC))
    row = db.execute(text("""INSERT INTO datasets
        (workspace_id,created_by,name,kind,config,input_hash,factor_spec)
        VALUES (:space,:user,:name,:kind,CAST(:config AS jsonb),:fingerprint,CAST(:factor AS jsonb))
        ON CONFLICT (workspace_id,input_hash) DO NOTHING RETURNING *"""), params).first()
    created = row is not None
    if row is None:
        row = db.execute(text('SELECT * FROM datasets WHERE workspace_id=:space AND input_hash=:fingerprint'),
                         params).one()
    return _enrich(db, space, row), created


def read(db, space):
    rows = db.execute(text(
        'SELECT * FROM datasets WHERE workspace_id=:space AND kind=\'pit_real\' ORDER BY created_at DESC,id LIMIT 50'),
        dict(space=space))
    items = []
    isolated = []
    for row in rows:
        item = _enrich(db, space, row)
        if item.get('verification', {}).get('verified') and item.get('quality', {}).get('status') in ('ready', 'limited'):
            items.append(item)
        else:
            isolated.append(dict(id=item['id'], name=item['name'], isolated=True,
                                 reasons=(item.get('verification') or {}).get('reasons')
                                 or (item.get('quality') or {}).get('reasons') or ['SOURCE_PROOF_MISSING'],
                                 original_preserved=True, quality=item.get('quality'),
                                 verification=item.get('verification')))
    read.isolated = isolated
    return items


def inventory(db, space):
    read(db, space)
    return getattr(read, 'isolated', [])


def _row(db, space, dataset_id):
    return db.execute(text(
        'SELECT * FROM datasets WHERE workspace_id=:space AND id=:id AND kind=\'pit_real\''),
        dict(space=space, id=dataset_id)).first()


def get_for_read(db, space, dataset_id):
    """Return dataset detail for inspection, including isolated records."""
    row = _row(db, space, dataset_id)
    if row is None:
        return None
    item = _enrich(db, space, row)
    usable = bool(item.get('verification', {}).get('verified')) and item.get('quality', {}).get('status') in (
        dataset_quality.STATUS_READY, dataset_quality.STATUS_LIMITED)
    item['isolated'] = not usable
    item['original_preserved'] = True
    return item


def get(db, space, dataset_id):
    item = get_for_read(db, space, dataset_id)
    if item is None or item.get('isolated'):
        return None
    return item
