"""Unified strategy evaluation for daily signals, deployments and research scans.

Selection rules match the executable strategy definition:
- close_momentum: positive lookback return, ranked descending
- valuation_value: positive valuation field, ranked ascending (cheap first)
- dsl_rules: entry_rules + rank_by, with valuations and PIT fundamentals

Callers pass either a lake/PIT cross-section or per-instrument bar series.
This module does not place orders.
"""
from __future__ import annotations

from datetime import date, timedelta

import strategy_dsl


def default_top_n(strategy: dict) -> int:
    params = strategy.get("params") or {}
    kind = strategy.get("kind")
    if kind == "close_momentum":
        return 10
    fallback = 1 if kind == "valuation_value" else 3
    try:
        value = int(params.get("top_n") or fallback)
    except (TypeError, ValueError):
        value = fallback
    cap = 20 if kind in ("valuation_value", "dsl_rules") else 50
    return max(1, min(cap, value))


def hold_days(strategy: dict) -> int:
    params = strategy.get("params") or {}
    if strategy.get("kind") not in ("valuation_value", "dsl_rules"):
        return 1
    try:
        value = int(params.get("hold_days") or 5)
    except (TypeError, ValueError):
        value = 1
    return max(1, min(60, value))


def resolve_top_n(strategy: dict, override: int | None) -> tuple[int, str]:
    if override is None:
        return default_top_n(strategy), "strategy"
    return max(1, min(50, int(override))), "override"


