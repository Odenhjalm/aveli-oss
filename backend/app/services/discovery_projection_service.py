from __future__ import annotations

from . import special_offer_readiness_projection_service

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Literal, overload
from uuid import UUID

from .. import schemas
from ..db import pool
from ..repositories import memberships as memberships_repo
from ..repositories import special_offers as special_offers_repo
from . import (
    courses_service,
    lesson_preview_description_service,
    membership_access,
    special_offer_checkout_availability,
    special_offer_closed_state,
    special_offer_package_description_service,
    special_offer_price_comparison_service,
    special_offer_public_openability_service,
    special_offer_video_service,
    teacher_identity_service,
)


DISCOVERY_ALGORITHM_VERSION = "typed_discovery_v1"
COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION = (
    "course_catalog_featured_packages_v1"
)
COURSE_CATALOG_FEATURED_PACKAGE_LIMIT = 3
PACKAGE_PREVIEW_ALGORITHM_VERSION = "special_offer_package_preview_v1"
PACKAGE_VIEW_PROJECTION_VERSION = "special_offer_package_view_v3"
DISCOVERY_DENSITY_POLICY_VERSION = "bounded_special_offer_density_v1"

_COURSE_LIST_FIELDS = (
    "id",
    "slug",
    "title",
    "teacher",
    "family",
    "course_group_id",
    "group_position",
    "cover_media_id",
    "cover",
    "price_amount_cents",
    "drip_enabled",
    "drip_interval_days",
    "required_enrollment_source",
    "enrollable",
    "purchasable",
    "description",
)
_COURSE_CTA_TEXT_ID = "discovery.course.cta.view"
_PACKAGE_CTA_TEXT_ID = "discovery.special_offer.cta.view_package"
_PACKAGE_START_JOURNEY_TEXT_ID = "acquisition.start_journey"
_PACKAGE_BECOME_MEMBER_TEXT_ID = "acquisition.become_member"
_PACKAGE_BUY_TEXT_ID = "special_offer.buy_package"
_UNAVAILABLE_CTA_TEXT_ID = "discovery.special_offer.cta.unavailable"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _DiscoverySurfaceConfig:
    course_limit: int | None
    course_kwargs: Mapping[str, Any]
    include_special_offers: bool = True


class DiscoveryProjectionError(RuntimeError):
    def __init__(self, error_code: str, *, status_code: int = 404) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.status_code = status_code


_SURFACE_CONFIGS: dict[schemas.DiscoveryFeedSurface, _DiscoverySurfaceConfig] = {
    "landing_intro": _DiscoverySurfaceConfig(
        course_limit=6,
        course_kwargs={
            "required_enrollment_source": "intro",
            "order_mode": "catalog",
        },
    ),
    "landing_popular": _DiscoverySurfaceConfig(
        course_limit=12,
        course_kwargs={"order_mode": "catalog"},
    ),
    "home": _DiscoverySurfaceConfig(
        course_limit=12,
        course_kwargs={"order_mode": "catalog"},
    ),
    "course_catalog": _DiscoverySurfaceConfig(
        course_limit=24,
        course_kwargs={"order_mode": "catalog"},
    ),
    "aveli_journey": _DiscoverySurfaceConfig(
        course_limit=None,
        course_kwargs={"order_mode": "catalog"},
        include_special_offers=False,
    ),
}


async def read_typed_discovery_feed(
    *,
    surface: str,
    limit: int | None = None,
    teacher_id: str | UUID | None = None,
) -> schemas.DiscoveryFeedResponse:
    normalized_surface = _normalize_feed_surface(surface)
    teacher_scope_id = _normalize_teacher_scope_id(teacher_id)
    config = _SURFACE_CONFIGS[normalized_surface]
    capped_limit = _capped_limit(limit, default=config.course_limit)

    course_rows = [
        dict(row)
        for row in await courses_service.list_public_courses(
            limit=capped_limit,
            teacher_id=teacher_scope_id,
            **dict(config.course_kwargs),
        )
    ]
    offer_items: list[schemas.SpecialOfferDiscoveryItem] = []
    if config.include_special_offers:
        if capped_limit is None:
            raise RuntimeError(
                "special-offer discovery surfaces require a bounded limit"
            )
        offer_items = await _read_discovery_special_offer_items(
            limit=capped_limit,
            teacher_id=teacher_scope_id,
        )
    eligible_offer_items = [
        item for item in offer_items if item.readiness.ready_for_discovery
    ]
    candidate_set_hash = _candidate_set_hash(
        normalized_surface,
        course_rows=course_rows,
        offer_items=eligible_offer_items,
        teacher_id=teacher_scope_id,
    )
    entries = _mixed_entries(
        course_rows=course_rows,
        offer_items=eligible_offer_items,
        limit=capped_limit,
    )

    items: list[schemas.TypedDiscoveryItem] = []
    for position, entry in enumerate(entries):
        item_type, payload = entry
        if item_type == "course":
            items.append(
                _course_discovery_item(
                    payload,
                    placement=_placement(
                        surface=normalized_surface,
                        item_type="course",
                        item_id=str(payload.get("id") or ""),
                        position=position,
                        candidate_set_hash=candidate_set_hash,
                    ),
                )
            )
        else:
            offer = payload
            items.append(
                offer.model_copy(
                    update={
                        "placement": _placement(
                            surface=normalized_surface,
                            item_type="special_offer",
                            item_id=str(offer.id),
                            position=position,
                            candidate_set_hash=candidate_set_hash,
                        )
                    }
                )
            )

    response = schemas.DiscoveryFeedResponse(
        surface=normalized_surface,
        items=items,
        metadata=schemas.DiscoveryFeedMetadata(
            surface=normalized_surface,
            item_count=len(items),
            course_count=sum(1 for item in items if item.type == "course"),
            special_offer_count=sum(
                1 for item in items if item.type == "special_offer"
            ),
            algorithm_version=DISCOVERY_ALGORITHM_VERSION,
            density_policy_version=DISCOVERY_DENSITY_POLICY_VERSION,
            candidate_set_hash=candidate_set_hash,
        ),
    )
    _audit_teacher_projection_scope(
        surface=normalized_surface,
        projection="typed_discovery_feed",
        teacher_id=teacher_scope_id,
        course_count=response.metadata.course_count,
        special_offer_count=response.metadata.special_offer_count,
        candidate_set_hash=candidate_set_hash,
    )
    return response


