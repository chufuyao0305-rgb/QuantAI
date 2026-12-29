"""market routes (split out of app.py)."""
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from api_core import *  # noqa: F401,F403
import reference_cache

router = APIRouter()


@router.get("/api/v1/snapshots")
def list_snapshots(req: Request):
    return access_snapshots(req)

@router.get("/api/v1/data-sources/compliance")
def data_sources_compliance(req: Request):
    import data_compliance
    return authenticated(req, "data_sources_compliance", task_handler=lambda db, space, user: reply(req, data_compliance.catalog()))

@router.get("/api/v1/snapshots/{snapshot_id}")
def snapshot_detail(req: Request, snapshot_id: UUID):
    return access_snapshots(req, snapshot=snapshot_id)

@router.get("/api/v1/artifacts/{artifact_id}/download")
def download(req: Request, artifact_id: UUID):
    return access_snapshots(req, artifact=artifact_id)

class CatalogSyncRequest(BaseModel, extra="forbid"):
    source: Literal["auto", "tencent", "lake"] = "auto"


@router.get("/api/v1/instruments")
def search_instruments(req: Request, query: str = Query("", max_length=64), market: str | None = None,
                       asset_type: str = "stock", include_delisted: bool = False,
                       include_synthetic: bool = False, trade_date: date | None = None,
                       page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200)):
    def search(db, space, user):
        if asset_type != "stock":
            return reply(req, dict(workspace_id=str(space), items=[], total=0, page=page, page_size=page_size, markets=[]))
        result = market_reference.instruments_page(
            db, space, sample_access(space), query.strip(), market,
            include_delisted=include_delisted, include_synthetic=include_synthetic,
            day=trade_date, page=page, page_size=page_size,
        )
        return reply(req, dict(workspace_id=str(space), **result))
    return authenticated(req, "instruments", task_handler=search, permission="market.read")


@router.post("/api/v1/instruments/sync-catalog")
def sync_instrument_catalog(req: Request, body: CatalogSyncRequest = CatalogSyncRequest()):
    def run(db, space, user):
        try:
            res = market_reference.sync_catalog(db, space, source=body.source)
        except snapshots.InvalidSample as exc:
            return reply(req, status=502, code=str(exc))
        except ValueError as exc:
            return reply(req, status=422, code=str(exc))
        audit(db, req, "instrument_catalog_sync", user, space)
        reference_cache.invalidate(space, "instrument")
        reference_cache.invalidate(space, "daily_quotes")
        return reply(req, res)
    return authenticated(req, "instrument_catalog_sync", task_handler=run, permission="snapshots.manage")


@router.get("/api/v1/instruments/daily-quotes")
def daily_quotes(req: Request, ids: list[UUID] = Query(min_length=1, max_length=50)):
    def lookup(db, space, user):
        authorized = sample_access(space)
        def load():
            items = {}
            for instrument_id in dict.fromkeys(ids):
                quote = bars.latest_quote(db, space, authorized, instrument_id)
                if quote:
                    items[str(instrument_id)] = quote
            return {"items": items}
        return reply(req, reference_cache.read_through(space, "daily_quotes", [authorized, *ids], 30, load))
    return authenticated(req, "daily-quotes", task_handler=lookup, permission="market.read")

@router.get("/api/v1/instruments/{instrument_id}")
def instrument_detail(req: Request, instrument_id: UUID):
    def detail(db, space, user):
        authorized = sample_access(space)
        def load():
            rows = market_reference.instruments(db, space, authorized, include_delisted=True,
                                               identity=instrument_id)
            return rows[0] if rows else None
        row = reference_cache.read_through(space, "instrument", [authorized, instrument_id], 60, load)
        return reply(req, row) if row is not None else reply(req, status=404, code="missing")
    return authenticated(req, "instrument", task_handler=detail, permission="market.read")

@router.get("/api/v1/instruments/{instrument_id}/realtime")
def realtime_quote(req: Request, instrument_id: UUID):
    import astock_market

    def lookup(db, space, user):
        if not sample_access(space):
            return reply(req, status=404, code="REALTIME_UNAVAILABLE")
        rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
        if not rows:
            return reply(req, status=404, code="REALTIME_UNAVAILABLE")
        row = rows[0]
        lake_id = market_reference.lake_instrument_id(row["market"], row["local_symbol"])
        if not lake_id:
            return reply(req, status=404, code="REALTIME_UNAVAILABLE")
        _, mkt, digits = lake_id.split(":")
        return f"{digits}.{mkt}", space, user

    found = authenticated(req, "realtime", task_handler=lookup, permission="market.read")
    if not isinstance(found, tuple):
        return found
    provider_code, space, user = found
    try:
        data = astock_market.tencent_realtime_quote(provider_code)
    except snapshots.InvalidSample as exc:
        return reply(req, status=502, code=str(exc))
    with engine.begin() as db:
        audit(db, req, "realtime_quote_read", user, space)
    return reply(req, dict(data, instrument_id=str(instrument_id)))

@router.get("/api/v1/instruments/{instrument_id}/fundamental-disclosures")
def fundamental_disclosures(req: Request, instrument_id: UUID, limit: int = Query(default=20, ge=1, le=50)):
    import pit_backtest
    import pit_fundamentals_lake
    import stock_research

    def lookup(db, space, user):
        rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
        if not rows:
            return reply(req, status=404, code="missing")
        try:
            data = stock_research.fundamental_disclosures(
                db,
                space,
                rows[0]["local_symbol"],
                limit,
                pit_backtest.load,
                market=rows[0]["market"],
                lake_loader=pit_fundamentals_lake.read_history_pit,
            )
        except (ValueError, OSError) as error:
            code = str(error) if str(error).startswith("PIT_") else "PIT_DATASET_CHANGED"
            return reply(req, status=409, code=code)
        return reply(req, dict(data, instrument_id=str(instrument_id)))
    return authenticated(req, "fundamental_disclosures", task_handler=lookup, permission="market.read")