def _finite(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def select_from_rows(strategy: dict, rows: list[dict], top_n: int) -> list[dict]:
    """Rank a cross-section. Each row needs instrument_id and indicator fields."""
    kind = strategy["kind"]
    params = strategy.get("params") or {}
    picked: list[tuple[float, str, dict]] = []

    if kind == "dsl_rules":
        validated = strategy_dsl.validate_params(params)
        reverse = validated["rank_order"] == "desc"
        rank_by = validated["rank_by"]
        for row in rows:
            if not strategy_dsl._matches(row, validated["entry_rules"], validated["entry_logic"]):
                continue
            score = _finite(row.get(rank_by))
            if score is None:
                continue
            picked.append((score, str(row["instrument_id"]), row))
        picked.sort(key=lambda item: (item[0], item[1]), reverse=reverse)
        return [
            dict(instrument_id=sym, score=round(score, 6), reason=f"dsl:{validated['entry_logic']}:rank={rank_by}", row=row)
            for score, sym, row in picked[:top_n]
        ]

    if kind == "valuation_value":
        from strategies import valuation_params
        cleaned = valuation_params(params)
        field = cleaned["field"]
        for row in rows:
            score = _finite(row.get(field))
            if score is None or score <= 0:
                continue
            picked.append((score, str(row["instrument_id"]), row))
        picked.sort(key=lambda item: (item[0], item[1]))
        return [
            dict(instrument_id=sym, score=round(score, 6), reason=f"valuation:{field}_asc", row=row)
            for score, sym, row in picked[:top_n]
        ]

    if kind == "close_momentum":
        window = max(1, int(params.get("window", 5)))
        ret_key = f"return_{window}" if window in (1, 5, 20) else None
        for row in rows:
            score = _finite(row.get(ret_key) if ret_key else row.get("return_5"))
            if score is None or score <= 0:
                continue
            picked.append((score, str(row["instrument_id"]), row))
        picked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [
            dict(instrument_id=sym, score=round(score, 6), reason=f"momentum:{window}d", row=row)
            for score, sym, row in picked[:top_n]
        ]

    raise ValueError("STRATEGY_TYPE_MISMATCH")


def _series_rows(
    bars_by_inst: dict[str, list[dict]],
    val_by_inst: dict[str, dict[str, dict]],
    fund_by_inst: dict[str, list[dict]],
    *,
    skip_flags: dict[str, dict] | None = None,
) -> list[dict]:
    rows = []
    skip_flags = skip_flags or {}
    for sym in sorted(bars_by_inst):
        series = bars_by_inst[sym]
        if len(series) < 2:
            continue
        meta = skip_flags.get(sym) or {}
        last = series[-1]
        if meta.get("is_st") or meta.get("suspended") or last.get("is_st") or last.get("suspended"):
            continue
        inds = strategy_dsl._compute_symbol_indicators(
            series, val_by_inst.get(sym, {}), fund_by_inst.get(sym, [])
        )
        latest = dict(inds[-1])
        latest["instrument_id"] = sym
        latest["close"] = last.get("raw_close", last.get("close"))
        latest["name"] = meta.get("name") or last.get("name")
        latest["industry"] = meta.get("industry")
        rows.append(latest)
    return rows


def select_from_series(
    strategy: dict,
    bars_by_inst: dict[str, list[dict]],
    val_by_inst: dict[str, dict[str, dict]] | None = None,
    fund_by_inst: dict[str, list[dict]] | None = None,
    *,
    top_n: int,
    skip_flags: dict[str, dict] | None = None,
) -> list[dict]:
    rows = _series_rows(
        bars_by_inst,
        val_by_inst or {},
        fund_by_inst or {},
        skip_flags=skip_flags,
    )
    if strategy["kind"] == "valuation_value":
        from strategies import valuation_params
        field = valuation_params(strategy.get("params") or {})["field"]
        rebuilt = []
        for row in rows:
            series = bars_by_inst[row["instrument_id"]]
            day = str(series[-1].get("date") or "")[:10]
            vals = (val_by_inst or {}).get(row["instrument_id"]) or {}
            snapshot = vals.get(day)
            if snapshot is None:
                prior = [d for d in vals if d <= day]
                snapshot = vals[max(prior)] if prior else {}
            if snapshot.get("is_st") or snapshot.get("trading", True) is False:
                continue
            item = dict(row)
            item[field] = snapshot.get(field)
            rebuilt.append(item)
        return select_from_rows(strategy, rebuilt, top_n)

    if strategy["kind"] == "close_momentum":
        window = max(1, int((strategy.get("params") or {}).get("window", 5)))
        rebuilt = []
        for row in rows:
            series = bars_by_inst[row["instrument_id"]]
            if len(series) <= window:
                continue
            prev_c = _finite(series[-1 - window].get("close"))
            cur_c = _finite(series[-1].get("close"))
            if prev_c and cur_c and prev_c > 0:
                item = dict(row)
                item[f"return_{window}" if window in (1, 5, 20) else "return_5"] = cur_c / prev_c - 1.0
                if window not in (1, 5, 20):
                    item["return_5"] = cur_c / prev_c - 1.0
                    item["_momentum_score"] = cur_c / prev_c - 1.0
                rebuilt.append(item)
        if window not in (1, 5, 20):
            picked = []
            for row in rebuilt:
                score = _finite(row.get("_momentum_score"))
                if score is None or score <= 0:
                    continue
                picked.append((score, row["instrument_id"], row))
            picked.sort(key=lambda item: (item[0], item[1]), reverse=True)
            return [
                dict(instrument_id=sym, score=round(score, 6), reason=f"momentum:{window}d", row=row)
                for score, sym, row in picked[:top_n]
            ]
        rows = rebuilt
    return select_from_rows(strategy, rows, top_n)


def bars_maps_from_dataset(dataset: dict) -> tuple[dict, dict, dict]:
    bars_by_inst: dict[str, list[dict]] = {}
    bars = dataset.get("bars") or []
    st_flags: dict = {}
    if isinstance(dataset.get("universe"), dict) and bars and "volume_shares" in bars[0]:
        import pit_backtest
        bars = pit_backtest.bars_for_strategy(dataset)
        st_flags = pit_backtest._st_lookup(dataset)
    for bar in bars:
        sym = bar.get("instrument_id") or bar.get("instrument")
        if not sym:
            continue
        bars_by_inst.setdefault(sym, []).append(dict(
            date=str(bar["date"])[:10],
            open=float(bar["open"]),
            high=float(bar.get("high", bar["open"])),
            low=float(bar.get("low", bar["open"])),
            close=float(bar["close"]),
            raw_close=float(bar.get("raw_close", bar["close"])),
            volume=float(bar.get("volume", bar.get("volume_shares", 0.0)) or 0.0),
            is_st=bool(bar.get("is_st")) or st_flags.get((sym, str(bar["date"])[:10]), False),
            suspended=bool(bar.get("suspended")),
        ))
    for series in bars_by_inst.values():
        series.sort(key=lambda row: row["date"])

    val_by_inst: dict[str, dict[str, dict]] = {}
    for item in dataset.get("valuations") or []:
        sym = item.get("instrument") or item.get("instrument_id")
        day = str(item.get("date") or "")[:10]
        if sym and day:
            val_by_inst.setdefault(sym, {})[day] = item

    fund_by_inst: dict[str, list[dict]] = {}
    for item in dataset.get("fundamentals") or []:
        sym = item.get("instrument") or item.get("instrument_id")
        if sym and item.get("disclosed_at") and item.get("report_period"):
            fund_by_inst.setdefault(sym, []).append(item)
    return bars_by_inst, val_by_inst, fund_by_inst


def session_gap(dates: list[str], previous: str, current: str) -> int:
    previous, current = str(previous)[:10], str(current)[:10]
    if current <= previous:
        return 0
    ordered = sorted({str(day)[:10] for day in dates})
    gap = sum(1 for day in ordered if previous < day <= current)
    tail = max(previous, ordered[-1]) if ordered else previous
    if tail < current:
        start, end = date.fromisoformat(tail), date.fromisoformat(current)
        gap += sum(1 for i in range(1, (end - start).days + 1) if (start + timedelta(days=i)).weekday() < 5)
    return gap


def exit_reason(strategy: dict, indicators: dict | None, close, entry_close) -> str | None:
    """DSL forced exit for a held name, mirroring strategy_dsl.run_dsl."""
    if strategy.get("kind") != "dsl_rules":
        return None
    params = strategy.get("params") or {}
    rules = params.get("exit_rules") or []
    if rules and indicators is not None:
        cleaned = {r["indicator"]: _finite(indicators.get(r["indicator"])) for r in rules}
        if strategy_dsl._matches(cleaned, rules, "any"):
            return "exit_rule"
    now, basis = _finite(close), _finite(entry_close)
    if now is None or not basis or basis <= 0:
        return None
    ret = now / basis - 1.0
    stop, take = params.get("stop_loss_pct"), params.get("take_profit_pct")
    if stop is not None and ret <= -float(stop):
        return "stop_loss"
    if take is not None and ret >= float(take):
        return "take_profit"
    return None


def load_eval_dataset(as_of: str, universe_size: int, symbols: list[str] | None = None) -> dict:
    import pit_backtest
    end_dt = date.fromisoformat(as_of[:10])
    start_dt = end_dt - timedelta(days=110)
    return pit_backtest.load_from_lake(
        start_dt.isoformat(),
        end_dt.isoformat(),
        symbols=symbols,
        universe_size=universe_size,
    )
