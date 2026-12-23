"""Point-in-time A-share backtest engine on Zhitu / Tencent / Sina / baostock datasets.

Runs `close_momentum` or `valuation_value` with real China A-share rules:
- Causal backward adjustment (`hfq`) from Sina factors when present (zero lookahead), else `raw`
- Listing/delisting survivorship filter
- 100-share board lots (`trade_unit = 100`)
- T+1 settlement (same-session buys cannot be sold until next trading session)
- Board-specific daily price limits (Main ±10%, STAR ±20%, ChiNext ±10%/±20%, ST ±5%, BSE ±30%)
- Historical sell-side stamp duty (0.1% pre-2023-08-28, 0.05% from 2023-08-28),
  commission with minimum 5 CNY ticket fee, and bounded 5 bps slippage
- Suspended holdings marked to last valid close (never zeroed or crashing)
- Full `backtest_metrics` computation and `manifest` for multi-run comparisons
"""
from datetime import date
from hashlib import sha256
import json

from pyarrow import BufferReader
import pyarrow.parquet as pq
from sqlalchemy import text

import backtest_metrics
import cn_market_rules as cn
import snapshots

VALUATION_FIELDS = ("pe_ttm", "pb_mrq", "ps_ttm", "pcf_ncf_ttm")
INITIAL_CASH = 100000.0


def load(db, space, dataset_id):
    row = db.execute(text(
        "SELECT id,version FROM pit_datasets WHERE workspace_id=:space AND id=:id"),
        dict(space=space, id=dataset_id)).first()
    if row is None:
        raise ValueError("PIT_DATASET_MISSING")
    folder = snapshots.ROOT / str(space) / "pit" / str(dataset_id)
    manifest_bytes = (folder / "manifest.json").read_bytes()
    if sha256(manifest_bytes).hexdigest() != row.version:
        raise ValueError("PIT_DATASET_CHANGED")
    manifest = json.loads(manifest_bytes)
    bar_bytes = (folder / "bars.parquet").read_bytes()
    fund_bytes = (folder / "fundamentals.parquet").read_bytes()
    if sha256(bar_bytes).hexdigest() != manifest["files"]["bars"]["sha256"]:
        raise ValueError("PIT_DATASET_CHANGED")
    if sha256(fund_bytes).hexdigest() != manifest["files"]["fundamentals"]["sha256"]:
        raise ValueError("PIT_DATASET_CHANGED")
    bars = pq.read_table(BufferReader(bar_bytes), use_threads=False).to_pylist()
    fundamentals = pq.read_table(BufferReader(fund_bytes), use_threads=False).to_pylist()
    valuations = []
    if "valuations" in manifest["files"]:
        val_bytes = (folder / "valuations.parquet").read_bytes()
        if sha256(val_bytes).hexdigest() != manifest["files"]["valuations"]["sha256"]:
            raise ValueError("PIT_DATASET_CHANGED")
        valuations = pq.read_table(BufferReader(val_bytes), use_threads=False).to_pylist()
    universe = {inst: (date.fromisoformat(d) if d else None)
                for inst, d in manifest["universe"].items()}
    delisting = {inst: (date.fromisoformat(d) if d else None)
                 for inst, d in manifest.get("delisting", {}).items()}
    return dict(bars=bars, fundamentals=fundamentals, valuations=valuations, universe=universe,
                delisting=delisting, manifest=manifest)


def _norm_lake_symbol(raw: str) -> str | None:
    s = (raw or "").strip().upper()
    if not s:
        return None
    if s.startswith("CN:") and len(s.split(":")) == 3:
        return s
    if "." in s:
        code, ex = s.split(".", 1)
        if ex in ("SH", "SZ", "BJ") and code.isdigit():
            return f"CN:{ex}:{code}"
    if s.isdigit() and len(s) == 6:
        if s.startswith(("6", "9")):
            return f"CN:SH:{s}"
        if s.startswith(("4", "8")):
            return f"CN:BJ:{s}"
        return f"CN:SZ:{s}"
    return None


