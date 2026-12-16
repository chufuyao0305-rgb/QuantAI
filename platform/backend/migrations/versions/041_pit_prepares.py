"""Point-in-time dataset prepare request parameters."""
from alembic import op

revision = "041_pit_prepares"
down_revision = "040_pit_data"


def upgrade():
    op.execute("""
    CREATE TABLE pit_prepares (
        task_id uuid PRIMARY KEY REFERENCES tasks,
        codes jsonb NOT NULL,
        start_date date NOT NULL,
        end_date date NOT NULL
    );
    """)


def downgrade():
    op.execute("DROP TABLE pit_prepares")
