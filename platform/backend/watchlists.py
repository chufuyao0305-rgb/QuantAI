"""Personal groups. Prices come from the PIT lake, falling back to the authorized snapshot."""
from sqlalchemy import text

import bars
import market_reference


def create(db, space, owner, name):
    group = db.scalar(text("""
        INSERT INTO watchlists(workspace_id,owner_id,name) VALUES (:space,:owner,:name)
        ON CONFLICT DO NOTHING RETURNING id
    """), dict(space=space, owner=owner, name=name))
    if group:
        return dict(id=str(group), name=name, items=[])


def rename_group(db, space, owner, group_id, name):
    row = db.execute(text("""
        SELECT id FROM watchlists WHERE id=:id AND workspace_id=:space AND owner_id=:owner FOR UPDATE
    """), dict(id=group_id, space=space, owner=owner)).first()
    if not row:
        return "missing", None
    conflict = db.scalar(text("""
        SELECT id FROM watchlists WHERE workspace_id=:space AND owner_id=:owner AND name=:name AND id!=:id
    """), dict(space=space, owner=owner, name=name, id=group_id))
    if conflict:
        return "GROUP_EXISTS", None
    db.execute(text("UPDATE watchlists SET name=:name WHERE id=:id"), dict(name=name, id=group_id))
    return "renamed", dict(id=str(group_id), name=name)


def delete_group(db, space, owner, group_id):
    row = db.execute(text("""
        DELETE FROM watchlists WHERE id=:id AND workspace_id=:space AND owner_id=:owner RETURNING id
    """), dict(id=group_id, space=space, owner=owner)).first()
    return "deleted" if row else "missing"


def groups(db, space, owner, authorized):
    params = dict(space=space, owner=owner, authorized=authorized)
    rows = db.execute(text("""SELECT id,name FROM watchlists WHERE workspace_id=:space
                              AND owner_id=:owner ORDER BY created_at,id"""), params)
    result = {g.id: dict(id=str(g.id), name=g.name, items=[]) for g in rows}
    members = db.execute(text("""
        SELECT m.watchlist_id,m.instrument_id,m.note,m.etag,m.added_at,i.local_symbol,i.exchange,
               i.name,i.industry,i.currency
        FROM watchlist_items m JOIN watchlists w ON w.id=m.watchlist_id
        JOIN instruments i ON i.id=m.instrument_id
        WHERE w.workspace_id=:space AND w.owner_id=:owner AND EXISTS (
            SELECT 1 FROM instrument_aliases a WHERE a.instrument_id=m.instrument_id
            AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized))
        ORDER BY m.added_at,m.instrument_id
    """), params)
    quotes = {}
    for row in members:
        lake_id = market_reference.lake_instrument_id(row.exchange, row.local_symbol)
        if row.instrument_id not in quotes:
            quotes[row.instrument_id] = _member_quote(db, space, authorized, row.instrument_id, lake_id, row.currency)
        result[row.watchlist_id]["items"].append(dict(instrument_id=str(row.instrument_id),
            local_symbol=row.local_symbol, market=row.exchange, note=row.note,
            name=row.name or "", industry=row.industry or "", lake_id=lake_id,
            added_at=row.added_at.isoformat() if row.added_at else None,
            etag=str(row.etag), quote=quotes[row.instrument_id]))
    return list(result.values())


def _member_quote(db, space, authorized, instrument, lake_id, currency):
    """Latest close for a member: the PIT lake session when present, otherwise the verified snapshot."""
    quote = None
    try:
        if bars.has_snapshot(db, space, authorized, instrument):
            data = bars.history(db, space, authorized, instrument, None, "raw", None, None, allow_fetch=False)
            if data and data["items"]:
                quote = dict(snapshot_id=data["snapshot_id"], source_id=data["source_id"],
                             currency=data["currency"], price_basis="raw", **data["items"][-1])
    except (OSError, ValueError, KeyError):
        quote = None
    if lake_id:
        try:
            item = bars.latest_lake_item(lake_id)
        except (OSError, ValueError, KeyError):
            item = None
        if item and (quote is None or item["trade_date"] > quote["trade_date"]):
            quote = dict(snapshot_id=None, source_id="pit_lake", currency=currency or "CNY",
                         price_basis="raw", **item)
    return quote


def change(db, space, owner, authorized, group, instrument, note, expected):
    params = dict(space=space, owner=owner, authorized=authorized, group=group, instrument=instrument, note=note)
    # Serialize insert/update/delete even when the item does not yet exist.
    if not db.scalar(text("""
        SELECT id FROM watchlists WHERE id=:group AND workspace_id=:space AND owner_id=:owner
        AND EXISTS (SELECT 1 FROM instrument_aliases WHERE workspace_id=:space
           AND instrument_id=:instrument AND (provider IN ('fixture','catalog','tencent','lake') OR :authorized)) FOR UPDATE
    """), params):
        return "missing", None
    member = db.execute(text("""SELECT note,etag FROM watchlist_items
        WHERE watchlist_id=:group AND instrument_id=:instrument"""), params).first()
    if note is None and not member:
        return "unchanged", None
    if member and note == member.note:
        return "unchanged", str(member.etag)
    if expected != (f'"{member.etag}"' if member else None):
        return "VERSION_CONFLICT", None
    if note is None:
        db.execute(text("DELETE FROM watchlist_items WHERE watchlist_id=:group AND instrument_id=:instrument"), params)
        return "removed", None
    tag = db.scalar(text("""
        INSERT INTO watchlist_items(watchlist_id,workspace_id,instrument_id,note)
        VALUES (:group,:space,:instrument,:note)
        ON CONFLICT(watchlist_id,instrument_id) DO UPDATE SET note=excluded.note,etag=gen_random_uuid()
        RETURNING etag
    """), params)
    return ("updated" if member else "added"), str(tag)
