"""Read one verified daily snapshot or cached PIT lake daily bars."""
from decimal import Decimal

from sqlalchemy import text

import market_reference
import pit_lake
import snapshots


def decimal_text(value):
    return format(Decimal(str(value)), "f")


def _row_to_lake_item(record, prev_close):
    day = str(record.get("date") or "")[:10]
    close_val = record.get("close")
    open_val = record.get("open", close_val)
    high_val = record.get("high", close_val)
    low_val = record.get("low", close_val)
    prev_val = record.get("previous_close")
    if prev_val is None:
        prev_val = record.get("prev_close")
    if prev_val is None:
        prev_val = prev_close if prev_close is not None else open_val
    vol = record.get("volume_shares")
    if vol is None:
        vol = record.get("volume", 0)
    amt = record.get("amount_cny")
    if amt is None:
        amt = record.get("amount")
    if amt is None:
        amt = record.get("turnover", 0)
    return dict(
        trade_date=day,
        open=decimal_text(open_val or 0),
        high=decimal_text(high_val or 0),
        low=decimal_text(low_val or 0),
        close=decimal_text(close_val or 0),
        previous_close=decimal_text(prev_val or 0),
        volume_shares=str(int(round(float(vol or 0)))),
        turnover_amount=decimal_text(amt or 0),
    )


_TDX_BARS_CACHE: dict[tuple[str, tuple[int, int]], tuple[float, list[dict]]] = {}
_TDX_BARS_TTL = 600.0
_TDX_BARS_MAX = 256


def _tdx_rows_for_instrument(lake_id: str) -> list[dict]:
    """Read multi-year daily bars for one instrument from `_tdx_day_*.parquet` partitions via DuckDB."""
    import time

    bars_dir = pit_lake.lake_root() / "bars"
    if not bars_dir.exists() or not any(bars_dir.glob("_tdx_day_*.parquet")):
        return []
    try:
        import duckdb
        import pit_lake_engine
    except ImportError:
        return []
    sig = pit_lake_engine._bars_signature(bars_dir)
    cache_key = (lake_id, sig)
    hit = _TDX_BARS_CACHE.get(cache_key)
    if hit and (time.monotonic() - hit[0]) < _TDX_BARS_TTL:
        return hit[1]
    glob_path = str(bars_dir / "_tdx_day_*.parquet").replace("\\", "/")
    con = duckdb.connect()
    try:
        schema_cols = {
            str(r[0])
            for r in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet('{glob_path}', union_by_name=true)"
            ).fetchall()
        }
        prev_expr = "prev_close" if "prev_close" in schema_cols else "CAST(NULL AS DOUBLE) AS prev_close"
        amt_expr = "amount" if "amount" in schema_cols else "CAST(NULL AS DOUBLE) AS amount"
        cur = con.execute(
            f"""
            SELECT date, open, high, low, close, {prev_expr}, volume, {amt_expr}
            FROM read_parquet('{glob_path}', union_by_name=true)
            WHERE instrument_id = ? AND close > 0 AND (open IS NULL OR open > 0)
            ORDER BY date ASC
            """,
            [lake_id],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception:
        rows = []
    finally:
        con.close()
    if len(_TDX_BARS_CACHE) >= _TDX_BARS_MAX:
        _TDX_BARS_CACHE.clear()
    _TDX_BARS_CACHE[cache_key] = (time.monotonic(), rows)
    return rows


def _lake_rows_for_instrument(db, space, instrument, *, include_tdx: bool = False):
    row = db.execute(text("""
        SELECT exchange, local_symbol, currency FROM instruments
        WHERE workspace_id=:space AND id=:instrument
    """), dict(space=space, instrument=instrument)).first()
    if not row:
        return None, None, []
    lake_id = market_reference.lake_instrument_id(row.exchange, row.local_symbol)
    if not lake_id:
        return row, None, []
    by_date: dict[str, dict] = {}
    if include_tdx:
        for rec in _tdx_rows_for_instrument(lake_id):
            d_str = str(rec.get("date") or "")[:10]
            if d_str:
                by_date[d_str] = rec
    path = pit_lake.bars_path(lake_id)
    if path.exists():
        import pyarrow.parquet as pq
        for rec in pq.read_table(path).to_pylist():
            d_str = str(rec.get("date") or "")[:10]
            if d_str:
                by_date[d_str] = rec
    raw_rows = [by_date[d] for d in sorted(by_date)]
    return row, lake_id, raw_rows


_ADJUSTED_BARS_CACHE: dict[tuple[str, str, str, str], tuple[float, list[dict]]] = {}
_ADJUSTED_BARS_TTL = 600.0
_ADJUSTED_BARS_MAX = 256


def _last_closed_session_date(now=None):
    """Latest calendar date whose A-share session has closed (Beijing time, 15:30 settle buffer)."""
    from datetime import datetime, timedelta, timezone

    cn = (now or datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=8)))
    if (cn.hour, cn.minute) >= (15, 30):
        return cn.date()
    return cn.date() - timedelta(days=1)


