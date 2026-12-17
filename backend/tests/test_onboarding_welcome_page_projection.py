from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from app import auth, db, schemas
from app.main import app
from app.services import onboarding_welcome_page_projection_service as service

from .utils import auth_header, fetch_auth_subject, register_auth_user

pytestmark = pytest.mark.anyio("asyncio")


def _uuid(seed: int) -> uuid.UUID:
    return uuid.UUID(int=seed)


def _course_row(
    index: int,
    *,
    required_enrollment_source: str = "intro",
) -> dict[str, Any]:
    family_id = _uuid(2000 + index)
    return {
        "id": _uuid(index),
        "slug": f"{required_enrollment_source}-course-{index}",
        "title": f"{required_enrollment_source.title()} Course {index}",
        "teacher": {
            "user_id": _uuid(3000 + index),
            "display_name": f"Teacher {index}",
        },
        "family": {"id": family_id, "name": f"Family {index}"},
        "course_group_id": family_id,
        "group_position": index,
        "cover_media_id": None,
        "cover": None,
        "price_amount_cents": None,
        "drip_enabled": False,
        "drip_interval_days": None,
        "required_enrollment_source": required_enrollment_source,
        "enrollable": required_enrollment_source == "intro",
        "purchasable": required_enrollment_source == "purchase",
        "description": f"Description {index}",
    }


def _discovery_feed(
    items: list[schemas.TypedDiscoveryItem],
) -> schemas.DiscoveryFeedResponse:
    return schemas.DiscoveryFeedResponse(
        surface="course_catalog",
        items=items,
        metadata=schemas.DiscoveryFeedMetadata(
            surface="course_catalog",
            item_count=len(items),
            course_count=0,
            special_offer_count=len(items),
            algorithm_version="welcome_page_test",
            density_policy_version="welcome_page_test",
            candidate_set_hash="welcome-page-test",
        ),
    )


def _special_offer_item(
    *,
    ready_for_discovery: bool = True,
    cta_enabled: bool = True,
) -> schemas.SpecialOfferDiscoveryItem:
    special_offer_id = _uuid(9001)
    return schemas.SpecialOfferDiscoveryItem(
        id=special_offer_id,
        product_title="Komplett utbildning",
        product_tagline="Fördjupning",
        package_description="En backend-godkänd komplett utbildning.",
        formatted_price="4 490 kr",
        teacher=None,
        image=None,
        included_course_count=3,
        included_courses=[],
        readiness=schemas.SpecialOfferDiscoveryReadiness(
            lifecycle_status="active",
            product_title_ready=True,
            product_description_ready=True,
            product_surface_ready_for_discovery=True,
            image_current=True,
            image_blocked_reason=None,
            prepared=True,
            sellable=True,
            checkout_ready=True,
            checkout_available=True,
            commerce_status=None,
            blocked_reason=None,
            ready_for_discovery=ready_for_discovery,
        ),
        checkout_ready=True,
        checkout_available=True,
        cta=schemas.DiscoveryCTAProjection(
            type="view_package",
            text_id="special_offer.cta.view_package",
            enabled=cta_enabled,
            action={
                "type": "special_offer_package",
                "special_offer_id": str(special_offer_id),
                "label": "Visa komplett utbildning",
            },
        ),
        access=schemas.DiscoveryAccessProjection(
            state=(
                "package_preview_available"
                if ready_for_discovery
                else "unavailable"
            ),
        ),
        placement=schemas.DiscoveryPlacementMetadata(
            surface="course_catalog",
            position=0,
            item_key=f"special_offer:{special_offer_id}",
            item_type="special_offer",
            algorithm_version="welcome_page_test",
            density_policy_version="welcome_page_test",
            candidate_set_hash="welcome-page-test",
        ),
    )


def _walk_keys(payload: Any) -> set[str]:
    if isinstance(payload, dict):
        keys = set(payload.keys())
        for value in payload.values():
            keys.update(_walk_keys(value))
        return keys
    if isinstance(payload, list):
        keys: set[str] = set()
        for item in payload:
            keys.update(_walk_keys(item))
        return keys
    return set()


