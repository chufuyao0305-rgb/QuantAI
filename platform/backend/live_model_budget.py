"""Shared DeepSeek cap per calendar month (Asia/Shanghai), D-049."""
import os
from decimal import Decimal

from sqlalchemy import text

LIMIT = Decimal('20')
MODEL = 'deepseek-flash'
PRICE_VERSION = 'deepseek-flash-peak-2026-12-15'
CONTEXT_TOKENS = 1_048_576
JOINT_INPUT_TOKENS = 32_768
LIVE_MODE = 'deepseek_live'
BUDGET_TIMEZONE = 'Asia/Shanghai'


def require_enabled():
    if os.environ.get('QUANTAI_TRADINGAGENTS_LIVE_ENABLED') != '1' or not os.environ.get('DEEPSEEK_API_KEY'):
        raise ValueError('DEEPSEEK_DISABLED')


def peak_cost(input_tokens, output_tokens):
    return Decimal(input_tokens * 2 + output_tokens * 8) / Decimal(1_000_000)


def maximum_cost(output_limit, input_limit=CONTEXT_TOKENS):
    return peak_cost(input_limit, output_limit)


def spent_this_month(db) -> Decimal:
    """Platform-wide settled + reserved live cost in the current Asia/Shanghai calendar month."""
    spent = db.scalar(text("""
        SELECT COALESCE(sum(amount), 0) FROM live_model_calls
        WHERE created_at >= date_trunc('month', now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai'
    """))
    return Decimal(str(spent or 0))


def check_available(db, output_limit, count=1, input_limit=CONTEXT_TOKENS):
    if type(count) is not int or count < 1:
        raise ValueError('LIVE_MODEL_BUDGET_EXCEEDED')
    amount = maximum_cost(output_limit, input_limit=input_limit) * count
    spent = spent_this_month(db)
    if spent + amount > LIMIT:
        raise ValueError('LIVE_MODEL_BUDGET_EXCEEDED')
    return amount


def reserve(db, task, output_limit, input_limit=CONTEXT_TOKENS):
    """Charge the conservative maximum until validated provider usage arrives."""
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    amount = check_available(db, output_limit, input_limit=input_limit)
    inserted = db.scalar(text("""
        INSERT INTO live_model_calls (task_id, amount, price_version)
        VALUES (:task, :amount, :price)
        ON CONFLICT (task_id) DO NOTHING RETURNING task_id
    """), dict(task=task, amount=amount, price=PRICE_VERSION))
    if inserted is None:
        raise ValueError('LIVE_MODEL_CALL_ALREADY_RESERVED')


def settle(db, task, usage, output_limit):
    input_tokens = usage.get('inputTokens')
    output_tokens = usage.get('outputTokens')
    if (type(input_tokens) is not int or not 0 < input_tokens <= CONTEXT_TOKENS
            or type(output_tokens) is not int or not 0 < output_tokens <= output_limit):
        raise ValueError('LIVE_MODEL_INVALID_USAGE')
    amount = peak_cost(input_tokens, output_tokens)
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    settled = db.scalar(text("""
        UPDATE live_model_calls SET amount=:amount, input_tokens=:input, output_tokens=:output
        WHERE task_id=:task AND input_tokens IS NULL RETURNING task_id
    """), dict(task=task, amount=amount, input=input_tokens, output=output_tokens))
    if settled is None:
        raise ValueError('LIVE_MODEL_RESERVATION_MISSING')
    return str(amount)


def release(db, task):
    """Drop an unsettled reservation so a failed call does not keep the peak hold."""
    db.execute(text("SELECT pg_advisory_xact_lock(19472026, 10)"))
    db.execute(text("DELETE FROM live_model_calls WHERE task_id=:task AND input_tokens IS NULL"),
               dict(task=task))


def actual_amount(db, task):
    """Return settled live cost as a Decimal-compatible string, or None if not settled."""
    amount = db.scalar(text("SELECT amount FROM live_model_calls WHERE task_id=:task AND input_tokens IS NOT NULL"),
                       dict(task=task))
    return str(amount) if amount is not None else None