async def read_course_catalog_featured_packages(
    *,
    limit: int | None = None,
    teacher_id: str | UUID | None = None,
) -> schemas.DiscoveryFeedResponse:
    teacher_scope_id = _normalize_teacher_scope_id(teacher_id)
    capped_limit = _capped_limit(
        limit,
        default=COURSE_CATALOG_FEATURED_PACKAGE_LIMIT,
    )
    offer_items = await _read_discovery_special_offer_items(
        limit=capped_limit,
        teacher_id=teacher_scope_id,
    )
    eligible_offer_items = [
        item for item in offer_items if item.readiness.ready_for_discovery
    ]
    candidate_set_hash = _candidate_set_hash(
        "course_catalog",
        course_rows=[],
        offer_items=eligible_offer_items,
        algorithm_version=COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION,
        teacher_id=teacher_scope_id,
    )
    items: list[schemas.TypedDiscoveryItem] = [
        offer.model_copy(
            update={
                "placement": _placement(
                    surface="course_catalog",
                    item_type="special_offer",
                    item_id=str(offer.id),
                    position=position,
                    candidate_set_hash=candidate_set_hash,
                    algorithm_version=COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION,
                )
            }
        )
        for position, offer in enumerate(eligible_offer_items)
    ]

    response = schemas.DiscoveryFeedResponse(
        surface="course_catalog",
        items=items,
        metadata=schemas.DiscoveryFeedMetadata(
            surface="course_catalog",
            item_count=len(items),
            course_count=0,
            special_offer_count=len(items),
            algorithm_version=COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION,
            density_policy_version=DISCOVERY_DENSITY_POLICY_VERSION,
            candidate_set_hash=candidate_set_hash,
        ),
    )
    _audit_teacher_projection_scope(
        surface="course_catalog",
        projection="course_catalog_featured_packages",
        teacher_id=teacher_scope_id,
        course_count=response.metadata.course_count,
        special_offer_count=response.metadata.special_offer_count,
        candidate_set_hash=candidate_set_hash,
    )
    return response


async def read_special_offer_package_preview(
    special_offer_id: str | UUID,
) -> schemas.SpecialOfferPackagePreviewResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        offer_row = await special_offers_repo.get_special_offer_discovery_candidate(
            conn,
            special_offer_id,
        )
        if offer_row is None:
            raise DiscoveryProjectionError("special_offer_not_found", status_code=404)
        course_rows = (
            await special_offers_repo.list_special_offer_discovery_course_previews(
                conn,
                [special_offer_id],
            )
        )
        package_description = await _current_package_description_payload(
            conn,
            special_offer_id=special_offer_id,
        )

    item = await _special_offer_discovery_item(
        offer_row,
        course_rows,
        package_description=package_description,
    )
    if item is None:
        raise DiscoveryProjectionError(
            "special_offer_package_preview_unavailable",
            status_code=409,
        )
    candidate_set_hash = _candidate_set_hash(
        "package_preview",
        course_rows=[],
        offer_items=[item],
    )
    return schemas.SpecialOfferPackagePreviewResponse(
        item=item.model_copy(
            update={
                "placement": _placement(
                    surface="package_preview",
                    item_type="special_offer",
                    item_id=str(item.id),
                    position=0,
                    candidate_set_hash=candidate_set_hash,
                    algorithm_version=PACKAGE_PREVIEW_ALGORITHM_VERSION,
                )
            }
        )
    )


async def read_special_offer_package_view(
    special_offer_id: str | UUID,
    *,
    current_user: Mapping[str, Any] | None = None,
    closed_view: bool = False,
) -> schemas.SpecialOfferPackageViewResponse:
    """Build the package projection, blocking purchase when the offer has closed."""
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        openability = (
            await special_offer_public_openability_service.evaluate_public_openability(
                conn, special_offer_id=special_offer_id
            )
        )
        if openability.offer_row is None:
            raise DiscoveryProjectionError("special_offer_not_found", status_code=404)
        closed_reason = special_offer_closed_state.closed_reason(openability.offer_row)
        if closed_reason is not None and not closed_view:
            raise DiscoveryProjectionError(closed_reason, status_code=409)
        structure_summary = (
            await special_offers_repo.get_special_offer_package_structure_summary(
                conn,
                special_offer_id,
            )
        )
        if closed_reason is None:
            member_structure_visible = await _package_view_membership_active(
                current_user,
                conn=conn,
            )
            structure_visibility: Literal["member_named", "public_named"] = (
                "member_named" if member_structure_visible else "public_named"
            )
            structure_rows = (
                await special_offers_repo.list_special_offer_package_structure(
                    conn,
                    special_offer_id,
                    include_titles=True,
                )
            )

    if closed_reason is not None:
        return await _closed_package_view(
            openability,
            closed_reason=closed_reason,
            structure_summary=structure_summary,
        )

    item = await _special_offer_discovery_item(
        openability.offer_row,
        openability.course_rows,
        package_description=openability.package_description,
        openability=openability,
    )
    if item is None:
        raise DiscoveryProjectionError(
            "special_offer_package_view_unavailable",
            status_code=409,
        )
    if not openability.openable:
        raise DiscoveryProjectionError(
            "special_offer_package_view_unavailable",
            status_code=409,
        )
    candidate_set_hash = _candidate_set_hash(
        "package_view",
        course_rows=[],
        offer_items=[item],
    )
    item = item.model_copy(
        update={
            "placement": _placement(
                surface="package_view",
                item_type="special_offer",
                item_id=str(item.id),
                position=0,
                candidate_set_hash=candidate_set_hash,
                algorithm_version=PACKAGE_VIEW_PROJECTION_VERSION,
            ),
            "cta": await _package_view_cta(
                item,
                current_user=current_user,
                membership_active=member_structure_visible,
                offer_class=openability.offer_row.get("offer_class"),
                commercial_row=openability.offer_row,
            ),
        }
    )
    structure_courses = _package_structure_courses(
        structure_rows,
        visibility=structure_visibility,
    )
    projection_hash = _stable_hash(
        {
            "projection_version": PACKAGE_VIEW_PROJECTION_VERSION,
            "item": item.model_dump(mode="json"),
            "structure_summary": structure_summary,
            "structure_visibility": structure_visibility,
            "courses": [course.model_dump(mode="json") for course in structure_courses],
        }
    )
    total_duration_seconds = structure_summary.get("total_duration_seconds")
    response = schemas.SpecialOfferPackageViewResponse(
        item=item,
        metadata=schemas.SpecialOfferPackageViewMetadata(
            projection_version=PACKAGE_VIEW_PROJECTION_VERSION,
            projection_hash=projection_hash,
        ),
        structure_visibility=structure_visibility,
        courses=structure_courses,
        included_lesson_count=int(structure_summary.get("included_lesson_count") or 0),
        included_exercise_count=int(
            structure_summary.get("included_exercise_count") or 0
        ),
        total_duration_seconds=(
            int(total_duration_seconds)
            if total_duration_seconds is not None
            else None
        ),
    )
    _audit_teacher_projection_scope(
        surface="package_view",
        projection="special_offer_package_view",
        teacher_id=None,
        course_count=len(item.included_courses),
        special_offer_count=1,
        candidate_set_hash=candidate_set_hash,
    )
    return response


