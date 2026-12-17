from __future__ import annotations

import hashlib
import logging
import mimetypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, NoReturn
from urllib.parse import urljoin
from uuid import uuid4

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from starlette import status

from .. import models
from ..config import settings
from ..permissions import TeacherUser
from ..repositories import storage_objects
from ..services import courses_service
from ..services import storage_service
from ..utils import media_paths
from ..utils.http_headers import build_content_disposition

logger = logging.getLogger(__name__)

ASSETS_ROOT = Path(__file__).resolve().parents[2] / "assets"
UPLOADS_ROOT = ASSETS_ROOT / "uploads"
_LESSON_MEDIA_BUCKET = "lesson-media"
_PUBLIC_MEDIA_BUCKET = "public-media"
_COURSE_MEDIA_BUCKET = "course-media"
_LESSON_ALLOWED_PREFIXES = ("image/", "video/", "audio/")
_LESSON_ALLOWED_EXACT_TYPES = {"application/pdf"}
_PUBLIC_UPLOAD_BUCKETS = {"public-media", "users", "avatars", "hero", "logos"}
_LESSON_IMAGE_ALLOWED_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/svg+xml",
}
_LESSON_IMAGE_CONTENT_TYPE_BY_EXTENSION = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
_LESSON_IMAGE_DEFAULT_EXTENSION_BY_CONTENT_TYPE = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}
_LEGACY_LESSON_UPLOAD_DISABLED_DETAIL = "Legacy lesson upload is disabled"


class UploadMediaType(str, Enum):
    image = "image"
    audio = "audio"
    video = "video"
    document = "document"


router = APIRouter(prefix="/api/upload", tags=["upload"])
files_router = APIRouter(prefix="/api/files", tags=["files"])
legacy_router = APIRouter(prefix="/upload", tags=["upload"])


_ALLOWED_MEDIA_PREFIXES = {
    UploadMediaType.image: ("image/",),
    UploadMediaType.audio: ("audio/",),
    UploadMediaType.video: ("video/",),
    UploadMediaType.document: ("application/pdf",),
}


@dataclass(slots=True)
class UploadWriteResult:
    filename: str
    destination_path: Path
    size: int
    checksum: str | None


def _raise_legacy_lesson_upload_disabled() -> NoReturn:
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=_LEGACY_LESSON_UPLOAD_DISABLED_DETAIL,
    )


def _storage_candidates(
    *,
    storage_bucket: str,
    storage_path: str,
) -> list[tuple[str, str]]:
    normalized_bucket = str(storage_bucket or "").strip()
    normalized_path = media_paths.normalize_storage_path(
        normalized_bucket, storage_path
    )
    candidates = [(normalized_bucket, normalized_path)]
    bucket_prefix = f"{normalized_bucket}/"
    if normalized_path.startswith(bucket_prefix):
        stripped = normalized_path[len(bucket_prefix) :].lstrip("/")
        if stripped:
            candidates.append((normalized_bucket, stripped))
    return list(dict.fromkeys(candidates))


def _local_storage_candidates(bucket: str, storage_path: str) -> list[Path]:
    normalized = media_paths.normalize_storage_path(bucket, storage_path)
    return [
        _safe_join(UPLOADS_ROOT, bucket, *Path(normalized).parts),
        _safe_join(UPLOADS_ROOT, *Path(normalized).parts),
    ]


async def _storage_object_exists(*, storage_bucket: str, storage_path: str) -> bool:
    normalized_path = media_paths.normalize_storage_path(storage_bucket, storage_path)
    (
        existence,
        storage_table_available,
    ) = await storage_objects.fetch_storage_object_existence(
        _storage_candidates(
            storage_bucket=storage_bucket,
            storage_path=normalized_path,
        )
    )
    if storage_table_available and any(existence.values()):
        return True
    return any(
        candidate.is_file()
        for candidate in _local_storage_candidates(storage_bucket, normalized_path)
    )


async def _assert_storage_object_exists(
    *, storage_bucket: str, storage_path: str
) -> str:
    normalized_path = media_paths.normalize_storage_path(storage_bucket, storage_path)
    if await _storage_object_exists(
        storage_bucket=storage_bucket, storage_path=normalized_path
    ):
        return normalized_path
    logger.error(
        "Upload aborted because storage object is missing: bucket=%s path=%s",
        storage_bucket,
        normalized_path,
    )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Uploaded file is missing from storage",
    )


