"""Research archives linking hypothesis, dataset, factors, training, model,
prediction, backtest and review records, with tracing back to original evidence.
"""
from hashlib import sha256
import json
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import text

import datasets
import model_research
import prediction_backtests
import review_rules
import strategy_versions


class ArchiveCreate(BaseModel, extra="forbid", str_strip_whitespace=True):
    hypothesis: str = Field(min_length=1, max_length=500)
    training_task_id: UUID | None = None
    prediction_id: UUID | None = None
    backtest_task_id: UUID | None = None
    strategy_version_id: UUID | None = None


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _as_uuid(value):
    return None if value is None else UUID(str(value))


def _task(db, space, task_id):
    row = db.execute(text("""
        SELECT t.id, t.status, t.operation, r.payload
        FROM tasks t LEFT JOIN task_results r ON r.task_id=t.id
        WHERE t.id=:id AND t.workspace_id=:space
    """), dict(id=task_id, space=space)).first()
    if not row:
        raise ValueError("TASK_MISSING")
    return row


def resolve(db, space, body: ArchiveCreate):
    prediction_id = body.prediction_id
    training_task_id = body.training_task_id
    backtest_task_id = body.backtest_task_id
    strategy_version_id = body.strategy_version_id
    version = None

    if strategy_version_id:
        version = strategy_versions.get(db, space, strategy_version_id)
        config = version.get("config") or {}
        if config.get("kind") != "prediction_topk_dropout":
            raise ValueError("FROZEN_PREDICTION_VERSION_REQUIRED")
        pred = (config.get("provenance") or {}).get("prediction_id")
        if not pred:
            raise ValueError("STRATEGY_PREDICTION_MISSING")
        if prediction_id and str(prediction_id) != str(pred):
            raise ValueError("LINEAGE_MISMATCH")
        prediction_id = UUID(str(pred))

    if backtest_task_id:
        row = db.execute(text("""
            SELECT b.prediction_id, t.status, t.workspace_id
            FROM prediction_backtests b JOIN tasks t ON t.id=b.task_id
            WHERE b.task_id=:id AND t.workspace_id=:space
        """), dict(id=backtest_task_id, space=space)).first()
        if not row:
            raise ValueError("BACKTEST_MISSING")
        if prediction_id and str(prediction_id) != str(row.prediction_id):
            raise ValueError("LINEAGE_MISMATCH")
        prediction_id = row.prediction_id

    if prediction_id:
        config, pred_row = prediction_backtests.evidence(db, space, prediction_id)
        training_task_id = pred_row.training_task_id
        model_id = pred_row.model_id
        dataset_id = UUID(str((pred_row.lineage or {}).get("dataset_version_id")))
        prediction_sha = pred_row.prediction_sha256
        model_sha = pred_row.model_sha256
        lineage = pred_row.lineage or {}
        as_of = str(pred_row.as_of)
    elif training_task_id:
        trained = db.execute(text("""
            SELECT tr.dataset_id, t.status, r.payload
            FROM quant_pit_trainings tr
            JOIN tasks t ON t.id=tr.task_id
            LEFT JOIN task_results r ON r.task_id=tr.task_id
            WHERE tr.task_id=:id AND tr.workspace_id=:space
        """), dict(id=training_task_id, space=space)).first()
        if not trained:
            raise ValueError("TRAINING_MISSING")
        dataset_id = trained.dataset_id
        payload = trained.payload or {}
        model_id = _as_uuid(payload.get("model_id"))
        prediction_id = _as_uuid(payload.get("prediction_id"))
        prediction_sha = None
        model_sha = None
        lineage = payload.get("lineage") or {}
        as_of = payload.get("as_of")
        if prediction_id:
            _, pred_row = prediction_backtests.evidence(db, space, prediction_id)
            prediction_sha = pred_row.prediction_sha256
            model_sha = pred_row.model_sha256
            model_id = pred_row.model_id
            lineage = pred_row.lineage or lineage
            as_of = str(pred_row.as_of)
    else:
        raise ValueError("ARCHIVE_SOURCE_REQUIRED")

    dataset = db.execute(text("""
        SELECT * FROM datasets WHERE id=:id AND workspace_id=:space AND kind='pit_real'
    """), dict(id=dataset_id, space=space)).first()
    if not dataset:
        raise ValueError("DATASET_MISSING")

    if backtest_task_id is None and prediction_id:
        latest = db.execute(text("""
            SELECT t.id, t.status
            FROM prediction_backtests b JOIN tasks t ON t.id=b.task_id
            WHERE b.prediction_id=:pred AND t.workspace_id=:space AND t.status='succeeded'
            ORDER BY t.created_at DESC LIMIT 1
        """), dict(pred=prediction_id, space=space)).first()
        if latest:
            backtest_task_id = latest.id

    training = _task(db, space, training_task_id) if training_task_id else None
    backtest = _task(db, space, backtest_task_id) if backtest_task_id else None
    factor_spec = dataset.factor_spec
    evidence = dict(
        hypothesis=body.hypothesis,
        dataset_id=str(dataset.id),
        dataset_input_hash=dataset.input_hash,
        pit_dataset_id=dataset.config.get("pit_dataset_id"),
        factor_spec=factor_spec,
        factor_version=_digest(factor_spec),
        training_task_id=str(training_task_id) if training_task_id else None,
        training_status=training.status if training else None,
        model_id=str(model_id) if model_id else None,
        model_sha256=model_sha,
        prediction_id=str(prediction_id) if prediction_id else None,
        prediction_sha256=prediction_sha,
        prediction_as_of=as_of,
        backtest_task_id=str(backtest_task_id) if backtest_task_id else None,
        backtest_status=backtest.status if backtest else None,
        strategy_version_id=str(strategy_version_id) if strategy_version_id else None,
        strategy_version_sha256=version["sha256"] if version else None,
        lineage=lineage,
        rule_version=review_rules.RULE_VERSION,
    )
    return dict(
        dataset=dataset,
        training=training,
        backtest=backtest,
        version=version,
        prediction_id=prediction_id,
        model_id=model_id,
        factor_spec=factor_spec,
        evidence=evidence,
    )


