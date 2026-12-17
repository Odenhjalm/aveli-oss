from __future__ import annotations

import logging
import hashlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from psycopg import errors
from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from ..services import media_upload_spool, storage_service
from ..utils import media_paths

logger = logging.getLogger(__name__)


async def request_lifecycle_evaluation(
    *,
    media_asset_ids: Iterable[str],
    trigger_source: str,
    subject_type: str,
    subject_id: str | None = None,
) -> int:
    normalized_ids = sorted(
        {
            str(media_asset_id).strip()
            for media_asset_id in media_asset_ids
            if str(media_asset_id or "").strip()
        }
    )
    logger.info(
        "MEDIA_LIFECYCLE_EVALUATION_REQUESTED",
        extra={
            "trigger_source": trigger_source,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "media_asset_ids": normalized_ids,
            "requested_count": len(normalized_ids),
        },
    )
    return len(normalized_ids)


def _empty_storage_cleanup_report() -> dict[str, list[dict[str, str]]]:
    return {"deleted": [], "remaining": []}


def _storage_cleanup_entry(
    *,
    bucket: str,
    path: str,
    reason: str | None = None,
) -> dict[str, str]:
    entry = {
        "bucket": str(bucket or settings.media_source_bucket),
        "path": _normalized_storage_key(path),
    }
    if reason:
        entry["reason"] = str(reason)
    return entry


def _merge_storage_cleanup_report(
    summary: dict[str, list[dict[str, str]]],
    report: Mapping[str, Any] | None,
) -> None:
    if not report:
        return
    summary["deleted"].extend(list(report.get("deleted") or []))
    summary["remaining"].extend(list(report.get("remaining") or []))


def _normalized_storage_key(path: str | None) -> str:
    return str(path or "").strip().lstrip("/")


def _course_cover_source_prefix(course_id: str) -> str:
    return f"media/source/cover/courses/{str(course_id or '').strip().lstrip('/')}/"


def _canonical_media_asset_bucket(
    asset: Mapping[str, Any],
    object_path: str,
    *,
    identity: str,
) -> str | None:
    normalized_path = _normalized_storage_key(object_path)

    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    if identity == "playback" and media_type == "image" and purpose in {
        "course_cover",
        "profile_media",
    }:
        return settings.media_public_bucket
    if identity == "playback" and normalized_path:
        return storage_service.canonical_source_bucket_for_media_asset(asset)
    if identity == "original" and purpose:
        return storage_service.canonical_upload_bucket_for_media_asset(asset)
    if not normalized_path:
        return None
    if normalized_path.startswith("lessons/"):
        return settings.media_public_bucket
    return settings.media_source_bucket


def _asset_delete_targets(asset: Mapping[str, Any]) -> set[tuple[str, str]]:
    targets: set[tuple[str, str]] = set()

    original_path = _normalized_storage_key(asset.get("original_object_path"))
    if original_path:
        original_bucket = _canonical_media_asset_bucket(
            asset,
            original_path,
            identity="original",
        )
        if original_bucket:
            targets.add((str(original_bucket), original_path))

    playback_path = _normalized_storage_key(asset.get("playback_object_path"))
    if playback_path:
        playback_bucket = _canonical_media_asset_bucket(
            asset,
            playback_path,
            identity="playback",
        )
        if playback_bucket:
            targets.add((str(playback_bucket), playback_path))

    return targets


def _storage_target_hash(*, bucket: str, path: str) -> str:
    normalized_bucket = str(bucket or "").strip()
    normalized_path = _normalized_storage_key(path)
    return hashlib.sha256(
        f"{normalized_bucket}\n{normalized_path}".encode("utf-8")
    ).hexdigest()


def _hashed_storage_targets(
    targets: Iterable[tuple[str, str]],
) -> list[dict[str, str]]:
    return [
        {
            "bucket_path_hash": _storage_target_hash(bucket=bucket, path=path),
        }
        for bucket, path in sorted(
            {
                (str(bucket or "").strip(), _normalized_storage_key(path))
                for bucket, path in targets
                if str(bucket or "").strip() and _normalized_storage_key(path)
            }
        )
    ]


def _cleanup_storage_report_metadata(
    report: Mapping[str, Any] | None,
) -> dict[str, Any]:
    cleanup = dict(report or {})
    deleted = [
        (str(item.get("bucket") or "").strip(), _normalized_storage_key(item.get("path")))
        for item in cleanup.get("deleted") or []
        if isinstance(item, Mapping)
    ]
    remaining = [
        (str(item.get("bucket") or "").strip(), _normalized_storage_key(item.get("path")))
        for item in cleanup.get("remaining") or []
        if isinstance(item, Mapping)
    ]
    return {
        "deleted": _hashed_storage_targets(deleted),
        "remaining": _hashed_storage_targets(remaining),
    }


def _profile_media_cleanup_summary(
    *,
    subject_user_id: str,
    requested_asset_ids: Iterable[str],
    eligible_asset_ids: Iterable[str] = (),
    deleted_asset_ids: Iterable[str] = (),
    blocked_assets: Iterable[Mapping[str, Any]] = (),
    skipped_assets: Iterable[Mapping[str, Any]] = (),
    storage_cleanup: Mapping[str, Any] | None = None,
    spool_cleanup_failures: Iterable[Mapping[str, Any]] = (),
    status: str = "completed",
) -> dict[str, Any]:
    requested_ids = sorted(
        {
            str(media_asset_id or "").strip()
            for media_asset_id in requested_asset_ids
            if str(media_asset_id or "").strip()
        }
    )
    eligible_ids = sorted(
        {
            str(media_asset_id or "").strip()
            for media_asset_id in eligible_asset_ids
            if str(media_asset_id or "").strip()
        }
    )
    deleted_ids = sorted(
        {
            str(media_asset_id or "").strip()
            for media_asset_id in deleted_asset_ids
            if str(media_asset_id or "").strip()
        }
    )
    blocked = [dict(item) for item in blocked_assets]
    skipped = [dict(item) for item in skipped_assets]
    spool_failures = [dict(item) for item in spool_cleanup_failures]
    cleanup = dict(storage_cleanup or _empty_storage_cleanup_report())
    storage_deleted_count = len(list(cleanup.get("deleted") or []))
    storage_remaining_count = len(list(cleanup.get("remaining") or []))
    failed_count = storage_remaining_count + len(spool_failures)
    completed = (
        status == "completed"
        and not blocked
        and failed_count == 0
        and len(deleted_ids) == len(eligible_ids)
    )
    return {
        "status": "completed" if completed else "failed",
        "subject_user_id": subject_user_id,
        "requested_asset_count": len(requested_ids),
        "eligible_asset_count": len(eligible_ids),
        "deleted_asset_count": len(deleted_ids),
        "blocked_asset_count": len(blocked),
        "skipped_retained_asset_count": len(skipped),
        "deleted_object_count": storage_deleted_count,
        "remaining_object_count": storage_remaining_count,
        "failed_object_count": failed_count,
        "storage_removal_performed": bool(requested_ids) and completed,
        "blocked_assets": blocked,
        "skipped_assets": skipped,
        "spool_cleanup_failures": spool_failures,
        "storage_cleanup": _cleanup_storage_report_metadata(cleanup),
    }


