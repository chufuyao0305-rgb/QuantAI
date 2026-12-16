"""Point-in-time backtest engine on Zhitu / baostock datasets (D-047/D-049/D-050).

Runs `close_momentum` or `valuation_value` on real raw daily bars with a
listing/delisting survivorship filter. Valuation signals use baostock daily
rows only when `date < trade_day` (available at prior close 15:00). Also
computes a disclosure-aligned fundamental growth snapshot. Output is labeled
`mode='point_in_time'` and carries the dataset restrictions.
"""
from datetime import date
from hashlib import sha256
import json

from pyarrow import BufferReader
import pyarrow.parquet as pq
from sqlalchemy import text

import backtests
import snapshots

VALUATION_FIELDS = ("pe_ttm", "pb_mrq", "ps_ttm", "pcf_ncf_ttm")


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


def bars_for_strategy(dataset):
    """Raw bars in the shape `backtests._run_backtest` consumes, survivorship-filtered."""
    listing = dataset["universe"]
    delisting = dataset.get("delisting", {})
    rows = []
    for bar in dataset["bars"]:
        listed = listing.get(bar["instrument"])
        delisted = delisting.get(bar["instrument"])
        day = date.fromisoformat(bar["date"])
        if listed is not None and day < listed or delisted is not None and day > delisted:
            continue  # outside the as-of listing window
        rows.append(dict(instrument_id=bar["instrument"], date=bar["date"],
                         open=bar["open"], high=bar["high"], low=bar["low"], close=bar["close"],
                         volume=bar["volume_shares"]))
    return rows


def run_momentum(strategy, dataset):
    orders, equity, cash = backtests._run_backtest(strategy, bars_for_strategy(dataset))
    return orders, equity, cash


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
    records.sort(key=lambda r: (r["instrument"], r["report_period"]))

    latest = {}
    for row in records:
        if row["disclosed_at"] > as_of:
            continue  # point-in-time: not yet known at as_of
        previous = latest.get(row["instrument"])
        if previous is None or row["report_period"] > previous["report_period"]:
            latest[row["instrument"]] = row

    growth = {}
    for instrument, cur in latest.items():
        prior_period = date(cur["report_period"].year - 1, cur["report_period"].month, cur["report_period"].day)
        prior = next((r for r in records
                      if r["instrument"] == instrument and r["report_period"] == prior_period
                      and r["disclosed_at"] <= as_of), None)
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


def run_valuation(strategy, dataset):
    """Cross-sectional value: rebalance every hold_days into equal-weight top_n cheapest names."""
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

    rows = bars_for_strategy(dataset)
    by_instrument = {}
    for row in rows:
        by_instrument.setdefault(row["instrument_id"], []).append(dict(row))
    for series in by_instrument.values():
        series.sort(key=lambda r: r["date"])
    days = sorted({r["date"] for r in rows})
    orders = []
    equity = []
    cash = 100000.0
    holdings = {symbol: 0 for symbol in by_instrument}
    since_rebalance = hold_days  # force first eligible session to rebalance

    for index, day in enumerate(days):
        opens = {}
        closes = {}
        for symbol, series in by_instrument.items():
            for row in series:
                if row["date"] == day:
                    opens[symbol] = row["open"]
                    closes[symbol] = row["close"]
                    break
        since_rebalance += 1
        if index > 0 and since_rebalance >= hold_days and opens:
            signal_day = days[index - 1]
            scores = valuation_as_of(dataset, date.fromisoformat(signal_day), field)
            ranked = sorted(((inst, value) for inst, value in scores.items()
                             if value is not None and inst in opens), key=lambda item: item[1])
            selected = [inst for inst, _ in ranked[:top_n]]
            signal_at = signal_day + "T15:00:00+08:00"
            executed_at = day + "T09:30:00+08:00"
            # Flatten to cash, then equal-weight the selected names.
            for symbol, shares in list(holdings.items()):
                if shares <= 0 or symbol not in opens:
                    continue
                fee = round(opens[symbol] * shares * 0.0015, 6)
                cash += opens[symbol] * shares - fee
                holdings[symbol] = 0
                orders.append(dict(side="sell", instrument_id=symbol, date=day,
                                   price=opens[symbol], shares=shares, fee=fee,
                                   signal_available_at=signal_at, executed_at=executed_at))
            if selected:
                budget = cash * 0.95 / len(selected)
                for symbol in selected:
                    shares = int(budget / opens[symbol])
                    if shares <= 0:
                        continue
                    fee = round(opens[symbol] * shares * 0.0005, 6)
                    cash -= opens[symbol] * shares + fee
                    holdings[symbol] += shares
                    orders.append(dict(side="buy", instrument_id=symbol, date=day,
                                       price=opens[symbol], shares=shares, fee=fee,
                                       signal_available_at=signal_at, executed_at=executed_at))
            since_rebalance = 0
        market_value = sum(holdings[symbol] * closes[symbol]
                           for symbol in holdings if symbol in closes and holdings[symbol])
        equity.append(dict(date=day, cash=round(cash, 4),
                           market_value=round(market_value, 4),
                           equity=round(cash + market_value, 4)))
    return orders, equity, cash


