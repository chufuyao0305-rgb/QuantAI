"""Portfolio risk analytics: volatility, VaR/CVaR, concentration (HHI), risk contributions, correlation matrix."""
from collections import defaultdict
import math

import official_constituents as oc
import official_market_data as omd
import paper
import portfolio_attribution as pa
import portfolios
import portfolio_optimize as po


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = min(len(xs), len(ys))
    if n < 2:
        return None
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    dx = math.sqrt(sum((xs[i] - mx) ** 2 for i in range(n)))
    dy = math.sqrt(sum((ys[i] - my) ** 2 for i in range(n)))
    if dx <= 1e-12 or dy <= 1e-12:
        return None
    return max(-1.0, min(1.0, num / (dx * dy)))


def _cov(xs: list[float], ys: list[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 2:
        return 0.0
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    return sum((xs[i] - mx) * (ys[i] - my) for i in range(n)) / (n - 1)


ANNUALIZE_MIN_RETURNS = 20


def _load_price_history(db, space, user, account: dict) -> tuple[dict[str, dict[str, float]], str]:
    """Load bound paper snapshot closes up to the account as_of, using the account price basis."""
    row = paper.get(db, space, user, account["id"])
    snap = row.snapshot
    as_of = str(account.get("as_of") or "")[:10]
    prices: dict[str, dict[str, float]] = defaultdict(dict)
    for bar in snap.get("bars") or []:
        day = str(bar.get("date") or "")[:10]
        if not day or (as_of and day > as_of):
            continue
        close = float(bar.get("close") or 0.0)
        if close > 0:
            prices[bar["instrument_id"]][day] = close
    basis = account.get("price_basis") or snap.get("price_basis") or (
        "synthetic" if account.get("synthetic", True) else "raw"
    )
    return dict(prices), basis


def analyze_weights(prices: dict[str, dict[str, float]], weights: dict[str, float]) -> dict:
    """Compute portfolio volatility, VaR/CVaR, HHI, diversification, risk contributions, correlation matrix."""
    active_syms = sorted(s for s, w in weights.items() if w > 1e-9 and s in prices)
    if not active_syms:
        return dict(
            sessions=0,
            returns=0,
            window_start=None,
            window_end=None,
            annualization_status="NO_WEIGHTS",
            symbols=[],
            metrics=dict(
                annual_return=None, annual_volatility=None, sharpe=None, max_drawdown=None,
                var_95_1d=None, cvar_95_1d=None, var_99_1d=None,
                hhi=0.0, effective_n=0.0, max_weight=0.0, invested_weight=0.0, diversification_ratio=None,
            ),
            risk_contributions=[],
            correlation_matrix=[],
        )

    # Align common dates across active symbols (or union with forward-fill if slight suspension gaps exist).
    all_dates = sorted({d for s in active_syms for d in prices[s].keys()})
    aligned_closes: dict[str, list[float]] = {s: [] for s in active_syms}
    valid_dates: list[str] = []
    last_seen: dict[str, float] = {}
    for dt in all_dates:
        for s in active_syms:
            if dt in prices[s]:
                last_seen[s] = prices[s][dt]
        if all(s in last_seen for s in active_syms):
            valid_dates.append(dt)
            for s in active_syms:
                aligned_closes[s].append(last_seen[s])

    sym_returns: dict[str, list[float]] = {s: [] for s in active_syms}
    for s in active_syms:
        cs = aligned_closes[s]
        for i in range(1, len(cs)):
            sym_returns[s].append(cs[i] / cs[i - 1] - 1.0 if cs[i - 1] > 0 else 0.0)

    n_ret = len(valid_dates) - 1
    w_vec = [float(weights[s]) for s in active_syms]
    invested = sum(w_vec)
    # Normalize weights for concentration metrics if invested > 0
    norm_w = [w / invested for w in w_vec] if invested > 1e-12 else [0.0 for _ in w_vec]
    hhi = sum(w * w for w in norm_w)
    effective_n = (1.0 / hhi) if hhi > 1e-12 else 0.0
    max_weight = max(w_vec) if w_vec else 0.0

    port_rets = [
        sum(w_vec[j] * sym_returns[active_syms[j]][i] for j in range(len(active_syms)))
        for i in range(n_ret)
    ]

    ann_ret = ann_vol = sharpe = max_dd = var95 = cvar95 = var99 = div_ratio = None
    annualization_status = "NO_RETURNS"
    if n_ret >= 2:
        mean_r = sum(port_rets) / n_ret
        var_r = sum((r - mean_r) ** 2 for r in port_rets) / (n_ret - 1)
        daily_vol = math.sqrt(max(0.0, var_r))
        ann_vol = daily_vol * math.sqrt(252.0)

        # Equity curve & max drawdown
        eq = 1.0
        peak = 1.0
        dd_min = 0.0
        for r in port_rets:
            eq *= (1.0 + r)
            if eq > peak:
                peak = eq
            dd = (eq - peak) / peak if peak > 0 else 0.0
            if dd < dd_min:
                dd_min = dd
        max_dd = dd_min
        if n_ret >= ANNUALIZE_MIN_RETURNS:
            annualization_status = "OK"
            ann_ret = (eq ** (252.0 / n_ret) - 1.0) if eq > 0 else -1.0
            sharpe = (mean_r / daily_vol * math.sqrt(252.0)) if daily_vol > 1e-12 else None
        else:
            annualization_status = "INSUFFICIENT_SAMPLE"

        sorted_rets = sorted(port_rets)
        idx95 = max(0, min(n_ret - 1, int(math.floor(0.05 * n_ret))))
        idx99 = max(0, min(n_ret - 1, int(math.floor(0.01 * n_ret))))
        var95 = -sorted_rets[idx95]
        var99 = -sorted_rets[idx99]
        tail95 = sorted_rets[: idx95 + 1]
        cvar95 = -(sum(tail95) / len(tail95)) if tail95 else var95

    # Covariance matrix, correlation matrix, and marginal/component risk contributions
    k = len(active_syms)
    cov_mat = [[_cov(sym_returns[active_syms[i]], sym_returns[active_syms[j]]) for j in range(k)] for i in range(k)]
    port_var = sum(w_vec[i] * cov_mat[i][j] * w_vec[j] for i in range(k) for j in range(k))
    port_vol_daily = math.sqrt(max(0.0, port_var))

    indiv_vols = [math.sqrt(max(0.0, cov_mat[i][i])) for i in range(k)]
    weighted_indiv_vol = sum(w_vec[i] * indiv_vols[i] for i in range(k))
    if port_vol_daily > 1e-12 and weighted_indiv_vol > 0:
        div_ratio = weighted_indiv_vol / port_vol_daily

    risk_contribs = []
    for i, sym in enumerate(active_syms):
        marg = sum(cov_mat[i][j] * w_vec[j] for j in range(k)) / port_vol_daily if port_vol_daily > 1e-12 else 0.0
        comp = w_vec[i] * marg
        pct = (comp / port_vol_daily) if port_vol_daily > 1e-12 else 0.0
        risk_contribs.append(dict(
            instrument=sym,
            weight=round(w_vec[i], 6),
            annual_volatility=round(indiv_vols[i] * math.sqrt(252.0), 6) if n_ret >= 2 else None,
            risk_contribution_pct=round(pct, 6),
        ))

    corr_matrix = []
    for i, sym_i in enumerate(active_syms):
        row_vals = {}
        for j, sym_j in enumerate(active_syms):
            if i == j:
                row_vals[sym_j] = 1.0
            else:
                c = _pearson(sym_returns[sym_i], sym_returns[sym_j])
                row_vals[sym_j] = round(c, 4) if c is not None else None
        corr_matrix.append(dict(instrument=sym_i, correlations=row_vals))

    return dict(
        sessions=len(valid_dates),
        returns=n_ret,
        window_start=valid_dates[0] if valid_dates else None,
        window_end=valid_dates[-1] if valid_dates else None,
        annualization_status=annualization_status,
        symbols=active_syms,
        metrics=dict(
            annual_return=round(ann_ret, 6) if ann_ret is not None else None,
            annual_volatility=round(ann_vol, 6) if ann_vol is not None else None,
            sharpe=round(sharpe, 4) if sharpe is not None else None,
            max_drawdown=round(max_dd, 6) if max_dd is not None else None,
            var_95_1d=round(var95, 6) if var95 is not None else None,
            cvar_95_1d=round(cvar95, 6) if cvar95 is not None else None,
            var_99_1d=round(var99, 6) if var99 is not None else None,
            hhi=round(hhi, 6),
            effective_n=round(effective_n, 2),
            max_weight=round(max_weight, 6),
            invested_weight=round(invested, 6),
            diversification_ratio=round(div_ratio, 4) if div_ratio is not None else None,
        ),
        risk_contributions=risk_contribs,
        correlation_matrix=corr_matrix,
    )


def _holding_weights(account: dict) -> dict[str, float]:
    equity = float(account.get("equity") or 0.0)
    if equity <= 0:
        return {}
    return {
        p["instrument"]: float(p["market_value"]) / equity
        for p in account.get("holdings") or account.get("positions") or []
        if float(p.get("market_value") or 0.0) > 0
    }


def _target_weights(db, space, user, info) -> dict[str, float]:
    if not info.get("latest_target_id"):
        return {}
    latest_target = portfolios.target(db, space, user, info["latest_target_id"])
    return {k: float(v) for k, v in latest_target["config"]["weights"].items() if float(v) > 0}


def _book_view(account: dict) -> dict:
    equity = float(account.get("equity") or 0.0)
    cash = float(account.get("cash") or 0.0)
    holdings = []
    for row in account.get("holdings") or []:
        mv = float(row.get("market_value") or 0.0)
        holdings.append(dict(
            instrument=row["instrument"],
            quantity=row.get("quantity"),
            market_value=row.get("market_value"),
            weight=round(mv / equity, 6) if equity > 0 else 0.0,
        ))
    return dict(
        as_of=account.get("as_of"),
        session=account.get("session"),
        mode=account.get("mode"),
        equity=account.get("equity"),
        cash=account.get("cash"),
        available_cash=account.get("available_cash"),
        cash_weight=round(cash / equity, 6) if equity > 0 else 1.0,
        holdings=holdings,
    )


def _drift(target: dict[str, float], holdings: dict[str, float], cash_weight: float, target_cash: float | None) -> list[dict]:
    names = sorted(set(target) | set(holdings))
    rows = [
        dict(
            instrument=name,
            target_weight=round(target.get(name, 0.0), 6),
            holding_weight=round(holdings.get(name, 0.0), 6),
            delta=round(holdings.get(name, 0.0) - target.get(name, 0.0), 6),
        )
        for name in names
    ]
    if target_cash is not None:
        rows.append(dict(
            instrument="CASH",
            target_weight=round(target_cash, 6),
            holding_weight=round(cash_weight, 6),
            delta=round(cash_weight - target_cash, 6),
        ))
    return rows


def _resolve_weights(db, space, user, info, account, prices) -> tuple[str, dict[str, float]]:
    """Prefer live holdings; otherwise use the latest target. Do not invent equal weights."""
    held = _holding_weights(account)
    if held:
        return "holdings", held
    target = _target_weights(db, space, user, info)
    if target:
        return "target", target
    return "none", {}


def _research_weights(db, space, user, info, account) -> tuple[str, dict[str, float]]:
    """Optimization stays on the research target when one exists."""
    target = _target_weights(db, space, user, info)
    if target:
        return "target", target
    held = _holding_weights(account)
    if held:
        return "holdings", held
    return "none", {}


def analyze_portfolio(db, space, user, portfolio_id) -> dict:
    """Compute risk analytics for a workspace portfolio using holdings, with target analytics alongside."""
    info = portfolios.describe(db, space, user, portfolio_id)
    account = paper.read(db, space, user, info["account_id"])
    prices, price_basis = _load_price_history(db, space, user, account)
    book = _book_view(account)
    holding_w = _holding_weights(account)
    target_w = _target_weights(db, space, user, info)
    weight_source, weights = _resolve_weights(db, space, user, info, account, prices)

    analysis = analyze_weights(prices, weights)
    as_of = str(account.get("as_of") or "")[:10] or analysis.get("window_end")
    sw_rows = omd.load_sw_history()
    target_cash = None
    if info.get("latest_target_id"):
        latest = portfolios.target(db, space, user, info["latest_target_id"])
        target_cash = float(latest["config"].get("cash_weight") or 0.0)
    target_analysis = analyze_weights(prices, target_w) if target_w else None
    holdings_analysis = analyze_weights(prices, holding_w) if holding_w else None
    return dict(
        portfolio_id=info["id"],
        portfolio_name=info["name"],
        account_id=account["id"],
        account_name=account.get("name"),
        synthetic=bool(account.get("synthetic", True)),
        price_basis=price_basis,
        as_of=as_of,
        weight_source=weight_source,
        book=book,
        target_weights={k: round(v, 6) for k, v in target_w.items()},
        holding_weights={k: round(v, 6) for k, v in holding_w.items()},
        drift=_drift(target_w, holding_w, book["cash_weight"], target_cash),
        industry_exposure=pa.compute_industry_exposure(weights, sw_rows, as_of=as_of),
        target_industry_exposure=pa.compute_industry_exposure(target_w, sw_rows, as_of=as_of) if target_w else None,
        holdings_analysis=holdings_analysis,
        target_analysis=target_analysis,
        **analysis,
    )


OPTIMIZE_MIN_SESSIONS = 30
OPTIMIZE_METHODS = ("risk_parity", "min_variance")


def _returns_by_symbol(prices, symbols):
    """Daily returns on dates where every symbol has a close (same alignment as analyze_weights)."""
    all_dates = sorted({d for s in symbols for d in prices[s]})
    last_seen: dict[str, float] = {}
    closes: dict[str, list[float]] = {s: [] for s in symbols}
    for dt in all_dates:
        for s in symbols:
            if dt in prices[s]:
                last_seen[s] = prices[s][dt]
        if all(s in last_seen for s in symbols):
            for s in symbols:
                closes[s].append(last_seen[s])
    return {s: [cs[i] / cs[i - 1] - 1.0 if cs[i - 1] > 0 else 0.0 for i in range(1, len(cs))]
            for s, cs in closes.items()}


def optimize_weights(prices, weights, method, max_weight) -> dict:
    """Compare current weights with a risk-parity or capped minimum-variance proposal (suggestions only)."""
    if method not in OPTIMIZE_METHODS:
        raise ValueError("PORTFOLIO_OPTIMIZE_METHOD_INVALID")
    symbols = sorted(s for s, w in weights.items() if w > 1e-9 and s in prices)
    if len(symbols) < 2:
        raise ValueError("PORTFOLIO_NEEDS_TWO_ASSETS")
    returns = _returns_by_symbol(prices, symbols)
    sessions = len(returns[symbols[0]])
    if sessions < OPTIMIZE_MIN_SESSIONS:
        raise ValueError("PORTFOLIO_HISTORY_TOO_SHORT")
    cov = [[_cov(returns[a], returns[b]) for b in symbols] for a in symbols]
    total = sum(weights[s] for s in symbols)
    current = [weights[s] / total for s in symbols]
    if method == "risk_parity":
        proposed = po.risk_budget_weights(cov)
        cap = float(max_weight)
        if cap < 1 and max(proposed) > cap + 1e-12:
            try:
                proposed = po.project_capped_simplex(proposed, cap)
            except ValueError as error:
                raise ValueError("PORTFOLIO_WEIGHT_LIMIT") from error
    else:
        try:
            proposed = po.mean_variance_weights(cov, max_weight=max_weight)
        except ValueError as error:
            raise ValueError("PORTFOLIO_WEIGHT_LIMIT") from error

    annualize = math.sqrt(252.0)

    def describe(w):
        return dict(
            weights={s: round(x, 6) for s, x in zip(symbols, w)},
            annual_volatility=round(po.portfolio_volatility(w, cov) * annualize, 6),
            risk_contributions={s: round(x, 6) for s, x in zip(symbols, po.risk_contributions(w, cov))},
            max_weight=round(max(w), 6),
        )

    return dict(
        method=method,
        symbols=symbols,
        sessions=sessions,
        max_weight_limit=max_weight,
        current=describe(current),
        proposed=describe(proposed),
        suggested_weights={s: round(x, 6) for s, x in zip(symbols, proposed)},
    )


def optimize_portfolio(db, space, user, portfolio_id, method, max_weight) -> dict:
    info = portfolios.describe(db, space, user, portfolio_id)
    account = paper.read(db, space, user, info["account_id"])
    prices, price_basis = _load_price_history(db, space, user, account)
    weight_source, weights = _research_weights(db, space, user, info, account)
    if weight_source == "none":
        raise ValueError("PORTFOLIO_NO_TARGETS")
    result = optimize_weights(prices, weights, method, max_weight)
    return dict(
        portfolio_id=info["id"],
        account_id=account["id"],
        synthetic=bool(account.get("synthetic", True)),
        price_basis=price_basis,
        as_of=account.get("as_of"),
        weight_source=weight_source,
        **result,
    )


def _portfolio_daily_returns(prices: dict[str, dict[str, float]], weights: dict[str, float]) -> tuple[dict[str, float], dict[str, float], list[str]]:
    """Compute portfolio daily return series and per-symbol cumulative returns on aligned dates."""
    active = sorted(s for s, w in weights.items() if w > 1e-9 and s in prices)
    if not active:
        return {}, {}, []
    all_dates = sorted({d for s in active for d in prices[s]})
    last_seen: dict[str, float] = {}
    valid_dates: list[str] = []
    closes: dict[str, list[float]] = {s: [] for s in active}
    for dt in all_dates:
        for s in active:
            if dt in prices[s]:
                last_seen[s] = prices[s][dt]
        if all(s in last_seen for s in active):
            valid_dates.append(dt)
            for s in active:
                closes[s].append(last_seen[s])
    if len(valid_dates) < 2:
        return {}, {}, valid_dates
    total_w = sum(weights[s] for s in active)
    norm_w = {s: weights[s] / total_w for s in active} if total_w > 1e-12 else {s: 0.0 for s in active}
    daily: dict[str, float] = {}
    for i in range(1, len(valid_dates)):
        daily[valid_dates[i]] = sum(
            norm_w[s] * (closes[s][i] / closes[s][i - 1] - 1.0 if closes[s][i - 1] > 0 else 0.0)
            for s in active
        )
    cum_by_sym = {
        s: (closes[s][-1] / closes[s][0] - 1.0 if closes[s][0] > 0 else 0.0)
        for s in active
    }
    return daily, cum_by_sym, valid_dates


BRINSON_MIN_COVERAGE = 0.9  # share of index weight whose constituent closes must be synced


def _brinson_for(exposure: dict, weights: dict, cum_by_sym: dict, agg: dict) -> dict:
    """Brinson-Fachler on SW L1 sectors. The portfolio side is normalized over its invested part,
    the same convention as the excess-return comparison."""
    port_w: dict[str, float] = {}
    port_r: dict[str, float] = {}
    names: dict[str, str] = {}
    invested = sum(weights.get(s, 0.0) for item in exposure["items"] for s in item["symbols"])
    for item in exposure["items"]:
        sec = item["l1_code"]
        names[sec] = item["l1_name"]
        sw = sum(weights.get(s, 0.0) for s in item["symbols"])
        port_w[sec] = sw / invested if invested > 1e-12 else 0.0
        port_r[sec] = (
            sum(weights.get(s, 0.0) * cum_by_sym.get(s, 0.0) for s in item["symbols"]) / sw
            if sw > 1e-12 else 0.0
        )
    bench_w = {sec: v["weight"] for sec, v in agg["sectors"].items()}
    bench_r = {sec: v["return"] for sec, v in agg["sectors"].items()}
    for sec, v in agg["sectors"].items():
        names.setdefault(sec, v["l1_name"])
    # Sector missing on one side: zero allocation (benchmark side) or zero selection (portfolio side).
    for sec in set(port_w) | set(bench_w):
        if sec not in bench_r:
            bench_r[sec] = agg["benchmark_return"]
        if sec not in port_r:
            port_r[sec] = bench_r[sec]
    return pa.brinson_attribution(port_w, port_r, bench_w, bench_r, names=names)


def _brinson_block(exposure: dict, weights: dict, cum_by_sym: dict, code: str, valid_dates: list[str],
                   comparison: dict) -> tuple[dict | None, str, dict | None]:
    """Return (brinson, status, benchmark_sector_meta). Fails closed with a status code instead of guessing."""
    snapshot_dates = oc.list_weight_snapshots(code)
    if not snapshot_dates:
        return None, "BENCHMARK_SECTOR_DATA_NOT_SYNCED", None
    if len(valid_dates) < 2:
        return None, "PORTFOLIO_HISTORY_TOO_SHORT", None
    first, last = valid_dates[0], valid_dates[-1]
    # A snapshot is effective from its weight_date close; a window must start on/after it and must not run
    # past the next snapshot (the holdings change there). Earlier or crossing windows fail closed.
    snapshot, following = oc.select_weight_snapshot(code, first)
    if snapshot is None:
        return None, "BENCHMARK_WEIGHTS_NOT_EFFECTIVE", None
    if following is not None and last >= following:
        return None, "BENCHMARK_WEIGHTS_CROSS_SNAPSHOT", None
    closes_doc = oc.load_benchmark_closes(code)
    if (closes_doc.get("synced_through") or "") < last:
        return None, "BENCHMARK_CLOSES_NOT_SYNCED_TO_WINDOW_END", None
    if exposure["status"] != "OK":
        return None, "PORTFOLIO_INDUSTRY_NOT_AVAILABLE", None
    agg = pa.benchmark_sector_returns(snapshot["constituents"], closes_doc.get("closes") or {}, first, last)
    if agg["status"] != "OK" or agg["covered_weight_ratio"] < BRINSON_MIN_COVERAGE:
        return None, "BENCHMARK_SECTOR_COVERAGE_LOW", None
    brinson = _brinson_for(exposure, weights, cum_by_sym, agg)
    cum_index = comparison["benchmark_cumulative_return"]
    meta = dict(
        weight_date=snapshot["weight_date"],
        next_weight_date=following,
        synced_at=snapshot.get("synced_at"),
        closes_synced_through=closes_doc.get("synced_through"),
        window={"start": first, "end": last},
        covered_weight_ratio=agg["covered_weight_ratio"],
        excluded_codes=agg["excluded_codes"],
        benchmark_return_constituents=round(agg["benchmark_return"], 6),
        # Self-check: constituent-weighted return vs the official CSI index return over the same window.
        constituent_index_gap=round(agg["benchmark_return"] - cum_index, 6) if cum_index is not None else None,
        sector_count=len(agg["sectors"]),
    )
    return brinson, "OK", meta


def attribute_portfolio(db, space, user, portfolio_id, benchmark_code: str = "000300", allow_fetch: bool = False) -> dict:
    """Compute benchmark active metrics, PIT SW industry exposure, and Brinson attribution."""
    code = str(benchmark_code).strip().upper()
    if code not in omd.SUPPORTED_BENCHMARKS:
        raise ValueError("PORTFOLIO_BENCHMARK_UNSUPPORTED")
    info = portfolios.describe(db, space, user, portfolio_id)
    account = paper.read(db, space, user, info["account_id"])
    prices, price_basis = _load_price_history(db, space, user, account)
    weight_source, weights = _resolve_weights(db, space, user, info, account, prices)
    port_daily, cum_by_sym, valid_dates = _portfolio_daily_returns(prices, weights)
    as_of = str(account.get("as_of") or "")[:10] or (valid_dates[-1] if valid_dates else None)
    sw_rows = omd.load_sw_history()
    exposure = pa.compute_industry_exposure(weights, sw_rows, as_of=as_of)

    bench_rows = []
    if len(valid_dates) >= 2:
        bench_rows = omd.get_benchmark_daily(code, valid_dates[0], valid_dates[-1], allow_fetch=allow_fetch)

    bench_daily: dict[str, float] = {}
    for i in range(1, len(bench_rows)):
        prev_c = bench_rows[i - 1]["close"]
        curr_c = bench_rows[i]["close"]
        if prev_c > 0:
            bench_daily[bench_rows[i]["date"]] = curr_c / prev_c - 1.0

    comparison = pa.benchmark_comparison(port_daily, bench_daily)
    brinson, brinson_status, benchmark_sector = _brinson_block(exposure, weights, cum_by_sym, code, valid_dates, comparison)
    benchmark_sector_mode = "CSI_CONSTITUENT_SW_L1" if brinson is not None else "NOT_AVAILABLE"

    return dict(
        portfolio_id=info["id"],
        portfolio_name=info["name"],
        account_id=account["id"],
        synthetic=bool(account.get("synthetic", True)),
        price_basis=price_basis,
        as_of=as_of,
        weight_source=weight_source,
        book=_book_view(account),
        window={"start": valid_dates[0], "end": valid_dates[-1]} if valid_dates else None,
        benchmark_code=code,
        benchmark_name=omd.SUPPORTED_BENCHMARKS[code],
        benchmark_status="OK" if len(bench_rows) >= 2 else "BENCHMARK_DATA_NOT_SYNCED",
        benchmark_sector_mode=benchmark_sector_mode,
        industry_exposure=exposure,
        benchmark_comparison=comparison,
        brinson=brinson,
        brinson_status=brinson_status,
        benchmark_sector=benchmark_sector,
    )
