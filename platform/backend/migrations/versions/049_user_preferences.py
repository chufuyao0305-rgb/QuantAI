"""GAP-27: Persist user preferences server-side for cross-device sync."""
from alembic import op

revision = "049_user_preferences"
down_revision = "048_dsl_strategy"


def upgrade():
    op.execute("""
    CREATE TABLE user_preferences (
      user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
      prefs jsonb NOT NULL DEFAULT '{}'::jsonb,
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS user_preferences;")
