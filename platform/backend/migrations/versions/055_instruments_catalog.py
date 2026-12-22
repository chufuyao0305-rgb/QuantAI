"""Add name/industry and listed status to instruments catalog."""
from alembic import op

revision = "055_instruments_catalog"
down_revision = "054_benchmark_sync_schedule"


def upgrade():
    op.execute("""
    ALTER TABLE instruments
      ADD COLUMN IF NOT EXISTS name text NOT NULL DEFAULT '',
      ADD COLUMN IF NOT EXISTS industry text NOT NULL DEFAULT '';
    ALTER TABLE instruments
      DROP CONSTRAINT IF EXISTS instruments_status_check,
      ADD CONSTRAINT instruments_status_check
        CHECK (status IN ('listed', 'sample', 'delisted', 'unknown'));
    CREATE INDEX IF NOT EXISTS ix_instruments_space_exchange_symbol
      ON instruments (workspace_id, exchange, local_symbol);
    """)


def downgrade():
    op.execute("""
    DROP INDEX IF EXISTS ix_instruments_space_exchange_symbol;
    UPDATE instruments SET status = 'unknown' WHERE status = 'listed';
    ALTER TABLE instruments
      DROP CONSTRAINT IF EXISTS instruments_status_check,
      ADD CONSTRAINT instruments_status_check
        CHECK (status IN ('sample', 'delisted', 'unknown'));
    ALTER TABLE instruments
      DROP COLUMN IF EXISTS industry,
      DROP COLUMN IF EXISTS name;
    """)
