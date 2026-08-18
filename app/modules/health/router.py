"""Liveness and readiness.

Cloud Run's uptime check hits this every minute, so the default path is one
trivial query and nothing else. The storage probe is behind ?deep=true on
purpose: a bucket read is a Class B operation, and at one check per minute it
would spend ~43k of the 50k monthly free allowance on health checks alone.
"""

import logging
from typing import Any

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import text

from app.core.config import settings
from app.core.deps import DbSession

log = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(
    session: DbSession,
    response: Response,
    deep: bool = Query(False, description="Also probe object storage. Costs a Class B op."),
) -> dict[str, Any]:
    checks: dict[str, str] = {}

    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        log.warning("health: database check failed: %s", exc)
        checks["database"] = "error"

    if deep:
        try:
            from app.adapters.storage import get_storage

            await get_storage().exists("__healthcheck__")
            checks["storage"] = "ok"
        except Exception as exc:
            log.warning("health: storage check failed: %s", exc)
            checks["storage"] = "error"

    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ok" if healthy else "degraded",
        "env": settings.app_env,
        "version": "0.1.0",
        "checks": checks,
    }
