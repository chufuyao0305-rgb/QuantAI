from alembic import op
revision = "013_source_settings"
down_revision = "012_members_active"
def upgrade():
    op.execute("CREATE TABLE source_settings(workspace_id uuid REFERENCES workspaces,source_id text CHECK(source_id IN ('fixture','zhitu')),enabled boolean NOT NULL,version integer NOT NULL,PRIMARY KEY(workspace_id,source_id))")
def downgrade():
    op.execute("DROP TABLE source_settings")
