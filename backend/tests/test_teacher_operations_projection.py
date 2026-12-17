from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app import db, repositories
from app.repositories import courses as courses_repo
from app.repositories import learner_continue_learning_state
from app.repositories import lesson_completions
from app.services import teacher_operations_observability
from app.schemas.teacher_operations import (
    TeacherAttentionItem,
    TeacherLearnerAttentionState,
    TeacherLearnerProgress,
)
from app.services import teacher_operations_projection


pytestmark = pytest.mark.anyio("asyncio")

_TEACHER_OPERATIONS_BACKEND_SLICE_A_EVENTS = [
    "teacher_operations.request_entered",
    "teacher_operations.identity_resolution_started",
    "teacher_operations.identity_resolution_completed",
    "teacher_operations.teacher_resolution_started",
    "teacher_operations.teacher_resolution_completed",
    "teacher_operations.service_entered",
    "teacher_operations.course_projection_started",
    "teacher_operations.course_projection_completed",
    "teacher_operations.learner_projection_started",
    "teacher_operations.learner_projection_completed",
    "teacher_operations.attention_projection_started",
    "teacher_operations.attention_projection_completed",
    "teacher_operations.service_completed",
    "teacher_operations.response_serialization_started",
    "teacher_operations.response_serialization_completed",
    "teacher_operations.http_response_committed",
]
_TEACHER_OPERATIONS_OBSERVABILITY_FIELDS = {
    "request_id",
    "backend_request_id",
    "boundary_id",
    "stage",
    "result",
    "elapsed_ms",
    "failure_class",
}
_FORBIDDEN_TEACHER_OPERATIONS_OBSERVABILITY_FIELDS = {
    "access_token",
    "authorization",
    "cookie",
    "email",
    "learner_id",
    "password",
    "payload",
    "projection",
    "refresh_token",
    "teacher_id",
    "token",
    "user_id",
}


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def register_user(client, email: str, password: str, display_name: str):
    register_resp = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
        },
    )
    assert register_resp.status_code == 201, register_resp.text
    tokens = register_resp.json()
    access_token = tokens["access_token"]

    profile_resp = await client.get("/profiles/me", headers=auth_header(access_token))
    assert profile_resp.status_code == 200, profile_resp.text
    user_id = str(profile_resp.json()["user_id"])
    create_profile_resp = await client.post(
        "/auth/onboarding/create-profile",
        headers=auth_header(access_token),
        json={"display_name": display_name, "bio": None},
    )
    assert create_profile_resp.status_code == 200, create_profile_resp.text
    complete_resp = await client.post(
        "/auth/onboarding/complete",
        headers=auth_header(access_token),
    )
    assert complete_resp.status_code == 200, complete_resp.text
    await repositories.upsert_membership_record(
        user_id,
        status="active",
        source="coupon",
    )
    return access_token, tokens["refresh_token"], user_id


async def promote_to_teacher(user_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.auth_subjects
                   set role = 'teacher'
                 where user_id = %s::uuid
                """,
                (user_id,),
            )
            await conn.commit()


async def create_course_family(async_client, *, token: str, name: str) -> dict:
    response = await async_client.post(
        "/studio/course-families",
        headers=auth_header(token),
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_studio_course(
    async_client,
    *,
    token: str,
    family_id: str,
    title: str,
    drip_enabled: bool = False,
) -> dict:
    slug = f"teacher-ops-{uuid4().hex[:10]}"
    response = await async_client.post(
        "/studio/courses",
        headers=auth_header(token),
        json={
            "title": title,
            "slug": slug,
            "course_group_id": family_id,
            "price_amount_cents": 1900,
            "drip_enabled": drip_enabled,
            "drip_interval_days": 7 if drip_enabled else None,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_lesson(
    async_client,
    *,
    token: str,
    course_id: str,
    title: str,
    position: int,
) -> dict:
    response = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
        json={"lesson_title": title, "position": position},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def make_purchase_renderable_course(course_id: str):
    await set_course_access_classification(
        course_id,
        required_source="purchase",
        content_ready=True,
        visibility="public",
        sellable=True,
    )


async def set_course_access_classification(
    course_id: str,
    *,
    required_source: str,
    content_ready: bool,
    visibility: str,
    sellable: bool = False,
):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.courses
                   set content_ready = %s,
                       visibility = %s::app.course_visibility,
                       required_enrollment_source = %s::app.course_enrollment_source,
                       sellable = %s,
                       stripe_product_id = %s,
                       active_stripe_price_id = %s
                 where id = %s::uuid
                """,
                (
                    content_ready,
                    visibility,
                    required_source,
                    sellable,
                    f"prod_teacher_ops_{uuid4().hex}",
                    f"price_teacher_ops_{uuid4().hex}",
                    course_id,
                ),
            )
            await conn.commit()


