"""Commercially clean China A-share execution, corporate-action adjustment and cost rules.

Shared by `pit_backtest` (and future real A-share paper trading) so every backtest
and paper execution applies identical, auditable A-share constraints:
- Sina hfq/qfq step-function adjustment (hfq = raw * factor; qfq = raw / factor)
- 100-share board lot sizing (`trade_unit = 100`)
- T+1 settlement (same-day buy cannot be sold on the same session)
- Board-specific daily price limits (Main ±10%, STAR ±20%, ChiNext ±10% -> ±20% from 2020-08-24, ST ±5%, BSE ±30%)
- Historical sell-side stamp duty (0.1% before 2023-08-28, 0.05% from 2023-08-28)
- Commission with minimum ticket fee (default 0.03%, min 5 CNY) and bounded bps slippage
"""
from bisect import bisect_right
from datetime import date
import re

CHINEXT_20PCT_DATE = date(2020, 8, 24)
STAMP_DUTY_HALVED_DATE = date(2023, 8, 28)

DEFAULT_TRADE_UNIT = 100
DEFAULT_COMMISSION_RATE = 0.0003
DEFAULT_MIN_COMMISSION = 5.0
DEFAULT_SLIPPAGE_BPS = 5.0


def _to_date(value):
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def bare_code(instrument):
    """Extract 6-digit A-share code from `CN:SZ:000001`, `000001.SZ`, or `000001`."""
    match = re.search(r"(\d{6})", str(instrument or ""))
    return match.group(1) if match else ""


def price_limit_ratio(instrument, trade_date, is_st=False):
    """Daily A-share price-limit ratio for the instrument on `trade_date`."""
    digits = bare_code(instrument)
    day = _to_date(trade_date)
    if digits.startswith(("688", "689")):
        return 0.20
    if digits.startswith("30"):
        if day >= CHINEXT_20PCT_DATE:
            return 0.20
        return 0.05 if is_st else 0.10
    if digits.startswith(("43", "83", "87", "92")):
        return 0.30
    if is_st:
        return 0.05
    return 0.10


def limit_block_reason(side, open_price, prev_close, limit_ratio):
    """Return block code if opening price hits A-share limit-up (buy) or limit-down (sell)."""
    if prev_close is None or prev_close <= 0 or open_price is None or open_price <= 0:
        return None
    if side == "buy":
        limit_up = round(prev_close * (1.0 + limit_ratio), 2)
        if open_price >= limit_up - 1e-6:
            return "LIMIT_UP_BLOCKED"
    elif side == "sell":
        limit_down = round(prev_close * (1.0 - limit_ratio), 2)
        if open_price <= limit_down + 1e-6:
            return "LIMIT_DOWN_BLOCKED"
    return None


def stamp_duty_rate(trade_date):
    """China A-share sell-side stamp duty rate on `trade_date`."""
    return 0.0005 if _to_date(trade_date) >= STAMP_DUTY_HALVED_DATE else 0.001


def t1_sellable_shares(lots, trade_date):
    """Return total shares across FIFO `(shares, bought_date)` lots eligible to sell under A-share T+1."""
    day = _to_date(trade_date)
    return sum(int(qty) for qty, bought_date in lots if _to_date(bought_date) < day)


def lot_shares(budget, price, trade_unit=DEFAULT_TRADE_UNIT):
    """Maximum whole-lot share quantity affordable within `budget` at `price`."""
    if budget <= 0 or price <= 0 or trade_unit <= 0:
        return 0
    return int(budget // (price * trade_unit)) * trade_unit


def fill_and_costs(
    side,
    open_price,
    shares,
    trade_date,
    *,
    low=None,
    high=None,
    commission_rate=DEFAULT_COMMISSION_RATE,
    min_commission=DEFAULT_MIN_COMMISSION,
    slippage_bps=DEFAULT_SLIPPAGE_BPS,
):
    """Compute realistic fill price (with bounded slippage), commission, stamp duty and total fee."""
    slip = float(slippage_bps) / 10000.0
    if side == "buy":
        exec_price = open_price * (1.0 + slip)
        if high is not None and high > 0:
            exec_price = min(exec_price, float(high))
    else:
        exec_price = open_price * (1.0 - slip)
        if low is not None and low > 0:
            exec_price = max(exec_price, float(low))
    exec_price = round(exec_price, 6)
    notional = exec_price * shares
    commission = round(max(float(min_commission), notional * float(commission_rate)), 6) if shares > 0 else 0.0
    tax = round(notional * stamp_duty_rate(trade_date), 6) if side == "sell" and shares > 0 else 0.0
    total_fee = round(commission + tax, 6)
    return exec_price, commission, tax, total_fee


def max_affordable_lots(
    cash,
    open_price,
    trade_date,
    *,
    high=None,
    trade_unit=DEFAULT_TRADE_UNIT,
    commission_rate=DEFAULT_COMMISSION_RATE,
    min_commission=DEFAULT_MIN_COMMISSION,
    slippage_bps=DEFAULT_SLIPPAGE_BPS,
):
    """Largest whole-lot buy quantity whose notional + commission fits inside `cash`."""
    if cash <= min_commission or open_price <= 0:
        return 0
    exec_price, _, _, _ = fill_and_costs(
        "buy", open_price, trade_unit, trade_date,
        high=high, commission_rate=commission_rate,
        min_commission=min_commission, slippage_bps=slippage_bps,
    )
    shares = lot_shares(cash / (1.0 + commission_rate), exec_price, trade_unit)
    while shares > 0:
        _, _, _, total_fee = fill_and_costs(
            "buy", open_price, shares, trade_date,
            high=high, commission_rate=commission_rate,
            min_commission=min_commission, slippage_bps=slippage_bps,
        )
        if exec_price * shares + total_fee <= cash + 1e-9:
            return shares
        shares -= trade_unit
    return 0


def apply_sina_adjust(bars, factors, kind="hfq"):
    """Apply Sina step-function adjustment factors to one instrument's unadjusted bars.

    Sina convention (verified):
    - `hfq`: adjusted = raw * factor (strictly causal / point-in-time)
    - `qfq`: adjusted = raw / factor
    Each bar uses the latest factor with `factor.date <= bar.date` (or earliest factor if earlier).
    Preserves `raw_open`, `raw_high`, `raw_low`, `raw_close` for audit and price-limit checks.
    """
    if kind not in ("hfq", "qfq"):
        raise ValueError("INVALID_ADJUST_KIND")
    clean = sorted(
        (dict(date=str(item["date"])[:10], factor=float(item["factor"]))
         for item in (factors or [])
         if item.get("date") and item.get("factor") is not None and float(item["factor"]) > 0),
        key=lambda item: item["date"],
    )
    if not clean:
        return [dict(b, raw_open=b["open"], raw_high=b["high"], raw_low=b["low"], raw_close=b["close"], adj_factor=1.0)
                for b in bars], False
    dates = [item["date"] for item in clean]
    out = []
    for bar in bars:
        day = str(bar["date"])[:10]
        pos = bisect_right(dates, day) - 1
        factor = clean[max(0, pos)]["factor"]
        nb = dict(bar)
        nb["raw_open"] = float(bar["open"])
        nb["raw_high"] = float(bar["high"])
        nb["raw_low"] = float(bar["low"])
        nb["raw_close"] = float(bar["close"])
        for field in ("open", "high", "low", "close"):
            raw_val = float(bar[field])
            adj_val = raw_val * factor if kind == "hfq" else raw_val / factor
            nb[field] = round(adj_val, 6)
        nb["adj_factor"] = factor
        out.append(nb)
    return out, True
