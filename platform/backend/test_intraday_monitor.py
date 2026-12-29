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
        # ChiNext has a 20% limit, so the 5% main-board surge baseline scales to 10%.
        {"instrument_id": "CN:SZ:300502", "name": "新易盛", "price": 133.2, "prev_close": 120.0, "change_pct": 11.0, "amount_wan": 80000.0},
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
    assert next(a for a in out if a["instrument_id"] == "CN:SZ:300502")["threshold"] == 10.0
    assert all(a["instrument_id"] != "CN:SZ:000001" for a in out)


def _quote(inst, price, prev, *, high=None, limit_up=None, limit_down=None):
    return dict(instrument_id=inst, name=inst[-6:], price=price, prev_close=prev, high=high or price,
                change_pct=round((price / prev - 1) * 100, 2), amount_wan=1000.0,
                limit_up=limit_up, limit_down=limit_down)


def test_parse_tencent_limit_prices():
    parts = ["0"] * 88
    parts[1], parts[2], parts[3], parts[4] = "平安银行", "000001", "12.08", "12.06"
    parts[30], parts[32], parts[33], parts[34], parts[37] = "20261228150000", "0.17", "12.10", "11.97", "105000"
    parts[47], parts[48] = "13.27", "10.85"
    quote = intraday_monitor.parse_tencent_qt_payload('v_sz000001="' + "~".join(parts) + '";')[0]
    assert quote["limit_up"] == pytest.approx(13.27) and quote["limit_down"] == pytest.approx(10.85)
    assert intraday_monitor.board_limit_pct(quote) == 10.0


def test_board_scaled_thresholds_and_limit_events():
    # Prices and limit prices taken from real Tencent quotes on 2026-12-28.
    quotes = [
        _quote("CN:SZ:300750", 194.0, 206.40, limit_up=247.68, limit_down=165.12),
        _quote("CN:SH:688981", 106.0, 115.50, limit_up=138.60, limit_down=92.40),
        _quote("CN:SZ:002168", 2.08, 2.19, limit_up=2.41, limit_down=1.97),
        _quote("CN:BJ:920000", 6.30, 8.99, limit_up=11.68, limit_down=6.30),
        _quote("CN:SH:600010", 2.06, 1.87, limit_up=2.06, limit_down=1.68),
    ]
    hits = {h["instrument_id"]: h for h in intraday_monitor.detect_anomalies(quotes, drop_pct=4.0, surge_pct=5.0)}
    assert "CN:SZ:300750" not in hits  # -6.0% on a 20% board is under the scaled 8%
    assert hits["CN:SH:688981"]["event_kind"] == "drop" and hits["CN:SH:688981"]["threshold"] == -8.0
    assert hits["CN:SH:688981"]["limit_pct"] == 20.0
    assert hits["CN:SZ:002168"]["event_kind"] == "drop" and hits["CN:SZ:002168"]["threshold"] == -4.0
    assert hits["CN:BJ:920000"]["event_kind"] == "limit_down" and hits["CN:BJ:920000"]["threshold"] == 6.30
    assert hits["CN:SH:600010"]["event_kind"] == "limit_up"
    # Without exchange limit prices the board is inferred from the code.
    assert intraday_monitor.board_limit_pct(dict(instrument_id="CN:SH:688001", prev_close=10.0)) == 20.0
    assert intraday_monitor.board_limit_pct(dict(instrument_id="CN:BJ:830799", prev_close=10.0)) == 30.0


def test_move_tiers_escalate_once_per_level():
    deep = intraday_monitor.detect_anomalies([_quote("CN:SH:600519", 1420.0, 1531.49, limit_up=1684.64, limit_down=1378.34)])
    assert [(h["event_kind"], h["threshold"]) for h in deep] == [("drop_deep", -7.0)]
    hit = deep[0]
    first = dict(hit, event_kind="drop")
    surge = dict(hit, event_kind="surge")
    stop = dict(hit, event_kind="stop_loss")
    assert intraday_monitor.escalating_only([hit], {("CN:SH:600519", "drop")}) == [hit]
    assert intraday_monitor.escalating_only([first], {("CN:SH:600519", "drop_deep")}) == []
    assert intraday_monitor.escalating_only([hit], {("CN:SH:600519", "limit_down")}) == []
    assert intraday_monitor.escalating_only([surge], {("CN:SH:600519", "limit_down")}) == [surge]
    assert intraday_monitor.escalating_only([stop], {("CN:SH:600519", "limit_down")}) == [stop]
    assert intraday_monitor.escalating_only([hit], {("CN:SZ:000001", "limit_down")}) == [hit]


