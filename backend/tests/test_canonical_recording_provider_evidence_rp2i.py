from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import gathering_recording_provider_service as provider_service
from app.services import gathering_recording_worker as worker


pytestmark = pytest.mark.anyio("asyncio")

SCOPE_HASH = "1" * 64
PAYLOAD_HASH = "2" * 64
EVENT_ID = "EV_recording_1"


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class _ConnectionContext:
    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConn:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakePool:
    def __init__(self) -> None:
        self.connections: list[_FakeConn] = []

    def connection(self) -> _ConnectionContext:
        conn = _FakeConn()
        self.connections.append(conn)
        return _ConnectionContext(conn)


# Requests a payload with no `status` key at all — the shape LiveKit really
# sends for `egress_started`, because `EGRESS_STARTING` is proto3's zero value
# and protojson omits it.  Until P8r this fixture could only ever produce
# `status` *present*, so the production shape had never once been under test.
# `status=None` remains a distinct case: a key that is there and holds null.
ABSENT = object()


def _payload(
    *,
    event_class: str = "egress_updated",
    status: Any = "EGRESS_ACTIVE",
    egress_id: str = "EG_protected_1",
    results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "egressId": egress_id,
        "roomName": "room-protected-1",
    }
    if status is not ABSENT:
        info["status"] = status
    if results is not None:
        info["fileResults"] = results
    return {
        "event": event_class,
        "createdAt": 1_779_000_000,
        "egressInfo": info,
    }


def _correlation(
    *, output_slot: str | None = "slot-1"
) -> provider_service.RecordingEvidenceCorrelation:
    return provider_service.RecordingEvidenceCorrelation(
        provider_room_mapping_id="mapping-1",
        gathering_id="gathering-1",
        recording_id="recording-1",
        attempt_id="attempt-1",
        command_id="command-1",
        command_output_slot_id=output_slot,
        correlation_status="correlated",
    )


@pytest.mark.parametrize(
    ("event_class", "status", "normalized_status", "outcome"),
    [
        ("egress_started", "EGRESS_STARTING", "egress_starting", "nonterminal"),
        ("egress_started", "EGRESS_ACTIVE", "egress_active", "nonterminal"),
        ("egress_updated", 0, "egress_starting", "nonterminal"),
        ("egress_updated", 1, "egress_active", "nonterminal"),
        ("egress_updated", 2, "egress_ending", "nonterminal"),
        ("egress_ended", 4, "egress_failed", "failure"),
        ("egress_ended", 5, "egress_aborted", "failure"),
        ("egress_ended", 6, "egress_limit_reached", "failure"),
    ],
)
async def test_pinned_profile_classifies_only_ratified_statuses(
    event_class: str,
    status: Any,
    normalized_status: str,
    outcome: str,
) -> None:
    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class=event_class,
        payload=_payload(event_class=event_class, status=status),
        correlation=_correlation(),
    )

    assert normalized.classifier_profile == (
        "recording_livekit_egress_evidence_profile_v1"
    )
    assert normalized.normalized_status == normalized_status
    assert normalized.terminal_outcome_class == outcome


async def test_complete_requires_exact_declared_output_slot_and_one_result() -> None:
    signed_url = "https://storage.example.test/object.mp4?token=secret"
    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_ended",
        payload=_payload(
            event_class="egress_ended",
            status="EGRESS_COMPLETE",
            results=[
                {
                    "filename": "recordings/gathering/attempt/output.mp4",
                    "location": signed_url,
                    "size": 8192,
                    "duration": 120_000_000_000,
                    "checksum": "sha256:" + "a" * 64,
                }
            ],
        ),
        correlation=_correlation(),
    )

    assert normalized.normalized_status == "egress_complete"
    assert normalized.terminal_outcome_class == "success"
    assert len(normalized.output_evidence) == 1
    output = normalized.output_evidence[0]
    assert output.command_output_slot_id == "slot-1"
    assert output.provider_object_reference.endswith("output.mp4")
    assert output.container_hint == "mp4"
    assert signed_url not in str(normalized)


