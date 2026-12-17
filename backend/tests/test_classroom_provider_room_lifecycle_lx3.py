from __future__ import annotations

from datetime import datetime, timezone
import inspect
from pathlib import Path
from typing import Any

import pytest

from app import schemas
from app.services import classroom_provider_room_lifecycle_service as service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
GATHERING_ID = "44444444-4444-4444-4444-444444444444"
ROOM_MAPPING_ID = "55555555-5555-5555-5555-555555555555"
BACKEND_LIVE_ACTIVITY_KEY = f"classroom:{CLASSROOM_ID}:gathering:{GATHERING_ID}"
ROOM_NAME = service._provider_room_name(
    classroom_id=CLASSROOM_ID,
    gathering_id=GATHERING_ID,
)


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


def _live_projection(state: str = "live") -> schemas.ClassroomLiveProjection:
    return schemas.ClassroomLiveProjection(
        state=state,
        visibility="visible",
        reason_code={
            "opening": "live_opening",
            "live": "live_active",
            "ended": "live_ended",
            "scheduled": "live_scheduled",
        }[state],
        gathering_id=GATHERING_ID,
        starts_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
    )


def _mapping(
    *,
    provider_room_id: str = "provider-room-id",
    provider_room_name: str | None = ROOM_NAME,
    mapping_status: str = "active",
) -> service.mapping_service.ProviderRoomMapping:
    return service.mapping_service.ProviderRoomMapping(
        id=ROOM_MAPPING_ID,
        provider_name="livekit",
        classroom_id=CLASSROOM_ID,
        backend_live_activity_key=BACKEND_LIVE_ACTIVITY_KEY,
        provider_room_id=provider_room_id,
        provider_room_name=provider_room_name,
        mapping_status=mapping_status,
        idempotency_key="mapping-idempotency-key",
    )


def _mapping_row(mapping_status: str = "ended") -> dict[str, Any]:
    return {
        "id": ROOM_MAPPING_ID,
        "provider_name": "livekit",
        "classroom_id": CLASSROOM_ID,
        "backend_live_activity_key": BACKEND_LIVE_ACTIVITY_KEY,
        "provider_room_id": "provider-room-id",
        "provider_room_name": ROOM_NAME,
        "mapping_status": mapping_status,
        "idempotency_key": "mapping-idempotency-key",
    }


async def _missing_mapping(**kwargs):  # noqa: ANN003
    del kwargs
    raise service.mapping_service.ProviderRoomMappingMissingError(
        "provider_room_mapping_missing"
    )


async def test_lx3_create_room_accepts_mapping_and_records_transport_evidence(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "create_calls": [],
        "accept_calls": [],
        "runtime_calls": [],
        "audit_calls": [],
    }
    fake_pool = _FakePool()
    monkeypatch.setattr(service, "pool", fake_pool)

    async def fake_read_live_projection(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return _live_projection("opening")

    async def fake_create_room(name: str, **kwargs):
        captured["create_calls"].append({"name": name, **kwargs})
        return service.livekit.LiveKitRoomTransportResult(
            provider_room_id="provider-room-id",
            provider_room_name=name,
            provider_status="created",
        )

    async def fake_accept_provider_room_mapping(**kwargs):
        captured["accept_calls"].append(kwargs)
        assert kwargs["room_creation"] is True
        assert kwargs["authorized_live_state"] == "opening"
        assert kwargs["conn"] is fake_pool.conn
        return _mapping(
            provider_room_id=kwargs["provider_room_id"],
            provider_room_name=kwargs["provider_room_name"],
        )

    async def fake_append_runtime(**kwargs):
        assert kwargs.pop("conn") is fake_pool.conn
        captured["runtime_calls"].append(kwargs)
        return {"id": "runtime-evidence-id", **kwargs}

    async def fake_append_audit(**kwargs):
        assert kwargs.pop("conn") is fake_pool.conn
        captured["audit_calls"].append(kwargs)
        return {"id": "audit-id", **kwargs}

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        _missing_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", fake_create_room)
    monkeypatch.setattr(
        service.mapping_service,
        "accept_provider_room_mapping",
        fake_accept_provider_room_mapping,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "append_room_lifecycle_runtime_evidence",
        fake_append_runtime,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "append_mapping_audit_event",
        fake_append_audit,
    )

    decision = await service.create_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        conn=fake_pool.conn,
    )

    assert decision.status == "created"
    assert decision.room_mapping_id == ROOM_MAPPING_ID
    assert decision.live_state == "opening"
    assert "provider-room-id" not in repr(decision)
    assert captured["create_calls"][0]["name"].startswith("aveli-live-")
    accept = captured["accept_calls"][0]
    assert accept["provider_name"] == "livekit"
    assert accept["classroom_id"] == CLASSROOM_ID
    assert accept["gathering_id"] == GATHERING_ID
    assert accept["authorized_live_state"] == "opening"
    metadata = accept["evidence_metadata"]
    assert metadata["provider_authority"] is False
    assert metadata["product_truth_mutation"] is False
    assert metadata["provider_room_id_hash"] != "provider-room-id"
    assert "provider-room-id" not in str(metadata)
    assert captured["runtime_calls"][0]["room_mapping_id"] == ROOM_MAPPING_ID
    assert captured["runtime_calls"][0]["evidence_status"] == "accepted"
    assert captured["audit_calls"][0]["audit_event_type"] == "provider_evidence_persisted"
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 0


