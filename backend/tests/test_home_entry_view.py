from __future__ import annotations

import ast
import json
import logging
import inspect
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import auth, db, schemas
from app.logging_context import (
    pop_request_context,
    push_request_context,
    set_user_context,
)
from app.main import app
from app.repositories import classrooms as classrooms_repo
from app.repositories import courses as courses_repo
from app.repositories import lesson_completions
from app.routes import home as home_routes
from app.services import (
    classroom_projection_service,
    continue_learning_service,
    courses_service,
    home_entry_view_service,
    lesson_progression_navigation_service,
)
from app.services import text_catalog_service

pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


async def _override_app_entry(user_id: str) -> None:
    async def _fake_require_app_entry() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "learner",
        }

    app.dependency_overrides[auth.require_app_entry] = _fake_require_app_entry


async def _ensure_pool_open() -> None:
    if db.pool.closed:  # type: ignore[attr-defined]
        await db.pool.open(wait=True)  # type: ignore[attr-defined]


def _course_entry_summary(
    *,
    course_id: str,
    course_slug: str,
) -> schemas.CourseEntrySummary:
    return schemas.CourseEntrySummary(
        cover=schemas.CourseEntrySummaryCover(
            url="https://cdn.example/course-cover.jpg",
            alt="Course cover",
        ),
        lesson_title="Lesson 1",
        lesson_label="Introduktion",
        cta=schemas.CourseEntrySummaryCTA(
            label="Fortsätt",
            action=schemas.CourseEntrySummaryCTAAction(
                route=f"/course/{course_slug}",
                course_id=course_id,
                course_slug=course_slug,
            ),
        ),
    )


async def _insert_auth_subject(
    *,
    user_id: str,
    email: str,
    role: str = "learner",
) -> None:
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into auth.users (
                    id,
                    email,
                    encrypted_password,
                    created_at,
                    updated_at
                )
                values (%s::uuid, %s, 'test-hash', now(), now())
                """,
                (user_id, email.strip().lower()),
            )
            await cur.execute(
                """
                insert into app.auth_subjects (
                    user_id,
                    email,
                    role,
                    onboarding_state
                )
                values (%s::uuid, %s, %s, 'completed')
                """,
                (user_id, email.strip().lower(), role),
            )
        await conn.commit()


async def _insert_course(
    *,
    teacher_id: str,
    title: str,
    group_position: int = 0,
    required_enrollment_source: str = "purchase",
    course_group_id: str | None = None,
    drip_enabled: bool = False,
    drip_interval_days: int | None = None,
) -> dict[str, str]:
    course_id = str(uuid4())
    resolved_course_group_id = course_group_id or str(uuid4())
    slug = f"home-entry-{uuid4().hex[:8]}"
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.courses (
                    id,
                    teacher_id,
                    title,
                    slug,
                    course_group_id,
                    group_position,
                    required_enrollment_source,
                    visibility,
                    content_ready,
                    price_amount_cents,
                    sellable,
                    drip_enabled,
                    drip_interval_days
                )
                values (
                    %s::uuid,
                    %s::uuid,
                    %s,
                    %s,
                    %s::uuid,
                    %s,
                    %s::app.course_enrollment_source,
                    'public',
                    true,
                    null,
                    false,
                    %s,
                    %s
                )
                """,
                (
                    course_id,
                    teacher_id,
                    title,
                    slug,
                    resolved_course_group_id,
                    group_position,
                    required_enrollment_source,
                    drip_enabled,
                    drip_interval_days,
                ),
            )
        await conn.commit()
    return {
        "id": course_id,
        "slug": slug,
        "title": title,
        "course_group_id": resolved_course_group_id,
    }


async def _insert_active_classroom(
    *,
    course_id: str,
    course_group_id: str,
    teacher_id: str,
) -> str:
    classroom_id = str(uuid4())
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.classrooms (
                    id,
                    course_group_id,
                    course_id,
                    owner_subject_id,
                    created_by_subject_id,
                    lifecycle_status
                )
                values (
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    'active'
                )
                """,
                (
                    classroom_id,
                    course_group_id,
                    course_id,
                    teacher_id,
                    teacher_id,
                ),
            )
        await conn.commit()
    return classroom_id


async def _insert_lessons(
    course_id: str,
    *,
    count: int,
    created_at: datetime | None = None,
) -> list[str]:
    lesson_ids = [str(uuid4()) for _ in range(count)]
    lesson_created_at = created_at or datetime(2025, 1, 1, tzinfo=timezone.utc)
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            for index, lesson_id in enumerate(lesson_ids, start=1):
                await cur.execute(
                    """
                    insert into app.lessons (
                        id,
                        course_id,
                        lesson_title,
                        position,
                        created_at
                    )
                    values (%s::uuid, %s::uuid, %s, %s, %s::timestamptz)
                    """,
                    (
                        lesson_id,
                        course_id,
                        f"Lesson {index}",
                        index,
                        lesson_created_at,
                    ),
                )
        await conn.commit()
    return lesson_ids


async def _configure_custom_drip_offsets(
    *,
    course_id: str,
    lesson_ids: list[str],
    unlock_offset_days_by_position: dict[int, int],
) -> None:
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.course_custom_drip_configs (course_id)
                values (%s::uuid)
                """,
                (course_id,),
            )
            for position, lesson_id in enumerate(lesson_ids, start=1):
                await cur.execute(
                    """
                    insert into app.course_custom_drip_lesson_offsets (
                        course_id,
                        lesson_id,
                        unlock_offset_days
                    )
                    values (%s::uuid, %s::uuid, %s)
                    """,
                    (
                        course_id,
                        lesson_id,
                        unlock_offset_days_by_position[position],
                    ),
                )
        await conn.commit()


async def _insert_lesson(
    course_id: str,
    *,
    lesson_title: str,
    position: int,
    created_at: datetime,
) -> str:
    lesson_id = str(uuid4())
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.lessons (
                    id,
                    course_id,
                    lesson_title,
                    position,
                    created_at
                )
                values (%s::uuid, %s::uuid, %s, %s, %s::timestamptz)
                """,
                (lesson_id, course_id, lesson_title, position, created_at),
            )
        await conn.commit()
    return lesson_id


async def _insert_enrollment(
    *,
    user_id: str,
    course_id: str,
    source: str = "purchase",
    granted_at: datetime,
    current_unlock_position: int,
    enrollment_origin: str = "explicit",
) -> str:
    enrollment_id = str(uuid4())
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "select set_config('app.canonical_enrollment_function_context', 'on', true)"
                )
                await cur.execute(
                    """
                    insert into app.course_enrollments (
                        id,
                        user_id,
                        course_id,
                        source,
                        granted_at,
                        drip_started_at,
                        current_unlock_position,
                        enrollment_origin
                    )
                    values (
                        %s::uuid,
                        %s::uuid,
                        %s::uuid,
                        %s::app.course_enrollment_source,
                        %s::timestamptz,
                        %s::timestamptz,
                        %s,
                        %s::app.course_enrollment_origin
                    )
                    """,
                    (
                        enrollment_id,
                        user_id,
                        course_id,
                        source,
                        granted_at,
                        granted_at,
                        current_unlock_position,
                        enrollment_origin,
                    ),
                )
                await cur.execute(
                    """
                    select app.canonical_grant_initial_enrollment_lesson_access(
                        %s::uuid,
                        %s::uuid,
                        %s,
                        %s::timestamptz,
                        'home_entry_test_initial_unlock'
                    )
                    """,
                    (
                        user_id,
                        course_id,
                        current_unlock_position,
                        granted_at,
                    ),
                )
                await cur.execute(
                    "select set_config('app.canonical_enrollment_function_context', 'off', true)"
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return enrollment_id


async def _insert_completion(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    completed_at: datetime,
) -> None:
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.lesson_completions (
                    user_id,
                    course_id,
                    lesson_id,
                    completed_at,
                    completion_source
                )
                values (
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s::timestamptz,
                    'manual'
                )
                """,
                (user_id, course_id, lesson_id, completed_at),
            )
        await conn.commit()


async def _record_continue_learning(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
) -> None:
    await continue_learning_service.record_successful_lesson_view_open(
        user_id=user_id,
        course_id=course_id,
        lesson_id=lesson_id,
    )


async def _execute_home_entry_sql(statement: str, params: tuple[object, ...]) -> None:
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(statement, params)
        await conn.commit()


async def _grant_identity_lesson_access(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
) -> None:
    await _execute_home_entry_sql(
        """
        insert into app.enrollment_lesson_access (
            user_id,
            course_id,
            lesson_id,
            granted_at,
            grant_source
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            now(),
            'home_projection_identity_test'
        )
        on conflict do nothing
        """,
        (user_id, course_id, lesson_id),
    )


async def _delete_identity_lesson_access(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
) -> None:
    await _execute_home_entry_sql(
        """
        delete from app.enrollment_lesson_access
        where user_id = %s::uuid
          and course_id = %s::uuid
          and lesson_id = %s::uuid
        """,
        (user_id, course_id, lesson_id),
    )


async def _cleanup_graph(
    *,
    user_ids: list[str],
    course_ids: list[str],
    classroom_ids: list[str] | None = None,
) -> None:
    classroom_ids = classroom_ids or []
    await _ensure_pool_open()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            for classroom_id in classroom_ids:
                await cur.execute(
                    """
                    delete from app.classroom_participants
                    where classroom_id = %s::uuid
                    """,
                    (classroom_id,),
                )
                await cur.execute(
                    "delete from app.classrooms where id = %s::uuid",
                    (classroom_id,),
                )
            for user_id in user_ids:
                await cur.execute(
                    """
                    delete from app.learner_continue_learning_state
                    where user_id = %s::uuid
                    """,
                    (user_id,),
                )
            for course_id in course_ids:
                await cur.execute(
                    """
                    delete from app.learner_continue_learning_state
                    where course_id = %s::uuid
                    """,
                    (course_id,),
                )
                await cur.execute(
                    "delete from app.lesson_completions where course_id = %s::uuid",
                    (course_id,),
                )
                await cur.execute(
                    "delete from app.course_enrollments where course_id = %s::uuid",
                    (course_id,),
                )
                await cur.execute(
                    "delete from app.lessons where course_id = %s::uuid",
                    (course_id,),
                )
                await cur.execute(
                    "delete from app.courses where id = %s::uuid",
                    (course_id,),
                )
            for user_id in user_ids:
                await cur.execute(
                    "delete from app.auth_subjects where user_id = %s::uuid",
                    (user_id,),
                )
                await cur.execute(
                    "delete from auth.users where id = %s::uuid",
                    (user_id,),
                )
        await conn.commit()


def _assert_home_entry_course_shape(item: dict[str, object]) -> None:
    assert set(item) == {
        "course_id",
        "slug",
        "title",
        "cover_media",
        "progress",
        "next_lesson",
        "cta",
        "status",
    }
    assert set(item["cover_media"]) == {"media_id", "state", "resolved_url"}
    assert set(item["progress"]) == {
        "state",
        "completed_lesson_count",
        "total_lesson_count",
        "available_lesson_count",
        "percent",
        "last_activity_at",
    }
    assert set(item["next_lesson"]) == {"id", "lesson_title", "position"}
    assert set(item["cta"]) == {
        "type",
        "label",
        "enabled",
        "action",
        "reason_code",
        "reason_text",
    }
    assert set(item["cta"]["action"]) == {"type", "lesson_id"}
    assert set(item["status"]) == {"eligibility", "reason_code"}
    assert "storage_path" not in str(item)
    assert "signed_url" not in str(item)


def _continue_learning_none_payload() -> dict[str, object]:
    return {
        "status": "none",
        "target": None,
        "resume_state": None,
        "cta": {
            "type": "unavailable",
            "label": "B\u00f6rja",
            "enabled": False,
            "action": None,
            "reason_code": None,
            "reason_text": None,
        },
        "recovery_target": None,
        "recovery_action": None,
        "reason_code": None,
        "reason_text": None,
    }


def _assert_continue_learning_unavailable(payload: dict[str, object]) -> None:
    assert payload == {
        "status": "unavailable",
        "target": None,
        "resume_state": None,
        "cta": {
            "type": "unavailable",
            "label": "Forts\u00e4tt",
            "enabled": False,
            "action": None,
            "reason_code": "target_unavailable",
            "reason_text": None,
        },
        "recovery_target": None,
        "recovery_action": None,
        "reason_code": "target_unavailable",
        "reason_text": None,
    }


def _assert_continue_learning_start_payload(
    payload: dict[str, object],
    *,
    lesson_id: str,
    course_id: str,
    course_title: str,
    lesson_title: str,
) -> None:
    assert payload == {
        "status": "none",
        "target": {
            "course_id": course_id,
            "lesson_id": lesson_id,
            "course_title": course_title,
            "lesson_title": lesson_title,
        },
        "resume_state": None,
        "cta": {
            "type": "continue",
            "label": "B\u00f6rja",
            "enabled": True,
            "action": {"type": "lesson", "lesson_id": lesson_id},
            "reason_code": None,
            "reason_text": None,
        },
        "recovery_target": None,
        "recovery_action": None,
        "reason_code": None,
        "reason_text": None,
    }


_HOME_SPECIAL_OFFER_ID = "11111111-1111-4111-8111-111111111111"
_HOME_PACKAGE_ID = _HOME_SPECIAL_OFFER_ID
_HOME_ELIGIBILITY_ID = "22222222-2222-4222-8222-222222222222"
_HOME_USER_ID = "33333333-3333-4333-8333-333333333333"
_HOME_ENROLLMENT_ID = "44444444-4444-4444-8444-444444444444"
_HOME_INTRO_COURSE_ID = "55555555-5555-4555-8555-555555555555"
_HOME_COURSE_GROUP_ID = "66666666-6666-4666-8666-666666666666"
_HOME_PREMIUM_OFFER_FAMILY_BINDING_ID = "77777777-7777-4777-8777-777777777777"
_HOME_OFFER_CONFIG_ID = (
    f"premium_offer_family_binding:{_HOME_PREMIUM_OFFER_FAMILY_BINDING_ID}"
)
_HOME_CAMPAIGN_ID = "intro-completion-v1"


def _home_lesson_release_projection(
    *,
    course_id: str,
    enrollment_id: str,
    lesson_id: str,
    lesson_position: int,
    lesson_title: str = "Lesson two",
    unlock_at: datetime,
    display_unlock_at: datetime | None = None,
) -> schemas.CourseAccessLessonReleaseProjection:
    resolved_display_unlock_at = display_unlock_at or unlock_at.replace(
        hour=5,
        minute=30,
        second=0,
        microsecond=0,
    )
    message_args = text_catalog_service.lesson_release_message_args(
        display_unlock_at=resolved_display_unlock_at
    )
    return schemas.CourseAccessLessonReleaseProjection(
        projection_version="course_access_lesson_release_v1",
        source_authority="course_access",
        source_id=f"course_access:lesson_release:{enrollment_id}:{lesson_id}",
        course_id=course_id,
        enrollment_id=enrollment_id,
        lesson_id=lesson_id,
        lesson_position=lesson_position,
        lesson_title=lesson_title,
        state="locked_by_drip",
        reason_code="drip_locked",
        unlock_at=unlock_at,
        display_unlock_at=resolved_display_unlock_at,
        message_text_id=text_catalog_service.LESSON_RELEASE_DRIP_LOCKED_TEXT_ID,
        message_args=message_args,
        message=text_catalog_service.resolve_lesson_release_message(
            text_id=text_catalog_service.LESSON_RELEASE_DRIP_LOCKED_TEXT_ID,
            message_args=message_args,
        ),
        action=schemas.CourseAccessLessonReleaseAction(
            type="none",
            enabled=False,
            target=None,
        ),
    )


def _install_home_special_offer_config(
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str,
    checkout_enabled: bool = False,
) -> None:
    monkeypatch.setattr(
        home_entry_view_service.settings,
        "home_constellation_special_offer_events_mode",
        mode,
    )
    monkeypatch.setattr(
        home_entry_view_service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        checkout_enabled,
    )


def _home_special_offer_eligibility_row(
    *,
    generated_at: datetime,
    **overrides: object,
) -> dict[str, object]:
    data: dict[str, object] = {
        "id": _HOME_ELIGIBILITY_ID,
        "user_id": _HOME_USER_ID,
        "intro_enrollment_id": _HOME_ENROLLMENT_ID,
        "intro_course_id": _HOME_INTRO_COURSE_ID,
        "special_offer_id": _HOME_SPECIAL_OFFER_ID,
        "package_id": _HOME_PACKAGE_ID,
        "offer_config_id": _HOME_OFFER_CONFIG_ID,
        "campaign_id": _HOME_CAMPAIGN_ID,
        "eligibility_source_authority": "intro_transition_milestone",
        "milestone_id": "88888888-8888-4888-8888-888888888888",
        "course_group_id": _HOME_COURSE_GROUP_ID,
        "premium_offer_family_binding_id": _HOME_PREMIUM_OFFER_FAMILY_BINDING_ID,
        "eligibility_started_at": generated_at - timedelta(hours=1),
        "eligibility_ends_at": generated_at + timedelta(days=7),
        "state": "active",
        "action_status": "unavailable",
        "consumed_at": None,
        "revoked_at": None,
    }
    data.update(overrides)
    return data


def _home_special_offer_target() -> dict[str, str]:
    return {
        "eligibility_id": _HOME_ELIGIBILITY_ID,
        "source_authority": "intro_transition_milestone",
        "course_group_id": _HOME_COURSE_GROUP_ID,
        "premium_offer_family_binding_id": _HOME_PREMIUM_OFFER_FAMILY_BINDING_ID,
        "special_offer_id": _HOME_SPECIAL_OFFER_ID,
    }


def _home_special_offer_readiness(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "special_offer_id": _HOME_SPECIAL_OFFER_ID,
        "teacher_id": str(uuid4()),
        "price_amount_cents": 9900,
        "price_currency": "sek",
        "product_title": "Backend Special Offer",
        "product_description": "Backend-owned product description.",
        "product_tagline": "Backend-owned product tagline.",
        "state_hash": "state-hash",
        "prepared_state_hash": "state-hash",
        "prepared_at": datetime(2026, 6, 5, 10, tzinfo=timezone.utc),
        "stripe_product_id": "prod_special_offer",
        "active_stripe_price_id": "price_special_offer",
        "sellable": True,
        "lifecycle_status": "active",
        "active_output_id": str(uuid4()),
        "active_media_asset_id": str(uuid4()),
        "package_description_generation_id": str(uuid4()),
        "image_current": True,
        "checkout_ready": True,
        "commerce_mapping_current": True,
        "usable_selected_key_art": True,
        "usable_package_description": True,
        "usable_customer_composite": True,
        "product_title_ready": True,
        "product_description_ready": True,
        "product_surface_ready_for_discovery": True,
    }
    data.update(overrides)
    return data


def _install_intro_selection_state(
    monkeypatch: pytest.MonkeyPatch,
    *,
    state: dict[str, object] | None = None,
    progress_rows: list[dict[str, object]] | None = None,
) -> None:
    async def _read_intro_selection_state(**kwargs):
        del kwargs
        return state or {
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [],
        }

    async def _list_intro_selection_progress_rows(**kwargs):
        del kwargs
        return progress_rows or []

    monkeypatch.setattr(
        home_entry_view_service.intro_course_progression_service,
        "read_intro_selection_state",
        _read_intro_selection_state,
    )
    monkeypatch.setattr(
        courses_repo,
        "list_intro_selection_progress_rows",
        _list_intro_selection_progress_rows,
    )


