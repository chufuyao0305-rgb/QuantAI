"""Read one verified daily snapshot. No live quotes, resampling or inferred factors."""
from decimal import Decimal

from sqlalchemy import text

import snapshots


def decimal_text(value):
    return format(Decimal(str(value)), "f")


def history(db, space, authorized, instrument, snapshot, basis, start, end):
    query = snapshots.QUERY + """
        AND alias.instrument_id=:instrument AND (s.source_id='fixture' OR :authorized)
        AND ((CAST(:snapshot AS uuid) IS NULL AND h.snapshot_id=s.id) OR s.id=:snapshot)
        ORDER BY s.created_at DESC LIMIT 2
    """
    rows = db.execute(text(query), dict(space=space, authorized=authorized, instrument=instrument,
                                        snapshot=snapshot)).all()
    if not rows:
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