def _cleanup_blocked_asset(
    *,
    media_asset_id: str,
    reason: str,
) -> dict[str, str]:
    return {
        "media_asset_id_hash": hashlib.sha256(
            str(media_asset_id or "").strip().encode("utf-8")
        ).hexdigest(),
        "reason": reason,
    }


def _cleanup_asset_is_personal_profile_media(
    asset: Mapping[str, Any],
    *,
    subject_user_id: str,
) -> tuple[bool, str | None]:
    purpose = str(asset.get("purpose") or "").strip().lower()
    if purpose != "profile_media":
        return False, "not_profile_media"

    media_type = str(asset.get("media_type") or "").strip().lower()
    if media_type != "image":
        return False, "profile_media_not_image"

    state = str(asset.get("state") or "").strip().lower()
    if state == "processing":
        return False, "profile_media_processing_in_progress"

    owner_user_id = str(asset.get("owner_user_id") or "").strip()
    if owner_user_id and owner_user_id != subject_user_id:
        return False, "owner_user_id_mismatch"

    target_profile_refs = int(asset.get("target_profile_placements") or 0) + int(
        asset.get("target_profile_avatars") or 0
    )
    target_upload_sessions = int(asset.get("target_upload_sessions") or 0)
    ownership_proof_sources = {
        str(source or "").strip()
        for source in list(asset.get("ownership_proof_sources") or [])
        if str(source or "").strip()
    }
    ownership_proven = (
        owner_user_id == subject_user_id
        or target_profile_refs > 0
        or target_upload_sessions > 0
        or bool(
            ownership_proof_sources
            & {
                "profile_media_placement",
                "profile_avatar",
                "owner_user_id",
                "upload_session",
            }
        )
    )
    if not ownership_proven:
        return False, "personal_profile_ownership_not_proven"

    outside_reference_counts = {
        "other_profile_placements": int(asset.get("other_profile_placements") or 0),
        "other_profile_avatars": int(asset.get("other_profile_avatars") or 0),
        "other_upload_sessions": int(asset.get("other_upload_sessions") or 0),
        "lesson_media": int(asset.get("lesson_media") or 0),
        "course_covers": int(asset.get("course_covers") or 0),
        "home_player_uploads": int(asset.get("home_player_uploads") or 0),
        "lesson_exercise_media": int(asset.get("lesson_exercise_media") or 0),
        "special_offer_outputs": int(asset.get("special_offer_outputs") or 0),
        "special_offer_sources": int(asset.get("special_offer_sources") or 0),
        "special_offer_key_art_sources": int(
            asset.get("special_offer_key_art_sources") or 0
        ),
    }
    for surface, count in outside_reference_counts.items():
        if count > 0:
            return False, f"outside_reference:{surface}"

    return True, None