def load_from_lake(
    start_date: str | date,
    end_date: str | date,
    *,
    symbols: list[str] | None = None,
    universe_size: int = 30,
) -> dict:
    """Load a PIT-safe backtest dataset directly from the 5-year TDX PIT lake & derived reference tables."""
    import duckdb
    import pit_lake
    import pit_lake_reference

    ref = pit_lake_reference.load_manifest()
    if not ref:
        raise ValueError("LAKE_REFERENCE_MISSING")
    start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
    end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
    if start > end:
        raise ValueError("INVALID_DATE_RANGE")
    if start < date.fromisoformat(ref["first_session"]) or end > date.fromisoformat(ref["last_session"]):
        raise ValueError("LAKE_EXPORT_OUT_OF_COVERAGE")

    usize = max(1, min(200, int(universe_size or 30)))
    norm_syms = sorted({n for s in (symbols or []) if (n := _norm_lake_symbol(s))})
    day_glob = pit_lake_reference._day_glob()
    ref_dir = pit_lake_reference.reference_dir()
    events_path = str(ref_dir / "adj_events.parquet").replace("\\", "/")
    inst_path = str(ref_dir / "instruments.parquet").replace("\\", "/")
    st_path = str(ref_dir / "status_intervals.parquet").replace("\\", "/")

    con = duckdb.connect()
    try:
        if norm_syms:
            con.execute("CREATE TEMP TABLE sel(inst VARCHAR)")
            con.executemany("INSERT INTO sel VALUES (?)", [(s,) for s in norm_syms])
        else:
            membership = _lake_pit_membership(con, day_glob, start, end, usize)
            members = sorted({row["instrument"] for row in membership})
            if not members:
                raise ValueError("LAKE_BACKTEST_EMPTY_BARS")
            con.execute("CREATE TEMP TABLE sel(inst VARCHAR)")
            con.executemany("INSERT INTO sel VALUES (?)", [(s,) for s in members])

        bar_rows = con.execute(f"""
            SELECT d.instrument_id, CAST(d.date AS VARCHAR) AS date,
                   d.open, d.high, d.low, d.close, d.volume, d.amount,
                   coalesce(e.hfq_factor, 1.0) AS adj_factor
            FROM (
                SELECT instrument_id, CAST(date AS DATE) AS date, open, high, low, close, volume, amount
                FROM read_parquet('{day_glob}', union_by_name=true)
                WHERE CAST(date AS DATE) BETWEEN DATE '{start}' AND DATE '{end}'
                  AND open > 0 AND close > 0
            ) d
            JOIN sel ON sel.inst = d.instrument_id
            ASOF LEFT JOIN read_parquet('{events_path}') e
              ON d.instrument_id = e.instrument_id AND d.date >= e.ex_date
            ORDER BY d.instrument_id, d.date
        """).fetchall()

        inst_rows = con.execute(f"""
            SELECT i.instrument_id, i.ipo_date, i.delisted, i.last_date
            FROM read_parquet('{inst_path}') i
            JOIN sel ON sel.inst = i.instrument_id
        """).fetchall()

        st_rows = con.execute(f"""
            SELECT s.instrument_id, CAST(s.start_date AS VARCHAR), CAST(s.end_date AS VARCHAR)
            FROM read_parquet('{st_path}') s
            JOIN sel ON sel.inst = s.instrument_id
            WHERE s.start_date <= DATE '{end}' AND s.end_date >= DATE '{start}'
        """).fetchall()
    finally:
        con.close()

    if not bar_rows:
        raise ValueError("LAKE_BACKTEST_EMPTY_BARS")

    bars = [
        dict(
            instrument=r[0],
            date=str(r[1])[:10],
            open=float(r[2]),
            high=float(r[3]),
            low=float(r[4]),
            close=float(r[5]),
            volume=float(r[6] or 0.0),
            volume_shares=float(r[6] or 0.0),
            amount=float(r[7] or 0.0),
            adj_factor=float(r[8] or 1.0),
        )
        for r in bar_rows
    ]

    universe: dict[str, date | None] = {}
    delisting: dict[str, date | None] = {}
    for inst_id, ipo, is_delisted, last_sess in inst_rows:
        universe[inst_id] = date.fromisoformat(str(ipo)[:10]) if ipo else None
        if is_delisted and last_sess:
            delisting[inst_id] = date.fromisoformat(str(last_sess)[:10])
    for b in bars:
        universe.setdefault(b["instrument"], None)

    st_by_inst: dict[str, list[tuple[str, str]]] = {}
    for inst_id, s_start, s_end in st_rows:
        st_by_inst.setdefault(inst_id, []).append((str(s_start)[:10], str(s_end)[:10]))

    valuations: list[dict] = []
    val_dir = pit_lake.lake_root() / "valuations"
    val_files = sorted(val_dir.glob("_snapshot_val_*.parquet")) if val_dir.exists() else []
    val_by_key: dict[tuple[str, str], dict] = {}
    if val_files:
        vcon = duckdb.connect()
        try:
            vglob = str(val_dir / "_snapshot_val_*.parquet").replace("\\", "/")
            vrows = vcon.execute(f"""
                SELECT instrument_id, CAST(date AS VARCHAR), pe_ttm, pb_mrq
                FROM read_parquet('{vglob}', union_by_name=true)
                WHERE CAST(date AS DATE) <= DATE '{end}'
            """).fetchall()
            selected_set = set(universe)
            for inst_id, vdate, pe, pb in vrows:
                if inst_id in selected_set:
                    val_by_key[(inst_id, str(vdate)[:10])] = dict(pe_ttm=pe, pb_mrq=pb)
        except Exception:
            pass
        finally:
            vcon.close()

    for b in bars:
        inst_id, d = b["instrument"], b["date"]
        is_st = any(a <= d <= z for a, z in st_by_inst.get(inst_id, ()))
        v = val_by_key.get((inst_id, d))
        if is_st or v:
            valuations.append(dict(
                instrument=inst_id,
                date=d,
                is_st=is_st,
                pe_ttm=v["pe_ttm"] if v else None,
                pb_mrq=v["pb_mrq"] if v else None,
            ))

    if norm_syms:
        membership = [
            dict(instrument=inst, start=start.isoformat(), end=end.isoformat())
            for inst in sorted(universe)
        ]
        universe_rule = "explicit_symbols"
    else:
        universe_rule = "pit_monthly_trailing_amount"
    manifest = dict(
        source="pit_lake_tdx",
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        instrument_count=len(universe),
        valuation_source="pit_lake_snapshot_val" if val_by_key else "pit_lake_status_intervals",
        restrictions=list(ref.get("restrictions") or ["scraped_public_unlicensed", "personal_only"]),
        reference_built_at=ref.get("built_at"),
        universe_rule=universe_rule,
        universe_size=usize if not norm_syms else len(universe),
    )
    return dict(
        bars=bars,
        fundamentals=[],
        valuations=valuations,
        universe=universe,
        delisting=delisting,
        membership=membership,
        manifest=manifest,
    )


