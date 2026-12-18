"""Full-market breadth, SW industry sector summary, and gainers/losers/turnover rankings
powered by `pit_lake_engine` (DuckDB + Polars over local PIT Parquet lake).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import math

import pit_lake_engine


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


def _get_sw_lookup():
    import official_market_data as omd

    rows = omd.load_sw_history()
    if not rows:
        try:
            rows = omd.fetch_sw_industry_history()
        except Exception:
            rows = []
    return omd.build_sw_lookup(rows) if rows else None


def lake_overview(as_of: str | date | None = None, top_n: int = 15) -> dict:
    lookup = _get_sw_lookup()
    panel = pit_lake_engine.query_lake_cross_section(as_of=as_of, industry_lookup=lookup)
    return compute_overview(panel["items"], as_of=panel["as_of"], engine=panel["engine"], top_n=top_n)
