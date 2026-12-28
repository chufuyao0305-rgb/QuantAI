"""ai_config routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403
import model_catalog

router = APIRouter()


@router.get('/api/v1/model-catalog')
def model_catalog_read(req: Request):
    return authenticated(req, 'model_catalog_read', permission='models.read',
                         task_handler=lambda db, space, user: reply(req, model_catalog.public()))

@router.get('/api/v1/model-configs')
def list_models(req: Request):
    def lookup(db, space, user):
        return reply(req, dict(items=model_configs.read(db, space)))
    return authenticated(req, 'model_read', task_handler=lookup, permission='models.read')

@router.post('/api/v1/model-configs')
def create_model(req: Request, body: model_configs.ModelConfig):
    def save(db, space, user):
        result, created = model_configs.create(db, space, user, body)
        if created:
            audit(db, req, 'model_config_created', user, space)
        return reply(req, result, status=201 if created else 200)
    return authenticated(req, 'model_create', task_handler=save, permission='models.manage')

@router.put('/api/v1/model-configs/{config_id}/status')
def set_model_status(req: Request, config_id: UUID, body: model_configs.Status):
    def save(db, space, user):
        try:
            result = model_configs.set_status(db, space, user, config_id, body)
        except ValueError as error:
            return reply(req, status=409, code=str(error))
        if result is None:
            return reply(req, status=404, code='missing')
        audit(db, req, 'model_config_enabled' if body.enabled else 'model_config_disabled', user, space)
        return reply(req, result)
    return authenticated(req, 'model_status', task_handler=save, permission='models.manage')

@router.get('/api/v1/budgets')
def get_budget(req: Request):
    import research_budgets as budgets
    def lookup(db,space,user):
        return reply(req,budgets.read(db,space))
    return authenticated(req,'budget_read',task_handler=lookup,permission='budgets.read')

@router.get('/api/v1/model-usage')
def model_usage(req: Request, model: UUID | None = None, member: UUID | None = None,
                task: UUID | None = None, offset: int = Query(default=0, ge=0, le=100000)):
    import model_management
    def lookup(db, space, user):
        return reply(req, model_management.usage(db, space, str(model) if model else None, member, task, offset))
    return authenticated(req, 'model_usage', task_handler=lookup, permission='budgets.read')

@router.get('/api/v1/model-usage/summary')
def model_usage_summary(req: Request):
    import model_management
    def lookup(db, space, user):
        return reply(req, model_management.summary(db, space))
    return authenticated(req, 'model_usage_summary', task_handler=lookup, permission='budgets.read')

@router.post('/api/v1/model-connectivity/{provider}')
def model_connectivity(req: Request, provider: str):
    import model_management
    def check(db, space, user):
        if provider not in model_catalog.CATALOG:
            return reply(req, status=422, code='INVALID_PROVIDER')
        result = model_management.connectivity(provider)
        audit(db, req, 'model_connectivity_checked', user, space)
        return reply(req, result)
    return authenticated(req, 'model_connectivity', task_handler=check, permission='models.manage')

@router.put('/api/v1/budgets')
def put_budget(req: Request, body: research_budgets.Policy):
    import research_budgets as budgets
    def save(db,space,user):
        try:
            result=budgets.configure(db,space,body)
        except budgets.BudgetError as error:
            return reply(req,status=409,code=str(error))
        audit(db,req,'budget_configured',user,space)
        return reply(req,result)
    return authenticated(req,'budget_config',task_handler=save,permission='budgets.manage')

@router.get('/api/v1/analysis-workflows')
def list_analysis_workflows(req: Request):
    return authenticated(req, 'workflow_read', permission='models.read',
                         task_handler=lambda db, space, user: reply(req, available_workflows(db, space)))

@router.post('/api/v1/analysis-workflow-versions')
def create_workflow_version(req: Request, body: workflow_versions.GraphDefinition):
    def publish(db, space, user):
        identifier = workflow_versions.publish(db, space, user, body)
        audit(db, req, 'workflow_version_published', user, space)
        return reply(req, workflow_versions.get(db, space, identifier), 201)
    return authenticated(req, 'workflow_version_publish', permission='models.manage', task_handler=publish)

@router.put('/api/v1/analysis-workflows')
def publish_analysis_workflow(req: Request, body: PublishWorkflow):
    def publish(db, space, user):
        db.execute(text("""
            INSERT INTO workspace_analysis_workflows (workspace_id, workflow_id) VALUES (:space, :workflow)
            ON CONFLICT (workspace_id) DO UPDATE SET workflow_id=EXCLUDED.workflow_id
        """), dict(space=space, workflow=body.workflow_id))
        audit(db, req, 'workflow_publish', user, space)
        return reply(req, available_workflows(db, space))
    return authenticated(req, 'workflow_publish', permission='models.manage', task_handler=publish)
