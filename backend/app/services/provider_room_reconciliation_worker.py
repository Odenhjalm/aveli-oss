from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import logging
import os
from typing import Any, Literal

from ..config import settings
from . import provider_room_reconciliation_service as reconciliation_service


logger = logging.getLogger(__name__)

AUTHORITY_ID = "LC02-PRR-IMPLEMENTATION-2026-07-17-v1"
WORKER_NAME = "provider_room_reconciliation"

WorkerRunStatus = Literal[
    "completed",
    "overlap_prevented",
    "not_accepting",
]


class ProviderRoomReconciliationWorkerConfigError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ProviderRoomReconciliationWorkerConfig:
    enabled: bool
    interval_seconds: float
    batch_size: int
    max_attempts: int
    retry_base_seconds: int
    retry_max_seconds: int
    shutdown_grace_seconds: float

    def __post_init__(self) -> None:
        if not 0 < self.interval_seconds <= 24 * 60 * 60:
            raise ProviderRoomReconciliationWorkerConfigError(
                "provider_room_reconciliation_worker_interval_invalid"
            )
        if not 1 <= self.batch_size <= 100:
            raise ProviderRoomReconciliationWorkerConfigError(
                "provider_room_reconciliation_worker_batch_size_invalid"
            )
        if not 1 <= self.max_attempts <= 25:
            raise ProviderRoomReconciliationWorkerConfigError(
                "provider_room_reconciliation_worker_max_attempts_invalid"
            )
        if self.retry_base_seconds <= 0 or self.retry_max_seconds <= 0:
            raise ProviderRoomReconciliationWorkerConfigError(
                "provider_room_reconciliation_worker_retry_delay_invalid"
            )
        if self.retry_base_seconds > self.retry_max_seconds:
            raise ProviderRoomReconciliationWorkerConfigError(
                "provider_room_reconciliation_worker_retry_range_invalid"
            )
        if not 0 < self.shutdown_grace_seconds <= 5 * 60:
            raise ProviderRoomReconciliationWorkerConfigError(
                "provider_room_reconciliation_worker_shutdown_grace_invalid"
            )

    def retry_delay_seconds(self, attempt_number: int) -> float:
        multiplier = 2 ** max(0, int(attempt_number) - 1)
        return float(
            min(self.retry_base_seconds * multiplier, self.retry_max_seconds)
        )

    def reconciliation_policy(
        self,
    ) -> reconciliation_service.ProviderRoomReconciliationPolicy:
        return reconciliation_service.ProviderRoomReconciliationPolicy(
            batch_size=self.batch_size,
            max_attempts=self.max_attempts,
            retry_base_seconds=self.retry_base_seconds,
            retry_max_seconds=self.retry_max_seconds,
        )


@dataclass(frozen=True, slots=True)
class ProviderRoomReconciliationWorkerRun:
    status: WorkerRunStatus
    processed: int = 0
    retried: int = 0
    succeeded: int = 0
    failed: int = 0
    oldest_eligible_age_seconds: float | None = None
    completed_at: datetime | None = None


_worker_task: asyncio.Task[None] | None = None
_stop_event: asyncio.Event | None = None
_run_lock = asyncio.Lock()
_active_configuration: ProviderRoomReconciliationWorkerConfig | None = None
_shutdown_requested = False
_in_flight = 0
_consecutive_failures = 0
_overlap_prevented = 0
_total_processed = 0
_total_retried = 0
_total_succeeded = 0
_total_failed = 0
_last_batch_processed = 0
_last_batch_retried = 0
_last_batch_succeeded = 0
_last_batch_failed = 0
_last_completion: datetime | None = None
_last_oldest_eligible_age_seconds: float | None = None
_last_failure: dict[str, Any] | None = None


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _enablement_state() -> dict[str, bool]:
    enabled_by_env = _truthy(
        os.environ.get("RUN_PROVIDER_ROOM_RECONCILIATION_WORKER")
    )
    enabled_by_config = bool(
        settings.provider_room_reconciliation_worker_enabled
    )
    return {
        "enabled_by_env": enabled_by_env,
        "enabled_by_config": enabled_by_config,
        "final_state": enabled_by_env or enabled_by_config,
    }


def _production_activation_forbidden() -> bool:
    app_env = str(
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    ).strip().lower()
    cloud_runtime = any(
        os.environ.get(key)
        for key in ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO")
    )
    return (
        app_env in {"prod", "production", "live"}
        or cloud_runtime
        or bool(settings.mcp_production_mode)
    )


