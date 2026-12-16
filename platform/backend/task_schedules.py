"""Dispatch login summaries and local fixture imports through the task outbox."""

from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

import tasks


def next_occurrence(minutes, weekday):
    return f"""(
        SELECT min(candidate) AT TIME ZONE 'UTC'
        FROM generate_series(0, 7) AS day_offset
        CROSS JOIN LATERAL (
            SELECT date_trunc('day', now() AT TIME ZONE 'UTC')
                + day_offset * interval '1 day' + {minutes} * interval '1 minute' AS candidate
        ) AS occurrence
        WHERE candidate > now() AT TIME ZONE 'UTC'
          AND ({weekday} = 0 OR extract(isodow FROM candidate) = {weekday})
    )"""


def list_for_owner(db, space, user):
    rows = db.execute(text("""
        SELECT choices.days, coalesce(s.enabled, false) AS enabled, s.last_run_at,
               coalesce(s.utc_minute, 0) AS utc_minute, coalesce(s.iso_weekday, 0) AS iso_weekday,
               CASE WHEN s.enabled THEN s.next_run_at END AS next_run_at
        FROM (VALUES (1), (7), (30), (0)) AS choices(days)
        LEFT JOIN login_summary_schedules s
        ON s.days=choices.days AND s.workspace_id=:space AND s.owner_id=:user
        ORDER BY choices.days=0, choices.days
    """), dict(space=space, user=user)).mappings()
    return [dict(row, last_run_at=row["last_run_at"].isoformat() if row["last_run_at"] else None,
                 next_run_at=row["next_run_at"].isoformat() if row["next_run_at"] else None) for row in rows]


def set_enabled(db, space, user, days, enabled, utc_minute=None, iso_weekday=None):
    new_minute = "coalesce(:minute, 0)"
    new_weekday = "coalesce(:weekday, 0)"
    minute = "coalesce(:minute, login_summary_schedules.utc_minute)"
    weekday = "coalesce(:weekday, login_summary_schedules.iso_weekday)"
    db.execute(text(f"""
        INSERT INTO login_summary_schedules
            (workspace_id, owner_id, days, enabled, next_run_at, utc_minute, iso_weekday)
        VALUES (:space, :user, :days, :enabled, {next_occurrence(new_minute, new_weekday)},
                {new_minute}, {new_weekday})
        ON CONFLICT (workspace_id, owner_id, days)
        DO UPDATE SET enabled=EXCLUDED.enabled, utc_minute={minute}, iso_weekday={weekday},
                      next_run_at={next_occurrence(minute, weekday)}
        WHERE login_summary_schedules.enabled IS DISTINCT FROM EXCLUDED.enabled
           OR login_summary_schedules.utc_minute IS DISTINCT FROM {minute}
           OR login_summary_schedules.iso_weekday IS DISTINCT FROM {weekday}
    """), dict(space=space, user=user, days=days, enabled=enabled, minute=utc_minute, weekday=iso_weekday))


def dispatch_due(db):
    rows = db.execute(text("""
        SELECT s.workspace_id, s.owner_id, s.days, s.next_run_at
        FROM login_summary_schedules s
        JOIN memberships m ON m.workspace_id=s.workspace_id AND m.user_id=s.owner_id
        JOIN users u ON u.id=s.owner_id
        WHERE s.enabled AND s.next_run_at<=now() AND m.active AND u.active
              AND m.role='admin'
        ORDER BY s.next_run_at LIMIT 20 FOR UPDATE OF s SKIP LOCKED
    """)).all()
    for row in rows:
        params = dict(space=row.workspace_id, user=row.owner_id, days=row.days)
        key = uuid5(NAMESPACE_URL, f"quantai-login-summary:{row.workspace_id}:{row.owner_id}:{row.days}:{row.next_run_at.isoformat()}")
        if row.days == 0:
            db.execute(text("SELECT id FROM workspaces WHERE id=:space FOR UPDATE"), params)
            source_enabled = db.scalar(text("""SELECT enabled FROM source_settings
                WHERE workspace_id=:space AND source_id='fixture'"""), params)
            task = None
            if source_enabled is not False:
                task, _ = tasks.submit(db, row.workspace_id, row.owner_id, key, None, source="fixture")
        else:
            task, _ = tasks.submit(db, row.workspace_id, row.owner_id, key, row.days)
        db.execute(text(f"""
            UPDATE login_summary_schedules
            SET last_run_at=CASE WHEN :submitted THEN now() ELSE last_run_at END,
                next_run_at={next_occurrence('utc_minute', 'iso_weekday')}
            WHERE workspace_id=:space AND owner_id=:user AND days=:days
        """), dict(params, submitted=task is not None))
