"""Unit tests for account-level drawdown and daily loss alert rules & WeCom formatting."""
from decimal import Decimal
import pytest

import alert_webhooks
import news_alerts


def test_rule_config_validates_account_drawdown_and_daily_loss():
    dd = news_alerts.RuleConfig(kind="account_drawdown", instrument=None, comparator="gte", threshold=Decimal("0.05"))
    assert dd.kind == "account_drawdown" and dd.instrument is None

    dl = news_alerts.RuleConfig(kind="daily_loss", instrument=None, comparator="gte", threshold=Decimal("0.03"))
    assert dl.kind == "daily_loss" and dl.instrument is None

    # Account-level rules must NOT accept an instrument
    with pytest.raises(ValueError):
        news_alerts.RuleConfig(kind="account_drawdown", instrument="CN:SH:600519", comparator="gte", threshold=Decimal("0.05"))

    # Ratio thresholds must not exceed 1 (100%)
    with pytest.raises(ValueError):
        news_alerts.RuleConfig(kind="daily_loss", instrument=None, comparator="gte", threshold=Decimal("1.5"))


def test_observe_computes_account_drawdown_and_daily_loss_deterministically():
    base_inputs = dict(
        as_of="2026-12-24T15:00:00+08:00",
        account=dict(
            id="acct-1",
            snapshot_sha256="a" * 64,
            ledger_sha256="b" * 64,
            session=5,
            equity="93500.000000",
            available_cash="20000.000000",
            positions=[],
            bars=[],
        ),
        risk=dict(
            session=5,
            equity="93500.000000",
            peak_equity="100000.000000",
            peak_session=2,
            prev_equity="97000.000000",
            drawdown="0.065000",
            daily_loss="0.036082",
            sessions_observed=6,
        ),
        news=[],
    )

    v_dd_hit = dict(config=dict(kind="account_drawdown", instrument=None, comparator="gte", threshold="0.05"))
    obs_dd = news_alerts.observe(base_inputs, v_dd_hit)
    assert obs_dd["matched"] is True
    assert obs_dd["value"] == "0.065000"
    assert obs_dd["source"]["peak_equity"] == "100000.000000"
    assert obs_dd["source"]["peak_session"] == 2

    v_dd_miss = dict(config=dict(kind="account_drawdown", instrument=None, comparator="gte", threshold="0.10"))
    assert news_alerts.observe(base_inputs, v_dd_miss)["matched"] is False

    v_dl_hit = dict(config=dict(kind="daily_loss", instrument=None, comparator="gte", threshold="0.03"))
    obs_dl = news_alerts.observe(base_inputs, v_dl_hit)
    assert obs_dl["matched"] is True
    assert obs_dl["value"] == "0.036082"
    assert obs_dl["source"]["prev_equity"] == "97000.000000"


def test_wecom_alert_payload_formats_ratio_metrics_in_chinese_percent():
    event = dict(
        rule_name="模拟盘回撤止损线",
        metric="account_drawdown",
        instrument=None,
        value="0.065000",
        threshold="0.05",
        comparator="gte",
        observed_at="2026-12-24T15:00:00+08:00",
        synthetic=False,
    )
    wecom = alert_webhooks.format_payload("wecom", event)
    assert wecom["msgtype"] == "markdown"
    md = wecom["markdown"]["content"]
    assert "模拟盘账户" in md
    assert "账户最大回撤 6.50%" in md
    assert "阈值 ≥ 5.00%" in md
    assert 'color="warning"' in md

    feishu = alert_webhooks.format_payload("feishu", event)
    assert "账户最大回撤 = 6.50%" in feishu["content"]["text"]
