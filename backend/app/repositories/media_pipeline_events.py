from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from ..observability import log_buffer

logger = logging.getLogger(__name__)

EVENT_TYPES = frozenset(
    {
        "upload_completed",
        "processing_started",
        "attempt_started",
        "source_materialized",
        "transcode_started",
        "transcode_completed",
        "derived_upload_completed",
        "ready",
        "deferred",
        "retry_scheduled",
        "failed",
    }
)
PIPELINE_STAGES = frozenset(
    {
        "uploaded",
        "processing",
        "attempting",
        "source_materialized",
        "transcoding",
        "transcoded",
        "derived_uploaded",
        "ready",
        "deferred",
        "retry_scheduled",
        "failed",
    }
)
SEVERITIES = frozenset({"info", "warning", "error"})
_MISSING_LEDGER_SQLSTATES = frozenset({"42P01", "42883"})
_FORBIDDEN_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "auth_header",
        "bucket",
        "download_url",
        "email",
        "headers",
        "input_path",
        "local_path",
        "object_path",
        "original_object_path",
        "output_path",
        "path",
        "playback_object_path",
        "playback_path",
        "playback_url",
        "public_url",
        "refresh_token",
        "resolved_url",
        "signed_url",
        "source_path",
        "stack_trace",
        "storage_bucket",
        "storage_path",
        "storage_url",
        "temp_path",
        "token",
        "traceback",
        "upload_url",
    }
)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _is_missing_ledger_error(exc: BaseException) -> bool:
    return str(getattr(exc, "sqlstate", "") or "") in _MISSING_LEDGER_SQLSTATES


def _normalize_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _sanitize_failure_reason(value: Any) -> str | None:
    normalized = _normalize_text(value)
    if normalized is None:
        return None
    return log_buffer.sanitize_string(normalized)


def _failure_payload(*, reason: Any, timestamp: Any = None) -> dict[str, Any] | None:
    sanitized = _sanitize_failure_reason(reason)
    if sanitized is None:
        return None
    payload: dict[str, Any] = {"reason": sanitized}
    failure_timestamp = _iso(timestamp)
    if failure_timestamp is not None:
        payload["timestamp"] = failure_timestamp
    return payload


def _validate_metadata(value: Any, *, path: str = "metadata") -> Any:
    if value is None:
        return {}
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for raw_key, raw_value in value.items():
            key = str(raw_key)
            if key.strip().lower() in _FORBIDDEN_METADATA_KEYS:
                raise ValueError(f"media pipeline event metadata contains forbidden key: {path}.{key}")
            normalized[key] = _validate_metadata(raw_value, path=f"{path}.{key}")
        return normalized
    if isinstance(value, list):
        return [
            _validate_metadata(item, path=f"{path}[]")
            for item in value
        ]
    if isinstance(value, tuple):
        return [
            _validate_metadata(item, path=f"{path}[]")
            for item in value
        ]
    if isinstance(value, str):
        return log_buffer.sanitize_string(value)
    return value


def _normalize_event_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(row["event_id"]),
        "event_sequence": int(row["event_sequence"]),
        "media_asset_id": str(row["media_asset_id"]),
        "event_type": str(row["event_type"]),
        "pipeline_stage": str(row["pipeline_stage"]),
        "asset_state": _normalize_text(row.get("asset_state")),
        "attempt_number": (
            int(row["attempt_number"])
            if row.get("attempt_number") is not None
            else None
        ),
        "next_retry_at": _iso(row.get("next_retry_at")),
        "failure_reason": _sanitize_failure_reason(row.get("failure_reason")),
        "emitted_by": _normalize_text(row.get("emitted_by")),
        "severity": _normalize_text(row.get("severity")),
        "occurred_at": _iso(row.get("occurred_at")),
        "metadata": _validate_metadata(row.get("metadata") or {}),
    }


def _empty_status(
    *,
    media_asset_id: str,
    asset_state: str,
    attempts: int,
    next_retry_at: Any,
    failure_reason: Any,
    failure_timestamp: Any = None,
) -> dict[str, Any]:
    return {
        "media_asset_id": media_asset_id,
        "asset_state": asset_state,
        "pipeline_stage": "observability_gap",
        "attempts": attempts,
        "next_retry_at": _iso(next_retry_at),
        "last_event": None,
        "failure": _failure_payload(
            reason=failure_reason,
            timestamp=failure_timestamp,
        ),
        "observability": {
            "ledger_present": False,
            "source": "asset_state_only",
        },
    }


