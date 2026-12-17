from __future__ import annotations

from uuid import UUID

import pytest
from fastapi import HTTPException

from app import schemas
from app.repositories import teacher_identities as teacher_identities_repo
from app.services import teacher_identity_service as service

pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "11111111-1111-1111-1111-111111111111"
BLOCK_ID = "22222222-2222-2222-2222-222222222222"
MEDIA_ASSET_ID = "33333333-3333-3333-3333-333333333333"
COURSE_ID = "44444444-4444-4444-4444-444444444444"
FAMILY_ID = "55555555-5555-5555-5555-555555555555"
OFFER_ID = "66666666-6666-6666-6666-666666666666"


class _FakeStorage:
    def public_url(self, path: str) -> str:
        return f"https://media.test/{path}"


def _identity_row() -> dict[str, object]:
    return {
        "teacher_id": TEACHER_ID,
        "short_bio": "Kort trygg bio.",
        "published": True,
        "display_name": "Aveli Teacher",
        "avatar_media_id": None,
        "profile_bio": "Legacy profile bio",
    }


def _course_row() -> dict[str, object]:
    return {
        "id": UUID(COURSE_ID),
        "slug": "teacher-course",
        "title": "Teacher Course",
        "description": "Public course description.",
        "teacher": {"user_id": TEACHER_ID, "display_name": "Aveli Teacher"},
        "family": {"id": UUID(FAMILY_ID), "name": "Family"},
        "course_group_id": UUID(FAMILY_ID),
        "group_position": 1,
        "cover_media_id": None,
        "cover": None,
        "price_amount_cents": None,
        "drip_enabled": False,
        "drip_interval_days": None,
        "required_enrollment_source": "purchase",
        "enrollable": False,
        "purchasable": True,
    }


def _offer_item() -> schemas.SpecialOfferDiscoveryItem:
    return schemas.SpecialOfferDiscoveryItem(
        id=UUID(OFFER_ID),
        product_title="Special Offer",
        product_tagline=None,
        package_description="Public package description.",
        formatted_price="499 kr",
        teacher=None,
        image=None,
        included_course_count=0,
        included_courses=[],
        readiness=schemas.SpecialOfferDiscoveryReadiness(
            lifecycle_status="active",
            product_title_ready=True,
            product_description_ready=True,
            product_surface_ready_for_discovery=True,
            image_current=False,
            image_blocked_reason=None,
            prepared=True,
            sellable=True,
            checkout_ready=True,
            checkout_available=False,
            commerce_status=None,
            blocked_reason=None,
            ready_for_discovery=True,
        ),
        checkout_ready=True,
        checkout_available=False,
        cta=schemas.DiscoveryCTAProjection(
            type="view_package",
            text_id="discovery.special_offer.cta.view_package",
            enabled=True,
            action=None,
        ),
        access=schemas.DiscoveryAccessProjection(
            state="package_preview_available",
            reason_code=None,
        ),
        placement=schemas.DiscoveryPlacementMetadata(
            surface="course_catalog",
            item_type="special_offer",
            item_key=f"special_offer:{OFFER_ID}",
            position=0,
            algorithm_version="course_catalog_featured_packages_v1",
            density_policy_version="bounded_special_offer_density_v1",
            candidate_set_hash="hash",
        ),
    )


