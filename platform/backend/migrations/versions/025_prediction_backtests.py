"""M3-A: independent prediction-driven backtest runs over a registered prediction."""
from alembic import op

revision = '025_prediction_backtests'
down_revision = '024_m3a_training'


def upgrade():
    op.execute("""CREATE TABLE prediction_backtests (
        task_id uuid PRIMARY KEY REFERENCES tasks,
        prediction_id uuid NOT NULL REFERENCES predictions,
        config jsonb NOT NULL
    );
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL) OR
      (operation='screen' AND days IS NULL AND source_id IS NULL) OR
      (operation='train' AND days IS NULL AND source_id IS NULL) OR
      (operation='predict_backtest' AND days IS NULL AND source_id IS NULL));
    INSERT INTO role_permissions VALUES ('admin','prediction_backtests.submit'),('researcher','prediction_backtests.submit');
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM tasks WHERE operation='predict_backtest') THEN
            RAISE EXCEPTION 'Restore the pre-predict-backtest backup to preserve run history';
        END IF;
    END $$;
    DELETE FROM role_permissions WHERE permission='prediction_backtests.submit';
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL) OR
      (operation='backtest' AND days IS NULL AND source_id IS NULL) OR
      (operation='screen' AND days IS NULL AND source_id IS NULL) OR
      (operation='train' AND days IS NULL AND source_id IS NULL));
    DROP TABLE prediction_backtests;
    """)
