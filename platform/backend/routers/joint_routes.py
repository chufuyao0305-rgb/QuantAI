"""joint routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.get('/api/v1/joint-mappings')
def list_joint_mappings(req: Request):
    def lookup(db,space,user):
        try: return reply(req,dict(items=joint_screens.mappings(db,space)))
        except ValueError as error: return joint_error(req,error)
    return authenticated(req,'joint_mapping_read',task_handler=lookup,permission='joint.manage')

@router.post('/api/v1/joint-mappings')
def create_joint_mapping(req: Request,body: joint_screens.Mapping):
    def save(db,space,user):
        row,created=joint_screens.create_mapping(db,space,user,body)
        if created: audit(db,req,'joint_mapping_created',user,space)
        return reply(req,row,201 if created else 200)
    return authenticated(req,'joint_mapping_create',task_handler=save,permission='joint.mapping.manage')

@router.get('/api/v1/joint-screens/lake-sources')
def list_joint_lake_sources(req: Request):
    def lookup(db,space,user):
        return reply(req,dict(items=joint_screens.lake_sources(db,space)))
    return authenticated(req,'joint_lake_sources_read',task_handler=lookup,permission='joint.manage')

@router.get('/api/v1/joint-screens/screen-sources')
def list_joint_screen_sources(req: Request):
    def lookup(db,space,user):
        return reply(req,dict(items=joint_screens.screen_sources(db,space)))
    return authenticated(req,'joint_screen_sources_read',task_handler=lookup,permission='joint.manage')

@router.get('/api/v1/joint-screens/divergence-stats')
def read_joint_divergence_stats(req: Request,mode: str=Query('deepseek_live'),limit: int=Query(30,ge=1,le=50)):
    def lookup(db,space,user):
        try: return reply(req,joint_screens.divergence_stats(db,space,user,mode=mode,limit=limit))
        except ValueError as error: return joint_error(req,error)
    return authenticated(req,'joint_divergence_stats_read',task_handler=lookup,permission='joint.manage')

@router.post('/api/v1/joint-screens/precheck')
def joint_precheck(req: Request,body: joint_screens.Input):
    def check(db,space,user):
        try: result=joint_screens.precheck(db,space,user,body)
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        audit(db,req,'joint_precheck',user,space)
        return reply(req,result)
    return authenticated(req,'joint_precheck',task_handler=check,permission='joint.manage')

@router.post('/api/v1/joint-screens')
def submit_joint_screen(req: Request,body: joint_screens.Submission,idempotency_key: UUID=Header()):
    def save(db,space,user):
        values=body.model_dump(exclude={'precheck_token'})
        try: task,created=joint_screens.submit(db,space,user,idempotency_key,body.precheck_token,joint_screens.Input(**values))
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        if created: audit(db,req,'joint_screen_submitted',user,space)
        return reply(req,joint_screens.read(db,space,user,task),202 if created else 200)
    return authenticated(req,'joint_screen_submit',task_handler=save,permission='joint.manage')

@router.get('/api/v1/joint-screens')
def list_joint_screens(req: Request,before: UUID | None=None,limit:int=Query(20,ge=1,le=50)):
    def lookup(db,space,user):
        # NOTE: 列表接口仅做轻量摘要与哈希核验，避免逐行触发 aggregate()/Parquet 读取造成 N+1；
        # 完整溯源校验保留在详情接口 /api/v1/joint-screens/{task_id} 与导出接口。
        rows=db.execute(
            text(
                "SELECT t.id,t.status,t.created_at,j.inputs,j.sha256 AS input_sha256,"
                "r.payload,r.sha256 AS result_sha256 "
                "FROM tasks t JOIN joint_runs j ON j.task_id=t.id "
                "LEFT JOIN task_results r ON r.task_id=t.id "
                "WHERE t.workspace_id=:space AND t.owner_id=:user "
                "AND (CAST(:before AS uuid) IS NULL OR t.id<:before) "
                "ORDER BY t.id DESC LIMIT :limit"
            ),
            dict(space=space,user=user,before=before,limit=limit),
        ).all()
        queued_ids=[r.id for r in rows if r.status=='queued']
        evaluating_parents:set=set()
        if queued_ids:
            evaluating_parents=set(db.scalars(
                text(
                    "SELECT DISTINCT c.parent_id FROM joint_children c "
                    "JOIN tasks ct ON ct.id=c.task_id "
                    "WHERE c.parent_id = ANY(:ids) "
                    "AND ct.status NOT IN ('succeeded','failed','cancelled')"
                ),
                dict(ids=queued_ids),
            ).all())
        items=[]
        for r in rows:
            input_ok=(isinstance(r.inputs,dict) and joint_screens.digest(r.inputs)==r.input_sha256)
            payload_ok=(r.payload is None) or (isinstance(r.payload,dict) and joint_screens.digest(r.payload)==r.result_sha256)
            valid=input_ok and payload_ok
            completion=r.payload.get('completion') if valid and isinstance(r.payload,dict) else None
            phase='evaluating' if r.status=='queued' and r.id in evaluating_parents else r.status
            items.append(dict(task_id=str(r.id),status=r.status,created_at=r.created_at.isoformat(),integrity_valid=valid,
                              phase=phase,
                              completion=completion,
                              can_cancel=r.status in ('queued','running')))
        return reply(req,dict(items=items,next_cursor=items[-1]['task_id'] if len(items)==limit else None))
    return authenticated(req,'joint_screen_list',task_handler=lookup,permission='joint.manage')

@router.get('/api/v1/joint-screens/{task_id}')
def read_joint_screen(req: Request,task_id: UUID):
    return access_joint_screen(req,task_id)

@router.get('/api/v1/joint-screens/{task_id}/export')
def export_joint_screen(req: Request,task_id: UUID):
    return access_joint_screen(req,task_id,True)

@router.post('/api/v1/joint-screens/{task_id}/cancel')
def cancel_joint_screen(req: Request,task_id: UUID,body: Cancel):
    def save(db,space,user):
        try: status=joint_screens.cancel(db,space,user,task_id,body.reason)
        except ValueError as error: return joint_error(req,error)
        audit(db,req,'joint_screen_cancelled',user,space)
        return reply(req,dict(status=status),202 if status in ('cancel_requested','pending') else 200)
    return authenticated(req,'joint_screen_cancel',task_handler=save,permission='joint.manage')

@router.post('/api/v1/joint-screens/{task_id}/drafts')
def create_joint_draft(req: Request,task_id: UUID,body: joint_screens.Draft,idempotency_key: UUID=Header()):
    def save(db,space,user):
        try: draft,created=joint_screens.draft(db,space,user,task_id,idempotency_key,body)
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
        if created: audit(db,req,'joint_draft_created',user,space)
        return reply(req,draft,201 if created else 200)
    return authenticated(req,'joint_draft_create',task_handler=save,permission='joint.manage')

@router.get('/api/v1/joint-drafts')
def list_joint_drafts(req: Request,before:UUID | None=None,limit:int=Query(20,ge=1,le=50)):
    def lookup(db,space,user):
        rows=db.execute(text('SELECT id,parent_id,created_at FROM joint_drafts WHERE workspace_id=:space AND owner_id=:user AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),dict(space=space,user=user,before=before,limit=limit))
        items=[]
        for r in rows:
            try: joint_screens.read_draft(db,space,user,r.id);valid=True
            except (ValueError,OSError): valid=False
            items.append(dict(id=str(r.id),parent_task_id=str(r.parent_id),created_at=r.created_at.isoformat(),executable=False,integrity_valid=valid))
        return reply(req,dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None))
    return authenticated(req,'joint_draft_list',task_handler=lookup,permission='joint.manage')

@router.get('/api/v1/joint-drafts/{draft_id}')
def read_joint_draft(req: Request,draft_id:UUID):
    def lookup(db,space,user):
        try: return reply(req,joint_screens.read_draft(db,space,user,draft_id))
        except (ValueError,OSError) as error:
            return joint_error(req,error if isinstance(error,ValueError) else ValueError('JOINT_SOURCE_UNAVAILABLE'))
    return authenticated(req,'joint_draft_read',task_handler=lookup,permission='joint.manage')

@router.get('/api/v1/joint-mappings/{mapping_id}')
def read_joint_mapping(req: Request,mapping_id:UUID):
    def lookup(db,space,user):
        try: return reply(req,joint_screens.mapping(db,space,mapping_id))
        except ValueError as error: return joint_error(req,error)
    return authenticated(req,'joint_mapping_read',task_handler=lookup,permission='joint.manage')
