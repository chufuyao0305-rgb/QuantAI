"""Local rehearsal measurements. Never infer production recovery guarantees."""
from datetime import datetime, timezone
import math


def build(manifest, *, restore_started_at, restore_seconds, validation_seconds,
          table_count, row_count, artifact_count, artifact_bytes):
    for value in (restore_seconds, validation_seconds):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid recovery duration")
    for value in (table_count, row_count, artifact_count, artifact_bytes):
        if type(value) is not int or value < 0:
            raise ValueError("Invalid recovery sample size")
    started = datetime.fromisoformat(restore_started_at)
    if started.utcoffset() is None:
        raise ValueError("Explicit recovery timezone required")
    checkpoint = manifest.get("started_at")
    age = None
    if checkpoint is not None:
        at = datetime.fromisoformat(checkpoint)
        if at.utcoffset() is None or at > started:
            raise ValueError("Invalid checkpoint time")
        age = (started - at).total_seconds()
    return dict(schema_version=1, scope="local_synthetic_rehearsal",
                measured_at=datetime.now(timezone.utc).isoformat(),
                checkpoint_started_at=checkpoint, restore_started_at=restore_started_at,
                checkpoint_age_seconds=age, database_restore_seconds=restore_seconds,
                validation_seconds=validation_seconds,
                observed_recovery_seconds=restore_seconds + validation_seconds,
                rpo_target_seconds=24 * 3600, rto_target_seconds=4 * 3600,
                gap="local_synthetic_rehearsal_only: rehearsal RPO/RTO are far under the "
                    "suggested 24h/4h targets but are not production guarantees; no scheduled "
                    "backup automation (RPO 24h unverified), restore measured on a tiny isolated "
                    "sample without production data volume, network or failover (RTO 4h unverified); "
                    "off-machine encrypted backup and production deployment remain outstanding",
                sample=dict(tables=table_count, rows=row_count,
                            artifact_files=artifact_count, artifact_bytes=artifact_bytes),
                checks=dict(database_rows=True, artifact_hashes=True, application_reads=True),
                production_rpo_seconds=None, production_rto_seconds=None)
