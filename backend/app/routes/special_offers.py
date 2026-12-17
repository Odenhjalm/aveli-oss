from __future__ import annotations

import hashlib
import logging
from typing import Annotated, Any, NoReturn
from uuid import UUID

from fastapi import (
    APIRouter,
    Body,
    File,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from ..services.special_offer_readiness_projection_service import education_offer_facts
from starlette.responses import JSONResponse

from ..auth import CurrentUser
from ..config import settings
from ..db import pool
from ..permissions import TeacherEntryUser
from ..repositories import media_assets as media_assets_repo
from ..repositories import orders as orders_repo
from ..repositories import special_offers as special_offers_repo
from .. import schemas
from ..schemas.checkout import (
    CheckoutCreateResponse,
    EducationCheckoutResponse,
    SpecialOfferAcquisitionCheckoutRequest,
)
from ..schemas.special_offers import (
    SpecialOfferCreate,
    SpecialOfferShareLinkResponse,
    TeacherActiveOfferLinksResponse,
)
from ..services import (
    acquisition_intent_service,
    meta_capi_service,
    special_offer_observability,
    special_offer_acquisition_checkout_service,
    special_offer_checkout_service,
    special_offer_execution_read_service,
    special_offer_execution_service,
    special_offer_key_art_generation_service,
    special_offer_course_dependency_guard,
    special_offer_package_description_service,
    special_offer_public_openability_service,
    special_offer_share_link_service,
    special_offer_video_service,
    special_offers_service,
    storage_service,
    teacher_active_offer_links_service,
    teacher_offer_campaign_email_service,
)
from . import studio as studio_routes
from ..services.special_offer_output_versioning import (
    maybe_derive_aspect_ratio,
    output_metadata_from_mapping,
)

router = APIRouter(tags=["special-offers"])
logger = logging.getLogger(__name__)


class SpecialOfferVideoUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=255)
    size_bytes: StrictInt = Field(ge=1)


class SpecialOfferRecheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)


class EducationOfferPreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    course_ids: list[UUID] = Field(min_length=1,max_length=5)
    price_amount_cents: StrictInt = Field(gt=0)
    education_duration_months: StrictInt | None = None

    @field_validator('education_duration_months')
    @classmethod
    def duration(cls,value):
        if value is not None and value not in (9,12):raise ValueError('membership_terms_invalid')
        return value


@router.post('/api/teachers/special-offers/education-preview')
async def education_offer_preview(body:EducationOfferPreviewRequest,current_user:TeacherEntryUser):
    from ..services.education_offer_preview_service import preview
    try:
        return await preview(pool,teacher_id=str(current_user['id']),**body.model_dump())
    except special_offers_service.SpecialOfferDomainError as exc:
        raise HTTPException(status_code=exc.status_code,detail={'error_code':exc.code,
            'message':'Förhandsvisningen kunde inte tas fram. Kontrollera kursvalet.'}) from exc


@router.get("/special-offers/orders/{order_id}/result")
async def special_offer_order_result(order_id: UUID, current_user: CurrentUser):
    from ..services import special_offer_result_service as result

    try:
        return await result.read_result(str(order_id), str(current_user["id"]))
    except result.ResultNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/special-offers/orders/{order_id}/recheck")
async def special_offer_order_recheck(
    order_id: UUID, body: SpecialOfferRecheckRequest, current_user: CurrentUser
):
    from ..services import special_offer_result_service as result

    try:
        return await result.recheck(
            str(order_id), str(current_user["id"]), expected_revision=body.revision,
        )
    except result.ResultNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        from ..services.education_package_purchase_service import EducationPurchaseError
        if isinstance(exc,EducationPurchaseError):
            return JSONResponse(status_code=exc.status_code,content={'status':'error','error_code':exc.error_code,
                'message':exc.message,'recovery_action':exc.recovery_action})
        raise


class SpecialOfferExecutionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_ids: list[UUID] | None = None
    price_amount_cents: int | None = Field(default=None, ge=1)
    price_currency: str | None = Field(default=None, min_length=3, max_length=3)
    product_title: str | None = None
    product_description: str | None = None
    product_tagline: str | None = None
    special_offer_dependency_confirmation_hash: str | None = None
    education_duration_months: StrictInt | None = None

    @field_validator('education_duration_months')
    @classmethod
    def _education_duration(cls,value):
        if value not in (9,12): raise ValueError('membership_terms_invalid')
        return value


class SpecialOfferRegenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_overwrite: bool = False


class SpecialOfferPackageDescriptionGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str | None = Field(default=None, max_length=128)
    teacher_description_guidance: str | None = Field(default=None, max_length=500)
    regenerate: bool = False
    suggestion_only: bool = Field(default=False, strict=True)

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise ValueError("request_id contains control characters")
        normalized = " ".join(value.split()).strip()
        if not normalized:
            raise ValueError("request_id must not be blank")
        return normalized

    @field_validator("teacher_description_guidance")
    @classmethod
    def _validate_guidance(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise ValueError("teacher_description_guidance contains control characters")
        normalized = " ".join(value.split()).strip()
        if not normalized:
            return None
        return normalized


class SpecialOfferArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = Field(default=None, max_length=64)
    request_id: str | None = Field(default=None, max_length=128)


class SpecialOfferActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = Field(default=None, max_length=64)
    request_id: str | None = Field(default=None, max_length=128)


def _stringify_uuid(value: Any) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error_code": "special_offer_domain_unavailable"},
        ) from exc


def _raise_special_offer_error(
    exc: special_offers_service.SpecialOfferDomainError,
) -> NoReturn:
    detail: dict[str, Any] = {"error_code": exc.code}
    education_errors={
        'package_membership_terms_required':'Medlemskap ska ingå i paketet. Välj 9 eller 12 månader och förbered erbjudandet igen.',
        'membership_terms_invalid':'Välj 9 eller 12 månaders utbildning med samma inkluderade medlemstid.',
        'education_terms_immutable':'Utbildningens längd är låst. Skapa ett nytt erbjudande för att ändra villkoren.',
    }
    if exc.code in education_errors:
        detail['message']=education_errors[exc.code]
        detail['recovery_action']=None
    text_id = str(exc.context.get("text_id") or "").strip()
    if text_id:
        detail["text_id"] = text_id
    for key in (
        "campaign_status",
        "campaign_blocked_reason",
        "provider_selected",
        "required_compositor_version",
        "package_description_generation_id",
        "package_description_moderation_status",
        "package_description_current",
    ):
        value = exc.context.get(key)
        if value is not None:
            detail[key] = value
    raise HTTPException(status_code=exc.status_code, detail=detail) from exc


