"""Dispatch login summaries, fixture imports, news, online sync and PIT prepares."""
from datetime import timedelta
from hashlib import sha256
from uuid import NAMESPACE_URL, UUID, uuid5
import json
import re

from sqlalchemy import text

import tasks

KINDS = ("login_summary", "fixture_import", "news_import", "online_sync", "pit_prepare", "alert_evaluate", "market_lake_sync", "benchmark_sync", "daily_signal_push", "intraday_monitor", "weekly_review", "news_stream")
ALERT_RULE_LIMIT = 10
ALERT_ACCOUNT_LIMIT = 20
STREAM_SOURCES = ("cls", "wallstreetcn")
CODE_PATTERN = re.compile(r"^(?:(?:60|68)[0-9]{4}[.]SH|(?:00|30)[0-9]{4}[.]SZ)$")
TIME_PATTERN = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
# Beijing-time runs covering the pre-open, midday, post-close and late-evening CNINFO disclosure windows.
NEWS_IMPORT_DEFAULTS = dict(times_cst=["08:30", "12:30", "17:30", "20:30", "23:30"], per_stock=20, max_stocks=30)
NEWS_IMPORT_FIRST_LOOKBACK = timedelta(days=2)
NEWS_IMPORT_MAX_LOOKBACK = timedelta(days=7)
NEWS_IMPORT_OVERLAP = timedelta(hours=1)
FOCUS_SCAN_LIMIT = 500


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


NEXT_OF_MINUTES = """(
        SELECT min(candidate) AT TIME ZONE 'UTC'
        FROM generate_series(0, 1) AS day_offset
        CROSS JOIN unnest(CAST(:minutes AS integer[])) AS slot(minute)
        CROSS JOIN LATERAL (
            SELECT date_trunc('day', now() AT TIME ZONE 'UTC')
                + day_offset * interval '1 day' + slot.minute * interval '1 minute' AS candidate
        ) AS occurrence
        WHERE candidate > now() AT TIME ZONE 'UTC'
    )"""


def news_import_params(params):
    """Current-shape params; rows saved before the focus-announcement redesign fall back to the defaults."""
    params = params or {}
    return {key: list(value) if isinstance(value, list) else value
            for key, value in ((key, params.get(key, default)) for key, default in NEWS_IMPORT_DEFAULTS.items())}


def utc_minutes(times_cst):
    return sorted({(int(value[:2]) * 60 + int(value[3:]) - 8 * 60) % (24 * 60) for value in times_cst})


def _serialize(row):
    params = row["params"] if isinstance(row["params"], dict) else json.loads(row["params"] or "{}")
    return dict(kind=row["kind"], days=row["days"], enabled=bool(row["enabled"]),
                utc_minute=row["utc_minute"], iso_weekday=row["iso_weekday"], params=params,
                last_run_at=row["last_run_at"].isoformat() if row["last_run_at"] else None,
                next_run_at=row["next_run_at"].isoformat() if row["next_run_at"] else None,
                last_outcome=row.get("last_outcome"))


