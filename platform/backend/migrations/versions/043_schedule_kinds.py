"""Add kind/params to schedules so news, online sync and PIT prepare can be timed."""
from alembic import op

revision = "043_schedule_kinds"
down_revision = "042_valuation_strategy"


def upgrade():
    op.execute("""
    ALTER TABLE login_summary_schedules
      ADD COLUMN kind text NOT NULL DEFAULT 'login_summary',
      ADD COLUMN params jsonb NOT NULL DEFAULT '{}'::jsonb;
    UPDATE login_summary_schedules SET kind = 'fixture_import' WHERE days = 0;
    ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_pkey;
    ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_days_check;
    ALTER TABLE login_summary_schedules
      ADD CONSTRAINT login_summary_schedules_days_check CHECK (days >= 0),
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN ('login_summary', 'fixture_import', 'news_import', 'online_sync', 'pit_prepare')),
      ADD CONSTRAINT login_summary_schedules_kind_days_check CHECK (
        (kind = 'login_summary' AND days IN (1, 7, 30))
        OR (kind <> 'login_summary' AND days = 0)),
      ADD PRIMARY KEY (workspace_id, owner_id, kind, days);
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (
        SELECT 1 FROM login_summary_schedules
        WHERE kind NOT IN ('login_summary', 'fixture_import')
      ) THEN
        RAISE EXCEPTION 'non-legacy schedule kinds present';
      END IF;
    END $$;
    ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_pkey;
    ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_kind_check;
    ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_kind_days_check;
    ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_days_check;
    ALTER TABLE login_summary_schedules DROP COLUMN kind, DROP COLUMN params;
    ALTER TABLE login_summary_schedules
      ADD CONSTRAINT login_summary_schedules_days_check CHECK (days IN (0, 1, 7, 30)),
      ADD PRIMARY KEY (workspace_id, owner_id, days);
    """)
