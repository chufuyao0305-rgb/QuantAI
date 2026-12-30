"""Separate Celery consumer and PostgreSQL coordinator for local deployment."""
import logging
import os
import threading
import time
from contextlib import contextmanager
from uuid import UUID

from celery import Celery
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

import tasks
import snapshots
import live_model_budget as live_budget

import operations
operations.validate_config()

engine = create_engine(os.environ["QUANTAI_DATABASE_URL"], pool_pre_ping=True)
queue = Celery("quantai", broker=os.environ["QUANTAI_BROKER_URL"])
queue.conf.update(task_default_queue="quantai", task_ignore_result=True, task_acks_late=True,
                  worker_prefetch_multiplier=1, accept_content=["json"], task_publish_retry=False,
                  broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2})


from celery.signals import worker_ready, worker_shutdown
import process_health
_process_stop = None

# Queue classes isolate head-of-line blocking: a long AI run must not hold back data sync or paper matching.
# Each class runs in its own solo worker process (see runtime.py / deploy/linux/run-role.sh).
QUEUE_IO = "quantai-io"
QUEUE_AI = "quantai-ai"
QUEUE_COMPUTE = "quantai-compute"
QUEUE_BY_OPERATION = {
    "login_summary": QUEUE_IO, "data_sync": QUEUE_IO, "pit_prepare": QUEUE_IO, "paper_step": QUEUE_IO,
    "news_import": QUEUE_IO, "alert_evaluate": QUEUE_IO, "notification_deliver": QUEUE_IO,
    "analysis": QUEUE_AI, "joint_screen": QUEUE_AI, "joint_evaluate": QUEUE_AI,
    "backtest": QUEUE_COMPUTE, "screen": QUEUE_COMPUTE, "train": QUEUE_COMPUTE, "predict_backtest": QUEUE_COMPUTE,
    "lake_research": QUEUE_COMPUTE,
}
# Single-process harnesses (tests, capacity probes) consume every class plus the legacy default queue.
ALL_CONSUMER_QUEUES = ",".join(["quantai", QUEUE_IO, QUEUE_AI, QUEUE_COMPUTE])

def run_live(task, check_live, output_limit, evidence, *, input_limit=live_budget.CONTEXT_TOKENS, call_id=None, attempt=1, language=None, blind_eval=False):
    """One DeepSeek call under the shared ledger; `call_id` keys further calls of the same task."""
    from engines.tradingagents import BeforeDispatchError, run

    live_budget.require_enabled()
    if not check_live():
        raise ValueError('ANALYSIS_STOPPED')
    call = live_budget.attempt_call(call_id or task, attempt)
    with engine.begin() as db:
        space = source = None
        if str(call) != str(task):
            owner = db.execute(text('SELECT workspace_id, operation FROM tasks WHERE id=:id'), dict(id=task)).one()
            space, source = owner.workspace_id, 'task:' + owner.operation
        live_budget.reserve(db, call, output_limit, input_limit=input_limit, space=space, source=source)
    try:
        result = run(check_live, output_limit, evidence=evidence, language=language, blind_eval=blind_eval)
        with engine.begin() as db:
            result['estimated_peak_amount'] = live_budget.settle(db, call, result['usage'], output_limit, input_limit=input_limit)
        return result
    except BeforeDispatchError:
        with engine.begin() as db:
            live_budget.release(db, call)
        raise
    except Exception:
        # The provider may already have accepted and billed the request; never drop that liability.
        with engine.begin() as db:
            live_budget.settle_billed(db, call, {}, output_limit, input_limit=input_limit)
        raise


