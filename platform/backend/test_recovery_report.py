import pytest
from recovery_report import build


def report(**overrides):
    args = dict(restore_started_at="2026-12-14T01:00:00+00:00", restore_seconds=2.5,
                validation_seconds=3.5, table_count=5, row_count=20, artifact_count=2,
                artifact_bytes=1024)
    args.update(overrides)
    return build({"started_at": "2026-12-14T00:00:00+00:00"}, **args)


def test_rehearsal_does_not_claim_production_guarantees():
    item = report()
    assert item["observed_recovery_seconds"] == 6
    assert item["checkpoint_age_seconds"] == 3600
    assert item["sample"]["rows"] == 20
    assert item["production_rpo_seconds"] is item["production_rto_seconds"] is None
    assert item["rpo_target_seconds"] == 24 * 3600
    assert item["rto_target_seconds"] == 4 * 3600
    assert item["gap"] and "rehearsal" in item["gap"]


@pytest.mark.parametrize("changes", [dict(restore_seconds=-1), dict(validation_seconds=float("nan")),
    dict(artifact_count=True), dict(row_count=-2), dict(restore_started_at="2026-12-14T01:00:00"),
    dict(restore_started_at="2026-12-13T23:00:00+00:00")])
def test_invalid_measurement_rejected(changes):
    with pytest.raises(ValueError):
        report(**changes)


def test_old_bundle_has_unknown_checkpoint_age():
    item = build({}, restore_started_at="2026-12-14T01:00:00Z", restore_seconds=0,
                 validation_seconds=1, table_count=0, row_count=0, artifact_count=0, artifact_bytes=0)
    assert item["checkpoint_age_seconds"] is None
