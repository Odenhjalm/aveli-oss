"""Canonical, backend-owned public openability for ``/offers/{id}``.

The result is derived on every read from the same candidate, description,
customer-composite and included-course facts as the public package view.  It
is deliberately neither persisted nor cached.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence
from uuid import UUID

from ..config import settings
from ..repositories import special_offers as special_offers_repo
from . import special_offer_package_description_service, storage_service
from .special_offer_readiness_projection_service import build_readiness_projection

PUBLIC_DESTINATION_BLOCKER = "campaign_offer_public_destination_unavailable"
REASON_OFFER_NOT_FOUND = "special_offer_public_offer_not_found"
REASON_OFFER_NOT_ACTIVE = "special_offer_public_offer_not_active"
REASON_TITLE_UNAVAILABLE = "special_offer_public_title_unavailable"
REASON_PACKAGE_DESCRIPTION_UNAVAILABLE = (
    "special_offer_public_package_description_unavailable"
)
REASON_CUSTOMER_COMPOSITE_UNAVAILABLE = (
    "special_offer_public_customer_composite_unavailable"
)
REASON_DISCOVERY_NOT_READY = "special_offer_public_discovery_not_ready"
REASON_INCLUDED_COURSES_UNAVAILABLE = (
    "special_offer_public_included_courses_unavailable"
)
PROVIDER_HANDOFF_REQUIRES_OPENABLE_DESTINATION = True


@dataclass(frozen=True)
class PublicOpenabilityResult:
    openable: bool
    reason_code: str | None
    recovery_sv: str | None
    offer_row: Mapping[str, Any] | None
    course_rows: tuple[Mapping[str, Any], ...]
    package_description: Any | None
    readiness: Mapping[str, Any] | None
    product_title: str | None
    resolved_package_description: str | None
    public_image_url: str | None

    @property
    def blocker_code(self) -> str | None:
        return None if self.openable else PUBLIC_DESTINATION_BLOCKER


def _nonblank(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _public_image_url(
    row: Mapping[str, Any], readiness: Mapping[str, Any]
) -> str | None:
    if not _public_image_facts_ready(row, readiness):
        return None
    if str(row.get("active_media_type") or "").strip().lower() != "image":
        return None
    if str(row.get("active_media_purpose") or "").strip().lower() != "special_offer_composite_image":
        return None
    if str(row.get("active_media_state") or "").strip().lower() != "ready":
        return None
    if str(row.get("active_media_playback_format") or "").strip().lower() != "jpg":
        return None
    if _nonblank(row.get("active_media_asset_id")) is None:
        return None
    path = _nonblank(row.get("active_media_playback_object_path"))
    if path is None:
        return None
    try:
        resolved = storage_service.get_storage_service(
            settings.media_public_bucket
        ).public_url(path)
    except storage_service.StorageServiceError:
        return None
    return _nonblank(resolved)


def _public_image_facts_ready(
    row: Mapping[str, Any], readiness: Mapping[str, Any]
) -> bool:
    composite_ready = (
        bool(row.get("usable_customer_composite"))
        if "usable_customer_composite" in row
        else bool(readiness.get("image_current"))
    )
    return bool(
        composite_ready
        and str(row.get("active_media_type") or "").strip().lower() == "image"
        and str(row.get("active_media_purpose") or "").strip().lower()
        == "special_offer_composite_image"
        and str(row.get("active_media_state") or "").strip().lower() == "ready"
        and str(row.get("active_media_playback_format") or "").strip().lower()
        == "jpg"
        and _nonblank(row.get("active_media_asset_id")) is not None
        and _nonblank(row.get("active_media_playback_object_path")) is not None
    )


def _recovery_sv(reason_code: str | None) -> str | None:
    if reason_code is None:
        return None
    if reason_code == REASON_CUSTOMER_COMPOSITE_UNAVAILABLE:
        return (
            "Erbjudandets publika sida kan inte öppnas just nu. Åtgärda "
            "paketbilden och försök igen."
        )
    if reason_code == REASON_INCLUDED_COURSES_UNAVAILABLE:
        return (
            "Erbjudandets publika sida kan inte öppnas just nu. Lägg till "
            "minst en kurs i erbjudandet och försök igen."
        )
    if reason_code == REASON_PACKAGE_DESCRIPTION_UNAVAILABLE:
        return (
            "Erbjudandets publika sida kan inte öppnas just nu. Åtgärda "
            "paketbeskrivningen och försök igen."
        )
    if reason_code == REASON_TITLE_UNAVAILABLE:
        return (
            "Erbjudandets publika sida kan inte öppnas just nu. Lägg till "
            "en rubrik och försök igen."
        )
    if reason_code == REASON_OFFER_NOT_ACTIVE:
        return (
            "Erbjudandets publika sida kan inte öppnas just nu. Aktivera "
            "erbjudandet och försök igen."
        )
    return (
        "Erbjudandets publika sida kan inte öppnas just nu. Kontrollera "
        "erbjudandet och försök igen."
    )


def evaluate_loaded(
    offer_row: Mapping[str, Any] | None,
    course_rows: Sequence[Mapping[str, Any]],
    package_description: Any | None,
) -> PublicOpenabilityResult:
    if offer_row is None:
        return PublicOpenabilityResult(
            False, REASON_OFFER_NOT_FOUND, _recovery_sv(REASON_OFFER_NOT_FOUND),
            None, (), package_description, None, None, None, None,
        )
    from .education_package_catalog_policy import package_sale_blocker, MEMBERSHIP_REQUIRED_MESSAGE
    if reason := package_sale_blocker(offer_row):
        return PublicOpenabilityResult(
            False, reason, MEMBERSHIP_REQUIRED_MESSAGE,
            offer_row, (), package_description, None, None, None, None,
        )
    if offer_row.get("terms_version") == "education_package_v3":
        from .education_package_copy_service import copy_facts, narrative_is_valid, restrict_readiness
        source = offer_row.get("package_description_source_kind")
        text = _nonblank(offer_row.get("usable_package_description_text"))
        valid = bool(text and narrative_is_valid(text, copy_facts(offer_row)))
        if source == "selected_package_description_binding":
            valid = bool(valid and package_description is not None and package_description.lineage.get("current") is True
                         and package_description.package_description == text)
        elif source != "direct_product_description":
            valid = False
        offer_row = restrict_readiness(offer_row, valid=valid)
    readiness = build_readiness_projection(
        offer_row,
        price_amount_cents=int(offer_row.get("price_amount_cents") or 0),
        price_currency=str(offer_row.get("price_currency") or "sek"),
        state_hash=str(offer_row.get("state_hash") or ""),
    )
    title = _nonblank(offer_row.get("product_title"))
    description = _nonblank(offer_row.get("usable_package_description_text")) or (
        package_description.package_description
        if package_description is not None else None
    )
    if offer_row.get("terms_version") == "education_package_v3" and not offer_row.get("usable_package_description"):
        description = None
    included = tuple(
        row for row in course_rows if _nonblank(row.get("course_id")) is not None
    )
    discovery_ready = bool(offer_row.get("discovery_ready"))
    image_url = _public_image_url(offer_row, readiness)
    if str(offer_row.get("lifecycle_status") or "").strip().lower() != "active":
        reason_code = REASON_OFFER_NOT_ACTIVE
    elif title is None:
        reason_code = REASON_TITLE_UNAVAILABLE
    elif description is None:
        reason_code = REASON_PACKAGE_DESCRIPTION_UNAVAILABLE
    elif not _public_image_facts_ready(offer_row, readiness) or image_url is None:
        reason_code = REASON_CUSTOMER_COMPOSITE_UNAVAILABLE
    elif not discovery_ready:
        reason_code = REASON_DISCOVERY_NOT_READY
    elif not included:
        reason_code = REASON_INCLUDED_COURSES_UNAVAILABLE
    else:
        reason_code = None
    openable = reason_code is None
    return PublicOpenabilityResult(
        openable=openable,
        reason_code=reason_code,
        recovery_sv=_recovery_sv(reason_code),
        offer_row=offer_row,
        course_rows=included,
        package_description=package_description,
        readiness=readiness,
        product_title=title,
        resolved_package_description=description,
        public_image_url=image_url,
    )


async def evaluate_public_openability(
    conn: Any,
    *,
    special_offer_id: str | UUID,
    for_update: bool = False,
) -> PublicOpenabilityResult:
    if for_update:
        await special_offers_repo.get_special_offer_for_update(conn, special_offer_id)
    offer_row = await special_offers_repo.get_special_offer_discovery_candidate(
        conn, special_offer_id
    )
    courses = (
        await special_offers_repo.list_special_offer_discovery_course_previews(
            conn, [special_offer_id]
        )
        if offer_row is not None else []
    )
    description = (
        await special_offer_package_description_service.read_current_package_description_projection(
            conn, special_offer_id=special_offer_id
        )
        if offer_row is not None else None
    )
    return evaluate_loaded(offer_row, courses, description)


async def evaluate(
    conn: Any,
    special_offer_id: str | UUID,
    *,
    for_update: bool = False,
) -> PublicOpenabilityResult:
    """Compatibility alias for existing internal callers."""
    return await evaluate_public_openability(
        conn, special_offer_id=special_offer_id, for_update=for_update
    )


__all__ = [
    "PROVIDER_HANDOFF_REQUIRES_OPENABLE_DESTINATION",
    "PUBLIC_DESTINATION_BLOCKER",
    "PublicOpenabilityResult",
    "evaluate",
    "evaluate_public_openability",
    "evaluate_loaded",
]
