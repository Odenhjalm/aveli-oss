from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from .. import schemas
from . import courses_service, discovery_projection_service

PROJECTION_VERSION = "welcome_page_v2_projection_v1"
_INTRO_BADGE_LABEL = "Introduktion"
_CONTINUE_CTA = "Utforska Aveli"
_INTRO_CTA_LABEL = "Visa introduktionskurs"
_SPECIAL_OFFER_CTA_LABEL = "Visa utbildningen"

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


async def read_welcome_page_projection(
    *,
    current_user: Mapping[str, Any],
) -> schemas.OnboardingWelcomePageResponse:
    # Identity is required by the route; this projection deliberately does not
    # require app-entry state and does not mutate any onboarding or commerce row.
    del current_user
    intro_courses = await _intro_courses_projection()
    special_offer = await _special_offer_card()
    return schemas.OnboardingWelcomePageResponse(
        schema_version=PROJECTION_VERSION,
        text=_welcome_text(),
        intro_courses=intro_courses,
        special_offer=special_offer,
        metadata=schemas.OnboardingWelcomePageMetadata(
            projection_version=PROJECTION_VERSION,
        ),
    )


def _welcome_text() -> schemas.OnboardingWelcomePageText:
    return schemas.OnboardingWelcomePageText(
        header="Välkommen till Aveli",
        supporting="Din profil är klar. Upptäck en kurs eller utforska Home i din egen takt.",
        membership_value_cards=[],
        continue_cta=_CONTINUE_CTA,
    )


async def _intro_courses_projection() -> schemas.OnboardingWelcomeIntroCoursesProjection:
    rows = await courses_service.list_public_courses(
        search=None,
        limit=None,
        required_enrollment_source="intro",
        order_mode="catalog",
    )
    cards = [_intro_course_card(row) for row in rows if _is_intro_course_row(row)]
    return schemas.OnboardingWelcomeIntroCoursesProjection(
        state="available" if cards else "empty",
        items=cards,
    )


def _is_intro_course_row(row: Mapping[str, Any]) -> bool:
    return str(row.get("required_enrollment_source") or "").strip() == "intro"


def _course_list_item(row: Mapping[str, Any]) -> schemas.CourseListItem:
    return schemas.CourseListItem(
        **{field: row[field] for field in _COURSE_LIST_FIELDS}
    )


def _intro_course_card(row: Mapping[str, Any]) -> schemas.OnboardingWelcomeIntroCourseCard:
    course = _course_list_item(row)
    destination_path = f"/course/{quote(course.slug, safe='')}"
    return schemas.OnboardingWelcomeIntroCourseCard(
        course_id=course.id,
        slug=course.slug,
        title=course.title,
        description=course.description,
        cover_media_id=course.cover_media_id,
        cover=course.cover,
        badge_label=_INTRO_BADGE_LABEL,
        cta=schemas.OnboardingWelcomePageAction(
            type="open_intro_course",
            label=_INTRO_CTA_LABEL,
            enabled=True,
            destination_path=destination_path,
            payload={
                "course_id": str(course.id),
                "slug": course.slug,
            },
        ),
    )


async def _special_offer_card() -> schemas.OnboardingWelcomeSpecialOfferCard | None:
    feed = await discovery_projection_service.read_course_catalog_featured_packages(
        limit=1,
    )
    for item in feed.items:
        if isinstance(item, schemas.SpecialOfferDiscoveryItem):
            if item.readiness.ready_for_discovery and item.cta.enabled:
                return _special_offer_card_from_item(item)
    return None


def _special_offer_card_from_item(
    item: schemas.SpecialOfferDiscoveryItem,
) -> schemas.OnboardingWelcomeSpecialOfferCard:
    special_offer_id = str(item.id)
    destination_path = f"/offers/{quote(special_offer_id, safe='')}"
    return schemas.OnboardingWelcomeSpecialOfferCard(
        special_offer_id=item.id,
        title=item.product_title,
        description=item.package_description,
        formatted_price=item.formatted_price,
        image=item.image,
        cta=schemas.OnboardingWelcomePageAction(
            type="open_special_offer",
            label=_special_offer_label(item.cta),
            enabled=True,
            destination_path=destination_path,
            payload={
                "special_offer_id": special_offer_id,
                "source_cta_type": item.cta.type,
            },
            text_id=item.cta.text_id,
        ),
    )


def _special_offer_label(cta: schemas.DiscoveryCTAProjection) -> str:
    action = cta.action or {}
    label = action.get("label")
    if isinstance(label, str) and label.strip():
        return label.strip()
    return _SPECIAL_OFFER_CTA_LABEL


__all__ = ["PROJECTION_VERSION", "read_welcome_page_projection"]
