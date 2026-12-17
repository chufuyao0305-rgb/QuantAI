"""Allow declarative multi-condition dsl_rules strategy kind."""
from alembic import op
from sqlalchemy import text

revision = "048_dsl_strategy"
down_revision = "047_alert_webhooks"


def upgrade():
    op.execute("""
    ALTER TABLE strategies DROP CONSTRAINT strategies_kind_check;
    ALTER TABLE strategies ADD CONSTRAINT strategies_kind_check
      CHECK (kind IN ('close_momentum', 'prediction_topk_dropout', 'valuation_value', 'dsl_rules'));
    """)


def downgrade():
    conn = op.get_bind()
    if conn.scalar(text("SELECT count(*) FROM strategies WHERE kind = 'dsl_rules'")):
        raise RuntimeError("Refusing downgrade of 048_dsl_strategy to preserve history")
    op.execute("""
    ALTER TABLE strategies DROP CONSTRAINT strategies_kind_check;
    ALTER TABLE strategies ADD CONSTRAINT strategies_kind_check
      CHECK (kind IN ('close_momentum', 'prediction_topk_dropout', 'valuation_value'));
    """)