def _install_no_home_next_lesson_release_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _no_lesson_release_rows(**kwargs):
        del kwargs
        return []

    monkeypatch.setattr(
        courses_repo,
        "list_home_entry_next_lesson_release_rows",
        _no_lesson_release_rows,
    )


async def _install_special_offer_timeline_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    eligibility_rows: list[dict[str, object]],
    readiness: dict[str, object] | None = None,
    intro_selection_state: dict[str, object] | None = None,
    calls: dict[str, int] | None = None,
) -> None:
    async def _list_eligibilities(**kwargs):
        if calls is not None:
            calls["eligibility"] = calls.get("eligibility", 0) + 1
            calls["eligibility_limit"] = kwargs["limit"]
        for forbidden_key in (
            "special_offer_id",
            "offer_config_id",
            "package_id",
            "campaign_id",
        ):
            assert forbidden_key not in kwargs
        return eligibility_rows

    async def _read_readiness(special_offer_id: str):
        assert special_offer_id == _HOME_SPECIAL_OFFER_ID
        if calls is not None:
            calls["readiness"] = calls.get("readiness", 0) + 1
        return readiness if readiness is not None else _home_special_offer_readiness()

    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(monkeypatch, state=intro_selection_state)
    monkeypatch.setattr(
        home_entry_view_service.eligibility_repo,
        "list_home_entry_active_milestone_family_special_offer_eligibilities",
        _list_eligibilities,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_read_special_offer_readiness",
        _read_readiness,
    )


def _home_special_offer_observability_payloads(caplog) -> list[dict[str, object]]:
    return [
        record.home_constellation_special_offer
        for record in caplog.records
        if hasattr(record, "home_constellation_special_offer")
    ]


def _home_special_offer_observability_log_text(caplog) -> str:
    return "\n".join(
        repr(record.__dict__)
        for record in caplog.records
        if hasattr(record, "home_constellation_special_offer")
    )


def _home_entry_view_stdout_events(capsys) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for line in capsys.readouterr().out.splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(payload.get("event") or "").startswith("home.entry_view."):
            events.append(payload)
    return events


async def test_home_entry_view_requires_auth(async_client, monkeypatch) -> None:
    async def _fail_read_home_entry_view(user_id: str):
        del user_id
        raise AssertionError("service must not run without app-entry auth")

    monkeypatch.setattr(
        home_routes.home_entry_view_service,
        "read_home_entry_view",
        _fail_read_home_entry_view,
        raising=True,
    )

    response = await async_client.get("/home/entry-view")

    assert response.status_code == 401


async def test_home_entry_view_route_returns_empty_state(
    async_client,
    monkeypatch,
) -> None:
    user_id = str(uuid4())
    await _override_app_entry(user_id)
    _install_intro_selection_state(monkeypatch)

    response = await async_client.get("/home/entry-view")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["continue_learning"] == _continue_learning_none_payload()
    assert payload["ongoing_courses"] == []
    assert payload["classrooms"] == []
    assert set(payload["celestial_timeline"]) == {
        "window_start_at",
        "window_end_at",
        "events",
    }
    assert payload["celestial_timeline"]["events"] == []


async def test_home_entry_view_route_calls_home_entry_service_only(
    async_client,
    monkeypatch,
) -> None:
    user_id = str(uuid4())
    await _override_app_entry(user_id)
    calls: list[tuple[str, str | None]] = []

    async def _fake_read_home_entry_view(
        candidate_user_id: str,
        *,
        subject_role: str | None = None,
    ):
        calls.append((candidate_user_id, subject_role))
        return schemas.HomeEntryViewResponse(ongoing_courses=[])

    monkeypatch.setattr(
        home_routes.home_entry_view_service,
        "read_home_entry_view",
        _fake_read_home_entry_view,
        raising=True,
    )

    response = await async_client.get("/home/entry-view")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["continue_learning"] == _continue_learning_none_payload()
    assert payload["ongoing_courses"] == []
    assert payload["classrooms"] == []
    assert payload["celestial_timeline"]["events"] == []
    assert calls == [(user_id, "learner")]


async def test_home_entry_view_observability_disabled_emits_no_home_entry_logs(
    async_client,
    monkeypatch,
    capsys,
) -> None:
    user_id = str(uuid4())
    await _override_app_entry(user_id)
    monkeypatch.setattr(
        home_routes.home_entry_view_observability.settings,
        "home_entry_view_observability_enabled",
        False,
    )

    async def _fake_read_home_entry_view(
        candidate_user_id: str,
        *,
        subject_role: str | None = None,
    ):
        assert candidate_user_id == user_id
        assert subject_role == "learner"
        return schemas.HomeEntryViewResponse(ongoing_courses=[])

    monkeypatch.setattr(
        home_routes.home_entry_view_service,
        "read_home_entry_view",
        _fake_read_home_entry_view,
        raising=True,
    )

    response = await async_client.get(
        "/home/entry-view",
        headers={"X-Request-ID": "req-home-entry-disabled"},
    )

    assert response.status_code == 200, response.text
    assert _home_entry_view_stdout_events(capsys) == []


async def test_home_entry_view_observability_enabled_emits_correlated_payload_profile(
    async_client,
    monkeypatch,
    capsys,
) -> None:
    user_id = str(uuid4())
    request_id = "req-home-entry-enabled"
    await _override_app_entry(user_id)
    monkeypatch.setattr(
        home_routes.home_entry_view_observability.settings,
        "home_entry_view_observability_enabled",
        True,
    )

    async def _fake_read_home_entry_view(
        candidate_user_id: str,
        *,
        subject_role: str | None = None,
    ):
        assert candidate_user_id == user_id
        assert subject_role == "learner"
        return schemas.HomeEntryViewResponse(ongoing_courses=[])

    monkeypatch.setattr(
        home_routes.home_entry_view_service,
        "read_home_entry_view",
        _fake_read_home_entry_view,
        raising=True,
    )

    response = await async_client.get(
        "/home/entry-view",
        headers={"X-Request-ID": request_id},
    )

    assert response.status_code == 200, response.text
    events = _home_entry_view_stdout_events(capsys)
    by_event = {str(event["event"]): event for event in events}
    assert {
        "home.entry_view.request_received",
        "home.entry_view.payload_profile",
        "home.entry_view.response_sent",
    }.issubset(by_event)
    assert {event.get("request_id") for event in events} == {request_id}

    profile = by_event["home.entry_view.payload_profile"]
    assert profile["payload_bytes"] > 0
    assert profile["ongoing_course_count"] == 0
    assert profile["celestial_event_count"] == 0
    assert profile["classroom_count"] == 0
    assert profile["visible_classroom_count"] == 0
    assert profile["duration_ms"] >= 0
    profile_measurement_keys = {
        "payload_bytes",
        "ongoing_course_count",
        "celestial_event_count",
        "classroom_count",
        "visible_classroom_count",
        "duration_ms",
    }
    profile_context_keys = {
        "event",
        "request_id",
        "startup_trace_id",
        "boot_attempt_id",
        "startup_session_id",
        "timestamp_ms",
        "clock_source",
    }
    assert set(profile) == profile_measurement_keys | profile_context_keys

    serialized_profile = json.dumps(profile, sort_keys=True).lower()
    for forbidden in ("email", "token", "request_body", "response_body"):
        assert forbidden not in serialized_profile


async def test_home_entry_view_observability_enabled_emits_nested_backend_spans(
    monkeypatch,
    capsys,
) -> None:
    user_id = str(uuid4())
    classroom_id = str(uuid4())
    course_group_id = str(uuid4())
    request_id = "req-home-entry-nested"
    monkeypatch.setattr(
        home_entry_view_service.home_entry_view_observability.settings,
        "home_entry_view_observability_enabled",
        True,
    )

    async def _no_ongoing_rows(**kwargs):
        assert kwargs["user_id"] == user_id
        return []

    async def _continue_learning_none(candidate_user_id: str):
        assert candidate_user_id == user_id
        return home_entry_view_service._continue_learning_none()

    async def _no_next_release_events(**kwargs):
        assert kwargs["user_id"] == user_id
        return []

    async def _intro_explore(**kwargs):
        assert kwargs["user_id"] == user_id
        return SimpleNamespace(event=None, suppress_intro_selection_available=False)

    async def _no_intro_selection(*args, **kwargs):
        assert args[0] == user_id
        return None

    async def _no_gatherings(**kwargs):
        assert kwargs["subject_id"] == user_id
        return []

    async def _no_special_offers(**kwargs):
        assert kwargs["user_id"] == user_id
        return []

    async def _candidate_rows(**kwargs):
        assert kwargs["subject_id"] == user_id
        return [
            {
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "course_family_title": "Not emitted in observability",
            }
        ]

    async def _home_classroom_access_summary(
        candidate_classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None = None,
        app_entry_allowed: bool = True,
        access_facts=None,
    ):
        assert candidate_classroom_id == classroom_id
        assert subject_role == "learner"
        assert app_entry_allowed is True
        return home_entry_view_service.classroom_projection_service.HomeClassroomAccessSummary(
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role="learner",
                reason_code="learner_authorized_course",
                authority_source="course_access",
            ),
            visible=True,
            routable=True,
            authorized_course_count=1,
        )

    async def _forbidden_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Home Entry View must consume the Home Classroom summary")

    monkeypatch.setattr(
        home_entry_view_service.courses_repo,
        "list_home_entry_ongoing_course_rows",
        _no_ongoing_rows,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_continue_learning_projection",
        _continue_learning_none,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_home_next_lesson_release_events",
        _no_next_release_events,
    )
    _install_intro_selection_state(monkeypatch)
    monkeypatch.setattr(
        home_entry_view_service.intro_exploration_recommendation_service,
        "read_intro_explore_recommendation",
        _intro_explore,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_intro_selection_available_celestial_event",
        _no_intro_selection,
    )
    monkeypatch.setattr(
        home_entry_view_service.celestial_gathering_timeline_service,
        "list_celestial_gathering_events",
        _no_gatherings,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_intro_completion_special_offer_celestial_events",
        _no_special_offers,
    )
    monkeypatch.setattr(
        home_entry_view_service.classrooms_repo,
        "list_home_classroom_candidate_rows",
        _candidate_rows,
    )
    monkeypatch.setattr(
        home_entry_view_service.classroom_projection_service,
        "read_classroom_access",
        _forbidden_classroom_access,
    )
    monkeypatch.setattr(
        home_entry_view_service.classroom_projection_service,
        "read_home_classroom_access_summary",
        _home_classroom_access_summary,
    )

    token = push_request_context(request_id)
    try:
        payload = await home_entry_view_service.read_home_entry_view(
            user_id,
            subject_role="learner",
        )
    finally:
        pop_request_context(token)

    assert len(payload.classrooms) == 1
    events = _home_entry_view_stdout_events(capsys)
    by_event = {str(event["event"]): event for event in events}
    assert {
        "home.entry_view.service_begin",
        "home.entry_view.ongoing_courses.begin",
        "home.entry_view.ongoing_courses.end",
        "home.entry_view.continue_learning.begin",
        "home.entry_view.continue_learning.end",
        "home.entry_view.celestial.begin",
        "home.entry_view.celestial.intro_next_step.begin",
        "home.entry_view.celestial.intro_next_step.end",
        "home.entry_view.celestial.next_lesson_release.begin",
        "home.entry_view.celestial.next_lesson_release.end",
        "home.entry_view.celestial.intro_explore.begin",
        "home.entry_view.celestial.intro_explore.end",
        "home.entry_view.celestial.intro_selection.begin",
        "home.entry_view.celestial.intro_selection.end",
        "home.entry_view.celestial.gatherings.begin",
        "home.entry_view.celestial.gatherings.end",
        "home.entry_view.celestial.special_offers.begin",
        "home.entry_view.celestial.special_offers.end",
        "home.entry_view.celestial.intro_course_entry.begin",
        "home.entry_view.celestial.intro_course_entry.end",
        "home.entry_view.celestial.end",
        "home.entry_view.classrooms.begin",
        "home.entry_view.classrooms.candidate_discovery.begin",
        "home.entry_view.classrooms.candidate_discovery.end",
        "home.entry_view.classrooms.access_evaluation.begin",
        "home.entry_view.classrooms.access_evaluation.end",
        "home.entry_view.classrooms.projection_assembly.end",
        "home.entry_view.classrooms.end",
    }.issubset(by_event)
    assert {event.get("request_id") for event in events} == {request_id}
    assert (
        by_event["home.entry_view.classrooms.candidate_discovery.end"][
            "candidate_count"
        ]
        == 1
    )
    assert (
        by_event["home.entry_view.classrooms.access_evaluation.end"]["allowed_count"]
        == 1
    )
    assert (
        by_event["home.entry_view.classrooms.projection_assembly.end"][
            "assembled_classroom_count"
        ]
        == 1
    )
    assert by_event["home.entry_view.celestial.intro_selection.end"]["event_count"] == 0
    assert by_event["home.entry_view.celestial.intro_next_step.end"]["reason"] == "silent"
    assert by_event["home.entry_view.celestial.intro_next_step.end"]["event_count"] == 0
    assert by_event["home.entry_view.celestial.intro_course_entry.end"]["reason"] == (
        "silent"
    )
    assert by_event["home.entry_view.celestial.end"]["event_count"] == 0
    assert by_event["home.entry_view.classrooms.end"]["visible_classroom_count"] == 1

    serialized_events = "\n".join(json.dumps(event).lower() for event in events)
    for forbidden in (
        "email",
        "token",
        "request_body",
        "response_body",
        "course_family_title",
        "not emitted",
        "title",
        "message",
        "url",
    ):
        assert forbidden not in serialized_events


async def test_home_classrooms_projection_routes_without_classroom_internals(
    monkeypatch,
) -> None:
    user_id = str(uuid4())
    classroom_id = str(uuid4())
    course_group_id = str(uuid4())

    async def fake_list_home_classroom_candidate_rows(
        *,
        subject_id: str,
        limit: int | None = None,
    ):
        assert subject_id == user_id
        assert limit == 12
        return [
            {
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "course_family_title": "Course Family",
            }
        ]

    async def fake_read_home_classroom_access_summary(
        candidate_classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None = None,
        app_entry_allowed: bool = True,
        access_facts=None,
    ):
        assert candidate_classroom_id == classroom_id
        assert subject_role == "learner"
        assert app_entry_allowed is True
        return home_entry_view_service.classroom_projection_service.HomeClassroomAccessSummary(
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role="learner",
                reason_code="learner_authorized_course",
                authority_source="course_access",
            ),
            visible=True,
            routable=True,
            authorized_course_count=1,
        )

    async def forbidden_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Home must consume the Home Classroom summary projection")

    monkeypatch.setattr(
        home_entry_view_service.classrooms_repo,
        "list_home_classroom_candidate_rows",
        fake_list_home_classroom_candidate_rows,
    )
    monkeypatch.setattr(
        home_entry_view_service.classroom_projection_service,
        "read_classroom_access",
        forbidden_read_classroom_access,
    )
    monkeypatch.setattr(
        home_entry_view_service.classroom_projection_service,
        "read_home_classroom_access_summary",
        fake_read_home_classroom_access_summary,
    )

    classrooms = await home_entry_view_service._home_classrooms_projection(
        user_id=user_id,
        subject_role="learner",
    )

    assert [entry.model_dump(mode="json") for entry in classrooms] == [
        {
            "classroom_id": classroom_id,
            "course_group_id": course_group_id,
            "title": "Course Family",
            "visibility": "visible",
            "order_index": 0,
            "authorized_course_count": 1,
            "notification_indicator": {
                "state": "none",
                "count": 0,
                "reason_code": "notification_indicator_none",
            },
            "join_presence": None,
            "action": {
                "type": "open_classroom",
                "classroom_id": classroom_id,
                "route": f"/classrooms/{classroom_id}",
            },
        }
    ]
    payload_text = str(classrooms[0].model_dump()).lower()
    for forbidden in (
        "teacher_board",
        "conversation",
        "course_material",
        "live_state",
        "replay",
        "next_gathering",
    ):
        assert forbidden not in payload_text


