from __future__ import annotations

import inspect
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import Response

from app import db, schemas
from app.capability_route_registry import lookup_capability_route_classification
from app.repositories import (
    teacher_course_family_operational_index as operational_index_repo,
)
from app.routes import studio as studio_routes
from app.services import (
    teacher_course_family_operational_index_observability as observability,
)
from app.services import teacher_course_family_operational_index_service as service
from .test_courses_studio import (
    auth_header,
    cleanup_course_families,
    cleanup_user,
    create_course_family,
    promote_to_teacher,
    register_user,
)


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


async def _cleanup_classrooms_for_course_family(course_family_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                delete from app.classroom_participants as participant
                using app.classrooms as classroom_row
                where participant.classroom_id = classroom_row.id
                  and classroom_row.course_group_id = %s::uuid
                """,
                (course_family_id,),
            )
            await cur.execute(
                """
                delete from app.classrooms
                where course_group_id = %s::uuid
                """,
                (course_family_id,),
            )
            await conn.commit()


def _row(
    family_number: int,
    *,
    name: str,
    canonical_order: int | None = None,
    course_count: int = 0,
    classroom_number: int | None = None,
    lifecycle: str | None = None,
    participant_role: str | None = None,
    participant_status: str | None = None,
) -> dict[str, Any]:
    family_id = f"00000000-0000-0000-0000-{family_number:012d}"
    classroom_id = (
        f"10000000-0000-0000-0000-{classroom_number:012d}"
        if classroom_number is not None
        else None
    )
    return {
        "course_family_id": family_id,
        "course_family_name": name,
        "teacher_id": TEACHER_ID,
        "course_family_created_at": "2026-07-11T00:00:00Z",
        "course_family_order": (
            family_number if canonical_order is None else canonical_order
        ),
        "course_count": course_count,
        "classroom_id": classroom_id,
        "classroom_course_family_id": family_id if classroom_id else None,
        "classroom_lifecycle_status": lifecycle,
        "participant_role": participant_role,
        "participant_status": participant_status,
    }


def test_tcrm3_response_contract_enforces_state_specific_classroom_identity() -> None:
    existing = schemas.TeacherCourseFamilyOperationalIndexItem(
        course_family_id="00000000-0000-0000-0000-000000000001",
        name="Alpha",
        course_count=0,
        operational_state="existing_classroom",
        classroom_id="10000000-0000-0000-0000-000000000001",
        action={
            "type": "open_classroom",
            "classroom_id": "10000000-0000-0000-0000-000000000001",
        },
    )
    assert existing.operational_state == "existing_classroom"
    assert existing.action is not None

    with pytest.raises(ValidationError):
        schemas.TeacherCourseFamilyOperationalIndexItem(
            course_family_id="00000000-0000-0000-0000-000000000002",
            name="Beta",
            course_count=0,
            operational_state="existing_classroom",
        )

    with pytest.raises(ValidationError):
        schemas.TeacherCourseFamilyOperationalIndexItem(
            course_family_id="00000000-0000-0000-0000-000000000003",
            name="Gamma",
            course_count=0,
            operational_state="unavailable",
            classroom_id="10000000-0000-0000-0000-000000000003",
        )

    no_current = schemas.TeacherCourseFamilyOperationalIndexItem(
        course_family_id="00000000-0000-0000-0000-000000000004",
        name="Delta",
        course_count=0,
        operational_state="no_current_classroom",
        action={
            "type": "activate_classroom",
            "course_family_id": "00000000-0000-0000-0000-000000000004",
        },
    )
    assert isinstance(
        no_current.action, schemas.TeacherCourseFamilyActivateClassroomAction
    )

    with pytest.raises(ValidationError):
        schemas.TeacherCourseFamilyOperationalIndexItem(
            course_family_id="00000000-0000-0000-0000-000000000005",
            name="Epsilon",
            course_count=0,
            operational_state="no_current_classroom",
            action={
                "type": "activate_classroom",
                "course_family_id": "00000000-0000-0000-0000-000000000099",
            },
        )


def test_tcrm3_source_query_is_complete_ordered_and_home_independent() -> None:
    source = inspect.getsource(
        operational_index_repo.list_teacher_course_family_operational_source_rows
    ).lower()

    assert "from app.course_families" in source
    assert "left join app.courses" in source
    assert "left join app.classrooms" in source
    assert "left join app.classroom_participants" in source
    assert "where family.teacher_id = %s::uuid" in source
    assert source.count("lower(family.name) asc") == 1
    assert source.count("family.created_at asc") == 1
    assert source.count("family.id asc") == 1
    assert "row_number() over" in source
    assert "family.canonical_order asc" in source
    for forbidden in (
        " limit ",
        " offset ",
        " cursor ",
        "insert into",
        " update ",
        " delete ",
        "app.home",
        "home_entry",
        "course_enrollments",
        "lesson_completions",
        "intro",
    ):
        assert forbidden not in source


def test_tcrm4_action_projection_does_not_execute_mutation_or_encode_routes() -> None:
    source = inspect.getsource(service).lower()
    for forbidden in (
        "create_classroom",
        "studio_classroom_service",
        "activation mutation",
        "/studio/classrooms/",
        "router",
        "http",
    ):
        assert forbidden not in source


async def test_tcrm9_success_evidence_proves_projection_invariants(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = [
        _row(
            1,
            name="Alpha",
            classroom_number=1,
            lifecycle="active",
            participant_role="teacher",
            participant_status="active",
        ),
        _row(2, name="Beta"),
        _row(3, name="Gamma", classroom_number=3, lifecycle="draft"),
    ]

    async def source(_: str) -> list[dict[str, Any]]:
        return rows

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        source,
    )
    caplog.set_level("INFO", logger=observability.logger.name)

    response = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )

    assert len(response.items) == 3
    records = [
        record for record in caplog.records if record.name == observability.logger.name
    ]
    started = next(
        record for record in records if record.boundary_id == "projection_started"
    )
    completed = next(
        record for record in records if record.boundary_id == "projection_completed"
    )
    assert completed.projection_attempt_id == started.projection_attempt_id
    assert completed.result == "completed"
    assert completed.expected_owned_family_count == 3
    assert completed.returned_item_count == 3
    assert completed.unique_identity_count == 3
    assert completed.state_a_count == 1
    assert completed.state_b_count == 1
    assert completed.state_c_count == 1
    assert completed.open_action_count == 1
    assert completed.activate_action_count == 1
    assert completed.no_action_count == 1
    assert completed.current_candidate_zero_count == 1
    assert completed.current_candidate_one_count == 2
    assert completed.current_candidate_multiple_count == 0
    assert completed.draft_current_count == 1
    assert completed.ordering_valid is True
    assert completed.completeness_valid is True
    assert completed.truncation_present is False
    assert completed.continuation_present is False
    assert completed.payload_size_bytes > 0
    assert completed.elapsed_ms >= 0
    assert completed._aveli_safe_fields_only is True
    for forbidden_field in (
        "teacher_id",
        "course_family_id",
        "classroom_id",
        "course_family_name",
        "email",
        "token",
        "payload",
    ):
        assert forbidden_field not in completed.__dict__


async def test_tcrm9_source_failure_is_symmetric_private_and_not_state_c(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    private_detail = "private-family-name private@example.com secret-token"

    async def failing_source(_: str) -> list[dict[str, Any]]:
        raise RuntimeError(private_detail)

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        failing_source,
    )
    caplog.set_level("INFO", logger=observability.logger.name)

    with pytest.raises(RuntimeError, match="private-family-name"):
        await service.read_teacher_course_family_operational_index(
            teacher_id=TEACHER_ID
        )

    records = [
        record for record in caplog.records if record.name == observability.logger.name
    ]
    assert [record.boundary_id for record in records] == [
        "projection_started",
        "projection_failed",
    ]
    assert records[1].projection_attempt_id == records[0].projection_attempt_id
    assert records[1].failure_boundary == "composite_source_execution"
    assert records[1].failure_code == "composite_source_execution_failure"
    assert not hasattr(records[1], "state_c_count")
    assert private_detail not in caplog.text
    assert TEACHER_ID not in caplog.text


async def test_tcrm9_state_c_is_completed_evidence_not_failure(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def source(_: str) -> list[dict[str, Any]]:
        return [_row(1, name="Alpha", classroom_number=1, lifecycle="draft")]

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        source,
    )
    caplog.set_level("INFO", logger=observability.logger.name)

    response = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )

    assert response.items[0].operational_state == "unavailable"
    records = [
        record for record in caplog.records if record.name == observability.logger.name
    ]
    assert not any(record.boundary_id == "projection_failed" for record in records)
    completed = next(
        record for record in records if record.boundary_id == "projection_completed"
    )
    assert completed.state_c_count == 1
    assert completed.no_action_count == 1
    assert completed.failure_class is None


def test_tcrm9_observability_is_home_independent_and_non_authoritative() -> None:
    source = inspect.getsource(observability).lower()
    for forbidden in (
        "home_entry",
        "homeclassroom",
        "continue_learning",
        "learner_progression",
        "authorization_header",
        "access_token",
        "refresh_token",
        "course_family_name",
        "classroom_id",
        "teacher_id",
    ):
        assert forbidden not in source
    assert "evidence must not change behavior" in source


async def test_tcrm9_observability_failure_cannot_change_projection_behavior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def source(_: str) -> list[dict[str, Any]]:
        return [_row(1, name="Alpha")]

    def failing_logger(*args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("observability unavailable")

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        source,
    )
    monkeypatch.setattr(observability.logger, "info", failing_logger)

    response = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )

    assert response.items[0].operational_state == "no_current_classroom"


async def test_tcrm3_projects_complete_mutually_exclusive_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        _row(
            1,
            name="Alpha",
            course_count=2,
            classroom_number=1,
            lifecycle="active",
            participant_role="teacher",
            participant_status="active",
        ),
        _row(2, name="Beta", course_count=0),
        _row(
            4,
            name="Delta",
            canonical_order=3,
            classroom_number=4,
            lifecycle="active",
            participant_role="teacher",
            participant_status="blocked",
        ),
        _row(
            5,
            name="Epsilon",
            canonical_order=4,
            classroom_number=5,
            lifecycle="archived",
        ),
        _row(
            3,
            name="Gamma",
            canonical_order=5,
            classroom_number=3,
            lifecycle="draft",
        ),
        _row(
            6,
            name="Zeta",
            canonical_order=6,
            classroom_number=61,
            lifecycle="draft",
        ),
        _row(
            6,
            name="Zeta",
            canonical_order=6,
            classroom_number=62,
            lifecycle="active",
        ),
    ]

    async def fake_source(source_teacher_id: str) -> list[dict[str, Any]]:
        assert source_teacher_id == TEACHER_ID
        return rows

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        fake_source,
    )

    response = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )

    assert [item.name for item in response.items] == [
        "Alpha",
        "Beta",
        "Delta",
        "Epsilon",
        "Gamma",
        "Zeta",
    ]
    assert [item.operational_state for item in response.items] == [
        "existing_classroom",
        "no_current_classroom",
        "unavailable",
        "no_current_classroom",
        "unavailable",
        "unavailable",
    ]
    assert response.items[0].classroom_id is not None
    assert all(item.classroom_id is None for item in response.items[1:])
    assert response.items[1].course_count == 0
    assert len({item.course_family_id for item in response.items}) == len(
        response.items
    )
    assert [
        item.action.type if item.action is not None else None for item in response.items
    ] == [
        "open_classroom",
        "activate_classroom",
        None,
        "activate_classroom",
        None,
        None,
    ]
    open_action = response.items[0].action
    assert isinstance(open_action, schemas.TeacherCourseFamilyOpenClassroomAction)
    assert open_action.classroom_id == response.items[0].classroom_id
    activate_action = response.items[1].action
    assert isinstance(
        activate_action, schemas.TeacherCourseFamilyActivateClassroomAction
    )
    assert activate_action.course_family_id == response.items[1].course_family_id
    assert all("route" not in item.model_dump_json() for item in response.items)


async def test_tcrm3_owner_access_does_not_require_participant_or_learner_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        _row(
            1,
            name="Owner Classroom",
            classroom_number=1,
            lifecycle="active",
        )
    ]

    async def fake_source(_: str) -> list[dict[str, Any]]:
        return rows

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        fake_source,
    )
    response = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )
    assert response.items[0].operational_state == "existing_classroom"

    source = inspect.getsource(service).lower()
    for forbidden in (
        "course_enrollment",
        "authorized_course",
        "home_entry",
        "home_provider",
        "lesson_completion",
    ):
        assert forbidden not in source


@pytest.mark.parametrize(
    "mutate",
    [
        lambda row: row.update(classroom_lifecycle_status="unsupported"),
        lambda row: row.update(
            classroom_course_family_id="ffffffff-ffff-ffff-ffff-ffffffffffff"
        ),
        lambda row: row.update(
            participant_role="teacher", participant_status="unknown"
        ),
        lambda row: row.update(teacher_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
        lambda row: row.update(course_count=-1),
    ],
)
async def test_tcrm3_malformed_source_fails_projection(
    monkeypatch: pytest.MonkeyPatch,
    mutate,
) -> None:
    row = _row(1, name="Alpha", classroom_number=1, lifecycle="active")
    mutate(row)

    async def fake_source(_: str) -> list[dict[str, Any]]:
        return [row]

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        fake_source,
    )
    with pytest.raises(service.TeacherCourseFamilyOperationalIndexSourceError):
        await service.read_teacher_course_family_operational_index(
            teacher_id=TEACHER_ID
        )


async def test_tcrm3_source_execution_failure_is_not_state_c(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SourceFailure(RuntimeError):
        pass

    async def failing_source(_: str) -> list[dict[str, Any]]:
        raise SourceFailure("source unavailable")

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        failing_source,
    )
    with pytest.raises(SourceFailure, match="source unavailable"):
        await service.read_teacher_course_family_operational_index(
            teacher_id=TEACHER_ID
        )


async def test_tcrm8_each_read_recomposes_current_source_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [_row(1, name="Family", course_count=0)]
    source_reads = 0

    async def changing_source(_: str) -> list[dict[str, Any]]:
        nonlocal source_reads
        source_reads += 1
        return rows

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        changing_source,
    )

    first = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )
    assert first.items[0].operational_state == "no_current_classroom"

    rows[:] = [
        _row(
            1,
            name="Family",
            course_count=1,
            classroom_number=1,
            lifecycle="active",
            participant_role="teacher",
            participant_status="active",
        )
    ]
    second = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )
    assert second.items[0].operational_state == "existing_classroom"
    assert second.items[0].course_count == 1

    rows[0]["participant_status"] = "blocked"
    third = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )
    assert third.items[0].operational_state == "unavailable"
    assert third.items[0].action is None

    rows[0]["participant_status"] = "active"
    rows[0]["classroom_lifecycle_status"] = "archived"
    rows[0]["course_family_name"] = "Renamed Family"
    fourth = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )
    assert fourth.items[0].operational_state == "no_current_classroom"
    assert fourth.items[0].name == "Renamed Family"
    assert source_reads == 4


async def test_tcrm8_unsafe_mapping_change_fails_until_source_is_repaired(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    row = _row(1, name="Family", classroom_number=1, lifecycle="active")

    async def source(_: str) -> list[dict[str, Any]]:
        return [row]

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        source,
    )
    caplog.set_level("INFO", logger=observability.logger.name)

    row["classroom_course_family_id"] = "ffffffff-ffff-ffff-ffff-ffffffffffff"
    with pytest.raises(service.TeacherCourseFamilyOperationalIndexSourceError):
        await service.read_teacher_course_family_operational_index(
            teacher_id=TEACHER_ID
        )
    failed = next(
        record
        for record in caplog.records
        if record.name == observability.logger.name
        and record.boundary_id == "projection_failed"
    )
    assert failed.failure_boundary == "classroom_identity_lifecycle_or_access_source"
    assert failed.failure_code == "invalid_classroom_source"
    assert failed.unsafe_conflict_count == 1

    caplog.clear()
    row["classroom_course_family_id"] = row["course_family_id"]
    repaired = await service.read_teacher_course_family_operational_index(
        teacher_id=TEACHER_ID
    )
    assert repaired.items[0].operational_state == "existing_classroom"


async def test_tcrm3_route_delegates_only_authenticated_teacher_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = schemas.TeacherCourseFamilyOperationalIndexResponse(items=[])

    async def fake_read(*, teacher_id: str):
        assert teacher_id == TEACHER_ID
        return expected

    monkeypatch.setattr(
        studio_routes.teacher_course_family_operational_index_service,
        "read_teacher_course_family_operational_index",
        fake_read,
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/studio/course-family-operational-index",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
            "scheme": "http",
        }
    )
    response_context = Response()
    response = await studio_routes.teacher_course_family_operational_index(
        request,
        response_context,
        {"id": TEACHER_ID},
    )
    assert response == expected
    assert response_context.headers["X-Aveli-Payload-Bytes"] == "12"


def test_tcrm3_route_is_registered_under_teacher_authority() -> None:
    record = lookup_capability_route_classification(
        "GET", "/studio/course-family-operational-index"
    )
    assert record is not None
    assert record.auth_boundary == "teacher_entry"
    assert record.contract_owner.endswith(
        "teacher_classroom_read_model_authority_contract.md"
    )
    assert "classroom_read_projection" in record.capabilities
    assert record.response_filter_required is True


async def test_tcrm9_unauthenticated_request_has_correlated_boundary_evidence(
    async_client,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger=observability.logger.name)

    response = await async_client.get(
        "/studio/course-family-operational-index",
        headers={"X-Request-ID": "tcrm9-unauthenticated"},
    )

    assert response.status_code == 401
    records = [
        record for record in caplog.records if record.name == observability.logger.name
    ]
    assert [record.boundary_id for record in records] == [
        "request_entered",
        "http_response_committed",
    ]
    assert all(record.request_id == "tcrm9-unauthenticated" for record in records)
    assert records[-1].result == "failed"
    assert records[-1].failure_class == "authentication_denied"
    assert records[-1].status_code == 401


async def test_tcrm9_teacher_denial_identifies_earliest_authorization_boundary(
    async_client,
    caplog: pytest.LogCaptureFixture,
) -> None:
    email = f"tcrm9-denied-{uuid4().hex[:8]}@example.com"
    token, _, learner_id = await register_user(
        async_client,
        email,
        "Passw0rd!",
        "TCRM 9 Learner",
    )
    caplog.clear()
    caplog.set_level("INFO", logger=observability.logger.name)
    try:
        response = await async_client.get(
            "/studio/course-family-operational-index",
            headers={
                **auth_header(token),
                "X-Request-ID": "tcrm9-teacher-denied",
            },
        )

        assert response.status_code == 403
        records = [
            record
            for record in caplog.records
            if record.name == observability.logger.name
        ]
        by_boundary = {record.boundary_id: record for record in records}
        assert by_boundary["identity_resolution_completed"].result == "completed"
        assert by_boundary["app_entry_resolution_completed"].result == "completed"
        teacher_denial = by_boundary["teacher_authorization_completed"]
        assert teacher_denial.result == "failed"
        assert teacher_denial.failure_class == "teacher_authorization_denied"
        assert by_boundary["http_response_committed"].status_code == 403
        assert all(record.request_id == "tcrm9-teacher-denied" for record in records)
        assert email not in caplog.text
        assert learner_id not in caplog.text
    finally:
        await cleanup_user(learner_id)


async def test_tcrm3_mounted_source_query_returns_complete_canonical_order(
    async_client,
    caplog: pytest.LogCaptureFixture,
) -> None:
    email = f"tcrm3-{uuid4().hex[:10]}@example.com"
    token, _, teacher_id = await register_user(
        async_client,
        email,
        "Passw0rd!",
        "TCRM 3 Teacher",
    )
    await promote_to_teacher(teacher_id)

    try:
        await create_course_family(async_client, token=token, name="Zulu")
        await create_course_family(async_client, token=token, name="alpha")

        caplog.clear()
        caplog.set_level("INFO", logger=observability.logger.name)
        response = await async_client.get(
            "/studio/course-family-operational-index",
            headers={
                **auth_header(token),
                "X-Request-ID": "tcrm9-mounted-success",
            },
        )

        assert response.status_code == 200, response.text
        assert [item["name"] for item in response.json()["items"]] == [
            "alpha",
            "Zulu",
        ]
        assert all(
            item["operational_state"] == "no_current_classroom"
            for item in response.json()["items"]
        )
        assert all(item["classroom_id"] is None for item in response.json()["items"])
        assert all(
            item["action"]
            == {
                "type": "activate_classroom",
                "course_family_id": item["course_family_id"],
            }
            for item in response.json()["items"]
        )
        assert int(response.headers["X-Aveli-Payload-Bytes"]) == len(response.content)
        records = [
            record
            for record in caplog.records
            if record.name == observability.logger.name
        ]
        boundary_ids = [record.boundary_id for record in records]
        for required_boundary in (
            "request_entered",
            "identity_resolution_completed",
            "app_entry_resolution_completed",
            "teacher_authorization_completed",
            "projection_started",
            "projection_completed",
            "response_serialization_started",
            "response_serialization_completed",
            "http_response_committed",
        ):
            assert required_boundary in boundary_ids
        assert all(record.request_id == "tcrm9-mounted-success" for record in records)
        assert (
            next(
                record
                for record in records
                if record.boundary_id == "http_response_committed"
            ).status_code
            == 200
        )
        assert next(
            record for record in records if record.boundary_id == "projection_completed"
        ).payload_size_bytes == len(response.content)
    finally:
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)


async def test_tcrm7_activation_remains_a_separate_mutation_and_source_transition(
    async_client,
) -> None:
    email = f"tcrm7-{uuid4().hex[:10]}@example.com"
    token, _, teacher_id = await register_user(
        async_client,
        email,
        "Passw0rd!",
        "TCRM 7 Teacher",
    )
    await promote_to_teacher(teacher_id)
    family_id: str | None = None

    try:
        family = await create_course_family(
            async_client,
            token=token,
            name="Activation Boundary",
        )
        family_id = str(family["id"])

        before = await async_client.get(
            "/studio/course-family-operational-index",
            headers=auth_header(token),
        )
        assert before.status_code == 200, before.text
        assert before.json()["items"] == [
            {
                "course_family_id": family_id,
                "name": "Activation Boundary",
                "course_count": 0,
                "operational_state": "no_current_classroom",
                "classroom_id": None,
                "action": {
                    "type": "activate_classroom",
                    "course_family_id": family_id,
                },
            }
        ]

        activation = await async_client.post(
            "/studio/classrooms",
            headers=auth_header(token),
            json={
                "course_group_id": family_id,
                "classroom_status": "active",
            },
        )
        assert activation.status_code == 201, activation.text
        classroom_id = activation.json()["classroom"]["classroom_id"]

        after = await async_client.get(
            "/studio/course-family-operational-index",
            headers=auth_header(token),
        )
        assert after.status_code == 200, after.text
        assert after.json()["items"] == [
            {
                "course_family_id": family_id,
                "name": "Activation Boundary",
                "course_count": 0,
                "operational_state": "existing_classroom",
                "classroom_id": classroom_id,
                "action": {
                    "type": "open_classroom",
                    "classroom_id": classroom_id,
                },
            }
        ]
    finally:
        if family_id is not None:
            await _cleanup_classrooms_for_course_family(family_id)
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)


async def test_tcrm8_mounted_family_and_course_changes_refresh_on_next_read(
    async_client,
) -> None:
    email = f"tcrm8-{uuid4().hex[:10]}@example.com"
    token, _, teacher_id = await register_user(
        async_client,
        email,
        "Passw0rd!",
        "TCRM 8 Teacher",
    )
    await promote_to_teacher(teacher_id)
    course_id: str | None = None

    async def read_items() -> list[dict[str, Any]]:
        response = await async_client.get(
            "/studio/course-family-operational-index",
            headers=auth_header(token),
        )
        assert response.status_code == 200, response.text
        return response.json()["items"]

    try:
        assert await read_items() == []

        source_family = await create_course_family(
            async_client,
            token=token,
            name="Zulu Source",
        )
        source_family_id = str(source_family["id"])
        items = await read_items()
        assert [(item["name"], item["course_count"]) for item in items] == [
            ("Zulu Source", 0)
        ]

        renamed = await async_client.patch(
            f"/studio/course-families/{source_family_id}",
            headers=auth_header(token),
            json={"name": "Alpha Source"},
        )
        assert renamed.status_code == 200, renamed.text
        assert [item["name"] for item in await read_items()] == ["Alpha Source"]

        created_course = await async_client.post(
            "/studio/courses",
            headers=auth_header(token),
            json={
                "title": "Fresh Course",
                "slug": f"fresh-{uuid4().hex[:8]}",
                "course_group_id": source_family_id,
                "price_amount_cents": None,
                "drip_enabled": False,
                "drip_interval_days": None,
            },
        )
        assert created_course.status_code == 200, created_course.text
        course_id = str(created_course.json()["id"])
        assert (await read_items())[0]["course_count"] == 1

        target_family = await create_course_family(
            async_client,
            token=token,
            name="Beta Target",
        )
        target_family_id = str(target_family["id"])
        retired_move = await async_client.post(
            f"/studio/courses/{course_id}/move-family",
            headers=auth_header(token),
            json={"course_group_id": target_family_id},
        )
        assert retired_move.status_code == 404, retired_move.text
        items = await read_items()
        assert [(item["name"], item["course_count"]) for item in items] == [
            ("Alpha Source", 1),
            ("Beta Target", 0),
        ]

        deleted_course = await async_client.delete(
            f"/studio/courses/{course_id}",
            headers=auth_header(token),
        )
        assert deleted_course.status_code < 300, deleted_course.text
        course_id = None
        assert [item["course_count"] for item in await read_items()] == [0, 0]

        for family_id in (source_family_id, target_family_id):
            deleted_family = await async_client.delete(
                f"/studio/course-families/{family_id}",
                headers=auth_header(token),
            )
            assert deleted_family.status_code < 300, deleted_family.text
        assert await read_items() == []
    finally:
        if course_id is not None:
            await async_client.delete(
                f"/studio/courses/{course_id}",
                headers=auth_header(token),
            )
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)


async def test_tcrm8_mounted_ownership_change_updates_both_owner_scopes(
    async_client,
) -> None:
    first_token, _, first_teacher_id = await register_user(
        async_client,
        f"tcrm8-owner-a-{uuid4().hex[:8]}@example.com",
        "Passw0rd!",
        "TCRM 8 Owner A",
    )
    second_token, _, second_teacher_id = await register_user(
        async_client,
        f"tcrm8-owner-b-{uuid4().hex[:8]}@example.com",
        "Passw0rd!",
        "TCRM 8 Owner B",
    )
    await promote_to_teacher(first_teacher_id)
    await promote_to_teacher(second_teacher_id)

    try:
        family = await create_course_family(
            async_client,
            token=first_token,
            name="Transferred Family",
        )
        family_id = str(family["id"])

        first_before = await async_client.get(
            "/studio/course-family-operational-index",
            headers=auth_header(first_token),
        )
        assert first_before.status_code == 200, first_before.text
        assert [item["course_family_id"] for item in first_before.json()["items"]] == [
            family_id
        ]

        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.course_families
                       set teacher_id = %s::uuid
                     where id = %s::uuid
                    """,
                    (second_teacher_id, family_id),
                )
                await conn.commit()

        first_after = await async_client.get(
            "/studio/course-family-operational-index",
            headers=auth_header(first_token),
        )
        second_after = await async_client.get(
            "/studio/course-family-operational-index",
            headers=auth_header(second_token),
        )
        assert first_after.status_code == 200, first_after.text
        assert second_after.status_code == 200, second_after.text
        assert first_after.json()["items"] == []
        assert [item["course_family_id"] for item in second_after.json()["items"]] == [
            family_id
        ]
    finally:
        await cleanup_course_families(first_teacher_id)
        await cleanup_course_families(second_teacher_id)
        await cleanup_user(first_teacher_id)
        await cleanup_user(second_teacher_id)