async def _account_deletion_profile_media_candidates(
    *,
    subject_user_id: str,
    media_asset_ids: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]], bool]:
    if not media_asset_ids:
        return [], [], True

    try:
        async with pool.connection() as conn:  # type: ignore
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT
                      ma.id::text AS id,
                      ma.media_type::text AS media_type,
                      ma.purpose::text AS purpose,
                      ma.owner_user_id::text AS owner_user_id,
                      ma.original_object_path,
                      ma.ingest_format,
                      ma.playback_object_path,
                      ma.playback_format,
                      ma.state::text AS state,
                      (
                        SELECT count(*)
                        FROM app.profile_media_placements pmp
                        WHERE pmp.media_asset_id = ma.id
                          AND pmp.subject_user_id = %s::uuid
                      ) AS target_profile_placements,
                      (
                        SELECT count(*)
                        FROM app.profile_media_placements pmp
                        WHERE pmp.media_asset_id = ma.id
                          AND pmp.subject_user_id <> %s::uuid
                      ) AS other_profile_placements,
                      (
                        SELECT count(*)
                        FROM app.profiles p
                        WHERE p.avatar_media_id = ma.id
                          AND p.user_id = %s::uuid
                      ) AS target_profile_avatars,
                      (
                        SELECT count(*)
                        FROM app.profiles p
                        WHERE p.avatar_media_id = ma.id
                          AND p.user_id <> %s::uuid
                      ) AS other_profile_avatars,
                      (
                        SELECT count(*)
                        FROM app.media_upload_sessions mus
                        WHERE mus.media_asset_id = ma.id
                          AND mus.owner_user_id = %s::uuid
                      ) AS target_upload_sessions,
                      (
                        SELECT count(*)
                        FROM app.media_upload_sessions mus
                        WHERE mus.media_asset_id = ma.id
                          AND mus.owner_user_id <> %s::uuid
                      ) AS other_upload_sessions,
                      (
                        SELECT count(*)
                        FROM app.lesson_media lm
                        WHERE lm.media_asset_id = ma.id
                      ) AS lesson_media,
                      (
                        SELECT count(*)
                        FROM app.courses c
                        WHERE c.cover_media_id = ma.id
                      ) AS course_covers,
                      (
                        SELECT count(*)
                        FROM app.home_player_uploads hpu
                        WHERE hpu.media_asset_id = ma.id
                      ) AS home_player_uploads,
                      (
                        SELECT count(*)
                        FROM app.lesson_exercise_media lem
                        WHERE lem.media_asset_id = ma.id
                      ) AS lesson_exercise_media,
                      (
                        SELECT count(*)
                        FROM app.special_offer_composite_image_outputs sco
                        WHERE sco.media_asset_id = ma.id
                      ) AS special_offer_outputs,
                      (
                        SELECT count(*)
                        FROM app.special_offer_composite_image_sources scs
                        WHERE scs.source_media_asset_id = ma.id
                      ) AS special_offer_sources,
                      (
                        SELECT count(*)
                        FROM app.special_offer_key_art_generations skag
                        WHERE skag.source_media_asset_id = ma.id
                      ) AS special_offer_key_art_sources
                    FROM app.media_assets ma
                    WHERE ma.id = ANY(%s::uuid[])
                    FOR UPDATE OF ma
                    """,
                    (
                        subject_user_id,
                        subject_user_id,
                        subject_user_id,
                        subject_user_id,
                        subject_user_id,
                        subject_user_id,
                        media_asset_ids,
                    ),
                )
                rows = [dict(row) for row in await cur.fetchall()]
                await conn.rollback()
    except (errors.UndefinedTable, errors.UndefinedColumn) as exc:
        blocked = [
            _cleanup_blocked_asset(
                media_asset_id=media_asset_id,
                reason=f"reference_surface_unavailable:{type(exc).__name__}",
            )
            for media_asset_id in media_asset_ids
        ]
        return [], blocked, False

    found_ids = {str(row.get("id") or "").strip() for row in rows}
    missing = [
        _cleanup_blocked_asset(media_asset_id=media_asset_id, reason="media_asset_missing")
        for media_asset_id in media_asset_ids
        if media_asset_id not in found_ids
    ]
    return rows, missing, True


async def cleanup_account_deletion_personal_profile_media(
    *,
    subject_user_id: str,
    media_asset_ids: Iterable[str],
    ownership_proofs: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, Any]:
    """Hard-delete only proven personal profile media for an account deletion."""

    normalized_subject_user_id = str(subject_user_id or "").strip()
    requested_ids = sorted(
        {
            str(media_asset_id or "").strip()
            for media_asset_id in media_asset_ids
            if str(media_asset_id or "").strip()
        }
    )
    proof_map = {
        str(media_asset_id or "").strip(): sorted(
            {
                str(source or "").strip()
                for source in list(sources or [])
                if str(source or "").strip()
            }
        )
        for media_asset_id, sources in dict(ownership_proofs or {}).items()
        if str(media_asset_id or "").strip()
    }
    if not normalized_subject_user_id:
        return _profile_media_cleanup_summary(
            subject_user_id=normalized_subject_user_id,
            requested_asset_ids=requested_ids,
            blocked_assets=[
                _cleanup_blocked_asset(
                    media_asset_id=media_asset_id,
                    reason="subject_user_id_missing",
                )
                for media_asset_id in requested_ids
            ],
            status="failed",
        )
    if not requested_ids:
        return _profile_media_cleanup_summary(
            subject_user_id=normalized_subject_user_id,
            requested_asset_ids=[],
        )

    candidates, blocked_assets, surface_available = (
        await _account_deletion_profile_media_candidates(
            subject_user_id=normalized_subject_user_id,
            media_asset_ids=requested_ids,
        )
    )
    if not surface_available:
        return _profile_media_cleanup_summary(
            subject_user_id=normalized_subject_user_id,
            requested_asset_ids=requested_ids,
            blocked_assets=blocked_assets,
            status="failed",
        )

    eligible_assets: list[dict[str, Any]] = []
    for asset in candidates:
        media_asset_id = str(asset.get("id") or "").strip()
        asset["ownership_proof_sources"] = proof_map.get(media_asset_id, [])
        eligible, reason = _cleanup_asset_is_personal_profile_media(
            asset,
            subject_user_id=normalized_subject_user_id,
        )
        if not eligible:
            blocked_assets.append(
                _cleanup_blocked_asset(
                    media_asset_id=media_asset_id,
                    reason=reason or "personal_profile_ownership_not_proven",
                )
            )
            continue
        eligible_assets.append(asset)

    if blocked_assets:
        return _profile_media_cleanup_summary(
            subject_user_id=normalized_subject_user_id,
            requested_asset_ids=requested_ids,
            eligible_asset_ids=[str(asset.get("id")) for asset in eligible_assets],
            blocked_assets=blocked_assets,
            status="failed",
        )

    eligible_ids = [str(asset.get("id")) for asset in eligible_assets]
    storage_targets: set[tuple[str, str]] = set()
    for asset in eligible_assets:
        storage_targets.update(_asset_delete_targets(asset))

    upload_sessions: list[dict[str, Any]] = []
    deleted_assets: list[str] = []
    try:
        async with pool.connection() as conn:  # type: ignore
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    DELETE FROM app.media_upload_sessions mus
                    WHERE mus.media_asset_id = ANY(%s::uuid[])
                      AND mus.owner_user_id = %s::uuid
                    RETURNING
                      mus.id::text AS upload_session_id,
                      mus.media_asset_id::text AS media_asset_id
                    """,
                    (eligible_ids, normalized_subject_user_id),
                )
                upload_sessions = [dict(row) for row in await cur.fetchall()]
                await cur.execute(
                    """
                    DELETE FROM app.media_assets ma
                    WHERE ma.id = ANY(%s::uuid[])
                      AND ma.purpose = 'profile_media'::app.media_purpose
                      AND ma.media_type = 'image'::app.media_type
                      AND (
                        ma.owner_user_id IS NULL
                        OR ma.owner_user_id = %s::uuid
                      )
                      AND NOT EXISTS (
                        SELECT 1
                        FROM app.profile_media_placements pmp
                        WHERE pmp.media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1
                        FROM app.profiles p
                        WHERE p.avatar_media_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1
                        FROM app.media_upload_sessions mus
                        WHERE mus.media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.lesson_media lm
                        WHERE lm.media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.courses c
                        WHERE c.cover_media_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.home_player_uploads hpu
                        WHERE hpu.media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.lesson_exercise_media lem
                        WHERE lem.media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.special_offer_composite_image_outputs sco
                        WHERE sco.media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.special_offer_composite_image_sources scs
                        WHERE scs.source_media_asset_id = ma.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.special_offer_key_art_generations skag
                        WHERE skag.source_media_asset_id = ma.id
                      )
                    RETURNING ma.id::text AS id
                    """,
                    (eligible_ids, normalized_subject_user_id),
                )
                deleted_assets = [
                    str(row.get("id") or "").strip()
                    for row in await cur.fetchall()
                    if str(row.get("id") or "").strip()
                ]
                if sorted(deleted_assets) != sorted(eligible_ids):
                    await conn.rollback()
                    missing_deletes = sorted(set(eligible_ids) - set(deleted_assets))
                    return _profile_media_cleanup_summary(
                        subject_user_id=normalized_subject_user_id,
                        requested_asset_ids=requested_ids,
                        eligible_asset_ids=eligible_ids,
                        blocked_assets=[
                            _cleanup_blocked_asset(
                                media_asset_id=media_asset_id,
                                reason="media_asset_delete_not_confirmed",
                            )
                            for media_asset_id in missing_deletes
                        ],
                        status="failed",
                    )
                await conn.commit()
    except (errors.UndefinedTable, errors.UndefinedColumn) as exc:
        return _profile_media_cleanup_summary(
            subject_user_id=normalized_subject_user_id,
            requested_asset_ids=requested_ids,
            eligible_asset_ids=eligible_ids,
            blocked_assets=[
                _cleanup_blocked_asset(
                    media_asset_id=media_asset_id,
                    reason=f"reference_surface_unavailable:{type(exc).__name__}",
                )
                for media_asset_id in eligible_ids
            ],
            status="failed",
        )

    spool_failures: list[dict[str, str]] = []
    for session in upload_sessions:
        try:
            await media_upload_spool.delete_session_spool(
                media_asset_id=str(session.get("media_asset_id") or ""),
                upload_session_id=str(session.get("upload_session_id") or ""),
            )
        except Exception as exc:  # pragma: no cover - defensive file cleanup
            spool_failures.append(
                {
                    "upload_session_id_hash": hashlib.sha256(
                        str(session.get("upload_session_id") or "").encode("utf-8")
                    ).hexdigest(),
                    "reason": type(exc).__name__,
                }
            )

    storage_cleanup = await _delete_storage_targets(storage_targets)
    return _profile_media_cleanup_summary(
        subject_user_id=normalized_subject_user_id,
        requested_asset_ids=requested_ids,
        eligible_asset_ids=eligible_ids,
        deleted_asset_ids=deleted_assets,
        storage_cleanup=storage_cleanup,
        spool_cleanup_failures=spool_failures,
    )


