"""Rule-based screening over the deterministic synthetic universe. No live data."""
from hashlib import sha256
import json
from uuid import UUID
import snapshots

from pydantic import BaseModel, Field
from sqlalchemy import text
import synthetic_universe


class Screen(BaseModel, extra='forbid'):
    dataset_version_id: UUID | None = None
    min_momentum: float = Field(default=0.0, ge=-1.0, le=1.0)
    min_volume: int = Field(default=0, ge=0)


def submit(db, space, user, key, body):
    config = body.model_dump(mode='json')
    if body.dataset_version_id:
        row, manifest, _ = evidence(db, space, body.dataset_version_id)
        config['dataset_sha256'] = row.sha256
    fingerprint = sha256(json.dumps(config, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    existing = db.execute(text("""SELECT t.id,t.input_hash FROM tasks t
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='screen'
          AND t.idempotency_key=:key"""), dict(space=space, user=user, key=key)).first()
    if existing:
        if existing.input_hash != fingerprint:
            raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(existing.id), False
    task = db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
        VALUES (:space,:user,'screen',NULL,:fingerprint,:key) RETURNING id"""),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text('INSERT INTO screens VALUES (:task,CAST(:config AS jsonb))'),
               dict(task=task, config=json.dumps(config)))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def result(db, task):
    row = db.execute(text('SELECT config FROM screens WHERE task_id=:id'), dict(id=task)).one()
    rules = row.config
    if rules.get('dataset_version_id'):
        space = db.scalar(text('SELECT workspace_id FROM tasks WHERE id=:id'),dict(id=task))
        row, manifest, data = evidence(db, space, rules['dataset_version_id'])
        if row.sha256 != rules['dataset_sha256']:
            raise ValueError('SCREEN_EVIDENCE_CHANGED')
        import io
        import pyarrow.parquet as pq
        bars = sorted(pq.read_table(io.BytesIO(data)).to_pylist(),key=lambda r:r['date'])
        latest = bars[-1]
        momentum = latest['raw_close'] / bars[-2]['raw_close'] - 1
        candidates = []
        if momentum > rules['min_momentum'] and latest['volume_shares'] > rules['min_volume']:
            candidates.append(dict(instrument_id=str(row.instrument_id),symbol=manifest['instrument'],
                dataset_version_id=str(row.id),dataset_sha256=row.sha256,
                close=latest['raw_close'],momentum=momentum,volume=latest['volume_shares']))
        return dict(kind='rule_screen',schema_version=2,synthetic=True,rules=rules,
                    as_of=manifest['end_date'],total=len(candidates),candidates=candidates,external_calls=0,
                    risks=['SYNTHETIC_ONLY','SINGLE_SNAPSHOT_UNIVERSE'],
                    uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'])
    rows = synthetic_universe.ohlcv()
    by_instrument = {}
    for r in rows:
        by_instrument.setdefault(r['instrument_id'], []).append(r)
    for series in by_instrument.values():
        series.sort(key=lambda r: r['date'])
    as_of = max(r['date'] for r in rows)
    candidates = []
    for symbol, series in sorted(by_instrument.items()):
        latest = series[-1]
        momentum = synthetic_universe.momentum(series, 1)
        if momentum is None or momentum <= rules['min_momentum'] or latest['volume'] <= rules['min_volume']:
            continue
        candidates.append(dict(instrument_id=symbol, close=latest['close'],
                               momentum=round(momentum, 6), volume=latest['volume']))
    return dict(kind='rule_screen', schema_version=1, synthetic=True,
                rules=rules, as_of=as_of, total=len(candidates), candidates=candidates,
                external_calls=0,
                risks=['SYNTHETIC_ONLY', 'NOT_INVESTMENT_ADVICE'],
                uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'])


def evidence(db, space, snapshot_id):
    row = db.execute(text(snapshots.QUERY + " AND s.id=:id AND s.source_id='fixture'"),
                     dict(space=space,id=snapshot_id)).first()
    if row is None or row.instrument_id is None:
        raise ValueError('SCREEN_EVIDENCE_MISSING')
    manifest, data = snapshots.verified(row)
    return row, manifest, data
