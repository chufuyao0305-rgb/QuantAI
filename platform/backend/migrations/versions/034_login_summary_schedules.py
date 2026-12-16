"""Persist private daily schedules and workspace workflow selection."""

from alembic import op

revision = "034_login_summary_schedules"
down_revision = "033_live_model_calls"


def upgrade():
    op.execute("""
        CREATE TABLE login_summary_schedules (
            workspace_id uuid NOT NULL REFERENCES workspaces,
            owner_id uuid NOT NULL REFERENCES users,
            days smallint NOT NULL CHECK (days IN (1, 7, 30)),
            enabled boolean NOT NULL,
            next_run_at timestamptz NOT NULL,
            last_run_at timestamptz,
            PRIMARY KEY (workspace_id, owner_id, days)
        )
    """)
    op.execute("""
        CREATE TABLE workspace_analysis_workflows (
            workspace_id uuid PRIMARY KEY REFERENCES workspaces,
            workflow_id text NOT NULL CHECK (workflow_id IN ('offline-evidence-v1', 'offline-evidence-v2'))
        )
    """)
    op.execute("""CREATE INDEX login_summary_schedules_due
                ON login_summary_schedules (next_run_at) WHERE enabled""")


def downgrade():
    op.execute("DROP TABLE workspace_analysis_workflows")
    op.execute("DROP TABLE login_summary_schedules")