def _safe_join(base: Path, *parts: str) -> Path:
    candidate = base.joinpath(*parts).resolve()
    if not str(candidate).startswith(str(base.resolve())):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid path"
        )
    return candidate


def _is_public_path(relative_path: Path) -> bool:
    parts = relative_path.parts
    if not parts:
        return False
    return parts[0] in _PUBLIC_UPLOAD_BUCKETS


def _relative_public_path(relative_path: Path) -> str:
    return f"api/files/{relative_path.as_posix()}"


def _public_url(request: Request, relative_path: Path) -> str | None:
    if not _is_public_path(relative_path):
        return None
    base = str(request.base_url)
    return urljoin(base, _relative_public_path(relative_path))


def _detect_kind(content_type: str | None) -> str:
    if not content_type:
        return "other"
    lower = content_type.lower()
    if lower.startswith("image/"):
        return "image"
    if lower.startswith("video/"):
        return "video"
    if lower.startswith("audio/"):
        return "audio"
    if lower == "application/pdf":
        return "pdf"
    return "other"


def _normalize_lesson_image_upload(file: UploadFile) -> tuple[str, str]:
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if content_type == "image/jpg":
        content_type = "image/jpeg"

    suffix = Path(file.filename or "").suffix.lower()
    if content_type and content_type in _LESSON_IMAGE_ALLOWED_CONTENT_TYPES:
        extension = (
            suffix[1:]
            if suffix in _LESSON_IMAGE_CONTENT_TYPE_BY_EXTENSION
            else _LESSON_IMAGE_DEFAULT_EXTENSION_BY_CONTENT_TYPE[content_type]
        )
        return content_type, extension

    if suffix in _LESSON_IMAGE_CONTENT_TYPE_BY_EXTENSION:
        normalized_type = _LESSON_IMAGE_CONTENT_TYPE_BY_EXTENSION[suffix]
        return normalized_type, suffix[1:]

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid image type. Allowed: png, jpg, jpeg, webp, svg",
    )


async def _write_upload(
    destination_dir: Path,
    file: UploadFile,
    *,
    allowed_prefixes: tuple[str, ...] | None = None,
    max_bytes: int | None = None,
) -> UploadWriteResult:
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Missing filename"
        )

    normalized_content_type = (file.content_type or "").lower()
    if allowed_prefixes and not any(
        normalized_content_type.startswith(prefix) for prefix in allowed_prefixes
    ):
        logger.warning(
            "Rejected upload with unexpected content type: filename=%s content_type=%s allowed=%s",
            file.filename,
            normalized_content_type,
            allowed_prefixes,
        )
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported media type",
        )

    suffix = Path(file.filename).suffix.lower()
    destination_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid4().hex}{suffix}"
    destination_path = destination_dir / safe_name

    payload = await file.read()
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="File payload is empty"
        )

    size = len(payload)
    if max_bytes is not None and size > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        logger.warning(
            "Upload rejected due to size: filename=%s size=%s max=%s",
            file.filename,
            size,
            max_bytes,
        )
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large (max {max_mb} MB)",
        )

    try:
        destination_path.write_bytes(payload)
    except Exception:  # pragma: no cover - defensive logging
        logger.exception("Failed to write uploaded file")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist file",
        ) from None

    checksum = hashlib.sha256(payload).hexdigest() if payload else None
    return UploadWriteResult(
        filename=safe_name,
        destination_path=destination_path,
        size=size,
        checksum=checksum,
    )


