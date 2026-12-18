"""GAP-13: Strategy deployment runtime binding strategies to paper trading accounts."""
from decimal import Decimal, ROUND_DOWN
import json
from typing import Literal
from uuid import UUID, uuid5, NAMESPACE_URL

from pydantic import BaseModel, Field
from sqlalchemy import text

import paper
import strategies
import strategy_dsl


class DeploymentCreate(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    strategy_id: UUID
    account_id: UUID
    max_orders_per_run: int = Field(default=5, ge=1, le=20, strict=True)


class DeploymentStatusUpdate(BaseModel, extra='forbid'):
    status: Literal['active', 'paused']


def _serialize(row) -> dict:
    return dict(
        id=str(row.id),
        name=row.name,
        strategy_id=str(row.strategy_id),
        account_id=str(row.account_id),
        status=row.status,
        max_orders_per_run=int(row.max_orders_per_run),
        created_at=row.created_at.isoformat() if row.created_at else None,
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
    )


def create_deployment(db, space, user, body: DeploymentCreate) -> dict:
    strat = strategies.get(db, space, body.strategy_id)
    if strat is None:
        raise ValueError('STRATEGY_MISSING')
    paper.read(db, space, user, body.account_id)
    row = db.execute(
        text("""
        INSERT INTO strategy_deployments (workspace_id, owner_id, strategy_id, account_id, name, max_orders_per_run)
        VALUES (:space, :user, :sid, :aid, :name, :cap)
        RETURNING *
        """),
        dict(
            space=space,
            user=user,
            sid=body.strategy_id,
            aid=body.account_id,
            name=body.name.strip(),
            cap=body.max_orders_per_run,
        ),
    ).one()
    return _serialize(row)


def list_deployments(db, space, user) -> list[dict]:
    rows = db.execute(
        text("""
        SELECT * FROM strategy_deployments
        WHERE workspace_id=:space AND owner_id=:user
        ORDER BY created_at DESC LIMIT 50
        """),
        dict(space=space, user=user),
    ).all()
    return [_serialize(r) for r in rows]


def set_status(db, space, user, deployment_id: UUID, status: str) -> dict:
    row = db.execute(
        text("""
        UPDATE strategy_deployments
        SET status=:status, updated_at=now()
        WHERE id=:id AND workspace_id=:space AND owner_id=:user
        RETURNING *
        """),
        dict(id=deployment_id, space=space, user=user, status=status),
    ).first()
    if not row:
        raise ValueError('DEPLOYMENT_MISSING')
    return _serialize(row)


def list_runs(db, space, user, deployment_id: UUID) -> list[dict]:
    dep = db.execute(
        text('SELECT id FROM strategy_deployments WHERE id=:id AND workspace_id=:space AND owner_id=:user'),
        dict(id=deployment_id, space=space, user=user),
    ).first()
    if not dep:
        raise ValueError('DEPLOYMENT_MISSING')
    rows = db.execute(
        text("""
        SELECT * FROM strategy_deployment_runs
        WHERE deployment_id=:dep AND workspace_id=:space
        ORDER BY created_at DESC LIMIT 50
        """),
        dict(dep=deployment_id, space=space),
    ).all()
    return [
        dict(
            id=str(r.id),
            deployment_id=str(r.deployment_id),
            as_of=r.as_of,
            signals=r.signals,
            orders_submitted=r.orders_submitted,
            status=r.status,
            created_at=r.created_at.isoformat() if r.created_at else None,
        )
        for r in rows
    ]


def _compute_signals(strategy: dict, visible_bars: list[dict]) -> list[dict]:
    by_sym: dict[str, list[dict]] = {}
    for b in visible_bars:
        sym = b.get('instrument_id') or b.get('instrument')
        if not sym:
            continue
        by_sym.setdefault(sym, []).append(dict(
            date=str(b['date'])[:10],
            open=float(b['open']),
            high=float(b['high']),
            low=float(b['low']),
            close=float(b['close']),
            volume=float(b.get('volume', b.get('volume_shares', 0.0)) or 0.0),
        ))
    for sym in by_sym:
        by_sym[sym].sort(key=lambda r: r['date'])

    signals: list[dict] = []
    kind = strategy['kind']
    params = strategy['params']

    if kind == 'dsl_rules':
        validated = strategy_dsl.validate_params(params)
        for sym in sorted(by_sym.keys()):
            series = by_sym[sym]
            if len(series) < 2:
                continue
            inds = strategy_dsl._compute_symbol_indicators(series, {})
            latest = inds[-1]
            if strategy_dsl._matches(latest, validated['entry_rules'], validated['entry_logic']):
                score = latest.get(validated['rank_by'])
                signals.append(dict(
                    instrument=sym,
                    side='buy',
                    score=round(float(score), 6) if score is not None else 0.0,
                    ref_price=series[-1]['close'],
                    reason=f"dsl_rules:{validated['entry_logic']}",
                ))
        signals.sort(key=lambda s: s['score'], reverse=(validated['rank_order'] == 'desc'))
        return signals[: validated['top_n']]

    # Default / close_momentum fallback: positive recent return
    win = max(1, int(params.get('window', 1)))
    for sym in sorted(by_sym.keys()):
        series = by_sym[sym]
        if len(series) <= win:
            continue
        prev_c = series[-1 - win]['close']
        cur_c = series[-1]['close']
        if prev_c > 0 and cur_c > prev_c:
            signals.append(dict(
                instrument=sym,
                side='buy',
                score=round(cur_c / prev_c - 1.0, 6),
                ref_price=cur_c,
                reason=f'momentum_{win}',
            ))
    signals.sort(key=lambda s: s['score'], reverse=True)
    return signals[:3]


def run_deployment(db, space, user, deployment_id: UUID, idempotency_key: UUID) -> dict:
    dep = db.execute(
        text('SELECT * FROM strategy_deployments WHERE id=:id AND workspace_id=:space AND owner_id=:user'),
        dict(id=deployment_id, space=space, user=user),
    ).first()
    if not dep:
        raise ValueError('DEPLOYMENT_MISSING')
    if dep.status != 'active':
        raise ValueError('DEPLOYMENT_PAUSED')

    strat = strategies.get(db, space, dep.strategy_id)
    if strat is None:
        raise ValueError('STRATEGY_MISSING')

    acc_state = paper.read(db, space, user, dep.account_id)
    acc_row = paper.get(db, space, user, dep.account_id)
    as_of = acc_state['as_of']
    visible_bars = [b for b in acc_row.snapshot['bars'] if str(b['date'])[:10] <= as_of]

    signals = _compute_signals(strat, visible_bars)[: int(dep.max_orders_per_run)]
    cash = Decimal(str(acc_state['cash']))
    orders_submitted: list[dict] = []

    if signals and cash > 0:
        per_budget = (cash * Decimal('0.80')) / Decimal(len(signals))
        for idx, sig in enumerate(signals):
            price = Decimal(str(sig['ref_price'])).quantize(Decimal('0.0001'), rounding=ROUND_DOWN)
            if price <= 0:
                continue
            lots = int((per_budget / (price * Decimal('100'))).to_integral_value(rounding=ROUND_DOWN))
            qty = min(100000, lots * 100)
            if qty < 100:
                continue
            order_key = uuid5(NAMESPACE_URL, f'{idempotency_key}:{deployment_id}:{idx}:{sig["instrument"]}')
            try:
                order_id, created = paper.submit_order(
                    db, space, user, dep.account_id, order_key,
                    paper.Order(instrument=sig['instrument'], side=sig['side'], quantity=qty, limit_price=price, tif='GTC'),
                )
                orders_submitted.append(dict(
                    order_id=order_id,
                    created=created,
                    instrument=sig['instrument'],
                    side=sig['side'],
                    quantity=qty,
                    limit_price=str(price),
                ))
            except ValueError as err:
                orders_submitted.append(dict(
                    instrument=sig['instrument'],
                    side=sig['side'],
                    skipped=True,
                    reason=str(err),
                ))

    run_row = db.execute(
        text("""
        INSERT INTO strategy_deployment_runs (deployment_id, workspace_id, as_of, signals, orders_submitted, status)
        VALUES (:dep, :space, :as_of, CAST(:signals AS jsonb), CAST(:orders AS jsonb), 'succeeded')
        RETURNING *
        """),
        dict(
            dep=deployment_id,
            space=space,
            as_of=as_of,
            signals=json.dumps(signals),
            orders=json.dumps(orders_submitted),
        ),
    ).one()
    return dict(
        id=str(run_row.id),
        deployment_id=str(dep.id),
        as_of=as_of,
        signals=signals,
        orders_submitted=orders_submitted,
        status=run_row.status,
        created_at=run_row.created_at.isoformat(),
    )