@router.get("/api/v1/calendars/{version_id}")
def calendar_detail(req: Request, version_id: UUID, start_date: date | None = None,
                    end_date: date | None = None, as_of: datetime | None = None):
    def detail(db, space, user):
        if (start_date and end_date and end_date < start_date) or (as_of and not as_of.tzinfo):
            return reply(req, status=422, code="invalid")
        authorized = sample_access(space)
        def load():
            params = dict(space=space, authorized=authorized, id=version_id, start=start_date, end=end_date)
            version = db.execute(text("""SELECT market,timezone,source,hash FROM calendar_versions
                WHERE id=:id AND workspace_id=:space AND (source='fixture' OR :authorized)"""), params).first()
            if not version:
                return None
            rows = db.execute(text("""SELECT trade_date,kind,segments FROM calendar_sessions
                WHERE calendar_version_id=:id AND (CAST(:start AS date) IS NULL OR trade_date>=:start)
                AND (CAST(:end AS date) IS NULL OR trade_date<=:end) ORDER BY trade_date"""), params)
            sessions = [dict(trade_date=r.trade_date.isoformat(), kind=r.kind, segments=r.segments) for r in rows]
            return dict(**version._mapping, calendar_version_id=str(version_id), sessions=sessions)
        payload = reference_cache.read_through(space, "calendar", [authorized, version_id, start_date, end_date], 300, load)
        if payload is None:
            return reply(req, status=404, code="missing")
        return reply(req, dict(payload,
                               instant=market_reference.at_instant(db, space, version_id, as_of) if as_of else None))
    return authenticated(req, "calendar", task_handler=detail, permission="market.read")

@router.get("/api/v1/instruments/{instrument_id}/bars")
def daily_bars(req: Request, instrument_id: UUID, snapshot_id: UUID | None = None,
               start: date | None = None, end: date | None = None,
               frequency: Literal["1d"] = "1d", price_basis: Literal["raw", "br"] = "raw",
               adjustment_version_id: UUID | None = None):
    def lookup(db, space, user):
        if (start and end and start > end) or adjustment_version_id is not None:
            return reply(req, status=422, code="invalid")
        try:
            data = bars.history(db, space, sample_access(space), instrument_id, snapshot_id, price_basis, start, end)
        except snapshots.InvalidSample as exc:
            return reply(req, status=409, code=str(exc))
        except (OSError, ValueError, KeyError):
            return reply(req, status=409, code="ARTIFACT_INVALID")
        return reply(req, data) if data else reply(req, status=404, code="missing")
    return authenticated(req, "bars", task_handler=lookup, permission="market.read")

@router.get("/api/v1/watchlists")
def list_groups(req: Request):
    def read(db, space, user):
        return reply(req, dict(workspace_id=str(space), items=watchlists.groups(db, space, user, sample_access(space))))
    return authenticated(req, "watchlists", task_handler=read, permission="market.read")

@router.post("/api/v1/watchlists")
def create_group(req: Request, body: GroupInput):
    def create(db, space, user):
        if body.workspace_id and body.workspace_id != space:
            return reply(req, status=404, code="missing")
        if not body.name.strip() or "\x00" in body.name:
            return reply(req, status=422, code="invalid")
        group = watchlists.create(db, space, user, body.name.strip())
        if not group:
            return reply(req, status=409, code="GROUP_EXISTS")
        audit(db, req, "watchlist_create", user, space)
        return reply(req, group, 201)
    return authenticated(req, "watchlists", task_handler=create, permission="watchlists.manage")

@router.patch("/api/v1/watchlists/{group_id}")
def rename_watchlist_group(req: Request, group_id: UUID, body: GroupInput):
    def rename(db, space, user):
        if not body.name.strip() or "\x00" in body.name:
            return reply(req, status=422, code="invalid")
        outcome, group = watchlists.rename_group(db, space, user, group_id, body.name.strip())
        if outcome == "missing":
            return reply(req, status=404, code="missing")
        if outcome == "GROUP_EXISTS":
            return reply(req, status=409, code="GROUP_EXISTS")
        audit(db, req, "watchlist_rename", user, space)
        return reply(req, group)
    return authenticated(req, "watchlists", task_handler=rename, permission="watchlists.manage")

@router.delete("/api/v1/watchlists/{group_id}")
def delete_watchlist_group(req: Request, group_id: UUID):
    def remove(db, space, user):
        outcome = watchlists.delete_group(db, space, user, group_id)
        if outcome == "missing":
            return reply(req, status=404, code="missing")
        audit(db, req, "watchlist_delete", user, space)
        return reply(req, dict(id=str(group_id), deleted=True))
    return authenticated(req, "watchlists", task_handler=remove, permission="watchlists.manage")

def _market_context(req: Request, action: str, instrument_id: UUID | None = None):
    """Authorize and load the catalog inside the session transaction; lake work runs afterwards."""
    import market_data

    def lookup(db, space, user):
        authorized = sample_access(space)
        directory = market_data.catalog(db, space, authorized)
        entry = None
        if instrument_id is not None:
            rows = market_reference.instruments(db, space, authorized, include_delisted=True, identity=instrument_id)
            if not rows:
                return reply(req, status=404, code="missing")
            entry = dict(rows[0], lake_id=market_reference.lake_instrument_id(rows[0]["market"], rows[0]["local_symbol"]))
        return space, authorized, directory, entry
    return authenticated(req, action, task_handler=lookup, permission="market.read")