async def test_lx3_duplicate_create_reuses_existing_mapping_without_provider_call(
    monkeypatch,
) -> None:
    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("live")

    async def fake_resolve_provider_room_mapping(**kwargs):
        return _mapping()

    async def forbidden_create_room(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("provider create should not run for duplicate mapping")

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        fake_resolve_provider_room_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", forbidden_create_room)

    decision = await service.create_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
    )

    assert decision.status == "reused"
    assert decision.room_mapping_id == ROOM_MAPPING_ID


async def test_lx3_exact_provider_already_exists_response_is_reused_safely(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()

    async def fake_create_room(name: str, **kwargs):
        del kwargs
        return service.livekit.LiveKitRoomTransportResult(
            provider_room_id=name,
            provider_room_name=name,
            provider_status="already_exists",
            reused=True,
        )

    async def fake_accept_mapping(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return _mapping(
            provider_room_id=kwargs["provider_room_id"],
            provider_room_name=kwargs["provider_room_name"],
        )

    async def fake_append_runtime(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return "runtime-evidence-id"

    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        _missing_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", fake_create_room)
    monkeypatch.setattr(
        service.mapping_service,
        "accept_provider_room_mapping",
        fake_accept_mapping,
    )
    monkeypatch.setattr(service, "_append_runtime_evidence", fake_append_runtime)

    decision = await service.create_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        authorized_live_state="opening",
        conn=fake_pool.conn,
    )

    assert decision.status == "reused"
    assert decision.provider_effect_observed is True
    assert fake_pool.conn.commits == 0


async def test_lx3_create_uses_authorized_precommit_live_state_without_projection(
    monkeypatch,
) -> None:
    async def forbidden_read_live_projection(classroom_id: str):  # noqa: ANN001
        raise AssertionError("precommit live-start authority must not require projection")

    async def fake_resolve_provider_room_mapping(**kwargs):
        return _mapping()

    async def forbidden_create_room(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("existing mapping should be reused")

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        forbidden_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        fake_resolve_provider_room_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", forbidden_create_room)

    decision = await service.create_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        authorized_live_state="opening",
    )

    assert decision.status == "reused"
    assert decision.room_mapping_id == ROOM_MAPPING_ID
    assert decision.live_state == "opening"


async def test_lx3_create_fails_closed_when_live_state_is_not_eligible(
    monkeypatch,
) -> None:
    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("scheduled")

    async def forbidden_create_room(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("provider create must not run for scheduled state")

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(service.livekit, "create_room", forbidden_create_room)

    with pytest.raises(
        service.ProviderRoomLifecycleNotAllowedError,
        match="live_lifecycle_not_room_creation_eligible",
    ):
        await service.create_provider_room_for_live(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
        )


async def test_lx3_create_records_failure_evidence_when_provider_unavailable(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "failure_calls": [],
        "audit_calls": [],
    }
    fake_pool = _FakePool()
    monkeypatch.setattr(service, "pool", fake_pool)

    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("live")

    async def fake_create_room(name: str, **kwargs):
        del name, kwargs
        raise service.livekit.LiveKitRESTError("livekit_provider_unavailable")

    async def fake_append_failure(**kwargs):
        kwargs.pop("conn")
        captured["failure_calls"].append(kwargs)
        return {"id": "failure-evidence-id", **kwargs}

    async def fake_append_audit(**kwargs):
        kwargs.pop("conn")
        captured["audit_calls"].append(kwargs)
        return {"id": "audit-id", **kwargs}

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        _missing_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", fake_create_room)
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "append_room_lifecycle_failure_evidence",
        fake_append_failure,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "append_mapping_audit_event",
        fake_append_audit,
    )

    with pytest.raises(
        service.ProviderRoomLifecycleProviderError,
        match="livekit_provider_unavailable",
    ):
        await service.create_provider_room_for_live(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
        )

    failure = captured["failure_calls"][0]
    assert failure["failure_scope"] == "transport"
    assert failure["failure_code"] == "livekit_provider_unavailable"
    assert failure["room_mapping_id"] is None
    assert captured["audit_calls"][0]["audit_event_type"] == "failure_state_changed"
    assert fake_pool.conn.commits == 1


async def test_lx3_create_fails_closed_on_returned_room_name_mismatch(
    monkeypatch,
) -> None:
    cleanup_candidate_observed = False

    async def fake_create_room(name: str, **kwargs):
        del kwargs
        return service.livekit.LiveKitRoomTransportResult(
            provider_room_id="provider-room-id",
            provider_room_name=f"{name}-mismatch",
            provider_status="created",
        )

    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        _missing_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", fake_create_room)

    try:
        await service.create_provider_room_for_live(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            authorized_live_state="opening",
        )
    except service.ProviderRoomLifecycleStartError as exc:
        cleanup_candidate_observed = exc.provider_effect_observed
        assert exc.reason_code == "provider_room_returned_name_mismatch"
    else:  # pragma: no cover - assertion branch
        raise AssertionError("returned room-name mismatch must fail closed")

    assert cleanup_candidate_observed is True


async def test_lx3_mapping_failure_after_provider_create_marks_cleanup_required(
    monkeypatch,
) -> None:
    async def fake_create_room(name: str, **kwargs):
        del kwargs
        return service.livekit.LiveKitRoomTransportResult(
            provider_room_id="provider-room-id",
            provider_room_name=name,
            provider_status="created",
        )

    async def fake_accept_provider_room_mapping(**kwargs):
        raise service.mapping_service.ProviderRoomMappingAmbiguousError(
            "provider_room_mapping_conflict"
        )

    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        _missing_mapping,
    )
    monkeypatch.setattr(service.livekit, "create_room", fake_create_room)
    monkeypatch.setattr(
        service.mapping_service,
        "accept_provider_room_mapping",
        fake_accept_provider_room_mapping,
    )

    with pytest.raises(
        service.ProviderRoomLifecycleStartError,
        match="provider_room_mapping_conflict",
    ) as caught:
        await service.create_provider_room_for_live(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            authorized_live_state="opening",
        )

    assert caught.value.provider_effect_observed is True


async def test_lx3_ambiguous_commit_reread_preserves_exact_live_mapping(
    monkeypatch,
) -> None:
    evidence: list[dict[str, Any]] = []

    async def fake_live_state(**kwargs):  # noqa: ANN003
        return "live"

    async def fake_resolve_mapping(**kwargs):  # noqa: ANN003
        return _mapping()

    async def forbidden_end_room(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("confirmed canonical live mapping must not be deleted")

    async def fake_evidence(**kwargs):
        evidence.append(kwargs)

    monkeypatch.setattr(service, "_live_state_for_classroom_gathering", fake_live_state)
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        fake_resolve_mapping,
    )
    monkeypatch.setattr(service.livekit, "end_room", forbidden_end_room)
    monkeypatch.setattr(service, "_append_cleanup_outcome_evidence_safely", fake_evidence)

    decision = await service.cleanup_provider_room_after_failed_start(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
    )

    assert decision.status == "preserved"
    assert decision.room_mapping_id == ROOM_MAPPING_ID
    assert evidence[0]["cleanup_status"] == "skipped"
    assert evidence[0]["reason_code"] == "provider_room_start_commit_confirmed"


@pytest.mark.parametrize(
    ("already_closed", "expected_status", "expected_reason"),
    [
        (False, "cleaned_up", "provider_room_start_cleanup_completed"),
        (True, "already_absent", "provider_room_start_cleanup_not_found"),
    ],
)
async def test_lx3_failed_start_cleanup_records_success_and_not_found(
    monkeypatch,
    already_closed: bool,
    expected_status: str,
    expected_reason: str,
) -> None:
    evidence: list[dict[str, Any]] = []

    async def fake_live_state(**kwargs):  # noqa: ANN003
        return "preparing"

    async def fake_end_room(name: str, **kwargs):
        assert name == ROOM_NAME
        return service.livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="not_found" if already_closed else "ended",
            already_closed=already_closed,
        )

    async def fake_evidence(**kwargs):
        evidence.append(kwargs)

    monkeypatch.setattr(service, "_live_state_for_classroom_gathering", fake_live_state)
    monkeypatch.setattr(service.mapping_service, "resolve_provider_room_mapping", _missing_mapping)
    monkeypatch.setattr(service.livekit, "end_room", fake_end_room)
    monkeypatch.setattr(service, "_append_cleanup_outcome_evidence_safely", fake_evidence)

    decision = await service.cleanup_provider_room_after_failed_start(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
    )

    assert decision.status == expected_status
    assert evidence[0]["cleanup_status"] == "cleaned_up"
    assert evidence[0]["reason_code"] == expected_reason


