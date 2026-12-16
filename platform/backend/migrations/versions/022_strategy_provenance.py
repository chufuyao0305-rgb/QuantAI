"""Frozen report provenance on immutable strategy versions."""
from alembic import op
revision = '022_strategy_provenance'
down_revision = '021_screens'


def upgrade():
    op.execute("ALTER TABLE strategies ADD COLUMN provenance jsonb NOT NULL DEFAULT '{}'::jsonb")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM strategies WHERE provenance <> '{}'::jsonb) THEN
            RAISE EXCEPTION 'Restore pre-provenance backup to preserve research references';
        END IF;
    END $$;
    ALTER TABLE strategies DROP COLUMN provenance;
    """)
