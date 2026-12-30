"""Paper-trading admission for reviewed frozen strategy versions.

Admission never connects a live broker or real-capital account. Manual
confirm, pause, revoke and restore actions are recorded.
"""
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import text

import paper
import research_archive
import strategy_review
import strategy_versions

ACTIVE = ("confirmed", "restored")
ACTIONS = {
    "confirm": "confirmed",
    "pause": "paused",
    "revoke": "revoked",
    "restore": "restored",
}
NEXT = {
    None: ["confirm"],
    "confirmed": ["pause", "revoke"],
    "restored": ["pause", "revoke"],
    "paused": ["restore", "revoke"],
    "revoked": ["restore"],
}


class AdmissionCreate(BaseModel, extra="forbid", str_strip_whitespace=True):
    review_id: UUID
    strategy_version_id: UUID
    account_id: UUID
    reason: str = Field(min_length=1, max_length=300)


class AdmissionAction(BaseModel, extra="forbid", str_strip_whitespace=True):
    action: str
    reason: str = Field(min_length=1, max_length=300)


def serialize(row, events=None):
    payload = dict(
        id=str(row.id),
        review_id=str(row.review_id),
        archive_id=str(row.archive_id),
        strategy_version_id=str(row.strategy_version_id),
        account_id=str(row.account_id),
        status=row.status,
        frozen=row.frozen,
        allowed=NEXT[row.status],
        real_capital=False,
        live_broker=False,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )
    if events is not None:
        payload["events"] = events
    return payload


def _events(db, admission_id):
    rows = db.execute(text("""
        SELECT action, reason, actor, created_at
        FROM quant_paper_admission_events
        WHERE admission_id=:id ORDER BY created_at, id
    """), dict(id=admission_id)).all()
    return [dict(action=r.action, reason=r.reason, actor=str(r.actor),
                 created_at=r.created_at.isoformat()) for r in rows]


def _paper_account(db, space, user, account_id):
    account = paper.get(db, space, user, account_id)
    snapshot = account.snapshot or {}
    if snapshot.get("synthetic") is True:
        raise ValueError("PAPER_REAL_PIT_REQUIRED")
    if snapshot.get("live_broker") or snapshot.get("real_capital"):
        raise ValueError("REAL_CAPITAL_FORBIDDEN")
    return account


def _require_passed(db, space, review_id, strategy_version_id):
    review = strategy_review.get(db, space, review_id)
    if review.status != "passed":
        raise ValueError("REVIEW_NOT_PASSED")
    archive = research_archive.get(db, space, review.archive_id)
    rating, live = research_archive.rate_archive(db, space, archive.id)
    if rating["admission_blocked"]:
        if "DATA_VERIFIED" in rating["blocking_failed"]:
            raise ValueError("DATA_VERIFICATION_FAILED")
        if "SEALED_OOS" in rating["blocking_failed"] or "BACKTEST_EVIDENCE" in rating["blocking_failed"]:
            raise ValueError("OOS_EVIDENCE_INSUFFICIENT")
        raise ValueError("ADMISSION_BLOCKED")
    version = strategy_versions.get(db, space, strategy_version_id)
    config = version.get("config") or {}
    if config.get("kind") != "prediction_topk_dropout":
        raise ValueError("FROZEN_PREDICTION_VERSION_REQUIRED")
    prediction_id = (config.get("provenance") or {}).get("prediction_id")
    if not archive.prediction_id or str(archive.prediction_id) != str(prediction_id):
        raise ValueError("FROZEN_VERSION_MISMATCH")
    if archive.strategy_version_id and str(archive.strategy_version_id) != str(strategy_version_id):
        raise ValueError("FROZEN_VERSION_MISMATCH")
    frozen = dict(
        review_id=str(review.id),
        review_version=review.version,
        archive_id=str(archive.id),
        strategy_version_id=str(strategy_version_id),
        strategy_version_sha256=version["sha256"],
        prediction_id=str(prediction_id),
        prediction_sha256=(archive.evidence or {}).get("prediction_sha256"),
        model_sha256=(archive.evidence or {}).get("model_sha256"),
        dataset_input_hash=(archive.evidence or {}).get("dataset_input_hash"),
        rule_version=review.rule_version,
        rating_conclusion=rating["conclusion"],
        paper_only=True,
        real_capital=False,
        live_broker=False,
    )
    return review, archive, version, frozen, live


