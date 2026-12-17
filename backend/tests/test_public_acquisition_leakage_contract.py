from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from app import auth as auth_module
from app import schemas
from app.auth import require_app_entry
from app.main import app as fastapi_app
from app.routes import courses as courses_routes
from app.routes import discovery as discovery_routes

pytestmark = pytest.mark.anyio("asyncio")


OFFER_ID = UUID("00000000-0000-0000-0000-000000000101")
COURSE_ID = UUID("00000000-0000-0000-0000-000000000201")
COURSE_TWO_ID = UUID("00000000-0000-0000-0000-000000000202")
LESSON_ID = UUID("00000000-0000-0000-0000-000000000301")
TEACHER_ID = UUID("00000000-0000-0000-0000-000000000401")
OTHER_TEACHER_ID = UUID("00000000-0000-0000-0000-000000000402")
AUTH_TEACHER_ID = UUID("00000000-0000-0000-0000-000000000901")
FAMILY_ID = UUID("00000000-0000-0000-0000-000000000501")
COVER_ID = UUID("00000000-0000-0000-0000-000000000601")
OFFER_IMAGE_ID = UUID("00000000-0000-0000-0000-000000000701")

_FORBIDDEN_PUBLIC_KEYS = {
    "content_document",
    "content_markdown",
    "lesson_body",
    "body",
    "exercise_body",
    "playback_url",
    "hls_url",
    "playlist_url",
    "signed_url",
    "download_url",
    "attachment_url",
    "storage_path",
    "object_key",
    "lesson_media_id",
    "private_notes",
    "admin_notes",
    "teacher_email",
    "image_lineage",
    "package_description_lineage",
    "source_art_generation_id",
    "content_hash",
    "cover_content_hash",
    "generation_id",
    "input_hash",
    "prompt_template_hash",
    "generated_text_hash",
    "active_output_id",
    "active_media_asset_id",
    "active_source_art_generation_id",
    "active_source_art_input_hash",
    "active_output_source_art_generation_id",
}
_FORBIDDEN_URL_MARKERS = (
    "/api/media/hls/",
    ".m3u8",
    "playlist",
    "signed",
    "signature=",
    "token=",
    "x-amz-",
    "download",
    "attachment",
    "lesson-media",
    "lesson_media",
)


def _allowed_public_media_field(path: tuple[str, ...], key: str) -> bool:
    return key in {"media_id", "resolved_url"} and bool(
        path and path[-1] in {"cover", "image"}
    )


def _assert_public_payload_safe(payload: Any, path: tuple[str, ...] = ()) -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            normalized_key = str(key)
            if (
                normalized_key in _FORBIDDEN_PUBLIC_KEYS
                and not _allowed_public_media_field(path, normalized_key)
            ):
                dotted = ".".join((*path, normalized_key))
                raise AssertionError(f"public payload leaked forbidden field {dotted}")
            if normalized_key == "media_id" and not _allowed_public_media_field(
                path,
                normalized_key,
            ):
                dotted = ".".join((*path, normalized_key))
                raise AssertionError(f"public payload leaked playable media id {dotted}")
            _assert_public_payload_safe(value, (*path, normalized_key))
        return
    if isinstance(payload, list):
        for index, value in enumerate(payload):
            _assert_public_payload_safe(value, (*path, str(index)))
        return
    if isinstance(payload, str):
        lowered = payload.lower()
        for marker in _FORBIDDEN_URL_MARKERS:
            if marker in lowered:
                dotted = ".".join(path)
                raise AssertionError(f"public payload leaked protected URL at {dotted}")


