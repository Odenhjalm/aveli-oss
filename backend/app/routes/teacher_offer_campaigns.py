
from __future__ import annotations

import logging
from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..permissions import TeacherEntryUser
from ..services.education_campaign_letter_claims import CampaignCopyConflict
from ..services import teacher_offer_campaign_service as campaign_service
from ..services import teacher_offer_campaign_schedule_service as schedule_service
from ..services import teacher_offer_campaign_content_service as content_service
from ..services import teacher_offer_campaign_generation_service as generation_service
from ..services import teacher_offer_campaign_start_service as start_service
from ..services import teacher_offer_campaign_cancellation_service as cancellation_service

router = APIRouter(tags=["teacher-offer-campaigns"])
logger = logging.getLogger(__name__)


class CampaignLetterPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=120)
    heading: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    paragraph_secondary: str = Field(min_length=1, max_length=400)
    cta_label: str = Field(min_length=1, max_length=40)


class CampaignCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starts_at: datetime
    ends_at: datetime
    # Omitting the audience selects all members.
    audience_kind: str | None = None
    # New campaigns choose content per occurrence. Preserve the default for older campaigns.
    content_source_kind: str = "legacy_campaign"
    letter: CampaignLetterPayload | None = None


class CampaignUpdateRequest(BaseModel):
    """Replace the entire draft using the same fields as creation."""

    model_config = ConfigDict(extra="forbid")

    starts_at: datetime
    ends_at: datetime
    audience_kind: str | None = None
    letter: CampaignLetterPayload | None = None


class CampaignAudienceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience_kind: str | None = None


class CampaignOccurrenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    local_date: date
    local_time: time


class CampaignScheduleReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    occurrences: list[CampaignOccurrenceInput] = Field(max_length=365)


class CampaignOccurrenceLetterPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(min_length=1, max_length=160)
    heading: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    paragraph_secondary: str = Field(min_length=1, max_length=400)
    cta_label: str = Field(min_length=1, max_length=40)


class CampaignLegacyPromotionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_schedule_revision: int = Field(ge=0)
    expected_schedule_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class CampaignGenerationTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    occurrence_id: UUID
    content_revision: int = Field(ge=0)
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    replace_generation_item_id: UUID | None = None


class CampaignGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    expected_schedule_revision: int = Field(ge=0)
    expected_schedule_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    targets: list[CampaignGenerationTarget] = Field(min_length=1, max_length=365)


class CampaignStartContentEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    occurrence_id: UUID
    content_revision: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class CampaignOccurrenceStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_schedule_revision: int = Field(ge=1)
    expected_schedule_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    contents: list[CampaignStartContentEvidence] = Field(min_length=1, max_length=365)


