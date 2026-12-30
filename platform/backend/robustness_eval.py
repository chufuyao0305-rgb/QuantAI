"""Robustness trials on frozen fills and quotes.

Rolling windows, market regimes, universe sleeves and cost/parameter stress
change only the evaluation slice or research assumptions. Quote series stay
frozen. Every trial is recorded, including failures.
"""
import math

import benchmark_library
import cn_market_rules as cn
import performance_eval

REGIME_LOOKBACK = 20
REGIME_UP = 0.03
REGIME_DOWN = -0.03
ROLLING_SESSIONS = 20
COST_MULTIPLIER = 2.0
PARAM_TOPK = (1, 3)


def _window_return(equity, start, end, initial_cash):
    previous = float(initial_cash) if start == 0 else float(equity[start - 1]["equity"])
    last = float(equity[end]["equity"])
    if previous <= 0:
        return None, "NON_POSITIVE_EQUITY"
    return last / previous - 1, None


def rolling_oos(equity, initial_cash=100000.0, width=ROLLING_SESSIONS):
    trials = []
    if not equity:
        return dict(trial_count=0, trials=[], reason="MISSING_EQUITY")
    n = len(equity)
    starts = list(range(0, max(n - width + 1, 1), width))
    if starts[-1] + width < n:
        starts.append(n - width if n >= width else 0)
    seen = set()
    for start in starts:
        end = min(start + width, n) - 1
        key = (start, end)
        if key in seen or end < start:
            continue
        seen.add(key)
        total, reason = _window_return(equity, start, end, initial_cash)
        trials.append(dict(
            kind="rolling_oos", start=equity[start]["date"], end=equity[end]["date"],
            sessions=end - start + 1, total_return=total, reason=reason,
            quotes_changed=False))
    return dict(trial_count=len(trials), width=width, step=width, trials=trials)


def _hs300_trailing(day, closes, calendar):
    if day not in calendar:
        return None
    idx = calendar.index(day)
    if idx < REGIME_LOOKBACK:
        return None
    prev = calendar[idx - REGIME_LOOKBACK]
    return closes[day] / closes[prev] - 1


def market_regimes(equity, initial_cash=100000.0, archive=None):
    closes = benchmark_library.index_closes("000300.SH", archive)
    calendar = sorted(closes)
    buckets = {name: [] for name in ("up", "flat", "down", "unclassified")}
    previous = float(initial_cash)
    for row in equity or []:
        day = str(row["date"])[:10]
        current = float(row["equity"])
        session_return = None if previous <= 0 else current / previous - 1
        trailing = _hs300_trailing(day, closes, calendar)
        if session_return is None or trailing is None:
            buckets["unclassified"].append(session_return)
        elif trailing > REGIME_UP:
            buckets["up"].append(session_return)
        elif trailing < REGIME_DOWN:
            buckets["down"].append(session_return)
        else:
            buckets["flat"].append(session_return)
        previous = current
    trials = []
    for name, rets in buckets.items():
        usable = [item for item in rets if item is not None]
        wealth = 1.0
        for item in usable:
            wealth *= 1 + item
        trials.append(dict(
            kind="market_regime", regime=name, sessions=len(usable),
            total_return=(wealth - 1) if usable else None,
            reason=None if usable else "INSUFFICIENT_OBSERVATIONS",
            classifier="HS300 trailing 20-session price return; thresholds ±3% descriptive only",
            quotes_changed=False))
    return dict(trial_count=len(trials), lookback=REGIME_LOOKBACK, trials=trials)


def _exchange(instrument):
    text = str(instrument)
    if ":SH:" in text or text.endswith(".SH") or text.startswith("SH"):
        return "SH"
    if ":SZ:" in text or text.endswith(".SZ") or text.startswith("SZ"):
        return "SZ"
    if ":BJ:" in text or text.endswith(".BJ") or text.startswith("BJ"):
        return "BJ"
    return "OTHER"


def universe_splits(equity, orders, source_bars):
    trials = []
    sessions = [str(row["date"])[:10] for row in equity or []]
    names = sorted({(bar.get("instrument") or bar.get("instrument_id")) for bar in source_bars or []})
    for sleeve in ("SH", "SZ"):
        members = [name for name in names if _exchange(name) == sleeve]
        series = benchmark_library.align_equal_weight(sessions, source_bars, members) if members else None
        fills = [order for order in orders or [] if _exchange(order.get("instrument_id")) == sleeve
                 and float(order.get("shares") or 0) > 0]
        trials.append(dict(
            kind="universe_split", sleeve=sleeve, members=len(members),
            benchmark_total_return=None if not series else series.get("total_return"),
            benchmark_complete=bool(series and series.get("complete")),
            fill_count=len(fills),
            filled_notional=sum(abs(float(o["shares"]) * float(o["price"])) for o in fills),
            reason=None if members else "EMPTY_SLEEVE",
            quotes_changed=False))
    return dict(trial_count=len(trials), trials=trials)


