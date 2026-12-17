from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import settings
from ..observability import log_buffer
from ..repositories import (
    media_assets as media_assets_repo,
    media_resolution_failures as media_resolution_failures_repo,
)
from . import (
    app_review_explanation,
    course_drip_worker,
    decision_intelligence,
    livekit_events,
    media_transcode_worker,
    membership_expiry_warnings,
    notifications_dispatcher_worker,
    provider_evidence_interpreter_worker,
    provider_room_reconciliation_worker,
    safe_removal_worker,
)

logger = logging.getLogger(__name__)

_DEFAULT_LIMIT = 20
_MAX_LIMIT = 50
_MEDIA_FAILURE_LIMIT = 25
_CLEANUP_ACTIVITY_LIMIT = 100
_CLEANUP_WINDOWS = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _parse_timestamp(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _clamp_limit(limit: int | None) -> int:
    return max(1, min(int(limit or _DEFAULT_LIMIT), _MAX_LIMIT))


def _normalize_window(window: str | None) -> tuple[str, timedelta]:
    normalized = str(window or "24h").strip().lower()
    if normalized not in _CLEANUP_WINDOWS:
        raise ValueError(
            f"Unsupported window '{window}'. Expected one of: {', '.join(_CLEANUP_WINDOWS)}"
        )
    return normalized, _CLEANUP_WINDOWS[normalized]


def _normalize_log_item(event: dict[str, Any], *, source: str) -> dict[str, Any]:
    return {
        "source": source,
        "timestamp": event.get("timestamp"),
        "severity": event.get("level"),
        "component": event.get("component"),
        "event": event.get("event"),
        "message": event.get("message"),
        "details": log_buffer.sanitize_value(event.get("fields") or {}),
    }


def _normalize_media_asset_failure(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": "media_assets",
        "timestamp": _iso(row.get("updated_at")),
        "severity": "ERROR",
        "component": "media_processing",
        "event": "media_asset_failed",
        "message": log_buffer.sanitize_string(
            str(row.get("error_message") or "Media asset failed")
        ),
        "details": {
            "failure_type": "asset_processing",
            "asset_id": str(row.get("id")),
            "course_id": str(row.get("course_id")) if row.get("course_id") else None,
            "lesson_id": str(row.get("lesson_id")) if row.get("lesson_id") else None,
            "media_type": row.get("media_type"),
            "purpose": row.get("purpose"),
            "state": row.get("state"),
            "processing_attempts": int(row.get("processing_attempts") or 0),
            "processing_locked_at": _iso(row.get("processing_locked_at")),
            "next_retry_at": _iso(row.get("next_retry_at")),
            "source_bucket": row.get("storage_bucket"),
            "source_path": row.get("original_object_path"),
            "playback_bucket": row.get("storage_bucket"),
            "playback_path": row.get("playback_object_path"),
            "home_player_upload_id": (
                str(row.get("home_player_upload_id"))
                if row.get("home_player_upload_id")
                else None
            ),
            "home_player_upload_title": row.get("home_player_upload_title"),
            "home_player_upload_active": row.get("home_player_upload_active"),
        },
    }


def _normalize_resolution_failure(row: dict[str, Any]) -> dict[str, Any]:
    reason = str(row.get("reason") or "unsupported")
    return {
        "source": "media_resolution_failures",
        "timestamp": _iso(row.get("created_at")),
        "severity": "ERROR",
        "component": "media_processing",
        "event": f"media_resolution_{reason}",
        "message": f"Media resolution failed ({reason})",
        "details": {
            "failure_type": "resolution",
            "id": int(row.get("id") or 0),
            "lesson_media_id": (
                str(row.get("lesson_media_id")) if row.get("lesson_media_id") else None
            ),
            "asset_id": str(row.get("media_asset_id"))
            if row.get("media_asset_id")
            else None,
            "lesson_id": str(row.get("lesson_id")) if row.get("lesson_id") else None,
            "course_id": str(row.get("course_id")) if row.get("course_id") else None,
            "mode": row.get("mode"),
            "reason": reason,
            "details": log_buffer.sanitize_value(row.get("details") or {}),
        },
    }


def _matches_asset_id(event: dict[str, Any], asset_id: str) -> bool:
    details = event.get("details") or {}
    for key in ("asset_id", "media_id", "media_asset_id"):
        if str(details.get(key) or "").strip() == asset_id:
            return True
    return False


def _sorted_items(
    items: list[dict[str, Any]], *, limit: int | None = None
) -> list[dict[str, Any]]:
    sorted_items = sorted(
        items,
        key=lambda item: (
            _parse_timestamp(item.get("timestamp")),
            item.get("event") or "",
        ),
        reverse=True,
    )
    if limit is None:
        return sorted_items
    return sorted_items[:limit]


def _status_from_flags(
    *,
    worker_running: bool,
    last_error: dict[str, Any] | None,
    degraded_signal: bool = False,
    enabled: bool = True,
    verification_mode: bool = False,
    write_suppressed: bool = False,
) -> str:
    if verification_mode and write_suppressed:
        if not worker_running:
            return "stopped"
        if last_error is not None:
            return "degraded"
        return "ok"
    if not enabled:
        return "disabled"
    if not worker_running:
        return "stopped"
    if degraded_signal or last_error is not None:
        return "degraded"
    return "ok"


async def get_recent_errors(limit: int | None = None) -> dict[str, Any]:
    bounded_limit = _clamp_limit(limit)
    log_items = [
        _normalize_log_item(event, source="log_buffer")
        for event in log_buffer.list_events(limit=bounded_limit * 4, min_level="ERROR")
    ]
    media_items = [
        _normalize_media_asset_failure(row)
        for row in await media_assets_repo.list_media_failures(limit=bounded_limit)
    ]
    resolution_items = [
        _normalize_resolution_failure(row)
        for row in await media_resolution_failures_repo.list_recent_media_resolution_failures(
            limit=bounded_limit
        )
    ]
    recent_errors = _sorted_items(
        [*log_items, *media_items, *resolution_items],
        limit=bounded_limit,
    )
    return {
        "generated_at": _iso(_now()),
        "limit_applied": bounded_limit,
        "recent_errors": recent_errors,
        "sources_consulted": [
            "log_buffer",
            "media_assets",
            "media_resolution_failures",
        ],
    }


async def get_media_failures(asset_id: str | None = None) -> dict[str, Any]:
    normalized_asset_id = str(asset_id or "").strip() or None
    asset_failures = [
        _normalize_media_asset_failure(row)
        for row in await media_assets_repo.list_media_failures(
            limit=_MEDIA_FAILURE_LIMIT,
            media_id=normalized_asset_id,
        )
    ]
    resolution_failures = [
        _normalize_resolution_failure(row)
        for row in await media_resolution_failures_repo.list_recent_media_resolution_failures(
            limit=_MEDIA_FAILURE_LIMIT,
            media_asset_id=normalized_asset_id,
        )
    ]
    related_log_events = [
        _normalize_log_item(event, source="log_buffer")
        for event in log_buffer.list_events(
            limit=_MEDIA_FAILURE_LIMIT,
            min_level="WARNING",
            components={"media_processing", "upload_pipeline"},
        )
    ]
    if normalized_asset_id is not None:
        related_log_events = [
            event
            for event in related_log_events
            if _matches_asset_id(event, normalized_asset_id)
        ]
    media_failures = _sorted_items(
        [*asset_failures, *resolution_failures, *related_log_events]
    )
    summary = Counter(
        str((item.get("details") or {}).get("failure_type") or item.get("source"))
        for item in media_failures
    )
    return {
        "generated_at": _iso(_now()),
        "asset_id": normalized_asset_id,
        "media_failures": media_failures,
        "summary": dict(sorted(summary.items())),
    }


async def get_cleanup_activity(window: str | None = None) -> dict[str, Any]:
    normalized_window, delta = _normalize_window(window)
    start = _now() - delta
    events = [
        _normalize_log_item(event, source="log_buffer")
        for event in log_buffer.list_events(
            limit=_CLEANUP_ACTIVITY_LIMIT,
            components={"cleanup"},
            since_epoch_seconds=start.timestamp(),
        )
    ]
    summary = Counter(item.get("event") or "unknown" for item in events)
    return {
        "generated_at": _iso(_now()),
        "window": normalized_window,
        "window_start": _iso(start),
        "cleanup_activity": _sorted_items(events),
        "summary": {
            "total_events": len(events),
            "event_counts": dict(sorted(summary.items())),
        },
    }


async def get_worker_health() -> dict[str, Any]:
    course_drip_metrics = course_drip_worker.get_metrics()
    transcode_metrics = await media_transcode_worker.get_metrics()
    webhook_metrics = livekit_events.get_metrics()
    membership_metrics = membership_expiry_warnings.get_metrics()
    notification_metrics = notifications_dispatcher_worker.get_metrics()
    provider_interpreter_metrics = provider_evidence_interpreter_worker.get_metrics()
    provider_room_reconciliation_metrics = (
        provider_room_reconciliation_worker.get_metrics()
    )
    safe_removal_metrics = safe_removal_worker.get_metrics()

    course_drip_reconciliation = (
        course_drip_metrics.get("intro_transition_reconciliation") or {}
    )
    course_drip_verification_mode = bool(
        course_drip_metrics.get("verification_mode")
    )
    course_drip_write_suppressed = bool(course_drip_metrics.get("write_suppressed"))

    # Read liveness from the database, not from course_drip_metrics.
    #
    # This function is only ever served by the Fly `app` process group, and the
    # drip worker only ever runs in `worker` (fly.toml [processes];
    # mvp_worker.py starts it, main.py's _local_background_workers does not
    # contain it at all). Every module global in course_drip_worker is therefore
    # untouched here: worker_running would read False and unlock_debt would read
    # None forever, no matter how the worker was actually doing. The heartbeat
    # row crosses that boundary; the globals cannot.
    try:
        heartbeat = await course_drip_worker.read_heartbeat()
        heartbeat_available = True
    except Exception:  # pragma: no cover - health must not fail on its own read
        logger.exception("Course drip heartbeat read failed")
        heartbeat = None
        heartbeat_available = False

    stale_after_seconds = course_drip_worker.heartbeat_stale_after_seconds()
    heartbeat_age_seconds = heartbeat.get("age_seconds") if heartbeat else None
    course_drip_heartbeat_stale = bool(
        heartbeat_age_seconds is not None
        and heartbeat_age_seconds > stale_after_seconds
    )

    # The drip unlock invariant, as measured at the end of the worker's own last
    # run — not against wall clock. Between runs there is always up to one poll
    # interval of legitimate debt, so a wall-clock reading would alarm daily.
    # None means no run has ever evaluated it, which is unknown, not clean.
    course_drip_unlock_debt = (
        heartbeat.get("unlock_debt_enrollments") if heartbeat else None
    )

    # Liveness from EITHER signal, because each is authoritative where the other
    # is blind.
    #
    # The heartbeat crosses the process boundary and is the only evidence the
    # `app` process can have. But it is written by run_once, so it says nothing
    # about a worker that is alive and legitimately not working: in verification
    # mode the worker runs an idle loop and never calls run_once at all, and a
    # freshly started worker has no row until its first pass finishes. Reading
    # heartbeat-only reported both of those as "stopped", which was wrong and is
    # the regression this line fixes.
    #
    # So: a fresh heartbeat proves it runs, and an live in-process task also
    # proves it runs — for whoever happens to be that process. Neither alone is
    # sufficient, and staleness only condemns a worker we cannot otherwise see.
    course_drip_task_alive = bool(course_drip_metrics.get("worker_running"))
    course_drip_running = bool(
        course_drip_task_alive
        or (heartbeat is not None and not course_drip_heartbeat_stale)
    )

    course_drip_status = _status_from_flags(
        worker_running=course_drip_running,
        last_error=course_drip_metrics.get("last_error"),
        degraded_signal=bool(
            int(course_drip_reconciliation.get("terminal_failure_count") or 0) > 0
            or (course_drip_unlock_debt is not None and int(course_drip_unlock_debt) > 0)
            or course_drip_heartbeat_stale
        ),
        enabled=bool(course_drip_metrics.get("final_state")),
        verification_mode=course_drip_verification_mode,
        write_suppressed=course_drip_write_suppressed,
    )

    transcode_enabled = bool(transcode_metrics.get("final_state"))
    transcode_last_error = transcode_metrics.get("last_error")
    transcode_queue = transcode_metrics.get("queue_summary") or {}
    transcode_verification_mode = bool(transcode_metrics.get("verification_mode"))
    transcode_write_suppressed = bool(transcode_metrics.get("write_suppressed"))
    transcode_status = _status_from_flags(
        worker_running=bool(transcode_metrics.get("worker_running")),
        last_error=transcode_last_error,
        degraded_signal=bool(
            int(transcode_queue.get("failed") or 0) > 0
            or int(transcode_queue.get("stale_processing_locks") or 0) > 0
        ),
        enabled=transcode_enabled,
        verification_mode=transcode_verification_mode,
        write_suppressed=transcode_write_suppressed,
    )

    webhook_verification_mode = bool(webhook_metrics.get("verification_mode"))
    webhook_write_suppressed = bool(webhook_metrics.get("write_suppressed"))
    webhook_status = _status_from_flags(
        worker_running=bool(webhook_metrics.get("worker_running")),
        last_error=webhook_metrics.get("last_failure"),
        verification_mode=webhook_verification_mode,
        write_suppressed=webhook_write_suppressed,
    )

    membership_verification_mode = bool(membership_metrics.get("verification_mode"))
    membership_write_suppressed = bool(membership_metrics.get("write_suppressed"))
    membership_status = _status_from_flags(
        worker_running=bool(membership_metrics.get("worker_running")),
        last_error=membership_metrics.get("last_error"),
        verification_mode=membership_verification_mode,
        write_suppressed=membership_write_suppressed,
    )

    notification_verification_mode = bool(notification_metrics.get("verification_mode"))
    notification_write_suppressed = bool(notification_metrics.get("write_suppressed"))
    notification_status = _status_from_flags(
        worker_running=bool(notification_metrics.get("worker_running")),
        last_error=notification_metrics.get("last_error"),
        verification_mode=notification_verification_mode,
        write_suppressed=notification_write_suppressed,
    )

    provider_interpreter_status = str(
        provider_interpreter_metrics.get("posture") or "stopped"
    )
    provider_interpreter_verification_mode = bool(
        provider_interpreter_metrics.get("verification_mode")
    )
    provider_interpreter_write_suppressed = bool(
        provider_interpreter_metrics.get("write_suppressed")
    )

    provider_room_reconciliation_status = str(
        provider_room_reconciliation_metrics.get("posture") or "stopped"
    )

    safe_removal_verification_mode = bool(safe_removal_metrics.get("verification_mode"))
    safe_removal_write_suppressed = bool(safe_removal_metrics.get("write_suppressed"))
    safe_removal_status = _status_from_flags(
        worker_running=bool(safe_removal_metrics.get("worker_running")),
        last_error=safe_removal_metrics.get("last_error"),
        verification_mode=safe_removal_verification_mode,
        write_suppressed=safe_removal_write_suppressed,
    )

    worker_health = {
        "course_drip": {
            "status": course_drip_status,
            # From the heartbeat, not from the module global: this function is
            # served by the `app` process, where the global is always False.
            "worker_running": course_drip_running,
            "worker_task_alive_in_this_process": course_drip_task_alive,
            "enabled_by_mcp_mode": bool(
                course_drip_metrics.get("enabled_by_mcp_mode")
            ),
            "enabled_by_env": bool(course_drip_metrics.get("enabled_by_env")),
            "enabled_by_config": bool(
                course_drip_metrics.get("enabled_by_config")
            ),
            "final_state": bool(course_drip_metrics.get("final_state")),
            "poll_interval_seconds": int(
                course_drip_metrics.get("poll_interval_seconds") or 0
            ),
            "last_error": log_buffer.sanitize_value(
                course_drip_metrics.get("last_error")
            ),
            "intro_transition_reconciliation": log_buffer.sanitize_value(
                course_drip_reconciliation
            ),
            "verification_mode": course_drip_verification_mode,
            "write_suppressed": course_drip_write_suppressed,
            "unlock_debt_enrollments": course_drip_unlock_debt,
            "unlock_debt_lessons": (
                heartbeat.get("unlock_debt_lessons") if heartbeat else None
            ),
            "unlock_debt_evaluated_at": _iso(
                heartbeat.get("last_run_completed_at") if heartbeat else None
            ),
            "heartbeat_available": heartbeat_available,
            "heartbeat_present": heartbeat is not None,
            "heartbeat_age_seconds": heartbeat_age_seconds,
            "heartbeat_stale": course_drip_heartbeat_stale,
            "heartbeat_stale_after_seconds": stale_after_seconds,
            "last_run_started_at": _iso(
                heartbeat.get("last_run_started_at") if heartbeat else None
            ),
            "last_run_completed_at": _iso(
                heartbeat.get("last_run_completed_at") if heartbeat else None
            ),
            "last_run_duration_ms": (
                heartbeat.get("run_duration_ms") if heartbeat else None
            ),
            "last_run_advanced_enrollments": (
                heartbeat.get("advanced_enrollments") if heartbeat else None
            ),
        },
        "media_transcode": {
            "status": transcode_status,
            "worker_running": bool(transcode_metrics.get("worker_running")),
            "enabled_by_mcp_mode": bool(transcode_metrics.get("enabled_by_mcp_mode")),
            "enabled_by_env": bool(transcode_metrics.get("enabled_by_env")),
            "enabled_by_config": bool(transcode_metrics.get("enabled_by_config")),
            "final_state": bool(transcode_metrics.get("final_state")),
            "poll_interval_seconds": int(
                transcode_metrics.get("poll_interval_seconds") or 0
            ),
            "batch_size": int(transcode_metrics.get("batch_size") or 0),
            "max_attempts": int(transcode_metrics.get("max_attempts") or 0),
            "queue_summary": {
                "pending_upload": int(transcode_queue.get("pending_upload") or 0),
                "uploaded": int(transcode_queue.get("uploaded") or 0),
                "processing": int(transcode_queue.get("processing") or 0),
                "failed": int(transcode_queue.get("failed") or 0),
                "ready": int(transcode_queue.get("ready") or 0),
                "stale_processing_locks": int(
                    transcode_queue.get("stale_processing_locks") or 0
                ),
                "oldest_unfinished_created_at": _iso(
                    transcode_queue.get("oldest_unfinished_created_at")
                ),
            },
            "last_error": transcode_last_error,
            "verification_mode": transcode_verification_mode,
            "write_suppressed": transcode_write_suppressed,
        },
        "livekit_webhooks": {
            "status": webhook_status,
            "worker_running": bool(webhook_metrics.get("worker_running")),
            "queue_size": int(webhook_metrics.get("queue_size") or 0),
            "pending_jobs": int(webhook_metrics.get("pending_jobs") or 0),
            "failed_jobs": int(webhook_metrics.get("failed_jobs") or 0),
            "last_failure": log_buffer.sanitize_value(
                webhook_metrics.get("last_failure")
            ),
            "verification_mode": webhook_verification_mode,
            "write_suppressed": webhook_write_suppressed,
        },
        "membership_expiry_warnings": {
            "status": membership_status,
            "worker_running": bool(membership_metrics.get("worker_running")),
            "poll_interval_seconds": int(
                membership_metrics.get("poll_interval_seconds") or 0
            ),
            "last_error": membership_metrics.get("last_error"),
            "verification_mode": membership_verification_mode,
            "write_suppressed": membership_write_suppressed,
        },
        "notifications_dispatcher": {
            "status": notification_status,
            "worker_running": bool(notification_metrics.get("worker_running")),
            "poll_interval_seconds": int(
                notification_metrics.get("poll_interval_seconds") or 0
            ),
            "last_error": notification_metrics.get("last_error"),
            "verification_mode": notification_verification_mode,
            "write_suppressed": notification_write_suppressed,
        },
        "provider_evidence_interpreter": {
            "status": provider_interpreter_status,
            "worker_running": bool(provider_interpreter_metrics.get("worker_running")),
            "enabled_by_env": bool(provider_interpreter_metrics.get("enabled_by_env")),
            "enabled_by_config": bool(
                provider_interpreter_metrics.get("enabled_by_config")
            ),
            "final_state": bool(provider_interpreter_metrics.get("final_state")),
            "provider_config_valid": bool(
                provider_interpreter_metrics.get("provider_config_valid")
            ),
            "provider_config_missing": list(
                provider_interpreter_metrics.get("provider_config_missing") or ()
            ),
            "poll_interval_seconds": int(
                provider_interpreter_metrics.get("poll_interval_seconds") or 0
            ),
            "batch_size": int(provider_interpreter_metrics.get("batch_size") or 0),
            "last_error": log_buffer.sanitize_value(
                provider_interpreter_metrics.get("last_error")
            ),
            "last_processed_count": int(
                provider_interpreter_metrics.get("last_processed_count") or 0
            ),
            "last_run_completed_at": provider_interpreter_metrics.get(
                "last_run_completed_at"
            ),
            "verification_mode": provider_interpreter_verification_mode,
            "write_suppressed": provider_interpreter_write_suppressed,
        },
        "provider_room_reconciliation": {
            "status": provider_room_reconciliation_status,
            "running": bool(provider_room_reconciliation_metrics.get("running")),
            "disabled": bool(
                provider_room_reconciliation_metrics.get("disabled")
            ),
            "degraded": bool(
                provider_room_reconciliation_metrics.get("degraded")
            ),
            "stopped": bool(provider_room_reconciliation_metrics.get("stopped")),
            "worker_running": bool(
                provider_room_reconciliation_metrics.get("worker_running")
            ),
            "final_state": bool(
                provider_room_reconciliation_metrics.get("final_state")
            ),
            "batch_size": int(
                provider_room_reconciliation_metrics.get("batch_size") or 0
            ),
            "interval_seconds": float(
                provider_room_reconciliation_metrics.get("interval_seconds") or 0
            ),
            "processed": int(
                provider_room_reconciliation_metrics.get("processed") or 0
            ),
            "retried": int(
                provider_room_reconciliation_metrics.get("retried") or 0
            ),
            "succeeded": int(
                provider_room_reconciliation_metrics.get("succeeded") or 0
            ),
            "failed": int(
                provider_room_reconciliation_metrics.get("failed") or 0
            ),
            "oldest_eligible_age_seconds": (
                provider_room_reconciliation_metrics.get(
                    "oldest_eligible_age_seconds"
                )
            ),
            "in_flight": int(
                provider_room_reconciliation_metrics.get("in_flight") or 0
            ),
            "last_completion": provider_room_reconciliation_metrics.get(
                "last_completion"
            ),
            "last_error": log_buffer.sanitize_value(
                provider_room_reconciliation_metrics.get("last_error")
            ),
            "canonical_lifecycle_mutation": False,
            "startup_wired": False,
        },
        "safe_removal": {
            "status": safe_removal_status,
            "worker_running": bool(safe_removal_metrics.get("worker_running")),
            "poll_interval_seconds": int(
                safe_removal_metrics.get("poll_interval_seconds") or 0
            ),
            "last_error": safe_removal_metrics.get("last_error"),
            "verification_mode": safe_removal_verification_mode,
            "write_suppressed": safe_removal_write_suppressed,
        },
    }
    return {
        "generated_at": _iso(_now()),
        "worker_health": worker_health,
        "safety": {
            "logs_mcp_enabled": bool(settings.logs_mcp_enabled),
            "log_buffer_max_events": 500,
        },
    }


async def replay_flow(flow_id: str) -> dict[str, Any]:
    return decision_intelligence.replay_flow(flow_id)


async def build_app_review_explanation(flow_id: str) -> dict[str, Any]:
    return app_review_explanation.build_explanation_dict(flow_id)