def _snapshot_rows(space, authorized, directory):
    import market_data

    out = {}
    with engine.connect() as db:
        for entry in directory:
            quote = bars.latest_quote(db, space, authorized, entry["instrument_id"])
            if not quote:
                continue
            close, prev = float(quote["close"]), float(quote["previous_close"] or 0) or None
            out[entry["instrument_id"]] = dict(
                trade_date=quote["trade_date"], open=float(quote["open"]), high=float(quote["high"]),
                low=float(quote["low"]), close=close, prev_close=prev,
                change=round(close - prev, 4) if prev else None, return_1=close / prev - 1 if prev else None,
                volume=market_data._num(quote["volume_shares"]), turnover=market_data._num(quote["turnover_amount"]))
    return out


@router.get("/api/v1/market/quotes")
def market_quotes(req: Request, query: str = Query("", max_length=64), market: str | None = Query(None, max_length=8),
                  board: Literal["main", "chinext", "star", "bj"] | None = None,
                  industry: str | None = Query(None, max_length=64),
                  sort: str = Query("turnover", max_length=32), order: Literal["asc", "desc"] = "desc",
                  page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100),
                  include_delisted: bool = False, exclude_st: bool = False,
                  ids: list[UUID] | None = Query(None, max_length=100)):
    import market_data

    ctx = _market_context(req, "market_quotes")
    if not isinstance(ctx, tuple):
        return ctx
    space, authorized, directory, _ = ctx
    real = [d for d in directory if d["market"] != "SYNTH"]
    fallback = None
    if ids:
        real = market_data.entries_for(space, authorized, directory, ids)
    if not ids and not real and directory:
        real = directory
        fallback = _snapshot_rows(space, authorized, real[:50])
    return reply(req, market_data.quote_table(
        real, query=query, market=market, board=board, industry=industry, sort=sort, order=order, page=page,
        page_size=page_size, include_delisted=include_delisted, exclude_st=exclude_st,
        ids={str(i) for i in ids} if ids else None, fallback=fallback))


@router.get("/api/v1/market/summary")
def market_summary(req: Request, top_n: int = Query(10, ge=5, le=20)):
    """Market dashboard: indices, breadth, sectors and leaderboards linked to catalog ids."""
    import market_data

    ctx = _market_context(req, "market_summary")
    if not isinstance(ctx, tuple):
        return ctx
    return reply(req, market_data.overview(ctx[2], top_n=top_n))


@router.get("/api/v1/market/resolve")
def market_resolve(req: Request, key: str = Query(min_length=1, max_length=32)):
    import market_data

    ctx = _market_context(req, "market_resolve")
    if not isinstance(ctx, tuple):
        return ctx
    entry = market_data.resolve(ctx[2], key)
    return reply(req, entry) if entry else reply(req, status=404, code="missing")


@router.get("/api/v1/market/stocks/{instrument_id}")
def market_stock(req: Request, instrument_id: UUID):
    import market_data

    ctx = _market_context(req, "market_stock", instrument_id)
    if not isinstance(ctx, tuple):
        return ctx
    space, authorized, directory, entry = ctx
    body = market_data.profile(entry, directory)
    if body["quote"]["close"] is None:
        snap = _snapshot_rows(space, authorized, [entry]).get(entry["instrument_id"])
        if snap:
            body["quote"].update(snap)
    body["live_available"] = bool(authorized and entry["lake_id"])
    return reply(req, body)


@router.get("/api/v1/market/stocks/{instrument_id}/kline")
def market_kline(req: Request, instrument_id: UUID, basis: Literal["raw", "qfq", "hfq"] = "qfq",
                 start: date | None = None, end: date | None = None):
    import market_data

    if start and end and start > end:
        return reply(req, status=422, code="invalid")
    ctx = _market_context(req, "market_kline", instrument_id)
    if not isinstance(ctx, tuple):
        return ctx
    space, authorized, _, entry = ctx
    key = entry["lake_id"]
    if key:
        data = market_data.kline(key, basis, start, end)
        if not data["items"] and authorized and not market_data.raw_history(key):
            if bars._fetch_on_demand_bars(key, "raw", None, None):
                data = market_data.kline(key, basis, start, end)
        if data["items"]:
            return reply(req, dict(data, instrument_id=str(instrument_id)))
    with engine.connect() as db:
        try:
            if not bars.has_snapshot(db, space, authorized, instrument_id):
                return reply(req, status=404, code="missing")
            snap = bars.history(db, space, authorized, instrument_id, None, "raw" if basis == "raw" else "br", start, end)
            raw_last = None
            if basis == "qfq":
                raw = bars.history(db, space, authorized, instrument_id, None, "raw", start, end)
                raw_last = float(raw["items"][-1]["close"]) if raw and raw["items"] else None
        except snapshots.InvalidSample as exc:
            return reply(req, status=409, code=str(exc))
        except (OSError, ValueError, KeyError):
            return reply(req, status=409, code="ARTIFACT_INVALID")
    return reply(req, dict(market_data.snapshot_kline(snap, basis, raw_last), instrument_id=str(instrument_id)))


@router.get("/api/v1/market/compare")
def market_compare(req: Request, ids: list[UUID] = Query(min_length=2, max_length=6),
                   days: int = Query(120, ge=5, le=750)):
    import market_data

    ctx = _market_context(req, "market_compare")
    if not isinstance(ctx, tuple):
        return ctx
    entries = [d for d in market_data.entries_for(ctx[0], ctx[1], ctx[2], ids) if d["lake_id"]]
    if len(entries) < 2:
        return reply(req, status=422, code="invalid")
    return reply(req, market_data.compare(entries, days))