def result(db, task):
    row = db.execute(text(
        "SELECT b.strategy_id,b.config,s.kind,s.params,s.provenance,t.workspace_id "
        "FROM backtests b JOIN strategies s ON s.id=b.strategy_id JOIN tasks t ON t.id=b.task_id "
        "WHERE b.task_id=:id"), dict(id=task)).one()
    dataset = load(db, row.workspace_id, row.config["pit_dataset_id"])
    strategy = dict(id=str(row.strategy_id), kind=row.kind, params=row.params, provenance=row.provenance)
    as_of = date.fromisoformat(dataset["manifest"]["end_date"])
    growth = fundamental_growth(dataset, as_of)
    if row.kind == "close_momentum":
        orders, equity, cash = run_momentum(strategy, dataset)
        signal = "previous close momentum; next session open"
        valuation_signal = None
    elif row.kind == "valuation_value":
        orders, equity, cash = run_valuation(strategy, dataset)
        field = row.params.get("field", "pe_ttm")
        signal = (f"valuation {field} top_n={row.params.get('top_n', 1)} "
                  f"hold_days={row.params.get('hold_days', 5)}; prior session close")
        valuation_signal = valuation_as_of(dataset, as_of, field)
    else:
        raise ValueError("STRATEGY_TYPE_MISMATCH")
    final_equity = equity[-1]["equity"] if equity else 100000.0
    payload = dict(
        kind="rule_baseline_backtest", schema_version=1, synthetic=False,
        mode="point_in_time", strategy=strategy, external_calls=0,
        input_evidence=dict(pit_dataset_id=row.config["pit_dataset_id"],
                            instrument_count=dataset["manifest"]["instrument_count"],
                            as_of=dataset["manifest"]["end_date"], price_basis="raw",
                            valuation_source=dataset["manifest"].get("valuation_source")),
        execution=dict(account=100000, open_cost=0.0005, close_cost=0.0015,
                       min_cost=0, trade_unit=1, tax_model=None, slippage_model=None,
                       signal=signal, price_basis="raw"),
        metrics=dict(orders=len(orders), sessions=len(equity), final_cash=round(cash, 4),
                     final_equity=round(final_equity, 4),
                     return_rate=round((final_equity - 100000.0) / 100000.0, 6)),
        orders=orders, equity=equity, fundamental_signal=growth,
        risks=dataset["manifest"]["restrictions"],
        uncertainties=["RAW_PRICE_CORPORATE_ACTION_GAP_UNMODELED"],
    )
    if valuation_signal is not None:
        payload["valuation_signal"] = valuation_signal
    return payload
