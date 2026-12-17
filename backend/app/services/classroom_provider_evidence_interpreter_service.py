from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Mapping

from ..db import pool
from ..repositories import provider_evidence_interpreter as interpreter_repo


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
RETRY_DELAY_SECONDS = 60
_AUTHORITY_SOURCES = (
    "provider_worker_queue_authority",
    "provider_evidence_substrate",
    "provider_consumer_gates",
)
_EVENT_PROFILES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "room_started": ("timing", "provider_event_understood", ("live_projection",)),
    "room_finished": ("timing", "provider_event_understood", ("live_projection",)),
    "participant_joined": (
        "transport",
        "provider_event_understood",
        ("presence", "attendance"),
    ),
    "participant_left": (
        "transport",
        "provider_event_understood",
        ("presence", "attendance"),
    ),
    "participant_connection_aborted": (
        "transport",
        "provider_event_understood",
        ("presence",),
    ),
    "track_published": ("transport", "provider_event_understood", ("live_projection",)),
    "track_unpublished": ("transport", "provider_event_understood", ("live_projection",)),
    "ingress_started": ("transport", "provider_event_understood", ("live_projection",)),
    "ingress_ended": ("transport", "provider_event_understood", ("live_projection",)),
    "egress_started": (
        "recording",
        "provider_event_understood",
        ("recording_artifact", "replay"),
    ),
    "egress_updated": (
        "recording",
        "provider_event_understood",
        ("recording_artifact", "replay"),
    ),
    "egress_ended": (
        "recording",
        "provider_event_understood",
        ("recording_artifact", "replay"),
    ),
}


class ProviderEvidenceInterpreterRetryableError(RuntimeError):
    reason_code = "provider_interpreter_retryable_error"


class ProviderEvidenceInterpreterPermanentError(RuntimeError):
    reason_code = "provider_interpreter_permanent_error"


@dataclass(frozen=True, slots=True)
class ProviderEvidenceInterpreterDecision:
    status: str
    reason_code: str
    queue_id: str | None = None
    classification: str | None = None
    runtime_evidence_id: str | None = None
    handoff_evidence_ids: tuple[str, ...] = ()
    failure_evidence_id: str | None = None
    cleanup_evidence_id: str | None = None


@dataclass(frozen=True, slots=True)
class _InterpretationProfile:
    classification: str
    evidence_kind: str
    evidence_status: str
    reason_code: str
    consumer_surfaces: tuple[str, ...] = ()
    terminal_queue_status: str = "succeeded"


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _metadata(
    *,
    queue_row: Mapping[str, Any],
    classification: str,
    reason_code: str,
    consumer_surfaces: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "provider_name": PROVIDER_NAME,
        "queue_id": _normalize_text(queue_row.get("id")),
        "webhook_event_evidence_id": _normalize_text(
            queue_row.get("webhook_event_evidence_id")
        )
        or None,
        "runtime_evidence_source_id": _normalize_text(
            queue_row.get("runtime_evidence_id")
        )
        or None,
        "provider_event_id": _normalize_text(queue_row.get("provider_event_id"))
        or None,
        "event_type": _normalize_text(queue_row.get("webhook_event_type"))
        or None,
        "payload_hash": _normalize_text(queue_row.get("webhook_payload_hash"))
        or None,
        "classification": classification,
        "reason_code": reason_code,
        "consumer_surfaces": list(consumer_surfaces),
        "consumer_gate_status": "blocked_no_consumer_gate",
        "authority_sources": list(_AUTHORITY_SOURCES),
        "raw_payload_persisted": False,
        "raw_payload_logged": False,
        "provider_secret_persisted": False,
        "provider_secret_logged": False,
        "product_truth_mutation": False,
        "live_projection_mutation": False,
        "classroom_mutation": False,
        "replay_mutation": False,
        "attendance_mutation": False,
        "presence_mutation": False,
        "notification_mutation": False,
        "conversation_mutation": False,
        "consumer_activation": False,
    }


def _emit_interpreter_event(
    *,
    event_type: str,
    result: str,
    queue_id: str | None = None,
    classification: str | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_provider_evidence_interpreter_%s",
        event_type,
        extra={
            "classroom_provider_evidence_interpreter": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "queue_id": queue_id,
                "classification": classification,
                "reason_code": reason_code,
                "raw_payload_logged": False,
                "provider_secret_logged": False,
                "product_truth_mutation": False,
                "live_projection_mutation": False,
                "classroom_mutation": False,
                "replay_mutation": False,
                "attendance_mutation": False,
                "presence_mutation": False,
                "notification_mutation": False,
                "conversation_mutation": False,
                "consumer_activation": False,
            }
        },
    )


