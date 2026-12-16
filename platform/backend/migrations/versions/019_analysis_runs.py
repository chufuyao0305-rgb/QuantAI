from alembic import op
revision='019_analysis_runs'
down_revision='018_analysis_prechecks'

def upgrade():
    op.execute("""ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR
      (operation='analysis' AND days IS NULL AND source_id IS NULL));
    CREATE TABLE analysis_runs (
      task_id uuid PRIMARY KEY REFERENCES tasks,
      reservation_id uuid NOT NULL UNIQUE REFERENCES budget_reservations,
      inputs jsonb NOT NULL
    );""")

def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM tasks WHERE operation='analysis') THEN
      RAISE EXCEPTION 'Restore pre-analysis backup to preserve research history'; END IF; END $$;
      DROP TABLE analysis_runs;
      ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
      ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK (
      (operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR
      (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')));""")
