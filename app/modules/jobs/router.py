"""The scheduled-job entry point.

Cloud Scheduler's free tier allows three jobs, and the contract implies six
background tasks, so Scheduler calls one endpoint with a scope and the app
fans out. The dispatch table lives in code, which is a nicer place to change
it than a console.
"""

import logging
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.core.deps import DbSession
from app.modules.jobs import tasks
from app.modules.jobs.auth import require_job_caller

log = logging.getLogger(__name__)

router = APIRouter(prefix="/internal/jobs", tags=["internal"])

SCOPES = {
    # Every 30 minutes, not hourly: "9am" and "10:30" mean different instants
    # in every timezone, and some are offset by 45 minutes. Each pass picks up
    # whoever it is currently that time for. The jobs inside are idempotent per
    # day, so running twice an hour costs nothing but reachability.
    "frequent": [
        ("morning-nudge", tasks.morning_nudge),
        ("pending-reminder", tasks.pending_tasks_reminder),
        ("streak-at-risk", tasks.streak_at_risk),
        ("media-sweep", tasks.sweep_orphan_media),
        ("push-receipts", tasks.poll_push_receipts),
    ],
    "daily": [
        ("account-purge", tasks.purge_deleted_accounts),
        ("proof-retention", tasks.reconcile_proof_retention),
        ("idempotency-sweep", tasks.sweep_idempotency_keys),
    ],
    "weekly": [
        ("league-rollover", tasks.roll_over_leagues),
        ("recap-generation", tasks.generate_recaps),
    ],
}


@router.post("/tick")
async def tick(
    session: DbSession,
    caller: Annotated[str, Depends(require_job_caller)],
    scope: Literal["frequent", "daily", "weekly"] = Query(...),
) -> dict:
    """Run every job in a scope.

    One failing job does not stop the others: a sweep that cannot delete one
    object should not also prevent accounts from being purged.
    """
    started = time.monotonic()
    results: dict[str, dict] = {}

    for name, job in SCOPES[scope]:
        try:
            results[name] = await job(session)
        except Exception as exc:
            log.exception("job %s failed", name)
            results[name] = {"error": type(exc).__name__}

    duration_ms = int((time.monotonic() - started) * 1000)
    log.info(
        "job tick complete",
        extra={"extra_fields": {"scope": scope, "caller": caller, "ms": duration_ms}},
    )
    return {"scope": scope, "durationMs": duration_ms, "jobs": results}