def _course_summary(
    course_id: UUID = COURSE_ID,
    *,
    teacher_id: UUID = TEACHER_ID,
    title: str = "Public Course",
) -> schemas.CourseListItem:
    return schemas.CourseListItem(
        id=course_id,
        slug=f"course-{course_id.int}",
        title=title,
        teacher=schemas.CourseTeacher(
            user_id=teacher_id,
            display_name="Aveli Teacher",
        ),
        family=schemas.CourseFamilyRef(id=FAMILY_ID, name="Aveli Journey"),
        course_group_id=FAMILY_ID,
        group_position=1,
        cover_media_id=COVER_ID,
        cover=schemas.CourseCoverMedia(
            media_id=COVER_ID,
            state="ready",
            resolved_url="https://assets.test/public-course-cover.jpg",
        ),
        price_amount_cents=19900,
        drip_enabled=False,
        drip_interval_days=None,
        required_enrollment_source="purchase",
        enrollable=True,
        purchasable=True,
        description="A public course preview description.",
    )


def _placement(surface: schemas.DiscoverySurface) -> schemas.DiscoveryPlacementMetadata:
    return schemas.DiscoveryPlacementMetadata(
        surface=surface,
        position=0,
        item_key=f"special_offer:{OFFER_ID}",
        item_type="special_offer",
        algorithm_version="test_public_contract_v1",
        density_policy_version="test_density_v1",
        candidate_set_hash="public-contract-hash",
    )


def _special_offer_item(
    surface: schemas.DiscoverySurface = "aveli_journey",
) -> schemas.SpecialOfferDiscoveryItem:
    return schemas.SpecialOfferDiscoveryItem(
        id=OFFER_ID,
        product_title="Public Special Offer",
        product_tagline="A guided journey",
        package_description="Public package preview copy.",
        teacher=schemas.SpecialOfferTeacherSummary(
            teacher_id=TEACHER_ID,
            display_name="Aveli Teacher",
        ),
        image=schemas.SpecialOfferDiscoveryImage(
            media_id=OFFER_IMAGE_ID,
            state="ready",
            resolved_url="https://assets.test/public-special-offer.jpg",
            compositor_version="landscape_luxury_hybrid_v1",
            output_width=1600,
            output_height=1000,
            aspect_ratio=1.6,
        ),
        included_course_count=1,
        included_courses=[
            schemas.SpecialOfferIncludedCoursePreview(
                course_id=COURSE_ID,
                slug="public-course",
                title="Public Course",
                description="Backend-owned public course description.",
                position=1,
                group_position=1,
                lesson_count=9,
                exercise_count=4,
                cover_media_id=COVER_ID,
                cover=schemas.CourseCoverMedia(
                    media_id=COVER_ID,
                    state="ready",
                    resolved_url="https://assets.test/public-course-cover.jpg",
                ),
            )
        ],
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
            ready_for_discovery=True,
        ),
        checkout_ready=True,
        checkout_available=True,
        cta=schemas.DiscoveryCTAProjection(
            type="view_package",
            text_id="discovery.special_offer.cta.view_package",
            enabled=True,
            action={"type": "special_offer_package", "special_offer_id": str(OFFER_ID)},
            reason_code=None,
        ),
        access=schemas.DiscoveryAccessProjection(
            state="package_preview_available",
            reason_code=None,
        ),
        placement=_placement(surface),
    )


def _feed(surface: schemas.DiscoveryFeedSurface) -> schemas.DiscoveryFeedResponse:
    return schemas.DiscoveryFeedResponse(
        surface=surface,
        items=[
            schemas.DiscoveryCourseItem(
                course=_course_summary(),
                cta=schemas.DiscoveryCTAProjection(
                    type="view_course",
                    text_id="discovery.course.cta.view",
                    enabled=True,
                    action={"type": "course", "slug": "public-course"},
                    reason_code=None,
                ),
                access=schemas.DiscoveryAccessProjection(
                    state="course_available",
                    reason_code=None,
                ),
                placement=schemas.DiscoveryPlacementMetadata(
                    surface=surface,
                    position=0,
                    item_key=f"course:{COURSE_ID}",
                    item_type="course",
                    algorithm_version="test_public_contract_v1",
                    density_policy_version="test_density_v1",
                    candidate_set_hash="public-contract-hash",
                ),
            ),
            _special_offer_item(surface),
        ],
        metadata=schemas.DiscoveryFeedMetadata(
            surface=surface,
            item_count=2,
            course_count=1,
            special_offer_count=1,
            algorithm_version="test_public_contract_v1",
            density_policy_version="test_density_v1",
            candidate_set_hash="public-contract-hash",
        ),
    )


