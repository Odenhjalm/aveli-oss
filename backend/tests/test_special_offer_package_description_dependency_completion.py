from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import pytest

from app.routes import profiles as profile_routes
from app.routes import studio as studio_routes
from app.schemas import ProfileUpdate
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import (
    special_offer_course_dependency_guard as guard,
    special_offer_execution_service as execution_service,
    special_offers_service,
)


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = UUID("00000000-0000-0000-0000-000000000111")
OFFER_ID = UUID("00000000-0000-0000-0000-000000000222")
COURSE_ONE = UUID("00000000-0000-0000-0000-000000000301")
COURSE_TWO = UUID("00000000-0000-0000-0000-000000000302")
GENERATION_ID = "00000000-0000-0000-0000-000000000401"


def _offer(*, courses: list[UUID] | None = None) -> SpecialOfferRead:
    course_ids = courses or [COURSE_ONE, COURSE_TWO]
    return SpecialOfferRead(
        id=OFFER_ID,
        teacher_id=TEACHER_ID,
        price_amount_cents=1900,
        price_currency="sek",
        product_title="Vit Magi",
        product_description="Backendstyrt erbjudande.",
        product_tagline="Starta idag",
        state_hash="a" * 64,
        lifecycle_status="active",
        sellable=True,
        prepared_state_hash="a" * 64,
        courses=[
            SpecialOfferCourse(course_id=course_id, position=index)
            for index, course_id in enumerate(course_ids, start=1)
        ],
    )


def _confirmed_plan(*, surfaces: tuple[str, ...]) -> guard.SpecialOfferCourseDependencyPlan:
    return guard.SpecialOfferCourseDependencyPlan(
        affected_course_ids=(),
        mutation_kind="special_offer_execution_package_description_input_change",
        affected_offers=(
            {
                "special_offer_id": str(OFFER_ID),
                "title": "Vit Magi",
                "current_binding_generation_id": GENERATION_ID,
            },
        ),
        confirmation_plan_hash="c" * 64,
        confirmed=True,
        changed_input_surfaces=surfaces,
    )


# Read canonical package order from the courses table.
_CANONICAL_RANK = {str(COURSE_ONE): 1, str(COURSE_TWO): 2}


async def _fake_canonical_course_ids(db, course_ids):
    del db
    return sorted(
        (str(course_id) for course_id in course_ids),
        key=lambda course_id: _CANONICAL_RANK.get(course_id, 99),
    )


async def test_special_offer_course_ids_change_without_confirmation_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_get_offer(*args, **kwargs):
        return _offer(courses=[COURSE_ONE])

    async def fake_require_dependency(**kwargs):
        captured.update(kwargs)
        raise guard.SpecialOfferCourseDependencyError(
            {
                "error_code": guard.ERROR_CODE,
                "confirmation_plan_hash": "a" * 64,
                "changed_input_surfaces": kwargs["changed_input_surfaces"],
            }
        )

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        execution_service, "_canonical_course_ids", _fake_canonical_course_ids
    )
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )

    with pytest.raises(guard.SpecialOfferCourseDependencyError):
        await execution_service.update_special_offer_execution(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            course_ids=[COURSE_TWO],
        )

    assert captured["confirmation_hash"] is None
    assert captured["changed_input_surfaces"] == [
        "selected_course_set",
        "selected_course_order",
    ]


async def test_special_offer_course_ids_reorder_is_not_a_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = {"special_offer_id": str(OFFER_ID), "sellable": True}

    async def fake_get_offer(*args, **kwargs):
        return _offer(courses=[COURSE_ONE, COURSE_TWO])

    async def fail_require_dependency(**kwargs):
        raise AssertionError("a reorder of the same courses must not ask for confirmation")

    async def fake_state(*args, **kwargs):
        return sentinel

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        execution_service, "_canonical_course_ids", _fake_canonical_course_ids
    )
    monkeypatch.setattr(execution_service, "get_special_offer_execution_state", fake_state)
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fail_require_dependency,
    )

    state = await execution_service.update_special_offer_execution(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        course_ids=[COURSE_TWO, COURSE_ONE],
    )

    assert state is sentinel


async def test_special_offer_legacy_stored_order_heals_with_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_get_offer(*args, **kwargs):
        return _offer(courses=[COURSE_TWO, COURSE_ONE])

    async def fake_require_dependency(**kwargs):
        captured.update(kwargs)
        raise guard.SpecialOfferCourseDependencyError(
            {
                "error_code": guard.ERROR_CODE,
                "confirmation_plan_hash": "a" * 64,
                "changed_input_surfaces": kwargs["changed_input_surfaces"],
            }
        )

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        execution_service, "_canonical_course_ids", _fake_canonical_course_ids
    )
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )

    with pytest.raises(guard.SpecialOfferCourseDependencyError):
        await execution_service.update_special_offer_execution(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            course_ids=[COURSE_TWO, COURSE_ONE],
        )

    assert captured["confirmation_hash"] is None
    assert captured["changed_input_surfaces"] == ["selected_course_order"]
    assert captured["mutation_fingerprint"]["course_ids"] == [
        str(COURSE_ONE),
        str(COURSE_TWO),
    ]


async def test_special_offer_product_title_and_tagline_without_confirmation_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def fake_require_dependency(**kwargs):
        captured.update(kwargs)
        raise guard.SpecialOfferCourseDependencyError(
            {
                "error_code": guard.ERROR_CODE,
                "confirmation_plan_hash": "a" * 64,
                "changed_input_surfaces": kwargs["changed_input_surfaces"],
            }
        )

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )

    with pytest.raises(guard.SpecialOfferCourseDependencyError):
        await execution_service.update_special_offer_execution(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            product_title="Vitare Magi",
            product_tagline="Ny tagline",
        )

    assert captured["changed_input_surfaces"] == ["product_title", "product_tagline"]