def run_multi_agent(task, check_live, output_limit, evidence, *, max_calls, attempt=1):
    """Run the multi-turn specialist workflow under the same bounded task budget."""
    from engines import tradingagents

    input_limit = live_budget.CONTEXT_TOKENS * max_calls
    total_output_limit = output_limit * max_calls
    # Validate everything that fails before any provider request so no peak is held for free failures.
    live_budget.require_enabled()
    if not isinstance(evidence, dict):
        raise ValueError('ENGINE_EVIDENCE_REQUIRED')
    if not 2 <= max_calls <= 10:
        raise ValueError('ENGINE_INVALID_LIMIT')
    if not check_live():
        raise ValueError('ANALYSIS_STOPPED')
    call = live_budget.attempt_call(task, attempt)
    with engine.begin() as db:
        space = db.scalar(text('SELECT workspace_id FROM tasks WHERE id=:id'), dict(id=task))
        live_budget.reserve(db, call, total_output_limit, input_limit=input_limit,
                            space=space, source='task:analysis')
    try:
        result = tradingagents.run_multi_agent(
            check_live, evidence, output_limit=output_limit, max_calls=max_calls,
            timeout_seconds=55,
        )
        with engine.begin() as db:
            result['estimated_peak_amount'] = live_budget.settle_billed(
                db, call, result.get('usage') or {}, total_output_limit, input_limit=input_limit)
        return result
    except tradingagents.BeforeDispatchError:
        with engine.begin() as db:
            live_budget.release(db, call)
        raise
    except Exception:
        # A failed, timed-out or cancelled multi-agent turn may still have consumed provider tokens.
        with engine.begin() as db:
            live_budget.settle_billed(db, call, {}, total_output_limit, input_limit=input_limit)
        raise


_watchdog_stop = None

@worker_ready.connect
def mark_worker_ready(**kwargs):
    global _process_stop, _watchdog_stop
    if _process_stop is None: _process_stop=process_health.start(engine,'worker')
    # The coordinator runs the intraday scans, so the watchdog that notices it stopping lives here.
    if _watchdog_stop is None:
        import intraday_monitor
        _watchdog_stop=intraday_monitor.start_watchdog(engine)

@worker_shutdown.connect
def mark_worker_stopped(**kwargs):
    if _process_stop is not None: _process_stop.set()
    if _watchdog_stop is not None: _watchdog_stop.set()


def heartbeat(stop, task, attempt, token, connection):
    while not stop.wait(2):
        try:
            with engine.begin() as db:
                if not tasks.live(db, task, attempt, token, renew=True):
                    # This connection stays checked out until the monitor exits.
                    connection.cancel_safe(timeout=3)
                    return
        except SQLAlchemyError:
            return  # Coordinator reclaims the lease if the database stays down.


@contextmanager
def renewing(task, attempt, token, connection):
    """Keep the lease alive while the caller computes outside any row-locking transaction."""
    stop = threading.Event()
    renew = threading.Thread(target=heartbeat, daemon=True,
                             args=(stop, task, attempt, token, connection))
    renew.start()
    try:
        yield
    finally:
        stop.set()
        renew.join()


def summarize(task, attempt, token):
    with engine.begin() as db:
        db.execute(text("SET LOCAL statement_timeout='45s'"))
        stop = threading.Event()
        renew = threading.Thread(target=heartbeat, daemon=True,
                                 args=(stop, task, attempt, token, db.connection.driver_connection))
        renew.start()
        try:
            row = db.execute(text("""
                SELECT count(*) AS logins,count(DISTINCT actor_id) AS accounts
                FROM tasks t JOIN audit_events e ON e.workspace_id=t.workspace_id
                WHERE t.id=:id AND e.action='login' AND e.created_at<t.created_at
                AND e.created_at>=t.created_at-t.days*interval '24 hours'
            """), dict(id=task)).one()
            return dict(logins=row.logins, accounts=row.accounts)
        finally:
            stop.set()
            renew.join()


