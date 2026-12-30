"""Independent prediction-driven backtest runs over a registered frozen prediction."""
from hashlib import sha256
import json

from sqlalchemy import text
import trainings

STRATEGY = dict(kind='prediction_topk_dropout', version=1, topk=2, n_drop=1,
                signal='frozen_prediction', execution='next_session_open', mode='point_in_time')


def submit(db, space, user, key, prediction_id):
    row = db.execute(text("SELECT id FROM quant_pit_predictions WHERE workspace_id=:space AND id=:id"),
                     dict(space=space, id=prediction_id)).first()
    if row is None:
        raise ValueError('PREDICTION_MISSING')
    existing = db.execute(text("""SELECT t.id,b.prediction_id FROM tasks t JOIN prediction_backtests b ON b.task_id=t.id
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='predict_backtest'
          AND t.idempotency_key=:key"""),
        dict(space=space, user=user, key=key, id=prediction_id)).first()
    if existing:
        if str(existing.prediction_id) != str(prediction_id):
            raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(existing.id), False
    fingerprint = sha256(f"predict_backtest:v1:{prediction_id}".encode()).hexdigest()
    task = db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
        VALUES (:space,:user,'predict_backtest',NULL,:fingerprint,:key) RETURNING id"""),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text('INSERT INTO prediction_backtests VALUES (:task,:pred,CAST(:config AS jsonb))'),
               dict(task=task, pred=prediction_id, config=json.dumps(dict(schema_version=2, strategy=STRATEGY))))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def load(db, task):
    context=db.execute(text('SELECT pb.prediction_id,pb.config,t.workspace_id FROM prediction_backtests pb JOIN tasks t ON t.id=pb.task_id WHERE pb.task_id=:id'),dict(id=task)).one()
    config,row=evidence(db,context.workspace_id,context.prediction_id)
    config['strategy']=context.config.get('strategy',STRATEGY)
    return config,row


def evidence(db, space, prediction_id):
    row = db.execute(text("""
        SELECT p.id AS prediction_id,p.model_id, p.artifact_sha256 AS prediction_sha256, p.as_of,
               m.training_task_id, m.lineage, m.artifact_sha256 AS model_sha256,
               m.workspace_id, d.config AS dataset_config,
               tr.config AS training_config
        FROM quant_pit_predictions p
        JOIN quant_pit_models m ON m.id=p.model_id
        JOIN trainings tr ON tr.task_id=m.training_task_id
        JOIN quant_pit_datasets d ON d.id=CAST(m.lineage->>'dataset_version_id' AS uuid)
        WHERE p.id=:id AND p.workspace_id=:space
          AND m.workspace_id=:space AND d.workspace_id=:space"""), dict(id=prediction_id,space=space)).first()
    if row is None: raise ValueError('PREDICTION_MISSING')
    payload = db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),
                        dict(id=row.training_task_id))
    training = payload if payload else None
    lineage = row.lineage or {}
    window_index = lineage.get('window_index', 0)
    artifacts = trainings._window_artifacts(training, lineage)
    import artifact_store
    predictions = artifacts.get('predictions')
    if not predictions:
        raise ValueError('PREDICTION_EVIDENCE_MISSING')
    predictions = artifact_store.load_json(predictions, row.prediction_sha256)
    if not isinstance(predictions,list) or not predictions:
        raise ValueError('PREDICTION_EVIDENCE_MISSING')
    if sha256(json.dumps(predictions, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest() != row.prediction_sha256:
        raise ValueError('PREDICTION_INTEGRITY_FAILED')
    if row.as_of.isoformat()!=max(p['datetime'] for p in predictions): raise ValueError('PREDICTION_LINEAGE_MISMATCH')
    import datasets
    ds_id = lineage.get('dataset_version_id')
    registered = datasets.get(db, space, ds_id) if ds_id else None
    if registered is None or not (registered.get('verification') or {}).get('verified'):
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    if (registered.get('quality') or {}).get('status') != 'ready':
        raise ValueError('DATASET_QUALITY_LIMITED' if (registered.get('quality') or {}).get('status') == 'limited'
                         else 'DATASET_QUALITY_BLOCKED')
    model_text = artifact_store.load_text(artifacts.get('model_text'), row.model_sha256)
    preprocessing_hash = lineage.get('preprocessing_sha256')
    if preprocessing_hash and sha256(json.dumps(artifacts.get('preprocessing'), sort_keys=True,separators=(',', ':')).encode()).hexdigest() != preprocessing_hash:
        raise ValueError('MODEL_INTEGRITY_FAILED')
    snapshot = (training or {}).get('input_snapshot')
    if not snapshot or sha256(json.dumps(snapshot,sort_keys=True,separators=(',', ':')).encode()).hexdigest() != lineage.get('input_snapshot_sha256'):
        raise ValueError('PREDICTION_SNAPSHOT_INTEGRITY_FAILED')
    segments = row.training_config['segments'][window_index]
    config = dict(verified_pit=True, securities=row.dataset_config['securities'],
                  sessions=row.dataset_config['sessions'],
                  seed=row.dataset_config['seed'],
                  predictions=predictions,
                  prediction_sha256=row.prediction_sha256,
                  feature_set=row.training_config.get('feature_set', 'basic_4'),
                  custom_expressions=row.training_config.get('custom_expressions'),
                  composite=row.training_config.get('composite'), mining=lineage.get('mining'),
                  feature_version=lineage.get('feature_version'),
                  snapshot_version=lineage.get('snapshot_version'),
                  model_sha256=row.model_sha256, segments=segments,
                  input_snapshot=snapshot,
                  strategy=dict(STRATEGY),
                  verification=registered.get('verification'),
                  quality=registered.get('quality'),
                  calendar_version=(registered.get('calendar') or {}).get('version')
                  or registered.get('config', {}).get('calendar_version'))
    return config, row


def _registered_meta(db, task):
    context = db.execute(text(
        'SELECT pb.prediction_id,t.workspace_id FROM prediction_backtests pb JOIN tasks t ON t.id=pb.task_id WHERE pb.task_id=:id'),
        dict(id=task)).one()
    config, _ = evidence(db, context.workspace_id, context.prediction_id)
    return dict(verification=config.get('verification'), quality=config.get('quality'),
                calendar_version=config.get('calendar_version'))


def result(db, task, engine_result):
    row = db.execute(text("SELECT prediction_id,config FROM prediction_backtests WHERE task_id=:id"),
                     dict(id=task)).one()
    orders = [dict(side='buy' if o['direction'] == 1 else 'sell', instrument_id=o['instrument'],
                   date=o['executed_at'], price=o['price'], shares=o['filled'], fee=o['cost'],
                   signal_available_at=o['signal_available_at']) for o in engine_result['orders']]
    final = engine_result['equity'][-1]
    if engine_result.get('synthetic') is not False or engine_result.get('mode') != 'point_in_time':
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    meta = _registered_meta(db, task)
    payload = dict(kind='prediction_backtest', schema_version=1, synthetic=False, external_calls=0,
                report_id=str(task),
                mode=engine_result['mode'], prediction_id=str(row.prediction_id),
                prediction_sha256=engine_result['prediction_sha256'],
                strategy=row.config.get('strategy', STRATEGY),
                snapshot_version=engine_result['snapshot_version'],
                feature_version=engine_result['feature_version'],
                model_sha256=engine_result['model_sha256'],
                execution=engine_result['execution'], benchmark_return=engine_result['benchmark_return'], replay_runs=engine_result['replay_runs'],
                source_bars=engine_result['source_bars'],
                input_evidence=engine_result['input_evidence'],
                verification=engine_result.get('verification') or meta.get('verification'),
                quality=engine_result.get('quality') or meta.get('quality'),
                calendar_version=engine_result.get('calendar_version') or meta.get('calendar_version'),
                rule_version=engine_result.get('rule_version'),
                fee_breakdown=engine_result.get('fee_breakdown'),
                rejects=engine_result.get('rejects') or [],
                ledger=engine_result.get('ledger'),
                benchmark=engine_result.get('benchmark') or dict(
                    name='equal_weight_universe_close_to_close',
                    definition='equal-weight close-to-close return of the frozen universe; halt days excluded from tradable inputs',
                    missing_relative_when_unavailable=True),
                metrics=dict(orders=len(orders), sessions=engine_result['sessions'],
                             final_cash=final['cash'], final_equity=final['equity'],
                             return_rate=final['equity'] / 100000.0 - 1),
                orders=orders, equity=engine_result['equity'],
                risks=['POINT_IN_TIME_BOUNDED', 'NOT_INVESTMENT_ADVICE'],
                uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'])
    predictions = None
    try:
        config, _ = load(db, task)
        predictions = config.get('predictions')
    except ValueError:
        predictions = None
    import performance_eval
    return performance_eval.attach(payload, predictions=predictions)
