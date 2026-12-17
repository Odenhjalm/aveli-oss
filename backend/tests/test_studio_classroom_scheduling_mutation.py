from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import gathering_audience_preview
from app.services import studio_classroom_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
OTHER_COURSE_GROUP_ID = "88888888-8888-8888-8888-888888888888"
COURSE_ID = "11111111-1111-1111-1111-111111111111"
LESSON_ID = "22222222-2222-2222-2222-222222222222"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
SCHEDULE_ID = "44444444-4444-4444-4444-444444444444"
SESSION_ID = "55555555-5555-5555-5555-555555555555"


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


def _start_at() -> datetime:
    return datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)


def _end_at() -> datetime:
    return datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc)


def _session_request() -> schemas.StudioClassroomSessionCreateRequest:
    return schemas.StudioClassroomSessionCreateRequest(
        scheduled_start_at=_start_at(),
        scheduled_end_at=_end_at(),
    )


def _classroom_row(status: str = "active") -> dict[str, object]:
    return {
        "id": CLASSROOM_ID,
        "course_group_id": COURSE_GROUP_ID,
        "course_id": COURSE_ID,
        "lesson_id": LESSON_ID,
        "lifecycle_status": status,
    }


def _schedule_row() -> dict[str, object]:
    return {
        "id": SCHEDULE_ID,
        "classroom_id": CLASSROOM_ID,
        "scheduled_start_at": _start_at(),
        "scheduled_end_at": _end_at(),
        "schedule_status": "scheduled",
    }


def _session_row(*, lifecycle_status: str = "scheduled") -> dict[str, object]:
    return {
        "id": SESSION_ID,
        "classroom_id": CLASSROOM_ID,
        "schedule_id": SCHEDULE_ID,
        "lifecycle_status": lifecycle_status,
        "started_at": None,
        "ended_at": None,
        "cancelled_at": None,
    }


def _event_row(
    *,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    sequence: int,
) -> dict[str, object]:
    return {
        "id": str(uuid4()),
        "session_id": SESSION_ID,
        "classroom_id": CLASSROOM_ID,
        "event_type": event_type,
        "previous_lifecycle_status": previous_lifecycle_status,
        "next_lifecycle_status": next_lifecycle_status,
        "session_event_sequence": sequence,
        "occurred_at": datetime(2026, 5, 11, 16, sequence, tzinfo=timezone.utc),
    }


def _event_model(
    *,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    sequence: int,
) -> schemas.ClassroomSessionLifecycleEventSummary:
    row = _event_row(
        event_type=event_type,
        previous_lifecycle_status=previous_lifecycle_status,
        next_lifecycle_status=next_lifecycle_status,
        sequence=sequence,
    )
    return schemas.ClassroomSessionLifecycleEventSummary(
        event_id=row["id"],
        session_id=row["session_id"],
        classroom_id=row["classroom_id"],
        event_type=row["event_type"],
        previous_lifecycle_status=row["previous_lifecycle_status"],
        next_lifecycle_status=row["next_lifecycle_status"],
        session_event_sequence=row["session_event_sequence"],
        occurred_at=row["occurred_at"],
    )


async def test_studio_create_classroom_route_returns_safe_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str]] = []

    async def fake_create_classroom(payload, *, teacher_id: str):  # noqa: ANN001
        calls.append((str(payload.course_group_id), teacher_id))
        return schemas.StudioClassroomCreateResponse(
            classroom=schemas.StudioClassroomResponse(
                classroom_id=CLASSROOM_ID,
                course_group_id=payload.course_group_id,
                course_id=None,
                lesson_id=None,
                classroom_status=payload.classroom_status,
            )
        )

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "create_classroom",
        fake_create_classroom,
    )

    response = await async_client.post(
        "/studio/classrooms",
        json={"course_group_id": COURSE_GROUP_ID, "classroom_status": "active"},
    )

    assert response.status_code == 201
    assert calls == [(COURSE_GROUP_ID, TEACHER_ID)]
    payload = response.json()
    assert payload == {
        "classroom": {
            "classroom_id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": None,
            "lesson_id": None,
            "classroom_status": "active",
        }
    }


