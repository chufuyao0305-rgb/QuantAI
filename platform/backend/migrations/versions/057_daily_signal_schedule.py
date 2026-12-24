"""Add daily_signal_push schedule kind and daily_signal_digests table (Stage E2)."""
from alembic import op

revision = "057_daily_signal_schedule"
down_revision = "056_lake_research"


def upgrade():
    op.execute("""
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate',
          'market_lake_sync', 'benchmark_sync', 'daily_signal_push'
        )
      );

    CREATE TABLE daily_signal_digests (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
        owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        as_of date NOT NULL,
        strategy_id uuid REFERENCES strategies(id) ON DELETE SET NULL,
        strategy_name text NOT NULL,
        strategy_kind text NOT NULL,
        universe_size integer NOT NULL DEFAULT 300,
        top_n integer NOT NULL DEFAULT 10,
        signals jsonb NOT NULL DEFAULT '[]'::jsonb,
        added jsonb NOT NULL DEFAULT '[]'::jsonb,
        dropped jsonb NOT NULL DEFAULT '[]'::jsonb,
        deployments_triggered jsonb NOT NULL DEFAULT '[]'::jsonb,
        webhook_results jsonb NOT NULL DEFAULT '[]'::jsonb,
        status text NOT NULL DEFAULT 'ok',
        created_at timestamptz NOT NULL DEFAULT now()
    );

    CREATE INDEX idx_daily_signal_digests_ws_created
      ON daily_signal_digests (workspace_id, created_at DESC);
    """)


def downgrade():
    op.execute("""
    DROP TABLE IF EXISTS daily_signal_digests;
    DELETE FROM login_summary_schedules WHERE kind = 'daily_signal_push';
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate',
          'market_lake_sync', 'benchmark_sync'
        )
      );
    """)