def _is_lesson_storage_path(path: str | None) -> bool:
    return _normalized_storage_key(path).startswith("lessons/")


async def _storage_object_exists(
    *,
    storage_bucket: str | None,
    storage_path: str,
) -> bool:
    normalized_bucket = str(storage_bucket or settings.media_source_bucket).strip()
    normalized_path = _normalized_storage_key(storage_path)
    if not normalized_bucket or not normalized_path:
        return False

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT 1
                FROM storage.objects
                WHERE bucket_id = %s
                  AND name = %s
                LIMIT 1
                """,
                (normalized_bucket, normalized_path),
            )
            row = await cur.fetchone()
    return bool(row)


async def _shared_storage_reference_counts(
    *,
    storage_bucket: str | None,
    storage_path: str,
) -> dict[str, int]:
    normalized_bucket = str(storage_bucket or "").strip() or None
    normalized_path = _normalized_storage_key(storage_path)
    if not normalized_path:
        return {"media_objects": 0, "lesson_media": 0}

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            try:
                await cur.execute(
                    """
                    SELECT
                      (
                        SELECT count(*)
                        FROM app.media_objects mo
                        WHERE mo.storage_path = %s
                          AND (
                            %s::text IS NULL
                            OR mo.storage_bucket = %s::text
                            OR mo.storage_bucket IS NULL
                          )
                      ) AS media_objects,
                      (
                        SELECT count(*)
                        FROM app.lesson_media lm
                        WHERE lm.storage_path = %s
                          AND (
                            %s::text IS NULL
                            OR lm.storage_bucket = %s::text
                            OR lm.storage_bucket IS NULL
                          )
                      ) AS lesson_media
                    """,
                    (
                        normalized_path,
                        normalized_bucket,
                        normalized_bucket,
                        normalized_path,
                        normalized_bucket,
                        normalized_bucket,
                    ),
                )
                row = await cur.fetchone()
            except errors.UndefinedTable:
                await conn.rollback()
                return {"media_objects": 0, "lesson_media": 0}
            except errors.UndefinedColumn:
                await conn.rollback()
                try:
                    await cur.execute(
                        """
                        SELECT count(*) AS media_objects
                        FROM app.media_objects mo
                        WHERE mo.storage_path = %s
                          AND (
                            %s::text IS NULL
                            OR mo.storage_bucket = %s::text
                            OR mo.storage_bucket IS NULL
                          )
                        """,
                        (
                            normalized_path,
                            normalized_bucket,
                            normalized_bucket,
                        ),
                    )
                    row = await cur.fetchone()
                except (errors.UndefinedTable, errors.UndefinedColumn):
                    await conn.rollback()
                    return {"media_objects": 0, "lesson_media": 0}
                return {
                    "media_objects": int(row.get("media_objects") or 0) if row else 0,
                    "lesson_media": 0,
                }
    return {
        "media_objects": int(row.get("media_objects") or 0) if row else 0,
        "lesson_media": int(row.get("lesson_media") or 0) if row else 0,
    }


async def _should_skip_storage_delete(
    *,
    storage_bucket: str | None,
    storage_path: str,
    allow_lesson_storage_paths: bool = False,
) -> bool:
    normalized_path = _normalized_storage_key(storage_path)
    if not normalized_path:
        return True

    reasons: list[str] = []
    if _is_lesson_storage_path(normalized_path) and not allow_lesson_storage_paths:
        reasons.append("lesson_storage_prefix")

    try:
        async with pool.connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """SELECT EXISTS (
                         SELECT 1 FROM app.media_assets ma
                         WHERE (ma.original_object_path=%s OR ma.playback_object_path=%s)
                         AND (EXISTS (SELECT 1 FROM app.dpp_material_registrations r
                                      WHERE r.media_asset_id=ma.id)
                           OR EXISTS (SELECT 1 FROM app.dpp_requirement_materials r
                                      WHERE r.media_asset_id=ma.id))) AS retained""",
                    (normalized_path, normalized_path),
                )
                retained = await cur.fetchone()
                if not retained or retained.get("retained"):
                    return True
    except (errors.UndefinedTable, errors.UndefinedColumn):
        return True

    reference_counts = await _shared_storage_reference_counts(
        storage_bucket=storage_bucket,
        storage_path=normalized_path,
    )
    if reference_counts["media_objects"] > 0:
        reasons.append(f"media_objects={reference_counts['media_objects']}")
    if reference_counts["lesson_media"] > 0:
        reasons.append(f"lesson_media={reference_counts['lesson_media']}")

    if not reasons:
        return False

    joined_reasons = ",".join(reasons)
    logger.warning(
        "MEDIA_CLEANUP_SHARED_STORAGE_DETECTED bucket=%s path=%s reasons=%s",
        storage_bucket or "<missing>",
        normalized_path,
        joined_reasons,
    )
    logger.info(
        "MEDIA_CLEANUP_DELETE_SKIPPED_SHARED_REFERENCE bucket=%s path=%s reasons=%s",
        storage_bucket or "<missing>",
        normalized_path,
        joined_reasons,
    )
    return True


async def _delete_storage_targets(
    targets: Iterable[tuple[str, str]],
    *,
    allow_lesson_storage_paths: bool = False,
) -> dict[str, list[dict[str, str]]]:
    report = _empty_storage_cleanup_report()
    for bucket, path in sorted(set(targets)):
        normalized_bucket = str(bucket or settings.media_source_bucket).strip() or str(
            settings.media_source_bucket
        )
        normalized_path = _normalized_storage_key(path)
        if not normalized_path:
            continue
        if await _should_skip_storage_delete(
            storage_bucket=normalized_bucket,
            storage_path=normalized_path,
            allow_lesson_storage_paths=allow_lesson_storage_paths,
        ):
            entry = _storage_cleanup_entry(
                bucket=normalized_bucket,
                path=normalized_path,
                reason="shared_reference",
            )
            report["remaining"].append(entry)
            logger.info(
                "MEDIA_CLEANUP_STORAGE_TARGET_REMAINING",
                extra=entry,
            )
            continue

        delete_reason: str | None = None
        try:
            service = storage_service.get_storage_service(normalized_bucket)
            deleted = await service.delete_object(normalized_path)
            if deleted:
                entry = _storage_cleanup_entry(
                    bucket=normalized_bucket,
                    path=normalized_path,
                )
                report["deleted"].append(entry)
                logger.info(
                    "MEDIA_CLEANUP_STORAGE_TARGET_DELETED",
                    extra=entry,
                )
                continue
        except storage_service.StorageServiceError as exc:
            delete_reason = str(exc)
            logger.warning(
                "Storage delete failed bucket=%s path=%s: %s",
                normalized_bucket,
                normalized_path,
                exc,
            )
        except Exception as exc:  # pragma: no cover - defensive logging
            delete_reason = str(exc)
            logger.warning(
                "Unexpected storage delete failure bucket=%s path=%s: %s",
                normalized_bucket,
                normalized_path,
                exc,
            )

        if not await _storage_object_exists(
            storage_bucket=normalized_bucket,
            storage_path=normalized_path,
        ):
            entry = _storage_cleanup_entry(
                bucket=normalized_bucket,
                path=normalized_path,
            )
            report["deleted"].append(entry)
            logger.info(
                "MEDIA_CLEANUP_STORAGE_TARGET_DELETED",
                extra=entry,
            )
            continue

        entry = _storage_cleanup_entry(
            bucket=normalized_bucket,
            path=normalized_path,
            reason=delete_reason or "delete_not_confirmed",
        )
        report["remaining"].append(entry)
        logger.info(
            "MEDIA_CLEANUP_STORAGE_TARGET_REMAINING",
            extra=entry,
        )
    return report


async def _hls_storage_targets_for_asset(
    asset: Mapping[str, Any],
) -> set[tuple[str, str]]:
    media_asset_id = str(asset.get("id") or "").strip()
    if not media_asset_id:
        return set()
    if str(asset.get("purpose") or "").strip().lower() not in {
        "lesson_media",
        "special_offer_video",
    }:
        return set()
    if str(asset.get("media_type") or "").strip().lower() != "video":
        return set()
    if str(asset.get("playback_format") or "").strip().lower() != "hls":
        return set()
    playback_path = _normalized_storage_key(asset.get("playback_object_path"))
    if not media_paths.is_canonical_media_asset_hls_playlist_for_id(
        playback_path,
        media_asset_id,
    ):
        return set()

    bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
    prefix = media_paths.build_media_asset_hls_segment_prefix(media_asset_id)
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            try:
                await cur.execute(
                    """
                    SELECT name
                    FROM storage.objects
                    WHERE bucket_id = %s
                      AND name LIKE %s
                    """,
                    (bucket, prefix + "%"),
                )
                rows = await cur.fetchall()
            except (errors.UndefinedTable, errors.UndefinedColumn):
                await conn.rollback()
                rows = []
    return {
        (bucket, _normalized_storage_key(row.get("name")))
        for row in rows
        if _normalized_storage_key(row.get("name"))
    }


async def _asset_delete_targets_with_storage_inventory(
    asset: Mapping[str, Any],
) -> set[tuple[str, str]]:
    targets = set(_asset_delete_targets(asset))
    targets.update(await _hls_storage_targets_for_asset(asset))
    return targets


async def delete_lesson_video_hls_playback_artifacts(
    asset: Mapping[str, Any],
) -> dict[str, list[dict[str, str]]]:
    """Delete only canonical HLS playback artifacts for one lesson-video asset."""

    media_asset_id = str(asset.get("id") or "").strip()
    if not media_asset_id:
        return _empty_storage_cleanup_report()

    targets = await _hls_storage_targets_for_asset(asset)
    playback_path = _normalized_storage_key(asset.get("playback_object_path"))
    if media_paths.is_canonical_media_asset_hls_playlist_for_id(
        playback_path,
        media_asset_id,
    ):
        bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
        targets.add((bucket, playback_path))

    if not targets:
        return _empty_storage_cleanup_report()

    return await _delete_storage_targets(targets)


async def delete_special_offer_video_hls_playback_artifacts(
    asset: Mapping[str, Any],
) -> dict[str, list[dict[str, str]]]:

    media_asset_id = str(asset.get("id") or "").strip()
    if not media_asset_id:
        return _empty_storage_cleanup_report()
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT
                  ma.id::text AS id,
                  ma.media_type::text AS media_type,
                  ma.purpose::text AS purpose,
                  ma.state::text AS state,
                  ma.playback_object_path,
                  ma.playback_format
                FROM app.media_assets ma
                WHERE ma.id = %s::uuid
                """,
                (media_asset_id,),
            )
            current = await cur.fetchone()
    if (
        current is None
        or str(current.get("purpose") or "") != "special_offer_video"
        or str(current.get("state") or "") != "deleted"
    ):
        return _empty_storage_cleanup_report()
    return await delete_lesson_video_hls_playback_artifacts(current)


