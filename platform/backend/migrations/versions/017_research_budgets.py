"""Workspace budget policies and atomic reservation ledger."""
from alembic import op

revision = '017_research_budgets'
down_revision = '016_model_configs'


def upgrade():
    op.execute("""
    CREATE TABLE research_budgets (
      workspace_id uuid PRIMARY KEY REFERENCES workspaces,
      currency text NOT NULL CHECK(currency='CNY'),
      monthly_limit numeric(18,6) NOT NULL CHECK(monthly_limit>=0),
      concurrency integer NOT NULL CHECK(concurrency BETWEEN 1 AND 4),
      version integer NOT NULL CHECK(version>0)
    );
    CREATE TABLE budget_reservations (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES research_budgets,
      owner_id uuid NOT NULL REFERENCES users,
      idempotency_key uuid NOT NULL, input_hash text NOT NULL,
      period date NOT NULL, amount numeric(18,6) NOT NULL CHECK(amount>=0),
      actual numeric(18,6) CHECK(actual>=0 AND actual<=amount),
      price_version text NOT NULL,
      status text NOT NULL CHECK(status IN ('pending','settled','released')),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,owner_id,idempotency_key)
    );
    INSERT INTO role_permissions VALUES
      ('admin','budgets.manage'),('admin','budgets.read'),('researcher','budgets.read');
    """)


def downgrade():
    op.execute("DROP TABLE budget_reservations,research_budgets")
    op.execute("DELETE FROM role_permissions WHERE permission IN ('budgets.manage','budgets.read')")
