"""Application factory. Lifespan owns all shared state (DB, Redis, registry,
checkpointer); routers reach it via request.app.state."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import health
from app.core.errors import BrainError
from app.core.logging import configure_logging, get_logger
from app.core.settings import get_settings
from app.db.session import Database
from app.middleware.request_id import RequestIdMiddleware

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.app_env)

    app.state.settings = settings
    app.state.db = Database(settings.database_url)
    app.state.redis = aioredis.from_url(settings.redis_url, decode_responses=True)

    # Wired in later phases; readyz treats absence as not-ready.
    app.state.registry = None
    app.state.checkpointer = None

    from app.startup import init_services  # late import: pulls graph/llm stacks

    await init_services(app)

    log.info("startup_complete", env=settings.app_env)
    try:
        yield
    finally:
        from app.startup import shutdown_services

        await shutdown_services(app)
        await app.state.redis.aclose()
        await app.state.db.dispose()
        log.info("shutdown_complete")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AvatarLLM Brain",
        lifespan=lifespan,
        docs_url="/docs" if settings.app_env == "dev" else None,
        redoc_url=None,
    )
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)

    from app.api import metrics

    app.include_router(metrics.router)

    from app.api import account, auth, chat, personas

    app.include_router(auth.router, prefix="/v1/auth")
    app.include_router(chat.router, prefix="/v1")
    app.include_router(personas.router, prefix="/v1")
    app.include_router(account.router, prefix="/v1")

    @app.exception_handler(BrainError)
    async def brain_error_handler(request: Request, exc: BrainError) -> JSONResponse:
        log.warning("request_failed", code=exc.code, detail=exc.detail)
        return JSONResponse(
            status_code=exc.http_status,
            content={"code": exc.code, "message": exc.client_message, "retryable": exc.retryable},
        )

    return app


app = create_app()
