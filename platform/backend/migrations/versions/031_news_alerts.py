"""Synthetic news provenance, frozen alerts and independent in-app delivery."""
from alembic import op

revision='031_news_alerts'
down_revision='030_portfolio_rebalance'


def operations(extra):
    values="'analysis','backtest','screen','train','predict_backtest','joint_screen','joint_evaluate','paper_step'"+(",'news_import','alert_evaluate','notification_deliver'" if extra else '')
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK ((operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR (operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR (operation IN ("+values+") AND days IS NULL AND source_id IS NULL))")


def upgrade():
    op.execute("""CREATE TABLE news_items (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,owner_id uuid NOT NULL REFERENCES users,
      content jsonb NOT NULL,sha256 text NOT NULL,annotation jsonb NOT NULL,annotation_sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,owner_id,sha256));
    CREATE TABLE news_sources (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),item_id uuid NOT NULL REFERENCES news_items,
      source_id text NOT NULL,canonical_uri text NOT NULL,payload jsonb NOT NULL,sha256 text NOT NULL,
      UNIQUE(item_id,source_id,canonical_uri));
    CREATE TABLE news_imports (task_id uuid PRIMARY KEY REFERENCES tasks,inputs jsonb NOT NULL,sha256 text NOT NULL);
    CREATE TABLE news_import_members (task_id uuid NOT NULL REFERENCES news_imports,source_id uuid NOT NULL REFERENCES news_sources,PRIMARY KEY(task_id,source_id));
    CREATE TABLE alert_rules (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,owner_id uuid NOT NULL REFERENCES users,
      name text NOT NULL,account_id uuid NOT NULL REFERENCES paper_accounts,identity_sha256 text NOT NULL,
      request_hash text NOT NULL,idempotency_key uuid NOT NULL,enabled boolean NOT NULL DEFAULT true,muted_until timestamptz,
      control_revision integer NOT NULL DEFAULT 1,created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,owner_id,idempotency_key));
    CREATE TABLE alert_rule_versions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),rule_id uuid NOT NULL REFERENCES alert_rules,ordinal integer NOT NULL,parent_id uuid REFERENCES alert_rule_versions,
      config jsonb NOT NULL,sha256 text NOT NULL,idempotency_key uuid NOT NULL,request_hash text NOT NULL,
      UNIQUE(rule_id,ordinal),UNIQUE(rule_id,idempotency_key));
    CREATE TABLE alert_evaluations (task_id uuid PRIMARY KEY REFERENCES tasks,inputs jsonb NOT NULL,sha256 text NOT NULL);
    CREATE TABLE alerts (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,owner_id uuid NOT NULL REFERENCES users,
      rule_version_id uuid NOT NULL REFERENCES alert_rule_versions,evaluation_task_id uuid NOT NULL REFERENCES alert_evaluations,
      observation_key text NOT NULL,payload jsonb NOT NULL,sha256 text NOT NULL,acknowledged_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,owner_id,rule_version_id,observation_key));
    CREATE TABLE notification_deliveries (
      id uuid PRIMARY KEY,alert_id uuid NOT NULL UNIQUE REFERENCES alerts,task_id uuid NOT NULL UNIQUE REFERENCES tasks,
      generation integer NOT NULL CHECK(generation BETWEEN 1 AND 3));
    CREATE TABLE notification_jobs (task_id uuid PRIMARY KEY REFERENCES tasks,delivery_id uuid NOT NULL REFERENCES notification_deliveries,inputs jsonb NOT NULL,sha256 text NOT NULL);
    CREATE TABLE notifications (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),delivery_id uuid NOT NULL UNIQUE REFERENCES notification_deliveries,
      workspace_id uuid NOT NULL REFERENCES workspaces,owner_id uuid NOT NULL REFERENCES users,
      payload jsonb NOT NULL,sha256 text NOT NULL,read_at timestamptz,created_at timestamptz NOT NULL DEFAULT now());
    INSERT INTO role_permissions VALUES ('admin','news.manage'),('researcher','news.manage'),('admin','alerts.manage'),('researcher','alerts.manage');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    """)
    operations(True)


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM news_imports) OR EXISTS(SELECT 1 FROM alert_rules) OR EXISTS(SELECT 1 FROM alert_evaluations) THEN
      RAISE EXCEPTION 'Restore pre-M4-C backup to preserve history'; END IF; END $$;
    DROP TABLE notifications,notification_jobs,notification_deliveries,alerts,alert_evaluations,alert_rule_versions,alert_rules,news_import_members,news_imports,news_sources,news_items;
    DELETE FROM role_permissions WHERE permission IN ('news.manage','alerts.manage');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    """)
    operations(False)
