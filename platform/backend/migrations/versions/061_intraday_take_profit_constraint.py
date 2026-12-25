"""Allow take_profit event_kind in intraday_alert_logs.

Revision ID: 061_intraday_take_profit_constraint
Revises: 060_weekly_review_schedule
Create Date: 2026-12-25
"""
from alembic import op

revision = "061_intraday_take_profit"
down_revision = "060_weekly_review_schedule"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE intraday_alert_logs
        DROP CONSTRAINT IF EXISTS intraday_alert_logs_event_kind_check;
        ALTER TABLE intraday_alert_logs
        ADD CONSTRAINT intraday_alert_logs_event_kind_check
        CHECK (event_kind IN ('drop', 'surge', 'stop_loss', 'take_profit'));
    """)


def downgrade():
    op.execute("""
        DELETE FROM intraday_alert_logs WHERE event_kind = 'take_profit';
        ALTER TABLE intraday_alert_logs
        DROP CONSTRAINT IF EXISTS intraday_alert_logs_event_kind_check;
        ALTER TABLE intraday_alert_logs
        ADD CONSTRAINT intraday_alert_logs_event_kind_check
        CHECK (event_kind IN ('drop', 'surge', 'stop_loss'));
    """)
