"""Point-in-time Zhitu dataset storage (D-047)."""
from alembic import op

revision = "040_pit_data"
down_revision = "039_zhitu_history"

_BASE_OPS = ("'analysis','backtest','screen','train','predict_backtest','joint_screen',"
             "'joint_evaluate','paper_step','news_import','alert_evaluate','notification_deliver'")


def _check(with_pit):
    pit = "(operation='pit_prepare' AND days IS NULL AND source_id IN ('zhitu_pit')) OR " if with_pit else ""
    return ("(operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR "
            "(operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR " + pit +
            f"(operation IN ({_BASE_OPS}) AND days IS NULL AND source_id IS NULL)")


def upgrade():
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check")
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (" + _check(True) + ")")
    op.execute("INSERT INTO role_permissions VALUES ('admin','pit.manage'),('researcher','pit.manage')")
    op.execute("""
    CREATE TABLE pit_datasets (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        version text NOT NULL,
        size_bytes bigint NOT NULL,
        instrument_count integer NOT NULL CHECK (instrument_count BETWEEN 1 AND 200),
        start_date date NOT NULL,
        end_date date NOT NULL,
        requests_used integer NOT NULL DEFAULT 0 CHECK (requests_used BETWEEN 0 AND 1000),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE(workspace_id, version)
    );
    CREATE TABLE pit_universe (
        dataset_id uuid NOT NULL REFERENCES pit_datasets,
        instrument text NOT NULL,
        listing_date date,
        PRIMARY KEY(dataset_id, instrument)
    );
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM tasks WHERE operation='pit_prepare') THEN
            RAISE EXCEPTION 'Restore the pre-pit backup to preserve point-in-time prepare history';
        END IF;
    END $$;
    DROP TABLE pit_universe, pit_datasets;
    DELETE FROM role_permissions WHERE permission='pit.manage';
    """)
    op.execute("ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check")
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (" + _check(False) + ")")