def _configuration() -> ProviderRoomReconciliationWorkerConfig:
    enablement = _enablement_state()
    try:
        config = ProviderRoomReconciliationWorkerConfig(
            enabled=bool(enablement["final_state"]),
            interval_seconds=float(
                settings.provider_room_reconciliation_interval_seconds
            ),
            batch_size=int(settings.provider_room_reconciliation_batch_size),
            max_attempts=int(
                settings.provider_room_reconciliation_max_attempts
            ),
            retry_base_seconds=int(
                settings.provider_room_reconciliation_retry_base_seconds
            ),
            retry_max_seconds=int(
                settings.provider_room_reconciliation_retry_max_seconds
            ),
            shutdown_grace_seconds=float(
                settings.provider_room_reconciliation_shutdown_grace_seconds
            ),
        )
    except (TypeError, ValueError) as exc:
        raise ProviderRoomReconciliationWorkerConfigError(
            "provider_room_reconciliation_worker_configuration_invalid"
        ) from exc
    if config.enabled and _production_activation_forbidden():
        raise ProviderRoomReconciliationWorkerConfigError(
            "provider_room_reconciliation_worker_activation_not_authorized"
        )
    return config


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    return _as_aware_utc(value).isoformat() if value is not None else None


def _safe_worker_failure(reason_code: str, exc: BaseException) -> dict[str, Any]:
    return {
        "reason_code": reason_code,
        "error_type": type(exc).__name__,
        "provider_identifier_exposed": False,
        "room_name_exposed": False,
        "token_exposed": False,
        "credential_exposed": False,
        "canonical_lifecycle_mutation": False,
    }


def _summary_counts(
    summary: reconciliation_service.ProviderRoomReconciliationSummary,
) -> tuple[int, int, int, int]:
    outcomes = summary.outcome_counts
    processed = int(summary.processed_count)
    retried = int(outcomes.get("retry_scheduled") or 0)
    succeeded = sum(
        int(outcomes.get(outcome) or 0)
        for outcome in ("succeeded", "completed", "horizon_pending")
    )
    failed = sum(
        int(outcomes.get(outcome) or 0)
        for outcome in ("failed_closed", "operator_review_retained")
    )
    return processed, retried, succeeded, failed


