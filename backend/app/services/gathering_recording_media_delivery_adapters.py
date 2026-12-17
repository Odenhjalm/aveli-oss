"""Concrete private adapters for RP4-I governed delivery readiness.

These adapters intentionally mount no HTTP route.  They bridge the neutral
Media delivery service to canonical repository metadata and protected local
storage while keeping authorization material and storage locators private.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import importlib
import secrets
from typing import Any, Mapping

from ..db import pool
from .gathering_recording_media_delivery import (
    GovernedMediaOutputMember,
    GovernedRecordingMediaOutputFamily,
    ProtectedMediaMemberRead,
    RecordingMediaDeliveryAdapterFailure,
    RecordingMediaDeliveryRequest,
    ResolvedMediaByteRange,
)
from .gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
    RecordingMediaStorageFailure,
)


@dataclass(frozen=True, slots=True)
class _ReadinessCapability:
    media_id: str
    processing_attempt_id: str
    output_family_id: str
    nonce: str = field(repr=False)


class InternalRecordingMediaReadinessAuthorizer:
    """Mints one in-process capability for one exact readiness probe."""

    def __init__(self) -> None:
        self._issued: dict[str, tuple[str, str, str]] = {}

    def issue(
        self,
        *,
        media_id: str,
        processing_attempt_id: str,
        output_family_id: str,
    ) -> object:
        nonce = secrets.token_urlsafe(32)
        self._issued[_capability_digest(nonce)] = (
            media_id,
            processing_attempt_id,
            output_family_id,
        )
        return _ReadinessCapability(
            media_id,
            processing_attempt_id,
            output_family_id,
            nonce,
        )

    async def authorize(self, request: RecordingMediaDeliveryRequest) -> None:
        capability = request.authorization_context
        if request.purpose != "readiness_probe" or not isinstance(
            capability, _ReadinessCapability
        ):
            raise RecordingMediaDeliveryAdapterFailure(
                "rejected",
                "recording_media_delivery_readiness_capability_required",
            )
        expected = self._issued.get(_capability_digest(capability.nonce))
        actual = (
            request.media_id,
            request.processing_attempt_id,
            request.output_family_id,
        )
        capability_lineage = (
            capability.media_id,
            capability.processing_attempt_id,
            capability.output_family_id,
        )
        if expected is None or expected != actual or capability_lineage != actual:
            raise RecordingMediaDeliveryAdapterFailure(
                "rejected",
                "recording_media_delivery_readiness_capability_invalid",
            )
        # Single-use issuance prevents a readiness capability from becoming a
        # durable delivery grant.  The controlled probe resolves once and then
        # traverses the accepted family under that resolved authority.
        del self._issued[_capability_digest(capability.nonce)]


class RepositoryRecordingMediaOutputFamilyResolver:
    def __init__(self, *, repository: Any | None = None, connection_pool: Any = pool):
        self._repository = repository
        self._connection_pool = connection_pool

    async def resolve_current_family(
        self,
        request: RecordingMediaDeliveryRequest,
    ) -> GovernedRecordingMediaOutputFamily:
        repository = self._repository or _repository()
        async with self._connection_pool.connection() as conn:
            value = await repository.load_delivery_family(
                media_id=request.media_id,
                processing_attempt_id=request.processing_attempt_id,
                output_family_id=request.output_family_id,
                conn=conn,
            )
        if not isinstance(value, Mapping):
            raise RecordingMediaDeliveryAdapterFailure(
                "rejected", "recording_media_delivery_family_not_found"
            )
        members_value = value.get("members")
        if not isinstance(members_value, (list, tuple)):
            raise RecordingMediaDeliveryAdapterFailure(
                "reconciliation_required",
                "recording_media_delivery_family_members_unknown",
            )
        members = tuple(_member(item) for item in members_value)
        return GovernedRecordingMediaOutputFamily(
            media_id=_required(value, "media_id"),
            processing_attempt_id=_required(value, "processing_attempt_id"),
            output_family_id=_required(value, "output_family_id"),
            lifecycle_state=_required(value, "lifecycle_state", "media_state"),
            is_current=_strict_bool(value.get("is_current")),
            entry_member_reference=_required(value, "entry_member_reference"),
            members=members,
            policy_version=_required(value, "policy_version"),
            playback_profile=_required(
                value, "playback_profile", "representation_profile"
            ),
        )


class ProtectedLocalRecordingMediaDeliveryGateway:
    """Resolves one authorized member to private storage and rechecks integrity."""

    def __init__(
        self,
        *,
        storage: ProtectedRecordingMediaStorage,
        repository: Any | None = None,
        connection_pool: Any = pool,
    ) -> None:
        self._storage = storage
        self._repository = repository
        self._connection_pool = connection_pool

    async def read_member(
        self,
        *,
        media_id: str,
        processing_attempt_id: str,
        output_family_id: str,
        member_reference: str,
        byte_range: ResolvedMediaByteRange | None,
    ) -> ProtectedMediaMemberRead:
        repository = self._repository or _repository()
        async with self._connection_pool.connection() as conn:
            value = await repository.load_delivery_member_storage(
                media_id=media_id,
                processing_attempt_id=processing_attempt_id,
                output_family_id=output_family_id,
                member_reference=member_reference,
                conn=conn,
            )
        if not isinstance(value, Mapping):
            raise RecordingMediaDeliveryAdapterFailure(
                "rejected", "recording_media_delivery_member_not_found"
            )
        expected = (media_id, processing_attempt_id, output_family_id, member_reference)
        actual = (
            _required(value, "media_id"),
            _required(value, "processing_attempt_id"),
            _required(value, "output_family_id"),
            _required(value, "member_reference"),
        )
        if actual != expected or not _strict_bool(value.get("is_current")):
            raise RecordingMediaDeliveryAdapterFailure(
                "reconciliation_required",
                "recording_media_delivery_member_lineage_conflict",
            )
        storage_locator = _required(value, "storage_locator")
        logical_uri = _required(value, "logical_uri", "logical_name")
        content_type = _required(value, "content_type")
        expected_sha256 = _required(value, "sha256", "sha256_digest").lower()
        try:
            expected_byte_count = int(value.get("byte_count"))
        except (TypeError, ValueError) as exc:
            raise RecordingMediaDeliveryAdapterFailure(
                "reconciliation_required",
                "recording_media_delivery_member_integrity_unknown",
            ) from exc
        try:
            observed = await self._storage.inspect(
                storage_locator=storage_locator,
                logical_name=logical_uri,
                content_type=content_type,
            )
            if (
                observed.sha256 != expected_sha256
                or observed.byte_count != expected_byte_count
                or observed.storage_version != _required(value, "storage_version")
            ):
                raise RecordingMediaDeliveryAdapterFailure(
                    "reconciliation_required",
                    "recording_media_delivery_stored_integrity_conflict",
                )
            range_header = (
                None
                if byte_range is None
                else f"bytes={byte_range.start}-{byte_range.end_inclusive}"
            )
            delivered = await self._storage.read(
                storage_locator=storage_locator,
                content_type=content_type,
                range_header=range_header,
            )
        except RecordingMediaDeliveryAdapterFailure:
            raise
        except RecordingMediaStorageFailure as exc:
            outcome = (
                exc.outcome
                if exc.outcome in {"rejected", "retryable", "reconciliation_required"}
                else "reconciliation_required"
            )
            # The storage module speaks a closed vocabulary of literal reason
            # codes and `_from_store` already strips the store's own words, so
            # carrying the reason through surfaces which of the nine failures
            # fell without letting a coordinate past this boundary.  Its own
            # docstring states the rule this line now honours: "Callers read the
            # reason code, so the translation keeps the word."  The `outcome`
            # mapping above is deliberately unchanged.
            raise RecordingMediaDeliveryAdapterFailure(
                outcome,
                exc.reason_code,
            ) from exc
        return ProtectedMediaMemberRead(
            body=delivered.content,
            stored_byte_count=observed.byte_count,
            stored_sha256=observed.sha256,
            delivered_sha256=hashlib.sha256(delivered.content).hexdigest(),
            range_start=(byte_range.start if byte_range is not None else None),
            range_end_inclusive=(
                byte_range.end_inclusive if byte_range is not None else None
            ),
        )


def _repository() -> Any:
    return importlib.import_module("app.repositories.gathering_recording_media")


def _member(value: Any) -> GovernedMediaOutputMember:
    if not isinstance(value, Mapping):
        raise RecordingMediaDeliveryAdapterFailure(
            "reconciliation_required",
            "recording_media_delivery_family_member_unknown",
        )
    try:
        byte_count = int(value.get("byte_count"))
    except (TypeError, ValueError) as exc:
        raise RecordingMediaDeliveryAdapterFailure(
            "reconciliation_required",
            "recording_media_delivery_family_member_unknown",
        ) from exc
    logical_uri_value = value.get("logical_uri")
    logical_uri = (
        str(logical_uri_value).strip() if logical_uri_value is not None else None
    )
    return GovernedMediaOutputMember(
        member_reference=_required(value, "member_reference"),
        kind=_required(value, "kind", "member_kind"),  # type: ignore[arg-type]
        logical_uri=logical_uri,
        content_type=_required(value, "content_type"),
        byte_count=byte_count,
        sha256_digest=_required(value, "sha256", "sha256_digest"),
    )


def _required(value: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        candidate = str(value.get(key) or "").strip()
        if candidate:
            return candidate
    raise RecordingMediaDeliveryAdapterFailure(
        "reconciliation_required",
        "recording_media_delivery_adapter_value_missing",
    )


def _strict_bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise RecordingMediaDeliveryAdapterFailure(
            "reconciliation_required",
            "recording_media_delivery_adapter_value_invalid",
        )
    return value


def _capability_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


__all__ = [
    "InternalRecordingMediaReadinessAuthorizer",
    "ProtectedLocalRecordingMediaDeliveryGateway",
    "RepositoryRecordingMediaOutputFamilyResolver",
]