@pytest.mark.parametrize(
    "provider_reason",
    ["livekit_provider_timeout", "livekit_provider_room_shutdown_failed"],
)
async def test_lx3_failed_start_cleanup_records_timeout_and_failure(
    monkeypatch,
    provider_reason: str,
) -> None:
    evidence: list[dict[str, Any]] = []

    async def fake_live_state(**kwargs):  # noqa: ANN003
        return "preparing"

    async def fake_end_room(name: str, **kwargs):
        del name, kwargs
        raise service.livekit.LiveKitRESTError(provider_reason)

    async def fake_evidence(**kwargs):
        evidence.append(kwargs)

    monkeypatch.setattr(service, "_live_state_for_classroom_gathering", fake_live_state)
    monkeypatch.setattr(service.mapping_service, "resolve_provider_room_mapping", _missing_mapping)
    monkeypatch.setattr(service.livekit, "end_room", fake_end_room)
    monkeypatch.setattr(service, "_append_cleanup_outcome_evidence_safely", fake_evidence)

    decision = await service.cleanup_provider_room_after_failed_start(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
    )

    assert decision.status == "cleanup_deferred"
    assert evidence[0]["cleanup_status"] == "failed_closed"
    assert evidence[0]["failure_code"] == provider_reason


async def test_lx3_end_preparation_makes_cleanup_obligation_durable_in_caller_transaction(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "mark_ending_calls": [],
        "cleanup_calls": [],
        "audit_calls": [],
    }
    fake_pool = _FakePool()

    async def fake_resolve_provider_room_mapping(**kwargs):
        assert kwargs["conn"] is fake_pool.conn
        return _mapping()

    async def fake_mark_room_mapping_ending(**kwargs):
        assert kwargs.pop("conn") is fake_pool.conn
        captured["mark_ending_calls"].append(kwargs)
        return _mapping_row("ending")

    async def fake_append_cleanup(**kwargs):
        assert kwargs.pop("conn") is fake_pool.conn
        captured["cleanup_calls"].append(kwargs)
        return {"id": "cleanup-evidence-id", **kwargs}

    async def fake_append_audit(**kwargs):
        assert kwargs.pop("conn") is fake_pool.conn
        captured["audit_calls"].append(kwargs)
        return {"id": "audit-id", **kwargs}

    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_mapping",
        fake_resolve_provider_room_mapping,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "mark_room_mapping_ending",
        fake_mark_room_mapping_ending,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "append_room_cleanup_evidence",
        fake_append_cleanup,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "append_mapping_audit_event",
        fake_append_audit,
    )

    decision = await service.prepare_provider_room_shutdown_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        reason_code="teacher_live_end",
        authorized_live_state="live",
        conn=fake_pool.conn,
    )

    assert decision.status == "ending"
    assert decision.room_mapping_id == ROOM_MAPPING_ID
    assert captured["mark_ending_calls"][0]["room_mapping_id"] == ROOM_MAPPING_ID
    assert captured["cleanup_calls"][0]["cleanup_status"] == "eligible"
    assert [call["audit_event_type"] for call in captured["audit_calls"]] == [
        "room_mapping_state_changed",
        "cleanup_state_changed",
    ]
    assert fake_pool.conn.commits == 0


