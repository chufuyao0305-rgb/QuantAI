"""Immutable rule-based strategies and their backtest runs."""
from alembic import op

revision = '020_strategies_backtests'
down_revision = '019_analysis_runs'


def upgrade():
    op.execute("""CREATE TABLE strategies (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        created_by uuid NOT NULL REFERENCES users,
        name text NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
        kind text NOT NULL CHECK(kind='close_momentum'),
        params jsonb NOT NULL,
        input_hash text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(workspace_id,input_hash)
    );
    INSERT INTO role_permissions VALUES
      ('admin','strategies.manage'),('admin','strategies.read'),('researcher','strategies.read');
    CREATE TABLE backtests (
        task_id uuid PRIMARY KEY REFERENCES tasks,
        strategy_id uuid NOT NULL REFERENCES strategies,
        config jsonb NOT NULL
    );
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL));
    INSERT INTO role_permissions VALUES ('admin','backtests.submit'),('researcher','backtests.submit');
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM tasks WHERE operation='backtest') THEN
            RAISE EXCEPTION 'Restore the pre-backtest backup to preserve run history';
        END IF;
    END $$;
    DELETE FROM role_permissions WHERE permission IN
      ('backtests.submit','strategies.manage','strategies.read');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL));
    DROP TABLE backtests,strategies;
    """)
