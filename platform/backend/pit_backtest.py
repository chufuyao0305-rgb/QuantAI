"""Point-in-time backtest engine on Zhitu datasets (D-047).

Runs the `close_momentum` rule on real raw daily bars with a listing-date
survivorship filter, and computes a disclosure-aligned fundamental signal
(net-profit YoY growth, only rows with `disclosed_at <= as_of`). Output is
labeled `mode='point_in_time'` and carries the dataset restrictions.
"""
from datetime import date
from hashlib import sha256
import json

from pyarrow import BufferReader
import pyarrow.parquet as pq
from sqlalchemy import text

import backtests
import snapshots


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


def result(db, task):
    row = db.execute(text(
        "SELECT b.strategy_id,b.config,s.kind,s.params,s.provenance,t.workspace_id "
        "FROM backtests b JOIN strategies s ON s.id=b.strategy_id JOIN tasks t ON t.id=b.task_id "
        "WHERE b.task_id=:id"), dict(id=task)).one()
    dataset = load(db, row.workspace_id, row.config["pit_dataset_id"])
    strategy = dict(id=str(row.strategy_id), kind=row.kind, params=row.params, provenance=row.provenance)
    orders, equity, cash = run_momentum(strategy, dataset)
    as_of = date.fromisoformat(dataset["manifest"]["end_date"])
    growth = fundamental_growth(dataset, as_of)
    final_equity = equity[-1]["equity"] if equity else 100000.0
    return dict(
        kind="rule_baseline_backtest", schema_version=1, synthetic=False,
        mode="point_in_time", strategy=strategy, external_calls=0,
        input_evidence=dict(pit_dataset_id=row.config["pit_dataset_id"],
                            instrument_count=dataset["manifest"]["instrument_count"],
                            as_of=dataset["manifest"]["end_date"], price_basis="raw"),
        execution=dict(account=100000, open_cost=0.0005, close_cost=0.0015,
                       min_cost=0, trade_unit=1, tax_model=None, slippage_model=None,
                       signal="previous close momentum; next session open", price_basis="raw"),
        metrics=dict(orders=len(orders), sessions=len(equity), final_cash=round(cash, 4),
                     final_equity=round(final_equity, 4),
                     return_rate=round((final_equity - 100000.0) / 100000.0, 6)),
        orders=orders, equity=equity, fundamental_signal=growth,
        risks=dataset["manifest"]["restrictions"],
        uncertainties=["RAW_PRICE_CORPORATE_ACTION_GAP_UNMODELED"],
    )
