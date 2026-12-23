"""GAP-25: Read-only Open API and MCP server with RBAC-scoped bearer tokens."""
from hashlib import sha256
import json
import secrets

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

ALLOWED_SCOPES = (
    'market.read',
    'strategies.read',
    'datasets.read',
    'portfolios.read',
)


class TokenCreate(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1, max_length=8)

    @field_validator('name')
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError('invalid token name')
        return v

    @field_validator('scopes')
    @classmethod
    def clean_scopes(cls, v: list[str]) -> list[str]:
        unique = []
        for s in v:
            if s not in ALLOWED_SCOPES:
                raise ValueError(f'unsupported scope: {s}')
            if s not in unique:
                unique.append(s)
        return unique


class McpCall(BaseModel, extra='forbid'):
    tool: str = Field(min_length=1, max_length=64)
    arguments: dict = Field(default_factory=dict)


MCP_TOOLS = [
    dict(
        name='list_strategies',
        description='List read-only strategy definitions in the authorized workspace.',
        required_scope='strategies.read',
        input_schema={'type': 'object', 'properties': {}, 'additionalProperties': False},
    ),
    dict(
        name='list_datasets',
        description='List read-only quantitative datasets in the authorized workspace.',
        required_scope='datasets.read',
        input_schema={'type': 'object', 'properties': {}, 'additionalProperties': False},
    ),
    dict(
        name='list_portfolios',
        description='List read-only portfolios in the authorized workspace.',
        required_scope='portfolios.read',
        input_schema={'type': 'object', 'properties': {}, 'additionalProperties': False},
    ),
    dict(
        name='get_lake_research_runs',
        description='List read-only full-market PIT lake Qlib rolling research runs (OOS IC, backtest metrics, ledger reconciliation) and lake reference coverage.',
        required_scope='datasets.read',
        input_schema={'type': 'object', 'properties': {'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20}}, 'additionalProperties': False},
    ),
]


def _digest(raw: str) -> str:
    return sha256(raw.encode()).hexdigest()


def serialize_token(row) -> dict:
    return dict(
        id=str(row.id),
        name=row.name,
        token_prefix=row.token_prefix,
        scopes=list(row.scopes or []),
        revoked_at=row.revoked_at.isoformat() if row.revoked_at else None,
        last_used_at=row.last_used_at.isoformat() if row.last_used_at else None,
        created_at=row.created_at.isoformat() if row.created_at else None,
    )


def create_token(db, space, user, body: TokenCreate) -> dict:
    raw = 'qai_' + secrets.token_urlsafe(32)
    row = db.execute(
        text("""
        INSERT INTO open_api_tokens (workspace_id, created_by, name, token_prefix, token_digest, scopes)
        VALUES (:space, :user, :name, :prefix, :digest, CAST(:scopes AS jsonb))
        RETURNING *
        """),
        dict(
            space=space,
            user=user,
            name=body.name,
            prefix=raw[:12],
            digest=_digest(raw),
            scopes=json.dumps(body.scopes),
        ),
    ).one()
    return dict(serialize_token(row), token=raw)


def list_tokens(db, space) -> list[dict]:
    rows = db.execute(
        text('SELECT * FROM open_api_tokens WHERE workspace_id=:space ORDER BY created_at DESC LIMIT 100'),
        dict(space=space),
    ).all()
    return [serialize_token(r) for r in rows]


def revoke_token(db, space, token_id) -> bool:
    row = db.execute(
        text("""
        UPDATE open_api_tokens
        SET revoked_at = COALESCE(revoked_at, now())
        WHERE id=:id AND workspace_id=:space
        RETURNING id
        """),
        dict(id=token_id, space=space),
    ).first()
    return row is not None


def authenticate_bearer(db, auth_header: str | None, required_scope: str | None = None) -> dict:
    if not auth_header or not auth_header.startswith('Bearer '):
        raise ValueError('OPEN_API_UNAUTHORIZED')
    raw = auth_header[7:].strip()
    if not raw.startswith('qai_'):
        raise ValueError('OPEN_API_UNAUTHORIZED')
    row = db.execute(
        text('SELECT * FROM open_api_tokens WHERE token_digest=:d'),
        dict(d=_digest(raw)),
    ).first()
    if not row or row.revoked_at is not None:
        raise ValueError('OPEN_API_UNAUTHORIZED')
    scopes = list(row.scopes or [])
    if required_scope and required_scope not in scopes:
        raise ValueError('OPEN_API_FORBIDDEN')
    db.execute(
        text('UPDATE open_api_tokens SET last_used_at=now() WHERE id=:id'),
        dict(id=row.id),
    )
    return dict(token_id=str(row.id), workspace_id=row.workspace_id, scopes=scopes)


def list_mcp_tools(scopes: list[str]) -> list[dict]:
    return [t for t in MCP_TOOLS if t['required_scope'] in scopes]


def invoke_mcp_tool(db, space, scopes: list[str], call: McpCall) -> dict:
    spec = next((t for t in MCP_TOOLS if t['name'] == call.tool), None)
    if spec is None:
        raise ValueError('MCP_TOOL_UNKNOWN')
    if spec['required_scope'] not in scopes:
        raise ValueError('OPEN_API_FORBIDDEN')
    if call.tool == 'list_strategies':
        import strategies
        return dict(tool=call.tool, items=strategies.read(db, space))
    if call.tool == 'list_datasets':
        import datasets
        return dict(tool=call.tool, items=datasets.read(db, space))
    if call.tool == 'list_portfolios':
        import portfolios
        return dict(tool=call.tool, items=portfolios.list_portfolios(db, space))
    if call.tool == 'get_lake_research_runs':
        import pit_lake_reference
        limit = max(1, min(20, int((call.arguments or {}).get('limit') or 10)))
        rows = db.execute(
            text(
                "SELECT t.id, t.status, t.created_at, tr.payload AS result "
                "FROM tasks t LEFT JOIN task_results tr ON tr.task_id=t.id "
                "WHERE t.workspace_id=:space AND t.operation='lake_research' "
                "ORDER BY t.created_at DESC LIMIT :lim"
            ),
            dict(space=space, lim=limit),
        ).all()
        items = []
        for r in rows:
            res = r.result if isinstance(r.result, dict) else None
            items.append(dict(
                task_id=str(r.id),
                status=r.status,
                created_at=r.created_at.isoformat() if r.created_at else None,
                oos=res.get('oos') if res else None,
                backtest=res.get('backtest') if res else None,
                reconciliation=res.get('reconciliation') if res else None,
                windows_count=len(res.get('windows') or []) if res else 0,
            ))
        return dict(tool=call.tool, reference=pit_lake_reference.load_manifest(), items=items)
    raise ValueError('MCP_TOOL_UNKNOWN')
