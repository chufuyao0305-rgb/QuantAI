"""Local sample coverage, never an assertion of real listing or exchange hours."""
from datetime import date, datetime, timezone
import json
from hashlib import sha256
from zoneinfo import ZoneInfo

from sqlalchemy import Date, text


def _extend_zhitu_window(db, values):
    # publish() holds the workspace/source transaction lock. Only extend a
    # single observed mapping, never infer continuity across disjoint ranges.
    matches = db.execute(text("""
        SELECT a.id AS alias_id, i.id AS instrument_id, a.valid_from, a.valid_to,
               i.exchange, i.local_symbol, i.status
        FROM instrument_aliases a JOIN instruments i
          ON i.id=a.instrument_id AND i.workspace_id=a.workspace_id
        WHERE a.workspace_id=:space AND a.provider=:provider AND a.provider_symbol=:code
          AND a.valid_from<=:end AND a.valid_to>=:start
    """).columns(valid_from=Date, valid_to=Date), values).all()
    if not matches:
        return None
    row = matches[0]
    if (len(matches) != 1 or row.status != values["status"] or row.exchange != values["exchange"]
            or row.local_symbol != values["symbol"]):
        raise ValueError("Ambiguous sample identity")
    params = dict(space=values["space"], instrument=row.instrument_id, alias=row.alias_id,
                  start=min(row.valid_from, values["start"]), end=max(row.valid_to, values["end"]))
    db.execute(text("""
        UPDATE instruments SET valid_from=CASE WHEN valid_from>:start THEN :start ELSE valid_from END,
                               valid_to=CASE WHEN valid_to<:end THEN :end ELSE valid_to END
        WHERE workspace_id=:space AND id=:instrument
    """), params)
    db.execute(text("""
        UPDATE instrument_aliases SET valid_from=:start, valid_to=:end
        WHERE workspace_id=:space AND id=:alias AND instrument_id=:instrument
    """), params)
    return row.alias_id


def register(db, space, exchange, symbol, provider, code, start, end, status):
    values = dict(space=space, exchange=exchange, symbol=symbol, provider=provider, code=code,
                  start=start, end=end, status=status)
    existing = db.scalar(text("""
        SELECT a.id FROM instrument_aliases a JOIN instruments i ON i.id=a.instrument_id
        WHERE a.workspace_id=:space AND provider=:provider AND provider_symbol=:code
          AND a.valid_from<=:start AND a.valid_to>=:end AND i.exchange=:exchange AND i.local_symbol=:symbol
          AND i.valid_from<=:start AND i.valid_to>=:end
    """), values)
    if existing:
        return existing
    if provider == "zhitu" or (provider, code) == ("fixture", "SYNTH_01"):
        alias = _extend_zhitu_window(db, values)
        if alias is not None:
            return alias
    instrument = db.scalar(text("""SELECT id FROM instruments WHERE workspace_id=:space
        AND exchange=:exchange AND local_symbol=:symbol AND valid_from<=:start AND valid_to>=:end"""), values)
    if not instrument:
        instrument = db.scalar(text("""
            INSERT INTO instruments(workspace_id,exchange,local_symbol,asset_type,currency,valid_from,valid_to,status)
            VALUES (:space,:exchange,:symbol,'stock','CNY',:start,:end,:status) RETURNING id
        """), values)
    return db.scalar(text("""
        INSERT INTO instrument_aliases(workspace_id,instrument_id,provider,provider_symbol,valid_from,valid_to)
        VALUES (:space,:instrument,:provider,:code,:start,:end) RETURNING id
    """), dict(**values, instrument=instrument))


def resolve(db, space, provider, code, day):
    return db.scalar(text("""
        SELECT instrument_id FROM instrument_aliases a JOIN instruments i ON i.id=a.instrument_id
        WHERE a.workspace_id=:space AND provider=:provider AND provider_symbol=:code
        AND :day BETWEEN a.valid_from AND a.valid_to AND :day BETWEEN i.valid_from AND i.valid_to
    """), dict(space=space, provider=provider, code=code, day=day))


def session(day, kind, hours=(), zone="Asia/Shanghai"):
    segments = []
    for opening, closing in hours:
        start, end = [datetime.fromisoformat(f"{day}T{t}").replace(tzinfo=ZoneInfo(zone))
                      .astimezone(timezone.utc).isoformat() for t in (opening, closing)]
        if start >= end or (segments and start < segments[-1]["close_at"]):
            raise ValueError("Invalid session interval")
        segments.append(dict(open_at=start, close_at=end))
    if bool(segments) != (kind in ("regular", "half_day")):
        raise ValueError("Inconsistent session")
    return dict(trade_date=day, kind=kind, segments=segments)