async def test_studio_create_session_route_returns_two_lifecycle_events(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()

    async def fake_create_scheduled_session(
        classroom_id: str,
        payload: schemas.StudioClassroomSessionCreateRequest,
        *,
        teacher_id: str,
    ):
        assert classroom_id == CLASSROOM_ID
        assert teacher_id == TEACHER_ID
        return schemas.StudioClassroomSessionCreateResponse(
            classroom=schemas.StudioClassroomResponse(
                classroom_id=CLASSROOM_ID,
                course_group_id=COURSE_GROUP_ID,
                course_id=COURSE_ID,
                lesson_id=None,
                classroom_status="active",
            ),
            schedule=schemas.ClassroomScheduleSummary(
                schedule_id=SCHEDULE_ID,
                classroom_id=CLASSROOM_ID,
                scheduled_start_at=_start_at(),
                scheduled_end_at=_end_at(),
                schedule_status="scheduled",
            ),
            session=schemas.ClassroomSessionSummary(
                session_id=SESSION_ID,
                classroom_id=CLASSROOM_ID,
                schedule_id=SCHEDULE_ID,
                scheduled_start_at=payload.scheduled_start_at,
                scheduled_end_at=payload.scheduled_end_at,
                lifecycle_status="scheduled",
                latest_session_event_sequence=2,
            ),
            events=[
                _event_model(
                    event_type="created",
                    previous_lifecycle_status=None,
                    next_lifecycle_status="draft",
                    sequence=1,
                ),
                _event_model(
                    event_type="scheduled",
                    previous_lifecycle_status="draft",
                    next_lifecycle_status="scheduled",
                    sequence=2,
                ),
            ],
        )

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "create_scheduled_session",
        fake_create_scheduled_session,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/sessions",
        json={
            "scheduled_start_at": _start_at().isoformat(),
            "scheduled_end_at": _end_at().isoformat(),
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert [event["event_type"] for event in payload["events"]] == [
        "created",
        "scheduled",
    ]
    assert [event["session_event_sequence"] for event in payload["events"]] == [1, 2]
    payload_text = str(payload).lower()
    for forbidden in (
        "provider",
        "livekit",
        "token",
        "chat",
        "presence",
        "attendance",
        "recording",
        "media",
        "notification",
        "completion",
        "drip",
    ):
        assert forbidden not in payload_text


def _gathering_response(
    *,
    title: str = "Kvällens samling",
    description: str | None = "Vi samlas kring veckans tema.",
    status: str = "scheduled",
) -> schemas.StudioClassroomGatheringMutationResponse:
    return schemas.StudioClassroomGatheringMutationResponse(
        classroom=schemas.StudioClassroomResponse(
            classroom_id=CLASSROOM_ID,
            course_group_id=COURSE_GROUP_ID,
            course_id=COURSE_ID,
            lesson_id=None,
            classroom_status="active",
        ),
        gathering=schemas.ClassroomGatheringSummary(
            gathering_id=SCHEDULE_ID,
            classroom_id=CLASSROOM_ID,
            title=title,
            description=description,
            starts_at=_start_at(),
            ends_at=_end_at(),
            duration_minutes=60,
            gathering_status=status,
        ),
    )


def _live_lifecycle_response(
    *,
    state: schemas.ClassroomLiveState = "preparing",
    allowed_actions: list[schemas.StudioClassroomLiveAction] | None = None,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    return schemas.StudioClassroomLiveLifecycleActionResponse(
        live_state=schemas.ClassroomLiveProjection(
            state=state,
            reason_code={
                "scheduled": "live_scheduled",
                "preparing": "live_preparing",
                "opening": "live_opening",
                "live": "live_active",
                "ending": "live_ending",
                "ended": "live_ended",
                "cancelled": "live_cancelled",
                "unavailable": "live_unavailable",
            }[state],
            gathering_id=None if state == "unavailable" else SCHEDULE_ID,
            starts_at=None if state == "unavailable" else _start_at(),
            ends_at=None if state == "unavailable" else _end_at(),
            allowed_actions=allowed_actions or [],
        ),
        allowed_actions=allowed_actions or [],
    )


async def test_studio_create_gathering_route_uses_gathering_language(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str | None, int, str]] = []

    async def fake_create_gathering(
        classroom_id: str,
        payload: schemas.StudioClassroomGatheringRequest,
        *,
        teacher_id: str,
    ):
        calls.append(
            (
                classroom_id,
                payload.title,
                payload.description,
                payload.duration_minutes,
                teacher_id,
            )
        )
        return _gathering_response(
            title=payload.title,
            description=payload.description,
        )

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "create_gathering",
        fake_create_gathering,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings",
        json={
            "title": " Kvällens samling ",
            "description": " Vi samlas kring veckans tema. ",
            "starts_at": _start_at().isoformat(),
            "duration_minutes": 60,
        },
    )

    assert response.status_code == 201
    assert calls == [
        (
            CLASSROOM_ID,
            "Kvällens samling",
            "Vi samlas kring veckans tema.",
            60,
            TEACHER_ID,
        )
    ]
    payload = response.json()
    assert payload["gathering"]["gathering_id"] == SCHEDULE_ID
    assert payload["gathering"]["title"] == "Kvällens samling"
    assert "session" not in str(payload).lower()
    assert "provider" not in str(payload).lower()


async def test_studio_create_gathering_route_accepts_audience_intent(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    captured: list[schemas.StudioGatheringAudienceDefinitionRequest | None] = []

    async def fake_create_gathering(
        classroom_id: str,
        payload: schemas.StudioClassroomGatheringRequest,
        *,
        teacher_id: str,
    ):
        assert (classroom_id, teacher_id) == (CLASSROOM_ID, TEACHER_ID)
        captured.append(payload.audience)
        return _gathering_response(title=payload.title)

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "create_gathering",
        fake_create_gathering,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings",
        json={
            "title": "Gemensam samling",
            "description": None,
            "starts_at": _start_at().isoformat(),
            "duration_minutes": 60,
            "audience": {
                "audience_type": "progression_stage",
                "criteria": {"stage_code": "step_4", "group_position": 4},
            },
        },
    )

    assert response.status_code == 201
    assert captured[0] is not None
    assert captured[0].audience_type == "progression_stage"
    assert captured[0].criteria == {"stage_code": "step_4", "group_position": 4}
    assert "eligible_learners" not in str(captured[0].criteria)


async def test_studio_update_gathering_route_uses_gathering_identity(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str, int, str]] = []

    async def fake_update_gathering(
        classroom_id: str,
        gathering_id: str,
        payload: schemas.StudioClassroomGatheringRequest,
        *,
        teacher_id: str,
    ):
        calls.append(
            (
                classroom_id,
                gathering_id,
                payload.title,
                payload.duration_minutes,
                teacher_id,
            )
        )
        return _gathering_response(title=payload.title)

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "update_gathering",
        fake_update_gathering,
    )

    response = await async_client.patch(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings/{SCHEDULE_ID}",
        json={
            "title": "Uppdaterad samling",
            "description": None,
            "starts_at": _start_at().isoformat(),
            "duration_minutes": 75,
        },
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, SCHEDULE_ID, "Uppdaterad samling", 75, TEACHER_ID)]
    payload = response.json()
    assert payload["gathering"]["title"] == "Uppdaterad samling"
    assert "session" not in str(payload).lower()


async def test_studio_cancel_gathering_route_cancels_schedule_authority(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str | None, str]] = []

    async def fake_cancel_gathering(
        classroom_id: str,
        gathering_id: str,
        payload: schemas.StudioClassroomGatheringCancelRequest,
        *,
        teacher_id: str,
    ):
        calls.append((classroom_id, gathering_id, payload.reason_code, teacher_id))
        return _gathering_response(status="cancelled")

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "cancel_gathering",
        fake_cancel_gathering,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings/{SCHEDULE_ID}/cancel",
        json={"reason_code": "teacher_reschedule"},
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, SCHEDULE_ID, "teacher_reschedule", TEACHER_ID)]
    payload = response.json()
    assert payload["gathering"]["gathering_status"] == "cancelled"
    assert "session" not in str(payload).lower()


@pytest.mark.parametrize(
    ("route_action", "service_name", "state", "actions"),
    [
        ("prepare", "prepare_live", "preparing", ["start_live", "abort_live"]),
        ("start", "start_live", "live", ["end_live"]),
        ("end", "end_live", "ended", []),
        ("abort", "abort_live", "cancelled", []),
    ],
)
async def test_studio_live_routes_use_live_gathering_language(
    async_client,
    monkeypatch,
    route_action: str,
    service_name: str,
    state: schemas.ClassroomLiveState,
    actions: list[schemas.StudioClassroomLiveAction],
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str, str]] = []

    async def fake_live_action(
        classroom_id: str,
        gathering_id: str,
        payload: schemas.StudioClassroomLiveLifecycleActionRequest,
        *,
        teacher_id: str,
    ):
        calls.append((classroom_id, gathering_id, payload.request_id, teacher_id))
        return _live_lifecycle_response(state=state, allowed_actions=actions)

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        service_name,
        fake_live_action,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings/{SCHEDULE_ID}/live/{route_action}",
        json={"request_id": f"{route_action}-request"},
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, SCHEDULE_ID, f"{route_action}-request", TEACHER_ID)]
    payload = response.json()
    assert payload["live_state"]["state"] == state
    assert payload["allowed_actions"] == actions
    payload_text = str(payload).lower()
    for forbidden in ("session", "provider", "livekit", "token", "recording", "replay"):
        assert forbidden not in payload_text


