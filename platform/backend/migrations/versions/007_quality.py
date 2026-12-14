"""Attempt-scoped sync quality outcome."""
from alembic import op
revision = "007_quality"
down_revision = "006_watchlists"
def upgrade():
    op.execute("""CREATE TABLE sync_quality (
        task_id uuid NOT NULL, attempt integer NOT NULL,
        outcome text NOT NULL CHECK(outcome IN ('succeeded','failed')),
        code text, snapshot_id uuid REFERENCES snapshots,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(task_id,attempt),
        FOREIGN KEY(task_id,attempt) REFERENCES task_attempts
    )""")
def downgrade():
    op.execute("DROP TABLE sync_quality")
