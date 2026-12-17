from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
import importlib
import json
from typing import Any, Literal, Protocol, cast
from uuid import uuid4

from ..db import pool


RecordingState = Literal[
    "start_requested",
    "active",
    "stop_requested",
    "finalizing",
    "reconciliation_required",
    "completed",
    "failed",
    "cancelled",
]
CommandKind = Literal["start", "stop"]
CommandResult = Literal["acknowledged", "rejected", "unknown"]
EvidenceClassification = Literal[
    "nonterminal",
    "active",
    "terminal_success",
    "terminal_failure",
    "indeterminate",
    "contradictory",
]
ClosureSource = Literal["teacher_stop", "end_live"]
# Stable fingerprint stand-in for automated closure, which has no human principal.
# It is never written to any actor column; it only keeps intent fingerprints
# deterministic when `actor_subject_id` is NULL.
_SYSTEM_ACTOR_FINGERPRINT_SUBJECT = "system:automatic_overtime_closure"


LEGAL_RECORDING_STATES = frozenset(
    {
        "start_requested",
        "active",
        "stop_requested",
        "finalizing",
        "reconciliation_required",
        "completed",
        "failed",
        "cancelled",
    }
)
TERMINAL_RECORDING_STATES = frozenset({"completed", "failed", "cancelled"})
LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "start_requested": frozenset(
        {
            "active",
            "stop_requested",
            "reconciliation_required",
            "failed",
            "cancelled",
        }
    ),
    "active": frozenset(
        {"stop_requested", "finalizing", "reconciliation_required"}
    ),
    "stop_requested": frozenset(
        {"finalizing", "reconciliation_required", "failed", "cancelled"}
    ),
    "finalizing": frozenset({"completed", "failed", "reconciliation_required"}),
    "reconciliation_required": frozenset(
        {
            "start_requested",
            "active",
            "stop_requested",
            "finalizing",
            "failed",
            "cancelled",
        }
    ),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

_PREACTIVE_CLOSED_ATTEMPT_STATES = frozenset(
    {
        "closed_never_active",
        "rejected_non_execution",
        "failed_non_execution",
        "cancelled_before_dispatch",
    }
)
_NOT_DISPATCHED_ATTEMPT_STATES = frozenset(
    {"created", "not_dispatched", "dispatch_not_claimed"}
)
_UNKNOWN_ATTEMPT_STATES = frozenset(
    {"dispatch_claimed", "dispatching", "acknowledged", "unknown", "unresolved"}
)


class GatheringRecordingError(RuntimeError):
    pass


class GatheringRecordingUnavailableError(GatheringRecordingError):
    pass


class GatheringRecordingConflictError(GatheringRecordingError):
    pass


class GatheringRecordingTransitionError(GatheringRecordingError):
    pass


class GatheringRecordingEvidenceError(GatheringRecordingError):
    pass