@pytest.mark.parametrize(
    "results",
    [
        [],
        [{"filename": "one.mp4"}, {"filename": "two.mp4"}],
        [{"location": "https://storage.example.test/raw.mp4?token=secret"}],
    ],
)
async def test_complete_with_missing_ambiguous_or_url_only_output_reconciles(
    results: list[dict[str, Any]],
) -> None:
    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_ended",
        payload=_payload(
            event_class="egress_ended",
            status="EGRESS_COMPLETE",
            results=results,
        ),
        correlation=_correlation(),
    )

    assert normalized.terminal_outcome_class == "indeterminate"
    assert normalized.reason_code == (
        "recording_provider_evidence_output_cardinality_conflict"
    )


@pytest.mark.parametrize("status", ["egress_active", 99, True, None, "COMPLETE"])
async def test_free_form_or_unpinned_status_never_supplies_meaning(status: Any) -> None:
    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_updated",
        payload=_payload(status=status),
        correlation=_correlation(),
    )

    assert normalized.normalized_status == "indeterminate"
    assert normalized.terminal_outcome_class == "indeterminate"


async def test_egress_started_without_a_status_key_reads_as_starting() -> None:
    """The real production shape: `egress_started`, no `status` key at all.

    Verified against the pinned protocol package, not inferred:
    `EgressStatus.EGRESS_STARTING` is number 0 in `livekit_egress.proto`, and
    protojson omits a field holding its zero value, so the key never arrives.
    Before P8r this normalized to `indeterminate` and drove every single
    recording through `reconciliation_required` on its way to `active`.
    """

    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_started",
        payload=_payload(event_class="egress_started", status=ABSENT),
        correlation=_correlation(),
    )

    assert normalized.normalized_status == "egress_starting"
    assert normalized.terminal_outcome_class == "nonterminal"
    assert normalized.reason_code == "recording_provider_evidence_starting"


@pytest.mark.parametrize("status", [None, 99, -1, True, "", "EGRESS_UNKNOWN", 12.5])
async def test_started_with_a_present_but_unreadable_status_still_reconciles(
    status: Any,
) -> None:
    """Absent is not the same as unreadable, and the fix must keep them apart.

    A `status` key that is there and holds null, an unknown number, the wrong
    type, or a word outside the pinned vocabulary is evidence the profile
    cannot read.  It stays `indeterminate` and still reaches reconciliation —
    reading it as "starting" would be the weakening this fix is not.
    """

    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_started",
        payload=_payload(event_class="egress_started", status=status),
        correlation=_correlation(),
    )

    assert normalized.normalized_status == "indeterminate"
    assert normalized.terminal_outcome_class == "indeterminate"
    assert normalized.reason_code == (
        "recording_provider_evidence_status_unknown"
    )


@pytest.mark.parametrize("event_class", ["egress_updated", "egress_ended"])
async def test_absent_status_stays_unknown_outside_egress_started(
    event_class: str,
) -> None:
    """Only `egress_started` may read its own silence.

    Its name says the egress just started, so the encoding rule and the event
    name agree independently.  `egress_updated` and `egress_ended` say nothing
    about which status they carry; a missing status there is a broken webhook,
    and reading it as "starting" would park a terminal event nonterminally
    instead of surfacing the fault.
    """

    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class=event_class,
        payload=_payload(event_class=event_class, status=ABSENT),
        correlation=_correlation(),
    )

    assert normalized.normalized_status == "indeterminate"
    assert normalized.terminal_outcome_class == "indeterminate"
    assert normalized.reason_code == (
        "recording_provider_evidence_status_unknown"
    )


async def test_event_status_conflict_is_indeterminate() -> None:
    normalized = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_updated",
        payload=_payload(status="EGRESS_COMPLETE"),
        correlation=_correlation(),
    )

    assert normalized.terminal_outcome_class == "indeterminate"
    assert normalized.reason_code == "recording_provider_evidence_event_status_conflict"


async def test_production_webhook_sequence_normalizes_end_to_end() -> None:

    sequence = [
        ("egress_started", ABSENT, None, "egress_starting", "nonterminal"),
        ("egress_updated", "EGRESS_ACTIVE", None, "egress_active", "nonterminal"),
        ("egress_updated", "EGRESS_ENDING", None, "egress_ending", "nonterminal"),
        (
            "egress_ended",
            "EGRESS_COMPLETE",
            [{"filename": "recordings/g/a/output.mp4", "size": 3_770_904}],
            "egress_complete",
            "success",
        ),
    ]

    observed = []
    for event_class, status, results, expected_status, expected_class in sequence:
        normalized = provider_service.normalize_verified_livekit_egress_event(
            event_class=event_class,
            payload=_payload(
                event_class=event_class, status=status, results=results
            ),
            correlation=_correlation(),
        )
        assert normalized.normalized_status == expected_status, event_class
        assert normalized.terminal_outcome_class == expected_class, event_class
        observed.append(normalized.normalized_status)

    # Verify that this path produces only determinate outcomes.
    assert "indeterminate" not in observed