async def test_lx3_shutdown_attempt_keeps_mapping_ending_for_token_horizon(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "end_calls": [],
        "cleanup_evidence": [],
    }

    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("ended")

    async def fake_resolve_cleanup_obligation(**kwargs):
        return _mapping(mapping_status="ending")

    async def fake_end_room(name: str, **kwargs):
        captured["end_calls"].append({"name": name, **kwargs})
        return service.livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="ended",
        )

    async def fake_cleanup_evidence(**kwargs):
        captured["cleanup_evidence"].append(kwargs)

    async def forbidden_mark_ended(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("LC-02A must not finalize an ending mapping")

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_cleanup_obligation",
        fake_resolve_cleanup_obligation,
    )
    monkeypatch.setattr(service.livekit, "end_room", fake_end_room)
    monkeypatch.setattr(
        service,
        "_append_cleanup_outcome_evidence_safely",
        fake_cleanup_evidence,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "mark_room_mapping_ended",
        forbidden_mark_ended,
    )

    decision = await service.shutdown_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        reason_code="teacher_live_end",
    )

    assert decision.status == "delete_accepted"
    assert decision.room_mapping_id == ROOM_MAPPING_ID
    assert captured["end_calls"] == [
        {"name": ROOM_NAME, "reason": "teacher_live_end"}
    ]
    assert captured["cleanup_evidence"][0]["cleanup_status"] == "cleaned_up"


