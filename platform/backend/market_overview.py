"""Full-market breadth, SW industry sector summary, and gainers/losers/turnover rankings
powered by `pit_lake_engine` (DuckDB + Polars over local PIT Parquet lake).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import math

import os
import threading
import time
import pit_lake_engine

_CACHE_TTL = float(os.environ.get("QUANTAI_OVERVIEW_CACHE_TTL_SEC", "3600"))
_SW_TTL = 3600.0
_CACHE_MAX_TOP_N = 50
_lock = threading.Lock()
_sw_cache: tuple[float, object] | None = None
_overview_cache: dict[tuple, tuple[float, dict]] = {}


def invalidate_overview_cache() -> None:
    with _lock:
        _overview_cache.clear()
    try:
        import market_regime
        market_regime.clear_cache()
    except Exception:
        pass


def compute_overview(items: list[dict], *, as_of: str, engine: str, top_n: int = 15) -> dict:
    """Aggregate cross-sectional snapshot rows into breadth, sector summary, and leaderboards."""
    active = [r for r in items if not r.get("suspended")]
    returns = [float(r["return_1"]) for r in active if r.get("return_1") is not None and math.isfinite(float(r["return_1"]))]
    advancers = sum(1 for x in returns if x > 1e-6)
    decliners = sum(1 for x in returns if x < -1e-6)
    unchanged = len(returns) - advancers - decliners
    gain_over_5 = sum(1 for x in returns if x >= 0.05)
    loss_over_5 = sum(1 for x in returns if x <= -0.05)
    avg_ret = round(sum(returns) / len(returns), 6) if returns else None
    total_turnover = round(sum(float(r["turnover"]) for r in active if r.get("turnover") is not None), 2)

    # Sector aggregation
    by_sector: dict[str, list[dict]] = defaultdict(list)
    for r in active:
        by_sector[str(r.get("industry") or "UNKNOWN")].append(r)

    sectors = []
    for ind, grp in by_sector.items():
        r1s = [float(x["return_1"]) for x in grp if x.get("return_1") is not None]
        r20s = [float(x["return_20"]) for x in grp if x.get("return_20") is not None]
        turn = sum(float(x["turnover"]) for x in grp if x.get("turnover") is not None)
        adv = sum(1 for x in r1s if x > 1e-6)
        dec = sum(1 for x in r1s if x < -1e-6)
        ranked = [x for x in grp if x.get("return_1") is not None]
        leader = max(ranked, key=lambda x: float(x["return_1"])) if ranked else None
        sectors.append(dict(
            industry=ind,
            count=len(grp),
            advancers=adv,
            decliners=dec,
            avg_return_1=round(sum(r1s) / len(r1s), 6) if r1s else None,
            avg_return_20=round(sum(r20s) / len(r20s), 6) if r20s else None,
            total_turnover=round(turn, 2),
            leader=dict(
                instrument_id=leader["instrument_id"],
                name=leader.get("name") or "",
                return_1=leader["return_1"],
                close=leader.get("close"),
            ) if leader else None,
        ))
    sectors.sort(key=lambda s: (-(s["avg_return_1"] if s["avg_return_1"] is not None else -999.0), s["industry"]))

    def _slim(r: dict) -> dict:
        return dict(
            instrument_id=r["instrument_id"],
            name=r.get("name") or "",
            exchange=r.get("exchange"),
            industry=r.get("industry") or "UNKNOWN",
            trade_date=r.get("trade_date"),
            close=r.get("close"),
            return_1=r.get("return_1"),
            return_20=r.get("return_20"),
            volume=r.get("volume"),
            turnover=r.get("turnover"),
            pe_ttm=r.get("pe_ttm"),
            is_st=bool(r.get("is_st")),
        )

    with_ret = [r for r in active if r.get("return_1") is not None]
    with_turn = [r for r in active if r.get("turnover") is not None]

    top_gainers = [_slim(r) for r in sorted(with_ret, key=lambda x: (-float(x["return_1"]), x["instrument_id"]))[:top_n]]
    top_losers = [_slim(r) for r in sorted(with_ret, key=lambda x: (float(x["return_1"]), x["instrument_id"]))[:top_n]]
    top_turnover = [_slim(r) for r in sorted(with_turn, key=lambda x: (-float(x["turnover"]), x["instrument_id"]))[:top_n]]

    return dict(
        engine=engine,
        as_of=as_of,
        breadth=dict(
            total_scanned=len(items),
            active_count=len(active),
            suspended_count=len(items) - len(active),
            advancers=advancers,
            decliners=decliners,
            unchanged=unchanged,
            gain_over_5pct=gain_over_5,
            loss_over_5pct=loss_over_5,
            avg_return_1=avg_ret,
            total_turnover=total_turnover,
        ),
        sectors=sectors,
        top_gainers=top_gainers,
        top_losers=top_losers,
        top_turnover=top_turnover,
    )


def clear_cache() -> None:
    global _sw_cache
    with _lock:
        _sw_cache = None
        _overview_cache.clear()
    try:
        import market_regime
        market_regime.clear_cache()
    except Exception:
        pass


def _get_sw_lookup():
    global _sw_cache
    now = time.monotonic()
    with _lock:
        if _sw_cache is not None and (now - _sw_cache[0]) < _SW_TTL:
            return _sw_cache[1]
    import official_market_data as omd

    lookup = omd.get_cached_industry_lookup()
    if lookup is None:
        try:
            omd.fetch_sw_industry_history()
            lookup = omd.get_cached_industry_lookup()
        except Exception:
            lookup = None
    if lookup is not None:
        with _lock:
            _sw_cache = (time.monotonic(), lookup)
    return lookup


def _slice_overview(result: dict, top_n: int) -> dict:
    n = max(1, int(top_n))
    return dict(
        result,
        top_gainers=result["top_gainers"][:n],
        top_losers=result["top_losers"][:n],
        top_turnover=result["top_turnover"][:n],
    )


def lake_overview(as_of: str | date | None = None, top_n: int = 15) -> dict:
    import pit_lake

    root = pit_lake.lake_root()
    sig = pit_lake_engine._lake_signature(root)
    as_of_key = as_of.isoformat() if isinstance(as_of, date) else (str(as_of)[:10] if as_of else None)
    req_top_n = max(1, int(top_n))
    cache_top_n = max(_CACHE_MAX_TOP_N, req_top_n)
    key = (str(root), sig, as_of_key, cache_top_n)
    now = time.monotonic()
    with _lock:
        cached = _overview_cache.get(key)
        if cached is not None and (now - cached[0]) < _CACHE_TTL:
            return _slice_overview(cached[1], req_top_n)
    lookup = _get_sw_lookup()
    with _lock:
        cached = _overview_cache.get(key)
        if cached is not None and (time.monotonic() - cached[0]) < _CACHE_TTL:
            return _slice_overview(cached[1], req_top_n)
        panel = pit_lake_engine.query_lake_cross_section(
            as_of=as_of,
            industry_lookup=lookup,
            include_fundamentals=False,
        )
        result = compute_overview(panel["items"], as_of=panel["as_of"], engine=panel["engine"], top_n=cache_top_n)
        if len(_overview_cache) > 64:
            _overview_cache.clear()
        _overview_cache[key] = (time.monotonic(), result)
        return _slice_overview(result, req_top_n)
