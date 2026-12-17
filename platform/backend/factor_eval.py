"""Deterministic cross-sectional factor evaluation engine (IC, Rank IC, ICIR, quantiles, turnover).

Supports both real A-share `pit_real` datasets (causally adjusted hfq bars) and
`synthetic_multi` datasets without look-ahead bias or heavy numeric dependencies.
"""
from collections import defaultdict
from datetime import date, timedelta
import math
import random

from pydantic import BaseModel, Field

import datasets as datasets_mod

EVAL_FACTORS = {
    "return_1": "close[t] / close[t-1] - 1",
    "return_3": "close[t] / close[t-3] - 1",
    "return_5": "close[t] / close[t-5] - 1",
    "return_20": "close[t] / close[t-20] - 1",
    "intraday": "close[t] / open[t] - 1",
    "range": "(high[t] - low[t]) / open[t]",
    "volatility_5": "std(return_1[t-4..t])",
    "volume_ratio_5": "volume[t] / mean(volume[t-4..t])",
}


class FactorEvalRequest(BaseModel, extra="forbid"):
    horizon: int = Field(default=1, ge=1, le=20)
    quantiles: int = Field(default=5, ge=2, le=10)


def _synthetic_bars(securities: int, sessions: int, seed: int) -> list[dict]:
    """Deterministic multi-security synthetic OHLCV panel for regression & demo evaluation."""
    rng = random.Random(seed)
    day = date(2024, 1, 2)
    dates = []
    while len(dates) < sessions:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += timedelta(days=1)
    rows = []
    for j in range(securities):
        prev = round(10.0 + j * 3.0 + rng.uniform(0.0, 5.0), 4)
        for i, dt in enumerate(dates):
            opening = prev
            closing = round(max(0.5, opening * (1.0 + rng.uniform(-0.03, 0.03))), 4)
            high = round(max(opening, closing) + rng.uniform(0.0, 0.2), 4)
            low = round(max(0.01, min(opening, closing) - rng.uniform(0.0, 0.2)), 4)
            volume = int(100000 + i * 1000 + rng.randint(0, 999))
            rows.append(dict(
                instrument_id=f"SYNTH_{j}",
                date=dt,
                open=opening,
                high=high,
                low=low,
                close=closing,
                volume=volume,
            ))
            prev = closing
    return rows


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx <= 1e-12 or dy <= 1e-12:
        return None
    return num / (dx * dy)


