"""Local configuration metadata only. No model transport or secrets."""
from hashlib import sha256
import json
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text


class ModelConfig(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    provider: Literal['offline-fixture'] = 'offline-fixture'
    model: Literal['contract-fixture-v1'] = 'contract-fixture-v1'
    max_output_tokens: int = Field(default=512, ge=64, le=4096, strict=True)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid configuration name')
        return value


def serialize(row):
    return dict(id=str(row.id), name=row.name, provider=row.provider, model=row.model,
                max_output_tokens=row.max_output_tokens, input_hash=row.input_hash,
                created_at=row.created_at.isoformat(), mode='offline_contract',
                external_calls_enabled=False, version_id=str(row.id))


def create(db, space, user, body):
    values = body.model_dump()
    fingerprint = sha256(json.dumps(values, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    params = dict(**values, space=space, user=user, fingerprint=fingerprint)
    row = db.execute(text("""INSERT INTO model_configs
        (workspace_id,created_by,name,provider,model,max_output_tokens,input_hash)
        VALUES (:space,:user,:name,:provider,:model,:max_output_tokens,:fingerprint)
        ON CONFLICT (workspace_id,input_hash) DO NOTHING RETURNING *"""), params).first()
    created = row is not None
    if row is None:
        row = db.execute(text('SELECT * FROM model_configs WHERE workspace_id=:space AND input_hash=:fingerprint'), params).one()
    return serialize(row), created


def read(db, space):
    return [serialize(row) for row in db.execute(text(
        'SELECT * FROM model_configs WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'), dict(space=space))]
