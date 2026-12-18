"""GAP-25: Open API token management and read-only Open API / MCP endpoints."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.get('/api/v1/open-api/tokens')
def list_open_api_tokens(req: Request):
    import open_api
    def lookup(db, space, user):
        return reply(req, dict(items=open_api.list_tokens(db, space)))
    return authenticated(req, 'open_api_token_list', task_handler=lookup, permission='members.manage')


@router.post('/api/v1/open-api/tokens')
def create_open_api_token(req: Request, body: dict):
    import open_api
    try:
        parsed = open_api.TokenCreate(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_TOKEN_REQUEST')
    def save(db, space, user):
        created = open_api.create_token(db, space, user, parsed)
        audit(db, req, 'open_api_token_created', user, space)
        return reply(req, created, 201)
    return authenticated(req, 'open_api_token_create', task_handler=save, permission='members.manage')


@router.delete('/api/v1/open-api/tokens/{token_id}')
def revoke_open_api_token(req: Request, token_id: UUID):
    import open_api
    def remove(db, space, user):
        if not open_api.revoke_token(db, space, token_id):
            return reply(req, status=404, code='missing')
        audit(db, req, 'open_api_token_revoked', user, space)
        return reply(req, dict(id=str(token_id), revoked=True))
    return authenticated(req, 'open_api_token_revoke', task_handler=remove, permission='members.manage')


def _with_bearer(req: Request, required_scope: str | None, fn):
    import open_api
    with engine.begin() as db:
        try:
            ctx = open_api.authenticate_bearer(db, req.headers.get('Authorization'), required_scope)
        except ValueError as error:
            code = str(error)
            return reply(req, status=403 if code == 'OPEN_API_FORBIDDEN' else 401, code=code)
        return fn(db, ctx)


@router.get('/api/v1/open/strategies')
def open_list_strategies(req: Request):
    import strategies
    return _with_bearer(req, 'strategies.read', lambda db, ctx: reply(req, dict(items=strategies.read(db, ctx['workspace_id']))))


@router.get('/api/v1/open/datasets')
def open_list_datasets(req: Request):
    import datasets
    return _with_bearer(req, 'datasets.read', lambda db, ctx: reply(req, dict(items=datasets.read(db, ctx['workspace_id']))))


@router.get('/api/v1/open/mcp/tools')
def open_mcp_tools(req: Request):
    import open_api
    return _with_bearer(req, None, lambda db, ctx: reply(req, dict(tools=open_api.list_mcp_tools(ctx['scopes']))))


@router.post('/api/v1/open/mcp/call')
def open_mcp_call(req: Request, body: dict):
    import open_api
    try:
        parsed = open_api.McpCall(**body)
    except Exception:
        return reply(req, status=422, code='INVALID_MCP_CALL')
    def run(db, ctx):
        try:
            result = open_api.invoke_mcp_tool(db, ctx['workspace_id'], ctx['scopes'], parsed)
        except ValueError as error:
            code = str(error)
            status = 403 if code == 'OPEN_API_FORBIDDEN' else 404
            return reply(req, status=status, code=code)
        return reply(req, result)
    return _with_bearer(req, None, run)
