"""Persist bounded workflow step metadata in the existing event stream."""
from alembic import op

revision = '044_task_progress'
down_revision = '043_schedule_kinds'


def upgrade():
    op.execute("ALTER TABLE task_events ADD COLUMN payload jsonb NOT NULL DEFAULT '{}'::jsonb")


def downgrade():
    op.execute('ALTER TABLE task_events DROP COLUMN payload')
