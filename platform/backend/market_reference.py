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


def instruments(db, space, authorized, query="", market=None, include_delisted=False, day=None, identity=None,
                include_synthetic=True):
    rows = db.execute(text("""
        SELECT i.id,i.exchange,i.local_symbol,i.name,i.industry,i.asset_type,i.currency,i.status,
               a.provider,a.provider_symbol,a.valid_from,a.valid_to,a.id AS alias_id
        FROM instruments i JOIN instrument_aliases a ON a.instrument_id=i.id
        WHERE i.workspace_id=:space
        AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized)
        AND (:include_synthetic OR i.exchange!='SYNTH')
        AND (CAST(:id AS uuid) IS NULL OR i.id=:id)
        AND (CAST(:market AS text) IS NULL OR i.exchange=:market)
        AND (:include OR i.status!='delisted')
        AND (CAST(:day AS date) IS NULL OR (:day BETWEEN a.valid_from AND a.valid_to
            AND :day BETWEEN i.valid_from AND i.valid_to))
        AND (:q='' OR strpos(upper(i.local_symbol),upper(:q))>0
             OR strpos(upper(i.name),upper(:q))>0
             OR strpos(upper(a.provider_symbol),upper(:q))>0)
        ORDER BY i.exchange,i.local_symbol,a.valid_from LIMIT 50
    """), dict(space=space, authorized=authorized, id=identity, market=market, include=include_delisted,
               include_synthetic=include_synthetic, day=day, q=query))
    items = {}
    for row in rows:
        item = items.setdefault(row.id, dict(
            instrument_id=str(row.id), market=row.exchange, local_symbol=row.local_symbol,
            name=row.name or "", industry=row.industry or "",
            asset_type=row.asset_type, currency=row.currency, status=row.status, mappings=[],
        ))
        item["mappings"].append(dict(alias_id=str(row.alias_id), provider=row.provider,
            provider_symbol=row.provider_symbol, valid_from=row.valid_from.isoformat(), valid_to=row.valid_to.isoformat()))
    return list(items.values())


_EXCHANGE_BY_MKT = {"SH": "XSHG", "SZ": "XSHE", "BJ": "XBSE"}
_MKT_BY_EXCHANGE = {"XSHG": "SH", "XSHE": "SZ", "XBSE": "BJ"}


def lake_instrument_id(exchange: str, local_symbol: str) -> str | None:
    mkt = _MKT_BY_EXCHANGE.get(str(exchange or "").upper())
    sym = str(local_symbol or "").strip()
    if not mkt or len(sym) != 6 or not sym.isdigit():
        return None
    return f"CN:{mkt}:{sym}"


