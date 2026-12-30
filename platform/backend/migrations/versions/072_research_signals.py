"""Local research follow-up inbox. No model requests or external delivery."""
from alembic import op

revision = '072_research_signals'
down_revision = '071_research_tracking'
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE research_tracking
          ADD COLUMN next_scan timestamptz NOT NULL DEFAULT now(),
          ADD COLUMN signal jsonb,
          ADD COLUMN seen_key text;
        CREATE INDEX research_scan_idx ON research_tracking(next_scan);
    """)


def downgrade():
    op.execute("""
        DROP INDEX research_scan_idx;
        ALTER TABLE research_tracking DROP COLUMN next_scan, DROP COLUMN signal, DROP COLUMN seen_key;
    """)