def _lake_pit_membership(con, day_glob, start, end, universe_size, liquidity_window=60, min_history=40):
    """Month-end liquidity membership. Ranking on month-end m uses only sessions <= m.

    Membership chosen at m applies from the next session through the next month-end.
    """
    sessions = [r[0] for r in con.execute(f"""
        SELECT DISTINCT CAST(date AS DATE)
        FROM read_parquet('{day_glob}', union_by_name=true)
        WHERE CAST(date AS DATE) <= DATE '{end}' AND open > 0 AND close > 0
        ORDER BY 1
    """).fetchall()]
    if not sessions:
        return []
    month_ends = [
        s for i, s in enumerate(sessions)
        if i + 1 == len(sessions) or sessions[i + 1].month != s.month or sessions[i + 1].year != s.year
    ]
    next_session = {sessions[i]: sessions[i + 1] for i in range(len(sessions) - 1)}
    # Decision dates whose following holding period can overlap the backtest window.
    decisions = [m for m in month_ends if m in next_session and next_session[m] <= end and (m < start or next_session[m] >= start)]
    if not decisions:
        # No completed month-end before the window: decide on the last session strictly before start.
        prior = [s for s in sessions if s < start]
        if not prior:
            return []
        decisions = [prior[-1]]
        next_session = dict(next_session)
        next_session[prior[-1]] = start if start in sessions else next((s for s in sessions if s >= start), None)
        if next_session[prior[-1]] is None:
            return []

    con.execute(f"""
        CREATE TEMP TABLE liq AS
        SELECT instrument_id AS inst, CAST(date AS DATE) AS d, CAST(name AS VARCHAR) AS name,
               avg(amount) OVER w AS avg_amount,
               count(*) OVER w AS hist
        FROM read_parquet('{day_glob}', union_by_name=true)
        WHERE CAST(date AS DATE) <= DATE '{end}' AND open > 0 AND close > 0
        WINDOW w AS (PARTITION BY instrument_id ORDER BY CAST(date AS DATE)
                     ROWS BETWEEN {int(liquidity_window) - 1} PRECEDING AND CURRENT ROW)
    """)
    con.execute("CREATE TEMP TABLE me(d DATE)")
    con.executemany("INSERT INTO me VALUES (?)", [(m,) for m in decisions])
    # Short synthetic lakes cannot satisfy the production 40-session floor; cap by sessions available.
    session_index = {s: i + 1 for i, s in enumerate(sessions)}
    floor_by_day = {m: min(min_history, session_index.get(m, 1)) for m in decisions}
    picks = con.execute("""
        SELECT l.d, l.inst, l.avg_amount, l.hist, l.name
        FROM liq l JOIN me ON me.d = l.d
        WHERE upper(l.name) NOT LIKE '%ST%' AND l.name NOT LIKE '%退%'
    """).fetchall()
    by_day = {}
    for day, inst, avg_amount, hist, name in picks:
        need = floor_by_day.get(day, min_history)
        if hist < need:
            continue
        by_day.setdefault(day, []).append((float(avg_amount or 0.0), inst))
    chosen = []
    for day, rows in by_day.items():
        rows.sort(key=lambda item: (-item[0], item[1]))
        for _, inst in rows[:universe_size]:
            chosen.append((day, inst))

    period_end = {}
    ordered_decisions = sorted(decisions)
    for i, m in enumerate(ordered_decisions):
        if i + 1 < len(ordered_decisions):
            period_end[m] = ordered_decisions[i + 1]
        else:
            period_end[m] = end
    spans = []
    for m, inst in chosen:
        apply_from = next_session.get(m)
        if apply_from is None or apply_from > end:
            continue
        span_start = max(apply_from, start)
        span_end = min(period_end[m], end)
        if span_start <= span_end:
            spans.append(dict(instrument=inst, start=span_start.isoformat(), end=span_end.isoformat()))
    return spans


def members_on(dataset, day):
    """Instruments eligible on `day`. None means the dataset has no point-in-time membership."""
    spans = dataset.get("membership")
    if spans is None:
        return None
    day = str(day)[:10]
    return {row["instrument"] for row in spans if row["start"] <= day <= row["end"]}


def equal_weight_benchmark(dataset, rows):
    """Close-to-close equal-weight return of the membership in force on each session."""
    closes = {}
    for row in rows:
        closes.setdefault(row["date"], {})[row["instrument_id"]] = float(row["close"])
    days = sorted(closes)
    prev = {}
    level = 1.0
    curve = []
    for day in days:
        eligible = members_on(dataset, day)
        rets = []
        for sym, close in closes[day].items():
            if eligible is not None and sym not in eligible:
                prev[sym] = close
                continue
            prior = prev.get(sym)
            if prior and prior > 0 and close > 0:
                rets.append(close / prior - 1.0)
            prev[sym] = close
        if rets:
            level *= 1.0 + sum(rets) / len(rets)
        curve.append(dict(date=day, benchmark=round(level, 8)))
    total = round(level - 1.0, 6) if curve else 0.0
    return dict(name="equal_weight_pit_universe", total_return=total, curve=curve)