def instruments_page(db, space, authorized, query="", market=None, include_delisted=False,
                     include_synthetic=False, day=None, page=1, page_size=20):
    params = dict(space=space, authorized=authorized, market=market, include=include_delisted,
                  include_synthetic=include_synthetic, day=day, q=query)
    where_clause = """
        WHERE i.workspace_id=:space
        AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized)
        AND (:include_synthetic OR i.exchange!='SYNTH')
        AND (CAST(:market AS text) IS NULL OR i.exchange=:market)
        AND (:include OR i.status!='delisted')
        AND (CAST(:day AS date) IS NULL OR (:day BETWEEN a.valid_from AND a.valid_to
            AND :day BETWEEN i.valid_from AND i.valid_to))
        AND (:q='' OR strpos(upper(i.local_symbol),upper(:q))>0
             OR strpos(upper(i.name),upper(:q))>0
             OR strpos(upper(a.provider_symbol),upper(:q))>0)
    """
    matched_ids = [r[0] for r in db.execute(text(f"""
        SELECT id FROM (
            SELECT DISTINCT ON (i.exchange, i.local_symbol)
                   i.id, i.exchange, i.local_symbol
            FROM instruments i JOIN instrument_aliases a ON a.instrument_id=i.id
            {where_clause}
            ORDER BY i.exchange, i.local_symbol,
                     CASE WHEN i.status='listed' THEN 0 ELSE 1 END,
                     i.valid_to DESC, i.id
        ) dedup
        ORDER BY CASE exchange WHEN 'XSHG' THEN 1 WHEN 'XSHE' THEN 2 WHEN 'XBSE' THEN 3 ELSE 4 END,
                 local_symbol
    """), params).all()]
    total = len(matched_ids)
    offset = max(0, (page - 1) * page_size)
    page_ids = matched_ids[offset:offset + page_size]

    markets = [r[0] for r in db.execute(text("""
        SELECT DISTINCT i.exchange
        FROM instruments i JOIN instrument_aliases a ON a.instrument_id=i.id
        WHERE i.workspace_id=:space
        AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized)
        AND (:include_synthetic OR i.exchange!='SYNTH')
        AND (:include OR i.status!='delisted')
        ORDER BY i.exchange
    """), params).all()]

    if not page_ids:
        return dict(items=[], total=total, page=page, page_size=page_size, markets=markets)

    rows = db.execute(text("""
        SELECT i.id,i.exchange,i.local_symbol,i.name,i.industry,i.asset_type,i.currency,i.status,
               a.provider,a.provider_symbol,a.valid_from,a.valid_to,a.id AS alias_id
        FROM instruments i JOIN instrument_aliases a ON a.instrument_id=i.id
        WHERE i.workspace_id=:space AND i.id = ANY(:ids)
        AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized)
        ORDER BY i.exchange,i.local_symbol,a.valid_from
    """), dict(space=space, authorized=authorized, ids=page_ids))
    items = {}
    for row in rows:
        item = items.setdefault(row.id, dict(
            instrument_id=str(row.id), market=row.exchange, local_symbol=row.local_symbol,
            name=row.name or "", industry=row.industry or "",
            asset_type=row.asset_type, currency=row.currency, status=row.status, mappings=[],
        ))
        item["mappings"].append(dict(alias_id=str(row.alias_id), provider=row.provider,
            provider_symbol=row.provider_symbol, valid_from=row.valid_from.isoformat(), valid_to=row.valid_to.isoformat()))
    ordered = [items[iid] for iid in page_ids if iid in items]
    return dict(items=ordered, total=total, page=page, page_size=page_size, markets=markets)


def _catalog_from_lake() -> list[dict]:
    import pit_lake
    root = pit_lake.lake_root()
    meta_dir = root / "meta"
    bars_dir = root / "bars"
    by_key: dict[tuple[str, str], dict] = {}

    def _add(inst_str: str, name: str = "", industry: str = ""):
        parts = str(inst_str or "").split(":")
        if len(parts) != 3 or parts[0] != "CN":
            return
        mkt, sym = parts[1].upper(), parts[2].strip()
        exch = _EXCHANGE_BY_MKT.get(mkt)
        if not exch or len(sym) != 6 or not sym.isdigit():
            return
        key = (exch, sym)
        cur = by_key.get(key)
        if cur is None:
            by_key[key] = dict(exchange=exch, local_symbol=sym, provider_symbol=f"{sym}.{mkt}",
                               name=str(name or "").strip(), industry=str(industry or "").strip())
        else:
            if name and not cur["name"]:
                cur["name"] = str(name).strip()
            if industry and not cur["industry"]:
                cur["industry"] = str(industry).strip()

    bulk_path = meta_dir / "_market_meta.json"
    if bulk_path.exists():
        try:
            bulk = json.loads(bulk_path.read_text(encoding="utf-8"))
            if isinstance(bulk, dict):
                for inst_id, info in bulk.items():
                    if isinstance(info, dict):
                        _add(inst_id, info.get("name", ""), info.get("industry", ""))
        except (ValueError, OSError):
            pass

    if meta_dir.exists():
        for path in meta_dir.glob("CN_*.json"):
            try:
                m = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if isinstance(m, dict) and m.get("instrument"):
                _add(m["instrument"], m.get("name", ""), m.get("industry", ""))

    if bars_dir.exists():
        for path in bars_dir.glob("CN_*.parquet"):
            stem = path.stem  # CN_SZ_000001
            parts = stem.split("_")
            if len(parts) == 3:
                _add(f"{parts[0]}:{parts[1]}:{parts[2]}")

    return list(by_key.values())