def _profile_for_queue_row(
    queue_row: Mapping[str, Any],
) -> _InterpretationProfile:
    webhook_event_id = _normalize_text(queue_row.get("webhook_event_evidence_id"))
    runtime_evidence_id = _normalize_text(queue_row.get("runtime_evidence_id"))
    if not webhook_event_id and not runtime_evidence_id:
        return _InterpretationProfile(
            classification="provider_event_inconsistent",
            evidence_kind="error",
            evidence_status="failed_closed",
            reason_code="provider_interpreter_missing_source",
            terminal_queue_status="dead_lettered",
        )
    if runtime_evidence_id and not webhook_event_id:
        return _InterpretationProfile(
            classification="provider_event_duplicate",
            evidence_kind="error",
            evidence_status="rejected",
            reason_code="provider_interpreter_runtime_source_already_interpreted",
        )

    acceptance_status = _normalize_text(queue_row.get("webhook_acceptance_status"))
    replay_status = _normalize_text(queue_row.get("webhook_replay_status"))
    event_type = _normalize_text(queue_row.get("webhook_event_type"))
    provider_event_id = _normalize_text(queue_row.get("provider_event_id"))

    if acceptance_status == "duplicate" or replay_status == "duplicate":
        return _InterpretationProfile(
            classification="provider_event_duplicate",
            evidence_kind="error",
            evidence_status="rejected",
            reason_code="provider_interpreter_duplicate_evidence",
        )
    if acceptance_status == "unsupported" or replay_status == "unsupported_event":
        return _InterpretationProfile(
            classification="provider_event_unsupported",
            evidence_kind="error",
            evidence_status="failed_closed",
            reason_code="provider_interpreter_unsupported_evidence",
            terminal_queue_status="dead_lettered",
        )
    if acceptance_status == "stale" or replay_status == "stale_after_backend_change":
        return _InterpretationProfile(
            classification="provider_event_stale",
            evidence_kind="error",
            evidence_status="failed_closed",
            reason_code="provider_interpreter_stale_evidence",
            terminal_queue_status="dead_lettered",
        )
    if acceptance_status != "accepted":
        return _InterpretationProfile(
            classification="provider_event_inconsistent",
            evidence_kind="error",
            evidence_status="failed_closed",
            reason_code="provider_interpreter_unaccepted_evidence",
            terminal_queue_status="dead_lettered",
        )
    if not provider_event_id or not event_type:
        return _InterpretationProfile(
            classification="provider_event_incomplete",
            evidence_kind="error",
            evidence_status="failed_closed",
            reason_code="provider_interpreter_incomplete_evidence",
            terminal_queue_status="dead_lettered",
        )

    event_profile = _EVENT_PROFILES.get(event_type)
    if event_profile is None:
        return _InterpretationProfile(
            classification="provider_event_unsupported",
            evidence_kind="error",
            evidence_status="failed_closed",
            reason_code="provider_interpreter_event_type_unsupported",
            terminal_queue_status="dead_lettered",
        )
    evidence_kind, classification, consumer_surfaces = event_profile
    return _InterpretationProfile(
        classification=classification,
        evidence_kind=evidence_kind,
        evidence_status="accepted",
        reason_code="provider_interpreter_ready_for_consumer_gate",
        consumer_surfaces=consumer_surfaces,
    )


async def _append_interpretation(
    *,
    queue_row: Mapping[str, Any],
    profile: _InterpretationProfile,
    conn: Any,
) -> tuple[str, tuple[str, ...]]:
    metadata = _metadata(
        queue_row=queue_row,
        classification=profile.classification,
        reason_code=profile.reason_code,
        consumer_surfaces=profile.consumer_surfaces,
    )
    runtime_evidence = await interpreter_repo.append_runtime_evidence(
        provider_name=PROVIDER_NAME,
        evidence_kind=profile.evidence_kind,
        evidence_status=profile.evidence_status,
        provider_reference_id=_normalize_text(queue_row.get("provider_event_id"))
        or None,
        evidence_hash=_normalize_text(queue_row.get("webhook_payload_hash")) or None,
        evidence_metadata=metadata,
        conn=conn,
    )
    runtime_evidence_id = str(runtime_evidence["id"])
    await interpreter_repo.append_audit_event(
        provider_name=PROVIDER_NAME,
        audit_event_type="provider_evidence_persisted",
        queue_id=str(queue_row["id"]),
        runtime_evidence_id=runtime_evidence_id,
        audit_metadata=metadata,
        conn=conn,
    )

    handoff_ids: list[str] = []
    for consumer_surface in profile.consumer_surfaces:
        handoff = await interpreter_repo.append_downstream_handoff_evidence(
            consumer_surface=consumer_surface,
            queue_id=str(queue_row["id"]),
            runtime_evidence_id=runtime_evidence_id,
            handoff_status="blocked_no_consumer_gate",
            reason_code="provider_consumer_gate_inactive",
            evidence_metadata=metadata,
            conn=conn,
        )
        handoff_id = str(handoff["id"])
        handoff_ids.append(handoff_id)
        await interpreter_repo.append_audit_event(
            provider_name=PROVIDER_NAME,
            audit_event_type="handoff_evidence_recorded",
            queue_id=str(queue_row["id"]),
            runtime_evidence_id=runtime_evidence_id,
            handoff_evidence_id=handoff_id,
            audit_metadata=metadata,
            conn=conn,
        )
    return runtime_evidence_id, tuple(handoff_ids)


