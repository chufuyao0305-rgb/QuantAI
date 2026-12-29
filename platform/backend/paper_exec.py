"""A-share paper execution helpers: raw prices, corporate actions, slippage, limit bands."""
from decimal import Decimal, ROUND_HALF_UP
from collections import defaultdict

import cn_market_rules

D = Decimal
SHARE_RATIO_TOL = 0.02
FACTOR_EPS = 0.001


def money(value):
    return D(str(value)).quantize(D(".000001"), rounding=ROUND_HALF_UP)


def classify_action(ratio, prev_raw_close):
    """Split a factor jump into integer share multiplier and/or cash dividend per old share."""
    ratio = float(ratio)
    prev = float(prev_raw_close or 0)
    if ratio <= 1 + FACTOR_EPS or prev <= 0:
        return 1.0, 0.0
    nearest = round(ratio)
    if nearest >= 2 and abs(ratio - nearest) <= SHARE_RATIO_TOL:
        return float(nearest), 0.0
    cash = prev * (1.0 - 1.0 / ratio)
    return 1.0, max(0.0, cash)


def infer_corporate_actions(bars):
    """Infer ex-date actions from causal adj_factor changes on raw bars."""
    by_inst = defaultdict(list)
    for bar in bars:
        by_inst[bar["instrument_id"]].append(bar)
    events = []
    for inst, series in by_inst.items():
        series = sorted(series, key=lambda b: b["date"])
        prev = None
        for bar in series:
            factor = float(bar.get("adj_factor") or 1.0)
            raw_close = float(bar.get("raw_close") or bar.get("close") or 0)
            if prev is not None:
                prev_factor = float(prev.get("adj_factor") or 1.0)
                if prev_factor > 0 and abs(factor / prev_factor - 1.0) > FACTOR_EPS:
                    share_mult, cash_ps = classify_action(factor / prev_factor, prev.get("raw_close") or prev.get("close"))
                    if share_mult != 1.0 or cash_ps > 0:
                        events.append(dict(
                            instrument=inst, date=bar["date"], share_mult=share_mult,
                            cash_ps=round(cash_ps, 6), ratio=round(factor / prev_factor, 6),
                        ))
            prev = dict(bar, raw_close=raw_close, adj_factor=factor)
    events.sort(key=lambda e: (e["date"], e["instrument"]))
    return events


def attach_adj_factors(dataset, bars):
    """Preserve causal hfq factors on raw paper bars for corporate-action inference."""
    factors_map = (dataset.get("manifest") or {}).get("adjust_factors") or {}
    lake = {}
    for raw in dataset.get("bars") or []:
        inst = raw.get("instrument") or raw.get("instrument_id")
        if inst and raw.get("adj_factor") is not None:
            lake[(inst, str(raw["date"])[:10])] = float(raw["adj_factor"] or 1.0)
    out = []
    for bar in bars:
        item = dict(bar)
        inst = item.get("instrument_id") or item.get("instrument")
        day = str(item["date"])[:10]
        factor = lake.get((inst, day))
        if factor is None:
            series = (factors_map.get(inst) or {}).get("hfq") or []
            chosen = 1.0
            for point in sorted(series, key=lambda p: str(p.get("date") or "")):
                if str(point.get("date") or "")[:10] <= day and float(point.get("factor") or 0) > 0:
                    chosen = float(point["factor"])
            factor = chosen
        item["adj_factor"] = float(factor or 1.0)
        item["raw_open"] = float(item.get("raw_open", item["open"]))
        item["raw_high"] = float(item.get("raw_high", item["high"]))
        item["raw_low"] = float(item.get("raw_low", item["low"]))
        item["raw_close"] = float(item.get("raw_close", item["close"]))
        out.append(item)
    return out


def limit_band(instrument, day, prev_close, is_st=False):
    ratio = cn_market_rules.price_limit_ratio(instrument, day, is_st=is_st)
    prev = float(prev_close)
    return round(prev * (1.0 - ratio), 2), round(prev * (1.0 + ratio), 2)


def apply_slippage(side, price, bar, limit_price, slippage_bps):
    slip = D(str(slippage_bps or 0)) / D(10000)
    px = D(str(price))
    if slip > 0:
        px = px * (1 + slip) if side == "buy" else px * (1 - slip)
    low = D(str(bar["low"]))
    high = D(str(bar["high"]))
    if high > 0:
        px = min(px, high)
    if low > 0:
        px = max(px, low)
    limit = D(str(limit_price))
    if side == "buy":
        px = min(px, limit)
    else:
        px = max(px, limit)
    return money(px)


def rule_slippage_bps(config, snapshot):
    if snapshot.get("synthetic", True):
        return 0
    if "slippage_bps" in config:
        return float(config["slippage_bps"])
    if config.get("matching_version") == "paper-cn-v2":
        return float(cn_market_rules.DEFAULT_SLIPPAGE_BPS)
    return 0.0


def sell_first(config):
    return config.get("matching_version") == "paper-cn-v2"


def audit_hash(snapshot):
    if snapshot.get("audit_binding") == "source":
        return snapshot["source_sha256"]
    return None
