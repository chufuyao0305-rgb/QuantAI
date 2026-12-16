"""Versioned offline fixture task inputs."""
from alembic import op
revision='023_fixture_inputs'
down_revision='022_strategy_provenance'
def upgrade():
    op.execute("CREATE TABLE fixture_inputs(task_id uuid PRIMARY KEY REFERENCES tasks, version text NOT NULL CHECK(version='fixture-v2'))")
def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM fixture_inputs) THEN
            RAISE EXCEPTION 'Restore pre-fixture-input backup to preserve task inputs';
        END IF;
    END $$;
    DROP TABLE fixture_inputs;
    """)
