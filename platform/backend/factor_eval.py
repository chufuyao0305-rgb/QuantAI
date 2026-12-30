"""Deterministic cross-sectional factor evaluation engine (IC, Rank IC, ICIR, quantiles, turnover).

Supports both real A-share `pit_real` datasets (causally adjusted hfq bars) and
`synthetic_multi` datasets without look-ahead bias or heavy numeric dependencies.
"""
from collections import defaultdict
from datetime import date, timedelta
import math
import random

from pydantic import BaseModel, Field, FiniteFloat, model_validator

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

FUNDAMENTAL_FACTORS = {
    "roe_pit": "PIT 最新已披露 ROE (disclosed_at <= t)",
    "np_yoy_pit": "PIT 最新已披露净利同比 (disclosed_at <= t)",
    "debt_inv_pit": "PIT 低杠杆质量 1 - debt_to_assets (disclosed_at <= t)",
    "ep_ttm_pit": "PIT 盈利收益率 eps_ttm / close[t] (disclosed_at <= t)",
}


class CapPoint(BaseModel, extra='forbid'):
    instrument_id: str = Field(min_length=1, max_length=64)
    date: date
    market_cap: FiniteFloat = Field(gt=0)


class FactorEvalRequest(BaseModel, extra="forbid"):
    horizon: int = Field(default=1, ge=1, le=20)
    quantiles: int = Field(default=5, ge=2, le=10)
    weights: dict[str, FiniteFloat] = Field(default_factory=dict, max_length=8)
    industry: bool = False
    size: bool = False
    caps: list[CapPoint] = Field(default_factory=list, max_length=50000)

    @model_validator(mode='after')
    def check_inputs(self):
        if self.weights and (len(self.weights) < 2 or any(
                k not in EVAL_FACTORS or not 0.0001 <= abs(v) <= 100 for k, v in self.weights.items())):
            raise ValueError('INVALID_FACTOR_WEIGHTS')
        if self.size != bool(self.caps) or len({(r.date, r.instrument_id) for r in self.caps}) != len(self.caps):
            raise ValueError('INVALID_CAP_HISTORY')
        return self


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


def _residuals(values, groups, sizes):
    # Remove group means from both the factor and log cap before fitting a common slope.
    buckets = defaultdict(list)
    for sym in values:
        if groups is not None and sym not in groups or sizes is not None and sym not in sizes:
            continue
        buckets[groups[sym] if groups is not None else 'all'].append(sym)
    y, x = {}, {}
    for members in buckets.values():
        if len(members) < 2:
            continue
        avg = sum(values[s] for s in members) / len(members)
        y.update({s: values[s] - avg for s in members})
        if sizes is not None:
            center = sum(sizes[s] for s in members) / len(members)
            x.update({s: sizes[s] - center for s in members})
    if len(y) < 3 or len(y) - sum(len(g) >= 2 for g in buckets.values()) - int(sizes is not None) < 2:
        return {}
    if sizes is not None:
        denom = sum(v*v for v in x.values())
        if denom <= 1e-12:
            return {}
        slope = sum(x[s]*y[s] for s in y) / denom
        y = {s: y[s] - slope*x[s] for s in y}
    return y if max(y.values()) - min(y.values()) > 1e-12 else {}


def freeze_composite(db, space, dataset, options):
    weights = options.weights
    warmup = max({'intraday':0, 'range':0, 'return_1':1, 'return_3':3, 'return_5':5,
                  'return_20':20, 'volatility_5':5, 'volume_ratio_5':4}[k] for k in weights)
    config = dict(weights=weights, warmup=warmup, industry=options.industry, size=options.size)
    if options.industry or options.size:
        if dataset['synthetic']:
            raise ValueError('NEUTRALIZATION_REQUIRES_PIT')
        bars = datasets_mod.load_pit_bars_for_training(db, space, dataset)
        config['frozen'] = evaluate_bars(bars, options=options, composite_only=True)
        if not config['frozen']:
            raise ValueError('INSUFFICIENT_EXPOSURES')
    return config