async def record_media_pipeline_event(
    *,
    media_asset_id: str,
    event_type: str,
    pipeline_stage: str,
    asset_state: str | None = None,
    attempt_number: int | None = None,
    next_retry_at: Any | None = None,
    failure_reason: str | None = None,
    emitted_by: str = "system",
    severity: str = "info",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_event_type = str(event_type or "").strip().lower()
    normalized_stage = str(pipeline_stage or "").strip().lower()
    normalized_severity = str(severity or "").strip().lower()
    if normalized_event_type not in EVENT_TYPES:
        raise ValueError("unsupported media pipeline event type")
    if normalized_stage not in PIPELINE_STAGES:
        raise ValueError("unsupported media pipeline stage")
    if normalized_severity not in SEVERITIES:
        raise ValueError("unsupported media pipeline event severity")
    if attempt_number is not None and int(attempt_number) < 0:
        raise ValueError("attempt_number must be non-negative")

    sanitized_metadata = _validate_metadata(metadata or {})
    query = """
        select
            event_id,
            event_sequence,
            media_asset_id,
            event_type,
            pipeline_stage,
            asset_state::text as asset_state,
            attempt_number,
            next_retry_at,
            failure_reason,
            emitted_by,
            severity,
            occurred_at,
            metadata
        from app.record_media_pipeline_event(
            %s::uuid,
            %s,
            %s,
            %s::app.media_state,
            %s::integer,
            %s::timestamptz,
            %s,
            %s,
            %s,
            %s::jsonb
        )
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    media_asset_id,
                    normalized_event_type,
                    normalized_stage,
                    asset_state,
                    int(attempt_number) if attempt_number is not None else None,
                    next_retry_at,
                    failure_reason,
                    emitted_by,
                    normalized_severity,
                    Jsonb(sanitized_metadata),
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("media pipeline event was not returned")
    return _normalize_event_row(dict(row))


async def record_media_pipeline_event_safely(
    *,
    media_asset_id: str,
    event_type: str,
    pipeline_stage: str,
    asset_state: str | None = None,
    attempt_number: int | None = None,
    next_retry_at: Any | None = None,
    failure_reason: str | None = None,
    emitted_by: str = "system",
    severity: str = "info",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    try:
        return await record_media_pipeline_event(
            media_asset_id=media_asset_id,
            event_type=event_type,
            pipeline_stage=pipeline_stage,
            asset_state=asset_state,
            attempt_number=attempt_number,
            next_retry_at=next_retry_at,
            failure_reason=failure_reason,
            emitted_by=emitted_by,
            severity=severity,
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning(
            "Media pipeline durable event emission failed media_asset_id=%s event_type=%s error=%s",
            media_asset_id,
            event_type,
            exc,
        )
        return None


async def list_media_pipeline_events_for_asset(
    media_asset_id: str,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(int(limit or 50), 200))
    query = """
        select
            event_id,
            event_sequence,
            media_asset_id,
            event_type,
            pipeline_stage,
            asset_state::text as asset_state,
            attempt_number,
            next_retry_at,
            failure_reason,
            emitted_by,
            severity,
            occurred_at,
            metadata
        from app.media_pipeline_events
        where media_asset_id = %s::uuid
        order by event_sequence asc
        limit %s
    """
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (media_asset_id, bounded_limit))
                rows = await cur.fetchall()
    except Exception as exc:
        if _is_missing_ledger_error(exc):
            return []
        raise
    return [_normalize_event_row(dict(row)) for row in rows]


async def get_media_pipeline_status(
    media_asset_id: str,
    *,
    media_asset: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    asset = media_asset
    if asset is None:
        query = """
            select
                id,
                state::text as state,
                error_message,
                failure_reason,
                failure_timestamp,
                processing_attempts,
                next_retry_at
            from app.media_assets
            where id = %s::uuid
            limit 1
        """
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (media_asset_id,))
                row = await cur.fetchone()
        if row is None:
            return None
        asset = dict(row)

    normalized_media_asset_id = str(asset.get("id") or media_asset_id)
    asset_state = str(asset.get("state") or "").strip().lower()
    attempts = int(asset.get("processing_attempts") or 0)
    next_retry_at = asset.get("next_retry_at")
    asset_failure_reason = asset.get("failure_reason") or asset.get("error_message")
    asset_failure_timestamp = asset.get("failure_timestamp")

    latest_query = """
        select
            event_id,
            event_sequence,
            media_asset_id,
            event_type,
            pipeline_stage,
            asset_state::text as asset_state,
            attempt_number,
            next_retry_at,
            failure_reason,
            emitted_by,
            severity,
            occurred_at,
            metadata
        from app.media_pipeline_events
        where media_asset_id = %s::uuid
        order by event_sequence desc
        limit 1
    """
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(latest_query, (normalized_media_asset_id,))
                row = await cur.fetchone()
    except Exception as exc:
        if _is_missing_ledger_error(exc):
            return _empty_status(
                media_asset_id=normalized_media_asset_id,
                asset_state=asset_state,
                attempts=attempts,
                next_retry_at=next_retry_at,
                failure_reason=asset_failure_reason,
                failure_timestamp=asset_failure_timestamp,
            )
        raise

    if row is None:
        return _empty_status(
            media_asset_id=normalized_media_asset_id,
            asset_state=asset_state,
            attempts=attempts,
            next_retry_at=next_retry_at,
            failure_reason=asset_failure_reason,
            failure_timestamp=asset_failure_timestamp,
        )

    event = _normalize_event_row(dict(row))
    failure_reason = (
        event.get("failure_reason")
        if event.get("event_type") == "failed"
        else _sanitize_failure_reason(asset_failure_reason)
    )
    return {
        "media_asset_id": normalized_media_asset_id,
        "asset_state": asset_state,
        "pipeline_stage": str(event.get("pipeline_stage") or "observability_gap"),
        "attempts": attempts,
        "next_retry_at": _iso(event.get("next_retry_at") or next_retry_at),
        "last_event": {
            "event_type": str(event["event_type"]),
            "occurred_at": event.get("occurred_at"),
        },
        "failure": _failure_payload(
            reason=failure_reason,
            timestamp=event.get("occurred_at") or asset_failure_timestamp,
        ),
        "observability": {
            "ledger_present": True,
            "source": "durable_event_ledger",
        },
    }
