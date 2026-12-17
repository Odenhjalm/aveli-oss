"""Consented first-party campaign cohorts, separate from Meta's conversion API."""

from datetime import datetime, timedelta
import logging
import time

from fastapi import APIRouter, HTTPException, Query, Request

from ..auth import CurrentUser, OptionalCurrentUser
from ..permissions import AdminEntryUser
from ..repositories import marketing_attribution as repository
from ..schemas.marketing_attribution import (
    AttributionVisit,
    AttributionRegistration,
    AttributionRevocation,
    AttributionResult,
    AttributionDay,
    AttributionSummary,
    AttributionRegistrationDay,
)

router = APIRouter(prefix="/api/marketing", tags=["marketing"])
admin_router = APIRouter(prefix="/admin/marketing", tags=["marketing"])
logger = logging.getLogger(__name__)

_minute = 0
_requests = 0


def _admit(request: Request) -> None:
    global _minute, _requests
    # No IP or browser fingerprint retained. Bounded process-wide write budget.
    minute = int(time.monotonic() / 60)
    if minute != _minute:
        _minute, _requests = minute, 0
    _requests += 1
    if _requests > 600:
        raise HTTPException(429, "measurement_capacity")
    if request.headers.get("origin") not in {
        "https://example.invalid",
        "http://localhost:3000",
    }:
        raise HTTPException(403, "measurement_origin")


@router.post("/attribution-visit", response_model=AttributionResult, status_code=202)
async def attribution_visit(
    payload: AttributionVisit, request: Request
) -> AttributionResult:
    _admit(request)
    return AttributionResult(
        status="recorded" if await repository.record_visit(payload) else "ignored"
    )


@router.post(
    "/attribution-registration", response_model=AttributionResult, status_code=202
)
async def attribution_registration(
    payload: AttributionRegistration, current: CurrentUser
) -> AttributionResult:
    recorded = await repository.bind_registration(
        user_id=str(current["id"]), token=payload.token
    )
    return AttributionResult(status="recorded" if recorded else "ignored")


@router.delete("/attribution", response_model=AttributionResult)
async def attribution_revoke(
    payload: AttributionRevocation, request: Request, current: OptionalCurrentUser
) -> AttributionResult:
    if not current:
        _admit(request)
    await repository.revoke(
        token=payload.token, user_id=str(current["id"]) if current else None
    )
    return AttributionResult(status="revoked")


@admin_router.get("/attribution-summary", response_model=AttributionSummary)
async def attribution_summary(
    current: AdminEntryUser,
    since: datetime = Query(...),
    until: datetime = Query(...),
) -> AttributionSummary:
    del current
    if (
        since.tzinfo is None
        or until.tzinfo is None
        or not since < until
        or until - since > timedelta(days=30)
    ):
        raise HTTPException(422, "timezone_aware_window_max_30_days_required")
    rows = await repository.summary(since=since, until=until)
    registrations = await repository.registration_summary(since=since, until=until)
    return AttributionSummary(
        since=since.isoformat(),
        until=until.isoformat(),
        days=[AttributionDay(**row) for row in rows],
        registration_days=[AttributionRegistrationDay(**row) for row in registrations],
    )
