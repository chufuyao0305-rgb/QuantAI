"""Immutable, owner-scoped comparisons; never ranks across incompatible inputs."""
from uuid import UUID,uuid4
from datetime import datetime,timezone
from typing import Literal
from pydantic import BaseModel,Field,model_validator
from sqlalchemy import text
from strategy_versions import digest,encoded
import versioned_runs
import backtest_metrics


class RunRef(BaseModel,extra='forbid'):
    kind: Literal['backtest','prediction_backtest']
    run_id: UUID


class Comparison(BaseModel,extra='forbid'):
    runs:list[RunRef]=Field(min_length=2,max_length=8)

    @model_validator(mode='after')
    def unique(self):
        if len({str(r.run_id) for r in self.runs})!=len(self.runs): raise ValueError('duplicate run')
        return self


FIELDS=('data_snapshot','universe','dates','currency','initial_cash','benchmark','metric_schema',
        'mode','price_basis','execution','engine','environment','calendar_version','rule_version')


def comparability(members):
    differences=[]
    manifests=[m['manifest'] or {} for m in members]
    for field in FIELDS:
        values=[m.get(field) for m in manifests]
        if any(v is None for v in values) or any(v!=values[0] for v in values[1:]):
            differences.append(dict(field=field,values=values,reason='MISSING_COMPARISON_INPUT' if any(v is None for v in values) else 'COMPARISON_INPUT_DIFFERS'))
    return dict(comparable=not differences,differences=differences,
                experimental_variables=[m.get('strategy') for m in manifests])


def create(db,space,user,key,body):
    db.execute(text('SELECT id FROM workspaces WHERE id=:space FOR UPDATE'),dict(space=space))
    refs=body.model_dump(mode='json')['runs']
    fingerprint=digest(refs)
    prior=db.execute(text('SELECT id,input_hash FROM backtest_comparisons WHERE workspace_id=:space AND owner_id=:user AND idempotency_key=:key'),dict(space=space,user=user,key=key)).first()
    if prior:
        if prior.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return get(db,space,user,prior.id),False
    members=[]
    for ref in refs:
        run=versioned_runs.read(db,space,user,ref['run_id'],ref['kind'])
        if run['status']!='succeeded': raise ValueError('RUN_NOT_SUCCEEDED')
        result=run['result']
        if not result: raise ValueError('RUN_RESULT_INTEGRITY_FAILED')
        manifest=result.get('manifest')
        metrics=result.get('standard_metrics') or backtest_metrics.compute([],[],None)
        members.append(dict(**ref,result_sha256=run['result_sha256'],manifest=manifest,
                            original_metrics=result.get('metrics'),
                            strategy_version_id=result.get('strategy_version_id'),reproduced_from=result.get('reproduced_from'),
                            metrics=metrics,reason=None if manifest else 'LEGACY_MANIFEST_UNAVAILABLE'))
    all_real = bool(members) and all(
        (m.get('manifest') or {}).get('mode') == 'point_in_time' for m in members
    )
    restrictions = (
        ['POINT_IN_TIME_BOUNDED', 'NOT_INVESTMENT_ADVICE']
        if all_real
        else ['SYNTHETIC_ONLY', 'STRICT_UNAVAILABLE', 'NOT_INVESTMENT_ADVICE']
    )
    identifier=str(uuid4())
    payload=dict(schema_version=1,comparison_id=identifier,members=members,
                 created_by=str(user),workspace_id=str(space),created_at=datetime.now(timezone.utc).isoformat(),
                 metric_schema=backtest_metrics.SCHEMA,comparability=comparability(members),
                 restrictions=restrictions)
    db.execute(text('INSERT INTO backtest_comparisons(id,workspace_id,owner_id,idempotency_key,input_hash,payload,sha256) VALUES (:id,:space,:user,:key,:input,CAST(:payload AS jsonb),:hash)'),
               dict(id=identifier,space=space,user=user,key=key,input=fingerprint,payload=encoded(payload),hash=digest(payload)))
    return payload,True


def get(db,space,user,identifier):
    row=db.execute(text('SELECT * FROM backtest_comparisons WHERE id=:id AND workspace_id=:space AND owner_id=:user'),dict(id=identifier,space=space,user=user)).first()
    if row is None: raise ValueError('COMPARISON_MISSING')
    if digest(row.payload)!=row.sha256: raise ValueError('COMPARISON_INTEGRITY_FAILED')
    for member in row.payload['members']:
        source=versioned_runs.read(db,space,user,member['run_id'],member['kind'])
        if source['status']!='succeeded' or source['result_sha256']!=member['result_sha256']:
            raise ValueError('COMPARISON_SOURCE_CHANGED')
    return row.payload


def listing(db,space,user,before=None,limit=20):
    rows=db.execute(text('SELECT id,created_at,payload,sha256 FROM backtest_comparisons WHERE workspace_id=:space AND owner_id=:user AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),
                    dict(space=space,user=user,before=before,limit=limit))
    result=[]
    for r in rows:
        if digest(r.payload)!=r.sha256: raise ValueError('COMPARISON_INTEGRITY_FAILED')
        try:
            get(db,space,user,r.id)
            valid=True
        except ValueError:
            valid=False
        result.append(dict(id=str(r.id),created_at=r.created_at.isoformat(),members=len(r.payload['members']),
                           integrity_valid=valid,
                           comparable=r.payload['comparability']['comparable'],restrictions=r.payload['restrictions']))
    return dict(items=result,next_cursor=result[-1]['id'] if len(result)==limit else None)
