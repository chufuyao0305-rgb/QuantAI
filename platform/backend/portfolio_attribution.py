"""Pure portfolio attribution & industry exposure analytics (GAP-21).

- Point-in-time SW Level-1 industry exposure & industry HHI.
- Single-period Brinson-Fachler attribution (Allocation + Selection + Interaction == Active Return).
- Benchmark comparison: cumulative excess return, annualized tracking error, information ratio, beta, alpha.
"""
from collections import defaultdict
from datetime import datetime
import math

import official_market_data as omd

EDGE_TOLERANCE_DAYS = 5  # max calendar-day gap between a window edge and the constituent's first/last close


def _calendar_gap(a: str, b: str) -> int:
    return abs((datetime.strptime(b, "%Y-%m-%d") - datetime.strptime(a, "%Y-%m-%d")).days)


def compute_industry_exposure(weights: dict[str, float], sw_rows: list[dict], as_of: str | None = None) -> dict:
    """Aggregate portfolio weights by point-in-time SW Level-1 industry."""
    active = {s: float(w) for s, w in weights.items() if float(w) > 1e-9}
    if not active:
        return dict(
            status="EMPTY_PORTFOLIO",
            as_of=as_of,
            classified_weight=0.0,
            unclassified_weight=0.0,
            hhi_industry=0.0,
            items=[],
        )
    if not sw_rows:
        return dict(
            status="SW_INDUSTRY_DATA_NOT_SYNCED",
            as_of=as_of,
            classified_weight=0.0,
            unclassified_weight=round(sum(active.values()), 6),
            hhi_industry=None,
            items=[],
        )

    fallback = omd.load_fallback_industries()
    buckets: dict[str, dict] = {}
    classified = 0.0
    unclassified = 0.0
    unclassified_syms: list[str] = []
    for sym, w in sorted(active.items()):
        info = omd.sw_industry_as_of(sw_rows, sym, as_of=as_of)
        if info is None:
            try:
                norm_code = omd.normalize_a_share_code(sym)
            except ValueError:
                norm_code = ""
            # Only fall back for newly listed stocks completely absent from SW history (preserve PIT semantics).
            if norm_code and norm_code in fallback and not any(r.get("code") == norm_code for r in sw_rows):
                fb_name = fallback[norm_code]
                info = dict(
                    l1_code=omd.SW_L1_CODE_BY_NAME.get(fb_name, "FALLBACK"),
                    l1_name=fb_name,
                )
        if info is None:
            unclassified += w
            unclassified_syms.append(sym)
            continue
        classified += w
        l1 = info["l1_code"]
        if l1 not in buckets:
            buckets[l1] = {"l1_code": l1, "l1_name": info["l1_name"], "weight": 0.0, "symbols": []}
        buckets[l1]["weight"] += w
        buckets[l1]["symbols"].append(sym)

    items = sorted(buckets.values(), key=lambda x: (-x["weight"], x["l1_code"]))
    for it in items:
        it["weight"] = round(it["weight"], 6)
    if unclassified > 1e-9:
        items.append({
            "l1_code": "UNCLASSIFIED",
            "l1_name": "未分类",
            "weight": round(unclassified, 6),
            "symbols": unclassified_syms,
        })

    total = classified + unclassified
    hhi = sum((it["weight"] / total) ** 2 for it in items) if total > 1e-12 else 0.0
    return dict(
        status="OK",
        as_of=as_of,
        classified_weight=round(classified, 6),
        unclassified_weight=round(unclassified, 6),
        hhi_industry=round(hhi, 6),
        items=items,
    )


def brinson_attribution(
    port_weights: dict[str, float],
    port_returns: dict[str, float],
    bench_weights: dict[str, float],
    bench_returns: dict[str, float],
    names: dict[str, str] | None = None,
) -> dict:
    """Single-period Brinson-Fachler attribution.

    For each sector i:
      allocation_i  = (w_p,i - w_b,i) * (r_b,i - R_b)
      selection_i   = w_b,i * (r_p,i - r_b,i)
      interaction_i = (w_p,i - w_b,i) * (r_p,i - r_b,i)
    Guarantees: sum(allocation + selection + interaction) == R_p - R_b.
    """
    sectors = sorted(set(port_weights) | set(bench_weights))
    if not sectors:
        return dict(
            portfolio_return=0.0,
            benchmark_return=0.0,
            active_return=0.0,
            allocation_effect=0.0,
            selection_effect=0.0,
            interaction_effect=0.0,
            sectors=[],
        )

    wp = {s: float(port_weights.get(s, 0.0)) for s in sectors}
    wb = {s: float(bench_weights.get(s, 0.0)) for s in sectors}
    rp = {s: float(port_returns.get(s, 0.0)) for s in sectors}
    rb = {s: float(bench_returns.get(s, 0.0)) for s in sectors}

    total_p = sum(wp[s] * rp[s] for s in sectors)
    total_b = sum(wb[s] * rb[s] for s in sectors)

    alloc_sum = select_sum = inter_sum = 0.0
    details = []
    for s in sectors:
        dw = wp[s] - wb[s]
        dr = rp[s] - rb[s]
        alloc = dw * (rb[s] - total_b)
        select = wb[s] * dr
        inter = dw * dr
        alloc_sum += alloc
        select_sum += select
        inter_sum += inter
        details.append({
            "sector_code": s,
            "sector_name": (names or {}).get(s, omd.SW_L1_NAMES.get(s, s)),
            "portfolio_weight": round(wp[s], 6),
            "benchmark_weight": round(wb[s], 6),
            "active_weight": round(dw, 6),
            "portfolio_return": round(rp[s], 6),
            "benchmark_return": round(rb[s], 6),
            "allocation_effect": round(alloc, 6),
            "selection_effect": round(select, 6),
            "interaction_effect": round(inter, 6),
            "total_effect": round(alloc + select + inter, 6),
        })

    details.sort(key=lambda x: -abs(x["total_effect"]))
    return dict(
        portfolio_return=round(total_p, 6),
        benchmark_return=round(total_b, 6),
        active_return=round(total_p - total_b, 6),
        allocation_effect=round(alloc_sum, 6),
        selection_effect=round(select_sum, 6),
        interaction_effect=round(inter_sum, 6),
        sectors=details,
    )


