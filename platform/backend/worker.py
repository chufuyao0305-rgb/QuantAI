"""Separate Celery consumer and PostgreSQL coordinator for local deployment."""
import logging
import os
import threading
import time
from uuid import UUID

from celery import Celery
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

import tasks
import snapshots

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

@worker_ready.connect
def mark_worker_ready(**kwargs):
    global _process_stop
    if _process_stop is None: _process_stop=process_health.start(engine,'worker')

@worker_shutdown.connect
def mark_worker_stopped(**kwargs):
    if _process_stop is not None: _process_stop.set()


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
        token = tasks.claim(db, task, attempt, self.request.hostname)
        source = db.scalar(text("SELECT source_id FROM tasks WHERE id=:id"), dict(id=task))
    if token is None:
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
                prepared=zhitu_online.prepare(online.start_date,online.end_date,reserve)
            else:
                prepared = snapshots.prepare(source)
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


def dispatch(publish=execute.delay):
    with engine.begin() as db:
        item = db.execute(text("""
            SELECT o.* FROM outbox o JOIN tasks t ON t.id=o.task_id AND t.attempt=o.attempt
            WHERE o.due_at<=now() AND t.status='queued' ORDER BY o.due_at
            LIMIT 1 FOR UPDATE OF o SKIP LOCKED
        """)).first()
        if not item:
            return False
        try:
            publish(str(item.task_id), item.attempt)
        except Exception:
            logging.warning("Broker publish failed for outbox %s", item.id)
            db.execute(text("""UPDATE outbox SET retry_count=retry_count+1,
                               due_at=clock_timestamp()+interval '5 seconds' WHERE id=:id"""), dict(id=item.id))
            return False
        # If the broker loses an acknowledged message, queued work becomes eligible again.
        db.execute(text("""UPDATE outbox SET published_at=clock_timestamp(),
                           due_at=clock_timestamp()+interval '60 seconds' WHERE id=:id"""), dict(id=item.id))
        return True


if __name__ == "__main__":
    coordinator_instance=__import__("uuid").uuid4()
    while True:
        try:
            with engine.begin() as connection:
                process_health.pulse(connection,'coordinator',coordinator_instance)
                tasks.recover(connection)
            if dispatch():
                continue
        except SQLAlchemyError:
            logging.warning("Coordinator database unavailable")
        time.sleep(1)
