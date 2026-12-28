"""Allow tiered intraday events, trailing stops and the monitor watchdog in intraday_alert_logs.

Revision ID: 066_intraday_tiers_watchdog
Revises: 065_news_intelligence
Create Date: 2026-12-28
"""
from alembic import op

revision = "066_intraday_tiers_watchdog"
down_revision = "065_news_intelligence"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE intraday_alert_logs
        DROP CONSTRAINT IF EXISTS intraday_alert_logs_event_kind_check;
        ALTER TABLE intraday_alert_logs
        ADD CONSTRAINT intraday_alert_logs_event_kind_check
        CHECK (event_kind IN (
            'drop', 'drop_deep', 'limit_down',
            'surge', 'surge_strong', 'limit_up',
            'stop_loss', 'take_profit', 'trailing_stop',
            'monitor_stalled'
        ));
    """)


def downgrade():
    op.execute("""
        DELETE FROM intraday_alert_logs
        WHERE event_kind NOT IN ('drop', 'surge', 'stop_loss', 'take_profit');
        ALTER TABLE intraday_alert_logs
        DROP CONSTRAINT IF EXISTS intraday_alert_logs_event_kind_check;
        ALTER TABLE intraday_alert_logs
        ADD CONSTRAINT intraday_alert_logs_event_kind_check
        CHECK (event_kind IN ('drop', 'surge', 'stop_loss', 'take_profit'));
    """)
