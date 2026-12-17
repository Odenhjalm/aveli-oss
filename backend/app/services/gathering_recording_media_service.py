"""Canonical Media Authority for Recording Artifact promotion (RP4-I).

Artifact Authority owns the semantic promotion request.  This module owns the
distinct Media intake result, canonical Media identity, lifecycle decisions,
readiness acceptance, retry/reconciliation, and deletion authorization.
Workers and storage adapters submit evidence; they cannot establish truth.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
import importlib
import json
import re
from typing import Any, Literal, Protocol, cast

from ..db import pool


MEDIA_POLICY_VERSION = "recording_media_operational_policy_v1"
MEDIA_AUTHORITY_VERSION = "canonical_media_promotion_authority_v1"
REPRESENTATION_PROFILE = "recording_replay_hls_v1"

IntakeState = Literal["intake_requested", "intake_rejected", "reconciliation_required"]
MediaState = Literal[
    "ingesting",
    "processing",
    "validating",
    "ready",
    "failed",
    "reconciliation_required",
    "deleted",
]

LEGAL_MEDIA_STATES = frozenset(
    {
        "ingesting",
        "processing",
        "validating",
        "ready",
        "failed",
        "reconciliation_required",
        "deleted",
    }
)
LEGAL_MEDIA_TRANSITIONS: dict[str, frozenset[str]] = {
    "ingesting": frozenset(
        {"processing", "failed", "reconciliation_required", "deleted"}
    ),
    "processing": frozenset(
        {"validating", "failed", "reconciliation_required", "deleted"}
    ),
    "validating": frozenset({"ready", "failed", "reconciliation_required", "deleted"}),
    "ready": frozenset({"reconciliation_required", "deleted"}),
    "failed": frozenset(
        {
            "ingesting",
            "processing",
            "validating",
            "reconciliation_required",
            "deleted",
        }
    ),
    "reconciliation_required": frozenset(
        {"ingesting", "processing", "validating", "ready", "failed", "deleted"}
    ),
    "deleted": frozenset(),
}

_SAFE_REASON = re.compile(r"^[a-z][a-z0-9_]{2,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_BANNED_EVIDENCE_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "authorization_header",
        "bucket",
        "bytes",
        "checksum",
        "content",
        "manifest",
        "object_key",
        "path",
        "playlist",
        "probe_output",
        "provider_payload",
        "range",
        "segment",
        "signed_url",
        "source_descriptor",
        "storage_locator",
        "storage_path",
        "token",
        "url",
    }
)


class RecordingMediaAuthorityError(RuntimeError):
    pass


class RecordingMediaIntakeRejected(RecordingMediaAuthorityError):
    pass


class RecordingMediaConflict(RecordingMediaAuthorityError):
    pass


class RecordingMediaTransitionError(RecordingMediaAuthorityError):
    pass


class RecordingMediaReadinessRejected(RecordingMediaAuthorityError):
    pass


class RecordingMediaDeletionBlocked(RecordingMediaAuthorityError):
    pass


class CanonicalRecordingMediaRepository(Protocol):
    def transaction(self) -> Any: ...  # noqa: E704

    async def load_promotion_intake_basis_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def reject_claimed_intake(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def require_intake_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def resolve_intake_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def accept_or_reuse_claimed_intake(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def get_media_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_ingest_completed(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_processing_started(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_output_family_and_begin_validation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_validation_accepted(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_delivery_and_mark_ready(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_media_failure(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_media_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def resolve_media_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def schedule_media_retry(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def schedule_postprocessing_retry(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def delete_media_with_cleanup(self, **kwargs: Any) -> Any: ...  # noqa: E704


class PostgresCanonicalRecordingMediaRepository:
    def transaction(self) -> Any:
        return _postgres_transaction()

    def __getattr__(self, name: str) -> Any:
        module = importlib.import_module("app.repositories.gathering_recording_media")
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
    repository: CanonicalRecordingMediaRepository,
    conn: Any | None,
) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


@dataclass(frozen=True, slots=True)
class RecordingMediaSnapshot:
    media_id: str
    intake_id: str
    promotion_request_id: str
    artifact_id: str
    gathering_id: str
    recording_id: str
    completed_recording_version: int
    state: MediaState
    authority_version: int
    active_attempt_id: str | None
    ready_attempt_id: str | None
    unresolved_conflict: bool
    deleted: bool

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "RecordingMediaSnapshot":
        state = str(value.get("state") or value.get("media_state") or "")
        if state not in LEGAL_MEDIA_STATES:
            raise RecordingMediaConflict("recording_media_state_invalid")
        try:
            completed_version = int(value.get("completed_recording_version"))
            authority_version = int(
                value.get("media_authority_version") or value.get("authority_version")
            )
        except (TypeError, ValueError) as exc:
            raise RecordingMediaConflict("recording_media_version_invalid") from exc
        if completed_version < 1 or authority_version < 1:
            raise RecordingMediaConflict("recording_media_version_invalid")
        return cls(
            media_id=_required(value, "media_id", "media_asset_id", "id"),
            intake_id=_required(value, "intake_id"),
            promotion_request_id=_required(value, "promotion_request_id", "request_id"),
            artifact_id=_required(value, "artifact_id"),
            gathering_id=_required(value, "gathering_id"),
            recording_id=_required(value, "recording_id"),
            completed_recording_version=completed_version,
            state=cast(MediaState, state),
            authority_version=authority_version,
            active_attempt_id=_optional(value.get("active_attempt_id")),
            ready_attempt_id=_optional(value.get("ready_attempt_id")),
            unresolved_conflict=bool(value.get("unresolved_conflict")),
            deleted=(
                state == "deleted"
                or value.get("deleted_at") is not None
                or value.get("media_deleted_at") is not None
            ),
        )


@dataclass(frozen=True, slots=True)
class RecordingMediaOperationResult:
    disposition: str
    media: RecordingMediaSnapshot | None
    intake_id: str | None = None
    media_id: str | None = None
    processing_attempt_id: str | None = None
    output_family_id: str | None = None
    validation_evidence_id: str | None = None
    delivery_evidence_id: str | None = None
    cleanup_obligation_id: str | None = None
    idempotent: bool = False


@dataclass(frozen=True, slots=True)
class RecordingMediaReadinessEvidence:
    media_id: str
    attempt_id: str
    intake_accepted: bool
    immutable_lineage_registered: bool
    ingest_succeeded: bool
    attempt_closed_and_quiescent: bool
    entry_manifest_present: bool
    media_playlist_count: int
    segment_count: int
    all_members_non_empty: bool
    membership_complete: bool
    hls_syntax_valid: bool
    terminal_vod: bool
    video_stream_count: int
    video_codec: str
    pixel_format: str
    audio_stream_count: int
    audio_codec: str | None
    segment_container: str
    orientation_coherent: bool
    duration_coherent: bool
    timeline_coherent: bool
    integrity_complete: bool
    full_terminal_decode: bool
    delivery_resolver_ready: bool
    authorization_abstraction_ready: bool
    storage_hidden: bool
    controlled_manifest_delivered: bool
    controlled_segment_delivered: bool
    fail_closed_delivery: bool
    download_applicability: str
    byte_range_playlist_applicability: str
    ready_range_validation_applicability: str
    unresolved_conflict: bool
    policy_version: str = MEDIA_POLICY_VERSION
    representation_profile: str = REPRESENTATION_PROFILE

    @classmethod
    def from_mapping(
        cls, value: Mapping[str, Any]
    ) -> "RecordingMediaReadinessEvidence":
        integer_fields = {
            "media_playlist_count": value.get("media_playlist_count"),
            "segment_count": value.get("segment_count"),
            "video_stream_count": value.get("video_stream_count"),
            "audio_stream_count": value.get("audio_stream_count"),
        }
        try:
            parsed = {key: int(raw) for key, raw in integer_fields.items()}
        except (TypeError, ValueError) as exc:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_count_invalid"
            ) from exc
        return cls(
            media_id=_required(value, "media_id"),
            attempt_id=_required(value, "attempt_id"),
            intake_accepted=_boolean(value, "intake_accepted"),
            immutable_lineage_registered=_boolean(
                value, "immutable_lineage_registered"
            ),
            ingest_succeeded=_boolean(value, "ingest_succeeded"),
            attempt_closed_and_quiescent=_boolean(
                value, "attempt_closed_and_quiescent"
            ),
            entry_manifest_present=_boolean(value, "entry_manifest_present"),
            media_playlist_count=parsed["media_playlist_count"],
            segment_count=parsed["segment_count"],
            all_members_non_empty=_boolean(value, "all_members_non_empty"),
            membership_complete=_boolean(value, "membership_complete"),
            hls_syntax_valid=_boolean(value, "hls_syntax_valid"),
            terminal_vod=_boolean(value, "terminal_vod"),
            video_stream_count=parsed["video_stream_count"],
            video_codec=_required(value, "video_codec").lower(),
            pixel_format=_required(value, "pixel_format").lower(),
            audio_stream_count=parsed["audio_stream_count"],
            audio_codec=_optional(value.get("audio_codec")),
            segment_container=_required(value, "segment_container").lower(),
            orientation_coherent=_boolean(value, "orientation_coherent"),
            duration_coherent=_boolean(value, "duration_coherent"),
            timeline_coherent=_boolean(value, "timeline_coherent"),
            integrity_complete=_boolean(value, "integrity_complete"),
            full_terminal_decode=_boolean(value, "full_terminal_decode"),
            delivery_resolver_ready=_boolean(value, "delivery_resolver_ready"),
            authorization_abstraction_ready=_boolean(
                value, "authorization_abstraction_ready"
            ),
            storage_hidden=_boolean(value, "storage_hidden"),
            controlled_manifest_delivered=_boolean(
                value, "controlled_manifest_delivered"
            ),
            controlled_segment_delivered=_boolean(
                value, "controlled_segment_delivered"
            ),
            fail_closed_delivery=_boolean(value, "fail_closed_delivery"),
            download_applicability=_required(value, "download_applicability"),
            byte_range_playlist_applicability=_required(
                value, "byte_range_playlist_applicability"
            ),
            ready_range_validation_applicability=_required(
                value, "ready_range_validation_applicability"
            ),
            unresolved_conflict=_boolean(value, "unresolved_conflict"),
            policy_version=str(value.get("policy_version") or MEDIA_POLICY_VERSION),
            representation_profile=str(
                value.get("representation_profile") or REPRESENTATION_PROFILE
            ),
        )

    def validate(self) -> None:
        self.validate_output()
        required_delivery_true = (
            self.delivery_resolver_ready,
            self.authorization_abstraction_ready,
            self.storage_hidden,
            self.controlled_manifest_delivered,
            self.controlled_segment_delivered,
            self.fail_closed_delivery,
        )
        if not all(required_delivery_true):
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_delivery_gate_incomplete"
            )
        if any(
            value != "not_required"
            for value in (
                self.download_applicability,
                self.byte_range_playlist_applicability,
                self.ready_range_validation_applicability,
            )
        ):
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_applicability_invalid"
            )

    def validate_output(self) -> None:
        """Validate the pre-delivery MP.1 gates for one closed output family."""

        required_true = (
            self.intake_accepted,
            self.immutable_lineage_registered,
            self.ingest_succeeded,
            self.attempt_closed_and_quiescent,
            self.entry_manifest_present,
            self.all_members_non_empty,
            self.membership_complete,
            self.hls_syntax_valid,
            self.terminal_vod,
            self.orientation_coherent,
            self.duration_coherent,
            self.timeline_coherent,
            self.integrity_complete,
            self.full_terminal_decode,
        )
        if not all(required_true):
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_gate_incomplete"
            )
        if self.media_playlist_count < 1 or self.segment_count < 1:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_output_family_incomplete"
            )
        if self.video_stream_count != 1 or self.video_codec not in {"h264", "avc"}:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_video_profile_rejected"
            )
        if self.pixel_format != "yuv420p":
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_pixel_format_rejected"
            )
        if self.audio_stream_count not in {0, 1}:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_audio_stream_count_rejected"
            )
        if self.audio_stream_count == 0 and self.audio_codec is not None:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_audio_profile_conflict"
            )
        if (
            self.audio_stream_count == 1
            and str(self.audio_codec or "").lower() != "aac"
        ):
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_audio_profile_rejected"
            )
        if self.segment_container not in {"mpegts", "mpeg-ts"}:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_segment_container_rejected"
            )
        if self.unresolved_conflict:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_conflict_open"
            )
        if self.policy_version != MEDIA_POLICY_VERSION:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_policy_version_conflict"
            )
        if self.representation_profile != REPRESENTATION_PROFILE:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_profile_conflict"
            )

    def fingerprint(self) -> str:
        return _fingerprint(
            self.__dict__
            if hasattr(self, "__dict__")
            else {field: getattr(self, field) for field in self.__dataclass_fields__}
        )


@dataclass(frozen=True, slots=True)
class RecordingMediaDeliveryReadinessEvidence:
    """Delivery gates evaluated after accepted durable output validation."""

    media_id: str
    attempt_id: str
    delivery_resolver_ready: bool
    authorization_abstraction_ready: bool
    storage_hidden: bool
    controlled_manifest_delivered: bool
    controlled_segment_delivered: bool
    fail_closed_delivery: bool
    download_applicability: str
    byte_range_playlist_applicability: str
    ready_range_validation_applicability: str
    policy_version: str = MEDIA_POLICY_VERSION
    representation_profile: str = REPRESENTATION_PROFILE

    @classmethod
    def from_mapping(
        cls, value: Mapping[str, Any]
    ) -> "RecordingMediaDeliveryReadinessEvidence":
        return cls(
            media_id=_required(value, "media_id"),
            attempt_id=_required(value, "attempt_id"),
            delivery_resolver_ready=_boolean(value, "delivery_resolver_ready"),
            authorization_abstraction_ready=_boolean(
                value, "authorization_abstraction_ready"
            ),
            storage_hidden=_boolean(value, "storage_hidden"),
            controlled_manifest_delivered=_boolean(
                value, "controlled_manifest_delivered"
            ),
            controlled_segment_delivered=_boolean(
                value, "controlled_segment_delivered"
            ),
            fail_closed_delivery=_boolean(value, "fail_closed_delivery"),
            download_applicability=_required(value, "download_applicability"),
            byte_range_playlist_applicability=_required(
                value, "byte_range_playlist_applicability"
            ),
            ready_range_validation_applicability=_required(
                value, "ready_range_validation_applicability"
            ),
            policy_version=str(value.get("policy_version") or MEDIA_POLICY_VERSION),
            representation_profile=str(
                value.get("representation_profile") or REPRESENTATION_PROFILE
            ),
        )

    @classmethod
    def from_validation(
        cls, value: RecordingMediaReadinessEvidence
    ) -> "RecordingMediaDeliveryReadinessEvidence":
        value.validate()
        return cls(
            media_id=value.media_id,
            attempt_id=value.attempt_id,
            delivery_resolver_ready=value.delivery_resolver_ready,
            authorization_abstraction_ready=value.authorization_abstraction_ready,
            storage_hidden=value.storage_hidden,
            controlled_manifest_delivered=value.controlled_manifest_delivered,
            controlled_segment_delivered=value.controlled_segment_delivered,
            fail_closed_delivery=value.fail_closed_delivery,
            download_applicability=value.download_applicability,
            byte_range_playlist_applicability=(value.byte_range_playlist_applicability),
            ready_range_validation_applicability=(
                value.ready_range_validation_applicability
            ),
            policy_version=value.policy_version,
            representation_profile=value.representation_profile,
        )

    def validate(self) -> None:
        if not all(
            (
                self.delivery_resolver_ready,
                self.authorization_abstraction_ready,
                self.storage_hidden,
                self.controlled_manifest_delivered,
                self.controlled_segment_delivered,
                self.fail_closed_delivery,
            )
        ):
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_delivery_gate_incomplete"
            )
        if any(
            value != "not_required"
            for value in (
                self.download_applicability,
                self.byte_range_playlist_applicability,
                self.ready_range_validation_applicability,
            )
        ):
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_applicability_invalid"
            )
        if self.policy_version != MEDIA_POLICY_VERSION:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_policy_version_conflict"
            )
        if self.representation_profile != REPRESENTATION_PROFILE:
            raise RecordingMediaReadinessRejected(
                "recording_media_readiness_profile_conflict"
            )

    def fingerprint(self) -> str:
        return _fingerprint(
            {field: getattr(self, field) for field in self.__dataclass_fields__}
        )


async def accept_claimed_intake(
    *,
    promotion_request_id: str,
    claim_token: str,
    max_attempts: int = 3,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    bounded_max_attempts = int(max_attempts)
    if not 1 <= bounded_max_attempts <= 10:
        raise RecordingMediaConflict("recording_media_max_attempts_invalid")
    repo = repository or PostgresCanonicalRecordingMediaRepository()
    async with _transaction_scope(repo, conn) as tx:
        basis_value = await repo.load_promotion_intake_basis_for_update(
            promotion_request_id=promotion_request_id,
            claim_token=claim_token,
            conn=tx,
        )
        if not isinstance(basis_value, Mapping):
            raise RecordingMediaConflict("recording_media_intake_claim_stale")
        basis = dict(basis_value)
        validation = _validate_intake_basis(basis, promotion_request_id)
        evidence_fingerprint = _fingerprint(
            {
                "promotion_request_id": promotion_request_id,
                "request_fingerprint": basis["request_fingerprint"],
                "artifact_id": basis["artifact_id"],
                "gathering_id": basis["gathering_id"],
                "recording_id": basis["recording_id"],
                "promotion_ready_version": basis["promotion_ready_version"],
                "authority_version": MEDIA_AUTHORITY_VERSION,
                "policy_version": MEDIA_POLICY_VERSION,
                "representation_profile": REPRESENTATION_PROFILE,
            }
        )
        if validation == "rejected":
            row = await repo.reject_claimed_intake(
                intake_id=_required(basis, "intake_id"),
                claim_token=claim_token,
                reason_code="recording_media_intake_artifact_not_eligible",
                evidence_fingerprint=evidence_fingerprint,
                conn=tx,
            )
            return _operation_result(row, disposition="intake_rejected")
        if validation == "reconciliation_required":
            row = await repo.require_intake_reconciliation(
                promotion_request_id=promotion_request_id,
                claim_token=claim_token,
                reason_code="recording_media_intake_basis_conflict",
                evidence_fingerprint=evidence_fingerprint,
                conn=tx,
            )
            return _operation_result(row, disposition="reconciliation_required")
        row = await repo.accept_or_reuse_claimed_intake(
            intake_id=_required(basis, "intake_id"),
            claim_token=claim_token,
            max_attempts=bounded_max_attempts,
            conn=tx,
        )
        return _operation_result(row, disposition="accepted")


async def reconcile_claimed_intake(
    *,
    promotion_request_id: str,
    claim_token: str,
    reason_code: str,
    evidence_fingerprint: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    _reason(reason_code)
    _sha(evidence_fingerprint, "recording_media_intake_evidence_invalid")
    return await _authority_write(
        "require_intake_reconciliation",
        promotion_request_id=promotion_request_id,
        claim_token=claim_token,
        reason_code=reason_code,
        evidence_fingerprint=evidence_fingerprint,
        repository=repository,
        conn=conn,
        disposition="reconciliation_required",
    )


async def resolve_intake_reconciliation(
    *,
    intake_id: str,
    reason_code: str,
    evidence_fingerprint: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    _reason(reason_code)
    _sha(evidence_fingerprint, "recording_media_intake_evidence_invalid")
    return await _authority_write(
        "resolve_intake_reconciliation",
        intake_id=intake_id,
        reason_code=reason_code,
        evidence_fingerprint=evidence_fingerprint,
        repository=repository,
        conn=conn,
        disposition="intake_requested",
    )


async def accept_ingest_completion(
    *,
    processing_attempt_id: str,
    claim_token: str,
    execution_kind: Literal["copy_remux", "encode_transcode"],
    storage_locator: str,
    storage_version: str,
    sha256_digest: str,
    byte_count: int,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    if execution_kind not in {"copy_remux", "encode_transcode"}:
        raise RecordingMediaConflict("recording_media_processing_mode_invalid")
    _sha(sha256_digest, "recording_media_ingest_checksum_invalid")
    if int(byte_count) < 1:
        raise RecordingMediaConflict("recording_media_ingest_byte_count_invalid")
    evidence_fingerprint = _fingerprint(
        {
            "processing_attempt_id": processing_attempt_id,
            "execution_kind": execution_kind,
            "storage_version": storage_version,
            "sha256_digest": sha256_digest,
            "byte_count": int(byte_count),
            "stability_result": "accepted",
            "integrity_result": "accepted",
        }
    )
    return await _authority_write(
        "record_ingest_completed",
        processing_attempt_id=processing_attempt_id,
        claim_token=claim_token,
        execution_kind=execution_kind,
        storage_locator=storage_locator,
        storage_version=storage_version,
        sha256_digest=sha256_digest,
        byte_count=int(byte_count),
        stability_result="accepted",
        integrity_result="accepted",
        ingest_outcome="accepted",
        evidence_fingerprint=evidence_fingerprint,
        repository=repository,
        conn=conn,
        disposition="processing",
    )


async def begin_processing(
    *,
    processing_attempt_id: str,
    claim_token: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    return await _authority_write(
        "record_processing_started",
        processing_attempt_id=processing_attempt_id,
        claim_token=claim_token,
        repository=repository,
        conn=conn,
        disposition="processing",
    )


async def accept_output_family(
    *,
    processing_attempt_id: str,
    claim_token: str,
    output_members: tuple[Mapping[str, Any], ...],
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    if not output_members:
        raise RecordingMediaConflict("recording_media_output_family_empty")
    for member in output_members:
        _safe_evidence(member, allow_private_storage_locator=True)
        _sha(
            member.get("sha256_digest"),
            "recording_media_output_checksum_invalid",
        )
        if int(member.get("byte_count") or 0) < 1:
            raise RecordingMediaConflict("recording_media_output_byte_count_invalid")
    return await _authority_write(
        "record_output_family_and_begin_validation",
        processing_attempt_id=processing_attempt_id,
        claim_token=claim_token,
        members=output_members,
        repository=repository,
        conn=conn,
        disposition="validating",
    )


async def accept_validation(
    *,
    media_id: str,
    attempt_id: str,
    validation_claim_token: str,
    toolchain_version: str,
    evidence: RecordingMediaReadinessEvidence | Mapping[str, Any],
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    validation = (
        evidence
        if isinstance(evidence, RecordingMediaReadinessEvidence)
        else RecordingMediaReadinessEvidence.from_mapping(evidence)
    )
    validation.validate_output()
    if validation.media_id != media_id or validation.attempt_id != attempt_id:
        raise RecordingMediaReadinessRejected(
            "recording_media_validation_lineage_conflict"
        )
    normalized_toolchain = str(toolchain_version or "").strip()
    if not normalized_toolchain or len(normalized_toolchain) > 256:
        raise RecordingMediaReadinessRejected(
            "recording_media_validation_toolchain_invalid"
        )
    validation_mapping = {
        "profile_version": validation.representation_profile,
        "toolchain_version": normalized_toolchain,
        "output_family_result": "accepted",
        "manifest_coherence_result": "accepted",
        "member_integrity_result": "accepted",
        "exact_profile_result": "accepted",
        "timeline_result": "accepted",
        "terminal_decode_result": "accepted",
        "playback_representation_result": "accepted",
        "evidence_fingerprint": validation.fingerprint(),
    }
    return await _authority_write(
        "record_validation_accepted",
        media_asset_id=media_id,
        processing_attempt_id=attempt_id,
        validation_claim_token=validation_claim_token,
        validation=validation_mapping,
        repository=repository,
        conn=conn,
        disposition="validating",
    )


async def accept_ready(
    *,
    media_id: str,
    attempt_id: str,
    validation_evidence_id: str,
    validation_claim_token: str,
    evidence: (
        RecordingMediaDeliveryReadinessEvidence
        | RecordingMediaReadinessEvidence
        | Mapping[str, Any]
    ),
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    if isinstance(evidence, RecordingMediaDeliveryReadinessEvidence):
        readiness = evidence
    elif isinstance(evidence, RecordingMediaReadinessEvidence):
        readiness = RecordingMediaDeliveryReadinessEvidence.from_validation(evidence)
    else:
        readiness = RecordingMediaDeliveryReadinessEvidence.from_mapping(evidence)
    readiness.validate()
    if readiness.media_id != media_id or readiness.attempt_id != attempt_id:
        raise RecordingMediaReadinessRejected(
            "recording_media_readiness_lineage_conflict"
        )
    return await _authority_write(
        "record_delivery_and_mark_ready",
        media_asset_id=media_id,
        processing_attempt_id=attempt_id,
        validation_evidence_id=validation_evidence_id,
        validation_claim_token=validation_claim_token,
        delivery={
            "authorization_result": "accepted",
            "family_membership_result": "accepted",
            "storage_resolution_result": "accepted",
            "byte_integrity_result": "accepted",
            "storage_coordinates_hidden_result": "accepted",
            "fail_closed_result": "enforced",
            "segment_delivery_traversal_result": "accepted",
            "download_readiness_applicability": (readiness.download_applicability),
            "range_readiness_applicability": (
                readiness.ready_range_validation_applicability
            ),
            "resolver_result": "accepted",
            "gateway_result": "accepted",
            "manifest_delivery_result": "accepted",
            "segment_traversal_result": "accepted",
            "delivered_byte_integrity_result": "accepted",
            "storage_coordinate_hidden_result": "accepted",
            "source_fallback_absent_result": "accepted",
            "download_applicability": readiness.download_applicability,
            "range_applicability": readiness.ready_range_validation_applicability,
            "evidence_fingerprint": readiness.fingerprint(),
        },
        repository=repository,
        conn=conn,
        disposition="ready",
    )


async def record_deterministic_failure(
    *,
    media_id: str,
    attempt_id: str,
    claim_token: str | None,
    validation_claim_token: str | None = None,
    failure_stage: Literal["ingest", "processing", "validation", "delivery"],
    reason_code: str,
    evidence_fingerprint: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    _reason(reason_code)
    _sha(evidence_fingerprint, "recording_media_failure_evidence_invalid")
    return await _authority_write(
        "record_media_failure",
        processing_attempt_id=attempt_id,
        claim_token=claim_token,
        validation_claim_token=validation_claim_token,
        failure_stage=failure_stage,
        reason_code=reason_code,
        evidence_fingerprint=evidence_fingerprint,
        repository=repository,
        conn=conn,
        disposition="failed",
    )


async def require_reconciliation(
    *,
    media_id: str,
    attempt_id: str | None,
    claim_token: str | None,
    validation_claim_token: str | None = None,
    reason_code: str,
    evidence_fingerprint: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    _reason(reason_code)
    _sha(evidence_fingerprint, "recording_media_reconciliation_evidence_invalid")
    return await _authority_write(
        "record_media_reconciliation",
        media_asset_id=media_id,
        processing_attempt_id=attempt_id,
        claim_token=claim_token,
        validation_claim_token=validation_claim_token,
        reason_code=reason_code,
        evidence_fingerprint=evidence_fingerprint,
        repository=repository,
        conn=conn,
        disposition="reconciliation_required",
    )


async def resolve_reconciliation(
    *,
    media_id: str,
    attempt_id: str | None,
    reason_code: str,
    evidence_fingerprint: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    _reason(reason_code)
    _sha(evidence_fingerprint, "recording_media_reconciliation_evidence_invalid")
    return await _authority_write(
        "resolve_media_reconciliation",
        media_asset_id=media_id,
        processing_attempt_id=attempt_id,
        reason_code=reason_code,
        evidence_fingerprint=evidence_fingerprint,
        repository=repository,
        conn=conn,
        disposition="failed",
    )


async def schedule_retry(
    *,
    media_id: str,
    previous_attempt_id: str,
    earliest_proven_safe_state: Literal["ingesting", "processing"],
    prior_attempt_quiescent: bool,
    evidence_fingerprint: str,
    next_attempt_at: Any | None = None,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    if not prior_attempt_quiescent:
        raise RecordingMediaConflict("recording_media_retry_attempt_not_quiescent")
    if earliest_proven_safe_state not in {"ingesting", "processing"}:
        raise RecordingMediaConflict("recording_media_retry_safe_state_invalid")
    _sha(evidence_fingerprint, "recording_media_retry_evidence_invalid")
    return await _authority_write(
        "schedule_media_retry",
        media_asset_id=media_id,
        previous_attempt_id=previous_attempt_id,
        earliest_proven_safe_state=earliest_proven_safe_state,
        next_attempt_at=next_attempt_at,
        reason_code="media_retry_scheduled",
        repository=repository,
        conn=conn,
        disposition=earliest_proven_safe_state,
    )


async def retry_after_transient_failure(
    *,
    media_id: str,
    attempt_id: str,
    claim_token: str | None,
    validation_claim_token: str | None = None,
    failure_stage: Literal["ingest", "processing", "validation", "delivery"],
    reason_code: str,
    evidence_fingerprint: str,
    next_attempt_at: datetime,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:

    if (claim_token is None) == (validation_claim_token is None):
        raise RecordingMediaConflict("recording_media_retry_claim_scope_invalid")
    _reason(reason_code)
    _sha(evidence_fingerprint, "recording_media_retry_evidence_invalid")
    repo = repository or PostgresCanonicalRecordingMediaRepository()
    async with _transaction_scope(repo, conn) as tx:
        if validation_claim_token is not None:
            return await _authority_write(
                "schedule_postprocessing_retry",
                processing_attempt_id=attempt_id,
                validation_claim_token=validation_claim_token,
                expected_stage=failure_stage,
                reason_code=reason_code,
                evidence_fingerprint=evidence_fingerprint,
                next_attempt_at=next_attempt_at,
                repository=repo,
                conn=tx,
                disposition="validating",
            )
        await record_deterministic_failure(
            media_id=media_id,
            attempt_id=attempt_id,
            claim_token=claim_token,
            failure_stage=failure_stage,
            reason_code=reason_code,
            evidence_fingerprint=evidence_fingerprint,
            repository=repo,
            conn=tx,
        )
        return await schedule_retry(
            media_id=media_id,
            previous_attempt_id=attempt_id,
            earliest_proven_safe_state="ingesting",
            prior_attempt_quiescent=True,
            evidence_fingerprint=evidence_fingerprint,
            next_attempt_at=next_attempt_at,
            repository=repo,
            conn=tx,
        )


async def resume_after_orderly_stop(
    *,
    media_id: str,
    attempt_id: str,
    claim_token: str | None,
    validation_claim_token: str | None = None,
    failure_stage: Literal["ingest", "processing", "validation", "delivery"],
    reason_code: str,
    evidence_fingerprint: str,
    next_attempt_at: datetime,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:

    if claim_token is None or validation_claim_token is not None:
        # The final check changes neither source nor output.  Its claim is handed
        # back unfinished, exactly as after a transient failure.
        return await retry_after_transient_failure(
            media_id=media_id,
            attempt_id=attempt_id,
            claim_token=claim_token,
            validation_claim_token=validation_claim_token,
            failure_stage=failure_stage,
            reason_code=reason_code,
            evidence_fingerprint=evidence_fingerprint,
            next_attempt_at=next_attempt_at,
            repository=repository,
            conn=conn,
        )
    repo = repository or PostgresCanonicalRecordingMediaRepository()
    async with _transaction_scope(repo, conn) as tx:
        await require_reconciliation(
            media_id=media_id,
            attempt_id=attempt_id,
            claim_token=claim_token,
            reason_code=reason_code,
            evidence_fingerprint=evidence_fingerprint,
            repository=repo,
            conn=tx,
        )
        await resolve_reconciliation(
            media_id=media_id,
            attempt_id=attempt_id,
            reason_code=reason_code,
            evidence_fingerprint=evidence_fingerprint,
            repository=repo,
            conn=tx,
        )
        return await schedule_retry(
            media_id=media_id,
            previous_attempt_id=attempt_id,
            earliest_proven_safe_state="ingesting",
            prior_attempt_quiescent=True,
            evidence_fingerprint=evidence_fingerprint,
            next_attempt_at=next_attempt_at,
            repository=repo,
            conn=tx,
        )


async def delete_media(
    *,
    media_id: str,
    retention_allows_deletion: bool,
    references_clear: bool,
    active_work_absent: bool,
    lineage_coherent: bool,
    reason_code: str,
    decision_fingerprint: str,
    repository: CanonicalRecordingMediaRepository | None = None,
    conn: Any | None = None,
) -> RecordingMediaOperationResult:
    if not all(
        (
            retention_allows_deletion,
            references_clear,
            active_work_absent,
            lineage_coherent,
        )
    ):
        raise RecordingMediaDeletionBlocked("recording_media_deletion_guard_failed")
    _reason(reason_code)
    _sha(decision_fingerprint, "recording_media_deletion_evidence_invalid")
    return await _authority_write(
        "delete_media_with_cleanup",
        media_asset_id=media_id,
        reason_code=reason_code,
        evidence_fingerprint=decision_fingerprint,
        repository=repository,
        conn=conn,
        disposition="deleted",
    )


async def _authority_write(
    method_name: str,
    *,
    repository: CanonicalRecordingMediaRepository | None,
    conn: Any | None,
    disposition: str,
    **kwargs: Any,
) -> RecordingMediaOperationResult:
    repo = repository or PostgresCanonicalRecordingMediaRepository()
    async with _transaction_scope(repo, conn) as tx:
        method = getattr(repo, method_name)
        row = await method(conn=tx, **kwargs)
        return _operation_result(row, disposition=disposition)


def _validate_intake_basis(
    basis: Mapping[str, Any], promotion_request_id: str
) -> Literal["accepted", "rejected", "reconciliation_required"]:
    if _required(basis, "promotion_request_id", "request_id") != promotion_request_id:
        return "reconciliation_required"
    request_state = str(basis.get("request_state") or "")
    artifact_state = str(basis.get("artifact_state") or "")
    if request_state not in {"processing", "delivered", "receiver_accepted"}:
        return "reconciliation_required"
    if artifact_state == "deleted":
        return "rejected"
    if artifact_state != "promotion_ready":
        return "reconciliation_required"
    if bool(basis.get("artifact_unresolved_conflict")):
        return "reconciliation_required"
    try:
        version = int(basis.get("promotion_ready_version"))
        artifact_version = int(basis.get("artifact_promotion_ready_version"))
    except (TypeError, ValueError):
        return "reconciliation_required"
    if version < 1 or version != artifact_version:
        return "reconciliation_required"
    required_results = {
        "validation_evidence_outcome": {"accepted"},
        "validation_decision_outcome": {"accepted"},
        "review_decision_outcome": {"accepted", "not_required"},
        "moderation_decision_outcome": {"accepted", "not_required"},
        "retention_decision_outcome": {"retained_until_authorized_deletion"},
        "promotion_readiness_decision_outcome": {"promotion_ready"},
    }
    if any(
        str(basis.get(key) or "") not in allowed
        for key, allowed in required_results.items()
    ):
        return "reconciliation_required"
    expected_request_fingerprint = _fingerprint(
        {
            "artifact_id": _required(basis, "artifact_id"),
            "gathering_id": _required(basis, "gathering_id"),
            "recording_id": _required(basis, "recording_id"),
            "promotion_ready_version": version,
            "output_descriptor_id": _required(basis, "output_descriptor_id"),
            "validation_evidence_id": _required(basis, "validation_evidence_id"),
            "readiness_decision_id": _required(
                basis, "promotion_readiness_decision_id"
            ),
        }
    )
    if str(basis.get("request_fingerprint") or "") != expected_request_fingerprint:
        return "reconciliation_required"
    for key in (
        "accepted_source_identity_fingerprint",
        "accepted_source_version_fingerprint",
    ):
        try:
            _sha(basis.get(key), "recording_media_intake_source_evidence_invalid")
        except RecordingMediaConflict:
            return "reconciliation_required"
    return "accepted"


def _source_registration_fingerprint(basis: Mapping[str, Any]) -> str:
    return _fingerprint(
        {
            "artifact_id": basis["artifact_id"],
            "gathering_id": basis["gathering_id"],
            "recording_id": basis["recording_id"],
            "completed_recording_version": basis["completed_recording_version"],
            "promotion_ready_version": basis["promotion_ready_version"],
            "output_descriptor_id": basis["output_descriptor_id"],
            "resolution_version": basis["resolution_version"],
            "resolution_policy_version": basis["resolution_policy_version"],
            "accepted_source_identity_fingerprint": basis[
                "accepted_source_identity_fingerprint"
            ],
            "accepted_source_version_fingerprint": basis[
                "accepted_source_version_fingerprint"
            ],
            "policy_version": MEDIA_POLICY_VERSION,
        }
    )


def _operation_result(value: Any, *, disposition: str) -> RecordingMediaOperationResult:
    if not isinstance(value, Mapping):
        raise RecordingMediaConflict("recording_media_authority_write_failed")
    if bool(value.get("validation_replay_conflict")):
        disposition = "reconciliation_required"
    media_value = value.get("media")
    if isinstance(media_value, Mapping):
        media = RecordingMediaSnapshot.from_mapping(media_value)
    elif (
        value.get("media_id") is not None or value.get("media_asset_id") is not None
    ) and str(value.get("state") or value.get("media_state") or "") in (
        LEGAL_MEDIA_STATES
    ):
        media = RecordingMediaSnapshot.from_mapping(value)
    else:
        media = None
    return RecordingMediaOperationResult(
        disposition=str(value.get("disposition") or disposition),
        media=media,
        intake_id=_optional(value.get("intake_id"))
        or (media.intake_id if media is not None else None),
        media_id=_optional(value.get("media_id") or value.get("media_asset_id"))
        or (media.media_id if media is not None else None),
        processing_attempt_id=_optional(
            value.get("processing_attempt_id") or value.get("attempt_id")
        ),
        output_family_id=_optional(value.get("output_family_id")),
        validation_evidence_id=_optional(value.get("validation_evidence_id")),
        delivery_evidence_id=_optional(value.get("delivery_evidence_id")),
        cleanup_obligation_id=_optional(value.get("cleanup_obligation_id")),
        idempotent=bool(value.get("idempotent")),
    )


def _safe_evidence(
    value: Mapping[str, Any], *, allow_private_storage_locator: bool = False
) -> None:
    for key, nested in value.items():
        normalized = str(key).strip().lower()
        if normalized in _BANNED_EVIDENCE_KEYS and not (
            allow_private_storage_locator and normalized == "storage_locator"
        ):
            raise RecordingMediaConflict("recording_media_evidence_privacy_violation")
        if isinstance(nested, Mapping):
            _safe_evidence(
                nested, allow_private_storage_locator=allow_private_storage_locator
            )


def _fingerprint(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _required(value: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        candidate = str(value.get(key) or "").strip()
        if candidate:
            return candidate
    raise RecordingMediaConflict("recording_media_required_lineage_missing")


def _optional(value: Any) -> str | None:
    candidate = str(value or "").strip()
    return candidate or None


def _boolean(value: Mapping[str, Any], key: str) -> bool:
    raw = value.get(key)
    if not isinstance(raw, bool):
        raise RecordingMediaReadinessRejected(
            "recording_media_readiness_evidence_invalid"
        )
    return raw


def _sha(value: Any, reason_code: str) -> str:
    candidate = str(value or "").strip().lower()
    if not _SHA256.fullmatch(candidate):
        raise RecordingMediaConflict(reason_code)
    return candidate


def _reason(value: str) -> str:
    candidate = str(value or "").strip()
    if not _SAFE_REASON.fullmatch(candidate):
        raise RecordingMediaConflict("recording_media_reason_code_invalid")
    return candidate


__all__ = [
    "LEGAL_MEDIA_STATES",
    "LEGAL_MEDIA_TRANSITIONS",
    "MEDIA_AUTHORITY_VERSION",
    "MEDIA_POLICY_VERSION",
    "REPRESENTATION_PROFILE",
    "PostgresCanonicalRecordingMediaRepository",
    "RecordingMediaAuthorityError",
    "RecordingMediaConflict",
    "RecordingMediaDeletionBlocked",
    "RecordingMediaDeliveryReadinessEvidence",
    "RecordingMediaIntakeRejected",
    "RecordingMediaOperationResult",
    "RecordingMediaReadinessEvidence",
    "RecordingMediaReadinessRejected",
    "RecordingMediaSnapshot",
    "RecordingMediaTransitionError",
    "accept_claimed_intake",
    "accept_ingest_completion",
    "accept_output_family",
    "accept_ready",
    "accept_validation",
    "begin_processing",
    "delete_media",
    "record_deterministic_failure",
    "reconcile_claimed_intake",
    "require_reconciliation",
    "resolve_intake_reconciliation",
    "resolve_reconciliation",
    "resume_after_orderly_stop",
    "retry_after_transient_failure",
    "schedule_retry",
]