def _course_detail() -> schemas.CourseDetailResponse:
    summary = _course_summary()
    return schemas.CourseDetailResponse(
        course=schemas.Course(
            id=summary.id,
            slug=summary.slug,
            title=summary.title,
            teacher=summary.teacher,
            family=summary.family,
            course_group_id=summary.course_group_id,
            group_position=summary.group_position,
            cover_media_id=summary.cover_media_id,
            cover=summary.cover,
            price_amount_cents=summary.price_amount_cents,
            drip_enabled=summary.drip_enabled,
            drip_interval_days=summary.drip_interval_days,
            required_enrollment_source=summary.required_enrollment_source,
            enrollable=summary.enrollable,
            purchasable=summary.purchasable,
        ),
        lessons=[
            schemas.LessonStructureItem(
                id=LESSON_ID,
                lesson_title="Public lesson title",
                position=1,
            )
        ],
        description="A public course detail description.",
    )


def _entry_view() -> schemas.CourseEntryViewResponse:
    return schemas.CourseEntryViewResponse(
        course=schemas.CourseEntryCourse(
            id=COURSE_ID,
            slug="public-course",
            title="Public Course",
            description="A public entry-view description.",
            cover=schemas.CourseEntryCover(
                url="https://assets.test/public-course-entry-cover.jpg",
                alt="Public Course",
            ),
            required_enrollment_source="purchase",
            is_premium=True,
            price_amount_cents=19900,
            price_currency="sek",
            formatted_price="199 kr",
            sellable=True,
        ),
        lessons=[
            schemas.CourseEntryLessonShell(
                id=LESSON_ID,
                lesson_title="Public lesson title",
                position=1,
                availability=schemas.CourseEntryLessonAvailability(
                    state="locked",
                    can_open=False,
                    reason_code="not_enrolled",
                    reason_text=None,
                    next_unlock_at=None,
                ),
                progression=schemas.CourseEntryLessonProgression(
                    state="upcoming",
                    completed_at=None,
                    is_next_recommended=False,
                    is_optional=False,
                ),
            )
        ],
        access=schemas.CourseEntryAccess(
            is_enrolled=False,
            is_in_drip=False,
            is_in_any_intro_drip=False,
            can_enroll=False,
            can_purchase=True,
        ),
        cta=schemas.CourseEntryCTA(
            type="buy",
            label="course.cta.buy",
            enabled=True,
            action={"type": "checkout"},
        ),
        pricing=schemas.CourseEntryPricing(
            price_amount_cents=19900,
            price_currency="sek",
            formatted_price="199 kr",
            sellable=True,
        ),
        next_recommended_lesson=None,
    )


async def test_anonymous_aveli_journey_feed_omits_protected_material(
    async_client,
    monkeypatch,
) -> None:
    async def fake_read_typed_discovery_feed(**kwargs):
        assert kwargs["surface"] == "aveli_journey"
        assert kwargs.get("teacher_id") is None
        return _feed("aveli_journey")

    monkeypatch.setattr(
        discovery_routes.discovery_projection_service,
        "read_typed_discovery_feed",
        fake_read_typed_discovery_feed,
    )

    response = await async_client.get("/api/discovery/feed?surface=aveli_journey")

    assert response.status_code == 200
    _assert_public_payload_safe(response.json())