async def _install_projection_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    course_rows: list[dict[str, Any]] | None = None,
    feed: schemas.DiscoveryFeedResponse | None = None,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    async def fake_list_public_courses(**kwargs):
        captured["course_kwargs"] = dict(kwargs)
        return course_rows if course_rows is not None else []

    async def fake_read_featured_packages(*, limit: int | None = None):
        captured["special_offer_limit"] = limit
        return feed if feed is not None else _discovery_feed([])

    monkeypatch.setattr(
        service.courses_service,
        "list_public_courses",
        fake_list_public_courses,
        raising=True,
    )
    monkeypatch.setattr(
        service.discovery_projection_service,
        "read_course_catalog_featured_packages",
        fake_read_featured_packages,
        raising=True,
    )
    return captured


async def _create_completed_profile_user(async_client) -> dict[str, str]:
    user = await register_auth_user(
        async_client,
        email=f"welcome_projection_{uuid.uuid4().hex[:8]}@example.com",
        password="Passw0rd!",
        display_name="Welcome Projection User",
    )
    create_resp = await async_client.post(
        "/auth/onboarding/create-profile",
        headers=auth_header(user["access_token"]),
        json={"display_name": "Welcome Projection User", "bio": "Kort bio"},
    )
    assert create_resp.status_code == 200, create_resp.text
    assert await fetch_auth_subject(user["user_id"]) == {
        "onboarding_state": "completed",
        "role": "learner",
    }
    return user


