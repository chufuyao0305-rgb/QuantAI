"""Independent cash/position/fee replay from fills using the shared rule table."""
from __future__ import annotations

import cn_market_rules as cn


def replay(orders, bars, initial_cash=100000.0, *, price_key_close="close", calendar_days=None):
    by_day = {}
    for bar in bars:
        inst = bar.get("instrument_id") or bar.get("instrument")
        day = str(bar.get("date") or bar.get("datetime"))[:10]
        by_day.setdefault(day, {})[inst] = bar
    cash = float(initial_cash)
    qty = {}
    last_valid = {}
    equity = []
    max_cash_diff = 0.0
    fills_by_day = {}
    for order in orders:
        if float(order.get("shares") or order.get("filled") or 0) <= 0:
            continue
        day = str(order.get("date") or order.get("executed_at"))[:10]
        fills_by_day.setdefault(day, []).append(order)
    days = sorted(set(by_day) | set(calendar_days or []) | set(fills_by_day))
    for day in days:
        for order in fills_by_day.get(day, []):
            inst = order.get("instrument_id") or order.get("instrument")
            shares = float(order.get("shares") or order.get("filled") or 0)
            price = float(order["price"])
            side = order.get("side") or ("buy" if order.get("direction") == 1 else "sell")
            fees = cn.fee_breakdown(side, price, shares, day, instrument=inst)
            if side == "buy":
                cash -= price * shares + fees["total"]
                qty[inst] = qty.get(inst, 0.0) + shares
            else:
                cash += price * shares - fees["total"]
                qty[inst] = qty.get(inst, 0.0) - shares
        mtm = 0.0
        stale = {}
        for inst, bar in by_day.get(day, {}).items():
            close = bar.get(price_key_close)
            if close is not None:
                last_valid[inst] = dict(date=day, close=float(close))
        for inst, shares in qty.items():
            if shares == 0:
                continue
            bar = by_day.get(day, {}).get(inst)
            if bar is None:
                prev = last_valid.get(inst)
                if not prev:
                    stale[inst] = dict(reason="NO_TRADABLE_BAR", shares=shares)
                    continue
                stale_days = days.index(day) - days.index(prev["date"]) if prev["date"] in days else None
                stale[inst] = dict(reason="HALT_MARK_TO_LAST", shares=shares, price_date=prev["date"],
                                   stale_days=stale_days, close=prev["close"], tradable=False)
                mtm += shares * prev["close"]
                continue
            mtm += shares * float(bar[price_key_close])
        equity.append(dict(date=day, cash=round(cash, 6), equity=round(cash + mtm, 6),
                           quantities=dict(qty), stale=stale))
    return dict(equity=equity, final_cash=cash, rule_version=cn.RULE_VERSION,
                max_cash_diff=max_cash_diff)


def compare_equity(reported, replayed, tol=0.02):
    diffs = []
    by_day = {r["date"][:10]: r for r in replayed}
    for row in reported:
        day = str(row["date"])[:10]
        other = by_day.get(day)
        if not other:
            diffs.append(dict(date=day, reason="MISSING_REPLAY_DAY"))
            continue
        cash_diff = abs(float(row["cash"]) - float(other["cash"]))
        eq_diff = abs(float(row["equity"]) - float(other["equity"]))
        if cash_diff > tol or eq_diff > tol:
            diffs.append(dict(date=day, cash_diff=cash_diff, equity_diff=eq_diff))
    max_diff = max((d.get("equity_diff") or 0) for d in diffs) if diffs else 0.0
    return dict(matched=not diffs, max_diff=max_diff, differences=diffs[:20],
                compared_days=len(reported), rule_version=cn.RULE_VERSION)
