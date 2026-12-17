"""Schedule bounded rule-alert evaluations and record each dispatch outcome."""
from alembic import op

revision = "045_alert_schedules"
down_revision = "044_task_progress"


def upgrade():
    op.execute("""
    ALTER TABLE login_summary_schedules
      ADD COLUMN last_outcome text,
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN ('login_summary', 'fixture_import', 'news_import', 'online_sync', 'pit_prepare', 'alert_evaluate'));
    """)


def downgrade():
    # Only schedule configuration is removed: alert evaluations, alerts and deliveries live in their own
    # tables and keep their history guards in the earlier migrations.
    op.execute("""
    DELETE FROM login_summary_schedules WHERE kind = 'alert_evaluate';
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN ('login_summary', 'fixture_import', 'news_import', 'online_sync', 'pit_prepare')),
      DROP COLUMN last_outcome;
    """)
