"""Immutable multi-security dataset definitions (synthetic fixtures and real PIT A-share datasets)."""
from collections import defaultdict
from hashlib import sha256
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from engines.feature_contract import FACTOR_SPEC
import pit_backtest

FIELDS = ['open', 'high', 'low', 'close', 'volume', 'factor']


class Dataset(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal['synthetic_multi', 'pit_real'] = 'synthetic_multi'
    config: dict = Field(default_factory=lambda: {'securities': 5, 'sessions': 60, 'seed': 42})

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
        if self.kind == 'pit_real':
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
        securities = value.get('securities', 5)
        sessions = value.get('sessions', 60)
        seed = value.get('seed', 42)
        if type(securities) is not int or not 3 <= securities <= 20:
            raise ValueError('securities must be an integer between 3 and 20')
        if type(sessions) is not int or not 20 <= sessions <= 120:
            raise ValueError('sessions must be an integer between 20 and 120')
        if type(seed) is not int or not 0 <= seed < 2**31:
            raise ValueError('seed must be an integer in 0..2^31-1')
        self.config = dict(securities=securities, sessions=sessions, seed=seed)
        return self


def _dense_pit_bars(dataset, prefer_adjust='hfq'):
    """Build dense, survivorship-filtered, causally adjusted OHLCV rows for Qlib training."""
    adj_bars, price_basis = pit_backtest.prepare_bars(dataset, prefer_adjust=prefer_adjust)
    dates = sorted({str(b['date'])[:10] for b in adj_bars})
    by_inst = defaultdict(dict)
    for b in adj_bars:
        if float(b.get('close', 0)) > 0 and float(b.get('open', 0)) > 0:
            by_inst[b['instrument_id']][str(b['date'])[:10]] = b
    symbols = sorted(by_inst.keys())
    rows = []
    for sym in symbols:
        inst_map = by_inst[sym]
        first_day = min(inst_map.keys())
        prev_close = round(float(inst_map[first_day]['close']), 4)
        for day in dates:
            bar = inst_map.get(day)
            if bar is not None:
                o = round(float(bar['open']), 4)
                h = round(float(bar['high']), 4)
                l = round(float(bar['low']), 4)
                c = round(float(bar['close']), 4)
                vol = max(100, int(bar.get('volume') or bar.get('volume_shares') or 0))
                rows.append(dict(instrument_id=sym, date=day, open=o, high=h, low=l, close=c, volume=vol, factor=1.0))
                prev_close = c
            else:
                # Suspended or pre-listing day: flat Mark-to-Last bar keeps panel dense without NaN labels.
                rows.append(dict(instrument_id=sym, date=day, open=prev_close, high=prev_close,
                                 low=prev_close, close=prev_close, volume=100, factor=1.0))
    return rows, symbols, dates, price_basis


def load_pit_bars_for_training(db, space, dataset):
    """Load dense adjusted OHLCV rows for a registered `pit_real` dataset."""
    cfg = dataset['config']
    raw = pit_backtest.load(db, space, cfg['pit_dataset_id'])
    rows, _, _, _ = _dense_pit_bars(raw, prefer_adjust=cfg.get('prefer_adjust', 'hfq'))
    return rows


def serialize(row):
    is_pit = row.kind == 'pit_real'
    return dict(id=str(row.id), name=row.name, kind=row.kind, config=row.config,
                fields=FIELDS, volume_unit='shares', currency='CNY',
                synthetic=not is_pit,
                restrictions=['point_in_time_bounded', 'not_investment_advice'] if is_pit
                             else ['synthetic_only', 'not_market_evidence'],
                input_hash=row.input_hash, created_at=row.created_at.isoformat(),
                version_id=str(row.id), factor_spec=row.factor_spec,
                factor_version=sha256(json.dumps(row.factor_spec, sort_keys=True, separators=(',', ':')).encode()).hexdigest())


def create(db, space, user, body):
    values = dict(body.model_dump(), factor_spec=FACTOR_SPEC)
    if body.kind == 'pit_real':
        pit_id = values['config']['pit_dataset_id']
        prefer = values['config'].get('prefer_adjust', 'hfq')
        raw = pit_backtest.load(db, space, pit_id)
        _, symbols, dates, price_basis = _dense_pit_bars(raw, prefer_adjust=prefer)
        if len(symbols) < 2 or len(dates) < 20:
            raise ValueError('PIT_DATASET_TOO_SMALL')
        values['config'] = dict(
            pit_dataset_id=pit_id,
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
        'SELECT * FROM datasets WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'),
        dict(space=space))]


def get(db, space, dataset_id):
    row = db.execute(text('SELECT * FROM datasets WHERE workspace_id=:space AND id=:id'),
                     dict(space=space, id=dataset_id)).first()
    return serialize(row) if row else None
