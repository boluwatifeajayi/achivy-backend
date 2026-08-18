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
# The contract's base URL is https://api.achivy.app/v1, so every module mounts
# under /v1. /health stays at the root: it is infrastructure for Cloud Run's
# uptime check, not part of the API the client talks to.
from app.modules.auth.router import account_router  # noqa: E402
from app.modules.auth.router import router as auth_router  # noqa: E402
from app.modules.climbs.router import router as climbs_router  # noqa: E402
from app.modules.feed.router import router as feed_router  # noqa: E402
from app.modules.groups.router import router as groups_router  # noqa: E402
from app.modules.health.router import router as health_router  # noqa: E402
from app.modules.jobs.router import router as jobs_router  # noqa: E402
from app.modules.legal.router import router as legal_router  # noqa: E402
from app.modules.media.router import router as media_router  # noqa: E402
from app.modules.messages.router import router as messages_router  # noqa: E402
from app.modules.notifications import subscribers as notification_subscribers  # noqa: E402
from app.modules.notifications.router import router as notifications_router  # noqa: E402
from app.modules.progress.router import router as progress_router  # noqa: E402
from app.modules.realtime import subscribers as realtime_subscribers  # noqa: E402
from app.modules.realtime.router import router as realtime_router  # noqa: E402
from app.modules.shop.router import router as shop_router  # noqa: E402
from app.modules.social.router import router as social_router  # noqa: E402
from app.modules.tasks.router import router as tasks_router  # noqa: E402
from app.modules.users.router import router as users_router  # noqa: E402

API_PREFIX = "/v1"

app.include_router(health_router)
app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(account_router, prefix=API_PREFIX)
app.include_router(users_router, prefix=API_PREFIX)
app.include_router(tasks_router, prefix=API_PREFIX)
app.include_router(media_router, prefix=API_PREFIX)
app.include_router(climbs_router, prefix=API_PREFIX)
app.include_router(social_router, prefix=API_PREFIX)
app.include_router(feed_router, prefix=API_PREFIX)
app.include_router(groups_router, prefix=API_PREFIX)
app.include_router(messages_router, prefix=API_PREFIX)
app.include_router(notifications_router, prefix=API_PREFIX)
app.include_router(progress_router, prefix=API_PREFIX)
app.include_router(shop_router, prefix=API_PREFIX)
app.include_router(legal_router, prefix=API_PREFIX)
app.include_router(jobs_router, prefix=API_PREFIX)
app.include_router(realtime_router, prefix=API_PREFIX)

# Importing the module registers its handlers on the event bus.
notification_subscribers.register()
realtime_subscribers.register()
