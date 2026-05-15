from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from marking_platform.config import get_settings
from marking_platform.database import init_db
from marking_platform.errors import install_error_handlers
from marking_platform.middleware import (
    RateLimitMiddleware,
    RequestIDMiddleware,
    SecurityHeadersMiddleware,
)
from marking_platform.routers import (
    admin,
    audit,
    auth,
    billing,
    codes,
    core,
    devices,
    exports,
    health,
    organizations,
    packaging,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Marking Platform API",
        version="0.1.0",
        description="B2B SaaS MVP for marking codes, supplier orders, packaging and exports.",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
    )
    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIDMiddleware)
    install_error_handlers(app)
    for router in [
        health.router,
        auth.router,
        admin.router,
        audit.router,
        billing.router,
        organizations.router,
        core.router,
        devices.router,
        codes.router,
        packaging.router,
        exports.router,
    ]:
        app.include_router(router, prefix="/api/v1")

    return app


app = create_app()