async def _require_teacher_authored_offer(
    special_offer_id: UUID | str,
    teacher_id: str,
) -> None:
    offer = await special_offers_service.get_offer(pool, special_offer_id)
    if (
        str(getattr(offer, "offer_class", "") or "") != "teacher_authored"
        or str(offer.teacher_id) != teacher_id
    ):
        raise special_offers_service.SpecialOfferDomainError(
            "special_offer_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )


async def _current_special_offer_id_for_teacher(teacher_id: str) -> str | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        special_offer_ids = await special_offers_repo.list_teacher_special_offer_ids(
            conn,
            teacher_id=teacher_id,
            limit=1,
        )
    if not special_offer_ids:
        return None
    return special_offer_ids[0]


def _safe_subject_hash(value: Any) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return "missing"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _log_execution_current_empty(current: dict[str, Any]) -> None:
    logger.warning(
        "special_offer_execution_current_empty",
        extra={
            "teacher_subject_hash": _safe_subject_hash(current.get("id")),
            "matched_offer_count": 0,
            "reason": "no_non_archived_special_offer_for_resolved_teacher",
        },
    )


async def _special_offer_image_payload(
    media_asset_id: str | None,
    *,
    compositor_version: str | None = None,
    output_width: int | None = None,
    output_height: int | None = None,
    aspect_ratio: float | None = None,
    source_art_generation_id: str | None = None,
) -> dict[str, Any] | None:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        return None

    asset = await media_assets_repo.get_media_asset(normalized_media_asset_id)
    if asset is None:
        return None

    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    state = str(asset.get("state") or "").strip().lower()
    playback_format = str(asset.get("playback_format") or "").strip().lower()
    playback_object_path = str(asset.get("playback_object_path") or "").strip()
    if (
        media_type != "image"
        or purpose != "special_offer_composite_image"
        or state != "ready"
        or playback_format != "jpg"
        or not playback_object_path
    ):
        return None

    resolved_url = storage_service.get_storage_service(
        settings.media_public_bucket
    ).public_url(playback_object_path)
    if not str(resolved_url or "").strip():
        return None

    metadata = output_metadata_from_mapping(
        {
            "compositor_version": compositor_version,
            "output_width": output_width,
            "output_height": output_height,
            "aspect_ratio": aspect_ratio
            if aspect_ratio is not None
            else maybe_derive_aspect_ratio(output_width, output_height),
        },
    )

    return {
        "media_id": normalized_media_asset_id,
        "state": "ready",
        "resolved_url": resolved_url,
        "source_art_generation_id": (
            _stringify_uuid(source_art_generation_id)
            if source_art_generation_id is not None
            else None
        ),
        **metadata,
    }


def _letter_image_url(playback_object_path: str | None) -> str | None:
    normalized = str(playback_object_path or "").strip()
    if not normalized:
        return None
    try:
        resolved = storage_service.get_storage_service(
            settings.media_public_bucket
        ).public_url(normalized)
    except storage_service.StorageServiceError:
        # Leave the image URL unset if storage is unavailable so the dialog can show a fallback.
        return None
    return str(resolved or "").strip() or None


def _current_video_payload(offer_row: Any) -> dict[str, Any] | None:
    if not offer_row:
        return None
    return special_offer_video_service.governed_video_payload(
        media_asset_id=offer_row.get("current_video_media_asset_id"),
        playback_object_path=offer_row.get("current_video_playback_object_path"),
    )


async def _build_special_offer_execution_payload(
    *,
    special_offer_id: str,
    execution_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    offer = await special_offers_service.get_offer(pool, special_offer_id)
    state = (
        execution_state
        or await special_offer_execution_read_service.get_special_offer_execution_state(
            pool,
            special_offer_id=special_offer_id,
        )
    )
    active_media_asset_id = (
        str(state.get("active_media_asset_id") or "").strip() or None
    )
    image = await _special_offer_image_payload(
        active_media_asset_id,
        compositor_version=state.get("active_compositor_version"),
        output_width=state.get("active_output_width"),
        output_height=state.get("active_output_height"),
        aspect_ratio=state.get("active_output_aspect_ratio"),
        source_art_generation_id=state.get("active_output_source_art_generation_id"),
    )
    usable_package_description_text = str(
        state.get("usable_package_description_text") or ""
    ).strip()
    if usable_package_description_text:
        current_package_description_payload: dict[str, Any] | None = {
            "package_description": usable_package_description_text,
            "lineage": {
                "current": True,
                "source_kind": state.get("package_description_source_kind"),
                "generation_context_stale": bool(state.get("generation_context_stale")),
            },
        }
    else:
        current_package_description = (
            await special_offer_package_description_service.read_current_package_description_projection(
                pool,
                special_offer_id=special_offer_id,
            )
        )
        current_package_description_payload = _package_description_projection_payload(current_package_description)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        public_openability = await special_offer_public_openability_service.evaluate_public_openability(
            conn, special_offer_id=special_offer_id
        )
    campaign_eligible = bool(state.get("campaign_ready")) and public_openability.openable
    campaign_eligibility_blocker = None
    if not campaign_eligible:
        campaign_eligibility_blocker = (
            public_openability.blocker_code
            if bool(state.get("campaign_ready"))
            else state.get("primary_blocker") or state.get("blocked_reason") or "campaign_offer_readiness_unavailable"
        )

    return {
        "special_offer_id": _stringify_uuid(state.get("special_offer_id") or offer.id),
        **education_offer_facts(offer.model_dump()),
        "letter_image_url": (
            str(image["resolved_url"])
            if image
            and teacher_offer_campaign_email_service.letter_carries_composite(
                {
                    "image_current": state.get("image_current"),
                    "terms_version": offer.terms_version,
                }
            )
            else _letter_image_url(
                state.get("usable_image_playback_object_path") or state.get("active_source_art_playback_object_path")
            )
        ),
        "active_output_id": (
            _stringify_uuid(state["active_output_id"]) if state.get("active_output_id") is not None else None
        ),
        "active_media_asset_id": (
            _stringify_uuid(state["active_media_asset_id"]) if state.get("active_media_asset_id") is not None else None
        ),
        "state_hash": str(state.get("state_hash") or offer.state_hash),
        "product_title": offer.product_title,
        "product_description": offer.product_description,
        "product_tagline": offer.product_tagline,
        "active_compositor_version": state.get("active_compositor_version"),
        "active_output_width": state.get("active_output_width"),
        "active_output_height": state.get("active_output_height"),
        "active_output_aspect_ratio": state.get("active_output_aspect_ratio"),
        "active_output_source_art_generation_id": (
            _stringify_uuid(state["active_output_source_art_generation_id"])
            if state.get("active_output_source_art_generation_id") is not None
            else None
        ),
        "active_source_art_generation_id": (
            _stringify_uuid(state["active_source_art_generation_id"])
            if state.get("active_source_art_generation_id") is not None
            else None
        ),
        "active_source_art_profile": state.get("active_source_art_profile"),
        "active_source_art_input_hash": state.get("active_source_art_input_hash"),
        "required_compositor_version": state.get("required_compositor_version"),
        "required_output_width": state.get("required_output_width"),
        "required_output_height": state.get("required_output_height"),
        "required_output_aspect_ratio": state.get("required_output_aspect_ratio"),
        "attempt_id": (_stringify_uuid(state["attempt_id"]) if state.get("attempt_id") is not None else None),
        "status": state.get("status"),
        "text_id": state.get("text_id"),
        "source_count": int(state.get("source_count") or len(offer.courses)),
        "overwrite_applied": bool(state.get("overwrite_applied")),
        "image_current": bool(state.get("image_current")),
        "image_required": bool(state.get("image_required")),
        "usable_image": bool(state.get("usable_image")),
        "usable_image_source_kind": state.get("usable_image_source_kind"),
        "image_failure_reason": state.get("image_failure_reason"),
        "usable_package_description": bool(state.get("usable_package_description")),
        "package_description_source_kind": state.get("package_description_source_kind"),
        "package_failure_reason": state.get("package_failure_reason"),
        "generation_context_stale": bool(state.get("generation_context_stale")),
        "composite_current": bool(state.get("composite_current")),
        "composite_blocker": state.get("composite_blocker"),
        "commerce_mapping_current": bool(state.get("commerce_mapping_current")),
        "campaign_ready": bool(state.get("campaign_ready")),
        "campaign_eligible": campaign_eligible,
        "campaign_eligibility_blocker": campaign_eligibility_blocker,
        "campaign_eligibility_reason": public_openability.reason_code,
        "blocker_codes": list(state.get("blocker_codes") or ()),
        "advisory_codes": list(state.get("advisory_codes") or ()),
        "primary_blocker": state.get("primary_blocker"),
        "price_amount_cents": int(offer.price_amount_cents),
        "price_currency": str(state.get("price_currency") or offer.price_currency),
        "formatted_price": state.get("formatted_price"),
        "sellable": bool(state.get("sellable")),
        "lifecycle_status": offer.lifecycle_status,
        "checkout_ready": bool(state.get("checkout_ready")),
        "activation_ready": bool(state.get("activation_ready")),
        "activation_blocked_reason": state.get("activation_blocked_reason"),
        "prepared": bool(state.get("prepared")),
        "prepared_at": state.get("prepared_at"),
        "commerce_status": state.get("commerce_status"),
        "blocked_reason": state.get("blocked_reason"),
        "product_title_ready": bool(state.get("product_title_ready")),
        "product_description_ready": bool(state.get("product_description_ready")),
        "product_surface_ready_for_prepare": bool(state.get("product_surface_ready_for_prepare")),
        "product_surface_ready_for_discovery": bool(state.get("product_surface_ready_for_discovery")),
        "course_ids": [str(course.course_id) for course in offer.courses],
        "image": image,
        # Return media_id, state and resolved_url for the bound offer video, otherwise null.
        "video": _current_video_payload(getattr(public_openability, "offer_row", None)),
        "package_description_current": current_package_description_payload,
    }


def _package_description_projection_payload(
    projection: (special_offer_package_description_service.SpecialOfferPackageDescriptionRuntimeProjection | None),
) -> dict[str, Any] | None:
    if projection is None:
        return None
    return {
        "package_description": projection.package_description,
        "lineage": dict(projection.lineage),
    }


@router.get(
    "/api/teachers/special-offers/active-links",
    response_model=TeacherActiveOfferLinksResponse,
)
async def get_teacher_active_offer_links(
    current: TeacherEntryUser,
) -> TeacherActiveOfferLinksResponse:
    return await teacher_active_offer_links_service.read_teacher_active_offer_links(
        str(current["id"])
    )


@router.get("/api/teachers/special-offers/execution/current")
async def get_current_special_offer_execution_state(
    current: TeacherEntryUser,
) -> dict[str, Any]:
    special_offer_id = await _current_special_offer_id_for_teacher(str(current["id"]))
    if special_offer_id is None:
        _log_execution_current_empty(current)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "special_offer_not_found"},
        )
    try:
        return await _build_special_offer_execution_payload(
            special_offer_id=special_offer_id,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/package-description/generate")
async def generate_special_offer_package_description(
    special_offer_id: UUID,
    current: TeacherEntryUser,
    request: SpecialOfferPackageDescriptionGenerateRequest | None = Body(default=None),
) -> dict[str, Any]:
    if not isinstance(request, SpecialOfferPackageDescriptionGenerateRequest):
        request = SpecialOfferPackageDescriptionGenerateRequest()
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        generation_result = await special_offer_package_description_service.generate_special_offer_package_description(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
            actor_subject_id=str(current["id"]),
            bind_current=not request.suggestion_only,
            request_id=request.request_id,
            teacher_description_guidance=request.teacher_description_guidance,
            regenerate=request.regenerate,
        )
        if request.suggestion_only:
            suggestion = generation_result.get("suggestion")
            if generation_result.get("moderation_status") != "approved" or not suggestion:
                raise special_offers_service.SpecialOfferDomainError(
                    "package_description_moderation_rejected",
                    status_code=status.HTTP_409_CONFLICT,
                )
            return {"suggestion": suggestion}

        current_projection = (
            await special_offer_package_description_service.read_current_package_description_projection(
                pool,
                special_offer_id=str(special_offer_id),
            )
        )
        if current_projection is None or not bool(generation_result.get("current_binding_applied")):
            raise special_offers_service.SpecialOfferDomainError(
                "package_description_not_current",
                status_code=status.HTTP_409_CONFLICT,
                context={
                    "package_description_generation_id": generation_result.get("generation_id"),
                    "package_description_moderation_status": generation_result.get("moderation_status"),
                    "package_description_current": False,
                },
            )

        payload = await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
        )
        payload["package_description_generation"] = generation_result
        payload["package_description_current"] = _package_description_projection_payload(current_projection)
        return payload
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


