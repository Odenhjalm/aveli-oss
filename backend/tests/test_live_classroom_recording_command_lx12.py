from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import classroom_recording_control_service
from app.services import gathering_recording_provider_service as service


pytestmark = pytest.mark.anyio("asyncio")

COMMAND_ID = "11111111-1111-1111-1111-111111111111"
DISPATCH_ATTEMPT_ID = "22222222-2222-2222-2222-222222222222"
PROVIDER_EGRESS_REFERENCE = "egress-reference"


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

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
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class _FakeRepository:
    def __init__(self, command: dict[str, Any] | None) -> None:
        self.command = command
        self.events: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []

    async def claim_provider_command(self, **kwargs: Any):
        assert kwargs["command_id"] == COMMAND_ID
        return self.command

    async def append_provider_command_dispatch_event(self, **kwargs: Any) -> None:
        self.events.append(kwargs)

    async def update_provider_command_state(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)


class _FakeAuthority:
    def __init__(self) -> None:
        self.reconciliations: list[dict[str, Any]] = []

    async def require_reconciliation_for_command(self, **kwargs: Any) -> None:
        self.reconciliations.append(kwargs)


class _FakeTransport:
    def __init__(
        self,
        *,
        provider_reference_id: str = PROVIDER_EGRESS_REFERENCE,
        failure: Exception | None = None,
    ) -> None:
        self.provider_reference_id = provider_reference_id
        self.failure = failure
        self.start_calls: list[tuple[str, str]] = []
        self.stop_calls: list[tuple[str, str]] = []

    async def start_recording(self, room_name: str, *, filepath: str):
        self.start_calls.append((room_name, filepath))
        if self.failure is not None:
            raise self.failure
        return SimpleNamespace(
            provider_reference_id=self.provider_reference_id,
            provider_status="EGRESS_STARTING",
        )

    async def stop_recording(
        self,
        room_name: str,
        *,
        provider_reference_id: str,
    ):
        self.stop_calls.append((room_name, provider_reference_id))
        if self.failure is not None:
            raise self.failure
        return SimpleNamespace(
            provider_reference_id=self.provider_reference_id,
            provider_status="EGRESS_ENDING",
        )


def _command(command_type: str) -> dict[str, Any]:
    command: dict[str, Any] = {
        "command_id": COMMAND_ID,
        "command_type": command_type,
        "dispatch_attempt_id": DISPATCH_ATTEMPT_ID,
        "provider_room_name": "provider-room-name",
    }
    if command_type == "start":
        command["declared_output_locator"] = "recordings/opaque-slot.mp4"
    else:
        command["provider_egress_reference"] = PROVIDER_EGRESS_REFERENCE
    return command


async def test_provider_ack_records_command_evidence_without_recording_transition() -> (
    None
):
    repository = _FakeRepository(_command("start"))
    authority = _FakeAuthority()
    transport = _FakeTransport()
    connection_pool = _FakePool()

    decision = await service.dispatch_semantic_command(
        COMMAND_ID,
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=connection_pool,
    )

    assert decision.status == "acknowledged"
    assert transport.start_calls == [
        ("provider-room-name", "recordings/opaque-slot.mp4")
    ]
    assert [event["event_type"] for event in repository.events] == [
        "dispatch_started",
        "dispatch_acknowledged",
    ]
    assert repository.updates[0]["command_status"] == "acknowledged"
    assert authority.reconciliations == []
    assert connection_pool.conn.commits == 2


async def test_stop_ack_does_not_create_artifact_handoff_or_completion() -> None:
    repository = _FakeRepository(_command("stop"))
    authority = _FakeAuthority()
    transport = _FakeTransport()

    decision = await service.dispatch_semantic_command(
        COMMAND_ID,
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=_FakePool(),
    )

    assert decision.status == "acknowledged"
    assert transport.stop_calls == [("provider-room-name", PROVIDER_EGRESS_REFERENCE)]
    assert repository.updates[0]["command_status"] == "acknowledged"
    assert set(repository.updates[0]) == {
        "command_id",
        "command_status",
        "provider_egress_reference",
        "provider_egress_reference_hash",
        "last_error_code",
        "conn",
    }
    assert authority.reconciliations == []


async def test_unknown_provider_outcome_requires_reconciliation() -> None:
    repository = _FakeRepository(_command("start"))
    authority = _FakeAuthority()
    transport = _FakeTransport(failure=RuntimeError("transport timed out"))
    connection_pool = _FakePool()

    decision = await service.dispatch_semantic_command(
        COMMAND_ID,
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=connection_pool,
    )

    assert decision.status == "reconciliation_required"
    assert repository.updates[0]["command_status"] == "outcome_unknown"
    assert repository.events[-1]["event_type"] == "dispatch_outcome_unknown"
    assert len(authority.reconciliations) == 1
    assert authority.reconciliations[0]["command_id"] == COMMAND_ID
    assert connection_pool.conn.commits == 3


async def test_missing_ack_reference_requires_reconciliation() -> None:
    repository = _FakeRepository(_command("start"))
    authority = _FakeAuthority()

    decision = await service.dispatch_semantic_command(
        COMMAND_ID,
        repository=repository,
        authority=authority,
        transport=_FakeTransport(provider_reference_id=""),
        connection_pool=_FakePool(),
    )

    assert decision.status == "reconciliation_required"
    assert decision.reason_code == "recording_provider_command_ack_reference_missing"
    assert repository.updates[0]["command_status"] == "outcome_unknown"
    assert len(authority.reconciliations) == 1


async def test_stale_command_is_idempotently_not_dispatched() -> None:
    repository = _FakeRepository(None)
    authority = _FakeAuthority()
    transport = _FakeTransport()

    decision = await service.dispatch_semantic_command(
        COMMAND_ID,
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=_FakePool(),
    )

    assert decision.status == "stale"
    assert transport.start_calls == []
    assert transport.stop_calls == []
    assert repository.events == []
    assert repository.updates == []
    assert authority.reconciliations == []


def test_recording_surface_uses_canonical_provider_adapter_only() -> None:
    source = inspect.getsource(classroom_recording_control_service)
    assert "gathering_recording_provider_service" in source
    assert "classroom_provider_recording_command_service" not in source
    assert "dispatch_semantic_command" in source
    assert "execute_provider_recording_command" not in source


def test_lx12_adapter_does_not_own_recording_or_downstream_truth() -> None:
    source = inspect.getsource(service).lower()
    assert '"canonical_recording_transition": false' in source
    source_without_safe_observability = source.replace(
        '"signed_url_logged": false',
        "",
    )
    for forbidden in (
        "classroom_replays",
        "publish_replay",
        "authorize_replay",
        "promote_media",
        "create_artifact",
        "complete_recording",
        "raw_storage_url",
        "signed_url",
        "provider_recording_url",
        "create table",
    ):
        assert forbidden not in source_without_safe_observability
