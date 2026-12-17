"""Add workspace external alert webhook channels (WeCom, Feishu, Generic JSON)."""
from alembic import op

revision = "047_alert_webhooks"
down_revision = "046_pit_real_datasets"


def upgrade():
    op.execute("""
    CREATE TABLE alert_webhooks (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      created_by uuid NOT NULL REFERENCES users(id),
      name text NOT NULL,
      channel text NOT NULL CHECK (channel IN ('wecom', 'feishu', 'generic')),
      url text NOT NULL,
      secret text,
      enabled boolean NOT NULL DEFAULT true,
      last_status text,
      last_error text,
      last_sent_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX alert_webhooks_workspace_idx ON alert_webhooks (workspace_id, created_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS alert_webhooks;")
