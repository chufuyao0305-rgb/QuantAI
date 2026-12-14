"""Durable task state and attempt-scoped delivery."""
from alembic import op

revision = "002_tasks"
down_revision = "001_identity"


def upgrade():
    op.execute("""
    INSERT INTO role_permissions VALUES ('admin','audit.summary');
    CREATE INDEX audit_login_time ON audit_events(workspace_id,created_at) WHERE action='login';
    CREATE TABLE tasks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid UNIQUE NOT NULL DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces, owner_id uuid NOT NULL REFERENCES users,
        operation text NOT NULL CHECK (operation='login_summary'),
        days integer NOT NULL CHECK (days IN (1,7,30)), input_hash text NOT NULL,
        idempotency_key uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed')),
        attempt integer NOT NULL DEFAULT 1, error_code text, ended_at timestamptz,
        UNIQUE(workspace_id,owner_id,operation,idempotency_key)
    );
    CREATE INDEX tasks_by_owner ON tasks(workspace_id,owner_id,created_at DESC);
    CREATE TABLE task_attempts (
        task_id uuid REFERENCES tasks, attempt integer, PRIMARY KEY(task_id,attempt),
        fencing_token bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
        worker_id text, heartbeat_at timestamptz, lease_until timestamptz,
        status text NOT NULL CHECK (status IN ('queued','running','lost','failed','succeeded'))
    );
    CREATE TABLE task_events (
        task_id uuid, attempt integer NOT NULL, seq integer, type text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(task_id,seq), FOREIGN KEY(task_id,attempt) REFERENCES task_attempts
    );
    CREATE TABLE outbox (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), task_id uuid NOT NULL, attempt integer NOT NULL,
        published_at timestamptz, retry_count integer NOT NULL DEFAULT 0,
        due_at timestamptz NOT NULL DEFAULT now(), UNIQUE(task_id,attempt),
        FOREIGN KEY(task_id,attempt) REFERENCES task_attempts
    );
    CREATE INDEX outbox_due ON outbox(due_at);
    CREATE TABLE task_results (
        task_id uuid PRIMARY KEY, attempt integer NOT NULL, payload jsonb NOT NULL,
        sha256 text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY(task_id,attempt) REFERENCES task_attempts
    );
    """)


def downgrade():
    op.execute("""
    DROP TABLE task_results,outbox,task_events,task_attempts,tasks;
    DROP INDEX audit_login_time;
    DELETE FROM role_permissions WHERE permission='audit.summary';
    """)
