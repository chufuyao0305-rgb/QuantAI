"""M3-A training runs: frozen admission, isolated engine, model/prediction registration."""
from hashlib import sha256
import json
import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text

import datasets
import factor_discovery
import factor_eval

DEFAULT_PARAMS = dict(num_boost_round=30, early_stopping_rounds=5, learning_rate=0.15,
                      num_leaves=7, min_data_in_leaf=5, num_threads=1, seed=42,
                      deterministic=True, force_col_wise=True)


class Training(BaseModel, extra='forbid'):
    dataset_id: UUID
    optimize: bool = False
    candidates: list[factor_discovery.Idea] = Field(default_factory=list, max_length=6)
    composite: factor_eval.FactorEvalRequest | None = None
    project: str = Field(default="", max_length=80)
    segments: dict | None = None
    rolling: dict | None = None
    params: dict = Field(default_factory=lambda: dict(DEFAULT_PARAMS))
    feature_set: Literal['basic_4', 'alpha36', 'alpha158'] = 'basic_4'
    custom_expressions: dict[str, str] | None = None
    model_type: Literal['lightgbm', 'ridge', 'mlp'] = 'lightgbm'

    @model_validator(mode='after')
    def check_mode(self):
        if (self.segments is None) == (self.rolling is None):
            raise ValueError('exactly one of segments or rolling is required')
        if self.composite and not self.composite.weights:
            raise ValueError('EMPTY_COMPOSITE')
        if len({factor_discovery.compile_idea(i) for i in self.candidates}) != len(self.candidates):
            raise ValueError('DUPLICATE_IDEA')
        return self

    @field_validator('segments')
    @classmethod
    def clean_segments(cls, value):
        if value is None:
            return value
        for name in ('train', 'valid', 'test'):
            if name not in value or not isinstance(value[name], (list, tuple)) or len(value[name]) != 2:
                raise ValueError('segments must define train/valid/test [start, end]')
            if any(type(i) is not int for i in value[name]):
                raise ValueError('segment indices must be integers')
        train, valid, test = value['train'], value['valid'], value['test']
        if any(i < 0 for i in (*train, *valid, *test)):
            raise ValueError('segment indices must be non-negative integers')
        if not (train[0] <= train[1] < valid[0] <= valid[1] < test[0] <= test[1]):
            raise ValueError('segments must be ordered and disjoint')
        return {name: [int(value[name][0]), int(value[name][1])] for name in ('train', 'valid', 'test')}

    @field_validator('rolling')
    @classmethod
    def clean_rolling(cls, value):
        if value is None:
            return value
        ws, step, n = value.get('window_size'), value.get('step'), value.get('num_windows')
        if type(ws) is not int or not 12 <= ws <= 100:
            raise ValueError('window_size must be 12..100')
        if type(step) is not int or not 1 <= step <= 50:
            raise ValueError('step must be 1..50')
        if type(n) is not int or not 1 <= n <= 10:
            raise ValueError('num_windows must be 1..10')
        return dict(window_size=ws, step=step, num_windows=n)

    @field_validator('params')
    @classmethod
    def clean_params(cls, value):
        if set(value) - set(DEFAULT_PARAMS):
            raise ValueError('unsupported training parameter')
        merged = dict(DEFAULT_PARAMS)
        merged.update(value)
        if type(merged.get('num_boost_round')) is not int or not 1 <= merged['num_boost_round'] <= 500:
            raise ValueError('num_boost_round must be 1..500')
        if type(merged.get('seed')) is not int or not 0 <= merged['seed'] < 2**31:
            raise ValueError('seed must be an integer in 0..2^31-1')
        for name, low, high in [('early_stopping_rounds',0,500),('num_leaves',2,127),('min_data_in_leaf',1,1000)]:
            if type(merged[name]) is not int or not low <= merged[name] <= high:
                raise ValueError('invalid '+name)
        if type(merged['learning_rate']) not in (int,float) or not math.isfinite(merged['learning_rate']) or not 0 < merged['learning_rate'] <= 1:
            raise ValueError('invalid learning_rate')
        if type(merged['num_threads']) is not int or merged['num_threads'] != 1 or merged['deterministic'] is not True or merged['force_col_wise'] is not True:
            raise ValueError('local deterministic execution settings are fixed')
        return merged


