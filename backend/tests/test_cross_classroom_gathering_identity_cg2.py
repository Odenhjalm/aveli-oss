from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import gathering_identity_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GATHERING_ID = "11111111-1111-1111-1111-111111111111"
AUDIENCE_ID = "22222222-2222-2222-2222-222222222222"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
COURSE_FAMILY_ID = "44444444-4444-4444-4444-444444444444"


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

    def connection(self):
        return _FakeConnectionContext(self.conn)


class _FakeConnectionContext:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_FakeConn":
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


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


def _starts_at() -> datetime:
    return datetime(2026, 8, 3, 17, 0, tzinfo=timezone.utc)


def _ends_at() -> datetime:
    return datetime(2026, 8, 3, 18, 0, tzinfo=timezone.utc)


def _payload(*, request_id: str = "create-request") -> schemas.StudioGatheringIdentityRequest:
    return schemas.StudioGatheringIdentityRequest(
        request_id=request_id,
        title="All Intro Gathering",
        description="A shared live session for intro learners.",
        starts_at=_starts_at(),
        duration_minutes=60,
        audience=schemas.StudioGatheringAudienceDefinitionRequest(
            audience_type="specific_classrooms",
            criteria={"classroom_ids": [CLASSROOM_ID]},
        ),
    )


def _gathering_row(
    *,
    lifecycle_status: str = "scheduled",
    request_fingerprint: str = "a" * 64,
) -> dict[str, object]:
    return {
        "gathering_id": GATHERING_ID,
        "teacher_subject_id": TEACHER_ID,
        "title": "All Intro Gathering",
        "description": "A shared live session for intro learners.",
        "scheduled_start_at": _starts_at(),
        "scheduled_end_at": _ends_at(),
        "lifecycle_status": lifecycle_status,
        "visibility_status": "visible",
        "teacher_intent_metadata": {"authority_phase": "CG.2"},
        "request_id": "create-request",
        "request_fingerprint": request_fingerprint,
        "created_by_subject_id": TEACHER_ID,
        "updated_by_subject_id": None,
        "cancelled_at": None,
        "archived_at": None,
        "created_at": _starts_at(),
        "updated_at": _starts_at(),
    }


def _audience_row(
    *,
    audience_type: str = "specific_classrooms",
    criteria: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "audience_definition_id": AUDIENCE_ID,
        "gathering_id": GATHERING_ID,
        "audience_type": audience_type,
        "criteria": criteria or {"classroom_ids": [CLASSROOM_ID]},
        "criteria_fingerprint": "b" * 64,
        "definition_status": "active",
        "created_by_subject_id": TEACHER_ID,
        "updated_by_subject_id": None,
        "created_at": _starts_at(),
        "updated_at": _starts_at(),
    }


def test_audience_definition_dto_allows_targets_but_rejects_resolution_output() -> None:
    definition = schemas.StudioGatheringAudienceDefinitionRequest(
        audience_type="course_families",
        criteria={"course_family_ids": [COURSE_FAMILY_ID]},
    )

    assert definition.audience_type == "course_families"
    assert definition.criteria == {"course_family_ids": [COURSE_FAMILY_ID]}

    with pytest.raises(ValueError, match="resolution output"):
        schemas.StudioGatheringAudienceDefinitionRequest(
            audience_type="specific_classrooms",
            criteria={
                "classroom_ids": [CLASSROOM_ID],
                "eligible_learner_ids": [str(uuid4())],
            },
        )


async def test_create_gathering_persists_one_identity_and_one_audience(monkeypatch) -> None:
    fake_pool = _FakePool()
    payload = _payload()
    captured: dict[str, object] = {"events": []}

    async def fake_get_gathering_by_request_id(**kwargs):  # noqa: ANN001
        captured["get_request"] = kwargs
        return None

    async def fake_create_gathering(**kwargs):  # noqa: ANN001
        captured["create_gathering"] = kwargs
        return _gathering_row(request_fingerprint=kwargs["request_fingerprint"])

    async def fake_create_audience_definition(**kwargs):  # noqa: ANN001
        captured["create_audience"] = kwargs
        return _audience_row(criteria=kwargs["criteria"])

    async def fake_append_lifecycle_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(gathering_identity_service, "pool", fake_pool)
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "get_gathering_by_request_id",
        fake_get_gathering_by_request_id,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "create_gathering",
        fake_create_gathering,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "create_audience_definition",
        fake_create_audience_definition,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "append_lifecycle_event",
        fake_append_lifecycle_event,
    )

    response = await gathering_identity_service.create_gathering(
        payload,
        teacher_id=TEACHER_ID,
    )

    assert fake_pool.conn.commits == 1
    assert str(response.gathering.gathering_id) == GATHERING_ID
    assert response.gathering.lifecycle_status == "scheduled"
    assert not hasattr(response.gathering, "classroom_id")
    assert captured["create_gathering"]["teacher_subject_id"] == TEACHER_ID
    assert captured["create_gathering"]["lifecycle_status"] == "scheduled"
    assert captured["create_audience"]["gathering_id"] == GATHERING_ID
    assert captured["create_audience"]["criteria"] == {"classroom_ids": [CLASSROOM_ID]}
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "gathering_created"
    assert event["audit_metadata"]["audience_resolution"] is False
    assert event["audit_metadata"]["eligible_classrooms"] is False
    assert event["audit_metadata"]["eligible_learners"] is False