class SpecialOfferPackageDescriptionManualRequest(BaseModel):
    """Accept a teacher-written package description of 80 to 4,000 characters after normalization."""

    model_config = ConfigDict(extra="forbid")

    package_description: str = Field(min_length=1, max_length=4000)
    request_id: str | None = Field(default=None, max_length=128)


@router.put("/api/teachers/special-offers/{special_offer_id}/package-description")
async def write_special_offer_package_description(
    special_offer_id: UUID,
    current: TeacherEntryUser,
    request: SpecialOfferPackageDescriptionManualRequest = Body(...),
) -> dict[str, Any]:
    """Save and bind the teacher's package description using the same response shape as generation."""
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        generation_result = (
            await special_offer_package_description_service.write_manual_special_offer_package_description(
                pool,
                special_offer_id=str(special_offer_id),
                teacher_id=str(current["id"]),
                actor_subject_id=str(current["id"]),
                package_description=request.package_description,
                request_id=request.request_id,
            )
        )
        current_projection = (
            await special_offer_package_description_service.read_current_package_description_projection(
                pool,
                special_offer_id=str(special_offer_id),
            )
        )
        if current_projection is None or not bool(
            generation_result.get("current_binding_applied")
        ):
            raise special_offers_service.SpecialOfferDomainError(
                "package_description_not_current",
                status_code=status.HTTP_409_CONFLICT,
                context={
                    "package_description_generation_id": generation_result.get(
                        "generation_id"
                    ),
                    "package_description_moderation_status": generation_result.get(
                        "moderation_status"
                    ),
                    "package_description_current": False,
                },
            )

        payload = await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
        )
        payload["package_description_generation"] = generation_result
        payload["package_description_current"] = (
            _package_description_projection_payload(current_projection)
        )
        return payload
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post(
    "/api/special-offers/{special_offer_id}/checkout-session",
    response_model=CheckoutCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_special_offer_checkout_session(
    special_offer_id: UUID,
) -> CheckoutCreateResponse:
    del special_offer_id
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail={"error_code": special_offer_checkout_service.DIRECT_CHECKOUT_RETIRED},
    )


