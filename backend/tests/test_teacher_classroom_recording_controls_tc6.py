from __future__ import annotations

import inspect
import logging
from typing import Any

import pytest
from pydantic import ValidationError

from app import schemas
from app.services import classroom_recording_control_service as service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
OTHER_TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
GATHERING_ID = "44444444-4444-4444-4444-444444444444"
RECORDING_ID = "66666666-6666-6666-6666-666666666666"
ATTEMPT_ID = "77777777-7777-7777-7777-777777777777"
COMMAND_ID = "88888888-8888-8888-8888-888888888888"
ROOM_MAPPING_ID = "99999999-9999-9999-9999-999999999999"


class _FakePool:
    def __init__(self, order: list[str]) -> None:
        self.conn = _FakeConn(order)

    def connection(self) -> _FakeConnectionContext:
        return _FakeConnectionContext(self.conn)


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConn:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakeConn:
    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1
        self.order.append("commit")

    async def rollback(self) -> None:
        self.rollbacks += 1
        self.order.append("rollback")


def _request(
    request_id: str = "recording-request-1",
) -> schemas.StudioClassroomRecordingControlRequest:
    return schemas.StudioClassroomRecordingControlRequest(
        request_id=request_id,
        reason_code="teacher_recording",
    )


def _snapshot(
    state: service.recording_authority.RecordingState = "start_requested",
    *,
    attempt_state: str | None = "dispatching",
    provider_reference_present: bool = False,
) -> service.recording_authority.RecordingSnapshot:
    return service.recording_authority.RecordingSnapshot(
        recording_id=RECORDING_ID,
        gathering_id=GATHERING_ID,
        state=state,
        authority_version=1,
        current_attempt_id=ATTEMPT_ID,
        current_attempt_state=attempt_state,
        current_command_id=COMMAND_ID,
        provider_reference_present=provider_reference_present,
    )


def _mapping() -> service.room_mapping_service.ProviderRoomMapping:
    return service.room_mapping_service.ProviderRoomMapping(
        id=ROOM_MAPPING_ID,
        provider_name="livekit",
        classroom_id=CLASSROOM_ID,
        backend_live_activity_key=(
            f"classroom:{CLASSROOM_ID}:gathering:{GATHERING_ID}"
        ),
        provider_room_id="provider-room-id",
        provider_room_name="provider-room-name",
        mapping_status="active",
        idempotency_key="mapping-key",
    )


