"""Dispatch login summaries, fixture imports, news, online sync and PIT prepares."""
from datetime import timedelta
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5
import json
import re

from sqlalchemy import text

import tasks

KINDS = ("login_summary", "fixture_import", "news_import", "online_sync", "pit_prepare")
NEWS_SOURCES = ("cls", "wallstreetcn", "cninfo", "eastmoney")
PER_STOCK_NEWS = ("cninfo", "eastmoney")
CODE_PATTERN = re.compile(r"^(?:(?:60|68)[0-9]{4}[.]SH|(?:00|30)[0-9]{4}[.]SZ)$")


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


def _serialize(row):
    params = row["params"] if isinstance(row["params"], dict) else json.loads(row["params"] or "{}")
    return dict(kind=row["kind"], days=row["days"], enabled=bool(row["enabled"]),
                utc_minute=row["utc_minute"], iso_weekday=row["iso_weekday"], params=params,
                last_run_at=row["last_run_at"].isoformat() if row["last_run_at"] else None,
                next_run_at=row["next_run_at"].isoformat() if row["next_run_at"] else None)


def catalog():
    """Fixed schedule slots shown to every owner (enabled state comes from the table)."""
    return [
        dict(kind="login_summary", days=1, params={}),
        dict(kind="login_summary", days=7, params={}),
        dict(kind="login_summary", days=30, params={}),
        dict(kind="fixture_import", days=0, params={}),
        dict(kind="news_import", days=0, params=dict(source="cls", limit=20)),
        dict(kind="online_sync", days=0, params={}),
        dict(kind="pit_prepare", days=0, params=dict(codes=["000001.SZ"], lookback_days=45)),
    ]


def validate_params(kind, params, *, enabled, days=None):
    if kind not in KINDS:
        raise ValueError("SCHEDULE_KIND_INVALID")
    if not isinstance(params, dict):
        raise ValueError("SCHEDULE_PARAMS_INVALID")
    if kind == "login_summary":
        if days not in (1, 7, 30) or params:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return {}, days
    if days not in (None, 0):
        raise ValueError("SCHEDULE_PARAMS_INVALID")
    if kind == "fixture_import":
        if params:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return {}, 0
    if kind == "news_import":
        source = params.get("source", "cls")
        limit = params.get("limit", 20)
        code = params.get("code")
        if source not in NEWS_SOURCES or type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if (source in PER_STOCK_NEWS) != (code is not None):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if code is not None and not CODE_PATTERN.fullmatch(code):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        cleaned = dict(source=source, limit=limit)
        if code is not None:
            cleaned["code"] = code
        if enabled and source in PER_STOCK_NEWS and not code:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return cleaned, 0
    if kind == "online_sync":
        code = params.get("provider_code")
        if set(params) - {"provider_code"}:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if code is not None and not CODE_PATTERN.fullmatch(code):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return (dict(provider_code=code) if code else {}), 0
    if kind == "pit_prepare":
        codes = params.get("codes")
        lookback = params.get("lookback_days", 45)
        if not isinstance(codes, list) or not 1 <= len(codes) <= 50:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if any(not isinstance(c, str) or not CODE_PATTERN.fullmatch(c) for c in codes):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if type(lookback) is not int or not 7 <= lookback <= 365:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return dict(codes=list(codes), lookback_days=lookback), 0
    raise ValueError("SCHEDULE_KIND_INVALID")


def list_for_owner(db, space, user):
    stored = { (row["kind"], row["days"]): row for row in db.execute(text("""
        SELECT kind, days, enabled, last_run_at, utc_minute, iso_weekday, params, next_run_at
        FROM login_summary_schedules
        WHERE workspace_id=:space AND owner_id=:user
    """), dict(space=space, user=user)).mappings() }
    items = []
    for slot in catalog():
        row = stored.get((slot["kind"], slot["days"]))
        if row is None:
            items.append(dict(kind=slot["kind"], days=slot["days"], enabled=False, utc_minute=0,
                              iso_weekday=0, params=slot["params"], last_run_at=None, next_run_at=None))
        else:
            items.append(_serialize(dict(row, params=row["params"] or slot["params"])))
    return items


def _upsert(db, space, user, kind, days, enabled, params, utc_minute, iso_weekday):
    new_minute = "coalesce(:minute, 0)"
    new_weekday = "coalesce(:weekday, 0)"
    minute = "coalesce(:minute, login_summary_schedules.utc_minute)"
    weekday = "coalesce(:weekday, login_summary_schedules.iso_weekday)"
    db.execute(text(f"""
        INSERT INTO login_summary_schedules
            (workspace_id, owner_id, kind, days, enabled, next_run_at, utc_minute, iso_weekday, params)
        VALUES (:space, :user, :kind, :days, :enabled, {next_occurrence(new_minute, new_weekday)},
                {new_minute}, {new_weekday}, CAST(:params AS jsonb))
        ON CONFLICT (workspace_id, owner_id, kind, days)
        DO UPDATE SET enabled=EXCLUDED.enabled, utc_minute={minute}, iso_weekday={weekday},
                      params=EXCLUDED.params,
                      next_run_at={next_occurrence(minute, weekday)}
        WHERE login_summary_schedules.enabled IS DISTINCT FROM EXCLUDED.enabled
           OR login_summary_schedules.utc_minute IS DISTINCT FROM {minute}
           OR login_summary_schedules.iso_weekday IS DISTINCT FROM {weekday}
           OR login_summary_schedules.params IS DISTINCT FROM EXCLUDED.params
    """), dict(space=space, user=user, kind=kind, days=days, enabled=enabled,
               minute=utc_minute, weekday=iso_weekday, params=json.dumps(params)))