def _research_panels(panels, dates, symbols, options, composite_only=False):
    groups = defaultdict(dict)
    sizes = defaultdict(dict)
    if options.industry:
        import official_market_data as omd
        history = defaultdict(list)
        for row in omd.load_sw_history():
            history[row['code']].append(row)
        for sym in symbols:
            try:
                events = history[omd.normalize_a_share_code(sym)]
            except ValueError:
                continue
            for i, day in enumerate(dates):
                info = omd.sw_industry_as_of(events, sym, as_of=day)
                if info and info.get('l1_code'):
                    groups[i][sym] = info['l1_code']
    for point in options.caps:
        sizes[point.date.isoformat()][point.instrument_id] = math.log(point.market_cap)
    if options.industry or options.size:
        for panel in panels.values():
            for i, values in panel.items():
                panel[i] = _residuals(values, groups[i] if options.industry else None,
                                      sizes[dates[i]] if options.size else None)
        if not any(any(panel.values()) for panel in panels.values()):
            raise ValueError('INSUFFICIENT_EXPOSURES')
    weights = options.weights
    if weights:
        combined = {}
        for i in range(len(dates)):
            common = sorted(set.intersection(*(set(panels[k].get(i, {})) for k in weights)))
            if len(common) < 3:
                continue
            scores = [0.] * len(common)
            for name, weight in weights.items():
                values = [panels[name][i][s] for s in common]
                mean, sd = _mean_std(values)
                if not sd or sd < 1e-12:
                    break
                scores = [v + weight*(a-mean)/sd for a, v in zip(values, scores)]
            else:
                scale = sum(abs(w) for w in weights.values())
                if max(scores) - min(scores) > 1e-12:
                    combined[i] = {s: v/scale for s, v in zip(common, scores)}
        panels['composite'] = combined

    if composite_only:
        return {dates[i]: row for i,row in panels['composite'].items()}
    matrix = {}
    for a, left in panels.items():
        matrix[a] = {}
        for b, right in panels.items():
            if b != a and b in matrix:
                matrix[a][b] = matrix[b][a]
                continue
            samples = []
            for i in sorted(left.keys() & right.keys()):
                keys = sorted(left[i].keys() & right[i].keys())
                value = _spearman([left[i][s] for s in keys], [right[i][s] for s in keys])
                if value is not None:
                    samples.append(value)
            matrix[a][b] = dict(mean=round(sum(samples)/len(samples), 6) if samples else None, days=len(samples))
    return matrix


def evaluate_bars(bars: list[dict], horizon: int = 1, quantiles: int = 5, *, options=None, composite_only=False) -> dict:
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

    options = options or FactorEvalRequest()
    correlations = _research_panels(factor_panels, dates, symbols, options, composite_only)
    if composite_only:
        return correlations
    formulas = dict(EVAL_FACTORS)
    if options.weights:
        formulas['composite'] = '(' + ' + '.join(f'{w:g} × z({k})' for k, w in options.weights.items()) + ') / Σ|w|'
    factor_reports = []
    ic_series = {}

    for fname, formula in formulas.items():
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
        ic_series=ic_series, correlations=correlations, weights=options.weights,
        industry=options.industry, size=options.size,
    )


def evaluate_dataset(db, space, dataset_id: str, horizon: int = 1, quantiles: int = 5, *, options=None) -> dict:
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
    result = evaluate_bars(bars, horizon=horizon, quantiles=quantiles, options=options)
    return dict(
        dataset_id=ds["id"],
        dataset_name=ds["name"],
        kind=ds["kind"],
        synthetic=ds["synthetic"],
        price_basis=price_basis,
        **result,
    )


