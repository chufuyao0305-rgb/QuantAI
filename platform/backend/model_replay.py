"""Recorded provider results: an identical request can be replayed at zero cost instead of re-calling the model.

Recordings are immutable and keyed by the canonical request. Results produced through a loopback
test double are stored apart from real provider results and are never replayed against each other.
"""
from sqlalchemy import text

import model_catalog
from strategy_versions import digest, encoded

KINDS = ('analysis', 'joint_evaluate', 'multi_agent')


def transport():
    return 'loopback_test_double' if model_catalog.endpoint_overridden() else 'provider'


def request_key(kind, request):
    if kind not in KINDS:
        raise ValueError('REPLAY_KIND_INVALID')
    return digest(dict(kind=kind, request=request))


def record(db, space, kind, key, result, *, model, source_task=None, user=None, provider='deepseek'):
    """First recording wins; a later identical live call does not overwrite it."""
    db.execute(text("""INSERT INTO model_call_recordings
        (workspace_id, kind, request_sha256, transport, provider, model, result, result_sha256, source_task_id, recorded_by)
        VALUES (:space, :kind, :key, :transport, :provider, :model, CAST(:result AS jsonb), :hash,
                CAST(:task AS uuid), CAST(:user AS uuid))
        ON CONFLICT (workspace_id, kind, transport, request_sha256) DO NOTHING"""),
        dict(space=space, kind=kind, key=key, transport=transport(), provider=provider, model=model,
             result=encoded(result), hash=digest(result),
             task=str(source_task) if source_task else None, user=str(user) if user else None))


def _public(row):
    if digest(row.result) != row.result_sha256:
        raise ValueError('REPLAY_INTEGRITY_FAILED')
    return dict(id=str(row.id), result=row.result, provider=row.provider, model=row.model,
                recorded_at=row.created_at.isoformat(),
                source_task_id=str(row.source_task_id) if row.source_task_id else None)


def find(db, space, kind, key):
    row = db.execute(text("""SELECT * FROM model_call_recordings
        WHERE workspace_id=:space AND kind=:kind AND transport=:transport AND request_sha256=:key"""),
        dict(space=space, kind=kind, transport=transport(), key=key)).first()
    return _public(row) if row else None


def get(db, space, recording_id):
    row = db.execute(text("""SELECT * FROM model_call_recordings
        WHERE workspace_id=:space AND id=:id AND transport=:transport"""),
        dict(space=space, id=recording_id, transport=transport())).first()
    if row is None:
        raise ValueError('REPLAY_RECORDING_MISSING')
    return _public(row)


def provenance(recording):
    return dict(recording_id=recording['id'], recorded_at=recording['recorded_at'],
                source_task_id=recording['source_task_id'], provider=recording['provider'],
                model=recording['model'])
