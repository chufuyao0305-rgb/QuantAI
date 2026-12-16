"""Persist immutable workspace workflow versions."""
from alembic import op

revision = "038_workflow_versions"
down_revision = "037_fixture_schedule"


def upgrade():
    op.execute("""
        CREATE TABLE analysis_workflow_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces,
            created_by uuid NOT NULL REFERENCES users,
            version integer NOT NULL CHECK (version > 0),
            definition jsonb NOT NULL,
            UNIQUE(workspace_id, version)
        )
    """)


def downgrade():
    op.execute("DROP TABLE analysis_workflow_versions")