def catalog():
    """Core production schedule slots shown to every owner (enabled state comes from the table)."""
    return [
        dict(kind="market_lake_sync", days=0, params=dict(lookback_days=5, refresh_meta=True)),
        dict(kind="benchmark_sync", days=0, params=dict(index_codes=["000300", "000905", "000016", "000852"])),
        dict(kind="daily_signal_push", days=0, params=dict(strategy_ids=[], universe_size=300, run_deployments=True, push_webhook=True)),
        dict(kind="news_stream", days=0, params=dict(sources=list(STREAM_SOURCES), interval_minutes=10, limit=50, only_a_share=False)),
        dict(kind="news_import", days=0, params=news_import_params({})),
        dict(kind="alert_evaluate", days=0, params={}),
        dict(kind="intraday_monitor", days=0, params=dict(interval_minutes=15, drop_pct=4.0, surge_pct=5.0, push_webhook=True)),
        dict(kind="weekly_review", days=0, params=dict(lookback_sessions=5, benchmark_code="000300", push_webhook=True)),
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
        if set(params) - set(NEWS_IMPORT_DEFAULTS):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        cleaned = news_import_params(params)
        times, per_stock, max_stocks = cleaned["times_cst"], cleaned["per_stock"], cleaned["max_stocks"]
        if (
            not isinstance(times, list) or not 1 <= len(times) <= 8
            or any(not isinstance(value, str) or not TIME_PATTERN.fullmatch(value) for value in times)
            or len(set(times)) != len(times)
            or type(per_stock) is not int or not 5 <= per_stock <= 50
            or type(max_stocks) is not int or not 1 <= max_stocks <= 50
        ):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        cleaned["times_cst"] = sorted(times)
        return cleaned, 0
    if kind == "news_stream":
        if set(params) - {"sources", "interval_minutes", "limit", "only_a_share"}:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        sources = params.get("sources", list(STREAM_SOURCES))
        interval = params.get("interval_minutes", 10)
        limit = params.get("limit", 50)
        only_a_share = params.get("only_a_share", False)
        if (
            not isinstance(sources, list) or not sources or any(s not in STREAM_SOURCES for s in sources)
            or type(interval) is not int or not 5 <= interval <= 60
            or type(limit) is not int or not 10 <= limit <= 50
            or type(only_a_share) is not bool
        ):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return dict(sources=list(dict.fromkeys(sources)), interval_minutes=interval, limit=limit, only_a_share=only_a_share), 0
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
    if kind == "alert_evaluate":
        # account_ids empty/absent = every paper account of this user that has rules (default).
        # Legacy single account_id is still accepted and normalised to a one-item list.
        if set(params) - {"account_ids", "account_id"}:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if "account_id" in params and "account_ids" in params:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        raw = params.get("account_ids", [params["account_id"]] if params.get("account_id") is not None else [])
        if not isinstance(raw, list) or len(raw) > ALERT_ACCOUNT_LIMIT:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        try:
            ids = [str(UUID(str(x))) for x in raw]
        except (ValueError, TypeError, AttributeError):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return dict(account_ids=list(dict.fromkeys(ids))), 0
    if kind == "market_lake_sync":
        if set(params) - {"lookback_days", "refresh_meta"}:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        lookback = params.get("lookback_days", 5)
        refresh_meta = params.get("refresh_meta", True)
        if type(lookback) is not int or not 1 <= lookback <= 30 or type(refresh_meta) is not bool:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return dict(lookback_days=lookback, refresh_meta=refresh_meta), 0
    if kind == "benchmark_sync":
        if set(params) - {"index_codes"}:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        codes = params.get("index_codes", ["000300"])
        allowed_idx = {"000300", "000905", "000016", "000852"}
        if not isinstance(codes, list) or not 1 <= len(codes) <= 4 or any(c not in allowed_idx for c in codes):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return dict(index_codes=list(dict.fromkeys(codes))), 0
    if kind == "daily_signal_push":
        allowed_keys = {"strategy_ids", "top_n", "universe_size", "run_deployments", "push_webhook", "include_ai_brief"}
        if set(params) - allowed_keys:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        raw_sids = params.get("strategy_ids", [])
        if not isinstance(raw_sids, list) or len(raw_sids) > 5:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        cleaned_sids = []
        for s in raw_sids:
            try:
                cleaned_sids.append(str(UUID(str(s))))
            except (ValueError, TypeError, AttributeError):
                raise ValueError("SCHEDULE_PARAMS_INVALID")
        top_n = params.get("top_n")
        usize = params.get("universe_size", 300)
        run_dep = params.get("run_deployments", True)
        push_wh = params.get("push_webhook", True)
        inc_ai = params.get("include_ai_brief", False)
        if top_n is not None and (type(top_n) is not int or not 1 <= top_n <= 50):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if type(usize) is not int or not 30 <= usize <= 1500:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        if type(run_dep) is not bool or type(push_wh) is not bool or type(inc_ai) is not bool:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        cleaned = dict(
            strategy_ids=list(dict.fromkeys(cleaned_sids)),
            universe_size=usize,
            run_deployments=run_dep,
            push_webhook=push_wh,
            include_ai_brief=inc_ai,
        )
        if top_n is not None:
            cleaned["top_n"] = top_n
        return cleaned, 0
    if kind == "intraday_monitor":
        allowed_keys = {"interval_minutes", "drop_pct", "surge_pct", "push_webhook", "stop_loss_prices", "take_profit_prices",
                        "auto_cost_stop_loss_pct", "trailing_stop_pct", "trailing_lookback_days"}
        if set(params) - allowed_keys:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        trail = params.get("trailing_stop_pct", None)
        lookback = params.get("trailing_lookback_days", 20)
        if (
            (trail is not None and (isinstance(trail, bool) or not isinstance(trail, (int, float)) or not 1.0 <= float(trail) <= 30.0))
            or type(lookback) is not int or not 5 <= lookback <= 120
        ):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        iv = params.get("interval_minutes", 15)
        drop_pct = params.get("drop_pct", 4.0)
        surge_pct = params.get("surge_pct", 5.0)
        push_wh = params.get("push_webhook", True)
        sl_raw = params.get("stop_loss_prices", {})
        tp_raw = params.get("take_profit_prices", {})
        auto_sl = params.get("auto_cost_stop_loss_pct", None)
        if (
            type(iv) is not int or not 5 <= iv <= 60
            or isinstance(drop_pct, bool) or not isinstance(drop_pct, (int, float)) or not 0.5 <= float(drop_pct) <= 20.0
            or isinstance(surge_pct, bool) or not isinstance(surge_pct, (int, float)) or not 0.5 <= float(surge_pct) <= 20.0
            or type(push_wh) is not bool
            or not isinstance(sl_raw, dict) or len(sl_raw) > 30
            or not isinstance(tp_raw, dict) or len(tp_raw) > 30
            or (auto_sl is not None and (isinstance(auto_sl, bool) or not isinstance(auto_sl, (int, float)) or not 1.0 <= float(auto_sl) <= 30.0))
        ):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        clean_sl: dict[str, float] = {}
        for k, v in sl_raw.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) <= 0:
                raise ValueError("SCHEDULE_PARAMS_INVALID")
            clean_sl[str(k).strip().upper()] = round(float(v), 4)
        clean_tp: dict[str, float] = {}
        for k, v in tp_raw.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) <= 0:
                raise ValueError("SCHEDULE_PARAMS_INVALID")
            clean_tp[str(k).strip().upper()] = round(float(v), 4)
        cleaned = dict(
            interval_minutes=iv,
            drop_pct=round(float(drop_pct), 2),
            surge_pct=round(float(surge_pct), 2),
            push_webhook=push_wh,
        )
        if clean_sl:
            cleaned["stop_loss_prices"] = clean_sl
        if clean_tp:
            cleaned["take_profit_prices"] = clean_tp
        if auto_sl is not None:
            cleaned["auto_cost_stop_loss_pct"] = round(float(auto_sl), 2)
        if trail is not None:
            cleaned["trailing_stop_pct"] = round(float(trail), 2)
            cleaned["trailing_lookback_days"] = lookback
        return cleaned, 0
    if kind == "weekly_review":
        allowed_keys = {"lookback_sessions", "benchmark_code", "push_webhook", "include_ai_summary"}
        if set(params) - allowed_keys:
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        lb = params.get("lookback_sessions", 5)
        bench = params.get("benchmark_code", "000300")
        push_wh = params.get("push_webhook", True)
        inc_ai = params.get("include_ai_summary", False)
        if (
            type(lb) is not int or not 1 <= lb <= 30
            or bench not in {"000300", "000905", "000016", "000852"}
            or type(push_wh) is not bool
            or type(inc_ai) is not bool
        ):
            raise ValueError("SCHEDULE_PARAMS_INVALID")
        return dict(lookback_sessions=lb, benchmark_code=bench, push_webhook=push_wh, include_ai_summary=inc_ai), 0
    raise ValueError("SCHEDULE_KIND_INVALID")


