from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from marking_platform.database import init_db
from marking_platform.errors import install_error_handlers
from marking_platform.routers import auth, billing, codes, core, exports, health, packaging


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


def create_app() -> FastAPI:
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
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)
    for router in [
        health.router,
        auth.router,
        billing.router,
        core.router,
        codes.router,
        packaging.router,
        exports.router,
    ]:
        app.include_router(router, prefix="/api/v1")

    return app


app = create_app()
