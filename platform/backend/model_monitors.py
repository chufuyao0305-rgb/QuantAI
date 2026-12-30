"""Opt-in, workspace-scoped observations on extended PIT snapshots."""
import json
import logging
import os
from pathlib import Path
import subprocess
import threading
import time
from uuid import uuid4

from pydantic import BaseModel, StrictBool
from sqlalchemy import text

import artifact_store
import datasets
import model_research
import prediction_backtests
import trainings
from engines.qlib_env import resolve_qlib_python


class Toggle(BaseModel, extra='forbid'):
    enabled: StrictBool


def status(db, model):
    row = db.execute(text('SELECT * FROM model_monitors WHERE model_id=:id'), dict(id=model)).first()
    if not row:
        return None
    return dict(enabled=row.enabled, status=row.status, checked_at=row.checked_at.isoformat() if row.checked_at else None,
                report=row.report, next_check=row.next_check.isoformat() if row.enabled else None)


def configure(db, space, user, model, enabled):
    lineage = db.scalar(text('SELECT lineage FROM models WHERE workspace_id=:space AND id=:id AND id IN (SELECT id FROM quant_pit_models) FOR UPDATE'),
                        dict(space=space, id=model))
    if not lineage:
        raise ValueError('MODEL_MISSING')
    if enabled:
        if lineage.get('synthetic') is not False or not lineage.get('model_type'):
            raise ValueError('PIT_MODEL_REQUIRED')
        combo = lineage.get('composite') or {}
        if combo.get('industry') or combo.get('size'):
            raise ValueError('FROZEN_EXPOSURES_ONLY')
        if model_research.history(db, model)['stage'] in ('paused','retired'):
            raise ValueError('MODEL_INACTIVE')
    db.execute(text('''INSERT INTO model_monitors(model_id,enabled,changed_by,status)
        VALUES (:id,:enabled,:user,:status)
        ON CONFLICT(model_id) DO UPDATE SET enabled=excluded.enabled,changed_by=excluded.changed_by,
        status=excluded.status,claim=NULL,next_check=now()'''),
        dict(id=model, enabled=enabled, user=user, status='pending' if enabled else 'off'))
    return status(db, model)


def prepare(db, model, space, previous):
    prediction = db.scalar(text('SELECT id FROM quant_pit_predictions WHERE workspace_id=:space AND model_id=:id'),
                           dict(space=space, id=model))
    config, row = prediction_backtests.evidence(db, space, prediction)
    old = config.pop('input_snapshot')['bars']
    cutoff = max(b['date'] for b in old)
    minimum = (previous or {}).get('end', cutoff)
    baseline = {(b['instrument_id'],b['date']):b for b in old}
    candidates = db.execute(text('''SELECT * FROM quant_pit_datasets WHERE workspace_id=:space AND kind='pit_real'
        AND (config->>'securities')::int=:n AND (config->>'sessions')::int>:sessions
        AND config->>'price_basis'=:basis ORDER BY (config->>'sessions')::int DESC,created_at DESC'''),
        dict(space=space, n=config['securities'], sessions=config['sessions']+(previous or {}).get('sessions',0),
             basis=row.dataset_config['price_basis']))
    for ds in candidates:
        raw = datasets.pit_backtest.load(db, space, ds.config['pit_dataset_id'])
        try:
            datasets._price_source(raw)
            bars, symbols, dates, basis = datasets._dense_pit_bars(raw, prefer_adjust=ds.config['prefer_adjust'])
        except ValueError:
            continue
        if dates[-1] <= minimum or basis != row.dataset_config['price_basis']:
            continue
        prefix = {(b['instrument_id'],b['date']):b for b in bars if b['date'] <= cutoff}
        if prefix != baseline:
            continue
        actual = {(b['instrument'],b['date']) for b in raw['bars'] if b['date']>cutoff and b['open'] and b['close']}
        if any((s,d) not in actual for s in symbols for d in dates if d>cutoff):
            continue
        payload = db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),dict(id=row.training_task_id))
        artifacts = trainings._window_artifacts(payload, row.lineage)
        config.update(fit_sessions=config['sessions'], model_type=row.lineage['model_type'],
                      baseline_metrics=row.lineage.get('oos_metrics') or {})
        return dict(config=config, cutoff=cutoff, bars=bars, dataset_id=str(ds.id),
                    preprocessing=artifacts['preprocessing'],
                    model=artifact_store.load_text(artifacts['model_text'], row.model_sha256))
    return None


def infer(data):
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','PATHEXT','SYSTEMDRIVE'}}
    env['PYTHONUTF8'] = '1'
    process = subprocess.run([str(resolve_qlib_python()), str(Path(__file__).parent/'engines'/'monitor_local.py')],
        input=json.dumps(data,allow_nan=False), capture_output=True, encoding='utf-8', env=env,
        timeout=120, check=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    return dict(json.loads(process.stdout.strip().splitlines()[-1]), dataset_id=data['dataset_id'], cutoff=data['cutoff'])


def check_one(engine):
    token = uuid4()
    with engine.begin() as db:
        row = db.execute(text('''SELECT w.model_id,m.workspace_id,w.report FROM model_monitors w
            JOIN quant_pit_models m ON m.id=w.model_id WHERE w.enabled AND w.next_check<=now()
            ORDER BY w.next_check LIMIT 1 FOR UPDATE OF w SKIP LOCKED''')).first()
        if not row:
            return False
        db.execute(text("""UPDATE model_monitors SET claim=:token, next_check=now()+interval '5 minutes',
            status='checking' WHERE model_id=:id"""),dict(id=row.model_id,token=token))
    report = None
    try:
        with engine.begin() as db:
            data = prepare(db,row.model_id,row.workspace_id,row.report)
        if data:
            report = infer(data)
        state = report['status'] if report else 'waiting'
    except Exception:
        logging.exception('PIT model observation failed for %s', row.model_id)
        state = 'error'
    with engine.begin() as db:
        saved = db.scalar(text("""UPDATE model_monitors SET claim=NULL, status=:state, checked_at=now(),
            next_check=now()+interval '15 minutes', report=coalesce(CAST(:report AS jsonb),report)
            WHERE model_id=:id AND enabled AND claim=:token RETURNING model_id"""),
            dict(id=row.model_id,token=token,state=state,report=json.dumps(report) if report else None))
        if saved and report:
            db.execute(text('''INSERT INTO model_observations(model_id,dataset_id,report)
                VALUES (:model,:dataset,CAST(:report AS jsonb)) ON CONFLICT DO NOTHING'''),
                dict(model=saved,dataset=report['dataset_id'],report=json.dumps(report)))
    return True


def start(engine):
    def loop():
        while True:
            try:
                if check_one(engine):
                    continue
            except Exception:
                logging.exception('Model monitor dispatcher unavailable')
            time.sleep(30)
    threading.Thread(target=loop,name='model-observations',daemon=True).start()
