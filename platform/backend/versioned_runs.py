"""Frozen versioned inputs over the existing backtest task/worker boundaries."""
import copy
import sys
import importlib.metadata
from pathlib import Path
from hashlib import sha256
from sqlalchemy import text
from strategy_versions import digest,encoded
import strategy_versions
import backtest_metrics

PLATFORM=Path(__file__).resolve().parents[1]


def environment():
    from engines import qlib_env
    paths=['backend/engines/qlib_local.py','backend/engines/qlib_process.py',
           'backend/engines/qlib_pipeline.py','backend/engines/feature_library.py',
           'backend/engines/predict_backtest_local.py','backend/engines/predict_backtest_process.py',
           'backend/backtests.py','backend/backtest_metrics.py',
           'backend/versioned_runs.py','backend/strategy_versions.py','backend/prediction_backtests.py',
           'backend/engines/feature_contract.py','backend/engines/train_local.py',
           'backend/benchmark_library.py','backend/performance_eval.py',
           'backend/robustness_eval.py','backend/overfit_guard.py']
    qlib_python = qlib_env.resolve_qlib_python()
    venv_root = qlib_python.parent.parent
    site_candidates = [
        venv_root / 'Lib' / 'site-packages',
        *(sorted((venv_root / 'lib').glob('python*/site-packages')) if (venv_root / 'lib').is_dir() else []),
    ]
    site_paths = [str(p) for p in site_candidates if p.is_dir()]
    distributions = importlib.metadata.distributions(path=site_paths) if site_paths else importlib.metadata.distributions()
    packages={d.metadata['Name']:d.version for d in distributions if d.metadata['Name'].lower().replace('_','-') in ('pyqlib','lightgbm','pandas','numpy','scikit-learn')}
    if len(packages)!=5: raise ValueError('REPRODUCTION_ENVIRONMENT_UNAVAILABLE')
    return dict(adapter_hashes={p:sha256((PLATFORM/p).read_bytes()).hexdigest() for p in paths},packages=packages,
                python_binary_sha256=sha256(qlib_python.read_bytes()).hexdigest(),
                application_python=sys.version.split()[0])


def source(db,space,config):
    if config['kind']=='prediction_topk_dropout':
        import prediction_backtests
        current=strategy_versions.prediction_source(db,space,config['provenance']['prediction_id'])
        if current!=config['provenance']: raise ValueError('STRATEGY_SOURCE_CHANGED')
        inputs,_=prediction_backtests.evidence(db,space,config['provenance']['prediction_id'])
        inputs['strategy']=dict(config['params'])
        return dict(kind='prediction',inputs=inputs)
    import backtests
    import synthetic_universe
    if config['provenance']:
        provenance=config['provenance']
        report=db.execute(text("SELECT r.payload,r.sha256 FROM task_results r JOIN tasks t ON t.id=r.task_id WHERE t.id=:id AND t.workspace_id=:space AND t.status='succeeded' AND t.operation='analysis'"),dict(id=provenance['report_id'],space=space)).first()
        if report is None or digest(report.payload)!=report.sha256 or report.sha256!=provenance['report_sha256']:
            raise ValueError('REPORT_INTEGRITY_FAILED')
        try: _,_,bars=backtests.source_rows(db,space,config['provenance'])
        except OSError as error: raise ValueError('RUN_SOURCE_UNAVAILABLE') from error
    else: bars=synthetic_universe.ohlcv()
    return dict(kind='rule',bars=bars)


def _stable_source(src):
    if not isinstance(src, dict) or src.get('kind') != 'prediction':
        return src
    inputs = dict(src.get('inputs') or {})
    for key in ('verification', 'quality', 'calendar_version'):
        inputs.pop(key, None)
    return dict(src, inputs=inputs)


