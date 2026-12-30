"""China A-share execution, corporate-action adjustment and cost rules.

Shared by research backtests so tradability uses one versioned rule table.
Exchange/regulatory items are separated from broker commission and from
user-configured simulation assumptions (slippage, commission rate).
"""
from bisect import bisect_right
from datetime import date
import re

CHINEXT_20PCT_DATE = date(2020, 8, 24)
STAMP_DUTY_HALVED_DATE = date(2023, 8, 28)
TRANSFER_FEE_UNIFIED_DATE = date(2022, 4, 29)
MAIN_BOARD_IPO_NOLIMIT_DATE = date(2023, 4, 10)
STAR_OPEN_DATE = date(2019, 7, 22)
BSE_OPEN_DATE = date(2021, 11, 15)

DEFAULT_TRADE_UNIT = 100
STAR_TRADE_UNIT = 200
DEFAULT_COMMISSION_RATE = 0.0003  # simulation assumption, not an exchange rule
DEFAULT_MIN_COMMISSION = 5.0  # simulation assumption
DEFAULT_SLIPPAGE_BPS = 5.0  # simulation assumption
RULE_VERSION = "cn-a-share-rules-2026-12-30"

RULE_TABLE = [
    dict(id="stamp_duty_halved", item="stamp_duty", rate_before=0.001, rate_after=0.0005,
         effective=STAMP_DUTY_HALVED_DATE.isoformat(),
         source="财政部 税务总局公告2023年第39号",
         url="https://www.gov.cn/zhengce/zhengceku/202308/content_6900443.htm",
         applies="A-share sell-side stamp duty halved from 2023-08-28"),
    dict(id="chinext_20pct", item="price_limit", ratio=0.20,
         effective=CHINEXT_20PCT_DATE.isoformat(),
         source="深圳证券交易所创业板交易特别规定",
         url="https://docs.static.szse.cn/www/disclosure/notice/general/W020200612831351578076.pdf",
         applies="ChiNext 20% limit; IPO first 5 sessions unlimited"),
    dict(id="main_board_ipo_nolimit", item="ipo_unlimited", sessions=5,
         effective=MAIN_BOARD_IPO_NOLIMIT_DATE.isoformat(),
         source="沪深交易所修订后主板交易规则，2023-04-10 施行",
         applies="Main-board IPO first 5 sessions have no price limit after registration reform"),
    dict(id="star_limits", item="price_limit", ratio=0.20, ipo_sessions=5,
         effective=STAR_OPEN_DATE.isoformat(),
         source="上海证券交易所科创板股票交易特别规定",
         applies="STAR 20% limit; IPO first 5 sessions unlimited; buy unit 200 shares"),
    dict(id="bse_limits", item="price_limit", ratio=0.30,
         effective=BSE_OPEN_DATE.isoformat(),
         source="北京证券交易所交易规则",
         applies="BSE 30% limit"),
    dict(id="transfer_fee_unified", item="transfer_fee",
         sh_sz_before=0.00002, bj_before=0.000025, after=0.00001,
         effective=TRANSFER_FEE_UNIFIED_DATE.isoformat(),
         source="中国结算 2022-04-28 通知，2022-04-29 起过户费下调",
         url="https://www.news.cn/fortune/2022-04/28/c_1128605983.htm",
         applies="A-share transfer fee 0.01‰ both sides from 2022-04-29"),
    dict(id="limit_price_tick", item="limit_rounding", tick=0.01,
         source="沪深交易所交易规则：涨跌幅价格按四舍五入取至最小变动单位 0.01 元",
         applies="Limit-up/down prices rounded to 0.01 CNY"),
    dict(id="main_st_limit", item="price_limit", ratio=0.05,
         source="沪深主板风险警示股票涨跌幅限制 5%",
         applies="Main-board ST/*ST 5%; ChiNext/STAR ST follow board ratios after their reforms"),
]


def _to_date(value):
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def bare_code(instrument):
    """Extract 6-digit A-share code from `CN:SZ:000001`, `000001.SZ`, or `000001`."""
    match = re.search(r"(\d{6})", str(instrument or ""))
    return match.group(1) if match else ""


def board_of(instrument):
    digits = bare_code(instrument)
    text = str(instrument or "")
    if digits.startswith(("688", "689")):
        return "STAR"
    if digits.startswith("30"):
        return "CHINEXT"
    if digits.startswith(("43", "83", "87", "92")) or ":BJ:" in text:
        return "BSE"
    return "MAIN"


def ipo_unlimited(instrument, trade_date, listing_sessions):
    """True when the session is inside the board's IPO no-limit window."""
    if listing_sessions is None or listing_sessions < 1:
        return False
    day = _to_date(trade_date)
    board = board_of(instrument)
    if board == "STAR" and day >= STAR_OPEN_DATE and listing_sessions <= 5:
        return True
    if board == "CHINEXT" and day >= CHINEXT_20PCT_DATE and listing_sessions <= 5:
        return True
    if board == "MAIN" and day >= MAIN_BOARD_IPO_NOLIMIT_DATE and listing_sessions <= 5:
        return True
    if board == "BSE" and day >= BSE_OPEN_DATE and listing_sessions <= 1:
        return True
    return False


def price_limit_ratio(instrument, trade_date, is_st=False, *, listing_sessions=None, is_delisting=False):
    """Daily A-share price-limit ratio for the instrument on `trade_date`."""
    if ipo_unlimited(instrument, trade_date, listing_sessions):
        return None
    digits = bare_code(instrument)
    day = _to_date(trade_date)
    board = board_of(instrument)
    if board == "STAR":
        return 0.20
    if board == "CHINEXT":
        if day >= CHINEXT_20PCT_DATE:
            return 0.20
        return 0.05 if is_st else 0.10
    if board == "BSE":
        return 0.30
    if is_delisting:
        return 0.10
    if is_st:
        return 0.05
    return 0.10


