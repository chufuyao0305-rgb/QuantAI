"""Allow daily post-close full-market PIT lake incremental sync schedules."""
from alembic import op

revision = "053_market_lake_schedule"
down_revision = "052_market_read_permission"


def upgrade():
    op.execute("""
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate', 'market_lake_sync'
        )
      );
    """)


def downgrade():
    op.execute("""
    DELETE FROM login_summary_schedules WHERE kind = 'market_lake_sync';
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate'
        )
      );
    """)