async def _dead_letter_queue(
    *,
    queue_row: Mapping[str, Any],
    profile: _InterpretationProfile,
    conn: Any,
) -> str:
    metadata = _metadata(
        queue_row=queue_row,
        classification=profile.classification,
        reason_code=profile.reason_code,
        consumer_surfaces=profile.consumer_surfaces,
    )
    failure = await interpreter_repo.append_failure_evidence(
        provider_name=PROVIDER_NAME,
        queue_id=str(queue_row["id"]),
        failure_code=profile.reason_code,
        failure_status="failed_closed",
        evidence_metadata=metadata,
        conn=conn,
    )
    failure_id = str(failure["id"])
    await interpreter_repo.mark_queue_dead_lettered(
        queue_id=str(queue_row["id"]),
        last_error_code=profile.reason_code,
        conn=conn,
    )
    await interpreter_repo.append_audit_event(
        provider_name=PROVIDER_NAME,
        audit_event_type="failure_state_changed",
        queue_id=str(queue_row["id"]),
        failure_evidence_id=failure_id,
        audit_metadata=metadata,
        conn=conn,
    )
    return failure_id


async def _mark_queue_succeeded(
    *,
    queue_row: Mapping[str, Any],
    profile: _InterpretationProfile,
    conn: Any,
) -> None:
    await interpreter_repo.mark_queue_succeeded(
        queue_id=str(queue_row["id"]),
        conn=conn,
    )
    await interpreter_repo.append_audit_event(
        provider_name=PROVIDER_NAME,
        audit_event_type="queue_state_changed",
        queue_id=str(queue_row["id"]),
        audit_metadata=_metadata(
            queue_row=queue_row,
            classification=profile.classification,
            reason_code=profile.reason_code,
            consumer_surfaces=profile.consumer_surfaces,
        ),
        conn=conn,
    )


async def _schedule_retry_or_dead_letter(
    *,
    queue_row: Mapping[str, Any],
    reason_code: str,
    conn: Any,
) -> ProviderEvidenceInterpreterDecision:
    attempts = int(queue_row.get("attempts") or 0)
    max_attempts = int(queue_row.get("max_attempts") or 0)
    profile = _InterpretationProfile(
        classification="provider_event_retryable",
        evidence_kind="error",
        evidence_status="failed_closed",
        reason_code=reason_code,
        terminal_queue_status="retry_scheduled",
    )
    metadata = _metadata(
        queue_row=queue_row,
        classification=profile.classification,
        reason_code=reason_code,
    )
    if attempts >= max_attempts:
        failure = await interpreter_repo.append_failure_evidence(
            provider_name=PROVIDER_NAME,
            queue_id=str(queue_row["id"]),
            failure_code="provider_interpreter_retry_exhausted",
            failure_status="failed_closed",
            evidence_metadata=metadata,
            conn=conn,
        )
        failure_id = str(failure["id"])
        await interpreter_repo.mark_queue_dead_lettered(
            queue_id=str(queue_row["id"]),
            last_error_code="provider_interpreter_retry_exhausted",
            conn=conn,
        )
        await interpreter_repo.append_audit_event(
            provider_name=PROVIDER_NAME,
            audit_event_type="failure_state_changed",
            queue_id=str(queue_row["id"]),
            failure_evidence_id=failure_id,
            audit_metadata=metadata,
            conn=conn,
        )
        return ProviderEvidenceInterpreterDecision(
            status="dead_lettered",
            reason_code="provider_interpreter_retry_exhausted",
            queue_id=str(queue_row["id"]),
            classification="provider_event_retryable",
            failure_evidence_id=failure_id,
        )

    await interpreter_repo.schedule_queue_retry(
        queue_id=str(queue_row["id"]),
        last_error_code=reason_code,
        retry_delay_seconds=RETRY_DELAY_SECONDS,
        conn=conn,
    )
    await interpreter_repo.append_audit_event(
        provider_name=PROVIDER_NAME,
        audit_event_type="retry_state_changed",
        queue_id=str(queue_row["id"]),
        audit_metadata=metadata,
        conn=conn,
    )
    return ProviderEvidenceInterpreterDecision(
        status="retry_scheduled",
        reason_code=reason_code,
        queue_id=str(queue_row["id"]),
        classification="provider_event_retryable",
    )


