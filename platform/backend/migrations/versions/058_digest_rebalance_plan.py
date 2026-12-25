"""Add rebalance_plan jsonb column to daily_signal_digests."""
from alembic import op

revision = "058_digest_rebalance_plan"
down_revision = "057_daily_signal_schedule"


def upgrade():
    op.execute("""
    ALTER TABLE daily_signal_digests
      ADD COLUMN IF NOT EXISTS rebalance_plan jsonb NOT NULL DEFAULT '{}'::jsonb;
    """)


def downgrade():
    op.execute("""
    ALTER TABLE daily_signal_digests
      DROP COLUMN IF EXISTS rebalance_plan;
    """)
