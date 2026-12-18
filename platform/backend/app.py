"""QuantAI API entrypoint: app factory, middleware and router registration."""
from fastapi import FastAPI
from api_core import *  # noqa: F401,F403
from routers.identity_routes import router as identity_router
from routers.tasks_routes import router as tasks_router
from routers.market_routes import router as market_router
from routers.research_routes import router as research_router
from routers.ops_routes import router as ops_router
from routers.ai_config_routes import router as ai_config_router
from routers.quant_routes import router as quant_router
from routers.joint_routes import router as joint_router
from routers.paper_routes import router as paper_router
from routers.portfolio_routes import router as portfolio_router
from routers.alerts_routes import router as alerts_router
from routers.open_api_routes import router as open_api_router

app = FastAPI()


@app.exception_handler(RequestValidationError)
async def invalid(req, _):
    return reply(req, status=422, code="invalid")

@app.exception_handler(OperationalError)
async def unavailable(req, _):
    return reply(req, status=503, code="unavailable")

@app.middleware("http")
async def validate_request(req: Request, call_next):
    req.state.rid = uuid4()
    if req.method not in ("GET", "HEAD", "OPTIONS"):
        is_open_bearer = (
            req.url.path.startswith("/api/v1/open/")
            and (req.headers.get("authorization") or "").startswith("Bearer ")
        )
        if not is_open_bearer:
            token = req.headers.get("X-CSRF-Token", "")
            cookie = req.cookies.get(CSRF, "")
            if (req.headers.get("origin") != origin or not token or
                    not secrets.compare_digest(token.encode(), cookie.encode())):
                return reply(req, status=403, code="forbidden")
    return await call_next(req)


app.include_router(identity_router)
app.include_router(tasks_router)
app.include_router(market_router)
app.include_router(research_router)
app.include_router(ops_router)
app.include_router(ai_config_router)
app.include_router(quant_router)
app.include_router(joint_router)
app.include_router(paper_router)
app.include_router(portfolio_router)
app.include_router(alerts_router)
app.include_router(open_api_router)
