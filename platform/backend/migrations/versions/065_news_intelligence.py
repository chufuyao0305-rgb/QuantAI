"""News intelligence: timeline/filter columns, AI reviews and the news_stream schedule kind.

The jsonb content/annotation stay the hashed source of truth; the new columns are a query index
derived from them (first availability, instruments, label, provider, event and score).
"""
from alembic import op

revision = "065_news_intelligence"
down_revision = "064_paper_session_unbounded"

KINDS = (
    "'login_summary', 'fixture_import', 'news_import', 'online_sync', 'pit_prepare', 'alert_evaluate', "
    "'market_lake_sync', 'benchmark_sync', 'daily_signal_push', 'intraday_monitor', 'weekly_review'"
)


def upgrade():
    op.execute("""
    ALTER TABLE news_items
      ADD COLUMN first_available_at timestamptz,
      ADD COLUMN first_published_at timestamptz,
      ADD COLUMN instruments text[] NOT NULL DEFAULT '{}',
      ADD COLUMN label text,
      ADD COLUMN provider text,
      ADD COLUMN event_type text,
      ADD COLUMN impact_level text,
      ADD COLUMN sentiment_score smallint;

    UPDATE news_items i SET
      instruments = ARRAY(SELECT jsonb_array_elements_text(i.content->'instruments')),
      label = i.annotation->>'label',
      provider = coalesce(i.content->>'provider', (SELECT s.source_id FROM news_sources s WHERE s.item_id = i.id ORDER BY s.id LIMIT 1)),
      first_available_at = (SELECT min((s.payload->>'available_at')::timestamptz) FROM news_sources s WHERE s.item_id = i.id),
      first_published_at = (SELECT min((s.payload->>'published_at')::timestamptz) FROM news_sources s WHERE s.item_id = i.id);

    CREATE INDEX ix_news_items_timeline ON news_items (workspace_id, owner_id, first_available_at DESC, id DESC);
    CREATE INDEX ix_news_items_instruments ON news_items USING gin (instruments);

    CREATE TABLE news_ai_reviews (
      item_id uuid PRIMARY KEY REFERENCES news_items(id) ON DELETE CASCADE,
      workspace_id uuid NOT NULL REFERENCES workspaces(id),
      owner_id uuid NOT NULL REFERENCES users(id),
      item_sha256 text NOT NULL,
      payload jsonb NOT NULL,
      sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_news_ai_reviews_owner ON news_ai_reviews (workspace_id, owner_id, created_at DESC);
    """)
    op.execute(f"""
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (kind IN ({KINDS}, 'news_stream'));
    """)


def downgrade():
    op.execute(f"""
    DELETE FROM login_summary_schedules WHERE kind = 'news_stream';
    ALTER TABLE login_summary_schedules
      DROP CONSTRAINT login_summary_schedules_kind_check,
      ADD CONSTRAINT login_summary_schedules_kind_check CHECK (kind IN ({KINDS}));
    DROP TABLE news_ai_reviews;
    DROP INDEX ix_news_items_instruments;
    DROP INDEX ix_news_items_timeline;
    ALTER TABLE news_items
      DROP COLUMN sentiment_score,
      DROP COLUMN impact_level,
      DROP COLUMN event_type,
      DROP COLUMN provider,
      DROP COLUMN label,
      DROP COLUMN instruments,
      DROP COLUMN first_published_at,
      DROP COLUMN first_available_at;
    """)