async def _closed_package_view(
    openability: special_offer_public_openability_service.PublicOpenabilityResult,
    *,
    closed_reason: str,
    structure_summary: Mapping[str, Any],
) -> schemas.SpecialOfferPackageViewResponse:
    offer_row = openability.offer_row or {}
    if openability.resolved_package_description is None:
        # Closed offers display a closure message in place of the package description.
        openability = replace(
            openability,
            resolved_package_description=(
                special_offer_closed_state.CLOSED_PACKAGE_DESCRIPTION_SV
            ),
        )
    item = await _special_offer_discovery_item(
        offer_row,
        openability.course_rows,
        package_description=openability.package_description,
        openability=openability,
    )
    if item is None:
        raise DiscoveryProjectionError(
            "special_offer_package_view_unavailable",
            status_code=409,
        )
    special_offer_id = str(item.id)
    candidate_set_hash = _candidate_set_hash(
        "package_view",
        course_rows=[],
        offer_items=[item],
    )
    item = item.model_copy(
        update={
            "product_tagline": None,
            "package_description": (
                special_offer_closed_state.CLOSED_PACKAGE_DESCRIPTION_SV
            ),
            "formatted_price": None,
            "price_quote": None,
            "price_comparison_text": None,
            "value_summary": None,
            "image": None,
            "checkout_ready": False,
            "checkout_available": False,
            "readiness": item.readiness.model_copy(
                update={
                    "checkout_ready": False,
                    "checkout_available": False,
                    "ready_for_discovery": False,
                    "blocked_reason": closed_reason,
                }
            ),
            "cta": schemas.DiscoveryCTAProjection(
                type="unavailable",
                text_id=_UNAVAILABLE_CTA_TEXT_ID,
                enabled=False,
                action={
                    "type": "special_offer_closed",
                    "special_offer_id": special_offer_id,
                    "label": special_offer_closed_state.CLOSED_TITLE_SV,
                    "description": special_offer_closed_state.CLOSED_BODY_SV,
                },
                reason_code=closed_reason,
            ),
            "access": schemas.DiscoveryAccessProjection(
                state="unavailable",
                reason_code=closed_reason,
            ),
            "placement": _placement(
                surface="package_view",
                item_type="special_offer",
                item_id=special_offer_id,
                position=0,
                candidate_set_hash=candidate_set_hash,
                algorithm_version=PACKAGE_VIEW_PROJECTION_VERSION,
            ),
        }
    )
    projection_hash = _stable_hash(
        {
            "projection_version": PACKAGE_VIEW_PROJECTION_VERSION,
            "item": item.model_dump(mode="json"),
            "structure_summary": dict(structure_summary),
            "structure_visibility": "public_generic",
            "courses": [],
            "closed_reason": closed_reason,
        }
    )
    total_duration_seconds = structure_summary.get("total_duration_seconds")
    response = schemas.SpecialOfferPackageViewResponse(
        item=item,
        metadata=schemas.SpecialOfferPackageViewMetadata(
            projection_version=PACKAGE_VIEW_PROJECTION_VERSION,
            projection_hash=projection_hash,
        ),
        structure_visibility="public_generic",
        courses=[],
        included_lesson_count=int(structure_summary.get("included_lesson_count") or 0),
        included_exercise_count=int(
            structure_summary.get("included_exercise_count") or 0
        ),
        total_duration_seconds=(
            int(total_duration_seconds)
            if total_duration_seconds is not None
            else None
        ),
    )
    logger.info(
        "special_offer_package_view_closed",
        extra={
            "special_offer_package_view": {
                "event_type": "closed_view_served",
                "reason_code": closed_reason,
            }
        },
    )
    return response


async def _package_view_membership_active(
    current_user: Mapping[str, Any] | None,
    *,
    conn: Any | None = None,
) -> bool:
    if current_user is None:
        return False
    membership = await memberships_repo.get_membership(
        str(current_user["id"]),
        conn=conn,
    )
    # Reuse the entry state query so both views agree.
    return membership_access.app_entry_membership_active(membership)


