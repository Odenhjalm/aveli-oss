from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import eligible_classroom_projection_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
OTHER_TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
GATHERING_ID = "11111111-1111-1111-1111-111111111111"
AUDIENCE_ID = "22222222-2222-2222-2222-222222222222"
RESOLUTION_ID = "33333333-3333-3333-3333-333333333333"
CLASSROOM_ID = "44444444-4444-4444-4444-444444444444"
SECOND_CLASSROOM_ID = "55555555-5555-5555-5555-555555555555"
COURSE_FAMILY_ID = "66666666-6666-6666-6666-666666666666"


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_teacher(user_id: str = TEACHER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


def _now() -> datetime:
    return datetime(2026, 8, 3, 17, 0, tzinfo=timezone.utc)


def _header(
    *,
    teacher_id: str = TEACHER_ID,
    resolution_status: str | None = "current",
    eligible_classroom_count: int = 2,
    eligible_learner_count: int = 3,
    audience_definition_id: str | None = AUDIENCE_ID,
    resolution_id: str | None = RESOLUTION_ID,
    failure_code: str | None = None,
) -> dict[str, object]:
    return {
        "gathering_id": GATHERING_ID,
        "teacher_subject_id": teacher_id,
        "gathering_lifecycle_status": "scheduled",
        "gathering_visibility_status": "visible",
        "audience_definition_id": audience_definition_id,
        "audience_type": "specific_classrooms"
        if audience_definition_id is not None
        else None,
        "criteria_fingerprint": "a" * 64 if audience_definition_id is not None else None,
        "definition_status": "active" if audience_definition_id is not None else None,
        "resolution_id": resolution_id,
        "resolution_status": resolution_status,
        "request_id": "resolve-request" if resolution_id is not None else None,
        "request_fingerprint": "b" * 64 if resolution_id is not None else None,
        "eligible_classroom_count": eligible_classroom_count
        if resolution_id is not None
        else None,
        "eligible_learner_count": eligible_learner_count
        if resolution_id is not None
        else None,
        "failure_code": failure_code,
        "failure_detail": None,
        "resolved_at": _now() if resolution_id is not None else None,
        "stale_at": None,
        "resolution_updated_at": _now() if resolution_id is not None else None,
    }


def _classroom_row(classroom_id: str = CLASSROOM_ID) -> dict[str, object]:
    return {
        "eligibility_id": str(uuid4()),
        "resolution_id": RESOLUTION_ID,
        "gathering_id": GATHERING_ID,
        "audience_definition_id": AUDIENCE_ID,
        "classroom_id": classroom_id,
        "course_group_id": COURSE_FAMILY_ID,
        "classroom_lifecycle_status": "active",
        "eligibility_state": "eligible",
        "reason_code": "specific_classroom_selected",
        "source_authority": "classroom_authority",
        "source_snapshot": {"course_group_id": COURSE_FAMILY_ID},
        "eligible_since": _now(),
    }


def _projection_response(
    *,
    status: str = "ready",
) -> schemas.StudioEligibleClassroomProjectionResponse:
    return schemas.StudioEligibleClassroomProjectionResponse(
        eligible_classroom_projection=schemas.EligibleClassroomProjectionSummary(
            gathering_id=GATHERING_ID,
            audience_definition_id=AUDIENCE_ID,
            resolution_id=RESOLUTION_ID,
            projection_status=status,
            resolution_status="current",
            audience_type="specific_classrooms",
            eligible_classroom_count=1,
            resolution_eligible_classroom_count=1,
            resolution_eligible_learner_count=2,
            failure_code=None,
            failure_detail=None,
            resolved_at=_now(),
            stale_at=None,
            eligible_classrooms=[
                schemas.EligibleClassroomProjectionItem(**_classroom_row())
            ],
        )
    )


async def test_projection_reads_current_resolution_without_resolving(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_header(**kwargs):  # noqa: ANN001
        captured["header_kwargs"] = kwargs
        return _header()

    async def fake_classrooms(**kwargs):  # noqa: ANN001
        captured["classroom_kwargs"] = kwargs
        return [_classroom_row(CLASSROOM_ID), _classroom_row(SECOND_CLASSROOM_ID)]

    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "get_projection_header",
        fake_header,
    )
    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "list_eligible_classrooms",
        fake_classrooms,
    )

    response = await eligible_classroom_projection_service.read_projection(
        GATHERING_ID,
        teacher_id=TEACHER_ID,
    )

    projection = response.eligible_classroom_projection
    assert projection.projection_status == "ready"
    assert projection.eligible_classroom_count == 2
    assert projection.resolution_eligible_classroom_count == 2
    assert projection.resolution_eligible_learner_count == 3
    assert [str(item.classroom_id) for item in projection.eligible_classrooms] == [
        CLASSROOM_ID,
        SECOND_CLASSROOM_ID,
    ]
    assert captured["classroom_kwargs"] == {"resolution_id": RESOLUTION_ID}