@router.get("/api/v1/market/live-quotes")
def market_live_quotes(req: Request, ids: list[UUID] = Query(min_length=1, max_length=50)):
    import market_data

    ctx = _market_context(req, "market_live_quotes")
    if not isinstance(ctx, tuple):
        return ctx
    space, authorized, directory, _ = ctx
    if not authorized:
        return reply(req, dict(available=False, items={}, restrictions=[]))
    wanted = {d["instrument_id"]: d["lake_id"] for d in market_data.entries_for(space, authorized, directory, ids)
              if d["lake_id"]}
    try:
        quotes = market_data.live_quotes(list(wanted.values()))
    except (OSError, ValueError):
        return reply(req, status=502, code="REALTIME_UNAVAILABLE")
    import astock_market
    return reply(req, dict(available=True, restrictions=astock_market._REALTIME_RESTRICTIONS,
                           items={iid: quotes[k] for iid, k in wanted.items() if k in quotes}))


@router.get("/api/v1/market/overview")
def get_market_overview(req: Request, as_of: date | None = None, top_n: int = Query(default=15, ge=5, le=50)):
    import market_overview
    def lookup(db, space, user):
        return reply(req, market_overview.lake_overview(as_of=as_of, top_n=top_n))
    return authenticated(req, "market_overview", task_handler=lookup, permission="market.read")

@router.get("/api/v1/market/regime")
def get_market_regime(req: Request, as_of: date | None = None):
    import market_regime
    def lookup(db, space, user):
        data = market_regime.get_market_regime(as_of=as_of.isoformat() if as_of else None)
        if not data:
            return reply(req, status=404, code="MARKET_REGIME_UNAVAILABLE")
        return reply(req, data)
    return authenticated(req, "market_regime", task_handler=lookup, permission="market.read")

@router.get("/api/v1/market/quotes/stream")
def stream_market_quotes(
    req: Request,
    symbols: str = Query(default="", max_length=300),
    interval: float = Query(default=3.0, ge=1.0, le=30.0),
    max_events: int = Query(default=20, ge=1, le=60),
    allow_live: bool = False,
    once: bool = False,
):
    import market_stream
    def authorize(db, space, user):
        return space, user
    auth = authenticated(req, "market_quote_stream", task_handler=authorize, permission="market.read")
    if not isinstance(auth, tuple):
        return auth
    space, _ = auth
    sym_list = market_stream.normalize_symbols(symbols)
    effective_live = bool(allow_live and sample_access(space))
    gen = market_stream.stream_quotes(
        sym_list,
        interval_seconds=interval,
        max_events=1 if once else max_events,
        allow_live=effective_live,
    )
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@router.put("/api/v1/watchlists/{group_id}/items/{instrument_id}")
def put_member(req: Request, group_id: UUID, instrument_id: UUID, body: ItemInput, if_match: str | None = Header(None)):
    return change_member(req, group_id, instrument_id, body.note.strip(), if_match)

@router.delete("/api/v1/watchlists/{group_id}/items/{instrument_id}")
def remove_member(req: Request, group_id: UUID, instrument_id: UUID, if_match: str | None = Header(None)):
    return change_member(req, group_id, instrument_id, None, if_match)

@router.get("/api/v1/data-quality")
def data_quality(req: Request, limit: int = Query(20, ge=1, le=50),
                 outcome: Literal["succeeded", "failed"] | None = None,
                 source: Literal["fixture", "zhitu"] | None = None,
                 cursor: str | None = Query(None, max_length=200)):
    before, task, attempt = None, None, None
    if cursor:
        try:
            stamp, identifier, number = cursor.split("|")
            before, task, attempt = datetime.fromisoformat(stamp), UUID(identifier), int(number)
            if before.tzinfo is None or not 1 <= attempt <= 2147483647:
                raise ValueError()
        except (ValueError, OverflowError):
            return reply(req, status=422, code="INVALID_CURSOR")
    def lookup(db, space, user):
        rows = list(db.execute(text("""SELECT q.*,t.source_id FROM sync_quality q
            JOIN tasks t ON t.id=q.task_id
            WHERE t.workspace_id=:space AND t.owner_id=:user
            AND (t.source_id='fixture' OR :authorized)
            AND (CAST(:outcome AS text) IS NULL OR q.outcome=:outcome)
            AND (CAST(:source AS text) IS NULL OR t.source_id=:source)
            AND (CAST(:before AS timestamptz) IS NULL OR
                 (q.created_at,q.task_id,q.attempt) <
                 (CAST(:before AS timestamptz),CAST(:task AS uuid),CAST(:attempt AS integer)))
            ORDER BY q.created_at DESC,q.task_id DESC,q.attempt DESC LIMIT :count"""),
            dict(space=space,user=user,authorized=sample_access(space), outcome=outcome,
                 source=source,before=before,task=task,attempt=attempt,count=limit+1)).mappings())
        more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1] if rows else None
        next_cursor = (f"{last['created_at'].isoformat()}|{last['task_id']}|{last['attempt']}"
                       if more else None)
        return reply(req, dict(items=[dict(task_id=str(r['task_id']),attempt=r['attempt'],
            outcome=r['outcome'],code=r['code'],source_id=r['source_id'],rule_version=r['rule_version'],diagnostic=r['diagnostic'],
            snapshot_id=str(r['snapshot_id']) if r['snapshot_id'] else None,
            created_at=r['created_at'].isoformat()) for r in rows], next_cursor=next_cursor))
    return authenticated(req, "quality", task_handler=lookup, permission="snapshots.manage")

@router.get("/api/v1/data-quality/{task_id}/{attempt}")
def quality_detail(req: Request, task_id: UUID, attempt: int):
    return quality_report(req, task_id, attempt)

@router.get("/api/v1/data-quality/{task_id}/{attempt}/download")
def quality_download(req: Request, task_id: UUID, attempt: int):
    return quality_report(req, task_id, attempt, download=True)