async def _store_special_offer_marketing_signal(
    *,
    order_id: str | None,
    user_id: str,
    signal: meta_capi_service.ConversionSignal | None,
) -> None:
    if not order_id:
        return
    if signal is None:
        # No usable consent now also clears a reused order's earlier signal.
        await meta_capi_service.clear_signal_on_order(order_id)
        return
    if not meta_capi_service.enabled():
        return
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                order = await orders_repo.get_order_for_update(order_id, conn=conn)
                if (
                    not order
                    or str(order.get("user_id")) != user_id
                    or order.get("status") != "pending"
                ):
                    return
                entry = (order.get("metadata") or {}).get(meta_capi_service.METADATA_KEY)
                if isinstance(entry, dict) and entry.get("status") in {
                    meta_capi_service.STATUS_SENT,
                    meta_capi_service.STATUS_SENDING,
                }:
                    return
                # The order lock serializes attachment with settlement. A
                # completed/replayed checkout never replaces a paid signal.
                await meta_capi_service.attach_signal_to_order(
                    order_id=order_id, user_id=user_id, signal=signal, conn=conn
                )
            await conn.commit()
    except Exception as exc:  # noqa: BLE001 - measurement cannot block checkout
        logger.warning(
            "special_offer_marketing_signal_failed order_id=%s error_type=%s",
            order_id,
            type(exc).__name__,
        )