async def test_lx3_duplicate_shutdown_reuses_closed_mapping_without_provider_call(
    monkeypatch,
) -> None:
    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("ended")

    async def fake_list_room_mappings_for_live_activity(**kwargs):
        return [_mapping_row("ended")]

    async def fake_missing_cleanup_obligation(**kwargs):
        raise service.mapping_service.ProviderRoomMappingMissingError(
            "provider_room_cleanup_obligation_missing"
        )

    async def forbidden_end_room(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("provider shutdown should not run for closed mapping")

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_cleanup_obligation",
        fake_missing_cleanup_obligation,
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "list_room_mappings_for_live_activity",
        fake_list_room_mappings_for_live_activity,
    )
    monkeypatch.setattr(service.livekit, "end_room", forbidden_end_room)

    decision = await service.shutdown_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
    )

    assert decision.status == "already_closed"
    assert decision.room_mapping_id == ROOM_MAPPING_ID


async def test_lx3_shutdown_provider_failure_records_evidence_without_closing_mapping(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {"cleanup_evidence": []}

    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("live")

    async def fake_resolve_cleanup_obligation(**kwargs):
        return _mapping(mapping_status="ending")

    async def fake_end_room(name: str, **kwargs):
        del name, kwargs
        raise service.livekit.LiveKitRESTError("livekit_provider_unavailable")

    async def fake_cleanup_evidence(**kwargs):
        captured["cleanup_evidence"].append(kwargs)

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_cleanup_obligation",
        fake_resolve_cleanup_obligation,
    )
    monkeypatch.setattr(service.livekit, "end_room", fake_end_room)
    monkeypatch.setattr(
        service,
        "_append_cleanup_outcome_evidence_safely",
        fake_cleanup_evidence,
    )

    with pytest.raises(
        service.ProviderRoomLifecycleProviderError,
        match="livekit_provider_unavailable",
    ):
        await service.shutdown_provider_room_for_live(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
        )

    failure = captured["cleanup_evidence"][0]
    assert failure["cleanup_status"] == "failed_closed"
    assert failure["failure_code"] == "livekit_provider_unavailable"
    assert failure["room_mapping_id"] == ROOM_MAPPING_ID