@router.get("/api/v1/data-sources")
def data_sources(req: Request):
    import data_compliance
    def lookup(db,space,user):
        authorized = sample_access(space)
        def load():
            settings = {r.source_id:r for r in db.execute(text("SELECT source_id,enabled,version FROM source_settings WHERE workspace_id=:space"),dict(space=space))}
            return dict(
                items=[dict(source_id=s,enabled=settings[s].enabled if s in settings else True,
                    version=settings[s].version if s in settings else 0,authorized=s=='fixture' or authorized,mode='local_sample') for s in ('fixture','zhitu')],
                catalog=data_compliance.catalog(),
            )
        return reply(req,reference_cache.read_through(space,'data_sources',[authorized],30,load))
    return authenticated(req,'source_read',task_handler=lookup,permission='snapshots.manage')

@router.put("/api/v1/data-sources/{source_id}")
def set_source(req: Request, source_id: Literal['fixture','zhitu'], body: SourceSetting):
    def change(db,space,user):
        if source_id=='zhitu' and not sample_access(space):
            return reply(req,status=404,code='missing')
        old = db.execute(text("SELECT version FROM source_settings WHERE workspace_id=:space AND source_id=:source"),dict(space=space,source=source_id)).first()
        if (old.version if old else 0) != body.expected_version:
            return reply(req,status=409,code='VERSION_CONFLICT')
        version = body.expected_version+1
        db.execute(text("INSERT INTO source_settings VALUES (:space,:source,:enabled,:version) ON CONFLICT(workspace_id,source_id) DO UPDATE SET enabled=EXCLUDED.enabled,version=EXCLUDED.version"),dict(space=space,source=source_id,enabled=body.enabled,version=version))
        audit(db,req,'source_configured',user,space)
        reference_cache.invalidate(space,'data_sources')
        return reply(req,dict(source_id=source_id,enabled=body.enabled,version=version))
    return authenticated(req,'source_config',task_handler=change,permission='snapshots.manage')

@router.post('/api/v1/pit-datasets')
def submit_pit_dataset(req: Request, body: PitDatasetSubmit, idempotency_key: UUID = Header()):
    def submit(db, space, user):
        try:
            task, created = pit_data.submit(db, space, user, idempotency_key, body.codes, body.start_date, body.end_date)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        if created:
            audit(db, req, 'pit_prepare_submit', user, space)
        return reply(req, dict(task_id=task), 202 if created else 200)
    return authenticated(req, 'pit_prepare', task_handler=submit, permission='pit.manage')

@router.get('/api/v1/pit-datasets')
def list_pit_datasets(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text(
            "SELECT id,version,instrument_count,start_date,end_date,requests_used,created_at "
            "FROM pit_datasets WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50"),
            dict(space=space))
        return reply(req, dict(items=[dict(id=str(r.id), version=r.version, instrument_count=r.instrument_count,
                                           start_date=r.start_date.isoformat(), end_date=r.end_date.isoformat(),
                                           requests_used=r.requests_used, created_at=r.created_at.isoformat()) for r in rows]))
    return authenticated(req, 'pit_list', task_handler=lookup, permission='pit.manage')

@router.get('/api/v1/pit-lake/status')
def pit_lake_status(req: Request):
    import pit_lake
    import pit_lake_engine
    import pit_lake_reference
    def lookup(db, space, user):
        data = pit_lake.stats()
        data['engine'] = pit_lake_engine.engine_capabilities()
        data['reference'] = pit_lake_reference.load_manifest()
        return reply(req, data)
    return authenticated(req, 'pit_lake_status', task_handler=lookup, permission='pit.manage')


@router.get('/api/v1/pit-lake/health')
def pit_lake_health(req: Request):
    import pit_lake_engine
    def lookup(db, space, user):
        return reply(req, pit_lake_engine.lake_health_report())
    return authenticated(req, 'pit_lake_health', task_handler=lookup, permission='pit.manage')


class LakeJobSubmitRequest(BaseModel, extra="forbid"):
    kind: Literal[
        "sync_market",
        "sync_universe",
        "sync_fundamentals",
        "sync_industries",
        "sync_benchmarks",
        "sync_catalog",
        "rebuild_reference",
        "sync_moneyflow",
        "backfill_history",
    ]
    params: dict = Field(default_factory=dict)


@router.get('/api/v1/pit-lake/jobs')
def list_pit_lake_jobs(req: Request, limit: int = Query(default=20, ge=1, le=50)):
    import pit_lake_jobs
    def lookup(db, space, user):
        return reply(req, dict(items=pit_lake_jobs.list_jobs(str(space), limit=limit)))
    return authenticated(req, 'pit_lake_jobs', task_handler=lookup, permission='pit.manage')


