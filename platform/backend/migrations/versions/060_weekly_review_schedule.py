"""Add weekly_review schedule kind.

Revision ID: 060_weekly_review_schedule
Revises: 059_intraday_monitor_schedule
Create Date: 2026-12-25
"""
from alembic import op

revision = "060_weekly_review_schedule"
down_revision = "059_intraday_monitor_schedule"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE login_summary_schedules
        DROP CONSTRAINT IF EXISTS login_summary_schedules_kind_check;
        ALTER TABLE login_summary_schedules
        ADD CONSTRAINT login_summary_schedules_kind_check
        CHECK (kind IN (
            'login_summary', 'fixture_import', 'news_import', 'online_sync',
            'pit_prepare', 'alert_evaluate', 'market_lake_sync', 'benchmark_sync',
            'daily_signal_push', 'intraday_monitor', 'weekly_review'
        ));
    """)


def downgrade():
    op.execute("""
        DELETE FROM login_summary_schedules WHERE kind = 'weekly_review';
        ALTER TABLE login_summary_schedules
        DROP CONSTRAINT IF EXISTS login_summary_schedules_kind_check;
        ALTER TABLE login_summary_schedules
        ADD CONSTRAINT login_summary_schedules_kind_check
        CHECK (kind IN (
            'login_summary', 'fixture_import', 'news_import', 'online_sync',
            'pit_prepare', 'alert_evaluate', 'market_lake_sync', 'benchmark_sync',
            'daily_signal_push', 'intraday_monitor'
        ));
    """)