async def process_next_provider_evidence(
    *,
    provider_name: str = PROVIDER_NAME,
) -> ProviderEvidenceInterpreterDecision:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            queue_row = await interpreter_repo.claim_next_queue_item(
                provider_name=provider_name,
                conn=conn,
            )
            if queue_row is None:
                await conn.commit()
                return ProviderEvidenceInterpreterDecision(
                    status="idle",
                    reason_code="provider_interpreter_no_queued_evidence",
                )

            _emit_interpreter_event(
                event_type="evidence_dequeued",
                result="processing",
                queue_id=str(queue_row["id"]),
            )
            await interpreter_repo.append_audit_event(
                provider_name=provider_name,
                audit_event_type="queue_state_changed",
                queue_id=str(queue_row["id"]),
                audit_metadata={
                    "provider_name": provider_name,
                    "queue_id": str(queue_row["id"]),
                    "queue_status": "processing",
                    "raw_payload_logged": False,
                    "provider_secret_logged": False,
                    "product_truth_mutation": False,
                },
                conn=conn,
            )
            _emit_interpreter_event(
                event_type="interpretation_started",
                result="processing",
                queue_id=str(queue_row["id"]),
            )

            try:
                profile = _profile_for_queue_row(queue_row)
            except ProviderEvidenceInterpreterRetryableError as exc:
                decision = await _schedule_retry_or_dead_letter(
                    queue_row=queue_row,
                    reason_code=str(exc) or exc.reason_code,
                    conn=conn,
                )
                await conn.commit()
                _emit_interpreter_event(
                    event_type=decision.status,
                    result=decision.status,
                    queue_id=decision.queue_id,
                    classification=decision.classification,
                    reason_code=decision.reason_code,
                )
                return decision

            runtime_evidence_id, handoff_ids = await _append_interpretation(
                queue_row=queue_row,
                profile=profile,
                conn=conn,
            )
            failure_id: str | None = None
            if profile.terminal_queue_status == "dead_lettered":
                failure_id = await _dead_letter_queue(
                    queue_row=queue_row,
                    profile=profile,
                    conn=conn,
                )
                status = "dead_lettered"
            else:
                await _mark_queue_succeeded(
                    queue_row=queue_row,
                    profile=profile,
                    conn=conn,
                )
                status = "succeeded"
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_interpreter_event(
        event_type="interpretation_completed",
        result=status,
        queue_id=str(queue_row["id"]),
        classification=profile.classification,
        reason_code=profile.reason_code,
    )
    return ProviderEvidenceInterpreterDecision(
        status=status,
        reason_code=profile.reason_code,
        queue_id=str(queue_row["id"]),
        classification=profile.classification,
        runtime_evidence_id=runtime_evidence_id,
        handoff_evidence_ids=handoff_ids,
        failure_evidence_id=failure_id,
    )


async def cleanup_provider_evidence_queue(
    *,
    queue_id: str,
    reason_code: str = "provider_interpreter_cleanup_completed",
    provider_name: str = PROVIDER_NAME,
) -> ProviderEvidenceInterpreterDecision:
    metadata = {
        "provider_name": provider_name,
        "queue_id": queue_id,
        "reason_code": reason_code,
        "cleanup_scope": "queue",
        "raw_payload_logged": False,
        "provider_secret_logged": False,
        "product_truth_mutation": False,
    }
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            cleanup = await interpreter_repo.append_cleanup_evidence(
                provider_name=provider_name,
                queue_id=queue_id,
                reason_code=reason_code,
                cleanup_status="cleaned_up",
                evidence_metadata=metadata,
                conn=conn,
            )
            cleanup_id = str(cleanup["id"])
            await interpreter_repo.mark_queue_cleaned_up(
                queue_id=queue_id,
                conn=conn,
            )
            await interpreter_repo.append_audit_event(
                provider_name=provider_name,
                audit_event_type="cleanup_state_changed",
                queue_id=queue_id,
                cleanup_evidence_id=cleanup_id,
                audit_metadata=metadata,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_interpreter_event(
        event_type="cleanup_completed",
        result="cleaned_up",
        queue_id=queue_id,
        reason_code=reason_code,
    )
    return ProviderEvidenceInterpreterDecision(
        status="cleaned_up",
        reason_code=reason_code,
        queue_id=queue_id,
        cleanup_evidence_id=cleanup_id,
    )
