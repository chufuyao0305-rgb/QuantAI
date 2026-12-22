"""Lake-backed research runs: frozen admission, lake export, isolated Qlib engine, compact result."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

import snapshots

DUMP_SCRIPT = Path(__file__).resolve().parents[2] / 'references' / 'qlib' / 'scripts' / 'dump_bin.py'

class LakeResearch(BaseModel, extra='forbid'):
    start_date: date
    end_date: date
    universe_size: int = Field(default=1500, ge=100, le=3000)
    train_sessions: int = Field(default=250, ge=120, le=750)
    valid_sessions: int = Field(default=60, ge=20, le=250)
    test_sessions: int = Field(default=60, ge=20, le=250)
    topk: int = Field(default=50, ge=10, le=300)
    n_drop: int = Field(default=5, ge=1, le=50)
    num_boost_round: int = Field(default=1000, ge=50, le=3000)

    @model_validator(mode='after')
    def check(self):
        if (self.end_date - self.start_date).days < 365:
            raise ValueError('research window must span at least one year')
        if self.n_drop >= self.topk:
            raise ValueError('n_drop must be smaller than topk')
        return self


def artifact_dir(space, task) -> Path:
    return snapshots.ROOT / str(space) / 'lake_research' / str(task)


def submit(db, space, user, key, body: LakeResearch):
    import pit_lake_reference

    ref = pit_lake_reference.load_manifest()
    if not ref:
        raise ValueError('LAKE_REFERENCE_MISSING')
    if body.start_date < date.fromisoformat(ref['first_session']) or body.end_date > date.fromisoformat(ref['last_session']):
        raise ValueError('LAKE_EXPORT_OUT_OF_COVERAGE')
    config = json.loads(body.model_dump_json())
    config['reference_built_at'] = ref['built_at']
    fingerprint = sha256(json.dumps({'v': 1, **config}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    existing = db.execute(text("""SELECT id,input_hash FROM tasks WHERE workspace_id=:space AND owner_id=:user
        AND operation='lake_research' AND idempotency_key=:key"""), dict(space=space, user=user, key=key)).first()
    if existing:
        if existing.input_hash != fingerprint:
            raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(existing.id), False
    task = db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
        VALUES (:space,:user,'lake_research',NULL,:fingerprint,:key) RETURNING id"""),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text("""INSERT INTO lake_research_runs(task_id,workspace_id,config,artifact_dir)
        VALUES (:task,:space,CAST(:config AS jsonb),:dir)"""),
        dict(task=task, space=space, config=json.dumps(config), dir=str(artifact_dir(space, task))))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def prepare(row) -> tuple[Path, Path, dict]:
    """Export the frozen dataset for a run; returns (input_dir, output_dir, manifest)."""
    import lake_dataset_export

    config = row.config
    base = Path(row.artifact_dir)
    input_dir, output_dir = base / 'input', base / 'output'
    manifest = lake_dataset_export.export(input_dir, date.fromisoformat(config['start_date']),
                                          date.fromisoformat(config['end_date']),
                                          universe_size=config['universe_size'])
    engine_config = {k: config[k] for k in ('train_sessions', 'valid_sessions', 'test_sessions', 'topk', 'n_drop')}
    engine_config['lgbm'] = dict(num_boost_round=config['num_boost_round'])
    engine_config['dump_script'] = str(DUMP_SCRIPT)
    (input_dir / 'config.json').write_text(json.dumps(engine_config), encoding='utf-8')
    return input_dir, output_dir, manifest


def result(engine_result, artifact_root: Path) -> dict:
    windows = [dict(index=w['index'], test=w['test'], oos=w['oos'], best_iteration=w['best_iteration'],
                    rows=w['rows'], model_sha256=w['model_sha256'], top_features=w['top_features'][:5])
               for w in engine_result['windows']]
    return dict(kind='lake_research_run', schema_version=1, engine='Qlib', external_calls=0,
                dataset=engine_result['dataset'], config=engine_result['config'],
                features=engine_result['features'], label=engine_result['label'],
                oos=engine_result['oos'], windows=windows, backtest=engine_result['backtest'],
                reconciliation=engine_result['reconciliation'], benchmark=engine_result['benchmark'],
                execution=engine_result['execution'], packages=engine_result['packages'],
                python=engine_result['python'], seconds=engine_result['seconds'],
                artifact_dir=str(artifact_root), artifacts=engine_result['artifacts'])
