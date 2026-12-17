from __future__ import annotations

from contextlib import asynccontextmanager
import importlib
import logging
import re
from typing import Any, AsyncIterator, Mapping, Sequence
from uuid import UUID

import httpx
from .. import stripe_client_facade as stripe
from psycopg import Error as PsycopgError
from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from ..config import settings
from ..repositories import special_offers as special_offers_repo
from .. import stripe_account_guard, stripe_mode
from . import special_offer_observability
from .education_membership_terms import education_months
from . import special_offer_course_dependency_guard
from . import special_offer_course_order
from . import special_offer_commerce_terms_service
from . import special_offer_composite_rendered_facts_service
from . import special_offer_usable_image_service
from . import special_offer_usable_package_description_service
from .special_offer_output_versioning import (
    CAMPAIGN_REQUIRED_OUTPUT_SPEC,
    RUNTIME_REQUIRED_OUTPUT_SPEC,
    output_matches_campaign_success,
    output_matches_runtime_currentness,
    output_metadata_from_mapping,
)
from .special_offer_readiness_projection_service import build_readiness_projection, education_offer_facts
from .special_offer_source_resolution_service import resolve_special_offer_sources
from .special_offer_text_catalog import (
    SPECIAL_OFFER_NO_OUTPUT_TO_REGENERATE,
    SPECIAL_OFFER_OVERWRITE_CONFIRMATION,
    get_special_offer_error_text_id,
    get_special_offer_status_text_id,
)
from .special_offers_service import (
    SpecialOfferDomainError,
    get_offer,
    normalize_product_surface_field,
    require_prepare_product_title,
)
from .storage_service import (
    StorageObjectNotFoundError,
    StorageServiceError,
    get_storage_service,
    storage_http_limits,
    storage_http_timeout,
)

logger = logging.getLogger(__name__)
_UNSET = object()
_REAL_CAMPAIGN_PROVIDER_SETTINGS = {"openai"}
_REQUIRED_CAMPAIGN_OPENAI_MODEL = "gpt-image-2.5-sunburst"
_LIFECYCLE_REASON_CODE_RE = re.compile(r"^[a-z0-9_.:-]+$")
_CAMPAIGN_FAILURE_STATUS_CODES = {
    "campaign_provider_failed": 503,
    "campaign_storage_failed": 503,
    "campaign_composition_failed": 503,
}


async def create_special_offer_execution(
    db: Any,
    *,
    teacher_id: UUID | str,
    course_ids: Sequence[UUID | str],
    price_amount_cents: int,
    price_currency: str = "sek",
    product_title: str | None = None,
    product_description: str | None = None,
    product_tagline: str | None = None,
    education_duration_months: int | None = None,
) -> dict[str, Any]:
    from .education_package_catalog_policy import membership_required
    if membership_required() and education_duration_months is None:
        raise SpecialOfferDomainError('package_membership_terms_required', status_code=422)
    created_offer = await _create_offer_state(
        db,
        teacher_id=teacher_id,
        course_ids=course_ids,
        price_amount_cents=price_amount_cents,
        price_currency=price_currency,
        product_title=product_title,
        product_description=product_description,
        product_tagline=product_tagline,
        **({'education_duration_months':education_duration_months} if education_duration_months is not None else {}),
    )
    return await get_special_offer_execution_state(
        db,
        special_offer_id=created_offer.id,
    )


