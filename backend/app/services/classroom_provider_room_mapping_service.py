from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import logging
from typing import Any, Mapping

from ..db import pool
from ..repositories import provider_room_mappings as provider_room_mapping_repo
from . import classroom_live_projection_service


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
_MAPPING_PERMITTED_LIVE_STATES = frozenset({"opening", "live"})
_MAPPING_AUTHORITY_SOURCES = (
    "classroom_live_projection_authority",
    "provider_room_mapping_authority",
    "provider_evidence_substrate",
)


class ProviderRoomMappingError(RuntimeError):
    pass


class ProviderRoomMappingMissingError(ProviderRoomMappingError):
    pass


class ProviderRoomMappingAmbiguousError(ProviderRoomMappingError):
    pass


class ProviderRoomMappingInvalidError(ProviderRoomMappingError):
    pass


class ProviderRoomMappingNotAllowedError(ProviderRoomMappingError):
    pass


@dataclass(frozen=True, slots=True)
class ProviderRoomMapping:
    id: str
    provider_name: str
    classroom_id: str
    backend_live_activity_key: str
    provider_room_id: str
    provider_room_name: str | None
    mapping_status: str
    idempotency_key: str

    @property
    def provider_room_for_token(self) -> str:
        return self.provider_room_name or self.provider_room_id


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def live_activity_key(*, classroom_id: str, gathering_id: str) -> str:
    return f"classroom:{classroom_id}:gathering:{gathering_id}"


def _room_id_hash(provider_room_id: str) -> str:
    return hashlib.sha256(provider_room_id.encode("utf-8")).hexdigest()


def provider_room_mapping_idempotency_key(
    *,
    provider_name: str,
    classroom_id: str,
    gathering_id: str,
    provider_room_id: str,
) -> str:
    room_hash = _room_id_hash(provider_room_id)
    return (
        f"provider_room_mapping:{provider_name}:"
        f"classroom:{classroom_id}:gathering:{gathering_id}:"
        f"room_sha256:{room_hash}"
    )


def _safe_mapping_metadata(
    *,
    classroom_id: str,
    gathering_id: str,
    backend_live_activity_key: str,
    provider_room_id: str | None = None,
    provider_room_name: str | None = None,
    live_state: str | None = None,
    result: str,
    reason_code: str | None = None,
    room_creation: bool = False,
) -> dict[str, Any]:
    return {
        "classroom_id": classroom_id,
        "gathering_id": gathering_id,
        "backend_live_activity_key": backend_live_activity_key,
        "provider_room_id_hash": _room_id_hash(provider_room_id)
        if provider_room_id
        else None,
        "provider_room_name_present": bool(provider_room_name),
        "live_state": live_state,
        "result": result,
        "reason_code": reason_code,
        "authority_sources": list(_MAPPING_AUTHORITY_SOURCES),
        "mapping_direction": "classroom_live_to_provider_room",
        "reverse_lookup_authority": False,
        "provider_authority": False,
        "room_creation": bool(room_creation),
        "webhook_mutation": False,
        "worker_mutation": False,
        "replay_mutation": False,
        "attendance_mutation": False,
        "presence_mutation": False,
    }


def _emit_provider_room_mapping_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    gathering_id: str | None = None,
    backend_live_activity_key: str | None = None,
    room_mapping_id: str | None = None,
    live_state: str | None = None,
    reason_code: str | None = None,
    room_creation: bool = False,
) -> None:
    logger.info(
        "classroom_provider_room_mapping_%s",
        event_type,
        extra={
            "classroom_provider_room_mapping": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "backend_live_activity_key": backend_live_activity_key,
                "room_mapping_id": room_mapping_id,
                "live_state": live_state,
                "reason_code": reason_code,
                "mapping_direction": "classroom_live_to_provider_room",
                "reverse_lookup_authority": False,
                "provider_authority": False,
                "provider_room_identifier_logged": False,
                "room_creation": bool(room_creation),
                "room_deletion": False,
                "transport_runtime": False,
                "webhook_mutation": False,
                "worker_mutation": False,
                "replay_mutation": False,
                "attendance_mutation": False,
                "presence_mutation": False,
                "notification_mutation": False,
                "frontend_authority": False,
            }
        },
    )