def list_for_owner(db, space, user):
    stored = { (row["kind"], row["days"]): row for row in db.execute(text("""
        SELECT kind, days, enabled, last_run_at, utc_minute, iso_weekday, params, next_run_at, last_outcome
        FROM login_summary_schedules
        WHERE workspace_id=:space AND owner_id=:user
    """), dict(space=space, user=user)).mappings() }
    items = []
    for slot in catalog():
        row = stored.get((slot["kind"], slot["days"]))
        if row is None:
            items.append(dict(kind=slot["kind"], days=slot["days"], enabled=False, utc_minute=0,
                              iso_weekday=0, params=slot["params"], last_run_at=None, next_run_at=None,
                              last_outcome=None))
        else:
            item = _serialize(dict(row, params=row["params"] or slot["params"]))
            if slot["kind"] == "news_import":
                item["params"] = news_import_params(item["params"])
            items.append(item)
    return items


def _upsert(db, space, user, kind, days, enabled, params, utc_minute, iso_weekday):
    new_minute = "coalesce(:minute, 0)"
    new_weekday = "coalesce(:weekday, 0)"
    minute = "coalesce(:minute, login_summary_schedules.utc_minute)"
    weekday = "coalesce(:weekday, login_summary_schedules.iso_weekday)"
    interval_kind = kind in ("intraday_monitor", "news_stream")
    insert_next = "now() + interval '30 seconds'" if interval_kind else next_occurrence(new_minute, new_weekday)
    update_next = "now() + interval '30 seconds'" if interval_kind else next_occurrence(minute, weekday)
    extra = {}
    if kind == "news_import":
        insert_next = update_next = NEXT_OF_MINUTES
        extra = dict(minutes=utc_minutes(params["times_cst"]))
    db.execute(text(f"""
        INSERT INTO login_summary_schedules
            (workspace_id, owner_id, kind, days, enabled, next_run_at, utc_minute, iso_weekday, params)
        VALUES (:space, :user, :kind, :days, :enabled, {insert_next},
                {new_minute}, {new_weekday}, CAST(:params AS jsonb))
        ON CONFLICT (workspace_id, owner_id, kind, days)
        DO UPDATE SET enabled=EXCLUDED.enabled, utc_minute={minute}, iso_weekday={weekday},
                      params=EXCLUDED.params,
                      next_run_at={update_next}
        WHERE login_summary_schedules.enabled IS DISTINCT FROM EXCLUDED.enabled
           OR login_summary_schedules.utc_minute IS DISTINCT FROM {minute}
           OR login_summary_schedules.iso_weekday IS DISTINCT FROM {weekday}
           OR login_summary_schedules.params IS DISTINCT FROM EXCLUDED.params
    """), dict(space=space, user=user, kind=kind, days=days, enabled=enabled,
               minute=utc_minute, weekday=iso_weekday, params=json.dumps(params), **extra))


