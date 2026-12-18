"""GAP-13: Strategy live-paper deployment bindings and execution run history."""
from alembic import op

revision = "051_strategy_deployments"
down_revision = "050_open_api_tokens"


def upgrade():
    op.execute("""
    CREATE TABLE strategy_deployments (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      owner_id uuid NOT NULL REFERENCES users(id),
      strategy_id uuid NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
      account_id uuid NOT NULL REFERENCES paper_accounts(id) ON DELETE CASCADE,
      name text NOT NULL,
      status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused')),
      max_orders_per_run integer NOT NULL DEFAULT 5 CHECK (max_orders_per_run BETWEEN 1 AND 20),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX idx_strategy_deployments_ws ON strategy_deployments (workspace_id, created_at DESC);

    CREATE TABLE strategy_deployment_runs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      deployment_id uuid NOT NULL REFERENCES strategy_deployments(id) ON DELETE CASCADE,
      workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      as_of text NOT NULL,
      signals jsonb NOT NULL DEFAULT '[]'::jsonb,
      orders_submitted jsonb NOT NULL DEFAULT '[]'::jsonb,
      status text NOT NULL DEFAULT 'succeeded',
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX idx_strategy_deployment_runs_dep ON strategy_deployment_runs (deployment_id, created_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS strategy_deployment_runs;")
    op.execute("DROP TABLE IF EXISTS strategy_deployments;")