async def update_special_offer_execution(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    course_ids: Sequence[UUID | str] | None = None,
    price_amount_cents: int | None = None,
    price_currency: str | None = None,
    product_title: Any = _UNSET,
    product_description: Any = _UNSET,
    product_tagline: Any = _UNSET,
    education_duration_months: Any = _UNSET,
    special_offer_dependency_confirmation_hash: str | None = None,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )

    current_offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(current_offer, normalized_teacher_id)
    _ensure_offer_not_archived(current_offer)
    education_changed = False
    if education_duration_months is not _UNSET:
        try:
            education_duration_months = education_months(education_duration_months)
        except ValueError as exc:
            raise SpecialOfferDomainError('membership_terms_invalid',status_code=422) from exc
        education_changed = education_duration_months != current_offer.education_duration_months
        if education_changed and current_offer.lifecycle_status != 'draft':
            raise SpecialOfferDomainError('education_terms_immutable',status_code=409)
    current_course_ids = [str(course.course_id) for course in current_offer.courses]

    normalized_course_ids: list[str] | None = None
    if course_ids is not None:
        normalized_course_ids = await _canonical_course_ids(
            db,
            _normalize_ordered_course_ids(course_ids),
        )

    normalized_price_amount: int | None = None
    if price_amount_cents is not None:
        normalized_price_amount = _validate_price_amount(price_amount_cents)

    normalized_price_currency: str | None = None
    if price_currency is not None:
        normalized_price_currency = _validate_price_currency(price_currency)
    if (education_changed or current_offer.terms_version=='education_package_v3') and (normalized_price_currency or current_offer.price_currency)!='sek':
        raise SpecialOfferDomainError('membership_terms_invalid',status_code=422)

    normalized_product_title = (
        normalize_product_surface_field("product_title", product_title)
        if product_title is not _UNSET
        else getattr(current_offer, "product_title", None)
    )
    normalized_product_description = (
        normalize_product_surface_field(
            "product_description",
            product_description,
        )
        if product_description is not _UNSET
        else getattr(current_offer, "product_description", None)
    )
    normalized_product_tagline = (
        normalize_product_surface_field("product_tagline", product_tagline)
        if product_tagline is not _UNSET
        else getattr(current_offer, "product_tagline", None)
    )

    courses_changed = (
        normalized_course_ids is not None
        and normalized_course_ids != current_course_ids
    )
    price_changed = (
        normalized_price_amount is not None
        and normalized_price_amount != current_offer.price_amount_cents
    )
    currency_changed = (
        normalized_price_currency is not None
        and normalized_price_currency != current_offer.price_currency
    )
    product_title_changed = (
        product_title is not _UNSET
        and normalized_product_title != getattr(current_offer, "product_title", None)
    )
    product_description_changed = (
        product_description is not _UNSET
        and normalized_product_description
        != getattr(current_offer, "product_description", None)
    )
    product_tagline_changed = (
        product_tagline is not _UNSET
        and normalized_product_tagline
        != getattr(current_offer, "product_tagline", None)
    )
    product_surface_changed = (
        product_title_changed or product_description_changed or product_tagline_changed
    )
    direct_description_moderation = (
        special_offer_usable_package_description_service.moderate_direct_product_description_candidate(
            normalized_product_description
        )
        if product_description is not _UNSET
        and normalized_product_description is not None
        else None
    )
    if (
        not courses_changed
        and not price_changed
        and not currency_changed
        and not product_surface_changed
        and not education_changed
        and direct_description_moderation is None
    ):
        return await get_special_offer_execution_state(
            db,
            special_offer_id=normalized_special_offer_id,
        )

    description_input_surfaces: list[str] = []
    if courses_changed:
        if set(normalized_course_ids or []) != set(current_course_ids):
            description_input_surfaces.append("selected_course_set")
        if normalized_course_ids != current_course_ids:
            description_input_surfaces.append("selected_course_order")
    if product_title_changed:
        description_input_surfaces.append("product_title")
    if product_tagline_changed:
        description_input_surfaces.append("product_tagline")

    state_hash_surfaces: list[str] = []
    if product_description_changed:
        state_hash_surfaces.append("product_description")
    if price_changed:
        state_hash_surfaces.append("price_amount_cents")
    if currency_changed:
        state_hash_surfaces.append("price_currency")

    changed_input_surfaces = description_input_surfaces + state_hash_surfaces

    dependency_plan = None
    if changed_input_surfaces:
        dependency_plan = await special_offer_course_dependency_guard.require_special_offer_dependency_confirmation(
            special_offer_id=normalized_special_offer_id,
            mutation_kind="special_offer_execution_package_description_input_change",
            confirmation_hash=special_offer_dependency_confirmation_hash,
            changed_input_surfaces=changed_input_surfaces,
            mutation_fingerprint={
                "special_offer_id": normalized_special_offer_id,
                "course_ids": normalized_course_ids
                if normalized_course_ids is not None
                else current_course_ids,
                "product_title": normalized_product_title,
                "product_tagline": normalized_product_tagline,
                "product_description": normalized_product_description,
                "price_amount_cents": (
                    normalized_price_amount
                    if normalized_price_amount is not None
                    else int(current_offer.price_amount_cents)
                ),
                "price_currency": (
                    normalized_price_currency
                    if normalized_price_currency is not None
                    else str(current_offer.price_currency)
                ),
            },
        )

    moderation_rejected = False
    async with _write_transaction(db) as conn:
        locked_offer = await _require_owned_special_offer(
            conn,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
        if education_changed and isinstance(locked_offer,Mapping) and (
            locked_offer.get('education_duration_months') != current_offer.education_duration_months
            or locked_offer.get('lifecycle_status') != 'draft'
        ):
            raise SpecialOfferDomainError('special_offer_state_conflict',status_code=409)
        if isinstance(locked_offer, Mapping) and str(
            locked_offer.get("state_hash") or ""
        ) != str(current_offer.state_hash):
            raise SpecialOfferDomainError(
                "special_offer_state_conflict",
                status_code=409,
            )
        if courses_changed:
            await _validate_selected_courses(
                conn,
                teacher_id=normalized_teacher_id,
                course_ids=normalized_course_ids or [],
            )
        try:
            if direct_description_moderation is not None and not (
                direct_description_moderation.approved
            ):
                await (
                    special_offer_usable_package_description_service
                ).append_direct_product_description_moderation_evidence(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    actor_subject_id=normalized_teacher_id,
                    decision=direct_description_moderation,
                    metadata={"candidate_persisted": False},
                )
                moderation_rejected = True
            elif price_changed or currency_changed:
                await special_offers_repo.update_special_offer_price(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    price_amount_cents=(
                        normalized_price_amount
                        if normalized_price_amount is not None
                        else int(current_offer.price_amount_cents)
                    ),
                    price_currency=(
                        normalized_price_currency
                        if normalized_price_currency is not None
                        else str(current_offer.price_currency)
                    ),
                )
            if product_surface_changed and not moderation_rejected:
                await special_offers_repo.update_special_offer_product_surface(
                    conn,
                    normalized_special_offer_id,
                    product_title=normalized_product_title,
                    product_description=normalized_product_description,
                    product_tagline=normalized_product_tagline,
                )
            if direct_description_moderation is not None and not moderation_rejected:
                await (
                    special_offer_usable_package_description_service
                ).append_direct_product_description_moderation_evidence(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    actor_subject_id=normalized_teacher_id,
                    decision=direct_description_moderation,
                    metadata={"candidate_persisted": True},
                )
            if courses_changed and not moderation_rejected:
                # IMPORTANT:
                # Course replacement relies on the DEFERRABLE course-set trigger.
                # The transaction may observe an intermediate empty set, but the
                # final commit must satisfy the 1..5 contiguous-position contract.
                await special_offers_repo.replace_special_offer_courses(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    ordered_course_ids=normalized_course_ids or [],
                )
            if education_changed and not moderation_rejected:
                changed = await special_offers_repo.update_special_offer_education_terms(
                    conn,special_offer_id=normalized_special_offer_id,
                    education_duration_months=education_duration_months,
                )
                if not changed:
                    raise SpecialOfferDomainError('education_terms_immutable',status_code=409)
            try:
                # Invalidate the binding only when description inputs change.
                if not moderation_rejected:
                    await (
                        special_offer_course_dependency_guard
                    ).append_course_dependency_invalidation_events_to_connection(
                        conn,
                        dependency_plan if description_input_surfaces else None,
                        actor_subject_id=normalized_teacher_id,
                    )
            except Exception as exc:
                raise SpecialOfferDomainError(
                    "special_offer_package_description_invalidation_failed",
                    status_code=503,
                ) from exc
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    if moderation_rejected:
        raise SpecialOfferDomainError(
            "special_offer_product_description_moderation_rejected",
            status_code=409,
        )

    return await get_special_offer_execution_state(
        db,
        special_offer_id=normalized_special_offer_id,
    )


async def generate_special_offer_image(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
) -> dict[str, Any]:
    try:
        normalized_special_offer_id = _normalize_uuid(
            special_offer_id,
            code="special_offer_invalid_id",
        )
        normalized_teacher_id = _normalize_uuid(
            teacher_id,
            code="special_offer_invalid_teacher_id",
        )

        offer = await get_offer(db, normalized_special_offer_id)
        await _ensure_owned_offer(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
        _ensure_offer_not_archived(offer)
        active_output = await _get_active_output(
            db,
            special_offer_id=normalized_special_offer_id,
        )
        if active_output is not None:
            raise SpecialOfferDomainError(
                "special_offer_asset_already_exists",
                status_code=409,
            )

        hybrid_result = await _try_create_explicit_hybrid_offer_image(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
            overwrite=False,
        )
        return await _build_execution_state(
            db,
            special_offer_id=normalized_special_offer_id,
            latest_result=hybrid_result,
        )
    except SpecialOfferDomainError as exc:
        mapped_exc = _with_special_offer_text_id(
            exc,
            text_id=get_special_offer_error_text_id(
                exc.code,
                is_regenerate=False,
            ),
        )
        if mapped_exc is exc:
            raise
        raise mapped_exc from exc


async def regenerate_special_offer_image(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    confirm_overwrite: bool = False,
) -> dict[str, Any]:
    try:
        (
            normalized_special_offer_id,
            normalized_teacher_id,
            offer,
        ) = await _prepare_regenerate_offer(
            db,
            special_offer_id=special_offer_id,
            teacher_id=teacher_id,
            confirm_overwrite=confirm_overwrite,
        )

        hybrid_result = await _try_create_explicit_hybrid_offer_image(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
            overwrite=True,
        )
        return await _build_execution_state(
            db,
            special_offer_id=normalized_special_offer_id,
            latest_result=hybrid_result,
        )
    except SpecialOfferDomainError as exc:
        mapped_exc = _with_special_offer_text_id(
            exc,
            text_id=get_special_offer_error_text_id(
                exc.code,
                is_regenerate=True,
            ),
        )
        if mapped_exc is exc:
            raise
        raise mapped_exc from exc


async def prepare_special_offer(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(offer, normalized_teacher_id)
    if _offer_lifecycle_status(offer) == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)
    return await _prepare_loaded_special_offer(
        db,
        offer,
        normalized_special_offer_id=normalized_special_offer_id,
        normalized_teacher_id=normalized_teacher_id,
    )


async def prepare_intro_transition_special_offer(
    db: Any,
    *,
    special_offer_id: UUID | str,
    operator_subject_id: UUID | str,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_operator_id = _normalize_uuid(
        operator_subject_id,
        code="special_offer_invalid_operator_id",
    )
    offer = await get_offer(db, normalized_special_offer_id)
    # The class gate, mirrored: a teacher's offer does not exist on this path.
    if str(getattr(offer, "offer_class", "") or "") != "intro_transition":
        raise SpecialOfferDomainError("special_offer_not_found", status_code=404)
    if _offer_lifecycle_status(offer) == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)
    _log_prepare_stage(
        "operator_platform_prepare_started",
        special_offer_id=normalized_special_offer_id,
        operator_subject_id=normalized_operator_id,
        offer_class="intro_transition",
    )
    return await _prepare_loaded_special_offer(
        db,
        offer,
        normalized_special_offer_id=normalized_special_offer_id,
        normalized_teacher_id=str(offer.teacher_id),
    )


async def _prepare_loaded_special_offer(
    db: Any,
    offer: Any,
    *,
    normalized_special_offer_id: str,
    normalized_teacher_id: str,
) -> dict[str, Any]:
    """The prepare body, shared by the teacher path and the operator path."""
    _validate_prepare_subject(offer)
    try:
        async with _connection_scope(db) as conn:
            await _validate_selected_courses(
                conn,
                teacher_id=normalized_teacher_id,
                course_ids=[str(course.course_id) for course in offer.courses],
            )
    except SpecialOfferDomainError as exc:
        if exc.code in {
            "special_offer_source_invalid_media",
            "special_offer_output_conflict",
        }:
            raise SpecialOfferDomainError(
                "invalid_selected_courses",
                status_code=409,
            ) from exc
        raise

    package_description = (
        await special_offer_usable_package_description_service.resolve_usable_special_offer_package_description(
            db,
            special_offer_id=normalized_special_offer_id,
        )
    )
    if not package_description.usable:
        raise SpecialOfferDomainError(
            "special_offer_package_description_missing_or_invalid",
            status_code=409,
            context={"reason": package_description.failure_reason},
        )

    latest_result = await _ensure_current_prepare_image(
        db,
        special_offer_id=normalized_special_offer_id,
        offer=offer,
    )
    commerce_terms_hash = special_offer_commerce_terms_service.compute_special_offer_commerce_terms_hash(
        special_offer_id=normalized_special_offer_id,
        teacher_id=normalized_teacher_id,
        price_amount_cents=int(offer.price_amount_cents),
        price_currency=str(offer.price_currency),
        ordered_course_ids=[str(course.course_id) for course in offer.courses],
        terms_version=offer.terms_version,
        education_duration_months=offer.education_duration_months,
        included_membership_months=offer.included_membership_months,
        offer_class=offer.offer_class,
        course_group_id=offer.course_group_id,
        generation_ordinal=offer.generation_ordinal,
    )
    async with _connection_scope(db) as conn:
        readiness_before = await special_offers_repo.get_special_offer_readiness(
            conn,
            special_offer_id=normalized_special_offer_id,
        )
        active_mapping = None
        if (
            not bool(readiness_before and readiness_before.get("commerce_mapping_current"))
            and str(offer.stripe_product_id or "").strip()
            and str(offer.active_stripe_price_id or "").strip()
        ):
            active_mapping = await special_offers_repo.get_active_special_offer_stripe_price_mapping(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
    commerce_already_current = bool(readiness_before and readiness_before.get("commerce_mapping_current"))
    reconcile_legacy_mapping = not commerce_already_current and _legacy_commerce_mapping_proves_equivalence(
        active_mapping,
        offer=offer,
        commerce_terms_hash=commerce_terms_hash,
    )
    if commerce_already_current:
        product_id = str(readiness_before.get("stripe_product_id") or "").strip()
        price_id = str(readiness_before.get("active_stripe_price_id") or "").strip()
    elif reconcile_legacy_mapping:
        product_id = str(active_mapping.get("stripe_product_id") or "").strip()
        price_id = str(active_mapping.get("stripe_price_id") or "").strip()
    else:
        _log_prepare_stage(
            "stripe_sync_started",
            special_offer_id=normalized_special_offer_id,
        )
        product_id, price_id = await _resolve_prepare_stripe_mapping(
            offer,
            teacher_id=normalized_teacher_id,
            commerce_terms_hash=commerce_terms_hash,
            reuse_active_price=False,
        )

    try:
        async with _write_transaction(db) as conn:
            if reconcile_legacy_mapping:
                reconciled = await special_offers_repo.reconcile_legacy_special_offer_stripe_price_mapping(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    teacher_id=normalized_teacher_id,
                    stripe_product_id=product_id,
                    stripe_price_id=price_id,
                    price_amount_cents=int(offer.price_amount_cents),
                    price_currency=str(offer.price_currency),
                    state_hash=str(offer.state_hash),
                    commerce_terms_hash=commerce_terms_hash,
                )
                if reconciled is None:
                    raise LookupError("special_offer_commerce_reconcile_conflict")
            else:
                await special_offers_repo.insert_special_offer_stripe_price_mapping(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    stripe_product_id=product_id,
                    stripe_price_id=price_id,
                    price_amount_cents=int(offer.price_amount_cents),
                    price_currency=str(offer.price_currency),
                    state_hash=str(offer.state_hash),
                    commerce_terms_hash=commerce_terms_hash,
                )
            await special_offers_repo.mark_special_offer_prepared(
                conn,
                special_offer_id=normalized_special_offer_id,
                teacher_id=normalized_teacher_id,
                stripe_product_id=product_id,
                active_stripe_price_id=price_id,
                commerce_terms_hash=commerce_terms_hash,
            )
    except LookupError as exc:
        raise SpecialOfferDomainError("prepare_failed", status_code=409) from exc
    except PsycopgError as exc:
        raise _map_database_error(exc) from exc

    return await _build_execution_state(
        db,
        special_offer_id=normalized_special_offer_id,
        latest_result=latest_result,
    )


async def _prepare_regenerate_offer(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    confirm_overwrite: bool,
) -> tuple[str, str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    if not bool(confirm_overwrite):
        raise SpecialOfferDomainError(
            "special_offer_output_conflict",
            status_code=409,
            context={"text_id": SPECIAL_OFFER_OVERWRITE_CONFIRMATION},
        )

    offer = await get_offer(db, normalized_special_offer_id)
    await _ensure_owned_offer(
        db,
        special_offer_id=normalized_special_offer_id,
        teacher_id=normalized_teacher_id,
    )
    _ensure_offer_not_archived(offer)

    # Regenerate is overwrite-gated and requires an active binding before any
    # canonical source load or attempt creation can begin.
    active_output = await _get_active_output(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    if active_output is None:
        raise SpecialOfferDomainError(
            "special_offer_output_conflict",
            status_code=409,
            context={"text_id": SPECIAL_OFFER_NO_OUTPUT_TO_REGENERATE},
        )

    return normalized_special_offer_id, normalized_teacher_id, offer


async def activate_special_offer(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    actor_subject_id: UUID | str,
    reason_code: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_actor_subject_id = _normalize_uuid(
        actor_subject_id,
        code="special_offer_invalid_actor_subject_id",
    )
    normalized_reason_code = _normalize_lifecycle_reason_code(reason_code)
    normalized_request_id = _normalize_lifecycle_request_id(request_id)

    offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(offer, normalized_teacher_id)

    async with _write_transaction(db) as conn:
        current_row = await special_offers_repo.get_special_offer_for_update(
            conn,
            normalized_special_offer_id,
        )
        if current_row is None:
            raise SpecialOfferDomainError("offer_not_found", status_code=404)
        previous_lifecycle_status = str(current_row.get("lifecycle_status") or "").strip().lower()
        if str(current_row.get("teacher_id") or "").strip() != normalized_teacher_id:
            raise SpecialOfferDomainError("offer_not_owned", status_code=403)
        if previous_lifecycle_status == "archived":
            raise SpecialOfferDomainError("offer_not_active", status_code=409)
        if previous_lifecycle_status == "draft":
            raise SpecialOfferDomainError(
                "activation_requires_prepared",
                status_code=409,
            )
        if previous_lifecycle_status not in {"prepared", "active"}:
            raise SpecialOfferDomainError(
                "invalid_lifecycle_transition",
                status_code=409,
            )

        readiness = await special_offers_repo.get_special_offer_readiness(
            conn,
            special_offer_id=normalized_special_offer_id,
        )
        blocker = await _activation_blocked_reason(
            conn,
            offer=offer,
            readiness=readiness,
        )
        if blocker is not None:
            raise SpecialOfferDomainError(blocker, status_code=409)
        if previous_lifecycle_status == "prepared":
            try:
                await _archive_superseded_family_offers(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    teacher_id=normalized_teacher_id,
                    actor_subject_id=normalized_actor_subject_id,
                    request_id=normalized_request_id,
                )
                await special_offers_repo.update_special_offer_lifecycle_state(
                    conn,
                    normalized_special_offer_id,
                    expected_previous_lifecycle_status="prepared",
                    next_lifecycle_status="active",
                    sellable=True,
                )
                await special_offers_repo.insert_special_offer_lifecycle_event(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    previous_lifecycle_status="prepared",
                    next_lifecycle_status="active",
                    actor_subject_id=normalized_actor_subject_id,
                    reason_code=normalized_reason_code,
                    request_id=normalized_request_id,
                    metadata={"runtime": "teacher_special_offer_activation"},
                )
            except LookupError as exc:
                raise SpecialOfferDomainError(
                    "invalid_lifecycle_transition",
                    status_code=409,
                ) from exc
            except PsycopgError as exc:
                raise _map_database_error(exc) from exc

    return await _build_execution_state(
        db,
        special_offer_id=normalized_special_offer_id,
    )


async def _archive_superseded_family_offers(
    conn: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
    actor_subject_id: str,
    request_id: str | None,
) -> None:
    query = """
        select so.id::text as id
          from app.special_offers as so
         where so.teacher_id = %s::uuid
           and so.offer_class = 'teacher_authored'
           and so.lifecycle_status = 'active'
           and so.id <> %s::uuid
         order by so.id
           for update of so
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (teacher_id, special_offer_id))
        superseded = [str(row["id"]) for row in await cur.fetchall() or []]
    for superseded_id in superseded:
        await special_offers_repo.update_special_offer_lifecycle_state(
            conn,
            superseded_id,
            expected_previous_lifecycle_status="active",
            next_lifecycle_status="archived",
            sellable=False,
        )
        await special_offers_repo.insert_special_offer_lifecycle_event(
            conn,
            special_offer_id=superseded_id,
            previous_lifecycle_status="active",
            next_lifecycle_status="archived",
            actor_subject_id=actor_subject_id,
            reason_code="superseded_by_teacher_activation",
            request_id=request_id,
            metadata={
                "runtime": "teacher_special_offer_activation",
                "superseded_by": special_offer_id,
            },
        )


def _validate_prepare_subject(offer: Any) -> None:
    from .education_package_catalog_policy import package_sale_blocker
    reason = package_sale_blocker({key: getattr(offer, key, None) for key in
        ('terms_version', 'education_duration_months', 'included_membership_months')})
    if reason:
        raise SpecialOfferDomainError(reason, status_code=409)
    if len(getattr(offer, "courses", []) or []) < 1 or len(offer.courses) > 5:
        raise SpecialOfferDomainError("invalid_selected_courses", status_code=400)
    require_prepare_product_title(getattr(offer, "product_title", None))
    try:
        _validate_price_amount(int(offer.price_amount_cents))
    except SpecialOfferDomainError as exc:
        raise SpecialOfferDomainError("invalid_offer_price", status_code=400) from exc
    try:
        _validate_price_currency(str(offer.price_currency))
    except SpecialOfferDomainError as exc:
        raise SpecialOfferDomainError("invalid_currency", status_code=400) from exc


async def _ensure_current_prepare_image(
    db: Any,
    *,
    special_offer_id: str,
    offer: Any,
) -> Mapping[str, Any] | None:
    del offer
    stage = "composite_rebuild_started"
    active_output = await _get_active_output(
        db,
        special_offer_id=special_offer_id,
    )
    if special_offer_composite_rendered_facts_service.composite_output_is_current(
        active_output,
        current_rendered_facts_hash=(
            str(active_output.get("current_rendered_facts_hash") or "").strip() if active_output is not None else None
        ),
        required_spec=RUNTIME_REQUIRED_OUTPUT_SPEC,
    ) and _composite_media_integrity_is_current(active_output):
        return None

    try:
        async with _connection_scope(db) as conn:
            usable_image = await special_offer_usable_image_service.resolve_usable_special_offer_image(
                conn,
                special_offer_id=special_offer_id,
            )
        if not usable_image.usable:
            raise SpecialOfferDomainError(
                "special_offer_image_missing_or_invalid",
                status_code=409,
                context={"reason": usable_image.failure_reason},
            )
        return await _rebuild_special_offer_composite_from_selected_image(
            db,
            special_offer_id=special_offer_id,
            overwrite=active_output is not None,
        )
    except SpecialOfferDomainError as exc:
        failure_stage = _failure_stage(exc, default=stage)
        _log_prepare_exception(
            special_offer_id=special_offer_id,
            stage=failure_stage,
            error_code=exc.code,
            status_code=exc.status_code,
            exc=exc,
        )
        context: dict[str, Any] = {
            "stage": failure_stage,
            "upstream_error_code": exc.code,
        }
        if isinstance(exc.context, Mapping):
            for key in (
                "campaign_status",
                "campaign_blocked_reason",
                "provider_selected",
                "required_compositor_version",
            ):
                if key in exc.context:
                    context[key] = exc.context[key]
        raise SpecialOfferDomainError(
            "image_prepare_failed",
            status_code=exc.status_code,
            context=context,
        ) from exc


def _special_offer_product_idempotency_key(special_offer_id: str) -> str:
    return f"special_offer:{special_offer_id}:product"


def _special_offer_price_idempotency_key(
    *,
    special_offer_id: str,
    product_id: str,
    amount_cents: int,
    price_currency: str,
    commerce_terms_hash: str,
) -> str:
    return (
        f"special_offer:{special_offer_id}:price:" f"{product_id}:{amount_cents}:{price_currency}:{commerce_terms_hash}"
    )


def _require_stripe_for_special_offer_mapping() -> stripe_mode.StripeContext:
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise SpecialOfferDomainError(
            "stripe_product_sync_failed",
            status_code=502,
        ) from exc
    return context


async def _stripe_create_special_offer_product(
    offer: Any,
    *,
    teacher_id: str,
    idempotency_key: str,
) -> str:
    special_offer_id = str(offer.id)
    context = _require_stripe_for_special_offer_mapping()
    try:
        product = await run_in_threadpool(
            lambda: stripe_account_guard.call(
                context,
                stripe.Product.create,
                name="Aveli Special Offer",
                metadata={
                    "type": "special_offer",
                    "special_offer_id": special_offer_id,
                    "teacher_id": teacher_id,
                },
                idempotency_key=idempotency_key,
            )
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SpecialOfferDomainError(
            "stripe_product_sync_failed",
            status_code=502,
        ) from exc

    product_id = product.get("id")
    if not isinstance(product_id, str) or not product_id.strip():
        raise SpecialOfferDomainError(
            "stripe_product_sync_failed",
            status_code=502,
        )
    return product_id


async def _stripe_retrieve_special_offer_product(product_id: str) -> Mapping[str, Any]:
    context = _require_stripe_for_special_offer_mapping()
    try:
        product = await run_in_threadpool(lambda: stripe_account_guard.call(context, stripe.Product.retrieve, product_id))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SpecialOfferDomainError(
            "stripe_product_sync_failed",
            status_code=502,
        ) from exc
    if not isinstance(product, Mapping):
        raise SpecialOfferDomainError(
            "stripe_product_sync_failed",
            status_code=502,
        )
    return product


def _validate_special_offer_product(
    product: Mapping[str, Any],
    *,
    expected_product_id: str,
    special_offer_id: str,
    teacher_id: str,
) -> None:
    if str(product.get("id") or "").strip() != expected_product_id:
        raise SpecialOfferDomainError("stripe_product_sync_failed", status_code=502)
    if bool(product.get("deleted")) or product.get("active") is False:
        raise SpecialOfferDomainError("stripe_product_sync_failed", status_code=502)
    metadata = product.get("metadata")
    if not isinstance(metadata, Mapping):
        raise SpecialOfferDomainError("stripe_product_sync_failed", status_code=502)
    if (
        str(metadata.get("type") or "").strip() != "special_offer"
        or str(metadata.get("special_offer_id") or "").strip() != special_offer_id
        or str(metadata.get("teacher_id") or "").strip() != teacher_id
    ):
        raise SpecialOfferDomainError("stripe_product_sync_failed", status_code=502)


async def _stripe_create_special_offer_price(
    *,
    product_id: str,
    amount_cents: int,
    price_currency: str,
    special_offer_id: str,
    teacher_id: str,
    state_hash: str,
    commerce_terms_hash: str,
    idempotency_key: str,
) -> str:
    context = _require_stripe_for_special_offer_mapping()
    try:
        price = await run_in_threadpool(
            lambda: stripe_account_guard.call(
                context,
                stripe.Price.create,
                product=product_id,
                unit_amount=amount_cents,
                currency=price_currency,
                metadata={
                    "type": "special_offer",
                    "special_offer_id": special_offer_id,
                    "teacher_id": teacher_id,
                    "state_hash": state_hash,
                    "commerce_terms_hash": commerce_terms_hash,
                },
                idempotency_key=idempotency_key,
            )
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SpecialOfferDomainError(
            "stripe_price_sync_failed",
            status_code=502,
        ) from exc

    price_id = price.get("id")
    if not isinstance(price_id, str) or not price_id.strip():
        raise SpecialOfferDomainError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    return price_id


async def _stripe_retrieve_special_offer_price(price_id: str) -> Mapping[str, Any]:
    context = _require_stripe_for_special_offer_mapping()
    try:
        price = await run_in_threadpool(lambda: stripe_account_guard.call(context, stripe.Price.retrieve, price_id))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SpecialOfferDomainError(
            "stripe_price_sync_failed",
            status_code=502,
        ) from exc
    if not isinstance(price, Mapping):
        raise SpecialOfferDomainError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    return price


def _special_offer_price_matches(
    price: Mapping[str, Any],
    *,
    product_id: str,
    amount_cents: int,
    price_currency: str,
) -> bool:
    mapped_product_id = str(price.get("product") or "").strip()
    if mapped_product_id != product_id:
        raise SpecialOfferDomainError("stripe_price_sync_failed", status_code=502)
    return (
        bool(price.get("active", True))
        and price.get("unit_amount") == amount_cents
        and str(price.get("currency") or "").strip().lower() == price_currency
    )


async def _resolve_prepare_stripe_mapping(
    offer: Any,
    *,
    teacher_id: str,
    commerce_terms_hash: str,
    reuse_active_price: bool = True,
) -> tuple[str, str]:
    special_offer_id = str(offer.id)
    product_id = str(offer.stripe_product_id or "").strip() or None
    active_price_id = str(offer.active_stripe_price_id or "").strip() or None
    amount_cents = _validate_price_amount(int(offer.price_amount_cents))
    price_currency = _validate_price_currency(str(offer.price_currency))
    state_hash = str(offer.state_hash)

    _require_stripe_for_special_offer_mapping()

    if active_price_id and not product_id:
        raise SpecialOfferDomainError("stripe_product_sync_failed", status_code=502)

    if product_id:
        product = await _stripe_retrieve_special_offer_product(product_id)
        _validate_special_offer_product(
            product,
            expected_product_id=product_id,
            special_offer_id=special_offer_id,
            teacher_id=teacher_id,
        )
    else:
        product_id = await _stripe_create_special_offer_product(
            offer,
            teacher_id=teacher_id,
            idempotency_key=_special_offer_product_idempotency_key(special_offer_id),
        )

    if active_price_id and reuse_active_price:
        price = await _stripe_retrieve_special_offer_price(active_price_id)
        if _special_offer_price_matches(
            price,
            product_id=product_id,
            amount_cents=amount_cents,
            price_currency=price_currency,
        ):
            return product_id, active_price_id

    price_id = await _stripe_create_special_offer_price(
        product_id=product_id,
        amount_cents=amount_cents,
        price_currency=price_currency,
        special_offer_id=special_offer_id,
        teacher_id=teacher_id,
        state_hash=state_hash,
        commerce_terms_hash=commerce_terms_hash,
        idempotency_key=_special_offer_price_idempotency_key(
            special_offer_id=special_offer_id,
            product_id=product_id,
            amount_cents=amount_cents,
            price_currency=price_currency,
            commerce_terms_hash=commerce_terms_hash,
        ),
    )
    return product_id, price_id


def _legacy_commerce_mapping_proves_equivalence(
    mapping: Mapping[str, Any] | None,
    *,
    offer: Any,
    commerce_terms_hash: str,
) -> bool:

    if not mapping or mapping.get("commerce_terms_hash") is not None:
        return False
    return all(
        (
            str(mapping.get("special_offer_id") or "") == str(offer.id),
            str(mapping.get("stripe_product_id") or "").strip() == str(offer.stripe_product_id or "").strip(),
            str(mapping.get("stripe_price_id") or "").strip() == str(offer.active_stripe_price_id or "").strip(),
            int(mapping.get("price_amount_cents") or 0) == int(offer.price_amount_cents),
            str(mapping.get("price_currency") or "").strip().lower() == str(offer.price_currency or "").strip().lower(),
            str(mapping.get("state_hash") or "").strip() == str(offer.state_hash or "").strip(),
            len(str(commerce_terms_hash or "")) == 64,
        )
    )


async def get_special_offer_execution_state(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    return await _build_execution_state(
        db,
        special_offer_id=normalized_special_offer_id,
    )


async def _build_execution_state(
    db: Any,
    *,
    special_offer_id: str,
    latest_result: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    offer = await get_offer(db, special_offer_id)
    async with _connection_scope(db) as conn:
        active_output = await _fetch_active_output_row(
            conn,
            special_offer_id=special_offer_id,
        )
        latest_attempt = await _fetch_latest_attempt_for_state(
            conn,
            special_offer_id=special_offer_id,
            state_hash=str(offer.state_hash),
        )
        overwrite_applied = False
        if latest_result is not None:
            overwrite_applied = bool(latest_result.get("overwrite_applied"))
        elif latest_attempt is not None and str(latest_attempt.get("status")) == "succeeded":
            overwrite_applied = await _has_prior_succeeded_attempt(
                conn,
                special_offer_id=special_offer_id,
                attempt_id=str(latest_attempt["id"]),
            )
        readiness = await special_offers_repo.get_special_offer_readiness(
            conn,
            special_offer_id=special_offer_id,
        )

    active_output_id = active_output["id"] if active_output else None
    active_media_asset_id = active_output["media_asset_id"] if active_output else None
    active_output_hash = str(active_output["state_hash"]) if active_output else None
    active_output_metadata = output_metadata_from_mapping(active_output)
    image_current = active_output_hash == str(offer.state_hash) and output_matches_runtime_currentness(
        active_output,
        required_spec=RUNTIME_REQUIRED_OUTPUT_SPEC,
    )
    image_required = not image_current

    attempt_id = latest_result.get("attempt_id") if latest_result is not None else None
    if attempt_id is None and latest_attempt is not None:
        attempt_id = latest_attempt["id"]

    status = latest_result.get("status") if latest_result is not None else None
    if status is None and latest_attempt is not None:
        status = str(latest_attempt["status"])
    text_id = get_special_offer_status_text_id(
        status=status,
        overwrite_applied=overwrite_applied,
        has_active_output=bool(active_output),
    )

    source_count = (
        int(latest_result["source_count"])
        if latest_result is not None and "source_count" in latest_result
        else len(offer.courses)
    )

    state = {
        **education_offer_facts(offer.model_dump()),
        "special_offer_id": offer.id,
        "active_output_id": active_output_id,
        "active_media_asset_id": active_media_asset_id,
        "state_hash": str(offer.state_hash),
        "product_title": offer.product_title,
        "product_description": offer.product_description,
        "product_tagline": offer.product_tagline,
        "active_compositor_version": active_output_metadata["compositor_version"],
        "active_output_width": active_output_metadata["output_width"],
        "active_output_height": active_output_metadata["output_height"],
        "active_output_aspect_ratio": active_output_metadata["aspect_ratio"],
        "active_output_source_art_generation_id": (
            str(active_output.get("source_art_generation_id"))
            if active_output and active_output.get("source_art_generation_id") is not None
            else None
        ),
        "attempt_id": attempt_id,
        "status": status,
        "text_id": text_id,
        "source_count": source_count,
        "overwrite_applied": overwrite_applied,
        "image_current": image_current,
        "image_required": image_required,
    }
    state.update(
        build_readiness_projection(
            readiness,
            price_amount_cents=int(offer.price_amount_cents),
            price_currency=str(offer.price_currency),
            state_hash=str(offer.state_hash),
        )
    )
    return state


async def _create_offer_state(
    db: Any,
    *,
    teacher_id: UUID | str,
    course_ids: Sequence[UUID | str],
    price_amount_cents: int,
    price_currency: str = "sek",
    product_title: str | None = None,
    product_description: str | None = None,
    product_tagline: str | None = None,
    education_duration_months: int | None = None,
) -> Any:
    if education_duration_months is not None:
        try:
            education_duration_months=education_months(education_duration_months)
        except ValueError as exc:
            raise SpecialOfferDomainError('membership_terms_invalid',status_code=422) from exc
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_course_ids = _normalize_ordered_course_ids(course_ids)
    normalized_price_amount = _validate_price_amount(price_amount_cents)
    normalized_price_currency = _validate_price_currency(price_currency)
    if education_duration_months is not None and normalized_price_currency!='sek':
        raise SpecialOfferDomainError('membership_terms_invalid',status_code=422)
    normalized_product_title = normalize_product_surface_field(
        "product_title",
        product_title,
    )
    normalized_product_description = normalize_product_surface_field(
        "product_description",
        product_description,
    )
    normalized_product_tagline = normalize_product_surface_field(
        "product_tagline",
        product_tagline,
    )
    direct_description_moderation = (
        special_offer_usable_package_description_service.moderate_direct_product_description_candidate(
            normalized_product_description
        )
        if normalized_product_description is not None
        else None
    )
    if direct_description_moderation is not None and not (direct_description_moderation.approved):
        raise SpecialOfferDomainError(
            "special_offer_product_description_moderation_rejected",
            status_code=409,
        )

    async with _write_transaction(db) as conn:
        await _validate_selected_courses(
            conn,
            teacher_id=normalized_teacher_id,
            course_ids=normalized_course_ids,
        )
        try:
            created_row = await special_offers_repo.create_special_offer(
                conn,
                teacher_id=normalized_teacher_id,
                price_amount_cents=normalized_price_amount,
                price_currency=normalized_price_currency,
                product_title=normalized_product_title,
                product_description=normalized_product_description,
                product_tagline=normalized_product_tagline,
                **({'education_duration_months':education_duration_months} if education_duration_months is not None else {}),
            )
            special_offer_id = str(created_row["id"])
            # IMPORTANT:
            # Course replacement relies on the DEFERRABLE course-set trigger.
            # The transaction may observe an intermediate empty set, but the
            # final commit must satisfy the 1..5 contiguous-position contract.
            await special_offers_repo.replace_special_offer_courses(
                conn,
                special_offer_id=special_offer_id,
                ordered_course_ids=normalized_course_ids,
            )
            if direct_description_moderation is not None:
                await (
                    special_offer_usable_package_description_service
                ).append_direct_product_description_moderation_evidence(
                    conn,
                    special_offer_id=special_offer_id,
                    actor_subject_id=normalized_teacher_id,
                    decision=direct_description_moderation,
                    metadata={"candidate_persisted": True, "create": True},
                )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    return await get_offer(db, special_offer_id)


async def _load_canonical_source_bytes(
    db: Any,
    *,
    special_offer_id: str,
) -> list[bytes]:
    _log_prepare_stage(
        "source_resolution_started",
        special_offer_id=special_offer_id,
    )
    resolved_sources = await resolve_special_offer_sources(db, special_offer_id)
    _log_prepare_stage(
        "source_resolution_completed",
        special_offer_id=special_offer_id,
        source_count=len(resolved_sources),
    )
    media_rows = await _get_source_media_rows(
        db,
        media_asset_ids=[str(source.media_asset_id) for source in resolved_sources],
    )
    media_rows_by_id = {str(row["id"]): dict(row) for row in media_rows}

    source_bytes: list[bytes] = []
    for source in resolved_sources:
        media_row = media_rows_by_id.get(str(source.media_asset_id))
        if media_row is None:
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        playback_object_path = str(media_row.get("playback_object_path") or "").strip()
        if not playback_object_path:
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        source_bytes.append(
            await _download_source_bytes(playback_object_path=playback_object_path)
        )

    if len(source_bytes) != len(resolved_sources):
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    return source_bytes


async def _get_source_media_rows(
    db: Any,
    *,
    media_asset_ids: Sequence[str],
) -> list[dict[str, Any]]:
    query = """
        select
            ma.id,
            ma.playback_object_path,
            ma.playback_format,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state
        from app.media_assets as ma
        where ma.id = any(%s::uuid[])
    """
    async with _connection_scope(db) as conn:
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (list(media_asset_ids),))
                rows = await cur.fetchall()
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    normalized_rows = [dict(row) for row in (rows or [])]
    if len(normalized_rows) != len(media_asset_ids):
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    for row in normalized_rows:
        if str(row.get("media_type") or "").strip() != "image":
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        if str(row.get("purpose") or "").strip() != "course_cover":
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        if str(row.get("state") or "").strip() != "ready":
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
    return normalized_rows


async def _download_source_bytes(
    *,
    playback_object_path: str,
) -> bytes:
    storage = get_storage_service(settings.media_public_bucket)
    try:
        signed = await storage.get_presigned_url(
            playback_object_path,
            ttl=max(60, int(settings.media_playback_url_ttl_seconds)),
            download=False,
        )
    except StorageObjectNotFoundError as exc:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        ) from exc
    except StorageServiceError as exc:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        ) from exc

    async with httpx.AsyncClient(
        timeout=storage_http_timeout(),
        limits=storage_http_limits(),
    ) as client:
        try:
            response = await client.get(signed.url)
        except httpx.HTTPError as exc:
            raise SpecialOfferDomainError(
                "special_offer_domain_unavailable",
                status_code=503,
            ) from exc

    if response.status_code == 404:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    if response.status_code >= 400:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if not response.content:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    return response.content


async def _ensure_owned_offer(
    db: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
) -> None:
    async with _connection_scope(db) as conn:
        await _require_owned_special_offer(
            conn,
            special_offer_id=special_offer_id,
            teacher_id=teacher_id,
        )


def _ensure_offer_owner(offer: Any, teacher_id: str) -> None:
    # Exclude platform offers before resolving the teacher's permissions.
    if str(getattr(offer, "offer_class", "") or "") != "teacher_authored":
        raise SpecialOfferDomainError("special_offer_not_found", status_code=404)
    if str(getattr(offer, "teacher_id", "") or "").strip() != teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)


def _offer_lifecycle_status(offer: Any) -> str:
    return str(getattr(offer, "lifecycle_status", "") or "").strip().lower()


def _ensure_offer_not_archived(offer: Any) -> None:
    if _offer_lifecycle_status(offer) == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)


async def _activation_blocked_reason(
    conn: Any,
    *,
    offer: Any,
    readiness: Mapping[str, Any] | None,
) -> str | None:
    lifecycle_status = _offer_lifecycle_status(offer)
    if lifecycle_status == "archived":
        return "offer_not_active"
    if lifecycle_status == "draft":
        return "activation_requires_prepared"
    if lifecycle_status not in {"prepared", "active"}:
        return "invalid_lifecycle_transition"
    if readiness is None:
        return "activation_readiness_unavailable"
    from .education_package_catalog_policy import package_sale_blocker
    if reason := package_sale_blocker(readiness):
        return reason

    try:
        await _validate_selected_courses(
            conn,
            teacher_id=str(getattr(offer, "teacher_id", "") or "").strip(),
            course_ids=[str(course.course_id) for course in offer.courses],
        )
    except SpecialOfferDomainError as exc:
        if exc.code in {
            "special_offer_course_not_found",
            "special_offer_course_teacher_mismatch",
            "special_offer_invalid_course_count",
        }:
            return "activation_course_refs_invalid"
        raise

    if readiness.get("terms_version") == "education_package_v3":
        current_text = await special_offer_usable_package_description_service.resolve_usable_special_offer_package_description(
            conn, special_offer_id=str(offer.id))
        if not current_text.usable:
            return "package_description_not_current"

    projection = build_readiness_projection(
        readiness,
        price_amount_cents=int(getattr(offer, "price_amount_cents")),
        price_currency=str(getattr(offer, "price_currency", "sek")),
        state_hash=str(getattr(offer, "state_hash")),
    )
    if not bool(projection.get("prepared")):
        return "activation_requires_prepared"
    if not bool(projection.get("product_title_ready")):
        return "product_title_required"

    if not bool(projection.get("usable_package_description")):
        return "package_description_not_current"

    if not bool(projection.get("image_current")):
        return str(projection.get("image_blocked_reason") or "image_required")
    if not bool(projection.get("usable_selected_key_art")):
        return "campaign_reference_not_ready"
    if not _nonblank(readiness.get("stripe_product_id")) or not _nonblank(
        readiness.get("active_stripe_price_id")
    ):
        return "stripe_mapping_required"
    if not bool(readiness.get("sellable")):
        return "not_sellable"
    return None


def _nonblank(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _composite_media_integrity_is_current(
    active_output: Mapping[str, Any] | None,
) -> bool:
    if active_output is None:
        return False
    content_hash = str(active_output.get("media_content_hash") or "").strip()
    try:
        file_size = int(active_output.get("media_file_size") or 0)
    except (TypeError, ValueError):
        return False
    return (
        str(active_output.get("media_state") or "").strip().lower() == "ready"
        and _nonblank(active_output.get("media_playback_object_path")) is not None
        and file_size > 0
        and len(content_hash) == 64
        and content_hash == content_hash.lower()
        and all(character in "0123456789abcdef" for character in content_hash)
        and str(active_output.get("media_content_hash_algorithm") or "")
        .strip()
        .lower()
        == "sha256"
        and active_output.get("media_content_identity_computed_at") is not None
    )


async def _get_active_output(
    db: Any,
    *,
    special_offer_id: str,
) -> dict[str, Any] | None:
    async with _connection_scope(db) as conn:
        return await _fetch_active_output_row(
            conn,
            special_offer_id=special_offer_id,
        )


async def _fetch_active_output_row(
    conn: Any,
    *,
    special_offer_id: str,
) -> dict[str, Any] | None:
    query = """
        select
            o.id,
            o.media_asset_id,
            o.state_hash,
            o.compositor_version,
            o.output_width,
            o.output_height,
            o.source_art_generation_id,
            o.rendered_facts_hash,
            o.rendered_facts_hash_version,
            app.compute_special_offer_composite_rendered_facts_hash(
              o.special_offer_id,
              o.compositor_version,
              o.output_width,
              o.output_height
            ) as current_rendered_facts_hash,
            cb.generation_id as active_source_art_generation_id,
            ma.state::text as media_state,
            ma.playback_object_path as media_playback_object_path,
            ma.file_size as media_file_size,
            ma.content_hash as media_content_hash,
            ma.content_hash_algorithm as media_content_hash_algorithm,
            ma.content_identity_computed_at as media_content_identity_computed_at,
            count(s.id)::int as persisted_source_count
        from app.special_offer_composite_image_outputs as o
        left join app.media_assets as ma
          on ma.id = o.media_asset_id
        left join app.special_offer_composite_image_sources as s
          on s.output_id = o.id
        left join app.special_offer_key_art_current_binding as cb
          on cb.special_offer_id = o.special_offer_id
        where o.special_offer_id = %s::uuid
        group by
            o.id,
            o.media_asset_id,
            o.state_hash,
            o.compositor_version,
            o.output_width,
            o.output_height,
            o.source_art_generation_id,
            o.rendered_facts_hash,
            o.rendered_facts_hash_version,
            cb.generation_id,
            ma.state,
            ma.playback_object_path,
            ma.file_size,
            ma.content_hash,
            ma.content_hash_algorithm,
            ma.content_identity_computed_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def _fetch_latest_attempt_for_state(
    conn: Any,
    *,
    special_offer_id: str,
    state_hash: str,
) -> dict[str, Any] | None:
    query = """
        select
            a.id,
            a.status,
            a.created_at
        from app.special_offer_composite_image_attempts as a
        where a.special_offer_id = %s::uuid
          and a.state_hash = %s
        order by a.created_at desc, a.id desc
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id, state_hash))
        row = await cur.fetchone()
    return dict(row) if row else None


async def _has_prior_succeeded_attempt(
    conn: Any,
    *,
    special_offer_id: str,
    attempt_id: str,
) -> bool:
    query = """
        select exists (
            select 1
            from app.special_offer_composite_image_attempts as a
            where a.special_offer_id = %s::uuid
              and a.status = 'succeeded'
              and a.id <> %s::uuid
        ) as has_prior_success
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id, attempt_id))
        row = await cur.fetchone()
    return bool(row and row.get("has_prior_success"))


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    )


@asynccontextmanager
async def _write_transaction(db: Any) -> AsyncIterator[Any]:
    async with _connection_scope(db) as conn:
        try:
            yield conn
        except Exception:
            await conn.rollback()
            raise
        else:
            await conn.commit()


async def _canonical_course_ids(db: Any, course_ids: Sequence[str]) -> list[str]:
    """The selection in canonical package order — a read, never a write.

    The repository applies the same rule when it writes; this read exists so
    that `update_special_offer_execution` compares the teacher's selection
    with the stored order on equal terms before deciding whether the courses
    changed at all.
    """
    normalized = [str(course_id) for course_id in course_ids]
    if not normalized:
        return []
    async with _connection_scope(db) as conn:
        family_positions = await special_offers_repo.list_course_family_positions(
            conn,
            normalized,
        )
    return special_offer_course_order.canonical_course_order(
        normalized,
        family_positions,
    )


async def _require_owned_special_offer(
    conn: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
) -> dict[str, Any]:
    query = """
        select so.teacher_id, so.offer_class, so.state_hash, so.lifecycle_status,
               so.terms_version, so.education_duration_months, so.included_membership_months
        from app.special_offers as so
        where so.id = %s::uuid
        for update
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id,))
        row = await cur.fetchone()
    if row is None:
        raise SpecialOfferDomainError(
            "special_offer_not_found",
            status_code=404,
        )
    if str(row.get("offer_class") or "").strip() != "teacher_authored":
        raise SpecialOfferDomainError(
            "special_offer_not_found",
            status_code=404,
        )
    if str(row.get("teacher_id") or "").strip() != teacher_id:
        raise SpecialOfferDomainError(
            "special_offer_output_conflict",
            status_code=409,
        )
    return dict(row)


async def _validate_selected_courses(
    conn: Any,
    *,
    teacher_id: str,
    course_ids: Sequence[str],
) -> None:
    query = """
        select
            c.id,
            c.teacher_id,
            c.required_enrollment_source::text as required_enrollment_source,
            c.course_group_id
        from app.courses as c
        where c.id = any(%s::uuid[])
        order by c.id asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(course_ids),))
        rows = await cur.fetchall()
    if len(rows or []) != len(course_ids):
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    for row in rows or []:
        if str(row.get("teacher_id") or "").strip() != teacher_id:
            raise SpecialOfferDomainError(
                "special_offer_output_conflict",
                status_code=409,
            )
        if str(row.get("required_enrollment_source") or "").strip() != "purchase":
            raise SpecialOfferDomainError(
                "special_offer_package_requires_premium_courses",
                status_code=409,
                context={"course_id": str(row.get("id"))},
            )
        if row.get("course_group_id") is None:
            raise SpecialOfferDomainError(
                "special_offer_package_course_without_family",
                status_code=409,
                context={"course_id": str(row.get("id"))},
            )


async def _package_course_group_ids(
    conn: Any,
    *,
    special_offer_id: str,
) -> list[str]:
    """Derive package families from special_offer_courses because the teacher's row has no family field."""
    query = """
        select distinct c.course_group_id::text as course_group_id
          from app.special_offer_courses as soc
          join app.courses as c on c.id = soc.course_id
         where soc.special_offer_id = %s::uuid
           and c.course_group_id is not null
         order by 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id,))
        rows = await cur.fetchall()
    return [str(row["course_group_id"]) for row in rows or []]


def _normalize_ordered_course_ids(course_ids: Sequence[UUID | str]) -> list[str]:
    if isinstance(course_ids, (str, bytes)):
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_count",
            status_code=400,
        )
    normalized_course_ids = [
        _normalize_uuid(course_id, code="special_offer_invalid_id")
        for course_id in course_ids
    ]
    if len(normalized_course_ids) < 1 or len(normalized_course_ids) > 5:
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_count",
            status_code=400,
        )
    if len(normalized_course_ids) != len(set(normalized_course_ids)):
        raise SpecialOfferDomainError(
            "special_offer_output_conflict",
            status_code=409,
        )
    return normalized_course_ids


def _validate_price_amount(price_amount_cents: Any) -> int:
    if isinstance(price_amount_cents, bool) or not isinstance(price_amount_cents, int):
        raise SpecialOfferDomainError(
            "special_offer_invalid_price_amount",
            status_code=400,
        )
    if price_amount_cents <= 0:
        raise SpecialOfferDomainError(
            "special_offer_invalid_price_amount",
            status_code=400,
        )
    return price_amount_cents


def _validate_price_currency(price_currency: Any) -> str:
    normalized = str(price_currency or "").strip().lower()
    if len(normalized) != 3 or not normalized.isalpha():
        raise SpecialOfferDomainError(
            "invalid_currency",
            status_code=400,
        )
    return normalized


def _normalize_uuid(value: UUID | str, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _normalize_lifecycle_reason_code(reason_code: Any) -> str | None:
    if reason_code is None:
        return None
    normalized = str(reason_code or "").strip().lower()
    if not normalized:
        return None
    if len(normalized) > 64 or not _LIFECYCLE_REASON_CODE_RE.match(normalized):
        raise SpecialOfferDomainError(
            "invalid_lifecycle_reason_code",
            status_code=400,
        )
    return normalized


def _normalize_lifecycle_request_id(request_id: Any) -> str | None:
    if request_id is None:
        return None
    normalized = str(request_id or "").strip()
    if not normalized:
        return None
    if len(normalized) > 128:
        raise SpecialOfferDomainError(
            "invalid_lifecycle_request_id",
            status_code=400,
        )
    return normalized


async def _create_special_offer_composite(
    db: Any,
    *,
    special_offer_id: UUID | str,
    source_bytes: list[bytes],
    price_amount_cents: int,
    overwrite: bool,
) -> dict[str, Any]:
    try:
        module = importlib.import_module("app.services.special_offer_composite_service")
    except ImportError as exc:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        ) from exc

    create_special_offer_composite = getattr(
        module, "create_special_offer_composite", None
    )
    if create_special_offer_composite is None:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )

    return await create_special_offer_composite(
        db,
        special_offer_id=special_offer_id,
        source_bytes=source_bytes,
        price_amount_cents=price_amount_cents,
        overwrite=overwrite,
    )


async def _rebuild_special_offer_composite_from_selected_image(
    db: Any,
    *,
    special_offer_id: str,
    overwrite: bool,
) -> Mapping[str, Any]:
    try:
        module = importlib.import_module(
            "app.services.special_offer_hybrid_composite_service"
        )
        create_composite = getattr(
            module,
            "create_special_offer_hybrid_composite",
        )
    except (ImportError, AttributeError) as exc:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
            context={"stage": "composite_rebuild_started"},
        ) from exc
    return await create_composite(
        db,
        special_offer_id=special_offer_id,
        overwrite=overwrite,
    )


async def _try_create_explicit_hybrid_offer_image(
    db: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
    overwrite: bool,
) -> Mapping[str, Any]:
    provider_setting = _normalized_campaign_provider_setting()
    _log_generation_stage(
        "campaign_generation_selected",
        special_offer_id=special_offer_id,
        provider_selected=provider_setting or None,
        overwrite=bool(overwrite),
    )

    provider_blocked_reason = _campaign_provider_blocked_reason()
    if provider_blocked_reason is not None:
        _log_generation_stage(
            "campaign_generation_failed",
            special_offer_id=special_offer_id,
            reason=provider_blocked_reason,
            provider_selected=provider_setting or None,
        )
        raise _campaign_domain_error(
            provider_blocked_reason,
            provider_selected=provider_setting,
        )

    try:
        module = importlib.import_module(
            "app.services.special_offer_key_art_generation_service"
        )
    except ImportError as exc:
        _log_generation_stage(
            "campaign_generation_failed",
            special_offer_id=special_offer_id,
            reason="campaign_provider_failed",
            provider_selected=provider_setting,
            exception_type=type(exc).__name__,
        )
        raise _campaign_domain_error(
            "campaign_provider_failed",
            provider_selected=provider_setting,
        ) from exc

    generate_key_art = getattr(module, "generate_special_offer_key_art_source", None)
    if generate_key_art is None:
        _log_generation_stage(
            "campaign_generation_failed",
            special_offer_id=special_offer_id,
            reason="campaign_provider_failed",
            provider_selected=provider_setting,
        )
        raise _campaign_domain_error(
            "campaign_provider_failed",
            provider_selected=provider_setting,
        )

    try:
        status = await generate_key_art(
            db,
            special_offer_id=special_offer_id,
            teacher_id=teacher_id,
            compose_final_output=True,
            overwrite_final_output=bool(overwrite),
        )
    except SpecialOfferDomainError as exc:
        reason = _campaign_error_code_from_domain_error(exc.code)
        _log_generation_stage(
            "campaign_generation_failed",
            special_offer_id=special_offer_id,
            reason=reason,
            provider_selected=provider_setting,
            status_code=exc.status_code,
        )
        raise _campaign_domain_error(
            reason,
            provider_selected=provider_setting,
            upstream_error_code=exc.code,
        ) from exc

    hybrid_output = status.get("hybrid_output") if isinstance(status, Mapping) else None
    if (
        isinstance(hybrid_output, Mapping)
        and status.get("hybrid_output_status") == "succeeded"
    ):
        try:
            _require_campaign_success_output(status, hybrid_output)
        except SpecialOfferDomainError as exc:
            _log_generation_stage(
                "campaign_generation_failed",
                special_offer_id=special_offer_id,
                reason=exc.code,
                provider_selected=provider_setting,
                provider_name=status.get("provider_name"),
                current_generation_id=status.get("current_generation_id"),
                moderation_status=status.get("moderation_status"),
                final_compositor_version=hybrid_output.get("compositor_version"),
                source_art_generation_id=hybrid_output.get("source_art_generation_id"),
            )
            raise
        _log_generation_stage(
            "campaign_generation_succeeded",
            special_offer_id=special_offer_id,
            provider_selected=provider_setting,
            provider_name=status.get("provider_name"),
            current_generation_id=status.get("current_generation_id"),
            moderation_status=status.get("moderation_status"),
            compositor_version=hybrid_output.get("compositor_version"),
            source_art_generation_id=hybrid_output.get("source_art_generation_id"),
            output_width=hybrid_output.get("output_width"),
            output_height=hybrid_output.get("output_height"),
        )
        return hybrid_output

    reason = _campaign_failure_reason(status)
    _log_generation_stage(
        "campaign_generation_failed",
        special_offer_id=special_offer_id,
        reason=reason,
        provider_selected=provider_setting,
        provider_name=status.get("provider_name")
        if isinstance(status, Mapping)
        else None,
        current_generation_id=(
            status.get("current_generation_id") if isinstance(status, Mapping) else None
        ),
        moderation_status=(
            status.get("moderation_status") if isinstance(status, Mapping) else None
        ),
        hybrid_output_status=(
            status.get("hybrid_output_status") if isinstance(status, Mapping) else None
        ),
        final_compositor_version=(
            hybrid_output.get("compositor_version")
            if isinstance(hybrid_output, Mapping)
            else None
        ),
    )
    raise _campaign_domain_error(reason, provider_selected=provider_setting)


def _explicit_hybrid_generation_enabled() -> bool:
    return _campaign_provider_blocked_reason() is None


def _normalized_campaign_provider_setting() -> str:
    return str(settings.special_offer_key_art_provider or "").strip().lower()


def _campaign_provider_blocked_reason() -> str | None:
    provider = _normalized_campaign_provider_setting()
    if provider not in _REAL_CAMPAIGN_PROVIDER_SETTINGS:
        if provider not in {"", "fake", "fake_aveli_key_art_provider"}:
            return "campaign_provider_invalid_config"
        return "campaign_provider_not_enabled"
    if not str(settings.openai_api_key or "").strip():
        return "campaign_provider_not_enabled"
    model = str(settings.special_offer_key_art_openai_model or "").strip()
    if model != _REQUIRED_CAMPAIGN_OPENAI_MODEL:
        return "campaign_model_unavailable"
    return None


def _require_campaign_success_output(
    status: Mapping[str, Any],
    hybrid_output: Mapping[str, Any],
) -> None:
    if not output_matches_campaign_success(
        hybrid_output,
        required_spec=CAMPAIGN_REQUIRED_OUTPUT_SPEC,
    ):
        raise _campaign_domain_error("campaign_output_not_current")

    source_art_generation_id = str(
        hybrid_output.get("source_art_generation_id") or ""
    ).strip()
    if not source_art_generation_id:
        raise _campaign_domain_error("campaign_output_not_current")
    if str(status.get("generation_status") or "").strip() != "generated":
        raise _campaign_domain_error("campaign_output_not_current")
    if str(status.get("moderation_status") or "").strip() != "approved":
        raise _campaign_domain_error(
            _campaign_failure_reason(status) or "campaign_output_not_current"
        )
    if not bool(status.get("source_art_current")):
        raise _campaign_domain_error("campaign_output_not_current")
    active_generation_id = str(
        status.get("active_source_art_generation_id") or ""
    ).strip()
    if active_generation_id != source_art_generation_id:
        raise _campaign_domain_error("campaign_output_not_current")


def _campaign_failure_reason(status: Any) -> str:
    if not isinstance(status, Mapping):
        return "campaign_provider_failed"

    hybrid_output_status = str(status.get("hybrid_output_status") or "").strip()
    if hybrid_output_status == "failed":
        hybrid_reason = _campaign_error_code_from_domain_error(
            status.get("hybrid_output_blocked_reason")
        )
        if hybrid_reason in {
            "campaign_reference_missing",
            "campaign_reference_hash_missing",
            "campaign_reference_not_ready",
            "campaign_moderation_rejected",
            "campaign_storage_failed",
            "campaign_binding_failed",
        }:
            return hybrid_reason
        return "campaign_composition_failed"

    raw_reason = (
        status.get("campaign_blocked_reason")
        or status.get("blocked_reason")
        or status.get("moderation_reason_code")
    )
    if raw_reason:
        explicit_reason = _campaign_error_code_from_domain_error(raw_reason)
        if explicit_reason.startswith("campaign_"):
            return explicit_reason

    moderation_status = str(status.get("moderation_status") or "").strip()
    generation_status = str(status.get("generation_status") or "").strip()
    if moderation_status in {"rejected", "blocked"}:
        return "campaign_moderation_rejected"
    if generation_status == "failed":
        return "campaign_provider_failed"
    if hybrid_output_status == "not_created":
        return "campaign_composition_failed"
    return "campaign_output_not_current"


def _campaign_error_code_from_domain_error(error_code: Any) -> str:
    normalized = str(error_code or "").strip()
    if normalized.startswith("campaign_"):
        return normalized
    if normalized == "provider_unavailable":
        return "campaign_provider_failed"
    if normalized in {
        "key_art_generation_failed",
        "special_offer_domain_unavailable",
    }:
        return "campaign_provider_failed"
    if normalized in {
        "special_offer_source_invalid_media",
        "campaign_reference_missing",
    }:
        return "campaign_reference_missing"
    if normalized == "special_offer_source_not_ready":
        return "campaign_reference_not_ready"
    if normalized in {"key_art_moderation_rejected", "key_art_prompt_blocked"}:
        return "campaign_moderation_rejected"
    if normalized == "key_art_binding_failed":
        return "campaign_binding_failed"
    if normalized in {"legacy_square_v1", "landscape_luxury_v1"}:
        return "campaign_output_not_current"
    return normalized or "campaign_provider_failed"


def _campaign_domain_error(
    reason: str,
    *,
    provider_selected: str | None = None,
    upstream_error_code: str | None = None,
) -> SpecialOfferDomainError:
    status_code = _CAMPAIGN_FAILURE_STATUS_CODES.get(reason, 409)
    context: dict[str, Any] = {
        "campaign_status": "failed",
        "campaign_blocked_reason": reason,
        "required_compositor_version": (
            CAMPAIGN_REQUIRED_OUTPUT_SPEC.compositor_version
        ),
    }
    if provider_selected:
        context["provider_selected"] = provider_selected
    if upstream_error_code and upstream_error_code != reason:
        context["upstream_error_code"] = upstream_error_code
    return SpecialOfferDomainError(reason, status_code=status_code, context=context)


def _log_generation_stage(
    stage: str,
    *,
    special_offer_id: str,
    **context: Any,
) -> None:
    special_offer_observability.log_stage(
        logger,
        "special_offer_explicit_image_generation",
        stage,
        special_offer_id=special_offer_id,
        **context,
    )


def _with_special_offer_text_id(
    exc: SpecialOfferDomainError,
    *,
    text_id: str | None,
) -> SpecialOfferDomainError:
    resolved_text_id = str(exc.context.get("text_id") or "").strip() or text_id
    if not resolved_text_id:
        return exc
    context = dict(exc.context)
    context["text_id"] = resolved_text_id
    return SpecialOfferDomainError(
        exc.code,
        status_code=exc.status_code,
        context=context,
    )


def _log_prepare_stage(
    stage: str,
    *,
    special_offer_id: UUID | str,
    **context: Any,
) -> None:
    special_offer_observability.log_stage(
        logger,
        "special_offer_prepare_stage",
        stage,
        special_offer_id=special_offer_id,
        **context,
    )


def _log_prepare_exception(
    *,
    special_offer_id: UUID | str,
    stage: str,
    error_code: str,
    status_code: int,
    exc: BaseException,
) -> None:
    special_offer_observability.log_exception(
        logger,
        "special_offer_prepare_failed",
        special_offer_id=special_offer_id,
        stage=stage,
        error_code=error_code,
        status_code=status_code,
        exc=exc,
    )


def _failure_stage(exc: BaseException, *, default: str) -> str:
    return special_offer_observability.failure_stage(exc, default=default)


def _map_database_error(exc: PsycopgError) -> SpecialOfferDomainError:
    if isinstance(exc, (psycopg_errors.UndefinedTable, psycopg_errors.UndefinedColumn)):
        return SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if isinstance(exc, psycopg_errors.UniqueViolation):
        return SpecialOfferDomainError(
            "special_offer_output_conflict",
            status_code=409,
        )
    if isinstance(
        exc,
        (
            psycopg_errors.CheckViolation,
            psycopg_errors.ForeignKeyViolation,
            psycopg_errors.NotNullViolation,
            psycopg_errors.RaiseException,
        ),
    ):
        return SpecialOfferDomainError(
            "special_offer_output_conflict",
            status_code=409,
        )
    return SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    )


__all__ = [
    "activate_special_offer",
    "create_special_offer_execution",
    "generate_special_offer_image",
    "get_special_offer_execution_state",
    "prepare_special_offer",
    "regenerate_special_offer_image",
    "update_special_offer_execution",
]