def cost_stress(orders, multiplier=COST_MULTIPLIER):
    extra = 0.0
    recomputed = 0.0
    original = 0.0
    for order in orders or []:
        shares = float(order.get("shares") or 0)
        if shares <= 0:
            continue
        side = order.get("side") or "buy"
        day = str(order.get("date"))[:10]
        fees = cn.fee_breakdown(side, float(order["price"]), int(shares), day,
                                instrument=order.get("instrument_id"),
                                commission_rate=cn.DEFAULT_COMMISSION_RATE * multiplier,
                                min_commission=cn.DEFAULT_MIN_COMMISSION * multiplier)
        original += float(order.get("fee") or 0)
        recomputed += fees["total"]
    extra = recomputed - original
    return dict(
        trial_count=1,
        trials=[dict(kind="cost_stress", commission_multiplier=multiplier,
                     original_fees=original, stressed_fees=recomputed, extra_fees=extra,
                     quotes_changed=False, fills_changed=False,
                     note="Only the commission assumption changes; recorded quotes and fills stay frozen")])


def _next_session(calendar, day):
    if day not in calendar:
        return None
    idx = calendar.index(day)
    return calendar[idx + 1] if idx + 1 < len(calendar) else None


def param_stress(predictions, source_bars, sessions, initial_cash=100000.0):
    """Independent top-k replay on frozen scores and frozen opens/closes."""
    trials = []
    if not predictions:
        return dict(trial_count=1, trials=[dict(kind="param_stress", reason="PREDICTIONS_UNAVAILABLE",
                                                quotes_changed=False)])
    bars = {}
    calendar = sorted({str(bar.get("date") or bar.get("datetime"))[:10] for bar in source_bars or []})
    for bar in source_bars or []:
        inst = bar.get("instrument") or bar.get("instrument_id")
        day = str(bar.get("date") or bar.get("datetime"))[:10]
        bars.setdefault(day, {})[inst] = bar
    by_signal = {}
    for row in predictions:
        day = str(row.get("datetime") or row.get("date"))[:10]
        by_signal.setdefault(day, []).append(row)
    for topk in PARAM_TOPK:
        cash = float(initial_cash)
        holdings = {}
        curve = []
        skipped = 0
        for day in sessions:
            # Realize previous close marks at today's open by selling/buying toward new target at open.
            signal_day = None
            if day in calendar:
                idx = calendar.index(day)
                signal_day = calendar[idx - 1] if idx > 0 else None
            ranked = sorted(by_signal.get(signal_day, []), key=lambda r: float(r.get("score") or 0), reverse=True)
            target = [r.get("instrument") for r in ranked[:topk] if r.get("instrument")]
            opens = bars.get(day) or {}
            # Sell names not in target at today's open.
            for inst in list(holdings):
                if inst in target:
                    continue
                bar = opens.get(inst)
                price = performance_eval._finite_price(bar, "open")
                if price is None:
                    skipped += 1
                    continue
                shares = holdings.pop(inst)
                fees = cn.fee_breakdown("sell", price, int(shares), day, instrument=inst)
                cash += price * shares - fees["total"]
            # Buy missing target names with equal remaining cash.
            missing = [inst for inst in target if inst not in holdings]
            if missing and cash > 0:
                budget = cash / len(missing)
                for inst in missing:
                    bar = opens.get(inst)
                    price = performance_eval._finite_price(bar, "open")
                    if price is None or price <= 0:
                        skipped += 1
                        continue
                    shares = math.floor(budget / price / 100) * 100
                    if shares <= 0:
                        continue
                    fees = cn.fee_breakdown("buy", price, shares, day, instrument=inst)
                    cost = price * shares + fees["total"]
                    if cost > cash:
                        continue
                    cash -= cost
                    holdings[inst] = holdings.get(inst, 0) + shares
            mtm = 0.0
            closes = bars.get(day) or {}
            for inst, shares in holdings.items():
                bar = closes.get(inst)
                close = performance_eval._finite_price(bar, "close")
                if close is None:
                    skipped += 1
                    continue
                mtm += shares * close
            curve.append(dict(date=day, equity=cash + mtm, cash=cash))
        total = None if not curve else curve[-1]["equity"] / initial_cash - 1
        trials.append(dict(
            kind="param_stress", topk=topk, n_drop=0, sessions=len(curve),
            total_return=total, skipped_marks=skipped, quotes_changed=False,
            note="Independent ranking replay on frozen scores and frozen quotes; not a Qlib replacement"))
    return dict(trial_count=len(trials), trials=trials)


def evaluate(equity, orders, source_bars, predictions=None, initial_cash=100000.0, archive=None):
    sessions = [str(row["date"])[:10] for row in equity or []]
    rolling = rolling_oos(equity, initial_cash)
    regimes = market_regimes(equity, initial_cash, archive)
    sleeves = universe_splits(equity, orders, source_bars)
    costs = cost_stress(orders)
    params = param_stress(predictions, source_bars, sessions, initial_cash)
    trials = rolling["trials"] + regimes["trials"] + sleeves["trials"] + costs["trials"] + params["trials"]
    return dict(schema_version=1, trial_count=len(trials), quotes_frozen=True,
                rolling=rolling, regimes=regimes, universe=sleeves, cost_stress=costs,
                param_stress=params, trials=trials)
