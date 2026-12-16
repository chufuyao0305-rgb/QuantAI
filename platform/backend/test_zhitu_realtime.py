"""Offline contract tests for the on-demand Zhitu quote snapshot."""
import pytest

import snapshots
import zhitu_realtime


def payload(**changes):
    base = dict(p=11.85, o=11.88, h=11.95, l=11.85, yc=11.91, v=114.33, cje=1359371443.71, t="2026-12-16 15:34:57")
    base.update(changes)
    return base


def test_normalize_infers_ten_thousand_lot_volume_from_turnover():
    quote = zhitu_realtime.normalize([payload()], "000001.SZ")
    assert quote["volume_shares"] == 114_330_000 and quote["provider_volume_unit"] == "ten_thousand_lots"
    assert quote["change"] == -0.06 and quote["change_pct"] == pytest.approx(-0.5038, abs=1e-4)
    assert quote["as_of"] == "2026-12-16T15:34:57+08:00" and quote["trading"] is True
    assert "provider_snapshot_not_proof_of_freshness" in quote["restrictions"]


def test_normalize_accepts_lot_volume_and_rejects_unexplained_volume():
    lots = zhitu_realtime.normalize(payload(v=1_143_300), "000001.SZ")
    assert lots["volume_shares"] == 114_330_000 and lots["provider_volume_unit"] == "lot_100_shares"
    unknown = zhitu_realtime.normalize(payload(v=1.0), "000001.SZ")
    assert unknown["volume_shares"] is None and unknown["provider_volume_unit"] == "unknown"


def test_normalize_reports_suspended_security_without_price():
    quote = zhitu_realtime.normalize(payload(p=0, o=0, h=0, l=0, v=0, cje=0), "000001.SZ")
    assert quote["trading"] is False and quote["price"] is None and quote["change_pct"] is None


@pytest.mark.parametrize("changes", [dict(p=-1), dict(p=True), dict(yc=0), dict(p=13.0), dict(t="16:00"), dict(v=None)])
def test_normalize_rejects_invalid_payloads(changes):
    with pytest.raises(snapshots.InvalidSample):
        zhitu_realtime.normalize(payload(**changes), "000001.SZ")