def _attach_pit_fundamental_values(
    dates: list[str],
    syms: list[str],
    by_sym: dict[str, dict[str, dict]],
    fundamental_rows: list[dict],
    factor_values: dict[str, list[dict[str, float]]],
) -> None:
    """Strictly causal PIT injection of quarterly fundamental & valuation factors (disclosed_at <= t)."""
    by_inst: dict[str, list[dict]] = defaultdict(list)
    for r in fundamental_rows or []:
        inst = str(r.get("instrument_id") or r.get("instrument") or "")
        disc = str(r.get("disclosed_at") or "")[:10]
        if inst and len(disc) == 10:
            by_inst[inst].append(r)

    for inst, rows in by_inst.items():
        rows.sort(key=lambda x: (str(x.get("disclosed_at") or "")[:10], str(x.get("report_period") or "")[:10]))

    n_dates = len(dates)
    for sym in syms:
        frows = by_inst.get(sym)
        if not frows:
            continue
        smap = by_sym[sym]
        ptr = 0
        latest: dict | None = None
        for i in range(n_dates):
            dt = dates[i]
            while ptr < len(frows) and str(frows[ptr].get("disclosed_at") or "")[:10] <= dt:
                cand = frows[ptr]
                if latest is None or str(cand.get("report_period") or "") >= str(latest.get("report_period") or ""):
                    latest = cand
                ptr += 1
            if latest is None:
                continue
            bar = smap.get(dt)
            if bar is None:
                continue
            roe = latest.get("roe")
            if roe is not None and math.isfinite(float(roe)):
                factor_values["roe_pit"][i][sym] = float(roe)
            np_yoy = latest.get("net_profit_yoy")
            if np_yoy is not None and math.isfinite(float(np_yoy)):
                factor_values["np_yoy_pit"][i][sym] = float(np_yoy)
            debt = latest.get("debt_to_assets")
            if debt is not None and math.isfinite(float(debt)):
                factor_values["debt_inv_pit"][i][sym] = 1.0 - float(debt)
            eps = latest.get("eps_ttm")
            close = float(bar.get("close") or 0.0)
            if eps is not None and math.isfinite(float(eps)) and close > 0:
                factor_values["ep_ttm_pit"][i][sym] = float(eps) / close