def reconcile_ledger(orders, equity, rows, initial_cash):
    """Independent cash and mark-to-market replay from fills and adjusted closes."""
    closes = {}
    for row in rows:
        closes.setdefault(row["instrument_id"], {})[row["date"]] = float(row["close"])
    by_day = {}
    for order in orders:
        by_day.setdefault(order["date"], []).append(order)
    cash = float(initial_cash)
    lots = {}
    last_close = {}
    lot_violations = 0
    t1_violations = 0
    max_rel = 0.0
    cash_mismatch = 0
    for point in equity:
        day = point["date"]
        for order in by_day.get(day, []):
            shares = int(order["shares"])
            if shares <= 0 or shares % 100 != 0:
                lot_violations += 1
            sym = order["instrument_id"]
            held = lots.setdefault(sym, [])
            if order["side"] == "buy":
                cash -= order["price"] * shares + order["fee"]
                held.append((shares, day))
            else:
                sellable = sum(q for q, bought in held if bought < day)
                if shares > sellable:
                    t1_violations += 1
                cash += order["price"] * shares - order["fee"]
                remain = shares
                nxt = []
                for q, bought in held:
                    if remain > 0 and bought < day:
                        take = min(remain, q)
                        remain -= take
                        if q > take:
                            nxt.append((q - take, bought))
                    else:
                        nxt.append((q, bought))
                lots[sym] = nxt
        for sym, series in closes.items():
            if day in series:
                last_close[sym] = series[day]
        market = 0.0
        for sym, held in lots.items():
            qty = sum(q for q, _ in held)
            if qty and sym in last_close:
                market += qty * last_close[sym]
        replay_equity = cash + market
        reported = float(point["equity"])
        if reported:
            max_rel = max(max_rel, abs(replay_equity - reported) / abs(reported))
        if abs(cash - float(point["cash"])) > 0.02:
            cash_mismatch += 1
    checks = dict(
        fills=len(orders),
        lot_violations=lot_violations,
        t1_violations=t1_violations,
        cash_mismatch_days=cash_mismatch,
        equity_max_rel_diff=float(max_rel),
        equity_reconciled=bool(max_rel < 1e-6),
        cash_reconciled=cash_mismatch == 0,
        lots_ok=lot_violations == 0,
        t1_ok=t1_violations == 0,
    )
    checks["passed"] = bool(
        checks["equity_reconciled"] and checks["cash_reconciled"] and checks["lots_ok"] and checks["t1_ok"]
    )
    return checks


def _st_lookup(dataset):
    """Map (instrument, date) -> bool is_st from baostock valuation rows when available."""
    flags = {}
    for row in dataset.get("valuations") or []:
        flags[(row["instrument"], str(row["date"])[:10])] = bool(row.get("is_st"))
    return flags


def prepare_bars(dataset, prefer_adjust="hfq"):
    """Survivorship-filtered bars with causal Sina adjustment when factors exist.

    Returns `(rows, price_basis)` where `price_basis` is `'hfq'`, `'qfq'`, or `'raw'`.
    """
    listing = dataset["universe"]
    delisting = dataset.get("delisting", {})
    by_instrument = {}
    for bar in dataset["bars"]:
        listed = listing.get(bar["instrument"])
        delisted = delisting.get(bar["instrument"])
        day = date.fromisoformat(bar["date"])
        if listed is not None and day < listed or delisted is not None and day > delisted:
            continue  # outside the as-of listing window
        by_instrument.setdefault(bar["instrument"], []).append(dict(
            instrument_id=bar["instrument"], date=bar["date"],
            open=bar["open"], high=bar["high"], low=bar["low"], close=bar["close"],
            volume=bar["volume_shares"],
            _lake_hfq=bar.get("adj_factor"),
        ))

    if (dataset.get("manifest") or {}).get("source") == "pit_lake_tdx" and prefer_adjust == "hfq" and by_instrument:
        rows = []
        for instrument in sorted(by_instrument):
            for item in sorted(by_instrument[instrument], key=lambda r: r["date"]):
                fac = float(item.pop("_lake_hfq", None) or 1.0)
                ro, rh, rl, rc = float(item["open"]), float(item["high"]), float(item["low"]), float(item["close"])
                item.update(
                    raw_open=ro, raw_high=rh, raw_low=rl, raw_close=rc, adj_factor=fac,
                    open=round(ro * fac, 6), high=round(rh * fac, 6),
                    low=round(rl * fac, 6), close=round(rc * fac, 6),
                )
                rows.append(item)
        return rows, "hfq"

    for series in by_instrument.values():
        for item in series:
            item.pop("_lake_hfq", None)

    factors_map = (dataset.get("manifest") or {}).get("adjust_factors") or {}
    kinds_order = (prefer_adjust, "qfq" if prefer_adjust == "hfq" else "hfq") if prefer_adjust in ("hfq", "qfq") else ()

    chosen_basis = "raw"
    if by_instrument and kinds_order:
        for candidate in kinds_order:
            if all(factors_map.get(inst, {}).get(candidate) for inst in by_instrument):
                chosen_basis = candidate
                break

    rows = []
    for instrument in sorted(by_instrument):
        series = sorted(by_instrument[instrument], key=lambda r: r["date"])
        if chosen_basis in ("hfq", "qfq"):
            adjusted, _ = cn.apply_sina_adjust(series, factors_map[instrument][chosen_basis], kind=chosen_basis)
            rows.extend(adjusted)
        else:
            for item in series:
                item.update(raw_open=float(item["open"]), raw_high=float(item["high"]),
                            raw_low=float(item["low"]), raw_close=float(item["close"]), adj_factor=1.0)
                rows.append(item)
    return rows, chosen_basis


def bars_for_strategy(dataset):
    """Survivorship-filtered bars in standard strategy row shape."""
    rows, _ = prepare_bars(dataset)
    return rows


def _to_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        value = value.strip()
        if not value or value in ("-", "--", "N/A", "None"):
            return None
        try:
            return float(value)
        except ValueError:
            return None
    return None


