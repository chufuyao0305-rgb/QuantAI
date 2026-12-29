"""Budget rows serialize admission and settlement. Amounts use decimal CNY."""
from decimal import Decimal, ROUND_UP
import os
from typing import Literal
from pydantic import BaseModel, Field
from sqlalchemy import text


class BudgetError(ValueError):
    pass


def _live_calls_enabled() -> bool:
    return (
        os.environ.get('QUANTAI_TRADINGAGENTS_LIVE_ENABLED') == '1'
        and bool(os.environ.get('DEEPSEEK_API_KEY'))
    )


def global_live_summary(db) -> dict:
    """Platform-wide monthly DeepSeek safety cap summary (`live_model_calls`)."""
    import live_model_budget as live_budget
    try:
        spent_dec = live_budget.spent_this_month(db)
    except Exception:
        spent_dec = Decimal('0')
    remaining = max(Decimal('0'), live_budget.LIMIT - spent_dec)
    return dict(
        currency='CNY',
        timezone=live_budget.BUDGET_TIMEZONE,
        limit=str(live_budget.LIMIT),
        spent=str(spent_dec),
        remaining=str(remaining),
        price_version=live_budget.PRICE_VERSION,
    )


class Policy(BaseModel, extra='forbid'):
    currency: Literal['CNY'] = 'CNY'
    monthly_limit: Decimal = Field(ge=0, le=1000000, max_digits=12, decimal_places=6, allow_inf_nan=False)
    concurrency: int = Field(ge=1, le=4, strict=True)
    expected_version: int = Field(ge=0, strict=True)


def lock(db, space):
    return db.execute(text('SELECT * FROM research_budgets WHERE workspace_id=:space FOR UPDATE'),dict(space=space)).first()


def usage(db, space):
    row=db.execute(text("""SELECT
      coalesce(sum(actual) FILTER(WHERE status='settled' AND period=date_trunc('month',now() AT TIME ZONE 'Asia/Shanghai')::date),0) actual,
      coalesce(sum(amount) FILTER(WHERE status='pending'),0) pending,
      count(*) FILTER(WHERE status='pending') active
      FROM budget_reservations WHERE workspace_id=:space"""),dict(space=space)).one()
    return dict(actual=str(row.actual),pending=str(row.pending),active=row.active)


def unified_summary(configured: bool, monthly_limit: Decimal, ws_usage: dict, global_cap: dict) -> dict:
    """Compute effective remaining live-call budget across workspace + global Asia/Shanghai ledgers."""
    ws_used = Decimal(ws_usage['actual']) + Decimal(ws_usage['pending'])
    ws_remaining = max(Decimal('0'), monthly_limit - ws_used) if configured else Decimal('0')
    gl_remaining = Decimal(global_cap['remaining'])
    if not configured:
        effective = Decimal('0')
        binding = 'unconfigured'
    elif ws_remaining < gl_remaining:
        effective = ws_remaining
        binding = 'workspace'
    elif gl_remaining < ws_remaining:
        effective = gl_remaining
        binding = 'global'
    else:
        effective = ws_remaining
        binding = 'equal'
    return dict(
        currency='CNY',
        timezone=global_cap.get('timezone', 'Asia/Shanghai'),
        workspace_limit=str(monthly_limit),
        workspace_used=str(ws_used),
        workspace_remaining=str(ws_remaining),
        global_limit=global_cap['limit'],
        global_spent=global_cap['spent'],
        global_remaining=global_cap['remaining'],
        effective_remaining=str(effective),
        binding_cap=binding,
    )


def read(db, space):
    row=db.execute(text('SELECT * FROM research_budgets WHERE workspace_id=:space'),dict(space=space)).first()
    configured = row is not None
    limit_dec = Decimal(str(row.monthly_limit)) if configured else Decimal('0')
    ws_usage = usage(db,space)
    gl_cap = global_live_summary(db)
    return dict(configured=configured,currency='CNY',period='calendar_month_asia_shanghai',
      monthly_limit=str(row.monthly_limit) if configured else '0',concurrency=row.concurrency if configured else 1,
      version=row.version if configured else 0,usage=ws_usage,
      external_calls_enabled=_live_calls_enabled(),
      global_live_cap=gl_cap,
      unified=unified_summary(configured, limit_dec, ws_usage, gl_cap))


def configure(db,space,body):
    # Serialize first creation as well as subsequent updates.
    db.execute(text('SELECT id FROM workspaces WHERE id=:space FOR UPDATE'),dict(space=space))
    row=lock(db,space)
    if (row.version if row else 0)!=body.expected_version:
        raise BudgetError('BUDGET_VERSION_CONFLICT')
    db.execute(text("""INSERT INTO research_budgets VALUES (:space,'CNY',:amount,:concurrency,1)
      ON CONFLICT(workspace_id) DO UPDATE SET monthly_limit=:amount,concurrency=:concurrency,
      version=research_budgets.version+1"""),dict(space=space,amount=body.monthly_limit,concurrency=body.concurrency))
    return read(db,space)


