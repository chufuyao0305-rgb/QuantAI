"""Intraday scans escalate through tiers across runs; the watchdog reports a stalled monitor once a day."""
from datetime import datetime, timedelta, timezone
import json

from sqlalchemy import text

import alert_webhooks
import intraday_monitor
from test_identity import client, engine, sign_in

CST = timezone(timedelta(hours=8))
SCAN_AT = datetime(2026, 12, 28, 10, 0, tzinfo=CST)  # Monday, inside the morning session


def _owner(space):
    with engine.begin() as db:
        return db.scalar(text("SELECT user_id FROM memberships WHERE workspace_id=:s"), dict(s=space))


def _fetcher(price):
    def fetch(instruments):
        return [dict(instrument_id="CN:SH:600519", name="贵州茅台", price=price, prev_close=1531.49,
                     change_pct=round((price / 1531.49 - 1) * 100, 2), high=1531.49, low=price, amount_wan=1000.0,
                     limit_up=1684.64, limit_down=1378.34, quote_at=SCAN_AT.isoformat())]
    return fetch


def test_run_scan_pushes_each_tier_once(client):
    space, _ = sign_in(client)
    user = _owner(space)

    def scan(price):
        with engine.begin() as db:
            out = intraday_monitor.run_scan(
                db, space, user, stop_loss_prices={"600519.SH": 1.0}, push_webhook=False,
                force=True, now_cn=SCAN_AT, quote_fetcher=_fetcher(price),
            )
        assert out["status"] == "ok"
        return [a["event_kind"] for a in out["new_alerts"]]

    assert scan(1465.0) == ["drop"]          # -4.34%
    assert scan(1460.0) == []                # same tier again
    assert scan(1420.0) == ["drop_deep"]     # -7.28%
    assert scan(1465.0) == []                # rebound below the deep tier stays quiet
    assert scan(1378.34) == ["limit_down"]
    assert scan(1420.0) == []
    with engine.begin() as db:
        kinds = db.scalars(text("SELECT event_kind FROM intraday_alert_logs WHERE workspace_id=:s ORDER BY created_at"),
                           dict(s=space)).all()
    assert kinds == ["drop", "drop_deep", "limit_down"]


def test_watchdog_reports_stalled_monitor_once_per_day(client, monkeypatch):
    space, _ = sign_in(client)
    saved = client.put("/api/v1/task-schedules/by-kind/intraday_monitor", json=dict(
        enabled=True, params=dict(interval_minutes=15, drop_pct=4.0, surge_pct=5.0, push_webhook=True)))
    assert saved.status_code == 200, saved.text
    monkeypatch.setattr(alert_webhooks, "validate_webhook_url", lambda u, allow_local=None: u)
    created = client.post("/api/v1/alert-webhooks", json=dict(
        name="Watchdog sink", channel="generic", url="https://hooks.example.com/watchdog", enabled=True))
    assert created.status_code == 201, created.text

    sent = []

    class _Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(req, timeout=5.0):
        sent.append(json.loads(req.data.decode("utf-8")))
        return _Resp()

    now = SCAN_AT.astimezone(timezone.utc)

    def set_next_run(delta):
        with engine.begin() as db:
            updated = db.execute(text("""UPDATE login_summary_schedules SET next_run_at=:t
                                         WHERE workspace_id=:s AND kind='intraday_monitor' AND enabled"""),
                                 dict(t=now + delta, s=space))
        assert updated.rowcount == 1

    def tick(at=now):
        return [f for f in intraday_monitor.watchdog_tick(engine, now_utc=at, opener=opener)
                if f["workspace_id"] == space]

    set_next_run(timedelta(minutes=-3))
    assert tick() == []                                    # within the grace period
    set_next_run(timedelta(minutes=-20))
    assert tick(now.replace(hour=4, minute=0)) == []       # 12:00 CST lunch break: not checked
    fired = tick()
    assert len(fired) == 1 and fired[0]["overdue_minutes"] == 20
    ours = [p for p in sent if p.get("event") == "quantai.intraday.monitor_stalled"]
    assert len(ours) == 1 and ours[0]["overdue_minutes"] == 20
    assert tick() == []                                    # once per trading day
    with engine.begin() as db:
        row = db.execute(text("""SELECT instrument_id, threshold, webhook_results FROM intraday_alert_logs
                                 WHERE workspace_id=:s AND event_kind='monitor_stalled'"""), dict(s=space)).one()
    assert row.instrument_id == "SYSTEM" and row.threshold == 20
    assert any(r["ok"] for r in row.webhook_results)

    wecom = alert_webhooks.format_monitor_stalled_payload("wecom", fired[0])["markdown"]["content"]
    assert "盯盘停摆告警" in wecom and "已逾期 20 分钟" in wecom and "应于 12-28 09:40 执行" in wecom


def test_stalled_message_reads_outcome_and_heartbeat():
    checked = SCAN_AT.astimezone(timezone.utc)
    stall = dict(overdue_minutes=12, next_run_at=checked - timedelta(minutes=12),
                 last_run_at=checked - timedelta(days=1, minutes=30), last_outcome="skipped:OUTSIDE_TRADING_HOURS",
                 coordinator_seen_at=checked - timedelta(seconds=40), checked_at=checked)
    alive = alert_webhooks.format_monitor_stalled_payload("wecom", stall)["markdown"]["content"]
    assert "上次执行：12-27 09:30 · 非交易时段跳过" in alive
    assert "12-28 09:59（仍在运行）" in alive and "没有派发盯盘任务" in alive
    assert "OUTSIDE_TRADING_HOURS" not in alive

    dead = alert_webhooks.format_monitor_stalled_payload(
        "wecom", dict(stall, coordinator_seen_at=checked - timedelta(minutes=15), last_outcome="monitored:12:new:2:wh_ok:1"))
    dead = dead["markdown"]["content"]
    assert "12-28 09:45（已停止心跳）" in dead and "请重启 worker 容器" in dead
    assert "完成扫描，盯盘 12 只，新触发 2 条" in dead

    never = alert_webhooks.format_monitor_stalled_payload("feishu", dict(stall, coordinator_seen_at=None, last_outcome=None))
    assert "最后心跳：无记录" in never["content"]["text"] and "无结果" in never["content"]["text"]
    assert alert_webhooks.intraday_outcome_text("failed:QUOTE_TIMEOUT") == "执行失败（QUOTE_TIMEOUT）"
