"""Local deployment audit; no business or account data changes."""
from alembic import op

revision='032_release_history'
down_revision='031_news_alerts'


def upgrade():
    op.execute('''CREATE TABLE release_history (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        release_id text NOT NULL CHECK (length(release_id)=64),
        source_revision text NOT NULL,
        target_revision text NOT NULL,
        database_binding text NOT NULL CHECK (length(database_binding)=64),
        backup_manifest_sha256 text NOT NULL CHECK (length(backup_manifest_sha256)=64),
        applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )''')


def downgrade():
    if op.get_bind().exec_driver_sql('SELECT EXISTS(SELECT 1 FROM release_history)').scalar():
        raise RuntimeError('RELEASE_HISTORY_PRESENT_RESTORE_NEW_DATABASE')
    op.execute('DROP TABLE release_history')
