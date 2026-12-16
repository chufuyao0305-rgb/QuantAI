"""Immutable synthetic multi-security dataset definitions. No live market data."""
from hashlib import sha256
import json
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from engines.feature_contract import FACTOR_SPEC

FIELDS = ['open', 'high', 'low', 'close', 'volume', 'factor']


class Dataset(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal['synthetic_multi'] = 'synthetic_multi'
    config: dict = Field(default_factory=lambda: {'securities': 5, 'sessions': 60, 'seed': 42})

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid dataset name')
        return value

    @field_validator('config')
    @classmethod
    def clean_config(cls, value):
        securities = value.get('securities', 5)
        sessions = value.get('sessions', 60)
        seed = value.get('seed', 42)
        if type(securities) is not int or not 3 <= securities <= 20:
            raise ValueError('securities must be an integer between 3 and 20')
        if type(sessions) is not int or not 20 <= sessions <= 120:
            raise ValueError('sessions must be an integer between 20 and 120')
        if type(seed) is not int or not 0 <= seed < 2**31:
            raise ValueError('seed must be an integer in 0..2^31-1')
        return dict(securities=securities, sessions=sessions, seed=seed)


def serialize(row):
    return dict(id=str(row.id), name=row.name, kind=row.kind, config=row.config,
                fields=FIELDS, volume_unit='shares', currency='CNY',
                restrictions=['synthetic_only', 'not_market_evidence'],
                input_hash=row.input_hash, created_at=row.created_at.isoformat(),
                version_id=str(row.id), factor_spec=row.factor_spec,
                factor_version=sha256(json.dumps(row.factor_spec, sort_keys=True, separators=(',', ':')).encode()).hexdigest())


def create(db, space, user, body):
    values = dict(body.model_dump(), factor_spec=FACTOR_SPEC)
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
