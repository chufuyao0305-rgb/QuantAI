"""Strategy review state machine: draft, pending, passed, rejected, archived."""
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import text

import research_archive
import review_rules

NEXT = {
    "draft": ["pending", "archived"],
    "pending": ["passed", "rejected", "archived"],
    "passed": ["archived"],
    "rejected": ["draft", "archived"],
    "archived": [],
}


class ReviewCreate(BaseModel, extra="forbid", str_strip_whitespace=True):
    archive_id: UUID
    reason: str = Field(min_length=1, max_length=300)


class ReviewTransition(BaseModel, extra="forbid", str_strip_whitespace=True):
    version: int = Field(ge=1, strict=True)
    status: str
    reason: str = Field(min_length=1, max_length=300)


def serialize(row, events=None):
    payload = dict(
        id=str(row.id),
        archive_id=str(row.archive_id),
        status=row.status,
        rule_version=row.rule_version,
        rating=row.rating,
        version=row.version,
        reason=row.reason,
        allowed=NEXT[row.status],
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )
    if events is not None:
        payload["events"] = events
    return payload


def _events(db, review_id):
    rows = db.execute(text("""
        SELECT version, status, reason, actor, created_at
        FROM quant_strategy_review_events
        WHERE review_id=:id ORDER BY version
    """), dict(id=review_id)).all()
    return [dict(version=r.version, status=r.status, reason=r.reason,
                 actor=str(r.actor), created_at=r.created_at.isoformat()) for r in rows]


def get(db, space, review_id, lock=False):
    row = db.execute(text(
        "SELECT * FROM quant_strategy_reviews WHERE id=:id AND workspace_id=:space"
        + (" FOR UPDATE" if lock else "")
    ), dict(id=review_id, space=space)).first()
    if not row:
        raise ValueError("REVIEW_MISSING")
    return row


def list_reviews(db, space):
    rows = db.execute(text("""
        SELECT * FROM quant_strategy_reviews
        WHERE workspace_id=:space ORDER BY updated_at DESC, id LIMIT 50
    """), dict(space=space)).all()
    return [serialize(row) for row in rows]


def create(db, space, user, body: ReviewCreate):
    research_archive.get(db, space, body.archive_id)
    rating, _ = research_archive.rate_archive(db, space, body.archive_id)
    row = db.execute(text("""
        INSERT INTO quant_strategy_reviews(
            workspace_id, created_by, archive_id, status, rule_version, rating, version, reason)
        VALUES (:space, :user, :archive, 'draft', :rule, CAST(:rating AS jsonb), 1, :reason)
        RETURNING *
    """), dict(space=space, user=user, archive=body.archive_id, rule=review_rules.RULE_VERSION,
               rating=research_archive._json(rating), reason=body.reason)).one()
    db.execute(text("""
        INSERT INTO quant_strategy_review_events(review_id, workspace_id, version, status, reason, actor, rating)
        VALUES (:id, :space, 1, 'draft', :reason, :user, CAST(:rating AS jsonb))
    """), dict(id=row.id, space=space, reason=body.reason, user=user,
               rating=research_archive._json(rating)))
    return serialize(row, _events(db, row.id))


def transition(db, space, user, review_id, body: ReviewTransition):
    row = get(db, space, review_id, lock=True)
    if body.version != row.version:
        raise ValueError("STALE_STRATEGY_REVIEW")
    if body.status not in NEXT[row.status]:
        raise ValueError("INVALID_REVIEW_TRANSITION")
    rating, _ = research_archive.rate_archive(db, space, row.archive_id)
    if body.status == "passed" and rating["admission_blocked"]:
        failed = ",".join(rating["blocking_failed"])
        if "DATA_VERIFIED" in rating["blocking_failed"]:
            raise ValueError("DATA_VERIFICATION_FAILED")
        if "SEALED_OOS" in rating["blocking_failed"] or "BACKTEST_EVIDENCE" in rating["blocking_failed"]:
            raise ValueError("OOS_EVIDENCE_INSUFFICIENT")
        raise ValueError("ADMISSION_BLOCKED:" + failed)
    updated = db.execute(text("""
        UPDATE quant_strategy_reviews
        SET status=:status, rating=CAST(:rating AS jsonb), version=version+1,
            reason=:reason, updated_at=now()
        WHERE id=:id
        RETURNING *
    """), dict(status=body.status, rating=research_archive._json(rating),
               reason=body.reason, id=review_id)).one()
    db.execute(text("""
        INSERT INTO quant_strategy_review_events(review_id, workspace_id, version, status, reason, actor, rating)
        VALUES (:id, :space, :version, :status, :reason, :user, CAST(:rating AS jsonb))
    """), dict(id=review_id, space=space, version=updated.version, status=body.status,
               reason=body.reason, user=user, rating=research_archive._json(rating)))
    return serialize(updated, _events(db, review_id))