async def test_anonymous_featured_packages_omit_protected_material(
    async_client,
    monkeypatch,
) -> None:
    async def fake_read_course_catalog_featured_packages(**kwargs):
        assert kwargs.get("teacher_id") is None
        return schemas.DiscoveryFeedResponse(
            surface="course_catalog",
            items=[_special_offer_item("course_catalog")],
            metadata=schemas.DiscoveryFeedMetadata(
                surface="course_catalog",
                item_count=1,
                course_count=0,
                special_offer_count=1,
                algorithm_version="test_public_contract_v1",
                density_policy_version="test_density_v1",
                candidate_set_hash="public-contract-hash",
            ),
        )

    monkeypatch.setattr(
        discovery_routes.discovery_projection_service,
        "read_course_catalog_featured_packages",
        fake_read_course_catalog_featured_packages,
    )

    response = await async_client.get(
        "/api/discovery/course-catalog/featured-packages",
    )

    assert response.status_code == 200
    _assert_public_payload_safe(response.json())


async def test_anonymous_special_offer_package_view_omits_protected_material(
    async_client,
    monkeypatch,
) -> None:
    async def fake_read_special_offer_package_view(
        special_offer_id, current_user=None, closed_view=False
    ):
        assert str(special_offer_id) == str(OFFER_ID)
        assert current_user is None
        assert closed_view is True
        return schemas.SpecialOfferPackageViewResponse(
            item=_special_offer_item("package_view"),
            metadata=schemas.SpecialOfferPackageViewMetadata(
                projection_version="special_offer_package_view_v1",
                projection_hash="public-contract-hash",
            ),
            structure_visibility="public_named",
            courses=[
                schemas.SpecialOfferPackageStructureCourse(
                    course_position=1,
                    course_title="Public Course",
                    lessons=[
                        schemas.SpecialOfferPackageStructureLesson(
                            position=1,
                            label="Introduktion",
                            exercises=[
                                schemas.SpecialOfferPackageStructureExercise(
                                    position=1,
                                    label="Beskyddscirkel",
                                )
                            ],
                        )
                    ],
                )
            ],
            included_lesson_count=9,
            included_exercise_count=4,
            total_duration_seconds=None,
        )

    monkeypatch.setattr(
        discovery_routes.discovery_projection_service,
        "read_special_offer_package_view",
        fake_read_special_offer_package_view,
    )

    response = await async_client.get(f"/api/special-offers/{OFFER_ID}/package-view")

    assert response.status_code == 200
    payload = response.json()
    _assert_public_payload_safe(payload)
    assert payload["included_lesson_count"] == 9
    assert payload["included_exercise_count"] == 4
    assert payload["total_duration_seconds"] is None
    assert payload["structure_visibility"] == "public_named"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["courses"][0]["lessons"][0]["exercises"][0]["label"] == (
        "Beskyddscirkel"
    )
    assert "lesson_overview" not in payload
    assert "lesson_title" not in str(payload).lower()
    assert "lesson_id" not in str(payload).lower()
    assert "lesson_position" not in str(payload).lower()
    assert "exercise_title" not in str(payload).lower()
    assert "exercise_id" not in str(payload).lower()


async def test_anonymous_public_course_surfaces_omit_protected_material(
    async_client,
    monkeypatch,
) -> None:
    async def fake_list_public_courses(**kwargs):
        del kwargs
        return [_course_summary().model_dump()]

    async def fake_attach_course_cover_read_contract(rows, conn=None):
        del rows, conn

    async def fake_read_course_detail(*, slug=None, course_id=None):
        assert slug == "public-course" or course_id == str(COURSE_ID)
        return _course_detail()

    async def fake_read_course_entry_view_surface(course_id_or_slug, current=None):
        assert course_id_or_slug in {"public-course", str(COURSE_ID)}
        assert current is None
        return _entry_view()

    monkeypatch.setattr(
        courses_routes.courses_service,
        "list_public_courses",
        fake_list_public_courses,
    )
    monkeypatch.setattr(
        courses_routes.courses_service,
        "attach_course_cover_read_contract",
        fake_attach_course_cover_read_contract,
    )
    monkeypatch.setattr(
        courses_routes.courses_read_service,
        "read_course_detail",
        fake_read_course_detail,
    )
    monkeypatch.setattr(
        courses_routes.courses_service,
        "read_course_entry_view_surface",
        fake_read_course_entry_view_surface,
    )

    for path in (
        "/courses",
        "/courses/by-slug/public-course",
        f"/courses/{COURSE_ID}",
        "/courses/public-course/entry-view",
        f"/courses/{COURSE_ID}/entry-view",
    ):
        response = await async_client.get(path)
        assert response.status_code == 200, response.text
        _assert_public_payload_safe(response.json())


