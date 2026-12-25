"""Unit tests for lightweight A-share intraday anomaly monitoring."""
from datetime import datetime, timezone, timedelta

import pytest

import alert_webhooks
import intraday_monitor
import task_schedules

CST = timezone(timedelta(hours=8))


def test_is_a_share_trading_time_boundaries():
    # Friday 2026-12-25
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 9, 29, tzinfo=CST)) is False
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 9, 30, tzinfo=CST)) is True
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 11, 30, tzinfo=CST)) is True
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 11, 31, tzinfo=CST)) is False
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 12, 59, tzinfo=CST)) is False
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 13, 0, tzinfo=CST)) is True
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 15, 0, tzinfo=CST)) is True
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 25, 15, 1, tzinfo=CST)) is False
    # Saturday 2026-12-26
    assert intraday_monitor.is_a_share_trading_time(datetime(2026, 12, 26, 10, 0, tzinfo=CST)) is False


def test_parse_tencent_qt_payload():
    sample = (
        'v_sh600519="1~贵州茅台~600519~1492.50~1500.00~1498.00~12000~6000~6000~'
        + "~".join(["0"] * 23)
        + '~-0.50~1505.00~1485.00~1492.50/12000/179100000~12000~17910~0.09";\n'
        'v_sz300502="51~新易盛~300502~128.00~120.00~121.00~50000~30000~20000~'
        + "~".join(["0"] * 23)
        + '~6.67~130.00~120.50~128.00/50000/640000000~50000~64000~1.20";\n'
    )
    quotes = {q["instrument_id"]: q for q in intraday_monitor.parse_tencent_qt_payload(sample)}
    assert "CN:SH:600519" in quotes
    assert quotes["CN:SH:600519"]["price"] == pytest.approx(1492.50)
    assert quotes["CN:SH:600519"]["change_pct"] == pytest.approx(-0.50)
    assert quotes["CN:SZ:300502"]["name"] == "新易盛"
    assert quotes["CN:SZ:300502"]["change_pct"] == pytest.approx(6.67)


def test_detect_anomalies_drop_surge_and_stop_loss():
    quotes = [
        {"instrument_id": "CN:SH:600519", "name": "贵州茅台", "price": 1400.0, "prev_close": 1500.0, "change_pct": -6.67, "amount_wan": 50000.0},
        {"instrument_id": "CN:SZ:300502", "name": "新易盛", "price": 127.2, "prev_close": 120.0, "change_pct": 6.0, "amount_wan": 80000.0},
        {"instrument_id": "CN:SZ:000001", "name": "平安银行", "price": 11.2, "prev_close": 11.1, "change_pct": 0.9, "amount_wan": 10000.0},
    ]
    ind_map = {"CN:SH:600519": "食品饮料", "CN:SZ:300502": "通信"}
    out = intraday_monitor.detect_anomalies(
        quotes,
        drop_pct=4.0,
        surge_pct=5.0,
        stop_loss_prices={"600519.SH": 1420.0},
        industry_lookup=lambda inst, _d: ind_map.get(inst),
    )
    kinds = {(a["instrument_id"], a["event_kind"]) for a in out}
    assert ("CN:SH:600519", "stop_loss") in kinds
    assert ("CN:SH:600519", "drop") in kinds
    assert ("CN:SZ:300502", "surge") in kinds
    assert all(a["instrument_id"] != "CN:SZ:000001" for a in out)


def test_format_intraday_wecom_payload():
    alerts = [
        {
            "instrument_id": "CN:SH:600519",
            "name": "贵州茅台",
            "industry": "食品饮料",
            "event_kind": "stop_loss",
            "price": 1400.0,
            "change_pct": -6.67,
            "threshold": 1420.0,
            "amount_wan": 50000.0,
        },
        {
            "instrument_id": "CN:SZ:300502",
            "name": "新易盛",
            "industry": "通信",
            "event_kind": "surge",
            "price": 127.2,
            "change_pct": 6.0,
            "threshold": 5.0,
            "amount_wan": 80000.0,
        },
    ]
    payload = alert_webhooks.format_intraday_payload("wecom", alerts, scanned_at="2026-12-25 10:15")
    assert payload["msgtype"] == "markdown"
    md = payload["markdown"]["content"]
    assert "QuantAI 盘中异动监控" in md
    assert "[触及止损]" in md and "600519 贵州茅台" in md and "止损 ¥1420.00" in md
    assert "[强势拉升]" in md and "300502 新易盛" in md and "+6.00%" in md


def test_validate_intraday_monitor_schedule_params():
    cleaned, days = task_schedules.validate_params(
        "intraday_monitor",
        {"interval_minutes": 10, "drop_pct": 3.5, "surge_pct": 5.0, "push_webhook": True, "stop_loss_prices": {"600519.sh": 1450}},
        enabled=True,
    )
    assert days == 0
    assert cleaned["interval_minutes"] == 10
    assert cleaned["stop_loss_prices"] == {"600519.SH": 1450.0}
    with pytest.raises(ValueError, match="SCHEDULE_PARAMS_INVALID"):
        task_schedules.validate_params("intraday_monitor", {"interval_minutes": 2}, enabled=True)