async def delete_lesson_media_placement_and_asset(
    *,
    lesson_id: str,
    lesson_media_id: str,
    media_asset_id: str,
) -> dict[str, Any]:
    """Explicitly delete one lesson-media placement and its owned media asset."""

    normalized_lesson_id = str(lesson_id or "").strip()
    normalized_lesson_media_id = str(lesson_media_id or "").strip()
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if (
        not normalized_lesson_id
        or not normalized_lesson_media_id
        or not normalized_media_asset_id
    ):
        return {"deleted": False, "reason": "invalid_target"}

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT
                  lm.id,
                  lm.lesson_id,
                  lm.media_asset_id,
                  lm.position,
                  ma.media_type::text as media_type,
                  ma.purpose::text as purpose,
                  ma.original_filename,
                  ma.lesson_id::text as asset_lesson_id,
                  ma.course_id::text as asset_course_id,
                  ma.owner_user_id::text as owner_user_id,
                  ma.original_object_path,
                  ma.ingest_format,
                  ma.playback_object_path,
                  ma.playback_format,
                  ma.state::text as state,
                  ma.error_message,
                  ma.failure_reason,
                  ma.failure_timestamp,
                  ma.processing_attempts,
                  ma.processing_locked_at,
                  ma.next_retry_at
                FROM app.lesson_media lm
                JOIN app.media_assets ma
                  ON ma.id = lm.media_asset_id
                WHERE lm.lesson_id = %s::uuid
                  AND lm.id = %s::uuid
                  AND lm.media_asset_id = %s::uuid
                FOR UPDATE OF lm, ma
                """,
                (
                    normalized_lesson_id,
                    normalized_lesson_media_id,
                    normalized_media_asset_id,
                ),
            )
            target = await cur.fetchone()
            if not target:
                await conn.rollback()
                return {"deleted": False, "reason": "not_found"}

            if str(target.get("purpose") or "").strip().lower() != "lesson_media":
                await conn.rollback()
                return {"deleted": False, "reason": "unsupported_asset_purpose"}

            if str(target.get("state") or "").strip().lower() == "processing":
                await conn.rollback()
                return {"deleted": False, "reason": "processing"}

            await cur.execute(
                """
                SELECT EXISTS (
                  SELECT 1
                  FROM app.lesson_contents lc
                  CROSS JOIN LATERAL jsonb_array_elements(
                    CASE
                      WHEN jsonb_typeof(lc.content_document -> 'blocks') = 'array'
                        THEN lc.content_document -> 'blocks'
                      ELSE '[]'::jsonb
                    END
                  ) AS block(item)
                  WHERE block.item ->> 'type' = 'media'
                    AND nullif(trim(block.item ->> 'lesson_media_id'), '') = %s
                ) AS referenced
                """,
                (normalized_lesson_media_id,),
            )
            row = await cur.fetchone()
            if row and row.get("referenced"):
                await conn.rollback()
                return {"deleted": False, "reason": "content_referenced"}

            try:
                await cur.execute(
                    """SELECT EXISTS (SELECT 1 FROM app.dpp_material_registrations
                         WHERE media_asset_id=%s::uuid) OR EXISTS (
                         SELECT 1 FROM app.dpp_requirement_materials
                         WHERE media_asset_id=%s::uuid) AS retained""",
                    (normalized_media_asset_id, normalized_media_asset_id),
                )
                retained = await cur.fetchone()
                if not retained or retained.get("retained"):
                    await conn.rollback()
                    return {"deleted": False, "reason": "asset_referenced"}
            except (errors.UndefinedTable, errors.UndefinedColumn):
                await conn.rollback()
                return {"deleted": False, "reason": "asset_referenced"}

            await cur.execute(
                """
                SELECT EXISTS (
                  SELECT 1
                  FROM app.lesson_media lm
                  WHERE lm.media_asset_id = %s::uuid
                    AND lm.id <> %s::uuid
                ) AS other_lesson_media,
                EXISTS (
                  SELECT 1
                  FROM app.courses c
                  WHERE c.cover_media_id = %s::uuid
                ) AS course_cover,
                EXISTS (
                  SELECT 1
                  FROM app.home_player_uploads hpu
                  WHERE hpu.media_asset_id = %s::uuid
                ) AS home_player_upload,
                EXISTS (
                  SELECT 1
                  FROM app.profile_media_placements pmp
                  WHERE pmp.media_asset_id = %s::uuid
                ) AS profile_media_placement,
                EXISTS (
                  SELECT 1
                  FROM app.teacher_presence_assets tpa
                  WHERE tpa.media_asset_id = %s::uuid
                ) AS teacher_presence_asset
                """,
                (
                    normalized_media_asset_id,
                    normalized_lesson_media_id,
                    normalized_media_asset_id,
                    normalized_media_asset_id,
                    normalized_media_asset_id,
                    normalized_media_asset_id,
                ),
            )
            references = await cur.fetchone()
            if references and any(
                bool(references.get(key))
                for key in (
                    "other_lesson_media",
                    "course_cover",
                    "home_player_upload",
                    "profile_media_placement",
                    "teacher_presence_asset",
                )
            ):
                await conn.rollback()
                return {"deleted": False, "reason": "asset_referenced"}

            deleted_asset = None
            try:
                await cur.execute(
                    """
                    DELETE FROM app.lesson_media
                    WHERE lesson_id = %s::uuid
                      AND id = %s::uuid
                      AND media_asset_id = %s::uuid
                    RETURNING id, lesson_id, media_asset_id, position
                    """,
                    (
                        normalized_lesson_id,
                        normalized_lesson_media_id,
                        normalized_media_asset_id,
                    ),
                )
                deleted_lesson_media = await cur.fetchone()
                if not deleted_lesson_media:
                    await conn.rollback()
                    return {"deleted": False, "reason": "not_found"}

                await cur.execute(
                    """
                    DELETE FROM app.media_assets ma
                    WHERE ma.id = %s::uuid
                    RETURNING
                      ma.id,
                      ma.media_type::text as media_type,
                      ma.purpose::text as purpose,
                      ma.original_filename,
                      ma.lesson_id::text as lesson_id,
                      ma.course_id::text as course_id,
                      ma.owner_user_id::text as owner_user_id,
                      ma.original_object_path,
                      ma.ingest_format,
                      ma.playback_object_path,
                      ma.playback_format,
                      ma.state::text as state,
                      ma.error_message,
                      ma.failure_reason,
                      ma.failure_timestamp,
                      ma.processing_attempts,
                      ma.processing_locked_at,
                      ma.next_retry_at
                    """,
                    (normalized_media_asset_id,),
                )
                deleted_asset = await cur.fetchone()
                if not deleted_asset:
                    await conn.rollback()
                    return {"deleted": False, "reason": "asset_not_deleted"}
                await conn.commit()
            except errors.ForeignKeyViolation:
                await conn.rollback()
                return {"deleted": False, "reason": "asset_referenced"}

    asset = dict(deleted_asset)
    storage_report = await _delete_storage_targets(
        await _asset_delete_targets_with_storage_inventory(asset),
        allow_lesson_storage_paths=True,
    )
    logger.info(
        "LESSON_MEDIA_DELETE_ALL",
        extra={
            "lesson_media_id": normalized_lesson_media_id,
            "media_asset_id": normalized_media_asset_id,
            "storage_targets_deleted": len(storage_report["deleted"]),
            "storage_targets_remaining": len(storage_report["remaining"]),
        },
    )
    return {
        "deleted": True,
        "lesson_media_id": normalized_lesson_media_id,
        "media_asset_id": normalized_media_asset_id,
        "storage_cleanup": storage_report,
    }


def _delete_local_media_object_file(
    storage_path: str, storage_bucket: str | None
) -> None:
    if not storage_path:
        return

    candidates: list[Path] = []
    uploads_root = Path(__file__).resolve().parents[2] / "assets" / "uploads"
    try:
        relative = Path(str(storage_path))
        if not relative.is_absolute() and ".." not in relative.parts:
            candidate = (uploads_root / relative).resolve()
            if str(candidate).startswith(str(uploads_root.resolve())):
                candidates.append(candidate)
    except Exception:  # pragma: no cover - defensive
        pass

    base_dir = Path(settings.media_root)
    if storage_bucket:
        candidates.append(base_dir / str(storage_bucket) / str(storage_path))
    candidates.append(base_dir / str(storage_path))

    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            if candidate.exists() and candidate.is_file():
                candidate.unlink()
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.warning("Failed to delete media object file %s: %s", candidate, exc)


async def _delete_media_object_bytes(
    storage_path: str, storage_bucket: str | None
) -> None:
    if not storage_path:
        return

    normalized_bucket = (storage_bucket or "").strip() or None
    if normalized_bucket:
        try:
            service = storage_service.get_storage_service(normalized_bucket)
            if service.enabled:
                normalized_path = str(storage_path).lstrip("/")
                candidates: list[str] = []
                bucket_prefix = f"{normalized_bucket}/"
                if normalized_path.startswith(bucket_prefix):
                    stripped = normalized_path[len(bucket_prefix) :].lstrip("/")
                    if stripped:
                        candidates.append(stripped)
                candidates.append(normalized_path)
                for key in candidates:
                    try:
                        await service.delete_object(key)
                        break
                    except storage_service.StorageServiceError as exc:
                        logger.warning(
                            "Storage delete failed bucket=%s path=%s: %s",
                            normalized_bucket,
                            key,
                            exc,
                        )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Failed to cleanup remote media object bucket=%s path=%s: %s",
                normalized_bucket,
                storage_path,
                exc,
            )

    _delete_local_media_object_file(storage_path, normalized_bucket)


async def _delete_unreferenced_lesson_audio_assets(
    *, limit: int
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                WITH candidates AS (
                  SELECT ma.id
                  FROM app.media_assets ma
                  WHERE ma.purpose = 'lesson_audio'
                    AND ma.state in (
                      'uploaded'::app.media_state,
                      'failed'::app.media_state
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.lesson_media lm WHERE lm.media_asset_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.courses c WHERE c.cover_media_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.profile_media_placements pmp
                      WHERE pmp.media_asset_id = ma.id
                    )
                  ORDER BY ma.id ASC
                  LIMIT %s
                  FOR UPDATE SKIP LOCKED
                ),
                deleted AS (
                  DELETE FROM app.media_assets ma
                  USING candidates c
                  WHERE ma.id = c.id
                  RETURNING
                    ma.id,
                    ma.media_type,
                    ma.purpose,
                    ma.original_object_path,
                    ma.ingest_format,
                    ma.playback_object_path,
                    ma.playback_format,
                    ma.state::text as state
                )
                SELECT * FROM deleted
                """,
                (limit,),
            )
            rows = await cur.fetchall()
            await conn.commit()
            return [dict(row) for row in rows]


