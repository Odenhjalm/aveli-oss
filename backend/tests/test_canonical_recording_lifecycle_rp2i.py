from __future__ import annotations

from contextlib import asynccontextmanager
import inspect
from pathlib import Path
from typing import Any

import pytest

from app.services import gathering_recording_service as service


pytestmark = pytest.mark.anyio("asyncio")

GATHERING_ID = "11111111-1111-1111-1111-111111111111"
TEACHER_ID = "22222222-2222-2222-2222-222222222222"


def accepted_availability(*, recording_absent: bool = True) -> service.RecordingAvailability:
    return service.RecordingAvailability(
        app_entry_accepted=True,
        teacher_rights_accepted=True,
        gathering_control_accepted=True,
        live_running=True,
        recording_absent=recording_absent,
        provider_capability_supported=True,
        room_mapping_current=True,
        provider_config_valid=True,
        environment_enabled=True,
        provider_name="livekit",
        room_mapping_id="room-mapping-1",
    )


class FakeRecordingRepository:
    def __init__(self) -> None:
        self.recording: dict[str, Any] | None = None
        self.attempt: dict[str, Any] | None = None
        self.command: dict[str, Any] | None = None
        self.commands: dict[str, dict[str, Any]] = {}
        self.obligation: dict[str, Any] | None = None
        self.descriptor: dict[str, Any] | None = None
        self.handoff: dict[str, Any] | None = None
        self.intents: dict[str, tuple[str, str]] = {}
        self.evidence: dict[str, dict[str, Any]] = {}
        self.evidence_queue_state: dict[str, str] = {}
        self.evidence_decisions: list[dict[str, Any]] = []
        self.created_recording_count = 0
        self.created_attempt_count = 0
        self.created_segment_count = 0
        self.created_handoff_count = 0
        self._serial = 0

    @asynccontextmanager
    async def transaction(self):
        yield self

    def _id(self, prefix: str) -> str:
        self._serial += 1
        return f"{prefix}-{self._serial}"

    def _snapshot(self) -> dict[str, Any]:
        assert self.recording is not None
        return dict(self.recording)

    def _bump(self, *, state: str | None = None) -> None:
        assert self.recording is not None
        self.recording["authority_version"] += 1
        if state is not None:
            self.recording["state"] = state

    def enqueue_evidence(
        self,
        *,
        evidence_id: str,
        classification: str,
        attempt_id: str | None = None,
        descriptor_candidate: dict[str, Any] | None = None,
    ) -> None:
        assert self.recording is not None
        self.evidence[evidence_id] = {
            "evidence_id": evidence_id,
            "gathering_id": self.recording["gathering_id"],
            "recording_id": self.recording["recording_id"],
            "attempt_id": attempt_id or self.recording["current_attempt_id"],
            "classification": classification,
            "descriptor_candidate": descriptor_candidate,
        }
        self.evidence_queue_state[evidence_id] = "queued"

    async def read_start_availability_basis(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        result = accepted_availability(recording_absent=self.recording is None)
        return {
            field: getattr(result, field)
            for field in result.__dataclass_fields__
        }

    async def get_recording_by_gathering_for_update(
        self, **kwargs: Any
    ) -> dict[str, Any] | None:
        del kwargs
        return self._snapshot() if self.recording is not None else None

    async def create_or_reuse_first_start(self, **kwargs: Any) -> dict[str, Any]:
        request_id = kwargs["request_id"]
        fingerprint = kwargs["request_fingerprint"]
        existing_intent = self.intents.get(request_id)
        if existing_intent is not None and existing_intent != ("start", fingerprint):
            raise service.GatheringRecordingConflictError(
                "recording_request_conflict"
            )
        self.intents[request_id] = ("start", fingerprint)
        inserted = self.recording is None
        if inserted:
            recording_id = self._id("recording")
            attempt_id = self._id("attempt")
            command_id = self._id("command")
            self.recording = {
                "recording_id": recording_id,
                "gathering_id": kwargs["gathering_id"],
                "state": "start_requested",
                "authority_version": 1,
                "current_attempt_id": attempt_id,
                "current_attempt_state": "created",
                "current_command_id": command_id,
                "accepted_segment_id": None,
                "closure_obligation_id": None,
                "output_descriptor_id": None,
                "completed_version": None,
                "handoff_obligation_id": None,
                "provider_reference_id": None,
            }
            self.attempt = {
                "attempt_id": attempt_id,
                "attempt_state": "created",
                "output_slot_id": kwargs["output_slot_id"],
            }
            self.command = {
                "command_id": command_id,
                "command_kind": "start",
                "command_status": "pending",
            }
            self.commands[command_id] = self.command
            self.created_recording_count += 1
            self.created_attempt_count += 1
        assert self.recording is not None
        assert self.attempt is not None
        assert self.command is not None
        return {
            "recording": self._snapshot(),
            "attempt": dict(self.attempt),
            "command": dict(self.command),
            "inserted": inserted,
        }

    async def create_retry_attempt_and_command(self, **kwargs: Any) -> dict[str, Any]:
        assert self.recording is not None
        assert self.recording["authority_version"] == kwargs["expected_version"]
        attempt_id = self._id("attempt")
        command_id = self._id("command")
        self._bump()
        self.recording.update(
            {
                "current_attempt_id": attempt_id,
                "current_attempt_state": "created",
                "current_command_id": command_id,
                "provider_reference_id": None,
            }
        )
        self.attempt = {
            "attempt_id": attempt_id,
            "attempt_state": "created",
            "output_slot_id": kwargs["output_slot_id"],
        }
        self.command = {
            "command_id": command_id,
            "command_kind": "start",
            "command_status": "pending",
        }
        self.commands[command_id] = self.command
        self.created_attempt_count += 1
        return {
            "recording": self._snapshot(),
            "attempt": dict(self.attempt),
            "command": dict(self.command),
            "inserted": True,
        }

    async def create_or_reuse_closure_obligation(
        self, **kwargs: Any
    ) -> dict[str, Any]:
        assert self.recording is not None
        if self.obligation is not None:
            return {
                "recording": self._snapshot(),
                "obligation": dict(self.obligation),
                "command": dict(self.command) if self.command else None,
                "inserted": False,
            }
        assert self.recording["authority_version"] == kwargs["expected_version"]
        obligation_id = self._id("obligation")
        self.obligation = {
            "obligation_id": obligation_id,
            "obligation_kind": kwargs["obligation_kind"],
        }
        self._bump(state=kwargs["target_state"])
        self.recording["closure_obligation_id"] = obligation_id
        if kwargs["target_state"] == "cancelled":
            self.recording["current_attempt_state"] = "cancelled_before_dispatch"
        if kwargs["create_stop_command"]:
            command_id = self._id("command")
            self.command = {
                "command_id": command_id,
                "command_kind": "stop",
                "command_status": "pending",
            }
            self.commands[command_id] = self.command
            self.recording["current_command_id"] = command_id
        return {
            "recording": self._snapshot(),
            "obligation": dict(self.obligation),
            "command": dict(self.command) if self.command else None,
            "inserted": True,
        }

    async def claim_provider_command(self, **kwargs: Any) -> dict[str, Any] | None:
        command = self.commands.get(kwargs["command_id"])
        if command is None:
            return None
        return {"recording": self._snapshot(), "command": dict(command), "claimed": True}

    async def append_provider_command_dispatch_event(self, **kwargs: Any) -> dict[str, Any]:
        return dict(kwargs)

    async def update_provider_command_state(self, **kwargs: Any) -> dict[str, Any]:
        command = self.commands[kwargs["command_id"]]
        command["command_status"] = kwargs["command_status"]
        if kwargs.get("provider_reference_id"):
            assert self.recording is not None
            self.recording["provider_reference_id"] = kwargs["provider_reference_id"]
            self.recording["current_attempt_state"] = "acknowledged"
        return {"recording": self._snapshot(), "command": dict(command)}

    async def claim_next_recording_evidence(
        self, **kwargs: Any
    ) -> dict[str, Any] | None:
        evidence_id = kwargs.get("evidence_id")
        if evidence_id is None:
            evidence_id = next(
                (
                    item_id
                    for item_id, state in self.evidence_queue_state.items()
                    if state == "queued"
                ),
                None,
            )
        if evidence_id is None or self.evidence_queue_state.get(evidence_id) != "queued":
            return None
        self.evidence_queue_state[evidence_id] = "processing"
        return {"evidence": dict(self.evidence[evidence_id])}

    async def update_evidence_queue_state(self, **kwargs: Any) -> dict[str, Any]:
        self.evidence_queue_state[kwargs["evidence_id"]] = kwargs["queue_status"]
        return dict(kwargs)

    async def append_evidence_decision(self, **kwargs: Any) -> dict[str, Any]:
        self.evidence_decisions.append(dict(kwargs))
        if kwargs.get("attempt_next_state"):
            assert self.recording is not None
            self.recording["current_attempt_state"] = kwargs["attempt_next_state"]
            if self.attempt is not None:
                self.attempt["attempt_state"] = kwargs["attempt_next_state"]
        return dict(kwargs)

    async def reserve_segment_and_activate(self, **kwargs: Any) -> dict[str, Any]:
        assert self.recording is not None
        assert self.recording["authority_version"] == kwargs["expected_version"]
        assert self.recording["accepted_segment_id"] is None
        segment_id = self._id("segment")
        self._bump(state=kwargs["next_state"])
        self.recording["accepted_segment_id"] = segment_id
        self.recording["current_attempt_state"] = "active"
        self.created_segment_count += 1
        return {"recording": self._snapshot(), "segment": {"id": segment_id}}

    async def accept_terminal_and_finalize(self, **kwargs: Any) -> dict[str, Any]:
        assert self.recording is not None
        assert self.recording["authority_version"] == kwargs["expected_version"]
        self._bump(state="finalizing")
        self.recording["current_attempt_state"] = "terminal"
        return {"recording": self._snapshot()}

    async def create_or_reuse_output_descriptor(self, **kwargs: Any) -> dict[str, Any]:
        assert self.recording is not None
        inserted = self.descriptor is None
        if inserted:
            descriptor_id = self._id("descriptor")
            self.descriptor = {
                "descriptor_id": descriptor_id,
                "candidate": kwargs["descriptor_candidate"],
            }
            self._bump()
            self.recording["output_descriptor_id"] = descriptor_id
        assert self.descriptor is not None
        return {
            "recording": self._snapshot(),
            "descriptor": dict(self.descriptor),
            "inserted": inserted,
        }

    async def complete_recording_with_handoff(self, **kwargs: Any) -> dict[str, Any]:
        assert self.recording is not None
        if self.recording["state"] == "completed":
            assert self.handoff is not None
            return {
                "recording": self._snapshot(),
                "handoff": dict(self.handoff),
                "inserted": False,
            }
        assert self.recording["authority_version"] == kwargs["expected_version"]
        self._bump(state="completed")
        self.recording["completed_version"] = self.recording["authority_version"]
        handoff_id = self._id("handoff")
        self.handoff = {"handoff_id": handoff_id}
        self.recording["handoff_obligation_id"] = handoff_id
        self.created_handoff_count += 1
        return {
            "recording": self._snapshot(),
            "handoff": dict(self.handoff),
            "inserted": True,
        }

    async def transition_recording(self, **kwargs: Any) -> dict[str, Any]:
        assert self.recording is not None
        if self.recording["state"] == kwargs["next_state"]:
            return {"recording": self._snapshot(), "inserted": False}
        assert self.recording["authority_version"] == kwargs["expected_version"]
        service.validate_recording_transition(
            self.recording["state"], kwargs["next_state"]
        )
        self._bump(state=kwargs["next_state"])
        return {"recording": self._snapshot(), "inserted": True}


@pytest.mark.parametrize(
    ("current_state", "next_state"),
    [
        (current, next_state)
        for current, next_states in service.LEGAL_TRANSITIONS.items()
        for next_state in next_states
    ],
)
async def test_exact_transition_matrix_accepts_only_ratified_edges(
    current_state: str,
    next_state: str,
) -> None:
    service.validate_recording_transition(current_state, next_state)


async def test_transition_matrix_rejects_every_unratified_edge() -> None:
    for current in service.LEGAL_RECORDING_STATES:
        for candidate in service.LEGAL_RECORDING_STATES:
            if candidate == current or candidate in service.LEGAL_TRANSITIONS[current]:
                continue
            with pytest.raises(service.GatheringRecordingTransitionError):
                service.validate_recording_transition(current, candidate)


async def test_first_start_creates_one_recording_attempt_and_command() -> None:
    repo = FakeRecordingRepository()

    result = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )

    assert result.recording is not None
    assert result.recording.state == "start_requested"
    assert result.command_id is not None
    assert repo.created_recording_count == 1
    assert repo.created_attempt_count == 1
    assert repo.created_segment_count == 0


