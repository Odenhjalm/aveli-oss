from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import logging
from typing import Any, Mapping

from ..db import pool
from ..repositories import provider_room_mappings as provider_room_mapping_repo
from . import classroom_live_projection_service
from . import classroom_provider_room_mapping_service as mapping_service
from . import livekit


logger = logging.getLogger(__name__)

PROVIDER_NAME = mapping_service.PROVIDER_NAME
_ROOM_CREATION_ELIGIBLE_STATES = frozenset({"opening", "live"})
_AUTHORITY_SOURCES = (
    "classroom_live_broadcast_authority",
    "live_projection_authority",
    "provider_executable_authority",
    "provider_room_mapping_authority",
    "provider_evidence_substrate",
)


class ProviderRoomLifecycleError(RuntimeError):
    pass


class ProviderRoomLifecycleInvalidError(ProviderRoomLifecycleError):
    pass


class ProviderRoomLifecycleNotAllowedError(ProviderRoomLifecycleError):
    pass


class ProviderRoomLifecycleProviderError(ProviderRoomLifecycleError):
    pass


class ProviderRoomLifecycleStartError(ProviderRoomLifecycleError):
    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code
        self.provider_effect_observed = True


@dataclass(frozen=True, slots=True)
class ProviderRoomLifecycleDecision:
    status: str
    reason_code: str
    provider_name: str = PROVIDER_NAME
    room_mapping_id: str | None = None
    live_state: str | None = None
    provider_effect_observed: bool = False


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _provider_room_name(*, classroom_id: str, gathering_id: str) -> str:
    live_activity_key = mapping_service.live_activity_key(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    digest = _sha256(f"{PROVIDER_NAME}:{live_activity_key}")[:32]
    return f"aveli-live-{digest}"


def _safe_metadata(
    *,
    action: str,
    result: str,
    classroom_id: str,
    gathering_id: str,
    live_state: str | None,
    reason_code: str,
    provider_room_id: str | None = None,
    provider_room_name: str | None = None,
) -> dict[str, Any]:
    backend_live_activity_key = mapping_service.live_activity_key(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    return {
        "provider_name": PROVIDER_NAME,
        "room_lifecycle_action": action,
        "result": result,
        "reason_code": reason_code,
        "classroom_id": classroom_id,
        "gathering_id": gathering_id,
        "backend_live_activity_key": backend_live_activity_key,
        "backend_live_activity_key_hash": _sha256(backend_live_activity_key),
        "provider_room_id_hash": _sha256(provider_room_id)
        if provider_room_id
        else None,
        "provider_room_name_present": bool(provider_room_name),
        "live_state": live_state,
        "authority_sources": list(_AUTHORITY_SOURCES),
        "provider_authority": False,
        "provider_room_identifier_logged": False,
        "provider_secret_logged": False,
        "provider_owns_classroom": False,
        "provider_owns_live": False,
        "product_truth_mutation": False,
        "classroom_mutation": False,
        "live_projection_mutation": False,
        "recording_mutation": False,
        "replay_mutation": False,
        "conversation_mutation": False,
        "course_material_mutation": False,
        "teacher_board_mutation": False,
        "notification_mutation": False,
        "frontend_mutation": False,
        "observed_at_runtime_utc": _utc_now().isoformat(),
    }


def _emit_lifecycle_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    gathering_id: str | None = None,
    room_mapping_id: str | None = None,
    live_state: str | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_provider_room_lifecycle_%s",
        event_type,
        extra={
            "classroom_provider_room_lifecycle": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "room_mapping_id": room_mapping_id,
                "live_state": live_state,
                "reason_code": reason_code,
                "provider_room_identifier_logged": False,
                "provider_secret_logged": False,
                "provider_authority": False,
                "product_truth_mutation": False,
                "classroom_mutation": False,
                "live_projection_mutation": False,
                "recording_mutation": False,
                "replay_mutation": False,
                "conversation_mutation": False,
                "course_material_mutation": False,
                "teacher_board_mutation": False,
                "notification_mutation": False,
                "frontend_mutation": False,
            }
        },
    )


