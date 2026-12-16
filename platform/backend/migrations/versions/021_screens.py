"""Rule-based screening runs over the synthetic universe."""
from alembic import op

revision = '021_screens'
down_revision = '020_strategies_backtests'


def upgrade():
    op.execute("""CREATE TABLE screens (
        task_id uuid PRIMARY KEY REFERENCES tasks,
        config jsonb NOT NULL
    );
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL) OR
      (operation='screen' AND days IS NULL AND source_id IS NULL));
    INSERT INTO role_permissions VALUES ('admin','screens.submit'),('researcher','screens.submit');
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM tasks WHERE operation='screen') THEN
            RAISE EXCEPTION 'Restore the pre-screen backup to preserve run history';
        END IF;
    END $$;
    DELETE FROM role_permissions WHERE permission='screens.submit';
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL));
    DROP TABLE screens;
    """)
