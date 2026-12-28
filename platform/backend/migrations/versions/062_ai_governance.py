"""AI governance: attribute live model spend and allow disabling model configurations.

Revision ID: 062_ai_governance
Revises: 061_intraday_take_profit
Create Date: 2026-12-28
"""
from alembic import op

revision = "062_ai_governance"
down_revision = "061_intraday_take_profit"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE live_model_calls
            ADD COLUMN workspace_id uuid,
            ADD COLUMN source text NOT NULL DEFAULT 'unattributed'
                CHECK (source ~ '^[a-z0-9_:.-]{1,64}$'),
            ADD COLUMN settlement text CHECK (settlement IN ('usage', 'peak_hold')),
            ADD COLUMN settled_at timestamptz;
        UPDATE live_model_calls SET settlement = 'usage', settled_at = created_at
            WHERE input_tokens IS NOT NULL;
        UPDATE live_model_calls l SET workspace_id = t.workspace_id, source = 'task:' || t.operation
            FROM tasks t WHERE t.id = l.task_id;
        ALTER TABLE live_model_calls ADD CONSTRAINT live_model_calls_settlement_tokens CHECK (
            (settlement IS NULL AND input_tokens IS NULL)
            OR (settlement = 'usage' AND input_tokens IS NOT NULL)
            OR (settlement = 'peak_hold' AND input_tokens IS NULL));
        CREATE INDEX live_model_calls_by_month ON live_model_calls (created_at);
        CREATE INDEX live_model_calls_by_workspace ON live_model_calls (workspace_id, created_at DESC);

        ALTER TABLE model_configs
            ADD COLUMN disabled_at timestamptz,
            ADD COLUMN disabled_by uuid REFERENCES users;
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM live_model_calls WHERE settlement = 'peak_hold') THEN
                RAISE EXCEPTION 'Peak-held live model charges must be retained';
            END IF;
        END $$;
        ALTER TABLE model_configs DROP COLUMN disabled_by, DROP COLUMN disabled_at;
        DROP INDEX live_model_calls_by_workspace;
        DROP INDEX live_model_calls_by_month;
        ALTER TABLE live_model_calls DROP CONSTRAINT live_model_calls_settlement_tokens;
        ALTER TABLE live_model_calls
            DROP COLUMN settled_at, DROP COLUMN settlement, DROP COLUMN source, DROP COLUMN workspace_id;
    """)
