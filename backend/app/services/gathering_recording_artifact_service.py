from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
import importlib
import json
from typing import Any, Literal, Protocol, cast

from ..db import pool


ArtifactState = Literal[
    "validation_pending",
    "validation_rejected",
    "review_pending",
    "review_rejected",
    "moderation_pending",
    "moderation_rejected",
    "retention_pending",
    "retained_only",
    "promotion_ready",
    "reconciliation_required",
    "deleted",
]
ValidationOutcome = Literal[
    "accepted", "retryable", "rejected", "reconciliation_required"
]
PolicyDecision = Literal[
    "accepted", "rejected", "not_required", "reconciliation_required"
]


ARTIFACT_POLICY_VERSION = "recording_artifact_operational_policy_v1"
RETAINED_DISPOSITION = "retained_until_authorized_deletion"

LEGAL_ARTIFACT_STATES = frozenset(
    {
        "validation_pending",
        "validation_rejected",
        "review_pending",
        "review_rejected",
        "moderation_pending",
        "moderation_rejected",
        "retention_pending",
        "retained_only",
        "promotion_ready",
        "reconciliation_required",
        "deleted",
    }
)
PENDING_ARTIFACT_STATES = frozenset(
    {
        "validation_pending",
        "review_pending",
        "moderation_pending",
        "retention_pending",
    }
)
REJECTED_ARTIFACT_STATES = frozenset(
    {"validation_rejected", "review_rejected", "moderation_rejected"}
)
LEGAL_ARTIFACT_TRANSITIONS: dict[str, frozenset[str]] = {
    "validation_pending": frozenset(
        {"review_pending", "validation_rejected", "reconciliation_required", "deleted"}
    ),
    "validation_rejected": frozenset({"retained_only", "deleted"}),
    "review_pending": frozenset(
        {
            "moderation_pending",
            "review_rejected",
            "retained_only",
            "reconciliation_required",
            "deleted",
        }
    ),
    "review_rejected": frozenset({"retained_only", "deleted"}),
    "moderation_pending": frozenset(
        {
            "retention_pending",
            "moderation_rejected",
            "retained_only",
            "reconciliation_required",
            "deleted",
        }
    ),
    "moderation_rejected": frozenset({"retained_only", "deleted"}),
    "retention_pending": frozenset(
        {"promotion_ready", "retained_only", "reconciliation_required", "deleted"}
    ),
    "retained_only": frozenset({"deleted"}),
    "promotion_ready": frozenset({"deleted"}),
    "reconciliation_required": frozenset(
        PENDING_ARTIFACT_STATES
        | REJECTED_ARTIFACT_STATES
        | {"retained_only", "deleted"}
    ),
    "deleted": frozenset(),
}


class GatheringRecordingArtifactError(RuntimeError):
    pass


class ArtifactIntakeRejectedError(GatheringRecordingArtifactError):
    pass


class ArtifactConflictError(GatheringRecordingArtifactError):
    pass


class ArtifactTransitionError(GatheringRecordingArtifactError):
    pass


class ArtifactPolicyError(GatheringRecordingArtifactError):
    pass


class ArtifactDeletionBlockedError(GatheringRecordingArtifactError):
    pass


