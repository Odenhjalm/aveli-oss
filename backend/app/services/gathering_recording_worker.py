from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import logging
import time
from typing import Any, Mapping

import psycopg

from ..db import pool
from . import gathering_recording_provider_service as provider_service


logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 25
DEFAULT_POLL_INTERVAL_SECONDS = 10
DEFAULT_RETRY_DELAY_SECONDS = 30
MAX_RETRY_DELAY_SECONDS = 15 * 60

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_worker_run_started_at: float | None = None
_last_failure_reason: str | None = None
_last_processed_count = 0
_last_run_completed_at: float | None = None


class RecordingEvidenceWorkerError(RuntimeError):
    reason_code = "recording_evidence_worker_error"
    retryable = False

    def __init__(self, reason_code: str | None = None) -> None:
        resolved = reason_code or self.reason_code
        super().__init__(resolved)
        self.reason_code = resolved


class RecordingEvidenceWorkerRetryableError(RecordingEvidenceWorkerError):
    reason_code = "recording_evidence_worker_retryable_error"
    retryable = True


@dataclass(frozen=True, slots=True)
class RecordingEvidenceWorkerDecision:
    status: str
    reason_code: str
    authority_status: str | None = None


def _repository() -> Any:
    from ..repositories import gathering_recordings

    return gathering_recordings


def _recording_authority() -> Any:
    from . import gathering_recording_service

    return gathering_recording_service


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _positive_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, parsed)


def _queue_id(row: Mapping[str, Any]) -> str:
    value = _text(row.get("queue_id", row.get("id")))
    if not value:
        raise RecordingEvidenceWorkerError(
            "recording_evidence_worker_queue_identity_missing"
        )
    return value


def _evidence_id(row: Mapping[str, Any]) -> str:
    value = _text(
        row.get(
            "normalized_evidence_id",
            row.get("evidence_id", row.get("receipt_id")),
        )
    )
    if not value:
        raise RecordingEvidenceWorkerError(
            "recording_evidence_worker_evidence_identity_missing"
        )
    return value


def _decision_id(value: Any) -> str | None:
    if isinstance(value, Mapping):
        return _text(value.get("decision_id", value.get("id"))) or None
    return _text(getattr(value, "decision_id", None)) or None


def _authority_status(value: Any) -> str:
    if isinstance(value, Mapping):
        return _text(value.get("status", value.get("disposition"))) or "accepted"
    return _text(
        getattr(value, "status", getattr(value, "disposition", None))
    ) or "accepted"


def _reason_code(exc: Exception) -> str:
    candidate = _text(getattr(exc, "reason_code", ""))
    if candidate.startswith("recording_"):
        return candidate
    return "recording_evidence_worker_processing_error"


def _is_retryable(exc: Exception) -> bool:
    return isinstance(exc, psycopg.OperationalError) or bool(
        getattr(exc, "retryable", False)
    )


def _retry_at(*, attempts: int, now: datetime | None = None) -> datetime:
    base = max(1, DEFAULT_RETRY_DELAY_SECONDS)
    delay = min(MAX_RETRY_DELAY_SECONDS, base * (2 ** max(0, attempts - 1)))
    return (now or datetime.now(UTC)) + timedelta(seconds=delay)


def _emit_worker_event(
    *,
    event_type: str,
    result: str,
    reason_code: str,
    authority_status: str | None = None,
) -> None:
    logger.info(
        "gathering_recording_evidence_worker_%s",
        event_type,
        extra={
            "gathering_recording_evidence_worker": {
                "event_type": event_type,
                "result": result,
                "provider_name": provider_service.PROVIDER_NAME,
                "reason_code": reason_code,
                "authority_status": authority_status,
                "queue_identifier_logged": False,
                "evidence_identifier_logged": False,
                "provider_identifier_logged": False,
                "provider_object_reference_logged": False,
                "signed_url_logged": False,
                "raw_payload_logged": False,
                "worker_makes_recording_decision": False,
                "artifact_mutation": False,
                "media_mutation": False,
                "replay_mutation": False,
            }
        },
    )