def _package_structure_courses(
    rows: Sequence[Mapping[str, Any]],
    *,
    visibility: str,
) -> list[schemas.SpecialOfferPackageStructureCourse]:
    course_entries: list[dict[str, Any]] = []
    course_indexes: dict[tuple[int, str], int] = {}
    lesson_indexes: dict[tuple[int, int], int] = {}

    for row in rows:
        course_position = int(row.get("course_position") or 0)
        course_title = str(row.get("course_title") or "").strip()
        if course_position <= 0 or not course_title:
            continue

        course_key = (course_position, course_title)
        course_index = course_indexes.get(course_key)
        if course_index is None:
            course_index = len(course_entries)
            course_indexes[course_key] = course_index
            course_entries.append(
                {
                    "course_position": course_position,
                    "course_title": course_title,
                    "lessons": [],
                }
            )
        course_entry = course_entries[course_index]

        lesson_position = _optional_int(row.get("lesson_position"))
        if lesson_position is None or lesson_position <= 0:
            continue
        lesson_key = (course_index, lesson_position)
        lesson_index = lesson_indexes.get(lesson_key)
        if lesson_index is None:
            lesson_index = len(course_entry["lessons"])
            lesson_indexes[lesson_key] = lesson_index
            course_entry["lessons"].append(
                {
                    "position": lesson_position,
                    "label": _package_structure_label(
                        visibility=visibility,
                        kind="lesson",
                        position=lesson_position,
                        label_source=lesson_preview_description_service.learner_lesson_title(
                            row.get("preview_lesson_id"),
                            str(row.get("lesson_label_source") or ""),
                        ),
                    ),
                    "preview_description": (
                        lesson_preview_description_service.reviewed_lesson_preview(
                            visibility=visibility,
                            lesson_id=row.get("preview_lesson_id"),
                            lesson_title=row.get("lesson_label_source"),
                            source_hash=row.get("preview_source_hash"),
                        )
                    ),
                    "exercises": [],
                }
            )

        exercise_position = _optional_int(row.get("exercise_position"))
        if exercise_position is None or exercise_position <= 0:
            continue
        course_entry["lessons"][lesson_index]["exercises"].append(
            {
                "position": exercise_position,
                "label": _package_structure_label(
                    visibility=visibility,
                    kind="exercise",
                    position=exercise_position,
                    label_source=row.get("exercise_label_source"),
                ),
            }
        )

    return [
        schemas.SpecialOfferPackageStructureCourse(
            course_position=course["course_position"],
            course_title=course["course_title"],
            lessons=[
                schemas.SpecialOfferPackageStructureLesson(
                    position=lesson["position"],
                    label=lesson["label"],
                    preview_description=lesson["preview_description"],
                    exercises=[
                        schemas.SpecialOfferPackageStructureExercise(
                            position=exercise["position"],
                            label=exercise["label"],
                        )
                        for exercise in lesson["exercises"]
                    ],
                )
                for lesson in course["lessons"]
            ],
        )
        for course in course_entries
    ]


def _package_structure_label(
    *,
    visibility: str,
    kind: str,
    position: int,
    label_source: Any,
) -> str:
    if visibility in {"member_named", "public_named"}:
        named_label = _nonblank(label_source)
        if named_label is not None:
            return named_label
    prefix = "Övning" if kind == "exercise" else "Lektion"
    return f"{prefix} {position}"


async def _read_discovery_special_offer_items(
    *,
    limit: int,
    teacher_id: str | UUID | None = None,
) -> list[schemas.SpecialOfferDiscoveryItem]:
    teacher_scope_id = _normalize_teacher_scope_id(teacher_id)
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        offer_rows = await special_offers_repo.list_special_offer_discovery_candidates(
            conn,
            limit=limit,
            teacher_id=teacher_scope_id,
        )
        course_rows = (
            await special_offers_repo.list_special_offer_discovery_course_previews(
                conn,
                [row["special_offer_id"] for row in offer_rows],
                teacher_id=teacher_scope_id,
            )
            if offer_rows
            else []
        )
        package_descriptions_by_offer = {
            str(row.get("special_offer_id") or "").strip(): (
                await _current_package_description_payload(
                    conn,
                    special_offer_id=row["special_offer_id"],
                )
            )
            for row in offer_rows
        }

    courses_by_offer: dict[str, list[Mapping[str, Any]]] = {}
    for row in course_rows:
        offer_id = str(row.get("special_offer_id") or "").strip()
        courses_by_offer.setdefault(offer_id, []).append(row)

    items: list[schemas.SpecialOfferDiscoveryItem] = []
    for row in offer_rows:
        item = await _special_offer_discovery_item(
            row,
            courses_by_offer.get(str(row.get("special_offer_id") or "").strip(), []),
            package_description=package_descriptions_by_offer.get(
                str(row.get("special_offer_id") or "").strip()
            ),
        )
        if item is not None:
            items.append(item)
    return items