def validate(db,space,frozen,require_environment=True):
    version=strategy_versions.get(db,space,frozen['strategy_version_id'])
    if version['sha256']!=frozen['strategy_sha256'] or version['config']!=frozen['strategy_config']:
        raise ValueError('STRATEGY_VERSION_INTEGRITY_FAILED')
    if require_environment and environment()!=frozen['environment']: raise ValueError('REPRODUCTION_ENVIRONMENT_UNAVAILABLE')
    if require_environment:
        import cn_market_rules
        import exchange_calendar
        if frozen.get('calendar_version') and frozen['calendar_version'] != exchange_calendar.version_id():
            raise ValueError('CALENDAR_VERSION_INCOMPATIBLE')
        if frozen.get('rule_version') and frozen['rule_version'] != cn_market_rules.RULE_VERSION:
            raise ValueError('RULE_VERSION_INCOMPATIBLE')
    if _stable_source(source(db,space,version['config']))!=_stable_source(frozen['source']):
        raise ValueError('REPRODUCTION_INPUT_UNAVAILABLE')


def submit(db,space,user,key,version_id,engine='qlib',reproduced_from=None,frozen=None):
    if engine not in ('qlib','baseline'): raise ValueError('INVALID_ENGINE')
    db.execute(text('SELECT id FROM workspaces WHERE id=:space FOR UPDATE'),dict(space=space))
    version=strategy_versions.get(db,space,version_id)
    config=version['config']
    if config['kind']=='prediction_topk_dropout' and engine!='qlib': raise ValueError('INVALID_ENGINE')
    kind='predict_backtest' if config['kind']=='prediction_topk_dropout' else 'backtest'
    if frozen is None:
        import cn_market_rules
        import exchange_calendar
        frozen=dict(schema_version=1,strategy_version_id=str(version_id),strategy_sha256=version['sha256'],
                    strategy_config=config,engine=engine,source=source(db,space,config),environment=environment(),
                    calendar_version=exchange_calendar.version_id(), rule_version=cn_market_rules.RULE_VERSION,
                    fee_assumptions=cn_market_rules.rule_snapshot())
    else: validate(db,space,frozen)
    if frozen['source']['kind']=='rule':
        sessions=len(set(b['date'] for b in frozen['source']['bars']))
        if sessions<config['params']['window']+(3 if engine=='qlib' else 2): raise ValueError('BACKTEST_EVIDENCE_TOO_SHORT')
    fingerprint=digest(dict(frozen=frozen,reproduced_from=str(reproduced_from) if reproduced_from else None))
    prior=db.execute(text('SELECT id,input_hash FROM tasks WHERE workspace_id=:space AND owner_id=:user AND operation=:kind AND idempotency_key=:key'),
                     dict(space=space,user=user,kind=kind,key=key)).first()
    if prior:
        if prior.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(prior.id),False
    task=db.scalar(text('INSERT INTO tasks(workspace_id,owner_id,operation,input_hash,idempotency_key) VALUES (:space,:user,:kind,:hash,:key) ON CONFLICT (workspace_id,owner_id,operation,idempotency_key) DO NOTHING RETURNING id'),
                   dict(space=space,user=user,kind=kind,hash=fingerprint,key=key))
    if task is None: raise ValueError('IDEMPOTENCY_CONFLICT')
    if kind=='backtest':
        db.execute(text('INSERT INTO backtests VALUES (:id,:strategy,CAST(:config AS jsonb))'),
                   dict(id=task,strategy=version['family_id'],config=encoded(dict(engine=engine,strategy_version_id=str(version_id)))))
    else:
        db.execute(text('INSERT INTO prediction_backtests VALUES (:id,:pred,CAST(:config AS jsonb))'),
                   dict(id=task,pred=config['provenance']['prediction_id'],config=encoded(dict(strategy=config['params'],strategy_version_id=str(version_id)))))
    db.execute(text('INSERT INTO versioned_runs VALUES (:task,:version,CAST(:frozen AS jsonb),:hash,:original)'),
               dict(task=task,version=version_id,frozen=encoded(frozen),hash=digest(frozen),original=reproduced_from))
    import tasks
    tasks.enqueue(db,task,1)
    return str(task),True


def load(db,task,require_environment=True):
    row=db.execute(text('SELECT v.*,t.workspace_id FROM versioned_runs v JOIN tasks t ON t.id=v.task_id WHERE v.task_id=:id'),dict(id=task)).one()
    if digest(row.frozen_input)!=row.input_sha256: raise ValueError('RUN_INPUT_INTEGRITY_FAILED')
    validate(db,row.workspace_id,row.frozen_input,require_environment)
    return row