def compute_factor_decay(
    bars: list[dict],
    *,
    horizon: int = 5,
    recent_window: int = 20,
    min_history: int = 30,
    fundamental_rows: list[dict] | None = None,
    include_fundamentals: bool = False,
) -> dict:
    """Monitor rolling Rank IC decay across built-in factors without look-ahead bias.

    Splits each factor's cross-sectional Rank IC series into:
    - baseline window: observations strictly prior to the last `recent_window` dates
    - recent window: the latest `recent_window` observations

    Classifies each factor as `healthy`, `warning`, `decayed`, or `insufficient_data`.
    """
    active_factors: dict[str, str] = dict(EVAL_FACTORS)
    if include_fundamentals:
        active_factors.update(FUNDAMENTAL_FACTORS)

    by_sym: dict[str, dict[str, dict]] = defaultdict(dict)
    all_dates: set[str] = set()
    for b in bars:
        sym = str(b.get("instrument_id") or b.get("instrument") or "")
        dt = str(b.get("date") or "")[:10]
        close = float(b.get("close") or 0.0)
        opening = float(b.get("open") or 0.0)
        if not sym or not dt or close <= 0 or opening <= 0:
            continue
        by_sym[sym][dt] = dict(
            open=opening,
            high=float(b.get("high") or close),
            low=float(b.get("low") or close),
            close=close,
            volume=float(b.get("volume") or b.get("volume_shares") or 0.0),
        )
        all_dates.add(dt)

    dates = sorted(all_dates)
    syms = sorted(by_sym.keys())
    n_dates = len(dates)
    if n_dates <= horizon + 5 or len(syms) < 3:
        return dict(
            as_of=dates[-1] if dates else None,
            securities=len(syms),
            sessions=n_dates,
            horizon=horizon,
            recent_window=recent_window,
            include_fundamentals=bool(include_fundamentals),
            summary=dict(healthy=0, warning=0, decayed=0, insufficient_data=len(active_factors)),
            factors=[
                dict(
                    name=fname,
                    category="fundamental_pit" if fname in FUNDAMENTAL_FACTORS else "price_volume",
                    formula=formula,
                    status="insufficient_data",
                    observations=0,
                )
                for fname, formula in active_factors.items()
            ],
        )

    # Reuse exact feature extraction logic from evaluate_bars
    factor_values: dict[str, list[dict[str, float]]] = {k: [dict() for _ in range(n_dates)] for k in active_factors}
    fwd_returns: list[dict[str, float]] = [dict() for _ in range(n_dates)]

    for sym in syms:
        smap = by_sym[sym]
        closes = [smap[d]["close"] if d in smap else None for d in dates]
        opens = [smap[d]["open"] if d in smap else None for d in dates]
        highs = [smap[d]["high"] if d in smap else None for d in dates]
        lows = [smap[d]["low"] if d in smap else None for d in dates]
        vols = [smap[d]["volume"] if d in smap else None for d in dates]
        ret1: list[float | None] = [None] * n_dates
        for i in range(n_dates):
            c = closes[i]
            o = opens[i]
            if c is None or o is None:
                continue
            if i >= 1 and closes[i - 1]:
                r1 = c / closes[i - 1] - 1.0
                ret1[i] = r1
                factor_values["return_1"][i][sym] = r1
            if i >= 3 and closes[i - 3]:
                factor_values["return_3"][i][sym] = c / closes[i - 3] - 1.0
            if i >= 5 and closes[i - 5]:
                factor_values["return_5"][i][sym] = c / closes[i - 5] - 1.0
            if i >= 20 and closes[i - 20]:
                factor_values["return_20"][i][sym] = c / closes[i - 20] - 1.0
            factor_values["intraday"][i][sym] = c / o - 1.0
            if highs[i] is not None and lows[i] is not None:
                factor_values["range"][i][sym] = (highs[i] - lows[i]) / o
            if i >= 5:
                w_r = [ret1[k] for k in range(i - 4, i + 1) if ret1[k] is not None]
                if len(w_r) >= 4:
                    _, sd = _mean_std(w_r)
                    if sd is not None:
                        factor_values["volatility_5"][i][sym] = sd
                w_v = [vols[k] for k in range(i - 4, i + 1) if vols[k] is not None]
                if len(w_v) >= 4:
                    mv = sum(w_v) / len(w_v)
                    if mv > 0 and vols[i] is not None:
                        factor_values["volume_ratio_5"][i][sym] = vols[i] / mv
            if i + horizon < n_dates and closes[i + horizon] is not None:
                fwd_returns[i][sym] = closes[i + horizon] / c - 1.0

    if include_fundamentals and fundamental_rows:
        _attach_pit_fundamental_values(dates, syms, by_sym, fundamental_rows, factor_values)

    counts = dict(healthy=0, warning=0, decayed=0, insufficient_data=0)
    reports = []
    for fname, formula in active_factors.items():
        cat = "fundamental_pit" if fname in FUNDAMENTAL_FACTORS else "price_volume"
        series: list[tuple[str, float]] = []
        for idx in range(n_dates - horizon):
            f_row = factor_values[fname][idx]
            r_row = fwd_returns[idx]
            common = sorted(set(f_row.keys()) & set(r_row.keys()))
            if len(common) < 3:
                continue
            ric = _spearman([f_row[s] for s in common], [r_row[s] for s in common])
            if ric is not None:
                series.append((dates[idx], ric))

        obs = len(series)
        if obs < max(min_history, recent_window + 5):
            counts["insufficient_data"] += 1
            reports.append(dict(
                name=fname,
                category=cat,
                formula=formula,
                status="insufficient_data",
                observations=obs,
                baseline_rank_ic=None,
                recent_rank_ic=None,
                decay_delta=None,
                sign_flipped=False,
            ))
            continue

        base_vals = [v for _, v in series[:-recent_window]]
        rec_vals = [v for _, v in series[-recent_window:]]
        base_mean, base_std = _mean_std(base_vals)
        rec_mean, rec_std = _mean_std(rec_vals)
        base_icir = (base_mean / base_std) if (base_mean is not None and base_std and base_std > 1e-12) else 0.0
        rec_icir = (rec_mean / rec_std) if (rec_mean is not None and rec_std and rec_std > 1e-12) else 0.0
        assert base_mean is not None and rec_mean is not None

        abs_base = abs(base_mean)
        abs_rec = abs(rec_mean)
        sign_flipped = (abs_base >= 0.01) and (base_mean * rec_mean < 0)
        decay_delta = round(abs_rec - abs_base, 6)
        retention = (abs_rec / abs_base) if abs_base >= 0.005 else 1.0

        if sign_flipped or (abs_base >= 0.015 and retention < 0.3):
            status = "decayed"
        elif (abs_base >= 0.015 and retention < 0.6) or (abs(base_icir) >= 0.2 and abs(rec_icir) < 0.1):
            status = "warning"
        else:
            status = "healthy"
        counts[status] += 1

        reports.append(dict(
            name=fname,
            category=cat,
            formula=formula,
            status=status,
            observations=obs,
            baseline_observations=len(base_vals),
            recent_observations=len(rec_vals),
            baseline_rank_ic=round(base_mean, 6),
            recent_rank_ic=round(rec_mean, 6),
            baseline_icir=round(base_icir, 4),
            recent_icir=round(rec_icir, 4),
            recent_win_rate=round(sum(1 for v in rec_vals if v * (1 if base_mean >= 0 else -1) > 0) / len(rec_vals), 4),
            retention_ratio=round(retention, 4),
            decay_delta=decay_delta,
            sign_flipped=sign_flipped,
            recent_start=series[-recent_window][0],
            recent_end=series[-1][0],
        ))

    reports.sort(key=lambda r: ({"decayed": 0, "warning": 1, "healthy": 2, "insufficient_data": 3}[r["status"]], r["name"]))
    return dict(
        as_of=dates[-1],
        securities=len(syms),
        sessions=n_dates,
        horizon=horizon,
        recent_window=recent_window,
        include_fundamentals=bool(include_fundamentals),
        summary=counts,
        factors=reports,
    )