@router.post('/api/v1/pit-lake/jobs')
def submit_pit_lake_job(req: Request, body: LakeJobSubmitRequest):
    import pit_lake_jobs

    def run(db, space, user):
        params = dict(body.params or {})
        if body.kind == "sync_market":
            try:
                sd = date.fromisoformat(str(params.get("start_date") or ""))
                ed = date.fromisoformat(str(params.get("end_date") or ""))
            except ValueError:
                return reply(req, status=422, code="invalid")
            if ed < sd or (ed - sd).days > 60:
                return reply(req, status=422, code="invalid")
        elif body.kind == "sync_universe":
            codes = params.get("codes")
            if not isinstance(codes, list) or not codes:
                return reply(req, status=422, code="invalid")
            try:
                sd = date.fromisoformat(str(params.get("start_date") or ""))
                ed = date.fromisoformat(str(params.get("end_date") or ""))
            except ValueError:
                return reply(req, status=422, code="invalid")
            if ed < sd:
                return reply(req, status=422, code="invalid")
        elif body.kind == "sync_fundamentals":
            sy = int(params.get("start_year", 2022))
            ey = int(params.get("end_year", date.today().year))
            if ey < sy or sy < 2018 or ey > 2030:
                return reply(req, status=422, code="invalid")
        elif body.kind == "backfill_history":
            try:
                sd = date.fromisoformat(str(params.get("start_date") or "2015-01-01"))
                ed = date.fromisoformat(str(params.get("end_date") or "2021-12-31"))
            except ValueError:
                return reply(req, status=422, code="invalid")
            if ed < sd or sd.year < 2005:
                return reply(req, status=422, code="invalid")

        db_cb = None
        if body.kind == "sync_market":
            def _after_market():
                with engine.begin() as bg_db:
                    res = market_reference.sync_catalog(bg_db, space, source="lake")
                    reference_cache.invalidate(space, "instrument")
                    reference_cache.invalidate(space, "daily_quotes")
                    return res
            db_cb = _after_market
        elif body.kind == "sync_catalog":
            src = str(params.get("source") or "auto")
            def _run_catalog():
                with engine.begin() as bg_db:
                    res = market_reference.sync_catalog(bg_db, space, source=src)
                    reference_cache.invalidate(space, "instrument")
                    reference_cache.invalidate(space, "daily_quotes")
                    return res
            db_cb = _run_catalog
        elif body.kind == "sync_industries":
            def _backfill_ind():
                import official_market_data as omd
                lookup = omd.get_cached_industry_lookup()
                if lookup is None:
                    return 0
                with engine.begin() as bg_db:
                    db_rows = bg_db.execute(
                        text("SELECT id, local_symbol, industry FROM instruments WHERE workspace_id=:space AND status!='delisted'"),
                        dict(space=space),
                    ).all()
                    updates = []
                    for r in db_rows:
                        cur_ind = str(r.industry or "").strip()
                        if not cur_ind or cur_ind.upper() == "UNKNOWN":
                            resolved = lookup(str(r.local_symbol), None)
                            if resolved:
                                updates.append(dict(id=r.id, space=space, ind=resolved))
                    if updates:
                        bg_db.execute(
                            text("UPDATE instruments SET industry=:ind WHERE workspace_id=:space AND id=:id"),
                            updates,
                        )
                    return len(updates)
            db_cb = _backfill_ind

        try:
            job = pit_lake_jobs.submit_job(str(space), str(user), body.kind, params, db_callback=db_cb)
        except RuntimeError as exc:
            return reply(req, status=409, code=str(exc))
        except ValueError as exc:
            return reply(req, status=422, code=str(exc))
        audit(db, req, f"pit_lake_job_{body.kind}", user, space)
        return reply(req, job, status=202)

    return authenticated(req, 'pit_lake_job_submit', task_handler=run, permission='pit.manage')

@router.get('/api/v1/pit-lake/cross-section')
def pit_lake_cross_section(req: Request, as_of: date | None = None, limit: int = Query(default=100, ge=1, le=500)):
    import market_overview
    import pit_lake_engine
    def lookup(db, space, user):
        panel = pit_lake_engine.query_lake_cross_section(
            as_of=as_of,
            industry_lookup=market_overview._get_sw_lookup(),
        )
        return reply(req, {**panel, 'items': panel['items'][:limit]})
    return authenticated(req, 'pit_lake_cross_section', task_handler=lookup, permission='pit.manage')

@router.post('/api/v1/pit-lake/sync-plan')
def pit_lake_sync_plan(req: Request, body: PitDatasetSubmit):
    import pit_lake_engine
    def plan(db, space, user):
        return reply(req, pit_lake_engine.build_sync_plan(body.codes, body.start_date, body.end_date))
    return authenticated(req, 'pit_lake_sync_plan', task_handler=plan, permission='pit.manage')

@router.post('/api/v1/pit-lake/sync')
def pit_lake_sync(req: Request, body: PitDatasetSubmit):
    import pit_lake_engine
    def run(db, space, user):
        res = pit_lake_engine.sync_universe_incremental(body.codes, body.start_date, body.end_date)
        audit(db, req, 'pit_lake_sync', user, space)
        return reply(req, res)
    return authenticated(req, 'pit_lake_sync', task_handler=run, permission='pit.manage')


class MarketLakeSyncRequest(BaseModel, extra="forbid"):
    start_date: date
    end_date: date
    refresh_meta: bool = True
    force: bool = False


@router.get('/api/v1/market/snapshot')
def get_market_snapshot(
    req: Request,
    board: Literal["all", "kcb", "cyb", "bj"] = "all",
    limit: int = Query(default=200, ge=1, le=6000),
):
    import astock_market

    def lookup(db, space, user):
        rows = astock_market.market_snapshot(board=board)
        return reply(req, dict(
            source="tencent_market_snapshot",
            board=board,
            total=len(rows),
            items=rows[:limit],
        ))
    return authenticated(req, 'market_snapshot', task_handler=lookup, permission='market.read')


@router.post('/api/v1/pit-lake/sync-market')
def pit_lake_sync_market(req: Request, body: MarketLakeSyncRequest):
    import pit_lake_engine

    def run(db, space, user):
        if body.end_date < body.start_date or (body.end_date - body.start_date).days > 60:
            return reply(req, status=422, code='invalid')
        res = pit_lake_engine.sync_market_tdx_range(
            body.start_date,
            body.end_date,
            refresh_meta=body.refresh_meta,
            force=body.force,
        )
        try:
            res["catalog_sync"] = market_reference.sync_catalog(db, space, source="lake")
            reference_cache.invalidate(space, "instrument")
            reference_cache.invalidate(space, "daily_quotes")
        except Exception:
            pass
        audit(db, req, 'pit_lake_sync_market', user, space)
        return reply(req, res)
    return authenticated(req, 'pit_lake_sync_market', task_handler=run, permission='pit.manage')


class BenchmarkSyncRequest(BaseModel, extra="forbid"):
    index_code: Literal["000300", "000905", "000016", "000852"] = "000300"
    end_date: date | None = None
    prefer_lake: bool = True