class GatheringRecordingRepository(Protocol):
    def transaction(self) -> Any: ...  # noqa: E704

    async def read_start_availability_basis(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def get_recording_by_gathering_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def create_or_reuse_first_start(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def create_retry_attempt_and_command(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def create_or_reuse_closure_obligation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def claim_provider_command(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def append_provider_command_dispatch_event(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def update_provider_command_state(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def claim_next_recording_evidence(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def update_evidence_queue_state(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def reopen_given_up_evidence(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def recording_evidence_is_contradicted(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def append_evidence_decision(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def reserve_segment_and_activate(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def accept_terminal_and_finalize(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def create_or_reuse_output_descriptor(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def complete_recording_with_handoff(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def transition_recording(self, **kwargs: Any) -> Any: ...  # noqa: E704


class PostgresGatheringRecordingRepository:
    """Thin adapter around the canonical repository module.

    Import is lazy so pure lifecycle tests can use an in-memory repository without
    importing or touching the database implementation.
    """

    def transaction(self) -> Any:
        return _postgres_transaction()

    def __getattr__(self, name: str) -> Any:
        module = importlib.import_module("backend.app.repositories.gathering_recordings")
        return getattr(module, name)


@asynccontextmanager
async def _postgres_transaction() -> AsyncIterator[Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            yield conn
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


@asynccontextmanager
async def _transaction_scope(
    repository: GatheringRecordingRepository,
    conn: Any | None,
) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


@dataclass(frozen=True, slots=True)
class RecordingAvailability:
    app_entry_accepted: bool
    teacher_rights_accepted: bool
    gathering_control_accepted: bool
    live_running: bool
    recording_absent: bool
    provider_capability_supported: bool
    room_mapping_current: bool
    provider_config_valid: bool
    environment_enabled: bool
    provider_name: str = "livekit"
    room_mapping_id: str | None = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "RecordingAvailability":
        return cls(
            app_entry_accepted=bool(value.get("app_entry_accepted")),
            teacher_rights_accepted=bool(value.get("teacher_rights_accepted")),
            gathering_control_accepted=bool(
                value.get("gathering_control_accepted")
            ),
            live_running=bool(value.get("live_running")),
            recording_absent=bool(value.get("recording_absent")),
            provider_capability_supported=bool(
                value.get("provider_capability_supported")
            ),
            room_mapping_current=bool(value.get("room_mapping_current")),
            provider_config_valid=bool(value.get("provider_config_valid")),
            environment_enabled=bool(value.get("environment_enabled")),
            provider_name=str(value.get("provider_name") or "livekit"),
            room_mapping_id=_optional_text(value.get("room_mapping_id")),
        )

    def require_first_start(self) -> None:
        failed = self.failed_gates(require_recording_absent=True)
        if failed:
            raise GatheringRecordingUnavailableError(
                f"recording_start_unavailable:{','.join(failed)}"
            )

    def require_retry(self) -> None:
        failed = self.failed_gates(require_recording_absent=False)
        if failed:
            raise GatheringRecordingUnavailableError(
                f"recording_retry_unavailable:{','.join(failed)}"
            )

    def failed_gates(self, *, require_recording_absent: bool) -> tuple[str, ...]:
        gates = (
            ("app_entry", self.app_entry_accepted),
            ("teacher_rights", self.teacher_rights_accepted),
            ("gathering_control", self.gathering_control_accepted),
            ("live_running", self.live_running),
            ("provider_capability", self.provider_capability_supported),
            ("room_mapping", self.room_mapping_current),
            ("provider_config", self.provider_config_valid),
            ("environment_enablement", self.environment_enabled),
        )
        failed = [name for name, accepted in gates if not accepted]
        if require_recording_absent and not self.recording_absent:
            failed.append("recording_absence")
        return tuple(failed)


@dataclass(frozen=True, slots=True)
class RecordingSnapshot:
    recording_id: str
    gathering_id: str
    state: RecordingState
    authority_version: int
    current_attempt_id: str | None = None
    current_attempt_state: str | None = None
    current_command_id: str | None = None
    accepted_segment_id: str | None = None
    closure_obligation_id: str | None = None
    output_descriptor_id: str | None = None
    completed_version: int | None = None
    handoff_obligation_id: str | None = None
    provider_reference_present: bool = False

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "RecordingSnapshot":
        state = str(
            _first(value, "state", "recording_state", "lifecycle_state") or ""
        )
        if state not in LEGAL_RECORDING_STATES:
            raise GatheringRecordingConflictError("recording_state_invalid")
        recording_id = _required_text(
            _first(value, "recording_id", "id"), "recording_identity_missing"
        )
        gathering_id = _required_text(
            value.get("gathering_id"), "recording_gathering_identity_missing"
        )
        version_value = _first(value, "authority_version", "recording_version", "version")
        try:
            authority_version = int(version_value)
        except (TypeError, ValueError) as exc:
            raise GatheringRecordingConflictError(
                "recording_authority_version_invalid"
            ) from exc
        if authority_version < 1:
            raise GatheringRecordingConflictError(
                "recording_authority_version_invalid"
            )
        completed_value = _first(
            value, "completed_version", "completed_recording_version"
        )
        completed_version = int(completed_value) if completed_value is not None else None
        provider_reference = _first(
            value,
            "provider_reference_id",
            "provider_execution_reference",
            "current_provider_reference_id",
        )
        return cls(
            recording_id=recording_id,
            gathering_id=gathering_id,
            state=cast(RecordingState, state),
            authority_version=authority_version,
            current_attempt_id=_optional_text(value.get("current_attempt_id")),
            current_attempt_state=_optional_text(
                _first(value, "current_attempt_state", "attempt_state")
            ),
            current_command_id=_optional_text(
                _first(value, "current_command_id", "provider_command_id", "command_id")
            ),
            accepted_segment_id=_optional_text(
                _first(value, "accepted_segment_id", "capture_segment_id", "segment_id")
            ),
            closure_obligation_id=_optional_text(
                _first(value, "closure_obligation_id", "stop_obligation_id")
            ),
            output_descriptor_id=_optional_text(value.get("output_descriptor_id")),
            completed_version=completed_version,
            handoff_obligation_id=_optional_text(
                _first(
                    value,
                    "handoff_obligation_id",
                    "artifact_handoff_obligation_id",
                )
            ),
            provider_reference_present=bool(provider_reference),
        )

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_RECORDING_STATES

    @property
    def attempt_not_dispatched(self) -> bool:
        return (self.current_attempt_state or "") in _NOT_DISPATCHED_ATTEMPT_STATES

    @property
    def attempt_closed_pre_active(self) -> bool:
        return (self.current_attempt_state or "") in _PREACTIVE_CLOSED_ATTEMPT_STATES

    @property
    def attempt_unknown(self) -> bool:
        return (self.current_attempt_state or "") in _UNKNOWN_ATTEMPT_STATES


@dataclass(frozen=True, slots=True)
class RecordingOperationResult:
    disposition: str
    recording: RecordingSnapshot | None
    idempotent: bool = False
    command_id: str | None = None
    obligation_id: str | None = None
    evidence_id: str | None = None
    handoff_obligation_id: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedRecordingEvidence:
    evidence_id: str
    gathering_id: str
    recording_id: str
    attempt_id: str
    classification: EvidenceClassification
    descriptor_candidate: Mapping[str, Any] | None = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "NormalizedRecordingEvidence":
        classification = str(
            _first(value, "classification", "normalized_classification") or ""
        )
        aliases = {
            "non_active": "nonterminal",
            "nonterminal": "nonterminal",
            "egress_starting": "nonterminal",
            "egress_ending": "nonterminal",
            "capture_active": "active",
            "egress_active": "active",
            "complete": "terminal_success",
            "egress_complete": "terminal_success",
            "failed": "terminal_failure",
            "egress_failed": "terminal_failure",
            "egress_aborted": "terminal_failure",
            "egress_limit_reached": "terminal_failure",
            "unknown": "indeterminate",
            "unsupported": "indeterminate",
        }
        classification = aliases.get(classification, classification)
        if classification not in {
            "nonterminal",
            "active",
            "terminal_success",
            "terminal_failure",
            "indeterminate",
            "contradictory",
        }:
            raise GatheringRecordingEvidenceError(
                "recording_evidence_classification_invalid"
            )
        descriptor = _first(value, "descriptor_candidate", "output_descriptor")
        if descriptor is not None and not isinstance(descriptor, Mapping):
            raise GatheringRecordingEvidenceError(
                "recording_output_descriptor_candidate_invalid"
            )
        return cls(
            evidence_id=_required_text(
                _first(value, "evidence_id", "id"),
                "recording_evidence_identity_missing",
            ),
            gathering_id=_required_text(
                value.get("gathering_id"), "recording_evidence_gathering_missing"
            ),
            recording_id=_required_text(
                value.get("recording_id"), "recording_evidence_recording_missing"
            ),
            attempt_id=_required_text(
                value.get("attempt_id"), "recording_evidence_attempt_missing"
            ),
            classification=cast(EvidenceClassification, classification),
            descriptor_candidate=cast(Mapping[str, Any] | None, descriptor),
        )


def validate_recording_transition(
    current_state: str,
    next_state: str,
) -> None:
    if current_state not in LEGAL_RECORDING_STATES:
        raise GatheringRecordingTransitionError("recording_current_state_invalid")
    if next_state not in LEGAL_RECORDING_STATES:
        raise GatheringRecordingTransitionError("recording_next_state_invalid")
    if current_state == next_state:
        return
    if current_state in TERMINAL_RECORDING_STATES:
        raise GatheringRecordingTransitionError("recording_terminal_write_once")
    if next_state not in LEGAL_TRANSITIONS[current_state]:
        raise GatheringRecordingTransitionError("recording_transition_illegal")


def safe_retry_allowed(recording: RecordingSnapshot) -> bool:
    return (
        recording.state == "start_requested"
        and recording.current_attempt_id is not None
        and recording.attempt_closed_pre_active
        and recording.accepted_segment_id is None
        and recording.closure_obligation_id is None
        and recording.output_descriptor_id is None
    )


def _repository(
    repository: GatheringRecordingRepository | None,
) -> GatheringRecordingRepository:
    return repository or PostgresGatheringRecordingRepository()


async def _availability(
    *,
    repository: GatheringRecordingRepository,
    gathering_id: str,
    actor_subject_id: str,
    conn: Any,
    supplied: RecordingAvailability | None,
) -> RecordingAvailability:
    if supplied is not None:
        return supplied
    row = await repository.read_start_availability_basis(
        gathering_id=gathering_id,
        actor_subject_id=actor_subject_id,
        conn=conn,
    )
    if not isinstance(row, Mapping):
        raise GatheringRecordingUnavailableError(
            "recording_availability_basis_missing"
        )
    return RecordingAvailability.from_mapping(row)


async def request_start(
    *,
    gathering_id: str,
    actor_subject_id: str,
    request_id: str,
    request_fingerprint: str | None = None,
    retry: bool = False,
    availability: RecordingAvailability | None = None,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    gathering_id = _required_text(gathering_id, "recording_gathering_missing")
    actor_subject_id = _required_text(
        actor_subject_id, "recording_actor_subject_missing"
    )
    request_id = _required_text(request_id, "recording_request_identity_missing")
    fingerprint = request_fingerprint or _intent_fingerprint(
        action="retry_start" if retry else "start",
        gathering_id=gathering_id,
        actor_subject_id=actor_subject_id,
    )

    async with _transaction_scope(repo, conn) as active_conn:
        existing_row = await repo.get_recording_by_gathering_for_update(
            gathering_id=gathering_id,
            conn=active_conn,
        )
        existing = (
            RecordingSnapshot.from_mapping(existing_row)
            if isinstance(existing_row, Mapping)
            else None
        )

        if retry:
            if existing is None or not safe_retry_allowed(existing):
                raise GatheringRecordingTransitionError(
                    "recording_retry_not_safe"
                )
            basis = await _availability(
                repository=repo,
                gathering_id=gathering_id,
                actor_subject_id=actor_subject_id,
                conn=active_conn,
                supplied=availability,
            )
            basis.require_retry()
            result = await repo.create_retry_attempt_and_command(
                recording_id=existing.recording_id,
                expected_version=existing.authority_version,
                actor_subject_id=actor_subject_id,
                request_id=request_id,
                request_fingerprint=fingerprint,
                provider_name=basis.provider_name,
                room_mapping_id=basis.room_mapping_id,
                output_slot_id=str(uuid4()),
                conn=active_conn,
            )
            snapshot = _snapshot_from_result(result)
            return RecordingOperationResult(
                disposition="retry_start_requested",
                recording=snapshot,
                idempotent=not bool(_result_value(result, "inserted", True)),
                command_id=_entity_id(result, "command"),
            )

        if existing is not None and existing.state not in {
            "start_requested",
            "active",
        }:
            raise GatheringRecordingTransitionError(
                "recording_start_after_closure_forbidden"
            )

        if existing is None:
            basis = await _availability(
                repository=repo,
                gathering_id=gathering_id,
                actor_subject_id=actor_subject_id,
                conn=active_conn,
                supplied=availability,
            )
            basis.require_first_start()
        else:
            # Exact/repeated Start observes the existing Recording. It must not
            # re-run the first-Start absence predicate or create another attempt.
            basis = availability or RecordingAvailability(
                app_entry_accepted=True,
                teacher_rights_accepted=True,
                gathering_control_accepted=True,
                live_running=True,
                recording_absent=False,
                provider_capability_supported=True,
                room_mapping_current=True,
                provider_config_valid=True,
                environment_enabled=True,
            )

        result = await repo.create_or_reuse_first_start(
            gathering_id=gathering_id,
            actor_subject_id=actor_subject_id,
            request_id=request_id,
            request_fingerprint=fingerprint,
            provider_name=basis.provider_name,
            room_mapping_id=basis.room_mapping_id,
            output_slot_id=str(uuid4()),
            conn=active_conn,
        )
        snapshot = _snapshot_from_result(result)
        if snapshot.state not in {"start_requested", "active"}:
            raise GatheringRecordingConflictError(
                "recording_start_idempotency_conflict"
            )
        inserted = bool(_result_value(result, "inserted", existing is None))
        return RecordingOperationResult(
            disposition="start_requested" if inserted else "start_reused",
            recording=snapshot,
            idempotent=not inserted,
            command_id=_entity_id(result, "command") or snapshot.current_command_id,
        )


async def request_stop(
    *,
    gathering_id: str,
    actor_subject_id: str | None,
    request_id: str,
    source: ClosureSource = "teacher_stop",
    request_fingerprint: str | None = None,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    gathering_id = _required_text(gathering_id, "recording_gathering_missing")
    if actor_subject_id is None:
        # Automated closure has no human principal. The closure-obligation actor
        # column is nullable by design, so the machine action is recorded without
        # attributing it to a person. Only the automated `end_live` source may
        # omit the actor; every human-initiated source still requires one.
        if source != "end_live":
            raise GatheringRecordingTransitionError(
                "recording_actor_subject_missing"
            )
    else:
        actor_subject_id = _required_text(
            actor_subject_id, "recording_actor_subject_missing"
        )
    request_id = _required_text(request_id, "recording_request_identity_missing")
    fingerprint = request_fingerprint or _intent_fingerprint(
        action=source,
        gathering_id=gathering_id,
        actor_subject_id=actor_subject_id or _SYSTEM_ACTOR_FINGERPRINT_SUBJECT,
    )

    async with _transaction_scope(repo, conn) as active_conn:
        row = await repo.get_recording_by_gathering_for_update(
            gathering_id=gathering_id,
            conn=active_conn,
        )
        if not isinstance(row, Mapping):
            if source == "end_live":
                return RecordingOperationResult(
                    disposition="no_recording",
                    recording=None,
                    idempotent=True,
                )
            raise GatheringRecordingTransitionError("recording_stop_without_recording")
        recording = RecordingSnapshot.from_mapping(row)

        if recording.is_terminal or recording.state == "finalizing":
            return RecordingOperationResult(
                disposition="closure_already_satisfied",
                recording=recording,
                idempotent=True,
                obligation_id=recording.closure_obligation_id,
            )

        if recording.state == "stop_requested":
            result = await _create_closure_obligation(
                repository=repo,
                recording=recording,
                actor_subject_id=actor_subject_id,
                request_id=request_id,
                request_fingerprint=fingerprint,
                source=source,
                target_state="stop_requested",
                create_stop_command=True,
                conn=active_conn,
            )
            return _closure_result(result, "stop_reused", idempotent=True)

        if recording.state == "reconciliation_required":
            result = await _create_closure_obligation(
                repository=repo,
                recording=recording,
                actor_subject_id=actor_subject_id,
                request_id=request_id,
                request_fingerprint=fingerprint,
                source=source,
                target_state="reconciliation_required",
                create_stop_command=False,
                conn=active_conn,
            )
            return _closure_result(
                result, "reconciliation_obligation_reused", idempotent=True
            )

        if recording.state == "start_requested":
            if recording.attempt_not_dispatched:
                result = await _create_closure_obligation(
                    repository=repo,
                    recording=recording,
                    actor_subject_id=actor_subject_id,
                    request_id=request_id,
                    request_fingerprint=fingerprint,
                    source=source,
                    target_state="cancelled",
                    create_stop_command=False,
                    conn=active_conn,
                )
                return _closure_result(result, "pending_start_cancelled")
            if recording.provider_reference_present:
                result = await _create_closure_obligation(
                    repository=repo,
                    recording=recording,
                    actor_subject_id=actor_subject_id,
                    request_id=request_id,
                    request_fingerprint=fingerprint,
                    source=source,
                    target_state="stop_requested",
                    create_stop_command=True,
                    conn=active_conn,
                )
                return _closure_result(result, "stop_requested")
            result = await _create_closure_obligation(
                repository=repo,
                recording=recording,
                actor_subject_id=actor_subject_id,
                request_id=request_id,
                request_fingerprint=fingerprint,
                source=source,
                target_state="reconciliation_required",
                create_stop_command=False,
                conn=active_conn,
            )
            return _closure_result(result, "reconciliation_required")

        if recording.state == "active":
            result = await _create_closure_obligation(
                repository=repo,
                recording=recording,
                actor_subject_id=actor_subject_id,
                request_id=request_id,
                request_fingerprint=fingerprint,
                source=source,
                target_state="stop_requested",
                create_stop_command=True,
                conn=active_conn,
            )
            return _closure_result(result, "stop_requested")

        raise GatheringRecordingTransitionError("recording_stop_transition_illegal")


async def ensure_end_live_obligation(
    *,
    gathering_id: str,
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str | None = None,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    return await request_stop(
        gathering_id=gathering_id,
        actor_subject_id=actor_subject_id,
        request_id=request_id,
        source="end_live",
        request_fingerprint=request_fingerprint,
        repository=repository,
        conn=conn,
    )


async def claim_provider_command_for_dispatch(
    *,
    command_id: str,
    expected_recording_version: int,
    live_running: bool,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> Mapping[str, Any] | None:
    repo = _repository(repository)
    command_id = _required_text(command_id, "recording_command_identity_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        result = await repo.claim_provider_command(
            command_id=command_id,
            expected_recording_version=expected_recording_version,
            live_running=live_running,
            conn=active_conn,
        )
        if result is None:
            return None
        if not isinstance(result, Mapping):
            raise GatheringRecordingConflictError("recording_command_claim_invalid")
        command = _mapping_from_result(result, "command") or result
        kind = str(_first(command, "command_kind", "kind") or "")
        recording_row = _mapping_from_result(result, "recording")
        if recording_row is not None:
            recording = RecordingSnapshot.from_mapping(recording_row)
            if kind == "start":
                if (
                    not live_running
                    or recording.state != "start_requested"
                    or recording.closure_obligation_id is not None
                ):
                    raise GatheringRecordingConflictError(
                        "recording_start_dispatch_stale"
                    )
            elif kind == "stop" and recording.state != "stop_requested":
                raise GatheringRecordingConflictError("recording_stop_dispatch_stale")
        return result


async def record_provider_command_result(
    *,
    command_id: str,
    result: CommandResult,
    reason_code: str | None = None,
    provider_reference_id: str | None = None,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    command_id = _required_text(command_id, "recording_command_identity_missing")
    if result not in {"acknowledged", "rejected", "unknown"}:
        raise GatheringRecordingConflictError("recording_command_result_invalid")
    async with _transaction_scope(repo, conn) as active_conn:
        updated = await repo.update_provider_command_state(
            command_id=command_id,
            command_status=result,
            provider_reference_id=provider_reference_id,
            reason_code=reason_code,
            conn=active_conn,
        )
        recording = _snapshot_from_result(updated)
        if result == "unknown":
            return await require_reconciliation_for_command(
                command_id=command_id,
                reason_code=reason_code or "provider_command_outcome_unknown",
                repository=repo,
                conn=active_conn,
                command_result=updated,
            )
        return RecordingOperationResult(
            disposition=f"command_{result}",
            recording=recording,
            command_id=command_id,
        )


async def require_reconciliation_for_command(
    *,
    command_id: str,
    reason_code: str,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
    command_result: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    command_id = _required_text(command_id, "recording_command_identity_missing")
    reason_code = _required_text(reason_code, "recording_reconciliation_reason_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        result = command_result
        if result is None:
            result = await repo.update_provider_command_state(
                command_id=command_id,
                command_status="unknown",
                provider_reference_id=None,
                reason_code=reason_code,
                conn=active_conn,
            )
        recording = _snapshot_from_result(result)
        if recording.is_terminal:
            return RecordingOperationResult(
                disposition="terminal_recording_unchanged",
                recording=recording,
                idempotent=True,
                command_id=command_id,
            )
        if recording.state != "reconciliation_required":
            validate_recording_transition(recording.state, "reconciliation_required")
            transitioned = await repo.transition_recording(
                recording_id=recording.recording_id,
                expected_version=recording.authority_version,
                next_state="reconciliation_required",
                reason_code=reason_code,
                conn=active_conn,
            )
            recording = _snapshot_from_result(transitioned)
        return RecordingOperationResult(
            disposition="reconciliation_required",
            recording=recording,
            command_id=command_id,
        )


async def handle_normalized_provider_evidence(
    evidence_id: str,
    *,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    evidence_id = _required_text(evidence_id, "recording_evidence_identity_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        claimed = await repo.claim_next_recording_evidence(
            evidence_id=evidence_id,
            conn=active_conn,
        )
        if claimed is None:
            return RecordingOperationResult(
                disposition="evidence_already_processed",
                recording=None,
                idempotent=True,
                evidence_id=evidence_id,
            )
        if not isinstance(claimed, Mapping):
            raise GatheringRecordingEvidenceError("recording_evidence_claim_invalid")
        evidence_row = _mapping_from_result(claimed, "evidence") or claimed
        evidence = NormalizedRecordingEvidence.from_mapping(evidence_row)
        recording_row = await repo.get_recording_by_gathering_for_update(
            gathering_id=evidence.gathering_id,
            conn=active_conn,
        )
        if not isinstance(recording_row, Mapping):
            await _reject_evidence(
                repository=repo,
                evidence=evidence,
                reason_code="recording_evidence_parent_missing",
                queue_state="dead_lettered",
                conn=active_conn,
            )
            raise GatheringRecordingEvidenceError("recording_evidence_parent_missing")
        recording = RecordingSnapshot.from_mapping(recording_row)
        if recording.recording_id != evidence.recording_id:
            await _reject_evidence(
                repository=repo,
                evidence=evidence,
                reason_code="recording_evidence_recording_mismatch",
                queue_state="dead_lettered",
                conn=active_conn,
            )
            raise GatheringRecordingEvidenceError(
                "recording_evidence_recording_mismatch"
            )
        if recording.current_attempt_id != evidence.attempt_id:
            await _reject_evidence(
                repository=repo,
                evidence=evidence,
                reason_code="recording_evidence_stale_attempt",
                queue_state="succeeded",
                conn=active_conn,
            )
            return RecordingOperationResult(
                disposition="stale_evidence_rejected",
                recording=recording,
                idempotent=True,
                evidence_id=evidence.evidence_id,
            )
        if recording.is_terminal:
            await _reject_evidence(
                repository=repo,
                evidence=evidence,
                reason_code="recording_terminal_write_once",
                queue_state="succeeded",
                conn=active_conn,
            )
            return RecordingOperationResult(
                disposition="terminal_evidence_ignored",
                recording=recording,
                idempotent=True,
                evidence_id=evidence.evidence_id,
            )

        if evidence.classification in {"indeterminate", "contradictory"}:
            return await _reconcile_evidence(
                repository=repo,
                recording=recording,
                evidence=evidence,
                reason_code=(
                    "recording_evidence_contradictory"
                    if evidence.classification == "contradictory"
                    else "recording_evidence_indeterminate"
                ),
                conn=active_conn,
            )
        if evidence.classification == "nonterminal":
            await _reject_evidence(
                repository=repo,
                evidence=evidence,
                reason_code="recording_evidence_nonterminal_observed",
                queue_state="succeeded",
                conn=active_conn,
            )
            return RecordingOperationResult(
                disposition="nonterminal_evidence_observed",
                recording=recording,
                evidence_id=evidence.evidence_id,
            )
        if evidence.classification == "active":
            return await _accept_active_evidence(
                repository=repo,
                recording=recording,
                evidence=evidence,
                conn=active_conn,
            )
        if evidence.classification == "terminal_success":
            return await _accept_terminal_success(
                repository=repo,
                recording=recording,
                evidence=evidence,
                conn=active_conn,
            )
        return await _accept_terminal_failure(
            repository=repo,
            recording=recording,
            evidence=evidence,
            conn=active_conn,
        )


async def judge_evidence_again(
    evidence_id: str,
    *,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    """Judge evidence the worker gave up once more, when an operator asks for it.

    The receipt, the judge and the rules are the same, so this helps when what was
    in the way is gone.  It chooses between no contradicting reports.  Evidence
    that still cannot be used is refused with the reason, and a caller who brought
    the connection rolls back.
    """

    repo = _repository(repository)
    evidence_id = _required_text(evidence_id, "recording_evidence_identity_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        reopened = await repo.reopen_given_up_evidence(
            evidence_id=evidence_id, conn=active_conn
        )
        if reopened is None:
            raise GatheringRecordingConflictError("recording_evidence_not_given_up")
        result = await handle_normalized_provider_evidence(
            evidence_id, repository=repo, conn=active_conn
        )
        if result.disposition == "held":
            raise GatheringRecordingConflictError("recording_evidence_start_missing")
        if result.disposition == "reconciliation_required":
            raise GatheringRecordingConflictError("recording_evidence_still_unclear")
        return result


async def require_reconciliation_for_evidence(
    evidence_id: str,
    reason_code: str,
    *,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    evidence_id = _required_text(evidence_id, "recording_evidence_identity_missing")
    reason_code = _required_text(reason_code, "recording_reconciliation_reason_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        claimed = await repo.claim_next_recording_evidence(
            evidence_id=evidence_id,
            conn=active_conn,
        )
        if claimed is None:
            return RecordingOperationResult(
                disposition="evidence_already_processed",
                recording=None,
                idempotent=True,
                evidence_id=evidence_id,
            )
        evidence_row = _mapping_from_result(claimed, "evidence") or claimed
        if not isinstance(evidence_row, Mapping):
            raise GatheringRecordingEvidenceError("recording_evidence_claim_invalid")
        evidence = NormalizedRecordingEvidence.from_mapping(evidence_row)
        recording_row = await repo.get_recording_by_gathering_for_update(
            gathering_id=evidence.gathering_id,
            conn=active_conn,
        )
        if not isinstance(recording_row, Mapping):
            raise GatheringRecordingEvidenceError("recording_evidence_parent_missing")
        recording = RecordingSnapshot.from_mapping(recording_row)
        return await _reconcile_evidence(
            repository=repo,
            recording=recording,
            evidence=evidence,
            reason_code=reason_code,
            conn=active_conn,
        )


async def fail_recording(
    *,
    gathering_id: str,
    reason_code: str,
    retry_exhausted_or_inapplicable: bool,
    repository: GatheringRecordingRepository | None = None,
    conn: Any | None = None,
) -> RecordingOperationResult:
    repo = _repository(repository)
    async with _transaction_scope(repo, conn) as active_conn:
        row = await repo.get_recording_by_gathering_for_update(
            gathering_id=gathering_id,
            conn=active_conn,
        )
        if not isinstance(row, Mapping):
            raise GatheringRecordingTransitionError("recording_not_found")
        recording = RecordingSnapshot.from_mapping(row)
        if recording.is_terminal:
            return RecordingOperationResult(
                disposition="terminal_recording_unchanged",
                recording=recording,
                idempotent=True,
            )
        if recording.accepted_segment_id is not None:
            if recording.state != "finalizing":
                raise GatheringRecordingTransitionError(
                    "recording_failure_requires_finalizing"
                )
        elif not (
            recording.attempt_closed_pre_active and retry_exhausted_or_inapplicable
        ):
            raise GatheringRecordingTransitionError(
                "recording_failure_not_proven"
            )
        validate_recording_transition(recording.state, "failed")
        result = await repo.transition_recording(
            recording_id=recording.recording_id,
            expected_version=recording.authority_version,
            next_state="failed",
            reason_code=reason_code,
            conn=active_conn,
        )
        return RecordingOperationResult(
            disposition="failed",
            recording=_snapshot_from_result(result),
        )


async def _create_closure_obligation(
    *,
    repository: GatheringRecordingRepository,
    recording: RecordingSnapshot,
    # None for automated closure: `gathering_recording_closure_obligations`
    # .requested_by_subject_id is nullable, so the machine action is recorded
    # without crediting a person. (The NOT NULL actor lives on
    # `gathering_recording_attempts`, which only the start path writes.)
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str,
    source: ClosureSource,
    target_state: RecordingState,
    create_stop_command: bool,
    conn: Any,
) -> Any:
    validate_recording_transition(recording.state, target_state)
    return await repository.create_or_reuse_closure_obligation(
        recording_id=recording.recording_id,
        expected_version=recording.authority_version,
        attempt_id=recording.current_attempt_id,
        obligation_kind=(
            "end_live_stop"
            if source == "end_live" and target_state == "stop_requested"
            else "end_live_reconciliation"
            if source == "end_live" and target_state == "reconciliation_required"
            else "pending_start_cancellation"
            if target_state == "cancelled"
            else "teacher_stop"
        ),
        target_state=target_state,
        create_stop_command=create_stop_command,
        request_id=request_id,
        request_fingerprint=request_fingerprint,
        actor_subject_id=actor_subject_id,
        conn=conn,
    )


async def _accept_active_evidence(
    *,
    repository: GatheringRecordingRepository,
    recording: RecordingSnapshot,
    evidence: NormalizedRecordingEvidence,
    conn: Any,
) -> RecordingOperationResult:
    if recording.accepted_segment_id is not None:
        if recording.state not in {"active", "stop_requested"}:
            return await _reconcile_evidence(
                repository=repository,
                recording=recording,
                evidence=evidence,
                reason_code="recording_duplicate_segment_conflict",
                conn=conn,
            )
        await _accept_evidence_decision(
            repository=repository,
            recording=recording,
            evidence=evidence,
            decision_status="duplicate",
            reason_code="recording_active_evidence_duplicate",
            conn=conn,
        )
        return RecordingOperationResult(
            disposition="active_evidence_reused",
            recording=recording,
            idempotent=True,
            evidence_id=evidence.evidence_id,
        )
    if recording.state not in {
        "start_requested",
        "stop_requested",
        "reconciliation_required",
    }:
        return await _reconcile_evidence(
            repository=repository,
            recording=recording,
            evidence=evidence,
            reason_code="recording_active_evidence_state_conflict",
            conn=conn,
        )
    next_state: RecordingState = (
        "stop_requested"
        if recording.closure_obligation_id is not None
        or recording.state == "stop_requested"
        else "active"
    )
    validate_recording_transition(recording.state, next_state)
    result = await repository.reserve_segment_and_activate(
        recording_id=recording.recording_id,
        expected_version=recording.authority_version,
        attempt_id=evidence.attempt_id,
        evidence_id=evidence.evidence_id,
        next_state=next_state,
        conn=conn,
    )
    snapshot = _snapshot_from_result(result)
    await _accept_evidence_decision(
        repository=repository,
        recording=snapshot,
        evidence=evidence,
        decision_status="accepted",
        reason_code="recording_active_evidence_accepted",
        conn=conn,
    )
    return RecordingOperationResult(
        disposition="active" if next_state == "active" else "stop_requested",
        recording=snapshot,
        evidence_id=evidence.evidence_id,
    )


async def _accept_terminal_success(
    *,
    repository: GatheringRecordingRepository,
    recording: RecordingSnapshot,
    evidence: NormalizedRecordingEvidence,
    conn: Any,
) -> RecordingOperationResult:
    if recording.accepted_segment_id is None:
        return RecordingOperationResult(
            disposition="held",
            recording=recording,
            evidence_id=evidence.evidence_id,
        )
    if evidence.descriptor_candidate is None:
        return await _reconcile_evidence(
            repository=repository,
            recording=recording,
            evidence=evidence,
            reason_code="recording_terminal_descriptor_missing",
            conn=conn,
        )
    if recording.state == "reconciliation_required":
        # A stop call that got no answer leaves the Recording here, and so does a
        # fault of our own.  Proof that the capture ended well settles that.  It
        # does not settle a report that says something else.
        settled = not await repository.recording_evidence_is_contradicted(
            recording_id=recording.recording_id,
            evidence_id=evidence.evidence_id,
            conn=conn,
        )
    else:
        settled = recording.state in {"active", "stop_requested", "finalizing"}
    if not settled:
        return await _reconcile_evidence(
            repository=repository,
            recording=recording,
            evidence=evidence,
            reason_code="recording_terminal_success_state_conflict",
            conn=conn,
        )
    current = recording
    if current.state != "finalizing":
        validate_recording_transition(current.state, "finalizing")
        finalized = await repository.accept_terminal_and_finalize(
            recording_id=current.recording_id,
            expected_version=current.authority_version,
            attempt_id=evidence.attempt_id,
            segment_id=current.accepted_segment_id,
            evidence_id=evidence.evidence_id,
            terminal_success=True,
            conn=conn,
        )
        current = _snapshot_from_result(finalized)
    descriptor_result = await repository.create_or_reuse_output_descriptor(
        recording_id=current.recording_id,
        expected_version=current.authority_version,
        attempt_id=evidence.attempt_id,
        segment_id=current.accepted_segment_id,
        terminal_evidence_id=evidence.evidence_id,
        descriptor_candidate=dict(evidence.descriptor_candidate),
        conn=conn,
    )
    current = _snapshot_from_result(descriptor_result)
    descriptor_id = current.output_descriptor_id or _entity_id(
        descriptor_result, "descriptor"
    )
    if descriptor_id is None:
        raise GatheringRecordingConflictError(
            "recording_output_descriptor_persistence_failed"
        )
    completed = await repository.complete_recording_with_handoff(
        recording_id=current.recording_id,
        expected_version=current.authority_version,
        attempt_id=evidence.attempt_id,
        segment_id=current.accepted_segment_id,
        terminal_evidence_id=evidence.evidence_id,
        output_descriptor_id=descriptor_id,
        conn=conn,
    )
    snapshot = _snapshot_from_result(completed)
    if snapshot.state != "completed" or snapshot.handoff_obligation_id is None:
        raise GatheringRecordingConflictError(
            "recording_completion_handoff_atomicity_failed"
        )
    await _accept_evidence_decision(
        repository=repository,
        recording=snapshot,
        evidence=evidence,
        decision_status="accepted",
        reason_code="recording_terminal_success_accepted",
        conn=conn,
    )
    return RecordingOperationResult(
        disposition="completed",
        recording=snapshot,
        evidence_id=evidence.evidence_id,
        handoff_obligation_id=snapshot.handoff_obligation_id,
    )


async def _accept_terminal_failure(
    *,
    repository: GatheringRecordingRepository,
    recording: RecordingSnapshot,
    evidence: NormalizedRecordingEvidence,
    conn: Any,
) -> RecordingOperationResult:
    if recording.accepted_segment_id is None:
        if recording.closure_obligation_id is not None:
            target: RecordingState = "cancelled"
            validate_recording_transition(recording.state, target)
            transitioned = await repository.transition_recording(
                recording_id=recording.recording_id,
                expected_version=recording.authority_version,
                next_state=target,
                reason_code="recording_pre_active_terminal_after_cancellation",
                conn=conn,
            )
            snapshot = _snapshot_from_result(transitioned)
            await _accept_evidence_decision(
                repository=repository,
                recording=snapshot,
                evidence=evidence,
                decision_status="accepted",
                reason_code="recording_pre_active_cancellation_proven",
                conn=conn,
            )
            return RecordingOperationResult(
                disposition="cancelled",
                recording=snapshot,
                evidence_id=evidence.evidence_id,
            )
        # A proven pre-active failure closes this attempt but does not invent an
        # exhausted retry policy. The Recording remains start_requested and may
        # expose a separately authorized safe Retry.
        await _accept_evidence_decision(
            repository=repository,
            recording=recording,
            evidence=evidence,
            decision_status="accepted",
            reason_code="recording_pre_active_attempt_closed",
            attempt_next_state="closed_never_active",
            conn=conn,
        )
        await repository.update_evidence_queue_state(
            evidence_id=evidence.evidence_id,
            queue_status="succeeded",
            reason_code="recording_pre_active_attempt_closed",
            conn=conn,
        )
        return RecordingOperationResult(
            disposition="pre_active_attempt_closed",
            recording=recording,
            evidence_id=evidence.evidence_id,
        )
    if recording.state not in {"active", "stop_requested", "finalizing"}:
        return await _reconcile_evidence(
            repository=repository,
            recording=recording,
            evidence=evidence,
            reason_code="recording_terminal_failure_state_conflict",
            conn=conn,
        )
    current = recording
    if current.state != "finalizing":
        finalized = await repository.accept_terminal_and_finalize(
            recording_id=current.recording_id,
            expected_version=current.authority_version,
            attempt_id=evidence.attempt_id,
            segment_id=current.accepted_segment_id,
            evidence_id=evidence.evidence_id,
            terminal_success=False,
            conn=conn,
        )
        current = _snapshot_from_result(finalized)
    validate_recording_transition(current.state, "failed")
    failed = await repository.transition_recording(
        recording_id=current.recording_id,
        expected_version=current.authority_version,
        next_state="failed",
        reason_code="recording_terminal_failure_accepted",
        conn=conn,
    )
    snapshot = _snapshot_from_result(failed)
    await _accept_evidence_decision(
        repository=repository,
        recording=snapshot,
        evidence=evidence,
        decision_status="accepted",
        reason_code="recording_terminal_failure_accepted",
        conn=conn,
    )
    return RecordingOperationResult(
        disposition="failed",
        recording=snapshot,
        evidence_id=evidence.evidence_id,
    )


async def _reconcile_evidence(
    *,
    repository: GatheringRecordingRepository,
    recording: RecordingSnapshot,
    evidence: NormalizedRecordingEvidence,
    reason_code: str,
    conn: Any,
) -> RecordingOperationResult:
    if recording.is_terminal:
        await _reject_evidence(
            repository=repository,
            evidence=evidence,
            reason_code="recording_terminal_write_once",
            queue_state="succeeded",
            conn=conn,
        )
        return RecordingOperationResult(
            disposition="terminal_recording_unchanged",
            recording=recording,
            idempotent=True,
            evidence_id=evidence.evidence_id,
        )
    current = recording
    if current.state != "reconciliation_required":
        validate_recording_transition(current.state, "reconciliation_required")
        transitioned = await repository.transition_recording(
            recording_id=current.recording_id,
            expected_version=current.authority_version,
            next_state="reconciliation_required",
            reason_code=reason_code,
            conn=conn,
        )
        current = _snapshot_from_result(transitioned)
    await _accept_evidence_decision(
        repository=repository,
        recording=current,
        evidence=evidence,
        decision_status="reconciliation_required",
        reason_code=reason_code,
        conn=conn,
    )
    await repository.update_evidence_queue_state(
        evidence_id=evidence.evidence_id,
        queue_status="reconciliation_required",
        reason_code=reason_code,
        conn=conn,
    )
    return RecordingOperationResult(
        disposition="reconciliation_required",
        recording=current,
        evidence_id=evidence.evidence_id,
    )


async def _accept_evidence_decision(
    *,
    repository: GatheringRecordingRepository,
    recording: RecordingSnapshot,
    evidence: NormalizedRecordingEvidence,
    decision_status: str,
    reason_code: str,
    attempt_next_state: str | None = None,
    conn: Any,
) -> None:
    await repository.append_evidence_decision(
        evidence_id=evidence.evidence_id,
        recording_id=recording.recording_id,
        attempt_id=evidence.attempt_id,
        decision_status=decision_status,
        reason_code=reason_code,
        recording_version=recording.authority_version,
        attempt_next_state=attempt_next_state,
        conn=conn,
    )
    if decision_status != "reconciliation_required":
        await repository.update_evidence_queue_state(
            evidence_id=evidence.evidence_id,
            queue_status="succeeded",
            reason_code=reason_code,
            conn=conn,
        )


async def _reject_evidence(
    *,
    repository: GatheringRecordingRepository,
    evidence: NormalizedRecordingEvidence,
    reason_code: str,
    queue_state: str,
    conn: Any,
) -> None:
    await repository.append_evidence_decision(
        evidence_id=evidence.evidence_id,
        recording_id=evidence.recording_id,
        attempt_id=evidence.attempt_id,
        decision_status="rejected",
        reason_code=reason_code,
        recording_version=None,
        conn=conn,
    )
    await repository.update_evidence_queue_state(
        evidence_id=evidence.evidence_id,
        queue_status=queue_state,
        reason_code=reason_code,
        conn=conn,
    )


def _closure_result(
    result: Any,
    disposition: str,
    *,
    idempotent: bool = False,
) -> RecordingOperationResult:
    snapshot = _snapshot_from_result(result)
    return RecordingOperationResult(
        disposition=disposition,
        recording=snapshot,
        idempotent=idempotent or not bool(_result_value(result, "inserted", True)),
        command_id=_entity_id(result, "command") or snapshot.current_command_id,
        obligation_id=_entity_id(result, "obligation")
        or snapshot.closure_obligation_id,
    )


def _snapshot_from_result(result: Any) -> RecordingSnapshot:
    if not isinstance(result, Mapping):
        raise GatheringRecordingConflictError("recording_repository_result_invalid")
    row = _mapping_from_result(result, "recording") or result
    return RecordingSnapshot.from_mapping(row)


def _mapping_from_result(
    result: Mapping[str, Any],
    key: str,
) -> Mapping[str, Any] | None:
    value = result.get(key)
    return value if isinstance(value, Mapping) else None


def _entity_id(result: Any, key: str) -> str | None:
    if not isinstance(result, Mapping):
        return None
    entity = result.get(key)
    if isinstance(entity, Mapping):
        return _optional_text(_first(entity, f"{key}_id", "id"))
    return _optional_text(result.get(f"{key}_id"))


def _result_value(result: Any, key: str, default: Any) -> Any:
    if not isinstance(result, Mapping):
        return default
    return result.get(key, default)


def _first(value: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in value:
            return value[key]
    return None


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _required_text(value: Any, reason_code: str) -> str:
    normalized = _optional_text(value)
    if normalized is None:
        raise GatheringRecordingConflictError(reason_code)
    return normalized


def _intent_fingerprint(
    *,
    action: str,
    gathering_id: str,
    actor_subject_id: str,
) -> str:
    encoded = json.dumps(
        {
            "action": action,
            "actor_subject_id": actor_subject_id,
            "gathering_id": gathering_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "CommandResult",
    "EvidenceClassification",
    "GatheringRecordingConflictError",
    "GatheringRecordingError",
    "GatheringRecordingEvidenceError",
    "GatheringRecordingRepository",
    "GatheringRecordingTransitionError",
    "GatheringRecordingUnavailableError",
    "LEGAL_RECORDING_STATES",
    "LEGAL_TRANSITIONS",
    "NormalizedRecordingEvidence",
    "PostgresGatheringRecordingRepository",
    "RecordingAvailability",
    "RecordingOperationResult",
    "RecordingSnapshot",
    "RecordingState",
    "TERMINAL_RECORDING_STATES",
    "claim_provider_command_for_dispatch",
    "ensure_end_live_obligation",
    "fail_recording",
    "handle_normalized_provider_evidence",
    "record_provider_command_result",
    "request_start",
    "request_stop",
    "require_reconciliation_for_command",
    "require_reconciliation_for_evidence",
    "safe_retry_allowed",
    "validate_recording_transition",
]