def _install_surface_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    initial_snapshot: service.recording_authority.RecordingSnapshot | None,
    live_running: bool = True,
    owner_allowed: bool = True,
) -> tuple[_FakePool, dict[str, Any], list[str]]:
    order: list[str] = []
    fake_pool = _FakePool(order)
    state: dict[str, Any] = {
        "snapshot": initial_snapshot,
        "dispatches": [],
        "availability": [],
        "stop_sources": [],
    }

    async def fake_validate_context(**kwargs: Any) -> bool:
        assert kwargs["classroom_id"] == CLASSROOM_ID
        assert kwargs["gathering_id"] == GATHERING_ID
        assert kwargs["teacher_id"] == TEACHER_ID
        assert kwargs["conn"] is fake_pool.conn
        if not owner_allowed:
            raise service.RecordingControlForbiddenError("teacher_classroom_forbidden")
        return live_running

    async def fake_snapshot_for_gathering(**kwargs: Any):
        assert kwargs["gathering_id"] == GATHERING_ID
        assert kwargs["conn"] is fake_pool.conn
        return state["snapshot"]

    async def fake_current_mapping(**kwargs: Any):
        assert kwargs == {
            "classroom_id": CLASSROOM_ID,
            "gathering_id": GATHERING_ID,
        }
        return _mapping()

    async def fake_request_start(**kwargs: Any):
        order.append("request_start")
        availability = kwargs["availability"]
        state["availability"].append(availability)
        if kwargs["retry"]:
            availability.require_retry()
        else:
            availability.require_first_start()
        next_snapshot = _snapshot(
            "start_requested",
            attempt_state=(
                "failed_non_execution" if kwargs["retry"] else "dispatching"
            ),
        )
        state["snapshot"] = next_snapshot
        return service.recording_authority.RecordingOperationResult(
            disposition=(
                "retry_start_requested" if kwargs["retry"] else "start_requested"
            ),
            recording=next_snapshot,
            command_id=COMMAND_ID,
        )

    async def fake_request_stop(**kwargs: Any):
        order.append("request_stop")
        state["stop_sources"].append(kwargs["source"])
        current = state["snapshot"]
        assert current is not None
        if current.state == "start_requested" and current.attempt_not_dispatched:
            next_snapshot = _snapshot(
                "cancelled", attempt_state="cancelled_before_dispatch"
            )
            command_id = None
            disposition = "pending_start_cancelled"
        else:
            next_snapshot = _snapshot(
                "stop_requested",
                attempt_state="acknowledged",
                provider_reference_present=True,
            )
            command_id = COMMAND_ID
            disposition = "stop_requested"
        state["snapshot"] = next_snapshot
        return service.recording_authority.RecordingOperationResult(
            disposition=disposition,
            recording=next_snapshot,
            command_id=command_id,
        )

    async def fake_dispatch(command_id: str):
        assert command_id == COMMAND_ID
        assert fake_pool.conn.commits == 1
        order.append("provider_ack")
        state["dispatches"].append(command_id)
        return service.provider_service.ProviderCommandDispatchDecision(
            status="acknowledged",
            reason_code="recording_provider_command_acknowledged",
            command_id=command_id,
        )

    monkeypatch.setattr(service, "pool", fake_pool)
    monkeypatch.setattr(service, "_validate_context", fake_validate_context)
    monkeypatch.setattr(
        service,
        "_snapshot_for_gathering",
        fake_snapshot_for_gathering,
    )
    monkeypatch.setattr(service, "_current_mapping", fake_current_mapping)
    monkeypatch.setattr(service, "_provider_configuration_valid", lambda: True)
    monkeypatch.setattr(
        service.settings,
        "recording_provider_runtime_enabled",
        True,
    )
    monkeypatch.setattr(
        service.recording_authority,
        "request_start",
        fake_request_start,
    )
    monkeypatch.setattr(
        service.recording_authority,
        "request_stop",
        fake_request_stop,
    )
    monkeypatch.setattr(
        service.provider_service,
        "dispatch_semantic_command",
        fake_dispatch,
    )
    return fake_pool, state, order


async def test_start_is_durable_before_dispatch_and_ack_remains_starting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool, state, order = _install_surface_fakes(
        monkeypatch,
        initial_snapshot=None,
    )

    response = await service.start_recording(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        payload=_request(),
        teacher_id=TEACHER_ID,
    )

    assert order == ["request_start", "commit", "provider_ack"]
    assert response.recording.recording_status == "starting"
    assert response.allowed_actions == []
    assert state["dispatches"] == [COMMAND_ID]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_provider_dispatch_failure_does_not_erase_durable_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool, state, order = _install_surface_fakes(
        monkeypatch,
        initial_snapshot=None,
    )

    async def unavailable_dispatch(command_id: str) -> None:
        assert command_id == COMMAND_ID
        assert fake_pool.conn.commits == 1
        order.append("provider_dispatch_failed")
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(
        service.provider_service,
        "dispatch_semantic_command",
        unavailable_dispatch,
    )

    response = await service.start_recording(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        payload=_request(),
        teacher_id=TEACHER_ID,
    )

    assert order == ["request_start", "commit", "provider_dispatch_failed"]
    assert response.recording.recording_status == "starting"
    assert state["snapshot"].state == "start_requested"
    assert fake_pool.conn.rollbacks == 0


async def test_start_requires_live_and_rolls_back_before_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool, state, order = _install_surface_fakes(
        monkeypatch,
        initial_snapshot=None,
        live_running=False,
    )

    with pytest.raises(
        service.RecordingControlUnavailableError,
        match="recording_unavailable",
    ):
        await service.start_recording(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            payload=_request(),
            teacher_id=TEACHER_ID,
        )

    availability = state["availability"][0]
    assert availability.failed_gates(require_recording_absent=True) == ("live_running",)
    assert state["dispatches"] == []
    assert order == ["request_start", "rollback"]
    assert fake_pool.conn.commits == 0


