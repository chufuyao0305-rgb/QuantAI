"""Private portfolio targets and explicitly confirmed atomic paper order batches."""
from alembic import op

revision='030_portfolio_rebalance'
down_revision='029_paper_accounts'


def upgrade():
    op.execute("""CREATE TABLE portfolios (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,
      owner_id uuid NOT NULL REFERENCES users,name text NOT NULL,account_id uuid NOT NULL REFERENCES paper_accounts,
      idempotency_key uuid NOT NULL,input_hash text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,owner_id,idempotency_key));
    CREATE TABLE portfolio_targets (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),portfolio_id uuid NOT NULL REFERENCES portfolios,
      ordinal integer NOT NULL,parent_id uuid REFERENCES portfolio_targets,config jsonb NOT NULL,sha256 text NOT NULL,
      idempotency_key uuid NOT NULL,input_hash text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(portfolio_id,ordinal),UNIQUE(portfolio_id,idempotency_key));
    CREATE TABLE rebalance_plans (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),portfolio_id uuid NOT NULL REFERENCES portfolios,
      target_id uuid NOT NULL REFERENCES portfolio_targets,inputs jsonb NOT NULL,input_sha256 text NOT NULL,
      report jsonb NOT NULL,sha256 text NOT NULL,idempotency_key uuid NOT NULL,request_hash text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(portfolio_id,idempotency_key));
    CREATE TABLE rebalance_confirmations (
      plan_id uuid PRIMARY KEY REFERENCES rebalance_plans,workspace_id uuid NOT NULL REFERENCES workspaces,
      owner_id uuid NOT NULL REFERENCES users,idempotency_key uuid NOT NULL,payload jsonb NOT NULL,sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,owner_id,idempotency_key));
    CREATE TABLE rebalance_confirmation_keys (
      workspace_id uuid NOT NULL REFERENCES workspaces,owner_id uuid NOT NULL REFERENCES users,
      idempotency_key uuid NOT NULL,plan_id uuid NOT NULL REFERENCES rebalance_confirmations(plan_id),
      PRIMARY KEY(workspace_id,owner_id,idempotency_key));
    INSERT INTO role_permissions VALUES ('admin','portfolios.manage'),('researcher','portfolios.manage');
    """)


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portfolios) THEN
      RAISE EXCEPTION 'Restore pre-M4-B backup to preserve history'; END IF; END $$;
    DROP TABLE rebalance_confirmation_keys,rebalance_confirmations,rebalance_plans,portfolio_targets,portfolios;
    DELETE FROM role_permissions WHERE permission='portfolios.manage';
    """)
