"""Allow valuation_value strategy kind for point-in-time value factor backtests."""
from alembic import op

revision = "042_valuation_strategy"
down_revision = "041_pit_prepares"


def upgrade():
    op.execute("""
    ALTER TABLE strategies DROP CONSTRAINT strategies_kind_check;
    ALTER TABLE strategies ADD CONSTRAINT strategies_kind_check
      CHECK (kind IN ('close_momentum', 'prediction_topk_dropout', 'valuation_value'));
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM strategies WHERE kind = 'valuation_value') THEN
        RAISE EXCEPTION 'valuation_value strategies present; refusing downgrade to preserve history';
      END IF;
    END $$;
    ALTER TABLE strategies DROP CONSTRAINT strategies_kind_check;
    ALTER TABLE strategies ADD CONSTRAINT strategies_kind_check
      CHECK (kind IN ('close_momentum', 'prediction_topk_dropout'));
    """)
