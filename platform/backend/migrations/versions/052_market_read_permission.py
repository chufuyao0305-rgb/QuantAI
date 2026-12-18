"""GAP-19: Grant read-only market.read permission to admin, researcher, and viewer roles."""
from alembic import op

revision = "052_market_read_permission"
down_revision = "051_strategy_deployments"


def upgrade():
    op.execute(
        """
        INSERT INTO role_permissions(role, permission)
        VALUES
            ('admin', 'market.read'),
            ('researcher', 'market.read'),
            ('viewer', 'market.read')
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission = 'market.read';")
