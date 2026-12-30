"""quant routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403
import lake_research
import model_research
import factor_discovery
import model_monitors

router = APIRouter()


@router.get('/api/v1/strategies')
def list_strategies(req: Request):
    import strategies
    def lookup(db, space, user):
        return reply(req, dict(items=strategies.read(db, space)))
    return authenticated(req, 'strategy_read', task_handler=lookup, permission='strategies.read')

@router.get('/api/v1/strategy-deployments')
def list_strategy_deployments(req: Request):
    import strategy_deployments
    def lookup(db, space, user):
        return reply(req, dict(items=strategy_deployments.list_deployments(db, space, user)))
    return authenticated(req, 'strategy_deployment_list', task_handler=lookup, permission='strategies.read')

@router.post('/api/v1/strategy-deployments')
def create_strategy_deployment(req: Request, body: dict):
    import strategy_deployments
    try:
        parsed = strategy_deployments.DeploymentCreate(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_DEPLOYMENT')
    def save(db, space, user):
        try:
            row = strategy_deployments.create_deployment(db, space, user, parsed)
        except ValueError as error:
            code = str(error)
            return reply(req, status=404 if 'MISSING' in code else 409, code=code)
        audit(db, req, 'strategy_deployment_created', user, space)
        return reply(req, row, 201)
    return authenticated(req, 'strategy_deployment_create', task_handler=save, permission='strategies.manage')

@router.patch('/api/v1/strategy-deployments/{deployment_id}/status')
def update_strategy_deployment_status(req: Request, deployment_id: UUID, body: dict):
    import strategy_deployments
    try:
        parsed = strategy_deployments.DeploymentStatusUpdate(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_DEPLOYMENT_STATUS')
    def save(db, space, user):
        try:
            row = strategy_deployments.set_status(db, space, user, deployment_id, parsed.status)
        except ValueError as error:
            return reply(req, status=404, code=str(error))
        audit(db, req, 'strategy_deployment_status', user, space)
        return reply(req, row)
    return authenticated(req, 'strategy_deployment_status', task_handler=save, permission='strategies.manage')

@router.post('/api/v1/strategy-deployments/{deployment_id}/run')
def run_strategy_deployment(req: Request, deployment_id: UUID, idempotency_key: UUID = Header()):
    import strategy_deployments
    def execute(db, space, user):
        try:
            row = strategy_deployments.run_deployment(db, space, user, deployment_id, idempotency_key)
        except ValueError as error:
            code = str(error)
            return reply(req, status=404 if 'MISSING' in code else 409, code=code)
        audit(db, req, 'strategy_deployment_run', user, space)
        return reply(req, row)
    return authenticated(req, 'strategy_deployment_run', task_handler=execute, permission='strategies.manage')

@router.get('/api/v1/strategy-deployments/{deployment_id}/runs')
def list_strategy_deployment_runs(req: Request, deployment_id: UUID):
    import strategy_deployments
    def lookup(db, space, user):
        try:
            return reply(req, dict(items=strategy_deployments.list_runs(db, space, user, deployment_id)))
        except ValueError as error:
            return reply(req, status=404, code=str(error))
    return authenticated(req, 'strategy_deployment_runs', task_handler=lookup, permission='strategies.read')

@router.get('/api/v1/strategies/{strategy_id}')
def get_strategy(req: Request, strategy_id: UUID):
    import strategies
    def lookup(db, space, user):
        row = strategies.get(db, space, strategy_id)
        if row is None:
            return reply(req, status=404, code='STRATEGY_MISSING')
        return reply(req, row)
    return authenticated(req, 'strategy_read', task_handler=lookup, permission='strategies.read')

@router.post('/api/v1/strategies/{strategy_id}/copies')
def copy_strategy(req: Request, strategy_id: UUID, body: dict | None = None):
    import strategies
    def save(db, space, user):
        try:
            row, created = strategies.copy_strategy(db, space, user, strategy_id, (body or {}).get('name'))
        except ValueError as error:
            code = str(error)
            return reply(req, status=404 if code == 'STRATEGY_MISSING' else 422, code=code)
        if created:
            audit(db, req, 'strategy_copied', user, space)
        return reply(req, row, 201 if created else 200)
    return authenticated(req, 'strategy_copy', task_handler=save, permission='strategies.manage')

@router.post('/api/v1/strategies')
def create_strategy(req: Request, body: strategies.Strategy):
    import strategies
    def save(db, space, user):
        try:
            row, created = strategies.create(db, space, user, body)
        except ValueError as error:
            return reply(req,status=422 if str(error)=='STRATEGY_PARAMETERS_INVALID' else (404 if str(error)=='PREDICTION_MISSING' else 409),code=str(error))
        if created: audit(db, req, 'strategy_created', user, space)
        return reply(req, row, 201 if created else 200)
    return authenticated(req, 'strategy_create', task_handler=save, permission='strategies.manage')

@router.post('/api/v1/strategies/ai-draft')
def ai_draft_strategy(req: Request, body: dict):
    import strategy_ai_draft
    try:
        parsed = strategy_ai_draft.DraftRequest(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_DRAFT_REQUEST')
    def draft(db, space, user):
        try:
            result = strategy_ai_draft.generate_draft(parsed, db=db, space=space, user=user)
        except ValueError as error:
            code = str(error)
            status = 409 if code in ('DEEPSEEK_DISABLED', 'LIVE_MODEL_BUDGET_EXCEEDED') else 422
            return reply(req, status=status, code=code)
        audit(db, req, 'strategy_ai_draft', user, space)
        return reply(req, result, 200)
    return authenticated(req, 'strategy_ai_draft', task_handler=draft, permission='strategies.manage')


@router.post('/api/v1/strategies/{strategy_id}/regime-timing-compare')
def compare_strategy_regime_timing(req: Request, strategy_id: UUID, body: dict | None = None):
    import market_regime
    import pit_backtest
    payload = body or {}
    start_date = str(payload.get('start_date') or '').strip()
    end_date = str(payload.get('end_date') or '').strip()
    try:
        universe_size = max(5, min(150, int(payload.get('universe_size') or 60)))
        initial_cash = float(payload.get('initial_cash') or 100000.0)
        if initial_cash <= 0:
            raise ValueError()
    except Exception:
        return reply(req, status=422, code='INVALID_COMPARE_REQUEST')
    symbols = [str(s).strip() for s in (payload.get('symbols') or []) if str(s).strip()] or None

    def run_cmp(db, space, user):
        import strategies as strategies_mod
        row = strategies_mod.get(db, space, strategy_id)
        if not row:
            return reply(req, status=404, code='STRATEGY_NOT_FOUND')
        if row['kind'] != 'dsl_rules':
            return reply(req, status=409, code='REGIME_TIMING_COMPARE_DSL_ONLY')
        if not start_date or not end_date:
            import pit_lake_reference
            ref = pit_lake_reference.load_manifest()
            if not ref:
                return reply(req, status=409, code='LAKE_REFERENCE_MISSING')
            sd = start_date or str(ref['first_session'])
            ed = end_date or str(ref['last_session'])
        else:
            sd, ed = start_date, end_date
        try:
            dataset = pit_backtest.load_from_lake(sd, ed, symbols=symbols, universe_size=universe_size)
            days = sorted({str(b['date'])[:10] for b in (dataset.get('bars') or [])})
            sched = market_regime.build_slow_timing_schedule(days)
            res = market_regime.compare_dsl_regime_timing(
                dict(kind=row['kind'], params=row['params']),
                dataset,
                initial_cash=initial_cash,
                regime_timing_schedule=sched,
            )
        except ValueError as err:
            return reply(req, status=409, code=str(err))
        audit(db, req, 'strategy_regime_timing_compare', user, space)
        return reply(req, dict(
            strategy_id=str(row['id']),
            strategy_name=row['name'],
            start_date=sd,
            end_date=ed,
            universe_size=universe_size,
            **res,
        ), 200)
    return authenticated(req, 'strategy_regime_timing_compare', task_handler=run_cmp, permission='backtests.submit')

@router.post('/api/v1/backtests/{task_id}/ai-diagnose')
def ai_diagnose_backtest(req: Request, task_id: UUID, body: dict | None = None):
    import strategy_ai_draft
    try:
        parsed = strategy_ai_draft.DiagnoseRequest(**(body or {}))
    except Exception:
        return reply(req, status=422, code='INVALID_DIAGNOSE_REQUEST')
    def run(db, space, user):
        try:
            result = strategy_ai_draft.diagnose_backtest(db, space, user, task_id, parsed)
        except ValueError as error:
            code = str(error)
            status = 404 if code == 'BACKTEST_MISSING' else (422 if code == 'AI_DRAFT_INVALID' else 409)
            return reply(req, status=status, code=code)
        audit(db, req, 'backtest_ai_diagnose', user, space)
        return reply(req, result, 200)
    return authenticated(req, 'backtest_ai_diagnose', task_handler=run, permission='backtests.submit')

@router.post('/api/v1/backtests')
def submit_backtest(req: Request, body: BacktestSubmit, idempotency_key: UUID = Header()):
    import backtests
    def submit(db, space, user):
        try:
            if body.strategy_version_id:
                version = strategy_versions.get(db,space,body.strategy_version_id)
                kind = version['config']['kind']
                if body.engine in ('pit', 'pit_lake'):
                    task, created = backtests.submit(
                        db, space, user, idempotency_key, version['family_id'], body.engine,
                        body.pit_dataset_id, body.lake_config, strategy_version_id=body.strategy_version_id)
                elif kind != 'close_momentum':
                    return reply(req,status=422,code='STRATEGY_TYPE_MISMATCH')
                else:
                    task,created=versioned_runs.submit(db,space,user,idempotency_key,body.strategy_version_id,body.engine)
            else:
                task, created = backtests.submit(db, space, user, idempotency_key, body.strategy_id, body.engine, body.pit_dataset_id, body.lake_config)
        except ValueError as error:
            return reply(req, status=404 if str(error) in ('STRATEGY_MISSING','STRATEGY_VERSION_MISSING') else 409, code=str(error))
        if created: audit(db, req, 'backtest_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'backtest_submit', task_handler=submit, permission='backtests.submit')

@router.get('/api/v1/backtests')
def list_backtests(req: Request):
    def lookup(db, space, user):
        import backtests
        items = tasks.read(db, space, user, operation='backtest')
        context = backtests.input_context(db, space, user, [r['task_id'] for r in items])
        return reply(req, dict(items=[dict(r, **context.get(r['task_id'], {})) for r in items]))
    return authenticated(req, 'backtest_list', task_handler=lookup, permission='backtests.submit')

@router.post('/api/v1/screens')
def submit_screen(req: Request, body: screens.Screen, idempotency_key: UUID = Header()):
    import screens as screens_mod
    def submit(db, space, user):
        try:
            task, created = screens_mod.submit(db, space, user, idempotency_key, body)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        if created: audit(db, req, 'screen_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'screen_submit', task_handler=submit, permission='screens.submit')

@router.get('/api/v1/screens')
def list_screens(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=tasks.read(db, space, user, operation='screen')))
    return authenticated(req, 'screen_list', task_handler=lookup, permission='screens.submit')

@router.get('/api/v1/screens/meta')
def read_screen_meta(req: Request, as_of: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$')):
    import screens as screens_mod
    def lookup(db, space, user):
        return reply(req, screens_mod.lake_meta(as_of=as_of))
    return authenticated(req, 'screen_meta', task_handler=lookup, permission='screens.submit')

@router.post('/api/v1/screens/preview')
def preview_screen(req: Request, body: screens.Screen):
    import screens as screens_mod
    def run_preview(db, space, user):
        try:
            return reply(req, screens_mod.preview(db, space, body))
        except ValueError as error:
            return reply(req, status=409, code=str(error))
    return authenticated(req, 'screen_preview', task_handler=run_preview, permission='screens.submit')

@router.get('/api/v1/datasets')
def list_datasets(req: Request):
    def lookup(db, space, user):
        items = datasets.read(db, space)
        return reply(req, dict(items=items, isolated=datasets.inventory(db, space)))
    return authenticated(req, 'dataset_read', task_handler=lookup, permission='datasets.read')

@router.get('/api/v1/datasets/{dataset_id}')
def get_dataset(req: Request, dataset_id: UUID):
    def lookup(db, space, user):
        row = datasets.get_for_read(db, space, dataset_id)
        if row is None:
            return reply(req, status=404, code='DATASET_MISSING')
        return reply(req, row)
    return authenticated(req, 'dataset_detail', task_handler=lookup, permission='datasets.read')

@router.post('/api/v1/datasets')
def create_dataset(req: Request, body: datasets.Dataset):
    def save(db, space, user):
        try:
            row, created = datasets.create(db, space, user, body)
        except ValueError as error:
            code = str(error)
            status = 404 if code == 'PIT_DATASET_MISSING' else 422 if code == 'PIT_DATASET_TOO_SMALL' else 409
            return reply(req, status=status, code=code)
        if created: audit(db, req, 'dataset_created', user, space)
        return reply(req, row, 201 if created else 200)
    return authenticated(req, 'dataset_create', task_handler=save, permission='datasets.manage')

@router.post('/api/v1/datasets/{dataset_id}/factor-eval')
def evaluate_dataset_factors(req: Request, dataset_id: UUID, body: dict | None = None):
    import factor_eval
    try:
        parsed = factor_eval.FactorEvalRequest(**(body or {}))
    except Exception as error:
        return reply(req, status=422, code='INVALID_FACTOR_EVAL_REQUEST')
    def run_eval(db, space, user):
        try:
            result = factor_eval.evaluate_dataset(
                db, space, str(dataset_id), horizon=parsed.horizon, quantiles=parsed.quantiles, options=parsed)
        except ValueError as error:
            code = str(error)
            status = 404 if code in ('DATASET_MISSING', 'PIT_DATASET_MISSING') else 422
            return reply(req, status=status, code=code)
        return reply(req, result)
    return authenticated(req, 'factor_eval', task_handler=run_eval, permission='datasets.read')

@router.post('/api/v1/factor-discovery')
def discover_factors(req: Request, body: factor_discovery.Discovery):
    def run(db, space, user):
        try:
            data = factor_discovery.propose(db, space, user, body)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        audit(db, req, 'factor_discovery', user, space)
        return reply(req, data)
    return authenticated(req, 'factor_discovery', task_handler=run, permission='trainings.submit')


@router.post('/api/v1/trainings')
def submit_training(req: Request, body: trainings.Training, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        try:
            task, created = trainings.submit(db, space, user, idempotency_key, body)
        except ValueError as error:
            return reply(req, status=404 if str(error) == 'DATASET_MISSING' else 409, code=str(error))
        if created: audit(db, req, 'training_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'training_submit', task_handler=submit, permission='trainings.submit')

@router.post('/api/v1/training-studies')
def submit_study(req: Request, body: trainings.Study, idempotency_key: UUID = Header()):
    from uuid import uuid5

    def run(db, space, user):
        families = [body.training.model_type, *sorted(body.controls)]
        study = dict(id=str(idempotency_key), models=families)
        submitted = []
        try:
            with db.begin_nested():
                for i, family in enumerate(families):
                    config = body.training.model_copy(update={'model_type': family})
                    task, created = trainings.submit(db, space, user, uuid5(idempotency_key, str(i)),
                                                     config, study=study)
                    submitted.append(dict(task_id=task, model_type=family, created=created))
        except ValueError as error:
            return reply(req, status=404 if str(error) == 'DATASET_MISSING' else 409, code=str(error))
        created = any(row['created'] for row in submitted)
        if created:
            audit(db, req, 'training_study', user, space)
        return reply(req, dict(items=submitted), 202 if created else 200)

    return authenticated(req, 'training_study', task_handler=run, permission='trainings.submit')


@router.get('/api/v1/trainings')
def list_trainings(req: Request, compact: bool = False):
    def lookup(db, space, user):
        items = tasks.read(db, space, user, operation='train')
        if compact:
            for item in items:
                result = item.get('result') or {}
                result.pop('artifacts', None)
                result.pop('input_snapshot', None)
                for window in result.get('windows', []):
                    window.pop('artifacts', None)
        return reply(req, dict(items=items))
    return authenticated(req, 'training_list', task_handler=lookup, permission='trainings.submit')

@router.post('/api/v1/trainings/{task_id}/cancel')
def cancel_training(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
        row = db.scalar(text("SELECT id FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user AND operation='train' AND id IN (SELECT task_id FROM quant_pit_trainings)"),
                        dict(id=task_id, space=space, user=user))
        if not row:
            return reply(req, status=404, code='missing')
        outcome = tasks.cancel(db, space, user, task_id, body.reason)
        if outcome == 'terminal':
            return reply(req, status=409, code='TASK_TERMINAL')
        audit(db, req, 'training_cancel', user, space)
        return reply(req, dict(status=outcome), status=202 if outcome in ('cancel_requested', 'pending') else 200)
    return authenticated(req, 'training_cancel', task_handler=cancel, permission='trainings.submit')

@router.get('/api/v1/lake-research/reference')
def get_lake_research_reference(req: Request):
    def lookup(db, space, user):
        import pit_lake_reference
        return reply(req, dict(manifest=pit_lake_reference.load_manifest()))
    return authenticated(req, 'lake_research_reference', task_handler=lookup, permission='trainings.submit')

@router.post('/api/v1/lake-research/reference/rebuild')
def rebuild_lake_research_reference(req: Request):
    def rebuild(db, space, user):
        import pit_lake_reference
        try:
            manifest = pit_lake_reference.build()
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        audit(db, req, 'lake_reference_rebuild', user, space)
        return reply(req, dict(manifest=manifest))
    return authenticated(req, 'lake_reference_rebuild', task_handler=rebuild, permission='snapshots.manage')

@router.post('/api/v1/lake-research')
def submit_lake_research(req: Request, body: lake_research.LakeResearch, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        try:
            task, created = lake_research.submit(db, space, user, idempotency_key, body)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        if created: audit(db, req, 'lake_research_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'lake_research_submit', task_handler=submit, permission='trainings.submit')

@router.get('/api/v1/lake-research')
def list_lake_research(req: Request, compact: bool = False):
    def lookup(db, space, user):
        items = tasks.read(db, space, user, operation='lake_research')
        if compact:
            for item in items:
                if item.get('result'):
                    item['result'] = dict(oos=item['result'].get('oos'))
        return reply(req, dict(items=items))
    return authenticated(req, 'lake_research_list', task_handler=lookup, permission='trainings.submit')

@router.post('/api/v1/lake-research/{task_id}/cancel')
def cancel_lake_research(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
        row = db.scalar(text("SELECT id FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user AND operation='lake_research'"),
                        dict(id=task_id, space=space, user=user))
        if not row:
            return reply(req, status=404, code='missing')
        outcome = tasks.cancel(db, space, user, task_id, body.reason)
        if outcome == 'terminal':
            return reply(req, status=409, code='TASK_TERMINAL')
        audit(db, req, 'lake_research_cancel', user, space)
        return reply(req, dict(status=outcome), status=202 if outcome in ('cancel_requested', 'pending') else 200)
    return authenticated(req, 'lake_research_cancel', task_handler=cancel, permission='trainings.submit')

@router.post('/api/v1/lake-research/{task_id}/ai-diagnose')
def ai_diagnose_lake_research(req: Request, task_id: UUID, body: dict | None = None):
    import strategy_ai_draft
    from pydantic import ValidationError
    try:
        parsed = strategy_ai_draft.DiagnoseRequest.model_validate(body or {})
    except ValidationError:
        return reply(req, status=400, code='invalid_input')
    def run(db, space, user):
        try:
            result = strategy_ai_draft.diagnose_lake_research(db, space, user, task_id, parsed)
        except ValueError as error:
            code = str(error)
            return reply(req, status=404 if code == 'LAKE_RESEARCH_MISSING' else 409, code=code)
        audit(db, req, 'lake_research_ai_diagnose', user, space)
        return reply(req, result, 200)
    return authenticated(req, 'lake_research_ai_diagnose', task_handler=run, permission='trainings.submit')

@router.post('/api/v1/trainings/{task_id}/diagnose')
def diagnose_training(req: Request, task_id: UUID, body: dict):
    def run(db, space, user):
        mode = body.get('mode', 'rules')
        if mode not in ('rules', 'live'):
            return reply(req, status=422, code='invalid_input')
        try:
            data = model_research.diagnose(db, space, user, task_id, mode)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        audit(db, req, 'training_diagnosis', user, space)
        return reply(req, data)
    return authenticated(req, 'training_diagnosis', task_handler=run, permission='trainings.submit')


@router.post('/api/v1/models/{model_id}/monitor')
def monitor_model(req: Request, model_id: UUID, body: model_monitors.Toggle):
    def run(db, space, user):
        try:
            state = model_monitors.configure(db, space, user, model_id, body.enabled)
        except ValueError as error:
            return reply(req, status=404 if str(error)=='MODEL_MISSING' else 409, code=str(error))
        audit(db, req, 'model_monitor_change', user, space)
        return reply(req, state)
    return authenticated(req, 'model_monitor_change', task_handler=run, permission='trainings.submit')


@router.post('/api/v1/models/{model_id}/review')
def review_model(req: Request, model_id: UUID, body: model_research.Review):
    def run(db, space, user):
        try:
            state = model_research.review(db, space, user, model_id, body)
        except ValueError as error:
            return reply(req, status=404 if str(error) == 'MODEL_MISSING' else 409, code=str(error))
        audit(db, req, 'model_review', user, space)
        return reply(req, state)
    return authenticated(req, 'model_review', task_handler=run, permission='trainings.submit')


@router.get('/api/v1/models')
def list_models(req: Request):
    def lookup(db, space, user):
        try:
            return reply(req, dict(items=trainings.list_models(db, space)))
        except ValueError as error:
            return reply(req, status=409, code=str(error))
    return authenticated(req, 'model_list', task_handler=lookup, permission='ml_models.read')

@router.get('/api/v1/predictions')
def list_predictions(req: Request):
    def lookup(db, space, user):
        try:
            return reply(req, dict(items=trainings.list_predictions(db, space)))
        except ValueError as error:
            return reply(req, status=409, code=str(error))
    return authenticated(req, 'prediction_list', task_handler=lookup, permission='ml_predictions.read')

@router.get('/api/v1/predictions/{prediction_id}/scores')
def prediction_scores(req: Request, prediction_id: UUID):
    def lookup(db, space, user):
        try:
            return reply(req, trainings.prediction_scores(db, space, prediction_id))
        except ValueError as error:
            return reply(req, status=404 if str(error) == 'PREDICTION_MISSING' else 409, code=str(error))
    return authenticated(req, 'prediction_scores', task_handler=lookup, permission='ml_predictions.read')


@router.post('/api/v1/prediction-backtests')
def submit_prediction_backtest(req: Request, body: PredictionBacktestSubmit, idempotency_key: UUID = Header()):
    import prediction_backtests
    def submit(db, space, user):
        try:
            if body.strategy_version_id:
                version=strategy_versions.get(db,space,body.strategy_version_id)
                if version['config']['kind']!='prediction_topk_dropout': raise ValueError('STRATEGY_TYPE_MISMATCH')
                task,created=versioned_runs.submit(db,space,user,idempotency_key,body.strategy_version_id,'qlib')
            else:
                task, created = prediction_backtests.submit(db, space, user, idempotency_key, body.prediction_id)
        except ValueError as error:
            return reply(req, status=404 if str(error) in ('PREDICTION_MISSING','STRATEGY_VERSION_MISSING') else 409, code=str(error))
        if created: audit(db, req, 'prediction_backtest_submit', user, space)
        return reply(req, tasks.read(db, space, user, task)[0], 202 if created else 200)
    return authenticated(req, 'prediction_backtest_submit', task_handler=submit, permission='prediction_backtests.submit')

@router.get('/api/v1/prediction-backtests')
def list_prediction_backtests(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=tasks.read(db, space, user, operation='predict_backtest')))
    return authenticated(req, 'prediction_backtest_list', task_handler=lookup, permission='prediction_backtests.submit')

@router.post('/api/v1/prediction-backtests/{task_id}/cancel')
def cancel_prediction_backtest(req: Request, task_id: UUID, body: Cancel):
    def cancel(db, space, user):
        row = db.scalar(text("SELECT id FROM tasks WHERE id=:id AND workspace_id=:space AND owner_id=:user AND operation='predict_backtest' AND id IN (SELECT pb.task_id FROM prediction_backtests pb JOIN quant_pit_predictions p ON p.id=pb.prediction_id)"),
                        dict(id=task_id, space=space, user=user))
        if not row:
            return reply(req, status=404, code='missing')
        outcome = tasks.cancel(db, space, user, task_id, body.reason)
        if outcome == 'terminal':
            return reply(req, status=409, code='TASK_TERMINAL')
        audit(db, req, 'prediction_backtest_cancel', user, space)
        return reply(req, dict(status=outcome), status=202 if outcome in ('cancel_requested', 'pending') else 200)
    return authenticated(req, 'prediction_backtest_cancel', task_handler=cancel, permission='prediction_backtests.submit')

@router.get('/api/v1/strategies/{family_id}/versions')
def list_strategy_versions(req: Request,family_id: UUID):
    def lookup(db,space,user):
        if strategies.get(db,space,family_id) is None: return reply(req,status=404,code='STRATEGY_MISSING')
        try: return reply(req,dict(items=strategy_versions.read(db,space,family_id)))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'strategy_versions_read',task_handler=lookup,permission='strategies.read')

@router.post('/api/v1/strategies/{family_id}/versions')
def create_strategy_version(req: Request,family_id: UUID,body: strategy_versions.Version,idempotency_key: UUID=Header()):
    def save(db,space,user):
        try: version,created=strategy_versions.create(db,space,user,family_id,idempotency_key,body)
        except ValueError as error: return m3b_error(req,error)
        if created: audit(db,req,'strategy_version_created',user,space)
        return reply(req,version,201 if created else 200)
    return authenticated(req,'strategy_version_create',task_handler=save,permission='strategies.manage')

@router.get('/api/v1/strategy-versions/{version_id}')
def strategy_version(req: Request,version_id: UUID):
    def lookup(db,space,user):
        try: return reply(req,strategy_versions.get(db,space,version_id))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'strategy_version_read',task_handler=lookup,permission='strategies.read')

@router.get('/api/v1/backtests/{run_id}')
def backtest_run(req: Request,run_id: UUID):
    return read_backtest_run(req,run_id,'backtest')

@router.get('/api/v1/prediction-backtests/{run_id}')
def prediction_backtest_run(req: Request,run_id: UUID):
    return read_backtest_run(req,run_id,'prediction_backtest')

@router.post('/api/v1/backtests/{run_id}/reproductions')
def reproduce_backtest(req: Request,run_id: UUID,body: Reproduction,idempotency_key: UUID=Header()):
    return reproduce_run(req,run_id,'backtest',idempotency_key)

@router.post('/api/v1/prediction-backtests/{run_id}/reproductions')
def reproduce_prediction_backtest(req: Request,run_id: UUID,body: Reproduction,idempotency_key: UUID=Header()):
    return reproduce_run(req,run_id,'prediction_backtest',idempotency_key)

@router.post('/api/v1/backtests/{run_id}/cancel')
def cancel_versioned_backtest(req: Request,run_id: UUID,body: Cancel):
    def save(db,space,user):
        try: versioned_runs.read(db,space,user,run_id,'backtest')
        except ValueError as error: return m3b_error(req,error)
        outcome=tasks.cancel(db,space,user,run_id,body.reason)
        if outcome=='terminal': return reply(req,status=409,code='TASK_TERMINAL')
        audit(db,req,'backtest_cancelled',user,space)
        return reply(req,dict(status=outcome),202 if outcome in ('cancel_requested','pending') else 200)
    return authenticated(req,'backtest_cancel',task_handler=save,permission='backtests.submit')

@router.post('/api/v1/backtest-comparisons')
def create_comparison(req: Request,body: backtest_comparisons.Comparison,idempotency_key: UUID=Header()):
    def save(db,space,user):
        try: payload,created=backtest_comparisons.create(db,space,user,idempotency_key,body)
        except ValueError as error: return m3b_error(req,error)
        if created: audit(db,req,'comparison_created',user,space)
        return reply(req,payload,201 if created else 200)
    return authenticated(req,'comparison_create',task_handler=save,permission='comparisons.manage')

@router.get('/api/v1/backtest-comparisons')
def list_comparisons(req: Request,before: UUID | None=None,limit: int=Query(20,ge=1,le=50)):
    def lookup(db,space,user):
        try: return reply(req,backtest_comparisons.listing(db,space,user,before,limit))
        except ValueError as error: return m3b_error(req,error)
    return authenticated(req,'comparison_list',task_handler=lookup,permission='comparisons.manage')

@router.get('/api/v1/backtest-comparisons/{comparison_id}')
def read_comparison(req: Request,comparison_id: UUID):
    return access_comparison(req,comparison_id)

@router.get('/api/v1/backtest-comparisons/{comparison_id}/export')
def export_comparison(req: Request,comparison_id: UUID):
    return access_comparison(req,comparison_id,True)


@router.get('/api/v1/factors/decay-monitor')
def factor_decay_monitor(
    req: Request,
    as_of: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
    universe_size: int = Query(120, ge=20, le=500),
    lookback_days: int = Query(120, ge=40, le=500),
    recent_window: int = Query(20, ge=5, le=60),
    horizon: int = Query(5, ge=1, le=20),
    include_fundamentals: bool = Query(True),
):
    import factor_eval
    def lookup(db, space, user):
        try:
            report = factor_eval.evaluate_lake_factor_decay(
                as_of=as_of,
                universe_size=universe_size,
                lookback_days=lookback_days,
                recent_window=recent_window,
                horizon=horizon,
                include_fundamentals=include_fundamentals,
            )
        except ValueError as err:
            return reply(req, status=409, code=str(err))
        return reply(req, report, 200)
    return authenticated(req, 'factor_decay_monitor', task_handler=lookup, permission='strategies.read')


@router.post('/api/v1/factors/decay-monitor/notify')
def notify_factor_decay(req: Request, body: dict | None = None):
    import alert_webhooks
    import factor_eval
    payload = body if isinstance(body, dict) else {}
    def run(db, space, user):
        try:
            report = factor_eval.evaluate_lake_factor_decay(
                as_of=payload.get('as_of'),
                universe_size=int(payload.get('universe_size', 120)),
                lookback_days=int(payload.get('lookback_days', 120)),
                recent_window=int(payload.get('recent_window', 20)),
                horizon=int(payload.get('horizon', 5)),
                include_fundamentals=bool(payload.get('include_fundamentals', True)),
            )
        except ValueError as err:
            return reply(req, status=409, code=str(err))
        force = bool(payload.get('force', False))
        deliveries = alert_webhooks.dispatch_factor_decay_alert(db, space, report, force=force)
        audit(db, req, 'factor_decay_notify', user, space)
        return reply(req, dict(report=report, deliveries=deliveries, pushed=bool(deliveries)), 200)
    return authenticated(req, 'factor_decay_notify', task_handler=run, permission='strategies.read')


@router.post('/api/v1/strategies/portfolio-allocate')
def allocate_strategies_portfolio(req: Request, body: dict | None = None):
    import strategy_portfolio
    payload = body if isinstance(body, dict) else {}
    def run(db, space, user):
        series = list(payload.get('series') or [])
        backtest_ids = payload.get('backtest_ids') or []
        for raw_id in backtest_ids:
            try:
                rid = UUID(str(raw_id))
                run_obj = versioned_runs.read(db, space, user, rid, 'backtest')
            except Exception:
                return reply(req, status=404, code='BACKTEST_RUN_NOT_FOUND')
            res = run_obj.get('result') or {}
            curve = res.get('equity_curve') or []
            if curve:
                series.append(dict(
                    id=str(rid),
                    name=str((res.get('manifest') or {}).get('strategy') or res.get('strategy_name') or str(rid)[:8]),
                    equity_curve=curve,
                ))
        try:
            max_w = float(payload.get('max_weight', 0.65))
            init_cap = float(payload.get('initial_capital', 1_000_000.0))
            out = strategy_portfolio.allocate_strategy_portfolio(series, max_weight=max_w, initial_capital=init_cap)
        except ValueError as err:
            return reply(req, status=400, code=str(err))
        audit(db, req, 'strategy_portfolio_allocate', user, space)
        return reply(req, out, 200)
    return authenticated(req, 'strategy_portfolio_allocate', task_handler=run, permission='strategies.read')


@router.post('/api/v1/strategies/portfolio-rebalance')
def synthesize_strategies_rebalance(req: Request, body: dict | None = None):
    import alert_webhooks
    import daily_signals
    import paper
    import strategy_portfolio
    payload = body if isinstance(body, dict) else {}
    def run(db, space, user):
        as_of = payload.get('as_of')
        raw_top = payload.get('top_n')
        top_n = None if raw_top is None else max(1, min(int(raw_top), 30))
        universe_size = max(30, min(int(payload.get('universe_size', 200)), 1000))
        strategy_signals = list(payload.get('strategy_signals') or [])
        strategy_weights = payload.get('strategy_weights') or []
        resolved_as_of = str(as_of) if as_of else ''

        if not strategy_signals and strategy_weights:
            for item in strategy_weights:
                raw_sid = item.get('strategy_id') or item.get('id')
                w = float(item.get('weight') or 0.0)
                if not raw_sid or w <= 0:
                    continue
                try:
                    sid = UUID(str(raw_sid))
                    strat = strategies.get(db, space, sid)
                except Exception:
                    strat = None
                if not strat:
                    return reply(req, status=404, code='STRATEGY_MISSING')
                ev = daily_signals.evaluate_strategy_on_lake(
                    strat, as_of=as_of, top_n=top_n, universe_size=universe_size,
                )
                if ev.get('as_of'):
                    resolved_as_of = str(ev['as_of'])
                strategy_signals.append(dict(
                    id=str(sid),
                    name=str(strat.get('name') or str(sid)[:8]),
                    weight=w,
                    signals=ev.get('signals') or [],
                ))

        cur_positions: dict[str, int] = {}
        ref_equity = float(payload.get('reference_equity', 1_000_000.0))
        acct_name: str | None = None
        acct_uuid: UUID | None = None
        raw_acct = payload.get('account_id')
        if raw_acct:
            try:
                acct_uuid = UUID(str(raw_acct))
                acct = paper.read(db, space, user, acct_uuid)
                acct_name = str(acct.get('name') or '')
                if acct.get('equity') and float(acct['equity']) > 0 and 'reference_equity' not in payload:
                    ref_equity = float(acct['equity'])
                for pos in acct.get('positions') or []:
                    inst = str(pos.get('instrument') or pos.get('instrument_id') or '')
                    qty = int(pos.get('quantity') or 0)
                    if inst and qty > 0:
                        cur_positions[inst] = qty
            except Exception:
                return reply(req, status=404, code='PAPER_ACCOUNT_NOT_FOUND')

        try:
            plan = strategy_portfolio.synthesize_portfolio_rebalance(
                strategy_signals,
                as_of=resolved_as_of or str(payload.get('as_of') or 'latest'),
                reference_equity=ref_equity,
                current_positions=cur_positions,
                cash_buffer_ratio=float(payload.get('cash_buffer_ratio', 0.05)),
                max_positions=int(payload.get('max_positions', 20)),
                scheme_label=str(payload.get('scheme_label') or payload.get('scheme') or '多策略风险配权'),
                account_name=acct_name,
            )
        except ValueError as err:
            return reply(req, status=400, code=str(err))

        paper_exec = None
        if bool(payload.get('execute_on_paper', False)) and acct_uuid is not None:
            paper_exec = strategy_portfolio.execute_combo_rebalance_on_paper(
                db, space, user,
                plan=plan,
                account_id=acct_uuid,
                advance_session=bool(payload.get('advance_session', False)),
                price_slippage_pct=float(payload.get('price_slippage_pct', 1.0)),
            )

        deliveries: list[dict] = []
        if bool(payload.get('push_webhook', False)):
            deliveries = alert_webhooks.dispatch_combo_rebalance(db, space, plan)

        audit(db, req, 'strategy_portfolio_rebalance', user, space)
        return reply(req, dict(plan=plan, paper_execution=paper_exec, deliveries=deliveries), 200)
    return authenticated(req, 'strategy_portfolio_rebalance', task_handler=run, permission='strategies.read')


@router.get('/api/v1/fundamentals/anomalies')
def list_fundamental_anomalies(
    req: Request,
    as_of: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
    instruments: str | None = Query(None),
    only_risks: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
):
    import fundamental_anomalies
    def lookup(db, space, user):
        inst_list = [x.strip() for x in instruments.split(',') if x.strip()] if instruments else None
        report = fundamental_anomalies.scan_lake_anomalies(
            as_of=as_of,
            instruments=inst_list,
            only_risks=only_risks,
            limit=limit,
        )
        return reply(req, report, 200)
    return authenticated(req, 'fundamental_anomalies_scan', task_handler=lookup, permission='strategies.read')


class FundamentalCompareRequest(BaseModel, extra='forbid'):
    instruments: list[str] = Field(min_length=2, max_length=6)
    as_of: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    include_ai_summary: bool = False


@router.post('/api/v1/fundamentals/compare')
def compare_fundamentals(req: Request, body: FundamentalCompareRequest):
    import fundamental_anomalies
    def run(db, space, user):
        # NOTE: 确定性财务对比沿用读权限，但开启 DeepSeek AI 点评会产生真实模型费用，
        # 必须额外校验当前用户在工作区拥有 AI 提交权限（analyses.submit 或 joint.manage）。
        if body.include_ai_summary:
            perms = set(db.scalars(
                text(
                    "SELECT rp.permission FROM memberships m "
                    "JOIN role_permissions rp ON rp.role=m.role "
                    "WHERE m.workspace_id=:space AND m.user_id=:user AND m.active"
                ),
                dict(space=space, user=user),
            ).all())
            if not (perms & {'analyses.submit', 'joint.manage'}):
                return reply(req, status=403, code='forbidden')
        try:
            out = fundamental_anomalies.compare_instruments_fundamentals(
                body.instruments,
                as_of=body.as_of,
                include_ai_summary=body.include_ai_summary,
                db=db,
                space=space,
                user=user,
            )
        except ValueError as err:
            return reply(req, status=400, code=str(err))
        audit(db, req, 'fundamentals_compare', user, space)
        return reply(req, out, 200)
    return authenticated(req, 'fundamentals_compare', task_handler=run, permission='strategies.read')


def _phase6_error(req, error):
    code = str(error)
    missing = code.endswith('_MISSING') or code in ('ARCHIVE_SOURCE_REQUIRED',)
    return reply(req, status=404 if missing else 409, code=code.split(':', 1)[0])


@router.get('/api/v1/quant-review-rules')
def quant_review_rules(req: Request):
    import review_rules
    def lookup(db, space, user):
        return reply(req, review_rules.rules())
    return authenticated(req, 'quant_review_rules', task_handler=lookup, permission='ml_models.read')


@router.get('/api/v1/quant-archives')
def list_quant_archives(req: Request):
    import research_archive
    def lookup(db, space, user):
        return reply(req, dict(items=research_archive.list_archives(db, space)))
    return authenticated(req, 'quant_archive_list', task_handler=lookup, permission='ml_models.read')


@router.post('/api/v1/quant-archives')
def create_quant_archive(req: Request, body: dict):
    import research_archive
    try:
        parsed = research_archive.ArchiveCreate(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_ARCHIVE')
    def save(db, space, user):
        try:
            row = research_archive.create(db, space, user, parsed)
        except ValueError as error:
            return _phase6_error(req, error)
        audit(db, req, 'quant_archive_create', user, space)
        return reply(req, row, 201)
    return authenticated(req, 'quant_archive_create', task_handler=save, permission='trainings.submit')


@router.get('/api/v1/quant-archives/{archive_id}')
def get_quant_archive(req: Request, archive_id: UUID):
    import research_archive
    def lookup(db, space, user):
        try:
            return reply(req, research_archive.serialize(research_archive.get(db, space, archive_id)))
        except ValueError as error:
            return _phase6_error(req, error)
    return authenticated(req, 'quant_archive_read', task_handler=lookup, permission='ml_models.read')


@router.get('/api/v1/quant-archives/{archive_id}/trace')
def trace_quant_archive(req: Request, archive_id: UUID):
    import research_archive
    def lookup(db, space, user):
        try:
            return reply(req, research_archive.trace(db, space, archive_id))
        except ValueError as error:
            return _phase6_error(req, error)
    return authenticated(req, 'quant_archive_trace', task_handler=lookup, permission='ml_models.read')


@router.get('/api/v1/quant-reviews')
def list_quant_reviews(req: Request):
    import strategy_review
    def lookup(db, space, user):
        return reply(req, dict(items=strategy_review.list_reviews(db, space)))
    return authenticated(req, 'quant_review_list', task_handler=lookup, permission='ml_models.read')


@router.post('/api/v1/quant-reviews')
def create_quant_review(req: Request, body: dict):
    import strategy_review
    try:
        parsed = strategy_review.ReviewCreate(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_REVIEW')
    def save(db, space, user):
        try:
            row = strategy_review.create(db, space, user, parsed)
        except ValueError as error:
            return _phase6_error(req, error)
        audit(db, req, 'quant_review_create', user, space)
        return reply(req, row, 201)
    return authenticated(req, 'quant_review_create', task_handler=save, permission='trainings.submit')


@router.post('/api/v1/quant-reviews/{review_id}/transition')
def transition_quant_review(req: Request, review_id: UUID, body: dict):
    import strategy_review
    try:
        parsed = strategy_review.ReviewTransition(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_REVIEW_TRANSITION')
    def save(db, space, user):
        try:
            row = strategy_review.transition(db, space, user, review_id, parsed)
        except ValueError as error:
            return _phase6_error(req, error)
        audit(db, req, 'quant_review_transition', user, space)
        return reply(req, row)
    return authenticated(req, 'quant_review_transition', task_handler=save, permission='trainings.submit')


@router.get('/api/v1/paper-admissions')
def list_paper_admissions(req: Request):
    import paper_admission
    def lookup(db, space, user):
        return reply(req, dict(items=paper_admission.list_admissions(db, space, user)))
    return authenticated(req, 'paper_admission_list', task_handler=lookup, permission='strategies.read')


@router.post('/api/v1/paper-admissions')
def create_paper_admission(req: Request, body: dict):
    import paper_admission
    try:
        parsed = paper_admission.AdmissionCreate(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_ADMISSION')
    def save(db, space, user):
        try:
            row = paper_admission.confirm(db, space, user, parsed)
        except ValueError as error:
            return _phase6_error(req, error)
        audit(db, req, 'paper_admission_confirm', user, space)
        return reply(req, row, 201)
    return authenticated(req, 'paper_admission_confirm', task_handler=save, permission='strategies.manage')


@router.post('/api/v1/paper-admissions/{admission_id}/action')
def act_paper_admission(req: Request, admission_id: UUID, body: dict):
    import paper_admission
    try:
        parsed = paper_admission.AdmissionAction(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_ADMISSION_ACTION')
    def save(db, space, user):
        try:
            row = paper_admission.act(db, space, user, admission_id, parsed)
        except ValueError as error:
            return _phase6_error(req, error)
        audit(db, req, 'paper_admission_action', user, space)
        return reply(req, row)
    return authenticated(req, 'paper_admission_action', task_handler=save, permission='strategies.manage')
