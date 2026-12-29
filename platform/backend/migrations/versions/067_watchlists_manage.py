"""Let admins and researchers manage their own watchlists.

Revision ID: 067_watchlists_manage
Revises: 066_intraday_tiers_watchdog
Create Date: 2026-12-29
"""
from alembic import op

revision = "067_watchlists_manage"
down_revision = "066_intraday_tiers_watchdog"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        INSERT INTO role_permissions(role, permission)
        VALUES ('admin', 'watchlists.manage'), ('researcher', 'watchlists.manage')
        ON CONFLICT DO NOTHING;
    """)


def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission = 'watchlists.manage';")
