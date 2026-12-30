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
import strategy_eval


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
    if strat.get('kind') == 'prediction_topk_dropout':
        import paper_admission
        version_id = strat.get('latest_version_id') or strat.get('version_id')
        paper_admission.require_active(db, space, user, version_id, body.account_id)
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


def _truncate_dataset(dataset: dict, as_of: str) -> dict:
    day = str(as_of)[:10]
    out = dict(dataset)
    out['bars'] = [b for b in (dataset.get('bars') or []) if str(b.get('date') or '')[:10] <= day]
    out['valuations'] = [v for v in (dataset.get('valuations') or []) if str(v.get('date') or '')[:10] <= day]
    out['fundamentals'] = [
        f for f in (dataset.get('fundamentals') or [])
        if str(f.get('disclosed_at') or '')[:10] <= day
    ]
    return out


def _adjusted(bars: list[dict]) -> list[dict]:
    out = []
    for b in bars:
        factor = float(b.get('adj_factor') or 1.0)
        item = dict(b, raw_close=float(b.get('raw_close', b['close'])))
        for key in ('open', 'high', 'low', 'close'):
            if key in b:
                item[key] = float(b.get('raw_' + key, b[key])) * factor
        out.append(item)
    return out


def _eval_dataset(db, space, acc_row, visible_bars: list[dict], as_of: str) -> dict:
    """Evaluate on the account's own tradable universe, extended with earlier PIT history."""
    symbols = {str(b.get('instrument_id') or b.get('instrument')) for b in visible_bars}
    day = str(as_of)[:10]
    recent = _adjusted(visible_bars)
    pit_id = (acc_row.snapshot or {}).get('pit_dataset_id')
    if not pit_id:
        return dict(bars=recent, valuations=[], fundamentals=[], universe=sorted(symbols))
    import pit_backtest
    dataset = _truncate_dataset(pit_backtest.load(db, space, str(pit_id)), day)
    first = min(str(b['date'])[:10] for b in recent) if recent else day
    history = []
    if dataset['bars']:
        import paper_exec
        earlier = dict(dataset, bars=[
            b for b in dataset['bars']
            if b.get('instrument') in symbols and str(b.get('date') or '')[:10] < first
        ])
        if earlier['bars']:
            raw, _ = pit_backtest.prepare_bars(earlier, prefer_adjust='raw')
            history = _adjusted(paper_exec.attach_adj_factors(earlier, raw))
    members = pit_backtest.members_on(dataset, day)
    bars = history + recent
    if members is not None:
        bars = [b for b in bars if (b.get('instrument_id') or b.get('instrument')) in members]
    return dict(
        bars=bars,
        valuations=dataset['valuations'],
        fundamentals=dataset['fundamentals'],
        universe=sorted(symbols),
    )


def _prediction_signals(db, space, strategy: dict, maps: tuple, top_n: int, as_of: str) -> list[dict]:
    import trainings
    bars_by_inst, _, _ = maps
    provenance = strategy.get('provenance') or {}
    prediction_id = provenance.get('prediction_id')
    if not prediction_id:
        raise ValueError('STRATEGY_PREDICTION_MISSING')
    scores = trainings.prediction_scores(db, space, prediction_id)
    day = str(as_of)[:10]
    visible = [
        item for item in scores['items']
        if str(item.get('date') or '')[:10] <= day
        and str(item.get('available_at') or item.get('date') or '')[:10] <= day
    ]
    if not visible:
        return []
    latest = max(str(item['date'])[:10] for item in visible)
    ranked = sorted(
        [item for item in visible if str(item['date'])[:10] == latest],
        key=lambda item: float(item['score']), reverse=True,
    )
    current = {sym: series for sym, series in bars_by_inst.items() if series and str(series[-1]['date'])[:10] == day}
    signals = []
    for item in ranked:
        inst = item['instrument']
        if inst not in current:
            continue
        signals.append(dict(
            instrument=inst, side='buy', score=item['score'],
            ref_price=current[inst][-1]['raw_close'],
            reason='frozen_prediction_topk',
        ))
        if len(signals) >= top_n:
            break
    return signals


