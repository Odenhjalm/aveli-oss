"""Protected source resolution for canonical Recording-derived Media.

Media re-resolves the exact source accepted by Artifact Authority and proves
that its identity and version are unchanged at use time.  Provider and storage
coordinates stay behind the protected fetcher and never enter Media DTOs,
events, or logs.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Mapping

from .gathering_recording_artifact_source_resolver import (
    OpaqueRecordingOutputDescriptor,
    ProtectedSourceLease,
    RecordingArtifactSourceResolver,
    SourceResolutionFailure,
)
from .gathering_recording_artifact_worker import (
    ProtectedDescriptorCoordinates,
    build_protected_source_fetcher,
)


class RecordingMediaSourceFailure(RuntimeError):
    """Privacy-safe Media-owned source resolution result."""

    def __init__(self, outcome: str, reason_code: str) -> None:
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True, repr=False)
class RecordingMediaSourceRegistration:
    media_id: str
    artifact_id: str
    gathering_id: str
    recording_id: str
    completed_recording_version: int
    artifact_attempt_id: str
    segment_id: str
    start_evidence_decision_id: str
    terminal_evidence_decision_id: str
    descriptor_id: str
    resolution_version: int
    resolution_policy_version: str
    source_evidence_status: str
    accepted_source_identity_fingerprint: str
    accepted_source_version_fingerprint: str
    accepted_source_sha256_digest: str
    accepted_source_byte_count: int
    accepted_source_duration_ms: int
    provider_name: str
    provider_object_identity: str
    storage_namespace: str | None
    storage_object_key: str | None
    storage_object_version: str | None
    size_hint_bytes: int | None

    @classmethod
    def from_mapping(
        cls, value: Mapping[str, Any]
    ) -> "RecordingMediaSourceRegistration":
        try:
            completed_version = int(value.get("completed_recording_version"))
            resolution_version = int(value.get("resolution_version"))
            size_value = value.get("size_hint_bytes")
            size_hint = int(size_value) if size_value is not None else None
        except (TypeError, ValueError) as exc:
            raise RecordingMediaSourceFailure(
                "reconciliation_required",
                "recording_media_source_registration_version_invalid",
            ) from exc
        registration = cls(
            media_id=_required(value, "media_id"),
            artifact_id=_required(value, "artifact_id"),
            gathering_id=_required(value, "gathering_id"),
            recording_id=_required(value, "recording_id"),
            completed_recording_version=completed_version,
            artifact_attempt_id=_required(value, "artifact_attempt_id", "attempt_id"),
            segment_id=_required(value, "segment_id"),
            start_evidence_decision_id=_required(value, "start_evidence_decision_id"),
            terminal_evidence_decision_id=_required(
                value, "terminal_evidence_decision_id"
            ),
            descriptor_id=_required(value, "descriptor_id", "output_descriptor_id"),
            resolution_version=resolution_version,
            resolution_policy_version=_required(value, "resolution_policy_version"),
            source_evidence_status=_required(value, "source_evidence_status"),
            accepted_source_identity_fingerprint=_sha256(
                value.get("accepted_source_identity_fingerprint"),
                "recording_media_source_identity_fingerprint_invalid",
            ),
            accepted_source_version_fingerprint=_sha256(
                value.get("accepted_source_version_fingerprint"),
                "recording_media_source_version_fingerprint_invalid",
            ),
            accepted_source_sha256_digest=_sha256(
                value.get("accepted_source_sha256_digest"),
                "recording_media_source_sha256_invalid",
            ),
            accepted_source_byte_count=_positive_integer(
                value.get("accepted_source_byte_count"),
                "recording_media_source_byte_count_invalid",
            ),
            accepted_source_duration_ms=_positive_integer(
                value.get("accepted_source_duration_ms"),
                "recording_media_source_duration_invalid",
            ),
            provider_name=_required(value, "provider_name"),
            provider_object_identity=_required(value, "provider_object_identity"),
            storage_namespace=_optional(value.get("storage_namespace")),
            storage_object_key=_optional(value.get("storage_object_key")),
            storage_object_version=_optional(value.get("storage_object_version")),
            size_hint_bytes=size_hint,
        )
        if completed_version < 1 or resolution_version < 1:
            raise RecordingMediaSourceFailure(
                "reconciliation_required",
                "recording_media_source_registration_version_invalid",
            )
        return registration

    def opaque_descriptor(self) -> OpaqueRecordingOutputDescriptor:
        return OpaqueRecordingOutputDescriptor(
            descriptor_id=self.descriptor_id,
            gathering_id=self.gathering_id,
            recording_id=self.recording_id,
            completed_recording_version=self.completed_recording_version,
            attempt_id=self.artifact_attempt_id,
            segment_id=self.segment_id,
            start_evidence_decision_id=self.start_evidence_decision_id,
            terminal_evidence_decision_id=self.terminal_evidence_decision_id,
            resolution_version=self.resolution_version,
            resolution_policy_version=self.resolution_policy_version,
            source_evidence_status=self.source_evidence_status,
        )

    def protected_coordinates(self) -> ProtectedDescriptorCoordinates:
        return ProtectedDescriptorCoordinates(
            descriptor_id=self.descriptor_id,
            provider_name=self.provider_name,
            provider_object_identity=self.provider_object_identity,
            storage_namespace=self.storage_namespace,
            storage_object_key=self.storage_object_key,
            storage_object_version=self.storage_object_version,
            size_hint_bytes=self.size_hint_bytes,
        )

    @property
    def accepted_source_duration_seconds(self) -> float:
        return self.accepted_source_duration_ms / 1000.0


@dataclass(frozen=True, slots=True, repr=False)
class RecordingMediaSourceLease:
    registration: RecordingMediaSourceRegistration
    protected: ProtectedSourceLease

    @property
    def local_path(self) -> Path:
        return self.protected.material.local_path

    @property
    def authoritative_size_bytes(self) -> int:
        return self.protected.material.authoritative_size_bytes


class RecordingMediaSourceResolver:
    """Media-owned use-time check over Artifact's protected source mechanics."""

    def __init__(
        self,
        *,
        source_root: Path,
        wrap_client: Callable[[Any], Any] | None = None,
    ) -> None:
        self._source_root = source_root
        self._wrap_client = wrap_client

    @asynccontextmanager
    async def open(
        self, registration: RecordingMediaSourceRegistration
    ) -> AsyncIterator[RecordingMediaSourceLease]:
        fetcher = build_protected_source_fetcher(
            coordinates=registration.protected_coordinates(),
            local_root=self._source_root,
            wrap_client=self._wrap_client,
        )
        resolver = RecordingArtifactSourceResolver(fetcher)
        try:
            async with resolver.open(registration.opaque_descriptor()) as lease:
                self._assert_registered_source(registration, lease)
                yield RecordingMediaSourceLease(registration, lease)
                await resolver.confirm_unchanged(lease)
        except SourceResolutionFailure as exc:
            raise RecordingMediaSourceFailure(
                exc.outcome,
                _media_reason(exc.reason_code),
            ) from exc

    @staticmethod
    def _assert_registered_source(
        registration: RecordingMediaSourceRegistration,
        lease: ProtectedSourceLease,
    ) -> None:
        identity = hashlib.sha256(
            lease.material.source_identity.encode("utf-8")
        ).hexdigest()
        version = hashlib.sha256(
            lease.material.source_version.encode("utf-8")
        ).hexdigest()
        if identity != registration.accepted_source_identity_fingerprint:
            raise RecordingMediaSourceFailure(
                "reconciliation_required",
                "recording_media_source_identity_conflict",
            )
        if version != registration.accepted_source_version_fingerprint:
            raise RecordingMediaSourceFailure(
                "reconciliation_required",
                "recording_media_source_version_conflict",
            )
        if lease.material.authoritative_size_bytes < 1:
            raise RecordingMediaSourceFailure(
                "rejected",
                "recording_media_source_empty",
            )
        if (
            lease.material.authoritative_size_bytes
            != registration.accepted_source_byte_count
        ):
            raise RecordingMediaSourceFailure(
                "reconciliation_required",
                "recording_media_source_byte_count_conflict",
            )


