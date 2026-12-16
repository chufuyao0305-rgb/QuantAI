"""Allow daily login summaries at a configurable UTC time."""

from alembic import op

revision = "035_schedule_time"
down_revision = "034_login_summary_schedules"


def upgrade():
    op.execute("""ALTER TABLE login_summary_schedules ADD COLUMN utc_minute smallint
                NOT NULL DEFAULT 0 CHECK (utc_minute BETWEEN 0 AND 1439)""")


def downgrade():
    op.execute("ALTER TABLE login_summary_schedules DROP COLUMN utc_minute")
