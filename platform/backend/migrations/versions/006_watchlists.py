"""Private watchlist groups and workspace-scoped members."""
from alembic import op

revision = "006_watchlists"
down_revision = "005_reference"


def upgrade():
    op.execute("""
    CREATE TABLE watchlists (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        owner_id uuid NOT NULL REFERENCES users,
        name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 64),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE(workspace_id,owner_id,name), UNIQUE(id,workspace_id)
    );
    CREATE TABLE watchlist_items (
        watchlist_id uuid NOT NULL, workspace_id uuid NOT NULL, instrument_id uuid NOT NULL,
        note text NOT NULL DEFAULT '' CHECK(length(note)<=500),
        etag uuid NOT NULL DEFAULT gen_random_uuid(),
        added_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(watchlist_id,instrument_id),
        FOREIGN KEY(watchlist_id,workspace_id) REFERENCES watchlists(id,workspace_id) ON DELETE CASCADE,
        FOREIGN KEY(instrument_id,workspace_id) REFERENCES instruments(id,workspace_id)
    );
    """)


def downgrade():
    op.execute("DROP TABLE watchlist_items, watchlists")
