"""Point-in-time linkage between an AI research report and real PIT quant predictions.

The link is derived from workspace-scoped `quant_pit_predictions` only, at the exact
report `as_of` date and only where the prediction's `available_at` date is not later
than that date. It never invents a quant signal: when no matching PIT prediction
exists, `available` is False and no stance/divergence is reported.
"""
import json
import math
from datetime import datetime, timezone, timedelta
import re

from sqlalchemy import text

QUANT_RULE = 'cross_section_rank_percentile_v2'
MAX_PREDICTIONS = 10
MAX_SOURCES = 5
SHANGHAI = timezone(timedelta(hours=8))


EXCHANGE_CODES = {
    'SH': 'SH', 'SSE': 'SH', 'XSHG': 'SH', 'CN_SH': 'SH', 'SHANGHAI': 'SH',
    'SZ': 'SZ', 'SZSE': 'SZ', 'XSHE': 'SZ', 'CN_SZ': 'SZ', 'SHENZHEN': 'SZ',
    'BJ': 'BJ', 'BSE': 'BJ', 'XBSE': 'BJ', 'BJSE': 'BJ', 'CN_BJ': 'BJ', 'BEIJING': 'BJ',
}


def canonical_instrument(exchange, local_symbol):
    """Normalize A-share reference symbols (`SH600519`, `600519.SH`, `CN:SH:600519`)."""
    ex = EXCHANGE_CODES.get(str(exchange or '').strip().upper())
    raw = str(local_symbol or '').strip().upper()
    dot = re.fullmatch(r'(\d{6})\.(SH|SZ|BJ)', raw)
    if dot:
        return f'CN:{dot.group(2)}:{dot.group(1)}'
    pref = re.fullmatch(r'(SH|SZ|BJ)(\d{6})', raw)
    if pref:
        return f'CN:{pref.group(1)}:{pref.group(2)}'
    if raw.startswith('CN:'):
        return raw
    if ex:
        code = re.search(r'\d{6}', raw)
        if code:
            return f'CN:{ex}:{code.group(0)}'
    return raw


def structured_stance(answer):
    """Free text, including negations and quoted opinions, is not a signal."""
    if isinstance(answer, str):
        answer = answer.strip().rsplit('\n', 1)[-1]
        try:
            answer = json.loads(answer)
        except (ValueError, RecursionError):
            return None
    if isinstance(answer, dict) and set(answer) == {'stance'} and answer['stance'] in (
            'bullish', 'neutral', 'bearish', 'unknown'):
        return answer['stance']
    return None


def eligible_cross_section(items, day):
    cutoff = datetime.fromisoformat(day).date()
    eligible = {}
    for item in items:
        if not isinstance(item, dict) or str(item.get('date'))[:10] != day:
            continue
        score = item.get('score')
        if type(score) not in (float, int) or not math.isfinite(score):
            continue
        symbol = canonical_instrument(None, item.get('instrument'))
        if not re.fullmatch(r'CN:(SH|SZ|BJ):[0-9]{6}', symbol):
            continue
        try:
            stamp = datetime.fromisoformat(str(item.get('available_at')).replace('Z', '+00:00'))
            if stamp.tzinfo:
                stamp = stamp.astimezone(SHANGHAI)
        except (ValueError, OverflowError):
            continue
        if stamp.date() > cutoff:
            continue
        # Reject ambiguous duplicates instead of counting a security twice.
        eligible[symbol] = None if symbol in eligible else item
    return {k: v for k, v in eligible.items() if v is not None}


def relative_rank(pool, symbol):
    size = len(pool)
    if size < 2:
        return None, None
    target = pool[symbol]['score']
    better = sum(item['score'] > target for item in pool.values())
    tied = sum(item['score'] == target for item in pool.values())
    rank = better + (tied + 1) / 2
    return rank, round(100 * (size - rank) / (size - 1), 6)


def _lineage_source(row, day, score):
    lineage = row.lineage if isinstance(row.lineage, dict) else {}
    return dict(
        prediction_id=str(row.id),
        model_id=str(row.model_id),
        training_task_id=str(row.training_task_id),
        artifact_sha256=row.artifact_sha256,
        model_type=lineage.get('model_type'),
        dataset_version_id=lineage.get('dataset_version_id'),
        dataset_name=lineage.get('dataset_name'),
        snapshot_version=lineage.get('snapshot_version'),
        feature_version=lineage.get('feature_version'),
        date=day,
        available_at=score.get('available_at'),
    )


def build(db, space, instrument_id, as_of, answer_text=None):
    day = str(as_of)[:10]
    result = dict(
        available=False,
        rule=QUANT_RULE,
        as_of=day,
        instrument=None,
        quant_stance=None,
        ai_stance=None,
        ai_stance_basis=None,
        divergence=None,
        primary=None,
        sources=[],
        restrictions=['POINT_IN_TIME_BOUNDED', 'NOT_INVESTMENT_ADVICE'],
    )
    instance = db.execute(
        text('SELECT exchange, local_symbol FROM instruments WHERE workspace_id=:space AND id=:id'),
        dict(space=space, id=instrument_id),
    ).first()
    if instance is None:
        return result
    symbol = canonical_instrument(instance.exchange, instance.local_symbol)
    result['instrument'] = symbol
    stance = structured_stance(answer_text)
    if stance and stance != "unknown":
        result.update(ai_stance=stance, ai_stance_basis='structured_stance_v1')
    rows = db.execute(
        text("""SELECT p.id, p.model_id, p.created_at, p.as_of, p.artifact_sha256,
                       m.training_task_id, m.lineage
            FROM quant_pit_predictions p
            JOIN quant_pit_models m ON m.id=p.model_id AND m.workspace_id=p.workspace_id
            WHERE p.workspace_id=:space AND p.as_of >= CAST(:day AS date)
            ORDER BY p.created_at DESC, p.id LIMIT :limit"""),
        dict(space=space, day=day, limit=MAX_PREDICTIONS),
    ).all()
    if not rows:
        return result
    import trainings
    sources = []
    for row in rows:
        if len(sources) >= MAX_SOURCES:
            break
        try:
            scores = trainings.prediction_scores(db, space, row.id)
        except (ValueError, KeyError, OSError, TypeError):
            continue
        if not isinstance(scores, dict) or scores.get('synthetic') is not False:
            continue
        if str(scores.get('prediction_id')) != str(row.id) or not isinstance(scores.get('items'), list):
            continue
        if not row.artifact_sha256 or not row.model_id or not row.training_task_id:
            continue
        if not isinstance(row.lineage, dict) or not all(row.lineage.get(k) for k in
                ('dataset_version_id', 'snapshot_version', 'feature_version', 'model_type')):
            continue
        pool = eligible_cross_section(scores['items'], day)
        if symbol not in pool:
            continue
        score = pool[symbol]
        rank, percentile = relative_rank(pool, symbol)
        source = _lineage_source(row, day, score)
        source.update(raw_score=round(float(score['score']), 6), quant_rank=rank,
                      universe_size=len(pool), quant_score=percentile, quant_stance=None)
        sources.append(source)
    if not sources:
        return result
    primary = sources[0]
    result.update(available=True, primary=primary, sources=sources, quant_stance=primary['quant_stance'])
    return result