async def _special_offer_discovery_item(
    row: Mapping[str, Any],
    course_rows: Sequence[Mapping[str, Any]],
    *,
    package_description: (
        special_offer_package_description_service.SpecialOfferPackageDescriptionRuntimeProjection
        | None
    ),
    openability: special_offer_public_openability_service.PublicOpenabilityResult
    | None = None,
) -> schemas.SpecialOfferDiscoveryItem | None:
    public = openability or special_offer_public_openability_service.evaluate_loaded(
        row, course_rows, package_description
    )
    product_title = public.product_title
    resolved_package_description = public.resolved_package_description
    if product_title is None or resolved_package_description is None:
        return None

    readiness = public.readiness or {}
    image = _special_offer_image_payload(
        row, readiness=readiness, resolved_url=public.public_image_url
    )
    video = _special_offer_video_payload(row)
    included_courses = await _included_course_previews(public.course_rows)
    ready_for_discovery = public.openable
    checkout_available = (
        special_offer_checkout_availability.is_special_offer_checkout_available(row)
    )
    cta = _special_offer_cta(
        special_offer_id=str(row.get("special_offer_id") or ""),
        ready_for_discovery=ready_for_discovery,
        reason_code=_readiness_reason(readiness),
    )
    comparison_text = None
    value_summary = None
    education_facts = special_offer_readiness_projection_service.education_offer_facts(row) or None
    amount = row.get("price_amount_cents")
    currency = str(row.get("price_currency") or "").strip()
    if type(amount) is int and amount > 0 and len(currency) == 3 and currency.isalpha():
        price_facts = special_offer_price_comparison_service.offer_price_facts(
            offer_amount=amount, currency=currency, courses=course_rows, terms=row,
        )
        comparison_text = price_facts.comparison_text
        if price_facts.has_value_summary:
            value_summary = schemas.SpecialOfferValueSummary(
                package_price_text=price_facts.price_text,
                calculation_text=price_facts.calculation_text,
                saving_text=price_facts.saving_text,
                gift_trio_saving_text=price_facts.gift_trio_saving_text,
                course_prices_cents={str(c["course_id"]): c["price_amount_cents"] for c in course_rows},
                membership_value_cents=price_facts.membership_amount_cents,
                separate_total_cents=price_facts.separate_amount_cents,
            )

    return schemas.SpecialOfferDiscoveryItem(
        id=row["special_offer_id"],
        product_title=product_title,
        product_tagline=_nonblank(row.get("product_tagline")),
        package_description=resolved_package_description,
        formatted_price=_nonblank(readiness.get("formatted_price")),
        price_comparison_text=comparison_text,
        value_summary=value_summary,
        education_facts=education_facts,
        teacher=await _teacher_summary(row),
        image=image,
        video=video,
        included_course_count=len(included_courses),
        included_courses=included_courses,
        readiness=schemas.SpecialOfferDiscoveryReadiness(
            lifecycle_status=str(row.get("lifecycle_status") or "").strip(),
            product_title_ready=bool(readiness.get("product_title_ready")),
            product_description_ready=(
                bool(
                    readiness.get(
                        "usable_package_description",
                        package_description is not None
                        and package_description.lineage.get("current") is True,
                    )
                )
            ),
            product_surface_ready_for_discovery=bool(
                readiness.get("product_surface_ready_for_discovery")
            ),
            image_current=bool(readiness.get("image_current")),
            image_blocked_reason=_nonblank(readiness.get("image_blocked_reason")),
            prepared=bool(readiness.get("prepared")),
            sellable=bool(readiness.get("sellable")),
            checkout_ready=bool(readiness.get("checkout_ready")),
            checkout_available=checkout_available,
            commerce_status=_nonblank(readiness.get("commerce_status")),
            blocked_reason=_readiness_reason(readiness),
            ready_for_discovery=ready_for_discovery,
        ),
        checkout_ready=bool(readiness.get("checkout_ready")),
        checkout_available=checkout_available,
        cta=cta,
        access=schemas.DiscoveryAccessProjection(
            state=(
                "package_preview_available" if ready_for_discovery else "unavailable"
            ),
            reason_code=None if ready_for_discovery else _readiness_reason(readiness),
        ),
        placement=_placement(
            surface="course_catalog",
            item_type="special_offer",
            item_id=str(row.get("special_offer_id") or ""),
            position=0,
            candidate_set_hash="pending",
        ),
    )


async def _current_package_description_payload(
    conn: Any,
    *,
    special_offer_id: str | UUID,
) -> (
    special_offer_package_description_service.SpecialOfferPackageDescriptionRuntimeProjection
    | None
):
    return await special_offer_package_description_service.read_current_package_description_projection(
        conn,
        special_offer_id=special_offer_id,
    )


async def _included_course_previews(
    course_rows: Sequence[Mapping[str, Any]],
) -> list[schemas.SpecialOfferIncludedCoursePreview]:
    previews: list[schemas.SpecialOfferIncludedCoursePreview] = []
    for row in course_rows:
        course_id = str(row.get("course_id") or "").strip()
        if not course_id:
            continue
        cover_media_id = _nonblank(row.get("cover_media_id"))
        cover = await courses_service.resolve_course_cover(
            course_id=course_id,
            cover_media_id=cover_media_id,
        )
        previews.append(
            schemas.SpecialOfferIncludedCoursePreview.model_validate({
                "course_id": course_id,
                "slug": str(row.get("slug") or "").strip(),
                "title": str(row.get("title") or "").strip(),
                "description": str(row.get("description") or "").strip(),
                "position": int(row.get("position") or 1),
                "group_position": _optional_int(row.get("group_position")),
                "lesson_count": int(row.get("lesson_count") or 0),
                "exercise_count": int(row.get("exercise_count") or 0),
                "cover_media_id": cover_media_id,
                "cover": cover,
            })
        )
    return previews


