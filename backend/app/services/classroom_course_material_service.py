from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from .. import schemas
from ..config import settings
from ..db import pool
from ..repositories import classroom_course_materials as course_material_repo
from ..repositories import media_assets as media_assets_repo
from . import storage_service
from .membership_access import read_current_membership_tier


logger = logging.getLogger(__name__)


class CourseMaterialNotFoundError(LookupError):
    pass


class CourseMaterialForbiddenError(PermissionError):
    pass


class CourseMaterialConflictError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class CourseMaterialDownloadAuthorization:
    classroom_id: str
    material_id: str
    version_id: str
    media_asset_id: str
    media_type: str
    storage_bucket: str
    storage_path: str
    filename: str


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _download_endpoint(*, classroom_id: str, material_id: str) -> str:
    return f"/classrooms/{classroom_id}/course-material/{material_id}/download"


def _empty_projection() -> schemas.ClassroomCourseMaterialProjection:
    return schemas.ClassroomCourseMaterialProjection(
        state="empty",
        visibility="visible",
        reason_code="course_material_empty",
        items=[],
        unread_count=0,
    )


def _empty_teacher_projection() -> schemas.StudioCourseMaterialTeacherProjection:
    return schemas.StudioCourseMaterialTeacherProjection(
        state="empty",
        reason_code="course_material_teacher_empty",
        items=[],
    )


def _projection_from_rows(
    *,
    classroom_id: str,
    rows: list[Mapping[str, Any]],
) -> schemas.ClassroomCourseMaterialProjection:
    if not rows:
        return _empty_projection()

    items = [
        schemas.ClassroomCourseMaterialItem(
            material_id=row["material_id"],
            version_id=row["version_id"],
            title=str(row.get("title") or ""),
            description=row.get("description"),
            group_label=row.get("group_label"),
            display_order=int(row.get("display_order") or 0),
            media_type=str(row.get("media_type") or "").strip().lower(),
            download_endpoint=_download_endpoint(
                classroom_id=classroom_id,
                material_id=str(row["material_id"]),
            ),
            unread=row.get("opened_at") is None,
            effective_version=int(row.get("material_version") or 0),
            published_at=row["published_at"],
        )
        for row in rows
    ]
    return schemas.ClassroomCourseMaterialProjection(
        state="available",
        visibility="visible",
        reason_code="course_material_available",
        items=items,
        unread_count=len([item for item in items if item.unread]),
    )


def _teacher_projection_from_rows(
    rows: list[Mapping[str, Any]],
) -> schemas.StudioCourseMaterialTeacherProjection:
    if not rows:
        return _empty_teacher_projection()

    items = [
        schemas.StudioCourseMaterialTeacherItem(
            material_id=row["material_id"],
            version_id=row["version_id"],
            title=str(row.get("title") or ""),
            description=row.get("description"),
            group_label=row.get("group_label"),
            display_order=int(row.get("display_order") or 0),
            visibility=str(row.get("visibility") or "visible"),
            material_status=str(row.get("material_status") or "active"),
            media_type=str(row.get("media_type") or "").strip().lower(),
            effective_version=int(row.get("material_version") or 0),
            published_at=row["published_at"],
        )
        for row in rows
    ]
    return schemas.StudioCourseMaterialTeacherProjection(
        state="available",
        reason_code="course_material_teacher_available",
        items=items,
    )


def _emit_course_material_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    material_id: str | None = None,
    version_id: str | None = None,
    subject_id: str | None = None,
    media_asset_id: str | None = None,
    authority_source: str | None = None,
    item_count: int | None = None,
    unread_count: int | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_course_material_%s",
        event_type,
        extra={
            "classroom_course_material": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "material_id": material_id,
                "version_id": version_id,
                "subject_id": subject_id,
                "media_asset_id": media_asset_id,
                "authority_source": authority_source,
                "item_count": item_count,
                "unread_count": unread_count,
                "reason_code": reason_code,
                "teacher_material_count": item_count,
                "lesson_derived_reference_count": 0,
                "raw_storage_url_exposed": False,
                "provider_url_exposed": False,
                "raw_document_content_logged": False,
                "frontend_authority": False,
                "lesson_authority_duplicated": False,
                "conversation_mutation": False,
                "teacher_board_mutation": False,
                "next_gathering_mutation": False,
                "live_mutation": False,
                "replay_mutation": False,
                "home_mutation": False,
            }
        },
    )


def _teacher_allowed(evaluation: Any) -> bool:
    return (
        evaluation.access.allowed
        and evaluation.access.role == "teacher"
        and evaluation.access.authority_source
        == "teacher_rights_course_family_ownership"
    )