class GatheringRecordingArtifactRepository(Protocol):
    def transaction(self) -> Any: ...  # noqa: E704

    async def load_handoff_intake_basis_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_rejected_intake(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def accept_or_reuse_intake(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def get_artifact_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_validation_result(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_policy_gate_result(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_retention_result(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def require_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def resolve_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def delete_artifact_with_cleanup(self, **kwargs: Any) -> Any: ...  # noqa: E704


class PostgresGatheringRecordingArtifactRepository:
    def transaction(self) -> Any:
        return _postgres_transaction()

    def __getattr__(self, name: str) -> Any:
        module = importlib.import_module(
            "app.repositories.gathering_recording_artifacts"
        )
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
    repository: GatheringRecordingArtifactRepository,
    conn: Any | None,
) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


@dataclass(frozen=True, slots=True)
class ArtifactSnapshot:
    artifact_id: str
    gathering_id: str
    recording_id: str
    completed_recording_version: int
    handoff_id: str
    attempt_id: str
    segment_id: str
    output_descriptor_id: str
    state: ArtifactState
    authority_version: int
    validation_decision: str | None = None
    validation_decision_fingerprint: str | None = None
    review_decision: str | None = None
    review_decision_fingerprint: str | None = None
    moderation_decision: str | None = None
    moderation_decision_fingerprint: str | None = None
    retention_disposition: str | None = None
    retention_decision_fingerprint: str | None = None
    last_proven_pending_state: str | None = None
    completed_version: int | None = None
    promotion_request_id: str | None = None
    deletion_decision_fingerprint: str | None = None
    reconciliation_decision_outcome: str | None = None
    reconciliation_request_fingerprint: str | None = None
    reconciliation_evidence_fingerprint: str | None = None
    reconciliation_resulting_state: str | None = None
    deleted: bool = False

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ArtifactSnapshot":
        state = str(_first(value, "state", "lifecycle_state") or "")
        if state not in LEGAL_ARTIFACT_STATES:
            raise ArtifactConflictError("artifact_state_invalid")
        try:
            authority_version = int(value.get("authority_version"))
            completed_recording_version = int(value.get("completed_recording_version"))
        except (TypeError, ValueError) as exc:
            raise ArtifactConflictError("artifact_version_invalid") from exc
        if authority_version < 1 or completed_recording_version < 1:
            raise ArtifactConflictError("artifact_version_invalid")
        completed_value = value.get("completed_version")
        completed_version = int(completed_value) if completed_value is not None else None
        return cls(
            artifact_id=_required_text(
                _first(value, "artifact_id", "id"), "artifact_identity_missing"
            ),
            gathering_id=_required_text(
                value.get("gathering_id"), "artifact_gathering_missing"
            ),
            recording_id=_required_text(
                value.get("recording_id"), "artifact_recording_missing"
            ),
            completed_recording_version=completed_recording_version,
            handoff_id=_required_text(value.get("handoff_id"), "artifact_handoff_missing"),
            attempt_id=_required_text(value.get("attempt_id"), "artifact_attempt_missing"),
            segment_id=_required_text(value.get("segment_id"), "artifact_segment_missing"),
            output_descriptor_id=_required_text(
                value.get("output_descriptor_id"), "artifact_descriptor_missing"
            ),
            state=cast(ArtifactState, state),
            authority_version=authority_version,
            validation_decision=_optional_text(value.get("validation_decision")),
            validation_decision_fingerprint=_optional_text(
                value.get("validation_decision_fingerprint")
            ),
            review_decision=_optional_text(value.get("review_decision")),
            review_decision_fingerprint=_optional_text(
                value.get("review_decision_fingerprint")
            ),
            moderation_decision=_optional_text(value.get("moderation_decision")),
            moderation_decision_fingerprint=_optional_text(
                value.get("moderation_decision_fingerprint")
            ),
            retention_disposition=_optional_text(value.get("retention_disposition")),
            retention_decision_fingerprint=_optional_text(
                value.get("retention_decision_fingerprint")
            ),
            last_proven_pending_state=_optional_text(
                value.get("last_proven_pending_state")
            ),
            completed_version=completed_version,
            promotion_request_id=_optional_text(value.get("promotion_request_id")),
            deletion_decision_fingerprint=_optional_text(
                value.get("deletion_decision_fingerprint")
            ),
            reconciliation_decision_outcome=_optional_text(
                value.get("reconciliation_decision_outcome")
            ),
            reconciliation_request_fingerprint=_optional_text(
                value.get("reconciliation_request_fingerprint")
            ),
            reconciliation_evidence_fingerprint=_optional_text(
                value.get("reconciliation_evidence_fingerprint")
            ),
            reconciliation_resulting_state=_optional_text(
                value.get("reconciliation_resulting_state")
            ),
            deleted=state == "deleted" or value.get("deleted_at") is not None,
        )


@dataclass(frozen=True, slots=True)
class ArtifactOperationResult:
    disposition: str
    artifact: ArtifactSnapshot | None
    idempotent: bool = False
    intake_id: str | None = None
    promotion_request_id: str | None = None
    cleanup_obligation_id: str | None = None


@dataclass(frozen=True, slots=True)
class SourceValidationEvidence:
    evidence_fingerprint: str
    source_identity_hash: str | None
    source_version_hash: str | None
    resolution_policy_version: str
    capability_profile: str
    resolution: str
    object_exists: bool | None
    readable: bool | None
    byte_count: int | None
    source_stable: bool | None
    checksum_algorithm: str
    checksum_digest: str
    integrity_method: str
    checksum_status: str
    tool_build_fingerprint: str
    container_status: str
    container_name: str
    primary_video_stream_count: int | None
    primary_video_codec: str
    audio_codecs: tuple[str, ...]
    audio_stream_count: int | None
    streams_decodable: bool | None
    duration_status: str
    container_duration_ms: int | None
    primary_video_duration_ms: int | None
    capability: str
    decode_complete: bool | None
    decode_eof_result: str
    descriptor_resolution_result: str
    existence_result: str
    readability_result: str
    non_empty_result: str
    stability_result: str
    integrity_result: str
    container_result: str
    duration_result: str
    usability_result: str
    declared_validation_outcome: str | None
    execution_status: str
    policy_version: str = ARTIFACT_POLICY_VERSION

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "SourceValidationEvidence":
        byte_count_value = value.get("byte_count")
        stream_count_value = value.get("primary_video_stream_count")
        audio_stream_count_value = value.get("audio_stream_count")
        container_duration_value = value.get("container_duration_ms")
        video_duration_value = value.get("primary_video_duration_ms")
        try:
            byte_count = int(byte_count_value) if byte_count_value is not None else None
            stream_count = (
                int(stream_count_value) if stream_count_value is not None else None
            )
            audio_stream_count = (
                int(audio_stream_count_value)
                if audio_stream_count_value is not None
                else None
            )
            container_duration_ms = (
                int(container_duration_value)
                if container_duration_value is not None
                else None
            )
            primary_video_duration_ms = (
                int(video_duration_value) if video_duration_value is not None else None
            )
        except (TypeError, ValueError) as exc:
            raise ArtifactPolicyError("artifact_validation_evidence_invalid") from exc
        audio_codecs_value = value.get("audio_codecs", ())
        if not isinstance(audio_codecs_value, (list, tuple)):
            raise ArtifactPolicyError("artifact_validation_audio_codecs_invalid")
        execution_status = str(value.get("execution_status") or "unknown")
        unknown_result = (
            "retryable"
            if execution_status in {"transient_failure", "retryable"}
            else "reconciliation_required"
        )
        resolution = str(value.get("resolution") or "unknown")
        object_exists = _optional_bool(value.get("object_exists"))
        readable = _optional_bool(value.get("readable"))
        source_stable = _optional_bool(value.get("source_stable"))
        checksum_status = str(value.get("checksum_status") or "unknown")
        container_status = str(value.get("container_status") or "unknown")
        streams_decodable = _optional_bool(value.get("streams_decodable"))
        duration_status = str(value.get("duration_status") or "unknown")
        decode_complete = _optional_bool(value.get("decode_complete"))
        decode_eof_result = str(
            value.get("decode_eof_result")
            or ("accepted" if decode_complete is True else unknown_result)
        )
        capability = str(value.get("capability") or "unknown")
        return cls(
            evidence_fingerprint=_required_text(
                value.get("evidence_fingerprint"),
                "artifact_validation_evidence_fingerprint_missing",
            ),
            source_identity_hash=_optional_text(value.get("source_identity_hash")),
            source_version_hash=_optional_text(value.get("source_version_hash")),
            resolution_policy_version=_required_text(
                value.get("resolution_policy_version"),
                "artifact_validation_resolution_policy_version_missing",
            ),
            capability_profile=str(
                value.get("capability_profile")
                or "recording_replay_video_source_capability_v1"
            ),
            resolution=resolution,
            object_exists=object_exists,
            readable=readable,
            byte_count=byte_count,
            source_stable=source_stable,
            checksum_algorithm=str(value.get("checksum_algorithm") or "unknown"),
            checksum_digest=str(value.get("checksum_digest") or ""),
            integrity_method=str(value.get("integrity_method") or "unknown"),
            checksum_status=checksum_status,
            tool_build_fingerprint=_required_text(
                value.get("tool_build_fingerprint"),
                "artifact_validation_tool_build_fingerprint_missing",
            ),
            container_status=container_status,
            container_name=str(value.get("container_name") or "unknown"),
            primary_video_stream_count=stream_count,
            primary_video_codec=str(value.get("primary_video_codec") or "unknown"),
            audio_codecs=tuple(str(item) for item in audio_codecs_value),
            audio_stream_count=audio_stream_count,
            streams_decodable=streams_decodable,
            duration_status=duration_status,
            container_duration_ms=container_duration_ms,
            primary_video_duration_ms=primary_video_duration_ms,
            capability=capability,
            decode_complete=decode_complete,
            decode_eof_result=decode_eof_result,
            descriptor_resolution_result=str(
                value.get("descriptor_resolution_result")
                or (
                    "accepted"
                    if resolution == "resolved"
                    else "rejected"
                    if resolution in {"missing", "deleted"}
                    else unknown_result
                )
            ),
            existence_result=str(
                value.get("existence_result")
                or _fallback_bool_result(object_exists, unknown_result)
            ),
            readability_result=str(
                value.get("readability_result")
                or _fallback_bool_result(readable, unknown_result)
            ),
            non_empty_result=str(
                value.get("non_empty_result")
                or (
                    unknown_result
                    if byte_count is None
                    else "accepted"
                    if byte_count > 0
                    else "rejected"
                )
            ),
            stability_result=str(
                value.get("stability_result")
                or (
                    "accepted"
                    if source_stable is True
                    else "reconciliation_required"
                    if source_stable is False
                    else unknown_result
                )
            ),
            integrity_result=str(
                value.get("integrity_result")
                or (
                    "accepted"
                    if checksum_status == "verified"
                    else "rejected"
                    if checksum_status == "mismatch"
                    else unknown_result
                )
            ),
            container_result=str(
                value.get("container_result")
                or (
                    "accepted"
                    if container_status == "detected"
                    else "rejected"
                    if container_status in {"malformed", "encrypted", "unsupported"}
                    else unknown_result
                )
            ),
            duration_result=str(
                value.get("duration_result")
                or (
                    "accepted"
                    if duration_status == "valid"
                    else "rejected"
                    if duration_status == "invalid"
                    else unknown_result
                )
            ),
            usability_result=str(
                value.get("usability_result")
                or (
                    "accepted"
                    if streams_decodable is True
                    and decode_eof_result == "accepted"
                    and stream_count == 1
                    and audio_stream_count is not None
                    and audio_stream_count == len(audio_codecs_value)
                    and capability in {"supported_direct", "supported_transcode"}
                    else "rejected"
                    if decode_eof_result == "rejected"
                    or capability == "unsupported"
                    or (stream_count is not None and stream_count != 1)
                    or (
                        audio_stream_count is not None
                        and audio_stream_count != len(audio_codecs_value)
                    )
                    else unknown_result
                )
            ),
            declared_validation_outcome=_optional_text(
                value.get("validation_outcome")
            ),
            execution_status=execution_status,
            policy_version=str(value.get("policy_version") or ARTIFACT_POLICY_VERSION),
        )

    def classify(self) -> ValidationOutcome:
        if self.policy_version != ARTIFACT_POLICY_VERSION:
            return "reconciliation_required"
        if self.capability_profile != "recording_replay_video_source_capability_v1":
            return "reconciliation_required"
        check_results = (
            self.descriptor_resolution_result,
            self.existence_result,
            self.readability_result,
            self.non_empty_result,
            self.stability_result,
            self.integrity_result,
            self.container_result,
            self.duration_result,
            self.decode_eof_result,
            self.usability_result,
        )
        if any(item not in {"accepted", "rejected", "retryable", "reconciliation_required"} for item in check_results):
            return "reconciliation_required"
        if "rejected" in check_results:
            derived: ValidationOutcome = "rejected"
        elif "reconciliation_required" in check_results:
            derived = "reconciliation_required"
        elif "retryable" in check_results or self.execution_status in {
            "transient_failure",
            "retryable",
        }:
            derived = "retryable"
        else:
            derived = "accepted"

        accepted = (
            self.execution_status == "complete"
            and self.resolution == "resolved"
            and self.object_exists is True
            and self.readable is True
            and self.byte_count is not None
            and self.byte_count > 0
            and self.source_stable is True
            and _is_sha256(self.source_identity_hash)
            and _is_sha256(self.source_version_hash)
            and self.checksum_algorithm == "sha256"
            and self.integrity_method
            in {"trusted_sha256_match", "second_complete_read_match"}
            and _is_sha256(self.checksum_digest)
            and self.checksum_status == "verified"
            and self.container_status == "detected"
            and self.container_name not in {"", "unknown"}
            and self.primary_video_stream_count == 1
            and self.primary_video_codec not in {"", "unknown"}
            and self.audio_stream_count is not None
            and self.audio_stream_count >= 0
            and self.audio_stream_count == len(self.audio_codecs)
            and self.streams_decodable is True
            and self.duration_status == "valid"
            and self._durations_coherent()
            and self.capability in {"supported_direct", "supported_transcode"}
            and self.decode_complete is True
        )
        if derived == "accepted" and not accepted:
            derived = "reconciliation_required"
        if (
            self.declared_validation_outcome is not None
            and self.declared_validation_outcome != derived
        ):
            return "reconciliation_required"
        return derived

    def protected_evidence(self) -> dict[str, Any]:
        # This mapping is written only to protected Artifact evidence storage.
        # It must never be copied to lifecycle observability or frontend output.
        return {
            "source_identity_fingerprint": self.source_identity_hash,
            "source_version_fingerprint": self.source_version_hash,
            "resolution_policy_version": self.resolution_policy_version,
            "capability_profile": self.capability_profile,
            "toolchain_version": self.tool_build_fingerprint,
            "descriptor_resolution_result": self.descriptor_resolution_result,
            "existence_result": self.existence_result,
            "readability_result": self.readability_result,
            "non_empty_result": self.non_empty_result,
            "stability_result": self.stability_result,
            "byte_count": self.byte_count,
            "checksum_algorithm": self.checksum_algorithm,
            "checksum_digest": self.checksum_digest,
            "integrity_method": self.integrity_method,
            "integrity_result": self.integrity_result,
            "container_result": self.container_result,
            "container_name": self.container_name,
            "video_stream_count": self.primary_video_stream_count,
            "primary_video_codec": self.primary_video_codec,
            "audio_stream_count": self.audio_stream_count,
            "audio_codecs": list(self.audio_codecs),
            "duration_result": self.duration_result,
            "duration_ms": (
                self.primary_video_duration_ms or self.container_duration_ms
            ),
            "container_duration_ms": self.container_duration_ms,
            "primary_video_duration_ms": self.primary_video_duration_ms,
            "capability_result": self.capability,
            "decode_eof_result": self.decode_eof_result,
            "usability_result": self.usability_result,
        }

    def _durations_coherent(self) -> bool:
        durations = [
            value
            for value in (self.container_duration_ms, self.primary_video_duration_ms)
            if value is not None
        ]
        if not durations or any(value <= 0 for value in durations):
            return False
        if len(durations) == 1:
            return True
        longer = max(durations)
        return abs(durations[0] - durations[1]) <= max(2000, longer * 0.02)

    def _unknown_result(self) -> str:
        return (
            "retryable"
            if self.execution_status in {"transient_failure", "retryable"}
            else "reconciliation_required"
        )

    def _boolean_result(self, value: bool | None) -> str:
        if value is True:
            return "accepted"
        if value is False:
            return "rejected"
        return self._unknown_result()

    def _resolution_result(self) -> str:
        if self.resolution == "resolved":
            return "accepted"
        if self.resolution in {"missing", "deleted"}:
            return "rejected"
        return self._unknown_result()

    def _integrity_result(self) -> str:
        if self.checksum_status == "verified":
            return "accepted"
        if self.checksum_status == "mismatch":
            return "rejected"
        return self._unknown_result()

    def _container_result(self) -> str:
        if self.container_status == "detected":
            return "accepted"
        if self.container_status in {"malformed", "encrypted", "unsupported"}:
            return "rejected"
        return self._unknown_result()

    def _duration_result(self) -> str:
        if self.duration_status == "valid":
            return "accepted"
        if self.duration_status == "invalid":
            return "rejected"
        return self._unknown_result()

    def _usability_result(self) -> str:
        if (
            self.streams_decodable is True
            and self.decode_eof_result == "accepted"
            and self.capability in {"supported_direct", "supported_transcode"}
        ):
            return "accepted"
        if (
            self.decode_eof_result == "rejected"
            or self.capability == "unsupported"
        ):
            return "rejected"
        return self._unknown_result()

    def safe_summary(self) -> dict[str, Any]:
        return {
            "resolution_class": self.resolution,
            "existence_check": "accepted" if self.object_exists else "not_accepted",
            "readability_check": "accepted" if self.readable else "not_accepted",
            "integrity_check": self.checksum_status,
            "container_check": self.container_status,
            "duration_check": self.duration_status,
            "capability_class": self.capability,
            "execution_status": self.execution_status,
        }


def validate_artifact_transition(current_state: str, next_state: str) -> None:
    if current_state not in LEGAL_ARTIFACT_STATES:
        raise ArtifactTransitionError("artifact_current_state_invalid")
    if next_state not in LEGAL_ARTIFACT_STATES:
        raise ArtifactTransitionError("artifact_next_state_invalid")
    if current_state == next_state:
        return
    if next_state not in LEGAL_ARTIFACT_TRANSITIONS[current_state]:
        raise ArtifactTransitionError("artifact_transition_illegal")


def _repository(
    repository: GatheringRecordingArtifactRepository | None,
) -> GatheringRecordingArtifactRepository:
    return repository or PostgresGatheringRecordingArtifactRepository()


async def accept_recording_handoff(
    *,
    handoff_id: str,
    request_id: str,
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    handoff_id = _required_text(handoff_id, "artifact_handoff_identity_missing")
    request_id = _required_text(request_id, "artifact_intake_request_identity_missing")
    deferred_error: GatheringRecordingArtifactError | None = None
    operation_result: ArtifactOperationResult | None = None
    async with _transaction_scope(repo, conn) as active_conn:
        basis = await repo.load_handoff_intake_basis_for_update(
            handoff_id=handoff_id, conn=active_conn
        )
        if not isinstance(basis, Mapping):
            await repo.record_rejected_intake(
                handoff_id=handoff_id,
                request_id=request_id,
                request_fingerprint=_fingerprint({"handoff_id": handoff_id}),
                reason_code="artifact_handoff_not_found",
                conn=active_conn,
            )
            deferred_error = ArtifactIntakeRejectedError("artifact_handoff_not_found")
        else:
            try:
                lineage = _validated_intake_lineage(basis)
            except ArtifactIntakeRejectedError as exc:
                await repo.record_rejected_intake(
                    handoff_id=handoff_id,
                    request_id=request_id,
                    request_fingerprint=_fingerprint(_safe_intake_basis(basis)),
                    reason_code=str(exc),
                    conn=active_conn,
                )
                deferred_error = exc
            else:
                request_fingerprint = _fingerprint(lineage)
                result = await repo.accept_or_reuse_intake(
                    **lineage,
                    request_id=request_id,
                    request_fingerprint=request_fingerprint,
                    policy_version=ARTIFACT_POLICY_VERSION,
                    conn=active_conn,
                )
                if not isinstance(result, Mapping):
                    raise ArtifactConflictError("artifact_intake_result_invalid")
                if bool(result.get("conflict")):
                    deferred_error = ArtifactConflictError("artifact_intake_conflict")
                else:
                    artifact = _snapshot_from_result(result)
                    if artifact.state not in {
                        "validation_pending",
                        "reconciliation_required",
                    } and not bool(result.get("idempotent")):
                        raise ArtifactConflictError("artifact_intake_state_conflict")
                    inserted = bool(result.get("inserted"))
                    operation_result = ArtifactOperationResult(
                        disposition=(
                            "artifact_created" if inserted else "artifact_reused"
                        ),
                        artifact=artifact,
                        idempotent=not inserted,
                        intake_id=_entity_id(result, "intake"),
                        promotion_request_id=artifact.promotion_request_id,
                    )
    # Owned transactions commit the durable rejection/conflict evidence before
    # the caller observes failure. With a supplied connection, the caller owns
    # commit/rollback and must catch the authority error if evidence is retained.
    if deferred_error is not None:
        raise deferred_error
    if operation_result is None:
        raise ArtifactConflictError("artifact_intake_result_missing")
    return operation_result


async def record_source_validation(
    *,
    artifact_id: str,
    work_obligation_id: str,
    work_claim_token: str,
    evidence: SourceValidationEvidence | Mapping[str, Any],
    reason_code: str = "artifact_source_validation_evaluated",
    retry_at: datetime | None = None,
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    artifact_id = _required_text(artifact_id, "artifact_identity_missing")
    work_obligation_id = _required_text(
        work_obligation_id, "artifact_validation_obligation_identity_missing"
    )
    work_claim_token = _required_text(
        work_claim_token, "artifact_validation_claim_token_missing"
    )
    normalized = (
        evidence
        if isinstance(evidence, SourceValidationEvidence)
        else SourceValidationEvidence.from_mapping(evidence)
    )
    outcome = normalized.classify()
    protected_evidence = normalized.protected_evidence()
    # Artifact Authority computes its own semantic evidence identity. The
    # validator-supplied fingerprint is subordinate transport evidence and is
    # never trusted as an idempotency key.
    evidence_fingerprint = _fingerprint(
        {
            "policy_version": normalized.policy_version,
            "outcome": outcome,
            "protected_evidence": protected_evidence,
        }
    )
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        if artifact.state != "validation_pending":
            if (
                artifact.validation_decision == outcome
                and artifact.validation_decision_fingerprint
                == evidence_fingerprint
            ):
                return ArtifactOperationResult(
                    disposition=f"validation_{outcome}_reused",
                    artifact=artifact,
                    idempotent=True,
                )
            raise ArtifactTransitionError("artifact_validation_stage_required")

        next_state = {
            "accepted": "review_pending",
            "retryable": "validation_pending",
            "rejected": "validation_rejected",
            "reconciliation_required": "reconciliation_required",
        }[outcome]
        validate_artifact_transition(artifact.state, next_state)
        result = await repo.record_validation_result(
            artifact_id=artifact.artifact_id,
            work_obligation_id=work_obligation_id,
            work_claim_token=work_claim_token,
            expected_version=artifact.authority_version,
            outcome=outcome,
            next_state=next_state,
            policy_version=normalized.policy_version,
            evidence_fingerprint=evidence_fingerprint,
            protected_evidence=protected_evidence,
            reason_code=_safe_reason(reason_code, "artifact_source_validation_evaluated"),
            retry_at=retry_at,
            conn=active_conn,
        )
        updated = _snapshot_from_result(result)
        return ArtifactOperationResult(
            disposition=f"validation_{outcome}",
            artifact=updated,
            idempotent=bool(_result_value(result, "idempotent", False)),
        )


async def decide_review(
    *,
    artifact_id: str,
    decision: PolicyDecision = "not_required",
    policy_version: str = ARTIFACT_POLICY_VERSION,
    policy_evidence_ref: str = "review_policy_v1_no_applicable_profile",
    actor_class: str = "artifact_policy_evaluator",
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    return await _decide_policy_gate(
        artifact_id=artifact_id,
        gate="review",
        decision=decision,
        expected_state="review_pending",
        accepted_state="moderation_pending",
        rejected_state="review_rejected",
        policy_version=policy_version,
        policy_evidence_ref=policy_evidence_ref,
        actor_class=actor_class,
        repository=repository,
        conn=conn,
    )


async def decide_moderation(
    *,
    artifact_id: str,
    decision: PolicyDecision = "not_required",
    policy_version: str = ARTIFACT_POLICY_VERSION,
    policy_evidence_ref: str = "moderation_policy_v1_no_applicable_profile",
    actor_class: str = "artifact_policy_evaluator",
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    return await _decide_policy_gate(
        artifact_id=artifact_id,
        gate="moderation",
        decision=decision,
        expected_state="moderation_pending",
        accepted_state="retention_pending",
        rejected_state="moderation_rejected",
        policy_version=policy_version,
        policy_evidence_ref=policy_evidence_ref,
        actor_class=actor_class,
        repository=repository,
        conn=conn,
    )


async def _decide_policy_gate(
    *,
    artifact_id: str,
    gate: Literal["review", "moderation"],
    decision: PolicyDecision,
    expected_state: str,
    accepted_state: str,
    rejected_state: str,
    policy_version: str,
    policy_evidence_ref: str,
    actor_class: str,
    repository: GatheringRecordingArtifactRepository | None,
    conn: Any | None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    artifact_id = _required_text(artifact_id, "artifact_identity_missing")
    if decision not in {
        "accepted",
        "rejected",
        "not_required",
        "reconciliation_required",
    }:
        raise ArtifactPolicyError(f"artifact_{gate}_decision_invalid")
    if policy_version != ARTIFACT_POLICY_VERSION:
        raise ArtifactPolicyError(f"artifact_{gate}_policy_version_invalid")
    policy_evidence_ref = _required_text(
        policy_evidence_ref, f"artifact_{gate}_policy_evidence_missing"
    )
    if decision == "not_required" and actor_class != "artifact_policy_evaluator":
        raise ArtifactPolicyError(f"artifact_{gate}_not_required_owner_invalid")
    if decision in {"accepted", "rejected"}:
        raise ArtifactPolicyError(f"artifact_{gate}_profile_not_registered")
    if actor_class != "artifact_policy_evaluator":
        raise ArtifactPolicyError(f"artifact_{gate}_actor_not_authorized")

    next_state = {
        "accepted": accepted_state,
        "not_required": accepted_state,
        "rejected": rejected_state,
        "reconciliation_required": "reconciliation_required",
    }[decision]
    decision_fingerprint = _fingerprint(
        {
            "gate": gate,
            "decision": decision,
            "policy_version": policy_version,
            "policy_evidence_ref": policy_evidence_ref,
            "actor_class": actor_class,
        }
    )
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        current_decision = (
            artifact.review_decision if gate == "review" else artifact.moderation_decision
        )
        current_fingerprint = (
            artifact.review_decision_fingerprint
            if gate == "review"
            else artifact.moderation_decision_fingerprint
        )
        if artifact.state != expected_state:
            if current_decision == decision and current_fingerprint == decision_fingerprint:
                return ArtifactOperationResult(
                    disposition=f"{gate}_{decision}_reused",
                    artifact=artifact,
                    idempotent=True,
                )
            raise ArtifactTransitionError(f"artifact_{gate}_stage_required")
        validate_artifact_transition(artifact.state, next_state)
        result = await repo.record_policy_gate_result(
            artifact_id=artifact.artifact_id,
            expected_version=artifact.authority_version,
            gate=gate,
            decision=decision,
            next_state=next_state,
            policy_version=policy_version,
            policy_evidence_ref=policy_evidence_ref,
            actor_class=actor_class,
            decision_fingerprint=decision_fingerprint,
            reason_code=f"artifact_{gate}_{decision}",
            conn=active_conn,
        )
        updated = _snapshot_from_result(result)
        return ArtifactOperationResult(
            disposition=f"{gate}_{decision}",
            artifact=updated,
            idempotent=bool(_result_value(result, "idempotent", False)),
        )


async def decide_retention(
    *,
    artifact_id: str,
    source_preservation_confirmed: bool,
    hold_status_known: bool = True,
    active_hold_blocks: bool = False,
    deletion_pending: bool = False,
    source_conflict: bool = False,
    allow_promotion: bool = True,
    policy_version: str = ARTIFACT_POLICY_VERSION,
    policy_evidence_ref: str = "retention_policy_v1_retained_until_authorized_deletion",
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    artifact_id = _required_text(artifact_id, "artifact_identity_missing")
    if policy_version != ARTIFACT_POLICY_VERSION:
        raise ArtifactPolicyError("artifact_retention_policy_version_invalid")
    policy_evidence_ref = _required_text(
        policy_evidence_ref, "artifact_retention_policy_evidence_missing"
    )
    decision_fingerprint = _fingerprint(
        {
            "disposition": RETAINED_DISPOSITION,
            "source_preservation_confirmed": source_preservation_confirmed,
            "hold_status_known": hold_status_known,
            "active_hold_blocks": active_hold_blocks,
            "deletion_pending": deletion_pending,
            "source_conflict": source_conflict,
            "allow_promotion": allow_promotion,
            "policy_version": policy_version,
            "policy_evidence_ref": policy_evidence_ref,
        }
    )
    if (
        not source_preservation_confirmed
        or not hold_status_known
        or active_hold_blocks
        or deletion_pending
        or source_conflict
    ):
        return await require_reconciliation(
            artifact_id=artifact_id,
            reason_code="artifact_retention_evidence_unresolved",
            evidence_fingerprint=decision_fingerprint,
            repository=repo,
            conn=conn,
        )

    next_state = "promotion_ready" if allow_promotion else "retained_only"
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        expected_disposition = RETAINED_DISPOSITION
        if artifact.state != "retention_pending":
            if (
                artifact.retention_disposition == expected_disposition
                and artifact.retention_decision_fingerprint == decision_fingerprint
                and artifact.state in {"promotion_ready", "retained_only", "deleted"}
            ):
                return ArtifactOperationResult(
                    disposition="retention_reused",
                    artifact=artifact,
                    idempotent=True,
                    promotion_request_id=artifact.promotion_request_id,
                )
            raise ArtifactTransitionError("artifact_retention_stage_required")
        validate_artifact_transition(artifact.state, next_state)
        result = await repo.record_retention_result(
            artifact_id=artifact.artifact_id,
            expected_version=artifact.authority_version,
            disposition=expected_disposition,
            next_state=next_state,
            policy_version=policy_version,
            policy_evidence_ref=policy_evidence_ref,
            decision_fingerprint=decision_fingerprint,
            create_promotion_request=next_state == "promotion_ready",
            reason_code=(
                "artifact_promotion_ready"
                if next_state == "promotion_ready"
                else "artifact_retained_only"
            ),
            conn=active_conn,
        )
        updated = _snapshot_from_result(result)
        return ArtifactOperationResult(
            disposition=next_state,
            artifact=updated,
            idempotent=bool(_result_value(result, "idempotent", False)),
            promotion_request_id=(
                _entity_id(result, "promotion_request")
                or updated.promotion_request_id
            ),
        )


async def retain_rejected_artifact(
    *,
    artifact_id: str,
    source_preservation_confirmed: bool,
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        if artifact.state == "retained_only":
            return ArtifactOperationResult(
                disposition="retained_only", artifact=artifact, idempotent=True
            )
        if artifact.state not in REJECTED_ARTIFACT_STATES:
            raise ArtifactTransitionError("artifact_rejection_state_required")
        if not source_preservation_confirmed:
            raise ArtifactPolicyError("artifact_source_preservation_required")
        result = await repo.record_retention_result(
            artifact_id=artifact.artifact_id,
            expected_version=artifact.authority_version,
            disposition=RETAINED_DISPOSITION,
            next_state="retained_only",
            policy_version=ARTIFACT_POLICY_VERSION,
            policy_evidence_ref="retention_policy_v1_rejected_artifact_retained",
            decision_fingerprint=_fingerprint(
                {
                    "artifact_id": artifact.artifact_id,
                    "prior_state": artifact.state,
                    "disposition": RETAINED_DISPOSITION,
                }
            ),
            create_promotion_request=False,
            reason_code="artifact_rejected_source_retained",
            conn=active_conn,
        )
        return ArtifactOperationResult(
            disposition="retained_only", artifact=_snapshot_from_result(result)
        )


async def require_reconciliation(
    *,
    artifact_id: str,
    reason_code: str,
    evidence_fingerprint: str,
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    artifact_id = _required_text(artifact_id, "artifact_identity_missing")
    evidence_fingerprint = _required_text(
        evidence_fingerprint, "artifact_reconciliation_evidence_missing"
    )
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        if artifact.state == "reconciliation_required":
            if (
                artifact.reconciliation_decision_outcome
                == "reconciliation_required"
                and artifact.reconciliation_request_fingerprint
                == evidence_fingerprint
            ):
                return ArtifactOperationResult(
                    disposition="reconciliation_required",
                    artifact=artifact,
                    idempotent=True,
                )
            raise ArtifactConflictError("artifact_reconciliation_evidence_conflict")
        if artifact.state in {"promotion_ready", "deleted"}:
            # Completion/deletion truth is never rewritten by later ambiguity.
            raise ArtifactTransitionError("artifact_historical_truth_write_once")
        if artifact.state not in PENDING_ARTIFACT_STATES:
            raise ArtifactTransitionError("artifact_reconciliation_transition_illegal")
        validate_artifact_transition(artifact.state, "reconciliation_required")
        result = await repo.require_reconciliation(
            artifact_id=artifact.artifact_id,
            expected_version=artifact.authority_version,
            last_proven_pending_state=artifact.state,
            evidence_fingerprint=evidence_fingerprint,
            reason_code=_safe_reason(reason_code, "artifact_reconciliation_required"),
            conn=active_conn,
        )
        return ArtifactOperationResult(
            disposition="reconciliation_required",
            artifact=_snapshot_from_result(result),
        )


async def resolve_reconciliation(
    *,
    artifact_id: str,
    evidence_fingerprint: str,
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        if artifact.state != "reconciliation_required":
            if (
                artifact.reconciliation_decision_outcome == "accepted"
                and artifact.reconciliation_evidence_fingerprint
                == evidence_fingerprint
                and artifact.reconciliation_resulting_state == artifact.state
            ):
                return ArtifactOperationResult(
                    disposition="reconciliation_resolved",
                    artifact=artifact,
                    idempotent=True,
                )
            raise ArtifactConflictError("artifact_reconciliation_resolution_conflict")
        target = artifact.last_proven_pending_state
        if target not in PENDING_ARTIFACT_STATES:
            raise ArtifactConflictError("artifact_last_proven_stage_invalid")
        result = await repo.resolve_reconciliation(
            artifact_id=artifact.artifact_id,
            expected_version=artifact.authority_version,
            target_state=target,
            evidence_fingerprint=_required_text(
                evidence_fingerprint, "artifact_reconciliation_evidence_missing"
            ),
            reason_code="artifact_reconciliation_resolved",
            conn=active_conn,
        )
        return ArtifactOperationResult(
            disposition="reconciliation_resolved",
            artifact=_snapshot_from_result(result),
        )


async def delete_artifact(
    *,
    artifact_id: str,
    authority_evidence_ref: str,
    requester_class: Literal["teacher", "operator", "system"],
    requester_authority_proven: bool,
    hold_status_known: bool,
    active_hold_blocks: bool,
    source_conflict: bool,
    media_dependency_status: Literal[
        "not_accepted", "accepted_dependency_closed", "accepted_dependency_open", "unknown"
    ],
    protected_references_resolved: bool,
    cleanup_target_ref: str,
    repository: GatheringRecordingArtifactRepository | None = None,
    conn: Any | None = None,
) -> ArtifactOperationResult:
    repo = _repository(repository)
    artifact_id = _required_text(artifact_id, "artifact_identity_missing")
    authority_evidence_ref = _required_text(
        authority_evidence_ref, "artifact_deletion_authority_evidence_missing"
    )
    cleanup_target_ref = _required_text(
        cleanup_target_ref, "artifact_cleanup_target_reference_missing"
    )
    if not requester_authority_proven:
        raise ArtifactDeletionBlockedError("artifact_deletion_authority_unproven")
    if not hold_status_known:
        raise ArtifactDeletionBlockedError("artifact_deletion_hold_unknown")
    if active_hold_blocks:
        raise ArtifactDeletionBlockedError("artifact_deletion_hold_active")
    if source_conflict:
        raise ArtifactDeletionBlockedError("artifact_deletion_source_conflict")
    if media_dependency_status in {"accepted_dependency_open", "unknown"}:
        raise ArtifactDeletionBlockedError("artifact_deletion_media_dependency_open")
    if not protected_references_resolved:
        raise ArtifactDeletionBlockedError("artifact_deletion_reference_protection")

    decision_fingerprint = _fingerprint(
        {
            "artifact_id": artifact_id,
            "authority_evidence_ref": authority_evidence_ref,
            "requester_class": requester_class,
            "media_dependency_status": media_dependency_status,
            "cleanup_target_ref": cleanup_target_ref,
        }
    )
    async with _transaction_scope(repo, conn) as active_conn:
        artifact = await _load_artifact(repo, artifact_id, active_conn)
        if artifact.state == "deleted":
            if artifact.deletion_decision_fingerprint == decision_fingerprint:
                return ArtifactOperationResult(
                    disposition="deleted", artifact=artifact, idempotent=True
                )
            raise ArtifactConflictError("artifact_deletion_intent_conflict")
        if artifact.state == "reconciliation_required":
            raise ArtifactDeletionBlockedError("artifact_reconciliation_unresolved")
        validate_artifact_transition(artifact.state, "deleted")
        result = await repo.delete_artifact_with_cleanup(
            artifact_id=artifact.artifact_id,
            expected_version=artifact.authority_version,
            authority_evidence_ref=authority_evidence_ref,
            requester_class=requester_class,
            decision_fingerprint=decision_fingerprint,
            cleanup_target_ref=cleanup_target_ref,
            media_dependency_status=media_dependency_status,
            reason_code="artifact_deletion_accepted",
            conn=active_conn,
        )
        return ArtifactOperationResult(
            disposition="deleted",
            artifact=_snapshot_from_result(result),
            cleanup_obligation_id=_entity_id(result, "cleanup_obligation"),
        )


async def _load_artifact(
    repository: GatheringRecordingArtifactRepository,
    artifact_id: str,
    conn: Any,
) -> ArtifactSnapshot:
    row = await repository.get_artifact_for_update(
        artifact_id=artifact_id, conn=conn
    )
    if not isinstance(row, Mapping):
        raise ArtifactConflictError("artifact_not_found")
    return ArtifactSnapshot.from_mapping(row)


def _validated_intake_lineage(value: Mapping[str, Any]) -> dict[str, Any]:
    required = {
        "handoff_id": _first(value, "handoff_id", "id"),
        "gathering_id": value.get("gathering_id"),
        "recording_id": value.get("recording_id"),
        "completed_recording_version": value.get("completed_recording_version"),
        "attempt_id": value.get("attempt_id"),
        "segment_id": value.get("segment_id"),
        "start_evidence_decision_id": value.get("start_evidence_decision_id"),
        "terminal_evidence_decision_id": value.get("terminal_evidence_decision_id"),
        "output_descriptor_id": value.get("output_descriptor_id"),
    }
    for field, item in required.items():
        if item is None or str(item).strip() == "":
            raise ArtifactIntakeRejectedError(f"artifact_handoff_{field}_missing")
    try:
        completed_version = int(required["completed_recording_version"])
        recording_version = int(value.get("recording_authority_version"))
    except (TypeError, ValueError) as exc:
        raise ArtifactIntakeRejectedError("artifact_handoff_recording_version_invalid") from exc
    if completed_version < 1 or recording_version != completed_version:
        raise ArtifactIntakeRejectedError("artifact_handoff_recording_version_conflict")
    if value.get("recording_state") != "completed":
        raise ArtifactIntakeRejectedError("artifact_handoff_recording_not_completed")
    coherence_checks = {
        "attempt": value.get("attempt_matches") is True,
        "segment": value.get("segment_matches") is True,
        "descriptor": value.get("descriptor_matches") is True,
        "start_evidence": value.get("start_evidence_matches") is True,
        "terminal_evidence": value.get("terminal_evidence_matches") is True,
        "recording_handoff": value.get("recording_handoff_matches") is True,
    }
    failed = [name for name, accepted in coherence_checks.items() if not accepted]
    if failed:
        raise ArtifactIntakeRejectedError(
            f"artifact_handoff_lineage_conflict:{','.join(failed)}"
        )
    handoff_fingerprint = str(value.get("handoff_payload_fingerprint") or "").strip()
    if not _is_sha256(handoff_fingerprint):
        raise ArtifactIntakeRejectedError(
            "artifact_handoff_payload_fingerprint_invalid"
        )
    return {
        "handoff_id": str(required["handoff_id"]),
        "gathering_id": str(required["gathering_id"]),
        "recording_id": str(required["recording_id"]),
        "completed_recording_version": completed_version,
        "attempt_id": str(required["attempt_id"]),
        "segment_id": str(required["segment_id"]),
        "start_evidence_decision_id": str(required["start_evidence_decision_id"]),
        "terminal_evidence_decision_id": str(
            required["terminal_evidence_decision_id"]
        ),
        "output_descriptor_id": str(required["output_descriptor_id"]),
        "handoff_payload_fingerprint": handoff_fingerprint,
    }


def _safe_intake_basis(value: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "handoff_id": _first(value, "handoff_id", "id"),
        "gathering_id": value.get("gathering_id"),
        "recording_id": value.get("recording_id"),
        "completed_recording_version": value.get("completed_recording_version"),
    }


def _snapshot_from_result(result: Any) -> ArtifactSnapshot:
    if not isinstance(result, Mapping):
        raise ArtifactConflictError("artifact_repository_result_invalid")
    row = result.get("artifact")
    if row is None:
        row = result
    if not isinstance(row, Mapping):
        raise ArtifactConflictError("artifact_repository_result_invalid")
    return ArtifactSnapshot.from_mapping(row)


def _entity_id(result: Mapping[str, Any], key: str) -> str | None:
    value = result.get(key)
    if isinstance(value, Mapping):
        return _optional_text(
            _first(
                value,
                f"{key}_id",
                "obligation_id",
                "promotion_request_id",
                "intake_id",
                "id",
            )
        )
    return _optional_text(value)


def _result_value(result: Any, key: str, default: Any) -> Any:
    return result.get(key, default) if isinstance(result, Mapping) else default


def _first(value: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in value and value[key] is not None:
            return value[key]
    return None


def _required_text(value: Any, reason: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ArtifactConflictError(reason)
    return result


def _optional_text(value: Any) -> str | None:
    result = str(value or "").strip()
    return result or None


def _optional_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _fallback_bool_result(value: bool | None, unknown_result: str) -> str:
    if value is True:
        return "accepted"
    if value is False:
        return "rejected"
    return unknown_result


def _safe_reason(value: Any, default: str) -> str:
    candidate = str(value or "").strip().lower()
    if candidate and all(
        character.isalnum() or character in "_.:-" for character in candidate
    ):
        return candidate
    return default


def _fingerprint(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _is_sha256(value: str | None) -> bool:
    return value is not None and len(value) == 64 and all(
        character in "0123456789abcdef" for character in value
    )