async def test_projection_unresolved_state_does_not_resolve_audience(monkeypatch) -> None:
    captured = {"classroom_query": False}

    async def fake_header(**kwargs):  # noqa: ANN001
        return _header(
            resolution_status=None,
            resolution_id=None,
            eligible_classroom_count=0,
            eligible_learner_count=0,
        )

    async def fail_classrooms(**kwargs):  # noqa: ANN001
        captured["classroom_query"] = True
        raise AssertionError("unresolved projection must not query Classroom rows")

    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "get_projection_header",
        fake_header,
    )
    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "list_eligible_classrooms",
        fail_classrooms,
    )

    response = await eligible_classroom_projection_service.read_projection(
        GATHERING_ID,
        teacher_id=TEACHER_ID,
    )

    projection = response.eligible_classroom_projection
    assert projection.projection_status == "unresolved"
    assert projection.failure_code == "audience_resolution_missing"
    assert projection.eligible_classrooms == []
    assert captured["classroom_query"] is False


async def test_projection_denies_wrong_teacher(monkeypatch) -> None:
    async def fake_header(**kwargs):  # noqa: ANN001
        return _header(teacher_id=OTHER_TEACHER_ID)

    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "get_projection_header",
        fake_header,
    )

    with pytest.raises(
        eligible_classroom_projection_service.EligibleClassroomProjectionForbiddenError,
        match="teacher_gathering_forbidden",
    ):
        await eligible_classroom_projection_service.read_projection(
            GATHERING_ID,
            teacher_id=TEACHER_ID,
        )


async def test_projection_fails_closed_on_duplicate_classroom_rows(monkeypatch) -> None:
    async def fake_header(**kwargs):  # noqa: ANN001
        return _header(eligible_classroom_count=2)

    async def duplicate_classrooms(**kwargs):  # noqa: ANN001
        return [_classroom_row(CLASSROOM_ID), _classroom_row(CLASSROOM_ID)]

    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "get_projection_header",
        fake_header,
    )
    monkeypatch.setattr(
        eligible_classroom_projection_service.projection_repo,
        "list_eligible_classrooms",
        duplicate_classrooms,
    )

    with pytest.raises(
        eligible_classroom_projection_service.EligibleClassroomProjectionConflictError,
        match="eligible_classroom_projection_duplicate",
    ):
        await eligible_classroom_projection_service.read_projection(
            GATHERING_ID,
            teacher_id=TEACHER_ID,
        )


async def test_projection_route_is_teacher_only(async_client, monkeypatch) -> None:
    _override_teacher()
    calls: list[tuple[str, str]] = []

    async def fake_read_projection(
        gathering_id: str,
        *,
        teacher_id: str,
    ) -> schemas.StudioEligibleClassroomProjectionResponse:
        calls.append((gathering_id, teacher_id))
        return _projection_response()

    monkeypatch.setattr(
        classroom_routes.eligible_classroom_projection_service,
        "read_projection",
        fake_read_projection,
    )

    response = await async_client.get(
        f"/studio/gatherings/{GATHERING_ID}/eligible-classrooms"
    )

    assert response.status_code == 200
    assert calls == [(GATHERING_ID, TEACHER_ID)]
    body = response.json()["eligible_classroom_projection"]
    assert body["projection_status"] == "ready"
    assert "home" not in body
    assert "replay" not in body
    assert "recording" not in body


def test_cg4_projection_does_not_import_resolution_or_consumers() -> None:
    root = Path(__file__).resolve().parents[2]
    service = (
        root / "backend/app/services/eligible_classroom_projection_service.py"
    ).read_text(encoding="utf-8")
    repository = (
        root / "backend/app/repositories/eligible_classroom_projection.py"
    ).read_text(encoding="utf-8")

    assert "resolve_audience(" not in service
    assert "audience_resolution_service" not in service
    assert "insert " not in repository.lower()
    assert "update " not in repository.lower()
    assert "delete " not in repository.lower()
    assert "app.home" not in repository
    assert "app.classroom_replays" not in repository
    assert "app.classroom_recording" not in repository
    assert "livekit" not in repository.lower()