def _audience_confirmation() -> schemas.StudioGatheringAudienceConfirmationRequest:
    """A confirmation of an audience that resolved to nobody, honestly hashed."""
    return schemas.StudioGatheringAudienceConfirmationRequest(
        audience_fingerprint=gathering_audience_preview.fingerprint_for_learner_ids([]),
    )


def _stub_audience_preview(monkeypatch) -> None:
    """Satisfy the audience confirmation without resolving a real audience.

    These tests are about schedule and canonical-gathering identity. The
    confirmation guard itself is held by
    `test_gathering_audience_confirmation_a2.py`; here it is stubbed to resolve
    to nobody, so the definition still reaches the canonical write untouched.
    """

    async def fake_preview(*, classroom_id, selection, audience, teacher_id, conn):
        definition = audience or schemas.StudioGatheringAudienceDefinitionRequest(
            audience_type="specific_classrooms",
            criteria={"classroom_ids": [classroom_id]},
        )
        return gathering_audience_preview.ResolvedAudience(
            audience_type=definition.audience_type,
            criteria=dict(definition.criteria),
            audience_source="explicit_definition",
            classrooms=(),
            learner_subject_ids=(),
            purchase_sourced_learner_ids=(),
            audience_fingerprint=(
                gathering_audience_preview.fingerprint_for_learner_ids([])
            ),
        )

    monkeypatch.setattr(
        studio_classroom_service.gathering_audience_preview,
        "preview",
        fake_preview,
    )


def _schedule_authority_row(status: str = "scheduled") -> dict[str, object]:
    return {
        "id": SCHEDULE_ID,
        "classroom_id": CLASSROOM_ID,
        "title": "Kvällens samling",
        "description": "Vi samlas kring veckans tema.",
        "scheduled_start_at": _start_at(),
        "scheduled_end_at": _end_at(),
        "schedule_status": status,
        "course_group_id": COURSE_GROUP_ID,
        "course_id": COURSE_ID,
        "lesson_id": None,
        "classroom_lifecycle_status": "active",
    }