def _report_stop(
    *,
    queue_row: Mapping[str, Any],
    status: str,
    reason_code: str,
    event: str = "CANONICAL_RECORDING_LESSON_STOPPED",
    level: int = logging.ERROR,
) -> None:
    """Nothing turns this recording into a lesson by itself, so a person has to know."""

    subject = _text(queue_row.get("recording_id")) or _evidence_id(queue_row)
    logger.log(
        level,
        event,
        extra={
            "gathering_recording_evidence_worker": {
                "status": status,
                "reason_code": reason_code,
                "reported": _text(queue_row.get("normalized_status")) or None,
                # Tells two stopped lessons apart without naming either.
                "correlation": (
                    f"corr_v1_{hashlib.sha256(subject.encode()).hexdigest()}"
                ),
                "evidence_identifier_logged": False,
                "provider_identifier_logged": False,
                "raw_payload_logged": False,
            }
        },
    )


async def _update_queue(
    *,
    repository: Any,
    queue_id: str,
    queue_status: str,
    last_error_code: str | None,
    next_attempt_at: datetime | None,
    decision_id: str | None,
    conn: Any,
) -> None:
    await repository.update_evidence_queue_state(
        queue_id=queue_id,
        queue_status=queue_status,
        last_error_code=last_error_code,
        next_attempt_at=next_attempt_at,
        decision_id=decision_id,
        conn=conn,
    )


async def _dead_letter_with_reconciliation(
    *,
    queue_row: Mapping[str, Any],
    reason_code: str,
    repository: Any,
    authority: Any,
    connection_pool: Any,
) -> RecordingEvidenceWorkerDecision:
    queue_id = _queue_id(queue_row)
    evidence_id = _evidence_id(queue_row)
    async with connection_pool.connection() as conn:
        reconciliation = await authority.require_reconciliation_for_evidence(
            evidence_id=evidence_id,
            reason_code=reason_code,
            conn=conn,
        )
        await _update_queue(
            repository=repository,
            queue_id=queue_id,
            queue_status="dead_lettered",
            last_error_code=reason_code,
            next_attempt_at=None,
            decision_id=_decision_id(reconciliation),
            conn=conn,
        )
        await conn.commit()
    _emit_worker_event(
        event_type="evidence_processed",
        result="dead_lettered",
        reason_code=reason_code,
        authority_status="reconciliation_required",
    )
    _report_stop(
        queue_row=queue_row, status="reconciliation_required", reason_code=reason_code
    )
    return RecordingEvidenceWorkerDecision(
        status="dead_lettered",
        reason_code=reason_code,
        authority_status="reconciliation_required",
    )


async def _set_aside(
    *,
    queue_row: Mapping[str, Any],
    reason_code: str,
    repository: Any,
    connection_pool: Any,
) -> None:
    """Close a report that nothing can be decided on.

    Until it is closed it is the first one taken at every poll, and no lesson
    behind it gets any further.
    """

    async with connection_pool.connection() as conn:
        await _update_queue(
            repository=repository,
            queue_id=_queue_id(queue_row),
            queue_status="dead_lettered",
            last_error_code=reason_code,
            next_attempt_at=None,
            decision_id=None,
            conn=conn,
        )
        await conn.commit()
    _emit_worker_event(
        event_type="evidence_processed",
        result="dead_lettered",
        reason_code=reason_code,
    )


async def _try_again_later(
    *,
    queue_row: Mapping[str, Any],
    reason_code: str,
    attempts: int,
    repository: Any,
    connection_pool: Any,
) -> RecordingEvidenceWorkerDecision:
    async with connection_pool.connection() as conn:
        await _update_queue(
            repository=repository,
            queue_id=_queue_id(queue_row),
            queue_status="retry_wait",
            last_error_code=reason_code,
            next_attempt_at=_retry_at(attempts=attempts),
            decision_id=None,
            conn=conn,
        )
        await conn.commit()
    _emit_worker_event(
        event_type="evidence_processed",
        result="retry_wait",
        reason_code=reason_code,
    )
    return RecordingEvidenceWorkerDecision(
        status="retry_wait", reason_code=reason_code
    )


