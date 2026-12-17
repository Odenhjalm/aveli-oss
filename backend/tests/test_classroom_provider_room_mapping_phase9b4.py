from __future__ import annotations

from datetime import datetime, timezone
import inspect
from pathlib import Path
from typing import Any

import pytest

from app import schemas
from app.services import classroom_provider_room_mapping_service as mapping_service
from app.services import classroom_provider_token_service


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "supabase" / "baseline_v2_slots.lock.json"

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
GATHERING_ID = "44444444-4444-4444-4444-444444444444"
ROOM_MAPPING_ID = "55555555-5555-5555-5555-555555555555"
BACKEND_LIVE_ACTIVITY_KEY = f"classroom:{CLASSROOM_ID}:gathering:{GATHERING_ID}"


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


def _mapping_row(
    *,
    provider_name: str = "livekit",
    classroom_id: str = CLASSROOM_ID,
    backend_live_activity_key: str = BACKEND_LIVE_ACTIVITY_KEY,
    provider_room_id: str = "provider-room-id",
    provider_room_name: str | None = "provider-room-name",
    mapping_status: str = "active",
    idempotency_key: str = "mapping-idempotency-key",
) -> dict[str, Any]:
    return {
        "id": ROOM_MAPPING_ID,
        "provider_name": provider_name,
        "classroom_id": classroom_id,
        "backend_live_activity_key": backend_live_activity_key,
        "provider_room_id": provider_room_id,
        "provider_room_name": provider_room_name,
        "mapping_status": mapping_status,
        "idempotency_key": idempotency_key,
    }


def _live_projection(state: str = "live") -> schemas.ClassroomLiveProjection:
    return schemas.ClassroomLiveProjection(
        state=state,
        visibility="visible",
        reason_code={
            "opening": "live_opening",
            "live": "live_active",
            "scheduled": "live_scheduled",
            "unavailable": "live_unavailable",
        }[state],
        gathering_id=GATHERING_ID if state != "unavailable" else None,
        starts_at=(
            datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)
            if state != "unavailable"
            else None
        ),
        ends_at=(
            datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc)
            if state != "unavailable"
            else None
        ),
    )


async def test_resolve_mapping_is_deterministic_and_one_way(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    async def fake_list_active_room_mappings(**kwargs):
        calls.append(kwargs)
        return [_mapping_row()]

    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )

    mapping = await mapping_service.resolve_provider_room_mapping(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
    )

    assert mapping.id == ROOM_MAPPING_ID
    assert mapping.backend_live_activity_key == BACKEND_LIVE_ACTIVITY_KEY
    assert mapping.provider_room_for_token == "provider-room-name"
    assert calls == [
        {
            "provider_name": "livekit",
            "classroom_id": CLASSROOM_ID,
            "backend_live_activity_key": BACKEND_LIVE_ACTIVITY_KEY,
        }
    ]


@pytest.mark.parametrize(
    ("rows", "expected_error", "expected_message"),
    [
        (
            [],
            mapping_service.ProviderRoomMappingMissingError,
            "provider_room_mapping_missing",
        ),
        (
            [_mapping_row(), _mapping_row(idempotency_key="other-key")],
            mapping_service.ProviderRoomMappingAmbiguousError,
            "provider_room_mapping_ambiguous",
        ),
        (
            [_mapping_row(provider_name="other")],
            mapping_service.ProviderRoomMappingInvalidError,
            "provider_room_mapping_provider_mismatch",
        ),
        (
            [_mapping_row(mapping_status="ended")],
            mapping_service.ProviderRoomMappingInvalidError,
            "provider_room_mapping_inactive",
        ),
    ],
)
async def test_resolve_mapping_fails_closed_for_missing_ambiguous_or_invalid_rows(
    monkeypatch,
    rows,
    expected_error,
    expected_message: str,
) -> None:
    async def fake_list_active_room_mappings(**kwargs):
        return rows

    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )

    with pytest.raises(expected_error, match=expected_message):
        await mapping_service.resolve_provider_room_mapping(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
        )


HOSTING_CLASSROOM_ID = "22222222-2222-2222-2222-222222222222"
HOSTING_ACTIVITY_KEY = (
    f"classroom:{HOSTING_CLASSROOM_ID}:gathering:{GATHERING_ID}"
)


