"""Support weekly login summary schedules."""
from alembic import op

revision = "036_schedule_weekday"
down_revision = "035_schedule_time"


def upgrade():
    op.execute("""ALTER TABLE login_summary_schedules ADD COLUMN iso_weekday smallint
                NOT NULL DEFAULT 0 CHECK (iso_weekday BETWEEN 0 AND 7)""")


def downgrade():
    op.execute("ALTER TABLE login_summary_schedules DROP COLUMN iso_weekday")
