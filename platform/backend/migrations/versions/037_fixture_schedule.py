"""Add a scope-limited local fixture sync schedule."""
from alembic import op

revision = "037_fixture_schedule"
down_revision = "036_schedule_weekday"


def upgrade():
    op.execute("ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_days_check")
    op.execute("""ALTER TABLE login_summary_schedules ADD CONSTRAINT login_summary_schedules_days_check
                CHECK (days IN (0, 1, 7, 30))""")


def downgrade():
    op.execute("DELETE FROM login_summary_schedules WHERE days=0")
    op.execute("ALTER TABLE login_summary_schedules DROP CONSTRAINT login_summary_schedules_days_check")
    op.execute("""ALTER TABLE login_summary_schedules ADD CONSTRAINT login_summary_schedules_days_check
                CHECK (days IN (1, 7, 30))""")