@router.post(
    "/api/special-offers/{special_offer_id}/acquisition-checkout-session",
    response_model=CheckoutCreateResponse | EducationCheckoutResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_special_offer_acquisition_checkout_session(
    special_offer_id: UUID,
    request: Request,
    current: CurrentUser,
    payload: SpecialOfferAcquisitionCheckoutRequest | None = Body(default=None),
) -> CheckoutCreateResponse | EducationCheckoutResponse:
    request_payload = payload or SpecialOfferAcquisitionCheckoutRequest()
    acquisition_intent_id = str(request_payload.acquisition_intent_id or "").strip()
    acquisition_intent_token = str(
        request_payload.acquisition_intent_token or ""
    ).strip()
    if not acquisition_intent_id or not acquisition_intent_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "acquisition_intent_required"},
        )
    try:
        launch = await special_offer_acquisition_checkout_service.create_checkout_session(
            pool,
            special_offer_id=str(special_offer_id),
            user=current,
            acquisition_intent_id=acquisition_intent_id,
            acquisition_intent_token=acquisition_intent_token,
            source_authority=request_payload.source_authority,
            eligibility_id=request_payload.eligibility_id,
            course_group_id=request_payload.course_group_id,
            premium_offer_family_binding_id=(
                request_payload.premium_offer_family_binding_id
            ),
            authority_special_offer_id=request_payload.special_offer_id,
            expected_quote_id=request_payload.expected_quote_id,
            **({'terms_version':request_payload.terms_version} if request_payload.terms_version is not None else {}),
            **({'channel_context':request_payload.channel_context} if request_payload.channel_context is not None else {}),
        )
    except (
        special_offer_acquisition_checkout_service.SpecialOfferAdmissionError,
        special_offer_checkout_service.SpecialOfferClosedError,
    ) as exc:
        # Use the access error envelope so checkout can display the closure message verbatim.
        return JSONResponse(
            status_code=exc.status_code,
            content={"status": "error", "error_code": exc.error_code, "message": exc.message},
        )
    except special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        from ..services.education_package_purchase_service import EducationPurchaseError
        if isinstance(exc,EducationPurchaseError):
            return JSONResponse(status_code=exc.status_code,content={'status':'error','error_code':exc.error_code,
                'message':exc.message,'recovery_action':exc.recovery_action})
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc
    except acquisition_intent_service.AcquisitionIntentError as exc:
        if exc.message:
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "status": "error",
                    "error_code": exc.error_code,
                    "message": exc.message,
                },
            )
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc

    signal = (
        meta_capi_service.capture_signal(request_payload.marketing_signal.model_dump(), request)
        if request_payload.marketing_signal is not None
        else None
    )
    await _store_special_offer_marketing_signal(
        order_id=str(launch.order_id) if launch.order_id else None,
        user_id=str(current.get("id") or ""),
        signal=signal,
    )
    return launch