async def _persist_lesson_media(
    *,
    owner_id: str,
    lesson_id: str,
    storage_path: str,
    original_name: str | None,
    content_type: str,
    size: int,
    checksum: str | None,
    storage_bucket: str = _LESSON_MEDIA_BUCKET,
    course_id: str | None = None,
    storage_object_verified: bool = False,
) -> dict[str, Any]:
    _raise_legacy_lesson_upload_disabled()

    kind = _detect_kind(content_type)
    normalized_path = media_paths.validate_new_upload_object_path(storage_path)
    if not storage_object_verified:
        # Browser/server uploads can immediately persist the object before we
        # write the lesson row, but signed public uploads may not be observable
        # through the storage catalog in the same request cycle.
        await _assert_storage_object_exists(
            storage_bucket=storage_bucket,
            storage_path=normalized_path,
        )

    media_object = await models.create_media_object(
        owner_id=owner_id,
        storage_path=normalized_path,
        storage_bucket=storage_bucket,
        content_type=content_type,
        byte_size=size,
        checksum=checksum,
        original_name=original_name,
    )
    if not media_object:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist media object",
        )

    row = await models.add_lesson_media_entry_with_position_retry(
        lesson_id=lesson_id,
        kind=kind,
        storage_path=normalized_path,
        storage_bucket=storage_bucket,
        media_id=str(media_object["id"]),
        media_asset_id=None,
        max_retries=10,
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not allocate lesson media position",
        )
    if kind in {"document", "pdf"}:
        row["media_state"] = "ready"

    return row


@router.post("/course-media")
async def upload_course_media(
    request: Request,
    file: Annotated[UploadFile, File(description="Media file for course content")],
    current: TeacherUser,
    course_id: Annotated[str | None, Form()] = None,
    lesson_id: Annotated[str | None, Form()] = None,
    media_type: Annotated[UploadMediaType | None, Form(alias="type")] = None,
) -> dict[str, Any]:
    _raise_legacy_lesson_upload_disabled()

    owner = current["id"]
    owner_id = str(owner)
    if not course_id and not lesson_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="course_id or lesson_id must be provided",
        )

    normalized_content_type = (file.content_type or "").lower()

    type_prefixes: tuple[str, ...] | None = None
    if media_type:
        type_prefixes = _ALLOWED_MEDIA_PREFIXES.get(media_type)

    resolved_course_id = course_id
    if lesson_id:
        _, lesson_course_id = await courses_service.lesson_course_ids(lesson_id)
        if not lesson_course_id or not await models.is_course_owner(
            owner, lesson_course_id
        ):
            logger.warning(
                "Permission denied: course media upload user_id=%s course_id=%s lesson_id=%s",
                owner_id,
                lesson_course_id,
                lesson_id,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not course owner"
            )
        resolved_course_id = lesson_course_id
        lesson_row = await courses_service.fetch_lesson(lesson_id)
        if not lesson_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found"
            )
    elif course_id and not await models.is_course_owner(owner, course_id):
        logger.warning(
            "Permission denied: course media upload user_id=%s course_id=%s",
            owner_id,
            course_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not course owner"
        )

    detected_kind = _detect_kind(normalized_content_type)
    if lesson_id and (media_type == UploadMediaType.audio or detected_kind == "audio"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Lesson audio uploads must use /api/media/upload-url",
        )

    storage_bucket = _COURSE_MEDIA_BUCKET
    if lesson_id:
        is_image_upload = (
            media_type == UploadMediaType.image
            or normalized_content_type.startswith("image/")
        )
        storage_bucket = _PUBLIC_MEDIA_BUCKET if is_image_upload else _COURSE_MEDIA_BUCKET

    resolved_course_id_str: str | None = (
        str(resolved_course_id) if resolved_course_id else None
    )
    lesson_id_str = str(lesson_id) if lesson_id else None

    if lesson_id:
        if not resolved_course_id_str or not lesson_id_str:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing course_id for lesson media",
            )
        temp_storage_path = media_paths.build_lesson_passthrough_object_path(
            course_id=resolved_course_id_str,
            lesson_id=lesson_id_str,
            media_kind=media_type.value if media_type else detected_kind,
            filename=file.filename or "media",
        )
        storage_relative_path = Path(temp_storage_path)
    else:
        if not resolved_course_id_str:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Missing course_id"
            )
        storage_relative_path = (
            Path("courses")
            / resolved_course_id_str
            / f"{uuid4().hex}_{Path(file.filename or 'media').name}"
        )
    relative_dir = Path(storage_bucket) / storage_relative_path.parent

    allowed_prefixes = type_prefixes
    allowed_exact: set[str] = set()
    if allowed_prefixes is None:
        allowed_prefixes = _LESSON_ALLOWED_PREFIXES + tuple(_LESSON_ALLOWED_EXACT_TYPES)
        allowed_exact = set(_LESSON_ALLOWED_EXACT_TYPES)

    if allowed_prefixes and (
        not normalized_content_type
        or not any(
            normalized_content_type.startswith(prefix) for prefix in allowed_prefixes
        )
    ):
        if not normalized_content_type or normalized_content_type not in allowed_exact:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported media type",
            )

    destination_dir = _safe_join(UPLOADS_ROOT, *relative_dir.parts)
    write_result = await _write_upload(
        destination_dir,
        file,
        allowed_prefixes=allowed_prefixes,
        max_bytes=settings.lesson_media_max_bytes if lesson_id else None,
    )
    storage_relative_path = storage_relative_path.parent / write_result.filename
    relative_path = Path(storage_bucket) / storage_relative_path
    content_type = (
        file.content_type
        or mimetypes.guess_type(write_result.destination_path.name)[0]
        or "application/octet-stream"
    )
    url = _public_url(request, relative_path)
    logger.info(
        "Course media upload successful: course_id=%s lesson_id=%s type=%s path=%s size_bytes=%s bucket=%s",
        resolved_course_id_str,
        lesson_id,
        media_type.value if media_type else None,
        relative_path,
        write_result.size,
        storage_bucket,
    )
    response: dict[str, Any] = {
        "path": relative_path.as_posix(),
        "content_type": content_type,
        "size": write_result.size,
        "storage_bucket": storage_bucket,
    }
    if url:
        response["url"] = url

    if lesson_id:
        media_row = await _persist_lesson_media(
            owner_id=owner_id,
            lesson_id=lesson_id,
            storage_path=storage_relative_path.as_posix(),
            original_name=file.filename,
            content_type=content_type,
            size=write_result.size,
            checksum=write_result.checksum,
            storage_bucket=storage_bucket,
            course_id=resolved_course_id_str,
        )
        response["media"] = media_row

    return response