def benchmark_sector_returns(constituents: list[dict], closes: dict[str, dict[str, float]], start: str, end: str) -> dict:
    """Aggregate benchmark constituents into SW L1 sector weights & buy-and-hold sector returns over [start, end].

    constituents: [{code, weight_pct, l1_code, l1_name}]; closes: {code: {date: close}}.
    Constituents without a close on both ends of the window are excluded and weights are renormalized
    over the covered set; `covered_weight_ratio` reports how much of the index that leaves.
    """
    total_w = sum(float(c["weight_pct"]) for c in constituents)
    buckets: dict[str, dict] = {}
    covered_w = 0.0
    covered_wr = 0.0
    excluded: list[str] = []
    for c in constituents:
        series = closes.get(c["code"]) or {}
        dates = sorted(d for d in series if start <= d <= end)
        # A constituent must trade near both window edges; otherwise (new listing, suspension, sync lag)
        # its return would silently cover a shorter period.
        if (len(dates) < 2 or series[dates[0]] <= 0
                or _calendar_gap(start, dates[0]) > EDGE_TOLERANCE_DAYS
                or _calendar_gap(dates[-1], end) > EDGE_TOLERANCE_DAYS):
            excluded.append(c["code"])
            continue
        w = float(c["weight_pct"])
        r = series[dates[-1]] / series[dates[0]] - 1.0
        covered_w += w
        covered_wr += w * r
        bucket = buckets.setdefault(c["l1_code"], {"l1_name": c["l1_name"], "weight": 0.0, "wr": 0.0, "n": 0})
        bucket["weight"] += w
        bucket["wr"] += w * r
        bucket["n"] += 1
    if covered_w <= 1e-12 or total_w <= 1e-12:
        return dict(status="NO_COVERAGE", covered_weight_ratio=0.0, benchmark_return=None,
                    sectors={}, excluded_codes=sorted(excluded))
    sectors = {
        code: {
            "l1_code": code,
            "l1_name": b["l1_name"],
            "weight": b["weight"] / covered_w,
            "return": b["wr"] / b["weight"],
            "constituents": b["n"],
        }
        for code, b in buckets.items()
    }
    return dict(
        status="OK",
        covered_weight_ratio=round(covered_w / total_w, 6),
        benchmark_return=covered_wr / covered_w,
        sectors=sectors,
        excluded_codes=sorted(excluded),
    )


def benchmark_comparison(
    port_daily_returns: dict[str, float],
    bench_daily_returns: dict[str, float],
) -> dict:
    """Align portfolio and benchmark daily returns by date and compute active risk/return metrics."""
    dates = sorted(set(port_daily_returns) & set(bench_daily_returns))
    n = len(dates)
    if n < 2:
        return dict(
            sessions=n,
            start_date=dates[0] if dates else None,
            end_date=dates[-1] if dates else None,
            portfolio_cumulative_return=None,
            benchmark_cumulative_return=None,
            excess_return=None,
            tracking_error_annual=None,
            information_ratio=None,
            beta=None,
            alpha_annual=None,
        )

    pr = [float(port_daily_returns[d]) for d in dates]
    br = [float(bench_daily_returns[d]) for d in dates]
    diff = [p - b for p, b in zip(pr, br)]

    eq_p = 1.0
    eq_b = 1.0
    for p, b in zip(pr, br):
        eq_p *= 1.0 + p
        eq_b *= 1.0 + b
    cum_p = eq_p - 1.0
    cum_b = eq_b - 1.0

    mean_p = sum(pr) / n
    mean_b = sum(br) / n
    mean_d = sum(diff) / n
    var_d = sum((x - mean_d) ** 2 for x in diff) / (n - 1)
    te_daily = math.sqrt(max(0.0, var_d))
    te_ann = te_daily * math.sqrt(252.0)
    ir = (mean_d / te_daily * math.sqrt(252.0)) if te_daily > 1e-12 else None

    var_b = sum((x - mean_b) ** 2 for x in br) / (n - 1)
    cov_pb = sum((p - mean_p) * (b - mean_b) for p, b in zip(pr, br)) / (n - 1)
    beta = (cov_pb / var_b) if var_b > 1e-12 else None
    alpha_ann = ((mean_p - beta * mean_b) * 252.0) if beta is not None else None

    return dict(
        sessions=n,
        start_date=dates[0],
        end_date=dates[-1],
        portfolio_cumulative_return=round(cum_p, 6),
        benchmark_cumulative_return=round(cum_b, 6),
        excess_return=round(cum_p - cum_b, 6),
        tracking_error_annual=round(te_ann, 6),
        information_ratio=round(ir, 4) if ir is not None else None,
        beta=round(beta, 4) if beta is not None else None,
        alpha_annual=round(alpha_ann, 6) if alpha_ann is not None else None,
    )