async def test_home_entry_view_includes_intro_classroom_without_participant(
    async_client,
    monkeypatch,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    classroom_ids: list[str] = []

    async def fake_read_intro_selection_lock(**kwargs):
        assert kwargs["user_id"] == user_id
        return {
            "selection_locked": False,
            "selection_lock_reason": None,
        }

    monkeypatch.setattr(
        courses_service.intro_selection_state,
        "read_intro_selection_lock",
        fake_read_intro_selection_lock,
    )

    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_intro_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_intro_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )

        intro_course = await _insert_course(
            teacher_id=teacher_id,
            title="Intro Family",
            required_enrollment_source="intro",
        )
        unrelated_intro_course = await _insert_course(
            teacher_id=teacher_id,
            title="Unrelated Intro Family",
            required_enrollment_source="intro",
        )
        course_ids.extend([intro_course["id"], unrelated_intro_course["id"]])

        await _insert_lessons(intro_course["id"], count=1)
        await _insert_enrollment(
            user_id=user_id,
            course_id=intro_course["id"],
            source="intro",
            granted_at=datetime(2026, 1, 7, tzinfo=timezone.utc),
            current_unlock_position=1,
        )

        classroom_id = await _insert_active_classroom(
            course_id=intro_course["id"],
            course_group_id=intro_course["course_group_id"],
            teacher_id=teacher_id,
        )
        unrelated_classroom_id = await _insert_active_classroom(
            course_id=unrelated_intro_course["id"],
            course_group_id=unrelated_intro_course["course_group_id"],
            teacher_id=teacher_id,
        )
        classroom_ids.extend([classroom_id, unrelated_classroom_id])

        candidate_rows = await classrooms_repo.list_home_classroom_candidate_rows(
            subject_id=user_id,
            limit=12,
        )
        assert [row["classroom_id"] for row in candidate_rows] == [classroom_id]
        assert candidate_rows[0]["course_group_id"] == intro_course["course_group_id"]

        access = await classroom_projection_service.read_classroom_access(
            classroom_id,
            user_id=user_id,
            subject_role="learner",
        )
        assert access is not None
        assert access.access.allowed is True
        assert access.access.authority_source == "course_access"
        assert access.access.reason_code == "learner_authorized_course"
        assert [str(course.course_id) for course in access.authorized_courses] == [
            intro_course["id"]
        ]

        unrelated_access = await classroom_projection_service.read_classroom_access(
            unrelated_classroom_id,
            user_id=user_id,
            subject_role="learner",
        )
        assert unrelated_access is not None
        assert unrelated_access.access.allowed is False
        assert unrelated_access.access.reason_code == "no_authorized_courses"

        await _ensure_pool_open()
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select count(*)
                    from app.classroom_participants
                    where classroom_id = %s::uuid
                      and subject_id = %s::uuid
                    """,
                    (classroom_id, user_id),
                )
                participant_count = (await cur.fetchone())[0]
        assert participant_count == 0

        await _override_app_entry(user_id)
        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert [entry["classroom_id"] for entry in payload["classrooms"]] == [
            classroom_id
        ]
        assert payload["classrooms"][0]["title"] == "Intro Family"
        assert payload["classrooms"][0]["authorized_course_count"] == 1
        assert (
            payload["classrooms"][0]["action"]["route"] == f"/classrooms/{classroom_id}"
        )
    finally:
        await _cleanup_graph(
            user_ids=[user_id, teacher_id],
            course_ids=course_ids,
            classroom_ids=classroom_ids,
        )


async def test_home_entry_continue_learning_none_returns_start_cta_from_latest_enrollment(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_start_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_start_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        older_course = await _insert_course(
            teacher_id=teacher_id,
            title="Older Start Course",
        )
        latest_course = await _insert_course(
            teacher_id=teacher_id,
            title="Latest Start Course",
        )
        course_ids.extend([older_course["id"], latest_course["id"]])
        older_lessons = await _insert_lessons(older_course["id"], count=2)
        latest_lessons = await _insert_lessons(latest_course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=older_course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=latest_course["id"],
            granted_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_start_payload(
            payload["continue_learning"],
            lesson_id=latest_lessons[0],
            course_id=latest_course["id"],
            course_title="Latest Start Course",
            lesson_title="Lesson 1",
        )
        assert payload["continue_learning"]["cta"]["action"]["lesson_id"] not in {
            older_lessons[0],
            latest_lessons[1],
        }
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_continue_learning_none_invalid_latest_enrollment_has_no_start_fallback(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_start_invalid_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_start_invalid_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        older_valid_course = await _insert_course(
            teacher_id=teacher_id,
            title="Older Valid Start Course",
        )
        latest_invalid_course = await _insert_course(
            teacher_id=teacher_id,
            title="Latest Invalid Start Course",
        )
        course_ids.extend([older_valid_course["id"], latest_invalid_course["id"]])
        older_lessons = await _insert_lessons(older_valid_course["id"], count=1)
        latest_lessons = await _insert_lessons(latest_invalid_course["id"], count=1)
        await _insert_enrollment(
            user_id=user_id,
            course_id=older_valid_course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=1,
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=latest_invalid_course["id"],
            source="intro",
            granted_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            current_unlock_position=1,
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["continue_learning"] == _continue_learning_none_payload()
        assert payload["continue_learning"]["cta"]["action"] is None
        assert payload["continue_learning"]["cta"]["enabled"] is False
        assert payload["continue_learning"]["cta"]["label"] == "B\u00f6rja"
        assert payload["continue_learning"]["cta"]["action"] != {
            "type": "lesson",
            "lesson_id": older_lessons[0],
        }
        assert payload["continue_learning"]["cta"]["action"] != {
            "type": "lesson",
            "lesson_id": latest_lessons[0],
        }
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_read_model_excludes_source_mismatch() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_user_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Mismatch")
        course_ids.append(course["id"])
        await _insert_lessons(course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )

        rows = await courses_repo.list_home_entry_ongoing_course_rows(
            user_id=user_id,
        )

        assert rows == []
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_read_model_includes_teacher_manual_grant_purchase_access() -> (
    None
):
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_teacher_manual_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_teacher_manual_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Teacher Manual")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="teacher_manual_grant",
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )

        rows = await courses_repo.list_home_entry_ongoing_course_rows(
            user_id=user_id,
        )

        assert [row["course_id"] for row in rows] == [course["id"]]
        assert "next_lesson_id" not in rows[0]
        navigation_state = (
            await lesson_progression_navigation_service.read_course_navigation_state(
                user_id=user_id,
                course_id=course["id"],
            )
        )
        assert navigation_state.earliest_incomplete_lesson is not None
        assert navigation_state.earliest_incomplete_lesson["lesson_id"] == lessons[0]
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_view_selects_first_unlocked_incomplete_lesson(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_next_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_next_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Completion Aware")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=3,
        )
        await _insert_completion(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[0],
            completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["ongoing_courses"]) == 1
        item = payload["ongoing_courses"][0]
        _assert_home_entry_course_shape(item)
        assert item["course_id"] == course["id"]
        assert item["progress"]["state"] == "in_progress"
        assert item["progress"]["completed_lesson_count"] == 1
        assert item["progress"]["total_lesson_count"] == 3
        assert item["progress"]["available_lesson_count"] == 3
        assert item["progress"]["percent"] == pytest.approx(1 / 3)
        assert item["next_lesson"]["id"] == lessons[1]
        assert item["next_lesson"]["position"] == 2
        assert item["cta"] == {
            "type": "continue",
            "label": "Forts\u00e4tt",
            "enabled": True,
            "action": {"type": "lesson", "lesson_id": lessons[1]},
            "reason_code": None,
            "reason_text": None,
        }
        assert item["status"] == {"eligibility": "ongoing", "reason_code": None}
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_ongoing_course_uses_identity_lesson_access(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_identity_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_identity_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Identity Ongoing")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        await _delete_identity_lesson_access(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[1],
        )
        await _grant_identity_lesson_access(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[2],
        )
        await _insert_completion(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[0],
            completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
        entry_lesson_rows = await courses_repo.list_course_entry_lessons(
            course["id"],
            user_id=user_id,
        )
        assert [row["id"] for row in entry_lesson_rows] == lessons
        assert [row["identity_access_granted"] for row in entry_lesson_rows] == [
            True,
            False,
            True,
        ]
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["ongoing_courses"]) == 1
        item = payload["ongoing_courses"][0]
        _assert_home_entry_course_shape(item)
        assert item["course_id"] == course["id"]
        assert item["progress"]["completed_lesson_count"] == 1
        assert item["progress"]["total_lesson_count"] == 3
        assert item["progress"]["available_lesson_count"] == 2
        assert item["next_lesson"]["id"] == lessons[2]
        assert item["next_lesson"]["position"] == 3
        assert item["cta"]["action"] == {"type": "lesson", "lesson_id": lessons[2]}
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_continue_learning_returns_exact_last_opened_lesson(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_continue_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_continue_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Continue Learning Exact",
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=3,
        )
        await _insert_completion(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[0],
            completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
        await _insert_completion(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[1],
            completed_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )
        await _record_continue_learning(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[2],
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["ongoing_courses"]) == 1
        ongoing = payload["ongoing_courses"][0]
        _assert_home_entry_course_shape(ongoing)
        assert ongoing["next_lesson"]["id"] == lessons[2]
        assert ongoing["next_lesson"]["position"] == 3

        assert payload["continue_learning"] == {
            "status": "available",
            "target": {
                "course_id": course["id"],
                "lesson_id": lessons[2],
                "course_title": course["title"],
                "lesson_title": "Lesson 3",
            },
            "resume_state": {
                "kind": "lesson_open",
                "version": "continue_learning_v1",
            },
            "cta": {
                "type": "continue",
                "label": "Forts\u00e4tt",
                "enabled": True,
                "action": {"type": "lesson", "lesson_id": lessons[2]},
                "reason_code": None,
                "reason_text": None,
            },
            "recovery_target": None,
            "recovery_action": None,
            "reason_code": None,
            "reason_text": None,
        }
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_continue_learning_progression_blocked_target_remains_visible_with_recovery(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_continue_recovery_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=(
                f"home_entry_continue_recovery_teacher_"
                f"{uuid4().hex[:8]}@example.com"
            ),
            role="teacher",
        )
        # The completion-order rule this test exercises belongs to the intro
        # product: a premium course is opened whole at purchase/grant and has
        # no later lesson to recover from.
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Continue Learning Recovery",
            required_enrollment_source="intro",
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=4)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            # Recent, so the seven-day final-unlock timeout has not run out
            # either.
            granted_at=datetime.now(timezone.utc),
            current_unlock_position=4,
        )
        await _record_continue_learning(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[2],
        )
        before_pointer = (
            await continue_learning_service.read_current_continue_learning_pointer(
                user_id=user_id,
            )
        )
        navigation_state = (
            await lesson_progression_navigation_service.read_target_navigation_state(
                user_id=user_id,
                lesson_id=lessons[2],
            )
        )
        assert navigation_state.target_progression_safe is False
        assert navigation_state.reason_code == "completion_order_blocked"
        assert navigation_state.recovery_lesson is not None
        assert navigation_state.recovery_lesson["lesson_id"] == lessons[0]
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["continue_learning"] == {
            "status": "recovery_available",
            "target": {
                "course_id": course["id"],
                "lesson_id": lessons[2],
                "course_title": course["title"],
                "lesson_title": "Lesson 3",
            },
            "resume_state": {
                "kind": "progression_recovery",
                "version": "continue_learning_v1",
            },
            "cta": {
                "type": "unavailable",
                "label": "Forts\u00e4tt",
                "enabled": False,
                "action": None,
                "reason_code": "completion_order_blocked",
                "reason_text": None,
            },
            "recovery_target": {
                "course_id": course["id"],
                "lesson_id": lessons[0],
                "course_title": course["title"],
                "lesson_title": "Lesson 1",
            },
            "recovery_action": {
                "type": "continue",
                "label": "Forts\u00e4tt",
                "enabled": True,
                "action": {"type": "lesson", "lesson_id": lessons[0]},
                "reason_code": None,
                "reason_text": None,
            },
            "reason_code": "completion_order_blocked",
            "reason_text": None,
        }
        assert (
            payload["continue_learning"]["recovery_action"]["action"]["lesson_id"]
            == navigation_state.recovery_lesson["lesson_id"]
        )
        assert payload["continue_learning"]["cta"]["action"] is None
        assert payload["continue_learning"]["target"]["lesson_id"] == lessons[2]
        assert (
            payload["continue_learning"]["recovery_target"]["lesson_id"] == lessons[0]
        )

        after_pointer = (
            await continue_learning_service.read_current_continue_learning_pointer(
                user_id=user_id,
            )
        )
        assert after_pointer == before_pointer
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_continue_learning_locked_target_has_no_fallback_action(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_continue_locked_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_continue_locked_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Continue Learning Locked",
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=1,
        )
        await _record_continue_learning(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[1],
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_unavailable(payload["continue_learning"])
        assert payload["ongoing_courses"][0]["next_lesson"]["id"] == lessons[0]
        assert payload["continue_learning"]["cta"]["action"] is None
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


@pytest.mark.parametrize("invalid_state", ["retired", "unpublished", "unenrolled"])
async def test_home_entry_continue_learning_invalid_targets_fail_closed(
    async_client,
    invalid_state: str,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_continue_{invalid_state}_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=(
                f"home_entry_continue_{invalid_state}_teacher_"
                f"{uuid4().hex[:8]}@example.com"
            ),
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title=f"Continue Learning {invalid_state}",
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=1)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=1,
        )
        await _record_continue_learning(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[0],
        )

        if invalid_state == "retired":
            await _execute_home_entry_sql(
                """
                update app.lessons
                   set retired = true,
                       retired_at = now(),
                       retired_by = %s::uuid,
                       retirement_reason = 'continue learning test retirement'
                 where id = %s::uuid
                """,
                (teacher_id, lessons[0]),
            )
        elif invalid_state == "unpublished":
            await _execute_home_entry_sql(
                """
                update app.courses
                   set visibility = 'draft'::app.course_visibility
                 where id = %s::uuid
                """,
                (course["id"],),
            )
        elif invalid_state == "unenrolled":
            await _execute_home_entry_sql(
                """
                delete from app.course_enrollments
                 where user_id = %s::uuid
                   and course_id = %s::uuid
                """,
                (user_id, course["id"]),
            )
        else:
            raise AssertionError(f"Unhandled invalid state: {invalid_state}")

        await _override_app_entry(user_id)
        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_unavailable(payload["continue_learning"])
        assert payload["continue_learning"]["cta"]["action"] is None
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_optional_additive_lesson_does_not_reduce_existing_progress(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_optional_existing_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_optional_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Optional Existing")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(
            course["id"],
            count=2,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            current_unlock_position=3,
        )
        for lesson_id in lessons:
            await _insert_completion(
                user_id=user_id,
                course_id=course["id"],
                lesson_id=lesson_id,
                completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            )
        await _insert_lesson(
            course["id"],
            lesson_title="Optional Enrichment",
            position=3,
            created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_start_payload(
            payload["continue_learning"],
            lesson_id=lessons[0],
            course_id=course["id"],
            course_title="Optional Existing",
            lesson_title="Lesson 1",
        )
        assert payload["ongoing_courses"] == []
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_future_learner_counts_appended_lesson_as_current_path(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_optional_future_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_future_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Optional Future")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(
            course["id"],
            count=2,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        appended_lesson_id = await _insert_lesson(
            course["id"],
            lesson_title="Future Path Lesson",
            position=3,
            created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 4, tzinfo=timezone.utc),
            current_unlock_position=3,
        )
        for lesson_id in lessons:
            await _insert_completion(
                user_id=user_id,
                course_id=course["id"],
                lesson_id=lesson_id,
                completed_at=datetime(2026, 1, 4, tzinfo=timezone.utc),
            )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["ongoing_courses"]) == 1
        item = payload["ongoing_courses"][0]
        _assert_home_entry_course_shape(item)
        assert item["progress"]["completed_lesson_count"] == 2
        assert item["progress"]["total_lesson_count"] == 3
        assert item["progress"]["available_lesson_count"] == 3
        assert item["progress"]["percent"] == pytest.approx(2 / 3)
        assert item["next_lesson"]["id"] == appended_lesson_id
        assert item["next_lesson"]["position"] == 3
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_intro_progress_ignores_optional_additive_lesson_for_existing_learner() -> (
    None
):
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"intro_optional_existing_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"intro_optional_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Intro Optional Existing",
            required_enrollment_source="intro",
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(
            course["id"],
            count=2,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        enrollment_id = await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        for lesson_id in lessons:
            await _insert_completion(
                user_id=user_id,
                course_id=course["id"],
                lesson_id=lesson_id,
                completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            )
        await _insert_lesson(
            course["id"],
            lesson_title="Optional Intro Enrichment",
            position=3,
            created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )

        rows = await courses_repo.list_intro_selection_progress_rows(user_id=user_id)
        assert len(rows) == 1
        row = rows[0]
        assert row["max_lesson_position"] == 2
        assert row["lesson_count"] == 2
        assert row["completed_lesson_count"] == 2

        intro_drip_state = await courses_repo.get_active_intro_drip_state(user_id)
        assert intro_drip_state["is_in_any_intro_drip"] is True

        candidate = (
            await lesson_completions.get_intro_final_lesson_auto_completion_candidate(
                enrollment_id=enrollment_id
            )
        )
        assert candidate is not None
        assert str(candidate["final_lesson_id"]) == lessons[-1]
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_read_model_excludes_fully_completed_course() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_complete_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_complete_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Complete")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        for index, lesson_id in enumerate(lessons, start=1):
            await _insert_completion(
                user_id=user_id,
                course_id=course["id"],
                lesson_id=lesson_id,
                completed_at=datetime(2026, 1, index, tzinfo=timezone.utc),
            )

        rows = await courses_repo.list_home_entry_ongoing_course_rows(
            user_id=user_id,
        )

        assert rows == []
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_read_model_excludes_locked_only_course() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_locked_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_locked_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(teacher_id=teacher_id, title="Locked")
        course_ids.append(course["id"])
        await _insert_lessons(course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=0,
        )

        rows = await courses_repo.list_home_entry_ongoing_course_rows(
            user_id=user_id,
        )

        assert rows == []
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_read_model_ranks_deterministically_and_limits_to_two() -> (
    None
):
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_rank_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_rank_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        first = await _insert_course(teacher_id=teacher_id, title="Rank First")
        second = await _insert_course(teacher_id=teacher_id, title="Rank Second")
        third = await _insert_course(teacher_id=teacher_id, title="Rank Third")
        course_ids.extend([first["id"], second["id"], third["id"]])
        first_lessons = await _insert_lessons(first["id"], count=2)
        second_lessons = await _insert_lessons(second["id"], count=2)
        third_lessons = await _insert_lessons(third["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=first["id"],
            granted_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=second["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=third["id"],
            granted_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            current_unlock_position=2,
        )
        await _insert_completion(
            user_id=user_id,
            course_id=second["id"],
            lesson_id=second_lessons[0],
            completed_at=datetime(2026, 1, 4, tzinfo=timezone.utc),
        )
        await _insert_completion(
            user_id=user_id,
            course_id=third["id"],
            lesson_id=third_lessons[0],
            completed_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )

        rows = await courses_repo.list_home_entry_ongoing_course_rows(
            user_id=user_id,
            limit=2,
        )

        assert [row["course_id"] for row in rows] == [first["id"], second["id"]]
        assert all("next_lesson_id" not in row for row in rows)
        first_state = (
            await lesson_progression_navigation_service.read_course_navigation_state(
                user_id=user_id,
                course_id=first["id"],
            )
        )
        second_state = (
            await lesson_progression_navigation_service.read_course_navigation_state(
                user_id=user_id,
                course_id=second["id"],
            )
        )
        assert first_state.earliest_incomplete_lesson is not None
        assert second_state.earliest_incomplete_lesson is not None
        assert first_state.earliest_incomplete_lesson["lesson_id"] == first_lessons[0]
        assert second_state.earliest_incomplete_lesson["lesson_id"] == second_lessons[1]
        assert len(rows) == 2
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_view_route_projects_intro_next_lesson_release(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    granted_at = datetime.now(timezone.utc) - timedelta(days=1)
    expected_unlock_at = granted_at + timedelta(days=3)
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_intro_release_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_intro_release_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Intro Moon Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        enrollment_id = await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=granted_at,
            current_unlock_position=1,
        )
        await _insert_completion(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[0],
            completed_at=datetime.now(timezone.utc),
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        events = payload["celestial_timeline"]["events"]
        kinds = {item["kind"] for item in events}
        assert kinds == {"next_lesson_release"}
        event = next(
            item for item in events if item["kind"] == "next_lesson_release"
        )
        assert event["event_type"] == "next_lesson_release"
        assert event["title"] == "N\u00e4sta lektion"
        assert event["event_title"] == "N\u00e4sta lektion"
        assert event["event_description"] == (
            "Din n\u00e4sta lektion, Lesson 2, \u00f6ppnas i Intro Moon Course."
        )
        assert event["course_id"] == course["id"]
        assert event["lesson_id"] == lessons[1]
        assert event["course_title"] == "Intro Moon Course"
        assert event["lesson_title"] == "Lesson 2"
        assert event["source_authority"] == "course_access"
        assert event["source_id"] == (
            f"course_access:lesson_release:{enrollment_id}:{lessons[1]}"
        )
        assert event["unlock_at"] == event["occurs_at"]
        assert datetime.fromisoformat(event["unlock_at"]) == expected_unlock_at
        assert datetime.fromisoformat(event["display_unlock_at"]) == (
            expected_unlock_at.replace(hour=5, minute=30, second=0, microsecond=0)
        )
        # `is_next` marks one event. Her running explicit course locks the
        # catalog (global axis, V2_0168), so there is no selection event to
        # outrank the release: the lesson that opens in three days is what she
        # can act on next.
        assert event["is_next"] is True
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_next_lesson_release_uses_custom_drip_offsets() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    granted_at = datetime.now(timezone.utc) - timedelta(days=1)
    expected_unlock_at = granted_at + timedelta(days=5)
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_custom_release_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_custom_release_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Custom Intro Course",
            required_enrollment_source="intro",
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        await _configure_custom_drip_offsets(
            course_id=course["id"],
            lesson_ids=lessons,
            unlock_offset_days_by_position={1: 0, 2: 12, 3: 5},
        )
        enrollment_id = await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=granted_at,
            current_unlock_position=1,
        )

        generated_at = datetime.now(timezone.utc)
        events = await home_entry_view_service._home_next_lesson_release_events(
            user_id=user_id,
            generated_at=generated_at,
            window_start_at=generated_at,
        )

        assert len(events) == 1
        assert str(events[0].course_id) == course["id"]
        assert str(events[0].lesson_id) == lessons[2]
        assert events[0].lesson_title == "Lesson 3"
        assert events[0].source_id == (
            f"course_access:lesson_release:{enrollment_id}:{lessons[2]}"
        )
        assert events[0].unlock_at == expected_unlock_at
        assert events[0].display_unlock_at == expected_unlock_at.replace(
            hour=5,
            minute=30,
            second=0,
            microsecond=0,
        )
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_next_lesson_release_uses_identity_ungranted_lesson() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    granted_at = datetime.now(timezone.utc) - timedelta(days=1)
    expected_unlock_at = granted_at + timedelta(days=3)
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_identity_release_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_identity_release_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Identity Release Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        enrollment_id = await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=granted_at,
            current_unlock_position=3,
        )

        await _ensure_pool_open()
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    delete from app.enrollment_lesson_access
                    where user_id = %s::uuid
                      and course_id = %s::uuid
                      and lesson_id = %s::uuid
                    """,
                    (user_id, course["id"], lessons[1]),
                )
            await conn.commit()

        generated_at = datetime.now(timezone.utc)
        events = await home_entry_view_service._home_next_lesson_release_events(
            user_id=user_id,
            generated_at=generated_at,
            window_start_at=generated_at,
        )

        assert len(events) == 1
        assert str(events[0].course_id) == course["id"]
        assert str(events[0].lesson_id) == lessons[1]
        assert events[0].lesson_title == "Lesson 2"
        assert events[0].source_id == (
            f"course_access:lesson_release:{enrollment_id}:{lessons[1]}"
        )
        assert events[0].unlock_at == expected_unlock_at
        assert events[0].display_unlock_at == expected_unlock_at.replace(
            hour=5,
            minute=30,
            second=0,
            microsecond=0,
        )
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_next_lesson_release_completed_intro_has_no_event() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    granted_at = datetime.now(timezone.utc) - timedelta(days=1)
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_completed_release_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_completed_release_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Completed Intro Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(course["id"])
        await _insert_lessons(course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=granted_at,
            current_unlock_position=3,
        )

        rows = await courses_repo.list_home_entry_next_lesson_release_rows(
            user_id=user_id,
            window_start_at=datetime.now(timezone.utc),
        )

        assert rows == []
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_next_lesson_release_requires_intro_enrollment() -> None:
    rows = await courses_repo.list_home_entry_next_lesson_release_rows(
        user_id=str(uuid4()),
        window_start_at=datetime.now(timezone.utc),
    )

    assert rows == []