async def _side_effect_counts(user_id: str) -> dict[str, int | str]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                  (
                    select onboarding_state::text
                      from app.auth_subjects
                     where user_id = %s::uuid
                  ) as onboarding_state,
                  (
                    select count(*)::int
                      from app.course_enrollments
                     where user_id = %s::uuid
                  ) as course_enrollments,
                  (
                    select count(*)::int
                      from app.acquisition_intents
                     where user_id = %s::uuid
                  ) as acquisition_intents,
                  (
                    select count(*)::int
                      from app.checkout_attempts
                     where user_id = %s::uuid
                  ) as checkout_attempts,
                  (
                    select count(*)::int
                      from app.orders
                     where user_id = %s::uuid
                  ) as orders
                """,
                (user_id, user_id, user_id, user_id, user_id),
            )
            row = await cur.fetchone()
    assert row is not None
    return {
        "onboarding_state": str(row[0]),
        "course_enrollments": int(row[1]),
        "acquisition_intents": int(row[2]),
        "checkout_attempts": int(row[3]),
        "orders": int(row[4]),
    }


@pytest.mark.parametrize("onboarding_state", ["welcome_pending", "completed"])
async def test_saved_profile_can_read_projection_without_app_entry(
    async_client,
    monkeypatch,
    onboarding_state,
) -> None:
    captured = await _install_projection_fakes(
        monkeypatch,
        course_rows=[
            _course_row(1),
            _course_row(2, required_enrollment_source="purchase"),
        ],
    )

    async def fake_get_current_user() -> dict[str, object]:
        return {
            "id": str(_uuid(77)),
            "email": "welcome-pending@example.com",
            "onboarding_state": onboarding_state,
            "role": "learner",
        }

    async def fail_require_app_entry() -> dict[str, object]:
        raise AssertionError("WelcomePage projection must not require AppEntryUser")

    app.dependency_overrides[auth.get_current_user] = fake_get_current_user
    app.dependency_overrides[auth.require_app_entry] = fail_require_app_entry
    try:
        response = await async_client.get("/auth/onboarding/welcome-page")
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)
        app.dependency_overrides.pop(auth.require_app_entry, None)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["schema_version"] == service.PROJECTION_VERSION
    assert payload["intro_courses"]["state"] == "available"
    assert [item["slug"] for item in payload["intro_courses"]["items"]] == [
        "intro-course-1"
    ]
    assert captured["course_kwargs"]["required_enrollment_source"] == "intro"
    assert captured["special_offer_limit"] == 1


async def test_unauthenticated_users_cannot_read_projection(
    async_client,
    monkeypatch,
) -> None:
    async def fail_projection(**kwargs):
        del kwargs
        raise AssertionError("Projection should not run without authentication")

    monkeypatch.setattr(
        service,
        "read_welcome_page_projection",
        fail_projection,
        raising=True,
    )

    response = await async_client.get("/auth/onboarding/welcome-page")

    assert response.status_code == 401


async def test_projection_read_has_no_onboarding_enrollment_acquisition_or_checkout_side_effects(
    async_client,
    monkeypatch,
) -> None:
    user = await _create_completed_profile_user(async_client)
    await _install_projection_fakes(
        monkeypatch,
        course_rows=[_course_row(1)],
        feed=_discovery_feed([]),
    )
    before = await _side_effect_counts(user["user_id"])

    response = await async_client.get(
        "/auth/onboarding/welcome-page",
        headers=auth_header(user["access_token"]),
    )

    assert response.status_code == 200, response.text
    after = await _side_effect_counts(user["user_id"])
    assert after == before
    assert after["onboarding_state"] == "completed"


async def test_intro_course_items_are_intro_display_candidates_only(
    monkeypatch,
) -> None:
    await _install_projection_fakes(
        monkeypatch,
        course_rows=[
            _course_row(1, required_enrollment_source="purchase"),
            _course_row(2, required_enrollment_source="intro"),
        ],
        feed=_discovery_feed([]),
    )

    projection = await service.read_welcome_page_projection(
        current_user={"id": str(_uuid(1)), "onboarding_state": "completed"},
    )

    assert projection.intro_courses.state == "available"
    assert [item.slug for item in projection.intro_courses.items] == [
        "intro-course-2"
    ]
    intro_item = projection.intro_courses.items[0]
    assert intro_item.badge_label == "Introduktion"
    assert intro_item.cta.type == "open_intro_course"
    assert intro_item.cta.destination_path == "/course/intro-course-2"


async def test_special_offer_card_is_null_or_backend_authorized_only(
    monkeypatch,
) -> None:
    await _install_projection_fakes(
        monkeypatch,
        course_rows=[],
        feed=_discovery_feed([_special_offer_item(ready_for_discovery=False)]),
    )
    unavailable_projection = await service.read_welcome_page_projection(
        current_user={"id": str(_uuid(1)), "onboarding_state": "completed"},
    )
    assert unavailable_projection.special_offer is None

    await _install_projection_fakes(
        monkeypatch,
        course_rows=[],
        feed=_discovery_feed([_special_offer_item(ready_for_discovery=True)]),
    )
    available_projection = await service.read_welcome_page_projection(
        current_user={"id": str(_uuid(1)), "onboarding_state": "completed"},
    )

    assert available_projection.special_offer is not None
    assert available_projection.special_offer.title == "Komplett utbildning"
    assert available_projection.special_offer.formatted_price == "4 490 kr"
    assert available_projection.special_offer.cta.type == "open_special_offer"
    assert (
        available_projection.special_offer.cta.destination_path
        == f"/offers/{available_projection.special_offer.special_offer_id}"
    )


async def test_projection_has_no_runtime_guarantee_fields_or_old_copy(
    monkeypatch,
) -> None:
    await _install_projection_fakes(
        monkeypatch,
        course_rows=[_course_row(1)],
        feed=_discovery_feed([_special_offer_item()]),
    )

    projection = await service.read_welcome_page_projection(
        current_user={"id": str(_uuid(1)), "onboarding_state": "completed"},
    )
    payload = projection.model_dump(mode="json")
    serialized = json.dumps(payload, ensure_ascii=False)
    assert projection.text.membership_value_cards == []
    assert projection.text.continue_cta == "Utforska Aveli"
    assert "få alla introduktionskurser släppta direkt" not in serialized
    assert "Du kan bläddra bland introduktionskurserna nu" not in serialized
    assert not {
        "intro_courses_per_year",
        "courses_per_year",
        "monthly_intro_course_count",
        "monthly_course_count",
        "weekly_lesson_count",
        "weekly_exercise_count",
        "release_interval_days",
        "publication_guarantee",
    } & _walk_keys(payload)