@router.post("/lesson-image")
async def upload_lesson_image(
    request: Request,
    file: Annotated[UploadFile, File(description="Lesson image file")],
    current: TeacherUser,
    lesson_id: Annotated[str, Form()],
    course_id: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    _raise_legacy_lesson_upload_disabled()

    owner = current["id"]
    owner_id = str(owner)
    lesson_id_str = str(lesson_id).strip()
    if not lesson_id_str:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="lesson_id is required"
        )

    _, lesson_course_id = await courses_service.lesson_course_ids(lesson_id_str)
    if not lesson_course_id or not await models.is_course_owner(
        owner, lesson_course_id
    ):
        logger.warning(
            "Permission denied: lesson image upload user_id=%s lesson_id=%s course_id=%s",
            owner_id,
            lesson_id_str,
            lesson_course_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not course owner"
        )

    if (
        course_id
        and str(course_id).strip()
        and str(course_id).strip() != str(lesson_course_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="course_id does not match lesson ownership",
        )

    content_type, extension = _normalize_lesson_image_upload(file)
    payload = await file.read()
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="File payload is empty"
        )

    max_bytes = max(1, int(settings.media_upload_max_image_bytes))
    size = len(payload)
    if size > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    try:
        storage_key = media_paths.validate_new_upload_object_path(
            f"lessons/{lesson_id_str}/images/{uuid4()}.{extension}"
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    if storage_service.public_storage_service.enabled:
        try:
            upload = await storage_service.public_storage_service.create_upload_url(
                storage_key,
                content_type=content_type,
                upsert=True,
                cache_seconds=settings.media_public_cache_seconds,
            )
            logger.info(
                "Supabase lesson image upload request started lesson_id=%s key=%s url=%s",
                lesson_id_str,
                upload.path,
                storage_service.redact_http_url(upload.url),
            )
            async with httpx.AsyncClient(
                timeout=storage_service.storage_http_timeout(),
                limits=storage_service.storage_http_limits(),
            ) as client:
                try:
                    response = await client.put(
                        upload.url,
                        headers=dict(upload.headers),
                        content=payload,
                    )
                except httpx.HTTPError as exc:
                    raise storage_service.StorageServiceError(
                        "Failed to upload lesson image to Supabase Storage"
                    ) from exc
            logger.info(
                "Supabase lesson image upload request completed lesson_id=%s key=%s status=%s",
                lesson_id_str,
                upload.path,
                response.status_code,
            )
            if response.status_code >= 400:
                logger.warning(
                    "Supabase lesson image upload failed: lesson_id=%s status=%s key=%s",
                    lesson_id_str,
                    response.status_code,
                    upload.path,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Failed to upload lesson image",
                )
            persisted_storage_path = upload.path
        except storage_service.StorageServiceError as exc:
            logger.warning(
                "Supabase lesson image storage operation failed: lesson_id=%s error=%s",
                lesson_id_str,
                exc,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Storage unavailable",
            ) from exc
    else:
        relative_public_path = Path(_PUBLIC_MEDIA_BUCKET) / storage_key
        destination_path = _safe_join(UPLOADS_ROOT, *relative_public_path.parts)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        destination_path.write_bytes(payload)
        if _public_url(request, relative_public_path) is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Public upload storage misconfigured",
            )
        persisted_storage_path = storage_key

    checksum = hashlib.sha256(payload).hexdigest()
    normalized_path = media_paths.validate_new_upload_object_path(
        persisted_storage_path
    )
    await _assert_storage_object_exists(
        storage_bucket=_PUBLIC_MEDIA_BUCKET,
        storage_path=normalized_path,
    )
    row = await _persist_lesson_media(
        owner_id=owner_id,
        lesson_id=lesson_id_str,
        storage_path=normalized_path,
        original_name=file.filename,
        content_type=content_type,
        size=size,
        checksum=checksum,
        storage_bucket=_PUBLIC_MEDIA_BUCKET,
        course_id=str(lesson_course_id),
        storage_object_verified=True,
    )

    media_payload = dict(row)
    media_payload["kind"] = "image"
    media_payload["original_name"] = file.filename or media_payload.get("original_name")

    return {"media": media_payload}