async def test_unsupported_or_malformed_event_fails_closed() -> None:
    with pytest.raises(
        provider_service.RecordingProviderEvidenceRejected,
        match="event_class_unsupported",
    ):
        provider_service.normalize_verified_livekit_egress_event(
            event_class="room_started",
            payload={"event": "room_started"},
        )

    with pytest.raises(
        provider_service.RecordingProviderEvidenceRejected,
        match="egress_reference_missing",
    ):
        provider_service.normalize_verified_livekit_egress_event(
            event_class="egress_started",
            payload={
                "event": "egress_started",
                "egressInfo": {"status": "EGRESS_ACTIVE"},
            },
        )


class _EvidenceRepository:
    def __init__(self, *, inserted: bool = True) -> None:
        self.inserted = inserted
        self.persisted: list[dict[str, Any]] = []
        self.resolutions: list[dict[str, Any]] = []

    async def resolve_recording_evidence_correlation(self, **kwargs):
        kwargs.pop("conn")
        self.resolutions.append(kwargs)
        return {
            "provider_room_mapping_id": "mapping-1",
            "gathering_id": "gathering-1",
            "recording_id": "recording-1",
            "attempt_id": "attempt-1",
            "command_id": "command-1",
            "command_output_slot_id": "slot-1",
            "correlation_status": "correlated",
        }

    async def persist_and_enqueue_normalized_evidence(self, **kwargs):
        kwargs.pop("conn")
        self.persisted.append(kwargs)
        return {
            "inserted": self.inserted,
            "receipt": {"id": "receipt-1"},
            "queue": {"id": "queue-1"},
        }


async def test_verified_evidence_is_correlated_minimized_and_queued() -> None:
    repository = _EvidenceRepository()
    fake_pool = _FakePool()
    signed_url = "https://storage.example.test/raw.mp4?token=never-persist"
    decision = await provider_service.persist_verified_livekit_recording_evidence(
        provider_scope_hash=SCOPE_HASH,
        provider_event_id=EVENT_ID,
        payload_hash=PAYLOAD_HASH,
        event_class="egress_ended",
        payload=_payload(
            event_class="egress_ended",
            status="EGRESS_COMPLETE",
            results=[
                {
                    "filename": "recordings/gathering/attempt/output.mp4",
                    "location": signed_url,
                }
            ],
        ),
        repository=repository,
        connection_pool=fake_pool,
    )

    assert decision.status == "accepted"
    assert decision.queued is True
    persisted = repository.persisted[0]
    assert persisted["classifier_profile"] == (
        "recording_livekit_egress_evidence_profile_v1"
    )
    assert persisted["normalized_status"] == "egress_complete"
    assert persisted["terminal_outcome_class"] == "success"
    assert persisted["recording_id"] == "recording-1"
    assert persisted["command_output_slot_id"] == "slot-1"
    assert "payload" not in persisted
    assert signed_url not in str(persisted)
    assert fake_pool.connections[0].commits == 1


async def test_exact_redelivery_reuses_receipt_and_queue() -> None:
    repository = _EvidenceRepository(inserted=False)
    decision = await provider_service.persist_verified_livekit_recording_evidence(
        provider_scope_hash=SCOPE_HASH,
        provider_event_id=EVENT_ID,
        payload_hash=PAYLOAD_HASH,
        event_class="egress_started",
        payload=_payload(event_class="egress_started"),
        repository=repository,
        connection_pool=_FakePool(),
    )

    assert decision.status == "duplicate"
    assert decision.receipt_id == "receipt-1"
    assert decision.queue_id == "queue-1"


