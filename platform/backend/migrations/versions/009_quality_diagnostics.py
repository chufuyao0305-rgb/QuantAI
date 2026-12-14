"""Safe structural locations; no source values."""
from alembic import op
revision = "009_quality_diagnostics"
down_revision = "008_quality_rules"

def upgrade():
    op.execute("ALTER TABLE sync_quality ADD COLUMN diagnostic jsonb")

def downgrade():
    op.execute("ALTER TABLE sync_quality DROP COLUMN diagnostic")