def reserve(db,space,owner,key,fingerprint,amount,price_version):
    amount=Decimal(amount)
    if not amount.is_finite() or amount<0 or amount.as_tuple().exponent < -6 or not price_version:
        raise BudgetError('BUDGET_INVALID_ESTIMATE')
    policy=lock(db,space)
    if not policy:
        raise BudgetError('BUDGET_NOT_CONFIGURED')
    params=dict(space=space,owner=owner,key=key)
    existing=db.execute(text('SELECT * FROM budget_reservations WHERE workspace_id=:space AND owner_id=:owner AND idempotency_key=:key'),params).first()
    if existing:
        if existing.input_hash!=fingerprint or existing.amount!=amount or existing.price_version!=price_version:
            raise BudgetError('IDEMPOTENCY_CONFLICT')
        return str(existing.id),False
    current=usage(db,space)
    if current['active']>=policy.concurrency:
        raise BudgetError('BUDGET_CONCURRENCY')
    if Decimal(current['actual'])+Decimal(current['pending'])+amount>policy.monthly_limit:
        raise BudgetError('BUDGET_EXCEEDED')
    reservation=db.scalar(text("""INSERT INTO budget_reservations
      (workspace_id,owner_id,idempotency_key,input_hash,period,amount,price_version,status)
      VALUES (:space,:owner,:key,:fingerprint,date_trunc('month',now() AT TIME ZONE 'Asia/Shanghai')::date,:amount,:price,'pending') RETURNING id"""),
      dict(**params,fingerprint=fingerprint,amount=amount,price=price_version))
    return str(reservation),True


def finish(db,space,reservation,actual=None):
    lock(db,space)
    row=db.execute(text('SELECT * FROM budget_reservations WHERE id=:id AND workspace_id=:space FOR UPDATE'),dict(id=reservation,space=space)).first()
    if row is None:
        raise BudgetError('BUDGET_RESERVATION_MISSING')
    status='released' if actual is None else 'settled'
    if actual is not None:
        actual=Decimal(actual)
        if not actual.is_finite() or actual<0 or actual>row.amount or actual.as_tuple().exponent < -6:
            raise BudgetError('BUDGET_INVALID_ACTUAL')
    if row.status!='pending':
        if row.status!=status or row.actual!=actual:
            raise BudgetError('BUDGET_TERMINAL')
        return
    db.execute(text('UPDATE budget_reservations SET status=:status,actual=:actual WHERE id=:id'),dict(id=reservation,status=status,actual=actual))


def finish_bounded(db, space, reservation, actual):
    """Settle at most the admitted amount (a retried attempt may bill twice); the global ledger keeps every call."""
    if actual is not None:
        admitted = db.scalar(text('SELECT amount FROM budget_reservations WHERE id=:id AND workspace_id=:space'),
                             dict(id=reservation, space=space))
        if admitted is not None:
            actual = str(min(Decimal(actual), admitted))
    finish(db, space, reservation, actual)


def reserve_live_call(db, space, owner, call_id, output_limit, fingerprint: str, *, input_limit=None,
                      source='unattributed'):
    """Unified live-model reservation across workspace budget + global safety cap.

    When the workspace has a configured `research_budgets` policy, the conservative peak
    cost is reserved in `budget_reservations` (enforcing workspace monthly limit and
    concurrency) before reserving the global `live_model_calls` safety cap in the same
    transaction. Both ledgers use the same `input_limit` and `Asia/Shanghai` month window.
    """
    import live_model_budget as live_budget
    reservation_id = None
    policy = lock(db, space)
    if policy is not None:
        peak_raw = (live_budget.maximum_cost(output_limit, input_limit=input_limit)
                    if input_limit is not None else live_budget.maximum_cost(output_limit))
        peak = peak_raw.quantize(Decimal('0.000001'), rounding=ROUND_UP)
        reservation_id, _ = reserve(db, space, owner, call_id, fingerprint, peak, live_budget.PRICE_VERSION)
    if input_limit is not None:
        live_budget.reserve(db, call_id, output_limit, input_limit=input_limit, space=space, source=source)
    else:
        live_budget.reserve(db, call_id, output_limit, space=space, source=source)
    return reservation_id


def settle_live_call(db, space, reservation_id, call_id, usage_dict, output_limit, *, input_limit=None):
    """Settle both ledgers once the provider accepted the call; unusable usage keeps the peak charge."""
    import live_model_budget as live_budget
    amount = live_budget.settle_billed(
        db, call_id, usage_dict, output_limit,
        input_limit=input_limit if input_limit is not None else live_budget.CONTEXT_TOKENS)
    if reservation_id is not None:
        actual = Decimal(amount).quantize(Decimal('0.000001'), rounding=ROUND_UP)
        finish(db, space, reservation_id, actual=actual)
    return amount


def release_live_call(db, space, reservation_id, call_id):
    """Release both the global safety cap and the workspace reservation on failure."""
    import live_model_budget as live_budget
    live_budget.release(db, call_id)
    if reservation_id is not None:
        finish(db, space, reservation_id, actual=None)
