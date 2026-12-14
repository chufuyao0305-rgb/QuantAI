from alembic import op
revision = "012_members_active"
down_revision = "011_members_manage"
def upgrade():
    op.execute("ALTER TABLE memberships ADD COLUMN active boolean NOT NULL DEFAULT true")
def downgrade():
    op.execute("DELETE FROM sessions s USING memberships m WHERE s.user_id=m.user_id AND s.workspace_id=m.workspace_id AND NOT m.active")
    op.execute("DELETE FROM memberships WHERE NOT active")
    op.execute("ALTER TABLE memberships DROP COLUMN active")