async def _require_teacher_classroom_access(
    classroom_id: str,
    *,
    teacher_id: str,
) -> Any:
    from . import classroom_projection_service

    normalized_classroom_id = str(classroom_id or "").strip()
    normalized_teacher_id = str(teacher_id or "").strip()
    evaluation = await classroom_projection_service.read_classroom_access(
        normalized_classroom_id,
        user_id=normalized_teacher_id,
        subject_role="teacher",
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise CourseMaterialNotFoundError("classroom_not_found")

    allowed = _teacher_allowed(evaluation)
    _emit_course_material_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if allowed else "denied",
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=normalized_teacher_id,
        authority_source=evaluation.access.authority_source,
        reason_code=evaluation.access.reason_code,
    )
    if not allowed:
        raise CourseMaterialForbiddenError("course_material_forbidden")
    return evaluation


def _require_teacher_material_media(
    media_asset: Mapping[str, Any] | None,
    *,
    teacher_id: str | None = None,
) -> Mapping[str, Any]:
    if media_asset is None:
        raise CourseMaterialConflictError("course_material_media_missing")

    purpose = _normalize_text(
        media_asset.get("purpose") or media_asset.get("media_purpose")
    ).lower()
    if purpose != "classroom_course_material":
        raise CourseMaterialConflictError("course_material_media_purpose_mismatch")

    state = _normalize_text(
        media_asset.get("state") or media_asset.get("media_state")
    ).lower()
    if state not in {"uploaded", "ready"}:
        raise CourseMaterialConflictError("course_material_media_unavailable")

    media_type = _normalize_text(media_asset.get("media_type")).lower()
    if media_type not in {"audio", "image", "video", "document"}:
        raise CourseMaterialConflictError("course_material_media_type_unsupported")

    storage_path = _normalize_text(media_asset.get("original_object_path"))
    if not storage_path:
        raise CourseMaterialConflictError("course_material_media_path_missing")

    if teacher_id is not None:
        owner_user_id = _normalize_text(media_asset.get("owner_user_id"))
        if owner_user_id != str(teacher_id):
            raise CourseMaterialForbiddenError("course_material_media_owner_mismatch")

    return media_asset


def _course_material_upload_max_bytes(media_type: str) -> int:
    normalized = str(media_type or "").strip().lower()
    if normalized == "image":
        return max(1, int(settings.media_upload_max_image_bytes))
    if normalized == "audio":
        return max(1, int(settings.media_upload_max_audio_bytes))
    if normalized == "video":
        return max(1, int(settings.media_upload_max_video_bytes))
    return max(1, int(settings.lesson_media_max_bytes))


def _course_material_ingest_format(
    *,
    filename: str,
    mime_type: str,
    media_type: str,
) -> str:
    normalized_media_type = str(media_type or "").strip().lower()
    normalized_mime = str(mime_type or "").split(";", 1)[0].strip().lower()
    suffix = Path(filename).suffix.lower().lstrip(".")
    if normalized_media_type == "document":
        if normalized_mime != "application/pdf" or suffix != "pdf":
            raise CourseMaterialConflictError("course_material_document_must_be_pdf")
        return "pdf"
    if normalized_media_type == "image":
        image_mimes = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "webp": "image/webp",
        }
        if image_mimes.get(suffix) != normalized_mime:
            raise CourseMaterialConflictError("course_material_image_type_unsupported")
        return "jpg" if suffix == "jpeg" else suffix
    if normalized_media_type == "audio":
        audio_mimes = {
            "mp3": {"audio/mpeg", "audio/mp3"},
            "m4a": {"audio/mp4", "audio/m4a", "audio/x-m4a"},
            "wav": {"audio/wav", "audio/x-wav"},
        }
        if normalized_mime not in audio_mimes.get(suffix, set()):
            raise CourseMaterialConflictError("course_material_audio_type_unsupported")
        return suffix
    if normalized_media_type == "video":
        if not normalized_mime.startswith("video/"):
            raise CourseMaterialConflictError("course_material_video_type_unsupported")
        return suffix or normalized_mime.split("/", 1)[1] or "video"
    raise CourseMaterialConflictError("course_material_media_type_unsupported")