async def test_home_entry_celestial_timeline_uses_next_lesson_release_authority(
    monkeypatch,
) -> None:
    course_id = str(uuid4())
    candidate_lesson_id = str(uuid4())
    projected_lesson_id = str(uuid4())
    enrollment_id = str(uuid4())
    first_unlock_at = datetime.now(timezone.utc) + timedelta(days=2)
    projected_display_unlock_at = first_unlock_at.replace(
        hour=6,
        minute=15,
        second=0,
        microsecond=0,
    )
    observed: dict[str, object] = {}
    projection_calls: list[dict[str, str]] = []

    async def _fake_next_lesson_release_rows(**kwargs):
        observed.update(kwargs)
        return [
            {
                "course_id": course_id,
                "enrollment_id": enrollment_id,
                "course_title": "Moon Course",
                "lesson_id": candidate_lesson_id,
                "lesson_title": "Candidate lesson",
            },
        ]

    async def _fake_lesson_release_projection(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
    ):
        projection_calls.append(
            {"user_id": user_id, "course_id": course_id, "lesson_id": lesson_id}
        )
        return _home_lesson_release_projection(
            course_id=course_id,
            enrollment_id=enrollment_id,
            lesson_id=projected_lesson_id,
            lesson_position=2,
            lesson_title="Projected lesson",
            unlock_at=first_unlock_at,
            display_unlock_at=projected_display_unlock_at,
        )

    monkeypatch.setattr(
        courses_repo,
        "list_home_entry_next_lesson_release_rows",
        _fake_next_lesson_release_rows,
    )
    monkeypatch.setattr(
        home_entry_view_service.courses_service,
        "read_course_access_lesson_release_projection",
        _fake_lesson_release_projection,
    )
    _install_intro_selection_state(monkeypatch)

    user_id = str(uuid4())
    timeline = await home_entry_view_service._celestial_timeline_projection(user_id)

    assert observed["limit"] == 1
    assert timeline.window_end_at > timeline.window_start_at
    assert len(timeline.events) == 1
    assert projection_calls == [
        {
            "user_id": user_id,
            "course_id": course_id,
            "lesson_id": candidate_lesson_id,
        }
    ]
    first_event = timeline.events[0]
    assert first_event.kind == "next_lesson_release"
    assert first_event.event_type == "next_lesson_release"
    assert first_event.title == "N\u00e4sta lektion"
    assert first_event.event_title == "N\u00e4sta lektion"
    assert first_event.event_description == (
        "Din n\u00e4sta lektion, Projected lesson, \u00f6ppnas i Moon Course."
    )
    assert first_event.subtitle == "Projected lesson · Moon Course"
    assert str(first_event.lesson_id) == projected_lesson_id
    assert str(first_event.course_id) == course_id
    assert first_event.lesson_title == "Projected lesson"
    assert first_event.course_title == "Moon Course"
    assert first_event.source_authority == "course_access"
    assert first_event.source_id == (
        f"course_access:lesson_release:{enrollment_id}:{projected_lesson_id}"
    )
    assert first_event.unlock_at == first_unlock_at
    assert first_event.occurs_at == first_unlock_at
    assert first_event.display_unlock_at == projected_display_unlock_at
    assert first_event.is_next is True


def test_home_entry_does_not_compute_lesson_release_timing() -> None:
    service_source = inspect.getsource(home_entry_view_service)
    repo_source = inspect.getsource(
        courses_repo.list_home_entry_next_lesson_release_rows
    )

    assert "def _display_unlock_at" not in service_source
    assert "replace(hour=5" not in service_source
    assert "unlock_offset_days" not in repo_source
    assert "make_interval" not in repo_source
    assert "resolve_course_drip_mode" not in repo_source


async def test_home_entry_intro_selection_unlocked_emits_purple_event(
    monkeypatch,
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [{"course_id": "intro-course-2"}],
        },
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.projection_version == "home_constellation_events_v1"
    assert timeline.generated_at is not None
    assert timeline.density_policy_version == "home_constellation_density_v2"
    assert len(timeline.events) == 1
    event = timeline.events[0]
    assert event.event_id == "intro_selection_available"
    assert event.category == "lesson_release"
    assert event.kind == "intro_selection_available"
    assert event.source_authority == "intro_selection_state"
    assert event.source_id == "current_user"
    assert event.state == "current"
    assert event.is_next is True
    assert event.style is not None
    assert event.style.token == "constellation.purple"
    assert event.style.semantic_color == "purple"
    assert event.countdown is not None
    assert event.countdown.mode == "none"
    assert event.action is not None
    assert event.action.type == "open_intro_selection"
    assert event.action.enabled is True
    assert event.action.label_text_id is None
    assert event.action.target == {"route": "/course-intro-redirect"}
    assert event.payload == {
        "intro_selection": {
            "selection_locked": False,
            "eligible_course_count": 1,
        }
    }


_HOME_OWN_INTRO_ENROLLMENT_ID = "99999999-9999-4999-8999-999999999999"


def _completed_intro_progress_row(
    course_id: str = _HOME_INTRO_COURSE_ID,
    *,
    course_slug: str = "own-completed-intro",
    course_title: str = "Own Completed Intro",
):
    # Shaped like `list_intro_selection_progress_rows`: an explicit intro row
    # that has ENDED (has_incomplete_drip False) with every lesson completed.
    return {
        "enrollment_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
        "course_id": course_id,
        "course_slug": course_slug,
        "course_title": course_title,
        "has_incomplete_drip": False,
        "current_unlock_position": 3,
        "max_lesson_position": 3,
        "lesson_count": 3,
        "completed_lesson_count": 3,
    }


def _incomplete_intro_progress_row(
    course_id: str,
    *,
    course_slug: str = "own-running-intro",
    course_title: str = "Own Running Intro",
    completed_lesson_count: int = 1,
):
    # An active explicit introductory enrollment has incomplete drip content.
    return {
        "enrollment_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
        "course_id": course_id,
        "course_slug": course_slug,
        "course_title": course_title,
        "has_incomplete_drip": True,
        "current_unlock_position": 1,
        "max_lesson_position": 3,
        "lesson_count": 3,
        "completed_lesson_count": completed_lesson_count,
    }


async def test_home_entry_intro_explore_recommendation_names_no_course(
    monkeypatch,
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    first_course_id = "66666666-6666-4666-8666-666666666666"
    second_course_id = "77777777-7777-4777-8777-777777777777"
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": second_course_id,
                    "slug": "zeta-symboler",
                    "title": "Zeta symboler",
                    "description": "Backend Zeta description.",
                },
                {
                    "id": first_course_id,
                    "slug": "alpha-intuition",
                    "title": "Alpha intuition",
                    "description": "Backend Alpha description.",
                },
            ],
        },
        progress_rows=[_completed_intro_progress_row()],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.projection_version == "home_constellation_events_v1"
    assert timeline.density_policy_version == "home_constellation_density_v2"
    assert [event.kind for event in timeline.events] == ["intro_explore_recommendation"]
    event = timeline.events[0]
    assert event.event_id == "intro_explore_recommendation"
    assert event.category == "lesson_release"
    assert event.source_authority == "intro_selection_state"
    assert event.source_id == "intro_selection_state:explore"
    assert event.title == "Du har gjort klart din introduktionskurs — välj nästa"
    assert event.style is not None
    assert event.style.token == "constellation.purple"
    assert event.countdown is not None
    assert event.countdown.mode == "none"

    # The choice is hers: no course id, title or subtitle anywhere.
    assert event.course_id is None
    assert event.course_title is None
    assert event.subtitle is None

    assert event.action is not None
    assert event.action.type == "open_intro_selection"
    assert event.action.enabled is True
    assert event.action.label_text_id == (
        "home.intro_explore_recommendation.cta.open_intro_selection"
    )
    assert event.action.label == "Välj nästa introduktionskurs"
    # The same door the other four surfaces open.
    assert event.action.target == {"route": "/course-intro-redirect"}

    assert event.payload == {
        "path": "explore",
        "policy_version": "intro_exploration_recommendation.v2",
        "eligible_course_count": 2,
        "selectable_course_count": 2,
    }

    # Belt and braces: neither course leaks through any other field.
    serialized = event.model_dump_json()
    for leaked in (
        first_course_id,
        second_course_id,
        "alpha-intuition",
        "zeta-symboler",
        "Alpha intuition",
        "Zeta symboler",
    ):
        assert leaked not in serialized, f"the event still names a course: {leaked}"


async def test_home_entry_intro_explore_counts_only_what_she_can_still_choose(
    monkeypatch,
) -> None:
    """The exclusion survived the change — it just decides a count, not a course.

    Completed and already-enrolled intro courses are not hers to choose again.
    That used to select the target; now it decides whether there is anything
    left to say and how much, while the door stays the same door.
    """
    _install_no_home_next_lesson_release_rows(monkeypatch)
    completed_course_id = _HOME_INTRO_COURSE_ID
    enrolled_course_id = "88888888-8888-4888-8888-888888888888"
    target_course_id = "99999999-9999-4999-8999-999999999999"
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": completed_course_id,
                    "slug": "aaa-completed",
                    "title": "Completed Intro",
                    "description": "Should be excluded.",
                },
                {
                    "id": enrolled_course_id,
                    "slug": "bbb-enrolled",
                    "title": "Enrolled Intro",
                    "description": "Should also be excluded.",
                },
                {
                    "id": target_course_id,
                    "slug": "ccc-target",
                    "title": "Target Intro",
                    "description": "Backend target description.",
                },
            ],
        },
        progress_rows=[
            _completed_intro_progress_row(completed_course_id),
            _incomplete_intro_progress_row(enrolled_course_id),
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert [event.kind for event in timeline.events] == ["intro_explore_recommendation"]
    event = timeline.events[0]
    assert event.event_id == "intro_explore_recommendation"
    assert event.action is not None
    assert event.action.target == {"route": "/course-intro-redirect"}
    # Three eligible, two of them already hers: one left to choose.
    assert event.payload["eligible_course_count"] == 3
    assert event.payload["selectable_course_count"] == 1
    assert "course_id" not in event.action.target


@pytest.mark.parametrize("selection_locked", [False, True])
@pytest.mark.parametrize("eligible_count", [0, 1, 2])
@pytest.mark.parametrize(
    "progress_case",
    ["none", "completed_other", "incomplete_other", "completed_eligible", "mixed"],
)
async def test_the_two_intro_surfaces_can_never_render_together(
    monkeypatch, selection_locked, eligible_count, progress_case
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    eligible_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    other_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    catalog = [
        {
            "id": eligible_id,
            "slug": "aaa-eligible",
            "title": "Eligible Intro",
            "description": "Backend description.",
        },
        {
            "id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
            "slug": "ccc-second",
            "title": "Second Intro",
            "description": "Backend description.",
        },
    ]
    progress_rows = {
        "none": [],
        "completed_other": [_completed_intro_progress_row(other_id)],
        "incomplete_other": [_incomplete_intro_progress_row(other_id)],
        "completed_eligible": [_completed_intro_progress_row(eligible_id)],
        "mixed": [
            _completed_intro_progress_row(other_id),
            _incomplete_intro_progress_row(eligible_id),
        ],
    }[progress_case]

    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": selection_locked,
            "selection_lock_reason": "incomplete_drip" if selection_locked else None,
            "eligible_courses": catalog[:eligible_count],
        },
        progress_rows=progress_rows,
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    kinds = [event.kind for event in timeline.events]

    assert not (
        "intro_explore_recommendation" in kinds
        and "intro_selection_available" in kinds
    ), (
        "both intro surfaces reached the same learner at the same moment — "
        f"locked={selection_locked} eligible={eligible_count} "
        f"progress={progress_case} kinds={kinds}"
    )


async def test_the_two_intro_surfaces_do_each_occur_somewhere_in_that_space(
    monkeypatch,
) -> None:
    """The guard above must not be passing because neither surface ever appears.

    A never-both assertion over a space where one of them can never render is
    the same empty proof as the stranded-learners comparator that asked a
    function whether it agreed with itself. Both cases are produced here, from
    the same fixture shape the parametrised guard uses.
    """
    eligible = [
        {
            "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            "slug": "aaa-eligible",
            "title": "Eligible Intro",
            "description": "Backend description.",
        },
    ]
    other_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

    # She has finished an intro course: the explore surface speaks.
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": eligible,
        },
        progress_rows=[_completed_intro_progress_row(other_id)],
    )
    explore = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    assert [e.kind for e in explore.events] == ["intro_explore_recommendation"]

    # She has finished nothing: the aggregate surface speaks instead.
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": eligible,
        },
        progress_rows=[],
    )
    aggregate = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    assert [e.kind for e in aggregate.events] == ["intro_selection_available"]


async def test_the_uncompleted_voice_never_says_nasta(monkeypatch) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                    "slug": "aaa-eligible",
                    "title": "Eligible Intro",
                    "description": "Backend description.",
                },
            ],
        },
        # No completed intro course: this is the voice under test.
        progress_rows=[],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    assert [event.kind for event in timeline.events] == ["intro_selection_available"]
    event = timeline.events[0]

    spoken = " ".join(
        part
        for part in (
            event.title,
            event.subtitle,
            event.description,
            event.action.label if event.action else None,
        )
        if part
    )
    assert "nästa" not in spoken.lower(), (
        "the surface shown before she has completed anything says \"nästa\" — "
        f"the word has no referent for her: {spoken!r}"
    )

    # The stale pointer is gone too: this action used to carry the family
    # progression text id, whose catalog entry is the removed sentence.
    assert event.action is not None
    assert event.action.label_text_id is None, (
        "the action still points at a catalog entry — check what that entry "
        "says before trusting the label above"
    )


async def test_the_completed_voice_is_where_nasta_belongs(monkeypatch) -> None:
    """Check the complementary case to keep both branches consistent."""
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                    "slug": "aaa-eligible",
                    "title": "Eligible Intro",
                    "description": "Backend description.",
                },
            ],
        },
        progress_rows=[
            _completed_intro_progress_row("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    assert [event.kind for event in timeline.events] == [
        "intro_explore_recommendation"
    ]
    event = timeline.events[0]

    assert event.title == "Du har gjort klart din introduktionskurs — välj nästa"
    assert event.action is not None
    assert "nästa" in (event.action.label or "").lower()


async def test_the_never_both_guard_has_teeth(monkeypatch) -> None:
    """Take the suppression away and both surfaces DO reach her.

    Without this the guard above could be passing for the wrong reason — some
    unrelated ordering, a density policy, a coincidence of fixtures — and would
    keep passing on the day the suppression was dropped. Here the one thing
    that is supposed to be holding the two apart is removed, and the failure it
    is supposed to prevent is produced on purpose.
    """
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                    "slug": "aaa-eligible",
                    "title": "Eligible Intro",
                    "description": "Backend description.",
                },
            ],
        },
        progress_rows=[
            _completed_intro_progress_row("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
        ],
    )

    real_read = (
        home_entry_view_service.intro_exploration_recommendation_service.read_intro_explore_recommendation
    )

    async def _read_without_suppression(**kwargs):
        projection = await real_read(**kwargs)
        return SimpleNamespace(
            event=projection.event,
            suppress_intro_selection_available=False,
        )

    monkeypatch.setattr(
        home_entry_view_service.intro_exploration_recommendation_service,
        "read_intro_explore_recommendation",
        _read_without_suppression,
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    kinds = {event.kind for event in timeline.events}

    assert "intro_explore_recommendation" in kinds
    assert "intro_selection_available" in kinds, (
        "removing the suppression did not produce both surfaces — the "
        "never-both guard is measuring something other than the suppression"
    )


async def test_home_entry_intro_explore_falls_back_to_her_latest_course_when_nothing_is_left_to_choose(
    monkeypatch,
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    completed_course_id = _HOME_INTRO_COURSE_ID
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": completed_course_id,
                    "slug": "aaa-completed",
                    "title": "Completed Intro",
                    "description": "Already hers.",
                },
            ],
        },
        progress_rows=[
            _completed_intro_progress_row(
                completed_course_id,
                course_slug="aaa-completed",
                course_title="Completed Intro",
            )
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert [event.kind for event in timeline.events] == ["lesson_unlock"]
    event = timeline.events[0]
    assert event.source_authority == "intro_course_entry"
    assert event.category == "lesson_release"
    assert event.title == "Completed Intro"
    assert event.subtitle == "Din senaste introkurs"
    assert event.style is not None and event.style.token == "constellation.purple"
    assert event.countdown is not None and event.countdown.mode == "none"
    assert event.action is not None
    assert event.action.type == "open_course_entry"
    assert event.action.enabled is True
    assert event.action.label == "Gå till kursen"
    assert event.action.target == {
        "course_slug": "aaa-completed",
        "course_id": completed_course_id,
    }
    assert str(event.course_id) == completed_course_id
    assert event.lesson_id is None


async def test_home_entry_intro_explore_suppresses_aggregate_intro_selection(
    monkeypatch,
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [
                {
                    "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                    "slug": "explore-intro",
                    "title": "Explore Intro",
                    "description": "Backend explore description.",
                },
            ],
        },
        progress_rows=[_completed_intro_progress_row()],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert [event.kind for event in timeline.events] == ["intro_explore_recommendation"]
    assert "intro_selection_available" not in {event.kind for event in timeline.events}


@pytest.mark.parametrize(
    "selection_state",
    [
        pytest.param(
            {
                "selection_locked": True,
                "selection_lock_reason": "incomplete_drip",
                "eligible_courses": [{"course_id": "intro-course-2"}],
            },
            id="incomplete_drip",
        ),
        pytest.param(
            {
                "selection_locked": True,
                "selection_lock_reason": "inactive_transition_window",
                "eligible_courses": [{"course_id": "intro-course-2"}],
            },
            id="inactive_transition_window",
        ),
        pytest.param(
            {
                "selection_locked": False,
                "selection_lock_reason": None,
                "eligible_courses": [],
            },
            id="no_eligible_courses",
        ),
    ],
)
async def test_home_entry_intro_selection_unavailable_omits_event(
    monkeypatch,
    selection_state: dict[str, object],
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(monkeypatch, state=selection_state)

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.events == []
    assert timeline.projection_version is None
    assert timeline.generated_at is None
    assert timeline.density_policy_version is None


async def test_home_entry_intro_selection_coexists_with_special_offer(
    monkeypatch,
) -> None:
    _install_home_special_offer_config(
        monkeypatch,
        mode="emit_action",
        checkout_enabled=True,
    )
    now = datetime.now(timezone.utc)
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(generated_at=now),
        ],
        intro_selection_state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [{"course_id": "intro-course-2"}],
        },
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.projection_version == "home_constellation_events_v1"
    assert timeline.density_policy_version == "home_constellation_density_v2"
    assert [event.kind for event in timeline.events] == [
        "intro_completion_special_offer",
        "intro_selection_available",
    ]
    assert [event.category for event in timeline.events] == [
        "special_offer",
        "lesson_release",
    ]
    special_offer_event, intro_selection_event = timeline.events
    assert special_offer_event.style is not None
    assert special_offer_event.style.token == "constellation.green"
    assert special_offer_event.action is not None
    assert special_offer_event.action.type == "open_special_offer"
    assert special_offer_event.action.enabled is True
    assert special_offer_event.action.target == _home_special_offer_target()
    assert intro_selection_event.style is not None
    assert intro_selection_event.style.token == "constellation.purple"
    assert intro_selection_event.action is not None
    assert intro_selection_event.action.type == "open_intro_selection"
    assert intro_selection_event.action.target == {"route": "/course-intro-redirect"}


