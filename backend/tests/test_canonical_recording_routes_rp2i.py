from __future__ import annotations

from collections.abc import Iterator

import pytest

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
GATHERING_ID = "44444444-4444-4444-4444-444444444444"


@pytest.fixture(autouse=True)
def _teacher_entry_override() -> Iterator[None]:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": TEACHER_ID,
            "email": "teacher@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher
    yield
    app.dependency_overrides.clear()


def _response(
    status: schemas.StudioClassroomRecordingStatus,
    actions: list[schemas.StudioClassroomRecordingAction],
) -> schemas.StudioClassroomRecordingControlResponse:
    reason_by_status = {
        "available": "recording_available",
        "unavailable": "recording_unavailable",
        "starting": "recording_starting",
        "recording": "recording_active",
        "stopping": "recording_stopping",
        "finalizing": "recording_finalizing",
        "completed": "recording_completed",
        "failed": "recording_failed",
        "cancelled": "recording_cancelled",
        "support_required": "recording_support_required",
    }
    return schemas.StudioClassroomRecordingControlResponse(
        recording=schemas.StudioClassroomRecordingControlProjection(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            recording_status=status,
            allowed_actions=actions,
            reason_code=reason_by_status[status],
        ),
        allowed_actions=actions,
    )


def test_route_inventory_exposes_only_canonical_recording_actions() -> None:
    route_keys = {
        (method, getattr(route, "path", ""))
        for route in app.routes
        for method in (getattr(route, "methods", None) or set())
    }
    base = "/studio/classrooms/{classroom_id}/gatherings/" "{gathering_id}/recording"

    assert ("GET", base) in route_keys
    for action in ("start", "stop", "retry", "withdraw"):
        assert ("POST", f"{base}/{action}") in route_keys
    assert ("POST", f"{base}/enable") not in route_keys
    assert ("POST", f"{base}/disable") not in route_keys


async def test_get_route_returns_safe_canonical_projection(
    async_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, str]] = []

    async def fake_read_recording_control(**kwargs):  # noqa: ANN003
        calls.append(kwargs)
        return _response("recording", ["stop_recording"])

    monkeypatch.setattr(
        classroom_routes.classroom_recording_control_service,
        "read_recording_control",
        fake_read_recording_control,
    )

    response = await async_client.get(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings/" f"{GATHERING_ID}/recording"
    )

    assert response.status_code == 200
    assert calls == [
        {
            "classroom_id": CLASSROOM_ID,
            "gathering_id": GATHERING_ID,
            "teacher_id": TEACHER_ID,
        }
    ]
    assert response.json()["recording"]["recording_status"] == "recording"
    _assert_safe_surface(response.json())


@pytest.mark.parametrize(
    ("route_action", "service_method", "status", "allowed_actions"),
    [
        ("start", "start_recording", "starting", []),
        ("stop", "stop_recording", "stopping", []),
        ("retry", "retry_recording", "starting", []),
        ("withdraw", "withdraw_recording", "cancelled", []),
    ],
)
async def test_mutation_routes_delegate_teacher_intent_and_return_safe_state(
    async_client,
    monkeypatch: pytest.MonkeyPatch,
    route_action: str,
    service_method: str,
    status: schemas.StudioClassroomRecordingStatus,
    allowed_actions: list[schemas.StudioClassroomRecordingAction],
) -> None:
    calls: list[dict[str, object]] = []

    async def fake_mutation(**kwargs):  # noqa: ANN003
        calls.append(kwargs)
        return _response(status, allowed_actions)

    monkeypatch.setattr(
        classroom_routes.classroom_recording_control_service,
        service_method,
        fake_mutation,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings/"
        f"{GATHERING_ID}/recording/{route_action}",
        json={
            "request_id": f"recording-{route_action}-1",
            "reason_code": f"teacher_recording_{route_action}",
        },
    )

    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0]["classroom_id"] == CLASSROOM_ID
    assert calls[0]["gathering_id"] == GATHERING_ID
    assert calls[0]["teacher_id"] == TEACHER_ID
    assert calls[0]["payload"].request_id == f"recording-{route_action}-1"
    payload = response.json()
    assert payload["recording"]["recording_status"] == status
    assert payload["allowed_actions"] == allowed_actions
    _assert_safe_surface(payload)


async def test_route_rejects_provider_storage_and_artifact_input(
    async_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden_start(**kwargs):  # noqa: ANN003
        raise AssertionError("invalid request must not reach Recording Authority")

    monkeypatch.setattr(
        classroom_routes.classroom_recording_control_service,
        "start_recording",
        forbidden_start,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/gatherings/"
        f"{GATHERING_ID}/recording/start",
        json={
            "request_id": "recording-start-unsafe",
            "provider_room_id": "provider-room",
            "signed_url": "https://storage.example/signed",
            "recording_artifact_id": "55555555-5555-5555-5555-555555555555",
        },
    )

    assert response.status_code == 422


def _assert_safe_surface(payload: dict[str, object]) -> None:
    rendered = str(payload).lower()
    for forbidden in (
        "provider_room",
        "provider_egress",
        "livekit",
        "signed_url",
        "storage_path",
        "output_descriptor",
        "recording_artifact",
        "media_id",
        "replay_id",
        "token",
    ):
        assert forbidden not in rendered