async def create_course_material_upload_target(
    classroom_id: str,
    payload: schemas.StudioCourseMaterialUploadUrlRequest,
    *,
    teacher_id: str,
) -> schemas.StudioCourseMaterialUploadUrlResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    media_type = str(payload.media_type).strip().lower()
    if payload.size_bytes > _course_material_upload_max_bytes(media_type):
        raise CourseMaterialConflictError("course_material_file_too_large")
    ingest_format = _course_material_ingest_format(
        filename=payload.filename,
        mime_type=payload.mime_type,
        media_type=media_type,
    )
    media_asset_id = str(uuid4())
    source_path = f"media/{media_asset_id}/source"
    media_asset = await media_assets_repo.create_media_asset(
        media_asset_id=media_asset_id,
        media_type=media_type,
        purpose="classroom_course_material",
        original_filename=payload.filename,
        original_object_path=source_path,
        ingest_format=ingest_format,
        state="pending_upload",
        owner_user_id=str(teacher_id),
    )
    _emit_course_material_event(
        event_type="teacher_material_upload_requested",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=str(teacher_id),
        media_asset_id=str(media_asset["id"]),
        authority_source=evaluation.access.authority_source,
    )
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=max(60, int(settings.media_signing_ttl_seconds)),
    )
    return schemas.StudioCourseMaterialUploadUrlResponse(
        media_asset_id=media_asset["id"],
        asset_state="pending_upload",
        upload_session_id=media_asset["id"],
        upload_endpoint=f"/api/media-assets/{media_asset['id']}/upload-bytes",
        upload_method="PUT",
        upload_headers={},
        expires_at=expires_at,
        completion_endpoint=f"/api/media-assets/{media_asset['id']}/upload-completion",
    )


async def read_course_material_projection(
    classroom_id: str,
    *,
    user_id: str,
) -> schemas.ClassroomCourseMaterialProjection:
    normalized_classroom_id = str(classroom_id or "").strip()
    normalized_user_id = str(user_id or "").strip()
    _emit_course_material_event(
        event_type="material_list_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
        authority_source="classroom_course_material",
    )
    _emit_course_material_event(
        event_type="authority_source_selected",
        result="teacher_published_material",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
        authority_source="classroom_course_material",
    )
    rows = await course_material_repo.list_current_materials_for_classroom(
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
    )
    projection = _projection_from_rows(
        classroom_id=normalized_classroom_id,
        rows=rows,
    )
    _emit_course_material_event(
        event_type="teacher_material_resolved",
        result=projection.state,
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
        authority_source="classroom_course_material",
        item_count=len(projection.items),
        unread_count=projection.unread_count,
        reason_code=projection.reason_code,
    )
    _emit_course_material_event(
        event_type="projection_complete",
        result=projection.state,
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
        authority_source="classroom_course_material",
        item_count=len(projection.items),
        unread_count=projection.unread_count,
        reason_code=projection.reason_code,
    )
    return projection


async def read_course_material_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomCourseMaterialProjection | None:
    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
        app_entry_allowed=True,
    )
    if evaluation is None or not evaluation.access.allowed:
        return None
    return await read_course_material_projection(
        str(evaluation.classroom["id"]),
        user_id=user_id,
    )