def _row_to_mapping(
    row: Mapping[str, Any],
    *,
    expected_provider_name: str,
    expected_classroom_id: str,
    expected_backend_live_activity_key: str,
    expected_mapping_statuses: frozenset[str] = frozenset({"active"}),
) -> ProviderRoomMapping:
    provider_name = _normalize_text(row.get("provider_name"))
    classroom_id = _normalize_text(row.get("classroom_id"))
    backend_live_activity_key = _normalize_text(row.get("backend_live_activity_key"))
    provider_room_id = _normalize_text(row.get("provider_room_id"))
    provider_room_name = _normalize_text(row.get("provider_room_name")) or None
    mapping_status = _normalize_text(row.get("mapping_status"))
    mapping_id = _normalize_text(row.get("id"))
    idempotency_key = _normalize_text(row.get("idempotency_key"))

    if provider_name != expected_provider_name:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_provider_mismatch")
    if classroom_id != expected_classroom_id:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_classroom_mismatch")
    if backend_live_activity_key != expected_backend_live_activity_key:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_activity_mismatch")
    if mapping_status not in expected_mapping_statuses:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_inactive")
    if not mapping_id or not provider_room_id or not idempotency_key:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_incomplete")

    return ProviderRoomMapping(
        id=mapping_id,
        provider_name=provider_name,
        classroom_id=classroom_id,
        backend_live_activity_key=backend_live_activity_key,
        provider_room_id=provider_room_id,
        provider_room_name=provider_room_name,
        mapping_status=mapping_status,
        idempotency_key=idempotency_key,
    )


