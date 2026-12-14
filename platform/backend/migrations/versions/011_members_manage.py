from alembic import op
revision = "011_members_manage"
down_revision = "010_audit_read"
def upgrade():
    op.execute("INSERT INTO role_permissions VALUES ('admin','members.manage')")
def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission='members.manage'")