async def test_create_gathering_uses_canonical_gathering_id_for_schedule(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    canonical_payloads: list[schemas.StudioGatheringIdentityRequest] = []
    schedule_ids: list[str | None] = []
    resolution_handoffs: list[tuple[str, str, str]] = []

    async def fake_get_classroom_by_id(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return _classroom_row()

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_classroom_by_id_for_update(classroom_id: str, **kwargs):
        assert classroom_id == CLASSROOM_ID
        assert kwargs["conn"] is fake_pool.conn
        return _classroom_row()

    async def fake_create_canonical_gathering(
        payload: schemas.StudioGatheringIdentityRequest,
        **kwargs,  # noqa: ANN003
    ):
        assert kwargs["conn"] is fake_pool.conn
        canonical_payloads.append(payload)
        return schemas.StudioGatheringIdentityMutationResponse(
            gathering=schemas.GatheringIdentitySummary(
                gathering_id=SCHEDULE_ID,
                teacher_subject_id=TEACHER_ID,
                title=payload.title,
                description=payload.description,
                starts_at=payload.starts_at,
                ends_at=_end_at(),
                duration_minutes=payload.duration_minutes,
                lifecycle_status="scheduled",
                audience=schemas.GatheringAudienceDefinitionSummary(
                    audience_definition_id=str(uuid4()),
                    gathering_id=SCHEDULE_ID,
                    audience_type=payload.audience.audience_type,
                    criteria=payload.audience.criteria,
                    criteria_fingerprint="a" * 64,
                    definition_status="active",
                ),
            )
        )

    async def fake_create_schedule(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        schedule_ids.append(kwargs["schedule_id"])
        row = _schedule_authority_row()
        row.update(
            {
                "id": kwargs["schedule_id"],
                "title": kwargs["title"],
                "description": kwargs["description"],
                "scheduled_start_at": kwargs["scheduled_start_at"],
                "scheduled_end_at": kwargs["scheduled_end_at"],
            }
        )
        return row

    async def fake_create_session(**kwargs):  # noqa: ANN003
        assert kwargs["schedule_id"] == SCHEDULE_ID
        return _session_row()

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        return _event_row(
            event_type=kwargs["event_type"],
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status=kwargs["next_lifecycle_status"],
            sequence=1,
        )

    async def fake_resolve_audience_in_transaction(
        gathering_id: str,
        payload: schemas.StudioAudienceResolutionRequest,
        **kwargs,  # noqa: ANN003
    ):
        assert kwargs["teacher_id"] == TEACHER_ID
        assert kwargs["conn"] is fake_pool.conn
        resolution_handoffs.append((gathering_id, payload.request_id, kwargs["teacher_id"]))
        return None

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id_for_update",
        fake_get_classroom_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_identity_service,
        "create_gathering_in_transaction",
        fake_create_canonical_gathering,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_schedule",
        fake_create_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_session",
        fake_create_session,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.audience_resolution_service,
        "resolve_audience_in_transaction",
        fake_resolve_audience_in_transaction,
    )

    _stub_audience_preview(monkeypatch)

    response = await studio_classroom_service.create_gathering(
        CLASSROOM_ID,
        schemas.StudioClassroomGatheringRequest(
            title="Gemensam samling",
            description="För flera kursfamiljer.",
            starts_at=_start_at(),
            duration_minutes=60,
            audience=schemas.StudioGatheringAudienceDefinitionRequest(
                audience_type="course_families",
                criteria={"course_family_ids": [COURSE_GROUP_ID]},
            ),
            audience_confirmation=_audience_confirmation(),
        ),
        teacher_id=TEACHER_ID,
    )

    assert schedule_ids == [SCHEDULE_ID]
    assert str(response.gathering.gathering_id) == SCHEDULE_ID
    assert canonical_payloads[0].audience.audience_type == "course_families"
    assert canonical_payloads[0].audience.criteria == {
        "course_family_ids": [COURSE_GROUP_ID]
    }
    assert "eligible_learner_ids" not in canonical_payloads[0].audience.criteria
    assert len(resolution_handoffs) == 1
    assert resolution_handoffs[0][0] == SCHEDULE_ID
    assert resolution_handoffs[0][1].startswith("tcg:create:audience_resolution:")
    assert resolution_handoffs[0][2] == TEACHER_ID
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_update_gathering_updates_schedule_authority(monkeypatch) -> None:
    fake_pool = _FakePool()
    calls: list[tuple[str, str | None, int]] = []
    canonical_updates: list[tuple[str, str, dict[str, object]]] = []
    resolution_handoffs: list[tuple[str, str, str]] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        assert (kwargs["classroom_id"], kwargs["schedule_id"]) == (
            CLASSROOM_ID,
            SCHEDULE_ID,
        )
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(lifecycle_status="scheduled")]

    async def fake_update_schedule(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        calls.append(
            (
                kwargs["title"],
                kwargs["description"],
                int(
                    (
                        kwargs["scheduled_end_at"] - kwargs["scheduled_start_at"]
                    ).total_seconds()
                    // 60
                ),
            )
        )
        row = _schedule_authority_row()
        row.update(
            {
                "title": kwargs["title"],
                "description": kwargs["description"],
                "scheduled_start_at": kwargs["scheduled_start_at"],
                "scheduled_end_at": kwargs["scheduled_end_at"],
            }
        )
        return row

    async def fake_update_canonical_gathering(
        gathering_id: str,
        payload: schemas.StudioGatheringIdentityRequest,
        **kwargs,  # noqa: ANN003
    ):
        assert kwargs["conn"] is fake_pool.conn
        canonical_updates.append(
            (gathering_id, payload.audience.audience_type, payload.audience.criteria)
        )
        return None

    async def fake_resolve_audience_in_transaction(
        gathering_id: str,
        payload: schemas.StudioAudienceResolutionRequest,
        **kwargs,  # noqa: ANN003
    ):
        assert kwargs["teacher_id"] == TEACHER_ID
        assert kwargs["conn"] is fake_pool.conn
        resolution_handoffs.append((gathering_id, payload.request_id, kwargs["teacher_id"]))
        return None

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule",
        fake_list_session_evidence_for_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_schedule",
        fake_update_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_identity_service,
        "update_gathering_in_transaction",
        fake_update_canonical_gathering,
    )
    monkeypatch.setattr(
        studio_classroom_service.audience_resolution_service,
        "resolve_audience_in_transaction",
        fake_resolve_audience_in_transaction,
    )

    _stub_audience_preview(monkeypatch)

    response = await studio_classroom_service.update_gathering(
        CLASSROOM_ID,
        SCHEDULE_ID,
        schemas.StudioClassroomGatheringRequest(
            title="Uppdaterad samling",
            description=None,
            starts_at=_start_at(),
            duration_minutes=90,
            audience_confirmation=_audience_confirmation(),
        ),
        teacher_id=TEACHER_ID,
    )

    assert calls == [("Uppdaterad samling", None, 90)]
    assert canonical_updates == [
        (SCHEDULE_ID, "specific_classrooms", {"classroom_ids": [CLASSROOM_ID]})
    ]
    assert len(resolution_handoffs) == 1
    assert resolution_handoffs[0][0] == SCHEDULE_ID
    assert resolution_handoffs[0][1].startswith("tcg:update:audience_resolution:")
    assert resolution_handoffs[0][2] == TEACHER_ID
    assert str(response.gathering.gathering_id) == SCHEDULE_ID
    assert response.gathering.title == "Uppdaterad samling"
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_cancel_gathering_cancels_schedule_and_subordinate_session_evidence(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    cancelled_sessions: list[str] = []
    event_previous_statuses: list[str | None] = []
    canonical_cancels: list[tuple[str, str | None]] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(lifecycle_status="scheduled")]

    async def fake_update_schedule_status(**kwargs):  # noqa: ANN003
        assert kwargs["schedule_status"] == "cancelled"
        row = _schedule_authority_row(status="cancelled")
        return row

    async def fake_cancel_scheduled_sessions_for_schedule(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        cancelled_sessions.append(kwargs["schedule_id"])
        return [_session_row(lifecycle_status="cancelled")]

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        event_previous_statuses.append(kwargs["previous_lifecycle_status"])
        return _event_row(
            event_type="cancelled",
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status="cancelled",
            sequence=3,
        )

    async def fake_cancel_canonical_gathering(
        gathering_id: str,
        payload: schemas.StudioGatheringCancelRequest,
        **kwargs,  # noqa: ANN003
    ):
        assert kwargs["conn"] is fake_pool.conn
        assert kwargs["missing_ok"] is True
        canonical_cancels.append((gathering_id, payload.reason_code))
        return None

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule",
        fake_list_session_evidence_for_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_schedule_status",
        fake_update_schedule_status,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "cancel_scheduled_sessions_for_schedule",
        fake_cancel_scheduled_sessions_for_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_identity_service,
        "cancel_gathering_in_transaction",
        fake_cancel_canonical_gathering,
    )

    response = await studio_classroom_service.cancel_gathering(
        CLASSROOM_ID,
        SCHEDULE_ID,
        schemas.StudioClassroomGatheringCancelRequest(reason_code="teacher_reschedule"),
        teacher_id=TEACHER_ID,
    )

    assert response.gathering.gathering_status == "cancelled"
    assert cancelled_sessions == [SCHEDULE_ID]
    assert event_previous_statuses == ["scheduled"]
    assert canonical_cancels == [(SCHEDULE_ID, "teacher_reschedule")]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


@pytest.mark.parametrize(
    (
        "action_name",
        "initial_status",
        "next_status",
        "event_type",
        "projection_state",
    ),
    [
        ("prepare_live", "scheduled", "draft", "correction_recorded", "preparing"),
        # These two rows are the removal's safety proof: a schedule already in
        # `draft` can still be started and aborted — removing the press must
        # never strand a `draft` row.
        ("start_live", "draft", "live", "correction_recorded", "live"),
        ("end_live", "live", "ended", "ended", "ended"),
        ("abort_live", "draft", "cancelled", "cancelled", "cancelled"),
    ],
)
async def test_live_lifecycle_controls_use_session_evidence_internally(
    monkeypatch,
    action_name: str,
    initial_status: str,
    next_status: str,
    event_type: str,
    projection_state: schemas.ClassroomLiveState,
) -> None:
    fake_pool = _FakePool()
    updated_statuses: list[str] = []
    appended_events: list[tuple[str, str | None, str, str | None]] = []
    provider_creations: list[tuple[str, str, str, str | None]] = []
    provider_shutdowns: list[tuple[str, str, str]] = []
    provider_cleanup_obligations: list[tuple[str, str, str]] = []
    operation_order: list[str] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(lifecycle_status=initial_status)]

    async def fake_get_session_lifecycle_event_by_request_id(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return None

    async def fake_update_session_lifecycle_state(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        operation_order.append("update_session")
        updated_statuses.append(kwargs["lifecycle_status"])
        return _session_row(lifecycle_status=kwargs["lifecycle_status"])

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        operation_order.append("append_event")
        appended_events.append(
            (
                kwargs["event_type"],
                kwargs["previous_lifecycle_status"],
                kwargs["next_lifecycle_status"],
                kwargs["reason_code"],
            )
        )
        return _event_row(
            event_type=kwargs["event_type"],
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status=kwargs["next_lifecycle_status"],
            sequence=4,
        )

    async def fake_read_live_projection(classroom_id: str):  # noqa: ANN001
        assert classroom_id == CLASSROOM_ID
        return _live_lifecycle_response(state=projection_state).live_state

    async def fake_ensure_end_live_obligation(**kwargs):  # noqa: ANN003
        assert kwargs == {
            "gathering_id": SCHEDULE_ID,
            "actor_subject_id": TEACHER_ID,
            "request_id": "end_live-request:recording_end_live",
            "conn": fake_pool.conn,
        }
        operation_order.append("recording_obligation")
        return SimpleNamespace(command_id=None, disposition="stop_requested")

    async def fake_shutdown_provider_room_for_live(**kwargs):  # noqa: ANN003
        assert fake_pool.conn.commits == 1
        operation_order.append("shutdown_provider_room")
        provider_shutdowns.append(
            (
                kwargs["classroom_id"],
                kwargs["gathering_id"],
                kwargs["reason_code"],
            )
        )
        return studio_classroom_service.classroom_provider_room_lifecycle_service.ProviderRoomLifecycleDecision(
            status="ended",
            reason_code="provider_room_mapping_closed",
            room_mapping_id="room-mapping-id",
            live_state="ended",
        )

    async def fake_prepare_provider_room_shutdown_for_live(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        assert kwargs["authorized_live_state"] == "live"
        operation_order.append("provider_cleanup_obligation")
        provider_cleanup_obligations.append(
            (
                kwargs["classroom_id"],
                kwargs["gathering_id"],
                kwargs["reason_code"],
            )
        )
        return studio_classroom_service.classroom_provider_room_lifecycle_service.ProviderRoomLifecycleDecision(
            status="ending",
            reason_code="provider_room_cleanup_obligation_durable",
            room_mapping_id="room-mapping-id",
            live_state="live",
        )

    async def fake_create_provider_room_for_live(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        operation_order.append("create_provider_room")
        provider_creations.append(
            (
                kwargs["classroom_id"],
                kwargs["gathering_id"],
                kwargs["reason_code"],
                kwargs.get("authorized_live_state"),
            )
        )
        return studio_classroom_service.classroom_provider_room_lifecycle_service.ProviderRoomLifecycleDecision(
            status="created",
            reason_code="provider_room_mapping_accepted",
            room_mapping_id="room-mapping-id",
            live_state="live",
        )

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_list_session_evidence_for_schedule_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_get_session_lifecycle_event_by_request_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session_lifecycle_state,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_recording_service,
        "ensure_end_live_obligation",
        fake_ensure_end_live_obligation,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "create_provider_room_for_live",
        fake_create_provider_room_for_live,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "prepare_provider_room_shutdown_for_live",
        fake_prepare_provider_room_shutdown_for_live,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "shutdown_provider_room_for_live",
        fake_shutdown_provider_room_for_live,
    )

    action = getattr(studio_classroom_service, action_name)
    response = await action(
        CLASSROOM_ID,
        SCHEDULE_ID,
        schemas.StudioClassroomLiveLifecycleActionRequest(
            request_id=f"{action_name}-request"
        ),
        teacher_id=TEACHER_ID,
    )

    assert updated_statuses == [next_status]
    assert appended_events == [
        (
            event_type,
            initial_status,
            next_status,
            f"teacher_live_{action_name.removesuffix('_live')}",
        )
    ]
    assert response.live_state.state == projection_state
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0
    if action_name == "start_live":
        assert provider_creations == [
            (CLASSROOM_ID, SCHEDULE_ID, "teacher_live_start", "opening")
        ]
        assert operation_order == [
            "create_provider_room",
            "update_session",
            "append_event",
        ]
    else:
        assert provider_creations == []
    if action_name == "end_live":
        assert provider_shutdowns == [(CLASSROOM_ID, SCHEDULE_ID, "teacher_live_end")]
        assert provider_cleanup_obligations == [
            (CLASSROOM_ID, SCHEDULE_ID, "teacher_live_end")
        ]
        assert operation_order == [
            "recording_obligation",
            "provider_cleanup_obligation",
            "update_session",
            "append_event",
            "shutdown_provider_room",
        ]
    else:
        assert provider_shutdowns == []
        assert provider_cleanup_obligations == []


async def test_start_live_fails_closed_when_provider_room_activation_fails_before_commit(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    updated_statuses: list[str] = []
    appended_events: list[str] = []
    provider_creations: list[tuple[str, str, str, str | None]] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(lifecycle_status="draft")]

    async def fake_get_session_lifecycle_event_by_request_id(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return None

    async def fake_update_session_lifecycle_state(**kwargs):  # noqa: ANN003
        updated_statuses.append(kwargs["lifecycle_status"])
        return _session_row(lifecycle_status=kwargs["lifecycle_status"])

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        appended_events.append(kwargs["event_type"])
        return _event_row(
            event_type=kwargs["event_type"],
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status=kwargs["next_lifecycle_status"],
            sequence=4,
        )

    async def fake_create_provider_room_for_live(**kwargs):  # noqa: ANN003
        provider_creations.append(
            (
                kwargs["classroom_id"],
                kwargs["gathering_id"],
                kwargs["reason_code"],
                kwargs.get("authorized_live_state"),
            )
        )
        raise RuntimeError("provider room unavailable")

    async def forbidden_read_live_projection(classroom_id: str):  # noqa: ANN001
        raise AssertionError("failed start_live must not publish active projection")

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_list_session_evidence_for_schedule_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_get_session_lifecycle_event_by_request_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session_lifecycle_state,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "create_provider_room_for_live",
        fake_create_provider_room_for_live,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_live_projection_service,
        "read_live_projection",
        forbidden_read_live_projection,
    )

    with pytest.raises(
        studio_classroom_service.ClassroomLiveTransitionError,
        match="provider_room_activation_failed",
    ):
        await studio_classroom_service.start_live(
            CLASSROOM_ID,
            SCHEDULE_ID,
            schemas.StudioClassroomLiveLifecycleActionRequest(
                request_id="start-provider-failure"
            ),
            teacher_id=TEACHER_ID,
        )

    assert provider_creations == [
        (CLASSROOM_ID, SCHEDULE_ID, "teacher_live_start", "opening")
    ]
    assert updated_statuses == []
    assert appended_events == []
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


@pytest.mark.parametrize("failure_stage", ["lifecycle_update", "lifecycle_event", "commit"])
async def test_start_live_rolls_back_then_runs_bounded_cleanup_after_provider_effect(
    monkeypatch,
    failure_stage: str,
) -> None:
    fake_pool = _FakePool()
    cleanup_calls: list[tuple[str, str, int]] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        return {"id": course_group_id, "teacher_id": teacher_id}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        return _schedule_authority_row()

    async def fake_sessions(**kwargs):  # noqa: ANN003
        return [_session_row(lifecycle_status="draft")]

    async def fake_existing_event(**kwargs):  # noqa: ANN003
        return None

    async def fake_create_provider_room_for_live(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return studio_classroom_service.classroom_provider_room_lifecycle_service.ProviderRoomLifecycleDecision(
            status="created",
            reason_code="provider_room_available",
            room_mapping_id="room-mapping-id",
            live_state="opening",
            provider_effect_observed=True,
        )

    async def fake_update_session(**kwargs):  # noqa: ANN003
        if failure_stage == "lifecycle_update":
            raise RuntimeError("forced lifecycle update failure")
        return _session_row(lifecycle_status="live")

    async def fake_append_event(**kwargs):  # noqa: ANN003
        if failure_stage == "lifecycle_event":
            raise RuntimeError("forced lifecycle event failure")
        return _event_row(
            event_type="correction_recorded",
            previous_lifecycle_status="draft",
            next_lifecycle_status="live",
            sequence=4,
        )

    async def fake_cleanup(**kwargs):  # noqa: ANN003
        cleanup_calls.append(
            (
                kwargs["classroom_id"],
                kwargs["gathering_id"],
                fake_pool.conn.rollbacks,
            )
        )

    if failure_stage == "commit":
        async def ambiguous_commit() -> None:
            fake_pool.conn.commits += 1
            raise RuntimeError("forced ambiguous commit result")

        fake_pool.conn.commit = ambiguous_commit  # type: ignore[method-assign]

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_sessions,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_existing_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "create_provider_room_for_live",
        fake_create_provider_room_for_live,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "cleanup_provider_room_after_failed_start",
        fake_cleanup,
    )

    with pytest.raises(RuntimeError, match="forced"):
        await studio_classroom_service.start_live(
            CLASSROOM_ID,
            SCHEDULE_ID,
            schemas.StudioClassroomLiveLifecycleActionRequest(
                request_id=f"start-failure-{failure_stage}"
            ),
            teacher_id=TEACHER_ID,
        )

    assert cleanup_calls == [(CLASSROOM_ID, SCHEDULE_ID, 1)]


async def test_end_live_keeps_classroom_ended_when_provider_shutdown_defers(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    updated_statuses: list[str] = []
    appended_events: list[str] = []
    projection_reads: list[str] = []
    recording_obligations: list[str] = []
    provider_cleanup_obligations: list[str] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(lifecycle_status="live")]

    async def fake_get_session_lifecycle_event_by_request_id(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return None

    async def fake_update_session_lifecycle_state(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        updated_statuses.append(kwargs["lifecycle_status"])
        return _session_row(lifecycle_status=kwargs["lifecycle_status"])

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        appended_events.append(kwargs["event_type"])
        return _event_row(
            event_type=kwargs["event_type"],
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status=kwargs["next_lifecycle_status"],
            sequence=4,
        )

    async def fake_ensure_end_live_obligation(**kwargs):  # noqa: ANN003
        assert kwargs["gathering_id"] == SCHEDULE_ID
        assert kwargs["actor_subject_id"] == TEACHER_ID
        assert kwargs["conn"] is fake_pool.conn
        recording_obligations.append(kwargs["request_id"])
        return SimpleNamespace(command_id=None, disposition="stop_requested")

    async def fake_shutdown_provider_room_for_live(**kwargs):  # noqa: ANN003
        assert kwargs["reason_code"] == "teacher_live_end"
        raise RuntimeError("provider cleanup unavailable")

    async def fake_prepare_provider_room_shutdown_for_live(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        assert kwargs["authorized_live_state"] == "live"
        provider_cleanup_obligations.append(kwargs["reason_code"])
        return studio_classroom_service.classroom_provider_room_lifecycle_service.ProviderRoomLifecycleDecision(
            status="ending",
            reason_code="provider_room_cleanup_obligation_durable",
            room_mapping_id="room-mapping-id",
            live_state="live",
        )

    async def fake_read_live_projection(classroom_id: str):  # noqa: ANN001
        projection_reads.append(classroom_id)
        return _live_lifecycle_response(state="ended").live_state

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_list_session_evidence_for_schedule_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_get_session_lifecycle_event_by_request_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session_lifecycle_state,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_recording_service,
        "ensure_end_live_obligation",
        fake_ensure_end_live_obligation,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "prepare_provider_room_shutdown_for_live",
        fake_prepare_provider_room_shutdown_for_live,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "shutdown_provider_room_for_live",
        fake_shutdown_provider_room_for_live,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )

    response = await studio_classroom_service.end_live(
        CLASSROOM_ID,
        SCHEDULE_ID,
        schemas.StudioClassroomLiveLifecycleActionRequest(
            request_id="end-live-provider-deferred"
        ),
        teacher_id=TEACHER_ID,
    )

    assert response.live_state.state == "ended"
    assert updated_statuses == ["ended"]
    assert appended_events == ["ended"]
    assert recording_obligations == [
        "end-live-provider-deferred:recording_end_live"
    ]
    assert provider_cleanup_obligations == ["teacher_live_end"]
    assert projection_reads == [CLASSROOM_ID]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_live_lifecycle_controls_fail_closed_for_invalid_transition(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    update_calls: list[str] = []
    event_calls: list[str] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, TEACHER_ID)
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(lifecycle_status="scheduled")]

    async def fake_get_session_lifecycle_event_by_request_id(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return None

    async def fake_update_session_lifecycle_state(**kwargs):  # noqa: ANN003
        update_calls.append(kwargs["lifecycle_status"])
        return _session_row(lifecycle_status=kwargs["lifecycle_status"])

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        event_calls.append(kwargs["event_type"])
        return _event_row(
            event_type=kwargs["event_type"],
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status=kwargs["next_lifecycle_status"],
            sequence=4,
        )

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_list_session_evidence_for_schedule_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_get_session_lifecycle_event_by_request_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session_lifecycle_state,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )

    with pytest.raises(studio_classroom_service.ClassroomLiveTransitionError):
        await studio_classroom_service.end_live(
            CLASSROOM_ID,
            SCHEDULE_ID,
            schemas.StudioClassroomLiveLifecycleActionRequest(
                request_id="end-before-live"
            ),
            teacher_id=TEACHER_ID,
        )

    assert update_calls == []
    assert event_calls == []
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


async def test_live_lifecycle_controls_fail_closed_for_non_owner_teacher(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    session_queries: list[str] = []

    async def fake_teacher_guard(course_group_id: str, teacher_id: str):
        assert (course_group_id, teacher_id) == (COURSE_GROUP_ID, "not-owner")
        raise studio_classroom_service.ClassroomCourseFamilyMismatchError(
            "teacher_course_family_mismatch"
        )

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_authority_row()

    async def fake_list_session_evidence_for_schedule_for_update(**kwargs):  # noqa: ANN003
        session_queries.append(kwargs["schedule_id"])
        return [_session_row(lifecycle_status="scheduled")]

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_list_session_evidence_for_schedule_for_update,
    )

    with pytest.raises(studio_classroom_service.ClassroomCourseFamilyMismatchError):
        await studio_classroom_service.prepare_live(
            CLASSROOM_ID,
            SCHEDULE_ID,
            schemas.StudioClassroomLiveLifecycleActionRequest(
                request_id="non-owner-prepare"
            ),
            teacher_id="not-owner",
        )

    assert session_queries == []
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


async def test_create_classroom_validates_teacher_course_and_lesson(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    calls: list[tuple[str, str]] = []
    seeded: list[dict[str, object]] = []

    async def fake_get_course_for_teacher_or_404(course_id: str, teacher_id: str):
        calls.append((course_id, teacher_id))
        return {"id": course_id, "course_group_id": COURSE_GROUP_ID}

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return None

    async def fake_get_lesson_for_teacher_or_404(lesson_id: str, teacher_id: str):
        return {"id": lesson_id, "course_id": COURSE_ID}

    async def fake_create_classroom(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return {
            "id": CLASSROOM_ID,
            "course_group_id": kwargs["course_group_id"],
            "course_id": kwargs["course_id"],
            "lesson_id": kwargs["lesson_id"],
            "lifecycle_status": kwargs["lifecycle_status"],
        }

    async def fake_create_active_teacher_participant(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        seeded.append(kwargs)
        return {
            "id": str(uuid4()),
            "classroom_id": kwargs["classroom_id"],
            "subject_id": kwargs["subject_id"],
            "participant_role": "teacher",
            "participant_status": "active",
        }

    async def fake_ensure_classroom_conversation_identity(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return {
            "conversation_id": str(uuid4()),
            "classroom_id": kwargs["classroom_id"],
            "lifecycle_status": "active",
            "root_thread_id": str(uuid4()),
        }

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        fake_get_course_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_lesson_for_teacher_or_404",
        fake_get_lesson_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_current_classroom_by_course_group_id",
        fake_get_current_classroom_by_course_group_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_classroom",
        fake_create_classroom,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_active_teacher_participant",
        fake_create_active_teacher_participant,
    )
    monkeypatch.setattr(
        studio_classroom_service.conversation_repo,
        "ensure_classroom_conversation_identity",
        fake_ensure_classroom_conversation_identity,
    )

    response = await studio_classroom_service.create_classroom(
        schemas.StudioClassroomCreateRequest(
            course_group_id=COURSE_GROUP_ID,
            course_id=COURSE_ID,
            lesson_id=LESSON_ID,
            classroom_status="active",
        ),
        teacher_id=TEACHER_ID,
    )

    assert calls == [(COURSE_ID, TEACHER_ID)]
    assert seeded == [
        {
            "classroom_id": CLASSROOM_ID,
            "subject_id": TEACHER_ID,
            "created_by_subject_id": TEACHER_ID,
            "updated_by_subject_id": TEACHER_ID,
            "conn": fake_pool.conn,
        }
    ]
    assert response.classroom.classroom_status == "active"
    assert response.classroom.lesson_id is not None
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_create_classroom_can_use_course_family_identity_without_course(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return None

    async def forbidden_course_lookup(course_id: str, teacher_id: str):
        raise AssertionError("course lookup must not define Classroom identity")

    async def fake_create_classroom(**kwargs):  # noqa: ANN003
        assert kwargs["course_group_id"] == COURSE_GROUP_ID
        assert kwargs["course_id"] is None
        assert kwargs["lesson_id"] is None
        return {
            "id": CLASSROOM_ID,
            "course_group_id": kwargs["course_group_id"],
            "course_id": kwargs["course_id"],
            "lesson_id": kwargs["lesson_id"],
            "lifecycle_status": kwargs["lifecycle_status"],
        }

    async def fake_create_active_teacher_participant(**kwargs):  # noqa: ANN003
        return {
            "id": str(uuid4()),
            "classroom_id": kwargs["classroom_id"],
            "subject_id": kwargs["subject_id"],
            "participant_role": "teacher",
            "participant_status": "active",
        }

    async def fake_ensure_classroom_conversation_identity(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return {
            "conversation_id": str(uuid4()),
            "classroom_id": kwargs["classroom_id"],
            "lifecycle_status": "active",
            "root_thread_id": str(uuid4()),
        }

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_current_classroom_by_course_group_id",
        fake_get_current_classroom_by_course_group_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        forbidden_course_lookup,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_classroom",
        fake_create_classroom,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_active_teacher_participant",
        fake_create_active_teacher_participant,
    )
    monkeypatch.setattr(
        studio_classroom_service.conversation_repo,
        "ensure_classroom_conversation_identity",
        fake_ensure_classroom_conversation_identity,
    )

    response = await studio_classroom_service.create_classroom(
        schemas.StudioClassroomCreateRequest(course_group_id=COURSE_GROUP_ID),
        teacher_id=TEACHER_ID,
    )

    assert str(response.classroom.course_group_id) == COURSE_GROUP_ID
    assert response.classroom.course_id is None
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_create_classroom_rolls_back_when_teacher_seed_fails(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()

    async def fake_get_course_for_teacher_or_404(course_id: str, teacher_id: str):
        return {"id": course_id, "course_group_id": COURSE_GROUP_ID}

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return None

    async def fake_create_classroom(**kwargs):  # noqa: ANN003
        return {
            "id": CLASSROOM_ID,
            "course_group_id": kwargs["course_group_id"],
            "course_id": kwargs["course_id"],
            "lesson_id": kwargs["lesson_id"],
            "lifecycle_status": kwargs["lifecycle_status"],
        }

    async def fake_create_active_teacher_participant(**kwargs):  # noqa: ANN003
        raise RuntimeError("forced participant seed failure")

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        fake_get_course_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_current_classroom_by_course_group_id",
        fake_get_current_classroom_by_course_group_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_classroom",
        fake_create_classroom,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_active_teacher_participant",
        fake_create_active_teacher_participant,
    )

    with pytest.raises(RuntimeError, match="forced participant seed failure"):
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(course_id=COURSE_ID),
            teacher_id=TEACHER_ID,
        )

    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


async def test_non_owner_fails_closed_before_create(monkeypatch) -> None:
    async def fake_get_course_for_teacher_or_404(course_id: str, teacher_id: str):
        raise HTTPException(status_code=403, detail="Not course owner")

    async def forbidden_create_classroom(**kwargs):  # noqa: ANN003
        raise AssertionError("classroom row must not be created")

    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        fake_get_course_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_classroom",
        forbidden_create_classroom,
    )

    with pytest.raises(HTTPException) as exc_info:
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(course_id=COURSE_ID),
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.status_code == 403


async def test_invalid_lesson_course_mismatch_fails(monkeypatch) -> None:
    async def fake_get_course_for_teacher_or_404(course_id: str, teacher_id: str):
        return {"id": course_id, "course_group_id": COURSE_GROUP_ID}

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_lesson_for_teacher_or_404(lesson_id: str, teacher_id: str):
        return {"id": lesson_id, "course_id": str(uuid4())}

    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        fake_get_course_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_lesson_for_teacher_or_404",
        fake_get_lesson_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )

    with pytest.raises(studio_classroom_service.ClassroomLessonCourseMismatchError):
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(
                course_group_id=COURSE_GROUP_ID,
                course_id=COURSE_ID,
                lesson_id=LESSON_ID,
            ),
            teacher_id=TEACHER_ID,
        )


async def test_create_scheduled_session_appends_created_and_scheduled_events(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    appended: list[dict[str, object]] = []

    async def fake_get_classroom_by_id(classroom_id: str):
        return _classroom_row()

    async def fake_get_classroom_by_id_for_update(classroom_id: str, *, conn):
        assert conn is fake_pool.conn
        return _classroom_row()

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_create_schedule(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _schedule_row()

    async def fake_create_session(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _session_row()

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        sequence = len(appended) + 1
        appended.append(kwargs)
        return _event_row(
            event_type=kwargs["event_type"],
            previous_lifecycle_status=kwargs["previous_lifecycle_status"],
            next_lifecycle_status=kwargs["next_lifecycle_status"],
            sequence=sequence,
        )

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id_for_update",
        fake_get_classroom_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_schedule",
        fake_create_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_session",
        fake_create_session,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )

    response = await studio_classroom_service.create_scheduled_session(
        CLASSROOM_ID,
        _session_request(),
        teacher_id=TEACHER_ID,
    )

    assert [event["event_type"] for event in appended] == ["created", "scheduled"]
    assert appended[0]["previous_lifecycle_status"] is None
    assert appended[0]["next_lifecycle_status"] == "draft"
    assert appended[1]["previous_lifecycle_status"] == "draft"
    assert appended[1]["next_lifecycle_status"] == "scheduled"
    assert [event.event_type for event in response.events] == ["created", "scheduled"]
    assert [event.session_event_sequence for event in response.events] == [1, 2]
    assert response.session.latest_session_event_sequence == 2
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_session_create_rolls_back_when_event_flow_fails(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()

    async def fake_get_classroom_by_id(classroom_id: str):
        return _classroom_row()

    async def fake_get_classroom_by_id_for_update(classroom_id: str, *, conn):
        return _classroom_row()

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_create_schedule(**kwargs):  # noqa: ANN003
        return _schedule_row()

    async def fake_create_session(**kwargs):  # noqa: ANN003
        raise RuntimeError("forced session create failure")

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id_for_update",
        fake_get_classroom_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_schedule",
        fake_create_schedule,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_session",
        fake_create_session,
    )

    with pytest.raises(RuntimeError, match="forced session create failure"):
        await studio_classroom_service.create_scheduled_session(
            CLASSROOM_ID,
            _session_request(),
            teacher_id=TEACHER_ID,
        )

    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


async def test_archived_classroom_fails_closed_before_writes(monkeypatch) -> None:
    async def fake_get_classroom_by_id(classroom_id: str):
        return _classroom_row(status="archived")

    async def forbidden_get_course_for_teacher_or_404(
        course_id: str,
        teacher_id: str,
    ):  # pragma: no cover
        raise AssertionError("course ownership should not be checked")

    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        forbidden_get_course_for_teacher_or_404,
    )

    with pytest.raises(studio_classroom_service.ClassroomArchivedError):
        await studio_classroom_service.create_scheduled_session(
            CLASSROOM_ID,
            _session_request(),
            teacher_id=TEACHER_ID,
        )


def test_invalid_session_timestamps_are_rejected_by_schema() -> None:
    scheduled_at = _start_at()

    with pytest.raises(ValueError, match="scheduled_start_at"):
        schemas.StudioClassroomSessionCreateRequest(
            scheduled_start_at=scheduled_at,
            scheduled_end_at=scheduled_at,
        )


def test_repository_event_append_uses_existing_append_only_table() -> None:
    import inspect

    source = inspect.getsource(
        studio_classroom_service.classrooms_repo.append_session_lifecycle_event
    ).lower()

    assert "insert into app.classroom_session_events" in source
    assert "coalesce(max(existing.session_event_sequence), 0) + 1" in source
    assert "update app.classroom_session_events" not in source
    assert "delete from app.classroom_session_events" not in source


def test_no_legacy_classroom_authority_routes_are_registered() -> None:
    route_paths = [getattr(route, "path", "") for route in app.routes]

    assert "/studio/classrooms" in route_paths
    assert "/studio/classrooms/{classroom_id}/sessions" in route_paths
    assert "/sfu/classrooms" not in route_paths
    assert "/sessions/classrooms" not in route_paths
    assert "/seminars/classrooms" not in route_paths