def calendar(db, space, market, source, sessions, zone="Asia/Shanghai"):
    days = [s["trade_date"] for s in sessions]
    if not days or days != sorted(set(days)):
        raise ValueError("Invalid calendar days")
    raw = json.dumps([market, source, zone, sessions], sort_keys=True, separators=(",", ":"))
    params = dict(space=space, market=market, source=source, zone=zone, hash=sha256(raw.encode()).hexdigest())
    version = db.scalar(text("""
        INSERT INTO calendar_versions(workspace_id,market,timezone,source,hash)
        VALUES (:space,:market,:zone,:source,:hash) ON CONFLICT DO NOTHING RETURNING id
    """), params)
    if not version:
        return db.scalar(text("SELECT id FROM calendar_versions WHERE workspace_id=:space AND hash=:hash"), params)
    db.execute(text("""INSERT INTO calendar_sessions VALUES (:id,:day,:kind,CAST(:segments AS jsonb))"""),
               [dict(id=version, day=s["trade_date"], kind=s["kind"], segments=json.dumps(s["segments"]))
                for s in sessions])
    return version


def at_instant(db, space, version, instant):
    if instant.tzinfo is None:
        raise ValueError("Explicit timezone required")
    zone = db.scalar(text("SELECT timezone FROM calendar_versions WHERE workspace_id=:space AND id=:id"),
                     dict(space=space, id=version))
    if not zone:
        return None
    day = instant.astimezone(ZoneInfo(zone)).date()
    row = db.execute(text("""SELECT kind,segments FROM calendar_sessions
                             WHERE calendar_version_id=:id AND trade_date=:day"""), dict(id=version, day=day)).first()
    active = None
    if row and row.kind != "observed":
        active = any(datetime.fromisoformat(s["open_at"]) <= instant < datetime.fromisoformat(s["close_at"])
                     for s in row.segments)
    return dict(trade_date=day.isoformat(), kind=row.kind if row else "unknown", in_session=active)


def bind(db, row, manifest, data):
    if db.scalar(text("SELECT 1 FROM snapshot_reference WHERE snapshot_id=:id"), dict(id=row.id)):
        return
    import pyarrow as pa
    import pyarrow.parquet as pq
    days = [v.date().isoformat() for v in pq.read_table(pa.BufferReader(data), columns=["date"])["date"].to_pylist()]
    if row.source_id == "fixture":
        exchange, symbol, code, status = "SYNTH", "SYNTH_01", "SYNTH_01", "sample"
        regular = [("09:30","11:30"),("13:00","15:00")]
        sessions = [session("2024-01-01","holiday"), session("2024-01-02","regular",regular),
                    session("2024-01-03","half_day",regular[:1]), session("2024-01-04","regular",regular),
                    session("2024-01-05","temporary_closure")]
        if manifest['provenance']['version']=='fixture-v2':
            sessions=[session(day,'observed') for day in days]
        if manifest['provenance']['version']=='fixture-v1' and days != [s["trade_date"] for s in sessions if s["segments"]]:
            raise ValueError("Fixture coverage mismatch")
    else:
        from snapshots import zhitu_identity

        code = manifest["provenance"]["capture"]["provider_code"]
        _, exchange, symbol = zhitu_identity(code)
        status = "unknown"
        sessions = [session(day, "observed") for day in days]
    alias = register(db, row.workspace_id, exchange, symbol, row.source_id, code,
                     date.fromisoformat(days[0]), date.fromisoformat(days[-1]), status)
    version = calendar(db, row.workspace_id, exchange, row.source_id, sessions)
    db.execute(text("INSERT INTO snapshot_reference VALUES (:id,:space,:source,:alias,:version)"),
               dict(id=row.id, space=row.workspace_id, source=row.source_id, alias=alias, version=version))


def instruments(db, space, authorized, query="", market=None, include_delisted=False, day=None, identity=None):
    rows = db.execute(text("""
        SELECT i.id,i.exchange,i.local_symbol,i.asset_type,i.currency,i.status,a.provider,a.provider_symbol,
               a.valid_from,a.valid_to,a.id AS alias_id
        FROM instruments i JOIN instrument_aliases a ON a.instrument_id=i.id
        WHERE i.workspace_id=:space AND (a.provider='fixture' OR :authorized)
        AND (CAST(:id AS uuid) IS NULL OR i.id=:id)
        AND (CAST(:market AS text) IS NULL OR i.exchange=:market)
        AND (:include OR i.status!='delisted')
        AND (CAST(:day AS date) IS NULL OR (:day BETWEEN a.valid_from AND a.valid_to
            AND :day BETWEEN i.valid_from AND i.valid_to))
        AND (strpos(upper(i.local_symbol),upper(:q))>0 OR strpos(upper(a.provider_symbol),upper(:q))>0)
        ORDER BY i.exchange,i.local_symbol,a.valid_from LIMIT 50
    """), dict(space=space, authorized=authorized, id=identity, market=market, include=include_delisted, day=day, q=query))
    items = {}
    for row in rows:
        item = items.setdefault(row.id, dict(instrument_id=str(row.id), market=row.exchange,
            local_symbol=row.local_symbol, asset_type=row.asset_type, currency=row.currency, status=row.status, mappings=[]))
        item["mappings"].append(dict(alias_id=str(row.alias_id), provider=row.provider,
            provider_symbol=row.provider_symbol, valid_from=row.valid_from.isoformat(), valid_to=row.valid_to.isoformat()))
    return list(items.values())