async def test_unverified_evidence_never_reaches_repository() -> None:
    repository = _EvidenceRepository()
    with pytest.raises(
        provider_service.RecordingProviderEvidenceRejected,
        match="signature_not_verified",
    ):
        await provider_service.persist_verified_livekit_recording_evidence(
            provider_scope_hash=SCOPE_HASH,
            provider_event_id=EVENT_ID,
            payload_hash=PAYLOAD_HASH,
            event_class="egress_started",
            payload=_payload(event_class="egress_started"),
            signature_status="invalid",
            repository=repository,
            connection_pool=_FakePool(),
        )

    assert repository.persisted == []


class _CommandRepository:
    def __init__(self, command: dict[str, Any] | None) -> None:
        self.command = command
        self.dispatch_events: list[dict[str, Any]] = []
        self.states: list[dict[str, Any]] = []

    async def claim_provider_command(self, **kwargs):
        kwargs.pop("conn")
        assert kwargs == {"command_id": "command-1"}
        return self.command

    async def append_provider_command_dispatch_event(self, **kwargs):
        kwargs.pop("conn")
        self.dispatch_events.append(kwargs)
        return {"id": f"event-{len(self.dispatch_events)}"}

    async def update_provider_command_state(self, **kwargs):
        kwargs.pop("conn")
        self.states.append(kwargs)
        return {"id": kwargs["command_id"], **kwargs}


class _Authority:
    def __init__(self) -> None:
        self.command_reconciliations: list[dict[str, Any]] = []
        self.evidence: list[str] = []
        self.evidence_reconciliations: list[dict[str, Any]] = []

    async def require_reconciliation_for_command(self, **kwargs):
        kwargs.pop("conn")
        self.command_reconciliations.append(kwargs)
        return {"id": "decision-command", "status": "reconciliation_required"}

    async def handle_normalized_provider_evidence(self, **kwargs):
        kwargs.pop("conn")
        self.evidence.append(kwargs["evidence_id"])
        return {"id": "decision-evidence", "status": "accepted"}

    async def require_reconciliation_for_evidence(self, **kwargs):
        kwargs.pop("conn")
        self.evidence_reconciliations.append(kwargs)
        return {"id": "decision-reconcile", "status": "reconciliation_required"}


def _command(*, command_type: str = "start") -> dict[str, Any]:
    row = {
        "command_id": "command-1",
        "command_type": command_type,
        "dispatch_attempt_id": "dispatch-1",
        "provider_room_name": "room-protected-1",
        "declared_output_locator": "recordings/gathering/attempt/output.mp4",
    }
    if command_type == "stop":
        row["provider_egress_reference"] = "EG_protected_1"
    return row


class _Transport:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.start_calls: list[dict[str, Any]] = []
        self.stop_calls: list[dict[str, Any]] = []

    async def start_recording(self, room_name: str, **kwargs):
        self.start_calls.append({"room_name": room_name, **kwargs})
        if self.error:
            raise self.error
        return SimpleNamespace(
            provider_reference_id="EG_protected_1",
            provider_status="acknowledged",
        )

    async def stop_recording(self, room_name: str, **kwargs):
        self.stop_calls.append({"room_name": room_name, **kwargs})
        if self.error:
            raise self.error
        return SimpleNamespace(
            provider_reference_id="EG_protected_1",
            provider_status="acknowledged",
        )


async def test_start_acknowledgement_records_transport_evidence_only() -> None:
    repository = _CommandRepository(_command())
    authority = _Authority()
    transport = _Transport()

    decision = await provider_service.dispatch_semantic_command(
        "command-1",
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=_FakePool(),
    )

    assert decision.status == "acknowledged"
    assert transport.start_calls == [
        {
            "room_name": "room-protected-1",
            "filepath": "recordings/gathering/attempt/output.mp4",
        }
    ]
    assert [event["event_type"] for event in repository.dispatch_events] == [
        "dispatch_started",
        "dispatch_acknowledged",
    ]
    assert repository.states[0]["command_status"] == "acknowledged"
    assert authority.command_reconciliations == []


@dataclass
class _TransportFailure(Exception):
    reason_code: str


async def test_unknown_dispatch_outcome_requires_reconciliation_without_retry() -> None:
    repository = _CommandRepository(_command())
    authority = _Authority()
    transport = _Transport(
        error=_TransportFailure("livekit_provider_unavailable")
    )

    decision = await provider_service.dispatch_semantic_command(
        "command-1",
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=_FakePool(),
    )

    assert decision.status == "reconciliation_required"
    assert repository.states[0]["command_status"] == "outcome_unknown"
    assert authority.command_reconciliations == [
        {
            "command_id": "command-1",
            "reason_code": "recording_provider_command_execution_unknown",
        }
    ]
    assert len(transport.start_calls) == 1


