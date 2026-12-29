"""Explicit immutable versions over existing strategy IDs (the stable family)."""
from hashlib import sha256
import json
from uuid import UUID
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',', ':'),allow_nan=False)


def digest(value):
    return sha256(encoded(value).encode()).hexdigest()


class Version(BaseModel,extra='forbid'):
    parent_version_id: UUID | None = None
    params: dict = Field(default_factory=dict)
    prediction_id: UUID | None = None

    @model_validator(mode='after')
    def valid(self):
        # Kind-specific checks run in create(); the request body has no kind.
        if self.params is None:
            self.params = {}
        if not isinstance(self.params, dict):
            raise ValueError('unsupported strategy parameter')
        return self


def serialize(row):
    if digest(row.config)!=row.sha256: raise ValueError('STRATEGY_VERSION_INTEGRITY_FAILED')
    return dict(id=str(row.id),family_id=str(row.family_id),ordinal=row.ordinal,
                parent_version_id=str(row.parent_id) if row.parent_id else None,
                config=row.config,sha256=row.sha256,created_at=row.created_at.isoformat())


def get(db,space,identifier):
    row=db.execute(text('SELECT * FROM strategy_versions WHERE id=:id AND workspace_id=:space'),dict(id=identifier,space=space)).first()
    if row is None: raise ValueError('STRATEGY_VERSION_MISSING')
    return serialize(row)


def read(db,space,family):
    return [serialize(r) for r in db.execute(text('SELECT * FROM strategy_versions WHERE family_id=:id AND workspace_id=:space ORDER BY ordinal DESC'),dict(id=family,space=space))]


def base(db,space,user,family,config):
    existing=db.scalar(text('SELECT id FROM strategy_versions WHERE family_id=:id AND ordinal=1'),dict(id=family))
    if existing: return str(existing)
    return str(db.scalar(text('INSERT INTO strategy_versions(workspace_id,family_id,ordinal,created_by,config,sha256) VALUES (:space,:id,1,:user,CAST(:config AS jsonb),:hash) RETURNING id'),
                 dict(space=space,id=family,user=user,config=encoded(config),hash=digest(config))))


def prediction_source(db,space,identifier):
    import prediction_backtests
    config,row=prediction_backtests.evidence(db,space,identifier)
    return dict(prediction_id=str(identifier),model_id=str(row.model_id),training_task_id=str(row.training_task_id),
                prediction_sha256=config['prediction_sha256'],model_sha256=config['model_sha256'],
                snapshot_version=config['snapshot_version'],feature_version=config['feature_version'],
                securities=config['securities'],lineage=row.lineage)


def create(db,space,user,family,key,body):
    # Serialize ordinal allocation, duplicate content and keys at workspace level.
    db.execute(text('SELECT id FROM workspaces WHERE id=:space FOR UPDATE'),dict(space=space))
    row=db.execute(text('SELECT * FROM strategies WHERE id=:id AND workspace_id=:space'),dict(id=family,space=space)).first()
    if row is None: raise ValueError('STRATEGY_MISSING')
    request=digest(dict(family=str(family),**body.model_dump(mode='json')))
    prior=db.execute(text('SELECT input_hash,version_id FROM strategy_version_keys WHERE workspace_id=:space AND owner_id=:user AND key=:key'),dict(space=space,user=user,key=key)).first()
    if prior:
        if prior.input_hash!=request: raise ValueError('IDEMPOTENCY_CONFLICT')
        return get(db,space,prior.version_id),False
    parent=get(db,space,body.parent_version_id) if body.parent_version_id else serialize(db.execute(text('SELECT * FROM strategy_versions WHERE family_id=:id ORDER BY ordinal DESC LIMIT 1'),dict(id=family)).one())
    if parent['family_id']!=str(family): raise ValueError('STRATEGY_VERSION_MISSING')
    config=dict(parent['config'])
    incoming=body.params or dict(config['params'])
    if config['kind']=='close_momentum':
        if body.prediction_id or set(incoming)-{'window'}: raise ValueError('STRATEGY_PARAMETERS_INVALID')
        window=incoming.get('window', config['params'].get('window', 1))
        if type(window) is not int or not 1<=window<=30: raise ValueError('STRATEGY_PARAMETERS_INVALID')
        config['params']=dict(window=window)
    elif config['kind']=='valuation_value':
        if body.prediction_id or set(incoming)-{'field','top_n','hold_days'}: raise ValueError('STRATEGY_PARAMETERS_INVALID')
        from strategies import valuation_params
        try:
            config['params']=valuation_params(incoming or config['params'])
        except ValueError as error:
            raise ValueError('STRATEGY_PARAMETERS_INVALID') from error
    elif config['kind']=='dsl_rules':
        if body.prediction_id: raise ValueError('STRATEGY_PARAMETERS_INVALID')
        import strategy_dsl
        try:
            config['params']=strategy_dsl.validate_params({**config['params'], **incoming})
        except Exception as error:
            raise ValueError('STRATEGY_PARAMETERS_INVALID') from error
    elif config['kind']=='prediction_topk_dropout':
        if 'window' in incoming or 'field' in incoming or 'entry_rules' in incoming:
            raise ValueError('STRATEGY_PARAMETERS_INVALID')
        if set(incoming)-{'topk','n_drop'}: raise ValueError('STRATEGY_PARAMETERS_INVALID')
        topk,drop=incoming.get('topk', config['params'].get('topk', 2)), incoming.get('n_drop', config['params'].get('n_drop', 1))
        if type(topk) is not int or type(drop) is not int or not 1<=topk<=20 or not 0<=drop<=topk:
            raise ValueError('STRATEGY_PARAMETERS_INVALID')
        config['params']=dict(topk=topk, n_drop=drop)
        config['provenance']=prediction_source(db,space,body.prediction_id or config['provenance']['prediction_id'])
        if config['params']['topk']>config['provenance']['securities']: raise ValueError('STRATEGY_PARAMETERS_INVALID')
    else:
        raise ValueError('STRATEGY_TYPE_MISMATCH')
    fingerprint=digest(config)
    identifier=db.scalar(text('SELECT id FROM strategy_versions WHERE family_id=:id AND sha256=:hash'),dict(id=family,hash=fingerprint))
    created=identifier is None
    if created:
        identifier=db.scalar(text('INSERT INTO strategy_versions(workspace_id,family_id,ordinal,parent_id,created_by,config,sha256) SELECT :space,:family,max(ordinal)+1,:parent,:user,CAST(:config AS jsonb),:hash FROM strategy_versions WHERE family_id=:family RETURNING id'),
                             dict(space=space,family=family,parent=parent['id'],user=user,config=encoded(config),hash=fingerprint))
    db.execute(text('INSERT INTO strategy_version_keys VALUES (:space,:user,:key,:request,:id)'),dict(space=space,user=user,key=key,request=request,id=identifier))
    return get(db,space,identifier),created