def _fetch_on_demand_bars(lake_id: str, basis: str, start, end) -> list[dict]:
    """Fetch A-share daily bars on demand via Tencent public kline API; cache raw in PIT lake and adjusted in memory."""
    from datetime import date, timedelta
    import time
    import astock_market

    parts = lake_id.split(":")
    if len(parts) != 3:
        return []
    mkt, sym = parts[1], parts[2]
    provider_code = f"{sym}.{mkt}"
    fetch_end = end or date.today()
    fetch_start = start or (fetch_end - timedelta(days=365))
    adjust = "" if basis == "raw" else "hfq"
    cache_key = (lake_id, basis, fetch_start.isoformat(), fetch_end.isoformat())
    if basis != "raw":
        hit = _ADJUSTED_BARS_CACHE.get(cache_key)
        if hit and (time.monotonic() - hit[0]) < _ADJUSTED_BARS_TTL:
            return hit[1]
    try:
        raw = astock_market.tencent_daily(provider_code, fetch_start, fetch_end, adjust=adjust)
    except Exception:
        return []
    if not raw:
        return []
    rows = [
        dict(
            instrument=lake_id,
            date=bar["date"],
            open=bar["open"],
            high=bar["high"],
            low=bar["low"],
            close=bar["close"],
            volume_shares=bar["volume_shares"],
            amount_cny=bar["amount_cny"] or 0.0,
            available_at=f"{bar['date']}T15:00:00+08:00",
        )
        for bar in raw
    ]
    if basis == "raw":
        last_closed = _last_closed_session_date()
        closed = [r for r in rows if str(r["date"])[:10] <= last_closed.isoformat()]
        if closed:
            try:
                pit_lake.merge_bars(lake_id, closed, fetch_start, min(fetch_end, last_closed))
            except OSError:
                pass
    else:
        if len(_ADJUSTED_BARS_CACHE) >= _ADJUSTED_BARS_MAX:
            _ADJUSTED_BARS_CACHE.clear()
        _ADJUSTED_BARS_CACHE[cache_key] = (time.monotonic(), rows)
    return rows


def _lake_history(db, space, instrument, basis, start, end, allow_fetch=True):
    row, lake_id, raw_rows = _lake_rows_for_instrument(db, space, instrument, include_tdx=True)
    if not row or not lake_id:
        return None
    source_id = "pit_lake"
    if allow_fetch and (basis != "raw" or not raw_rows):
        fetched = _fetch_on_demand_bars(lake_id, basis, start, end)
        if fetched:
            raw_rows = fetched
            source_id = "pit_lake" if basis == "raw" else "tencent_hfq"
    if not raw_rows:
        return None
    if basis == "br" and source_id == "pit_lake":
        import pit_lake_reference
        if not (pit_lake_reference.reference_dir() / "adj_events.parquet").exists():
            return None
        raw_rows = pit_lake_reference.adjust_rows(
            lake_id, raw_rows, "hfq", fields=("open", "high", "low", "close", "prev_close", "previous_close"))
        source_id = "pit_lake_hfq"
    s_iso = start.isoformat() if start else None
    e_iso = end.isoformat() if end else None
    items = []
    prev_close = None
    for rec in raw_rows:
        day = str(rec.get("date") or "")[:10]
        item = _row_to_lake_item(rec, prev_close)
        prev_close = rec.get("close")
        if (s_iso and day < s_iso) or (e_iso and day > e_iso):
            continue
        items.append(item)
    if not items:
        return None
    mkt_suffix = lake_id.split(":")[1]
    return dict(
        instrument_id=str(instrument),
        market=row.exchange,
        local_symbol=row.local_symbol,
        provider_symbol=f"{row.local_symbol}.{mkt_suffix}",
        source_id=source_id,
        snapshot_id=None,
        version=1,
        calendar_version_id=None,
        artifact_sha256=None,
        ingested_at=None,
        fetched_at=None,
        source_sha256=None,
        price_basis=basis,
        frequency="1d",
        currency=row.currency or "CNY",
        volume_unit="shares",
        available_at=items[-1]["trade_date"] + "T15:00:00+08:00",
        unit_evidence="pit_lake",
        restrictions=["scraped_public_unlicensed", "personal_only"],
        backtest_allowed=True,
        coverage=dict(start=items[0]["trade_date"], end=items[-1]["trade_date"]),
        items=items,
    )


