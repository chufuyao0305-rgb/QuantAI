"""Regression tests for Data Center P0 (health domains), P1 (version tags & drift),
P2 (moneyflow & margin lake), and P3 (pluggable commercial/public providers).
"""
from datetime import date
import pytest

import data_providers
import pit_lake
import pit_lake_engine
import pit_lake_versions
import pit_moneyflow_lake


def test_p1_version_tag_freeze_verify_drift_and_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(pit_lake, "lake_root", lambda: tmp_path)
    (tmp_path / "bars").mkdir(parents=True, exist_ok=True)
    pit_lake.merge_bars(
        "000001.SZ",
        [dict(date="2025-01-02", open=10.0, high=10.5, low=9.8, close=10.2, volume=1000, amount=10200)],
        date(2025, 1, 2),
        date(2025, 1, 2),
    )

    tag = pit_lake_versions.create_version_tag("ws-1", "baseline-2025Q1", note="unit test", created_by="u1")
    assert tag["name"] == "baseline-2025Q1"
    assert len(tag["lake_digest"]) == 64

    # 100% exact match before any change
    v1 = pit_lake_versions.verify_version_tag("ws-1", tag["tag_id"])
    assert v1["exact_match"] is True
    assert v1["added_count"] == 0 and v1["modified_count"] == 0 and v1["removed_count"] == 0

    # Workspace isolation
    with pytest.raises(KeyError):
        pit_lake_versions.verify_version_tag("ws-other", tag["tag_id"])

    # Write a new moneyflow partition -> drift must be detected
    pit_moneyflow_lake._write_parquet(
        pit_moneyflow_lake._mf_path(date(2025, 1, 2)),
        pit_moneyflow_lake.MONEYFLOW_COLUMNS,
        [dict(
            instrument_id="CN:SZ:000001", trade_date="2025-01-02", name="平安银行",
            close=10.2, change_pct=1.0, turnover_pct=0.8, volume_ratio=1.1,
            amplitude_pct=2.0, main_net_wan=500.0, chg_5d_pct=2.0, chg_20d_pct=5.0,
            source="tencent_market_snapshot",
        )],
    )
    v2 = pit_lake_versions.verify_version_tag("ws-1", tag["tag_id"])
    assert v2["exact_match"] is False
    assert v2["added_count"] == 1
    assert "moneyflow" in v2["changed_domains"]

    # Delete tag
    assert pit_lake_versions.delete_version_tag("ws-1", tag["tag_id"]) is True
    assert pit_lake_versions.list_version_tags("ws-1") == []


def test_p2_moneyflow_and_margin_lake_pit_hygiene(tmp_path, monkeypatch):
    monkeypatch.setattr(pit_lake, "lake_root", lambda: tmp_path)
    pit_moneyflow_lake._write_parquet(
        pit_moneyflow_lake._mf_path(date(2025, 1, 2)),
        pit_moneyflow_lake.MONEYFLOW_COLUMNS,
        [dict(
            instrument_id="CN:SH:600519", trade_date="2025-01-02", name="贵州茅台",
            close=1500.0, change_pct=0.5, turnover_pct=0.3, volume_ratio=0.9,
            amplitude_pct=1.2, main_net_wan=1200.0, chg_5d_pct=1.1, chg_20d_pct=3.0,
            source="tencent_market_snapshot",
        )],
    )
    pit_moneyflow_lake._write_parquet(
        pit_moneyflow_lake._mf_path(date(2025, 1, 3)),
        pit_moneyflow_lake.MONEYFLOW_COLUMNS,
        [dict(
            instrument_id="CN:SH:600519", trade_date="2025-01-03", name="贵州茅台",
            close=1520.0, change_pct=1.3, turnover_pct=0.4, volume_ratio=1.2,
            amplitude_pct=1.5, main_net_wan=2500.0, chg_5d_pct=2.0, chg_20d_pct=4.0,
            source="tencent_market_snapshot",
        )],
    )
    pit_moneyflow_lake._write_parquet(
        pit_moneyflow_lake._margin_path(date(2025, 1, 3)),
        pit_moneyflow_lake.MARGIN_COLUMNS,
        [dict(
            instrument_id="CN:SH:600519", trade_date="2025-01-03", name="贵州茅台",
            rz_balance=2e10, rz_buy=5e8, rz_repay=4e8, rz_net_buy=1e8,
            rq_balance=1e8, rzrq_balance=2.01e10, source="eastmoney_margin",
        )],
    )

    st = pit_moneyflow_lake.status()
    assert st["available"] is True
    assert st["moneyflow_days"] == 2 and st["moneyflow_latest_date"] == "2025-01-03"
    assert st["margin_days"] == 1 and st["margin_latest_date"] == "2025-01-03"

    # Strict PIT as_of lookup: querying 2025-01-02 must NOT see 2025-01-03's 2500.0
    as_of_02 = pit_moneyflow_lake.read_latest_moneyflow("2025-01-02")
    assert as_of_02["CN:SH:600519"]["main_net_wan"] == 1200.0

    # P0 health report includes moneyflow & benchmarks fields
    health = pit_lake_engine.lake_health_report()
    assert health["moneyflow"]["moneyflow_days"] == 2
    assert isinstance(health["benchmarks"], list) and len(health["benchmarks"]) >= 4


def test_p3_pluggable_data_providers_registry_and_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(pit_lake, "lake_root", lambda: tmp_path)
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)

    info = data_providers.list_providers()
    assert info["active_provider"] == "public_lake"
    by_id = {p["provider_id"]: p for p in info["items"]}
    assert by_id["public_lake"]["configured"] is True and by_id["public_lake"]["active"] is True
    assert by_id["tushare_pro"]["configured"] is False

    # Switching to unconfigured commercial provider must be rejected
    with pytest.raises(RuntimeError, match="PROVIDER_NOT_CONFIGURED"):
        data_providers.set_active_provider("tushare_pro")

    # Once commercial token is configured, switching succeeds and persists
    monkeypatch.setenv("TUSHARE_TOKEN", "a" * 32)
    switched = data_providers.set_active_provider("tushare_pro", updated_by="admin")
    assert switched["active_provider"] == "tushare_pro"
    assert data_providers.get_active_provider().provider_id == "tushare_pro"

    # Switching back to public_lake works
    back = data_providers.set_active_provider("public_lake", updated_by="admin")
    assert back["active_provider"] == "public_lake"