def _normalize_identity(
    *,
    classroom_id: str,
    gathering_id: str,
) -> tuple[str, str]:
    normalized_classroom_id = _normalize_text(classroom_id)
    normalized_gathering_id = _normalize_text(gathering_id)
    if not normalized_classroom_id or not normalized_gathering_id:
        raise ProviderRoomLifecycleInvalidError("provider_room_lifecycle_identity_missing")
    return normalized_classroom_id, normalized_gathering_id


async def _live_state_for_classroom_gathering(
    *,
    classroom_id: str,
    gathering_id: str,
) -> str:
    live_projection = await classroom_live_projection_service.read_live_projection(
        classroom_id,
    )
    projection_gathering_id = (
        str(live_projection.gathering_id) if live_projection.gathering_id else None
    )
    if projection_gathering_id != gathering_id:
        raise ProviderRoomLifecycleNotAllowedError("live_gathering_mismatch")
    return live_projection.state


async def _append_runtime_evidence(
    *,
    room_mapping_id: str,
    metadata: dict[str, Any],
    evidence_status: str = "accepted",
    provider_reference_id: str | None = None,
    conn: Any | None = None,
) -> str:
    if conn is not None:
        runtime_evidence = (
            await provider_room_mapping_repo.append_room_lifecycle_runtime_evidence(
                provider_name=PROVIDER_NAME,
                room_mapping_id=room_mapping_id,
                evidence_status=evidence_status,
                provider_reference_id=provider_reference_id,
                evidence_hash=_sha256(provider_reference_id)
                if provider_reference_id
                else None,
                evidence_metadata=metadata,
                conn=conn,
            )
        )
        runtime_evidence_id = str(runtime_evidence["id"])
        await provider_room_mapping_repo.append_mapping_audit_event(
            provider_name=PROVIDER_NAME,
            room_mapping_id=room_mapping_id,
            audit_event_type="provider_evidence_persisted",
            runtime_evidence_id=runtime_evidence_id,
            audit_metadata=metadata,
            conn=conn,
        )
        return runtime_evidence_id

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        try:
            runtime_evidence = (
                await provider_room_mapping_repo.append_room_lifecycle_runtime_evidence(
                    provider_name=PROVIDER_NAME,
                    room_mapping_id=room_mapping_id,
                    evidence_status=evidence_status,
                    provider_reference_id=provider_reference_id,
                    evidence_hash=_sha256(provider_reference_id)
                    if provider_reference_id
                    else None,
                    evidence_metadata=metadata,
                    conn=owned_conn,
                )
            )
            runtime_evidence_id = str(runtime_evidence["id"])
            await provider_room_mapping_repo.append_mapping_audit_event(
                provider_name=PROVIDER_NAME,
                room_mapping_id=room_mapping_id,
                audit_event_type="provider_evidence_persisted",
                runtime_evidence_id=runtime_evidence_id,
                audit_metadata=metadata,
                conn=owned_conn,
            )
            await owned_conn.commit()
        except Exception:
            await owned_conn.rollback()
            raise
    return runtime_evidence_id


async def _append_failure_evidence(
    *,
    failure_scope: str,
    failure_code: str,
    metadata: dict[str, Any],
    room_mapping_id: str | None = None,
    conn: Any | None = None,
) -> str:
    if conn is not None:
        failure_evidence = (
            await provider_room_mapping_repo.append_room_lifecycle_failure_evidence(
                provider_name=PROVIDER_NAME,
                failure_scope=failure_scope,
                failure_code=failure_code,
                room_mapping_id=room_mapping_id,
                evidence_metadata=metadata,
                conn=conn,
            )
        )
        failure_evidence_id = str(failure_evidence["id"])
        await provider_room_mapping_repo.append_mapping_audit_event(
            provider_name=PROVIDER_NAME,
            room_mapping_id=room_mapping_id,
            audit_event_type="failure_state_changed",
            failure_evidence_id=failure_evidence_id,
            audit_metadata=metadata,
            conn=conn,
        )
        return failure_evidence_id

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        try:
            failure_evidence = (
                await provider_room_mapping_repo.append_room_lifecycle_failure_evidence(
                    provider_name=PROVIDER_NAME,
                    failure_scope=failure_scope,
                    failure_code=failure_code,
                    room_mapping_id=room_mapping_id,
                    evidence_metadata=metadata,
                    conn=owned_conn,
                )
            )
            failure_evidence_id = str(failure_evidence["id"])
            await provider_room_mapping_repo.append_mapping_audit_event(
                provider_name=PROVIDER_NAME,
                room_mapping_id=room_mapping_id,
                audit_event_type="failure_state_changed",
                failure_evidence_id=failure_evidence_id,
                audit_metadata=metadata,
                conn=owned_conn,
            )
            await owned_conn.commit()
        except Exception:
            await owned_conn.rollback()
            raise
    return failure_evidence_id