def _average_ranks(values: list[float]) -> list[float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    return _pearson(_average_ranks(xs), _average_ranks(ys))


def _mean_std(values: list[float]) -> tuple[float | None, float | None]:
    n = len(values)
    if n == 0:
        return None, None
    mean = sum(values) / n
    if n < 2:
        return mean, 0.0
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return mean, math.sqrt(max(0.0, var))


def evaluate_bars(bars: list[dict], horizon: int = 1, quantiles: int = 5) -> dict:
    """Compute cross-sectional IC, Rank IC, ICIR, quantile returns, and top turnover."""
    by_sym: dict[str, dict[str, dict]] = defaultdict(dict)
    all_dates: set[str] = set()
    for b in bars:
        sym = str(b["instrument_id"])
        dt = str(b["date"])[:10]
        close = float(b.get("close") or 0.0)
        opening = float(b.get("open") or 0.0)
        if close <= 0 or opening <= 0:
            continue
        by_sym[sym][dt] = dict(
            open=opening,
            high=float(b.get("high") or close),
            low=float(b.get("low") or close),
            close=close,
            volume=float(b.get("volume") or 0.0),
        )
        all_dates.add(dt)

    dates = sorted(all_dates)
    symbols = sorted(by_sym.keys())
    n_dates = len(dates)
    n_syms = len(symbols)
    effective_q = max(2, min(quantiles, n_syms)) if n_syms >= 2 else 2

    # Compute per-symbol time-series factor values & forward returns strictly aligned to date index.
    factor_panels: dict[str, dict[int, dict[str, float]]] = {name: defaultdict(dict) for name in EVAL_FACTORS}
    fwd_returns: dict[int, dict[str, float]] = defaultdict(dict)

    for sym in symbols:
        series = [by_sym[sym].get(dt) for dt in dates]
        ret1_hist: list[float | None] = [None] * n_dates
        for idx in range(n_dates):
            cur = series[idx]
            if cur is None:
                continue
            c = cur["close"]
            o = cur["open"]
            h = cur["high"]
            l = cur["low"]
            v = cur["volume"]

            # Forward return (strictly future: t -> t + horizon)
            if idx + horizon < n_dates and series[idx + horizon] is not None:
                nxt_c = series[idx + horizon]["close"]
                if c > 0 and nxt_c > 0:
                    fwd_returns[idx][sym] = nxt_c / c - 1.0

            factor_panels["intraday"][idx][sym] = c / o - 1.0
            factor_panels["range"][idx][sym] = (h - l) / o

            if idx >= 1 and series[idx - 1] is not None and series[idx - 1]["close"] > 0:
                r1 = c / series[idx - 1]["close"] - 1.0
                ret1_hist[idx] = r1
                factor_panels["return_1"][idx][sym] = r1
            if idx >= 3 and series[idx - 3] is not None and series[idx - 3]["close"] > 0:
                factor_panels["return_3"][idx][sym] = c / series[idx - 3]["close"] - 1.0
            if idx >= 5 and series[idx - 5] is not None and series[idx - 5]["close"] > 0:
                factor_panels["return_5"][idx][sym] = c / series[idx - 5]["close"] - 1.0
            if idx >= 20 and series[idx - 20] is not None and series[idx - 20]["close"] > 0:
                factor_panels["return_20"][idx][sym] = c / series[idx - 20]["close"] - 1.0

            if idx >= 5:
                recent_r = [ret1_hist[k] for k in range(idx - 4, idx + 1) if ret1_hist[k] is not None]
                if len(recent_r) == 5:
                    _, sd = _mean_std(recent_r)
                    if sd is not None:
                        factor_panels["volatility_5"][idx][sym] = sd

            if idx >= 4:
                recent_v = [series[k]["volume"] for k in range(idx - 4, idx + 1) if series[k] is not None]
                if len(recent_v) == 5:
                    mv = sum(recent_v) / 5.0
                    if mv > 0:
                        factor_panels["volume_ratio_5"][idx][sym] = v / mv

    factor_reports = []
    ic_series = {}

    for fname, formula in EVAL_FACTORS.items():
        panel = factor_panels[fname]
        ics: list[float] = []
        rank_ics: list[float] = []
        series_points: list[dict] = []

        # Non-overlapping rebalance indices for quantile returns & turnover
        q_cum = [1.0] * effective_q
        q_period_rets: list[list[float]] = [[] for _ in range(effective_q)]
        prev_top: set[str] | None = None
        turnovers: list[float] = []
        rebalance_step = max(1, horizon)
        next_rebal = 0

        for idx in range(n_dates):
            f_row = panel.get(idx)
            r_row = fwd_returns.get(idx)
            if not f_row or not r_row:
                continue
            common = sorted(s for s in f_row.keys() if s in r_row)
            if len(common) < 2:
                continue
            xs = [f_row[s] for s in common]
            ys = [r_row[s] for s in common]

            ic = _pearson(xs, ys) if len(common) >= 3 else None
            ric = _spearman(xs, ys) if len(common) >= 3 else None
            if ic is not None and math.isfinite(ic):
                ics.append(ic)
            if ric is not None and math.isfinite(ric):
                rank_ics.append(ric)
            if ic is not None or ric is not None:
                series_points.append(dict(
                    date=dates[idx],
                    ic=round(ic, 6) if ic is not None else None,
                    rank_ic=round(ric, 6) if ric is not None else None,
                    n=len(common),
                ))

            # Quantile bucketing on non-overlapping rebalance dates
            if idx >= next_rebal and len(common) >= effective_q:
                next_rebal = idx + rebalance_step
                ranked = sorted(common, key=lambda s: (f_row[s], s))
                m = len(ranked)
                for q in range(effective_q):
                    lo = (q * m) // effective_q
                    hi = ((q + 1) * m) // effective_q
                    bucket = ranked[lo:hi] if hi > lo else [ranked[min(lo, m - 1)]]
                    avg_ret = sum(r_row[s] for s in bucket) / len(bucket)
                    q_period_rets[q].append(avg_ret)
                    q_cum[q] *= (1.0 + avg_ret)
                    if q == effective_q - 1:
                        cur_top = set(bucket)
                        if prev_top is not None and cur_top:
                            unchanged = len(cur_top & prev_top)
                            turnovers.append(1.0 - unchanged / max(len(cur_top), len(prev_top)))
                        prev_top = cur_top

        ic_mean, ic_std = _mean_std(ics)
        ric_mean, ric_std = _mean_std(rank_ics)
        icir = (ic_mean / ic_std) if (ic_mean is not None and ic_std and ic_std > 1e-12) else None
        ricir = (ric_mean / ric_std) if (ric_mean is not None and ric_std and ric_std > 1e-12) else None

        q_summary = []
        for q in range(effective_q):
            mean_r, _ = _mean_std(q_period_rets[q])
            q_summary.append(dict(
                quantile=f"Q{q + 1}",
                periods=len(q_period_rets[q]),
                mean_return=round(mean_r, 6) if mean_r is not None else None,
                cumulative_return=round(q_cum[q] - 1.0, 6) if q_period_rets[q] else None,
            ))

        ls_ret = None
        if q_summary and q_summary[-1]["cumulative_return"] is not None and q_summary[0]["cumulative_return"] is not None:
            ls_ret = round(q_summary[-1]["cumulative_return"] - q_summary[0]["cumulative_return"], 6)

        mean_to, _ = _mean_std(turnovers)
        factor_reports.append(dict(
            name=fname,
            formula=formula,
            observations=len(ics),
            ic_mean=round(ic_mean, 6) if ic_mean is not None else None,
            ic_std=round(ic_std, 6) if ic_std is not None else None,
            icir=round(icir, 4) if icir is not None else None,
            ic_positive_ratio=round(sum(1 for v in ics if v > 0) / len(ics), 4) if ics else None,
            rank_ic_mean=round(ric_mean, 6) if ric_mean is not None else None,
            rank_ic_std=round(ric_std, 6) if ric_std is not None else None,
            rank_icir=round(ricir, 4) if ricir is not None else None,
            rank_ic_positive_ratio=round(sum(1 for v in rank_ics if v > 0) / len(rank_ics), 4) if rank_ics else None,
            long_short_return=ls_ret,
            top_turnover=round(mean_to, 4) if mean_to is not None else None,
            quantiles=q_summary,
        ))
        ic_series[fname] = series_points[-60:]

    return dict(
        securities=n_syms,
        sessions=n_dates,
        horizon=horizon,
        quantiles=effective_q,
        factors=factor_reports,
        ic_series=ic_series,
    )


def evaluate_dataset(db, space, dataset_id: str, horizon: int = 1, quantiles: int = 5) -> dict:
    """Evaluate all built-in factors on a registered workspace dataset (`pit_real` or `synthetic_multi`)."""
    ds = datasets_mod.get(db, space, dataset_id)
    if ds is None:
        raise ValueError("DATASET_MISSING")
    if ds["kind"] == "pit_real":
        bars = datasets_mod.load_pit_bars_for_training(db, space, ds)
        price_basis = ds["config"].get("price_basis", "hfq")
    else:
        cfg = ds["config"]
        bars = _synthetic_bars(int(cfg["securities"]), int(cfg["sessions"]), int(cfg["seed"]))
        price_basis = "synthetic"
    result = evaluate_bars(bars, horizon=horizon, quantiles=quantiles)
    return dict(
        dataset_id=ds["id"],
        dataset_name=ds["name"],
        kind=ds["kind"],
        synthetic=ds["synthetic"],
        price_basis=price_basis,
        **result,
    )