async def test_pre_dispatch_rejection_does_not_claim_canonical_recording_truth() -> None:
    repository = _CommandRepository(_command())
    authority = _Authority()
    transport = _Transport(error=_TransportFailure("livekit_config_missing"))

    decision = await provider_service.dispatch_semantic_command(
        "command-1",
        repository=repository,
        authority=authority,
        transport=transport,
        connection_pool=_FakePool(),
    )

    assert decision.status == "rejected"
    assert repository.states[0]["command_status"] == "rejected"
    assert authority.command_reconciliations == []


async def test_stale_command_is_not_dispatched() -> None:
    repository = _CommandRepository(None)
    transport = _Transport()

    decision = await provider_service.dispatch_semantic_command(
        "command-1",
        repository=repository,
        authority=_Authority(),
        transport=transport,
        connection_pool=_FakePool(),
    )

    assert decision.status == "stale"
    assert transport.start_calls == []
    assert transport.stop_calls == []


class _WorkerRepository:
    def __init__(self, rows: list[dict[str, Any] | None]) -> None:
        self.rows = rows
        self.updates: list[dict[str, Any]] = []

    async def claim_next_recording_evidence(self, **kwargs):
        kwargs.pop("conn")
        assert kwargs == {"provider_name": "livekit"}
        return self.rows.pop(0) if self.rows else None

    async def update_evidence_queue_state(self, **kwargs):
        kwargs.pop("conn")
        self.updates.append(kwargs)
        return kwargs


def _queue_row(*, attempts: int = 1, max_attempts: int = 3) -> dict[str, Any]:
    return {
        "queue_id": "queue-1",
        "normalized_evidence_id": "evidence-1",
        "attempts": attempts,
        "max_attempts": max_attempts,
    }


async def test_worker_hands_candidate_to_recording_authority_then_succeeds() -> None:
    repository = _WorkerRepository([_queue_row()])
    authority = _Authority()

    decision = await worker.process_next_recording_evidence(
        repository=repository,
        authority=authority,
        connection_pool=_FakePool(),
    )

    assert decision.status == "succeeded"
    assert authority.evidence == ["evidence-1"]
    assert repository.updates == [
        {
            "queue_id": "queue-1",
            "queue_status": "succeeded",
            "last_error_code": None,
            "next_attempt_at": None,
            "decision_id": "decision-evidence",
        }
    ]


class _RetryingAuthority(_Authority):
    async def handle_normalized_provider_evidence(self, **kwargs):
        kwargs.pop("conn")
        raise worker.RecordingEvidenceWorkerRetryableError(
            "recording_evidence_worker_transient_repository_failure"
        )


async def test_worker_retries_bounded_transient_failure() -> None:
    repository = _WorkerRepository([_queue_row(attempts=1, max_attempts=2)])
    authority = _RetryingAuthority()

    decision = await worker.process_next_recording_evidence(
        repository=repository,
        authority=authority,
        connection_pool=_FakePool(),
    )

    assert decision.status == "retry_wait"
    update = repository.updates[0]
    assert update["queue_status"] == "retry_wait"
    assert isinstance(update["next_attempt_at"], datetime)
    assert authority.evidence_reconciliations == []


async def test_exhausted_retry_dead_letters_and_requires_reconciliation() -> None:
    repository = _WorkerRepository([_queue_row(attempts=2, max_attempts=2)])
    authority = _RetryingAuthority()

    decision = await worker.process_next_recording_evidence(
        repository=repository,
        authority=authority,
        connection_pool=_FakePool(),
    )

    assert decision.status == "dead_lettered"
    assert authority.evidence_reconciliations == [
        {
            "evidence_id": "evidence-1",
            "reason_code": (
                "recording_evidence_worker_transient_repository_failure"
            ),
        }
    ]
    assert repository.updates[0]["queue_status"] == "dead_lettered"


async def test_worker_is_disabled_by_default() -> None:
    await worker.stop_worker()
    await worker.start_worker()
    assert worker.get_metrics()["worker_running"] is False
    assert worker.get_metrics()["explicit_enablement_required"] is True