def test_lx3_adapter_is_backend_only_and_does_not_change_routes_or_product_domains() -> None:
    source = inspect.getsource(service).lower()
    routes_source = (
        Path(__file__).resolve().parents[1] / "app" / "routes" / "classrooms.py"
    ).read_text(encoding="utf-8").lower()

    assert "classroom_provider_room_lifecycle_service" not in routes_source
    forbidden_product_services = (
        "classroom_conversation_service",
        "classroom_course_material_service",
        "classroom_teacher_board_service",
        "classroom_replay_service",
        "classroom_notification",
        "recording_control_service",
        "provider_token_service",
    )
    assert [token for token in forbidden_product_services if token in source] == []
    decision_fields = set(service.ProviderRoomLifecycleDecision.__dataclass_fields__)
    assert "provider_room_id" not in decision_fields
    assert "provider_room_name" not in decision_fields




async def test_a_successful_live_end_stamps_cleaned_up_at_with_its_evidence(
    monkeypatch,
) -> None:
    calls: dict[str, list[dict[str, Any]]] = {"evidence": [], "transition": []}

    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("ended")

    async def fake_resolve_cleanup_obligation(**kwargs):
        return _mapping(mapping_status="ending")

    async def fake_end_room(name: str, **kwargs):
        return service.livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="ended",
        )

    fake_pool = _FakePool()
    monkeypatch.setattr(service, "pool", fake_pool)

    async def fake_append_cleanup_evidence(**kwargs):
        calls["evidence"].append(kwargs)
        return {"id": "evidence-1"}

    async def fake_compare_and_set(**kwargs):
        calls["transition"].append(kwargs)
        return {"id": kwargs["room_mapping_id"], "mapping_status": kwargs["target_status"]}

    monkeypatch.setattr(
        service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        service.mapping_service,
        "resolve_provider_room_cleanup_obligation",
        fake_resolve_cleanup_obligation,
    )
    monkeypatch.setattr(service.livekit, "end_room", fake_end_room)
    monkeypatch.setattr(
        service, "_append_cleanup_evidence", fake_append_cleanup_evidence
    )
    monkeypatch.setattr(
        service.provider_room_mapping_repo,
        "compare_and_set_room_mapping_status",
        fake_compare_and_set,
    )

    decision = await service.shutdown_provider_room_for_live(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        reason_code="teacher_live_end",
    )

    assert decision.status == "delete_accepted"

    # The evidence, as before.
    cleaned_up = [
        call for call in calls["evidence"] if call["cleanup_status"] == "cleaned_up"
    ]
    assert len(cleaned_up) == 1
    assert cleaned_up[0]["reason_code"] == "provider_room_cleanup_attempt_succeeded"

    # And the stamp, which is what was missing.
    assert len(calls["transition"]) == 1
    transition = calls["transition"][0]
    assert transition["room_mapping_id"] == ROOM_MAPPING_ID
    assert transition["expected_status"] == "ending"
    assert transition["target_status"] == "cleaned_up"

    # Same connection, one commit: the pair is one fact.
    assert transition["conn"] is cleaned_up[0]["conn"]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0