def set_enabled(db, space, user, days, enabled, utc_minute=None, iso_weekday=None):
    """Legacy path: days 1/7/30 → login_summary, days 0 → fixture_import."""
    if days not in (0, 1, 7, 30):
        raise ValueError("SCHEDULE_PARAMS_INVALID")
    kind = "fixture_import" if days == 0 else "login_summary"
    params, days = validate_params(kind, {}, enabled=enabled, days=None if days == 0 else days)
    _upsert(db, space, user, kind, days, enabled, params, utc_minute, iso_weekday)


def set_kind(db, space, user, kind, enabled, utc_minute=None, iso_weekday=None, params=None, days=None):
    cleaned, resolved_days = validate_params(kind, params or {}, enabled=enabled, days=days)
    _upsert(db, space, user, kind, resolved_days, enabled, cleaned, utc_minute, iso_weekday)


def permission_for(kind):
    return {
        "login_summary": "audit.summary",
        "fixture_import": "audit.summary",
        "news_import": "news.manage",
        "online_sync": "snapshots.manage",
        "pit_prepare": "pit.manage",
    }[kind]


def _enqueue_online(db, space, user, key, provider_code):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import snapshots
    end = datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=1)
    if provider_code is None:
        start = end - timedelta(days=13)
    else:
        start = end - timedelta(days=min(snapshots.MAX_HISTORY_DAYS - 1, 30))
    if db.scalar(text("SELECT enabled FROM source_settings WHERE workspace_id=:space AND source_id='zhitu'"),
                 dict(space=space)) is False:
        return None
    task, created = tasks.submit(db, space, user, key, None, "zhitu")
    if not created:
        existing = db.execute(text("SELECT start_date,end_date,provider_code FROM online_syncs WHERE task_id=:task"),
                              dict(task=task)).first()
        if existing is None or tuple(existing) != (start, end, provider_code):
            return None
        return task
    db.execute(text("INSERT INTO online_syncs(task_id,start_date,end_date,provider_code) VALUES (:task,:start,:end,:code)"),
               dict(task=task, start=start, end=end, code=provider_code))
    return task


def dispatch_due(db):
    rows = db.execute(text("""
        SELECT s.workspace_id, s.owner_id, s.kind, s.days, s.next_run_at, s.params
        FROM login_summary_schedules s
        JOIN memberships m ON m.workspace_id=s.workspace_id AND m.user_id=s.owner_id
        JOIN users u ON u.id=s.owner_id
        WHERE s.enabled AND s.next_run_at<=now() AND m.active AND u.active
              AND m.role='admin'
        ORDER BY s.next_run_at LIMIT 20 FOR UPDATE OF s SKIP LOCKED
    """)).mappings().all()
    for row in rows:
        params = row["params"] if isinstance(row["params"], dict) else json.loads(row["params"] or "{}")
        stamp = row["next_run_at"].isoformat()
        digest = sha256(json.dumps(params, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
        key = uuid5(NAMESPACE_URL,
                    f"quantai-schedule:{row['kind']}:{row['workspace_id']}:{row['owner_id']}:{row['days']}:{digest}:{stamp}")
        space, user, days = row["workspace_id"], row["owner_id"], row["days"]
        task = None
        kind = row["kind"]
        if kind == "login_summary":
            task, _ = tasks.submit(db, space, user, key, days)
        elif kind == "fixture_import":
            db.execute(text("SELECT id FROM workspaces WHERE id=:space FOR UPDATE"), dict(space=space))
            source_enabled = db.scalar(text("""SELECT enabled FROM source_settings
                WHERE workspace_id=:space AND source_id='fixture'"""), dict(space=space))
            if source_enabled is not False:
                task, _ = tasks.submit(db, space, user, key, None, source="fixture")
        elif kind == "news_import":
            import news_alerts
            body = news_alerts.Import(source=params["source"], code=params.get("code"), limit=params.get("limit", 20))
            task, _ = news_alerts.submit_import(db, space, user, key, body)
        elif kind == "online_sync":
            task = _enqueue_online(db, space, user, key, params.get("provider_code"))
        elif kind == "pit_prepare":
            import pit_data
            from datetime import datetime
            from zoneinfo import ZoneInfo
            end = datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=1)
            start = end - timedelta(days=params["lookback_days"])
            try:
                task, _ = pit_data.submit(db, space, user, key, params["codes"], start, end)
            except (ValueError, OSError):
                task = None
        db.execute(text(f"""
            UPDATE login_summary_schedules
            SET last_run_at=CASE WHEN :submitted THEN now() ELSE last_run_at END,
                next_run_at={next_occurrence('utc_minute', 'iso_weekday')}
            WHERE workspace_id=:space AND owner_id=:user AND kind=:kind AND days=:days
        """), dict(space=space, user=user, kind=kind, days=days, submitted=task is not None))
