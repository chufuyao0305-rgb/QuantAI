"""Durable cancellation, event cursors and independent summary batches."""
from alembic import op

revision = "003_task_control"
down_revision = "002_tasks"


def upgrade():
    op.execute("""
    CREATE TABLE task_batches (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces, owner_id uuid NOT NULL REFERENCES users,
        idempotency_key uuid NOT NULL, UNIQUE(workspace_id,owner_id,idempotency_key),
        UNIQUE(id,workspace_id,owner_id)
    );
    ALTER TABLE tasks DROP CONSTRAINT tasks_status_check,
        ADD CHECK (status IN ('queued','running','succeeded','failed','cancel_requested','cancelled')),
        ADD COLUMN cancel_reason text CHECK (cancel_reason IN ('user_request','duplicate')),
        ADD COLUMN event_seq integer NOT NULL DEFAULT 0,
        ADD COLUMN batch_id uuid,
        ADD FOREIGN KEY(batch_id,workspace_id,owner_id) REFERENCES task_batches(id,workspace_id,owner_id),
        ADD UNIQUE(batch_id,days);
    UPDATE tasks t SET event_seq=coalesce((SELECT max(seq) FROM task_events WHERE task_id=t.id),0);
    ALTER TABLE task_attempts DROP CONSTRAINT task_attempts_status_check,
        ADD CHECK (status IN ('queued','running','lost','failed','succeeded','cancelled'));
    """)


def downgrade():
    op.execute("""
    UPDATE tasks SET status='failed',error_code='CANCELLED',ended_at=coalesce(ended_at,now())
        WHERE status IN ('cancel_requested','cancelled');
    UPDATE task_attempts a SET status='failed' FROM tasks t WHERE a.task_id=t.id AND a.attempt=t.attempt
        AND t.error_code='CANCELLED';
    ALTER TABLE task_attempts DROP CONSTRAINT task_attempts_status_check,
        ADD CHECK (status IN ('queued','running','lost','failed','succeeded'));
    ALTER TABLE tasks DROP CONSTRAINT tasks_status_check,
        ADD CHECK (status IN ('queued','running','failed','succeeded')),
        DROP COLUMN batch_id, DROP COLUMN cancel_reason, DROP COLUMN event_seq;
    DROP TABLE task_batches;
    """)
