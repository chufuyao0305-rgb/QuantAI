"""Allow scheduled CSI benchmark constituent & SW sector sync for Brinson attribution."""
from alembic import op

revision = "054_benchmark_sync_schedule"
down_revision = "053_market_lake_schedule"


def upgrade():
    op.execute("""
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate',
          'market_lake_sync', 'benchmark_sync'
        )
      );
    """)


def downgrade():
    op.execute("""
    DELETE FROM login_summary_schedules WHERE kind = 'benchmark_sync';
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate', 'market_lake_sync'
        )
      );
    """)
