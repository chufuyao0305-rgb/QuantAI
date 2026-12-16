"""Synthetic paper accounts, atomic session matching and append-only ledger."""
from alembic import op

revision='029_paper_accounts'
down_revision='028_joint_screens'


def operations(extra):
    values="'analysis','backtest','screen','train','predict_backtest','joint_screen','joint_evaluate'"+(", 'paper_step'" if extra else '')
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK ((operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR (operation IN ("+values+") AND days IS NULL AND source_id IS NULL))")


def upgrade():
    op.execute("""CREATE TABLE paper_rules (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,
      created_by uuid NOT NULL REFERENCES users,config jsonb NOT NULL,sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,sha256));
    CREATE TABLE paper_accounts (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,
      owner_id uuid NOT NULL REFERENCES users,name text NOT NULL,rule_id uuid NOT NULL REFERENCES paper_rules,
      rule_sha256 text NOT NULL,snapshot jsonb NOT NULL,snapshot_sha256 text NOT NULL,
      initial_cash numeric(24,6) NOT NULL,cash numeric(24,6) NOT NULL CHECK(cash>=0),
      session integer NOT NULL DEFAULT 0 CHECK(session BETWEEN 0 AND 47),
      idempotency_key uuid NOT NULL,input_hash text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,owner_id,idempotency_key));
    CREATE TABLE paper_orders (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),sequence bigserial UNIQUE,account_id uuid NOT NULL REFERENCES paper_accounts,
      client_order_id uuid NOT NULL,input_hash text NOT NULL,request jsonb NOT NULL,
      instrument text NOT NULL,side text NOT NULL CHECK(side IN ('buy','sell')),
      quantity integer NOT NULL CHECK(quantity>0),filled integer NOT NULL DEFAULT 0 CHECK(filled>=0 AND filled<=quantity),
      limit_price numeric(24,6) NOT NULL CHECK(limit_price>0),tif text NOT NULL CHECK(tif IN ('DAY','GTC')),
      submitted_session integer NOT NULL,status text NOT NULL CHECK(status IN ('open','partial','filled','cancelled','expired')),
      reserved_cash numeric(24,6) NOT NULL DEFAULT 0 CHECK(reserved_cash>=0),UNIQUE(account_id,client_order_id));
    CREATE INDEX paper_orders_account ON paper_orders(account_id,sequence);
    CREATE TABLE paper_steps (
      task_id uuid PRIMARY KEY REFERENCES tasks,account_id uuid NOT NULL REFERENCES paper_accounts,
      expected_session integer NOT NULL,input_hash text NOT NULL);
    CREATE INDEX paper_steps_account ON paper_steps(account_id);
    CREATE TABLE paper_fills (
      id uuid PRIMARY KEY,account_id uuid NOT NULL REFERENCES paper_accounts,order_id uuid NOT NULL REFERENCES paper_orders,
      session integer NOT NULL,payload jsonb NOT NULL,sha256 text NOT NULL,UNIQUE(order_id,session));
    CREATE TABLE paper_lots (
      id uuid PRIMARY KEY,account_id uuid NOT NULL REFERENCES paper_accounts,fill_id uuid NOT NULL UNIQUE REFERENCES paper_fills,
      instrument text NOT NULL,acquired_session integer NOT NULL,sellable_session integer NOT NULL,
      quantity integer NOT NULL,remaining integer NOT NULL CHECK(remaining>=0 AND remaining<=quantity));
    CREATE TABLE paper_ledger (
      account_id uuid NOT NULL REFERENCES paper_accounts,seq integer NOT NULL,payload jsonb NOT NULL,sha256 text NOT NULL,
      PRIMARY KEY(account_id,seq));
    CREATE FUNCTION paper_ledger_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      RAISE EXCEPTION 'Paper ledger is append-only'; END $$;
    CREATE TRIGGER paper_ledger_no_change BEFORE UPDATE OR DELETE ON paper_ledger
      FOR EACH ROW EXECUTE FUNCTION paper_ledger_immutable();
    INSERT INTO role_permissions VALUES ('admin','paper.manage'),('researcher','paper.manage'),('admin','paper.rules.manage');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    """)
    operations(True)


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM paper_accounts) OR EXISTS(SELECT 1 FROM paper_rules) THEN
      RAISE EXCEPTION 'Restore pre-M4-A backup to preserve history'; END IF; END $$;
    DROP TABLE paper_ledger,paper_lots,paper_fills,paper_steps,paper_orders,paper_accounts,paper_rules;
    DROP FUNCTION paper_ledger_immutable();
    DELETE FROM role_permissions WHERE permission IN ('paper.manage','paper.rules.manage');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    """)
    operations(False)