async def test_authenticated_teacher_without_authored_courses_public_discovery_remains_global(
    async_client,
    monkeypatch,
) -> None:
    optional_user_calls = 0
    course_teacher_scopes: list[str | None] = []
    feed_teacher_scopes: list[tuple[str, str | None]] = []
    featured_package_scopes: list[str | None] = []

    async def fake_optional_user():
        nonlocal optional_user_calls
        optional_user_calls += 1
        return {"id": str(AUTH_TEACHER_ID), "role": "teacher"}

    async def fake_list_public_courses(**kwargs):
        course_teacher_scopes.append(kwargs.get("teacher_id"))
        return [
            _course_summary(title="Global Course One").model_dump(),
            _course_summary(
                COURSE_TWO_ID,
                teacher_id=OTHER_TEACHER_ID,
                title="Global Course Two",
            ).model_dump(),
        ]

    async def fake_attach_course_cover_read_contract(rows, conn=None):
        del rows, conn

    async def fake_read_typed_discovery_feed(**kwargs):
        feed_teacher_scopes.append(
            (str(kwargs["surface"]), kwargs.get("teacher_id")),
        )
        return _feed(kwargs["surface"])

    async def fake_read_course_catalog_featured_packages(**kwargs):
        featured_package_scopes.append(kwargs.get("teacher_id"))
        return schemas.DiscoveryFeedResponse(
            surface="course_catalog",
            items=[_special_offer_item("course_catalog")],
            metadata=schemas.DiscoveryFeedMetadata(
                surface="course_catalog",
                item_count=1,
                course_count=0,
                special_offer_count=1,
                algorithm_version="test_public_contract_v1",
                density_policy_version="test_density_v1",
                candidate_set_hash="public-contract-hash",
            ),
        )

    fastapi_app.dependency_overrides[auth_module.get_optional_user] = fake_optional_user
    monkeypatch.setattr(
        courses_routes.courses_service,
        "list_public_courses",
        fake_list_public_courses,
    )
    monkeypatch.setattr(
        courses_routes.courses_service,
        "attach_course_cover_read_contract",
        fake_attach_course_cover_read_contract,
    )
    monkeypatch.setattr(
        discovery_routes.discovery_projection_service,
        "read_typed_discovery_feed",
        fake_read_typed_discovery_feed,
    )
    monkeypatch.setattr(
        discovery_routes.discovery_projection_service,
        "read_course_catalog_featured_packages",
        fake_read_course_catalog_featured_packages,
    )

    try:
        headers = {"Authorization": "Bearer teacher-token"}
        courses_response = await async_client.get("/courses", headers=headers)
        home_response = await async_client.get(
            "/api/discovery/feed?surface=home",
            headers=headers,
        )
        catalog_response = await async_client.get(
            "/api/discovery/feed?surface=course_catalog",
            headers=headers,
        )
        journey_response = await async_client.get(
            "/api/discovery/feed?surface=aveli_journey",
            headers=headers,
        )
        featured_packages_response = await async_client.get(
            "/api/discovery/course-catalog/featured-packages",
            headers=headers,
        )
    finally:
        fastapi_app.dependency_overrides.pop(auth_module.get_optional_user, None)

    assert courses_response.status_code == 200, courses_response.text
    assert home_response.status_code == 200, home_response.text
    assert catalog_response.status_code == 200, catalog_response.text
    assert journey_response.status_code == 200, journey_response.text
    assert (
        featured_packages_response.status_code == 200
    ), featured_packages_response.text
    assert [item["title"] for item in courses_response.json()["items"]] == [
        "Global Course One",
        "Global Course Two",
    ]
    assert course_teacher_scopes == [None]
    assert feed_teacher_scopes == [
        ("home", None),
        ("course_catalog", None),
        ("aveli_journey", None),
    ]
    assert featured_package_scopes == [None]
    assert optional_user_calls == 0
    _assert_public_payload_safe(courses_response.json())
    _assert_public_payload_safe(home_response.json())
    _assert_public_payload_safe(catalog_response.json())
    _assert_public_payload_safe(journey_response.json())
    _assert_public_payload_safe(featured_packages_response.json())


