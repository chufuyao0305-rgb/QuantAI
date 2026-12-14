"""Dated security identities and versioned market sessions."""
from alembic import op

revision = "005_reference"
down_revision = "004_snapshots"


def upgrade():
    op.execute("""
    CREATE EXTENSION IF NOT EXISTS btree_gist;
    CREATE TABLE instruments (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES workspaces,
        exchange text NOT NULL, local_symbol text NOT NULL, asset_type text NOT NULL, currency text NOT NULL,
        valid_from date NOT NULL, valid_to date NOT NULL CHECK(valid_to>=valid_from),
        status text NOT NULL CHECK(status IN ('sample','delisted','unknown')),
        UNIQUE(id,workspace_id),
        EXCLUDE USING gist (workspace_id WITH =, exchange WITH =, local_symbol WITH =,
                            daterange(valid_from,valid_to,'[]') WITH &&)
    );
    CREATE TABLE instrument_aliases (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
        instrument_id uuid NOT NULL, provider text NOT NULL, provider_symbol text NOT NULL,
        valid_from date NOT NULL, valid_to date NOT NULL CHECK(valid_to>=valid_from),
        FOREIGN KEY(instrument_id,workspace_id) REFERENCES instruments(id,workspace_id),
        UNIQUE(id,workspace_id,provider),
        EXCLUDE USING gist (workspace_id WITH =, provider WITH =, provider_symbol WITH =,
                            daterange(valid_from,valid_to,'[]') WITH &&)
    );
    CREATE TABLE calendar_versions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES workspaces,
        market text NOT NULL, timezone text NOT NULL, source text NOT NULL, hash text NOT NULL,
        UNIQUE(workspace_id,hash), UNIQUE(id,workspace_id,source)
    );
    CREATE TABLE calendar_sessions (
        calendar_version_id uuid REFERENCES calendar_versions, trade_date date,
        kind text NOT NULL CHECK(kind IN ('regular','half_day','holiday','temporary_closure','observed')),
        segments jsonb NOT NULL, PRIMARY KEY(calendar_version_id,trade_date),
        CHECK ((jsonb_array_length(segments)>0)=(kind IN ('regular','half_day')))
    );
    CREATE TABLE snapshot_reference (
        snapshot_id uuid PRIMARY KEY, workspace_id uuid NOT NULL, source_id text NOT NULL,
        alias_id uuid NOT NULL, calendar_version_id uuid NOT NULL,
        FOREIGN KEY(snapshot_id,workspace_id,source_id) REFERENCES snapshots(id,workspace_id,source_id),
        FOREIGN KEY(alias_id,workspace_id,source_id) REFERENCES instrument_aliases(id,workspace_id,provider),
        FOREIGN KEY(calendar_version_id,workspace_id,source_id) REFERENCES calendar_versions(id,workspace_id,source)
    );
    """)


def downgrade():
    op.execute("DROP TABLE snapshot_reference,calendar_sessions,calendar_versions,instrument_aliases,instruments")