async def _leave_unmatched(
    *,
    queue_row: Mapping[str, Any],
    attempts: int,
    max_attempts: int,
    repository: Any,
    connection_pool: Any,
) -> RecordingEvidenceWorkerDecision:
    """A report about an egress that no Recording knows.

    It may have overtaken the answer to the start call, and is asked about again.
    It may belong to somebody else.  And it may be ours for good, when that answer
    was lost: LiveKit then records a lesson that we cannot tell its reports belong
    to.  Only the last report says whether there is a file.
    """

    reason_code = "recording_evidence_matches_no_recording"
    if attempts < max_attempts:
        return await _try_again_later(
            queue_row=queue_row,
            reason_code=reason_code,
            attempts=attempts,
            repository=repository,
            connection_pool=connection_pool,
        )
    await _set_aside(
        queue_row=queue_row,
        reason_code=reason_code,
        repository=repository,
        connection_pool=connection_pool,
    )
    ended = queue_row.get("terminal_outcome_class") != "nonterminal"
    _report_stop(
        queue_row=queue_row,
        status="unmatched",
        reason_code=reason_code,
        event="CANONICAL_RECORDING_EVIDENCE_UNMATCHED",
        level=logging.ERROR if ended else logging.WARNING,
    )
    return RecordingEvidenceWorkerDecision(
        status="dead_lettered", reason_code=reason_code
    )


async def process_next_recording_evidence(
    *,
    repository: Any | None = None,
    authority: Any | None = None,
    connection_pool: Any = pool,
) -> RecordingEvidenceWorkerDecision:
    repo = repository or _repository()
    recording_authority = authority or _recording_authority()

    async with connection_pool.connection() as conn:
        claimed = await repo.claim_next_recording_evidence(
            provider_name=provider_service.PROVIDER_NAME,
            conn=conn,
        )
        await conn.commit()
    if claimed is None:
        return RecordingEvidenceWorkerDecision(
            status="idle",
            reason_code="recording_evidence_worker_idle",
        )

    queue_row = _mapping(claimed)
    queue_id = _queue_id(queue_row)
    evidence_id = _evidence_id(queue_row)
    attempts = _positive_int(queue_row.get("attempts"), 1)
    max_attempts = _positive_int(queue_row.get("max_attempts"), 5)
    if "recording_id" in queue_row and queue_row["recording_id"] is None:
        return await _leave_unmatched(
            queue_row=queue_row,
            attempts=attempts,
            max_attempts=max_attempts,
            repository=repo,
            connection_pool=connection_pool,
        )

    try:
        async with connection_pool.connection() as conn:
            authority_decision = (
                await recording_authority.handle_normalized_provider_evidence(
                    evidence_id=evidence_id,
                    conn=conn,
                )
            )
            authority_status = _authority_status(authority_decision)
            if authority_status in {"retry", "retry_wait", "held"}:
                raise RecordingEvidenceWorkerRetryableError(
                    "recording_evidence_worker_authority_retry"
                )
            if authority_status not in {
                "accepted",
                "rejected",
                "duplicate",
                "stale",
                "succeeded",
                "reconciliation_required",
                "active",
                "stop_requested",
                "completed",
                "failed",
                "cancelled",
                "nonterminal_evidence_observed",
                "active_evidence_reused",
                "stale_evidence_rejected",
                "terminal_evidence_ignored",
                "pre_active_attempt_closed",
            }:
                raise RecordingEvidenceWorkerError(
                    "recording_evidence_worker_authority_result_unknown"
                )
            await _update_queue(
                repository=repo,
                queue_id=queue_id,
                queue_status=(
                    "reconciliation_required"
                    if authority_status == "reconciliation_required"
                    else "succeeded"
                ),
                last_error_code=None,
                next_attempt_at=None,
                decision_id=_decision_id(authority_decision),
                conn=conn,
            )
            await conn.commit()
    except Exception as exc:
        reason_code = _reason_code(exc)
        if _is_retryable(exc) and attempts < max_attempts:
            return await _try_again_later(
                queue_row=queue_row,
                reason_code=reason_code,
                attempts=attempts,
                repository=repo,
                connection_pool=connection_pool,
            )
        try:
            return await _dead_letter_with_reconciliation(
                queue_row=queue_row,
                reason_code=reason_code,
                repository=repo,
                authority=recording_authority,
                connection_pool=connection_pool,
            )
        except psycopg.OperationalError:
            # The database is away, and the same report is taken again later.
            raise
        except Exception as failure:
            # The doubt could not even be written on the Recording.
            reason_code = _reason_code(failure)
            await _set_aside(
                queue_row=queue_row,
                reason_code=reason_code,
                repository=repo,
                connection_pool=connection_pool,
            )
            _report_stop(
                queue_row=queue_row, status="undecided", reason_code=reason_code
            )
            return RecordingEvidenceWorkerDecision(
                status="dead_lettered", reason_code=reason_code
            )

    _emit_worker_event(
        event_type="evidence_processed",
        result="succeeded",
        reason_code="recording_evidence_worker_authority_handoff_succeeded",
        authority_status=authority_status,
    )
    if authority_status in {"reconciliation_required", "failed"}:
        _report_stop(
            queue_row=queue_row,
            status=authority_status,
            reason_code="recording_evidence_decided",
        )
    return RecordingEvidenceWorkerDecision(
        status="succeeded",
        reason_code="recording_evidence_worker_authority_handoff_succeeded",
        authority_status=authority_status,
    )


