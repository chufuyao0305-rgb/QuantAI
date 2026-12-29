"""Shared DeepSeek cap per calendar month (Asia/Shanghai), D-049."""
import os
import re
from decimal import Decimal
from uuid import UUID, uuid5

from sqlalchemy import text

import model_catalog

LIMIT = Decimal('20')
MODEL = 'deepseek-flash'
_SPEC = model_catalog.model('deepseek', MODEL)
PRICE_VERSION = _SPEC['price_version']
CONTEXT_TOKENS = _SPEC['context_tokens']
JOINT_INPUT_TOKENS = 32_768
LIVE_MODE = 'deepseek_live'
REPLAY_MODE = 'replay'
BUDGET_TIMEZONE = 'Asia/Shanghai'
SOURCE_PATTERN = re.compile(r'^[a-z0-9_:.-]{1,64}$')
MONTH_START = "date_trunc('month', now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai'"


def require_enabled():
    if os.environ.get('QUANTAI_TRADINGAGENTS_LIVE_ENABLED') != '1' or not os.environ.get('DEEPSEEK_API_KEY'):
        raise ValueError('DEEPSEEK_DISABLED')
    model_catalog.base_url()


def peak_cost(input_tokens, output_tokens):
    return (Decimal(input_tokens) * _SPEC['input_price_per_million']
            + Decimal(output_tokens) * _SPEC['output_price_per_million']) / Decimal(1_000_000)


def maximum_cost(output_limit, input_limit=CONTEXT_TOKENS):
    return peak_cost(input_limit, output_limit)


def spent_this_month(db) -> Decimal:
    """Platform-wide settled + reserved live cost in the current Asia/Shanghai calendar month."""
    spent = db.scalar(text(f"SELECT COALESCE(sum(amount), 0) FROM live_model_calls WHERE created_at >= {MONTH_START}"))
    return Decimal(str(spent or 0))


def check_available(db, output_limit, count=1, input_limit=CONTEXT_TOKENS):
    if type(count) is not int or count < 1:
        raise ValueError('LIVE_MODEL_BUDGET_EXCEEDED')
    amount = maximum_cost(output_limit, input_limit=input_limit) * count
    spent = spent_this_month(db)
    if spent + amount > LIMIT:
        raise ValueError('LIVE_MODEL_BUDGET_EXCEEDED')
    return amount


def reserve(db, task, output_limit, input_limit=CONTEXT_TOKENS, *, space=None, source=None):
    """Charge the conservative maximum until validated provider usage arrives.

    Calls keyed by a task id inherit that task's workspace and operation when not given explicitly.
    """
    if source is not None and not SOURCE_PATTERN.match(source):
        raise ValueError('LIVE_MODEL_INVALID_SOURCE')
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    amount = check_available(db, output_limit, input_limit=input_limit)
    inserted = db.scalar(text("""
        INSERT INTO live_model_calls (task_id, amount, price_version, workspace_id, source)
        VALUES (:task, :amount, :price,
                COALESCE(CAST(:space AS uuid), (SELECT workspace_id FROM tasks WHERE id = CAST(:task AS uuid))),
                COALESCE(CAST(:source AS text),
                         (SELECT 'task:' || operation FROM tasks WHERE id = CAST(:task AS uuid)),
                         'unattributed'))
        ON CONFLICT (task_id) DO NOTHING RETURNING task_id
    """), dict(task=task, amount=amount, price=PRICE_VERSION,
               space=str(space) if space is not None else None, source=source))
    if inserted is None:
        raise ValueError('LIVE_MODEL_CALL_ALREADY_RESERVED')


def settle(db, task, usage, output_limit, input_limit=CONTEXT_TOKENS):
    input_tokens = usage.get('inputTokens')
    output_tokens = usage.get('outputTokens')
    if (type(input_tokens) is not int or not 0 < input_tokens <= input_limit
            or type(output_tokens) is not int or not 0 < output_tokens <= output_limit):
        raise ValueError('LIVE_MODEL_INVALID_USAGE')
    amount = peak_cost(input_tokens, output_tokens)
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    settled = db.scalar(text("""
        UPDATE live_model_calls SET amount=:amount, input_tokens=:input, output_tokens=:output,
               settlement='usage', settled_at=now()
        WHERE task_id=:task AND settlement IS NULL RETURNING task_id
    """), dict(task=task, amount=amount, input=input_tokens, output=output_tokens))
    if settled is None:
        raise ValueError('LIVE_MODEL_RESERVATION_MISSING')
    return str(amount)


def settle_billed(db, task, usage, output_limit, input_limit=CONTEXT_TOKENS):
    """Settle a call the provider already accepted; never release it.

    Unusable usage keeps the reserved peak as the charge so a malformed reply cannot
    bypass the monthly hard cap.
    """
    try:
        return settle(db, task, usage if isinstance(usage, dict) else {}, output_limit, input_limit)
    except ValueError as error:
        if str(error) != 'LIVE_MODEL_INVALID_USAGE':
            raise
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    amount = db.scalar(text("""
        UPDATE live_model_calls SET settlement='peak_hold', settled_at=now()
        WHERE task_id=:task AND settlement IS NULL RETURNING amount
    """), dict(task=task))
    if amount is None:
        raise ValueError('LIVE_MODEL_RESERVATION_MISSING')
    return str(amount)


def release(db, task):
    """Drop an unsettled reservation so a failed call does not keep the peak hold."""
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    db.execute(text("DELETE FROM live_model_calls WHERE task_id=:task AND settlement IS NULL"),
               dict(task=task))


def actual_amount(db, task):
    """Return settled live cost as a Decimal-compatible string, or None if not settled."""
    amount = db.scalar(text("SELECT amount FROM live_model_calls WHERE task_id=:task AND settlement IS NOT NULL"),
                       dict(task=task))
    return str(amount) if amount is not None else None


def attempt_call(call, attempt):
    """Ledger key of one attempt; a retry after a lost lease is a separate, separately billed call."""
    return call if attempt <= 1 else uuid5(UUID(str(call)), f'attempt:{attempt}')


def actual_total(db, calls, attempts):
    """Settled cost across every attempt of `calls`: a discarded late result was still billed."""
    keys = [str(attempt_call(call, n)) for call in calls for n in range(1, max(1, attempts) + 1)]
    total = db.scalar(text("""SELECT COALESCE(sum(amount), 0) FROM live_model_calls
        WHERE task_id = ANY(CAST(:keys AS uuid[])) AND settlement IS NOT NULL"""), dict(keys=keys))
    return str(total)
