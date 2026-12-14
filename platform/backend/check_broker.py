"""Exercise a real outage on the isolated check.ps1 Redis instance."""
import sys
from uuid import uuid4

from sqlalchemy import text

import tasks
import worker
from test_identity import seed

if worker.engine.url.database != "qa_test":
    raise SystemExit("Requires isolated test database")

mode = sys.argv[1]
if mode == "prepare":
    space, _ = seed(uuid4().hex)
    with worker.engine.begin() as db:
        # Isolate the outage probe from pending deliveries left by API tests.
        db.execute(text("UPDATE outbox SET due_at=now()+interval '1 hour' WHERE published_at IS NULL"))
        owner = db.scalar(text("SELECT user_id FROM memberships WHERE workspace_id=:space"), dict(space=space))
        task, _ = tasks.submit(db, space, owner, uuid4(), 1)
        print(task)
else:
    params = dict(id=sys.argv[2])
    if mode == "offline":
        import operations
        assert not operations.broker_ready()
        assert not worker.dispatch()
        with worker.engine.begin() as db:
            assert db.scalar(text("""SELECT count(*) FROM outbox WHERE task_id=:id
                                     AND retry_count=1 AND published_at IS NULL"""), params) == 1
            db.execute(text("UPDATE outbox SET due_at=now() WHERE task_id=:id"), params)
    elif mode == "online":
        import operations
        assert operations.broker_ready()
        assert worker.dispatch()
        with worker.engine.connect() as db:
            assert db.scalar(text("""SELECT count(*) FROM outbox WHERE task_id=:id
                                     AND retry_count=1 AND published_at IS NOT NULL"""), params) == 1
        print("Redis interruption and outbox replay verified")