@router.post(
    "/api/teachers/special-offers/{special_offer_id}/share-link",
    response_model=SpecialOfferShareLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_special_offer_share_link(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> SpecialOfferShareLinkResponse:
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        created = await special_offer_share_link_service.create_share_link(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
        )
    except special_offer_share_link_service.SpecialOfferShareLinkError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc
    except special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc
    return SpecialOfferShareLinkResponse(
        special_offer_id=created.row["special_offer_id"],
        share_url=created.share_url,
        expires_at=created.valid_until or created.row["expires_at"],
    )


@router.post(
    "/api/teachers/special-offers/execution",
    status_code=status.HTTP_201_CREATED,
)
async def create_special_offer_execution(
    payload: SpecialOfferCreate,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        execution_state = (
            await special_offer_execution_service.create_special_offer_execution(
                pool,
                teacher_id=str(current["id"]),
                course_ids=[str(course_id) for course_id in payload.course_ids],
                price_amount_cents=int(payload.price_amount_cents),
                price_currency=str(payload.price_currency),
                product_title=payload.product_title,
                product_description=payload.product_description,
                product_tagline=payload.product_tagline,
                **({'education_duration_months':payload.education_duration_months} if payload.education_duration_months is not None else {}),
            )
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=_stringify_uuid(execution_state["special_offer_id"]),
            execution_state=execution_state,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.patch("/api/teachers/special-offers/{special_offer_id}/execution")
async def update_special_offer_execution(
    special_offer_id: UUID,
    payload: SpecialOfferExecutionUpdateRequest,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        product_update_kwargs: dict[str, Any] = {}
        for field_name in (
            "product_title",
            "product_description",
            "product_tagline",
            "education_duration_months",
        ):
            if field_name in payload.model_fields_set:
                product_update_kwargs[field_name] = getattr(payload, field_name)
        execution_state = (
            await special_offer_execution_service.update_special_offer_execution(
                pool,
                special_offer_id=str(special_offer_id),
                teacher_id=str(current["id"]),
                course_ids=(
                    [str(course_id) for course_id in payload.course_ids]
                    if payload.course_ids is not None
                    else None
                ),
                price_amount_cents=payload.price_amount_cents,
                price_currency=payload.price_currency,
                special_offer_dependency_confirmation_hash=(
                    payload.special_offer_dependency_confirmation_hash
                ),
                **product_update_kwargs,
            )
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
            execution_state=execution_state,
        )
    except (
        special_offer_course_dependency_guard.SpecialOfferCourseDependencyError
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.detail
        ) from exc
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/archive")
async def archive_special_offer(
    special_offer_id: UUID,
    request: Request,
    current: TeacherEntryUser,
    payload: SpecialOfferArchiveRequest | None = Body(default=None),
) -> dict[str, Any]:
    request_id = None
    reason_code = None
    if payload is not None:
        request_id = payload.request_id
        reason_code = payload.reason_code
    request_id = (
        str(request_id or "").strip()
        or str(request.headers.get("Idempotency-Key") or "").strip()
        or str(request.headers.get("X-Request-Id") or "").strip()
        or None
    )
    try:
        await special_offers_service.archive_offer(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
            actor_subject_id=str(current["id"]),
            reason_code=reason_code,
            request_id=request_id,
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/activate")
async def activate_special_offer(
    special_offer_id: UUID,
    request: Request,
    current: TeacherEntryUser,
    payload: SpecialOfferActivateRequest | None = Body(default=None),
) -> dict[str, Any]:
    request_id = None
    reason_code = None
    if payload is not None:
        request_id = payload.request_id
        reason_code = payload.reason_code
    request_id = (
        str(request_id or "").strip()
        or str(request.headers.get("Idempotency-Key") or "").strip()
        or str(request.headers.get("X-Request-Id") or "").strip()
        or None
    )
    try:
        execution_state = await special_offer_execution_service.activate_special_offer(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
            actor_subject_id=str(current["id"]),
            reason_code=reason_code,
            request_id=request_id,
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
            execution_state=execution_state,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/prepare")
async def prepare_special_offer(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        execution_state = await special_offer_execution_service.prepare_special_offer(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
            execution_state=execution_state,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        if exc.code == "image_prepare_failed":
            _log_prepare_route_exception(
                special_offer_id=str(special_offer_id),
                exc=exc,
            )
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/execution/generate")
async def generate_special_offer_image(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        execution_state = (
            await special_offer_execution_service.generate_special_offer_image(
                pool,
                special_offer_id=str(special_offer_id),
                teacher_id=str(current["id"]),
            )
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
            execution_state=execution_state,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/execution/regenerate")
async def regenerate_special_offer_image(
    special_offer_id: UUID,
    payload: SpecialOfferRegenerateRequest,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        execution_state = (
            await special_offer_execution_service.regenerate_special_offer_image(
                pool,
                special_offer_id=str(special_offer_id),
                teacher_id=str(current["id"]),
                confirm_overwrite=bool(payload.confirm_overwrite),
            )
        )
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
            execution_state=execution_state,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post("/api/teachers/special-offers/{special_offer_id}/key-art/generate")
async def generate_special_offer_key_art(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        return await special_offer_key_art_generation_service.generate_special_offer_key_art_source(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


def _confirm_upload(
    attempt: dict[str, Any], execution: dict[str, Any]
) -> dict[str, Any]:
    generation_id = attempt["generation_id"]
    receipt = {
        "special_offer_id": attempt["special_offer_id"],
        "generation_id": generation_id,
    }
    if not (
        execution["special_offer_id"] == receipt["special_offer_id"]
        and execution.get("usable_image") is True
        and execution.get("usable_image_source_kind") == "teacher_upload"
        and execution.get("active_source_art_generation_id") == generation_id
    ):
        return {**receipt, "outcome": "unconfirmed"}
    if attempt["outcome"] == "source_selected":
        # A concurrent composer may already have published a current image.
        if (
            execution.get("composite_current")
            and execution.get("active_output_source_art_generation_id") == generation_id
        ):
            return {**receipt, "outcome": "unconfirmed"}
        return {**receipt, "outcome": "source_selected"}

    output = attempt["hybrid_output"]
    image = execution.get("image") or {}
    if (
        output.get("output_id")
        and output["output_id"] == execution.get("active_output_id")
        and output.get("media_asset_id")
        and output["media_asset_id"]
        == execution.get("active_media_asset_id")
        == image.get("media_id")
        and execution.get("active_output_source_art_generation_id")
        == generation_id
        == image.get("source_art_generation_id")
        and execution.get("image_current") is True
        and execution.get("composite_current") is True
        and image.get("state") == "ready"
        and image.get("resolved_url")
    ):
        return {
            **receipt,
            "outcome": "applied",
            "output_id": output["output_id"],
            "media_asset_id": output["media_asset_id"],
        }
    return {**receipt, "outcome": "unconfirmed"}


@router.post("/api/teachers/special-offers/{special_offer_id}/key-art/upload")
async def upload_special_offer_key_art(
    special_offer_id: UUID,
    current: TeacherEntryUser,
    file: Annotated[UploadFile, File(description="Teacher's own key art image")],
) -> dict[str, Any]:
    """Use the teacher's uploaded image as source art with the same ownership checks as generated artwork."""
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        image_bytes = await file.read()
        attempt = await special_offer_key_art_generation_service.upload_special_offer_key_art_source(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
            image_bytes=image_bytes,
        )
        receipt = attempt
        if attempt["outcome"] in {"composed", "source_selected"}:
            # Preserve the successful response shape consumed by older clients.
            # The aggregate status is informational and cannot identify this upload.
            try:
                key_art_status = {}
                if attempt["outcome"] == "composed":
                    key_art_status = await special_offer_key_art_generation_service.get_special_offer_key_art_status(
                        pool,
                        special_offer_id=special_offer_id,
                        teacher_id=str(current["id"]),
                    )
                payload = await _build_special_offer_execution_payload(
                    special_offer_id=str(special_offer_id)
                )
            except special_offers_service.SpecialOfferDomainError as exc:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "upload_receipt": {
                            "special_offer_id": str(special_offer_id),
                            "generation_id": attempt["generation_id"],
                            "outcome": "unconfirmed",
                        }
                    },
                ) from exc
            receipt = _confirm_upload(attempt, payload)
            if receipt["outcome"] == "applied":
                payload["key_art_upload"] = {
                    **key_art_status,
                    "hybrid_output_status": "succeeded",
                    "hybrid_output": attempt["hybrid_output"],
                }
                payload["upload_receipt"] = receipt
                return payload

        status_code = {
            "moderation_rejected": 422,
            "storage_failed": 503,
            "moderation_failed": 503,
        }.get(receipt["outcome"], 409)
        raise HTTPException(status_code=status_code, detail={"upload_receipt": receipt})
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)
    finally:
        await file.close()


@router.get("/api/teachers/special-offers/{special_offer_id}/key-art/status")
async def get_special_offer_key_art_status(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        return await special_offer_key_art_generation_service.get_special_offer_key_art_status(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.post(
    "/api/teachers/special-offers/{special_offer_id}/video/upload-url",
    response_model=schemas.CanonicalLessonMediaUploadUrlResponse,
)
async def create_special_offer_video_upload_url(
    special_offer_id: UUID,
    payload: SpecialOfferVideoUploadUrlRequest,
    current: TeacherEntryUser,
) -> schemas.CanonicalLessonMediaUploadUrlResponse:
    """Create the media and video records for a teacher's offer using the lesson media response format."""
    teacher_id = str(current["id"])
    try:
        await _require_teacher_authored_offer(special_offer_id, teacher_id)
        mime_type = studio_routes._require_studio_mime_type(payload.mime_type)
        ingest_format = studio_routes._studio_passthrough_ingest_format(
            media_type="video",
            filename=payload.filename,
            mime_type=mime_type,
        )
        media_asset, expires_at = await special_offer_video_service.create_upload_session(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=teacher_id,
            filename=payload.filename,
            mime_type=mime_type,
            ingest_format=ingest_format,
            size_bytes=payload.size_bytes,
            issue_upload_session=studio_routes._issue_canonical_media_upload_session,
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)
    return await studio_routes.canonical_media_upload_url_response(
        media_asset=media_asset,
        expires_at=expires_at,
        mime_type=mime_type,
    )


@router.get("/api/teachers/special-offers/{special_offer_id}/video/status")
async def get_special_offer_video_status(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        return await special_offer_video_service.read_status(
            pool,
            special_offer_id=str(special_offer_id),
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.delete("/api/teachers/special-offers/{special_offer_id}/video")
async def remove_special_offer_video(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    """Unbind and delete the current video, then remove its playlist and segments from storage."""
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        return await special_offer_video_service.remove_current_video(
            pool,
            special_offer_id=str(special_offer_id),
            teacher_id=str(current["id"]),
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


@router.get("/api/teachers/special-offers/{special_offer_id}/execution")
async def get_special_offer_execution_state(
    special_offer_id: UUID,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    try:
        await _require_teacher_authored_offer(special_offer_id, str(current["id"]))
        return await _build_special_offer_execution_payload(
            special_offer_id=str(special_offer_id),
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        _raise_special_offer_error(exc)


def _log_prepare_route_exception(
    *,
    special_offer_id: str,
    exc: special_offers_service.SpecialOfferDomainError,
) -> None:
    stage = str(exc.context.get("stage") or "").strip() or "unknown"
    special_offer_observability.log_exception(
        logger,
        "special_offer_prepare_route_failed",
        special_offer_id=special_offer_id,
        stage=stage,
        error_code=exc.code,
        status_code=exc.status_code,
        exc=exc,
    )