def list_admissions(db, space, user):
    rows = db.execute(text("""
        SELECT * FROM quant_paper_admissions
        WHERE workspace_id=:space AND owner_id=:user
        ORDER BY updated_at DESC, id LIMIT 50
    """), dict(space=space, user=user)).all()
    return [serialize(row) for row in rows]


def get(db, space, user, admission_id, lock=False):
    row = db.execute(text(
        "SELECT * FROM quant_paper_admissions WHERE id=:id AND workspace_id=:space AND owner_id=:user"
        + (" FOR UPDATE" if lock else "")
    ), dict(id=admission_id, space=space, user=user)).first()
    if not row:
        raise ValueError("ADMISSION_MISSING")
    return row


def confirm(db, space, user, body: AdmissionCreate):
    review, archive, version, frozen, _ = _require_passed(
        db, space, body.review_id, body.strategy_version_id)
    account = _paper_account(db, space, user, body.account_id)
    frozen = dict(frozen, account_id=str(account.id),
                  snapshot_sha256=account.snapshot_sha256,
                  account_mode=(account.snapshot or {}).get("mode"))
    existing = db.execute(text("""
        SELECT * FROM quant_paper_admissions
        WHERE workspace_id=:space AND owner_id=:user
          AND strategy_version_id=:version AND account_id=:account
        ORDER BY updated_at DESC LIMIT 1
    """), dict(space=space, user=user, version=body.strategy_version_id,
               account=body.account_id)).first()
    if existing and existing.status in ACTIVE:
        raise ValueError("ADMISSION_ALREADY_ACTIVE")
    if existing and existing.status in ("paused", "revoked"):
        raise ValueError("ADMISSION_RESTORE_REQUIRED")
    row = db.execute(text("""
        INSERT INTO quant_paper_admissions(
            workspace_id, owner_id, review_id, archive_id, strategy_version_id,
            account_id, status, frozen)
        VALUES (:space, :user, :review, :archive, :version, :account, 'confirmed', CAST(:frozen AS jsonb))
        RETURNING *
    """), dict(space=space, user=user, review=review.id, archive=archive.id,
               version=version["id"], account=account.id,
               frozen=research_archive._json(frozen))).one()
    db.execute(text("""
        INSERT INTO quant_paper_admission_events(admission_id, workspace_id, action, reason, actor)
        VALUES (:id, :space, 'confirm', :reason, :user)
    """), dict(id=row.id, space=space, reason=body.reason, user=user))
    return serialize(row, _events(db, row.id))


def act(db, space, user, admission_id, body: AdmissionAction):
    if body.action not in ("pause", "revoke", "restore"):
        raise ValueError("INVALID_ADMISSION_ACTION")
    row = get(db, space, user, admission_id, lock=True)
    if body.action not in NEXT[row.status]:
        raise ValueError("INVALID_ADMISSION_TRANSITION")
    if body.action == "restore":
        _require_passed(db, space, row.review_id, row.strategy_version_id)
        _paper_account(db, space, user, row.account_id)
    status = ACTIONS[body.action]
    updated = db.execute(text("""
        UPDATE quant_paper_admissions
        SET status=:status, updated_at=now()
        WHERE id=:id RETURNING *
    """), dict(status=status, id=admission_id)).one()
    db.execute(text("""
        INSERT INTO quant_paper_admission_events(admission_id, workspace_id, action, reason, actor)
        VALUES (:id, :space, :action, :reason, :user)
    """), dict(id=admission_id, space=space, action=body.action, reason=body.reason, user=user))
    return serialize(updated, _events(db, admission_id))


def require_active(db, space, user, strategy_version_id, account_id):
    row = db.execute(text("""
        SELECT * FROM quant_paper_admissions
        WHERE workspace_id=:space AND owner_id=:user
          AND strategy_version_id=:version AND account_id=:account
          AND status IN ('confirmed','restored')
        ORDER BY updated_at DESC LIMIT 1
    """), dict(space=space, user=user, version=strategy_version_id, account=account_id)).first()
    if not row:
        raise ValueError("PAPER_ADMISSION_REQUIRED")
    review = strategy_review.get(db, space, row.review_id)
    if review.status != "passed":
        raise ValueError("REVIEW_NOT_PASSED")
    frozen = row.frozen or {}
    version = strategy_versions.get(db, space, strategy_version_id)
    if frozen.get("strategy_version_sha256") != version["sha256"]:
        raise ValueError("FROZEN_VERSION_MISMATCH")
    return serialize(row)