def _compute_signals(strategy: dict, maps: tuple, top_n: int, as_of: str, db=None, space=None) -> list[dict]:
    bars_by_inst, val_by_inst, fund_by_inst = maps
    if strategy.get('kind') == 'prediction_topk_dropout':
        return _prediction_signals(db, space, strategy, maps, top_n, as_of)
    if strategy.get('kind') == 'valuation_value' and not val_by_inst:
        raise ValueError('PIT_VALUATIONS_REQUIRED')
    current = {sym: s for sym, s in bars_by_inst.items() if s and s[-1]['date'] == str(as_of)[:10]}
    picked = strategy_eval.select_from_series(
        strategy, current, val_by_inst, fund_by_inst, top_n=top_n,
    )
    return [
        dict(
            instrument=item['instrument_id'],
            side='buy',
            score=item['score'],
            ref_price=current[item['instrument_id']][-1]['raw_close'],
            reason=item['reason'],
        )
        for item in picked
    ]


def _cycle(db, space, deployment_id, version_id: str):
    """Previous run's target book for the same strategy version, anchored on its rebalance day."""
    row = db.execute(
        text("""
        SELECT as_of, signals FROM strategy_deployment_runs
        WHERE deployment_id=:dep AND workspace_id=:space AND status='succeeded'
        ORDER BY created_at DESC LIMIT 1
        """),
        dict(dep=deployment_id, space=space),
    ).first()
    if not row or not row.signals:
        return None
    book = [s for s in row.signals if isinstance(s, dict)]
    if not book or book[0].get('strategy_version_id') != version_id or not book[0].get('rebalance_anchor'):
        return None
    return str(book[0]['rebalance_anchor'])[:10], book


