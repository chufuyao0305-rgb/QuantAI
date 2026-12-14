"""Preserve the validator version used by each sync attempt."""
from alembic import op
revision = "008_quality_rules"
down_revision = "007_quality"

def upgrade():
    op.execute("ALTER TABLE sync_quality ADD COLUMN rule_version text")

def downgrade():
    op.execute("ALTER TABLE sync_quality DROP COLUMN rule_version")
