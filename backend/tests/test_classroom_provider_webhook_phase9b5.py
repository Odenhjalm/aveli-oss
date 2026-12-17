from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
import hashlib
import inspect
import json
from typing import Any

import pytest
from jose import jwt
from fastapi.routing import APIRoute

from app.main import app
from app.services import classroom_provider_webhook_service as webhook_service


pytestmark = pytest.mark.anyio("asyncio")


API_KEY = "livekit-api-key"
API_SECRET = "livekit-api-secret"
EVENT_ID = "EV_livekit_event_123"
WEBHOOK_IDENTITY_ID = "11111111-1111-1111-1111-111111111111"
WEBHOOK_EVIDENCE_ID = "22222222-2222-2222-2222-222222222222"
QUEUE_ID = "33333333-3333-3333-3333-333333333333"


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


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _signed_body_digest(raw_body: bytes) -> str:
    digest = hashlib.sha256(raw_body).digest()
    assert len(digest) == 32
    claim = base64.b64encode(digest).decode("ascii")
    assert len(claim) == 44 and claim.endswith("=")
    return claim


def _payload_hash(raw_body: bytes) -> str:
    """Aveli's own idempotency hash for the stored identity row (hex)."""
    return hashlib.sha256(raw_body).hexdigest()


def _signed_header(raw_body: bytes, *, secret: str = API_SECRET) -> str:
    token = jwt.encode(
        {
            "iss": API_KEY,
            "sha256": _signed_body_digest(raw_body),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        secret,
        algorithm="HS256",
    )
    return f"Bearer {token}"


def _payload(
    *,
    event_id: str | None = EVENT_ID,
    event_type: str = "room_started",
    room_name: str = "provider-room-name",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "event": event_type,
        "createdAt": 1_779_000_000,
        "room": {"name": room_name},
    }
    if event_id is not None:
        payload["id"] = event_id
    return payload


def _install_webhook_basis(
    monkeypatch,
    *,
    existing_identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    captured: dict[str, Any] = {
        "identities_inserted": [],
        "identities_updated": [],
        "evidence": [],
        "queue": [],
        "audit": [],
    }
    fake_pool = _FakePool()
    monkeypatch.setattr(webhook_service, "pool", fake_pool)
    monkeypatch.setattr(webhook_service.settings, "livekit_api_key", API_KEY)
    monkeypatch.setattr(webhook_service.settings, "livekit_api_secret", API_SECRET)

    async def fake_get_webhook_identity_for_update(**kwargs):
        kwargs.pop("conn")
        captured["identity_lookup"] = kwargs
        return existing_identity

    async def fake_insert_webhook_identity(**kwargs):
        kwargs.pop("conn")
        captured["identities_inserted"].append(kwargs)
        return {
            "id": WEBHOOK_IDENTITY_ID,
            **kwargs,
        }

    async def fake_update_webhook_identity_status(**kwargs):
        kwargs.pop("conn")
        captured["identities_updated"].append(kwargs)
        return {
            "id": kwargs["identity_id"],
            "provider_name": "livekit",
            "idempotency_key": existing_identity["idempotency_key"]
            if existing_identity
            else f"livekit_event:{EVENT_ID}",
            "provider_event_id": existing_identity["provider_event_id"]
            if existing_identity
            else EVENT_ID,
            "first_payload_hash": existing_identity["first_payload_hash"]
            if existing_identity
            else None,
            "identity_status": kwargs["identity_status"],
        }

    async def fake_append_webhook_event_evidence(**kwargs):
        kwargs.pop("conn")
        captured["evidence"].append(kwargs)
        return {
            "id": WEBHOOK_EVIDENCE_ID,
            **kwargs,
        }

    async def fake_enqueue_webhook_evidence(**kwargs):
        kwargs.pop("conn")
        captured["queue"].append(kwargs)
        return {
            "id": QUEUE_ID,
            "webhook_event_evidence_id": kwargs["webhook_event_evidence_id"],
            "queue_status": "queued",
        }

    async def fake_append_audit_event(**kwargs):
        kwargs.pop("conn")
        captured["audit"].append(kwargs)
        return {"id": f"audit-{len(captured['audit'])}", **kwargs}

    monkeypatch.setattr(
        webhook_service.provider_webhook_repo,
        "get_webhook_identity_for_update",
        fake_get_webhook_identity_for_update,
    )
    monkeypatch.setattr(
        webhook_service.provider_webhook_repo,
        "insert_webhook_identity",
        fake_insert_webhook_identity,
    )
    monkeypatch.setattr(
        webhook_service.provider_webhook_repo,
        "update_webhook_identity_status",
        fake_update_webhook_identity_status,
    )
    monkeypatch.setattr(
        webhook_service.provider_webhook_repo,
        "append_webhook_event_evidence",
        fake_append_webhook_event_evidence,
    )
    monkeypatch.setattr(
        webhook_service.provider_webhook_repo,
        "enqueue_webhook_evidence",
        fake_enqueue_webhook_evidence,
    )
    monkeypatch.setattr(
        webhook_service.provider_webhook_repo,
        "append_audit_event",
        fake_append_audit_event,
    )
    captured["pool"] = fake_pool
    return captured


async def test_valid_signed_room_event_is_accepted_and_normalized_without_queue(
    monkeypatch,
    async_client,
) -> None:
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(_payload())

    response = await async_client.post(
        "/classrooms/provider/livekit/webhook",
        content=raw_body,
        headers={"Authorization": _signed_header(raw_body)},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "accepted",
        "queued": False,
        "reason_code": "provider_webhook_accepted",
    }
    assert captured["identities_inserted"][0]["identity_status"] == "accepted"
    assert captured["identities_inserted"][0]["provider_event_id"] == EVENT_ID
    assert captured["evidence"][0]["acceptance_status"] == "accepted"
    assert captured["evidence"][0]["signature_status"] == "verified"
    assert captured["evidence"][0]["replay_status"] == "not_replay"
    assert captured["queue"] == []
    assert [event["audit_event_type"] for event in captured["audit"]] == [
        "webhook_evidence_recorded",
    ]
    metadata = captured["evidence"][0]["evidence_metadata"]
    assert metadata["raw_payload_persisted"] is False
    assert metadata["provider_secret_persisted"] is False
    assert metadata["provider_secret_logged"] is False
    assert metadata["normalized_observation_persisted"] is True
    assert metadata["normalized_observation"] == {
        "provider_room_name": "provider-room-name",
        "provider_room_sid": None,
    }
    assert metadata["product_truth_mutation"] is False
    assert metadata["live_projection_mutation"] is False
    assert metadata["classroom_mutation"] is False
    assert metadata["attendance_mutation"] is False
    assert metadata["presence_mutation"] is False
    assert raw_body.decode("utf-8") not in str(captured)
    assert captured["pool"].conn.commits == 1
    assert captured["pool"].conn.rollbacks == 0


async def test_invalid_signature_is_rejected_without_persistence(monkeypatch) -> None:
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(_payload())

    with pytest.raises(
        webhook_service.ProviderWebhookSignatureError,
        match="provider_webhook_signature",
    ):
        await webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=_signed_header(raw_body, secret="wrong-secret"),
        )

    assert captured["identities_inserted"] == []
    assert captured["evidence"] == []
    assert captured["queue"] == []
    assert captured["audit"] == []
    assert captured["pool"].conn.commits == 0


async def test_repeated_room_event_is_a_duplicate_with_one_evidence_write(
    monkeypatch,
) -> None:
    raw_body = _json_bytes(_payload())
    captured = _install_webhook_basis(
        monkeypatch,
        existing_identity={
            "id": WEBHOOK_IDENTITY_ID,
            "provider_name": "livekit",
            "idempotency_key": f"livekit_event:{EVENT_ID}",
            "provider_event_id": EVENT_ID,
            "first_payload_hash": _payload_hash(raw_body),
            "identity_status": "accepted",
        },
    )

    decision = await webhook_service.ingest_livekit_webhook(
        raw_body=raw_body,
        authorization_header=_signed_header(raw_body),
    )

    assert decision.status == "duplicate"
    assert decision.queued is False
    assert captured["identities_inserted"] == []
    assert captured["identities_updated"][0]["identity_status"] == "duplicate"
    assert captured["evidence"][0]["acceptance_status"] == "duplicate"
    assert captured["evidence"][0]["replay_status"] == "duplicate"
    # The same delivery twice leaves one evidence row and no queue row.
    assert len(captured["evidence"]) == 1
    assert captured["queue"] == []


async def test_same_event_id_with_different_payload_is_conflicting_replay(
    monkeypatch,
) -> None:
    raw_body = _json_bytes(_payload(room_name="provider-room-name-v2"))
    captured = _install_webhook_basis(
        monkeypatch,
        existing_identity={
            "id": WEBHOOK_IDENTITY_ID,
            "provider_name": "livekit",
            "idempotency_key": f"livekit_event:{EVENT_ID}",
            "provider_event_id": EVENT_ID,
            "first_payload_hash": "0" * 64,
            "identity_status": "accepted",
        },
    )

    with pytest.raises(
        webhook_service.ProviderWebhookConflictError,
        match="provider_webhook_conflicting_replay",
    ):
        await webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=_signed_header(raw_body),
        )

    assert captured["identities_updated"][0]["identity_status"] == (
        "conflicting_replay"
    )
    assert captured["evidence"][0]["acceptance_status"] == "conflicting_replay"
    assert captured["evidence"][0]["replay_status"] == "conflicting_replay"
    assert captured["queue"] == []
    assert captured["pool"].conn.commits == 1


