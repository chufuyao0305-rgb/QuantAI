"""Budget rows serialize admission and settlement. Amounts use decimal CNY."""
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field
from sqlalchemy import text


class BudgetError(ValueError):
    pass


class Policy(BaseModel, extra='forbid'):
    currency: Literal['CNY'] = 'CNY'
    monthly_limit: Decimal = Field(ge=0, le=1000000, max_digits=12, decimal_places=6, allow_inf_nan=False)
    concurrency: int = Field(ge=1, le=4, strict=True)
    expected_version: int = Field(ge=0, strict=True)


def lock(db, space):
    return db.execute(text('SELECT * FROM research_budgets WHERE workspace_id=:space FOR UPDATE'),dict(space=space)).first()


def usage(db, space):
    row=db.execute(text("""SELECT
      coalesce(sum(actual) FILTER(WHERE status='settled' AND period=date_trunc('month',timezone('UTC',now()))::date),0) actual,
      coalesce(sum(amount) FILTER(WHERE status='pending'),0) pending,
      count(*) FILTER(WHERE status='pending') active
      FROM budget_reservations WHERE workspace_id=:space"""),dict(space=space)).one()
    return dict(actual=str(row.actual),pending=str(row.pending),active=row.active)


def read(db, space):
    row=db.execute(text('SELECT * FROM research_budgets WHERE workspace_id=:space'),dict(space=space)).first()
    return dict(configured=row is not None,currency='CNY',period='calendar_month_utc',
      monthly_limit=str(row.monthly_limit) if row else '0',concurrency=row.concurrency if row else 1,
      version=row.version if row else 0,usage=usage(db,space),external_calls_enabled=False)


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
      VALUES (:space,:owner,:key,:fingerprint,date_trunc('month',timezone('UTC',now()))::date,:amount,:price,'pending') RETURNING id"""),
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
