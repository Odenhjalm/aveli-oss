from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Mapping, Sequence

from fastapi import HTTPException, status

from ..config import settings
from ..repositories import home_audio_runtime as home_audio_runtime_repo
from ..repositories import media_assets as media_assets_repo
from . import storage_service
from . import courses_service, lesson_playback_service

logger = logging.getLogger(__name__)

_HOMEPLAYER_LOGO_CLOSED_KEY = "homeplayer_logo_closed"
_HOMEPLAYER_LOGO_OPEN_KEY = "homeplayer_logo_open"
_HOMEPLAYER_LOGO_CLOSED_PATH = "brand/logos/v2-20261105/aveli-logo-original.png"
_HOMEPLAYER_LOGO_OPEN_PATH = "brand/logos/v2-20261105/aveli-logo-original.png"

_HOME_AUDIO_MEDIA_STATES = frozenset(
    {"pending_upload", "uploaded", "processing", "ready", "failed"}
)
_HOME_AUDIO_DEFAULT_LIMIT = 30
_HOME_AUDIO_MAX_LIMIT = 50
_HOME_AUDIO_ROTATION_INTERVAL_SECONDS = 15 * 60
_HOME_AUDIO_READY_SIGNING_CONCURRENCY = 6
_HOME_AUDIO_OBSERVABILITY_MESSAGE = "HOME_AUDIO_OBSERVATORY_V1"