async def _install_projection_fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_profile_projection(row: dict):
        return {
            "user_id": row["teacher_id"],
            "display_name": row["display_name"],
            "photo_url": "https://media.test/avatar.jpg",
        }

    async def fake_list_public_courses(**kwargs):
        assert kwargs["teacher_id"] == TEACHER_ID
        return [_course_row()]

    async def fake_featured_packages(**kwargs):
        assert kwargs["teacher_id"] == TEACHER_ID
        return schemas.DiscoveryFeedResponse(
            surface="course_catalog",
            items=[_offer_item()],
            metadata=schemas.DiscoveryFeedMetadata(
                surface="course_catalog",
                item_count=1,
                course_count=0,
                special_offer_count=1,
                algorithm_version="course_catalog_featured_packages_v1",
                density_policy_version="bounded_special_offer_density_v1",
                candidate_set_hash="hash",
            ),
        )

    monkeypatch.setattr(
        service.teacher_identities_repo,
        "get_public_identity",
        lambda teacher_id: _async_value(_identity_row()),
    )
    monkeypatch.setattr(
        service.teacher_identities_repo,
        "list_blocks",
        lambda teacher_id: _async_value(
            [
                {
                    "id": BLOCK_ID,
                    "teacher_id": TEACHER_ID,
                    "position": 1,
                    "block_type": "text",
                    "title": "Min väg",
                    "body": "Public teacher story.",
                    "caption": None,
                    "media_asset_id": None,
                    "asset_state": None,
                    "runtime_media_type": None,
                    "runtime_state": None,
                    "playback_object_path": None,
                    "playback_format": None,
                },
                {
                    "id": "77777777-7777-7777-7777-777777777777",
                    "teacher_id": TEACHER_ID,
                    "position": 2,
                    "block_type": "image",
                    "title": "Diplom",
                    "body": None,
                    "caption": "Public caption",
                    "media_asset_id": MEDIA_ASSET_ID,
                    "asset_state": "ready",
                    "runtime_media_type": "image",
                    "runtime_state": "ready",
                    "playback_object_path": "teacher-identity/image.jpg",
                    "playback_format": "jpg",
                },
            ]
        ),
    )
    monkeypatch.setattr(service, "profile_projection_with_avatar", fake_profile_projection)
    monkeypatch.setattr(service.courses_service, "list_public_courses", fake_list_public_courses)
    monkeypatch.setattr(
        service.storage_service,
        "get_storage_service",
        lambda bucket: _FakeStorage(),
    )
    from app.services import discovery_projection_service

    monkeypatch.setattr(
        discovery_projection_service,
        "read_course_catalog_featured_packages",
        fake_featured_packages,
    )


async def _async_value(value):
    return value


async def test_public_teacher_identity_projection_exposes_public_blocks_only(monkeypatch):
    await _install_projection_fakes(monkeypatch)

    response = await service.read_public_teacher_identity(TEACHER_ID)

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["teacher"] == {
        "teacher_id": TEACHER_ID,
        "display_name": "Aveli Teacher",
        "profile_image_url": "https://media.test/avatar.jpg",
        "short_bio": "Kort trygg bio.",
        "profile_path": f"/teacher/profile/{TEACHER_ID}",
    }
    assert payload["blocks"] == [
        {"type": "text", "title": "Min väg", "body": "Public teacher story."},
        {
            "type": "image",
            "title": "Diplom",
            "caption": "Public caption",
            "media": {
                "media_type": "image",
                "state": "ready",
                "resolved_url": "https://media.test/teacher-identity/image.jpg",
            },
        },
    ]
    rendered = str(payload)
    assert "media_asset_id" not in rendered
    assert MEDIA_ASSET_ID not in rendered
    assert BLOCK_ID not in rendered
    assert "lesson_id" not in rendered
    assert "exercise_id" not in rendered
    assert "playback_object_path" not in rendered