async def test_command_acknowledgement_never_establishes_recording_truth() -> None:
    repo = FakeRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.command_id is not None

    acknowledged = await service.record_provider_command_result(
        command_id=started.command_id,
        result="acknowledged",
        provider_reference_id="protected-egress-ref",
        repository=repo,
    )

    assert acknowledged.recording is not None
    assert acknowledged.recording.state == "start_requested"
    assert acknowledged.recording.accepted_segment_id is None
    assert repo.created_handoff_count == 0


async def test_unknown_command_result_requires_reconciliation() -> None:
    repo = FakeRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.command_id is not None

    result = await service.record_provider_command_result(
        command_id=started.command_id,
        result="unknown",
        reason_code="provider_timeout_unknown",
        repository=repo,
    )

    assert result.recording is not None
    assert result.recording.state == "reconciliation_required"


async def test_active_evidence_reserves_exactly_one_segment() -> None:
    repo = FakeRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.recording is not None
    attempt_id = started.recording.current_attempt_id
    assert attempt_id is not None
    repo.enqueue_evidence(evidence_id="evidence-active-1", classification="active")
    repo.enqueue_evidence(evidence_id="evidence-active-2", classification="active")

    first = await service.handle_normalized_provider_evidence(
        "evidence-active-1", repository=repo
    )
    second = await service.handle_normalized_provider_evidence(
        "evidence-active-2", repository=repo
    )

    assert first.recording is not None and first.recording.state == "active"
    assert second.recording is not None and second.recording.state == "active"
    assert second.idempotent is True
    assert repo.created_segment_count == 1