@queue.task(bind=True, name="quantai.execute")
def execute(self, task_id, attempt):
    task = UUID(task_id)
    with engine.begin() as db:
        joint_operation=db.scalar(text('SELECT operation FROM tasks WHERE id=:id'),dict(id=task))
        if joint_operation=='joint_evaluate':
            import joint_screens
            joint_screens.lock_parent(db,task)
        if joint_operation=='joint_screen' and db.scalar(text("SELECT count(*) FROM joint_children c JOIN tasks t ON t.id=c.task_id WHERE c.parent_id=:id AND t.status NOT IN ('succeeded','failed','cancelled')"),dict(id=task)):
            return
        token = tasks.claim(db, task, attempt, self.request.hostname)
        source = db.scalar(text("SELECT source_id FROM tasks WHERE id=:id"), dict(id=task))
    if token is None:
        return
    if joint_operation=='paper_step':
        import paper
        try:
            with engine.begin() as db:
                tasks.finish(db,task,attempt,token,publish=lambda:paper.execute_step(db,task))
        except (ValueError,OSError,SQLAlchemyError) as error:
            code=str(error) if isinstance(error,ValueError) and str(error).startswith('PAPER_') else 'PAPER_EXECUTION_FAILED'
            with engine.begin() as db: tasks.finish(db,task,attempt,token,error=code)
        return
    if joint_operation in ('news_import','alert_evaluate','notification_deliver'):
        import alert_webhooks,news_alerts
        handler={'news_import':news_alerts.import_news,'alert_evaluate':news_alerts.evaluate,'notification_deliver':news_alerts.deliver}[joint_operation]
        alert_webhooks.discard_deferred()
        try:
            fetched=None
            if joint_operation=='news_import':
                # Focus-stock syncs read up to 50 stocks one by one, longer than the 30s lease.
                with engine.connect() as compute:
                    with renewing(task,attempt,token,compute.connection.driver_connection):
                        fetched=news_alerts.fetch_rows(compute,task)
                handler=lambda db,task: news_alerts.import_news(db,task,fetched=fetched)
            with engine.begin() as db: tasks.finish(db,task,attempt,token,publish=lambda:handler(db,task))
        except (ValueError,OSError,SQLAlchemyError) as error:
            alert_webhooks.discard_deferred()
            code=str(error) if isinstance(error,ValueError) and str(error).startswith(('NEWS_','ALERT_','NOTIFICATION_')) else 'M4C_EXECUTION_FAILED'
            with engine.begin() as db: tasks.finish(db,task,attempt,token,error=code)
            return
        except BaseException:
            alert_webhooks.discard_deferred()
            raise
        alert_webhooks.flush_deferred(engine)
        return
    if joint_operation in ('joint_screen','joint_evaluate'):
        import joint_screens
        try:
            if joint_operation=='joint_evaluate':
                with engine.begin() as db:
                    joint_screens.lock_parent(db,task)
                    child,parent=joint_screens.child_input(db,task)
                def check_live():
                    with engine.begin() as db:
                        active=db.scalar(text('SELECT status FROM tasks WHERE id=:id'),dict(id=child.parent_id))
                        return active=='queued' and tasks.live(db,task,attempt,token,renew=True)
                output_limit=parent.inputs['model']['max_output_tokens']
                mode=parent.inputs['request']['mode']
                recording_id=joint_screens.candidate_of(parent,child).get('replay_recording_id')
                if mode==live_budget.LIVE_MODE:
                    req_data=parent.inputs.get('request',{})
                    output=run_live(task,check_live,output_limit,child.evidence,input_limit=live_budget.JOINT_INPUT_TOKENS,attempt=attempt,language=req_data.get('language'),blind_eval=bool(req_data.get('blind_eval')))
                elif mode==live_budget.REPLAY_MODE:
                    import model_replay
                    if not check_live(): raise ValueError('ANALYSIS_STOPPED')
                    with engine.connect() as db:
                        output=model_replay.get(db,child.workspace_id,recording_id)['result']
                else:
                    raise ValueError('JOINT_MODE_RETIRED')
                validated=joint_screens.validate_output(child.evidence,output,mode,recording_id)
                with engine.begin() as db:
                    joint_screens.lock_parent(db,task)
                    def publish():
                        joint_screens.child_input(db,task)
                        if mode==live_budget.LIVE_MODE:
                            joint_screens.record_replay(db,child,parent,output,task)
                        return validated
                    tasks.finish(db,task,attempt,token,publish=publish)
            else:
                with engine.begin() as db:
                    tasks.finish(db,task,attempt,token,publish=lambda:joint_screens.aggregate(db,task))
        except (ValueError,OSError,SQLAlchemyError) as error:
            code=str(error)
            if not isinstance(error,ValueError) or not (code.startswith(('JOINT_','BUDGET_','LIVE_MODEL_','DEEPSEEK_','REPLAY_')) or code in ('ANALYSIS_STOPPED','ENGINE_TIMEOUT','ENGINE_CONTRACT_FAILED')):
                code='JOINT_EVALUATION_FAILED'
            with engine.begin() as db:
                if joint_operation=='joint_evaluate': joint_screens.lock_parent(db,task)
                tasks.finish(db,task,attempt,token,error=code)
        finally:
            with engine.begin() as db: joint_screens.reconcile(db)
        return
    with engine.connect() as db:
        operation=db.scalar(text('SELECT operation FROM tasks WHERE id=:id'),dict(id=task))
        versioned=bool(db.scalar(text('SELECT task_id FROM versioned_runs WHERE task_id=:id'),dict(id=task))) if operation in ('backtest','predict_backtest') else False
    if versioned:
        import versioned_runs
        try:
            with engine.connect() as db: frozen=versioned_runs.load(db,task)
            def check_live():
                with engine.begin() as db: return tasks.live(db,task,attempt,token,renew=True)
            output=versioned_runs.execute(frozen,check_live)
            with engine.begin() as db:
                def publish():
                    versioned_runs.load(db,task)
                    return output
                tasks.finish(db,task,attempt,token,publish=publish)
        except (ValueError,OSError,SQLAlchemyError):
            with engine.begin() as db: tasks.finish(db,task,attempt,token,error='VERSIONED_BACKTEST_FAILED')
        return
    if operation == 'pit_prepare':
        import pit_data
        try:
            with engine.connect() as db:
                params = db.execute(text("SELECT codes,start_date,end_date FROM pit_prepares WHERE task_id=:id"), dict(id=task)).one()
            def check_live():
                with engine.begin() as db:
                    return tasks.live(db, task, attempt, token, renew=True)
            prepared = pit_data.prepare(params.codes, params.start_date, params.end_date, check_live=check_live)
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token,
                             publish=lambda: pit_data.store_result(db, task, prepared))
        except (ValueError, OSError, TimeoutError, SQLAlchemyError):
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, error='PIT_PREPARE_FAILED')
        return
    if operation == 'analysis':
        import analyses
        try:
            with engine.connect() as db:
                inputs=db.scalar(text('SELECT inputs FROM analysis_runs WHERE task_id=:id'),dict(id=task))
            engine_result=None
            workflow_execution = None
            def progress(event_type, payload):
                with engine.begin() as db:
                    if not tasks.live(db, task, attempt, token, renew=True):
                        raise ValueError('ANALYSIS_STOPPED')
                    tasks.event(db, task, attempt, event_type, payload)
            def check_live():
                with engine.begin() as db:
                    return tasks.live(db,task,attempt,token,renew=True)
            recording=None
            if inputs.get('mode')==live_budget.REPLAY_MODE:
                progress('step.started', {'node_id': 'replay', 'kind': 'replay'})
                with engine.connect() as db:
                    recording=analyses.replayed(db,task)
                progress('step.completed', {'node_id': 'replay', 'kind': 'replay'})
            elif inputs.get('mode')!=live_budget.LIVE_MODE:
                raise ValueError('ANALYSIS_MODE_RETIRED')
            elif inputs.get('comparison'):
                import analysis_prechecks as checks_mod
                evidence = inputs['comparison_packet']
                if checks_mod.lake_bars_sha256(evidence) != inputs['dataset_sha256']:
                    raise ValueError('ANALYSIS_SOURCE_CHANGED')
                progress('step.started', {'node_id': 'peer_comparison', 'kind': 'engine'})
                limit = inputs['output_token_limit']
                if inputs['execution_mode'] == 'multi_agent':
                    engine_result = run_multi_agent(task, check_live, limit, evidence,
                                                    max_calls=inputs['max_calls'], attempt=attempt)
                else:
                    engine_result = run_live(task, check_live, limit, evidence, attempt=attempt)
                progress('step.completed', {'node_id': 'peer_comparison', 'kind': 'engine'})
            elif inputs.get('execution_mode') == 'multi_agent':
                import bars
                import research_evidence
                from datetime import date
                import analysis_prechecks as checks_mod
                output_limit=inputs.get('output_token_limit',512)
                max_calls=inputs.get('max_calls',6)
                with engine.connect() as db:
                    space=db.scalar(text('SELECT workspace_id FROM tasks WHERE id=:id'),dict(id=task))
                    snap_id = inputs.get('dataset_version_id')
                    history=bars.history(db,space,True,inputs['instrument_id'],snap_id,
                                         'raw',None,date.fromisoformat(inputs['as_of']))
                    actual_sha = (history.get('artifact_sha256') or checks_mod.lake_bars_sha256(history['items'])) if history and history.get('items') else None
                    if not history or not history['items'] or actual_sha != inputs['dataset_sha256']:
                        raise ValueError('ANALYSIS_SOURCE_CHANGED')
                    evidence, _ = research_evidence.enrich_single_stock_evidence(
                        db, space, inputs['instrument_id'], history, inputs['as_of'])
                evidence['language'] = inputs['language']
                evidence['focus'] = inputs.get('focus', 'general')
                progress('step.started', {'node_id': 'multi-agent-engine', 'kind': 'model'})
                engine_result=run_multi_agent(task,check_live,output_limit,evidence,
                                              max_calls=max_calls,attempt=attempt)
                progress('step.completed', {'node_id': 'multi-agent-engine', 'kind': 'model'})
            elif inputs.get("workflow", {}).get("graph"):
                from workflow_versions import execute_graph
                def run_graph_model(check_fn, limit, *, evidence, node_id):
                    return run_live(task, check_fn, limit, evidence, call_id=analyses.model_call_id(task, inputs, node_id),
                                    attempt=attempt)
                workflow_execution = execute_graph(inputs["workflow"], inputs, run_graph_model, check_live, progress)
            elif inputs['workflow_version_id']=='offline-evidence-v2':
                import bars
                import research_evidence
                from datetime import date
                import analysis_prechecks as checks_mod
                output_limit=inputs.get('output_token_limit',512)
                with engine.connect() as db:
                    space=db.scalar(text('SELECT workspace_id FROM tasks WHERE id=:id'),dict(id=task))
                    snap_id = inputs.get('dataset_version_id')
                    history=bars.history(db,space,True,inputs['instrument_id'],snap_id,
                                         'raw',None,date.fromisoformat(inputs['as_of']))
                    actual_sha = (history.get('artifact_sha256') or checks_mod.lake_bars_sha256(history['items'])) if history and history.get('items') else None
                    if not history or not history['items'] or actual_sha != inputs['dataset_sha256']:
                        raise ValueError('ANALYSIS_SOURCE_CHANGED')
                    evidence, _ = research_evidence.enrich_single_stock_evidence(
                        db, space, inputs['instrument_id'], history, inputs['as_of'])
                evidence['language'] = inputs['language']
                evidence['focus'] = inputs.get('focus', 'general')
                progress('step.started', {'node_id': 'engine', 'kind': 'model'})
                engine_result=run_live(task,check_live,output_limit,evidence,attempt=attempt)
                progress('step.completed', {'node_id': 'engine', 'kind': 'model'})
            else:
                raise ValueError('ANALYSIS_WORKFLOW_RETIRED')
            with engine.begin() as db:
                tasks.finish(db,task,attempt,token,publish=lambda:analyses.report(db,task,engine_result,workflow_execution,recording))
        except (ValueError,OSError,SQLAlchemyError) as error:
            code=str(error) if isinstance(error,ValueError) and str(error).startswith(
                ('LIVE_MODEL_','DEEPSEEK_','REPLAY_','MODEL_CONFIG_','ANALYSIS_')) else 'ANALYSIS_FAILED'
            if code=='ANALYSIS_FAILED':
                logging.warning("Analysis task %s failed", task, exc_info=True)
            with engine.begin() as db:
                tasks.finish(db,task,attempt,token,error=code)
        return
    if operation == 'backtest':
        import backtests
        try:
            with engine.connect() as db:
                config = db.execute(text("SELECT t.workspace_id,b.strategy_id,b.config,s.params,s.provenance FROM backtests b JOIN strategies s ON s.id=b.strategy_id JOIN tasks t ON t.id=b.task_id WHERE b.task_id=:id"), dict(id=task)).one()
            if config.config.get('engine') in ('pit', 'pit_lake'):
                import pit_backtest
                # Compute outside the finish transaction: a long valuation run used to exceed the
                # 30s lease while `finish` held the task row, and the lease monitor marked it lost.
                with engine.connect() as compute:
                    with renewing(task, attempt, token, compute.connection.driver_connection):
                        payload = pit_backtest.result(compute, task)
                with engine.begin() as db:
                    tasks.finish(db, task, attempt, token, result=payload)
            elif config.config.get('engine') == 'qlib':
                from engines.qlib_process import run
                def check_live():
                    with engine.begin() as db:
                        return tasks.live(db,task,attempt,token,renew=True)
                rows=None
                if config.provenance:
                    with engine.connect() as db:
                        _,_,rows=backtests.source_rows(db,config.workspace_id,config.provenance)
                frozen_params = config.config.get('strategy_params') or config.params
                result = run(check_live, frozen_params['window'],rows=rows)
                if config.provenance:
                    result['input_evidence']={k:config.provenance[k] for k in ('dataset_version_id','dataset_sha256','as_of')}
                result['strategy']['id'] = str(config.strategy_id)
                result['strategy']['provenance'] = config.provenance
                with engine.begin() as db:
                    tasks.finish(db,task,attempt,token,result=result)
            else:
                with engine.begin() as db:
                    tasks.finish(db, task, attempt, token, publish=lambda: backtests.result(db, task))
        except (ValueError, OSError, SQLAlchemyError) as error:
            code = (str(error) if isinstance(error, ValueError)
                    and str(error).startswith(('PIT_', 'STRATEGY_', 'BACKTEST_', 'QLIB_'))
                    else 'BACKTEST_FAILED')
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, error=code)
        return
    if operation == 'screen':
        import screens
        try:
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, publish=lambda: screens.result(db, task))
        except (ValueError, OSError, SQLAlchemyError):
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, error='SCREEN_FAILED')
        return
    if operation == 'train':
        import trainings
        import datasets
        try:
            with engine.connect() as db:
                row = db.execute(text("SELECT t.workspace_id,tr.dataset_id,tr.config FROM trainings tr JOIN tasks t ON t.id=tr.task_id WHERE tr.task_id=:id"), dict(id=task)).one()
                dataset = datasets.get(db, row.workspace_id, row.dataset_id)
                if not dataset:
                    raise ValueError('REAL_PIT_SOURCE_REQUIRED')
                bars_rows = datasets.load_pit_bars_for_training(db, row.workspace_id, dataset)
            from engines.train_process import run
            def check_live():
                with engine.begin() as db:
                    return tasks.live(db, task, attempt, token, renew=True)
            config = dict(securities=dataset['config']['securities'],
                          sessions=dataset['config']['sessions'],
                          seed=dataset['config']['seed'],
                          factor_version=row.config.get('factor_version'),
                          feature_set=row.config.get('feature_set', 'basic_4'),
                          model_type=row.config.get('model_type', 'lightgbm'),
                          segments=row.config['segments'], params=row.config['params'])
            for key in ('optimize', 'candidates', 'composite'):
                if key in row.config:
                    config[key] = row.config[key]
            if row.config.get('custom_expressions'):
                config['custom_expressions'] = row.config['custom_expressions']
            if bars_rows is not None:
                config['bars_rows'] = bars_rows
            engine_result = run(check_live, config)
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, publish=lambda: trainings.result(db, task, engine_result))
        except (ValueError, OSError, SQLAlchemyError):
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, error='TRAIN_FAILED')
        return
    if operation == 'lake_research':
        import lake_research
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
        try:
            with engine.connect() as db:
                row = db.execute(text("SELECT config,artifact_dir FROM lake_research_runs WHERE task_id=:id"), dict(id=task)).one()
            def check_live():
                with engine.begin() as db:
                    return tasks.live(db, task, attempt, token, renew=True)
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(lake_research.prepare, row)
                while True:
                    try:
                        input_dir, output_dir, _ = pending.result(timeout=5)
                        break
                    except FutureTimeout:
                        if not check_live():
                            raise ValueError('LAKE_RESEARCH_STOPPED')
            from engines.lake_research_process import run
            engine_result = run(check_live, input_dir, output_dir)
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token,
                             publish=lambda: lake_research.result(engine_result, output_dir))
        except (ValueError, OSError, SQLAlchemyError, RuntimeError) as error:
            code = (str(error) if isinstance(error, ValueError) and str(error).startswith(('LAKE_', 'QLIB_'))
                    else 'LAKE_RESEARCH_FAILED')
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, error=code)
        return
    if operation == 'predict_backtest':
        import prediction_backtests
        try:
            with engine.connect() as db:
                config, _ = prediction_backtests.load(db, task)
            from engines.predict_backtest_process import run
            def check_live():
                with engine.begin() as db:
                    return tasks.live(db, task, attempt, token, renew=True)
            engine_result = run(check_live, config)
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, publish=lambda: prediction_backtests.result(db, task, engine_result))
        except (ValueError, OSError, SQLAlchemyError):
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token, error='PREDICT_BACKTEST_FAILED')
        return
    if source:
        diagnostic = None
        try:
            with engine.connect() as db:
                online=db.execute(text("SELECT * FROM online_syncs WHERE task_id=:task"),dict(task=task)).first()
            if online:
                if attempt != 1: raise snapshots.InvalidSample('ONLINE_NO_RETRY')
                import zhitu_online
                def reserve():
                    with engine.begin() as db:
                        if not tasks.live(db,task,attempt,token,renew=True): raise snapshots.InvalidSample('ONLINE_STOPPED')
                        space=db.scalar(text("SELECT workspace_id FROM tasks WHERE id=:task"),dict(task=task))
                        if str(space)!=os.environ.get('QUANTAI_ZHITU_WORKSPACE'): raise snapshots.InvalidSample('ONLINE_STOPPED')
                        used=db.scalar(text("UPDATE online_syncs SET requests_used=requests_used+1 WHERE task_id=:task AND requests_used<2 RETURNING requests_used"),dict(task=task))
                        if used is None: raise snapshots.InvalidSample('ONLINE_REQUEST_LIMIT')
                if online.provider_code is None:
                    with engine.connect() as db:
                        space = db.scalar(text("SELECT workspace_id FROM tasks WHERE id=:task"), dict(task=task))
                        existing = snapshots.head(db, space, 'zhitu')
                    prepared = zhitu_online.prepare(online.start_date, online.end_date, reserve, existing=existing)
                else:
                    prepared = zhitu_online.prepare(
                        online.start_date, online.end_date, reserve, provider_code=online.provider_code,
                    )
            else:
                with engine.connect() as db:
                    fixture_version=db.scalar(text('SELECT version FROM fixture_inputs WHERE task_id=:id'),dict(id=task))
                prepared = snapshots.prepare(source,fixture_version) if fixture_version else snapshots.prepare(source)
            with engine.begin() as db:
                tasks.finish(db, task, attempt, token,
                             publish=lambda: snapshots.publish(db, task, attempt, prepared))
            return
        except snapshots.InvalidSample as exc:
            code = str(exc)
            diagnostic = exc.diagnostic
        except (ValueError, KeyError, OSError, SQLAlchemyError):
            code = "SYNC_FAILED"
        with engine.begin() as db:
            tasks.finish(db, task, attempt, token, error=code, diagnostic=diagnostic)
        return
    try:
        result = summarize(task, attempt, token)
    except SQLAlchemyError:
        result = None
    with engine.begin() as db:
        tasks.finish(db, task, attempt, token, result)