class Study(BaseModel, extra='forbid'):
    training: Training
    controls: list[Literal['lightgbm', 'ridge', 'mlp']] = Field(min_length=1, max_length=2)

    @model_validator(mode='after')
    def distinct_models(self):
        if self.training.model_type in self.controls or len(set(self.controls)) != len(self.controls):
            raise ValueError('duplicate model')
        return self


def rolling_segments(sessions, rolling):
    ws, step, n = rolling['window_size'], rolling['step'], rolling['num_windows']
    train_len = int(ws * 0.5)
    valid_len = int(ws * 0.2)
    test_len = ws - train_len - valid_len
    result = []
    for i in range(n):
        start = 3 + i * step
        end = start + ws - 1
        if end >= sessions:
            raise ValueError('ROLLING_OUT_OF_COVERAGE')
        result.append(dict(train=[start, start + train_len - 1],
                           valid=[start + train_len, start + train_len + valid_len - 1],
                           test=[start + train_len + valid_len, end]))
    return result


def submit(db, space, user, key, body, *, study=None):
    dataset = datasets.get(db, space, body.dataset_id)
    if dataset is None:
        raise ValueError('DATASET_MISSING')
    if (dataset.get('quality') or {}).get('status') != 'ready':
        raise ValueError('DATASET_QUALITY_LIMITED' if (dataset.get('quality') or {}).get('status') == 'limited'
                         else 'DATASET_QUALITY_BLOCKED')
    sessions = dataset['config']['sessions']
    if body.segments is not None:
        segments_list = [body.segments]
        if body.segments['train'][0] < 3 or body.segments['test'][1] >= sessions:
            raise ValueError('SEGMENTS_OUT_OF_COVERAGE')
    else:
        segments_list = rolling_segments(sessions, body.rolling)
    config = dict(segments=segments_list, params=body.params,
                  factor_version=dataset['factor_version'], factor_spec=dataset['factor_spec'],
                  feature_set=body.feature_set, model_type=body.model_type,
                  env=dict(engine='Qlib', label_horizon_sessions=1, warmup_sessions=3))
    if body.optimize:
        config['optimize'] = True
    if body.candidates:
        config['candidates'] = {f'{i.family}_{i.window}': dict(
            expression=factor_discovery.compile_idea(i), window=i.window) for i in body.candidates}
    if body.composite:
        config['composite'] = factor_eval.freeze_composite(db, space, dataset, body.composite)
    if body.optimize or body.candidates or body.composite:
        if dataset['config']['securities'] < 3:
            raise ValueError('NEED_THREE_SECURITIES')
        warmup = max([3, *(i.window for i in body.candidates),
                      (config.get('composite') or {}).get('warmup', 0)])
        if any(s['train'][1] - max(warmup, s['train'][0]) < 3 or s['valid'][1]-s['valid'][0] < 3
               for s in segments_list):
            raise ValueError('RESEARCH_WINDOW_TOO_SHORT')
    if study:
        config['study'] = study
    if body.project.strip():
        config['project'] = body.project.strip()
    if body.custom_expressions:
        config['custom_expressions'] = body.custom_expressions
    fingerprint = sha256(json.dumps(
        {'v': 1, 'dataset': str(body.dataset_id), **config}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    existing = db.execute(text("""SELECT t.id,t.input_hash FROM tasks t
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='train'
          AND t.idempotency_key=:key"""), dict(space=space, user=user, key=key)).first()
    if existing:
        if existing.input_hash != fingerprint:
            raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(existing.id), False
    task = db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
        VALUES (:space,:user,'train',NULL,:fingerprint,:key) RETURNING id"""),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text('INSERT INTO trainings VALUES (:task,:dataset,CAST(:config AS jsonb))'),
               dict(task=task, dataset=body.dataset_id, config=json.dumps(config)))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def result(db, task, engine_result):
    row = db.execute(text("""SELECT t.workspace_id,tr.dataset_id,tr.config
        FROM trainings tr JOIN tasks t ON t.id=tr.task_id WHERE tr.task_id=:id"""), dict(id=task)).one()
    space = row.workspace_id
    dataset = datasets.get(db, space, row.dataset_id)
    if not dataset or engine_result.get('synthetic') is not False or engine_result.get('mode') != 'point_in_time':
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    lineage = dict(price_source=dataset['config'].get('price_source'), study=row.config.get('study'), project=row.config.get('project'), model_type=engine_result.get('model_type'), feature_set=engine_result.get('feature_set'),
                   dataset_name=dataset['name'], synthetic=engine_result['synthetic'],
                   dataset_version_id=str(row.dataset_id), snapshot_version=engine_result['snapshot_version'],
                   input_snapshot_sha256=sha256(json.dumps(engine_result['input_snapshot'], sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
                   factor_version=row.config.get('factor_version'), factor_spec=row.config.get('factor_spec'),
                   mining=engine_result.get('mining'), composite=engine_result.get('composite'),
                   feature_version=engine_result['feature_version'], features=engine_result['features'],
                   label=engine_result['label'], params=engine_result['model'], seed=engine_result['seed'],
                   dataset_seed=engine_result.get('dataset_seed', dataset['config']['seed']),
                   env=dict(dependency_lock_sha256=engine_result.get('dependency_lock_sha256'),
                            adapter_sha256=engine_result.get('adapter_sha256'),
                            packages=engine_result.get('packages'), python=engine_result.get('python')))
    windows = []
    import artifact_store
    for w in engine_result['windows']:
        artifacts = dict(w['artifacts'])
        stored_model, model_sha = artifact_store.maybe_externalize_text(artifacts['model_text'])
        stored_preds, predictions_sha = artifact_store.maybe_externalize_json(artifacts['predictions'])
        as_of = max(r_['datetime'] for r_ in artifacts['predictions'])
        artifacts['model_text'] = stored_model
        artifacts['predictions'] = stored_preds
        window_lineage = dict(lineage, tuning=w.get('tuning'), oos_metrics=w.get('oos_metrics'), window_index=w['index'], segments=w['segments'],
                              preprocessing_sha256=sha256(json.dumps(artifacts['preprocessing'], sort_keys=True,
                                                                     separators=(',', ':')).encode()).hexdigest())
        model = db.execute(text("""INSERT INTO models(workspace_id,training_task_id,artifact_sha256,lineage)
            VALUES (:space,:task,:hash,CAST(:lineage AS jsonb)) RETURNING id"""),
            dict(space=space, task=task, hash=model_sha, lineage=json.dumps(window_lineage))).scalar()
        prediction = db.execute(text("""INSERT INTO predictions(workspace_id,model_id,artifact_sha256,as_of)
            VALUES (:space,:model,:hash,:as_of) RETURNING id"""),
            dict(space=space, model=model, hash=predictions_sha, as_of=as_of)).scalar()
        windows.append(dict(index=w['index'], model_id=str(model), model_sha256=model_sha,
                            prediction_id=str(prediction), prediction_sha256=predictions_sha, as_of=as_of,
                            artifacts=artifacts, segments=w['segments'], attempts=w['attempts'],
                            tuning=w.get('tuning'), oos_metrics=w.get('oos_metrics'),
                            train_metrics=w.get('train_metrics'), valid_metrics=w.get('valid_metrics'),
                            feature_importance=w.get('feature_importance'),
                            test_usage='evaluation_after_frozen_prediction_and_backtest; no_parameter_selection',
                            metrics=dict(orders=w['attempts'][0]['orders'],
                                         sessions=w['attempts'][0]['sessions'],
                                         fills=w['attempts'][0]['fills'],
                                         train_rows=w['rows']['train'],
                                         valid_rows=w['rows']['valid'],
                                         test_rows=w['rows']['test'],
                                         purged_rows=w['purged_rows'],
                                         requested_boost_rounds=engine_result['model'].get('num_boost_round'),
                                         actual_boost_rounds=w['attempts'][0].get('actual_boost_rounds'))))
    first = windows[0]
    return dict(kind='training_run', schema_version=1, synthetic=False, external_calls=0,
                mode=engine_result['mode'], dataset=dataset, lineage=lineage, num_windows=len(windows),
                input_snapshot=engine_result['input_snapshot'],
                model_id=first['model_id'], model_sha256=first['model_sha256'],
                prediction_id=first['prediction_id'], prediction_sha256=first['prediction_sha256'],
                as_of=first['as_of'], replay_runs=engine_result['replay_runs'],
                metrics=first['metrics'], windows=windows, regimes=engine_result.get('regimes'), combined_oos=engine_result.get('combined_oos'),
                overfit_guard=engine_result.get('overfit_guard'),
                score_semantics=engine_result['score_semantics'],
                artifacts=engine_result['windows'][0]['artifacts'],
                risks=engine_result['risks'], uncertainties=engine_result['uncertainties'])


def _window_artifacts(training, lineage):
    if training is not None and not isinstance(training,dict): raise ValueError('TRAINING_ARTIFACT_INVALID')
    window_index = (lineage or {}).get('window_index', 0)
    windows = (training or {}).get('windows')
    if windows is not None:
        if not isinstance(windows,list) or type(window_index) is not int or not 0<=window_index<len(windows):
            raise ValueError('TRAINING_WINDOW_MISSING')
        if not isinstance(windows[window_index],dict): raise ValueError('TRAINING_ARTIFACT_INVALID')
        artifacts=windows[window_index].get('artifacts',{})
    else: artifacts=(training or {}).get('artifacts',{})
    if not isinstance(artifacts,dict): raise ValueError('TRAINING_ARTIFACT_INVALID')
    return artifacts


def list_models(db, space):
    import model_research
    import model_monitors
    rows = db.execute(text('SELECT * FROM quant_pit_models WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'),
                      dict(space=space))
    items = []
    for r in rows:
        payload = db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),
                            dict(id=r.training_task_id))
        artifacts = _window_artifacts(payload, r.lineage)
        import artifact_store
        artifact_store.load_text(artifacts.get('model_text'), r.artifact_sha256)
        if r.lineage.get('preprocessing_sha256') and sha256(json.dumps(artifacts.get('preprocessing'), sort_keys=True,
                                                                     separators=(',', ':')).encode()).hexdigest() != r.lineage['preprocessing_sha256']:
            raise ValueError('MODEL_INTEGRITY_FAILED')
        items.append(dict(id=str(r.id), training_task_id=str(r.training_task_id),
                          monitor=model_monitors.status(db,r.id),
                          review=model_research.history(db, r.id),
                          drift=model_research.drift(artifacts.get('evaluation')),
                          artifact_sha256=r.artifact_sha256, lineage=r.lineage,
                          created_at=r.created_at.isoformat()))
    return items


def prediction_scores(db, space, prediction_id):
    import artifact_store
    row = db.execute(text("""
        SELECT p.artifact_sha256, m.lineage, r.payload
        FROM quant_pit_predictions p JOIN quant_pit_models m ON m.id=p.model_id AND m.workspace_id=p.workspace_id
        JOIN task_results r ON r.task_id=m.training_task_id
        WHERE p.workspace_id=:space AND p.id=:prediction_id
    """), dict(space=space, prediction_id=prediction_id)).first()
    if not row:
        raise ValueError('PREDICTION_MISSING')
    artifacts = _window_artifacts(row.payload, row.lineage)
    scores = artifact_store.load_json(artifacts.get('predictions'), row.artifact_sha256)
    return dict(prediction_id=str(prediction_id), synthetic=row.payload.get('synthetic'),
                items=[dict(date=s['datetime'], instrument=s['instrument'], score=s['score'],
                            available_at=s.get('available_at')) for s in scores])


def list_predictions(db, space):
    rows = db.execute(text("""SELECT p.*,m.training_task_id,m.lineage FROM quant_pit_predictions p JOIN quant_pit_models m ON m.id=p.model_id
        WHERE p.workspace_id=:space ORDER BY p.created_at DESC,p.id LIMIT 50"""), dict(space=space))
    items = []
    for r in rows:
        payload = db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),
                            dict(id=r.training_task_id))
        artifacts = _window_artifacts(payload, r.lineage)
        import artifact_store
        artifact_store.load_json(artifacts.get('predictions'), r.artifact_sha256)
        items.append(dict(id=str(r.id), model_id=str(r.model_id), training_task_id=str(r.training_task_id),
                          lineage=r.lineage, artifact_sha256=r.artifact_sha256,
                          as_of=r.as_of.isoformat(), created_at=r.created_at.isoformat()))
    return items