async def test_pending_start_cancels_only_when_dispatch_never_began() -> None:
    repo = FakeRecordingRepository()
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )

    result = await service.ensure_end_live_obligation(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="end-live-1",
        repository=repo,
    )

    assert result.recording is not None
    assert result.recording.state == "cancelled"
    assert result.command_id is not None  # original Start command, never Stop
    assert repo.command is not None and repo.command["command_kind"] == "start"


async def test_pending_start_with_unknown_dispatch_reconciles() -> None:
    repo = FakeRecordingRepository()
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert repo.recording is not None
    repo.recording["current_attempt_state"] = "dispatching"

    result = await service.request_stop(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="stop-1",
        repository=repo,
    )

    assert result.recording is not None
    assert result.recording.state == "reconciliation_required"


async def test_stop_and_end_live_reuse_one_durable_obligation() -> None:
    repo = FakeRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.recording is not None
    repo.enqueue_evidence(evidence_id="active-1", classification="active")
    await service.handle_normalized_provider_evidence("active-1", repository=repo)

    stopped = await service.request_stop(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="stop-1",
        repository=repo,
    )
    ended = await service.ensure_end_live_obligation(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="end-live-1",
        repository=repo,
    )

    assert stopped.recording is not None
    assert stopped.recording.state == "stop_requested"
    assert ended.recording is not None
    assert ended.recording.state == "stop_requested"
    assert stopped.obligation_id == ended.obligation_id
    assert stopped.command_id == ended.command_id