@router.post('/api/v1/benchmarks/sync')
def sync_benchmark_inputs(req: Request, body: BenchmarkSyncRequest):
    from datetime import timedelta
    import official_constituents as oc
    import official_market_data as omd

    def run(db, space, user):
        end_d = body.end_date or date.today()
        start_d = end_d - timedelta(days=90)
        try:
            daily = omd.refresh_benchmark_daily(body.index_code, start_d.isoformat(), end_d.isoformat())
        except Exception:
            daily = []
        res = oc.sync_benchmark_sector_inputs(
            body.index_code,
            end_date=end_d.isoformat(),
            sleep_seconds=0.05,
            prefer_lake=body.prefer_lake,
        )
        res["benchmark_daily_rows"] = len(daily)
        audit(db, req, 'benchmark_sync', user, space)
        return reply(req, res)
    return authenticated(req, 'benchmark_sync', task_handler=run, permission='pit.manage')


@router.get('/api/v1/market/lake/fundamentals/status')
def read_lake_fundamentals_status(req: Request):
    import pit_fundamentals_lake
    def lookup(db, space, user):
        return reply(req, pit_fundamentals_lake.status())
    return authenticated(req, 'lake_fundamentals_status', task_handler=lookup, permission='market.read')


class FundamentalsSyncRequest(BaseModel, extra="forbid"):
    start_year: int = Field(default=2022, ge=2018, le=2030)
    end_year: int = Field(default=2026, ge=2018, le=2030)
    force: bool = False


@router.post('/api/v1/market/lake/fundamentals/sync')
def sync_lake_fundamentals(req: Request, body: FundamentalsSyncRequest):
    import pit_fundamentals_lake
    def run(db, space, user):
        if body.end_year < body.start_year:
            return reply(req, status=422, code='invalid')
        today = date.today()
        quarters: list[tuple[int, int]] = []
        for y in range(body.start_year, body.end_year + 1):
            for q in (1, 2, 3, 4):
                q_end = date(y, q * 3, 31 if q in (1, 4) else 30)
                if q_end <= today:
                    quarters.append((y, q))
        res = pit_fundamentals_lake.sync_quarters_eastmoney(quarters, force=body.force)
        audit(db, req, 'pit_lake_sync_fundamentals', user, space)
        return reply(req, res)
    return authenticated(req, 'pit_lake_sync_fundamentals', task_handler=run, permission='pit.manage')


@router.get('/api/v1/market/lake/fundamentals/{instrument_id}')
def read_lake_fundamentals_history(req: Request, instrument_id: str, as_of: str | None = None, limit: int = Query(8, ge=1, le=32)):
    import pit_fundamentals_lake
    def lookup(db, space, user):
        eff_as_of = as_of or date.today().isoformat()
        rows = pit_fundamentals_lake.read_history_pit(instrument_id, eff_as_of, limit=limit)
        return reply(req, dict(instrument_id=instrument_id, as_of=eff_as_of, items=rows))
    return authenticated(req, 'lake_fundamentals_read', task_handler=lookup, permission='market.read')


class IndustrySyncRequest(BaseModel):
    refresh_sw: bool = False
    max_fetch: int = Field(default=80, ge=0, le=300)
    backfill_catalog: bool = True


@router.post('/api/v1/pit-lake/industries/sync')
def sync_pit_lake_industries(req: Request, body: IndustrySyncRequest):
    import market_overview
    import official_market_data as omd
    import pit_lake_engine

    def run(db, space, user):
        sw_refreshed = False
        if body.refresh_sw or not omd.load_sw_history():
            omd.fetch_sw_industry_history()
            sw_refreshed = True

        # Collect active listed A-share symbols from latest PIT lake cross-section
        panel = pit_lake_engine.query_lake_cross_section()
        symbols = [str(x["instrument_id"]) for x in (panel.get("items") or []) if x.get("instrument_id")]
        db_rows = db.execute(
            text("SELECT id, local_symbol, industry FROM instruments WHERE workspace_id=:space AND status!='delisted'"),
            dict(space=space),
        ).all()

        res = omd.sync_missing_industries(symbols, max_fetch=body.max_fetch)

        catalog_updated = 0
        if body.backfill_catalog:
            lookup = omd.get_cached_industry_lookup()
            if lookup is not None:
                updates = []
                for r in db_rows:
                    cur_ind = str(r.industry or "").strip()
                    if not cur_ind or cur_ind.upper() == "UNKNOWN":
                        resolved = lookup(str(r.local_symbol), None)
                        if resolved:
                            updates.append(dict(id=r.id, space=space, ind=resolved))
                if updates:
                    db.execute(
                        text("UPDATE instruments SET industry=:ind WHERE workspace_id=:space AND id=:id"),
                        updates,
                    )
                    catalog_updated = len(updates)

        pit_lake_engine.clear_cross_section_cache()
        market_overview.clear_cache()
        audit(db, req, 'pit_lake_sync_industries', user, space)
        return reply(req, dict(sw_refreshed=sw_refreshed, catalog_updated=catalog_updated, **res))

    return authenticated(req, 'pit_lake_sync_industries', task_handler=run, permission='pit.manage')


# ---------------------------------------------------------------------------
# P0: Unified Data Center Overview (7 Data Domains + Automated Schedule SLA)
# ---------------------------------------------------------------------------