async def test_confirmed_special_offer_input_change_mutates_and_unbinds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer(courses=[COURSE_ONE])

    async def fake_require_dependency(**kwargs):
        assert kwargs["confirmation_hash"] == "c" * 64
        return _confirmed_plan(
            surfaces=("selected_course_set", "selected_course_order", "product_title")
        )

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_owned(*args, **kwargs):
        events.append("owned")

    async def fake_validate(*args, **kwargs):
        events.append("validate")

    async def fake_replace(*args, **kwargs):
        events.append("replace_courses")

    async def fake_update_surface(*args, **kwargs):
        events.append("product_surface")

    async def fake_append(*args, **kwargs):
        plan = args[1]
        events.append("unbind")
        assert plan.changed_input_surfaces == (
            "selected_course_set",
            "selected_course_order",
            "product_title",
        )
        return [{"id": "event-1"}]

    async def fake_state(*args, **kwargs):
        return {"special_offer_id": str(OFFER_ID), "sellable": False}

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        execution_service, "_canonical_course_ids", _fake_canonical_course_ids
    )
    monkeypatch.setattr(execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(execution_service, "_require_owned_special_offer", fake_owned)
    monkeypatch.setattr(execution_service, "_validate_selected_courses", fake_validate)
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "replace_special_offer_courses",
        fake_replace,
    )
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "update_special_offer_product_surface",
        fake_update_surface,
    )
    monkeypatch.setattr(execution_service, "get_special_offer_execution_state", fake_state)
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "append_course_dependency_invalidation_events_to_connection",
        fake_append,
    )

    await execution_service.update_special_offer_execution(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        course_ids=[COURSE_ONE, COURSE_TWO],
        product_title="Vitare Magi",
        special_offer_dependency_confirmation_hash="c" * 64,
    )

    assert events == ["owned", "validate", "product_surface", "replace_courses", "unbind"]


async def test_unbind_failure_prevents_success_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def fake_require_dependency(**kwargs):
        return _confirmed_plan(surfaces=("product_title",))

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        try:
            yield object()
        except Exception:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    async def fake_noop(*args, **kwargs):
        return None

    async def fake_update_surface(*args, **kwargs):
        events.append("product_surface")

    async def fake_append(*args, **kwargs):
        raise RuntimeError("unbind failed")

    async def fail_state(*args, **kwargs):
        raise AssertionError("save must not report success when invalidation fails")

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(execution_service, "_require_owned_special_offer", fake_noop)
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "update_special_offer_product_surface",
        fake_update_surface,
    )
    monkeypatch.setattr(execution_service, "get_special_offer_execution_state", fail_state)
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "append_course_dependency_invalidation_events_to_connection",
        fake_append,
    )

    with pytest.raises(special_offers_service.SpecialOfferDomainError) as exc_info:
        await execution_service.update_special_offer_execution(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            product_title="Vitare Magi",
            special_offer_dependency_confirmation_hash="c" * 64,
        )
    assert exc_info.value.code == (
        "special_offer_package_description_invalidation_failed"
    )
    assert events == ["product_surface", "rollback"]


async def test_studio_route_invalidation_failure_surfaces_structured_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_append(*args, **kwargs):
        raise RuntimeError("unbind failed")

    monkeypatch.setattr(
        studio_routes.special_offer_course_dependency_guard,
        "append_course_dependency_invalidation_events",
        fake_append,
    )

    with pytest.raises(studio_routes.HTTPException) as exc_info:
        await studio_routes._append_special_offer_package_description_invalidation(
            _confirmed_plan(surfaces=("lesson_title",)),
            actor_subject_id=str(TEACHER_ID),
        )

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail["error_code"] == (
        "special_offer_package_description_invalidation_failed"
    )


async def test_profile_display_name_change_does_not_invalidate_special_offers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    now = datetime.now(timezone.utc)

    profiles = [
        {
            "user_id": TEACHER_ID,
            "email": "teacher@example.com",
            "display_name": "Gammalt namn",
            "bio": "Bio",
            "avatar_media_id": None,
            "created_at": now,
            "updated_at": now,
        },
        {
            "user_id": TEACHER_ID,
            "email": "teacher@example.com",
            "display_name": "Nytt namn",
            "bio": "Bio",
            "avatar_media_id": None,
            "created_at": now,
            "updated_at": now,
        },
    ]

    async def fake_get_profile(user_id):
        del user_id
        return profiles.pop(0) if profiles else profiles[-1]

    async def fake_update(user_id, **kwargs):
        del user_id
        events.append("profile_update")
        assert kwargs["display_name"] == "Nytt namn"
        return {
            "user_id": TEACHER_ID,
            "email": "teacher@example.com",
            "display_name": "Nytt namn",
            "bio": "Bio",
            "avatar_media_id": None,
            "created_at": now,
            "updated_at": now,
        }

    async def fake_projection(profile):
        return {**profile, "photo_url": None}

    monkeypatch.setattr(profile_routes.models, "get_profile", fake_get_profile)
    monkeypatch.setattr(profile_routes.models, "update_profile", fake_update)
    monkeypatch.setattr(profile_routes, "profile_projection_with_avatar", fake_projection)

    response = await profile_routes.patch_me(
        ProfileUpdate(display_name="Nytt namn"),
        {"id": str(TEACHER_ID)},
        object(),
    )

    assert response.display_name == "Nytt namn"
    assert events == ["profile_update"]
    assert not hasattr(profile_routes, "special_offer_course_dependency_guard")