async def test_terminal_success_requires_descriptor_and_atomic_single_handoff() -> None:
    repo = FakeRecordingRepository()
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    repo.enqueue_evidence(evidence_id="active-1", classification="active")
    await service.handle_normalized_provider_evidence("active-1", repository=repo)
    repo.enqueue_evidence(
        evidence_id="terminal-1",
        classification="terminal_success",
        descriptor_candidate={
            "provider": "livekit",
            "output_slot_id": "slot-1",
            "provider_object_reference": "protected-object-reference",
            "resolution_version": 1,
        },
    )

    result = await service.handle_normalized_provider_evidence(
        "terminal-1", repository=repo
    )
    duplicate = await service.handle_normalized_provider_evidence(
        "terminal-1", repository=repo
    )

    assert result.recording is not None
    assert result.recording.state == "completed"
    assert result.recording.output_descriptor_id is not None
    assert result.handoff_obligation_id is not None
    assert repo.created_handoff_count == 1
    assert duplicate.disposition == "evidence_already_processed"
    assert duplicate.idempotent is True


async def test_terminal_success_without_descriptor_reconciles_not_completes() -> None:
    repo = FakeRecordingRepository()
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    repo.enqueue_evidence(evidence_id="active-1", classification="active")
    await service.handle_normalized_provider_evidence("active-1", repository=repo)
    repo.enqueue_evidence(evidence_id="terminal-1", classification="terminal_success")

    result = await service.handle_normalized_provider_evidence(
        "terminal-1", repository=repo
    )

    assert result.recording is not None
    assert result.recording.state == "reconciliation_required"
    assert repo.created_handoff_count == 0