async def _oldest_eligible_age_seconds(*, evaluated_at: datetime) -> float | None:
    try:
        summary = (
            await reconciliation_service.read_provider_room_reconciliation_operational_summary()
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # observability failure cannot redefine worker truth
        logger.warning(
            "provider_room_reconciliation_worker_observability_partial",
            extra={
                "authority_id": AUTHORITY_ID,
                "error_type": type(exc).__name__,
                "provider_identifier_exposed": False,
                "room_name_exposed": False,
                "token_exposed": False,
                "credential_exposed": False,
            },
        )
        return None
    oldest = summary.oldest_candidate_at
    if oldest is None:
        return None
    age = (_as_aware_utc(evaluated_at) - _as_aware_utc(oldest)).total_seconds()
    return max(0.0, age)


async def run_once(
    *,
    limit: int | None = None,
) -> ProviderRoomReconciliationWorkerRun:
    """Run one bounded LC-02B service pass without starting a worker loop."""

    global _consecutive_failures
    global _in_flight
    global _last_batch_failed
    global _last_batch_processed
    global _last_batch_retried
    global _last_batch_succeeded
    global _last_completion
    global _last_failure
    global _last_oldest_eligible_age_seconds
    global _overlap_prevented
    global _total_failed
    global _total_processed
    global _total_retried
    global _total_succeeded

    if _shutdown_requested:
        return ProviderRoomReconciliationWorkerRun(status="not_accepting")
    config = _active_configuration or _configuration()
    batch_limit = config.batch_size if limit is None else int(limit)
    if not 1 <= batch_limit <= config.batch_size:
        raise ValueError("provider_room_reconciliation_worker_limit_invalid")
    if _run_lock.locked():
        _overlap_prevented += 1
        logger.info(
            "provider_room_reconciliation_worker_overlap_prevented",
            extra={
                "authority_id": AUTHORITY_ID,
                "in_flight": _in_flight,
                "provider_identifier_exposed": False,
                "room_name_exposed": False,
                "token_exposed": False,
                "credential_exposed": False,
            },
        )
        return ProviderRoomReconciliationWorkerRun(status="overlap_prevented")

    async with _run_lock:
        if _shutdown_requested:
            return ProviderRoomReconciliationWorkerRun(status="not_accepting")
        _in_flight = 1
        try:
            summary = await reconciliation_service.reconcile_provider_room_mappings(
                limit=batch_limit,
                policy=config.reconciliation_policy(),
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _consecutive_failures += 1
            _last_batch_processed = 0
            _last_batch_retried = 0
            _last_batch_succeeded = 0
            _last_batch_failed = 1
            _total_failed += 1
            _last_failure = _safe_worker_failure(
                "provider_room_reconciliation_worker_batch_failed",
                exc,
            )
            logger.error(
                "provider_room_reconciliation_worker_batch_failed",
                extra={
                    "authority_id": AUTHORITY_ID,
                    "consecutive_failures": _consecutive_failures,
                    "provider_identifier_exposed": False,
                    "room_name_exposed": False,
                    "token_exposed": False,
                    "credential_exposed": False,
                    "canonical_lifecycle_mutation": False,
                },
            )
            raise
        finally:
            _in_flight = 0

    completed_at = _utc_now()
    processed, retried, succeeded, failed = _summary_counts(summary)
    oldest_age = await _oldest_eligible_age_seconds(evaluated_at=completed_at)
    _consecutive_failures = 0
    _last_failure = None
    _last_batch_processed = processed
    _last_batch_retried = retried
    _last_batch_succeeded = succeeded
    _last_batch_failed = failed
    _last_completion = completed_at
    _last_oldest_eligible_age_seconds = oldest_age
    _total_processed += processed
    _total_retried += retried
    _total_succeeded += succeeded
    _total_failed += failed
    logger.info(
        "provider_room_reconciliation_worker_batch_completed",
        extra={
            "authority_id": AUTHORITY_ID,
            "batch_size": batch_limit,
            "processed": processed,
            "retried": retried,
            "succeeded": succeeded,
            "failed": failed,
            "oldest_eligible_age_seconds": oldest_age,
            "in_flight": _in_flight,
            "provider_identifier_exposed": False,
            "room_name_exposed": False,
            "token_exposed": False,
            "credential_exposed": False,
            "canonical_lifecycle_mutation": False,
        },
    )
    return ProviderRoomReconciliationWorkerRun(
        status="completed",
        processed=processed,
        retried=retried,
        succeeded=succeeded,
        failed=failed,
        oldest_eligible_age_seconds=oldest_age,
        completed_at=completed_at,
    )


async def _wait_for_stop(stop_event: asyncio.Event, delay_seconds: float) -> bool:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay_seconds)
    except TimeoutError:
        return False
    return True


async def _worker_loop(
    *,
    config: ProviderRoomReconciliationWorkerConfig,
    stop_event: asyncio.Event,
) -> None:
    global _shutdown_requested
    global _total_retried
    try:
        while not stop_event.is_set():
            delay_seconds = config.interval_seconds
            try:
                result = await run_once(limit=config.batch_size)
                if result.status == "not_accepting":
                    break
            except asyncio.CancelledError:
                raise
            except Exception:
                if _consecutive_failures >= config.max_attempts:
                    logger.error(
                        "provider_room_reconciliation_worker_retry_exhausted",
                        extra={
                            "authority_id": AUTHORITY_ID,
                            "attempt_count": _consecutive_failures,
                            "provider_identifier_exposed": False,
                            "room_name_exposed": False,
                            "token_exposed": False,
                            "credential_exposed": False,
                            "canonical_lifecycle_mutation": False,
                        },
                    )
                    break
                delay_seconds = config.retry_delay_seconds(
                    _consecutive_failures
                )
                _total_retried += 1
            if await _wait_for_stop(stop_event, delay_seconds):
                break
    finally:
        _shutdown_requested = True


async def start_worker() -> None:
    """Start one isolated loop when explicitly enabled; never wired at import."""

    global _active_configuration
    global _consecutive_failures
    global _last_failure
    global _shutdown_requested
    global _stop_event
    global _worker_task

    if _worker_task is not None and not _worker_task.done():
        return
    if _worker_task is not None and _worker_task.done():
        _worker_task = None
    _shutdown_requested = False
    try:
        config = _configuration()
    except ProviderRoomReconciliationWorkerConfigError as exc:
        _last_failure = _safe_worker_failure(
            "provider_room_reconciliation_worker_configuration_invalid",
            exc,
        )
        logger.warning(
            "provider_room_reconciliation_worker_configuration_invalid",
            extra={
                "authority_id": AUTHORITY_ID,
                "error_type": type(exc).__name__,
                "provider_identifier_exposed": False,
                "room_name_exposed": False,
                "token_exposed": False,
                "credential_exposed": False,
            },
        )
        return
    _active_configuration = config
    if not config.enabled:
        _last_failure = None
        logger.info(
            "provider_room_reconciliation_worker_disabled",
            extra={
                "authority_id": AUTHORITY_ID,
                "disabled": True,
                "provider_identifier_exposed": False,
                "room_name_exposed": False,
                "token_exposed": False,
                "credential_exposed": False,
            },
        )
        return

    _consecutive_failures = 0
    _last_failure = None
    _stop_event = asyncio.Event()
    _worker_task = asyncio.create_task(
        _worker_loop(config=config, stop_event=_stop_event),
        name="provider-room-reconciliation-worker",
    )
    logger.info(
        "provider_room_reconciliation_worker_started",
        extra={
            "authority_id": AUTHORITY_ID,
            "batch_size": config.batch_size,
            "interval_seconds": config.interval_seconds,
            "provider_identifier_exposed": False,
            "room_name_exposed": False,
            "token_exposed": False,
            "credential_exposed": False,
            "canonical_lifecycle_mutation": False,
        },
    )


async def stop_worker() -> None:
    """Stop acceptance, then finish or safely cancel the bounded in-flight pass."""

    global _active_configuration
    global _shutdown_requested
    global _stop_event
    global _worker_task

    _shutdown_requested = True
    task = _worker_task
    if task is None:
        return
    if _stop_event is not None:
        _stop_event.set()
    grace_seconds = (
        _active_configuration.shutdown_grace_seconds
        if _active_configuration is not None
        else 30.0
    )
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=grace_seconds)
    except TimeoutError:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    finally:
        if _worker_task is task:
            _worker_task = None
        _stop_event = None
        _active_configuration = None
    logger.info(
        "provider_room_reconciliation_worker_stopped",
        extra={
            "authority_id": AUTHORITY_ID,
            "in_flight": _in_flight,
            "provider_identifier_exposed": False,
            "room_name_exposed": False,
            "token_exposed": False,
            "credential_exposed": False,
            "canonical_lifecycle_mutation": False,
        },
    )