async def test_home_entry_intro_explore_coexists_with_deepen_special_offer(
    monkeypatch,
) -> None:
    _install_home_special_offer_config(
        monkeypatch,
        mode="emit_action",
        checkout_enabled=True,
    )
    now = datetime.now(timezone.utc)
    explore_course_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    explore_state = {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": [
            {
                "id": explore_course_id,
                "slug": "explore-intro",
                "title": "Explore Intro",
                "description": "Backend explore description.",
            },
        ],
    }
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(generated_at=now),
        ],
        intro_selection_state=explore_state,
    )
    _install_intro_selection_state(
        monkeypatch,
        state=explore_state,
        progress_rows=[_completed_intro_progress_row()],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    events_by_kind = {event.kind: event for event in timeline.events}
    assert set(events_by_kind) == {
        "intro_explore_recommendation",
        "intro_completion_special_offer",
    }
    assert events_by_kind["intro_explore_recommendation"].payload["path"] == "explore"
    assert events_by_kind["intro_completion_special_offer"].payload["path"] == "deepen"
    assert "intro_selection_available" not in {event.kind for event in timeline.events}
    assert {event.source_authority for event in timeline.events} == {
        "intro_selection_state",
        "intro_transition_milestone",
    }


async def test_home_entry_intro_selection_disappears_after_next_intro_selected(
    monkeypatch,
) -> None:
    _install_no_home_next_lesson_release_rows(monkeypatch)
    selection_state: dict[str, object] = {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": [{"course_id": "intro-course-2"}],
    }

    async def _read_intro_selection_state(**kwargs):
        del kwargs
        return selection_state

    monkeypatch.setattr(
        home_entry_view_service.intro_course_progression_service,
        "read_intro_selection_state",
        _read_intro_selection_state,
    )

    async def _list_intro_selection_progress_rows(**kwargs):
        del kwargs
        return []

    monkeypatch.setattr(
        courses_repo,
        "list_intro_selection_progress_rows",
        _list_intro_selection_progress_rows,
    )

    before_selection = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )
    selection_state = {
        "selection_locked": True,
        "selection_lock_reason": "active_intro_course",
        "eligible_courses": [],
    }
    after_selection = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert [event.kind for event in before_selection.events] == [
        "intro_selection_available"
    ]
    assert [
        event.kind
        for event in after_selection.events
        if event.kind == "intro_selection_available"
    ] == []


async def test_home_entry_special_offer_events_disabled_do_not_read_source(
    monkeypatch,
    caplog,
) -> None:
    _install_home_special_offer_config(monkeypatch, mode="disabled")
    caplog.set_level(logging.INFO, logger=home_entry_view_service.logger.name)

    async def _fail_list_eligibilities(**kwargs):
        del kwargs
        raise AssertionError("disabled mode must not read special offer eligibilities")

    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(monkeypatch)
    monkeypatch.setattr(
        home_entry_view_service.eligibility_repo,
        "list_home_entry_active_milestone_family_special_offer_eligibilities",
        _fail_list_eligibilities,
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.events == []
    assert timeline.projection_version is None
    assert timeline.generated_at is None
    assert timeline.density_policy_version is None
    assert _home_special_offer_observability_payloads(caplog) == []


async def test_home_entry_special_offer_shadow_evaluates_without_emitting(
    monkeypatch,
    caplog,
) -> None:
    _install_home_special_offer_config(
        monkeypatch,
        mode="shadow",
        checkout_enabled=True,
    )
    caplog.set_level(logging.INFO, logger=home_entry_view_service.logger.name)
    now = datetime.now(timezone.utc)
    calls: dict[str, int] = {}
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(generated_at=now),
        ],
        calls=calls,
    )
    monkeypatch.setattr(
        "app.logging_context.sentry_sdk.set_user",
        lambda user: None,
    )

    token = push_request_context("home-special-offer-shadow-request")
    try:
        set_user_context(_HOME_USER_ID)
        timeline = await home_entry_view_service._celestial_timeline_projection(
            _HOME_USER_ID
        )
    finally:
        set_user_context(None)
        pop_request_context(token)

    assert calls == {"eligibility": 1, "eligibility_limit": 1, "readiness": 1}
    assert timeline.events == []
    assert timeline.projection_version is None
    payloads = _home_special_offer_observability_payloads(caplog)
    assert len(payloads) == 1
    payload = payloads[0]
    assert payload["event"] == "home_constellation_special_offer_evaluation"
    assert payload["mode"] == "shadow"
    assert payload["request_trace_id"] == "home-special-offer-shadow-request"
    assert payload["user_identifier"] == "omitted"
    assert payload["active_eligibility_candidate_count"] == 1
    assert payload["omitted_counts_by_reason"] == {}
    assert payload["would_emit_count"] == 1
    assert payload["readiness_status_counts"] == {"ready": 1}
    assert payload["action_availability_counts"] == {"available": 1}
    assert payload["emitted_count"] == 0
    assert payload["read_only"] is True
    assert payload["checkout_calls_invoked"] is False
    assert payload["write_calls_invoked"] is False
    assert payload["latency_ms"] >= 0

    raw_log_text = _home_special_offer_observability_log_text(caplog)
    assert _HOME_USER_ID not in raw_log_text
    assert _HOME_ELIGIBILITY_ID not in raw_log_text
    assert _HOME_SPECIAL_OFFER_ID not in raw_log_text
    assert "Backend Special Offer" not in raw_log_text
    for record in caplog.records:
        if hasattr(record, "home_constellation_special_offer"):
            assert record.user_id == "redacted"


async def test_home_entry_special_offer_shadow_observability_reports_omitted_reason(
    monkeypatch,
    caplog,
) -> None:
    _install_home_special_offer_config(monkeypatch, mode="shadow")
    caplog.set_level(logging.INFO, logger=home_entry_view_service.logger.name)
    now = datetime.now(timezone.utc)
    calls: dict[str, int] = {}
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(
                generated_at=now,
                action_status="blocked",
            ),
        ],
        calls=calls,
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert calls == {"eligibility": 1, "eligibility_limit": 1}
    assert timeline.events == []
    payloads = _home_special_offer_observability_payloads(caplog)
    assert len(payloads) == 1
    payload = payloads[0]
    assert payload["mode"] == "shadow"
    assert payload["active_eligibility_candidate_count"] == 1
    assert payload["omitted_counts_by_reason"] == {"action_blocked": 1}
    assert payload["would_emit_count"] == 0
    assert payload["readiness_status_counts"] == {}
    assert payload["action_availability_counts"] == {}
    assert payload["emitted_count"] == 0
    assert payload["read_only"] is True
    assert payload["checkout_calls_invoked"] is False
    assert payload["write_calls_invoked"] is False


async def test_home_entry_special_offer_emit_disabled_builds_green_event(
    monkeypatch,
) -> None:
    _install_home_special_offer_config(monkeypatch, mode="emit_disabled")
    now = datetime.now(timezone.utc)
    eligibility_row = _home_special_offer_eligibility_row(generated_at=now)
    assert "completed_lesson_count" not in eligibility_row
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            eligibility_row,
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.projection_version == "home_constellation_events_v1"
    assert timeline.generated_at is not None
    assert timeline.density_policy_version == "home_constellation_density_v2"
    assert len(timeline.events) == 1
    event = timeline.events[0]
    assert event.category == "special_offer"
    assert event.kind == "intro_completion_special_offer"
    assert event.source_authority == "intro_transition_milestone"
    assert event.source_id == _HOME_ELIGIBILITY_ID
    assert event.title == "Backend Special Offer"
    assert event.subtitle == "Backend-owned product tagline."
    assert event.description == "Backend-owned product description."
    assert event.style is not None
    assert event.style.token == "constellation.green"
    assert event.style.semantic_color == "green"
    assert event.countdown is not None
    assert event.countdown.mode == "until_ends"
    assert event.countdown.target_at == event.ends_at
    assert event.action is not None
    assert event.action.type == "open_special_offer"
    assert event.action.enabled is False
    assert event.action.label_text_id == "discovery.special_offer.cta.view_package"
    assert event.action.target == _home_special_offer_target()
    assert event.payload is not None
    assert event.payload["path"] == "deepen"
    assert event.payload["source_refs"]["intro_enrollment_id"] == _HOME_ENROLLMENT_ID
    assert event.payload["source_refs"]["intro_course_id"] == _HOME_INTRO_COURSE_ID
    assert event.payload["source_refs"]["eligibility_source_authority"] == (
        "intro_transition_milestone"
    )
    assert event.payload["source_refs"]["course_group_id"] == _HOME_COURSE_GROUP_ID
    assert event.payload["source_refs"]["premium_offer_family_binding_id"] == (
        _HOME_PREMIUM_OFFER_FAMILY_BINDING_ID
    )
    assert event.is_next is True


async def test_home_entry_special_offer_emit_action_requires_readiness_posture(
    monkeypatch,
) -> None:
    _install_home_special_offer_config(
        monkeypatch,
        mode="emit_action",
        checkout_enabled=True,
    )
    now = datetime.now(timezone.utc)
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(generated_at=now),
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert len(timeline.events) == 1
    event = timeline.events[0]
    assert event.action is not None
    assert event.action.enabled is True
    assert event.action.target == _home_special_offer_target()


@pytest.mark.parametrize(
    "overrides",
    [
        {"eligibility_ends_at": datetime.now(timezone.utc)},
        {"consumed_at": datetime.now(timezone.utc)},
        {"revoked_at": datetime.now(timezone.utc)},
        {"action_status": "blocked"},
        {"user_id": "66666666-6666-4666-8666-666666666666"},
        {"premium_offer_family_binding_id": None},
        {"eligibility_source_authority": "lesson_completion"},
    ],
)
async def test_home_entry_special_offer_unsafe_eligibility_rows_are_omitted(
    monkeypatch,
    overrides: dict[str, object],
) -> None:
    _install_home_special_offer_config(monkeypatch, mode="emit_disabled")
    now = datetime.now(timezone.utc)
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(
                generated_at=now,
                **overrides,
            ),
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.events == []


@pytest.mark.parametrize(
    "readiness_overrides",
    [
        {"lifecycle_status": "draft"},
        {"commerce_mapping_current": False},
        {"sellable": False},
        {"checkout_ready": False},
        {"product_title": ""},
    ],
)
async def test_home_entry_special_offer_not_ready_is_omitted(
    monkeypatch,
    readiness_overrides: dict[str, object],
) -> None:
    _install_home_special_offer_config(monkeypatch, mode="emit_disabled")
    now = datetime.now(timezone.utc)
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(generated_at=now),
        ],
        readiness=_home_special_offer_readiness(**readiness_overrides),
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.events == []