def _raise_campaign_error(exc: campaign_service.CampaignDomainError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _raise_schedule_error(exc: schedule_service.CampaignScheduleError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _raise_content_error(exc: content_service.CampaignContentError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _raise_generation_error(exc: generation_service.CampaignGenerationError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _raise_start_error(exc: start_service.CampaignStartError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _raise_cancellation_error(
    exc: cancellation_service.CampaignCancellationError,
) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _copy_error_response(exc: CampaignCopyConflict) -> JSONResponse:
    return JSONResponse(status_code=422, content={
        "detail": exc.code, "status": "error", "error_code": exc.code,
        "message": exc.message, "issues": exc.issues,
    })


def _start_error_with_message(
    exc: start_service.CampaignStartError | campaign_service.CampaignDomainError,
) -> JSONResponse | None:
    """Return a Swedish display message while keeping the machine-readable code in detail."""
    message = getattr(exc, "message", None)
    if not message:
        return None
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.code,
            "status": "error",
            "error_code": exc.code,
            "message": message,
        },
    )


def _campaign_payload(
    campaign: dict[str, Any],
    *,
    offer_image_changed_at: datetime | None = None,
) -> dict[str, Any]:
    preview_sent_at = campaign.get("preview_sent_at")
    content_updated_at = campaign.get("content_updated_at")
    preview_composition_version = campaign.get("preview_composition_version")
    # Apply the same freshness check as the single-send preview gate.
    preview_current = campaign_service.legacy_preview_is_current(
        campaign, offer_image_changed_at=offer_image_changed_at
    )
    return {
        "id": campaign["id"],
        "special_offer_id": campaign["special_offer_id"],
        "starts_at": campaign["starts_at"],
        "ends_at": campaign["ends_at"],
        "audience_kind": campaign["audience_kind"],
        "lifecycle_status": campaign["lifecycle_status"],
        "content_source_kind": campaign.get("content_source_kind", "legacy_campaign"),
        "occurrence_schedule_revision": int(
            campaign.get("occurrence_schedule_revision") or 0
        ),
        "occurrence_schedule_hash": campaign.get("occurrence_schedule_hash"),
        "letter": {
            "subject": campaign["letter_subject"],
            "title": campaign["letter_title"],
            "heading": campaign["letter_heading"],
            "body": campaign["letter_body"],
            "paragraph_secondary": campaign["letter_paragraph_secondary"],
            "cta_label": campaign["letter_cta_label"],
        },
        "audience": {
            "total": campaign["audience_total"],
            # Show the number excluded by ownership alongside the reachable audience.
            "suppressed_ownership": campaign["audience_suppressed_ownership"],
            "reachable": campaign["audience_reachable"],
            "resolved_at": campaign["audience_resolved_at"],
        },
        "dispatched_at": campaign["dispatched_at"],
        "elapsed_at": campaign["elapsed_at"],
        "cancelled_at": campaign["cancelled_at"],
        "cancelled_by": campaign.get("cancelled_by"),
        "cancellation_reason": campaign.get("cancellation_reason"),
        "preview_sent_at": preview_sent_at,
        "preview_composition_version": preview_composition_version,
        "content_updated_at": content_updated_at,
        "preview_current": preview_current,
        "created_at": campaign["created_at"],
    }


async def _campaign_payloads(
    campaigns: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build campaign responses using one image timestamp query for all rows."""
    image_times = await campaign_service.read_offer_letter_image_times(
        [str(item["special_offer_id"]) for item in campaigns]
    )
    return [
        _campaign_payload(
            item,
            offer_image_changed_at=image_times.get(str(item["special_offer_id"])),
        )
        for item in campaigns
    ]


async def _single_campaign_payload(campaign: dict[str, Any]) -> dict[str, Any]:
    return (await _campaign_payloads([campaign]))[0]


@router.post("/api/teachers/special-offers/{special_offer_id}/campaigns")
async def create_offer_campaign(
    special_offer_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignCreateRequest = Body(...),
) -> dict[str, Any]:
    try:
        campaign = await campaign_service.create_campaign(
            teacher_id=str(current["id"]),
            special_offer_id=str(special_offer_id),
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            audience_kind=payload.audience_kind,
            content_source_kind=payload.content_source_kind,
            letter=payload.letter.model_dump() if payload.letter is not None else None,
        )
    except campaign_service.CampaignDomainError as exc:
        _raise_campaign_error(exc)
    result = await _single_campaign_payload(campaign)
    result["audience"]["without_email"] = campaign.get("audience_without_email", 0)
    return result


@router.get("/api/teachers/offer-campaigns")
async def list_offer_campaigns(current: TeacherEntryUser) -> dict[str, Any]:
    try:
        campaigns = await campaign_service.list_campaigns(
            teacher_id=str(current["id"]),
        )
    except campaign_service.CampaignDomainError as exc:
        _raise_campaign_error(exc)
    return {"items": await _campaign_payloads(list(campaigns))}


@router.get("/api/teachers/offer-campaigns/{campaign_id}/occurrences")
async def get_offer_campaign_occurrences(
    campaign_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        return await schedule_service.get_schedule(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
        )
    except schedule_service.CampaignScheduleError as exc:
        _raise_schedule_error(exc)


@router.put("/api/teachers/offer-campaigns/{campaign_id}/occurrences")
async def replace_offer_campaign_occurrences(
    campaign_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignScheduleReplaceRequest = Body(...),
) -> dict[str, Any]:
    try:
        return await schedule_service.replace_schedule(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
            expected_revision=payload.expected_revision,
            occurrences=[item.model_dump() for item in payload.occurrences],
        )
    except schedule_service.CampaignScheduleError as exc:
        _raise_schedule_error(exc)


@router.get("/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters")
async def list_offer_campaign_occurrence_letters(
    campaign_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        return await content_service.list_occurrence_letters(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
        )
    except content_service.CampaignContentError as exc:
        _raise_content_error(exc)


@router.get(
    "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/{occurrence_id}"
)
async def get_offer_campaign_occurrence_letter(
    campaign_id: UUID,
    occurrence_id: UUID,
    response: Response,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        result = await content_service.get_occurrence_letter(
            campaign_id=str(campaign_id),
            occurrence_id=str(occurrence_id),
            teacher_id=str(current["id"]),
        )
    except content_service.CampaignContentError as exc:
        _raise_content_error(exc)
    response.headers["ETag"] = str(result["etag"])
    return result


@router.patch(
    "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/{occurrence_id}"
)
async def update_offer_campaign_occurrence_letter(
    campaign_id: UUID,
    occurrence_id: UUID,
    payload: CampaignOccurrenceLetterPayload,
    request: Request,
    response: Response,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        result = await content_service.update_occurrence_letter(
            campaign_id=str(campaign_id),
            occurrence_id=str(occurrence_id),
            teacher_id=str(current["id"]),
            letter=payload.model_dump(),
            if_match=request.headers.get("if-match"),
        )
    except content_service.CampaignContentError as exc:
        _raise_content_error(exc)
    response.headers["ETag"] = str(result["etag"])
    return result


@router.post("/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/promote")
async def promote_offer_campaign_occurrence_letters(
    campaign_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignLegacyPromotionRequest = Body(...),
) -> dict[str, Any]:
    try:
        return await content_service.promote_legacy_draft(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
            expected_schedule_revision=payload.expected_schedule_revision,
            expected_schedule_hash=payload.expected_schedule_hash,
        )
    except content_service.CampaignContentError as exc:
        _raise_content_error(exc)


@router.post(
    "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/generate",
    status_code=202,
)
async def generate_offer_campaign_occurrence_letters(
    campaign_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignGenerationRequest = Body(...),
) -> dict[str, Any]:
    try:
        return await generation_service.accept_generation(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
            request_id=payload.request_id,
            expected_schedule_revision=payload.expected_schedule_revision,
            expected_schedule_hash=payload.expected_schedule_hash,
            targets=[item.model_dump() for item in payload.targets],
        )
    except generation_service.CampaignGenerationError as exc:
        _raise_generation_error(exc)


@router.get(
    "/api/teachers/offer-campaigns/{campaign_id}/"
    "occurrence-letter-generations/{generation_id}"
)
async def get_offer_campaign_generation(
    campaign_id: UUID,
    generation_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        return await generation_service.get_generation(
            campaign_id=str(campaign_id),
            generation_id=str(generation_id),
            teacher_id=str(current["id"]),
        )
    except generation_service.CampaignGenerationError as exc:
        _raise_generation_error(exc)


@router.post(
    "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/{occurrence_id}/test-send"
)
async def send_offer_campaign_occurrence_preview(
    campaign_id: UUID,
    occurrence_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        return await content_service.send_occurrence_preview(
            campaign_id=str(campaign_id),
            occurrence_id=str(occurrence_id),
            teacher_id=str(current["id"]),
        )
    except CampaignCopyConflict as exc:
        return _copy_error_response(exc)
    except content_service.CampaignContentError as exc:
        _raise_content_error(exc)


@router.patch("/api/teachers/offer-campaigns/{campaign_id}")
async def update_offer_campaign(
    campaign_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignUpdateRequest = Body(...),
) -> dict[str, Any]:
    """Replace a draft. Return HTTP 409 with campaign_not_draft if its state has changed."""
    try:
        campaign = await campaign_service.update_campaign(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            audience_kind=payload.audience_kind,
            letter=payload.letter.model_dump() if payload.letter is not None else None,
        )
    except campaign_service.CampaignDomainError as exc:
        _raise_campaign_error(exc)
    result = await _single_campaign_payload(campaign)
    result["audience"]["without_email"] = campaign.get("audience_without_email", 0)
    return result


# Use test-send because preview routes are read-only and this operation sends an email.
@router.post("/api/teachers/offer-campaigns/{campaign_id}/test-send")
async def send_offer_campaign_preview(
    campaign_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    """Send a test message only to the authenticated teacher's own address."""
    try:
        preview = await campaign_service.send_campaign_preview(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
        )
    except CampaignCopyConflict as exc:
        return _copy_error_response(exc)
    except campaign_service.CampaignDomainError as exc:
        _raise_campaign_error(exc)
    return {
        "sent_to": preview["sent_to"],
        "campaign": await _single_campaign_payload(preview["campaign"]),
    }


@router.post("/api/teachers/offer-campaigns/{campaign_id}/discard")
async def discard_offer_campaign_draft(
    campaign_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    """Cancel an unsent draft with no deliveries and retain its record."""
    try:
        campaign = await campaign_service.discard_campaign_draft(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
        )
    except campaign_service.CampaignDomainError as exc:
        _raise_campaign_error(exc)
    return await _single_campaign_payload(campaign)


@router.post("/api/teachers/offer-campaigns/{campaign_id}/cancel")
async def cancel_active_offer_campaign(
    campaign_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    """Stop future provider calls and retain the running campaign."""
    try:
        result = await cancellation_service.cancel_active_campaign(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
        )
    except cancellation_service.CampaignCancellationError as exc:
        _raise_cancellation_error(exc)
    return {
        "campaign": await _single_campaign_payload(result["campaign"]),
        "occurrences_cancelled": result["occurrences_cancelled"],
        "deliveries_suppressed": result["deliveries_suppressed"],
    }


@router.post("/api/teachers/offer-campaigns/{campaign_id}/audience")
async def refresh_offer_campaign_audience(
    campaign_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignAudienceRequest | None = Body(default=None),
) -> dict[str, Any]:
    try:
        summary = await campaign_service.refresh_audience(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
            audience_kind=payload.audience_kind if payload else None,
        )
    except campaign_service.CampaignDomainError as exc:
        _raise_campaign_error(exc)
    return {
        "total": summary.total,
        "suppressed_ownership": summary.suppressed_ownership,
        "reachable": summary.reachable,
        "without_email": summary.without_email,
    }


@router.post("/api/teachers/offer-campaigns/{campaign_id}/send")
async def send_offer_campaign(
    campaign_id: UUID,
    current: TeacherEntryUser,
    payload: CampaignOccurrenceStartRequest | None = Body(default=None),
) -> dict[str, Any]:
    if payload is not None:
        try:
            return await start_service.start_occurrence_campaign(
                campaign_id=str(campaign_id),
                teacher_id=str(current["id"]),
                expected_schedule_revision=payload.expected_schedule_revision,
                expected_schedule_hash=payload.expected_schedule_hash,
                expected_contents=[item.model_dump() for item in payload.contents],
            )
        except CampaignCopyConflict as exc:
            return _copy_error_response(exc)
        except start_service.CampaignStartError as exc:
            response = _start_error_with_message(exc)
            if response is not None:
                return response
            _raise_start_error(exc)
    try:
        result = await campaign_service.dispatch_campaign(
            campaign_id=str(campaign_id),
            teacher_id=str(current["id"]),
        )
    except CampaignCopyConflict as exc:
        return _copy_error_response(exc)
    except campaign_service.CampaignDomainError as exc:
        response = _start_error_with_message(exc)
        if response is not None:
            return response
        _raise_campaign_error(exc)
    return result


__all__ = ["router"]
