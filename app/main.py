"""Application assembly.

Modules register their own routers here and nowhere else, so the full surface
of the API is one readable list.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import engine
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging

configure_logging()
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_local and settings.storage_backend == "gcs":
        # fake-gcs-server starts empty; in production the bucket is provisioned
        # once and the runtime service account cannot create buckets anyway.
        from app.adapters.storage import get_storage

        storage = get_storage()
        if hasattr(storage, "ensure_bucket"):
            storage.ensure_bucket()

    log.info("achivy api starting", extra={"extra_fields": {"env": settings.app_env}})
    yield
    await engine.dispose()


app = FastAPI(
    title="Achivy API",
    version="0.1.0",
    docs_url="/docs" if settings.enable_api_docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.enable_api_docs else None,
    lifespan=lifespan,
)

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

register_error_handlers(app)

# -- routers ---------------------------------------------------------------
# Phase 0: health only. Each phase adds its module here.
from app.modules.health.router import router as health_router  # noqa: E402

app.include_router(health_router)

API_PREFIX = "/v1"