def _catalog_from_tencent() -> list[dict]:
    import astock_market
    import pit_lake
    rows = astock_market.market_snapshot("all")
    out = []
    quotes_cache: dict[str, dict] = {}
    today_iso = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    for r in rows:
        code = str(r.get("code") or "")
        parts = code.split(".")
        if len(parts) != 2:
            continue
        sym, mkt = parts[0].strip(), parts[1].upper()
        exch = _EXCHANGE_BY_MKT.get(mkt)
        if not exch or len(sym) != 6 or not sym.isdigit():
            continue
        out.append(dict(
            exchange=exch,
            local_symbol=sym,
            provider_symbol=f"{sym}.{mkt}",
            name=str(r.get("name") or "").strip(),
            industry="",
        ))
        price = r.get("price")
        if price is not None and price > 0:
            chg = r.get("change")
            prev = round(price - chg, 4) if chg is not None else price
            vol_lot = r.get("volume_lot") or 0
            amt_wan = r.get("amount_wan") or 0
            quotes_cache[f"CN:{mkt}:{sym}"] = dict(
                trade_date=today_iso,
                open=f"{price:.2f}",
                high=f"{price:.2f}",
                low=f"{price:.2f}",
                close=f"{price:.2f}",
                previous_close=f"{prev:.2f}",
                volume_shares=str(int(round(float(vol_lot) * 100))),
                turnover_amount=f"{float(amt_wan) * 10000:.2f}",
                source_id="tencent_snapshot",
                currency="CNY",
            )
    if quotes_cache:
        try:
            cache_path = pit_lake.lake_root() / "meta" / "_latest_quotes.json"
            pit_lake._atomic_write_bytes(
                cache_path,
                json.dumps(quotes_cache, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            )
        except OSError:
            pass
    try:
        import pit_lake_engine
        val_date = pit_lake_engine._latest_tdx_day(pit_lake.lake_root() / "bars")
        if val_date is None or val_date.isoformat() < today_iso:
            now_cn = datetime.now(ZoneInfo("Asia/Shanghai"))
            if (now_cn.hour, now_cn.minute) >= (15, 30) and now_cn.weekday() < 5:
                val_date = now_cn.date()
            elif val_date is None:
                val_date = now_cn.date()
        pit_lake_engine.save_snapshot_valuations(rows, val_date)
    except Exception:
        pass
    return out


def _catalog_from_zhitu() -> list[dict]:
    import pit_data
    import zhitu_online
    tok = zhitu_online.token()
    if not tok:
        raise ValueError("ZHITU_TOKEN_MISSING")
    rows = pit_data.universe(tok, lambda: None)
    out = []
    for r in rows:
        code = str(r.get("provider_code") or "")
        parts = code.split(".")
        if len(parts) != 2:
            continue
        sym, mkt = parts[0].strip(), parts[1].upper()
        exch = _EXCHANGE_BY_MKT.get(mkt)
        if not exch:
            continue
        out.append(dict(
            exchange=exch,
            local_symbol=sym,
            provider_symbol=f"{sym}.{mkt}",
            name=str(r.get("name") or "").strip(),
            industry="",
        ))
    return out


def sync_catalog(db, space, source: str = "auto") -> dict:
    """Sync real A-share instrument directory into `instruments` & `instrument_aliases`."""
    rows: list[dict] = []
    used_source = source
    errors: list[str] = []

    if source == "auto":
        for name, loader in (("tencent", _catalog_from_tencent), ("zhitu", _catalog_from_zhitu), ("lake", _catalog_from_lake)):
            try:
                rows = loader()
                if rows:
                    used_source = name
                    break
            except Exception as exc:
                errors.append(f"{name}:{exc}")
    elif source == "tencent":
        rows = _catalog_from_tencent()
    elif source == "zhitu":
        rows = _catalog_from_zhitu()
    elif source == "lake":
        rows = _catalog_from_lake()
    else:
        raise ValueError(f"Unsupported catalog source: {source}")

    if not rows:
        return dict(source=used_source, total=0, inserted=0, updated=0, errors=errors)

    sw_lookup = None
    try:
        import official_market_data as omd
        sw_rows = omd.load_sw_history()
        if sw_rows:
            sw_lookup = omd.build_sw_lookup(sw_rows)
    except Exception:
        sw_lookup = None

    valid_from = date(1990, 1, 1)
    valid_to = date(2099, 12, 31)

    existing_rows = db.execute(text("""
        SELECT id, exchange, local_symbol, name, industry, status, valid_from, valid_to
        FROM instruments
        WHERE workspace_id=:space AND status!='delisted'
    """), dict(space=space)).all()
    existing_by_key = {(r.exchange, r.local_symbol): r for r in existing_rows}

    existing_aliases = {
        (r.provider, r.provider_symbol)
        for r in db.execute(text("""
            SELECT provider, provider_symbol FROM instrument_aliases WHERE workspace_id=:space
        """), dict(space=space)).all()
    }

    inserted = 0
    updated = 0
    to_update = []
    to_insert = []
    aliases_to_insert = []

    for item in rows:
        key = (item["exchange"], item["local_symbol"])
        name = item.get("name", "")
        industry = item.get("industry", "")
        if not industry and sw_lookup is not None:
            try:
                industry = sw_lookup(item["local_symbol"], None) or ""
            except Exception:
                industry = ""
        provider_symbol = item["provider_symbol"]
        cur = existing_by_key.get(key)
        if cur is not None:
            new_name = name or cur.name or ""
            new_ind = industry or cur.industry or ""
            new_status = "listed" if cur.status == "unknown" else cur.status
            if new_name != (cur.name or "") or new_ind != (cur.industry or "") or new_status != cur.status:
                to_update.append(dict(
                    id=cur.id, space=space, name=new_name, industry=new_ind, status=new_status,
                ))
                updated += 1
            if ("catalog", provider_symbol) not in existing_aliases:
                aliases_to_insert.append(dict(
                    space=space, instrument=cur.id, provider="catalog",
                    code=provider_symbol, start=cur.valid_from, end=cur.valid_to,
                ))
                existing_aliases.add(("catalog", provider_symbol))
        else:
            to_insert.append(dict(
                space=space, exchange=item["exchange"], symbol=item["local_symbol"],
                name=name, industry=industry, start=valid_from, end=valid_to,
                status="listed", provider_symbol=provider_symbol,
            ))

    if to_update:
        db.execute(text("""
            UPDATE instruments SET name=:name, industry=:industry, status=:status
            WHERE workspace_id=:space AND id=:id
        """), to_update)

    for rec in to_insert:
        new_id = db.scalar(text("""
            INSERT INTO instruments(workspace_id,exchange,local_symbol,name,industry,asset_type,currency,valid_from,valid_to,status)
            VALUES (:space,:exchange,:symbol,:name,:industry,'stock','CNY',:start,:end,:status)
            RETURNING id
        """), rec)
        inserted += 1
        if ("catalog", rec["provider_symbol"]) not in existing_aliases:
            aliases_to_insert.append(dict(
                space=space, instrument=new_id, provider="catalog",
                code=rec["provider_symbol"], start=valid_from, end=valid_to,
            ))
            existing_aliases.add(("catalog", rec["provider_symbol"]))

    if aliases_to_insert:
        db.execute(text("""
            INSERT INTO instrument_aliases(workspace_id,instrument_id,provider,provider_symbol,valid_from,valid_to)
            VALUES (:space,:instrument,:provider,:code,:start,:end)
        """), aliases_to_insert)

    return dict(source=used_source, total=len(rows), inserted=inserted, updated=updated)