@legacy_router.post("/public-media")
async def upload_public_media(
    request: Request,
    file: Annotated[UploadFile, File(description="Public media upload")],
    current: TeacherUser,
) -> dict[str, Any]:
    _raise_legacy_lesson_upload_disabled()

    user_id = str(current["id"])
    relative_dir = Path("public-media") / user_id
    destination_dir = _safe_join(UPLOADS_ROOT, *relative_dir.parts)
    write_result = await _write_upload(
        destination_dir,
        file,
        allowed_prefixes=_LESSON_ALLOWED_PREFIXES + tuple(_LESSON_ALLOWED_EXACT_TYPES),
    )
    relative_path = relative_dir / write_result.filename
    content_type = (
        file.content_type
        or mimetypes.guess_type(write_result.destination_path.name)[0]
        or "application/octet-stream"
    )
    url = _public_url(request, relative_path)
    if url is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Public upload storage misconfigured",
        )
    return {
        "url": url,
        "path": relative_path.as_posix(),
        "content_type": content_type,
        "size": write_result.size,
    }


async def legacy_teacher_upload_disabled(current: TeacherUser) -> dict[str, Any]:
    _raise_legacy_lesson_upload_disabled()


@files_router.get("/{path:path}", name="serve_uploaded_file")
async def serve_uploaded_file(path: str):
    if not path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Missing path"
        )
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file path"
        )
    if not _is_public_path(relative):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Media not publicly accessible",
        )

    file_path = _safe_join(UPLOADS_ROOT, *relative.parts)
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File not found"
        )

    media_type, _ = mimetypes.guess_type(file_path.name)
    resolved_media_type = media_type or "application/octet-stream"
    response = FileResponse(file_path, media_type=resolved_media_type)
    cache_seconds = max(0, settings.media_public_cache_seconds)
    if cache_seconds > 0:
        response.headers["Cache-Control"] = f"public, max-age={cache_seconds}"
    else:
        response.headers["Cache-Control"] = "no-store"
    disposition = "inline"
    if resolved_media_type.lower() == "application/pdf":
        disposition = "attachment"
    response.headers["Content-Disposition"] = build_content_disposition(
        relative.name,
        disposition=disposition,
    )
    return response


# Backwards-compatible aliases for older Flutter Web routes.
legacy_router.add_api_route(
    "/course-media", legacy_teacher_upload_disabled, methods=["POST"]
)
legacy_router.add_api_route(
    "/lesson-image", legacy_teacher_upload_disabled, methods=["POST"]
)


__all__ = ["router", "files_router", "legacy_router"]
