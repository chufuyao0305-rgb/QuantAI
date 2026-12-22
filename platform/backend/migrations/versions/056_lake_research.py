"""Lake-backed Qlib research runs (full-market multi-year rolling training + backtest)."""
from alembic import op

revision = "056_lake_research"
down_revision = "055_instruments_catalog"

_BASE_OPS = ("'analysis','backtest','screen','train','predict_backtest','joint_screen',"
             "'joint_evaluate','paper_step','news_import','alert_evaluate','notification_deliver'")


def _check(with_lake):
    ops = _BASE_OPS + (",'lake_research'" if with_lake else "")
    return ("(operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR "
            "(operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR "
            "(operation='pit_prepare' AND days IS NULL AND source_id IN ('zhitu_pit')) OR "
            f"(operation IN ({ops}) AND days IS NULL AND source_id IS NULL)")


def upgrade():
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check")
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (" + _check(True) + ")")
    op.execute("""
    CREATE TABLE lake_research_runs (
        task_id uuid PRIMARY KEY REFERENCES tasks,
        workspace_id uuid NOT NULL REFERENCES workspaces,
        config jsonb NOT NULL,
        artifact_dir text,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM tasks WHERE operation='lake_research') THEN
            RAISE EXCEPTION 'Restore a pre-056 backup to preserve lake research history';
        END IF;
    END $$;
    DROP TABLE lake_research_runs;
    """)
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check")
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (" + _check(False) + ")")