async def test_unsupported_event_type_is_ignored_without_queue(monkeypatch) -> None:
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(_payload(event_type="unsupported_livekit_event"))

    decision = await webhook_service.ingest_livekit_webhook(
        raw_body=raw_body,
        authorization_header=_signed_header(raw_body),
    )

    assert decision.status == "ignored"
    assert decision.queued is False
    assert captured["identities_inserted"][0]["identity_status"] == "unsupported"
    assert captured["evidence"][0]["acceptance_status"] == "unsupported"
    assert captured["evidence"][0]["replay_status"] == "unsupported_event"
    assert captured["queue"] == []


async def test_missing_event_id_fails_closed_with_rejected_evidence(
    monkeypatch,
) -> None:
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(_payload(event_id=None))

    with pytest.raises(
        webhook_service.ProviderWebhookPayloadError,
        match="provider_webhook_event_id_missing",
    ):
        await webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=_signed_header(raw_body),
        )

    assert captured["identities_inserted"][0]["provider_event_id"] is None
    assert captured["identities_inserted"][0]["identity_status"] == "failed_closed"
    assert captured["evidence"][0]["acceptance_status"] == "failed_closed"
    assert captured["evidence"][0]["replay_status"] == "not_replay"
    assert captured["queue"] == []


def test_legacy_sfu_and_livekit_webhook_routes_remain_disabled() -> None:
    route_paths = {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and getattr(route, "path", None)
    }

    assert "/classrooms/provider/livekit/webhook" in route_paths
    assert "/sfu/webhooks/livekit" not in route_paths
    assert "/webhooks/livekit" not in route_paths


