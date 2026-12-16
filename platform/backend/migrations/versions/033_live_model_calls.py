"""Persist the shared first-rollout DeepSeek budget."""
from alembic import op

revision = '033_live_model_calls'
down_revision = '032_release_history'


def upgrade():
    op.execute("""
        CREATE TABLE live_model_calls (
            task_id uuid PRIMARY KEY,
            amount numeric(12,6) NOT NULL CHECK (amount >= 0),
            price_version text NOT NULL,
            input_tokens integer,
            output_tokens integer,
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK ((input_tokens IS NULL AND output_tokens IS NULL)
                OR (input_tokens IS NOT NULL AND output_tokens IS NOT NULL
                    AND input_tokens > 0 AND output_tokens > 0))
        )
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM live_model_calls) THEN
                RAISE EXCEPTION 'Live model budget history must be retained';
            END IF;
        END $$
    """)
    op.execute('DROP TABLE live_model_calls')