@router.get('/api/v1/data-center/overview')
def data_center_overview(req: Request):
    import data_providers
    import pit_lake_engine
    import pit_lake_versions
    import task_schedules

    def lookup(db, space, user):
        health = pit_lake_engine.lake_health_report()

        # Industry coverage from real A-share catalog
        ind_row = db.execute(text("""
            SELECT COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE industry IS NOT NULL AND btrim(industry) != '' AND upper(btrim(industry)) != 'UNKNOWN') AS mapped
            FROM instruments
            WHERE workspace_id = :space AND exchange IN ('XSHG', 'XSHE', 'XBSE') AND status != 'delisted'
        """), dict(space=space)).first()
        ind_total = int(ind_row.total or 0) if ind_row else 0
        ind_mapped = int(ind_row.mapped or 0) if ind_row else 0
        industry_coverage = dict(
            total=ind_total,
            mapped=ind_mapped,
            missing=max(0, ind_total - ind_mapped),
            coverage_pct=round(ind_mapped * 100.0 / ind_total, 2) if ind_total > 0 else 0.0,
        )

        # News & announcements domain health
        news_row = db.execute(text("""
            SELECT COUNT(*) AS total,
                   MAX(created_at) AS latest_at,
                   COUNT(*) FILTER (WHERE created_at >= now() - interval '7 days') AS last_7d
            FROM news_items
            WHERE workspace_id = :space
        """), dict(space=space)).first()
        news_sources = [
            dict(source_id=r.source_id, count=int(r.cnt))
            for r in db.execute(text("""
                SELECT ns.source_id, COUNT(*) AS cnt
                FROM news_sources ns JOIN news_items ni ON ni.id = ns.item_id
                WHERE ni.workspace_id = :space
                GROUP BY ns.source_id
                ORDER BY cnt DESC
            """), dict(space=space)).all()
        ]
        news_domain = dict(
            total=int(news_row.total or 0) if news_row else 0,
            last_7d=int(news_row.last_7d or 0) if news_row else 0,
            latest_at=news_row.latest_at.isoformat() if (news_row and news_row.latest_at) else None,
            sources=news_sources,
        )

        # Automated data-pipeline schedules SLA
        data_schedule_kinds = {"market_lake_sync", "benchmark_sync", "news_import", "pit_prepare", "intraday_monitor"}
        all_scheds = task_schedules.list_for_owner(db, space, user)
        schedules_sla = [s for s in all_scheds if s.get("kind") in data_schedule_kinds]

        # P1 version tags count + P3 active provider
        versions = pit_lake_versions.list_version_tags(str(space), limit=5)
        providers = data_providers.list_providers()

        return reply(req, dict(
            health=health,
            industry_coverage=industry_coverage,
            news_domain=news_domain,
            schedules_sla=schedules_sla,
            version_count=len(versions),
            latest_version=versions[0] if versions else None,
            active_provider=providers["active_provider"],
        ))

    return authenticated(req, 'data_center_overview', task_handler=lookup, permission='pit.manage')


# ---------------------------------------------------------------------------
# P1: Immutable PIT Data Lake Version Tags & Drift Verification
# ---------------------------------------------------------------------------

class LakeVersionCreateRequest(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=300)


@router.get('/api/v1/pit-lake/versions')
def list_pit_lake_versions(req: Request, limit: int = Query(default=30, ge=1, le=100)):
    import pit_lake_versions

    def lookup(db, space, user):
        return reply(req, dict(items=pit_lake_versions.list_version_tags(str(space), limit=limit)))

    return authenticated(req, 'pit_lake_versions_list', task_handler=lookup, permission='pit.manage')


@router.post('/api/v1/pit-lake/versions')
def create_pit_lake_version(req: Request, body: LakeVersionCreateRequest):
    import pit_lake_versions

    def run(db, space, user):
        try:
            tag = pit_lake_versions.create_version_tag(str(space), body.name, note=body.note, created_by=str(user))
        except ValueError as exc:
            return reply(req, status=422, code=str(exc))
        audit(db, req, 'pit_lake_version_create', user, space)
        return reply(req, tag, status=201)

    return authenticated(req, 'pit_lake_version_create', task_handler=run, permission='pit.manage')


@router.get('/api/v1/pit-lake/versions/{tag_id}/verify')
def verify_pit_lake_version(req: Request, tag_id: str):
    import pit_lake_versions

    def run(db, space, user):
        try:
            res = pit_lake_versions.verify_version_tag(str(space), tag_id)
        except KeyError:
            return reply(req, status=404, code='missing')
        return reply(req, res)

    return authenticated(req, 'pit_lake_version_verify', task_handler=run, permission='pit.manage')


@router.delete('/api/v1/pit-lake/versions/{tag_id}')
def delete_pit_lake_version(req: Request, tag_id: str):
    import pit_lake_versions

    def run(db, space, user):
        ok = pit_lake_versions.delete_version_tag(str(space), tag_id)
        if not ok:
            return reply(req, status=404, code='missing')
        audit(db, req, 'pit_lake_version_delete', user, space)
        return reply(req, dict(deleted=True, tag_id=tag_id))

    return authenticated(req, 'pit_lake_version_delete', task_handler=run, permission='pit.manage')


# ---------------------------------------------------------------------------
# P3: Pluggable Commercial / Public Data Provider Adapters
# ---------------------------------------------------------------------------

class ActiveProviderRequest(BaseModel, extra="forbid"):
    provider_id: str = Field(min_length=1, max_length=64)


@router.get('/api/v1/data-center/providers')
def get_data_providers(req: Request):
    import data_providers

    def lookup(db, space, user):
        return reply(req, data_providers.list_providers())

    return authenticated(req, 'data_providers_list', task_handler=lookup, permission='snapshots.manage')


@router.put('/api/v1/data-center/providers/active')
def set_active_data_provider(req: Request, body: ActiveProviderRequest):
    import data_providers

    def run(db, space, user):
        try:
            res = data_providers.set_active_provider(body.provider_id, updated_by=str(user))
        except ValueError as exc:
            return reply(req, status=422, code=str(exc))
        except RuntimeError as exc:
            return reply(req, status=409, code=str(exc))
        audit(db, req, 'data_provider_switched', user, space)
        return reply(req, res)

    return authenticated(req, 'data_provider_switch', task_handler=run, permission='snapshots.manage')