async def test_create_gathering_idempotent_replay_does_not_duplicate(monkeypatch) -> None:
    payload = _payload()
    fingerprint = gathering_identity_service._request_fingerprint(payload)
    fake_pool = _FakePool()
    captured = {"create_called": False}

    async def fake_get_gathering_by_request_id(**kwargs):  # noqa: ANN001
        return _gathering_row(request_fingerprint=fingerprint)

    async def fake_get_audience_definition_for_gathering(**kwargs):  # noqa: ANN001
        return _audience_row()

    async def fake_create_gathering(**kwargs):  # noqa: ANN001
        captured["create_called"] = True
        raise AssertionError("idempotent replay must not create another Gathering")

    monkeypatch.setattr(gathering_identity_service, "pool", fake_pool)
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "get_gathering_by_request_id",
        fake_get_gathering_by_request_id,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "get_audience_definition_for_gathering",
        fake_get_audience_definition_for_gathering,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "create_gathering",
        fake_create_gathering,
    )

    response = await gathering_identity_service.create_gathering(
        payload,
        teacher_id=TEACHER_ID,
    )

    assert str(response.gathering.gathering_id) == GATHERING_ID
    assert captured["create_called"] is False
    assert fake_pool.conn.commits == 0


async def test_cancel_gathering_changes_only_gathering_lifecycle(monkeypatch) -> None:
    fake_pool = _FakePool()
    captured: dict[str, object] = {"events": []}

    async def fake_get_gathering_by_id_for_update(**kwargs):  # noqa: ANN001
        return _gathering_row()

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_cancel_gathering(**kwargs):  # noqa: ANN001
        captured["cancel"] = kwargs
        row = _gathering_row(lifecycle_status="cancelled")
        row["cancelled_at"] = _ends_at()
        return row

    async def fake_get_audience_definition_for_gathering(**kwargs):  # noqa: ANN001
        return _audience_row()

    async def fake_append_lifecycle_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(gathering_identity_service, "pool", fake_pool)
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "get_gathering_by_id_for_update",
        fake_get_gathering_by_id_for_update,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "cancel_gathering",
        fake_cancel_gathering,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "get_audience_definition_for_gathering",
        fake_get_audience_definition_for_gathering,
    )
    monkeypatch.setattr(
        gathering_identity_service.gatherings_repo,
        "append_lifecycle_event",
        fake_append_lifecycle_event,
    )

    response = await gathering_identity_service.cancel_gathering(
        GATHERING_ID,
        schemas.StudioGatheringCancelRequest(
            request_id="cancel-request",
            reason_code="teacher.cancelled",
        ),
        teacher_id=TEACHER_ID,
    )

    assert fake_pool.conn.commits == 1
    assert response.gathering.lifecycle_status == "cancelled"
    assert captured["cancel"]["gathering_id"] == GATHERING_ID
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "gathering_cancelled"
    assert event["previous_lifecycle_status"] == "scheduled"
    assert event["next_lifecycle_status"] == "cancelled"
    assert event["audit_metadata"]["audience_resolution"] is False


async def test_studio_gathering_identity_route_is_teacher_only(async_client, monkeypatch):
    _override_teacher()
    payload = _payload()
    calls: list[tuple[str, str]] = []

    async def fake_create_gathering(
        request: schemas.StudioGatheringIdentityRequest,
        *,
        teacher_id: str,
    ):
        calls.append((request.request_id, teacher_id))
        return schemas.StudioGatheringIdentityMutationResponse(
            gathering=schemas.GatheringIdentitySummary(
                gathering_id=GATHERING_ID,
                teacher_subject_id=teacher_id,
                title=request.title,
                description=request.description,
                starts_at=request.starts_at,
                ends_at=_ends_at(),
                duration_minutes=request.duration_minutes,
                lifecycle_status="scheduled",
                audience=schemas.GatheringAudienceDefinitionSummary(
                    audience_definition_id=AUDIENCE_ID,
                    gathering_id=GATHERING_ID,
                    audience_type=request.audience.audience_type,
                    criteria=request.audience.criteria,
                    criteria_fingerprint="c" * 64,
                    definition_status="active",
                ),
            )
        )

    monkeypatch.setattr(
        classroom_routes.gathering_identity_service,
        "create_gathering",
        fake_create_gathering,
    )

    response = await async_client.post(
        "/studio/gatherings",
        json={
            "request_id": payload.request_id,
            "title": payload.title,
            "description": payload.description,
            "starts_at": payload.starts_at.isoformat(),
            "duration_minutes": payload.duration_minutes,
            "audience": {
                "audience_type": "specific_classrooms",
                "criteria": {"classroom_ids": [CLASSROOM_ID]},
            },
        },
    )

    assert response.status_code == 201
    assert calls == [(payload.request_id, TEACHER_ID)]
    body = response.json()
    assert body["gathering"]["gathering_id"] == GATHERING_ID
    assert "classroom_id" not in body["gathering"]
    assert body["gathering"]["audience"]["criteria"] == {
        "classroom_ids": [CLASSROOM_ID]
    }


def test_cg2_baseline_slot_contains_no_resolution_or_classroom_owner_columns() -> None:
    source = (
        Path(__file__).resolve().parents[2]
        / "backend/supabase/baseline_v2_slots"
        / "V2_0114_cross_classroom_gathering_identity.sql"
    ).read_text(encoding="utf-8")

    assert "create table if not exists app.gatherings" in source
    assert "create table if not exists app.gathering_audience_definitions" in source
    assert "classroom_id" not in source
    assert "learner_id" not in source
    assert "app.classroom_schedules" not in source
    assert "app.classrooms" not in source
    assert "app.classroom_replays" not in source
    assert "app.classroom_recording_artifacts" not in source