async def test_gathering_scoped_resolution_finds_the_room_on_the_gathering(
    monkeypatch,
) -> None:
    """One Gathering, one Live Broadcast, one room — whoever asks.

    `cross_classroom_live_gathering_authority_contract` :1243. The caller names
    the Gathering and nothing else; the hosting Classroom is read off the
    accepted mapping, so a caller arriving through a different eligible
    Classroom reaches the same room instead of a room that does not exist.
    """
    calls: list[dict[str, Any]] = []

    async def fake_list_active_room_mappings_for_gathering(**kwargs):
        calls.append(kwargs)
        return [
            _mapping_row(
                classroom_id=HOSTING_CLASSROOM_ID,
                backend_live_activity_key=HOSTING_ACTIVITY_KEY,
            )
        ]

    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings_for_gathering",
        fake_list_active_room_mappings_for_gathering,
    )

    mapping = await mapping_service.resolve_provider_room_mapping_for_gathering(
        gathering_id=GATHERING_ID,
    )

    assert mapping.id == ROOM_MAPPING_ID
    assert mapping.classroom_id == HOSTING_CLASSROOM_ID
    assert mapping.backend_live_activity_key == HOSTING_ACTIVITY_KEY
    assert mapping.provider_room_for_token == "provider-room-name"
    # No Classroom is passed in. If one ever is, the room stops being the
    # Gathering's and starts being the caller's again.
    assert calls == [
        {
            "provider_name": "livekit",
            "gathering_id": GATHERING_ID,
        }
    ]


@pytest.mark.parametrize(
    ("rows", "expected_error", "expected_message"),
    [
        (
            [],
            mapping_service.ProviderRoomMappingMissingError,
            "provider_room_mapping_missing",
        ),
        (
            [
                _mapping_row(
                    classroom_id=HOSTING_CLASSROOM_ID,
                    backend_live_activity_key=HOSTING_ACTIVITY_KEY,
                ),
                _mapping_row(
                    classroom_id=CLASSROOM_ID,
                    backend_live_activity_key=BACKEND_LIVE_ACTIVITY_KEY,
                ),
            ],
            mapping_service.ProviderRoomMappingAmbiguousError,
            "provider_room_mapping_ambiguous",
        ),
        (
            # The row's Classroom column and its activity key disagree, so the
            # evidence cannot say which Classroom hosts the broadcast.
            [
                _mapping_row(
                    classroom_id=HOSTING_CLASSROOM_ID,
                    backend_live_activity_key=BACKEND_LIVE_ACTIVITY_KEY,
                )
            ],
            mapping_service.ProviderRoomMappingInvalidError,
            "provider_room_mapping_activity_mismatch",
        ),
        (
            [
                _mapping_row(
                    classroom_id=HOSTING_CLASSROOM_ID,
                    backend_live_activity_key=HOSTING_ACTIVITY_KEY,
                    mapping_status="ending",
                )
            ],
            mapping_service.ProviderRoomMappingInvalidError,
            "provider_room_mapping_inactive",
        ),
    ],
)
async def test_gathering_scoped_resolution_fails_closed_on_unusable_evidence(
    monkeypatch,
    rows,
    expected_error,
    expected_message: str,
) -> None:
    """Two rooms for one Gathering would be two Live Broadcasts — refused.

    None of these cases picks a winner. Under :1243 there is exactly one room
    per Gathering, so anything else is an integrity failure and nothing is
    handed back for a token to be minted against.
    """

    async def fake_list_active_room_mappings_for_gathering(**kwargs):
        return rows

    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings_for_gathering",
        fake_list_active_room_mappings_for_gathering,
    )

    with pytest.raises(expected_error, match=expected_message):
        await mapping_service.resolve_provider_room_mapping_for_gathering(
            gathering_id=GATHERING_ID,
        )


async def test_gathering_scoped_resolution_refuses_an_empty_gathering_identity(
    monkeypatch,
) -> None:
    async def fake_list_active_room_mappings_for_gathering(**kwargs):  # pragma: no cover
        raise AssertionError("identity must be validated before any lookup")

    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings_for_gathering",
        fake_list_active_room_mappings_for_gathering,
    )

    with pytest.raises(
        mapping_service.ProviderRoomMappingInvalidError,
        match="provider_room_mapping_identity_missing",
    ):
        await mapping_service.resolve_provider_room_mapping_for_gathering(
            gathering_id="   ",
        )