def set_enabled(db, space, user, days, enabled, utc_minute=None, iso_weekday=None):
    """Legacy path: days 1/7/30 → login_summary, days 0 → fixture_import."""
    if days not in (0, 1, 7, 30):
        raise ValueError("SCHEDULE_PARAMS_INVALID")
    kind = "fixture_import" if days == 0 else "login_summary"
    params, days = validate_params(kind, {}, enabled=enabled, days=None if days == 0 else days)
    _upsert(db, space, user, kind, days, enabled, params, utc_minute, iso_weekday)


def set_kind(db, space, user, kind, enabled, utc_minute=None, iso_weekday=None, params=None, days=None):
    cleaned, resolved_days = validate_params(kind, params or {}, enabled=enabled, days=days)
    if kind == "alert_evaluate" and enabled:
        import paper
        # Only accounts owned by this user in this workspace may be scheduled (raises PAPER_ACCOUNT_MISSING).
        for account_id in cleaned.get("account_ids", []):
            paper.read(db, space, user, UUID(account_id))
    _upsert(db, space, user, kind, resolved_days, enabled, cleaned, utc_minute, iso_weekday)


def permission_for(kind):
    return {
        "login_summary": "audit.summary",
        "fixture_import": "audit.summary",
        "news_import": "news.manage",
        "news_stream": "news.manage",
        "online_sync": "snapshots.manage",
        "pit_prepare": "pit.manage",
        "alert_evaluate": "alerts.manage",
        "market_lake_sync": "pit.manage",
        "benchmark_sync": "pit.manage",
        "daily_signal_push": "strategies.manage",
        "intraday_monitor": "strategies.manage",
        "weekly_review": "strategies.manage",
    }[kind]


def _evaluate_alerts(db, space, user, key, account_id):
    """Freeze the account's current state and its active rule versions, then submit one evaluation.

    Rules that are disabled or muted are left out, so they create no alert. At most ALERT_RULE_LIMIT
    rules are evaluated per tick. Returns (task_id or None, outcome). Repeated ticks reuse the key.
    """
    import news_alerts
    import paper
    try:
        account = paper.read(db, space, user, UUID(account_id))
    except ValueError as error:
        return None, f"skipped:{error}"
    if account["pending_task_id"]:
        return None, "skipped:PAPER_PENDING"
    rules = db.execute(text("""
        SELECT f.id AS rule_id,
               (SELECT v.id FROM alert_rule_versions v WHERE v.rule_id=f.id ORDER BY v.ordinal DESC LIMIT 1) AS version_id
        FROM alert_rules f
        WHERE f.workspace_id=:space AND f.owner_id=:user AND f.account_id=:account
          AND f.enabled AND (f.muted_until IS NULL OR f.muted_until<=now())
        ORDER BY f.created_at, f.id
        LIMIT :limit
    """), dict(space=space, user=user, account=UUID(account_id), limit=ALERT_RULE_LIMIT + 1)).all()
    if not rules:
        return None, "skipped:NO_ACTIVE_RULES"
    truncated = len(rules) > ALERT_RULE_LIMIT
    body = news_alerts.Evaluation(
        account_id=UUID(account_id),
        rule_version_ids=[row.version_id for row in rules[:ALERT_RULE_LIMIT]],
        expected_session=account["session"],
        expected_ledger_sha256=account["ledger_sha256"],
    )
    try:
        with db.begin_nested():
            task, _ = news_alerts.submit_evaluation(db, space, user, key, body)
    except ValueError as error:
        return None, f"failed:{error}"
    return task, f"submitted:{min(len(rules), ALERT_RULE_LIMIT)}" + (":RULE_LIMIT" if truncated else "")


def _alert_accounts(db, space, user, params) -> list[str]:
    """Explicit account_ids when given; otherwise every account of this user that has an enabled rule."""
    explicit = params.get("account_ids")
    if not explicit and params.get("account_id"):
        explicit = [params["account_id"]]
    if explicit:
        return [str(x) for x in explicit][:ALERT_ACCOUNT_LIMIT]
    rows = db.execute(text("""
        SELECT DISTINCT f.account_id FROM alert_rules f
        WHERE f.workspace_id=:space AND f.owner_id=:user AND f.enabled
        ORDER BY f.account_id
        LIMIT :limit
    """), dict(space=space, user=user, limit=ALERT_ACCOUNT_LIMIT)).all()
    return [str(row.account_id) for row in rows]