def _mixed_entries(
    *,
    course_rows: Sequence[Mapping[str, Any]],
    offer_items: Sequence[schemas.SpecialOfferDiscoveryItem],
    limit: int | None,
) -> list[tuple[str, Any]]:
    entries: list[tuple[str, Any]] = [("course", row) for row in course_rows]
    max_offer_count = min(len(offer_items), len(entries) // 3)
    if max_offer_count <= 0:
        return entries if limit is None else entries[:limit]

    for index, offer in enumerate(offer_items[:max_offer_count]):
        target_position = min(len(entries), 2 + (index * 4))
        if target_position <= 0:
            continue
        if entries[target_position - 1][0] == "special_offer":
            continue
        if (
            target_position < len(entries)
            and entries[target_position][0] == "special_offer"
        ):
            continue
        entries.insert(target_position, ("special_offer", offer))
    return entries if limit is None else entries[:limit]


def _course_discovery_item(
    row: Mapping[str, Any],
    *,
    placement: schemas.DiscoveryPlacementMetadata,
) -> schemas.DiscoveryCourseItem:
    course = schemas.CourseListItem(
        **{field: row[field] for field in _COURSE_LIST_FIELDS}
    )
    return schemas.DiscoveryCourseItem(
        course=course,
        cta=schemas.DiscoveryCTAProjection(
            type="view_course",
            text_id=_COURSE_CTA_TEXT_ID,
            enabled=True,
            action={
                "type": "course_detail",
                "course_id": str(row.get("id") or ""),
                "slug": str(row.get("slug") or ""),
            },
        ),
        access=schemas.DiscoveryAccessProjection(state="course_available"),
        placement=placement,
    )


def _special_offer_video_payload(
    row: Mapping[str, Any],
) -> schemas.SpecialOfferDiscoveryVideo | None:
    """Return the currently bound video from the view, or None."""
    payload = special_offer_video_service.governed_video_payload(
        media_asset_id=_nonblank(row.get("current_video_media_asset_id")),
        playback_object_path=_nonblank(row.get("current_video_playback_object_path")),
    )
    if payload is None:
        return None
    return schemas.SpecialOfferDiscoveryVideo.model_validate(payload)


def _special_offer_image_payload(
    row: Mapping[str, Any],
    *,
    readiness: Mapping[str, Any],
    resolved_url: str | None,
) -> schemas.SpecialOfferDiscoveryImage | None:
    if resolved_url is None:
        return None
    media_asset_id = _nonblank(row.get("active_media_asset_id"))
    if media_asset_id is None:
        return None

    return schemas.SpecialOfferDiscoveryImage.model_validate({
        "media_id": media_asset_id,
        "state": "ready",
        "resolved_url": resolved_url,
        "compositor_version": _nonblank(readiness.get("active_compositor_version")),
        "output_width": _optional_int(readiness.get("active_output_width")),
        "output_height": _optional_int(readiness.get("active_output_height")),
        "aspect_ratio": _optional_float(readiness.get("active_output_aspect_ratio")),
    })


async def _teacher_summary(
    row: Mapping[str, Any],
) -> schemas.SpecialOfferTeacherSummary | None:
    teacher_id = _optional_uuid(row.get("teacher_id"))
    if teacher_id is None:
        return None
    compact = await teacher_identity_service.get_compact_public_projection(teacher_id)
    if compact is not None:
        return schemas.SpecialOfferTeacherSummary(
            teacher_id=compact.teacher_id,
            display_name=compact.display_name,
            profile_image_url=compact.profile_image_url,
            short_bio=compact.short_bio,
            profile_path=compact.profile_path,
        )
    return schemas.SpecialOfferTeacherSummary(
        teacher_id=teacher_id,
        display_name=_nonblank(row.get("teacher_display_name")),
    )


def _special_offer_cta(
    *,
    special_offer_id: str,
    ready_for_discovery: bool,
    reason_code: str | None,
) -> schemas.DiscoveryCTAProjection:
    if ready_for_discovery:
        return schemas.DiscoveryCTAProjection(
            type="view_package",
            text_id=_PACKAGE_CTA_TEXT_ID,
            enabled=True,
            action={
                "type": "special_offer_package",
                "special_offer_id": special_offer_id,
            },
        )
    return schemas.DiscoveryCTAProjection(
        type="unavailable",
        text_id=_UNAVAILABLE_CTA_TEXT_ID,
        enabled=False,
        action=None,
        reason_code=reason_code,
    )


async def _package_view_cta(
    item: schemas.SpecialOfferDiscoveryItem,
    *,
    current_user: Mapping[str, Any] | None,
    membership_active: bool | None = None,
    offer_class: str | None = None,
    commercial_row: Mapping[str, Any] | None = None,
) -> schemas.DiscoveryCTAProjection:
    if not item.readiness.ready_for_discovery:
        return schemas.DiscoveryCTAProjection(
            type="unavailable",
            text_id=_UNAVAILABLE_CTA_TEXT_ID,
            enabled=False,
            action=None,
            reason_code=item.readiness.blocked_reason,
        )

    special_offer_id = str(item.id)
    if offer_class == "teacher_authored" or (commercial_row or {}).get('terms_version') == 'education_package_v3':
        return await _fixed_model_package_cta(item, current_user=current_user, commercial_row=commercial_row)
    if offer_class != "intro_transition":
        return schemas.DiscoveryCTAProjection(
            type="unavailable", text_id=_UNAVAILABLE_CTA_TEXT_ID,
            enabled=False, action=None, reason_code="special_offer_class_unresolved",
        )
    if current_user is None:
        return schemas.DiscoveryCTAProjection(
            type="start_journey",
            text_id=_PACKAGE_START_JOURNEY_TEXT_ID,
            enabled=True,
            action={
                "type": "create_acquisition_intent",
                "special_offer_id": special_offer_id,
                "destination_path": f"/offers/{special_offer_id}",
                "label": "Starta din resa – inklusive 30 dagars medlemskap",
            },
        )

    if membership_active is None:
        membership_active = await _package_view_membership_active(current_user)
    if not membership_active:
        return schemas.DiscoveryCTAProjection(
            type="become_member",
            text_id=_PACKAGE_BECOME_MEMBER_TEXT_ID,
            enabled=True,
            action={
                "type": "create_acquisition_intent",
                "special_offer_id": special_offer_id,
                "destination_path": f"/offers/{special_offer_id}",
                "label": "Starta din resa – inklusive 30 dagars medlemskap",
            },
        )

    if item.checkout_available:
        return schemas.DiscoveryCTAProjection(
            type="buy_package",
            text_id=_PACKAGE_BUY_TEXT_ID,
            enabled=True,
            action={
                "type": "special_offer_checkout",
                "special_offer_id": special_offer_id,
                "label": "Köp erbjudandet nu",
            },
        )

    return schemas.DiscoveryCTAProjection(
        type="unavailable",
        text_id=_UNAVAILABLE_CTA_TEXT_ID,
        enabled=False,
        action={
            "type": "continue_package",
            "special_offer_id": special_offer_id,
            "destination_path": f"/offers/{special_offer_id}",
            "label": "Fortsätt till paketet",
        },
        reason_code=item.readiness.blocked_reason,
    )


def _package_entry_course_sort_key(course: Any) -> tuple[bool, int, int]:
    group_position = getattr(course, "group_position", None)
    return (
        group_position is None,
        int(group_position) if group_position is not None else 0,
        int(getattr(course, "position", 0) or 0),
    )


def _package_entry_course(included_courses: Sequence[Any]) -> Any:
    return min(included_courses, key=_package_entry_course_sort_key)


async def _education_billing_text(conn, *, user_id, member, environment, education_facts):
    from ..repositories import membership_billing_registry
    from .education_billing_followup_service import verify_local_owner
    from .education_membership_billing_service import BillingReview
    from .education_package_purchase_service import ERROR_MESSAGES

    uncertain = ERROR_MESSAGES['billing_identity_unresolved']
    member_subscription = (member or {}).get('provider_subscription_id')
    relation = await membership_billing_registry.open_for_user(conn, user_id, lock=False)
    if relation is None:
        if not member_subscription:
            return education_facts['new_member_text']
        # An older membership can reference a subscription absent from the registry.
        relation = await membership_billing_registry.by_subscription(conn, 'stripe', environment, member_subscription)
    if (
        relation is None
        or relation['state'] not in ('active', 'cancel_pending', 'closed')
        or relation['provider'] != 'stripe'
        or relation['environment'] != environment
        or not relation['provider_customer_id']
        or not relation['provider_subscription_id']
        or (member_subscription and member.get('provider') != 'stripe')
    ):
        return uncertain
    try:
        await verify_local_owner(
            conn, user_id=user_id, customer_id=relation['provider_customer_id'], relation=relation, member=member,
        )
    except BillingReview:
        return uncertain
    if relation['state'] == 'closed':
        return education_facts['new_member_text']
    return education_facts['existing_member_text']


async def _fixed_model_package_cta(item, *, current_user, commercial_row):
    from ..repositories import membership_support
    from .. import stripe_mode
    from . import special_offer_purchase_quote_service as purchase_quotes
    from .special_offer_acquisition_checkout_service import classify_special_offer_buyer
    from . import education_package_checkout_service as education_checkout
    from . import education_package_purchase_service as education_purchase
    from types import SimpleNamespace

    action = {"special_offer_id": str(item.id), "destination_path": f"/offers/{item.id}"}
    user_id = str(current_user["id"]) if current_user is not None else None
    buyer_class = "NEW_MEMBER"
    quote = None
    education_billing_text = None
    commercial = commercial_row or {}
    is_education = commercial.get('terms_version') == 'education_package_v3'
    education_facts = special_offer_readiness_projection_service.education_offer_facts(commercial)
    education_offer = SimpleNamespace(**{k: commercial.get(k) for k in (
        'education_duration_months','included_membership_months','offer_class','course_group_id','generation_ordinal')})
    subject = SimpleNamespace(special_offer_id=str(item.id),teacher_id=str(commercial.get('teacher_id')),
        amount_cents=commercial.get('price_amount_cents'),currency=str(commercial.get('price_currency') or '').lower(),
        snapshot_courses=[{'course_id':str(c.course_id),'course_title':c.title}
            for c in sorted(item.included_courses,key=lambda c:c.position)])
    price = commercial.get("price_amount_cents")
    currency = str(commercial.get("price_currency") or "").strip().lower()
    try:
        environment = stripe_mode.resolve_stripe_context().mode.value
    except stripe_mode.StripeConfigurationError:
        environment = None
    if user_id is not None:
        async with membership_support.membership_subject_session(user_id) as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            await membership_support.lock_membership_subject(user_id, conn=conn)
            facts = await membership_support.read_special_offer_buyer_facts(user_id, conn=conn)
            if is_education:
                now = await membership_support.read_decision_clock(conn=conn)
                buyer_class = education_checkout.classify_buyer(
                    facts, user_id=user_id, now=now, provider_environment=environment,
                )
            else:
                buyer_class, _ = classify_special_offer_buyer(
                    facts, user_id=user_id, now=datetime.now(timezone.utc), provider_environment=environment,
                )
            if type(price) is int and price >= 0 and currency:
                if is_education:
                    quote = await education_checkout.quote_for_subject(conn,offer=education_offer,subject=subject,
                        user_id=user_id,environment=environment)
                    if buyer_class == "MEMBERSHIP_REVIEW":
                        education_billing_text = education_purchase.ERROR_MESSAGES["billing_identity_unresolved"]
                    elif not quote["all_courses_owned"]:
                        education_billing_text = await _education_billing_text(
                            conn, user_id=user_id, member=facts.get('membership'), environment=environment,
                            education_facts=education_facts,
                        )
                else:
                    quote = await purchase_quotes.read_special_offer_purchase_quote(
                        user_id=user_id, special_offer_id=str(item.id),
                        package_amount_cents=price, currency=currency,
                        courses=[{"course_id": str(c.course_id), "course_title": c.title}
                                 for c in sorted(item.included_courses, key=lambda c: c.position)],
                        provider_environment=environment, conn=conn,
                        included_membership_days=30 if buyer_class in {"FREE_NYFIKEN", "NEW_MEMBER"} else 0,
                    )
            await conn.rollback()
    elif type(price) is int and price >= 0 and currency:
        quote = purchase_quotes.build_special_offer_purchase_quote(
            user_id=user_id, special_offer_id=str(item.id),
            package_amount_cents=price, currency=currency,
            courses=[{"course_id": str(c.course_id), "course_title": c.title}
                     for c in sorted(item.included_courses, key=lambda c: c.position)],
            provider_environment=environment, included_membership_days=30,
        )
        if is_education:
            quote=education_purchase.build_education_quote(legacy_quote=quote,
                commerce_terms=education_checkout.commerce(education_offer,subject))
    if quote:
        item.price_quote = (schemas.EducationPackageQuoteV3 if is_education else schemas.SpecialOfferPurchaseQuote).model_validate(
            education_purchase.public_education_quote(quote) if is_education else purchase_quotes.public_price_quote(quote),
        )
    if user_id is None:
        return schemas.DiscoveryCTAProjection(
            type="start_journey",
            text_id=_PACKAGE_START_JOURNEY_TEXT_ID,
            enabled=item.checkout_available,
            action={
                **action,
                "type": "create_acquisition_intent",
                "label": "Köp paketet – medlemskap ingår",
                "description": (
                    education_facts['education_membership_text']+' '+education_facts['new_member_text']+' Skapa konto eller logga in för att fortsätta.' if is_education
                    else '30 dagars medlemskap ingår i paketpriset. Skapa konto eller logga in för att fortsätta.'
                ),
            },
        )
    if quote and quote["all_courses_owned"]:
        first = _package_entry_course(item.included_courses)
        return schemas.DiscoveryCTAProjection(
            type="continue_package",
            text_id="special_offer.already_owned",
            enabled=True,
            action={
                **action,
                "type": "continue_package",
                "destination_path": f"/course/{first.slug}",
                "label": "Du äger redan alla kurser",
                "description": "Du äger redan alla kurser i paketet.",
            },
        )
    supported = quote is not None and (
        (is_education and buyer_class == "MEMBERSHIP_REVIEW")
        or buyer_class in {
            "FREE_NYFIKEN",
            "NEW_MEMBER",
            "CURRENT_MEMBER",
            "CURRENT_PAID",
            "CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE",
        }
    )
    description = (
        (
            '30 dagars medlemskap ingår i paketpriset. Perioden börjar först vid godkänd leverans efter bekräftad '
            'betalning.'
        )
        if buyer_class in {"FREE_NYFIKEN", "NEW_MEMBER"}
        else (
            'Ingen extra medlemsperiod ingår. Paketpriset är detsamma; ditt befintliga medlemskap och din fakturering '
            'ändras inte.'
        )
        if supported
        else "Ditt medlemskap behöver verifieras innan paketet kan köpas."
    )
    if is_education and supported:
        description = education_facts['education_membership_text'] + ' ' + education_billing_text
    return schemas.DiscoveryCTAProjection(
        type="buy_package" if supported else "unavailable",
        text_id=_PACKAGE_BUY_TEXT_ID if supported else _UNAVAILABLE_CTA_TEXT_ID,
        enabled=supported and item.checkout_available,
        action={**action, "type": "special_offer_checkout" if supported else "continue_package",
                "label": ("Köp utbildningspaketet" if is_education else "Köp erbjudandet nu") if supported else "Köpet kan inte startas",
                "buyer_class": buyer_class, "description": description},
        reason_code=None if supported else "special_offer_buyer_unresolved",
    )


def _placement(
    *,
    surface: schemas.DiscoverySurface,
    item_type: schemas.DiscoveryItemType,
    item_id: str,
    position: int,
    candidate_set_hash: str,
    algorithm_version: str = DISCOVERY_ALGORITHM_VERSION,
) -> schemas.DiscoveryPlacementMetadata:
    return schemas.DiscoveryPlacementMetadata(
        surface=surface,
        position=position,
        item_key=f"{item_type}:{item_id}",
        item_type=item_type,
        algorithm_version=algorithm_version,
        density_policy_version=DISCOVERY_DENSITY_POLICY_VERSION,
        candidate_set_hash=candidate_set_hash,
    )


def _candidate_set_hash(
    surface: str,
    *,
    course_rows: Sequence[Mapping[str, Any]],
    offer_items: Sequence[schemas.SpecialOfferDiscoveryItem],
    algorithm_version: str = DISCOVERY_ALGORITHM_VERSION,
    teacher_id: str | UUID | None = None,
) -> str:
    course_payload = [
        {
            "id": _nonblank(row.get("id")),
            "slug": _nonblank(row.get("slug")),
            "cover_media_id": _nonblank(row.get("cover_media_id")),
        }
        for row in course_rows
    ]
    offer_payload = [
        {
            "id": str(item.id),
            "product_title": item.product_title,
            "product_tagline": item.product_tagline,
            "package_description": item.package_description,
            "checkout_ready": item.checkout_ready,
            "checkout_available": item.checkout_available,
            "image_current": item.readiness.image_current,
            "image_media_id": str(item.image.media_id) if item.image else None,
            "included_course_ids": [
                str(course.course_id) for course in item.included_courses
            ],
        }
        for item in offer_items
    ]
    payload: dict[str, Any] = {
        "algorithm_version": algorithm_version,
        "density_policy_version": DISCOVERY_DENSITY_POLICY_VERSION,
        "surface": surface,
        "courses": course_payload,
        "special_offers": offer_payload,
    }
    teacher_scope_id = _normalize_teacher_scope_id(teacher_id)
    if teacher_scope_id is not None:
        payload["teacher_scope_id"] = teacher_scope_id
    return _stable_hash(payload)


def _stable_hash(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _readiness_reason(readiness: Mapping[str, Any]) -> str | None:
    return _nonblank(readiness.get("blocked_reason")) or _nonblank(
        readiness.get("image_blocked_reason")
    )


def _normalize_feed_surface(surface: str) -> schemas.DiscoveryFeedSurface:
    normalized = str(surface or "").strip()
    for candidate in _SURFACE_CONFIGS:
        if normalized == candidate:
            return candidate
    raise DiscoveryProjectionError("unsupported_discovery_surface", status_code=400)


def _normalize_teacher_scope_id(teacher_id: str | UUID | None) -> str | None:
    normalized = str(teacher_id or "").strip()
    return normalized or None


def _teacher_scope_from_current_user(
    current_user: Mapping[str, Any] | None,
) -> str | None:
    if current_user is None:
        return None
    role = str(current_user.get("role") or "").strip().lower()
    if role != "teacher":
        return None
    teacher_scope_id = _normalize_teacher_scope_id(current_user.get("id"))
    if teacher_scope_id is None:
        raise DiscoveryProjectionError("teacher_scope_required", status_code=403)
    return teacher_scope_id


def _audit_teacher_projection_scope(
    *,
    surface: str,
    projection: str,
    teacher_id: str | None,
    course_count: int,
    special_offer_count: int,
    candidate_set_hash: str,
) -> None:
    if teacher_id is None:
        return
    logger.info(
        "teacher_catalog_projection_isolation_audit",
        extra={
            "surface": surface,
            "projection": projection,
            "teacher_id": teacher_id,
            "course_count": course_count,
            "special_offer_count": special_offer_count,
            "candidate_set_hash": candidate_set_hash,
        },
    )


@overload
def _capped_limit(limit: int | None, *, default: int) -> int: ...


@overload
def _capped_limit(limit: int | None, *, default: None) -> int | None: ...


def _capped_limit(limit: int | None, *, default: int | None) -> int | None:
    if limit is None:
        return default
    return max(1, min(int(limit), 100))


def _nonblank(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _optional_uuid(value: Any) -> UUID | None:
    normalized = _nonblank(value)
    if normalized is None:
        return None
    try:
        return UUID(normalized)
    except ValueError:
        return None


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return None


__all__ = [
    "COURSE_CATALOG_FEATURED_PACKAGE_LIMIT",
    "COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION",
    "DISCOVERY_ALGORITHM_VERSION",
    "DISCOVERY_DENSITY_POLICY_VERSION",
    "DiscoveryProjectionError",
    "PACKAGE_VIEW_PROJECTION_VERSION",
    "read_course_catalog_featured_packages",
    "read_special_offer_package_preview",
    "read_special_offer_package_view",
    "read_typed_discovery_feed",
]