async def test_terminal_failure_after_active_passes_finalizing_and_fails() -> None:
    repo = FakeRecordingRepository()
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    repo.enqueue_evidence(evidence_id="active-1", classification="active")
    await service.handle_normalized_provider_evidence("active-1", repository=repo)
    repo.enqueue_evidence(evidence_id="failed-1", classification="terminal_failure")

    result = await service.handle_normalized_provider_evidence(
        "failed-1", repository=repo
    )

    assert result.recording is not None
    assert result.recording.state == "failed"
    assert repo.created_handoff_count == 0


async def test_pre_active_failure_enables_safe_retry_under_same_recording() -> None:
    repo = FakeRecordingRepository()
    first = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert first.recording is not None
    original_recording_id = first.recording.recording_id
    original_attempt_id = first.recording.current_attempt_id
    repo.enqueue_evidence(evidence_id="failed-1", classification="terminal_failure")
    closed = await service.handle_normalized_provider_evidence(
        "failed-1", repository=repo
    )
    assert closed.recording is not None
    assert closed.recording.state == "start_requested"
    assert repo.recording is not None
    assert repo.recording["current_attempt_state"] == "closed_never_active"

    retried = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="retry-1",
        retry=True,
        availability=accepted_availability(recording_absent=False),
        repository=repo,
    )

    assert retried.recording is not None
    assert retried.recording.recording_id == original_recording_id
    assert retried.recording.current_attempt_id != original_attempt_id
    assert repo.created_recording_count == 1
    assert repo.created_attempt_count == 2


async def test_terminal_write_once_rejects_every_later_transition() -> None:
    for terminal in service.TERMINAL_RECORDING_STATES:
        for candidate in service.LEGAL_RECORDING_STATES - {terminal}:
            with pytest.raises(
                service.GatheringRecordingTransitionError,
                match="recording_terminal_write_once",
            ):
                service.validate_recording_transition(terminal, candidate)


async def test_domain_has_no_downstream_owner_imports() -> None:
    source = inspect.getsource(service)
    lowered = source.lower()
    for forbidden in (
        "classroom_replay_service",
        "classroom_replays",
        "media_transcode_worker",
        "classroom_recording_artifacts",
    ):
        assert forbidden not in lowered
    service_path = Path(service.__file__).resolve()
    assert service_path.name == "gathering_recording_service.py"
