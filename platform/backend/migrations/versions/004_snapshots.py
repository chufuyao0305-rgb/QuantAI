"""Local immutable daily samples."""
from alembic import op

revision = "004_snapshots"
down_revision = "003_task_control"


def upgrade():
    op.execute("""
    INSERT INTO role_permissions VALUES ('admin','snapshots.manage');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check, ALTER COLUMN days DROP NOT NULL,
        ADD COLUMN source_id text,
        ADD CONSTRAINT tasks_operation_check CHECK (
          (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
          (operation='data_sync' AND days IS NULL AND source_id IS NOT NULL AND source_id IN ('fixture','zhitu'))),
        ADD UNIQUE(id,workspace_id);
    CREATE TABLE artifacts (
        id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces,
        task_id uuid NOT NULL, attempt integer NOT NULL, sha256 text NOT NULL, size_bytes bigint NOT NULL,
        FOREIGN KEY(task_id,attempt) REFERENCES task_attempts,
        FOREIGN KEY(task_id,workspace_id) REFERENCES tasks(id,workspace_id),
        UNIQUE(id,workspace_id), UNIQUE(task_id)
    );
    CREATE TABLE snapshots (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
        source_id text NOT NULL, version text NOT NULL, artifact_id uuid NOT NULL UNIQUE,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY(artifact_id,workspace_id) REFERENCES artifacts(id,workspace_id),
        UNIQUE(workspace_id,source_id,version), UNIQUE(id,workspace_id,source_id)
    );
    CREATE TABLE snapshot_heads (
        workspace_id uuid, source_id text, snapshot_id uuid NOT NULL,
        PRIMARY KEY(workspace_id,source_id),
        FOREIGN KEY(snapshot_id,workspace_id,source_id) REFERENCES snapshots(id,workspace_id,source_id)
    );
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM tasks WHERE operation='data_sync') THEN
            RAISE EXCEPTION 'Restore the pre-sync backup to preserve task history';
        END IF;
    END $$;
    DROP TABLE snapshot_heads,snapshots,artifacts;
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check, DROP CONSTRAINT tasks_id_workspace_id_key,
        DROP COLUMN source_id, ALTER COLUMN days SET NOT NULL, ADD CHECK (operation='login_summary');
    DELETE FROM role_permissions WHERE permission='snapshots.manage';
    """)
