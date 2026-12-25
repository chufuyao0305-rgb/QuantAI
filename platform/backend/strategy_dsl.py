"""Declarative multi-condition strategy DSL (no eval/exec) and causal A-share PIT executor."""
from datetime import date
import math
from typing import Literal

from pydantic import BaseModel, Field, field_validator

import cn_market_rules as cn

INDICATORS = (
    "return_1",
    "return_5",
    "return_20",
    "ma_ratio_5_20",
    "rsi_14",
    "volatility_5",
    "volume_ratio_5",
    "pe_ttm",
    "pb_mrq",
    "roe",
    "net_profit_yoy",
    "debt_to_assets",
    "cfo_to_np",
)
RANK_INDICATORS = (
    "return_5", "return_20", "ma_ratio_5_20", "rsi_14",
    "pe_ttm", "pb_mrq", "roe", "net_profit_yoy", "debt_to_assets", "cfo_to_np",
)
OPS = ("gt", "gte", "lt", "lte")


class DslCondition(BaseModel, extra="forbid"):
    indicator: Literal[
        "return_1", "return_5", "return_20", "ma_ratio_5_20",
        "rsi_14", "volatility_5", "volume_ratio_5", "pe_ttm", "pb_mrq",
        "roe", "net_profit_yoy", "debt_to_assets", "cfo_to_np",
    ]
    op: Literal["gt", "gte", "lt", "lte"]
    value: float

    @field_validator("value")
    @classmethod
    def finite_value(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("condition value must be finite")
        return round(float(v), 6)


class DslParams(BaseModel, extra="forbid"):
    entry_logic: Literal["all", "any"] = "all"
    entry_rules: list[DslCondition] = Field(min_length=1, max_length=8)
    exit_rules: list[DslCondition] = Field(default_factory=list, max_length=8)
    rank_by: Literal[
        "return_5", "return_20", "ma_ratio_5_20", "rsi_14",
        "pe_ttm", "pb_mrq", "roe", "net_profit_yoy", "debt_to_assets", "cfo_to_np",
    ] = "return_5"
    rank_order: Literal["desc", "asc"] = "desc"
    top_n: int = Field(default=3, ge=1, le=20, strict=True)
    hold_days: int = Field(default=5, ge=1, le=60, strict=True)
    stop_loss_pct: float | None = Field(default=None, ge=0.01, le=0.5)
    take_profit_pct: float | None = Field(default=None, ge=0.02, le=2.0)
    max_position_weight: float = Field(default=0.5, ge=0.05, le=1.0)
    regime_timing: bool = False


def validate_params(raw: dict) -> dict:
    """Validate declarative DSL params and return canonical JSON-serializable dict."""
    return DslParams(**raw).model_dump(mode="json")


def _compare(lhs: float | None, op: str, rhs: float) -> bool:
    if lhs is None or not math.isfinite(lhs):
        return False
    if op == "gt":
        return lhs > rhs
    if op == "gte":
        return lhs >= rhs
    if op == "lt":
        return lhs < rhs
    if op == "lte":
        return lhs <= rhs
    return False


def _compute_symbol_indicators(
    series: list[dict],
    valuations_by_date: dict[str, dict],
    fundamentals_events: list[dict] | None = None,
) -> list[dict]:
    """Precompute strictly causal per-session indicator dicts for a single instrument."""
    n = len(series)
    closes = [r["close"] for r in series]
    vols = [float(r.get("volume", 0.0)) for r in series]
    ret1 = [None] * n
    for i in range(1, n):
        if closes[i - 1] > 0:
            ret1[i] = closes[i] / closes[i - 1] - 1.0

    out = []
    # Track most recent valuation up to current session date (causal forward-fill).
    sorted_val_dates = sorted(valuations_by_date.keys())
    val_ptr = 0
    latest_val: dict = {}

    # Track strictly PIT quarterly fundamentals by `disclosed_at <= dt` (restatement-safe).
    sorted_fund = sorted(
        [f for f in (fundamentals_events or []) if f.get("disclosed_at") and f.get("report_period")],
        key=lambda f: (str(f["disclosed_at"])[:10], str(f["report_period"])[:10]),
    )
    fund_ptr = 0
    visible_by_rp: dict[str, dict] = {}
    latest_fund: dict = {}

    for i, row in enumerate(series):
        dt = row["date"]
        while val_ptr < len(sorted_val_dates) and sorted_val_dates[val_ptr] <= dt:
            latest_val = valuations_by_date[sorted_val_dates[val_ptr]]
            val_ptr += 1

        fund_dirty = False
        while fund_ptr < len(sorted_fund) and str(sorted_fund[fund_ptr]["disclosed_at"])[:10] <= dt:
            ev = sorted_fund[fund_ptr]
            rp = str(ev["report_period"])[:10]
            prev = visible_by_rp.get(rp)
            if prev is None or str(ev["disclosed_at"])[:10] >= str(prev["disclosed_at"])[:10]:
                visible_by_rp[rp] = ev
                fund_dirty = True
            fund_ptr += 1
        if fund_dirty and visible_by_rp:
            latest_fund = visible_by_rp[max(visible_by_rp.keys())]

        ind: dict[str, float | None] = {k: None for k in INDICATORS}
        ind["return_1"] = ret1[i]
        if i >= 5 and closes[i - 5] > 0:
            ind["return_5"] = closes[i] / closes[i - 5] - 1.0
        if i >= 20 and closes[i - 20] > 0:
            ind["return_20"] = closes[i] / closes[i - 20] - 1.0
        if i >= 19:
            ma5 = sum(closes[i - 4:i + 1]) / 5.0
            ma20 = sum(closes[i - 19:i + 1]) / 20.0
            if ma20 > 0:
                ind["ma_ratio_5_20"] = ma5 / ma20 - 1.0
        if i >= 14:
            gains = 0.0
            losses = 0.0
            for k in range(i - 13, i + 1):
                diff = closes[k] - closes[k - 1]
                if diff >= 0:
                    gains += diff
                else:
                    losses -= diff
            avg_g = gains / 14.0
            avg_l = losses / 14.0
            ind["rsi_14"] = 100.0 if avg_l <= 1e-12 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
        if i >= 5:
            win_r = [ret1[k] for k in range(i - 4, i + 1) if ret1[k] is not None]
            if len(win_r) == 5:
                m = sum(win_r) / 5.0
                ind["volatility_5"] = math.sqrt(max(0.0, sum((x - m) ** 2 for x in win_r) / 4.0))
        if i >= 4:
            mv = sum(vols[i - 4:i + 1]) / 5.0
            if mv > 0:
                ind["volume_ratio_5"] = vols[i] / mv

        for vf in ("pe_ttm", "pb_mrq"):
            raw_v = latest_val.get(vf)
            if raw_v is not None:
                try:
                    fv = float(raw_v)
                    if math.isfinite(fv) and fv > 0:
                        ind[vf] = fv
                except (ValueError, TypeError):
                    pass

        for ff in ("roe", "net_profit_yoy", "debt_to_assets", "cfo_to_np"):
            raw_f = latest_fund.get(ff)
            if raw_f is not None:
                try:
                    fv = float(raw_f)
                    if math.isfinite(fv):
                        ind[ff] = fv
                except (ValueError, TypeError):
                    pass
        out.append(ind)
    return out


def _matches(indicators: dict, rules: list[dict], logic: str) -> bool:
    if not rules:
        return False
    checks = [_compare(indicators.get(r["indicator"]), r["op"], float(r["value"])) for r in rules]
    return all(checks) if logic == "all" else any(checks)


def run_dsl(
    strategy: dict,
    dataset: dict,
    initial_cash: float = 100000.0,
    *,
    regime_timing_schedule: dict[str, float] | None = None,
):
    """Execute a declarative DSL strategy under A-share PIT rules (causal signals at t-1, open fills at t)."""
    import pit_backtest

    params = validate_params(strategy["params"])
    rows, price_basis = pit_backtest.prepare_bars(dataset)
    st_flags = pit_backtest._st_lookup(dataset)

    by_instrument: dict[str, list[dict]] = {}
    for row in rows:
        by_instrument.setdefault(row["instrument_id"], []).append(dict(row))
    ordered_symbols = sorted(by_instrument.keys())
    for sym in ordered_symbols:
        by_instrument[sym].sort(key=lambda r: r["date"])

    val_map: dict[str, dict[str, dict]] = {sym: {} for sym in ordered_symbols}
    for v in dataset.get("valuations") or []:
        sym = v.get("instrument") or v.get("instrument_id")
        dt = str(v.get("date") or "")[:10]
        if sym in val_map and dt:
            val_map[sym][dt] = v

    fund_map: dict[str, list[dict]] = {sym: [] for sym in ordered_symbols}
    for f in dataset.get("fundamentals") or []:
        sym = f.get("instrument") or f.get("instrument_id")
        if sym in fund_map and f.get("disclosed_at") and f.get("report_period"):
            fund_map[sym].append(f)

    indicators_by_sym = {
        sym: _compute_symbol_indicators(by_instrument[sym], val_map[sym], fund_map[sym])
        for sym in ordered_symbols
    }
    by_day = {
        sym: {r["date"]: (idx, r) for idx, r in enumerate(by_instrument[sym])}
        for sym in ordered_symbols
    }
    days = sorted({r["date"] for r in rows})

    import backtest_engine_unified

    kernel = backtest_engine_unified.CNBacktestKernel(ordered_symbols, initial_cash, st_flags)
    since_rebalance = params["hold_days"]

    timing_sched: dict[str, float] = {}
    if params.get("regime_timing"):
        if regime_timing_schedule is not None:
            timing_sched = {str(k)[:10]: max(0.0, min(0.95, float(v))) for k, v in regime_timing_schedule.items()}
        else:
            import market_regime
            timing_sched = market_regime.build_slow_timing_schedule(days)

    for day_idx, day in enumerate(days):
        prev_day = days[day_idx - 1] if day_idx > 0 else None
        # 1. Check stop-loss / take-profit / exit_rules using strictly prior close (index - 1)
        forced_exits: set[str] = set()
        eligible_today = pit_backtest.members_on(dataset, day)
        for sym in ordered_symbols:
            if kernel.held(sym) <= 0:
                continue
            if eligible_today is not None and sym not in eligible_today:
                forced_exits.add(sym)
                continue
            entry = by_day[sym].get(day)
            if entry is None:
                continue
            idx, _ = entry
            if idx < 1:
                continue
            prev_ind = indicators_by_sym[sym][idx - 1]
            prev_close = by_instrument[sym][idx - 1]["close"]
            avg_cost = kernel.avg_cost(sym)
            if params["exit_rules"] and _matches(prev_ind, params["exit_rules"], "any"):
                forced_exits.add(sym)
            elif avg_cost and avg_cost > 0:
                ret = prev_close / avg_cost - 1.0
                if params["stop_loss_pct"] is not None and ret <= -params["stop_loss_pct"]:
                    forced_exits.add(sym)
                elif params["take_profit_pct"] is not None and ret >= params["take_profit_pct"]:
                    forced_exits.add(sym)

        for sym in sorted(forced_exits):
            entry = by_day[sym].get(day)
            if entry is None:
                continue
            idx, bar = entry
            sig_at = by_instrument[sym][idx - 1]["date"] + "T15:00:00+08:00" if idx > 0 else None
            kernel.try_sell(sym, kernel.held(sym), bar, day, signal_at=sig_at)

        # 2. Periodic rebalance on hold_days cadence using causal t-1 entry_rules & rank_by
        if since_rebalance >= params["hold_days"]:
            eligible: list[tuple[float, str, str]] = []
            for sym in ordered_symbols:
                entry = by_day[sym].get(day)
                if entry is None:
                    continue
                if eligible_today is not None and sym not in eligible_today:
                    continue
                idx, _ = entry
                if idx < 1:
                    continue
                prev_ind = indicators_by_sym[sym][idx - 1]
                if not _matches(prev_ind, params["entry_rules"], params["entry_logic"]):
                    continue
                rank_val = prev_ind.get(params["rank_by"])
                if rank_val is None:
                    rank_val = prev_ind.get("return_1")
                if rank_val is None:
                    rank_val = 0.0
                eligible.append((float(rank_val), sym, by_instrument[sym][idx - 1]["date"]))

            reverse = params["rank_order"] == "desc"
            eligible.sort(key=lambda item: (-item[0] if reverse else item[0], item[1]))
            gross_cap = timing_sched.get(prev_day, 0.95) if (params.get("regime_timing") and prev_day) else 0.95
            selected = [] if gross_cap <= 0.0 else eligible[: params["top_n"]]
            target_set = {sym for _, sym, _ in selected}
            sig_dates = {sym: s_date for _, sym, s_date in selected}

            # Sell positions not in target_set first (net rebalance)
            for sym in ordered_symbols:
                if sym in target_set or kernel.held(sym) <= 0:
                    continue
                entry = by_day[sym].get(day)
                if entry is None:
                    continue
                idx, bar = entry
                sig_at = by_instrument[sym][idx - 1]["date"] + "T15:00:00+08:00" if idx > 0 else None
                kernel.try_sell(sym, kernel.held(sym), bar, day, signal_at=sig_at)

            # Trim overweight retained holdings & buy/top-up selected names up to capped equal weight
            if selected:
                est_equity = kernel.cash + sum(
                    kernel.held(s) * (by_day[s][day][1]["open"] if day in by_day[s] else kernel.last_close.get(s, 0.0))
                    for s in ordered_symbols if kernel.held(s) > 0
                )
                per_weight = min(params["max_position_weight"], gross_cap / len(selected))
                target_budget = est_equity * per_weight
                if params.get("regime_timing") and gross_cap < 0.95:
                    for _, sym, _ in selected:
                        held_q = kernel.held(sym)
                        if held_q <= 0:
                            continue
                        bar = by_day[sym][day][1]
                        open_px = bar["open"]
                        if open_px <= 0:
                            continue
                        excess_val = held_q * open_px - target_budget
                        trim_shares = (int(excess_val // open_px) // 100) * 100
                        if trim_shares >= 100:
                            kernel.try_sell(
                                sym, trim_shares, bar, day,
                                signal_at=sig_dates[sym] + "T15:00:00+08:00",
                            )
                for _, sym, _ in selected:
                    bar = by_day[sym][day][1]
                    cur_val = kernel.held(sym) * bar["open"]
                    add_budget = min(kernel.cash, max(0.0, target_budget - cur_val))
                    if add_budget <= 0:
                        continue
                    kernel.try_buy(
                        sym, bar, day,
                        budget_cap=add_budget,
                        signal_at=sig_dates[sym] + "T15:00:00+08:00",
                    )
            since_rebalance = 1
        else:
            since_rebalance += 1

        # 3. Mark-to-last-close valuation
        today_bars = {sym: by_day[sym][day][1] for sym in ordered_symbols if day in by_day[sym]}
        kernel.mark_to_market(today_bars, day)

    return kernel.orders, kernel.equity, kernel.cash, kernel.blocked, price_basis