def latest_lake_item(lake_id: str) -> dict | None:
    """Latest closed daily bar for a lake key, using the same session source as the cross-section."""
    import market_data

    rec = market_data.latest_bar(lake_id)
    if not rec:
        return None
    return _row_to_lake_item(rec, rec.get("prior_close"))


def latest_quote(db, space, authorized, instrument):
    """Return latest daily quote for one instrument, preferring the newer of snapshot and PIT lake."""
    best = None
    try:
        snap = history(db, space, authorized, instrument, None, "raw", None, None, allow_fetch=False)
    except (snapshots.InvalidSample, OSError, ValueError, KeyError):
        snap = None
    if snap and snap["items"]:
        latest = max(snap["items"], key=lambda r: r["trade_date"])
        best = dict(latest, source_id=snap["source_id"], currency=snap["currency"])
    try:
        row = db.execute(text("SELECT exchange, local_symbol, currency FROM instruments "
                              "WHERE workspace_id=:space AND id=:instrument"),
                         dict(space=space, instrument=instrument)).first()
        lake_id = market_reference.lake_instrument_id(row.exchange, row.local_symbol) if row else None
        lake_item = latest_lake_item(lake_id) if lake_id else None
    except (OSError, ValueError, KeyError):
        lake_item = None
    if lake_item:
        lake_quote = dict(lake_item, source_id="pit_lake", currency=row.currency or "CNY")
        if best is None or lake_quote["trade_date"] >= best["trade_date"]:
            best = lake_quote
    return best


def has_snapshot(db, space, authorized, instrument) -> bool:
    query = snapshots.QUERY + """
        AND alias.instrument_id=:instrument AND (s.source_id='fixture' OR :authorized)
        AND h.snapshot_id=s.id LIMIT 1
    """
    return db.execute(text(query), dict(space=space, authorized=authorized, instrument=instrument)).first() is not None


def history(db, space, authorized, instrument, snapshot, basis, start, end, allow_fetch=True):
    query = snapshots.QUERY + """
        AND alias.instrument_id=:instrument AND (s.source_id='fixture' OR :authorized)
        AND ((CAST(:snapshot AS uuid) IS NULL AND h.snapshot_id=s.id) OR s.id=:snapshot)
        ORDER BY s.created_at DESC LIMIT 2
    """
    rows = db.execute(text(query), dict(space=space, authorized=authorized, instrument=instrument,
                                        snapshot=snapshot)).all()
    if not rows:
        if snapshot is None and basis in ("raw", "br"):
            return _lake_history(db, space, instrument, basis, start, end, allow_fetch=allow_fetch)
        return None
    if len(rows) != 1:
        raise snapshots.InvalidSample("SNAPSHOT_REQUIRED")
    row = rows[0]
    manifest, content = snapshots.verified(row)
    import pyarrow as pa
    import pyarrow.parquet as pq

    fields = ("open", "high", "low", "close", "previous_close")
    columns = ["market_instrument_id", "date", "volume_shares", "amount_cny"] + [basis+"_"+f for f in fields]
    table = pq.read_table(pa.BufferReader(content), columns=columns, use_threads=False)
    items = []
    for record in table.to_pylist():
        day = record["date"].date()
        if record["market_instrument_id"] != manifest["instrument"] or not row.valid_from <= day <= row.valid_to:
            raise snapshots.InvalidSample("ARTIFACT_INVALID")
        if (start and day < start) or (end and day > end):
            continue
        prices = {f: decimal_text(record[basis+"_"+f]) for f in fields}
        items.append(dict(trade_date=day.isoformat(), **prices, volume_shares=str(record["volume_shares"]),
                          turnover_amount=decimal_text(record["amount_cny"])))
    capture = manifest["provenance"].get("capture", {})
    response = capture.get("responses", {}).get("n" if basis == "raw" else "br", {})
    return dict(instrument_id=str(instrument), market=row.exchange, local_symbol=row.local_symbol,
                provider_symbol=row.provider_symbol, source_id=row.source_id, snapshot_id=str(row.id),
                version=row.version, calendar_version_id=str(row.calendar_version_id),
                artifact_sha256=row.sha256, ingested_at=row.created_at.isoformat(),
                fetched_at=response.get("fetched_at"), source_sha256=response.get("sha256"),
                price_basis=basis, frequency="1d", currency=manifest["currency"], volume_unit="shares",
                available_at=manifest["available_at"], unit_evidence=manifest["unit_evidence"],
                restrictions=manifest["restrictions"], backtest_allowed=False,
                coverage=dict(start=manifest["start_date"], end=manifest["end_date"]), items=items)