async def test_home_entry_special_offer_emit_action_omits_without_checkout_posture(
    monkeypatch,
) -> None:
    _install_home_special_offer_config(
        monkeypatch,
        mode="emit_action",
        checkout_enabled=False,
    )
    now = datetime.now(timezone.utc)
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[
            _home_special_offer_eligibility_row(generated_at=now),
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.events == []


def test_home_entry_special_offer_generated_at_equals_ends_at_is_past() -> None:
    now = datetime.now(timezone.utc)

    assert (
        home_entry_view_service._celestial_event_state(
            occurs_at=now - timedelta(days=1),
            generated_at=now,
            ends_at=now,
        )
        == "past"
    )


def test_home_entry_special_offer_schema_requires_complete_authority_target() -> None:
    now = datetime.now(timezone.utc)
    target = _home_special_offer_target()
    incomplete_target = dict(target)
    incomplete_target.pop("premium_offer_family_binding_id")

    with pytest.raises(ValueError, match="action target requires"):
        schemas.HomeEntryCelestialEvent(
            event_id=f"special_offer:intro_completion:{_HOME_ELIGIBILITY_ID}",
            category="special_offer",
            kind="intro_completion_special_offer",
            source_authority="intro_transition_milestone",
            source_id=_HOME_ELIGIBILITY_ID,
            title="Backend Special Offer",
            occurs_at=now - timedelta(hours=1),
            ends_at=now + timedelta(days=7),
            state="current",
            style=schemas.HomeEntryCelestialEventStyle(
                token="constellation.green",
                semantic_color="green",
            ),
            countdown=schemas.HomeEntryCelestialCountdown(
                mode="until_ends",
                target_at=now + timedelta(days=7),
            ),
            action=schemas.HomeEntryCelestialAction(
                type="open_special_offer",
                enabled=False,
                label_text_id="discovery.special_offer.cta.view_package",
                target=incomplete_target,
            ),
            payload={},
        )


def test_home_entry_celestial_ordering_dedupe_and_density() -> None:
    now = datetime.now(timezone.utc)
    course_id = str(uuid4())
    lesson_id = str(uuid4())
    special_offer_id = str(uuid4())
    eligibility_id = str(uuid4())
    course_group_id = str(uuid4())
    premium_offer_family_binding_id = str(uuid4())
    lesson_event = schemas.HomeEntryCelestialEvent(
        event_id=f"next_lesson_release:{course_id}:{lesson_id}",
        kind="next_lesson_release",
        title="N\u00e4sta lektion",
        subtitle="Lesson two · Moon Course",
        occurs_at=now + timedelta(days=1),
        state="upcoming",
        course_id=course_id,
        lesson_id=lesson_id,
        course_title="Moon Course",
        lesson_title="Lesson two",
        unlock_at=now + timedelta(days=1),
        display_unlock_at=now + timedelta(days=1),
        event_type="next_lesson_release",
        event_title="N\u00e4sta lektion",
        event_description="Din n\u00e4sta lektion, Lesson two, \u00f6ppnas i Moon Course.",
    )
    special_offer_event = schemas.HomeEntryCelestialEvent(
        event_id=f"special_offer:intro_completion:{eligibility_id}",
        category="special_offer",
        kind="intro_completion_special_offer",
        source_authority="intro_transition_milestone",
        source_id=eligibility_id,
        title="Backend Special Offer",
        occurs_at=now + timedelta(days=1),
        ends_at=now + timedelta(days=7),
        state="upcoming",
        style=schemas.HomeEntryCelestialEventStyle(
            token="constellation.green",
            semantic_color="green",
        ),
        countdown=schemas.HomeEntryCelestialCountdown(
            mode="until_ends",
            target_at=now + timedelta(days=7),
        ),
        action=schemas.HomeEntryCelestialAction(
            type="open_special_offer",
            enabled=False,
            label_text_id="discovery.special_offer.cta.view_package",
            target={
                "eligibility_id": eligibility_id,
                "source_authority": "intro_transition_milestone",
                "course_group_id": course_group_id,
                "premium_offer_family_binding_id": premium_offer_family_binding_id,
                "special_offer_id": special_offer_id,
            },
        ),
        payload={},
    )
    filler_events = [
        lesson_event.model_copy(
            update={
                "event_id": f"next_lesson_release:{course_id}:{uuid4()}",
                "lesson_id": str(uuid4()),
                "occurs_at": now + timedelta(days=index + 2),
                "unlock_at": now + timedelta(days=index + 2),
                "display_unlock_at": now + timedelta(days=index + 2),
            }
        )
        for index in range(12)
    ]

    ordered = home_entry_view_service._mark_next_celestial_event(
        [special_offer_event, lesson_event, special_offer_event, *filler_events]
    )

    assert len(ordered) == 12
    assert ordered[0].kind == "next_lesson_release"
    assert ordered[1].category == "special_offer"
    assert [
        event.event_id
        for event in ordered
        if event.event_id == special_offer_event.event_id
    ] == [special_offer_event.event_id]
    assert ordered[0].is_next is True
    assert all(event.is_next is False for event in ordered[1:])


def test_home_entry_special_offer_projection_does_not_call_write_or_checkout_paths() -> (
    None
):
    source = (
        Path(__file__).resolve().parents[1] / "app/services/home_entry_view_service.py"
    ).read_text(encoding="utf-8")

    assert "validate_checkout_eligibility" not in source
    assert "intro_completion_special_offer_checkout_eligibility" not in source
    assert "special_offer_acquisition_checkout_service" not in source
    assert "record_eligibility_event" not in source
    assert "consume_for_settlement" not in source
    assert "create_checkout_session" not in source
    assert "consume_eligibility_for_order" not in source
    assert "configured_offer_binding" not in source
    assert "intro_completion_special_offer_offer_config_id" not in source
    assert (
        "list_home_entry_active_intro_completion_special_offer_eligibilities"
        not in source
    )
    assert (
        "list_home_entry_active_milestone_family_special_offer_eligibilities" in source
    )


def _live_event_for_classrooms(
    classroom_ids: list[str],
) -> schemas.HomeEntryCelestialEvent:
    now = datetime.now(timezone.utc)
    gathering_id = str(uuid4())
    return schemas.HomeEntryCelestialEvent(
        event_id=f"celestial_gathering:{gathering_id}",
        category="live_event",
        kind="live_session",
        source_authority="backend_gathering_authority",
        source_id=gathering_id,
        title="Dagens livesamling",
        occurs_at=now + timedelta(hours=1),
        ends_at=now + timedelta(hours=2),
        state="upcoming",
        style=schemas.HomeEntryCelestialEventStyle(
            token="constellation.blue",
            semantic_color="blue",
        ),
        countdown=schemas.HomeEntryCelestialCountdown(
            mode="until_occurs",
            target_at=now + timedelta(hours=1),
        ),
        action=schemas.HomeEntryCelestialAction(
            type="open_live_event",
            enabled=False,
            target={
                "gathering_id": gathering_id,
                "join_presence_id": f"join_presence:{gathering_id}",
                "source_authority": "backend_gathering_authority",
                "eligible_classroom_ids": classroom_ids,
                "eligible_classroom_count": len(classroom_ids),
            },
        ),
        payload={},
    )


def _home_classroom_entry(
    classroom_id: str,
    *,
    order_index: int,
) -> schemas.HomeEntryClassroom:
    return schemas.HomeEntryClassroom(
        classroom_id=classroom_id,
        course_group_id=str(uuid4()),
        title=f"Klassrum {order_index + 1}",
        visibility="visible",
        order_index=order_index,
        authorized_course_count=1,
        notification_indicator=schemas.HomeEntryClassroomNotificationIndicator(
            state="none",
            count=0,
            reason_code="notification_indicator_none",
        ),
        action=schemas.HomeEntryClassroomAction(
            type="open_classroom",
            classroom_id=classroom_id,
            route=f"/classrooms/{classroom_id}",
        ),
    )


def _timeline_with_events(
    events: list[schemas.HomeEntryCelestialEvent],
) -> schemas.HomeEntryCelestialTimeline:
    now = datetime.now(timezone.utc)
    return schemas.HomeEntryCelestialTimeline(
        window_start_at=now,
        window_end_at=now + timedelta(days=30),
        events=events,
    )


def test_live_event_action_uses_first_matching_home_classroom_order() -> None:
    first_classroom_id = str(uuid4())
    second_classroom_id = str(uuid4())
    event = _live_event_for_classrooms([second_classroom_id, first_classroom_id])
    timeline = _timeline_with_events([event])
    classrooms = [
        _home_classroom_entry(first_classroom_id, order_index=0),
        _home_classroom_entry(second_classroom_id, order_index=1),
    ]

    bound = home_entry_view_service._bind_live_event_classroom_actions(
        timeline,
        classrooms,
    )

    original_action = event.action
    assert original_action is not None
    assert original_action.enabled is False
    assert "classroom_id" not in original_action.target
    assert "route" not in original_action.target
    assert bound is not timeline
    assert bound.events[0] is not event
    action = bound.events[0].action
    assert action is not None
    assert action.type == "open_live_event"
    assert action.enabled is True
    assert action.label_text_id is None
    assert action.label == "G\u00e5 till klassrummet"
    assert action.target["eligible_classroom_ids"] == [
        second_classroom_id,
        first_classroom_id,
    ]
    assert action.target["classroom_id"] == first_classroom_id
    assert isinstance(action.target["classroom_id"], str)
    assert action.target["route"] == classrooms[0].action.route

    bound_classrooms = home_entry_view_service._bind_join_presence_to_home_classrooms(
        bound,
        classrooms,
    )
    first_presence = bound_classrooms[0].join_presence
    assert first_presence is not None
    assert str(first_presence.gathering_id) == event.source_id
    assert first_presence.join_presence_id == f"join_presence:{event.source_id}"
    assert first_presence.style.token == "constellation.blue"
    assert bound_classrooms[1].join_presence is None


def test_live_event_action_stays_disabled_without_matching_home_classroom() -> None:
    eligible_classroom_id = str(uuid4())
    event = _live_event_for_classrooms([eligible_classroom_id])
    timeline = _timeline_with_events([event])
    classrooms = [_home_classroom_entry(str(uuid4()), order_index=0)]

    bound = home_entry_view_service._bind_live_event_classroom_actions(
        timeline,
        classrooms,
    )

    assert bound is timeline
    action = bound.events[0].action
    assert action is not None
    assert action.enabled is False
    assert "classroom_id" not in action.target
    assert "route" not in action.target


def test_live_event_binding_preserves_non_live_events_and_timeline_order() -> None:
    classroom_id = str(uuid4())
    community_event_id = str(uuid4())
    now = datetime.now(timezone.utc)
    community_event = schemas.HomeEntryCelestialEvent(
        event_id=f"community_event:{community_event_id}",
        category="community_event",
        kind="meditation",
        source_authority="backend_community_authority",
        source_id=community_event_id,
        title="Gemensam meditation",
        occurs_at=now + timedelta(minutes=30),
        state="upcoming",
        action=schemas.HomeEntryCelestialAction(
            type="open_community_event",
            enabled=False,
            target={"community_event_id": community_event_id},
        ),
    )
    live_event = _live_event_for_classrooms([classroom_id])
    timeline = _timeline_with_events([community_event, live_event])

    bound = home_entry_view_service._bind_live_event_classroom_actions(
        timeline,
        [_home_classroom_entry(classroom_id, order_index=0)],
    )

    assert [event.event_id for event in bound.events] == [
        community_event.event_id,
        live_event.event_id,
    ]
    assert bound.events[0] is community_event
    assert bound.events[0].action is community_event.action
    assert bound.events[1].action is not None
    assert bound.events[1].action.enabled is True


def test_completed_live_event_does_not_bind_a_join_action() -> None:
    classroom_id = str(uuid4())
    live_event = _live_event_for_classrooms([classroom_id])
    completed_event = live_event.model_copy(
        update={
            "state": "past",
            "style": schemas.HomeEntryCelestialEventStyle(
                token="constellation.turquoise_reserved",
                semantic_color="turquoise_reserved",
            ),
        }
    )
    timeline = _timeline_with_events([completed_event])

    bound = home_entry_view_service._bind_live_event_classroom_actions(
        timeline,
        [_home_classroom_entry(classroom_id, order_index=0)],
    )

    assert bound.events[0].action is not None
    assert bound.events[0].action.enabled is False


def test_home_entry_special_offer_repository_reader_uses_milestone_family_authority() -> (
    None
):
    source = (
        Path(__file__).resolve().parents[1]
        / "app/repositories/intro_completion_special_offer_eligibilities.py"
    ).read_text(encoding="utf-8")

    assert (
        "list_home_entry_active_milestone_family_special_offer_eligibilities" in source
    )
    assert (
        "completion_basis ->> 'source_authority' = 'intro_transition_milestone'"
        in source
    )
    assert "join app.premium_offer_family_bindings" in source
    assert "pofb.binding_state = 'active'" in source
    assert "eligibility_ends_at > %s::timestamptz" in source
    assert "consumed_at is null" in source
    assert "revoked_at is null" in source


def test_home_entry_view_service_does_not_use_forbidden_course_helpers() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "app/services/home_entry_view_service.py"
    ).read_text(encoding="utf-8")

    assert "_course_entry_next_recommended_raw" not in source
    assert "_course_entry_lesson_projections" not in source
    assert "list_my_courses" not in source
    assert "frontend" not in source.lower()


def test_home_entry_schemas_forbid_extra_frontend_fields() -> None:
    with pytest.raises(ValueError):
        schemas.HomeEntryViewResponse(
            ongoing_courses=[],
            frontend_fallback=True,
        )

    with pytest.raises(ValueError):
        schemas.HomeEntryCTA(
            type="continue",
            label="Forts\u00e4tt",
            enabled=True,
            action={"type": "lesson", "lesson_id": str(uuid4())},
            navigation_fallback="/courses/example",
        )

    with pytest.raises(ValueError):
        schemas.HomeEntryOngoingCourse(
            course_id=str(uuid4()),
            slug="example",
            title="Example",
            cover_media={"media_id": None, "state": "missing", "resolved_url": None},
            progress={
                "state": "not_started",
                "completed_lesson_count": 0,
                "total_lesson_count": 2,
                "available_lesson_count": 1,
                "percent": 0.0,
                "last_activity_at": None,
            },
            next_lesson={
                "id": str(uuid4()),
                "lesson_title": "Lesson 1",
                "position": 1,
            },
            cta={
                "type": "continue",
                "label": "Forts\u00e4tt",
                "enabled": True,
                "action": {"type": "lesson", "lesson_id": str(uuid4())},
                "reason_code": None,
                "reason_text": None,
            },
            status={"eligibility": "ongoing", "reason_code": None},
        )


# Require a visible label for each celestial action.


def _celestial_action_constructions() -> list[ast.Call]:
    """Find all HomeEntryCelestialAction constructors in the home entry service."""
    source = Path(home_entry_view_service.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name == "HomeEntryCelestialAction":
            calls.append(node)
    return calls


def test_every_celestial_action_in_the_module_carries_a_label() -> None:
    """Check new constructor calls statically."""
    calls = _celestial_action_constructions()
    assert calls, 'no HomeEntryCelestialAction constructors found'

    missing: list[str] = []
    empty: list[str] = []
    for call in calls:
        keywords = {kw.arg: kw.value for kw in call.keywords}
        label = keywords.get("label")
        if label is None:
            missing.append(f"rad {call.lineno}: ingen label=")
            continue
        if isinstance(label, ast.Constant) and not str(label.value or "").strip():
            empty.append(f'rad {call.lineno}: empty label')
            continue
        if isinstance(label, ast.Name):
            value = getattr(home_entry_view_service, label.id, None)
            if not str(value or "").strip():
                empty.append(f'rad {call.lineno}: {label.id} is empty')

    assert not missing, (
        "celestiala actions utan label — frontend ritar ingen knapp för dem: "
        + "; ".join(missing)
    )
    assert not empty, "celestiala actions med tom label: " + "; ".join(empty)


async def test_every_emitted_celestial_event_carries_a_non_empty_action_label(
    monkeypatch,
) -> None:
    """Verify the same rule on events built at runtime."""
    for mode, checkout_enabled in (("emit_disabled", False), ("emit_action", True)):
        _install_home_special_offer_config(
            monkeypatch,
            mode=mode,
            checkout_enabled=checkout_enabled,
        )
        now = datetime.now(timezone.utc)
        await _install_special_offer_timeline_fakes(
            monkeypatch,
            eligibility_rows=[_home_special_offer_eligibility_row(generated_at=now)],
        )

        timeline = await home_entry_view_service._celestial_timeline_projection(
            _HOME_USER_ID
        )
        assert timeline.events, f'no events built for state {mode}'
        for event in timeline.events:
            assert event.action is not None, f"{event.kind} saknar action i {mode}"
            label = str(event.action.label or "").strip()
            assert label, (
                f'{event.kind} in state {mode} has no label and would render without a button'
            )


async def test_special_offer_action_label_is_the_decided_wording(
    monkeypatch,
) -> None:
    _install_home_special_offer_config(
        monkeypatch,
        mode="emit_action",
        checkout_enabled=True,
    )
    now = datetime.now(timezone.utc)
    await _install_special_offer_timeline_fakes(
        monkeypatch,
        eligibility_rows=[_home_special_offer_eligibility_row(generated_at=now)],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    event = timeline.events[0]
    assert event.action is not None
    assert event.action.label == "Visa erbjudandet"
    # Retain label_text_id because discovery also uses it.
    assert event.action.label_text_id == "discovery.special_offer.cta.view_package"


# Require all five fields in the action target.

_SPECIAL_OFFER_TARGET_FIELDS = (
    "eligibility_id",
    "source_authority",
    "course_group_id",
    "premium_offer_family_binding_id",
    "special_offer_id",
)


async def test_every_special_offer_action_target_carries_all_five_fields(
    monkeypatch,
) -> None:
    for mode, checkout_enabled in (("emit_disabled", False), ("emit_action", True)):
        _install_home_special_offer_config(
            monkeypatch,
            mode=mode,
            checkout_enabled=checkout_enabled,
        )
        now = datetime.now(timezone.utc)
        await _install_special_offer_timeline_fakes(
            monkeypatch,
            eligibility_rows=[_home_special_offer_eligibility_row(generated_at=now)],
        )

        timeline = await home_entry_view_service._celestial_timeline_projection(
            _HOME_USER_ID
        )
        offers = [
            event
            for event in timeline.events
            if event.action is not None
            and event.action.type == "open_special_offer"
        ]
        assert offers, f'no open_special_offer event in state {mode}'
        for event in offers:
            target = event.action.target
            for field in _SPECIAL_OFFER_TARGET_FIELDS:
                value = str(target.get(field) or "").strip()
                assert value, (
                    f'{field} is missing or empty in state {mode}. maybeFromTarget would return null and reject the tap'
                )
            assert set(target) == set(_SPECIAL_OFFER_TARGET_FIELDS)



_HOME_OWN_INTRO_COURSE_SLUG = "own-intro-course"
_HOME_OWN_INTRO_COURSE_TITLE = "Own Intro Course"
_HOME_OWN_INTRO_OPEN_LESSON_ID = "aaaaaaaa-aaaa-4aaa-8aaa-000000000002"
_HOME_OWN_INTRO_DRIPPED_LESSON_ID = "aaaaaaaa-aaaa-4aaa-8aaa-000000000003"
_HOME_STATE_SPACE_ELIGIBLE_COURSE = {
    "id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    "slug": "bbb-eligible",
    "title": "Eligible Intro",
    "description": "Backend description.",
}


def _intro_next_step_candidate_fixture(**overrides: object) -> dict[str, object]:
    """Provide the projection with the candidate returned by read_home_entry_view."""
    candidate: dict[str, object] = {
        "enrollment_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
        "course_id": _HOME_INTRO_COURSE_ID,
        "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
        "course_title": _HOME_OWN_INTRO_COURSE_TITLE,
        "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
        "lesson_title": "Andningen",
        "lesson_ordinal": 2,
        "lesson_count": 4,
    }
    candidate.update(overrides)
    return candidate


def _install_locked_next_lesson_release_rows(
    monkeypatch: pytest.MonkeyPatch,
    *,
    rows_calls: list[dict[str, object]] | None = None,
    projection_calls: list[dict[str, str]] | None = None,
) -> None:
    """A dripped lesson 3 in HER course: the legacy orb's input, faked the way
    `test_home_entry_celestial_timeline_uses_next_lesson_release_authority`
    fakes it."""
    unlock_at = datetime.now(timezone.utc) + timedelta(days=2)

    async def _rows(**kwargs):
        if rows_calls is not None:
            rows_calls.append(dict(kwargs))
        return [
            {
                "course_id": _HOME_INTRO_COURSE_ID,
                "enrollment_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
                "slug": _HOME_OWN_INTRO_COURSE_SLUG,
                "course_title": _HOME_OWN_INTRO_COURSE_TITLE,
                "lesson_id": _HOME_OWN_INTRO_DRIPPED_LESSON_ID,
                "lesson_title": "Lesson 3",
                "lesson_position": 3,
            }
        ]

    async def _projection(*, user_id: str, course_id: str, lesson_id: str):
        if projection_calls is not None:
            projection_calls.append(
                {"user_id": user_id, "course_id": course_id, "lesson_id": lesson_id}
            )
        return _home_lesson_release_projection(
            course_id=course_id,
            enrollment_id=_HOME_OWN_INTRO_ENROLLMENT_ID,
            lesson_id=lesson_id,
            lesson_position=3,
            lesson_title="Lesson 3",
            unlock_at=unlock_at,
        )

    monkeypatch.setattr(
        courses_repo,
        "list_home_entry_next_lesson_release_rows",
        _rows,
    )
    monkeypatch.setattr(
        home_entry_view_service.courses_service,
        "read_course_access_lesson_release_projection",
        _projection,
    )


def _purple_events(
    timeline: schemas.HomeEntryCelestialTimeline,
) -> list[schemas.HomeEntryCelestialEvent]:
    # The legacy orb carries no category (the frontend detects it by kind); the
    # stars and both new shapes carry category=lesson_release.
    return [
        event
        for event in timeline.events
        if event.kind == "next_lesson_release" or event.category == "lesson_release"
    ]


def _enable_home_entry_view_observability(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        home_entry_view_service.home_entry_view_observability.settings,
        "home_entry_view_observability_enabled",
        True,
    )


def _span_fields(capsys, event_name: str) -> dict[str, object]:
    events = _home_entry_view_stdout_events(capsys)
    matching = [event for event in events if event.get("event") == event_name]
    assert matching, f"span {event_name} was not emitted"
    return matching[-1]


def test_home_entry_intro_next_step_event_json_is_the_decided_shape() -> None:
    """The exact JSON of the new orb, so the client reads it as decided:
    category set (not legacy), purple token, no countdown, a clickable
    open_lesson with target.lesson_id, the course title ALONE in `title`
    (the card's title is one line), the state in `subtitle`, and the only
    imperative on the button."""
    generated_at = datetime(2026, 9, 28, 18, 0, tzinfo=timezone.utc)

    event = home_entry_view_service._intro_next_step_celestial_event(
        _intro_next_step_candidate_fixture(),
        generated_at=generated_at,
    )

    assert event is not None
    assert event.model_dump(mode="json") == {
        "event_id": (
            f"intro_next_step:{_HOME_INTRO_COURSE_ID}:{_HOME_OWN_INTRO_OPEN_LESSON_ID}"
        ),
        "category": "lesson_release",
        "kind": "lesson_unlock",
        "title": "Own Intro Course",
        "subtitle": "Lektion 2 · Andningen är öppen",
        "description": "Lektion 2 av 4 i din introkurs.",
        "occurs_at": "2026-09-28T18:00:00Z",
        "state": "current",
        "is_next": False,
        "source_authority": "intro_next_step",
        "source_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
        "style": {"token": "constellation.purple", "semantic_color": "purple"},
        "countdown": {"mode": "none", "target_at": None, "text_id": None},
        "action": {
            "type": "open_lesson",
            "enabled": True,
            "label_text_id": None,
            "label": "Öppna lektion 2",
            "target": {
                "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
                "course_id": _HOME_INTRO_COURSE_ID,
                "course_slug": "own-intro-course",
            },
        },
        "payload": {"path": "intro_next_step", "lesson_ordinal": 2, "lesson_count": 4},
        "course_id": _HOME_INTRO_COURSE_ID,
        "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
        "course_title": "Own Intro Course",
        "lesson_title": "Andningen",
        "unlock_at": None,
        "display_unlock_at": None,
        "event_type": None,
        "event_title": None,
        "event_description": None,
    }


def test_home_entry_intro_course_entry_event_json_is_the_decided_shape() -> None:
    """Check fallback prompts for an active introductory course and other eligible states."""
    generated_at = datetime(2026, 9, 28, 18, 0, tzinfo=timezone.utc)
    row = _incomplete_intro_progress_row(
        _HOME_INTRO_COURSE_ID,
        course_slug=_HOME_OWN_INTRO_COURSE_SLUG,
        course_title=_HOME_OWN_INTRO_COURSE_TITLE,
    )

    running = home_entry_view_service._intro_course_entry_celestial_event(
        row,
        generated_at=generated_at,
        igang=True,
    )
    assert running is not None
    assert running.model_dump(mode="json") == {
        "event_id": f"intro_course_entry:{_HOME_INTRO_COURSE_ID}",
        "category": "lesson_release",
        "kind": "lesson_unlock",
        "title": "Own Intro Course",
        "subtitle": "Din introkurs",
        "occurs_at": "2026-09-28T18:00:00Z",
        "state": "current",
        "is_next": False,
        "source_authority": "intro_course_entry",
        "source_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
        "style": {"token": "constellation.purple", "semantic_color": "purple"},
        "countdown": {"mode": "none", "target_at": None, "text_id": None},
        "action": {
            "type": "open_course_entry",
            "enabled": True,
            "label_text_id": None,
            "label": "Gå till kursen",
            "target": {
                "course_slug": "own-intro-course",
                "course_id": _HOME_INTRO_COURSE_ID,
            },
        },
        "payload": {"path": "intro_course_entry", "selection_locked": True},
        "course_id": _HOME_INTRO_COURSE_ID,
        "lesson_id": None,
        "course_title": "Own Intro Course",
        "lesson_title": None,
        "unlock_at": None,
        "display_unlock_at": None,
        "event_type": None,
        "event_title": None,
        "event_description": None,
    }

    latest = home_entry_view_service._intro_course_entry_celestial_event(
        _completed_intro_progress_row(
            _HOME_INTRO_COURSE_ID,
            course_slug=_HOME_OWN_INTRO_COURSE_SLUG,
            course_title=_HOME_OWN_INTRO_COURSE_TITLE,
        ),
        generated_at=generated_at,
        igang=False,
    )
    assert latest is not None
    assert latest.subtitle == "Din senaste introkurs"
    assert latest.payload == {"path": "intro_course_entry", "selection_locked": False}
    assert latest.action is not None and latest.action.type == "open_course_entry"


async def test_home_entry_intro_next_step_names_open_lesson_for_own_igang_course(
    monkeypatch,
    capsys,
) -> None:
    """Prioritize the earliest incomplete lesson in the learner's active introductory course."""
    _enable_home_entry_view_observability(monkeypatch)
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": True,
            "selection_lock_reason": "incomplete_drip",
            "eligible_courses": [],
        },
        progress_rows=[_incomplete_intro_progress_row(_HOME_INTRO_COURSE_ID)],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID,
        intro_next_step_candidate=_intro_next_step_candidate_fixture(),
    )

    assert timeline.projection_version == "home_constellation_events_v1"
    assert [event.kind for event in timeline.events] == ["lesson_unlock"]
    event = timeline.events[0]
    assert event.category == "lesson_release"
    assert event.source_authority == "intro_next_step"
    assert event.source_id == _HOME_OWN_INTRO_ENROLLMENT_ID
    assert event.title == "Own Intro Course"
    assert event.subtitle == "Lektion 2 · Andningen är öppen"
    assert event.description == "Lektion 2 av 4 i din introkurs."
    assert event.state == "current"
    assert event.is_next is True
    assert event.style is not None
    assert event.style.token == "constellation.purple"
    assert event.style.semantic_color == "purple"
    assert event.countdown is not None and event.countdown.mode == "none"
    assert event.action is not None
    assert event.action.type == "open_lesson"
    assert event.action.enabled is True
    assert event.action.label == "Öppna lektion 2"
    assert event.action.target == {
        "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
        "course_id": _HOME_INTRO_COURSE_ID,
        "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
    }
    assert str(event.lesson_id) == _HOME_OWN_INTRO_OPEN_LESSON_ID
    assert str(event.course_id) == _HOME_INTRO_COURSE_ID
    assert event.course_title == "Own Intro Course"
    assert event.lesson_title == "Andningen"
    # No imperative besides the button, and no unfounded time claim.
    for text in (event.title, event.subtitle or "", event.description or ""):
        assert "Fortsätt" not in text
        assert "tar bara en stund" not in text
    span = _span_fields(capsys, "home.entry_view.celestial.intro_next_step.end")
    assert span["reason"] == "emitted"
    assert span["event_count"] == 1


