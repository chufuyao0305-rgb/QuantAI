"""Workspace model configurations; only catalog providers and models, never secrets or endpoints."""
from hashlib import sha256
import json

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text

import model_catalog


class ModelConfig(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    provider: str = Field(default='deepseek', max_length=40)
    model: str = Field(default='deepseek-flash', max_length=80)
    max_output_tokens: int = Field(default=512, ge=64, le=4096, strict=True)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid configuration name')
        return value

    @model_validator(mode='after')
    def in_catalog(self):
        spec = model_catalog.model(self.provider, self.model)
        if spec is None:
            raise ValueError('Provider and model must come from the model catalog')
        if self.max_output_tokens > spec['max_output_tokens']:
            raise ValueError('max_output_tokens exceeds the model limit')
        return self


class Status(BaseModel, extra='forbid'):
    enabled: bool = Field(strict=True)


SELECT = """SELECT m.*,
    (SELECT count(*) FROM analysis_runs a
      WHERE a.inputs->>'model_config_version_id' = m.id::text) AS analysis_runs
    FROM model_configs m"""


def is_legacy(provider):
    return provider in model_catalog.LEGACY_PROVIDERS


def serialize(row):
    legacy = is_legacy(row.provider)
    return dict(id=str(row.id), name=row.name, provider=row.provider, model=row.model,
                max_output_tokens=row.max_output_tokens, input_hash=row.input_hash,
                created_at=row.created_at.isoformat(), mode='legacy_fixture' if legacy else 'live',
                legacy=legacy, version_id=str(row.id),
                enabled=row.disabled_at is None,
                disabled_at=row.disabled_at.isoformat() if row.disabled_at else None,
                analysis_runs=getattr(row, 'analysis_runs', 0) or 0)


def create(db, space, user, body):
    values = body.model_dump()
    fingerprint = sha256(json.dumps(values, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    params = dict(**values, space=space, user=user, fingerprint=fingerprint)
    inserted = db.scalar(text("""INSERT INTO model_configs
        (workspace_id,created_by,name,provider,model,max_output_tokens,input_hash)
        VALUES (:space,:user,:name,:provider,:model,:max_output_tokens,:fingerprint)
        ON CONFLICT (workspace_id,input_hash) DO NOTHING RETURNING id"""), params)
    row = db.execute(text(SELECT + ' WHERE m.workspace_id=:space AND m.input_hash=:fingerprint'), params).one()
    return serialize(row), inserted is not None


def read(db, space):
    return [serialize(row) for row in db.execute(text(
        SELECT + ' WHERE m.workspace_id=:space ORDER BY m.created_at DESC,m.id LIMIT 50'), dict(space=space))]


def set_status(db, space, user, config_id, body):
    """Disabling only blocks new admissions; existing runs and reports keep their frozen reference."""
    provider = db.scalar(text('SELECT provider FROM model_configs WHERE workspace_id=:space AND id=:id'),
                         dict(space=space, id=config_id))
    if provider is None:
        return None
    if body.enabled and is_legacy(provider):
        raise ValueError('MODEL_CONFIG_LEGACY')
    db.execute(text("""UPDATE model_configs
        SET disabled_at = CASE WHEN :enabled THEN NULL ELSE coalesce(disabled_at, now()) END,
            disabled_by = CASE WHEN :enabled THEN NULL ELSE coalesce(disabled_by, CAST(:user AS uuid)) END
        WHERE workspace_id=:space AND id=:id"""),
        dict(enabled=body.enabled, user=str(user), space=space, id=config_id))
    return serialize(db.execute(text(SELECT + ' WHERE m.id=:id'), dict(id=config_id)).one())


def is_disabled(db, space, config_id):
    """Only new admissions consult this; frozen inputs of admitted runs stay verifiable."""
    return bool(db.scalar(text(
        'SELECT disabled_at IS NOT NULL FROM model_configs WHERE workspace_id=:space AND id=:id'),
        dict(space=space, id=config_id)))