async def test_accept_mapping_persists_evidence_after_live_authority_accepts(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "list_calls": [],
        "persist_calls": [],
        "audit_calls": [],
    }
    fake_pool = _FakePool()
    monkeypatch.setattr(mapping_service, "pool", fake_pool)

    async def fake_read_live_projection(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return _live_projection("opening")

    async def fake_list_active_room_mappings(**kwargs):
        captured["list_calls"].append(kwargs)
        return []

    async def fake_persist_room_mapping_evidence(**kwargs):
        kwargs.pop("conn")
        captured["persist_calls"].append(kwargs)
        return _mapping_row(
            provider_room_id=kwargs["provider_room_id"],
            provider_room_name=kwargs["provider_room_name"],
            idempotency_key=kwargs["idempotency_key"],
        )

    async def fake_append_mapping_audit_event(**kwargs):
        kwargs.pop("conn")
        captured["audit_calls"].append(kwargs)
        return {"id": "audit-id", **kwargs}

    monkeypatch.setattr(
        mapping_service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "persist_room_mapping_evidence",
        fake_persist_room_mapping_evidence,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "append_mapping_audit_event",
        fake_append_mapping_audit_event,
    )

    mapping = await mapping_service.accept_provider_room_mapping(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        provider_room_id="provider-room-id",
        provider_room_name="provider-room-name",
        evidence_metadata={"operator": "phase9b4-test"},
    )

    assert mapping.id == ROOM_MAPPING_ID
    assert captured["list_calls"] == [
        {
            "provider_name": "livekit",
            "classroom_id": CLASSROOM_ID,
            "backend_live_activity_key": BACKEND_LIVE_ACTIVITY_KEY,
        }
    ]
    persist = captured["persist_calls"][0]
    assert persist["provider_room_id"] == "provider-room-id"
    assert persist["provider_room_name"] == "provider-room-name"
    assert persist["backend_live_activity_key"] == BACKEND_LIVE_ACTIVITY_KEY
    assert persist["idempotency_key"].startswith(
        f"provider_room_mapping:livekit:classroom:{CLASSROOM_ID}:"
        f"gathering:{GATHERING_ID}:room_sha256:"
    )
    metadata = persist["evidence_metadata"]
    assert metadata["mapping_direction"] == "classroom_live_to_provider_room"
    assert metadata["reverse_lookup_authority"] is False
    assert metadata["provider_authority"] is False
    assert metadata["room_creation"] is False
    assert metadata["provider_room_id_hash"] != "provider-room-id"
    assert "provider-room-id" not in str(metadata)
    assert captured["audit_calls"][0]["audit_metadata"] == metadata
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_accept_mapping_reuses_same_active_mapping_without_new_persistence(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "persist_calls": [],
        "audit_calls": [],
    }

    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("live")

    async def fake_list_active_room_mappings(**kwargs):
        return [_mapping_row(provider_room_id="provider-room-id")]

    async def fake_persist_room_mapping_evidence(**kwargs):
        captured["persist_calls"].append(kwargs)
        return _mapping_row()

    async def fake_append_mapping_audit_event(**kwargs):
        captured["audit_calls"].append(kwargs)
        return {"id": "audit-id", **kwargs}

    monkeypatch.setattr(
        mapping_service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "persist_room_mapping_evidence",
        fake_persist_room_mapping_evidence,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "append_mapping_audit_event",
        fake_append_mapping_audit_event,
    )

    mapping = await mapping_service.accept_provider_room_mapping(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        provider_room_id="provider-room-id",
    )

    assert mapping.id == ROOM_MAPPING_ID
    assert captured["persist_calls"] == []
    assert captured["audit_calls"] == []


async def test_accept_mapping_fails_closed_when_live_identity_is_not_eligible(
    monkeypatch,
) -> None:
    captured = {"list_calls": 0}

    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("scheduled")

    async def fake_list_active_room_mappings(**kwargs):
        captured["list_calls"] += 1
        return []

    monkeypatch.setattr(
        mapping_service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )

    with pytest.raises(
        mapping_service.ProviderRoomMappingNotAllowedError,
        match="live_lifecycle_not_mapping_eligible",
    ):
        await mapping_service.accept_provider_room_mapping(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            provider_room_id="provider-room-id",
        )

    assert captured["list_calls"] == 0


async def test_accept_mapping_uses_authorized_precommit_live_state_without_projection(
    monkeypatch,
) -> None:
    captured: dict[str, list[dict[str, Any]]] = {
        "list_calls": [],
        "persist_calls": [],
        "audit_calls": [],
    }
    fake_pool = _FakePool()
    monkeypatch.setattr(mapping_service, "pool", fake_pool)

    async def forbidden_read_live_projection(classroom_id: str):  # noqa: ANN001
        raise AssertionError("precommit mapping must not require stale projection")

    async def fake_list_active_room_mappings(**kwargs):
        captured["list_calls"].append(kwargs)
        return []

    async def fake_persist_room_mapping_evidence(**kwargs):
        kwargs.pop("conn")
        captured["persist_calls"].append(kwargs)
        return _mapping_row(
            provider_room_id=kwargs["provider_room_id"],
            provider_room_name=kwargs["provider_room_name"],
            idempotency_key=kwargs["idempotency_key"],
        )

    async def fake_append_mapping_audit_event(**kwargs):
        kwargs.pop("conn")
        captured["audit_calls"].append(kwargs)
        return {"id": "audit-id", **kwargs}

    monkeypatch.setattr(
        mapping_service.classroom_live_projection_service,
        "read_live_projection",
        forbidden_read_live_projection,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "persist_room_mapping_evidence",
        fake_persist_room_mapping_evidence,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "append_mapping_audit_event",
        fake_append_mapping_audit_event,
    )

    mapping = await mapping_service.accept_provider_room_mapping(
        classroom_id=CLASSROOM_ID,
        gathering_id=GATHERING_ID,
        provider_room_id="provider-room-id",
        provider_room_name="provider-room-name",
        authorized_live_state="opening",
        evidence_metadata={"operator": "precommit-live-start"},
        room_creation=True,
        conn=fake_pool.conn,
    )

    assert mapping.id == ROOM_MAPPING_ID
    assert captured["list_calls"] == [
        {
            "provider_name": "livekit",
            "classroom_id": CLASSROOM_ID,
            "backend_live_activity_key": BACKEND_LIVE_ACTIVITY_KEY,
            "conn": fake_pool.conn,
        }
    ]
    metadata = captured["persist_calls"][0]["evidence_metadata"]
    assert metadata["live_state"] == "opening"
    assert metadata["room_creation"] is True
    assert captured["audit_calls"][0]["audit_metadata"] == metadata
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 0


async def test_accept_mapping_fails_closed_on_conflicting_active_mapping(
    monkeypatch,
) -> None:
    async def fake_read_live_projection(classroom_id: str):
        return _live_projection("live")

    async def fake_list_active_room_mappings(**kwargs):
        return [_mapping_row(provider_room_id="existing-provider-room")]

    monkeypatch.setattr(
        mapping_service.classroom_live_projection_service,
        "read_live_projection",
        fake_read_live_projection,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )

    with pytest.raises(
        mapping_service.ProviderRoomMappingAmbiguousError,
        match="provider_room_mapping_conflict",
    ):
        await mapping_service.accept_provider_room_mapping(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            provider_room_id="new-provider-room",
        )


@pytest.mark.parametrize(
    ("rows", "expected_message"),
    [
        (
            [_mapping_row(), _mapping_row(idempotency_key="other-key")],
            "provider_room_mapping_ambiguous",
        ),
        (
            [_mapping_row(provider_room_id="existing-provider-room")],
            "provider_room_mapping_conflict",
        ),
    ],
)
async def test_authorized_live_state_conflicts_are_deterministically_classified(
    monkeypatch,
    rows: list[dict[str, Any]],
    expected_message: str,
) -> None:
    async def forbidden_read_live_projection(classroom_id: str):  # noqa: ANN001
        raise AssertionError("caller-authorized live state must own this branch")

    async def fake_list_active_room_mappings(**kwargs):
        return rows

    monkeypatch.setattr(
        mapping_service.classroom_live_projection_service,
        "read_live_projection",
        forbidden_read_live_projection,
    )
    monkeypatch.setattr(
        mapping_service.provider_room_mapping_repo,
        "list_active_room_mappings",
        fake_list_active_room_mappings,
    )

    with pytest.raises(
        mapping_service.ProviderRoomMappingAmbiguousError,
        match=expected_message,
    ):
        await mapping_service.accept_provider_room_mapping(
            classroom_id=CLASSROOM_ID,
            gathering_id=GATHERING_ID,
            provider_room_id="new-provider-room",
            authorized_live_state="opening",
        )


def test_phase9b4_uses_existing_provider_evidence_substrate_without_new_slot() -> None:
    lock_source = LOCK_PATH.read_text(encoding="utf-8")

    assert '"slot": 109' in lock_source
    assert "V2_0109_provider_evidence_substrate.sql" in lock_source
    assert "provider_room_mapping_adapter" not in lock_source


def test_phase9b4_has_no_transport_webhook_worker_or_reverse_lookup_authority() -> None:
    service_source = inspect.getsource(mapping_service).lower()
    token_source = inspect.getsource(classroom_provider_token_service).lower()

    forbidden = (
        "create_room(",
        "delete_room(",
        "roomserviceclient",
        "webhook_handler",
        "process_webhook",
        "worker_service",
        "recording_service",
        "notifications_dispatcher",
        "classroom_conversation_service",
        "classroom_course_material_service",
        "classroom_teacher_board_service",
    )
    assert [token for token in forbidden if token in service_source] == []
    assert "where mapping.provider_room_id" not in inspect.getsource(
        mapping_service.provider_room_mapping_repo
    ).lower()
    assert "list_active_room_mappings" not in token_source
    assert "resolve_provider_room_mapping" in token_source
