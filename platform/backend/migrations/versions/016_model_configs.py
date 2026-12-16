"""Immutable offline research model configurations."""
from alembic import op

revision = '016_model_configs'
down_revision = '015_process_health'


def upgrade():
    op.execute("""CREATE TABLE model_configs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces,
        created_by uuid NOT NULL REFERENCES users,
        name text NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
        provider text NOT NULL CHECK(provider='offline-fixture'),
        model text NOT NULL CHECK(model='contract-fixture-v1'),
        max_output_tokens integer NOT NULL CHECK(max_output_tokens BETWEEN 64 AND 4096),
        input_hash text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(workspace_id,input_hash)
    )""")
    op.execute("INSERT INTO role_permissions VALUES ('admin','models.manage'),('admin','models.read'),('researcher','models.read')")


def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission IN ('models.manage','models.read')")
    op.execute('DROP TABLE model_configs')
