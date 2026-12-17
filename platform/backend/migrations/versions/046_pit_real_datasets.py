"""Allow real point-in-time A-share datasets in the M3-A quant training pipeline."""
from alembic import op
from sqlalchemy import text

revision = "046_pit_real_datasets"
down_revision = "045_alert_schedules"


def upgrade():
    op.execute("""
    ALTER TABLE datasets
      DROP CONSTRAINT datasets_kind_check,
      ADD CONSTRAINT datasets_kind_check CHECK (kind IN ('synthetic_multi', 'pit_real'));
    """)


def downgrade():
    conn = op.get_bind()
    if conn.scalar(text("SELECT count(*) FROM datasets WHERE kind = 'pit_real'")):
        raise RuntimeError("Refusing downgrade of 046_pit_real_datasets to preserve history")
    op.execute("""
    ALTER TABLE datasets
      DROP CONSTRAINT datasets_kind_check,
      ADD CONSTRAINT datasets_kind_check CHECK (kind = 'synthetic_multi');
    """)
