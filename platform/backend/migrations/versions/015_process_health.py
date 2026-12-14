from alembic import op
revision = "015_process_health"
down_revision = "014_online_sync"
def upgrade():
    op.execute("CREATE TABLE process_heartbeats(kind text CHECK(kind IN ('worker','coordinator')),instance uuid NOT NULL,seen_at timestamptz NOT NULL,PRIMARY KEY(kind,instance))")
def downgrade():
    op.execute("DROP TABLE process_heartbeats")