def execute(row,check_live):
    frozen=row.frozen_input
    config=frozen['strategy_config']
    src=frozen['source']
    if src['kind']=='prediction':
        from engines.predict_backtest_process import run
        raw=run(check_live,src['inputs'])
        orders=[dict(side='buy' if o['direction']==1 else 'sell',instrument_id=o['instrument'],date=o['executed_at'],
                     price=o['price'],shares=o['filled'],fee=o['cost'],signal_available_at=o['signal_available_at']) for o in raw['orders']]
        expected=config['params']
        if raw.get('actual_strategy')!=expected: raise ValueError('STRATEGY_PARAMETERS_MISMATCH')
        result=dict(raw,orders=orders,kind='prediction_backtest',
                    verification=src['inputs'].get('verification'), quality=src['inputs'].get('quality'))
    elif frozen['engine']=='qlib':
        from engines.qlib_process import run
        bars=src['bars']
        synthetic=all(b['instrument_id'].startswith('SYNTH_') for b in bars)
        result=run(check_live,config['params']['window'],rows={'bars':bars} if synthetic else bars)
    else:
        import backtests
        orders,equity,_=backtests._run_backtest(config,src['bars'],precise=True)
        result=dict(kind='rule_baseline_backtest',orders=orders,equity=equity,source_bars=src['bars'],
                    execution=dict(account=100000.0,open_cost=0.0005,close_cost=0.0015,min_cost=0,trade_unit=1,
                                   price_basis='raw_CNY',restrictions=['no_tax_or_slippage_model']),replay_runs=1)
    execution=result['execution']
    curve=result['equity']
    source_id=src['inputs']['snapshot_version'] if src['kind']=='prediction' else digest(src['bars'])
    universe=sorted({b.get('instrument_id',b.get('instrument')) for b in result.get('source_bars',[])})
    dates=[p['date'] for p in curve]
    if src['kind']=='prediction':
        calendar=sorted({b['date'] for b in src['inputs']['input_snapshot']['bars']})
        start,end=src['inputs']['segments']['test']
        expected_dates=calendar[start+1:end+1]
    else:
        calendar=sorted({b['date'] for b in src['bars']})
        expected_dates=calendar[config['params']['window']+1:-1] if frozen['engine']=='qlib' else calendar
    if dates!=expected_dates: raise ValueError('EQUITY_CALENDAR_INVALID')
    manifest=dict(schema_version=1,data_snapshot=source_id,universe=universe,dates=dates,
                  currency='CNY',initial_cash=100000.0,benchmark='synthetic_zero_return_series',
                  metric_schema=backtest_metrics.SCHEMA,mode='exploratory',price_basis='raw_CNY',
                  execution={k:v for k,v in execution.items() if k not in ('signal','topk','n_drop')},
                  engine=frozen['engine'],environment=frozen['environment'],
                  strategy_version_id=frozen['strategy_version_id'],strategy_sha256=frozen['strategy_sha256'],
                  strategy=config,seed=src.get('inputs',{}).get('seed',0),
                  input_sha256=row.input_sha256,signal_available='source available_at; next allowed session open',
                  restrictions=['SYNTHETIC_ONLY','STRICT_UNAVAILABLE'])
    prediction = src['kind']=='prediction'
    if prediction:
        if result.get('synthetic') is not False or result.get('mode') != 'point_in_time':
            raise ValueError('REAL_PIT_SOURCE_REQUIRED')
        manifest.update(mode=result['mode'], benchmark=execution['benchmark'],
                        price_basis=execution['price_basis'], restrictions=execution['restrictions'])
    metrics=backtest_metrics.compute(curve,result['orders'],100000.0,benchmark=manifest['benchmark'])
    if prediction:
        if result.get('benchmark_return') is None:
            metrics['values']['relative_return'] = backtest_metrics.value(reason='BENCHMARK_UNAVAILABLE')
        else:
            relative = metrics['values']['total_return']['value'] - result['benchmark_return']
            metrics['values']['relative_return'] = backtest_metrics.value(relative)
        manifest.update(calendar_version=result.get('calendar_version') or frozen.get('calendar_version'),
                        rule_version=result.get('rule_version') or frozen.get('rule_version'),
                        fee_breakdown=result.get('fee_breakdown'), verification=result.get('verification'),
                        quality=result.get('quality'))
    payload = dict(result,synthetic=not prediction,external_calls=0,mode=manifest['mode'],
                strategy=dict(id=str(row.version_id),**config),strategy_version_id=str(row.version_id),
                reproduced_from=str(row.reproduced_from) if row.reproduced_from else None,
                manifest=manifest,manifest_sha256=digest(manifest),standard_metrics=metrics,
                metrics=dict(orders=len(result['orders']),sessions=len(curve),final_cash=curve[-1]['cash'],
                             final_equity=curve[-1]['equity'],return_rate=metrics['values']['total_return']['value']),
                risks=manifest['restrictions'])
    if prediction:
        import performance_eval
        payload = performance_eval.attach(payload, predictions=src['inputs'].get('predictions'))
        extra = payload['evaluation']['values']
        for key in ('excess_return', 'tracking_error', 'information_ratio',
                    'max_drawdown_recovery_sessions', 'cost_share'):
            metrics['values'][key] = extra[key]
        payload['standard_metrics'] = metrics
    return payload