def _submit(db, space, user, account_id, key, instrument, side, qty, price, orders_submitted):
    if qty < 100 or price <= 0:
        return
    try:
        order_id, created = paper.submit_order(
            db, space, user, account_id, key,
            paper.Order(instrument=instrument, side=side, quantity=qty, limit_price=price, tif='DAY'),
        )
        orders_submitted.append(dict(
            order_id=order_id,
            created=created,
            instrument=instrument,
            side=side,
            quantity=qty,
            limit_price=str(price),
        ))
    except ValueError as err:
        orders_submitted.append(dict(
            instrument=instrument,
            side=side,
            skipped=True,
            reason=str(err),
        ))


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
    if strat.get('kind') not in ('close_momentum', 'valuation_value', 'dsl_rules', 'prediction_topk_dropout'):
        raise ValueError('STRATEGY_TYPE_MISMATCH')
    if strat.get('kind') == 'prediction_topk_dropout':
        import paper_admission
        version_id = strat.get('latest_version_id') or strat.get('version_id')
        paper_admission.require_active(db, space, user, version_id, dep.account_id)

    acc_state = paper.read(db, space, user, dep.account_id)
    acc_row = paper.get(db, space, user, dep.account_id)
    if acc_state.get('synthetic') is False:
        paper.assert_live_signal_account(acc_state, acc_state.get('as_of'))
        if acc_state.get('can_advance') and not acc_state.get('pending_task_id'):
            try:
                paper.sync_forward(db, space, user, dep.account_id)
                acc_state = paper.read(db, space, user, dep.account_id)
                acc_row = paper.get(db, space, user, dep.account_id)
            except ValueError:
                pass
    as_of = acc_state['as_of']
    day = str(as_of)[:10]
    visible_bars = [b for b in acc_row.snapshot['bars'] if str(b['date'])[:10] <= day]
    maps = strategy_eval.bars_maps_from_dataset(_eval_dataset(db, space, acc_row, visible_bars, day))
    top_n = int((strat.get('params') or {}).get('topk') or strategy_eval.default_top_n(strat))
    version_id = strat.get('latest_version_id') or strat.get('version_id')
    dates = [str(d)[:10] for d in (acc_row.snapshot.get('dates') or [])]
    hold = strategy_eval.hold_days(strat)
    cycle = _cycle(db, space, deployment_id, version_id)
    hold_reuse = bool(cycle and cycle[0] <= day and strategy_eval.session_gap(dates, cycle[0], day) < hold)

    positions = {
        str(p['instrument']): p
        for p in (acc_state.get('positions') or [])
        if int(p.get('quantity') or 0) > 0
    }
    marks = {
        str(b.get('instrument_id') or b.get('instrument')): Decimal(str(b['close'])).quantize(Decimal('0.0001'), rounding=ROUND_DOWN)
        for b in visible_bars if str(b.get('date') or '')[:10] == day
    }
    pending = {
        str(o['instrument']) for o in (acc_state.get('orders') or [])
        if o.get('status') in ('open', 'partial')
    }
    prior_entry = {s['instrument']: s.get('entry_close') for s in cycle[1]} if cycle else {}
    orders_submitted: list[dict] = []
    cap = int(dep.max_orders_per_run)

    def placed() -> int:
        return sum(1 for o in orders_submitted if o.get('order_id'))

    def sell(inst, reason=None):
        pos = positions.get(inst)
        price = marks.get(inst)
        if not pos or price is None or inst in pending or placed() >= cap:
            return
        qty = int(pos.get('sellable', pos.get('quantity')) or 0)
        key = uuid5(NAMESPACE_URL, f'{idempotency_key}:{deployment_id}:sell:{inst}')
        before = len(orders_submitted)
        _submit(db, space, user, dep.account_id, key, inst, 'sell', min(100000, (qty // 100) * 100), price, orders_submitted)
        if reason and len(orders_submitted) > before:
            orders_submitted[-1]['trigger'] = reason

    if hold_reuse:
        anchor = cycle[0]
        bars_by_inst, val_by_inst, fund_by_inst = maps
        signals = []
        for old in cycle[1]:
            inst = old['instrument']
            series = bars_by_inst.get(inst) or []
            ind = strategy_dsl._compute_symbol_indicators(
                series, val_by_inst.get(inst, {}), fund_by_inst.get(inst, []),
            )[-1] if series else None
            price = marks.get(inst)
            reason = strategy_eval.exit_reason(strat, ind, price, old.get('entry_close') or old.get('ref_price'))
            if reason:
                sell(inst, reason)
                continue
            signals.append(dict(old, ref_price=float(price) if price is not None else old.get('ref_price')))
    else:
        anchor = day
        signals = _compute_signals(strat, maps, top_n, day, db=db, space=space)
        for sig in signals:
            inst = sig['instrument']
            sig['entry_close'] = (prior_entry.get(inst) if inst in positions else None) or sig['ref_price']
        targets = {sig['instrument'] for sig in signals}
        for inst in sorted(positions):
            if inst not in targets:
                sell(inst)

        equity = Decimal(str(acc_state.get('equity') or acc_state['cash']))
        cash = Decimal(str(acc_state.get('available_cash') or acc_state['cash'])) * Decimal('0.95')
        buy_names = [
            sig for sig in signals
            if int((positions.get(sig['instrument']) or {}).get('quantity') or 0) < 100
            and sig['instrument'] not in pending
        ]
        if buy_names and cash > 0:
            cap_weight = Decimal(str((strat.get('params') or {}).get('max_position_weight') or 1))
            weight = min(cap_weight, Decimal('0.95') / Decimal(len(signals)))
            target_budget = equity * weight
            for sig in buy_names:
                if placed() >= cap or cash <= 0:
                    break
                price = marks.get(sig['instrument'])
                if price is None or price <= 0:
                    continue
                budget = min(target_budget, cash)
                lots = int((budget / (price * Decimal('100'))).to_integral_value(rounding=ROUND_DOWN))
                qty = min(100000, lots * 100)
                key = uuid5(NAMESPACE_URL, f'{idempotency_key}:{deployment_id}:buy:{sig["instrument"]}')
                before = placed()
                _submit(db, space, user, dep.account_id, key, sig['instrument'], 'buy', qty, price, orders_submitted)
                if placed() > before:
                    cash -= price * qty

    for sig in signals:
        sig['strategy_version_id'] = version_id
        sig['rebalance_anchor'] = anchor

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
        hold_reuse=hold_reuse,
        strategy_version_id=version_id,
        top_n=top_n,
        status=run_row.status,
        created_at=run_row.created_at.isoformat(),
    )


