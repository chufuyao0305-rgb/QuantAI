"""M3-A: versioned datasets, training runs, registered models and predictions."""
from alembic import op

revision = '024_m3a_training'
down_revision = '023_fixture_inputs'


def upgrade():
    op.execute("""CREATE TABLE datasets (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        created_by uuid NOT NULL REFERENCES users,
        name text NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
        kind text NOT NULL CHECK(kind='synthetic_multi'),
        config jsonb NOT NULL,
        input_hash text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(workspace_id,input_hash)
    );
    CREATE TABLE trainings (
        task_id uuid PRIMARY KEY REFERENCES tasks,
        dataset_id uuid NOT NULL REFERENCES datasets,
        config jsonb NOT NULL
    );
    CREATE TABLE models (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        training_task_id uuid NOT NULL REFERENCES tasks,
        artifact_sha256 text NOT NULL,
        lineage jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE predictions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        model_id uuid NOT NULL REFERENCES models,
        artifact_sha256 text NOT NULL,
        as_of date NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL) OR
      (operation='screen' AND days IS NULL AND source_id IS NULL) OR
      (operation='train' AND days IS NULL AND source_id IS NULL));
    INSERT INTO role_permissions VALUES
      ('admin','datasets.manage'),('admin','datasets.read'),('researcher','datasets.read'),
      ('admin','trainings.submit'),('researcher','trainings.submit'),
      ('admin','ml_models.read'),('researcher','ml_models.read'),
      ('admin','ml_predictions.read'),('researcher','ml_predictions.read');
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM tasks WHERE operation='train') THEN
            RAISE EXCEPTION 'Restore the pre-train backup to preserve run history';
        END IF;
    END $$;
    DELETE FROM role_permissions WHERE permission IN
      ('datasets.manage','datasets.read','trainings.submit','ml_models.read','ml_predictions.read');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL) OR
      (operation='screen' AND days IS NULL AND source_id IS NULL));
    DROP TABLE predictions,models,trainings,datasets;
    """)