def read(db,space,user,task,kind=None):
    row=db.execute(text('SELECT t.*,r.payload,r.sha256 FROM tasks t LEFT JOIN task_results r ON r.task_id=t.id WHERE t.id=:id AND t.workspace_id=:space AND t.owner_id=:user'),dict(id=task,space=space,user=user)).first()
    expected={'backtest':'backtest','prediction_backtest':'predict_backtest'}
    if row is None or row.operation not in ('backtest','predict_backtest') or (kind and row.operation!=expected[kind]):
        raise ValueError('RUN_MISSING')
    if row.operation == 'predict_backtest':
        linked = db.scalar(text('''SELECT pb.task_id FROM prediction_backtests pb
            JOIN quant_pit_predictions p ON p.id=pb.prediction_id
            WHERE pb.task_id=:id AND p.workspace_id=:space'''),dict(id=task,space=space))
        if not linked or (row.payload is not None and row.payload.get('synthetic') is not False):
            raise ValueError('RUN_MISSING')
    if row.payload is not None:
        if digest(row.payload)!=row.sha256: raise ValueError('RUN_RESULT_INTEGRITY_FAILED')
        if row.payload.get('manifest') and digest(row.payload['manifest'])!=row.payload.get('manifest_sha256'):
            raise ValueError('RUN_MANIFEST_INTEGRITY_FAILED')
        registered=db.scalar(text('SELECT task_id FROM versioned_runs WHERE task_id=:id'),dict(id=task))
        if registered:
            frozen=load(db,task,require_environment=False)
            compatible=environment()==frozen.frozen_input['environment']
        else:
            compatible=False
            provenance=(row.payload.get('strategy') or {}).get('provenance') or {}
            if row.operation=='backtest' and provenance:
                source(db,space,dict(kind='close_momentum',params=row.payload['strategy'].get('params',{}),provenance=provenance))
            elif row.operation=='predict_backtest' and row.payload.get('prediction_id'):
                import prediction_backtests
                prediction_backtests.load(db,task)
    else: compatible=False
    context = {}
    if row.operation == 'backtest':
        import backtests
        context = backtests.input_context(db, space, user, [str(row.id)]).get(str(row.id), {})
    return dict(**context,run_id=str(row.id),kind='backtest' if row.operation=='backtest' else 'prediction_backtest',
                status=row.status,result=row.payload,result_sha256=row.sha256,
                reproducible=bool(row.payload and row.payload.get('manifest') and compatible),
                reason=None if row.payload and row.payload.get('manifest') and compatible else ('REPRODUCTION_ENVIRONMENT_UNAVAILABLE' if row.payload and row.payload.get('manifest') else 'LEGACY_MANIFEST_UNAVAILABLE'))


def reproduce(db,space,user,task,key,kind):
    row=load(db,task)
    detail=read(db,space,user,task,kind)
    if detail['status']!='succeeded' or not detail['reproducible']: raise ValueError('REPRODUCTION_INPUT_UNAVAILABLE')
    return submit(db,space,user,key,row.version_id,row.frozen_input['engine'],task,copy.deepcopy(row.frozen_input))
