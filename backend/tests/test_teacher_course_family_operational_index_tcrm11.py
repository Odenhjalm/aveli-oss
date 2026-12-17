from __future__ import annotations

import inspect
from typing import Any

import pytest

from app.repositories import (
    teacher_course_family_operational_index as operational_index_repo,
)
from app.services import (
    teacher_course_family_operational_index_observability as observability,
)
from app.services import teacher_course_family_operational_index_service as service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


def _scale_rows(family_count: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(family_count):
        family_number = index + 1
        family_id = f"00000000-0000-0000-0000-{family_number:012d}"
        state_selector = index % 3
        classroom_id = (
            f"10000000-0000-0000-0000-{family_number:012d}"
            if state_selector != 1
            else None
        )
        rows.append(
            {
                "course_family_id": family_id,
                "course_family_name": f"Family {family_number:06d}",
                "teacher_id": TEACHER_ID,
                "course_family_created_at": "2026-07-11T00:00:00Z",
                "course_family_order": family_number,
                "course_count": index % 97,
                "classroom_id": classroom_id,
                "classroom_course_family_id": family_id if classroom_id else None,
                "classroom_lifecycle_status": (
                    "active"
                    if state_selector == 0
                    else "draft"
                    if state_selector == 2
                    else None
                ),
                "participant_role": "teacher" if classroom_id else None,
                "participant_status": "active" if classroom_id else None,
            }
        )
    return rows


@pytest.mark.parametrize("family_count", [0, 1, 12, 13, 257])
async def test_tcrm11_complete_finite_envelope_has_no_home_boundary_or_truncation(
    family_count: int,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = _scale_rows(family_count)
    source_call_count = 0

    async def source(_: str) -> list[dict[str, Any]]:
        nonlocal source_call_count
        source_call_count += 1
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

    assert source_call_count == 1
    assert len(response.items) == family_count
    assert len({item.course_family_id for item in response.items}) == family_count
    assert [item.name for item in response.items] == [
        f"Family {index:06d}" for index in range(1, family_count + 1)
    ]
    assert [item.course_count for item in response.items] == [
        index % 97 for index in range(family_count)
    ]
    assert all(
        item.action is None
        if item.operational_state == "unavailable"
        else item.action is not None
        for item in response.items
    )

    completed = next(
        record
        for record in caplog.records
        if record.name == observability.logger.name
        and record.boundary_id == "projection_completed"
    )
    expected_a = sum(index % 3 == 0 for index in range(family_count))
    expected_b = sum(index % 3 == 1 for index in range(family_count))
    expected_c = sum(index % 3 == 2 for index in range(family_count))
    assert completed.source_row_count == family_count
    assert completed.expected_owned_family_count == family_count
    assert completed.returned_item_count == family_count
    assert completed.unique_identity_count == family_count
    assert completed.state_a_count == expected_a
    assert completed.state_b_count == expected_b
    assert completed.state_c_count == expected_c
    assert completed.open_action_count == expected_a
    assert completed.activate_action_count == expected_b
    assert completed.no_action_count == expected_c
    assert completed.ordering_valid is True
    assert completed.completeness_valid is True
    assert completed.truncation_present is False
    assert completed.continuation_present is False
    assert completed.payload_size_bytes == len(
        response.model_dump_json().encode("utf-8")
    )
    assert completed.elapsed_ms >= 0


def test_tcrm11_repository_executes_one_complete_query_without_continuation() -> None:
    source = inspect.getsource(
        operational_index_repo.list_teacher_course_family_operational_source_rows
    ).lower()

    assert source.count("await cur.execute(") == 1
    assert "await cur.fetchall()" in source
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
        "page_size",
        "continuation",
        "home_entry",
        "course_enrollments",
        "lesson_completions",
    ):
        assert forbidden not in source


async def test_tcrm11_service_preserves_repository_order_without_reinterpreting_names(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = _scale_rows(2)
    rows[0]["course_family_name"] = "Zulu"
    rows[1]["course_family_name"] = "Alpha"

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

    assert [item.name for item in response.items] == ["Zulu", "Alpha"]
    completed = next(
        record
        for record in caplog.records
        if record.name == observability.logger.name
        and record.boundary_id == "projection_completed"
    )
    assert completed.ordering_valid is True
    assert completed.completeness_valid is True


async def test_tcrm11_repository_order_preservation_violation_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = _scale_rows(2)
    rows[0]["course_family_order"] = 2
    rows[1]["course_family_order"] = 1

    async def source(_: str) -> list[dict[str, Any]]:
        return rows

    monkeypatch.setattr(
        service.operational_index_repo,
        "list_teacher_course_family_operational_source_rows",
        source,
    )
    caplog.set_level("INFO", logger=observability.logger.name)

    with pytest.raises(
        service.TeacherCourseFamilyOperationalIndexSourceError,
        match="completeness invariant failed",
    ):
        await service.read_teacher_course_family_operational_index(
            teacher_id=TEACHER_ID
        )

    assert not any(
        record.boundary_id == "projection_completed"
        for record in caplog.records
        if record.name == observability.logger.name
    )
    failed = next(
        record
        for record in caplog.records
        if record.name == observability.logger.name
        and record.boundary_id == "projection_failed"
    )
    assert failed.failure_boundary == "operational_state_or_projection_composition"
    assert failed.failure_code == "repository_order_preservation_failed"
    assert failed.ordering_valid is False
    assert failed.completeness_valid is False


def test_tcrm11_service_contains_no_secondary_ordering_comparator() -> None:
    source = inspect.getsource(service)

    assert "_canonical_order_valid" not in source
    assert "family.name.lower()" not in source
    assert "keys == sorted(keys)" not in source
    assert "_repository_order_preserved" in source
