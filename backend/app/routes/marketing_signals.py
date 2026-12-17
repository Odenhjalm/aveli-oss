
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, status

from ..auth import CurrentUser
from ..permissions import AdminEntryUser
from ..repositories import auth_subjects, marketing_consent, marketing_attribution
from ..schemas import (
    ConsentDecisionRequest,
    ConsentDecisionResponse,
    ConsentLedgerDay,
    ConsentLedgerSummaryResponse,
    ConsentLedgerTotals,
    ConversionSignalRequest,
    ConversionSignalResponse,
    ConversionSignalRevokeResponse,
)
from ..services import meta_capi_service

router = APIRouter(prefix="/api/marketing", tags=["marketing"])
logger = logging.getLogger(__name__)

# Place this route under /admin because its authorization requirements determine the router.
admin_router = APIRouter(prefix="/admin/marketing", tags=["marketing"])

# Cap the lookback window to bound reads from the append-only ledger.
_DEFAULT_WINDOW_DAYS = 30
_MAX_WINDOW_DAYS = 365

# Keep this explanation in Swedish because the response displays it beside the counts.
_POPULATION_NOTE = (
    "Talen beskriver kontobeslut hos INLOGGADE MEDLEMMAR, inklusive ett nej "
    "från ett tidigare utloggat besök som förs över vid senare inloggning. "
    "De beskriver INTE annonstrafik och INTE alla besökare. Ett anonymt ja "
    "förs inte över till boken. Återförsök räknas inte som nya beslut. "
    "Talen kan därför inte jämföras med ankomsträknarens annonskohort."
)

# A registration twin only makes sense right after the account was created;
# an old account claiming one is not a registration, whatever the cookies say.
REGISTRATION_WINDOW = timedelta(hours=48)
# Once per account per process on top of that: the client's own guard is
# persisted per account, this one just refuses a replayed request.
_REGISTRATION_SEEN_LIMIT = 4096
_registration_seen: "OrderedDict[str, None]" = OrderedDict()


async def _account_age_rejection(user_id: str) -> str | None:
    try:
        created = await auth_subjects.subject_created_at(user_id)
    except Exception:
        return "account_age_lookup_failed"
    if created is None:
        return "account_age_unknown"
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - created > REGISTRATION_WINDOW:
        return "account_outside_window"
    return None


def _registration_gate_response(
    event_id: str,
    outcome: Literal["accepted", "dropped", "disabled"],
    reason: str,
) -> ConversionSignalResponse:
    # HTTP 202 covers every outcome. Log the gate separately from Meta's
    # receipt, correlated by the same event digest and without request identity.
    logger.info(
        "meta_capi_registration_gate status=%s reason=%s event_id_sha256=%s",
        outcome,
        reason,
        hashlib.sha256(event_id.encode("utf-8")).hexdigest(),
        extra={"_aveli_safe_fields_only": True},
    )
    return ConversionSignalResponse(status=outcome)


def _first_registration_for(user_id: str) -> bool:
    if user_id in _registration_seen:
        return False
    _registration_seen[user_id] = None
    while len(_registration_seen) > _REGISTRATION_SEEN_LIMIT:
        _registration_seen.popitem(last=False)
    return True


