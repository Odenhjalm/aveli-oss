from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
import hashlib
import logging
from pathlib import PurePosixPath
import re
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

from ..config import settings
from ..db import pool
from . import livekit


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
CLASSIFIER_PROFILE = "recording_livekit_egress_evidence_profile_v1"
SUPPORTED_EVENT_CLASSES = frozenset(
    {"egress_started", "egress_updated", "egress_ended"}
)

_PINNED_STATUS_BY_NUMBER = {
    0: "egress_starting",
    1: "egress_active",
    2: "egress_ending",
    3: "egress_complete",
    4: "egress_failed",
    5: "egress_aborted",
    6: "egress_limit_reached",
}
_PINNED_STATUS_BY_PROVIDER_NAME = {
    status.upper(): status for status in _PINNED_STATUS_BY_NUMBER.values()
}
# Missing, unknown, unsupported, contradictory, and event/status-incompatible
# evidence all normalize to this.  It is the only accepted normalized status
# that is not a provider status, and it is what the schema requires; a
# provider-shaped placeholder such as `egress_status_unknown` is not an
# accepted value and would fail the whole persistence transaction closed.
_INDETERMINATE_STATUS = "indeterminate"
# The one status the provider never puts on the wire.
#
# `EGRESS_STARTING` is enum number 0 in `livekit_egress.proto`, and LiveKit
# serializes webhooks with protojson's defaults, which omit a field holding its
# zero value.  So for `egress_started` the `status` key is simply not there —
# not null, not empty, absent — while every other status survives because every
# other number is non-zero.  Absence is the value, and this is the only event
# class where we may read it that way: its own name says the egress just
# started, so the encoding rule and the event name agree independently.
#
# `egress_updated` and `egress_ended` get no entry on purpose.  Their names say
# nothing about which status they carry, so silence there is silence — it must
# stay `indeterminate` and reach reconciliation.  A missing status on
# `egress_ended` is a broken terminal webhook; reading it as "starting" would
# park the recording nonterminally instead of surfacing the fault.
_ZERO_VALUE_STATUS_BY_EVENT_CLASS = {"egress_started": "egress_starting"}
_TERMINAL_FAILURE_STATUSES = frozenset(
    {"egress_failed", "egress_aborted", "egress_limit_reached"}
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_CHECKSUM_RE = re.compile(r"^[A-Za-z0-9:+/_=-]{1,256}$")


class RecordingProviderEvidenceError(RuntimeError):
    reason_code = "recording_provider_evidence_error"

    def __init__(self, reason_code: str | None = None) -> None:
        resolved = reason_code or self.reason_code
        super().__init__(resolved)
        self.reason_code = resolved


class RecordingProviderEvidenceRejected(RecordingProviderEvidenceError):
    reason_code = "recording_provider_evidence_rejected"


class RecordingProviderCommandError(RuntimeError):
    reason_code = "recording_provider_command_error"

    def __init__(self, reason_code: str | None = None) -> None:
        resolved = reason_code or self.reason_code
        super().__init__(resolved)
        self.reason_code = resolved


class RecordingProviderCommandUnknownOutcome(RecordingProviderCommandError):
    reason_code = "recording_provider_command_outcome_unknown"


@dataclass(frozen=True, slots=True)
class RecordingEvidenceCorrelation:
    provider_room_mapping_id: str | None = None
    gathering_id: str | None = None
    recording_id: str | None = None
    attempt_id: str | None = None
    command_id: str | None = None
    segment_id: str | None = None
    command_output_slot_id: str | None = None
    correlation_status: str = "unresolved"


@dataclass(frozen=True, slots=True)
class NormalizedOutputEvidence:
    command_output_slot_id: str
    provider_object_reference: str
    provider_reported_size_bytes: int | None = None
    provider_reported_duration_units: int | None = None
    provider_reported_checksum: str | None = None
    container_hint: str | None = None
    # The bucket is Aveli's own configuration choice, not something the
    # provider reports; the egress request names it and this records it.
    storage_namespace: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedRecordingProviderEvidence:
    classifier_profile: str
    event_class: str
    normalized_status: str
    terminal_outcome_class: str
    reason_code: str
    provider_room_reference: str | None
    provider_egress_reference: str
    provider_egress_reference_hash: str
    provider_reported_at: datetime | None
    correlation: RecordingEvidenceCorrelation
    output_evidence: tuple[NormalizedOutputEvidence, ...] = ()


@dataclass(frozen=True, slots=True)
class RecordingProviderEvidencePersistenceDecision:
    status: str
    reason_code: str
    inserted: bool
    queued: bool
    receipt_id: str | None = None
    queue_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderCommandDispatchDecision:
    status: str
    reason_code: str
    command_id: str
    command_type: str | None = None
    dispatch_attempt_id: str | None = None


def _repository() -> Any:
    # Delayed import keeps this bounded adapter independently testable and
    # avoids an import cycle with the canonical Recording Authority service.
    from ..repositories import gathering_recordings

    return gathering_recordings


def _recording_authority() -> Any:
    from . import gathering_recording_service

    return gathering_recording_service


def _text(value: Any) -> str:
    return str(value or "").strip()


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _first_text(source: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = _text(source.get(key))
        if value:
            return value
    return ""


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_correlation_status(value: str) -> str:
    normalized = _text(value).lower()
    if normalized == "correlated":
        return "exact"
    if normalized in {
        "exact",
        "stale",
        "unresolved",
        "conflicting",
        "ambiguous",
        "unsupported",
    }:
        return normalized
    return "unresolved"


def _require_sha256(value: str, *, reason_code: str) -> str:
    normalized = value.strip().lower()
    if not _SHA256_RE.fullmatch(normalized):
        raise RecordingProviderEvidenceRejected(reason_code)
    return normalized


def _provider_reported_at(payload: Mapping[str, Any]) -> datetime | None:
    value = payload.get("createdAt", payload.get("created_at"))
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    try:
        return datetime.fromtimestamp(value, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _normalize_status(value: Any) -> tuple[str, bool]:
    """Provider wire status -> canonical normalized status, plus known-ness.

    Accepts only the pinned provider vocabulary: the profile's enum numbers and
    the profile's upper-case names.  Everything else — including a lower-case
    echo of a canonical value — is unknown evidence, not a status.
    """

    if isinstance(value, bool):
        return _INDETERMINATE_STATUS, False
    if isinstance(value, int):
        status = _PINNED_STATUS_BY_NUMBER.get(value)
        return (status, True) if status else (_INDETERMINATE_STATUS, False)
    if isinstance(value, str):
        status = _PINNED_STATUS_BY_PROVIDER_NAME.get(value)
        if status is not None:
            return status, True
    return _INDETERMINATE_STATUS, False


def _resolve_status(
    *, info: Mapping[str, Any], event_class: str
) -> tuple[str, bool]:

    if "status" in info:
        return _normalize_status(info.get("status"))
    pinned = _ZERO_VALUE_STATUS_BY_EVENT_CLASS.get(event_class)
    if pinned is None:
        return _INDETERMINATE_STATUS, False
    return pinned, True


def _safe_object_reference(value: Any) -> str | None:
    candidate = _text(value)
    if not candidate or len(candidate) > 1024:
        return None
    parsed = urlsplit(candidate)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    if any(ord(character) < 32 for character in candidate):
        return None
    return candidate


def _container_hint(object_reference: str) -> str | None:
    suffix = PurePosixPath(object_reference).suffix.lower().removeprefix(".")
    if not suffix or len(suffix) > 16 or not suffix.isalnum():
        return None
    return suffix


def _checksum_hint(value: Any) -> str | None:
    candidate = _text(value)
    if not candidate or not _SAFE_CHECKSUM_RE.fullmatch(candidate):
        return None
    return candidate


def _egress_info(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    info = payload.get("egressInfo", payload.get("egress_info"))
    if not isinstance(info, Mapping):
        raise RecordingProviderEvidenceRejected(
            "recording_provider_evidence_egress_info_missing"
        )
    return info


def _output_results(info: Mapping[str, Any]) -> Sequence[Any]:
    results = info.get("fileResults", info.get("file_results", ()))
    if results is None:
        return ()
    if isinstance(results, Sequence) and not isinstance(
        results, (str, bytes, bytearray)
    ):
        return results
    return ()


def _configured_storage_namespace() -> str | None:
    """The bucket the egress request was told to upload into.

    Deliberately ``None`` on the local backend: the local protected fetcher
    joins ``storage_namespace`` as a path segment beneath its configured root,
    so naming a bucket there would relocate every local source resolution.
    """

    if not settings.recording_source_uses_object_storage:
        return None
    bucket = settings.recording_source_s3_bucket.strip()
    return bucket or None


def _normalized_output(
    *,
    result: Any,
    command_output_slot_id: str | None,
) -> NormalizedOutputEvidence | None:
    if not command_output_slot_id or not isinstance(result, Mapping):
        return None
    # LiveKit's `location` may be a signed URL.  It is deliberately ignored;
    # the command-declared filename/object reference is the protected resolver
    # evidence used by later backend authorities.
    object_reference = _safe_object_reference(
        result.get("filename", result.get("file_name"))
    )
    if object_reference is None:
        return None
    return NormalizedOutputEvidence(
        command_output_slot_id=command_output_slot_id,
        provider_object_reference=object_reference,
        provider_reported_size_bytes=_safe_int(result.get("size")),
        provider_reported_duration_units=_safe_int(result.get("duration")),
        provider_reported_checksum=_checksum_hint(result.get("checksum")),
        container_hint=_container_hint(object_reference),
        storage_namespace=_configured_storage_namespace(),
    )


def _classify(
    *,
    event_class: str,
    status: str,
    status_known: bool,
    output_count: int,
    output_resolved: bool,
) -> tuple[str, str]:

    if not status_known:
        return "indeterminate", "recording_provider_evidence_status_unknown"

    if event_class == "egress_started":
        if status == "egress_starting":
            return "nonterminal", "recording_provider_evidence_starting"
        if status == "egress_active":
            return "nonterminal", "recording_provider_evidence_active_candidate"
        return "indeterminate", "recording_provider_evidence_event_status_conflict"

    if event_class == "egress_updated":
        if status == "egress_starting":
            return "nonterminal", "recording_provider_evidence_starting"
        if status == "egress_active":
            return "nonterminal", "recording_provider_evidence_active_candidate"
        if status == "egress_ending":
            return "nonterminal", "recording_provider_evidence_ending"
        return "indeterminate", "recording_provider_evidence_event_status_conflict"

    if status == "egress_complete":
        if output_count != 1 or not output_resolved:
            return (
                "indeterminate",
                "recording_provider_evidence_output_cardinality_conflict",
            )
        return (
            "success",
            "recording_provider_evidence_terminal_success_candidate",
        )
    if status in _TERMINAL_FAILURE_STATUSES:
        return (
            "failure",
            "recording_provider_evidence_terminal_failure_candidate",
        )
    return "indeterminate", "recording_provider_evidence_event_status_conflict"


def normalize_verified_livekit_egress_event(
    *,
    event_class: str,
    payload: Mapping[str, Any],
    correlation: RecordingEvidenceCorrelation | None = None,
) -> NormalizedRecordingProviderEvidence:
    normalized_event_class = _text(event_class)
    if normalized_event_class not in SUPPORTED_EVENT_CLASSES:
        raise RecordingProviderEvidenceRejected(
            "recording_provider_evidence_event_class_unsupported"
        )
    payload_event_class = _text(payload.get("event"))
    if payload_event_class and payload_event_class != normalized_event_class:
        raise RecordingProviderEvidenceRejected(
            "recording_provider_evidence_event_class_conflict"
        )

    info = _egress_info(payload)
    provider_egress_reference = _first_text(
        info, "egressId", "egress_id", "egressID"
    )
    if not provider_egress_reference:
        raise RecordingProviderEvidenceRejected(
            "recording_provider_evidence_egress_reference_missing"
        )
    provider_room_reference = _first_text(info, "roomName", "room_name") or None
    if provider_room_reference is None:
        room = _mapping(payload.get("room"))
        provider_room_reference = _first_text(room, "name") or None

    normalized_status, status_known = _resolve_status(
        info=info, event_class=normalized_event_class
    )
    resolved_correlation = correlation or RecordingEvidenceCorrelation()
    results = _output_results(info)
    normalized_outputs = tuple(
        output
        for output in (
            _normalized_output(
                result=result,
                command_output_slot_id=resolved_correlation.command_output_slot_id,
            )
            for result in results
        )
        if output is not None
    )
    terminal_outcome_class, reason_code = _classify(
        event_class=normalized_event_class,
        status=normalized_status,
        status_known=status_known,
        output_count=len(results),
        output_resolved=len(normalized_outputs) == 1,
    )
    return NormalizedRecordingProviderEvidence(
        classifier_profile=CLASSIFIER_PROFILE,
        event_class=normalized_event_class,
        normalized_status=normalized_status,
        terminal_outcome_class=terminal_outcome_class,
        reason_code=reason_code,
        provider_room_reference=provider_room_reference,
        provider_egress_reference=provider_egress_reference,
        provider_egress_reference_hash=_sha256(provider_egress_reference),
        provider_reported_at=_provider_reported_at(payload),
        correlation=resolved_correlation,
        output_evidence=normalized_outputs,
    )


def _emit_evidence_event(
    *,
    event_type: str,
    result: str,
    evidence: NormalizedRecordingProviderEvidence | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "gathering_recording_provider_evidence_%s",
        event_type,
        extra={
            "gathering_recording_provider_evidence": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "classifier_profile": CLASSIFIER_PROFILE,
                "provider_event_class": evidence.event_class if evidence else None,
                "normalized_status": evidence.normalized_status if evidence else None,
                "terminal_outcome_class": (
                    evidence.terminal_outcome_class if evidence else None
                ),
                "correlation_status": (
                    evidence.correlation.correlation_status if evidence else None
                ),
                "output_result_count": len(evidence.output_evidence) if evidence else 0,
                "reason_code": reason_code or (evidence.reason_code if evidence else None),
                "raw_payload_logged": False,
                "provider_identifier_logged": False,
                "provider_object_reference_logged": False,
                "signed_url_logged": False,
                "recording_decision": False,
                "artifact_mutation": False,
                "media_mutation": False,
                "replay_mutation": False,
            }
        },
    )


async def persist_verified_livekit_recording_evidence(
    *,
    provider_scope_hash: str,
    provider_event_id: str,
    payload_hash: str,
    event_class: str,
    payload: Mapping[str, Any],
    signature_status: str = "verified",
    correlation: RecordingEvidenceCorrelation | None = None,
    repository: Any | None = None,
    connection_pool: Any = pool,
) -> RecordingProviderEvidencePersistenceDecision:
    if signature_status != "verified":
        raise RecordingProviderEvidenceRejected(
            "recording_provider_evidence_signature_not_verified"
        )
    normalized_event_id = _text(provider_event_id)
    if not normalized_event_id:
        raise RecordingProviderEvidenceRejected(
            "recording_provider_evidence_event_identity_missing"
        )
    normalized_scope_hash = _require_sha256(
        provider_scope_hash,
        reason_code="recording_provider_evidence_scope_hash_invalid",
    )
    normalized_payload_hash = _require_sha256(
        payload_hash,
        reason_code="recording_provider_evidence_payload_hash_invalid",
    )
    preliminary_evidence = normalize_verified_livekit_egress_event(
        event_class=event_class,
        payload=payload,
        correlation=correlation,
    )
    repo = repository or _repository()

    try:
        async with connection_pool.connection() as conn:
            resolved_correlation = correlation
            if (
                resolved_correlation is None
                or resolved_correlation.correlation_status == "unresolved"
            ):
                try:
                    resolved = await repo.resolve_recording_evidence_correlation(
                        provider_name=PROVIDER_NAME,
                        provider_room_mapping_id=(
                            resolved_correlation.provider_room_mapping_id
                            if resolved_correlation
                            else None
                        ),
                        provider_egress_reference=(
                            preliminary_evidence.provider_egress_reference
                        ),
                        provider_egress_reference_hash=(
                            preliminary_evidence.provider_egress_reference_hash
                        ),
                        conn=conn,
                    )
                except Exception as exc:
                    if _text(getattr(exc, "reason_code", "")) != (
                        "recording_provider_evidence_correlation_ambiguous"
                    ):
                        raise
                    resolved = None
                    resolved_correlation = RecordingEvidenceCorrelation(
                        correlation_status="ambiguous"
                    )
                if resolved is not None:
                    resolved_row = _mapping(resolved)
                    resolved_correlation = RecordingEvidenceCorrelation(
                        provider_room_mapping_id=(
                            _first_text(resolved_row, "provider_room_mapping_id")
                            or None
                        ),
                        gathering_id=_first_text(resolved_row, "gathering_id") or None,
                        recording_id=_first_text(resolved_row, "recording_id") or None,
                        attempt_id=_first_text(resolved_row, "attempt_id") or None,
                        command_id=_first_text(resolved_row, "command_id") or None,
                        segment_id=_first_text(resolved_row, "segment_id") or None,
                        command_output_slot_id=(
                            _first_text(
                                resolved_row,
                                "command_output_slot_id",
                                "output_slot_id",
                            )
                            or None
                        ),
                        correlation_status=_canonical_correlation_status(
                            _first_text(resolved_row, "correlation_status") or "exact"
                        ),
                    )
                elif resolved_correlation is None:
                    resolved_correlation = RecordingEvidenceCorrelation(
                        correlation_status="unresolved"
                    )

            evidence = normalize_verified_livekit_egress_event(
                event_class=event_class,
                payload=payload,
                correlation=resolved_correlation,
            )
            output_evidence = [asdict(item) for item in evidence.output_evidence]
            result = await repo.persist_and_enqueue_normalized_evidence(
                provider_name=PROVIDER_NAME,
                provider_scope_hash=normalized_scope_hash,
                provider_event_id=normalized_event_id,
                payload_hash=normalized_payload_hash,
                event_class=evidence.event_class,
                signature_status="verified",
                receipt_disposition="accepted",
                classifier_profile=evidence.classifier_profile,
                normalized_status=evidence.normalized_status,
                terminal_outcome_class=evidence.terminal_outcome_class,
                provider_reported_at=evidence.provider_reported_at,
                provider_room_mapping_id=evidence.correlation.provider_room_mapping_id,
                provider_egress_reference=evidence.provider_egress_reference,
                provider_egress_reference_hash=evidence.provider_egress_reference_hash,
                command_output_slot_id=evidence.correlation.command_output_slot_id,
                gathering_id=evidence.correlation.gathering_id,
                recording_id=evidence.correlation.recording_id,
                attempt_id=evidence.correlation.attempt_id,
                command_id=evidence.correlation.command_id,
                segment_id=evidence.correlation.segment_id,
                correlation_status=_canonical_correlation_status(
                    evidence.correlation.correlation_status
                ),
                output_evidence=output_evidence,
                conn=conn,
            )
            await conn.commit()
    except Exception:
        _emit_evidence_event(
            event_type="persistence_failed",
            result="failed_closed",
            evidence=locals().get("evidence", preliminary_evidence),
            reason_code="recording_provider_evidence_persistence_failed",
        )
        raise

    inserted = bool(result.get("inserted", False))
    receipt = _mapping(result.get("receipt"))
    queue = _mapping(result.get("queue"))
    receipt_id = _first_text(receipt, "id", "receipt_id") or None
    queue_id = _first_text(queue, "id", "queue_id") or None
    queued = bool(queue_id)
    decision = RecordingProviderEvidencePersistenceDecision(
        status="accepted" if inserted else "duplicate",
        reason_code=(
            "recording_provider_evidence_accepted"
            if inserted
            else "recording_provider_evidence_duplicate"
        ),
        inserted=inserted,
        queued=queued,
        receipt_id=receipt_id,
        queue_id=queue_id,
    )
    _emit_evidence_event(
        event_type="persisted",
        result=decision.status,
        evidence=evidence,
        reason_code=decision.reason_code,
    )
    return decision


def _command_value(command: Mapping[str, Any], *keys: str) -> str:
    value = _first_text(command, *keys)
    if not value:
        raise RecordingProviderCommandError(
            "recording_provider_command_claim_incomplete"
        )
    return value


def _command_type(command: Mapping[str, Any]) -> str:
    value = _command_value(command, "command_type", "command_kind", "kind").lower()
    if value not in {"start", "stop"}:
        raise RecordingProviderCommandError(
            "recording_provider_command_type_unsupported"
        )
    return value


def _provider_error_class(exc: Exception) -> tuple[str, str]:
    reason_code = _text(getattr(exc, "reason_code", "")) or type(exc).__name__
    # These failures are proven before the provider mutation can be sent.
    if reason_code in {
        "livekit_config_missing",
        "livekit_config_invalid",
        "livekit_room_name_missing",
        "livekit_recording_reference_missing",
    }:
        return "rejected", "recording_provider_command_pre_dispatch_rejected"
    # The current transport intentionally collapses HTTP/provider failures.
    # Once dispatch started, every such result is conservatively unknown.
    return "unknown", "recording_provider_command_execution_unknown"


def _emit_command_event(
    *,
    event_type: str,
    result: str,
    command_type: str | None,
    reason_code: str,
) -> None:
    logger.info(
        "gathering_recording_provider_command_%s",
        event_type,
        extra={
            "gathering_recording_provider_command": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "command_type": command_type,
                "reason_code": reason_code,
                "provider_identifier_logged": False,
                "output_locator_logged": False,
                "authorization_logged": False,
                "canonical_recording_transition": False,
                "artifact_mutation": False,
                "media_mutation": False,
                "replay_mutation": False,
            }
        },
    )


async def _record_command_result(
    *,
    repo: Any,
    command_id: str,
    dispatch_attempt_id: str,
    command_status: str,
    dispatch_event_type: str,
    reason_code: str,
    provider_reference_id: str | None,
    provider_status: str | None,
    connection_pool: Any,
) -> None:
    async with connection_pool.connection() as conn:
        await repo.append_provider_command_dispatch_event(
            command_id=command_id,
            dispatch_attempt_id=dispatch_attempt_id,
            event_type=dispatch_event_type,
            result_status=command_status,
            reason_code=reason_code,
            provider_reference_id=provider_reference_id,
            provider_status=provider_status,
            conn=conn,
        )
        await repo.update_provider_command_state(
            command_id=command_id,
            command_status=command_status,
            provider_egress_reference=provider_reference_id,
            provider_egress_reference_hash=(
                _sha256(provider_reference_id) if provider_reference_id else None
            ),
            last_error_code=(None if command_status == "acknowledged" else reason_code),
            conn=conn,
        )
        await conn.commit()


async def dispatch_semantic_command(
    command_id: str,
    *,
    repository: Any | None = None,
    authority: Any | None = None,
    transport: Any = livekit,
    connection_pool: Any = pool,
) -> ProviderCommandDispatchDecision:
    normalized_command_id = _text(command_id)
    if not normalized_command_id:
        raise RecordingProviderCommandError("recording_provider_command_id_missing")
    repo = repository or _repository()
    recording_authority = authority or _recording_authority()

    async with connection_pool.connection() as conn:
        command = await repo.claim_provider_command(
            command_id=normalized_command_id,
            conn=conn,
        )
        if command is None:
            await conn.commit()
            _emit_command_event(
                event_type="claim_rejected",
                result="stale",
                command_type=None,
                reason_code="recording_provider_command_not_dispatchable",
            )
            return ProviderCommandDispatchDecision(
                status="stale",
                reason_code="recording_provider_command_not_dispatchable",
                command_id=normalized_command_id,
            )
        command = _mapping(command)
        claimed_id = _command_value(command, "command_id", "id")
        command_type = _command_type(command)
        dispatch_attempt_id = _command_value(
            command, "dispatch_attempt_id", "current_dispatch_attempt_id"
        )
        await repo.append_provider_command_dispatch_event(
            command_id=claimed_id,
            dispatch_attempt_id=dispatch_attempt_id,
            event_type="dispatch_started",
            result_status="dispatching",
            reason_code="recording_provider_command_dispatch_started",
            provider_reference_id=None,
            provider_status=None,
            conn=conn,
        )
        await conn.commit()

    room_name = _command_value(
        command, "provider_room_name", "provider_room_reference"
    )
    try:
        if command_type == "start":
            output_locator = _command_value(
                command,
                "declared_output_locator",
                "provider_output_locator",
                "output_filepath",
            )
            result = await transport.start_recording(
                room_name,
                filepath=output_locator,
            )
        else:
            egress_reference = _command_value(
                command,
                "provider_egress_reference",
                "provider_reference_id",
            )
            result = await transport.stop_recording(
                room_name,
                provider_reference_id=egress_reference,
            )
    except Exception as exc:
        outcome_class, reason_code = _provider_error_class(exc)
        await _record_command_result(
            repo=repo,
            command_id=claimed_id,
            dispatch_attempt_id=dispatch_attempt_id,
            command_status=(
                "rejected" if outcome_class == "rejected" else "outcome_unknown"
            ),
            dispatch_event_type=(
                "dispatch_rejected"
                if outcome_class == "rejected"
                else "dispatch_outcome_unknown"
            ),
            reason_code=reason_code,
            provider_reference_id=None,
            provider_status=None,
            connection_pool=connection_pool,
        )
        if outcome_class == "unknown":
            async with connection_pool.connection() as conn:
                await recording_authority.require_reconciliation_for_command(
                    command_id=claimed_id,
                    reason_code=reason_code,
                    conn=conn,
                )
                await conn.commit()
        _emit_command_event(
            event_type="dispatch_completed",
            result=outcome_class,
            command_type=command_type,
            reason_code=reason_code,
        )
        return ProviderCommandDispatchDecision(
            status=(
                "rejected" if outcome_class == "rejected" else "reconciliation_required"
            ),
            reason_code=reason_code,
            command_id=claimed_id,
            command_type=command_type,
            dispatch_attempt_id=dispatch_attempt_id,
        )

    provider_reference_id = _text(getattr(result, "provider_reference_id", ""))
    provider_status = _text(getattr(result, "provider_status", "")) or None
    if not provider_reference_id:
        reason_code = "recording_provider_command_ack_reference_missing"
        await _record_command_result(
            repo=repo,
            command_id=claimed_id,
            dispatch_attempt_id=dispatch_attempt_id,
            command_status="outcome_unknown",
            dispatch_event_type="dispatch_outcome_unknown",
            reason_code=reason_code,
            provider_reference_id=None,
            provider_status=provider_status,
            connection_pool=connection_pool,
        )
        async with connection_pool.connection() as conn:
            await recording_authority.require_reconciliation_for_command(
                command_id=claimed_id,
                reason_code=reason_code,
                conn=conn,
            )
            await conn.commit()
        _emit_command_event(
            event_type="dispatch_completed",
            result="unknown",
            command_type=command_type,
            reason_code=reason_code,
        )
        return ProviderCommandDispatchDecision(
            status="reconciliation_required",
            reason_code=reason_code,
            command_id=claimed_id,
            command_type=command_type,
            dispatch_attempt_id=dispatch_attempt_id,
        )

    await _record_command_result(
        repo=repo,
        command_id=claimed_id,
        dispatch_attempt_id=dispatch_attempt_id,
        command_status="acknowledged",
        dispatch_event_type="dispatch_acknowledged",
        reason_code="recording_provider_command_acknowledged",
        provider_reference_id=provider_reference_id,
        provider_status=provider_status,
        connection_pool=connection_pool,
    )
    _emit_command_event(
        event_type="dispatch_completed",
        result="acknowledged",
        command_type=command_type,
        reason_code="recording_provider_command_acknowledged",
    )
    return ProviderCommandDispatchDecision(
        status="acknowledged",
        reason_code="recording_provider_command_acknowledged",
        command_id=claimed_id,
        command_type=command_type,
        dispatch_attempt_id=dispatch_attempt_id,
    )


__all__ = [
    "CLASSIFIER_PROFILE",
    "PROVIDER_NAME",
    "SUPPORTED_EVENT_CLASSES",
    "NormalizedOutputEvidence",
    "NormalizedRecordingProviderEvidence",
    "ProviderCommandDispatchDecision",
    "RecordingEvidenceCorrelation",
    "RecordingProviderCommandError",
    "RecordingProviderCommandUnknownOutcome",
    "RecordingProviderEvidencePersistenceDecision",
    "RecordingProviderEvidenceRejected",
    "dispatch_semantic_command",
    "normalize_verified_livekit_egress_event",
    "persist_verified_livekit_recording_evidence",
]
