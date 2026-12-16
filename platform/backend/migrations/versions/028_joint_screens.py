"""Bounded joint screening, evidence-labelled child tasks and frozen drafts."""
from alembic import op

revision='028_joint_screens'
down_revision='027_strategy_comparisons'


def operation_constraint(include):
    extra=" OR (operation IN ('joint_screen','joint_evaluate') AND days IS NULL AND source_id IS NULL)" if include else ''
    op.execute("ALTER TABLE tasks ADD CONSTRAINT tasks_operation_check CHECK ("
               "(operation='login_summary' AND days IS NOT NULL AND source_id IS NULL) OR "
               "(operation='data_sync' AND days IS NULL AND source_id IN ('fixture','zhitu')) OR "
               "(operation IN ('analysis','backtest','screen','train','predict_backtest') AND days IS NULL AND source_id IS NULL)"+extra+")")


def upgrade():
    op.execute("""CREATE TABLE joint_mappings (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,
      created_by uuid NOT NULL REFERENCES users,config jsonb NOT NULL,sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,sha256));
    CREATE TABLE joint_prechecks (
      token_hash text PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES workspaces,owner_id uuid NOT NULL REFERENCES users,
      input_hash text NOT NULL,inputs jsonb NOT NULL,budget_version integer NOT NULL,
      expires_at timestamptz NOT NULL DEFAULT now()+interval '10 minutes',consumed_at timestamptz);
    CREATE TABLE joint_runs (
      task_id uuid PRIMARY KEY REFERENCES tasks,inputs jsonb NOT NULL,sha256 text NOT NULL);
    CREATE TABLE joint_children (
      task_id uuid PRIMARY KEY REFERENCES tasks,parent_id uuid NOT NULL REFERENCES joint_runs,
      position integer NOT NULL,evidence jsonb NOT NULL,sha256 text NOT NULL,
      reservation_id uuid REFERENCES budget_reservations,
      UNIQUE(parent_id,position));
    CREATE TABLE joint_drafts (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES workspaces,
      owner_id uuid NOT NULL REFERENCES users,parent_id uuid NOT NULL REFERENCES joint_runs,
      idempotency_key uuid NOT NULL,input_hash text NOT NULL,payload jsonb NOT NULL,sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,owner_id,idempotency_key));
    INSERT INTO role_permissions VALUES ('admin','joint.manage'),('researcher','joint.manage'),('admin','joint.mapping.manage');
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    """)
    operation_constraint(True)


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM joint_runs) OR EXISTS(SELECT 1 FROM joint_mappings) OR EXISTS(SELECT 1 FROM joint_drafts) THEN
        RAISE EXCEPTION 'Restore pre-M3-C backup to preserve history';
      END IF;
    END $$;
    DELETE FROM role_permissions WHERE permission IN ('joint.manage','joint.mapping.manage');
    DROP TABLE joint_drafts,joint_children,joint_runs,joint_prechecks,joint_mappings;
    ALTER TABLE tasks DROP CONSTRAINT tasks_operation_check;
    """)
    operation_constraint(False)