@dataclass
class HomeAudioObservability:
    backend_request_id: str | None
    startup_trace_id: str | None
    started_at: float = field(default_factory=perf_counter)

    def mark(self) -> float:
        return perf_counter()

    def duration_ms(self, started_at: float) -> float:
        return _duration_ms(started_at)

    def emit(
        self,
        event_name: str,
        *,
        phase: str,
        duration_ms: float,
        outcome: str = "complete",
        fields: Mapping[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "event_name": event_name,
            "duration_ms": round(float(duration_ms), 3),
            "startup_trace_id": self.startup_trace_id,
            "backend_request_id": self.backend_request_id,
            "phase": phase,
            "outcome": outcome,
        }
        payload.update(_safe_home_audio_observability_fields(fields or {}))
        logger.info(
            _HOME_AUDIO_OBSERVABILITY_MESSAGE,
            extra={"home_audio_observability": payload},
        )

    def emit_response_complete(
        self,
        *,
        item_count: int,
        ready_item_count: int,
        payload_bytes: int,
    ) -> None:
        backend_duration_ms = self.duration_ms(self.started_at)
        self.emit(
            "home_audio.response_complete",
            phase="response",
            duration_ms=backend_duration_ms,
            fields={
                "item_count": item_count,
                "ready_item_count": ready_item_count,
                "payload_bytes": payload_bytes,
                "backend_duration_ms": backend_duration_ms,
            },
        )


@dataclass
class _HomeAudioMediaResolutionStats:
    ready_item_count: int = 0
    media_asset_count: int = 0
    missing_asset_count: int = 0
    invalid_ready_count: int = 0
    signed_asset_count: int = 0
    signing_failure_count: int = 0
    duplicate_media_asset_count: int = 0
    media_resolution_duration_ms: float = 0.0
    signing_duration_ms: float = 0.0


_HOME_AUDIO_OBSERVABILITY_ALLOWED_FIELDS = frozenset(
    {
        "backend_duration_ms",
        "backend_request_id",
        "candidate_count",
        "concurrency_limit",
        "course_link_source_count",
        "direct_source_count",
        "duration_ms",
        "duplicate_media_asset_count",
        "filtered_item_count",
        "invalid_ready_count",
        "item_count",
        "item_limit",
        "media_asset_count",
        "missing_asset_count",
        "outcome",
        "payload_bytes",
        "phase",
        "ready_item_count",
        "signed_asset_count",
        "signing_failure_count",
        "startup_trace_id",
    }
)


def _duration_ms(started_at: float) -> float:
    return max(0.0, (perf_counter() - started_at) * 1000)


def _safe_home_audio_observability_fields(
    fields: Mapping[str, Any],
) -> dict[str, int | float | str | None]:
    safe: dict[str, int | float | str | None] = {}
    for raw_key, raw_value in fields.items():
        key = str(raw_key).strip()
        if key not in _HOME_AUDIO_OBSERVABILITY_ALLOWED_FIELDS:
            continue
        if raw_value is None:
            safe[key] = None
        elif isinstance(raw_value, bool):
            safe[key] = int(raw_value)
        elif isinstance(raw_value, int | float | str):
            safe[key] = raw_value
    return safe


def _normalized_home_audio_state(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in _HOME_AUDIO_MEDIA_STATES:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kanoniskt ljudläge för hemspelaren saknas.",
        )
    return normalized


async def _compose_home_audio_media(
    *,
    media_asset_id: str,
    media_state: str,
    playback_cache: dict[str, dict[str, Any] | None],
    media_asset_facts: Mapping[str, dict[str, Any] | None] | None = None,
) -> dict[str, Any] | None:
    if media_asset_id in playback_cache:
        return playback_cache[media_asset_id]

    resolved_url: str | None = None
    if media_state == "ready":
        try:
            if media_asset_facts is None:
                playback = await lesson_playback_service.resolve_media_asset_playback(
                    media_asset_id=media_asset_id
                )
            else:
                playback = (
                    await lesson_playback_service.resolve_media_asset_playback_from_asset(
                        media_asset_id=media_asset_id,
                        media_asset=media_asset_facts.get(media_asset_id),
                    )
                )
        except HTTPException as exc:
            logger.warning(
                "HOME_AUDIO_READY_PLAYBACK_UNAVAILABLE",
                extra={
                    "media_asset_id": media_asset_id,
                    "status_code": exc.status_code,
                },
            )
            playback_cache[media_asset_id] = None
            return None
        resolved_url = str(playback.get("resolved_url") or "").strip() or None
        if resolved_url is None:
            logger.warning(
                "HOME_AUDIO_READY_PLAYBACK_URL_MISSING",
                extra={"media_asset_id": media_asset_id},
            )
            playback_cache[media_asset_id] = None
            return None

    media = {
        "media_id": media_asset_id,
        "state": media_state,
        "resolved_url": resolved_url,
    }
    playback_cache[media_asset_id] = media
    return media


def _home_audio_item_from_row(
    row: Mapping[str, Any],
    *,
    media: dict[str, Any],
) -> dict[str, Any]:
    source_type = str(row.get("source_type") or "").strip()
    return {
        "source_type": source_type,
        "title": str(row.get("title") or "").strip(),
        "lesson_title": (
            None
            if source_type == "direct_upload"
            else str(row.get("lesson_title") or "").strip() or None
        ),
        "course_id": row.get("course_id"),
        "course_title": (
            str(row.get("course_title") or "").strip() or None
            if source_type == "course_link"
            else None
        ),
        "course_slug": (
            str(row.get("course_slug") or "").strip() or None
            if source_type == "course_link"
            else None
        ),
        "teacher_id": row.get("teacher_id"),
        "teacher_name": str(row.get("teacher_name") or "").strip() or None,
        "created_at": row.get("created_at"),
        "media": media,
    }


async def _filter_home_audio_candidate_rows(
    rows: Sequence[dict[str, Any]],
    *,
    normalized_user_id: str,
    lesson_access_cache: dict[str, bool],
) -> list[dict[str, Any]]:
    filtered_rows: list[dict[str, Any]] = []
    for row in rows:
        source_type = str(row.get("source_type") or "").strip()
        teacher_id = str(row.get("teacher_id") or "").strip()
        media_asset_id = str(row.get("media_asset_id") or "").strip()
        if not teacher_id or not media_asset_id:
            logger.warning(
                "HOME_AUDIO_SOURCE_ROW_INVALID",
                extra={"source_type": source_type},
            )
            continue

        if source_type == "course_link":
            lesson_id = str(row.get("lesson_id") or "").strip()
            if not lesson_id:
                logger.warning(
                    "HOME_AUDIO_COURSE_LINK_ROW_INVALID",
                    extra={"media_asset_id": media_asset_id},
                )
                continue
            can_access = lesson_access_cache.get(lesson_id)
            if can_access is None:
                access = await courses_service.read_canonical_lesson_access(
                    normalized_user_id, lesson_id
                )
                can_access = bool(access["can_access"])
                lesson_access_cache[lesson_id] = can_access
            if not can_access:
                continue
        elif source_type != "direct_upload":
            logger.warning(
                "HOME_AUDIO_SOURCE_TYPE_INVALID",
                extra={"source_type": source_type},
            )
            continue

        _normalized_home_audio_state(row.get("media_state"))
        filtered_rows.append(row)
    return filtered_rows


async def _resolve_ready_home_audio_media(
    rows: Sequence[Mapping[str, Any]],
    *,
    playback_cache: dict[str, dict[str, Any] | None],
) -> _HomeAudioMediaResolutionStats:
    ready_media_asset_ids_with_duplicates = [
        str(row.get("media_asset_id") or "").strip()
        for row in rows
        if _normalized_home_audio_state(row.get("media_state")) == "ready"
    ]
    ready_media_asset_ids = list(
        dict.fromkeys(
            media_asset_id
            for media_asset_id in ready_media_asset_ids_with_duplicates
            if media_asset_id
        )
    )
    stats = _HomeAudioMediaResolutionStats(
        ready_item_count=len(ready_media_asset_ids_with_duplicates),
        media_asset_count=len(ready_media_asset_ids),
        duplicate_media_asset_count=max(
            0,
            len(ready_media_asset_ids_with_duplicates) - len(ready_media_asset_ids),
        ),
    )
    unresolved_media_asset_ids = [
        media_asset_id
        for media_asset_id in ready_media_asset_ids
        if media_asset_id and media_asset_id not in playback_cache
    ]
    if not unresolved_media_asset_ids:
        return stats

    media_resolution_started_at = perf_counter()
    media_asset_facts = await media_assets_repo.get_media_asset_access_map(
        unresolved_media_asset_ids
    )
    stats.media_resolution_duration_ms = _duration_ms(media_resolution_started_at)
    stats.missing_asset_count = sum(
        1
        for media_asset_id in unresolved_media_asset_ids
        if media_asset_facts.get(media_asset_id) is None
    )
    semaphore = asyncio.Semaphore(_HOME_AUDIO_READY_SIGNING_CONCURRENCY)

    async def resolve_one(media_asset_id: str) -> None:
        async with semaphore:
            await _compose_home_audio_media(
                media_asset_id=media_asset_id,
                media_state="ready",
                playback_cache=playback_cache,
                media_asset_facts=media_asset_facts,
            )

    signing_started_at = perf_counter()
    await asyncio.gather(
        *(resolve_one(media_asset_id) for media_asset_id in unresolved_media_asset_ids)
    )
    stats.signing_duration_ms = _duration_ms(signing_started_at)
    failed_media_asset_ids = [
        media_asset_id
        for media_asset_id in unresolved_media_asset_ids
        if playback_cache.get(media_asset_id) is None
    ]
    stats.signing_failure_count = len(failed_media_asset_ids)
    stats.signed_asset_count = max(
        0,
        len(unresolved_media_asset_ids) - stats.signing_failure_count,
    )
    stats.invalid_ready_count = max(
        0,
        stats.signing_failure_count - stats.missing_asset_count,
    )
    return stats


def _public_homeplayer_logo_url(object_path: str) -> str:
    url = storage_service.StorageService(
        bucket=settings.media_public_bucket
    ).public_url(object_path)
    normalized = str(url or "").strip()
    if not normalized:
        raise storage_service.StorageServiceError("Home player logo URL is empty")
    return normalized


def build_homeplayer_logo_payload() -> dict[str, dict[str, str]]:
    return {
        "closed": {
            "asset_key": _HOMEPLAYER_LOGO_CLOSED_KEY,
            "resolved_url": _public_homeplayer_logo_url(_HOMEPLAYER_LOGO_CLOSED_PATH),
        },
        "open": {
            "asset_key": _HOMEPLAYER_LOGO_OPEN_KEY,
            "resolved_url": _public_homeplayer_logo_url(_HOMEPLAYER_LOGO_OPEN_PATH),
        },
    }


def _home_audio_rotation_bucket(now: datetime | None = None) -> int:
    resolved_now = now or datetime.now(timezone.utc)
    return int(resolved_now.timestamp()) // _HOME_AUDIO_ROTATION_INTERVAL_SECONDS


def _rotate_home_audio_candidates(
    candidates: list[dict[str, Any]],
    *,
    limit: int,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    if limit <= 0 or len(candidates) <= limit:
        return candidates
    offset = (_home_audio_rotation_bucket(now) * limit) % len(candidates)
    if offset == 0:
        return candidates
    return candidates[offset:] + candidates[:offset]


async def list_home_audio_media(
    user_id: str,
    *,
    limit: int = _HOME_AUDIO_DEFAULT_LIMIT,
    observability: HomeAudioObservability | None = None,
) -> Sequence[dict[str, Any]]:
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise ValueError("user_id is required for home audio")

    selection_started_at = perf_counter()
    capped_limit = max(
        1,
        min(int(limit or _HOME_AUDIO_DEFAULT_LIMIT), _HOME_AUDIO_MAX_LIMIT),
    )
    candidate_limit = max(100, min(capped_limit * 4, 250))

    direct_rows = await home_audio_runtime_repo.list_home_audio_direct_upload_sources(
        limit=candidate_limit
    )
    course_link_rows = (
        await home_audio_runtime_repo.list_home_audio_course_link_sources(
            limit=candidate_limit
        )
    )

    candidates = [
        {"source_type": "direct_upload", **dict(row)} for row in direct_rows
    ] + [{"source_type": "course_link", **dict(row)} for row in course_link_rows]
    candidates.sort(
        key=lambda row: (
            row.get("created_at"),
            str(row.get("media_asset_id") or ""),
        ),
        reverse=True,
    )
    candidates = _rotate_home_audio_candidates(candidates, limit=capped_limit)
    selection_duration_ms = _duration_ms(selection_started_at)

    lesson_access_cache: dict[str, bool] = {}
    playback_cache: dict[str, dict[str, Any] | None] = {}
    items: list[dict[str, Any]] = []
    candidate_index = 0
    filtered_item_count = 0
    media_resolution_duration_ms = 0.0
    signing_duration_ms = 0.0
    ready_item_count = 0
    ready_media_asset_ids_seen: set[str] = set()
    ready_media_asset_reference_count = 0
    missing_asset_count = 0
    invalid_ready_count = 0
    signed_asset_count = 0
    signing_failure_count = 0

    while len(items) < capped_limit and candidate_index < len(candidates):
        remaining = capped_limit - len(items)
        candidate_window = candidates[candidate_index : candidate_index + remaining]
        candidate_index += remaining
        filtering_started_at = perf_counter()
        window_rows = await _filter_home_audio_candidate_rows(
            candidate_window,
            normalized_user_id=normalized_user_id,
            lesson_access_cache=lesson_access_cache,
        )
        selection_duration_ms += _duration_ms(filtering_started_at)
        filtered_item_count += len(window_rows)
        for row in window_rows:
            if _normalized_home_audio_state(row.get("media_state")) != "ready":
                continue
            media_asset_id = str(row.get("media_asset_id") or "").strip()
            if media_asset_id:
                ready_media_asset_reference_count += 1
                ready_media_asset_ids_seen.add(media_asset_id)

        resolution_stats = await _resolve_ready_home_audio_media(
            window_rows,
            playback_cache=playback_cache,
        )
        media_resolution_duration_ms += resolution_stats.media_resolution_duration_ms
        signing_duration_ms += resolution_stats.signing_duration_ms
        ready_item_count += resolution_stats.ready_item_count
        missing_asset_count += resolution_stats.missing_asset_count
        invalid_ready_count += resolution_stats.invalid_ready_count
        signed_asset_count += resolution_stats.signed_asset_count
        signing_failure_count += resolution_stats.signing_failure_count

        for row in window_rows:
            if len(items) >= capped_limit:
                break
            media_asset_id = str(row.get("media_asset_id") or "").strip()
            media_state = _normalized_home_audio_state(row.get("media_state"))
            media = await _compose_home_audio_media(
                media_asset_id=media_asset_id,
                media_state=media_state,
                playback_cache=playback_cache,
            )
            if media is None:
                continue
            items.append(_home_audio_item_from_row(row, media=media))

    if observability is not None:
        media_asset_count = len(ready_media_asset_ids_seen)
        duplicate_media_asset_count = max(
            0,
            ready_media_asset_reference_count - media_asset_count,
        )
        observability.emit(
            "home_audio.selection_complete",
            phase="selection",
            duration_ms=selection_duration_ms,
            fields={
                "candidate_count": len(candidates),
                "filtered_item_count": filtered_item_count,
                "direct_source_count": len(direct_rows),
                "course_link_source_count": len(course_link_rows),
                "item_limit": capped_limit,
            },
        )
        observability.emit(
            "home_audio.media_resolution_complete",
            phase="media_resolution",
            duration_ms=media_resolution_duration_ms,
            fields={
                "ready_item_count": ready_item_count,
                "media_asset_count": media_asset_count,
                "missing_asset_count": missing_asset_count,
                "invalid_ready_count": invalid_ready_count,
            },
        )
        observability.emit(
            "home_audio.signing_complete",
            phase="signing",
            duration_ms=signing_duration_ms,
            fields={
                "ready_item_count": ready_item_count,
                "media_asset_count": media_asset_count,
                "signed_asset_count": signed_asset_count,
                "signing_failure_count": signing_failure_count,
                "duplicate_media_asset_count": duplicate_media_asset_count,
                "concurrency_limit": _HOME_AUDIO_READY_SIGNING_CONCURRENCY,
            },
        )

    return items