def fundamental_growth(dataset, as_of):
    """Disclosure-aligned net-profit (jlr) YoY growth, only rows with disclosed_at <= as_of."""
    records = []
    for row in dataset["fundamentals"]:
        if row["kind"] != "income":
            continue
        payload = json.loads(row["payload"])
        jlr = _to_number(payload.get("jlr"))
        if jlr is None:
            continue
        records.append(dict(instrument=row["instrument"],
                            report_period=date.fromisoformat(row["report_period"]),
                            disclosed_at=date.fromisoformat(row["disclosed_at"]),
                            jlr=jlr))
    records.sort(key=lambda r: (r["instrument"], r["report_period"], r["disclosed_at"]))

    latest = {}
    for row in records:
        if row["disclosed_at"] > as_of:
            continue  # point-in-time: not yet known at as_of
        previous = latest.get(row["instrument"])
        if previous is None or (row["report_period"], row["disclosed_at"]) >= (previous["report_period"], previous["disclosed_at"]):
            latest[row["instrument"]] = row

    growth = {}
    for instrument, cur in latest.items():
        prior_period = date(cur["report_period"].year - 1, cur["report_period"].month, cur["report_period"].day)
        prior_candidates = [r for r in records
                            if r["instrument"] == instrument and r["report_period"] == prior_period
                            and r["disclosed_at"] <= as_of]
        prior = prior_candidates[-1] if prior_candidates else None
        if prior is None or prior["jlr"] == 0:
            growth[instrument] = None
        else:
            growth[instrument] = round((cur["jlr"] - prior["jlr"]) / abs(prior["jlr"]), 6)
    return growth


def valuation_as_of(dataset, as_of, field="pe_ttm"):
    """Latest known valuation per instrument with bar date <= as_of; skip ST / halted / non-positive."""
    if field not in VALUATION_FIELDS:
        raise ValueError("PIT_VALUATION_FIELD_INVALID")
    latest = {}
    for row in dataset.get("valuations") or []:
        day = date.fromisoformat(row["date"])
        if day > as_of:
            continue
        previous = latest.get(row["instrument"])
        if previous is None or day > date.fromisoformat(previous["date"]):
            latest[row["instrument"]] = row
    scores = {}
    for instrument, row in latest.items():
        if not row.get("trading") or row.get("is_st"):
            scores[instrument] = None
            continue
        value = row.get(field)
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            scores[instrument] = None
        else:
            scores[instrument] = float(value)
    return scores


def _execute_momentum_cn(strategy, rows, st_flags, dataset=None):
    """A-share compliant momentum execution (100-share lots, T+1, price limits, stamp duty, slippage)."""
    window = strategy["params"].get("window", 1)
    by_instrument = {}
    for row in rows:
        by_instrument.setdefault(row["instrument_id"], []).append(dict(row))
    ordered_symbols = sorted(by_instrument)
    for symbol in ordered_symbols:
        by_instrument[symbol].sort(key=lambda r: r["date"])
    by_day = {symbol: {r["date"]: (idx, r) for idx, r in enumerate(by_instrument[symbol])} for symbol in ordered_symbols}
    days = sorted({r["date"] for r in rows})

    orders = []
    blocked = []
    equity = []
    cash = INITIAL_CASH
    # Track holdings as list of (shares, bought_date) lots to enforce T+1 strictly.
    lots = {symbol: [] for symbol in ordered_symbols}
    pending_sell = {symbol: 0 for symbol in ordered_symbols}
    last_close = {}
    last_raw_close = {}

    for day in days:
        # 1. Process scheduled next-session sells (respecting T+1 & limit-down).
        for symbol in ordered_symbols:
            entry = by_day[symbol].get(day)
            if entry is None or pending_sell[symbol] <= 0:
                continue
            _, row = entry
            sellable = sum(qty for qty, bought_day in lots[symbol] if bought_day < day)
            want_sell = min(pending_sell[symbol], sellable)
            if want_sell <= 0:
                continue
            limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
            reason = cn.limit_block_reason("sell", row["raw_open"], last_raw_close.get(symbol), limit)
            if reason:
                blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=want_sell, reason=reason))
                continue  # keep pending_sell queued for next tradable session
            exec_price, commission, tax, total_fee = cn.fill_and_costs(
                "sell", row["open"], want_sell, day, low=row["low"], high=row["high"],
            )
            cash += exec_price * want_sell - total_fee
            remaining = want_sell
            new_lots = []
            for qty, bought_day in lots[symbol]:
                if remaining > 0 and bought_day < day:
                    take = min(qty, remaining)
                    remaining -= take
                    if qty > take:
                        new_lots.append((qty - take, bought_day))
                else:
                    new_lots.append((qty, bought_day))
            lots[symbol] = new_lots
            pending_sell[symbol] -= want_sell
            orders.append(dict(
                side="sell", instrument_id=symbol, date=day, price=exec_price,
                shares=want_sell, commission=commission, tax=tax, fee=total_fee,
                signal_available_at=None, executed_at=day + "T09:30:00+08:00",
            ))

        # 2. Evaluate prior-close momentum signals and buy at open (respecting limit-up & 100-share lots).
        for symbol in ordered_symbols:
            series = by_instrument[symbol]
            entry = by_day[symbol].get(day)
            if entry is None:
                continue
            index, buy_row = entry
            if index <= window:
                continue
            eligible_today = members_on(dataset or {}, day)
            if eligible_today is not None and symbol not in eligible_today:
                continue
            signal_day = series[index - 1]
            momentum = signal_day["close"] / series[index - 1 - window]["close"] - 1.0
            if momentum <= 0:
                continue
            limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
            reason = cn.limit_block_reason("buy", buy_row["raw_open"], last_raw_close.get(symbol), limit)
            if reason:
                blocked.append(dict(side="buy", instrument_id=symbol, date=day, shares=0, reason=reason))
                continue
            shares = cn.max_affordable_lots(cash * 0.95, buy_row["open"], day, high=buy_row["high"])
            if shares <= 0:
                continue
            exec_price, commission, tax, total_fee = cn.fill_and_costs(
                "buy", buy_row["open"], shares, day, low=buy_row["low"], high=buy_row["high"],
            )
            if exec_price * shares + total_fee > cash + 1e-9:
                continue
            cash -= exec_price * shares + total_fee
            lots[symbol].append((shares, day))
            pending_sell[symbol] += shares  # eligible from next session onward (T+1)
            orders.append(dict(
                side="buy", instrument_id=symbol, date=day, price=exec_price,
                shares=shares, commission=commission, tax=tax, fee=total_fee,
                signal_available_at=signal_day["date"] + "T15:00:00+08:00",
                executed_at=day + "T09:30:00+08:00",
            ))

        # 3. Mark-to-last-close valuation (suspended holdings keep last valid close).
        for symbol in ordered_symbols:
            entry = by_day[symbol].get(day)
            if entry is not None:
                last_close[symbol] = entry[1]["close"]
                last_raw_close[symbol] = entry[1]["raw_close"]
        market_value = sum(
            sum(qty for qty, _ in lots[symbol]) * last_close[symbol]
            for symbol in ordered_symbols if lots[symbol] and symbol in last_close
        )
        equity.append(dict(date=day, cash=round(cash, 4),
                           market_value=round(market_value, 4),
                           equity=round(cash + market_value, 4)))
    return orders, equity, cash, blocked