def _evaluate_all_accounts(db, space, user, key, account_ids):
    """Evaluate each account independently; every account gets its own idempotency key."""
    if not account_ids:
        return None, "skipped:NO_ACTIVE_RULES"
    first_task, outcomes = None, []
    for account_id in account_ids:
        account_key = uuid5(NAMESPACE_URL, f"{key}:{account_id}")
        task, outcome = _evaluate_alerts(db, space, user, account_key, account_id)
        outcomes.append(outcome)
        if task is not None and first_task is None:
            first_task = task
    if len(outcomes) == 1:
        return first_task, outcomes[0]
    submitted = [o for o in outcomes if o.startswith("submitted:")]
    if submitted:
        total = sum(int(o.split(":")[1]) for o in submitted)
        return first_task, f"submitted:{total}:accounts:{len(submitted)}"
    return None, outcomes[0]


def _submit_focus_news(db, space, user, key, params, stamp):
    """Freeze the focus stocks and the incremental window, then submit one CNINFO announcement import.

    The window starts an hour before the last successful scheduled import (bounded to a week) so a
    failed run is covered by the next one; repeated announcements are dropped by link dedup.
    """
    import news_alerts
    import news_entity_linker
    focus = news_entity_linker.collect_focus_codes(db, space, user, max_codes=FOCUS_SCAN_LIMIT)
    if not focus:
        return None, "skipped:NO_FOCUS_STOCKS"
    codes = focus[:params["max_stocks"]]
    last_success = db.scalar(text("""
        SELECT max(t.created_at) FROM tasks t JOIN news_imports ni ON ni.task_id=t.id
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='news_import'
          AND t.status='succeeded' AND ni.inputs->'codes' IS NOT NULL
    """), dict(space=space, user=user))
    since = stamp - NEWS_IMPORT_FIRST_LOOKBACK if last_success is None else last_success - NEWS_IMPORT_OVERLAP
    since = max(since, stamp - NEWS_IMPORT_MAX_LOOKBACK)
    body = news_alerts.Import(source="watchlist_cninfo", limit=params["per_stock"], codes=codes, since=since)
    try:
        with db.begin_nested():
            task, _ = news_alerts.submit_import(db, space, user, key, body)
    except ValueError as error:
        return None, f"failed:{error}"
    outcome = f"submitted:{len(codes)}"
    if len(focus) > len(codes):
        outcome += f":FOCUS_LIMIT:{len(focus)}"
    return task, outcome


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


EXTERNAL_SYNC_KINDS = frozenset({"market_lake_sync", "benchmark_sync", "daily_signal_push", "intraday_monitor", "weekly_review"})


def _sync_market_extras(end):
    """Best-effort daily refresh of benchmark index bars and margin-trading balances."""
    import official_market_data as omd
    import pit_moneyflow_lake

    start_iso, end_iso = (end - timedelta(days=120)).isoformat(), end.isoformat()
    idx_ok = 0
    for idx in omd.SUPPORTED_BENCHMARKS:
        try:
            idx_ok += bool(omd.refresh_benchmark_daily(idx, start_iso, end_iso))
        except Exception:  # noqa: BLE001 - supporting feeds never fail the lake sync
            pass
    try:
        margin_n = int(pit_moneyflow_lake.sync_margin_data().get("rows_written") or 0)
    except Exception:  # noqa: BLE001
        margin_n = 0
    return f":idx={idx_ok}:margin={margin_n}"


