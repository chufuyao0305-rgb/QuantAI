"""Store the selected security and maintain a current snapshot per security."""
from alembic import op

revision = "039_zhitu_history"
down_revision = "038_workflow_versions"


def upgrade():
    op.execute("""
        ALTER TABLE online_syncs ADD COLUMN provider_code text
            CHECK (provider_code ~ '^[0-9]{6}[.](SH|SZ)$');
        ALTER TABLE snapshot_heads ADD COLUMN instrument text NOT NULL DEFAULT 'SYNTH_01';
        UPDATE snapshot_heads SET instrument='CN:SZ:000001' WHERE source_id='zhitu';
        ALTER TABLE snapshot_heads DROP CONSTRAINT snapshot_heads_pkey,
            ADD PRIMARY KEY (workspace_id,source_id,instrument),
            ADD UNIQUE (snapshot_id),
            ALTER COLUMN instrument DROP DEFAULT;
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM online_syncs WHERE provider_code IS NOT NULL) THEN
                RAISE EXCEPTION 'Restore the pre-upgrade backup to preserve selected-stock sync history';
            END IF;
        END $$;
        ALTER TABLE snapshot_heads DROP CONSTRAINT snapshot_heads_snapshot_id_key,
            DROP CONSTRAINT snapshot_heads_pkey, DROP COLUMN instrument,
            ADD PRIMARY KEY (workspace_id,source_id);
        ALTER TABLE online_syncs DROP COLUMN provider_code;
    """)
