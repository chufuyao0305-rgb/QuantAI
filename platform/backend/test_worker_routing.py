"""GAP-16: every persisted operation must route to a queue class that a worker process consumes."""
from pathlib import Path

from sqlalchemy import text

import worker
from test_identity import engine

ROOT = Path(__file__).resolve().parent
DEPLOY = ROOT.parent / 'deploy' / 'linux' / 'run-role.sh'
CHECK = ROOT / 'check.ps1'
RUNTIME = ROOT / 'runtime.py'


def test_every_db_operation_has_a_queue_class():
    with engine.connect() as db:
        definition = db.scalar(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname='tasks_operation_check'"))
    operations = sorted(worker.QUEUE_BY_OPERATION)
    for operation in operations:
        assert f"'{operation}'" in definition, operation
    # Operations allowed by the database constraint but missing here would silently fall back to the default queue.
    expected = {'login_summary', 'data_sync', 'pit_prepare', 'analysis', 'backtest', 'screen', 'train',
                'predict_backtest', 'joint_screen', 'joint_evaluate', 'paper_step', 'news_import',
                'alert_evaluate', 'notification_deliver', 'lake_research'}
    assert set(operations) == expected


def test_queue_classes_are_consumed_by_every_worker_topology():
    classes = {worker.QUEUE_IO, worker.QUEUE_AI, worker.QUEUE_COMPUTE}
    assert set(worker.QUEUE_BY_OPERATION.values()) <= classes
    for queue in classes:
        assert queue in worker.ALL_CONSUMER_QUEUES.split(',')
    runtime = RUNTIME.read_text(encoding='utf-8')
    assert "'quantai-'+cls" in runtime and "('io','ai','compute')" in runtime
    deploy = DEPLOY.read_text(encoding='utf-8')
    for cls in ('io', 'ai', 'compute'):
        assert f'worker-{cls})' in deploy and f'quantai-{cls}' in deploy
    check = CHECK.read_text(encoding='utf-8')
    assert all(queue in check for queue in classes)


def test_publish_task_routes_by_operation(monkeypatch):
    sent = []
    monkeypatch.setattr(worker.execute, 'apply_async', lambda args, queue: sent.append((args, queue)))
    worker.publish_task('task-1', 2, 'backtest')
    worker.publish_task('task-2', 1, 'news_import')
    worker.publish_task('task-3', 1, 'unknown_operation')
    assert sent == [
        (('task-1', 2), worker.QUEUE_COMPUTE),
        (('task-2', 1), worker.QUEUE_IO),
        (('task-3', 1), 'quantai'),
    ]
