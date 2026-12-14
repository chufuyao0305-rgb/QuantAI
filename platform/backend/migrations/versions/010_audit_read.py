"""Workspace administrator audit access."""
from alembic import op
revision = "010_audit_read"
down_revision = "009_quality_diagnostics"

def upgrade():
    op.execute("INSERT INTO role_permissions(role,permission) VALUES ('admin','audit.read')")
    op.execute("CREATE INDEX audit_workspace_history ON audit_events(workspace_id,created_at DESC,id DESC)")

def downgrade():
    op.execute("DROP INDEX audit_workspace_history")
    op.execute("DELETE FROM role_permissions WHERE role='admin' AND permission='audit.read'")