async def set_enrollment_unlock_position(
    *,
    user_id: str,
    course_id: str,
    current_unlock_position: int,
):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.course_enrollments
                   set current_unlock_position = %s
                 where user_id = %s::uuid
                   and course_id = %s::uuid
                """,
                (current_unlock_position, user_id, course_id),
            )
            await conn.commit()


async def count_direct_access_audit_events() -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select count(*) from app.direct_access_grant_audit_events"
            )
            row = await cur.fetchone()
    assert row is not None
    return int(row[0])


async def seed_teacher_course(
    async_client,
    *,
    teacher_token: str,
    learner_id: str,
    title: str,
    drip_enabled: bool = False,
) -> tuple[dict, list[dict]]:
    family = await create_course_family(
        async_client,
        token=teacher_token,
        name=f"Teacher Ops Family {uuid4().hex[:8]}",
    )
    course = await create_studio_course(
        async_client,
        token=teacher_token,
        family_id=family["id"],
        title=title,
        drip_enabled=drip_enabled,
    )
    lessons = [
        await create_lesson(
            async_client,
            token=teacher_token,
            course_id=course["id"],
            title="First lesson",
            position=1,
        ),
        await create_lesson(
            async_client,
            token=teacher_token,
            course_id=course["id"],
            title="Second lesson",
            position=2,
        ),
    ]
    await make_purchase_renderable_course(course["id"])
    await courses_repo.create_course_enrollment(
        user_id=learner_id,
        course_id=course["id"],
        source="purchase",
        enrollment_origin="explicit",
    )
    return course, lessons


def assert_no_forbidden_internal_keys(payload: object) -> None:
    forbidden = {
        "apple",
        "storekit",
        "settlement",
        "payment",
        "stripe_product_id",
        "active_stripe_price_id",
        "provider_customer_id",
        "provider_subscription_id",
        "auth_token",
        "refresh_token",
    }

    def walk(value: object, path: str = "") -> list[str]:
        findings: list[str] = []
        if isinstance(value, dict):
            for key, child in value.items():
                lower = str(key).lower()
                if lower in forbidden:
                    findings.append(f"{path}.{key}" if path else str(key))
                findings.extend(walk(child, f"{path}.{key}" if path else str(key)))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                findings.extend(walk(child, f"{path}[{index}]"))
        return findings

    assert walk(payload) == []


def teacher_operations_diagnostic_events(caplog: pytest.LogCaptureFixture):
    return [
        record
        for record in caplog.records
        if record.name == teacher_operations_observability.logger.name
        and record.getMessage().startswith("teacher_operations.")
    ]


def assert_teacher_operations_event_is_safe(record: logging.LogRecord) -> None:
    payload = {
        field: getattr(record, field)
        for field in _TEACHER_OPERATIONS_OBSERVABILITY_FIELDS
    }
    assert set(payload) == _TEACHER_OPERATIONS_OBSERVABILITY_FIELDS
    for field in _FORBIDDEN_TEACHER_OPERATIONS_OBSERVABILITY_FIELDS:
        assert field not in record.__dict__


def test_teacher_operations_schema_rejects_unknown_attention_and_state_values():
    learner_id = uuid4()
    course_id = uuid4()
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    with pytest.raises(ValidationError):
        TeacherAttentionItem(
            attention_id="teacher_operations_projection:payment_failed",
            severity="blocked",
            code="payment_failed",
            learner_id=learner_id,
            course_id=course_id,
            source_authority="teacher_operations_projection",
            reason_code="payment_failed",
        )

    with pytest.raises(ValidationError):
        TeacherAttentionItem(
            attention_id="teacher_operations_projection:access_missing",
            severity="warning",
            code="access_missing",
            learner_id=learner_id,
            course_id=course_id,
            source_authority="teacher_operations_projection",
            reason_code="enrollment_source_does_not_grant_course_access",
        )

    with pytest.raises(ValidationError):
        TeacherLearnerAttentionState(severity="warning", codes=[])

    with pytest.raises(ValidationError):
        TeacherLearnerProgress(
            completed_lesson_count=0,
            total_lesson_count=1,
            available_lesson_count=1,
            percent=0,
            last_activity_at=now,
            state="progressing",
        )


async def test_teacher_operations_backend_slice_a_emits_success_order_and_contract(
    async_client,
    caplog,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"slice_a_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Slice A Teacher",
    )
    await promote_to_teacher(teacher_id)
    request_id = f"teacher-operations-slice-a-{uuid4().hex}"
    caplog.set_level(logging.INFO, logger=teacher_operations_observability.logger.name)
    caplog.clear()

    response = await async_client.get(
        "/teacher/operations",
        headers={**auth_header(teacher_token), "X-Request-ID": request_id},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == {
        "schema_version",
        "projection_version",
        "generated_at",
        "source_authority",
        "teacher",
        "scope",
        "courses",
        "learners",
        "attention",
        "actions",
        "sources",
    }
    assert payload["source_authority"] == "teacher_operations_projection"
    assert payload["teacher"]["user_id"] == teacher_id
    events = teacher_operations_diagnostic_events(caplog)
    assert [record.getMessage() for record in events] == (
        _TEACHER_OPERATIONS_BACKEND_SLICE_A_EVENTS
    )
    assert [getattr(record, "result") for record in events] == [
        "entered",
        "started",
        "completed",
        "started",
        "completed",
        "started",
        "started",
        "completed",
        "started",
        "completed",
        "started",
        "completed",
        "completed",
        "started",
        "completed",
        "committed",
    ]
    for record in events:
        assert getattr(record, "request_id") == request_id
        assert getattr(record, "backend_request_id") == request_id
        assert_teacher_operations_event_is_safe(record)


async def test_teacher_operations_backend_slice_a_marks_failed_boundary_safely(
    async_client,
    caplog,
    monkeypatch,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"slice_a_fail_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Slice A Failure Teacher",
    )
    await promote_to_teacher(teacher_id)

    async def _fail_list_studio_courses(*, teacher_id: str):
        raise RuntimeError("course projection failed with user_id=not_logged")

    monkeypatch.setattr(
        teacher_operations_projection.courses_service,
        "list_studio_courses",
        _fail_list_studio_courses,
    )
    request_id = f"teacher-operations-slice-a-failure-{uuid4().hex}"
    caplog.set_level(logging.INFO, logger=teacher_operations_observability.logger.name)
    caplog.clear()

    response = None
    try:
        response = await async_client.get(
            "/teacher/operations",
            headers={**auth_header(teacher_token), "X-Request-ID": request_id},
        )
    except Exception:
        response = None

    if response is not None:
        assert response.status_code >= 500, response.text
    events = teacher_operations_diagnostic_events(caplog)
    messages = [record.getMessage() for record in events]
    assert "teacher_operations.course_projection_completed" in messages
    assert "teacher_operations.learner_projection_started" not in messages
    assert "teacher_operations.response_serialization_started" not in messages
    assert "teacher_operations.http_response_committed" not in messages
    failed_event = events[
        messages.index("teacher_operations.course_projection_completed")
    ]
    assert getattr(failed_event, "result") == "failed"
    assert getattr(failed_event, "failure_class") == "runtimeerror"
    for record in events:
        assert getattr(record, "request_id") == request_id
        assert getattr(record, "backend_request_id") == request_id
        assert_teacher_operations_event_is_safe(record)


async def test_teacher_operations_projection_emits_backed_attention_signals(
    async_client,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"attention_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Attention Teacher",
    )
    await promote_to_teacher(teacher_id)
    _, _, access_missing_learner_id = await register_user(
        async_client,
        f"attention_missing_{uuid4().hex[:8]}@example.com",
        password,
        "Access Missing Learner",
    )
    _, _, denied_learner_id = await register_user(
        async_client,
        f"attention_denied_{uuid4().hex[:8]}@example.com",
        password,
        "Denied Learner",
    )
    _, _, intro_learner_id = await register_user(
        async_client,
        f"attention_intro_{uuid4().hex[:8]}@example.com",
        password,
        "Intro Learner",
    )

    access_missing_course, _ = await seed_teacher_course(
        async_client,
        teacher_token=teacher_token,
        learner_id=access_missing_learner_id,
        title="Access Missing Course",
    )
    await set_course_access_classification(
        access_missing_course["id"],
        required_source="intro",
        content_ready=True,
        visibility="public",
    )

    denied_course, _ = await seed_teacher_course(
        async_client,
        teacher_token=teacher_token,
        learner_id=denied_learner_id,
        title="Denied Course",
    )
    await set_course_access_classification(
        denied_course["id"],
        required_source="purchase",
        content_ready=False,
        visibility="private",
    )

    intro_family = await create_course_family(
        async_client,
        token=teacher_token,
        name=f"Intro Attention Family {uuid4().hex[:8]}",
    )
    intro_course = await create_studio_course(
        async_client,
        token=teacher_token,
        family_id=intro_family["id"],
        title="Intro Locked Course",
        drip_enabled=True,
    )
    await create_lesson(
        async_client,
        token=teacher_token,
        course_id=intro_course["id"],
        title="Intro First",
        position=1,
    )
    await create_lesson(
        async_client,
        token=teacher_token,
        course_id=intro_course["id"],
        title="Intro Second",
        position=2,
    )
    await set_course_access_classification(
        intro_course["id"],
        required_source="intro",
        content_ready=True,
        visibility="public",
    )
    await courses_repo.create_course_enrollment(
        user_id=intro_learner_id,
        course_id=intro_course["id"],
        source="intro",
        enrollment_origin="explicit",
    )
    await set_enrollment_unlock_position(
        user_id=intro_learner_id,
        course_id=intro_course["id"],
        current_unlock_position=1,
    )

    response = await async_client.get(
        "/teacher/operations",
        headers=auth_header(teacher_token),
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    attention_by_course = {
        (item["course_id"], item["code"]): item for item in payload["attention"]
    }
    assert (access_missing_course["id"], "access_missing") in attention_by_course
    assert (denied_course["id"], "course_access_denied") in attention_by_course
    assert (intro_course["id"], "intro_selection_locked") in attention_by_course
    assert attention_by_course[(intro_course["id"], "intro_selection_locked")][
        "reason_code"
    ] in {"incomplete_drip", "inactive_transition_window"}
    rows_by_course = {row["course"]["course_id"]: row for row in payload["learners"]}
    assert (
        rows_by_course[access_missing_course["id"]]["attention_state"]["severity"]
        == "blocked"
    )
    assert (
        rows_by_course[denied_course["id"]]["attention_state"]["severity"] == "blocked"
    )
    assert (
        "intro_selection_locked"
        in rows_by_course[intro_course["id"]]["attention_state"]["codes"]
    )


async def test_teacher_operations_projection_scope_shape_and_safety(async_client):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Teacher One",
    )
    await promote_to_teacher(teacher_id)
    other_teacher_token, _, other_teacher_id = await register_user(
        async_client,
        f"other_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Teacher Two",
    )
    await promote_to_teacher(other_teacher_id)
    _, _, learner_id = await register_user(
        async_client,
        f"learner_{uuid4().hex[:8]}@example.com",
        password,
        "Learner One",
    )
    _, _, other_learner_id = await register_user(
        async_client,
        f"other_learner_{uuid4().hex[:8]}@example.com",
        password,
        "Other Learner",
    )

    course, lessons = await seed_teacher_course(
        async_client,
        teacher_token=teacher_token,
        learner_id=learner_id,
        title="Teacher Ops Course",
        drip_enabled=True,
    )
    other_course, _ = await seed_teacher_course(
        async_client,
        teacher_token=other_teacher_token,
        learner_id=other_learner_id,
        title="Other Teacher Course",
    )
    await lesson_completions.create_lesson_completion(
        user_id=learner_id,
        course_id=course["id"],
        lesson_id=lessons[0]["id"],
        completion_source="manual",
    )
    await learner_continue_learning_state.upsert_learner_continue_learning_state(
        user_id=learner_id,
        course_id=course["id"],
        lesson_id=lessons[1]["id"],
    )

    before_audit_count = await count_direct_access_audit_events()
    response = await async_client.get(
        "/teacher/operations",
        headers=auth_header(teacher_token),
    )
    after_audit_count = await count_direct_access_audit_events()

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["source_authority"] == "teacher_operations_projection"
    assert payload["teacher"]["user_id"] == teacher_id
    assert [item["course_id"] for item in payload["courses"]] == [course["id"]]
    assert payload["courses"][0]["learner_count"] == 1
    assert [item["learner"]["user_id"] for item in payload["learners"]] == [learner_id]
    assert other_course["id"] not in str(payload)
    assert other_learner_id not in str(payload)
    assert payload["learners"][0]["progress"]["completed_lesson_count"] == 1
    assert payload["learners"][0]["progress"]["total_lesson_count"] == 2
    assert payload["learners"][0]["progress"]["state"] == "in_progress"
    assert payload["learners"][0]["current_lesson"]["lesson_id"] == lessons[1]["id"]
    assert "email" not in payload["learners"][0]["learner"]
    assert payload["learners"][0]["actions"]
    assert any(action["action"] == "create_invitation" for action in payload["actions"])
    assert any(
        action["action"] == "create_direct_access_grant" and action["enabled"] is True
        for action in payload["learners"][0]["actions"]
    )
    codes = {item["code"] for item in payload["attention"]}
    assert codes <= {
        "access_missing",
        "course_access_denied",
        "lesson_drip_locked",
        "intro_selection_locked",
        "course_family_progression_blocked",
        "authoring_lock_risk",
    }
    assert {"lesson_drip_locked", "authoring_lock_risk"} <= codes
    assert before_audit_count == after_audit_count
    assert_no_forbidden_internal_keys(payload)


async def test_teacher_learner_detail_combines_existing_projection_sources(
    async_client,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"detail_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Detail Teacher",
    )
    await promote_to_teacher(teacher_id)
    _, _, learner_id = await register_user(
        async_client,
        f"detail_learner_{uuid4().hex[:8]}@example.com",
        password,
        "Detail Learner",
    )
    course, lessons = await seed_teacher_course(
        async_client,
        teacher_token=teacher_token,
        learner_id=learner_id,
        title="Detail Course",
    )
    completion = await lesson_completions.create_lesson_completion(
        user_id=learner_id,
        course_id=course["id"],
        lesson_id=lessons[0]["id"],
        completion_source="manual",
    )
    await learner_continue_learning_state.upsert_learner_continue_learning_state(
        user_id=learner_id,
        course_id=course["id"],
        lesson_id=lessons[1]["id"],
    )

    response = await async_client.get(
        f"/teacher/operations/learners/{learner_id}/courses/{course['id']}",
        headers=auth_header(teacher_token),
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["learner"]["user_id"] == learner_id
    assert "email" not in payload["learner"]
    assert payload["course"]["course_id"] == course["id"]
    assert payload["progress_summary"]["completed_lesson_count"] == 1
    assert [item["lesson_id"] for item in payload["lesson_timeline"]] == [
        lessons[0]["id"],
        lessons[1]["id"],
    ]
    assert payload["lesson_timeline"][0]["progression"] == "completed"
    assert payload["latest_completion"]["completion_id"] == str(completion["id"])
    assert payload["latest_completion"]["lesson_id"] == lessons[0]["id"]
    assert payload["continue_learning"]["target"]["lesson_id"] == lessons[1]["id"]
    assert f"{course['id']}:{lessons[0]['id']}" not in str(payload)
    assert payload["sources"]
    assert_no_forbidden_internal_keys(payload)


async def test_course_family_blocked_attention_is_detail_only_and_deterministic(
    async_client,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"family_block_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Family Block Teacher",
    )
    await promote_to_teacher(teacher_id)
    _, _, learner_id = await register_user(
        async_client,
        f"family_block_learner_{uuid4().hex[:8]}@example.com",
        password,
        "Family Block Learner",
    )
    family = await create_course_family(
        async_client,
        token=teacher_token,
        name=f"Blocked Family {uuid4().hex[:8]}",
    )
    source_course = await create_studio_course(
        async_client,
        token=teacher_token,
        family_id=family["id"],
        title="Source Course",
    )
    successor_course = await create_studio_course(
        async_client,
        token=teacher_token,
        family_id=family["id"],
        title="Successor Course",
    )
    source_lesson = await create_lesson(
        async_client,
        token=teacher_token,
        course_id=source_course["id"],
        title="Source Final",
        position=1,
    )
    await create_lesson(
        async_client,
        token=teacher_token,
        course_id=successor_course["id"],
        title="Successor First",
        position=1,
    )
    await make_purchase_renderable_course(source_course["id"])
    await courses_repo.create_course_enrollment(
        user_id=learner_id,
        course_id=source_course["id"],
        source="purchase",
        enrollment_origin="explicit",
    )
    completion = await lesson_completions.create_lesson_completion(
        user_id=learner_id,
        course_id=source_course["id"],
        lesson_id=source_lesson["id"],
        completion_source="manual",
    )

    summary_response = await async_client.get(
        "/teacher/operations",
        headers=auth_header(teacher_token),
    )
    first_detail = await async_client.get(
        (
            f"/teacher/operations/learners/{learner_id}/courses/"
            f"{source_course['id']}"
        ),
        headers=auth_header(teacher_token),
    )
    second_detail = await async_client.get(
        (
            f"/teacher/operations/learners/{learner_id}/courses/"
            f"{source_course['id']}"
        ),
        headers=auth_header(teacher_token),
    )

    assert summary_response.status_code == 200, summary_response.text
    summary = summary_response.json()
    summary_codes = {item["code"] for item in summary["attention"]}
    assert "course_family_progression_blocked" not in summary_codes
    assert any(
        "Detail-only" in str(source.get("note") or "")
        for source in summary["sources"]
        if source["source"] == "course_family_progression"
    )
    assert first_detail.status_code == 200, first_detail.text
    assert second_detail.status_code == 200, second_detail.text
    first_payload = first_detail.json()
    second_payload = second_detail.json()
    assert first_payload == second_payload
    next_step = first_payload["course_family_next_step"]
    assert next_step["outcome"] == "blocked"
    assert next_step["reason_code"] == "successor_course_not_renderable"
    assert next_step["source_completion_id"] == str(completion["id"])
    assert next_step["target_course_id"] == successor_course["id"]
    assert "evaluated_at" not in next_step["evidence"]
    assert next_step["evidence"]["evaluated_at_omitted_reason"] == (
        "volatile_source_timestamp"
    )
    assert {item["code"] for item in first_payload["attention"]} >= {
        "course_family_progression_blocked"
    }
    assert first_payload["latest_completion"]["completion_id"] == str(completion["id"])
    assert f"{source_course['id']}:{source_lesson['id']}" not in str(first_payload)
    assert_no_forbidden_internal_keys(first_payload)


async def test_teacher_learner_detail_does_not_leak_out_of_scope(async_client):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"scope_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Scope Teacher",
    )
    await promote_to_teacher(teacher_id)
    other_teacher_token, _, other_teacher_id = await register_user(
        async_client,
        f"scope_other_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Scope Other Teacher",
    )
    await promote_to_teacher(other_teacher_id)
    _, _, learner_id = await register_user(
        async_client,
        f"scope_learner_{uuid4().hex[:8]}@example.com",
        password,
        "Scope Learner",
    )
    other_course, _ = await seed_teacher_course(
        async_client,
        teacher_token=other_teacher_token,
        learner_id=learner_id,
        title="Out Of Scope Course",
    )

    response = await async_client.get(
        f"/teacher/operations/learners/{learner_id}/courses/{other_course['id']}",
        headers=auth_header(teacher_token),
    )

    assert response.status_code == 404, response.text


async def test_empty_teacher_scope_returns_valid_empty_projection(async_client):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"empty_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Empty Teacher",
    )
    await promote_to_teacher(teacher_id)

    response = await async_client.get(
        "/teacher/operations",
        headers=auth_header(teacher_token),
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["teacher"]["user_id"] == teacher_id
    assert payload["courses"] == []
    assert payload["learners"] == []
    assert payload["attention"] == []
    assert payload["sources"]


async def test_teacher_operations_projection_is_deterministic_for_seeded_state(
    async_client,
    monkeypatch,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"det_teacher_{uuid4().hex[:8]}@example.com",
        password,
        "Deterministic Teacher",
    )
    await promote_to_teacher(teacher_id)
    _, _, learner_id = await register_user(
        async_client,
        f"det_learner_{uuid4().hex[:8]}@example.com",
        password,
        "Deterministic Learner",
    )
    await seed_teacher_course(
        async_client,
        teacher_token=teacher_token,
        learner_id=learner_id,
        title="Deterministic Course",
    )
    fixed_now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(teacher_operations_projection, "_utcnow", lambda: fixed_now)

    first = await async_client.get(
        "/teacher/operations",
        headers=auth_header(teacher_token),
    )
    second = await async_client.get(
        "/teacher/operations",
        headers=auth_header(teacher_token),
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json() == second.json()