def serialize(row):
    return dict(
        id=str(row.id),
        hypothesis=row.hypothesis,
        dataset_id=str(row.dataset_id),
        training_task_id=str(row.training_task_id) if row.training_task_id else None,
        model_id=str(row.model_id) if row.model_id else None,
        prediction_id=str(row.prediction_id) if row.prediction_id else None,
        backtest_task_id=str(row.backtest_task_id) if row.backtest_task_id else None,
        strategy_version_id=str(row.strategy_version_id) if row.strategy_version_id else None,
        factor_spec=row.factor_spec,
        evidence=row.evidence,
        created_at=row.created_at.isoformat(),
    )


def create(db, space, user, body: ArchiveCreate):
    resolved = resolve(db, space, body)
    evidence = resolved["evidence"]
    row = db.execute(text("""
        INSERT INTO quant_research_archives(
            workspace_id, created_by, hypothesis, dataset_id, training_task_id, model_id,
            prediction_id, backtest_task_id, strategy_version_id, factor_spec, evidence)
        VALUES (:space, :user, :hypothesis, :dataset, :training, :model, :prediction,
                :backtest, :version, CAST(:factor AS jsonb), CAST(:evidence AS jsonb))
        RETURNING *
    """), dict(
        space=space, user=user, hypothesis=body.hypothesis, dataset=resolved["dataset"].id,
        training=resolved["training"].id if resolved["training"] else None,
        model=resolved["model_id"], prediction=resolved["prediction_id"],
        backtest=resolved["backtest"].id if resolved["backtest"] else None,
        version=body.strategy_version_id, factor=_json(resolved["factor_spec"]),
        evidence=_json(evidence),
    )).one()
    return serialize(row)


def get(db, space, archive_id):
    row = db.execute(text("""
        SELECT * FROM quant_research_archives WHERE id=:id AND workspace_id=:space
    """), dict(id=archive_id, space=space)).first()
    if not row:
        raise ValueError("ARCHIVE_MISSING")
    return row


def list_archives(db, space):
    rows = db.execute(text("""
        SELECT * FROM quant_research_archives
        WHERE workspace_id=:space ORDER BY created_at DESC, id LIMIT 50
    """), dict(space=space)).all()
    return [serialize(row) for row in rows]


def _observed(db, space, archive):
    dataset = archive["dataset"]
    try:
        raw, verification, quality, calendar = datasets.inspect(
            db, space, dataset.config.get("pit_dataset_id"), dataset.config.get("prefer_adjust", "hfq"))
        del raw
    except ValueError as error:
        verification = dict(verified=False, reasons=[str(error)])
        quality = dict(status="blocked", completeness=None)
        calendar = None

    training_payload = archive["training"].payload if archive["training"] else None
    guard = (training_payload or {}).get("overfit_guard") or {}
    backtest_payload = archive["backtest"].payload if archive["backtest"] else None
    evaluation = (backtest_payload or {}).get("evaluation") or {}
    values = evaluation.get("values") or {}
    mismatches = []
    stored = archive["row"].evidence or {}
    current = archive["resolved"]["evidence"]
    for key in ("dataset_input_hash", "model_sha256", "prediction_sha256",
                "strategy_version_sha256", "factor_version"):
        if stored.get(key) and current.get(key) and stored.get(key) != current.get(key):
            mismatches.append(key)
    if stored.get("dataset_id") != current.get("dataset_id"):
        mismatches.append("dataset_id")
    if verification.get("verified") is not True:
        mismatches.append("verification")

    return dict(
        verification=verification,
        quality=quality,
        calendar=calendar,
        overfit_guard=guard,
        backtest=dict(
            task_id=str(archive["backtest"].id) if archive["backtest"] else None,
            status=archive["backtest"].status if archive["backtest"] else None,
            excess_return=(values.get("excess_return") or {}).get("value"),
            information_ratio=(values.get("information_ratio") or {}).get("value"),
        ),
        lineage=dict(matched=not mismatches, mismatches=mismatches),
        paper=dict(live_broker=False, real_capital=False, account_kind="paper"),
    )


