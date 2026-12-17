"""ops routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.get("/api/v1/audit-events")
def audit_history(req: Request, limit: int = Query(20, ge=1, le=50),
                  action: str | None = Query(None, min_length=1, max_length=80),
                  cursor: str | None = Query(None, max_length=150)):
    before, identifier = None, None
    if cursor:
        try:
            stamp, event_id = cursor.split("|")
            before, identifier = datetime.fromisoformat(stamp), UUID(event_id)
            if before.tzinfo is None:
                raise ValueError()
        except (ValueError, OverflowError):
            return reply(req, status=422, code="INVALID_CURSOR")
    def lookup(db, space, user):
        rows = list(db.execute(text("""SELECT id,actor_id,action,request_id,created_at
            FROM audit_events WHERE workspace_id=:space
            AND (CAST(:action AS text) IS NULL OR action=:action)
            AND (CAST(:before AS timestamptz) IS NULL OR (created_at,id) <
                 (CAST(:before AS timestamptz),CAST(:identifier AS uuid)))
            ORDER BY created_at DESC,id DESC LIMIT :count"""),
            dict(space=space, action=action, before=before, identifier=identifier,count=limit+1)).mappings())
        more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1] if rows else None
        return reply(req, dict(items=[dict(id=str(r['id']),actor_id=str(r['actor_id']) if r['actor_id'] else None,
            action=r['action'],request_id=str(r['request_id']),created_at=r['created_at'].isoformat()) for r in rows],
            next_cursor=f"{last['created_at'].isoformat()}|{last['id']}" if more else None))
    return authenticated(req, "audit_read", task_handler=lookup, permission="audit.read")

@router.get('/api/v1/health/live')
def liveness(req: Request):
    return reply(req,dict(alive=True))

@router.get('/api/v1/health/ready')
def readiness(req: Request):
    def inspect(db,space,user):
        result=operations.readiness(db,snapshots.ROOT)
        return reply(req,dict(ready=all(result.values()),checks=result),status=200 if all(result.values()) else 503)
    try:
        return authenticated(req,'readiness',task_handler=inspect,permission='audit.read')
    except SQLAlchemyError:
        return reply(req,status=503,code='unavailable')

@router.get('/api/v1/maintenance/backups')
def list_maintenance_backups(req: Request):
    def lookup(db, space, user):
        rows = db.execute(text("""SELECT release_id, source_revision, target_revision,
            backup_manifest_sha256, applied_at FROM release_history ORDER BY id DESC LIMIT 50""")).mappings()
        return reply(req, {"items": [dict(row, applied_at=row["applied_at"].isoformat()) for row in rows]})
    return authenticated(req, 'backup_history_read', permission='members.manage', task_handler=lookup)

@router.get('/api/v1/maintenance/backup-rehearsals')
def list_backup_rehearsals(req: Request):
    import backup_rehearsal
    def list_items(db, space, user):
        configured = bool(backup_rehearsal.configured_container())
        return reply(req, {
            "configured": configured,
            "enabled": configured,
            "items": backup_rehearsal.list_bundles(space),
        })
    return authenticated(req, 'backup_rehearsal_list', permission='members.manage', task_handler=list_items)

@router.post('/api/v1/maintenance/backup-rehearsals')
def create_backup_rehearsal(req: Request):
    import backup_rehearsal
    return run_backup_rehearsal(req, 'backup_rehearsal_created', backup_rehearsal.create)

@router.post('/api/v1/maintenance/backup-rehearsals/{identifier}/restore')
def restore_backup_rehearsal(req: Request, identifier: UUID):
    import backup_rehearsal
    return run_backup_rehearsal(req, 'backup_rehearsal_verified', lambda space: backup_rehearsal.restore(space, identifier))

@router.get('/api/v1/maintenance/application-backups')
def list_application_backups(req: Request):
    return application_backup_request(req, "application_backup_list", None, mutation=False)

@router.post('/api/v1/maintenance/application-backups')
def create_application_backup(req: Request):
    import application_backup
    return application_backup_request(req, "application_backup_created", application_backup.create)

@router.post('/api/v1/maintenance/application-backups/{identifier}/restore')
def restore_application_backup(req: Request, identifier: UUID):
    import application_backup
    return application_backup_request(req, "application_backup_restored", lambda db: application_backup.restore(db, identifier))