async def test_media_block_requires_teacher_owned_media(monkeypatch):
    async def fake_ensure_identity(teacher_id: str):
        return _identity_row()

    async def fake_get_media(**kwargs):
        return None

    monkeypatch.setattr(service.teacher_identities_repo, "ensure_identity", fake_ensure_identity)
    monkeypatch.setattr(
        service.teacher_identities_repo,
        "get_teacher_identity_media_asset",
        fake_get_media,
    )

    with pytest.raises(HTTPException) as exc_info:
        await service.create_editor_block(
            teacher_id=TEACHER_ID,
            payload=schemas.TeacherIdentityBlockCreateRequest(
                type="image",
                media_asset_id=UUID(MEDIA_ASSET_ID),
            ),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.parametrize(
    ("row", "expected_reason"),
    [
        (
            {
                "auth_subject_exists": True,
                "role": "teacher",
                "profile_exists": True,
                "display_name": "Teacher",
                "teacher_identity_exists": False,
                "teacher_identity_published": False,
            },
            teacher_identities_repo.PUBLIC_IDENTITY_REFUSAL_IDENTITY_MISSING,
        ),
        (
            {
                "auth_subject_exists": True,
                "role": "teacher",
                "profile_exists": True,
                "display_name": "Teacher",
                "teacher_identity_exists": True,
                "teacher_identity_published": False,
            },
            teacher_identities_repo.PUBLIC_IDENTITY_REFUSAL_IDENTITY_UNPUBLISHED,
        ),
        (
            {
                "auth_subject_exists": True,
                "role": "learner",
                "profile_exists": True,
                "display_name": "Teacher",
                "teacher_identity_exists": True,
                "teacher_identity_published": True,
            },
            teacher_identities_repo.PUBLIC_IDENTITY_REFUSAL_ROLE_NOT_TEACHER,
        ),
        (
            {
                "auth_subject_exists": True,
                "role": "teacher",
                "profile_exists": False,
                "display_name": None,
                "teacher_identity_exists": True,
                "teacher_identity_published": True,
            },
            teacher_identities_repo.PUBLIC_IDENTITY_REFUSAL_PROFILE_MISSING,
        ),
        (
            {
                "auth_subject_exists": True,
                "role": "teacher",
                "profile_exists": True,
                "display_name": "   ",
                "teacher_identity_exists": True,
                "teacher_identity_published": True,
            },
            teacher_identities_repo.PUBLIC_IDENTITY_REFUSAL_DISPLAY_NAME_BLANK,
        ),
    ],
)
def test_public_identity_eligibility_refuses_ineligible_candidates(
    row,
    expected_reason,
):
    reasons = teacher_identities_repo.public_identity_refusal_reasons(row)

    assert expected_reason in reasons
    assert not teacher_identities_repo.public_identity_is_eligible(row)


def test_public_identity_eligibility_accepts_compact_projection_without_optional_content():
    row = {
        "auth_subject_exists": True,
        "role": "teacher",
        "profile_exists": True,
        "display_name": "Teacher",
        "teacher_identity_exists": True,
        "teacher_identity_published": True,
        "short_bio": "",
        "avatar_media_id": None,
        "public_course_count": 0,
    }

    assert teacher_identities_repo.public_identity_refusal_reasons(row) == []
    assert teacher_identities_repo.public_identity_is_eligible(row)


async def test_compact_teacher_identity_projection_uses_published_identity_rows(
    monkeypatch,
):
    async def fake_list_public_identities(*, limit: int, excluded_teacher_id):
        assert limit == 24
        assert excluded_teacher_id is None
        return [
            {
                "teacher_id": TEACHER_ID,
                "short_bio": "",
                "published": True,
                "display_name": "Aveli Teacher",
                "avatar_media_id": None,
                "profile_bio": "",
            }
        ]

    async def fake_profile_projection(row: dict):
        return {
            "user_id": row["teacher_id"],
            "display_name": row["display_name"],
            "photo_url": None,
        }

    async def fake_featured_media(teacher_ids):
        assert teacher_ids == [TEACHER_ID]
        return {}

    monkeypatch.setattr(
        service.teacher_identities_repo,
        "list_public_identities",
        fake_list_public_identities,
    )
    monkeypatch.setattr(
        service.teacher_identities_repo,
        "list_first_ready_image_block_media",
        fake_featured_media,
    )
    monkeypatch.setattr(service, "profile_projection_with_avatar", fake_profile_projection)

    projections = await service.list_compact_public_projections(limit=24)

    assert len(projections) == 1
    projection = projections[0]
    assert str(projection.teacher_id) == TEACHER_ID
    assert projection.display_name == "Aveli Teacher"
    assert projection.profile_image_url is None
    assert projection.featured_image_url is None
    assert projection.short_bio == ""


async def test_compact_teacher_identity_projection_resolves_featured_image_without_ids(
    monkeypatch,
):
    async def fake_list_public_identities(*, limit: int, excluded_teacher_id):
        assert limit == 24
        assert excluded_teacher_id is None
        return [_identity_row()]

    async def fake_featured_media(teacher_ids):
        assert teacher_ids == [TEACHER_ID]
        return {
            TEACHER_ID: {
                "teacher_id": TEACHER_ID,
                "playback_object_path": "teacher-identity/featured.jpg",
                "playback_format": "jpg",
                "media_asset_id": MEDIA_ASSET_ID,
            }
        }

    async def fake_profile_projection(row: dict):
        return {
            "user_id": row["teacher_id"],
            "display_name": row["display_name"],
            "photo_url": "https://media.test/avatar.jpg",
        }

    monkeypatch.setattr(
        service.teacher_identities_repo,
        "list_public_identities",
        fake_list_public_identities,
    )
    monkeypatch.setattr(
        service.teacher_identities_repo,
        "list_first_ready_image_block_media",
        fake_featured_media,
    )
    monkeypatch.setattr(service, "profile_projection_with_avatar", fake_profile_projection)
    monkeypatch.setattr(
        service.storage_service,
        "get_storage_service",
        lambda bucket: _FakeStorage(),
    )

    projections = await service.list_compact_public_projections(limit=24)

    payload = projections[0].model_dump(mode="json", exclude_none=True)
    assert payload["featured_image_url"] == (
        "https://media.test/teacher-identity/featured.jpg"
    )
    rendered = str(payload)
    assert "media_asset_id" not in rendered
    assert MEDIA_ASSET_ID not in rendered
    assert "playback_object_path" not in rendered