async def test_unavailable_projection_logs_failed_gate_names_without_identifiers(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install_surface_fakes(monkeypatch, initial_snapshot=None)
    monkeypatch.setattr(service, "_provider_configuration_valid", lambda: False)
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.read_recording_control(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        teacher_id=TEACHER_ID,
    )

    assert response.recording.recording_status == "unavailable"
    record = caplog.records[-1]
    assert record.getMessage().endswith("failed_gates=provider_config")
    surface: dict[str, Any] = record.gathering_recording_surface
    assert surface["failed_gates"] == ["provider_config"]
    for forbidden_field in (
        "classroom_id",
        "classroom_id_hash",
        "gathering_id",
        "gathering_id_hash",
        "teacher_id",
        "provider_name",
        "room_mapping_id",
        "output_descriptor",
    ):
        if forbidden_field in surface:
            pytest.fail("operator recording log retained an identifier field")
    for forbidden_value in (
        CLASSROOM_ID,
        GATHERING_ID,
        TEACHER_ID,
        ROOM_MAPPING_ID,
    ):
        if forbidden_value in caplog.text:
            pytest.fail("operator recording log emitted an identifier value")


async def test_non_owner_fails_before_recording_or_provider_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool, state, order = _install_surface_fakes(
        monkeypatch,
        initial_snapshot=None,
        owner_allowed=False,
    )

    with pytest.raises(service.RecordingControlForbiddenError):
        await service.start_recording(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            payload=_request(),
            teacher_id=TEACHER_ID,
        )

    assert state["availability"] == []
    assert state["dispatches"] == []
    assert order == ["rollback"]
    assert fake_pool.conn.commits == 0


async def test_stop_ack_remains_stopping_until_terminal_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool, state, order = _install_surface_fakes(
        monkeypatch,
        initial_snapshot=_snapshot(
            "active",
            attempt_state="acknowledged",
            provider_reference_present=True,
        ),
    )

    response = await service.stop_recording(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        payload=_request("recording-stop-1"),
        teacher_id=TEACHER_ID,
    )

    assert order == ["request_stop", "commit", "provider_ack"]
    assert response.recording.recording_status == "stopping"
    assert response.allowed_actions == []
    assert state["snapshot"].state == "stop_requested"
    assert state["stop_sources"] == ["teacher_stop"]
    assert fake_pool.conn.rollbacks == 0


async def test_withdraw_cancels_only_not_dispatched_pending_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_pool, state, order = _install_surface_fakes(
        monkeypatch,
        initial_snapshot=_snapshot(
            "start_requested",
            attempt_state="created",
        ),
    )

    response = await service.withdraw_recording(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        payload=_request("recording-withdraw-1"),
        teacher_id=TEACHER_ID,
    )

    assert order == ["request_stop", "commit"]
    assert response.recording.recording_status == "cancelled"
    assert response.allowed_actions == []
    assert state["dispatches"] == []


def test_pending_start_actions_are_attempt_aware() -> None:
    assert service._allowed_actions(
        _snapshot("start_requested", attempt_state="failed_non_execution"),
        first_start_available=False,
    ) == ["retry_recording"]
    assert service._allowed_actions(
        _snapshot("start_requested", attempt_state="created"),
        first_start_available=False,
    ) == ["withdraw_recording"]
    assert service._allowed_actions(
        _snapshot(
            "start_requested",
            attempt_state="acknowledged",
            provider_reference_present=True,
        ),
        first_start_available=False,
    ) == ["stop_recording"]


def test_recording_request_schema_forbids_provider_and_artifact_fields() -> None:
    with pytest.raises(ValidationError):
        schemas.StudioClassroomRecordingControlRequest.model_validate(
            {
                "request_id": "recording-request-1",
                "reason_code": "teacher_recording_start",
                "provider_room_id": "room-1",
                "recording_artifact_id": "artifact-1",
            }
        )


def test_tc6_surface_has_no_enable_disable_or_downstream_authority() -> None:
    source = inspect.getsource(service)
    assert "enable_recording" not in source
    assert "disable_recording" not in source
    for forbidden in (
        "classroom_replay_service",
        "classroom_replays",
        "classroom_recording_artifacts",
        "media_asset_id",
        "publish_replay",
        "authorize_replay",
        "promote",
        "signed_url",
        "storage_path",
    ):
        assert forbidden not in source
