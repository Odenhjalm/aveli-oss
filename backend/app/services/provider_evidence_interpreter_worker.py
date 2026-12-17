from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from ..config import settings
from ..observability import log_buffer
from . import classroom_provider_evidence_interpreter_service as interpreter_service


logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_worker_run_started_at: float | None = None
_last_failure: dict[str, Any] | None = None
_last_processed_count = 0
_last_run_completed_at: float | None = None


class ProviderEvidenceInterpreterWorkerConfigError(RuntimeError):
    pass


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_worker_enabled() -> bool:
    return _truthy(os.environ.get("RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER"))


def _enabled_by_config() -> bool:
    return bool(settings.provider_evidence_interpreter_worker_enabled)


def _enablement_state() -> dict[str, bool]:
    enabled_by_env = _env_worker_enabled()
    enabled_by_config = _enabled_by_config()
    return {
        "enabled_by_env": enabled_by_env,
        "enabled_by_config": enabled_by_config,
        "final_state": enabled_by_env or enabled_by_config,
    }


def _provider_config_status() -> dict[str, Any]:
    missing: list[str] = []
    if not str(settings.livekit_api_key or "").strip():
        missing.append("LIVEKIT_API_KEY")
    if not str(settings.livekit_api_secret or "").strip():
        missing.append("LIVEKIT_API_SECRET")
    if not str(settings.livekit_ws_url or "").strip():
        missing.append("LIVEKIT_WS_URL")
    return {
        "provider_config_valid": not missing,
        "provider_config_missing": tuple(missing),
        "provider_name": interpreter_service.PROVIDER_NAME,
    }


def _config_failure() -> dict[str, Any]:
    status = _provider_config_status()
    return {
        "reason_code": "provider_evidence_interpreter_provider_config_missing",
        "provider_name": interpreter_service.PROVIDER_NAME,
        "provider_config_valid": False,
        "provider_config_missing": list(status["provider_config_missing"]),
        "product_truth_mutation": False,
        "consumer_activation": False,
    }


def _set_last_failure(failure: dict[str, Any] | None) -> None:
    global _last_failure
    _last_failure = failure


def _poll_interval_seconds() -> int:
    return max(1, int(settings.provider_evidence_interpreter_interval_seconds or 10))


def _batch_size() -> int:
    return max(1, int(settings.provider_evidence_interpreter_batch_size or 25))


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


def _ensure_provider_config_valid() -> None:
    status = _provider_config_status()
    if status["provider_config_valid"]:
        return
    raise ProviderEvidenceInterpreterWorkerConfigError(
        "provider_evidence_interpreter_provider_config_missing"
    )


async def run_once(*, limit: int | None = None) -> int:
    global _last_processed_count, _last_run_completed_at
    _ensure_provider_config_valid()
    bounded_limit = max(1, int(limit or _batch_size()))
    processed = 0
    for _ in range(bounded_limit):
        decision = await interpreter_service.process_next_provider_evidence()
        if decision.status == "idle":
            break
        processed += 1
    _last_processed_count = processed
    _last_run_completed_at = time.time()
    logger.info(
        "PROVIDER_EVIDENCE_INTERPRETER_WORKER_RUN_SUMMARY",
        extra={
            "processed": processed,
            "product_truth_mutation": False,
            "consumer_activation": False,
        },
    )
    return processed


async def _poll_loop() -> None:
    while True:
        try:
            await run_once()
            _set_last_failure(None)
        except asyncio.CancelledError:
            break
        except ProviderEvidenceInterpreterWorkerConfigError:
            _set_last_failure(_config_failure())
            logger.warning(
                "Provider evidence interpreter worker failed closed: config missing",
                extra=_config_failure(),
            )
            break
        except Exception as exc:  # pragma: no cover - defensive worker logging
            failure = {
                "reason_code": "provider_evidence_interpreter_worker_error",
                "error_type": type(exc).__name__,
                "product_truth_mutation": False,
                "consumer_activation": False,
            }
            _set_last_failure(failure)
            logger.exception("Provider evidence interpreter worker error: %s", exc)
        await asyncio.sleep(_poll_interval_seconds())


async def start_worker(*, verification_mode: bool = False) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    enablement = _enablement_state()
    if not enablement["final_state"]:
        _set_last_failure(None)
        logger.info("Provider evidence interpreter worker disabled", extra=enablement)
        return
    if _worker_task is not None and _worker_task.done():
        _worker_task = None
        _verification_mode = False
        _worker_run_started_at = None
    if _worker_task is not None:
        return

    try:
        _ensure_provider_config_valid()
    except ProviderEvidenceInterpreterWorkerConfigError:
        _set_last_failure(_config_failure())
        logger.warning(
            "Provider evidence interpreter worker not started: config missing",
            extra={**enablement, **_config_failure()},
        )
        return

    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    _set_last_failure(None)
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
        logger.info(
            "Provider evidence interpreter worker started in no-write verification mode",
            extra={**enablement, "verification_mode": True, "write_suppressed": True},
        )
        return
    _worker_task = asyncio.create_task(_poll_loop())
    logger.info("Provider evidence interpreter worker started", extra=enablement)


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
    logger.info("Provider evidence interpreter worker stopped")


def get_metrics() -> dict[str, Any]:
    enablement = _enablement_state()
    config_status = _provider_config_status()
    worker_running = _worker_task is not None and not _worker_task.done()
    if not enablement["final_state"]:
        posture = "disabled"
    elif not config_status["provider_config_valid"] or _last_failure is not None:
        posture = "failing"
    elif worker_running:
        posture = "running"
    else:
        posture = "stopped"

    if _worker_run_started_at is None:
        last_error = _last_failure
    else:
        last_error = _last_failure or next(
            iter(
                log_buffer.list_events(
                    limit=1,
                    min_level="ERROR",
                    logger_names={__name__},
                    since_epoch_seconds=_worker_run_started_at,
                )
            ),
            None,
        )
    return {
        "posture": posture,
        "worker_running": worker_running,
        "enabled_by_env": bool(enablement["enabled_by_env"]),
        "enabled_by_config": bool(enablement["enabled_by_config"]),
        "final_state": bool(enablement["final_state"]),
        "provider_config_valid": bool(config_status["provider_config_valid"]),
        "provider_config_missing": tuple(config_status["provider_config_missing"]),
        "poll_interval_seconds": _poll_interval_seconds(),
        "batch_size": _batch_size(),
        "last_error": last_error,
        "last_processed_count": _last_processed_count,
        "last_run_completed_at": _last_run_completed_at,
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
        "product_truth_mutation": False,
        "consumer_activation": False,
    }


__all__ = ["get_metrics", "run_once", "start_worker", "stop_worker"]
