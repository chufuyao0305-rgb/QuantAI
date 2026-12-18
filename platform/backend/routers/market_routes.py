"""market routes (split out of app.py)."""
from fastapi import APIRouter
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

@router.get("/api/v1/instruments")
def search_instruments(req: Request, query: str = Query("", max_length=64), market: str | None = None,
                       asset_type: str = "stock", include_delisted: bool = False, trade_date: date | None = None):
    def search(db, space, user):
        items = market_reference.instruments(db, space, sample_access(space), query.strip(), market,
                                             include_delisted, trade_date) if asset_type == "stock" else []
        return reply(req, dict(workspace_id=str(space), items=items))
    return authenticated(req, "instruments", task_handler=search, permission="snapshots.manage")

@router.get("/api/v1/instruments/daily-quotes")
def daily_quotes(req: Request, ids: list[UUID] = Query(min_length=1, max_length=20)):
    def lookup(db, space, user):
        authorized = sample_access(space)
        def load():
            items = {}
            for instrument_id in dict.fromkeys(ids):
                try:
                    history = bars.history(db, space, authorized, instrument_id, None, "raw", None, None)
                except (snapshots.InvalidSample, OSError, ValueError, KeyError):
                    continue
                if history and history["items"]:
                    latest = max(history["items"], key=lambda row: row["trade_date"])
                    items[str(instrument_id)] = dict(latest, source_id=history["source_id"],
                                                     currency=history["currency"])
            return {"items": items}
        return reply(req, reference_cache.read_through(space, "daily_quotes", [authorized, *ids], 30, load))
    return authenticated(req, "daily-quotes", task_handler=lookup, permission="snapshots.manage")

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
    return authenticated(req, "instrument", task_handler=detail, permission="snapshots.manage")

@router.get("/api/v1/instruments/{instrument_id}/realtime")
def realtime_quote(req: Request, instrument_id: UUID):
    import zhitu_realtime

    def lookup(db, space, user):
        if not sample_access(space):
            return reply(req, status=403, code="forbidden")
        rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
        codes = [m["provider_symbol"] for row in rows for m in row["mappings"] if m["provider"] == "zhitu"]
        if not codes:
            return reply(req, status=404, code="REALTIME_UNAVAILABLE")
        return codes[-1], space, user

    found = authenticated(req, "realtime", task_handler=lookup, permission="snapshots.manage")
    if not isinstance(found, tuple):
        return found
    provider_code, space, user = found
    try:
        data = zhitu_realtime.quote(provider_code)
    except snapshots.InvalidSample as exc:
        return reply(req, status=503 if str(exc) == "ONLINE_TOKEN_MISSING" else 502, code=str(exc))
    with engine.begin() as db:
        audit(db, req, "realtime_quote_read", user, space)
    return reply(req, dict(data, instrument_id=str(instrument_id)))

@router.get("/api/v1/instruments/{instrument_id}/fundamental-disclosures")
def fundamental_disclosures(req: Request, instrument_id: UUID, limit: int = Query(default=20, ge=1, le=50)):
    import pit_backtest
    import stock_research

    def lookup(db, space, user):
        if not sample_access(space):
            return reply(req, status=403, code="forbidden")
        rows = market_reference.instruments(db, space, True, include_delisted=True, identity=instrument_id)
        if not rows:
            return reply(req, status=404, code="missing")
        try:
            data = stock_research.fundamental_disclosures(
                db, space, rows[0]["local_symbol"], limit, pit_backtest.load, market=rows[0]["market"]
            )
        except (ValueError, OSError) as error:
            code = str(error) if str(error).startswith("PIT_") else "PIT_DATASET_CHANGED"
            return reply(req, status=409, code=code)
        return reply(req, dict(data, instrument_id=str(instrument_id)))
    return authenticated(req, "fundamental_disclosures", task_handler=lookup, permission="snapshots.manage")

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
    return authenticated(req, "calendar", task_handler=detail, permission="snapshots.manage")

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
    return authenticated(req, "bars", task_handler=lookup, permission="snapshots.manage")

@router.get("/api/v1/watchlists")
def list_groups(req: Request):
    def read(db, space, user):
        return reply(req, dict(workspace_id=str(space), items=watchlists.groups(db, space, user, sample_access(space))))
    return authenticated(req, "watchlists", task_handler=read, permission="snapshots.manage")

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
    return authenticated(req, "watchlists", task_handler=create, permission="snapshots.manage")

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
    def lookup(db,space,user):
        authorized = sample_access(space)
        def load():
            settings = {r.source_id:r for r in db.execute(text("SELECT source_id,enabled,version FROM source_settings WHERE workspace_id=:space"),dict(space=space))}
            return dict(items=[dict(source_id=s,enabled=settings[s].enabled if s in settings else True,
                version=settings[s].version if s in settings else 0,authorized=s=='fixture' or authorized,mode='local_sample') for s in ('fixture','zhitu')])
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
        if not sample_access(space):
            return reply(req, status=403, code='forbidden')
        enabled = db.scalar(
            text("SELECT enabled FROM source_settings WHERE workspace_id=:space AND source_id='zhitu'"),
            dict(space=space),
        )
        if enabled is False:
            return reply(req, status=409, code='SOURCE_DISABLED')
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
    def lookup(db, space, user):
        return reply(req, pit_lake.stats())
    return authenticated(req, 'pit_lake_status', task_handler=lookup, permission='pit.manage')