def load_live(db, space, archive_id):
    row = get(db, space, archive_id)
    body = ArchiveCreate(
        hypothesis=row.hypothesis,
        training_task_id=row.training_task_id,
        prediction_id=row.prediction_id,
        backtest_task_id=row.backtest_task_id,
        strategy_version_id=row.strategy_version_id,
    )
    try:
        resolved = resolve(db, space, body)
    except ValueError:
        dataset = db.execute(text("""
            SELECT * FROM datasets WHERE id=:id AND workspace_id=:space
        """), dict(id=row.dataset_id, space=space)).first()
        if not dataset:
            raise ValueError("DATASET_MISSING")
        training = _task(db, space, row.training_task_id) if row.training_task_id else None
        backtest = _task(db, space, row.backtest_task_id) if row.backtest_task_id else None
        resolved = dict(dataset=dataset, training=training, backtest=backtest,
                        evidence=dict(row.evidence or {}, verification_failed=True))
    return dict(row=row, dataset=resolved["dataset"], training=resolved["training"],
                backtest=resolved["backtest"], resolved=resolved)


def rate_archive(db, space, archive_id):
    live = load_live(db, space, archive_id)
    observed = _observed(db, space, live)
    if (live["resolved"].get("evidence") or {}).get("verification_failed"):
        observed["verification"] = dict(verified=False, reasons=["LINEAGE_OR_VERIFICATION_FAILED"])
        observed["lineage"] = dict(matched=False, mismatches=["verification"])
    rating = review_rules.rate(observed)
    rating["observed"] = dict(
        verification=observed["verification"],
        quality=dict(status=observed["quality"].get("status"),
                     completeness=observed["quality"].get("completeness")),
        overfit_guard=dict(final_test=(observed["overfit_guard"] or {}).get("final_test"),
                           sample=(observed["overfit_guard"] or {}).get("sample")),
        backtest=observed["backtest"],
    )
    return rating, live


def trace(db, space, archive_id):
    live = load_live(db, space, archive_id)
    row = live["row"]
    rating, _ = rate_archive(db, space, archive_id)
    reviews = db.execute(text("""
        SELECT id, status, version, rule_version, reason, updated_at
        FROM quant_strategy_reviews
        WHERE archive_id=:id AND workspace_id=:space
        ORDER BY updated_at DESC
    """), dict(id=archive_id, space=space)).all()
    model_review = model_research.history(db, row.model_id) if row.model_id else None
    dataset = live["dataset"]
    steps = [
        dict(step="hypothesis", value=row.hypothesis),
        dict(step="dataset", id=str(dataset.id), input_hash=dataset.input_hash,
             pit_dataset_id=dataset.config.get("pit_dataset_id"),
             price_source=dataset.config.get("price_source")),
        dict(step="factors", factor_spec=row.factor_spec,
             factor_version=(row.evidence or {}).get("factor_version")),
        dict(step="training", task_id=str(row.training_task_id) if row.training_task_id else None,
             status=live["training"].status if live["training"] else None),
        dict(step="model", id=str(row.model_id) if row.model_id else None,
             artifact_sha256=(row.evidence or {}).get("model_sha256")),
        dict(step="prediction", id=str(row.prediction_id) if row.prediction_id else None,
             artifact_sha256=(row.evidence or {}).get("prediction_sha256")),
        dict(step="backtest", task_id=str(row.backtest_task_id) if row.backtest_task_id else None,
             status=live["backtest"].status if live["backtest"] else None),
        dict(step="model_review", review=model_review),
        dict(step="strategy_review", items=[
            dict(id=str(item.id), status=item.status, version=item.version,
                 rule_version=item.rule_version, reason=item.reason,
                 updated_at=item.updated_at.isoformat())
            for item in reviews
        ]),
    ]
    return dict(archive=serialize(row), steps=steps, rating=rating,
                conclusion_trace="strategy_review -> backtest -> prediction -> model -> training -> factors -> dataset -> hypothesis")