async def test_home_entry_intro_next_step_suppresses_next_lesson_release(
    monkeypatch,
    capsys,
) -> None:
    """Both states hold — an open lesson AND a dripped one after it — and only
    the open lesson is spoken. The legacy read is not even performed."""
    _enable_home_entry_view_observability(monkeypatch)
    rows_calls: list[dict[str, object]] = []
    projection_calls: list[dict[str, str]] = []
    _install_locked_next_lesson_release_rows(
        monkeypatch,
        rows_calls=rows_calls,
        projection_calls=projection_calls,
    )
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": True,
            "selection_lock_reason": "incomplete_drip",
            "eligible_courses": [],
        },
        progress_rows=[_incomplete_intro_progress_row(_HOME_INTRO_COURSE_ID)],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID,
        intro_next_step_candidate=_intro_next_step_candidate_fixture(),
    )

    assert [event.kind for event in timeline.events] == ["lesson_unlock"]
    assert timeline.events[0].source_authority == "intro_next_step"
    assert rows_calls == []
    assert projection_calls == []
    span = _span_fields(capsys, "home.entry_view.celestial.next_lesson_release.end")
    assert span["suppressed_count"] == 1
    assert span["event_count"] == 0


async def test_home_entry_intro_next_step_without_open_lesson_leaves_the_legacy_orb(
    monkeypatch,
    capsys,
) -> None:
    """Handle an active course whose next lesson is still locked."""
    _enable_home_entry_view_observability(monkeypatch)
    _install_locked_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": True,
            "selection_lock_reason": "incomplete_drip",
            "eligible_courses": [],
        },
        progress_rows=[_incomplete_intro_progress_row(_HOME_INTRO_COURSE_ID)],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID,
        intro_next_step_candidate=_intro_next_step_candidate_fixture(
            lesson_id=None,
            lesson_title=None,
            lesson_ordinal=0,
        ),
    )

    assert [event.kind for event in timeline.events] == ["next_lesson_release"]
    assert timeline.events[0].title == "Nästa lektion"
    assert str(timeline.events[0].course_id) == _HOME_INTRO_COURSE_ID
    assert len(_purple_events(timeline)) == 1
    span = _span_fields(capsys, "home.entry_view.celestial.intro_next_step.end")
    assert span["reason"] == "no_open_lesson"


async def test_home_entry_fallback_course_entry_when_locked_without_lesson_candidate(
    monkeypatch,
    capsys,
) -> None:
    _enable_home_entry_view_observability(monkeypatch)
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": True,
            "selection_lock_reason": "incomplete_drip",
            "eligible_courses": [],
        },
        progress_rows=[
            _incomplete_intro_progress_row(
                _HOME_INTRO_COURSE_ID,
                course_slug=_HOME_OWN_INTRO_COURSE_SLUG,
                course_title=_HOME_OWN_INTRO_COURSE_TITLE,
            )
        ],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert [event.kind for event in timeline.events] == ["lesson_unlock"]
    event = timeline.events[0]
    assert event.source_authority == "intro_course_entry"
    assert event.source_id == _HOME_OWN_INTRO_ENROLLMENT_ID
    assert event.category == "lesson_release"
    assert event.title == "Own Intro Course"
    assert event.subtitle == "Din introkurs"
    assert event.style is not None and event.style.token == "constellation.purple"
    assert event.countdown is not None and event.countdown.mode == "none"
    assert event.action is not None
    assert event.action.type == "open_course_entry"
    assert event.action.enabled is True
    assert event.action.label == "Gå till kursen"
    assert event.action.target == {
        "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
        "course_id": _HOME_INTRO_COURSE_ID,
    }
    assert event.lesson_id is None
    assert "intro_selection_available" not in {e.kind for e in timeline.events}
    span = _span_fields(capsys, "home.entry_view.celestial.intro_next_step.end")
    assert span["reason"] == "fallback_course_entry"
    assert span["event_count"] == 1


async def test_home_entry_purple_is_silent_only_without_any_explicit_intro_enrollment(
    monkeypatch,
    capsys,
) -> None:
    """The one state the rule leaves empty: unlocked, nothing to choose, and no
    explicit intro enrollment at all (a learner with only reach_only rows
    normally has something to choose). Silent, with the reason logged."""
    _enable_home_entry_view_observability(monkeypatch)
    _install_no_home_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [],
        },
        progress_rows=[],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID
    )

    assert timeline.events == []
    span = _span_fields(capsys, "home.entry_view.celestial.intro_next_step.end")
    assert span["reason"] == "silent"
    assert span["event_count"] == 0


async def test_home_entry_intro_next_step_reason_is_no_open_lesson_when_only_the_legacy_orb_speaks(
    monkeypatch,
    capsys,
) -> None:
    """Include the active course only while a lesson is unlocked."""
    _enable_home_entry_view_observability(monkeypatch)
    _install_locked_next_lesson_release_rows(monkeypatch)
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": True,
            "selection_lock_reason": "incomplete_drip",
            "eligible_courses": [],
        },
        progress_rows=[_incomplete_intro_progress_row(_HOME_INTRO_COURSE_ID)],
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID,
        intro_next_step_candidate=None,
    )

    assert [event.kind for event in timeline.events] == ["next_lesson_release"]
    assert str(timeline.events[0].course_id) == _HOME_INTRO_COURSE_ID
    span = _span_fields(capsys, "home.entry_view.celestial.intro_next_step.end")
    assert span["reason"] == "no_open_lesson"
    assert span["event_count"] == 0


async def test_home_entry_intro_next_step_span_closes_when_a_later_stage_fails(
    monkeypatch,
    capsys,
) -> None:
    """`intro_next_step.begin` is answered by its `.end` on every path: the
    span covers steps 1 to 5, so an exception in a stage between them (here
    the explore stage) still closes it, and a grep on `.end` counts every
    load — including the failed ones, with the reason reached so far."""
    _enable_home_entry_view_observability(monkeypatch)
    _install_no_home_next_lesson_release_rows(monkeypatch)

    async def _explode(**kwargs):
        del kwargs
        raise RuntimeError("explore stage failed")

    monkeypatch.setattr(
        home_entry_view_service.intro_exploration_recommendation_service,
        "read_intro_explore_recommendation",
        _explode,
    )

    with pytest.raises(RuntimeError, match="explore stage failed"):
        await home_entry_view_service._celestial_timeline_projection(
            _HOME_USER_ID,
            intro_next_step_candidate=_intro_next_step_candidate_fixture(),
        )

    events = _home_entry_view_stdout_events(capsys)
    names = [str(event.get("event")) for event in events]
    assert names.count("home.entry_view.celestial.intro_next_step.begin") == 1
    assert names.count("home.entry_view.celestial.intro_next_step.end") == 1
    assert names.index("home.entry_view.celestial.intro_next_step.end") > names.index(
        "home.entry_view.celestial.intro_explore.begin"
    )
    assert "home.entry_view.celestial.intro_course_entry.begin" not in names
    span = events[names.index("home.entry_view.celestial.intro_next_step.end")]
    assert span["reason"] == "emitted"
    assert span["event_count"] == 1


@pytest.mark.parametrize("choosable", [0, 1])
@pytest.mark.parametrize("next_locked", [False, True])
@pytest.mark.parametrize("unlocked_unopened", [False, True])
@pytest.mark.parametrize("opened", [False, True])
@pytest.mark.parametrize("locked", [False, True])
async def test_home_is_never_empty_over_intro_state_space(
    monkeypatch,
    capsys,
    locked: bool,
    opened: bool,
    unlocked_unopened: bool,
    next_locked: bool,
    choosable: int,
) -> None:
    _enable_home_entry_view_observability(monkeypatch)
    if locked:
        progress_rows = [
            _incomplete_intro_progress_row(
                _HOME_INTRO_COURSE_ID,
                course_slug=_HOME_OWN_INTRO_COURSE_SLUG,
                course_title=_HOME_OWN_INTRO_COURSE_TITLE,
                completed_lesson_count=1 if opened else 0,
            )
        ]
    elif opened:
        progress_rows = [
            _completed_intro_progress_row(
                _HOME_INTRO_COURSE_ID,
                course_slug=_HOME_OWN_INTRO_COURSE_SLUG,
                course_title=_HOME_OWN_INTRO_COURSE_TITLE,
            )
        ]
    else:
        progress_rows = []
    _install_intro_selection_state(
        monkeypatch,
        state={
            "selection_locked": locked,
            "selection_lock_reason": "incomplete_drip" if locked else None,
            "eligible_courses": [_HOME_STATE_SPACE_ELIGIBLE_COURSE][:choosable],
        },
        progress_rows=progress_rows,
    )
    if locked and next_locked:
        _install_locked_next_lesson_release_rows(monkeypatch)
    else:
        _install_no_home_next_lesson_release_rows(monkeypatch)
    candidate: dict[str, object] | None = None
    open_lesson_ordinal = 2 if opened else 1
    if locked and unlocked_unopened:
        candidate = _intro_next_step_candidate_fixture(
            **(
                {}
                if opened
                else {
                    "lesson_id": "aaaaaaaa-aaaa-4aaa-8aaa-000000000001",
                    "lesson_title": "Lesson 1",
                    "lesson_ordinal": 1,
                }
            )
        )
    elif locked:
        candidate = _intro_next_step_candidate_fixture(
            lesson_id=None, lesson_title=None, lesson_ordinal=0
        )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        _HOME_USER_ID,
        intro_next_step_candidate=candidate,
    )

    purple = _purple_events(timeline)
    silent_corner = not locked and not opened and choosable == 0
    expected = 0 if silent_corner else 1
    point = (
        f"locked={locked} opened={opened} unlocked_unopened={unlocked_unopened} "
        f"next_locked={next_locked} choosable={choosable} "
        f"kinds={[event.kind for event in timeline.events]}"
    )
    assert len(purple) == expected, point
    span = _span_fields(capsys, "home.entry_view.celestial.intro_next_step.end")
    if locked:
        assert str(purple[0].course_id) == _HOME_INTRO_COURSE_ID, point
        if unlocked_unopened:
            assert purple[0].source_authority == "intro_next_step", point
            assert purple[0].action is not None
            assert purple[0].action.label == f"Öppna lektion {open_lesson_ordinal}"
            assert span["reason"] == "emitted"
        elif next_locked:
            assert purple[0].kind == "next_lesson_release", point
            assert purple[0].title == "Nästa lektion"
            assert span["reason"] == "no_open_lesson"
        else:
            assert purple[0].source_authority == "intro_course_entry", point
            assert purple[0].subtitle == "Din introkurs"
            assert span["reason"] == "fallback_course_entry"
    elif choosable == 1:
        # Unlocked with something to choose: the explore star once an own
        # intro course is completed, the selection star otherwise.
        assert purple[0].kind == (
            "intro_explore_recommendation" if opened else "intro_selection_available"
        ), point
        assert span["reason"] == "no_own_igang_course"
    elif opened:
        assert purple[0].source_authority == "intro_course_entry", point
        assert purple[0].subtitle == "Din senaste introkurs"
        assert span["reason"] == "fallback_course_entry"
    else:
        assert span["reason"] == "silent"
    assert span["event_count"] == (
        1 if purple and purple[0].kind == "lesson_unlock" else 0
    )


def test_home_entry_lesson_unlock_contract_holds_the_two_next_step_shapes() -> None:
    """Schema contract for kind=lesson_unlock, keyed on source_authority as the
    stars are keyed on kind: purple, uncounted, current, an enabled labelled
    action of the right type whose target names the same course (and lesson),
    the course title present. Anything else is refused before it can reach the
    constellation."""
    now = datetime.now(timezone.utc)
    purple = schemas.HomeEntryCelestialEventStyle(
        token="constellation.purple", semantic_color="purple"
    )
    none_countdown = schemas.HomeEntryCelestialCountdown(mode="none")

    def next_step(**overrides: object) -> dict[str, object]:
        data: dict[str, object] = {
            "event_id": "intro_next_step:x",
            "category": "lesson_release",
            "kind": "lesson_unlock",
            "source_authority": "intro_next_step",
            "source_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
            "title": "Own Intro Course",
            "subtitle": "Lektion 2 · Andningen är öppen",
            "occurs_at": now,
            "state": "current",
            "style": purple,
            "countdown": none_countdown,
            "action": schemas.HomeEntryCelestialAction(
                type="open_lesson",
                enabled=True,
                label="Öppna lektion 2",
                target={
                    "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
                    "course_id": _HOME_INTRO_COURSE_ID,
                    "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
                },
            ),
            "course_id": _HOME_INTRO_COURSE_ID,
            "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
            "course_title": "Own Intro Course",
            "lesson_title": "Andningen",
        }
        data.update(overrides)
        return data

    def course_entry(**overrides: object) -> dict[str, object]:
        data: dict[str, object] = {
            "event_id": "intro_course_entry:x",
            "category": "lesson_release",
            "kind": "lesson_unlock",
            "source_authority": "intro_course_entry",
            "source_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
            "title": "Own Intro Course",
            "subtitle": "Din introkurs",
            "occurs_at": now,
            "state": "current",
            "style": purple,
            "countdown": none_countdown,
            "action": schemas.HomeEntryCelestialAction(
                type="open_course_entry",
                enabled=True,
                label="Gå till kursen",
                target={
                    "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
                    "course_id": _HOME_INTRO_COURSE_ID,
                },
            ),
            "course_id": _HOME_INTRO_COURSE_ID,
            "course_title": "Own Intro Course",
        }
        data.update(overrides)
        return data

    schemas.HomeEntryCelestialEvent(**next_step())
    schemas.HomeEntryCelestialEvent(**course_entry())

    green = schemas.HomeEntryCelestialEventStyle(
        token="constellation.green", semantic_color="green"
    )
    rejected: list[tuple[str, dict[str, object]]] = [
        ("next step without category", next_step(category=None)),
        ("next step in green", next_step(style=green)),
        (
            "next step with a countdown",
            next_step(
                countdown=schemas.HomeEntryCelestialCountdown(
                    mode="until_occurs", target_at=now + timedelta(days=1)
                )
            ),
        ),
        ("next step that is upcoming", next_step(state="upcoming")),
        (
            "next step opening the course instead of the lesson",
            next_step(
                action=schemas.HomeEntryCelestialAction(
                    type="open_course_entry",
                    enabled=True,
                    label="Gå till kursen",
                    target={
                        "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
                        "course_id": _HOME_INTRO_COURSE_ID,
                    },
                )
            ),
        ),
        (
            "next step whose target is another lesson",
            next_step(
                action=schemas.HomeEntryCelestialAction(
                    type="open_lesson",
                    enabled=True,
                    label="Öppna lektion 2",
                    target={
                        "lesson_id": _HOME_OWN_INTRO_DRIPPED_LESSON_ID,
                        "course_id": _HOME_INTRO_COURSE_ID,
                        "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
                    },
                )
            ),
        ),
        (
            "next step without a button label",
            next_step(
                action=schemas.HomeEntryCelestialAction(
                    type="open_lesson",
                    enabled=True,
                    target={
                        "lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID,
                        "course_id": _HOME_INTRO_COURSE_ID,
                        "course_slug": _HOME_OWN_INTRO_COURSE_SLUG,
                    },
                )
            ),
        ),
        ("next step without lesson_title", next_step(lesson_title=None)),
        ("next step without course_title", next_step(course_title=None)),
        (
            "course entry naming a lesson",
            course_entry(lesson_id=_HOME_OWN_INTRO_OPEN_LESSON_ID),
        ),
        (
            "course entry opening a lesson",
            course_entry(
                action=schemas.HomeEntryCelestialAction(
                    type="open_lesson",
                    enabled=True,
                    label="Öppna lektion 1",
                    target={"lesson_id": _HOME_OWN_INTRO_OPEN_LESSON_ID},
                )
            ),
        ),
        (
            "course entry whose target is another course",
            course_entry(
                action=schemas.HomeEntryCelestialAction(
                    type="open_course_entry",
                    enabled=True,
                    label="Gå till kursen",
                    target={
                        "course_slug": "other",
                        "course_id": _HOME_STATE_SPACE_ELIGIBLE_COURSE["id"],
                    },
                )
            ),
        ),
        (
            "lesson_unlock under an unknown authority",
            next_step(source_authority="course_access"),
        ),
        ("lesson_unlock without source_id", next_step(source_id=None)),
    ]
    for label, data in rejected:
        with pytest.raises(ValueError):
            schemas.HomeEntryCelestialEvent(**data)
            pytest.fail(f"contract accepted: {label}")