def limit_prices(prev_close, limit_ratio):
    if prev_close is None or prev_close <= 0 or limit_ratio is None:
        return None, None
    return round(prev_close * (1.0 + limit_ratio), 2), round(prev_close * (1.0 - limit_ratio), 2)


def limit_block_reason(side, open_price, prev_close, limit_ratio):
    """Return block code if opening price hits A-share limit-up (buy) or limit-down (sell)."""
    if limit_ratio is None:
        return None
    if prev_close is None or prev_close <= 0 or open_price is None or open_price <= 0:
        return None
    limit_up, limit_down = limit_prices(prev_close, limit_ratio)
    if side == "buy" and open_price >= limit_up - 1e-6:
        return "LIMIT_UP_BLOCKED"
    if side == "sell" and open_price <= limit_down + 1e-6:
        return "LIMIT_DOWN_BLOCKED"
    return None


def transfer_fee_rate(trade_date, instrument=None):
    day = _to_date(trade_date)
    if day >= TRANSFER_FEE_UNIFIED_DATE:
        return 0.00001
    if board_of(instrument or "") == "BSE":
        return 0.000025
    return 0.00002


def trade_unit(instrument=None):
    return STAR_TRADE_UNIT if board_of(instrument or "") == "STAR" else DEFAULT_TRADE_UNIT


def sellable_quantity(held, requested, instrument=None):
    """Buy lots stay in board units; leftover odd lots may be sold with the last sell."""
    unit = trade_unit(instrument)
    held, requested = int(held), int(requested)
    if requested <= 0 or held <= 0:
        return 0
    qty = min(held, requested)
    if qty == held:
        return held
    return (qty // unit) * unit


def stamp_duty_rate(trade_date):
    """China A-share sell-side stamp duty rate on `trade_date`."""
    return 0.0005 if _to_date(trade_date) >= STAMP_DUTY_HALVED_DATE else 0.001


def rule_snapshot():
    return dict(rule_version=RULE_VERSION, rules=RULE_TABLE,
                commission=dict(kind="broker_assumption", rate=DEFAULT_COMMISSION_RATE,
                                minimum=DEFAULT_MIN_COMMISSION),
                slippage=dict(kind="simulation_assumption", bps=DEFAULT_SLIPPAGE_BPS),
                daily_bar_limits=["queue_position_unknown", "intraday_sequence_unknown",
                                  "open_fill_cannot_use_same_day_close_volume"])


def t1_sellable_shares(lots, trade_date):
    """Return total shares across FIFO `(shares, bought_date)` lots eligible to sell under A-share T+1."""
    day = _to_date(trade_date)
    return sum(int(qty) for qty, bought_date in lots if _to_date(bought_date) < day)


def lot_shares(budget, price, trade_unit=DEFAULT_TRADE_UNIT):
    """Maximum whole-lot share quantity affordable within `budget` at `price`."""
    if budget <= 0 or price <= 0 or trade_unit <= 0:
        return 0
    return int(budget // (price * trade_unit)) * trade_unit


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
    instrument=None,
):
    """Largest whole-lot buy quantity whose notional + fees fits inside `cash`."""
    unit = trade_unit if instrument is None else trade_unit_for(instrument, trade_unit)
    if cash <= min_commission or open_price <= 0:
        return 0
    exec_price, _, _, _ = fill_and_costs(
        "buy", open_price, unit, trade_date,
        high=high, commission_rate=commission_rate,
        min_commission=min_commission, slippage_bps=slippage_bps, instrument=instrument,
    )
    shares = lot_shares(cash / (1.0 + commission_rate), exec_price, unit)
    while shares > 0:
        _, _, _, total_fee = fill_and_costs(
            "buy", open_price, shares, trade_date,
            high=high, commission_rate=commission_rate,
            min_commission=min_commission, slippage_bps=slippage_bps, instrument=instrument,
        )
        if exec_price * shares + total_fee <= cash + 1e-9:
            return shares
        shares -= unit
    return 0


def trade_unit_for(instrument, fallback=DEFAULT_TRADE_UNIT):
    return trade_unit(instrument) if instrument else fallback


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
    instrument=None,
):
    """Compute fill price, commission, stamp duty, transfer fee and total fee.

    Daily bars cannot prove queue position. Slippage is a simulation assumption
    and is capped by the session high/low. Same-day closing volume is not an
    input to the open fill.
    """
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
    transfer = round(notional * transfer_fee_rate(trade_date, instrument), 6) if shares > 0 else 0.0
    total_fee = round(commission + tax + transfer, 6)
    return exec_price, commission, tax, total_fee


def fee_breakdown(side, exec_price, shares, trade_date, instrument=None,
                  commission_rate=DEFAULT_COMMISSION_RATE, min_commission=DEFAULT_MIN_COMMISSION):
    notional = float(exec_price) * int(shares)
    commission = round(max(float(min_commission), notional * float(commission_rate)), 6) if shares > 0 else 0.0
    tax = round(notional * stamp_duty_rate(trade_date), 6) if side == "sell" and shares > 0 else 0.0
    transfer = round(notional * transfer_fee_rate(trade_date, instrument), 6) if shares > 0 else 0.0
    return dict(commission=commission, stamp_duty=tax, transfer_fee=transfer,
                total=round(commission + tax + transfer, 6), rule_version=RULE_VERSION,
                assumptions=dict(commission_rate=commission_rate, min_commission=min_commission))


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