async def _delete_orphan_course_cover_assets_for_deleted_courses(
    *,
    limit: int,
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                WITH candidates AS (
                  SELECT ma.id
                  FROM app.media_assets ma
                  WHERE ma.purpose = 'course_cover'
                    AND ma.state in (
                      'uploaded'::app.media_state,
                      'failed'::app.media_state
                    )
                    AND (
                      (
                        ma.course_id IS NOT NULL
                        AND NOT EXISTS (
                          SELECT 1
                          FROM app.courses existing_course
                          WHERE existing_course.id = ma.course_id
                        )
                      )
                      OR (
                        ma.course_id IS NULL
                        AND ma.original_object_path LIKE 'media/source/cover/courses/%'
                        AND NOT EXISTS (
                          SELECT 1
                          FROM app.courses existing_course
                          WHERE ma.original_object_path LIKE
                            ('media/source/cover/courses/' || existing_course.id::text || '/%')
                        )
                      )
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.lesson_media lm WHERE lm.media_asset_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.courses c WHERE c.cover_media_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.profile_media_placements pmp
                      WHERE pmp.media_asset_id = ma.id
                    )
                  ORDER BY ma.id ASC
                  LIMIT %s
                  FOR UPDATE SKIP LOCKED
                ),
                deleted AS (
                  DELETE FROM app.media_assets ma
                  USING candidates c
                  WHERE ma.id = c.id
                  RETURNING
                    ma.id,
                    ma.media_type,
                    ma.purpose,
                    ma.original_object_path,
                    ma.ingest_format,
                    ma.playback_object_path,
                    ma.playback_format,
                    ma.state::text as state
                )
                SELECT * FROM deleted
                """,
                (limit,),
            )
            rows = await cur.fetchall()
            await conn.commit()
            return [dict(row) for row in rows]


async def prune_course_cover_assets(*, course_id: str, limit: int = 100) -> int:
    """Prune unreferenced cover assets for a course, keeping the current cover id."""
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                WITH current AS (
                  SELECT c.cover_media_id
                  FROM app.courses c
                  WHERE c.id = %s
                ),
                candidates AS (
                  SELECT ma.id
                  FROM app.media_assets ma
                  WHERE ma.purpose = 'course_cover'
                    AND ma.state in (
                      'uploaded'::app.media_state,
                      'failed'::app.media_state
                    )
                    AND (
                      ma.course_id = %s::uuid
                      OR (
                        ma.course_id IS NULL
                        AND ma.original_object_path LIKE %s
                      )
                    )
                    AND ma.id IS DISTINCT FROM (SELECT cover_media_id FROM current)
                    AND NOT EXISTS (
                      SELECT 1 FROM app.lesson_media lm WHERE lm.media_asset_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.courses c WHERE c.cover_media_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.profile_media_placements pmp
                      WHERE pmp.media_asset_id = ma.id
                    )
                  ORDER BY ma.id ASC
                  LIMIT %s
                  FOR UPDATE SKIP LOCKED
                ),
                deleted AS (
                  DELETE FROM app.media_assets ma
                  USING candidates c
                  WHERE ma.id = c.id
                  RETURNING
                    ma.id,
                    ma.media_type,
                    ma.purpose,
                    ma.original_object_path,
                    ma.ingest_format,
                    ma.playback_object_path,
                    ma.playback_format,
                    ma.state::text as state
                )
                SELECT * FROM deleted
                """,
                (
                    course_id,
                    course_id,
                    _course_cover_source_prefix(course_id) + "%",
                    limit,
                ),
            )
            deleted_rows = await cur.fetchall()
            await conn.commit()

    deleted_assets = [dict(row) for row in deleted_rows]
    storage_report = _empty_storage_cleanup_report()
    for asset in deleted_assets:
        _merge_storage_cleanup_report(
            storage_report,
            await _delete_storage_targets(_asset_delete_targets(asset)),
        )
    logger.info(
        "MEDIA_CLEANUP_PRUNE_COURSE_COVER_SUMMARY",
        extra={
            "course_id": course_id,
            "deleted_assets": len(deleted_assets),
            "limit": limit,
            "storage_targets_deleted": len(storage_report["deleted"]),
            "storage_targets_remaining": len(storage_report["remaining"]),
        },
    )
    return len(deleted_assets)


