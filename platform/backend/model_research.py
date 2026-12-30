from collections import defaultdict
from statistics import mean, pstdev

from pydantic import BaseModel, Field
from sqlalchemy import text

from factor_eval import _spearman


NEXT = {
    'trained': ['review', 'retired'],
    'review': ['candidate', 'paused', 'retired'],
    'candidate': ['paper', 'paused', 'retired'],
    'paper': ['paused', 'retired'],
    'paused': ['review', 'retired'],
    'retired': [],
}


class Review(BaseModel, extra='forbid', str_strip_whitespace=True):
    version: int = Field(ge=0, strict=True)
    stage: str
    reason: str = Field(min_length=1, max_length=300)


def history(db, model):
    rows = db.execute(text('''SELECT version, stage, reason, reviewer, created_at
        FROM model_reviews WHERE model_id=:id ORDER BY version DESC'''), dict(id=model))
    events = [dict(version=r.version, stage=r.stage, reason=r.reason,
                   reviewer=str(r.reviewer), created_at=r.created_at.isoformat()) for r in rows]
    stage = events[0]['stage'] if events else 'trained'
    return dict(stage=stage, version=events[0]['version'] if events else 0, events=events, allowed=NEXT[stage])


def review(db, space, user, model, body):
    if not db.scalar(text('SELECT id FROM models WHERE id=:id AND workspace_id=:space AND id IN (SELECT id FROM quant_pit_models) FOR UPDATE'),
                     dict(id=model, space=space)):
        raise ValueError('MODEL_MISSING')
    state = history(db, model)
    if body.version != state['version']:
        raise ValueError('STALE_MODEL_REVIEW')
    if body.stage not in state['allowed']:
        raise ValueError('INVALID_MODEL_TRANSITION')
    db.execute(text('''INSERT INTO model_reviews(model_id,version,stage,reason,reviewer)
        VALUES (:id,:version,:stage,:reason,:user)'''),
        dict(id=model, version=body.version+1, stage=body.stage, reason=body.reason, user=user))
    if body.stage in ('paused','retired'):
        db.execute(text("UPDATE model_monitors SET enabled=false,claim=NULL,status='off' WHERE model_id=:id"),
                   dict(id=model))
    return history(db, model)


def drift(evaluation):
    # Compare the two chronological halves of the same model's frozen OOS scores.
    daily = defaultdict(list)
    for row in evaluation or []:
        if row.get('score') is not None and row.get('realized_return') is not None:
            daily[row['datetime']].append((row['score'], row['realized_return']))
    days = sorted(daily)
    half = len(days)//2
    if half < 5:
        return dict(status='insufficient', days=len(days))

    def stats(period):
        scores = [score for day in period for score, _ in daily[day]]
        correlations = [_spearman(*zip(*daily[day])) for day in period]
        valid = [r for r in correlations if r is not None]
        return dict(start=period[0], end=period[-1], days=len(valid),
                    rank_ic=round(mean(valid), 6) if valid else None,
                    score_mean=mean(scores), score_std=pstdev(scores))

    early, late = stats(days[:half]), stats(days[half:])
    sigma = early['score_std']
    shift = (late['score_mean'] - early['score_mean']) / sigma if sigma > 1e-12 else None
    status = 'insufficient'
    if min(early['days'], late['days']) >= 5:
        status = 'review' if (early['rank_ic'] > 0 >= late['rank_ic'] or
                              (shift is not None and abs(shift) >= 1)) else 'observed'
    return dict(status=status, days=len(days), early=early, late=late,
                standardized_shift=round(shift, 4) if shift is not None else None)


def diagnose(db, space, user, task, mode):
    row = db.execute(text('''SELECT t.status, r.payload FROM tasks t
        LEFT JOIN task_results r ON r.task_id=t.id
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.id=:task AND t.operation='train' AND t.id IN (SELECT task_id FROM quant_pit_trainings)
    '''), dict(space=space, user=user, task=task)).first()
    if not row or row.status != 'succeeded' or not row.payload:
        raise ValueError('TRAINING_NOT_READY')
    result = row.payload
    windows = result.get('windows') or []
    metrics = [w.get('oos_metrics') or {} for w in windows]
    observed = dict(synthetic=result.get('synthetic'), combined=result.get('combined_oos'),
                    windows=metrics, drift=[drift(w.get('artifacts', {}).get('evaluation')) for w in windows])
    values = [m['rank_ic_mean'] for m in metrics if m.get('rank_ic_mean') is not None]
    flags = []
    if observed['synthetic'] is not False:
        raise ValueError('REAL_PIT_SOURCE_REQUIRED')
    if len(values) < 2 or len(values) < len(metrics):
        flags.append('limited')
    if values and min(values) <= 0 < max(values):
        flags.append('unstable')
    if values and max(values) <= 0:
        flags.append('nonpositive')
    if any(d['status'] == 'review' for d in observed['drift']):
        flags.append('drift')
    note = None
    cost = None
    if mode == 'live':
        from strategy_ai_draft import _call_deepseek_json
        answer, _, cost = _call_deepseek_json(
            '进行滚动研究诊断，基于已有样本外指标说明风险和下一步独立验证方案。禁止虚构数值、承诺收益或根据测试集调参。输出 JSON 字段 diagnosis_note。',
            dict(observed_metrics=observed, flags=flags), db=db, space=space, user=user,
            source='training_diagnosis')
        if not isinstance(answer, dict) or not isinstance(answer.get('diagnosis_note'), str):
            raise ValueError('INVALID_DIAGNOSIS')
        note = answer['diagnosis_note'][:1500]
    return dict(task_id=str(task), observed=observed, flags=flags, note=note, cost=cost, mode=mode)
