"""Immutable rule-based strategy templates. No live market data or model calls."""
from hashlib import sha256
import json
from uuid import UUID
import reports
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text


VALUATION_FIELDS = ('pe_ttm', 'pb_mrq', 'ps_ttm', 'pcf_ncf_ttm')


def valuation_params(value):
    if set(value) - {'field', 'top_n', 'hold_days'}:
        raise ValueError('unsupported strategy parameter')
    field = value.get('field', 'pe_ttm')
    top_n = value.get('top_n', 1)
    hold_days = value.get('hold_days', 5)
    if field not in VALUATION_FIELDS:
        raise ValueError('invalid valuation field')
    if type(top_n) is not int or not 1 <= top_n <= 20:
        raise ValueError('top_n must be an integer between 1 and 20')
    if type(hold_days) is not int or not 1 <= hold_days <= 20:
        raise ValueError('hold_days must be an integer between 1 and 20')
    return dict(field=field, top_n=top_n, hold_days=hold_days)


class Strategy(BaseModel, extra='forbid'):
    source_report_id: UUID | None = None
    name: str = Field(min_length=1, max_length=80)
    kind: Literal['close_momentum', 'prediction_topk_dropout', 'valuation_value', 'dsl_rules'] = 'close_momentum'
    prediction_id: UUID | None = None
    params: dict = Field(default_factory=lambda: {'window': 1})

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid strategy name')
        return value

    @field_validator('params')
    @classmethod
    def clean_params(cls, value):
        if 'entry_rules' in value:
            import strategy_dsl
            return strategy_dsl.validate_params(value)
        if 'topk' in value or 'n_drop' in value:
            from strategy_versions import Version
            Version(params=value)
            return dict(topk=value.get('topk', 2), n_drop=value.get('n_drop', 1))
        if 'field' in value or 'top_n' in value or 'hold_days' in value:
            return valuation_params(value)
        if set(value) - {'window'}:
            raise ValueError('unsupported strategy parameter')
        window = value.get('window', 1)
        if type(window) is not int or not 1 <= window <= 30:
            raise ValueError('window must be an integer between 1 and 30')
        return dict(window=window)

    @model_validator(mode='after')
    def mode_params(self):
        if self.kind == 'prediction_topk_dropout':
            if self.prediction_id is None or self.source_report_id is not None:
                raise ValueError('prediction source required')
            if 'params' not in self.model_fields_set:
                self.params = dict(topk=2, n_drop=1)
            if set(self.params) != {'topk', 'n_drop'}:
                raise ValueError('invalid rank parameters')
        elif self.kind == 'valuation_value':
            if self.prediction_id is not None or self.source_report_id is not None:
                raise ValueError('valuation strategies do not bind reports')
            if 'params' not in self.model_fields_set:
                self.params = dict(field='pe_ttm', top_n=1, hold_days=5)
            self.params = valuation_params(self.params)
        elif self.kind == 'dsl_rules':
            if self.prediction_id is not None:
                raise ValueError('dsl_rules strategies do not bind prediction_id')
            import strategy_dsl
            if 'params' not in self.model_fields_set:
                self.params = strategy_dsl.validate_params(dict(
                    entry_rules=[dict(indicator='return_5', op='gt', value=0.0)],
                    rank_by='return_5',
                    rank_order='desc',
                    top_n=3,
                    hold_days=5,
                ))
            else:
                self.params = strategy_dsl.validate_params(self.params)
        elif self.prediction_id is not None or set(self.params) != {'window'}:
            raise ValueError('invalid rule parameters')
        return self


def serialize(row):
    return dict(id=str(row.id), name=row.name, kind=row.kind, params=row.params,
                input_hash=row.input_hash, created_at=row.created_at.isoformat(),
                version_id=str(row.id), provenance=row.provenance)


def create(db, space, user, body):
    values = body.model_dump(mode='json')
    if values.get('prediction_id') is None: values.pop('prediction_id',None)
    provenance = {}
    if body.prediction_id:
        from strategy_versions import prediction_source
        provenance=prediction_source(db,space,body.prediction_id)
        if body.params['topk']>provenance['securities']: raise ValueError('STRATEGY_PARAMETERS_INVALID')
    if body.source_report_id:
        sources = reports.read(db,space,user,identifier=body.source_report_id,limit=1)
        if not sources:
            raise ValueError('STRATEGY_REPORT_MISSING')
        source = sources[0]
        inputs = source['report']['inputs']
        provenance = dict(report_id=source['id'],report_sha256=source['sha256'],
            dataset_version_id=inputs['dataset_version_id'],dataset_sha256=inputs['dataset_sha256'],
            instrument_id=inputs['instrument_id'],as_of=inputs['as_of'])
    values['provenance'] = provenance
    fingerprint = sha256(json.dumps(values, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    params = dict(space=space, user=user, name=values['name'], kind=values['kind'],
                  config=json.dumps(values['params']), fingerprint=fingerprint, provenance=json.dumps(provenance))
    row = db.execute(text("""INSERT INTO strategies
        (workspace_id,created_by,name,kind,params,input_hash,provenance)
        VALUES (:space,:user,:name,:kind,CAST(:config AS jsonb),:fingerprint,CAST(:provenance AS jsonb))
        ON CONFLICT (workspace_id,input_hash) DO NOTHING RETURNING *"""), params).first()
    created = row is not None
    if row is None:
        row = db.execute(text('SELECT * FROM strategies WHERE workspace_id=:space AND input_hash=:fingerprint'),
                         params).one()
    import strategy_versions
    version_id=strategy_versions.base(db,space,user,row.id,dict(name=row.name,kind=row.kind,params=row.params,provenance=row.provenance))
    return dict(serialize(row),strategy_version_id=version_id), created


def read(db, space):
    return [serialize(row) for row in db.execute(text(
        'SELECT * FROM strategies WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'),
        dict(space=space))]


def get(db, space, strategy_id):
    row = db.execute(text('SELECT * FROM strategies WHERE workspace_id=:space AND id=:id'),
                     dict(space=space, id=strategy_id)).first()
    return serialize(row) if row else None