def evaluate_lake_factor_decay(
    *,
    as_of: str | None = None,
    universe_size: int = 120,
    lookback_days: int = 120,
    recent_window: int = 20,
    horizon: int = 5,
    include_fundamentals: bool = True,
) -> dict:
    """Evaluate rolling factor Rank IC decay directly against the local A-share PIT lake."""
    import pit_backtest
    import pit_fundamentals_lake
    import pit_lake_reference

    ref = pit_lake_reference.load_manifest()
    if not ref:
        raise ValueError("LAKE_REFERENCE_MISSING")
    max_cov = str(ref.get("last_session") or ref.get("max_date") or ref.get("end_date") or "")[:10]
    min_cov = str(ref.get("first_session") or "")[:10]
    cov_end = date.fromisoformat(max_cov) if max_cov else date.today()
    req_end = date.fromisoformat(str(as_of)[:10]) if as_of else cov_end
    end_dt = min(req_end, cov_end)
    eff_sessions = max(int(recent_window) + int(horizon) + 25, min(int(lookback_days), 500))
    start_dt = end_dt - timedelta(days=int(eff_sessions * 1.6) + 15)
    if min_cov:
        start_dt = max(start_dt, date.fromisoformat(min_cov))
    ds = pit_backtest.load_from_lake(
        start_dt,
        end_dt,
        universe_size=max(20, min(int(universe_size), 500)),
    )
    bars = ds.get("bars") or []
    fund_rows: list[dict] = []
    if include_fundamentals and bars:
        syms = {str(b.get("instrument_id") or b.get("instrument") or "") for b in bars}
        syms.discard("")
        if syms:
            try:
                fund_rows = pit_fundamentals_lake.read_range_pit(end_dt.isoformat(), syms)
            except Exception:
                fund_rows = []
    report = compute_factor_decay(
        bars,
        horizon=max(1, min(int(horizon), 20)),
        recent_window=max(5, min(int(recent_window), 60)),
        min_history=max(20, int(recent_window) + 5),
        fundamental_rows=fund_rows,
        include_fundamentals=bool(include_fundamentals),
    )
    report["source"] = "pit_lake"
    report["universe_requested"] = int(universe_size)
    report["fundamental_rows_loaded"] = len(fund_rows)
    return report