async def test_authenticated_teacher_with_authored_course_list_remains_global(
    async_client,
    monkeypatch,
) -> None:
    optional_user_calls = 0
    course_teacher_scopes: list[str | None] = []

    async def fake_optional_user():
        nonlocal optional_user_calls
        optional_user_calls += 1
        return {"id": str(TEACHER_ID), "role": "teacher"}

    async def fake_list_public_courses(**kwargs):
        course_teacher_scopes.append(kwargs.get("teacher_id"))
        return [
            _course_summary(title="Own Public Course").model_dump(),
            _course_summary(
                COURSE_TWO_ID,
                teacher_id=OTHER_TEACHER_ID,
                title="Other Teacher Public Course",
            ).model_dump(),
        ]

    async def fake_attach_course_cover_read_contract(rows, conn=None):
        del rows, conn

    fastapi_app.dependency_overrides[auth_module.get_optional_user] = fake_optional_user
    monkeypatch.setattr(
        courses_routes.courses_service,
        "list_public_courses",
        fake_list_public_courses,
    )
    monkeypatch.setattr(
        courses_routes.courses_service,
        "attach_course_cover_read_contract",
        fake_attach_course_cover_read_contract,
    )

    try:
        response = await async_client.get(
            "/courses",
            headers={"Authorization": "Bearer teacher-token"},
        )
    finally:
        fastapi_app.dependency_overrides.pop(auth_module.get_optional_user, None)

    assert response.status_code == 200, response.text
    assert [item["title"] for item in response.json()["items"]] == [
        "Own Public Course",
        "Other Teacher Public Course",
    ]
    assert course_teacher_scopes == [None]
    assert optional_user_calls == 0
    _assert_public_payload_safe(response.json())


async def test_protected_lesson_detail_requires_auth_before_material(
    async_client,
) -> None:
    response = await async_client.get(f"/courses/lessons/{LESSON_ID}")

    assert response.status_code in {401, 403}
    _assert_public_payload_safe(response.json())


async def test_non_entitled_user_lesson_detail_denies_without_media_urls(
    async_client,
    monkeypatch,
) -> None:
    async def fake_app_entry_user():
        return {
            "id": str(UUID("00000000-0000-0000-0000-000000000901")),
            "email": "learner@example.test",
            "onboarding_state": "completed",
            "role": "learner",
            "display_name": "Learner",
        }

    async def fake_read_lesson_view_surface(*args, **kwargs):
        del args, kwargs
        raise PermissionError("not entitled")

    fastapi_app.dependency_overrides[require_app_entry] = fake_app_entry_user
    monkeypatch.setattr(
        courses_routes.courses_service,
        "read_lesson_view_surface",
        fake_read_lesson_view_surface,
    )
    try:
        response = await async_client.get(f"/courses/lessons/{LESSON_ID}")
    finally:
        fastapi_app.dependency_overrides.pop(require_app_entry, None)

    assert response.status_code == 403
    _assert_public_payload_safe(response.json())