def test_home_entry_continue_learning_contract_lets_a_start_carry_its_target() -> None:
    """status=none may carry `target` ONLY with an enabled start CTA into the
    same lesson; resume_state stays forbidden — there is nothing to resume."""
    target = schemas.HomeEntryContinueLearningTarget(
        course_id=_HOME_INTRO_COURSE_ID,
        lesson_id=_HOME_OWN_INTRO_OPEN_LESSON_ID,
        course_title="Own Intro Course",
        lesson_title="Lesson 1",
    )
    start = schemas.HomeEntryCTA(
        type="continue",
        label="Börja",
        enabled=True,
        action=schemas.HomeEntryCTAAction(
            type="lesson", lesson_id=_HOME_OWN_INTRO_OPEN_LESSON_ID
        ),
    )

    schemas.HomeEntryContinueLearning(status="none", target=target, cta=start)
    schemas.HomeEntryContinueLearning(
        status="none",
        target=None,
        cta=schemas.HomeEntryCTA(type="unavailable", label="Börja", enabled=False),
    )

    with pytest.raises(ValueError):
        schemas.HomeEntryContinueLearning(
            status="none",
            target=target,
            cta=schemas.HomeEntryCTA(type="unavailable", label="Börja", enabled=False),
        )
    with pytest.raises(ValueError):
        schemas.HomeEntryContinueLearning(
            status="none",
            target=target,
            cta=schemas.HomeEntryCTA(
                type="continue",
                label="Börja",
                enabled=True,
                action=schemas.HomeEntryCTAAction(
                    type="lesson", lesson_id=_HOME_OWN_INTRO_DRIPPED_LESSON_ID
                ),
            ),
        )
    with pytest.raises(ValueError):
        schemas.HomeEntryContinueLearning(
            status="none",
            target=target,
            resume_state=schemas.HomeEntryContinueLearningResumeState(),
            cta=start,
        )


def test_home_entry_intro_next_step_candidate_is_her_own_explicit_intro_course() -> None:
    """The candidate is derived from the ongoing rows and the navigation rows
    already in memory: reach_only and purchase rows never qualify, a row with
    an open lesson beats one without, the oldest grant wins, and N is the
    lesson's place among the lessons the ongoing read counts — not l.position."""
    own_course_id = _HOME_INTRO_COURSE_ID
    reach_course_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    purchase_course_id = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
    lesson_ids = [str(uuid4()) for _ in range(3)]

    def row(course_id: str, *, origin: str, source: str, required: str, granted_at):
        return {
            "course_id": course_id,
            "enrollment_id": f"enrollment-{course_id[:8]}",
            "granted_at": granted_at,
            "enrollment_origin": origin,
            "source": source,
            "required_enrollment_source": required,
            "slug": f"slug-{course_id[:8]}",
            "title": f"Title {course_id[:8]}",
            "total_lesson_count": 3,
            # Positions 10/20/30: the ordinal must come from the list, not
            # from the position.
            "lesson_ids_in_order": lesson_ids,
        }

    rows = [
        row(
            reach_course_id,
            origin="reach_only",
            source="intro",
            required="intro",
            granted_at=datetime(2026, 9, 1, tzinfo=timezone.utc),
        ),
        row(
            purchase_course_id,
            origin="explicit",
            source="purchase",
            required="purchase",
            granted_at=datetime(2026, 9, 2, tzinfo=timezone.utc),
        ),
        row(
            own_course_id,
            origin="explicit",
            source="intro",
            required="intro",
            granted_at=datetime(2026, 9, 3, tzinfo=timezone.utc),
        ),
    ]
    ongoing_by_course = {
        course_id: {
            "course_id": course_id,
            "next_lesson_id": lesson_ids[1],
            "next_lesson_title": "Lesson two",
            "next_lesson_position": 20,
        }
        for course_id in (reach_course_id, purchase_course_id, own_course_id)
    }

    candidate = home_entry_view_service._intro_next_step_candidate(
        rows, ongoing_by_course
    )
    assert candidate == {
        "enrollment_id": f"enrollment-{own_course_id[:8]}",
        "course_id": own_course_id,
        "course_slug": f"slug-{own_course_id[:8]}",
        "course_title": f"Title {own_course_id[:8]}",
        "lesson_count": 3,
        "lesson_id": lesson_ids[1],
        "lesson_title": "Lesson two",
        "lesson_ordinal": 2,
    }

    assert (
        home_entry_view_service._intro_next_step_candidate(rows[:2], ongoing_by_course)
        is None
    )

    # Her course exists but its navigation state named no open lesson: the
    # candidate carries the course and no lesson — the legacy orb's case.
    without_open = home_entry_view_service._intro_next_step_candidate(rows, {})
    assert without_open is not None
    assert without_open["course_id"] == own_course_id
    assert without_open["lesson_id"] is None
    assert without_open["lesson_ordinal"] == 0

    # Exclude lessons created after the grant from the counted set.
    outside_the_count = {
        own_course_id: {
            **ongoing_by_course[own_course_id],
            "next_lesson_id": str(uuid4()),
            "next_lesson_position": 2,
        }
    }
    unnumbered = home_entry_view_service._intro_next_step_candidate(
        rows, outside_the_count
    )
    assert unnumbered is not None
    assert unnumbered["course_id"] == own_course_id
    assert unnumbered["lesson_id"] is None
    assert unnumbered["lesson_ordinal"] == 0


async def test_home_entry_next_lesson_release_ignores_reach_only_and_ended_rows() -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    now = datetime.now(timezone.utc)
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_reach_only_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_reach_only_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        reach_course = await _insert_course(
            teacher_id=teacher_id,
            title="Auto Reach Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(reach_course["id"])
        await _insert_lessons(reach_course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=reach_course["id"],
            source="intro",
            granted_at=now - timedelta(days=1),
            current_unlock_position=1,
            enrollment_origin="reach_only",
        )

        rows = await courses_repo.list_home_entry_next_lesson_release_rows(
            user_id=user_id,
            window_start_at=now,
        )
        assert rows == [], "a reach_only row produced a next-lesson candidate"

        # The same shape as her own pick IS a candidate.
        own_course = await _insert_course(
            teacher_id=teacher_id,
            title="Own Pick Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(own_course["id"])
        own_lessons = await _insert_lessons(own_course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=own_course["id"],
            source="intro",
            granted_at=now - timedelta(days=1),
            current_unlock_position=1,
            enrollment_origin="explicit",
        )

        rows = await courses_repo.list_home_entry_next_lesson_release_rows(
            user_id=user_id,
            window_start_at=now,
        )
        assert {row["course_id"] for row in rows} == {own_course["id"]}
        assert [row["lesson_id"] for row in rows] == own_lessons[1:]

        # An OLDER explicit enrollment that has ENDED per THE derivation: she
        # opened its FINAL lesson (unlocked out of order, as custom offsets
        # can) while lesson 2 is still ungranted. A lesson appended after an
        # end would not do here — the serial amendment lets it REOPEN the
        # drip (see test_intro_progress_ignores_optional_additive_lesson…).
        # The legacy read would have picked this course first (oldest grant
        # with an ungranted lesson); the course is over and must not.
        ended_course = await _insert_course(
            teacher_id=teacher_id,
            title="Ended Intro Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(ended_course["id"])
        ended_lessons = await _insert_lessons(ended_course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=ended_course["id"],
            source="intro",
            granted_at=now - timedelta(days=10),
            current_unlock_position=1,
            enrollment_origin="explicit",
        )
        await _grant_identity_lesson_access(
            user_id=user_id,
            course_id=ended_course["id"],
            lesson_id=ended_lessons[2],
        )
        await _insert_completion(
            user_id=user_id,
            course_id=ended_course["id"],
            lesson_id=ended_lessons[2],
            completed_at=now,
        )
        assert (
            await courses_repo.get_intro_enrollment_end_state(
                user_id=user_id,
                course_id=ended_course["id"],
            )
            is not None
        )

        rows = await courses_repo.list_home_entry_next_lesson_release_rows(
            user_id=user_id,
            window_start_at=now,
        )
        assert {row["course_id"] for row in rows} == {own_course["id"]}
        assert ended_lessons[1] not in {row["lesson_id"] for row in rows}
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_view_route_projects_intro_next_step_for_open_lesson(
    async_client,
) -> None:
    """Verify introductory course selection through the route and database."""
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    granted_at = datetime.now(timezone.utc) - timedelta(days=1)
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_next_step_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_next_step_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        course = await _insert_course(
            teacher_id=teacher_id,
            title="Intro Step Course",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=3)
        enrollment_id = await _insert_enrollment(
            user_id=user_id,
            course_id=course["id"],
            source="intro",
            granted_at=granted_at,
            current_unlock_position=1,
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        events = payload["celestial_timeline"]["events"]
        assert [item["kind"] for item in events] == ["lesson_unlock"]
        event = events[0]
        assert event["category"] == "lesson_release"
        assert event["source_authority"] == "intro_next_step"
        assert event["source_id"] == enrollment_id
        assert event["title"] == "Intro Step Course"
        assert event["subtitle"] == "Lektion 1 · Lesson 1 är öppen"
        assert event["description"] == "Lektion 1 av 3 i din introkurs."
        assert event["style"] == {
            "token": "constellation.purple",
            "semantic_color": "purple",
        }
        assert event["countdown"]["mode"] == "none"
        assert event["action"]["type"] == "open_lesson"
        assert event["action"]["enabled"] is True
        assert event["action"]["label"] == "Öppna lektion 1"
        assert event["action"]["target"] == {
            "lesson_id": lessons[0],
            "course_id": course["id"],
            "course_slug": course["slug"],
        }
        assert event["course_id"] == course["id"]
        assert event["lesson_id"] == lessons[0]
        assert event["course_title"] == "Intro Step Course"
        assert event["lesson_title"] == "Lesson 1"
        assert event["is_next"] is True
        _assert_continue_learning_start_payload(
            payload["continue_learning"],
            lesson_id=lessons[0],
            course_id=course["id"],
            course_title="Intro Step Course",
            lesson_title="Lesson 1",
        )

        # Lesson 1 done, lesson 2 unlocked: the orb follows her to lesson 2.
        await _insert_completion(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[0],
            completed_at=datetime.now(timezone.utc),
        )
        await _grant_identity_lesson_access(
            user_id=user_id,
            course_id=course["id"],
            lesson_id=lessons[1],
        )

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        events = response.json()["celestial_timeline"]["events"]
        assert [item["kind"] for item in events] == ["lesson_unlock"]
        event = events[0]
        assert event["subtitle"] == "Lektion 2 · Lesson 2 är öppen"
        assert event["description"] == "Lektion 2 av 3 i din introkurs."
        assert event["action"]["label"] == "Öppna lektion 2"
        assert event["action"]["target"]["lesson_id"] == lessons[1]
        assert event["lesson_id"] == lessons[1]
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_continue_learning_none_carries_start_target(
    async_client,
) -> None:
    """Select the learner's active explicit introductory course as the startup target."""
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_start_target_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_start_target_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        intro_course = await _insert_course(
            teacher_id=teacher_id,
            title="Own Intro Start",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        purchase_course = await _insert_course(
            teacher_id=teacher_id,
            title="Newer Purchase",
        )
        course_ids.extend([intro_course["id"], purchase_course["id"]])
        intro_lessons = await _insert_lessons(intro_course["id"], count=3)
        purchase_lessons = await _insert_lessons(purchase_course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=intro_course["id"],
            source="intro",
            granted_at=datetime.now(timezone.utc) - timedelta(days=2),
            current_unlock_position=1,
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=purchase_course["id"],
            granted_at=datetime.now(timezone.utc) - timedelta(days=1),
            current_unlock_position=2,
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_start_payload(
            payload["continue_learning"],
            lesson_id=intro_lessons[0],
            course_id=intro_course["id"],
            course_title="Own Intro Start",
            lesson_title="Lesson 1",
        )
        assert payload["continue_learning"]["target"]["lesson_id"] not in set(
            purchase_lessons
        )
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_start_target_never_reach_only(
    async_client,
) -> None:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_reach_start_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_reach_start_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        reach_course = await _insert_course(
            teacher_id=teacher_id,
            title="Auto Reach Start",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        course_ids.append(reach_course["id"])
        reach_lessons = await _insert_lessons(reach_course["id"], count=3)
        await _insert_enrollment(
            user_id=user_id,
            course_id=reach_course["id"],
            source="intro",
            granted_at=datetime.now(timezone.utc) - timedelta(days=1),
            current_unlock_position=1,
            enrollment_origin="reach_only",
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["continue_learning"] == _continue_learning_none_payload()
        assert reach_lessons[0] not in json.dumps(payload["continue_learning"])

        explicit_course = await _insert_course(
            teacher_id=teacher_id,
            title="Older Explicit Purchase",
        )
        course_ids.append(explicit_course["id"])
        explicit_lessons = await _insert_lessons(explicit_course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=explicit_course["id"],
            granted_at=datetime.now(timezone.utc) - timedelta(days=5),
            current_unlock_position=2,
        )

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_start_payload(
            payload["continue_learning"],
            lesson_id=explicit_lessons[0],
            course_id=explicit_course["id"],
            course_title="Older Explicit Purchase",
            lesson_title="Lesson 1",
        )
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)


async def test_home_entry_start_target_falls_from_a_hidden_intro_course_to_her_latest_enrollment(
    async_client,
) -> None:
    """Fall back when the highest-ranked introductory course is unavailable."""
    user_id = str(uuid4())
    later_user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_ids: list[str] = []
    try:
        await _insert_auth_subject(
            user_id=user_id,
            email=f"home_entry_hidden_start_{uuid4().hex[:8]}@example.com",
        )
        await _insert_auth_subject(
            user_id=teacher_id,
            email=f"home_entry_hidden_start_teacher_{uuid4().hex[:8]}@example.com",
            role="teacher",
        )
        intro_course = await _insert_course(
            teacher_id=teacher_id,
            title="Hidden Own Intro",
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=3,
        )
        purchase_course = await _insert_course(
            teacher_id=teacher_id,
            title="Newer Purchase Start",
        )
        course_ids.extend([intro_course["id"], purchase_course["id"]])
        intro_lessons = await _insert_lessons(intro_course["id"], count=3)
        purchase_lessons = await _insert_lessons(purchase_course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id,
            course_id=intro_course["id"],
            source="intro",
            granted_at=datetime.now(timezone.utc) - timedelta(days=2),
            current_unlock_position=1,
        )
        await _insert_enrollment(
            user_id=user_id,
            course_id=purchase_course["id"],
            granted_at=datetime.now(timezone.utc) - timedelta(days=1),
            current_unlock_position=2,
        )
        await _execute_home_entry_sql(
            """
            update app.courses
               set visibility = 'draft'::app.course_visibility
             where id = %s::uuid
            """,
            (intro_course["id"],),
        )
        await _override_app_entry(user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_continue_learning_start_payload(
            payload["continue_learning"],
            lesson_id=purchase_lessons[0],
            course_id=purchase_course["id"],
            course_title="Newer Purchase Start",
            lesson_title="Lesson 1",
        )
        assert intro_lessons[0] not in json.dumps(payload["continue_learning"])

        # A second learner for whom the hidden course IS the most recent
        # enrollment (granted_at is immutable, so the order is written, not
        # rewritten): rule (ii) names the hidden course, it yields nothing,
        # and her older purchase is not tried.
        await _insert_auth_subject(
            user_id=later_user_id,
            email=f"home_entry_hidden_latest_{uuid4().hex[:8]}@example.com",
        )
        await _insert_enrollment(
            user_id=later_user_id,
            course_id=purchase_course["id"],
            granted_at=datetime.now(timezone.utc) - timedelta(days=3),
            current_unlock_position=2,
        )
        await _insert_enrollment(
            user_id=later_user_id,
            course_id=intro_course["id"],
            source="intro",
            granted_at=datetime.now(timezone.utc) - timedelta(days=2),
            current_unlock_position=1,
        )
        await _override_app_entry(later_user_id)

        response = await async_client.get("/home/entry-view")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["continue_learning"] == _continue_learning_none_payload()
    finally:
        await _cleanup_graph(
            user_ids=[user_id, later_user_id, teacher_id],
            course_ids=course_ids,
        )


async def test_home_entry_start_target_guards_a_blank_lesson_title(
    monkeypatch,
) -> None:
    """Defensive: the published app requires a non-empty `lesson_title` in the
    chip target and fails the whole Home payload on a blank one. The database
    forbids blank titles, so this guard only ever answers "no target" —
    never "no Home"."""
    rows = [
        {
            "enrollment_id": _HOME_OWN_INTRO_ENROLLMENT_ID,
            "course_id": _HOME_INTRO_COURSE_ID,
            "slug": _HOME_OWN_INTRO_COURSE_SLUG,
            "title": _HOME_OWN_INTRO_COURSE_TITLE,
            "own_intro_igang": True,
        }
    ]
    lesson_title = {"value": "   "}

    async def _rows(**kwargs):
        del kwargs
        return rows

    async def _course_entry(course_id, user_id, **kwargs):
        del kwargs
        assert course_id == _HOME_INTRO_COURSE_ID
        assert user_id == _HOME_USER_ID
        return SimpleNamespace(
            access=SimpleNamespace(is_enrolled=True),
            course_end=None,
            course=SimpleNamespace(title=_HOME_OWN_INTRO_COURSE_TITLE),
            lessons=[
                SimpleNamespace(
                    id=_HOME_OWN_INTRO_OPEN_LESSON_ID,
                    lesson_title=lesson_title["value"],
                    availability=SimpleNamespace(can_open=True),
                )
            ],
        )

    monkeypatch.setattr(
        courses_repo, "list_home_entry_start_enrollment_rows", _rows
    )
    monkeypatch.setattr(
        home_entry_view_service.courses_service,
        "read_course_entry_view_surface",
        _course_entry,
    )

    assert (
        await home_entry_view_service._latest_enrollment_start_target(_HOME_USER_ID)
        is None
    )

    lesson_title["value"] = "Andningen"
    target = await home_entry_view_service._latest_enrollment_start_target(
        _HOME_USER_ID
    )
    assert target is not None
    assert target.lesson_title == "Andningen"
    assert target.course_title == _HOME_OWN_INTRO_COURSE_TITLE
    assert str(target.lesson_id) == _HOME_OWN_INTRO_OPEN_LESSON_ID