def test_trailing_stop_uses_prior_high_and_today_high():
    q = _quote("CN:SZ:000001", 11.30, 11.50, high=11.60)
    hits = intraday_monitor.detect_anomalies([q], trailing_stop_pct=8.0, prior_highs={"CN:SZ:000001": 12.51})
    trail = next(h for h in hits if h["event_kind"] == "trailing_stop")
    assert trail["peak"] == 12.51 and trail["threshold"] == pytest.approx(11.5092)
    assert not any(h["event_kind"] == "trailing_stop" for h in intraday_monitor.detect_anomalies([q], trailing_stop_pct=8.0))
    hits = intraday_monitor.detect_anomalies([_quote("CN:SZ:000001", 11.30, 11.50, high=12.40)],
                                             trailing_stop_pct=8.0, prior_highs={"CN:SZ:000001": 11.0})
    assert next(h for h in hits if h["event_kind"] == "trailing_stop")["peak"] == 12.40
    assert not intraday_monitor.detect_anomalies([_quote("CN:SZ:000001", 11.90, 11.80, high=12.0)],
                                                 trailing_stop_pct=8.0, prior_highs={"CN:SZ:000001": 12.51})
    md = alert_webhooks.format_intraday_payload("wecom", [trail])["markdown"]["content"]
    assert "[移动止损]" in md and "高点 ¥12.51 回撤 8%" in md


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
    cleaned, _ = task_schedules.validate_params(
        "intraday_monitor", {"interval_minutes": 15, "trailing_stop_pct": 8, "trailing_lookback_days": 30}, enabled=True
    )
    assert cleaned["trailing_stop_pct"] == 8.0 and cleaned["trailing_lookback_days"] == 30
    for bad in ({"trailing_stop_pct": 0.5}, {"trailing_stop_pct": 8, "trailing_lookback_days": 2}, {"trailing_stop_pct": True}):
        with pytest.raises(ValueError, match="SCHEDULE_PARAMS_INVALID"):
            task_schedules.validate_params("intraday_monitor", dict(interval_minutes=15, **bad), enabled=True)


def test_paper_cost_basis_requires_live_comparable_prices():
    assert not intraday_monitor.paper_prices_comparable_to_live(
        dict(synthetic=False, price_basis="hfq", hfq_base="first_session_nominal")
    )
    assert not intraday_monitor.paper_prices_comparable_to_live(dict(synthetic=False, price_basis="raw"))
    assert intraday_monitor.paper_prices_comparable_to_live(
        dict(synthetic=False, mode="forward", price_basis="raw")
    )
    assert not intraday_monitor.paper_prices_comparable_to_live(
        dict(synthetic=False, mode="forward", price_basis="hfq", hfq_base=None)
    )
    assert not intraday_monitor.paper_prices_comparable_to_live(dict(synthetic=False, mode="forward", price_basis="qfq"))
    assert not intraday_monitor.paper_prices_comparable_to_live(dict(synthetic=True, mode="forward", price_basis="raw"))


def test_paper_book_covers_live_session_skips_stale_replay():
    snap = dict(dates=["2026-09-01", "2026-09-02", "2026-09-08", "2026-12-28", "2026-12-29"])
    assert intraday_monitor.paper_book_covers_live_session(snap, 4, "2026-12-29")
    assert intraday_monitor.paper_book_covers_live_session(snap, 3, "2026-12-29")
    assert not intraday_monitor.paper_book_covers_live_session(snap, 2, "2026-12-29")
    ended = dict(dates=["2026-09-01", "2026-09-02", "2026-09-08", "2026-12-18"])
    assert not intraday_monitor.paper_book_covers_live_session(ended, 3, "2026-12-29")
    assert not intraday_monitor.paper_book_covers_live_session(ended, 2, "2026-12-29")


def test_cost_basis_from_ledger_does_not_need_other_accounts():
    rows = [
        dict(instrument="CN:SH:600036", quantity_delta=1000, cash_delta="-40900.86"),
        dict(instrument="CN:SH:601318", quantity_delta=700, cash_delta="-40016.977"),
        dict(instrument="CN:SZ:300750", quantity_delta=100, cash_delta="-35633.598"),
    ]
    basis = intraday_monitor.cost_basis_from_ledger(rows)
    assert basis["CN:SH:600036"]["avg_cost"] == pytest.approx(40.9009)
    assert basis["CN:SH:601318"]["avg_cost"] == pytest.approx(57.1671)
    # 8% cost stop on the rebased fill stays below the 2026-12-29 live prices for the banks.
    assert round(basis["CN:SH:600036"]["avg_cost"] * 0.92, 4) < 44.45
    assert round(basis["CN:SH:601318"]["avg_cost"] * 0.92, 4) < 55.12


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _Acct:
    def __init__(self, acct_id, session, snapshot):
        self.id = acct_id
        self.session = session
        self.snapshot = snapshot


class _Ledger:
    def __init__(self, payload):
        self.payload = payload


class _FakeDb:
    def __init__(self, accounts, ledgers):
        self.accounts = accounts
        self.ledgers = ledgers

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "FROM paper_accounts" in sql:
            return _Result(self.accounts)
        return _Result(self.ledgers.get(params["id"], []))


def test_resolve_paper_cost_basis_skips_unrebased_hfq_and_stale_books():
    live_dates = ["2026-12-28", "2026-12-29"]
    stale = _Acct("stale", 0, dict(
        synthetic=False, price_basis="hfq", hfq_base="first_session_nominal",
        dates=["2026-09-01", "2026-09-02"],
    ))
    unrebased = _Acct("old", 1, dict(
        synthetic=False, price_basis="hfq", dates=live_dates,
    ))
    current = _Acct("live", 1, dict(
        synthetic=False, mode="forward", price_basis="raw",
        dates=live_dates,
    ))
    db = _FakeDb(
        [unrebased, stale, current],
        {
            "old": [_Ledger(dict(instrument="CN:SH:600036", quantity_delta=100, cash_delta="-27576.54"))],
            "stale": [_Ledger(dict(instrument="CN:SZ:300750", quantity_delta=100, cash_delta="-35633.60"))],
            "live": [_Ledger(dict(instrument="CN:SH:600036", quantity_delta=1000, cash_delta="-40900.86"))],
        },
    )
    basis = intraday_monitor.resolve_paper_cost_basis(db, "space", "user", trade_date="2026-12-29")
    assert list(basis) == ["CN:SH:600036"]
    assert basis["CN:SH:600036"]["avg_cost"] == pytest.approx(40.9009)
    assert basis["CN:SH:600036"]["quantity"] == 1000