def run_momentum(strategy, dataset, *, return_details=False):
    rows, price_basis = prepare_bars(dataset)
    orders, equity, cash, blocked = _execute_momentum_cn(strategy, rows, _st_lookup(dataset), dataset)
    if return_details:
        return orders, equity, cash, blocked, price_basis
    return orders, equity, cash


def run_valuation(strategy, dataset, *, return_details=False):
    """Cross-sectional A-share value: net-delta rebalance into equal-weight top_n cheapest names."""
    if not dataset.get("valuations"):
        raise ValueError("PIT_VALUATIONS_REQUIRED")
    params = strategy["params"]
    field = params.get("field", "pe_ttm")
    top_n = params.get("top_n", 1)
    hold_days = params.get("hold_days", 5)
    if field not in VALUATION_FIELDS or type(top_n) is not int or type(hold_days) is not int:
        raise ValueError("PIT_VALUATION_PARAMS_INVALID")
    if not 1 <= top_n <= 20 or not 1 <= hold_days <= 20:
        raise ValueError("PIT_VALUATION_PARAMS_INVALID")

    rows, price_basis = prepare_bars(dataset)
    st_flags = _st_lookup(dataset)
    by_instrument = {}
    for row in rows:
        by_instrument.setdefault(row["instrument_id"], []).append(dict(row))
    ordered_symbols = sorted(by_instrument)
    for symbol in ordered_symbols:
        by_instrument[symbol].sort(key=lambda r: r["date"])
    by_day = {symbol: {r["date"]: r for r in by_instrument[symbol]} for symbol in ordered_symbols}
    days = sorted({r["date"] for r in rows})

    orders = []
    blocked = []
    equity = []
    cash = INITIAL_CASH
    lots = {symbol: [] for symbol in ordered_symbols}
    last_close = {}
    last_raw_close = {}
    since_rebalance = hold_days  # force first eligible session to rebalance

    def _held(sym):
        return sum(qty for qty, _ in lots[sym])

    def _sellable(sym, today):
        return sum(qty for qty, bought_day in lots[sym] if bought_day < today)

    def _remove_lots(sym, count, today):
        remaining = count
        kept = []
        for qty, bought_day in lots[sym]:
            if remaining > 0 and bought_day < today:
                take = min(qty, remaining)
                remaining -= take
                if qty > take:
                    kept.append((qty - take, bought_day))
            else:
                kept.append((qty, bought_day))
        lots[sym] = kept

    for index, day in enumerate(days):
        today_bars = {symbol: by_day[symbol][day] for symbol in ordered_symbols if day in by_day[symbol]}
        since_rebalance += 1
        if index > 0 and since_rebalance >= hold_days and today_bars:
            signal_day = days[index - 1]
            scores = valuation_as_of(dataset, date.fromisoformat(signal_day), field)
            eligible_today = members_on(dataset, day)
            ranked = sorted(
                ((inst, value) for inst, value in scores.items()
                 if value is not None and inst in today_bars
                 and (eligible_today is None or inst in eligible_today)),
                key=lambda item: (item[1], item[0]),
            )
            selected = [inst for inst, _ in ranked[:top_n]]
            selected_set = set(selected)
            signal_at = signal_day + "T15:00:00+08:00"
            executed_at = day + "T09:30:00+08:00"

            # 1. Sell names leaving selection (respecting T+1 & limit-down).
            for symbol in ordered_symbols:
                held = _held(symbol)
                if held <= 0 or symbol not in today_bars or symbol in selected_set:
                    continue
                can_sell = _sellable(symbol, day)
                if can_sell <= 0:
                    blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=held, reason="T_PLUS_1_BLOCKED"))
                    continue
                bar = today_bars[symbol]
                limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
                reason = cn.limit_block_reason("sell", bar["raw_open"], last_raw_close.get(symbol), limit)
                if reason:
                    blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=can_sell, reason=reason))
                    continue
                exec_price, commission, tax, total_fee = cn.fill_and_costs(
                    "sell", bar["open"], can_sell, day, low=bar["low"], high=bar["high"],
                )
                cash += exec_price * can_sell - total_fee
                _remove_lots(symbol, can_sell, day)
                orders.append(dict(
                    side="sell", instrument_id=symbol, date=day, price=exec_price,
                    shares=can_sell, commission=commission, tax=tax, fee=total_fee,
                    signal_available_at=signal_at, executed_at=executed_at,
                ))

            # 2. Compute equal-weight target lots for selected names, trim overweight, then top up underweight.
            if selected:
                tradable_value = cash + sum(_held(symbol) * today_bars[symbol]["open"] for symbol in selected)
                target_budget = tradable_value * 0.95 / len(selected)
                target_shares = {
                    symbol: cn.lot_shares(target_budget, today_bars[symbol]["open"])
                    for symbol in selected
                }
                for symbol in selected:
                    excess = _held(symbol) - target_shares[symbol]
                    excess = (excess // cn.DEFAULT_TRADE_UNIT) * cn.DEFAULT_TRADE_UNIT
                    if excess <= 0:
                        continue
                    can_sell = min(excess, _sellable(symbol, day))
                    if can_sell <= 0:
                        blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=excess, reason="T_PLUS_1_BLOCKED"))
                        continue
                    bar = today_bars[symbol]
                    limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
                    reason = cn.limit_block_reason("sell", bar["raw_open"], last_raw_close.get(symbol), limit)
                    if reason:
                        blocked.append(dict(side="sell", instrument_id=symbol, date=day, shares=can_sell, reason=reason))
                        continue
                    exec_price, commission, tax, total_fee = cn.fill_and_costs(
                        "sell", bar["open"], can_sell, day, low=bar["low"], high=bar["high"],
                    )
                    cash += exec_price * can_sell - total_fee
                    _remove_lots(symbol, can_sell, day)
                    orders.append(dict(
                        side="sell", instrument_id=symbol, date=day, price=exec_price,
                        shares=can_sell, commission=commission, tax=tax, fee=total_fee,
                        signal_available_at=signal_at, executed_at=executed_at,
                    ))

                for symbol in selected:
                    deficit = target_shares[symbol] - _held(symbol)
                    deficit = (deficit // cn.DEFAULT_TRADE_UNIT) * cn.DEFAULT_TRADE_UNIT
                    if deficit <= 0:
                        continue
                    bar = today_bars[symbol]
                    limit = cn.price_limit_ratio(symbol, day, is_st=st_flags.get((symbol, day), False))
                    reason = cn.limit_block_reason("buy", bar["raw_open"], last_raw_close.get(symbol), limit)
                    if reason:
                        blocked.append(dict(side="buy", instrument_id=symbol, date=day, shares=deficit, reason=reason))
                        continue
                    affordable = cn.max_affordable_lots(cash, bar["open"], day, high=bar["high"])
                    shares = min(deficit, affordable)
                    if shares <= 0:
                        continue
                    exec_price, commission, tax, total_fee = cn.fill_and_costs(
                        "buy", bar["open"], shares, day, low=bar["low"], high=bar["high"],
                    )
                    if exec_price * shares + total_fee > cash + 1e-9:
                        continue
                    cash -= exec_price * shares + total_fee
                    lots[symbol].append((shares, day))
                    orders.append(dict(
                        side="buy", instrument_id=symbol, date=day, price=exec_price,
                        shares=shares, commission=commission, tax=tax, fee=total_fee,
                        signal_available_at=signal_at, executed_at=executed_at,
                    ))
            since_rebalance = 0

        for symbol, bar in today_bars.items():
            last_close[symbol] = bar["close"]
            last_raw_close[symbol] = bar["raw_close"]
        market_value = sum(
            _held(symbol) * last_close[symbol]
            for symbol in ordered_symbols if _held(symbol) > 0 and symbol in last_close
        )
        equity.append(dict(date=day, cash=round(cash, 4),
                           market_value=round(market_value, 4),
                           equity=round(cash + market_value, 4)))
    if return_details:
        return orders, equity, cash, blocked, price_basis
    return orders, equity, cash


def result(db, task):
    row = db.execute(text(
        "SELECT b.strategy_id,b.config,s.kind,s.params,s.provenance,t.workspace_id "
        "FROM backtests b JOIN strategies s ON s.id=b.strategy_id JOIN tasks t ON t.id=b.task_id "
        "WHERE b.task_id=:id"), dict(id=task)).one()
    engine_name = row.config.get("engine", "pit")
    if engine_name == "pit_lake":
        lcfg = row.config.get("lake_config") or {}
        dataset = load_from_lake(
            lcfg["start_date"],
            lcfg["end_date"],
            symbols=lcfg.get("symbols"),
            universe_size=int(lcfg.get("universe_size") or 30),
        )
        snapshot_ref = "pit_lake"
    else:
        dataset = load(db, row.workspace_id, row.config["pit_dataset_id"])
        snapshot_ref = row.config["pit_dataset_id"]
    strategy = dict(id=str(row.strategy_id), kind=row.kind, params=row.params, provenance=row.provenance)
    as_of = date.fromisoformat(dataset["manifest"]["end_date"])
    growth = fundamental_growth(dataset, as_of)
    if row.kind == "close_momentum":
        orders, equity, cash, blocked, price_basis = run_momentum(strategy, dataset, return_details=True)
        signal = "previous close momentum; next session open"
        valuation_signal = None
    elif row.kind == "valuation_value":
        orders, equity, cash, blocked, price_basis = run_valuation(strategy, dataset, return_details=True)
        field = row.params.get("field", "pe_ttm")
        signal = (f"valuation {field} top_n={row.params.get('top_n', 1)} "
                  f"hold_days={row.params.get('hold_days', 5)}; prior session close")
        valuation_signal = valuation_as_of(dataset, as_of, field)
    elif row.kind == "dsl_rules":
        import strategy_dsl
        orders, equity, cash, blocked, price_basis = strategy_dsl.run_dsl(strategy, dataset, INITIAL_CASH)
        signal = (f"dsl_rules ({len(row.params.get('entry_rules', []))} entry, "
                  f"rank={row.params.get('rank_by')} {row.params.get('rank_order')}, "
                  f"top_n={row.params.get('top_n')}, hold={row.params.get('hold_days')}d); prior session close")
        valuation_signal = None
    else:
        raise ValueError("STRATEGY_TYPE_MISMATCH")

    prepared_rows, _ = prepare_bars(dataset)
    benchmark = equal_weight_benchmark(dataset, prepared_rows) if engine_name == "pit_lake" else None
    reconciliation = reconcile_ledger(orders, equity, prepared_rows, INITIAL_CASH) if engine_name == "pit_lake" else None

    final_equity = equity[-1]["equity"] if equity else INITIAL_CASH
    total_commission = round(sum(o.get("commission", 0.0) for o in orders), 6)
    total_tax = round(sum(o.get("tax", 0.0) for o in orders), 6)
    standard_metrics = backtest_metrics.compute(
        equity, orders, INITIAL_CASH, benchmark="none", currency="CNY",
    )
    execution = dict(
        account=int(INITIAL_CASH),
        open_cost=cn.DEFAULT_COMMISSION_RATE,
        close_cost=cn.DEFAULT_COMMISSION_RATE,
        min_cost=cn.DEFAULT_MIN_COMMISSION,
        trade_unit=cn.DEFAULT_TRADE_UNIT,
        t_plus_1=True,
        price_limit_model="cn_board_rules",
        tax_model="cn_stamp_duty_historical",
        slippage_model=f"bps_{int(cn.DEFAULT_SLIPPAGE_BPS)}",
        signal=signal,
        price_basis=price_basis,
    )
    risks = [
        r for r in dataset["manifest"]["restrictions"]
        if not (price_basis != "raw" and r == "raw_price_corporate_action_gap_unmodeled")
    ]
    uncertainties = ["RAW_PRICE_CORPORATE_ACTION_GAP_UNMODELED"] if price_basis == "raw" else []
    manifest = dict(
        data_snapshot=snapshot_ref,
        universe=sorted(dataset["universe"]),
        dates=dict(
            start=dataset["manifest"].get("start_date"),
            end=dataset["manifest"].get("end_date"),
        ),
        currency="CNY",
        initial_cash=int(INITIAL_CASH),
        benchmark=(benchmark or {}).get("name", "none") if engine_name == "pit_lake" else "none",
        metric_schema=backtest_metrics.SCHEMA,
        mode="point_in_time",
        price_basis=price_basis,
        execution=execution,
        engine=engine_name,
        environment="python-pit-cn-v2",
        strategy=strategy,
    )
    payload = dict(
        kind="rule_baseline_backtest", schema_version=2, synthetic=False,
        mode="point_in_time", strategy=strategy, external_calls=0,
        input_evidence=dict(
            pit_dataset_id=row.config.get("pit_dataset_id"),
            source=dataset["manifest"].get("source", "pit_dataset"),
            instrument_count=dataset["manifest"]["instrument_count"],
            as_of=dataset["manifest"]["end_date"],
            price_basis=price_basis,
            valuation_source=dataset["manifest"].get("valuation_source"),
        ),
        execution=execution,
        manifest=manifest,
        manifest_sha256=__import__("strategy_versions").digest(manifest),
        standard_metrics=standard_metrics,
        metrics=dict(
            orders=len(orders),
            blocked_orders=len(blocked),
            sessions=len(equity),
            final_cash=round(cash, 4),
            final_equity=round(final_equity, 4),
            return_rate=round((final_equity - INITIAL_CASH) / INITIAL_CASH, 6),
            total_commission=total_commission,
            total_tax=total_tax,
            total_fees=round(total_commission + total_tax, 6),
            max_drawdown=standard_metrics["values"]["max_drawdown"]["value"],
            annual_return=standard_metrics["values"]["annual_return"]["value"],
            volatility=standard_metrics["values"]["volatility"]["value"],
            sharpe=standard_metrics["values"]["sharpe"]["value"],
            benchmark_total_return=(benchmark or {}).get("total_return"),
            excess_return=(round((final_equity - INITIAL_CASH) / INITIAL_CASH - benchmark["total_return"], 6)
                           if benchmark else None),
        ),
        orders=orders,
        blocked_orders=blocked,
        equity=equity,
        fundamental_signal=growth,
        risks=risks,
        uncertainties=uncertainties,
        universe_rule=(dataset.get("manifest") or {}).get("universe_rule"),
        benchmark=benchmark,
        reconciliation=reconciliation,
    )
    if valuation_signal is not None:
        payload["valuation_signal"] = valuation_signal
    import backtest_engine_unified
    bench_name = (benchmark or {}).get("name") if engine_name == "pit_lake" else None
    return backtest_engine_unified.enrich_backtest_result(
        payload, engine_name=engine_name, initial_cash=INITIAL_CASH, benchmark=bench_name)