def test_phase9b5_service_has_no_downstream_product_mutation_runtime() -> None:
    source = inspect.getsource(webhook_service).lower()

    forbidden = (
        "classroom_live_projection_service",
        "classroom_replay",
        "classroom_conversation",
        "classroom_course_material",
        "classroom_teacher_board",
        "attendance_service",
        "presence_service",
        "notification_service",
        "provider_room_mapping_service",
        "create_room(",
        "delete_room(",
        "process_livekit_event",
        "livekit_events",
    )
    assert [token for token in forbidden if token in source] == []
    assert '"product_truth_mutation": false' in source
    assert '"worker_processing": false' in source




def _participant_payload(
    *,
    event_type: str,
    event_id: str = EVENT_ID,
    room_name: str = "provider-room-name",
    identity: str | None = "aveli-subject:11111111-1111-1111-1111-111111111111",
    participant_sid: str | None = "PA_abc123",
) -> dict[str, Any]:
    participant: dict[str, Any] = {}
    if identity is not None:
        participant["identity"] = identity
    if participant_sid is not None:
        participant["sid"] = participant_sid
    return {
        "event": event_type,
        "id": event_id,
        "createdAt": 1_779_000_000,
        "room": {"name": room_name, "sid": "RM_abc123"},
        "participant": participant,
    }


