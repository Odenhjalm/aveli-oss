"""Store offer videos, append moderation and binding events, and read the current binding under baseline slot 0192."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


async def insert_special_offer_video(
    conn: Any,
    *,
    special_offer_id: str,
    media_asset_id: str,
    uploaded_by_subject_id: str,
    original_filename: str,
    size_bytes: int,
) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            insert into app.special_offer_videos (
              special_offer_id,
              media_asset_id,
              uploaded_by_subject_id,
              original_filename,
              size_bytes
            )
            values (%s::uuid, %s::uuid, %s::uuid, %s, %s)
            returning
              id::text as id,
              special_offer_id::text as special_offer_id,
              media_asset_id::text as media_asset_id,
              created_at
            """,
            (special_offer_id, media_asset_id, uploaded_by_subject_id, original_filename, int(size_bytes)),
        )
        row = await cur.fetchone()
    return dict(row)


async def get_latest_special_offer_video(conn: Any, *, special_offer_id: str) -> dict[str, Any] | None:
    """Return the latest upload with its media state and most recent moderation decision."""
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select
              v.id::text as video_id,
              v.special_offer_id::text as special_offer_id,
              v.media_asset_id::text as media_asset_id,
              v.created_at,
              ma.state::text as media_state,
              ma.failure_reason as media_failure_reason,
              lm.moderation_status,
              lm.reason_code as moderation_reason_code
            from app.special_offer_videos as v
            join app.media_assets as ma
              on ma.id = v.media_asset_id
            left join lateral (
              select me.moderation_status, me.reason_code
              from app.special_offer_video_moderation_events as me
              where me.video_id = v.id
              order by me.event_sequence desc
              limit 1
            ) as lm on true
            where v.special_offer_id = %s::uuid
            order by v.created_at desc, v.id desc
            limit 1
            """,
            (special_offer_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_special_offer_video_by_media_asset(conn: Any, *, media_asset_id: str) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select
              v.id::text as video_id,
              v.special_offer_id::text as special_offer_id,
              v.media_asset_id::text as media_asset_id,
              v.uploaded_by_subject_id::text as uploaded_by_subject_id,
              so.teacher_id::text as offer_teacher_id
            from app.special_offer_videos as v
            join app.special_offers as so
              on so.id = v.special_offer_id
            where v.media_asset_id = %s::uuid
            """,
            (media_asset_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_current_special_offer_video(
    conn: Any,
    *,
    special_offer_id: str,
    for_update: bool = False,
) -> dict[str, Any] | None:
    """Return the current video or None. Use for_update to serialize binding changes on the offer row."""
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        if for_update:
            await cur.execute(
                "select id from app.special_offers where id = %s::uuid for update",
                (special_offer_id,),
            )
        await cur.execute(
            """
            select
              cb.special_offer_id::text as special_offer_id,
              cb.video_id::text as video_id,
              cb.media_asset_id::text as media_asset_id,
              cb.playback_object_path,
              cb.playback_format
            from app.special_offer_video_current_binding as cb
            where cb.special_offer_id = %s::uuid
            """,
            (special_offer_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_moderation_event(
    conn: Any,
    *,
    video_id: str,
    moderation_status: str,
    moderation_provider: str | None,
    moderation_provider_version: str | None,
    reason_code: str | None,
    sampled_frame_count: int | None,
    moderation_payload_hash: str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            insert into app.special_offer_video_moderation_events (
              video_id,
              moderation_status,
              moderation_provider,
              moderation_provider_version,
              reason_code,
              sampled_frame_count,
              moderation_payload_hash,
              metadata
            )
            values (%s::uuid, %s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                video_id,
                moderation_status,
                _text(moderation_provider),
                _text(moderation_provider_version),
                _text(reason_code),
                sampled_frame_count,
                _text(moderation_payload_hash),
                json.dumps(metadata or {}, ensure_ascii=False, default=str),
            ),
        )


async def insert_binding_event(
    conn: Any,
    *,
    special_offer_id: str,
    video_id: str,
    binding_status: str,
    actor_subject_id: str | None = None,
    reason_code: str | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            insert into app.special_offer_video_binding_events (
              special_offer_id,
              video_id,
              binding_status,
              actor_subject_id,
              reason_code,
              request_id,
              metadata
            )
            values (%s::uuid, %s::uuid, %s, %s::uuid, %s, %s, %s::jsonb)
            """,
            (
                special_offer_id,
                video_id,
                binding_status,
                actor_subject_id,
                _text(reason_code),
                _text(request_id),
                json.dumps(metadata or {}, ensure_ascii=False, default=str),
            ),
        )


async def retire_special_offer_video_media(conn: Any, *, media_asset_id: str, reason_code: str) -> None:
    """Mark a ready video deleted only after unbinding it for the same reason."""
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            "select app.canonical_retire_special_offer_video_media_asset(%s::uuid, %s)",
            (str(UUID(str(media_asset_id))), reason_code),
        )


__all__ = [
    "get_current_special_offer_video",
    "get_latest_special_offer_video",
    "get_special_offer_video_by_media_asset",
    "insert_binding_event",
    "insert_moderation_event",
    "insert_special_offer_video",
    "retire_special_offer_video_media",
]
