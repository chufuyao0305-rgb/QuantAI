from alembic import op
revision = "014_online_sync"
down_revision = "013_source_settings"
def upgrade():
    op.execute("CREATE TABLE online_syncs(task_id uuid PRIMARY KEY REFERENCES tasks,start_date date NOT NULL,end_date date NOT NULL,requests_used integer NOT NULL DEFAULT 0 CHECK(requests_used BETWEEN 0 AND 2))")
def downgrade():
    op.execute("DROP TABLE online_syncs")
