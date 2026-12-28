"""Lift the 48-session cap on paper accounts.

Revision ID: 064_paper_session_unbounded
Revises: 063_live_models_only
Create Date: 2026-12-28

The cap came from 48-session synthetic snapshots; PIT accounts replay the whole
dataset (max_sessions up to 500), so the snapshot length is the only upper bound.
"""
from alembic import op

revision = "064_paper_session_unbounded"
down_revision = "063_live_models_only"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE paper_accounts DROP CONSTRAINT IF EXISTS paper_accounts_session_check;
        ALTER TABLE paper_accounts ADD CONSTRAINT paper_accounts_session_check CHECK (session >= 0);
    """)


def downgrade():
    op.execute("""
        ALTER TABLE paper_accounts DROP CONSTRAINT IF EXISTS paper_accounts_session_check;
        ALTER TABLE paper_accounts ADD CONSTRAINT paper_accounts_session_check CHECK (session BETWEEN 0 AND 47);
    """)
