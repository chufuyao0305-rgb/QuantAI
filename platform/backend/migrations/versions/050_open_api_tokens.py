"""GAP-25: Workspace-scoped read-only Open API and MCP bearer tokens."""
from alembic import op

revision = "050_open_api_tokens"
down_revision = "049_user_preferences"


def upgrade():
    op.execute("""
    CREATE TABLE open_api_tokens (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      created_by uuid NOT NULL REFERENCES users(id),
      name text NOT NULL,
      token_prefix text NOT NULL,
      token_digest text NOT NULL UNIQUE,
      scopes jsonb NOT NULL DEFAULT '["strategies.read","datasets.read"]'::jsonb,
      revoked_at timestamptz,
      last_used_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX idx_open_api_tokens_workspace ON open_api_tokens (workspace_id, created_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS open_api_tokens;")