def publish_task(task_id, attempt, operation):
    # Unknown operations fall back to the legacy default queue, which every single-process harness consumes.
    execute.apply_async(args=(task_id, attempt), queue=QUEUE_BY_OPERATION.get(operation, "quantai"))


def dispatch(publish=publish_task):
    with engine.begin() as db:
        item = db.execute(text("""
            SELECT o.*, t.operation FROM outbox o JOIN tasks t ON t.id=o.task_id AND t.attempt=o.attempt
            WHERE o.due_at<=now() AND t.status='queued' ORDER BY o.due_at
            LIMIT 1 FOR UPDATE OF o SKIP LOCKED
        """)).first()
        if not item:
            return False
        try:
            publish(str(item.task_id), item.attempt, item.operation)
        except Exception:
            logging.warning("Broker publish failed for outbox %s", item.id, exc_info=True)
            db.execute(text("""UPDATE outbox SET retry_count=retry_count+1,
                               due_at=clock_timestamp()+interval '5 seconds' WHERE id=:id"""), dict(id=item.id))
            return False
        # If the broker loses an acknowledged message, queued work becomes eligible again.
        db.execute(text("""UPDATE outbox SET published_at=clock_timestamp(),
                           due_at=clock_timestamp()+interval '60 seconds' WHERE id=:id"""), dict(id=item.id))
        return True


if __name__ == "__main__":
    import task_schedules

    import model_monitors
    model_monitors.start(engine)
    import research_signals
    research_signals.start(engine)
    coordinator_instance=__import__("uuid").uuid4()
    while True:
        try:
            with engine.begin() as connection:
                process_health.pulse(connection,'coordinator',coordinator_instance)
                tasks.recover(connection)
            with engine.begin() as connection:
                import joint_screens
                joint_screens.reconcile(connection)
            task_schedules.dispatch_due_nonblocking(engine)
            if dispatch():
                continue
        except SQLAlchemyError:
            logging.warning("Coordinator database unavailable")
        time.sleep(1)
