from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response, status

from .. import schemas
from ..config import settings
from ..permissions import TeacherEntryUser
from ..repositories import media_assets as media_assets_repo
from ..services import storage_service, teacher_identity_service
from . import upload as upload_routes

router = APIRouter(prefix="/api/teacher-identities", tags=["teacher-identities"])
logger = logging.getLogger(__name__)

_MEDIA_UPLOAD_EXPIRES_SECONDS = 2 * 60 * 60
_MAX_MEDIA_BYTES = settings.lesson_media_max_bytes
_TEACHER_IDENTITY_PURPOSE = "teacher_identity_media"
_AUDIO_MIME_TYPES_BY_FORMAT = {
    "mp3": {"audio/mpeg", "audio/mp3"},
    "wav": {"audio/wav", "audio/x-wav"},
    "m4a": {
        "audio/m4a",
        "audio/mp4",
        "audio/x-m4a",
        "audio/aac",
        "application/octet-stream",
        "binary/octet-stream",
    },
}
_AUDIO_CANONICAL_MIME_TYPE_BY_FORMAT = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
}


def _completion_endpoint(media_asset_id: str) -> str:
    return f"/api/media-assets/{media_asset_id}/upload-completion"


def _normalize_media_type(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized == "pdf":
        return "document"
    if normalized not in {"image", "video", "audio", "document"}:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported media type",
        )
    return normalized


def _require_mime_type(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="mime_type is required",
        )
    return normalized


def _audio_ingest_format(*, filename: str, mime_type: str) -> str:
    suffix = upload_routes.media_paths.media_filename_suffix(filename).lstrip(".")
    if suffix not in _AUDIO_MIME_TYPES_BY_FORMAT:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported audio format",
        )
    if mime_type not in _AUDIO_MIME_TYPES_BY_FORMAT[suffix]:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported audio format",
        )
    return suffix


def _passthrough_ingest_format(
    *,
    media_type: str,
    filename: str,
    mime_type: str,
) -> str:
    suffix = upload_routes.media_paths.media_filename_suffix(filename).lstrip(".")
    if media_type == "image":
        if not mime_type.startswith("image/"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported image format",
            )
        return suffix or mime_type.split("/", 1)[1].split(";", 1)[0]
    if media_type == "video":
        if not mime_type.startswith("video/"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported video format",
            )
        return suffix or mime_type.split("/", 1)[1].split(";", 1)[0]
    if media_type == "document":
        if mime_type != "application/pdf":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported document format",
            )
        return "pdf"
    raise HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="Unsupported media type",
    )