@router.post(
    "/conversion-signal",
    response_model=ConversionSignalResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def conversion_signal(
    payload: ConversionSignalRequest,
    request: Request,
    current: CurrentUser,
    background_tasks: BackgroundTasks,
) -> ConversionSignalResponse:
    if not meta_capi_service.enabled():
        return _registration_gate_response(payload.event_id, "disabled", "capi_disabled")
    user_id = str(current.get("id") or "")
    # The user is the gate, never the payload: only a fresh account may claim
    # a registration, once. Below consent v4 nothing about the account is
    # forwarded; from v4 only the session's hashed e-mail and account id.
    if not user_id:
        return _registration_gate_response(payload.event_id, "dropped", "missing_account")
    age_rejection = await _account_age_rejection(user_id)
    if age_rejection is not None:
        return _registration_gate_response(payload.event_id, "dropped", age_rejection)
    # The payload's consent_version speaks for this device only. The account's
    # ledger has the last word: a latest 'declined' (a withdrawal made on
    # another device) means no event and no identity, whatever grant this
    # device still sends. Checked before the once-per-account claim, so a
    # refused request does not use it up; unreadable fails closed.
    ledger = await meta_capi_service.ledger_state(user_id)
    if ledger == meta_capi_service.LEDGER_DECLINED:
        return _registration_gate_response(payload.event_id, "dropped", "ledger_declined")
    if ledger != meta_capi_service.LEDGER_OPEN:
        return _registration_gate_response(payload.event_id, "dropped", "ledger_lookup_failed")
    raw_signal = payload.marketing_signal.model_dump()
    signal = meta_capi_service.capture_signal(raw_signal, request)
    if signal is None:
        reason = meta_capi_service.signal_rejection_reason(raw_signal, request)
        return _registration_gate_response(
            payload.event_id, "dropped", reason or "invalid_signal"
        )
    if not _first_registration_for(user_id):
        return _registration_gate_response(payload.event_id, "dropped", "duplicate_account")
    # None below v4. Read from the session, hashed once, never logged.
    identity = meta_capi_service.hashed_identity(
        consent_version=signal.consent_version,
        email=current.get("email"),
        user_id=user_id,
    )
    try:
        if payload.attribution_token is not None and payload.marketing_signal.consent_version >= 3:
            # Idempotent fallback if the separate registration request was
            # delayed. Finish binding before storing the event/receipt.
            await marketing_attribution.bind_registration(
                user_id=user_id, token=payload.attribution_token
            )
        await marketing_attribution.attach_event(user_id=user_id, event_id=payload.event_id)
    except Exception:
        logger.warning("marketing_attribution_event_not_recorded", extra={"_aveli_safe_fields_only": True})
    background_tasks.add_task(
        meta_capi_service.report_complete_registration_safely,
        event_id=payload.event_id,
        signal=signal,
        event_time=datetime.now(timezone.utc),
        identity=identity,
    )
    return _registration_gate_response(payload.event_id, "accepted", "background_queued")


@router.delete(
    "/conversion-signal",
    response_model=ConversionSignalRevokeResponse,
    status_code=status.HTTP_200_OK,
)
async def revoke_conversion_signals(
    current: CurrentUser, expected_user_id: UUID | None = None
) -> ConversionSignalRevokeResponse:
    """The learner turned marketing measurement off: every server signal of
    theirs that has not been sent is nulled now, so the policy's promise that
    Avelis server sends no further events about the account holds for the
    server twin too."""
    user_id = str(current.get("id") or "")
    if not user_id:
        return ConversionSignalRevokeResponse(status="disabled", revoked=0)
    if expected_user_id is not None and str(expected_user_id) != user_id:
        raise HTTPException(status_code=409, detail="consent_account_changed")
    revoked = await meta_capi_service.revoke_signals_for_user(user_id)
    return ConversionSignalRevokeResponse(status="revoked", revoked=revoked)


@router.post(
    "/consent-decision",
    response_model=ConsentDecisionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def consent_decision(
    payload: ConsentDecisionRequest,
    current: CurrentUser,
) -> ConsentDecisionResponse:
    user_id = str(current.get("id") or "")
    if not user_id:
        return ConsentDecisionResponse(status="ignored")
    if payload.expected_user_id is not None and str(payload.expected_user_id) != user_id:
        raise HTTPException(status_code=409, detail="consent_account_changed")
    recorded = await marketing_consent.record_decision(
        user_id=user_id,
        choice=payload.choice,
        consent_version=payload.consent_version,
        decided_at=payload.decided_at,
        deduplicate=payload.decided_at is not None,
    )
    return ConsentDecisionResponse(status="recorded" if recorded else "ignored")


@admin_router.get(
    "/consent-ledger-summary",
    response_model=ConsentLedgerSummaryResponse,
    status_code=status.HTTP_200_OK,
)
async def consent_ledger_summary(
    current: AdminEntryUser,
    days: int = Query(
        default=_DEFAULT_WINDOW_DAYS, ge=1, le=_MAX_WINDOW_DAYS
    ),
) -> ConsentLedgerSummaryResponse:
    del current  # Authorization is sufficient. No caller identity is stored.
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = await marketing_consent.daily_decision_counts(since=since)
    dagar = [
        ConsentLedgerDay(
            day=str(row["day"]),
            decisions=int(row["decisions"]),
            granted=int(row["granted"]),
            declined=int(row["declined"]),
            subjects=int(row["subjects"]),
        )
        for row in rows
    ]
    return ConsentLedgerSummaryResponse(
        ledger="app.marketing_consent_decisions",
        population="authenticated_accounts_including_migrated_refusals",
        population_note=_POPULATION_NOTE,
        since=since.isoformat(),
        days=dagar,
        totals=ConsentLedgerTotals(
            decisions=sum(d.decisions for d in dagar),
            granted=sum(d.granted for d in dagar),
            declined=sum(d.declined for d in dagar),
        ),
    )