async def delete_course_cover_assets_for_course(
    *,
    course_id: str,
    limit: int = 250,
) -> dict[str, Any]:
    """Delete all cover assets for a course once the cover has been cleared."""
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                WITH candidates AS (
                  SELECT ma.id
                  FROM app.media_assets ma
                  WHERE ma.purpose = 'course_cover'
                    AND ma.state in (
                      'uploaded'::app.media_state,
                      'failed'::app.media_state
                    )
                    AND (
                      ma.course_id = %s::uuid
                      OR (
                        ma.course_id IS NULL
                        AND ma.original_object_path LIKE %s
                      )
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.lesson_media lm WHERE lm.media_asset_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.courses c WHERE c.cover_media_id = ma.id
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM app.profile_media_placements pmp
                      WHERE pmp.media_asset_id = ma.id
                    )
                  ORDER BY ma.id ASC
                  LIMIT %s
                  FOR UPDATE SKIP LOCKED
                ),
                deleted AS (
                  DELETE FROM app.media_assets ma
                  USING candidates c
                  WHERE ma.id = c.id
                  RETURNING
                    ma.id,
                    ma.media_type,
                    ma.purpose,
                    ma.original_object_path,
                    ma.ingest_format,
                    ma.playback_object_path,
                    ma.playback_format,
                    ma.state::text as state
                )
                SELECT * FROM deleted
                """,
                (course_id, _course_cover_source_prefix(course_id) + "%", limit),
            )
            deleted_rows = await cur.fetchall()
            await conn.commit()

    deleted_assets = [dict(row) for row in deleted_rows]
    storage_report = _empty_storage_cleanup_report()
    for asset in deleted_assets:
        _merge_storage_cleanup_report(
            storage_report,
            await _delete_storage_targets(_asset_delete_targets(asset)),
        )
    logger.info(
        "MEDIA_CLEANUP_DELETE_COURSE_COVERS_SUMMARY",
        extra={
            "course_id": course_id,
            "deleted_assets": len(deleted_assets),
            "limit": limit,
            "storage_targets_deleted": len(storage_report["deleted"]),
            "storage_targets_remaining": len(storage_report["remaining"]),
        },
    )
    return {
        "deleted_assets": len(deleted_assets),
        "storage_cleanup": storage_report,
    }


async def garbage_collect_media(
    *, batch_size: int = 200, max_batches: int = 10
) -> dict[str, int]:
    """Best-effort cleanup for orphan media assets/objects after cascade deletes.

    Safe to run repeatedly (idempotent-ish). Intended to be called after course/module/lesson deletes.
    """
    deleted_audio_assets = 0
    deleted_cover_assets = 0
    deleted_media_objects = 0
    storage_targets_deleted = 0
    storage_targets_remaining = 0

    for _ in range(max_batches):
        batch = await _delete_unreferenced_lesson_audio_assets(limit=batch_size)
        if not batch:
            break
        deleted_audio_assets += len(batch)
        for asset in batch:
            report = await _delete_storage_targets(_asset_delete_targets(asset))
            storage_targets_deleted += len(report["deleted"])
            storage_targets_remaining += len(report["remaining"])

    for _ in range(max_batches):
        batch = await _delete_orphan_course_cover_assets_for_deleted_courses(
            limit=batch_size
        )
        if not batch:
            break
        deleted_cover_assets += len(batch)
        for asset in batch:
            report = await _delete_storage_targets(_asset_delete_targets(asset))
            storage_targets_deleted += len(report["deleted"])
            storage_targets_remaining += len(report["remaining"])

    for _ in range(max_batches):
        async with pool.connection() as conn:  # type: ignore
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                deleted_rows = []
                queries = [
                    """
                    WITH candidates AS (
                      SELECT mo.id
                      FROM app.media_objects mo
                      WHERE NOT EXISTS (
                        SELECT 1 FROM app.lesson_media lm WHERE lm.media_id = mo.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.profiles p WHERE p.avatar_media_id = mo.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.home_player_uploads hpu WHERE hpu.media_id = mo.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.meditations m WHERE m.media_id = mo.id
                      )
                      ORDER BY mo.created_at ASC
                      LIMIT %s
                      FOR UPDATE SKIP LOCKED
                    ),
                    deleted AS (
                      DELETE FROM app.media_objects mo
                      USING candidates c
                      WHERE mo.id = c.id
                      RETURNING mo.storage_path, mo.storage_bucket
                    )
                    SELECT * FROM deleted
                    """,
                    """
                    WITH candidates AS (
                      SELECT mo.id
                      FROM app.media_objects mo
                      WHERE NOT EXISTS (
                        SELECT 1 FROM app.lesson_media lm WHERE lm.media_id = mo.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.profiles p WHERE p.avatar_media_id = mo.id
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM app.home_player_uploads hpu WHERE hpu.media_id = mo.id
                      )
                      ORDER BY mo.created_at ASC
                      LIMIT %s
                      FOR UPDATE SKIP LOCKED
                    ),
                    deleted AS (
                      DELETE FROM app.media_objects mo
                      USING candidates c
                      WHERE mo.id = c.id
                      RETURNING mo.storage_path, mo.storage_bucket
                    )
                    SELECT * FROM deleted
                    """,
                ]
                for query in queries:
                    try:
                        await cur.execute(query, (batch_size,))
                        deleted_rows = await cur.fetchall()
                        break
                    except errors.UndefinedTable:
                        await conn.rollback()
                await conn.commit()

        if not deleted_rows:
            break
        deleted_media_objects += len(deleted_rows)
        for row in deleted_rows:
            storage_path = row.get("storage_path")
            storage_bucket = row.get("storage_bucket")
            if storage_path:
                await _delete_media_object_bytes(
                    str(storage_path),
                    str(storage_bucket) if storage_bucket else None,
                )

    summary = {
        "media_assets_lesson_audio_deleted": deleted_audio_assets,
        "media_assets_course_cover_deleted": deleted_cover_assets,
        "media_objects_deleted": deleted_media_objects,
        "storage_targets_deleted": storage_targets_deleted,
        "storage_targets_remaining": storage_targets_remaining,
    }
    logger.info(
        "MEDIA_CLEANUP_GARBAGE_COLLECT_SUMMARY",
        extra={
            **summary,
            "batch_size": batch_size,
            "max_batches": max_batches,
        },
    )
    return summary


async def delete_media_asset_and_objects(*, media_id: str) -> bool:
    """Delete a media asset and its storage objects.

    No-op when the media asset is still referenced by app.lesson_media, app.courses,
    app.home_player_uploads, app.profile_media_placements, or Teacher Presence
    Assets.
    """

    if not media_id:
        return False

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                DELETE FROM app.media_assets ma
                WHERE ma.id = %s
                  AND ma.state in (
                    'uploaded'::app.media_state,
                    'failed'::app.media_state
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.lesson_media lm WHERE lm.media_asset_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.dpp_material_registrations dmr WHERE dmr.media_asset_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.dpp_requirement_materials drm WHERE drm.media_asset_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.courses c WHERE c.cover_media_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.home_player_uploads hpu WHERE hpu.media_asset_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.profile_media_placements pmp
                    WHERE pmp.media_asset_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.special_offer_videos sov
                    WHERE sov.media_asset_id = ma.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM app.teacher_presence_assets tpa
                    WHERE tpa.media_asset_id = ma.id
                  )
                RETURNING
                  ma.id,
                  ma.media_type,
                  ma.purpose,
                  ma.original_object_path,
                  ma.ingest_format,
                  ma.playback_object_path,
                  ma.playback_format,
                  ma.state::text as state
                """,
                (media_id,),
            )
            row = await cur.fetchone()
            await conn.commit()

    if not row:
        logger.info(
            "MEDIA_CLEANUP_DELETE_MEDIA_ASSET",
            extra={"media_id": media_id, "deleted": False},
        )
        return False

    asset = dict(row)
    storage_report = await _delete_storage_targets(_asset_delete_targets(asset))
    logger.info(
        "MEDIA_CLEANUP_DELETE_MEDIA_ASSET",
        extra={
            "media_id": media_id,
            "deleted": True,
            "storage_targets_deleted": len(storage_report["deleted"]),
            "storage_targets_remaining": len(storage_report["remaining"]),
        },
    )
    return True
