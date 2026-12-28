"""QuantAI API entrypoint: app factory, middleware and router registration."""
from contextlib import asynccontextmanager
import logging
import os
import threading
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

_LOG = logging.getLogger(__name__)


def _warmup_caches() -> None:
    try:
        import market_regime
        market_regime.get_market_regime()
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("Background market regime warmup skipped: %s", exc)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    watchdog = None
    if not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("QUANTAI_SKIP_WARMUP") != "1":
        threading.Thread(target=_warmup_caches, name="qa-warmup", daemon=True).start()
        import intraday_monitor
        watchdog = intraday_monitor.start_watchdog(engine)
    yield
    if watchdog is not None:
        watchdog.set()


app = FastAPI(lifespan=_lifespan)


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