def get_metrics() -> dict[str, Any]:
    enablement = _enablement_state()
    worker_running = _worker_task is not None and not _worker_task.done()
    configuration_invalid = False
    try:
        config = _active_configuration or _configuration()
    except ProviderRoomReconciliationWorkerConfigError:
        configuration_invalid = True
        config = ProviderRoomReconciliationWorkerConfig(
            enabled=bool(enablement["final_state"]),
            interval_seconds=30.0,
            batch_size=25,
            max_attempts=5,
            retry_base_seconds=30,
            retry_max_seconds=15 * 60,
            shutdown_grace_seconds=30.0,
        )

    degraded = bool(
        configuration_invalid
        or _last_failure is not None
        or _last_batch_failed > 0
        or _consecutive_failures >= config.max_attempts
    )
    disabled = not bool(enablement["final_state"])
    if disabled:
        posture = "disabled"
    elif degraded:
        posture = "degraded"
    elif worker_running:
        posture = "running"
    else:
        posture = "stopped"

    return {
        "posture": posture,
        "running": worker_running,
        "disabled": disabled,
        "degraded": degraded,
        "stopped": not disabled and not worker_running,
        "worker_running": worker_running,
        "enabled_by_env": bool(enablement["enabled_by_env"]),
        "enabled_by_config": bool(enablement["enabled_by_config"]),
        "final_state": bool(enablement["final_state"]),
        "batch_size": config.batch_size,
        "interval_seconds": config.interval_seconds,
        "max_attempts": config.max_attempts,
        "retry_base_seconds": config.retry_base_seconds,
        "retry_max_seconds": config.retry_max_seconds,
        "processed": _total_processed,
        "retried": _total_retried,
        "succeeded": _total_succeeded,
        "failed": _total_failed,
        "last_batch_processed": _last_batch_processed,
        "last_batch_retried": _last_batch_retried,
        "last_batch_succeeded": _last_batch_succeeded,
        "last_batch_failed": _last_batch_failed,
        "oldest_eligible_age_seconds": _last_oldest_eligible_age_seconds,
        "in_flight": _in_flight,
        "overlap_prevented": _overlap_prevented,
        "last_completion": _iso(_last_completion),
        "last_error": _last_failure,
        "canonical_lifecycle_mutation": False,
        "startup_wired": False,
    }


__all__ = [
    "ProviderRoomReconciliationWorkerConfig",
    "ProviderRoomReconciliationWorkerConfigError",
    "ProviderRoomReconciliationWorkerRun",
    "get_metrics",
    "run_once",
    "start_worker",
    "stop_worker",
]