async def _append_cleanup_evidence(
    *,
    cleanup_status: str,
    reason_code: str,
    metadata: dict[str, Any],
    room_mapping_id: str | None = None,
    failure_evidence_id: str | None = None,
    conn: Any | None = None,
) -> str:
    if conn is not None:
        cleanup_evidence = (
            await provider_room_mapping_repo.append_room_cleanup_evidence(
                provider_name=PROVIDER_NAME,
                cleanup_status=cleanup_status,
                reason_code=reason_code,
                room_mapping_id=room_mapping_id,
                failure_evidence_id=failure_evidence_id,
                evidence_metadata=metadata,
                conn=conn,
            )
        )
        cleanup_evidence_id = str(cleanup_evidence["id"])
        await provider_room_mapping_repo.append_mapping_audit_event(
            provider_name=PROVIDER_NAME,
            room_mapping_id=room_mapping_id,
            audit_event_type="cleanup_state_changed",
            failure_evidence_id=failure_evidence_id,
            cleanup_evidence_id=cleanup_evidence_id,
            audit_metadata=metadata,
            conn=conn,
        )
        return cleanup_evidence_id

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        try:
            cleanup_evidence_id = await _append_cleanup_evidence(
                cleanup_status=cleanup_status,
                reason_code=reason_code,
                metadata=metadata,
                room_mapping_id=room_mapping_id,
                failure_evidence_id=failure_evidence_id,
                conn=owned_conn,
            )
            await owned_conn.commit()
        except Exception:
            await owned_conn.rollback()
            raise
    return cleanup_evidence_id


async def _append_failure_evidence_safely(
    *,
    failure_scope: str,
    failure_code: str,
    metadata: dict[str, Any],
    room_mapping_id: str | None = None,
    conn: Any | None = None,
) -> None:
    try:
        await _append_failure_evidence(
            failure_scope=failure_scope,
            failure_code=failure_code,
            metadata=metadata,
            room_mapping_id=room_mapping_id,
            conn=conn,
        )
    except Exception:
        logger.exception(
            "classroom_provider_room_lifecycle_failure_evidence_failed",
            extra={
                "classroom_provider_room_lifecycle": {
                    "event_type": "failure_evidence_failed",
                    "result": "failed_closed",
                    "provider_name": PROVIDER_NAME,
                    "room_mapping_id": room_mapping_id,
                    "reason_code": failure_code,
                    "provider_room_identifier_logged": False,
                    "product_truth_mutation": False,
                }
            },
        )


def _active_or_ended_row_id(row: Mapping[str, Any]) -> str | None:
    row_id = _normalize_text(row.get("id"))
    return row_id or None