def _run_external_sync(kind, params):
    """Run external market/benchmark sync outside any database transaction."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    if kind == "market_lake_sync":
        import pit_lake_engine

        end = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        start = end - timedelta(days=int(params.get("lookback_days", 5)))
        try:
            res = pit_lake_engine.sync_market_tdx_range(
                start, end, refresh_meta=bool(params.get("refresh_meta", True))
            )
            synced_n = len(res.get("synced_days") or [])
            cached_n = len(res.get("skipped_cached") or [])
            failed_n = len(res.get("failed_days") or [])
            rows_n = int(res.get("total_rows_written") or 0)
            val_n = int(res.get("valuations_written") or 0)
            last_outcome = (
                f"synced:{synced_n}:cached:{cached_n}:rows={rows_n}:val={val_n}"
                + (f":failed={failed_n}" if failed_n else "")
            )
            ran_ok = failed_n == 0
            if res.get("reference_rebuilt"):
                last_outcome += ":ref=rebuilt"
            elif rows_n:
                import pit_lake_reference
                try:
                    ref = pit_lake_reference.build()
                    last_outcome += f":ref_sessions={ref['sessions']}"
                except Exception as exc:
                    last_outcome += f":ref_failed={str(exc)[:60]}"
                    ran_ok = False
            mf_n = int(res.get("moneyflow_written") or 0)
            if mf_n:
                last_outcome += f":mf={mf_n}"
            if params.get("refresh_meta", True) and res.get("latest_trade_date"):
                last_outcome += _sync_market_extras(end)
            return ran_ok, last_outcome[:180]
        except Exception as exc:
            return False, f"failed:{str(exc)[:120]}"

    if kind == "benchmark_sync":
        import official_constituents as oc
        import official_market_data as omd

        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        start_iso = (today - timedelta(days=90)).isoformat()
        end_iso = today.isoformat()
        parts: list[str] = []
        ran_ok = True
        for idx in params.get("index_codes", ["000300"]):
            try:
                cached = omd.load_benchmark_daily(idx)
                if len(cached) < 1500:
                    # Backfill long history (2015+) so 5Y PE percentile & MA250 timing always have full depth
                    merged = {r["date"]: r for r in cached}
                    for s_iso, e_iso in (("2015-01-01", "2019-12-31"), ("2020-01-01", end_iso)):
                        for r in omd.fetch_csi_index_daily(idx, s_iso, e_iso):
                            merged[r["date"]] = r
                    if merged:
                        omd.save_benchmark_daily(idx, list(merged.values()))
                else:
                    omd.refresh_benchmark_daily(idx, start_iso, end_iso)
                r = oc.sync_benchmark_sector_inputs(idx, end_date=end_iso, sleep_seconds=0.05, prefer_lake=True)
                parts.append(f"{idx}:{r['with_closes']}/{r['constituents']}")
                if r["failed_codes"]:
                    ran_ok = False
            except Exception as exc:
                parts.append(f"{idx}:err={str(exc)[:40]}")
                ran_ok = False
        return ran_ok, ",".join(parts)[:180]

    raise ValueError("SCHEDULE_KIND_INVALID")


def _dispatch_rows(db, *, defer_external: bool = False):
    rows = db.execute(text("""
        SELECT s.workspace_id, s.owner_id, s.kind, s.days, s.next_run_at, s.params, m.role
        FROM login_summary_schedules s
        JOIN memberships m ON m.workspace_id=s.workspace_id AND m.user_id=s.owner_id
        JOIN users u ON u.id=s.owner_id
        WHERE s.enabled AND s.next_run_at<=now() AND m.active AND u.active
        ORDER BY s.next_run_at LIMIT 20 FOR UPDATE OF s SKIP LOCKED
    """)).mappings().all()
    deferred = []
    for row in rows:
        kind = row["kind"]
        allowed = db.scalar(
            text("SELECT 1 FROM role_permissions WHERE role=:role AND permission=:perm"),
            dict(role=row["role"], perm=permission_for(kind)),
        )
        if not allowed:
            continue
        params = row["params"] if isinstance(row["params"], dict) else json.loads(row["params"] or "{}")
        space, user, days = row["workspace_id"], row["owner_id"], row["days"]
        if defer_external and kind in EXTERNAL_SYNC_KINDS:
            # Advance next_run_at immediately inside this short transaction so row locks release
            # before slow network I/O begins.
            if kind == "intraday_monitor":
                iv = max(5, min(60, int(params.get("interval_minutes", 15))))
                db.execute(text("""
                    UPDATE login_summary_schedules
                    SET last_outcome='running',
                        next_run_at=now() + make_interval(mins => :iv)
                    WHERE workspace_id=:space AND owner_id=:user AND kind=:kind AND days=:days
                """), dict(space=space, user=user, kind=kind, days=days, iv=iv))
            else:
                db.execute(text(f"""
                    UPDATE login_summary_schedules
                    SET last_outcome='running',
                        next_run_at={next_occurrence('utc_minute', 'iso_weekday')}
                    WHERE workspace_id=:space AND owner_id=:user AND kind=:kind AND days=:days
                """), dict(space=space, user=user, kind=kind, days=days))
            deferred.append((space, user, kind, days, params))
            continue
        stamp = row["next_run_at"].isoformat()
        digest = sha256(json.dumps(params, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
        key = uuid5(NAMESPACE_URL,
                    f"quantai-schedule:{row['kind']}:{row['workspace_id']}:{row['owner_id']}:{row['days']}:{digest}:{stamp}")
        task = None
        ran_ok = False
        if kind == "login_summary":
            task, _ = tasks.submit(db, space, user, key, days)
        elif kind == "fixture_import":
            db.execute(text("SELECT id FROM workspaces WHERE id=:space FOR UPDATE"), dict(space=space))
            source_enabled = db.scalar(text("""SELECT enabled FROM source_settings
                WHERE workspace_id=:space AND source_id='fixture'"""), dict(space=space))
            if source_enabled is not False:
                task, _ = tasks.submit(db, space, user, key, None, source="fixture")
        elif kind == "news_import":
            params = news_import_params(params)
            task, last_outcome = _submit_focus_news(db, space, user, key, params, row["next_run_at"])
        elif kind == "news_stream":
            import news_alerts
            submitted, failed = [], []
            for source in params.get("sources", list(STREAM_SOURCES)):
                body = news_alerts.Import(source=source, limit=int(params.get("limit", 50)),
                                          only_a_share=bool(params.get("only_a_share", False)))
                try:
                    with db.begin_nested():
                        submitted.append(news_alerts.submit_import(db, space, user, uuid5(NAMESPACE_URL, f"{key}:{source}"), body)[0])
                except ValueError as error:
                    failed.append(f"{source}={error}")
            task = submitted[0] if submitted else None
            last_outcome = f"submitted:{len(submitted)}" if submitted else f"failed:{','.join(failed)[:120]}"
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
        elif kind == "alert_evaluate":
            task, last_outcome = _evaluate_all_accounts(
                db, space, user, key, _alert_accounts(db, space, user, params)
            )
        elif kind == "daily_signal_push":
            import daily_signals
            try:
                sids = [UUID(x) for x in (params.get("strategy_ids") or [])] or None
                out = daily_signals.run_pipeline(
                    db, space, user,
                    strategy_ids=sids,
                    top_n=params.get("top_n"),
                    universe_size=int(params.get("universe_size", 300)),
                    run_deployments=bool(params.get("run_deployments", True)),
                    push_webhook=bool(params.get("push_webhook", True)),
                    include_ai_brief=bool(params.get("include_ai_brief", False)),
                )
                ran_ok = True
                wh_ok = sum(1 for d in out["digests"] for w in d.get("webhook_results") or [] if w.get("ok"))
                last_outcome = f"digests:{out['count']}:deps:{len(out['deployments_triggered'])}:wh_ok:{wh_ok}"
            except Exception as exc:  # noqa: BLE001
                ran_ok = False
                last_outcome = f"failed:{str(exc)[:120]}"
        elif kind == "intraday_monitor":
            import intraday_monitor
            try:
                out = intraday_monitor.run_scan(
                    db, space, user,
                    drop_pct=float(params.get("drop_pct", 4.0)),
                    surge_pct=float(params.get("surge_pct", 5.0)),
                    stop_loss_prices=params.get("stop_loss_prices") or {},
                    take_profit_prices=params.get("take_profit_prices") or {},
                    auto_cost_stop_loss_pct=params.get("auto_cost_stop_loss_pct"),
                    trailing_stop_pct=params.get("trailing_stop_pct"),
                    trailing_lookback_days=int(params.get("trailing_lookback_days", 20)),
                    push_webhook=bool(params.get("push_webhook", True)),
                    force=False,
                )
                ran_ok = True
                if out["status"] == "outside_trading_hours":
                    last_outcome = "skipped:OUTSIDE_TRADING_HOURS"
                elif out["status"] == "market_closed":
                    last_outcome = "skipped:MARKET_CLOSED"
                else:
                    wh_ok = sum(1 for w in out.get("webhook_results") or [] if w.get("ok"))
                    last_outcome = f"monitored:{out['monitored_count']}:new:{len(out['new_alerts'])}:wh_ok:{wh_ok}"
            except Exception as exc:  # noqa: BLE001
                ran_ok = False
                last_outcome = f"failed:{str(exc)[:120]}"
        elif kind == "weekly_review":
            import weekly_review
            try:
                out = weekly_review.generate_weekly_review(
                    db, space, user,
                    lookback_sessions=int(params.get("lookback_sessions", 5)),
                    benchmark_code=str(params.get("benchmark_code", "000300")),
                    push_webhook=bool(params.get("push_webhook", True)),
                    include_ai_summary=bool(params.get("include_ai_summary", False)),
                )
                ran_ok = True
                wh_ok = sum(1 for w in out.get("webhook_results") or [] if w.get("ok"))
                last_outcome = f"accounts:{out['account_count']}:wh_ok:{wh_ok}"
            except Exception as exc:  # noqa: BLE001
                ran_ok = False
                last_outcome = f"failed:{str(exc)[:120]}"
        elif kind in EXTERNAL_SYNC_KINDS:
            ran_ok, last_outcome = _run_external_sync(kind, params)
            if not ran_ok:
                try:
                    import alert_webhooks
                    alert_webhooks.dispatch_schedule_alert(db, space, kind, last_outcome)
                except Exception:
                    pass
        if kind not in ("alert_evaluate", "news_stream", "news_import", *EXTERNAL_SYNC_KINDS):
            last_outcome = "submitted" if task is not None else "not_submitted"
        submitted_flag = ran_ok if kind in EXTERNAL_SYNC_KINDS else (task is not None)
        extra = {}
        if kind == "news_stream":
            next_run = "now() + make_interval(mins => :interval)"
            extra = dict(interval=max(5, min(60, int(params.get("interval_minutes", 10)))))
        elif kind == "news_import":
            next_run = NEXT_OF_MINUTES
            extra = dict(minutes=utc_minutes(params["times_cst"]))
        else:
            next_run = next_occurrence('utc_minute', 'iso_weekday')
        db.execute(text(f"""
            UPDATE login_summary_schedules
            SET last_run_at=CASE WHEN :submitted THEN now() ELSE last_run_at END,
                last_outcome=:outcome,
                next_run_at={next_run}
            WHERE workspace_id=:space AND owner_id=:user AND kind=:kind AND days=:days
        """), dict(space=space, user=user, kind=kind, days=days, submitted=submitted_flag,
                   outcome=last_outcome, **extra))
    return deferred


def dispatch_due(db):
    _dispatch_rows(db, defer_external=False)


def dispatch_due_nonblocking(db_engine):
    """Claim due schedules in a short DB transaction and run external sync I/O outside any transaction."""
    with db_engine.begin() as db:
        deferred = _dispatch_rows(db, defer_external=True)
    for space, user, kind, days, params in deferred:
        if kind == "daily_signal_push":
            import daily_signals
            try:
                with db_engine.begin() as db:
                    sids = [UUID(x) for x in (params.get("strategy_ids") or [])] or None
                    out = daily_signals.run_pipeline(
                        db, space, user,
                        strategy_ids=sids,
                        top_n=params.get("top_n"),
                        universe_size=int(params.get("universe_size", 300)),
                        run_deployments=bool(params.get("run_deployments", True)),
                        push_webhook=bool(params.get("push_webhook", True)),
                        include_ai_brief=bool(params.get("include_ai_brief", False)),
                    )
                    ran_ok = True
                    wh_ok = sum(1 for d in out["digests"] for w in d.get("webhook_results") or [] if w.get("ok"))
                    outcome = f"digests:{out['count']}:deps:{len(out['deployments_triggered'])}:wh_ok:{wh_ok}"
            except Exception as exc:  # noqa: BLE001
                ran_ok = False
                outcome = f"failed:{str(exc)[:120]}"
        elif kind == "intraday_monitor":
            import intraday_monitor
            try:
                with db_engine.begin() as db:
                    out = intraday_monitor.run_scan(
                        db, space, user,
                        drop_pct=float(params.get("drop_pct", 4.0)),
                        surge_pct=float(params.get("surge_pct", 5.0)),
                        stop_loss_prices=params.get("stop_loss_prices") or {},
                        take_profit_prices=params.get("take_profit_prices") or {},
                        auto_cost_stop_loss_pct=params.get("auto_cost_stop_loss_pct"),
                        trailing_stop_pct=params.get("trailing_stop_pct"),
                        trailing_lookback_days=int(params.get("trailing_lookback_days", 20)),
                        push_webhook=bool(params.get("push_webhook", True)),
                        force=False,
                    )
                    ran_ok = True
                    if out["status"] == "outside_trading_hours":
                        outcome = "skipped:OUTSIDE_TRADING_HOURS"
                    elif out["status"] == "market_closed":
                        outcome = "skipped:MARKET_CLOSED"
                    else:
                        wh_ok = sum(1 for w in out.get("webhook_results") or [] if w.get("ok"))
                        outcome = f"monitored:{out['monitored_count']}:new:{len(out['new_alerts'])}:wh_ok:{wh_ok}"
            except Exception as exc:  # noqa: BLE001
                ran_ok = False
                outcome = f"failed:{str(exc)[:120]}"
        elif kind == "weekly_review":
            import weekly_review
            try:
                with db_engine.begin() as db:
                    out = weekly_review.generate_weekly_review(
                        db, space, user,
                        lookback_sessions=int(params.get("lookback_sessions", 5)),
                        benchmark_code=str(params.get("benchmark_code", "000300")),
                        push_webhook=bool(params.get("push_webhook", True)),
                        include_ai_summary=bool(params.get("include_ai_summary", False)),
                    )
                    ran_ok = True
                    wh_ok = sum(1 for w in out.get("webhook_results") or [] if w.get("ok"))
                    outcome = f"accounts:{out['account_count']}:wh_ok:{wh_ok}"
            except Exception as exc:  # noqa: BLE001
                ran_ok = False
                outcome = f"failed:{str(exc)[:120]}"
        else:
            ran_ok, outcome = _run_external_sync(kind, params)
        with db_engine.begin() as db:
            db.execute(text("""
                UPDATE login_summary_schedules
                SET last_run_at=CASE WHEN :submitted THEN now() ELSE last_run_at END,
                    last_outcome=:outcome
                WHERE workspace_id=:space AND owner_id=:user AND kind=:kind AND days=:days
            """), dict(space=space, user=user, kind=kind, days=days, submitted=ran_ok, outcome=outcome))
            if not ran_ok:
                try:
                    import alert_webhooks
                    alert_webhooks.dispatch_schedule_alert(db, space, kind, outcome)
                except Exception:
                    pass