async def resolve_provider_room_mapping(
    *,
    classroom_id: str,
    gathering_id: str,
    provider_name: str = PROVIDER_NAME,
    conn: Any | None = None,
) -> ProviderRoomMapping:
    normalized_provider = _normalize_text(provider_name)
    normalized_classroom_id = _normalize_text(classroom_id)
    normalized_gathering_id = _normalize_text(gathering_id)
    if not normalized_provider or not normalized_classroom_id or not normalized_gathering_id:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_identity_missing")

    backend_live_activity_key = live_activity_key(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    _emit_provider_room_mapping_event(
        event_type="mapping_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
    )
    _emit_provider_room_mapping_event(
        event_type="classroom_identity_resolved",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
    )

    list_kwargs: dict[str, Any] = {
        "provider_name": normalized_provider,
        "classroom_id": normalized_classroom_id,
        "backend_live_activity_key": backend_live_activity_key,
    }
    if conn is not None:
        list_kwargs["conn"] = conn
    rows = await provider_room_mapping_repo.list_active_room_mappings(
        **list_kwargs,
    )
    if not rows:
        _emit_provider_room_mapping_event(
            event_type="mapping_missing",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            reason_code="provider_room_mapping_missing",
        )
        raise ProviderRoomMappingMissingError("provider_room_mapping_missing")
    if len(rows) != 1:
        _emit_provider_room_mapping_event(
            event_type="mapping_failed",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            reason_code="provider_room_mapping_ambiguous",
        )
        raise ProviderRoomMappingAmbiguousError("provider_room_mapping_ambiguous")

    try:
        mapping = _row_to_mapping(
            rows[0],
            expected_provider_name=normalized_provider,
            expected_classroom_id=normalized_classroom_id,
            expected_backend_live_activity_key=backend_live_activity_key,
        )
    except ProviderRoomMappingInvalidError as exc:
        _emit_provider_room_mapping_event(
            event_type="mapping_invalid",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            reason_code=str(exc),
        )
        raise

    _emit_provider_room_mapping_event(
        event_type="provider_room_mapping_resolved",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
        room_mapping_id=mapping.id,
    )
    return mapping


async def resolve_provider_room_mapping_for_gathering(
    *,
    gathering_id: str,
    provider_name: str = PROVIDER_NAME,
    conn: Any | None = None,
) -> ProviderRoomMapping:
    normalized_provider = _normalize_text(provider_name)
    normalized_gathering_id = _normalize_text(gathering_id)
    if not normalized_provider or not normalized_gathering_id:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_identity_missing")

    _emit_provider_room_mapping_event(
        event_type="mapping_requested",
        result="started",
        gathering_id=normalized_gathering_id,
    )

    list_kwargs: dict[str, Any] = {
        "provider_name": normalized_provider,
        "gathering_id": normalized_gathering_id,
    }
    if conn is not None:
        list_kwargs["conn"] = conn
    rows = await provider_room_mapping_repo.list_active_room_mappings_for_gathering(
        **list_kwargs,
    )
    if not rows:
        _emit_provider_room_mapping_event(
            event_type="mapping_missing",
            result="failed_closed",
            gathering_id=normalized_gathering_id,
            reason_code="provider_room_mapping_missing",
        )
        raise ProviderRoomMappingMissingError("provider_room_mapping_missing")
    if len(rows) != 1:
        _emit_provider_room_mapping_event(
            event_type="mapping_failed",
            result="failed_closed",
            gathering_id=normalized_gathering_id,
            reason_code="provider_room_mapping_ambiguous",
        )
        raise ProviderRoomMappingAmbiguousError("provider_room_mapping_ambiguous")

    # The row's own Classroom column and its activity key must agree, and the
    # key's Gathering segment must be the Gathering that was asked for. Building
    # the expected key from the row rather than from a caller-supplied Classroom
    # is what keeps this an integrity check instead of a tautology.
    hosting_classroom_id = _normalize_text(rows[0].get("classroom_id"))
    backend_live_activity_key = live_activity_key(
        classroom_id=hosting_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    try:
        mapping = _row_to_mapping(
            rows[0],
            expected_provider_name=normalized_provider,
            expected_classroom_id=hosting_classroom_id,
            expected_backend_live_activity_key=backend_live_activity_key,
        )
    except ProviderRoomMappingInvalidError as exc:
        _emit_provider_room_mapping_event(
            event_type="mapping_invalid",
            result="failed_closed",
            classroom_id=hosting_classroom_id or None,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            reason_code=str(exc),
        )
        raise

    _emit_provider_room_mapping_event(
        event_type="provider_room_mapping_resolved",
        result="accepted",
        classroom_id=mapping.classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
        room_mapping_id=mapping.id,
    )
    return mapping


async def resolve_provider_room_cleanup_obligation(
    *,
    classroom_id: str,
    gathering_id: str,
    provider_name: str = PROVIDER_NAME,
    conn: Any | None = None,
) -> ProviderRoomMapping:
    normalized_provider = _normalize_text(provider_name)
    normalized_classroom_id = _normalize_text(classroom_id)
    normalized_gathering_id = _normalize_text(gathering_id)
    if not normalized_provider or not normalized_classroom_id or not normalized_gathering_id:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_identity_missing")

    backend_live_activity_key = live_activity_key(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    rows = await provider_room_mapping_repo.list_room_mappings_for_live_activity(
        provider_name=normalized_provider,
        classroom_id=normalized_classroom_id,
        backend_live_activity_key=backend_live_activity_key,
        mapping_statuses=("ending",),
        limit=2,
        conn=conn,
    )
    if not rows:
        raise ProviderRoomMappingMissingError("provider_room_cleanup_obligation_missing")
    if len(rows) != 1:
        raise ProviderRoomMappingAmbiguousError(
            "provider_room_cleanup_obligation_ambiguous"
        )
    return _row_to_mapping(
        rows[0],
        expected_provider_name=normalized_provider,
        expected_classroom_id=normalized_classroom_id,
        expected_backend_live_activity_key=backend_live_activity_key,
        expected_mapping_statuses=frozenset({"ending"}),
    )


async def accept_provider_room_mapping(
    *,
    classroom_id: str,
    gathering_id: str,
    provider_room_id: str,
    provider_room_name: str | None = None,
    provider_name: str = PROVIDER_NAME,
    authorized_live_state: str | None = None,
    evidence_metadata: dict[str, Any] | None = None,
    room_creation: bool = False,
    conn: Any | None = None,
) -> ProviderRoomMapping:
    normalized_provider = _normalize_text(provider_name)
    normalized_classroom_id = _normalize_text(classroom_id)
    normalized_gathering_id = _normalize_text(gathering_id)
    normalized_room_id = _normalize_text(provider_room_id)
    normalized_room_name = _normalize_text(provider_room_name) or None
    if not normalized_provider or not normalized_classroom_id or not normalized_gathering_id:
        raise ProviderRoomMappingInvalidError("provider_room_mapping_identity_missing")
    if not normalized_room_id:
        raise ProviderRoomMappingInvalidError("provider_room_identity_missing")

    backend_live_activity_key = live_activity_key(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    _emit_provider_room_mapping_event(
        event_type="mapping_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
    )

    if authorized_live_state is None:
        live_projection = await classroom_live_projection_service.read_live_projection(
            normalized_classroom_id,
        )
        live_state = live_projection.state
        live_projection_gathering_id = (
            str(live_projection.gathering_id) if live_projection.gathering_id else None
        )
        if live_projection_gathering_id != normalized_gathering_id:
            _emit_provider_room_mapping_event(
                event_type="mapping_failed",
                result="failed_closed",
                classroom_id=normalized_classroom_id,
                gathering_id=normalized_gathering_id,
                backend_live_activity_key=backend_live_activity_key,
                live_state=live_state,
                reason_code="live_gathering_mismatch",
            )
            raise ProviderRoomMappingNotAllowedError("live_gathering_mismatch")
    else:
        live_state = _normalize_text(authorized_live_state)

    if live_state not in _MAPPING_PERMITTED_LIVE_STATES:
        _emit_provider_room_mapping_event(
            event_type="mapping_failed",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            live_state=live_state,
            reason_code="live_lifecycle_not_mapping_eligible",
        )
        raise ProviderRoomMappingNotAllowedError(
            "live_lifecycle_not_mapping_eligible"
        )

    _emit_provider_room_mapping_event(
        event_type="classroom_identity_resolved",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
        live_state=live_state,
    )
    list_kwargs: dict[str, Any] = {
        "provider_name": normalized_provider,
        "classroom_id": normalized_classroom_id,
        "backend_live_activity_key": backend_live_activity_key,
    }
    if conn is not None:
        list_kwargs["conn"] = conn
    existing_rows = await provider_room_mapping_repo.list_active_room_mappings(
        **list_kwargs,
    )
    if len(existing_rows) > 1:
        _emit_provider_room_mapping_event(
            event_type="mapping_failed",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            live_state=live_state,
            reason_code="provider_room_mapping_ambiguous",
        )
        raise ProviderRoomMappingAmbiguousError("provider_room_mapping_ambiguous")
    if existing_rows:
        existing = _row_to_mapping(
            existing_rows[0],
            expected_provider_name=normalized_provider,
            expected_classroom_id=normalized_classroom_id,
            expected_backend_live_activity_key=backend_live_activity_key,
        )
        if existing.provider_room_id != normalized_room_id:
            _emit_provider_room_mapping_event(
                event_type="mapping_failed",
                result="failed_closed",
                classroom_id=normalized_classroom_id,
                gathering_id=normalized_gathering_id,
                backend_live_activity_key=backend_live_activity_key,
                room_mapping_id=existing.id,
                live_state=live_state,
                reason_code="provider_room_mapping_conflict",
            )
            raise ProviderRoomMappingAmbiguousError("provider_room_mapping_conflict")
        mapping = existing
        persisted = False
    else:
        idempotency_key = provider_room_mapping_idempotency_key(
            provider_name=normalized_provider,
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            provider_room_id=normalized_room_id,
        )
        metadata = {
            **(evidence_metadata or {}),
            **_safe_mapping_metadata(
                classroom_id=normalized_classroom_id,
                gathering_id=normalized_gathering_id,
                backend_live_activity_key=backend_live_activity_key,
                provider_room_id=normalized_room_id,
                provider_room_name=normalized_room_name,
                live_state=live_state,
                result="accepted",
                room_creation=room_creation,
            ),
            "accepted_at_runtime_utc": _utc_now().isoformat(),
        }
        if conn is not None:
            row = await provider_room_mapping_repo.persist_room_mapping_evidence(
                provider_name=normalized_provider,
                classroom_id=normalized_classroom_id,
                backend_live_activity_key=backend_live_activity_key,
                provider_room_id=normalized_room_id,
                provider_room_name=normalized_room_name,
                idempotency_key=idempotency_key,
                evidence_metadata=metadata,
                conn=conn,
            )
            mapping = _row_to_mapping(
                row,
                expected_provider_name=normalized_provider,
                expected_classroom_id=normalized_classroom_id,
                expected_backend_live_activity_key=backend_live_activity_key,
            )
            await provider_room_mapping_repo.append_mapping_audit_event(
                provider_name=normalized_provider,
                room_mapping_id=mapping.id,
                audit_metadata=metadata,
                conn=conn,
            )
        else:
            async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
                try:
                    row = await provider_room_mapping_repo.persist_room_mapping_evidence(
                        provider_name=normalized_provider,
                        classroom_id=normalized_classroom_id,
                        backend_live_activity_key=backend_live_activity_key,
                        provider_room_id=normalized_room_id,
                        provider_room_name=normalized_room_name,
                        idempotency_key=idempotency_key,
                        evidence_metadata=metadata,
                        conn=owned_conn,
                    )
                    mapping = _row_to_mapping(
                        row,
                        expected_provider_name=normalized_provider,
                        expected_classroom_id=normalized_classroom_id,
                        expected_backend_live_activity_key=backend_live_activity_key,
                    )
                    await provider_room_mapping_repo.append_mapping_audit_event(
                        provider_name=normalized_provider,
                        room_mapping_id=mapping.id,
                        audit_metadata=metadata,
                        conn=owned_conn,
                    )
                    await owned_conn.commit()
                except Exception:
                    await owned_conn.rollback()
                    raise
        persisted = True

    if persisted:
        _emit_provider_room_mapping_event(
            event_type="evidence_persisted",
            result="accepted",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            backend_live_activity_key=backend_live_activity_key,
            room_mapping_id=mapping.id,
            live_state=live_state,
            room_creation=room_creation,
        )
    _emit_provider_room_mapping_event(
        event_type="provider_room_mapping_resolved",
        result="accepted" if persisted else "reused",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        backend_live_activity_key=backend_live_activity_key,
        room_mapping_id=mapping.id,
        live_state=live_state,
        room_creation=room_creation,
    )
    return mapping