async def create_provider_room_for_live(
    *,
    classroom_id: str,
    gathering_id: str,
    reason_code: str = "provider_room_lifecycle_create_requested",
    authorized_live_state: str | None = None,
    conn: Any | None = None,
) -> ProviderRoomLifecycleDecision:
    normalized_classroom_id, normalized_gathering_id = _normalize_identity(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    if authorized_live_state is None:
        live_state = await _live_state_for_classroom_gathering(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
        )
    else:
        live_state = _normalize_text(authorized_live_state)
    if live_state not in _ROOM_CREATION_ELIGIBLE_STATES:
        _emit_lifecycle_event(
            event_type="room_mapping_rejected",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=live_state,
            reason_code="live_lifecycle_not_room_creation_eligible",
        )
        raise ProviderRoomLifecycleNotAllowedError(
            "live_lifecycle_not_room_creation_eligible"
        )

    try:
        existing_mapping = await mapping_service.resolve_provider_room_mapping(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            provider_name=PROVIDER_NAME,
            conn=conn,
        )
    except mapping_service.ProviderRoomMappingMissingError:
        existing_mapping = None

    if existing_mapping is not None:
        expected_room_name = _provider_room_name(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
        )
        if existing_mapping.provider_room_name != expected_room_name:
            raise ProviderRoomLifecycleInvalidError(
                "provider_room_mapping_name_mismatch"
            )
        _emit_lifecycle_event(
            event_type="room_created",
            result="reused",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            room_mapping_id=existing_mapping.id,
            live_state=live_state,
            reason_code=reason_code,
        )
        return ProviderRoomLifecycleDecision(
            status="reused",
            reason_code="provider_room_mapping_reused",
            room_mapping_id=existing_mapping.id,
            live_state=live_state,
        )

    provider_room_name = _provider_room_name(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    requested_metadata = _safe_metadata(
        action="create",
        result="requested",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        live_state=live_state,
        reason_code=reason_code,
        provider_room_name=provider_room_name,
    )
    _emit_lifecycle_event(
        event_type="room_creation_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        live_state=live_state,
        reason_code=reason_code,
    )
    try:
        provider_room = await livekit.create_room(
            provider_room_name,
            metadata=requested_metadata,
        )
    except livekit.LiveKitRESTError as exc:
        failure_metadata = _safe_metadata(
            action="create",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=live_state,
            reason_code=exc.reason_code,
            provider_room_name=provider_room_name,
        )
        await _append_failure_evidence_safely(
            failure_scope="transport",
            failure_code=exc.reason_code,
            metadata=failure_metadata,
            conn=conn,
        )
        _emit_lifecycle_event(
            event_type="provider_failure",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=live_state,
            reason_code=exc.reason_code,
        )
        raise ProviderRoomLifecycleProviderError(exc.reason_code) from exc

    accepted_metadata = _safe_metadata(
        action="create",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        live_state=live_state,
        reason_code=reason_code,
        provider_room_id=provider_room.provider_room_id,
        provider_room_name=provider_room.provider_room_name,
    )
    if (
        _normalize_text(provider_room.provider_room_name) != provider_room_name
        or not _normalize_text(provider_room.provider_room_id)
    ):
        raise ProviderRoomLifecycleStartError(
            "provider_room_returned_name_mismatch"
        )
    try:
        mapping = await mapping_service.accept_provider_room_mapping(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            provider_room_id=provider_room.provider_room_id,
            provider_room_name=provider_room.provider_room_name,
            provider_name=PROVIDER_NAME,
            authorized_live_state=live_state,
            evidence_metadata=accepted_metadata,
            room_creation=True,
            conn=conn,
        )
        if mapping.provider_room_name != provider_room_name:
            raise ProviderRoomLifecycleInvalidError(
                "provider_room_mapping_name_mismatch"
            )
        await _append_runtime_evidence(
            room_mapping_id=mapping.id,
            metadata=accepted_metadata,
            provider_reference_id=provider_room.provider_room_id,
            conn=conn,
        )
    except Exception as exc:
        failure_code = (
            str(exc)
            if isinstance(exc, mapping_service.ProviderRoomMappingError)
            else "provider_room_start_transaction_failed"
        )
        _emit_lifecycle_event(
            event_type="room_mapping_rejected",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=live_state,
            reason_code=failure_code,
        )
        raise ProviderRoomLifecycleStartError(failure_code) from exc
    _emit_lifecycle_event(
        event_type="room_mapping_accepted",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        live_state=live_state,
        reason_code=reason_code,
    )
    _emit_lifecycle_event(
        event_type="room_created",
        result="accepted" if not provider_room.reused else "reused",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        live_state=live_state,
        reason_code=reason_code,
    )
    return ProviderRoomLifecycleDecision(
        status="created" if not provider_room.reused else "reused",
        reason_code="provider_room_available",
        room_mapping_id=mapping.id,
        live_state=live_state,
        provider_effect_observed=True,
    )


async def _find_closed_mapping(
    *,
    classroom_id: str,
    gathering_id: str,
) -> str | None:
    backend_live_activity_key = mapping_service.live_activity_key(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    rows = await provider_room_mapping_repo.list_room_mappings_for_live_activity(
        provider_name=PROVIDER_NAME,
        classroom_id=classroom_id,
        backend_live_activity_key=backend_live_activity_key,
        mapping_statuses=("ended", "cleanup_eligible", "cleaned_up"),
        limit=2,
    )
    if len(rows) > 1:
        raise ProviderRoomLifecycleNotAllowedError("provider_room_mapping_ambiguous")
    if not rows:
        return None
    return _active_or_ended_row_id(rows[0])


async def _append_cleanup_outcome_evidence_safely(
    *,
    cleanup_status: str,
    reason_code: str,
    metadata: dict[str, Any],
    room_mapping_id: str | None = None,
    failure_code: str | None = None,
    stamp_cleaned_up: bool = False,
) -> None:
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            try:
                failure_evidence_id = None
                if failure_code is not None:
                    failure_evidence_id = await _append_failure_evidence(
                        failure_scope="cleanup",
                        failure_code=failure_code,
                        metadata=metadata,
                        room_mapping_id=room_mapping_id,
                        conn=conn,
                    )
                await _append_cleanup_evidence(
                    cleanup_status=cleanup_status,
                    reason_code=reason_code,
                    metadata=metadata,
                    room_mapping_id=room_mapping_id,
                    failure_evidence_id=failure_evidence_id,
                    conn=conn,
                )
                if stamp_cleaned_up and room_mapping_id:
                    await provider_room_mapping_repo.compare_and_set_room_mapping_status(
                        provider_name=PROVIDER_NAME,
                        room_mapping_id=room_mapping_id,
                        expected_status="ending",
                        target_status="cleaned_up",
                        evidence_metadata=metadata,
                        conn=conn,
                    )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
    except Exception:
        logger.exception(
            "classroom_provider_room_lifecycle_cleanup_evidence_failed",
            extra={
                "classroom_provider_room_lifecycle": {
                    "event_type": "cleanup_evidence_failed",
                    "result": "failed_closed",
                    "provider_name": PROVIDER_NAME,
                    "room_mapping_id": room_mapping_id,
                    "reason_code": reason_code,
                    "provider_room_identifier_logged": False,
                    "product_truth_mutation": False,
                }
            },
        )


async def cleanup_provider_room_after_failed_start(
    *,
    classroom_id: str,
    gathering_id: str,
    reason_code: str = "provider_room_start_transaction_rolled_back",
) -> ProviderRoomLifecycleDecision:
    normalized_classroom_id, normalized_gathering_id = _normalize_identity(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    expected_room_name = _provider_room_name(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )

    mapping: mapping_service.ProviderRoomMapping | None = None
    try:
        live_state = await _live_state_for_classroom_gathering(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
        )
        try:
            mapping = await mapping_service.resolve_provider_room_mapping(
                classroom_id=normalized_classroom_id,
                gathering_id=normalized_gathering_id,
                provider_name=PROVIDER_NAME,
            )
        except mapping_service.ProviderRoomMappingMissingError:
            mapping = None
    except Exception:
        metadata = _safe_metadata(
            action="failed_start_cleanup",
            result="skipped",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=None,
            reason_code="provider_room_start_cleanup_ambiguous",
            provider_room_name=expected_room_name,
        )
        await _append_cleanup_outcome_evidence_safely(
            cleanup_status="skipped",
            reason_code="provider_room_start_cleanup_ambiguous",
            metadata=metadata,
        )
        return ProviderRoomLifecycleDecision(
            status="cleanup_deferred",
            reason_code="provider_room_start_cleanup_ambiguous",
        )

    exact_active_mapping = (
        mapping is not None and mapping.provider_room_name == expected_room_name
    )
    if live_state == "live" and exact_active_mapping:
        metadata = _safe_metadata(
            action="failed_start_cleanup",
            result="skipped",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=live_state,
            reason_code="provider_room_start_commit_confirmed",
            provider_room_id=mapping.provider_room_id,
            provider_room_name=expected_room_name,
        )
        await _append_cleanup_outcome_evidence_safely(
            cleanup_status="skipped",
            reason_code="provider_room_start_commit_confirmed",
            metadata=metadata,
            room_mapping_id=mapping.id,
        )
        return ProviderRoomLifecycleDecision(
            status="preserved",
            reason_code="provider_room_start_commit_confirmed",
            room_mapping_id=mapping.id,
            live_state=live_state,
        )

    if mapping is not None or live_state == "live":
        metadata = _safe_metadata(
            action="failed_start_cleanup",
            result="skipped",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            live_state=live_state,
            reason_code="provider_room_start_cleanup_ambiguous",
            provider_room_id=mapping.provider_room_id if mapping else None,
            provider_room_name=expected_room_name,
        )
        await _append_cleanup_outcome_evidence_safely(
            cleanup_status="skipped",
            reason_code="provider_room_start_cleanup_ambiguous",
            metadata=metadata,
            room_mapping_id=mapping.id if mapping else None,
        )
        return ProviderRoomLifecycleDecision(
            status="cleanup_deferred",
            reason_code="provider_room_start_cleanup_ambiguous",
            room_mapping_id=mapping.id if mapping else None,
            live_state=live_state,
        )

    cleanup_metadata = _safe_metadata(
        action="failed_start_cleanup",
        result="requested",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        live_state=live_state,
        reason_code=reason_code,
        provider_room_name=expected_room_name,
    )
    try:
        shutdown_result = await livekit.end_room(
            expected_room_name,
            reason=reason_code,
        )
    except livekit.LiveKitRESTError as exc:
        failure_metadata = {
            **cleanup_metadata,
            "result": "failed_closed",
            "reason_code": exc.reason_code,
        }
        await _append_cleanup_outcome_evidence_safely(
            cleanup_status="failed_closed",
            reason_code=exc.reason_code,
            metadata=failure_metadata,
            failure_code=exc.reason_code,
        )
        return ProviderRoomLifecycleDecision(
            status="cleanup_deferred",
            reason_code=exc.reason_code,
            live_state=live_state,
            provider_effect_observed=True,
        )

    cleanup_reason = (
        "provider_room_start_cleanup_not_found"
        if shutdown_result.already_closed
        else "provider_room_start_cleanup_completed"
    )
    completed_metadata = {
        **cleanup_metadata,
        "result": "accepted",
        "reason_code": cleanup_reason,
    }
    await _append_cleanup_outcome_evidence_safely(
        cleanup_status="cleaned_up",
        reason_code=cleanup_reason,
        metadata=completed_metadata,
    )
    return ProviderRoomLifecycleDecision(
        status="already_absent" if shutdown_result.already_closed else "cleaned_up",
        reason_code=cleanup_reason,
        live_state=live_state,
        provider_effect_observed=True,
    )


async def prepare_provider_room_shutdown_for_live(
    *,
    classroom_id: str,
    gathering_id: str,
    reason_code: str = "provider_room_lifecycle_shutdown_requested",
    authorized_live_state: str | None = None,
    conn: Any,
) -> ProviderRoomLifecycleDecision:
    normalized_classroom_id, normalized_gathering_id = _normalize_identity(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    if authorized_live_state is None:
        live_state = await _live_state_for_classroom_gathering(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
        )
    else:
        live_state = _normalize_text(authorized_live_state)
    if live_state != "live":
        raise ProviderRoomLifecycleNotAllowedError(
            "live_lifecycle_not_room_shutdown_eligible"
        )

    mapping = await mapping_service.resolve_provider_room_mapping(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        provider_name=PROVIDER_NAME,
        conn=conn,
    )
    expected_room_name = _provider_room_name(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    if mapping.provider_room_name != expected_room_name:
        raise ProviderRoomLifecycleInvalidError("provider_room_mapping_name_mismatch")

    shutdown_metadata = _safe_metadata(
        action="shutdown",
        result="requested",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        live_state=live_state,
        reason_code=reason_code,
        provider_room_id=mapping.provider_room_id,
        provider_room_name=expected_room_name,
    )
    ending_mapping = await provider_room_mapping_repo.mark_room_mapping_ending(
        provider_name=PROVIDER_NAME,
        room_mapping_id=mapping.id,
        evidence_metadata=shutdown_metadata,
        conn=conn,
    )
    await provider_room_mapping_repo.append_mapping_audit_event(
        provider_name=PROVIDER_NAME,
        room_mapping_id=mapping.id,
        audit_event_type="room_mapping_state_changed",
        audit_metadata=shutdown_metadata,
        conn=conn,
    )
    await _append_cleanup_evidence(
        cleanup_status="eligible",
        reason_code="provider_room_cleanup_requested",
        metadata=shutdown_metadata,
        room_mapping_id=mapping.id,
        conn=conn,
    )
    return ProviderRoomLifecycleDecision(
        status="ending",
        reason_code="provider_room_cleanup_obligation_durable",
        room_mapping_id=str(ending_mapping["id"]),
        live_state=live_state,
    )


async def shutdown_provider_room_for_live(
    *,
    classroom_id: str,
    gathering_id: str,
    reason_code: str = "provider_room_lifecycle_shutdown_requested",
) -> ProviderRoomLifecycleDecision:
    normalized_classroom_id, normalized_gathering_id = _normalize_identity(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    try:
        live_state = await _live_state_for_classroom_gathering(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
        )
    except ProviderRoomLifecycleNotAllowedError:
        live_state = None

    try:
        mapping = await mapping_service.resolve_provider_room_cleanup_obligation(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            provider_name=PROVIDER_NAME,
        )
    except mapping_service.ProviderRoomMappingMissingError:
        closed_mapping_id = await _find_closed_mapping(
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
        )
        if closed_mapping_id is not None:
            _emit_lifecycle_event(
                event_type="room_shutdown_completed",
                result="reused",
                classroom_id=normalized_classroom_id,
                gathering_id=normalized_gathering_id,
                room_mapping_id=closed_mapping_id,
                live_state=live_state,
                reason_code="provider_room_mapping_already_closed",
            )
            return ProviderRoomLifecycleDecision(
                status="already_closed",
                reason_code="provider_room_mapping_already_closed",
                room_mapping_id=closed_mapping_id,
                live_state=live_state,
            )
        raise ProviderRoomLifecycleNotAllowedError(
            "provider_room_cleanup_obligation_missing"
        )

    expected_room_name = _provider_room_name(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    if mapping.provider_room_name != expected_room_name:
        raise ProviderRoomLifecycleInvalidError("provider_room_mapping_name_mismatch")

    shutdown_metadata = _safe_metadata(
        action="shutdown",
        result="requested",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        live_state=live_state,
        reason_code=reason_code,
        provider_room_id=mapping.provider_room_id,
        provider_room_name=expected_room_name,
    )
    _emit_lifecycle_event(
        event_type="room_shutdown_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        live_state=live_state,
        reason_code=reason_code,
    )
    try:
        shutdown_result = await livekit.end_room(
            expected_room_name,
            reason=reason_code,
        )
    except livekit.LiveKitRESTError as exc:
        failure_metadata = {
            **shutdown_metadata,
            "result": "failed_closed",
            "reason_code": exc.reason_code,
        }
        await _append_cleanup_outcome_evidence_safely(
            cleanup_status="failed_closed",
            reason_code=exc.reason_code,
            metadata=failure_metadata,
            room_mapping_id=mapping.id,
            failure_code=exc.reason_code,
        )
        _emit_lifecycle_event(
            event_type="provider_failure",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            room_mapping_id=mapping.id,
            live_state=live_state,
            reason_code=exc.reason_code,
        )
        raise ProviderRoomLifecycleProviderError(exc.reason_code) from exc

    cleanup_reason = (
        "provider_room_cleanup_not_found"
        if shutdown_result.already_closed
        else "provider_room_cleanup_attempt_succeeded"
    )
    completed_metadata = {
        **shutdown_metadata,
        "result": "accepted",
        "reason_code": cleanup_reason,
    }
    await _append_cleanup_outcome_evidence_safely(
        cleanup_status="cleaned_up",
        reason_code=cleanup_reason,
        metadata=completed_metadata,
        room_mapping_id=mapping.id,
        stamp_cleaned_up=True,
    )
    _emit_lifecycle_event(
        event_type="room_shutdown_completed",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        live_state=live_state,
        reason_code=reason_code,
    )
    return ProviderRoomLifecycleDecision(
        status="already_absent" if shutdown_result.already_closed else "delete_accepted",
        reason_code=cleanup_reason,
        room_mapping_id=mapping.id,
        live_state=live_state,
    )