async def run_once(
    *,
    limit: int = DEFAULT_BATCH_SIZE,
    repository: Any | None = None,
    authority: Any | None = None,
    connection_pool: Any = pool,
) -> int:
    global _last_processed_count, _last_run_completed_at
    bounded_limit = max(1, int(limit))
    processed = 0
    for _ in range(bounded_limit):
        decision = await process_next_recording_evidence(
            repository=repository,
            authority=authority,
            connection_pool=connection_pool,
        )
        if decision.status == "idle":
            break
        processed += 1
    _last_processed_count = processed
    _last_run_completed_at = time.time()
    _emit_worker_event(
        event_type="run_completed",
        result="completed",
        reason_code="recording_evidence_worker_run_completed",
    )
    return processed


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def _poll_loop(
    *,
    poll_interval_seconds: int,
    batch_size: int,
    repository: Any | None,
    authority: Any | None,
    connection_pool: Any,
) -> None:
    global _last_failure_reason
    while True:
        try:
            await run_once(
                limit=batch_size,
                repository=repository,
                authority=authority,
                connection_pool=connection_pool,
            )
            _last_failure_reason = None
        except asyncio.CancelledError:
            break
        except Exception as exc:  # pragma: no cover - defensive loop boundary
            _last_failure_reason = _reason_code(exc)
            logger.warning(
                "Gathering Recording evidence worker failed closed",
                extra={
                    "reason_code": _last_failure_reason,
                    "provider_identifier_logged": False,
                    "evidence_identifier_logged": False,
                    "raw_payload_logged": False,
                },
            )
        await asyncio.sleep(max(1, poll_interval_seconds))


async def start_worker(
    *,
    enabled: bool = False,
    verification_mode: bool = False,
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
    repository: Any | None = None,
    authority: Any | None = None,
    connection_pool: Any = pool,
) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    # No environment fallback is allowed.  Startup integration must pass the
    # bounded Recording feature flag explicitly; the default remains paused.
    if not enabled:
        _emit_worker_event(
            event_type="startup",
            result="disabled",
            reason_code="recording_evidence_worker_disabled",
        )
        return
    if _worker_task is not None and _worker_task.done():
        _worker_task = None
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
    else:
        _worker_task = asyncio.create_task(
            _poll_loop(
                poll_interval_seconds=max(1, int(poll_interval_seconds)),
                batch_size=max(1, int(batch_size)),
                repository=repository,
                authority=authority,
                connection_pool=connection_pool,
            )
        )
    _emit_worker_event(
        event_type="startup",
        result="verification" if verification_mode else "started",
        reason_code="recording_evidence_worker_started",
    )


async def stop_worker() -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
    _verification_mode = False
    _worker_run_started_at = None
    _emit_worker_event(
        event_type="shutdown",
        result="stopped",
        reason_code="recording_evidence_worker_stopped",
    )


def get_metrics() -> dict[str, Any]:
    worker_running = _worker_task is not None and not _worker_task.done()
    return {
        "posture": "running" if worker_running else "stopped",
        "worker_running": worker_running,
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
        "explicit_enablement_required": True,
        "last_failure_reason": _last_failure_reason,
        "last_processed_count": _last_processed_count,
        "last_run_completed_at": _last_run_completed_at,
        "worker_run_started_at": _worker_run_started_at,
        "provider_name": provider_service.PROVIDER_NAME,
        "provider_identifier_exposed": False,
        "recording_authority_owned_by_worker": False,
        "artifact_mutation": False,
        "media_mutation": False,
        "replay_mutation": False,
    }


__all__ = [
    "RecordingEvidenceWorkerDecision",
    "RecordingEvidenceWorkerError",
    "RecordingEvidenceWorkerRetryableError",
    "get_metrics",
    "process_next_recording_evidence",
    "run_once",
    "start_worker",
    "stop_worker",
]
