"""Persist per-user research review plans inside the workspace."""
from alembic import op

revision = "071_research_tracking"
down_revision = "070_quant_real_only"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE research_tracking (
            workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            instrument_id uuid NOT NULL,
            review_date date,
            note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, user_id, instrument_id),
            FOREIGN KEY (instrument_id, workspace_id) REFERENCES instruments(id, workspace_id) ON DELETE CASCADE
        );
        CREATE INDEX research_tracking_user_idx ON research_tracking(workspace_id, user_id, updated_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE research_tracking;")