@pytest.mark.parametrize(
    "event_type",
    ["room_started", "room_finished", "participant_joined", "participant_left"],
)
async def test_each_room_and_participant_type_is_accepted(
    monkeypatch,
    event_type: str,
) -> None:
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(_participant_payload(event_type=event_type))

    decision = await webhook_service.ingest_livekit_webhook(
        raw_body=raw_body,
        authorization_header=_signed_header(raw_body),
    )

    assert decision.status == "accepted"
    assert decision.queued is False
    assert decision.reason_code == "provider_webhook_accepted"
    assert decision.event_type == event_type
    assert captured["evidence"][0]["event_type"] == event_type
    assert captured["evidence"][0]["acceptance_status"] == "accepted"
    assert captured["queue"] == []

    observation = captured["evidence"][0]["evidence_metadata"][
        "normalized_observation"
    ]
    assert observation["provider_room_name"] == "provider-room-name"
    assert observation["provider_room_sid"] == "RM_abc123"
    if event_type.startswith("participant_"):
        assert (
            observation["participant_identity"]
            == "aveli-subject:11111111-1111-1111-1111-111111111111"
        )
        assert observation["participant_sid"] == "PA_abc123"
    else:
        # A room event carries no participant, and none is invented for it.
        assert "participant_identity" not in observation


async def test_genuinely_unknown_event_type_is_still_unsupported(
    monkeypatch,
) -> None:
    """Widening the gate for four types must not open it for everything."""
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(_payload(event_type="track_published"))

    decision = await webhook_service.ingest_livekit_webhook(
        raw_body=raw_body,
        authorization_header=_signed_header(raw_body),
    )

    assert decision.status == "ignored"
    assert decision.reason_code == "provider_webhook_event_type_unsupported"
    assert captured["evidence"][0]["acceptance_status"] == "unsupported"
    assert captured["evidence"][0]["replay_status"] == "unsupported_event"
    assert captured["queue"] == []
    assert (
        captured["evidence"][0]["evidence_metadata"][
            "normalized_observation_persisted"
        ]
        is False
    )


async def test_participant_event_without_identity_fails_closed(monkeypatch) -> None:
    """An observation nobody can attribute is not evidence of anything."""
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(
        _participant_payload(event_type="participant_joined", identity=None)
    )

    with pytest.raises(
        webhook_service.ProviderWebhookPayloadError,
        match="provider_webhook_participant_identity_missing",
    ):
        await webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=_signed_header(raw_body),
        )

    # Fail-closed still leaves a trail, in the shape the egress path uses.
    assert captured["evidence"][0]["acceptance_status"] == "failed_closed"
    assert (
        captured["evidence"][0]["evidence_metadata"]["reason_code"]
        == "provider_webhook_participant_identity_missing"
    )
    assert captured["queue"] == []


async def test_room_event_without_room_name_fails_closed(monkeypatch) -> None:
    captured = _install_webhook_basis(monkeypatch)
    raw_body = _json_bytes(
        {"event": "room_started", "id": EVENT_ID, "createdAt": 1_779_000_000}
    )

    with pytest.raises(
        webhook_service.ProviderWebhookPayloadError,
        match="provider_webhook_room_name_missing",
    ):
        await webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=_signed_header(raw_body),
        )

    assert captured["evidence"][0]["acceptance_status"] == "failed_closed"
    assert captured["queue"] == []


async def test_room_and_participant_events_never_reach_the_egress_path(
    monkeypatch,
) -> None:
    """The recording normalizer is egress-only and must not see these four.

    Calling it would reject them — `recording_provider_evidence_event_class_unsupported`
    — but the point is stronger than the outcome: recording evidence and room
    observation are different facts and must not share a mechanism.
    """
    captured = _install_webhook_basis(monkeypatch)
    calls: list[str] = []

    def fail_if_called(**kwargs):  # noqa: ANN003
        calls.append(str(kwargs.get("event_class")))
        raise AssertionError("egress normalizer reached from a room observation")

    monkeypatch.setattr(
        webhook_service.gathering_recording_provider_service,
        "normalize_verified_livekit_egress_event",
        fail_if_called,
    )

    for event_type in (
        "room_started",
        "room_finished",
        "participant_joined",
        "participant_left",
    ):
        raw_body = _json_bytes(
            _participant_payload(
                event_type=event_type, event_id=f"{EVENT_ID}_{event_type}"
            )
        )
        decision = await webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=_signed_header(raw_body),
        )
        assert decision.status == "accepted"

    assert calls == []
    assert len(captured["evidence"]) == 4
