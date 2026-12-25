"""Add intraday_monitor schedule kind and intraday_alert_logs dedup table."""
from alembic import op

revision = "059_intraday_monitor_schedule"
down_revision = "058_digest_rebalance_plan"


def upgrade():
    op.execute("""
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate',
          'market_lake_sync', 'benchmark_sync', 'daily_signal_push',
          'intraday_monitor'
        )
      );

    CREATE TABLE IF NOT EXISTS intraday_alert_logs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      trade_date date NOT NULL,
      instrument_id text NOT NULL,
      event_kind text NOT NULL CHECK (event_kind IN ('drop', 'surge', 'stop_loss')),
      name text NOT NULL DEFAULT '',
      industry text NOT NULL DEFAULT '',
      price double precision NOT NULL,
      change_pct double precision NOT NULL,
      threshold double precision NOT NULL,
      webhook_results jsonb NOT NULL DEFAULT '[]'::jsonb,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (workspace_id, trade_date, instrument_id, event_kind)
    );

    CREATE INDEX IF NOT EXISTS ix_intraday_alert_logs_space_date
      ON intraday_alert_logs (workspace_id, trade_date DESC, created_at DESC);
    """)


def downgrade():
    op.execute("""
    DROP TABLE IF EXISTS intraday_alert_logs;
    DELETE FROM login_summary_schedules WHERE kind = 'intraday_monitor';
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (
        kind IN (
          'login_summary', 'fixture_import', 'news_import',
          'online_sync', 'pit_prepare', 'alert_evaluate',
          'market_lake_sync', 'benchmark_sync', 'daily_signal_push'
        )
      );
    """)