def _media_reason(reason_code: str) -> str:
    suffix = str(reason_code or "").strip()
    if suffix.startswith("artifact_"):
        suffix = suffix[len("artifact_") :]
    return f"recording_media_{suffix or 'source_resolution_failure'}"


def _required(value: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        candidate = str(value.get(key) or "").strip()
        if candidate:
            return candidate
    raise RecordingMediaSourceFailure(
        "reconciliation_required",
        "recording_media_source_registration_incomplete",
    )


def _optional(value: Any) -> str | None:
    candidate = str(value or "").strip()
    return candidate or None


def _sha256(value: Any, reason_code: str) -> str:
    candidate = str(value or "").strip().lower()
    if len(candidate) != 64 or any(c not in "0123456789abcdef" for c in candidate):
        raise RecordingMediaSourceFailure("reconciliation_required", reason_code)
    return candidate


def _positive_integer(value: Any, reason_code: str) -> int:
    try:
        candidate = int(value)
    except (TypeError, ValueError) as exc:
        raise RecordingMediaSourceFailure(
            "reconciliation_required", reason_code
        ) from exc
    if candidate < 1:
        raise RecordingMediaSourceFailure("reconciliation_required", reason_code)
    return candidate


__all__ = [
    "RecordingMediaSourceFailure",
    "RecordingMediaSourceLease",
    "RecordingMediaSourceRegistration",
    "RecordingMediaSourceResolver",
]