async def _issue_teacher_identity_upload(
    *,
    payload: schemas.TeacherIdentityMediaUploadUrlRequest,
    current: TeacherEntryUser,
) -> schemas.TeacherIdentityMediaUploadUrlResponse:
    if payload.size_bytes > _MAX_MEDIA_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    media_type = _normalize_media_type(payload.media_type)
    mime_type = _require_mime_type(payload.mime_type)
    if media_type == "audio":
        ingest_format = _audio_ingest_format(
            filename=payload.filename,
            mime_type=mime_type,
        )
        mime_type = _AUDIO_CANONICAL_MIME_TYPE_BY_FORMAT[ingest_format]
    else:
        ingest_format = _passthrough_ingest_format(
            media_type=media_type,
            filename=payload.filename,
            mime_type=mime_type,
        )

    media_asset_id = str(uuid4())
    object_path = upload_routes.media_paths.build_media_asset_source_object_path(
        media_asset_id
    )
    try:
        object_path = upload_routes.media_paths.validate_new_upload_object_path(
            object_path
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    media_asset = await media_assets_repo.create_media_asset(
        media_asset_id=media_asset_id,
        media_type=media_type,
        purpose=_TEACHER_IDENTITY_PURPOSE,
        original_filename=payload.filename,
        owner_user_id=str(current["id"]),
        original_object_path=object_path,
        ingest_format=ingest_format,
        state="pending_upload",
    )
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=_MEDIA_UPLOAD_EXPIRES_SECONDS
    )
    bucket = storage_service.canonical_upload_bucket_for_media_asset(media_asset)
    storage = storage_service.get_storage_service(bucket)
    try:
        upload = await storage.create_upload_url(
            object_path,
            content_type=mime_type,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
    except storage_service.StorageServiceError as exc:
        logger.warning(
            "TEACHER_IDENTITY_UPLOAD_SIGNING_FAILURE media_asset_id=%s",
            media_asset_id,
            extra={
                "event": "TEACHER_IDENTITY_UPLOAD_SIGNING_FAILURE",
                "media_asset_id": media_asset_id,
                **exc.to_log_fields(),
            },
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage upload URL unavailable",
        ) from exc

    media_asset_uuid = UUID(media_asset_id)
    return schemas.TeacherIdentityMediaUploadUrlResponse(
        media_asset_id=media_asset_uuid,
        asset_state="pending_upload",
        upload_session_id=media_asset_uuid,
        upload_endpoint=upload.url,
        upload_method="PUT",
        upload_headers=dict(upload.headers),
        expires_at=expires_at,
        completion_endpoint=_completion_endpoint(media_asset_id),
    )


@router.get("/me", response_model=schemas.TeacherIdentityEditorResponse)
async def read_my_teacher_identity(current: TeacherEntryUser):
    return await teacher_identity_service.read_editor_teacher_identity(str(current["id"]))


@router.patch("/me", response_model=schemas.TeacherIdentityEditorResponse)
async def update_my_teacher_identity(
    payload: schemas.TeacherIdentityUpdateRequest,
    current: TeacherEntryUser,
):
    return await teacher_identity_service.update_editor_teacher_identity(
        teacher_id=str(current["id"]),
        fields=payload.model_dump(exclude_unset=True),
    )


@router.post(
    "/me/media-assets/upload-url",
    response_model=schemas.TeacherIdentityMediaUploadUrlResponse,
)
async def issue_teacher_identity_media_upload_url(
    payload: schemas.TeacherIdentityMediaUploadUrlRequest,
    current: TeacherEntryUser,
):
    return await _issue_teacher_identity_upload(payload=payload, current=current)


@router.post("/me/blocks", response_model=schemas.TeacherIdentityEditorResponse)
async def create_my_teacher_identity_block(
    payload: schemas.TeacherIdentityBlockCreateRequest,
    current: TeacherEntryUser,
):
    return await teacher_identity_service.create_editor_block(
        teacher_id=str(current["id"]),
        payload=payload,
    )


@router.patch(
    "/me/blocks/{block_id}",
    response_model=schemas.TeacherIdentityEditorResponse,
)
async def update_my_teacher_identity_block(
    block_id: UUID,
    payload: schemas.TeacherIdentityBlockUpdateRequest,
    current: TeacherEntryUser,
):
    return await teacher_identity_service.update_editor_block(
        teacher_id=str(current["id"]),
        block_id=str(block_id),
        payload=payload,
        fields_set=set(payload.model_fields_set),
    )


@router.delete("/me/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_teacher_identity_block(
    block_id: UUID,
    current: TeacherEntryUser,
):
    await teacher_identity_service.delete_editor_block(
        teacher_id=str(current["id"]),
        block_id=str(block_id),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/blocks/reorder", response_model=schemas.TeacherIdentityEditorResponse)
async def reorder_my_teacher_identity_blocks(
    payload: schemas.TeacherIdentityBlockReorderRequest,
    current: TeacherEntryUser,
):
    return await teacher_identity_service.reorder_editor_blocks(
        teacher_id=str(current["id"]),
        payload=payload,
    )


@router.get("/{teacher_id}", response_model=schemas.TeacherIdentityPublicResponse)
async def read_public_teacher_identity(teacher_id: UUID):
    response = await teacher_identity_service.read_public_teacher_identity(
        str(teacher_id)
    )
    if response is None:
        raise HTTPException(status_code=404, detail="Teacher identity not found")
    return response