async def read_course_material_summary_for_entry_view(
    *,
    classroom_id: str,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomCourseMaterialProjection:
    _ = subject_role
    return await read_course_material_projection(classroom_id, user_id=user_id)


async def read_teacher_course_material_projection(
    classroom_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioCourseMaterialTeacherProjection:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    rows = await course_material_repo.list_teacher_materials_for_classroom(
        classroom_id=str(evaluation.classroom["id"]),
    )
    projection = _teacher_projection_from_rows(rows)
    _emit_course_material_event(
        event_type="teacher_material_resolved",
        result=projection.state,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=str(teacher_id),
        authority_source=evaluation.access.authority_source,
        item_count=len(projection.items),
        reason_code=projection.reason_code,
    )
    return projection


async def publish_course_material(
    classroom_id: str,
    payload: schemas.StudioCourseMaterialPublishRequest,
    *,
    teacher_id: str,
) -> schemas.StudioCourseMaterialPublishResponse:
    from . import classroom_projection_service

    normalized_classroom_id = str(classroom_id or "").strip()
    normalized_teacher_id = str(teacher_id or "").strip()
    _emit_course_material_event(
        event_type="material_publication_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_teacher_id,
        media_asset_id=str(payload.media_asset_id),
        authority_source="teacher_rights_course_family_ownership",
    )
    evaluation = await classroom_projection_service.read_classroom_access(
        normalized_classroom_id,
        user_id=normalized_teacher_id,
        subject_role="teacher",
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise CourseMaterialNotFoundError("classroom_not_found")

    allowed = _teacher_allowed(evaluation)
    _emit_course_material_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if allowed else "denied",
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=normalized_teacher_id,
        media_asset_id=str(payload.media_asset_id),
        authority_source=evaluation.access.authority_source,
        reason_code=evaluation.access.reason_code,
    )
    if not allowed:
        raise CourseMaterialForbiddenError("course_material_forbidden")

    media_asset = await media_assets_repo.get_media_asset_access(
        str(payload.media_asset_id)
    )
    _require_teacher_material_media(media_asset, teacher_id=normalized_teacher_id)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            row = await course_material_repo.append_material_version(
                classroom_id=str(evaluation.classroom["id"]),
                material_id=str(payload.material_id) if payload.material_id else None,
                title=payload.title,
                description=payload.description,
                group_label=payload.group_label,
                display_order=payload.display_order,
                visibility=payload.visibility,
                media_asset_id=str(payload.media_asset_id),
                published_by_subject_id=normalized_teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    if row is None:
        raise CourseMaterialNotFoundError("course_material_not_found")

    _emit_course_material_event(
        event_type="teacher_material_resolved",
        result="published",
        classroom_id=str(evaluation.classroom["id"]),
        material_id=str(row["material_id"]),
        version_id=str(row["version_id"]),
        subject_id=normalized_teacher_id,
        media_asset_id=str(payload.media_asset_id),
        authority_source=evaluation.access.authority_source,
    )
    projection = await read_course_material_projection(
        str(evaluation.classroom["id"]),
        user_id=normalized_teacher_id,
    )
    return schemas.StudioCourseMaterialPublishResponse(course_material=projection)


async def update_course_material(
    classroom_id: str,
    material_id: str,
    payload: schemas.StudioCourseMaterialUpdateRequest,
    *,
    teacher_id: str,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            current = (
                await course_material_repo.get_current_material_for_teacher_update(
                    classroom_id=str(evaluation.classroom["id"]),
                    material_id=str(material_id),
                    conn=conn,
                )
            )
            if current is None:
                await conn.rollback()
                raise CourseMaterialNotFoundError("course_material_not_found")
            _require_teacher_material_media(current)
            row = await course_material_repo.append_material_version(
                classroom_id=str(evaluation.classroom["id"]),
                material_id=str(material_id),
                title=payload.title,
                description=payload.description,
                group_label=payload.group_label,
                display_order=payload.display_order,
                visibility=payload.visibility,
                media_asset_id=str(current["media_asset_id"]),
                published_by_subject_id=str(teacher_id),
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    if row is None:
        raise CourseMaterialNotFoundError("course_material_not_found")
    _emit_course_material_event(
        event_type="teacher_material_updated",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        material_id=str(row["material_id"]),
        version_id=str(row["version_id"]),
        subject_id=str(teacher_id),
        media_asset_id=str(row["media_asset_id"]),
        authority_source=evaluation.access.authority_source,
    )
    projection = await read_teacher_course_material_projection(
        str(evaluation.classroom["id"]),
        teacher_id=teacher_id,
    )
    return schemas.StudioCourseMaterialTeacherProjectionResponse(
        course_material=projection
    )


async def hide_course_material(
    classroom_id: str,
    material_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            current = (
                await course_material_repo.get_current_material_for_teacher_update(
                    classroom_id=str(evaluation.classroom["id"]),
                    material_id=str(material_id),
                    conn=conn,
                )
            )
            if current is None:
                await conn.rollback()
                raise CourseMaterialNotFoundError("course_material_not_found")
            _require_teacher_material_media(current)
            row = await course_material_repo.append_material_version(
                classroom_id=str(evaluation.classroom["id"]),
                material_id=str(material_id),
                title=str(current["title"]),
                description=current.get("description"),
                group_label=current.get("group_label"),
                display_order=int(current.get("display_order") or 0),
                visibility="hidden",
                media_asset_id=str(current["media_asset_id"]),
                published_by_subject_id=str(teacher_id),
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    if row is None:
        raise CourseMaterialNotFoundError("course_material_not_found")
    _emit_course_material_event(
        event_type="teacher_material_hidden",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        material_id=str(row["material_id"]),
        version_id=str(row["version_id"]),
        subject_id=str(teacher_id),
        media_asset_id=str(row["media_asset_id"]),
        authority_source=evaluation.access.authority_source,
    )
    projection = await read_teacher_course_material_projection(
        str(evaluation.classroom["id"]),
        teacher_id=teacher_id,
    )
    return schemas.StudioCourseMaterialTeacherProjectionResponse(
        course_material=projection
    )


async def archive_course_material(
    classroom_id: str,
    material_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            row = await course_material_repo.archive_material(
                classroom_id=str(evaluation.classroom["id"]),
                material_id=str(material_id),
                conn=conn,
            )
            if row is None:
                await conn.rollback()
                raise CourseMaterialNotFoundError("course_material_not_found")
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    _emit_course_material_event(
        event_type="teacher_material_archived",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        material_id=str(row["material_id"]),
        subject_id=str(teacher_id),
        authority_source=evaluation.access.authority_source,
    )
    projection = await read_teacher_course_material_projection(
        str(evaluation.classroom["id"]),
        teacher_id=teacher_id,
    )
    return schemas.StudioCourseMaterialTeacherProjectionResponse(
        course_material=projection
    )


async def authorize_course_material_download(
    classroom_id: str,
    material_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> CourseMaterialDownloadAuthorization:
    from . import classroom_projection_service

    normalized_user_id = str(user_id or "").strip()
    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=normalized_user_id,
        subject_role=subject_role,
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise CourseMaterialNotFoundError("classroom_not_found")
    if not evaluation.access.allowed:
        _emit_course_material_event(
            event_type="download_authorized",
            result="denied",
            classroom_id=classroom_id,
            material_id=material_id,
            subject_id=normalized_user_id,
            authority_source=evaluation.access.authority_source,
            reason_code=evaluation.access.reason_code,
        )
        raise CourseMaterialForbiddenError(evaluation.access.reason_code)

    if (
        not _teacher_allowed(evaluation)
        and await read_current_membership_tier(normalized_user_id) == "free"
    ):
        raise CourseMaterialForbiddenError("membership_upgrade_required")

    row = await course_material_repo.get_current_material_for_download(
        classroom_id=str(evaluation.classroom["id"]),
        material_id=str(material_id),
    )
    if row is None:
        raise CourseMaterialNotFoundError("course_material_not_found")
    _require_teacher_material_media(row)

    bucket = storage_service.canonical_source_bucket_for_media_asset(
        {
            "purpose": row.get("media_purpose"),
            "media_type": row.get("media_type"),
        }
    )
    storage_path = _normalize_text(row.get("original_object_path"))
    filename = _normalize_text(row.get("original_filename"))
    if not filename:
        filename = Path(storage_path).name or "course-material"

    authorization = CourseMaterialDownloadAuthorization(
        classroom_id=str(evaluation.classroom["id"]),
        material_id=str(row["material_id"]),
        version_id=str(row["version_id"]),
        media_asset_id=str(row["media_asset_id"]),
        media_type=str(row["media_type"]),
        storage_bucket=bucket,
        storage_path=storage_path,
        filename=filename,
    )
    _emit_course_material_event(
        event_type="download_authorized",
        result="accepted",
        classroom_id=authorization.classroom_id,
        material_id=authorization.material_id,
        version_id=authorization.version_id,
        subject_id=normalized_user_id,
        media_asset_id=authorization.media_asset_id,
        authority_source=evaluation.access.authority_source,
    )
    return authorization


async def sign_course_material_download(
    authorization: CourseMaterialDownloadAuthorization,
) -> storage_service.PresignedUrl:
    ttl_seconds = settings.media_signing_ttl_seconds
    if ttl_seconds <= 0:
        ttl_seconds = settings.media_playback_url_ttl_seconds
    ttl_seconds = max(60, int(ttl_seconds))
    _emit_course_material_event(
        event_type="signing_requested",
        result="started",
        classroom_id=authorization.classroom_id,
        material_id=authorization.material_id,
        version_id=authorization.version_id,
        media_asset_id=authorization.media_asset_id,
        authority_source="backend_storage_signing",
    )
    client = storage_service.get_storage_service(authorization.storage_bucket)
    return await client.get_presigned_url(
        authorization.storage_path,
        ttl=ttl_seconds,
        filename=authorization.filename,
        download=True,
    )


async def record_course_material_download_initiated(
    authorization: CourseMaterialDownloadAuthorization,
    *,
    user_id: str,
) -> None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await course_material_repo.mark_material_version_opened(
                material_id=authorization.material_id,
                version_id=authorization.version_id,
                subject_id=user_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    _emit_course_material_event(
        event_type="unread_state_changed",
        result="opened",
        classroom_id=authorization.classroom_id,
        material_id=authorization.material_id,
        version_id=authorization.version_id,
        subject_id=user_id,
        media_asset_id=authorization.media_asset_id,
        authority_source="download_initiation",
    )
    _emit_course_material_event(
        event_type="download_initiated",
        result="accepted",
        classroom_id=authorization.classroom_id,
        material_id=authorization.material_id,
        version_id=authorization.version_id,
        subject_id=user_id,
        media_asset_id=authorization.media_asset_id,
        authority_source="download_initiation",
    )
