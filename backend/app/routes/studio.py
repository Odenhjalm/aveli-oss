import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, NoReturn, Sequence
from uuid import UUID, uuid4
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

from .. import models, schemas
from ..auth import AppEntryUser, CurrentUser, require_app_entry
from ..config import settings
from ..db import get_conn
from ..db import pool as db_pool
from ..middleware.request_context import PAYLOAD_BYTES_HEADER
from ..permissions import TeacherEntryUser
from ..repositories import courses as courses_repo
from ..repositories import home_audio_sources as home_audio_sources_repo
from ..repositories import media_assets as media_assets_repo
from ..repositories import media_pipeline_events as media_pipeline_events_repo
from ..repositories import studio_home_player_library as studio_home_player_library_repo
from ..repositories import storage_objects
from ..repositories import special_offer_videos as special_offer_videos_repo
from ..repositories import teacher_profile_media as profile_media_repo
from ..repositories.invitations import (
    INVITATION_COURSE_NOT_ALLOWED,
    INVITATION_INVALID_INPUT,
    INVITATION_INVALID_MEMBERSHIP_DURATION,
    INVITATION_MEMBERSHIP_REQUIRED,
    INVITATION_NO_ENTITLEMENT,
)
from ..services import (
    courses_service,
    email_service,
    lesson_playback_service,
    media_transcode_worker,
    media_upload_sessions as media_upload_sessions_service,
    referral_service,
    special_offer_course_dependency_guard,
    storage_service,
    studio_authority,
    teacher_course_family_operational_index_observability,
    teacher_course_family_operational_index_service,
)
from ..services.direct_access_grant_service import (
    DIRECT_ACCESS_AMBIGUOUS_USER,
    DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED,
    DIRECT_ACCESS_DELETED_USER,
    DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT,
    DIRECT_ACCESS_EMPTY_GRANT,
    DIRECT_ACCESS_GRANT_FAILED,
    DIRECT_ACCESS_INACTIVE_USER,
    DIRECT_ACCESS_INVALID_COURSE,
    DIRECT_ACCESS_INVALID_COURSE_FAMILY,
    DIRECT_ACCESS_INVALID_REQUEST,
    DIRECT_ACCESS_INVALID_TARGET_SELECTOR,
    DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER,
    DIRECT_ACCESS_OWNERSHIP_VIOLATION,
    DIRECT_ACCESS_UNKNOWN_USER,
    DirectAccessGrantServiceError,
    direct_access_grant_service,
)
from ..services.invitation_service import InvitationServiceError, invitation_service
from ..services import media_cleanup
from ..services import studio_home_player_text_catalog
from ..utils.profile_media import profile_media_item_from_row
from . import upload as upload_routes

router = APIRouter(prefix="/studio", tags=["studio"])
course_lesson_router = APIRouter(prefix="/studio", tags=["studio"])
lesson_media_router = APIRouter(prefix="/api/lesson-media", tags=["media"])
media_pipeline_router = APIRouter(prefix="/api", tags=["media"])
logger = logging.getLogger(__name__)
_LESSON_EDITOR_TRACE = os.getenv("LESSON_EDITOR_TRACE", "").lower() in {
    "1",
    "true",
    "yes",
}


def _media_latency_elapsed_ms(started_at: float) -> int:
    return int((time.monotonic() - started_at) * 1000)


def _media_latency_trace(boundary: str, **fields: Any) -> None:
    logger.info(
        "MEDIA_LATENCY_TRACE boundary=%s media_asset_id=%s lesson_media_id=%s upload_session_id=%s",
        boundary,
        fields.get("media_asset_id"),
        fields.get("lesson_media_id"),
        fields.get("upload_session_id"),
        extra={"event": "MEDIA_LATENCY_TRACE", "boundary": boundary, **fields},
    )


_INVITATION_CREATION_ERROR_STATUS = {
    INVITATION_INVALID_INPUT: status.HTTP_400_BAD_REQUEST,
    INVITATION_NO_ENTITLEMENT: status.HTTP_400_BAD_REQUEST,
    INVITATION_MEMBERSHIP_REQUIRED: status.HTTP_400_BAD_REQUEST,
    INVITATION_INVALID_MEMBERSHIP_DURATION: status.HTTP_400_BAD_REQUEST,
    INVITATION_COURSE_NOT_ALLOWED: status.HTTP_403_FORBIDDEN,
    email_service.EMAIL_TRANSPORT_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    email_service.EMAIL_RECIPIENT_OPTED_OUT: status.HTTP_409_CONFLICT,
    email_service.EMAIL_DELIVERY_FAILED: status.HTTP_502_BAD_GATEWAY,
}

_DIRECT_ACCESS_GRANT_ERROR_STATUS = {
    DIRECT_ACCESS_INVALID_REQUEST: status.HTTP_422_UNPROCESSABLE_ENTITY,
    DIRECT_ACCESS_INVALID_TARGET_SELECTOR: status.HTTP_422_UNPROCESSABLE_ENTITY,
    DIRECT_ACCESS_EMPTY_GRANT: status.HTTP_422_UNPROCESSABLE_ENTITY,
    DIRECT_ACCESS_INVALID_COURSE: status.HTTP_422_UNPROCESSABLE_ENTITY,
    DIRECT_ACCESS_INVALID_COURSE_FAMILY: status.HTTP_422_UNPROCESSABLE_ENTITY,
    DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED: (
        status.HTTP_422_UNPROCESSABLE_ENTITY
    ),
    DIRECT_ACCESS_UNKNOWN_USER: status.HTTP_404_NOT_FOUND,
    DIRECT_ACCESS_OWNERSHIP_VIOLATION: status.HTTP_403_FORBIDDEN,
    DIRECT_ACCESS_AMBIGUOUS_USER: status.HTTP_409_CONFLICT,
    DIRECT_ACCESS_DELETED_USER: status.HTTP_409_CONFLICT,
    DIRECT_ACCESS_INACTIVE_USER: status.HTTP_409_CONFLICT,
    DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT: status.HTTP_409_CONFLICT,
    DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER: status.HTTP_409_CONFLICT,
    DIRECT_ACCESS_GRANT_FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


def _raise_livekit_paused() -> NoReturn:
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="LiveKit är pausat.",
    )


def _raise_v2_feature_disabled(feature: str) -> NoReturn:
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=f"{feature} has no Baseline V2 authority",
    )


_STUDIO_MEDIA_STATES = frozenset(
    {"pending_upload", "uploaded", "processing", "ready", "failed"}
)
_LESSON_VIDEO_DISPLAY_ORIENTATIONS = frozenset({"landscape", "portrait"})
_COURSE_COVER_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_STUDIO_COURSE_COMMON_FIELDS = (
    "id",
    "slug",
    "title",
    "teacher",
    "course_group_id",
    "group_position",
    "cover_media_id",
    "cover",
    "price_amount_cents",
    "visibility",
    "required_enrollment_source",
    "enrollable",
    "purchasable",
)


def _package_input_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _studio_special_offer_dependency_http_error(
    exc: special_offer_course_dependency_guard.SpecialOfferCourseDependencyError,
) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.detail)


async def _parse_direct_access_grant_payload(
    request: Request,
) -> schemas.DirectAccessGrantRequest:
    try:
        body = await request.json()
        return schemas.DirectAccessGrantRequest.model_validate(body)
    except (TypeError, ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": DIRECT_ACCESS_INVALID_REQUEST},
        ) from exc


async def _require_special_offer_course_dependency_confirmation(
    *,
    course_id: str,
    mutation_kind: str,
    confirmation_hash: str | None,
    mutation_fingerprint: Mapping[str, Any] | None = None,
) -> special_offer_course_dependency_guard.SpecialOfferCourseDependencyPlan:
    try:
        return await special_offer_course_dependency_guard.require_course_dependency_confirmation(
            course_id=course_id,
            mutation_kind=mutation_kind,
            confirmation_hash=confirmation_hash,
            mutation_fingerprint=mutation_fingerprint,
        )
    except (
        special_offer_course_dependency_guard.SpecialOfferCourseDependencyError
    ) as exc:
        raise _studio_special_offer_dependency_http_error(exc) from exc


async def _require_special_offer_courses_dependency_confirmation(
    *,
    course_ids: Sequence[str],
    mutation_kind: str,
    confirmation_hash: str | None,
    mutation_fingerprint: Mapping[str, Any] | None = None,
) -> special_offer_course_dependency_guard.SpecialOfferCourseDependencyPlan:
    try:
        return await special_offer_course_dependency_guard.require_courses_dependency_confirmation(
            course_ids=course_ids,
            mutation_kind=mutation_kind,
            confirmation_hash=confirmation_hash,
            mutation_fingerprint=mutation_fingerprint,
        )
    except (
        special_offer_course_dependency_guard.SpecialOfferCourseDependencyError
    ) as exc:
        raise _studio_special_offer_dependency_http_error(exc) from exc


async def _append_special_offer_package_description_invalidation(
    plan: special_offer_course_dependency_guard.SpecialOfferCourseDependencyPlan | None,
    *,
    actor_subject_id: str,
) -> None:
    try:
        await special_offer_course_dependency_guard.append_course_dependency_invalidation_events(
            plan,
            actor_subject_id=actor_subject_id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "special_offer_package_description_invalidation_failed",
                "message": (
                    "The Studio mutation was accepted, but package-description "
                    "invalidation could not be recorded."
                ),
            },
        ) from exc


def _visible_lesson_text(value: str | None, *, limit: int = 1200) -> str:
    if value is None:
        return "<None>"
    visible = value.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    if len(visible) > limit:
        return f"{visible[:limit]}…"
    return visible


def _log_course_owner_denied(
    user_id: str,
    *,
    course_id: str | None = None,
    lesson_id: str | None = None,
    media_id: str | None = None,
) -> None:
    logger.warning(
        "Permission denied: course owner required user_id=%s course_id=%s lesson_id=%s media_id=%s",
        user_id,
        course_id,
        lesson_id,
        media_id,
    )


def _log_seminar_host_denied(user_id: str, seminar_id: str | None) -> None:
    logger.warning(
        "Permission denied: seminar host required user_id=%s seminar_id=%s",
        user_id,
        seminar_id,
    )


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


def _normalize_studio_media_type(value: str) -> str:
    if value not in {"audio", "image", "video", "document"}:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported media type",
        )
    return value


def _require_studio_mime_type(value: str) -> str:
    exact = str(value or "").strip().lower()
    if not exact:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="mime_type is required",
        )
    return exact


_STUDIO_AUDIO_MIME_TYPES_BY_INGEST_FORMAT = {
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
_STUDIO_AUDIO_CANONICAL_MIME_TYPE_BY_INGEST_FORMAT = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
}


def _studio_audio_ingest_format(*, filename: str, mime_type: str) -> str:
    suffix = upload_routes.media_paths.media_filename_suffix(filename).lstrip(".")
    if suffix not in _STUDIO_AUDIO_MIME_TYPES_BY_INGEST_FORMAT:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported audio format",
        )
    if mime_type not in _STUDIO_AUDIO_MIME_TYPES_BY_INGEST_FORMAT[suffix]:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported audio format",
        )
    return suffix


def _normalize_studio_audio_mime_type(*, filename: str, mime_type: str) -> str:
    ingest_format = _studio_audio_ingest_format(
        filename=filename,
        mime_type=mime_type,
    )
    return _STUDIO_AUDIO_CANONICAL_MIME_TYPE_BY_INGEST_FORMAT[ingest_format]


def _studio_passthrough_ingest_format(
    *,
    media_type: str,
    filename: str,
    mime_type: str,
) -> str:
    if media_type == "image":
        if not mime_type.startswith("image/"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported image format",
            )
        suffix = upload_routes.media_paths.media_filename_suffix(filename).lstrip(".")
        return suffix or mime_type.split("/", 1)[1].split(";", 1)[0]
    if media_type == "video":
        if not mime_type.startswith("video/"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported video format",
            )
        suffix = upload_routes.media_paths.media_filename_suffix(filename).lstrip(".")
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


def _studio_course_cover_ingest_format(*, filename: str, mime_type: str) -> str:
    if mime_type not in _COURSE_COVER_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported cover image format",
        )
    suffix = upload_routes.media_paths.media_filename_suffix(filename).lstrip(".")
    if mime_type == "image/jpeg":
        return "jpeg"
    if mime_type == "image/png":
        return "png"
    if mime_type == "image/webp":
        return "webp"
    return suffix or "image"


def _asset_metadata_text(media_asset: dict[str, Any], key: str) -> str | None:
    value = str(media_asset.get(key) or "").strip()
    return value or None


def _canonical_lesson_media_asset_scope(
    media_asset: dict[str, Any],
) -> tuple[str, str, str | None]:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    if purpose != "lesson_media":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only lesson media assets can use the lesson-media pipeline",
        )

    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if media_type not in {"audio", "image", "video", "document"}:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported media type",
        )

    metadata_lesson_id = _asset_metadata_text(media_asset, "lesson_id")
    if metadata_lesson_id is not None:
        return (
            media_type,
            metadata_lesson_id,
            _asset_metadata_text(
                media_asset,
                "course_id",
            ),
        )

    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    parts = Path(object_path).parts
    if media_type == "audio":
        if (
            len(parts) < 8
            or parts[:4] != ("media", "source", "audio", "courses")
            or parts[5] != "lessons"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Lesson audio must use the canonical pipeline source path",
            )
        return media_type, parts[6], parts[4]

    if media_type == "image":
        if len(parts) < 4 or parts[0] != "lessons" or parts[2] != "images":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Lesson image must use the canonical public image path",
            )
        return media_type, parts[1], None

    expected_folder = "documents" if media_type == "document" else media_type
    if (
        len(parts) < 6
        or parts[0] != "courses"
        or parts[2] != "lessons"
        or parts[4] != expected_folder
    ):
        detail = {
            "video": "Lesson video must use the canonical private lesson path",
            "document": "Lesson document must use the canonical private lesson path",
        }[media_type]
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )
    return media_type, parts[3], parts[1]


def _canonical_exercise_media_asset_scope(
    media_asset: dict[str, Any],
) -> tuple[str, str, str | None, str | None]:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    if purpose != "lesson_exercise_media":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only exercise media assets can use the exercise-media pipeline",
        )

    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if media_type not in {"audio", "image", "video", "document"}:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported media type",
        )

    exercise_id = _asset_metadata_text(media_asset, "exercise_id")
    if exercise_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Exercise media asset is missing exercise context",
        )
    return (
        media_type,
        exercise_id,
        _asset_metadata_text(media_asset, "lesson_id"),
        _asset_metadata_text(media_asset, "course_id"),
    )


def _canonical_course_cover_asset_scope(media_asset: dict[str, Any]) -> str:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if purpose != "course_cover" or media_type != "image":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only course cover image assets can use the course-cover pipeline",
        )

    metadata_course_id = _asset_metadata_text(media_asset, "course_id")
    if metadata_course_id is not None:
        return metadata_course_id

    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    parts = Path(object_path).parts
    if len(parts) < 6 or parts[:4] != (
        "media",
        "source",
        "cover",
        "courses",
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Course cover must use the canonical source media path",
        )
    course_id = parts[4].strip()
    if not course_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Course cover is missing course context",
        )
    return course_id


def _canonical_home_player_asset_scope(media_asset: dict[str, Any]) -> str:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if purpose != "home_player_audio" or media_type != "audio":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only home player audio assets can use the home-player pipeline",
        )

    metadata_owner_user_id = _asset_metadata_text(media_asset, "owner_user_id")
    if metadata_owner_user_id is not None:
        return metadata_owner_user_id

    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    parts = Path(object_path).parts
    if len(parts) < 6 or parts[:4] != (
        "media",
        "source",
        "audio",
        "home-player",
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Home player audio must use the canonical source media path",
        )
    user_id = parts[4].strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Home player audio is missing owner context",
        )
    return user_id


async def _require_canonical_lesson_media_authoring_context(
    *,
    lesson_id: str,
    current: TeacherEntryUser,
) -> str:
    await _require_studio_lesson(lesson_id)
    _, course_id = await courses_service.lesson_course_ids(lesson_id)
    if not course_id or not await models.is_course_owner(current["id"], course_id):
        _log_course_owner_denied(
            str(current["id"]),
            course_id=course_id,
            lesson_id=lesson_id,
        )
        raise HTTPException(status_code=403, detail="Not course owner")
    return str(course_id)


async def _require_canonical_exercise_media_authoring_context(
    *,
    exercise_id: str,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    exercise = await courses_repo.get_lesson_exercise(exercise_id)
    if not exercise:
        raise HTTPException(status_code=404, detail="Exercise not found")
    course_id = str(exercise.get("course_id") or "").strip()
    if not course_id or not await models.is_course_owner(current["id"], course_id):
        _log_course_owner_denied(
            str(current["id"]),
            course_id=course_id,
            lesson_id=str(exercise.get("lesson_id") or ""),
        )
        raise HTTPException(status_code=403, detail="Not course owner")
    return dict(exercise)


async def _require_canonical_course_cover_authoring_context(
    *,
    course_id: str,
    current: TeacherEntryUser,
) -> str:
    normalized_course_id = str(course_id or "").strip()
    if not normalized_course_id:
        raise HTTPException(status_code=404, detail="Course not found")
    course = await courses_service.fetch_course(course_id=normalized_course_id)
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    if not await models.is_course_owner(current["id"], normalized_course_id):
        _log_course_owner_denied(
            str(current["id"]),
            course_id=normalized_course_id,
        )
        raise HTTPException(status_code=403, detail="Not course owner")
    return normalized_course_id


async def _authorize_canonical_lesson_media_asset(
    *,
    media_asset_id: str,
    current: TeacherEntryUser,
    expected_lesson_id: str | None = None,
) -> dict[str, Any]:
    media_asset = await media_assets_repo.get_lesson_media_pipeline_asset(
        media_asset_id
    )
    if not media_asset:
        raise HTTPException(status_code=404, detail="Media asset not found")

    _, asset_lesson_id, asset_course_id = _canonical_lesson_media_asset_scope(
        media_asset
    )
    if expected_lesson_id is not None and asset_lesson_id != expected_lesson_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different lesson",
        )

    course_id = await _require_canonical_lesson_media_authoring_context(
        lesson_id=asset_lesson_id,
        current=current,
    )
    if asset_course_id is not None and asset_course_id != course_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different course",
        )
    return media_asset


async def _authorize_canonical_exercise_media_asset(
    *,
    media_asset_id: str,
    current: TeacherEntryUser,
    expected_exercise_id: str | None = None,
) -> dict[str, Any]:
    media_asset = await media_assets_repo.get_media_asset(media_asset_id)
    if not media_asset:
        raise HTTPException(status_code=404, detail="Media asset not found")

    _, asset_exercise_id, asset_lesson_id, asset_course_id = (
        _canonical_exercise_media_asset_scope(media_asset)
    )
    if expected_exercise_id is not None and asset_exercise_id != expected_exercise_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different exercise",
        )

    exercise = await _require_canonical_exercise_media_authoring_context(
        exercise_id=asset_exercise_id,
        current=current,
    )
    if asset_lesson_id is not None and asset_lesson_id != str(exercise["lesson_id"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different lesson",
        )
    if asset_course_id is not None and asset_course_id != str(exercise["course_id"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different course",
        )
    return media_asset


async def _authorize_canonical_media_upload_asset(
    *,
    media_asset_id: str,
    current: CurrentUser,
) -> dict[str, Any]:
    try:
        return await _authorize_canonical_lesson_media_asset(
            media_asset_id=media_asset_id,
            current=current,
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_422_UNPROCESSABLE_ENTITY:
            raise

    media_asset = await media_assets_repo.get_media_asset(media_asset_id)
    if not media_asset:
        raise HTTPException(status_code=404, detail="Media asset not found")

    purpose = str(media_asset.get("purpose") or "").strip().lower()
    if purpose == "lesson_media":
        _, asset_lesson_id, asset_course_id = _canonical_lesson_media_asset_scope(
            media_asset
        )
        course_id = await _require_canonical_lesson_media_authoring_context(
            lesson_id=asset_lesson_id,
            current=current,
        )
        if asset_course_id is not None and asset_course_id != course_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Media asset is bound to a different course",
            )
        return media_asset

    if purpose == "lesson_exercise_media":
        _, asset_exercise_id, asset_lesson_id, asset_course_id = (
            _canonical_exercise_media_asset_scope(media_asset)
        )
        exercise = await _require_canonical_exercise_media_authoring_context(
            exercise_id=asset_exercise_id,
            current=current,
        )
        if asset_lesson_id is not None and asset_lesson_id != str(
            exercise["lesson_id"]
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Media asset is bound to a different lesson",
            )
        if asset_course_id is not None and asset_course_id != str(
            exercise["course_id"]
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Media asset is bound to a different course",
            )
        return media_asset

    if purpose == "course_cover":
        course_id = _canonical_course_cover_asset_scope(media_asset)
        await _require_canonical_course_cover_authoring_context(
            course_id=course_id,
            current=current,
        )
        return media_asset

    if purpose == "home_player_audio":
        user_id = _canonical_home_player_asset_scope(media_asset)
        if user_id != str(current["id"]):
            raise HTTPException(status_code=403, detail="Not media owner")
        return media_asset

    if purpose == "profile_media":
        if str(media_asset.get("media_type") or "").strip().lower() != "image":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Mediafilen måste vara en bild.",
            )
        if not profile_media_repo.profile_media_asset_belongs_to_subject(
            asset=media_asset,
            subject_user_id=str(current["id"]),
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Du saknar åtkomst till mediafilen.",
            )
        return media_asset

    if purpose == "teacher_presence_asset":
        if str(media_asset.get("media_type") or "").strip().lower() != "image":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Mediafilen måste vara en bild.",
            )
        if str(media_asset.get("owner_user_id") or "") != str(current["id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Du saknar åtkomst till mediafilen.",
            )
        return media_asset

    if purpose == "teacher_identity_media":
        media_type = str(media_asset.get("media_type") or "").strip().lower()
        if media_type not in {"image", "video", "audio", "document"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Teacher Identity media type",
            )
        if str(media_asset.get("owner_user_id") or "") != str(current["id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not media owner",
            )
        return media_asset

    if purpose == "special_offer_video":
        if str(media_asset.get("media_type") or "").strip().lower() != "video":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid special offer video media type",
            )
        if str(media_asset.get("owner_user_id") or "") != str(current["id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not media owner",
            )
        async with db_pool.connection() as conn:  # type: ignore[attr-defined]
            video = await special_offer_videos_repo.get_special_offer_video_by_media_asset(
                conn,
                media_asset_id=media_asset_id,
            )
        if video is None or video.get("offer_teacher_id") != str(current["id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not media owner",
            )
        return media_asset

    if purpose == "classroom_course_material":
        media_type = str(media_asset.get("media_type") or "").strip().lower()
        if media_type not in {"image", "video", "audio", "document"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Classroom Course Material media type",
            )
        if str(media_asset.get("owner_user_id") or "") != str(current["id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not media owner",
            )
        return media_asset

    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Unsupported media purpose",
    )


def _is_onboarding_avatar_pre_entry_asset(
    *,
    media_asset: dict[str, Any],
    current: CurrentUser,
) -> bool:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if purpose != "profile_media" or media_type != "image":
        return False
    return profile_media_repo.profile_media_asset_belongs_to_subject(
        asset=media_asset,
        subject_user_id=str(current["id"]),
    )


async def _require_app_entry_unless_onboarding_avatar_asset(
    *,
    media_asset: dict[str, Any],
    current: CurrentUser,
) -> dict[str, Any]:
    if _is_onboarding_avatar_pre_entry_asset(
        media_asset=media_asset,
        current=current,
    ):
        return current
    return await require_app_entry(current)


async def _authorize_studio_home_player_upload_asset(
    *,
    media_asset_id: str,
    current: TeacherEntryUser,
) -> dict[str, Any]:
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id,
        current=current,
    )
    if str(media_asset.get("purpose") or "").strip().lower() != "home_player_audio":
        raise HTTPException(status_code=422, detail="Invalid media purpose")
    if str(media_asset.get("media_type") or "").strip().lower() != "audio":
        raise HTTPException(status_code=422, detail="Invalid media type")
    return media_asset


_MAX_MEDIA_BYTES = settings.lesson_media_max_bytes
_MAX_COURSE_COVER_BYTES = max(1, int(settings.media_upload_max_image_bytes))
_MAX_HOME_PLAYER_AUDIO_BYTES = max(1, int(settings.media_upload_max_audio_bytes))
_UPLOAD_SESSION_EXPIRES_SECONDS = 2 * 60 * 60
_LIVE_RECORDINGS_ROOT = "live-recordings"


async def _assert_storage_bucket_exists(bucket_id: str) -> None:
    normalized = (bucket_id or "").strip()
    if not normalized:
        raise HTTPException(status_code=500, detail="Storage bucket is not configured")

    try:
        async with get_conn() as cur:
            await cur.execute(
                "SELECT 1 FROM storage.buckets WHERE id = %s LIMIT 1",
                (normalized,),
            )
            row = await cur.fetchone()
    except Exception as exc:
        logger.exception("Failed to validate storage bucket bucket=%s", normalized)
        raise HTTPException(
            status_code=500,
            detail="Failed to validate storage bucket",
        ) from exc

    if not row:
        logger.error("Required storage bucket is missing bucket=%s", normalized)
        raise HTTPException(
            status_code=500,
            detail=f"Storage bucket '{normalized}' does not exist",
        )


def _normalize_metadata(row: Dict[str, Any], keys: tuple[str, ...]) -> Dict[str, Any]:
    normalized = dict(row)
    for key in keys:
        if normalized.get(key) is None:
            normalized[key] = {}
    return normalized


def _seminar_from_row(row: Dict[str, Any]) -> schemas.SeminarResponse:
    data = _normalize_metadata(row, ("livekit_metadata",))
    return schemas.SeminarResponse(**data)


def _session_from_row(row: Dict[str, Any]) -> schemas.SeminarSessionResponse:
    data = _normalize_metadata(row, ("metadata",))
    return schemas.SeminarSessionResponse(**data)


def _attendee_from_row(row: Dict[str, Any]) -> schemas.SeminarRegistrationResponse:
    data = dict(row)
    if data.get("host_course_titles") is None:
        data["host_course_titles"] = []
    return schemas.SeminarRegistrationResponse(**data)


def _recording_from_row(row: Dict[str, Any]) -> schemas.SeminarRecordingResponse:
    data = _normalize_metadata(row, ("metadata",))
    return schemas.SeminarRecordingResponse(**data)


def _canonical_studio_course_payload(course: Dict[str, Any]) -> Dict[str, Any]:
    normalized = dict(course)
    payload = {field: normalized.get(field) for field in _STUDIO_COURSE_COMMON_FIELDS}
    payload["drip_authoring"] = normalized.get("drip_authoring")
    return payload


def _studio_course_summary_response(
    course: Dict[str, Any],
) -> schemas.StudioCourseSummary:
    return schemas.StudioCourseSummary(**_canonical_studio_course_payload(course))


def _studio_course_detail_response(
    course: Dict[str, Any],
) -> schemas.StudioCourseDetail:
    return schemas.StudioCourseDetail(**_canonical_studio_course_payload(course))


def _studio_publish_request_id(request: Request) -> str:
    state_request_id = str(getattr(request.state, "request_id", "") or "").strip()
    if state_request_id:
        return state_request_id
    header_request_id = str(request.headers.get("x-request-id") or "").strip()
    return header_request_id or str(uuid4())


def _course_publish_started_log(
    *,
    course_id: str,
    teacher_id: str,
    request_id: str,
) -> None:
    logger.info(
        "COURSE_PUBLISH_STARTED course_id=%s phase=started",
        course_id,
        extra={
            "event": "COURSE_PUBLISH_STARTED",
            "operation": "course_publish",
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": "started",
        },
    )


def _course_publish_response_ready_log(
    *,
    course_id: str,
    teacher_id: str,
    request_id: str,
    phase: str,
    status_value: str,
) -> None:
    logger.info(
        "COURSE_PUBLISH_RESPONSE_READY course_id=%s phase=%s",
        course_id,
        phase,
        extra={
            "event": "COURSE_PUBLISH_RESPONSE_READY",
            "operation": "course_publish",
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": phase,
            "status": status_value,
        },
    )


def _course_publish_error_response(
    *,
    course_id: str,
    teacher_id: str,
    request_id: str,
    phase: str,
    error_code: str,
    message: str,
    status_code: int,
) -> JSONResponse:
    logger.warning(
        "COURSE_PUBLISH_FAILED course_id=%s phase=%s error_code=%s",
        course_id,
        phase,
        error_code,
        extra={
            "event": "COURSE_PUBLISH_FAILED",
            "operation": "course_publish",
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": phase,
            "error_code": error_code,
        },
    )
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "error",
            "operation": "course_publish",
            "request_id": request_id,
            "operation_id": courses_service.course_publish_operation_id(
                course_id,
                request_id,
            ),
            "course_id": course_id,
            "phase": phase,
            "error_code": error_code,
            "message": message,
        },
    )


def _course_set_draft_started_log(
    *,
    course_id: str,
    teacher_id: str,
    request_id: str,
) -> None:
    logger.info(
        "COURSE_SET_DRAFT_STARTED course_id=%s phase=started",
        course_id,
        extra={
            "event": "COURSE_SET_DRAFT_STARTED",
            "operation": "course_set_draft",
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": "started",
        },
    )


def _course_set_draft_response_ready_log(
    *,
    course_id: str,
    teacher_id: str,
    request_id: str,
    phase: str,
    notification_count: int,
) -> None:
    logger.info(
        "COURSE_SET_DRAFT_RESPONSE_READY course_id=%s phase=%s",
        course_id,
        phase,
        extra={
            "event": "COURSE_SET_DRAFT_RESPONSE_READY",
            "operation": "course_set_draft",
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": phase,
            "notification_count": notification_count,
        },
    )


def _course_set_draft_error_response(
    *,
    course_id: str,
    teacher_id: str,
    request_id: str,
    phase: str,
    error_code: str,
    message: str,
    status_code: int,
) -> JSONResponse:
    logger.warning(
        "COURSE_SET_DRAFT_FAILED course_id=%s phase=%s error_code=%s",
        course_id,
        phase,
        error_code,
        extra={
            "event": "COURSE_SET_DRAFT_FAILED",
            "operation": "course_set_draft",
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": phase,
            "error_code": error_code,
        },
    )
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "error",
            "operation": "course_set_draft",
            "request_id": request_id,
            "operation_id": courses_service.course_set_draft_operation_id(
                course_id,
                request_id,
            ),
            "course_id": course_id,
            "phase": phase,
            "error_code": error_code,
            "message": message,
        },
    )


def _studio_course_list_response(
    rows: list[dict[str, Any]],
) -> schemas.StudioCourseListResponse:
    return schemas.StudioCourseListResponse(
        items=[_studio_course_summary_response(row) for row in rows]
    )


def _studio_course_schedule_locked_response(course_id: str) -> JSONResponse:
    payload = schemas.StudioCourseScheduleLockError(
        code="studio_course_schedule_locked",
        detail="Schedule-affecting edits are locked after first enrollment.",
        course_id=UUID(course_id),
        schedule_locked=True,
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=payload.model_dump(mode="json"),
    )


def _studio_destructive_delete_blocked_response(
    exc: courses_service.StudioDestructiveDeleteBlockedError,
) -> JSONResponse:
    payload = schemas.StudioDestructiveDeleteBlockedError(
        code="studio_destructive_delete_blocked",
        detail=exc.detail,
        target=exc.target,
        target_id=UUID(exc.target_id),
        course_id=UUID(exc.course_id),
        blocked=True,
        reason_code=exc.reason_code,
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=payload.model_dump(mode="json"),
    )


def _studio_correction_remove_blocked_response(
    exc: courses_service.StudioSafeRemovalBlockedError,
) -> JSONResponse:
    payload = schemas.StudioCorrectionRemoveBlockedError(
        code="studio_correction_remove_blocked",
        detail=exc.detail,
        target=exc.target,
        target_id=UUID(exc.target_id),
        course_id=UUID(exc.course_id),
        blocked=True,
        reason_code=exc.reason_code,
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=payload.model_dump(mode="json"),
    )


async def _require_studio_lesson(lesson_id: str) -> dict[str, Any]:
    lesson = await courses_service.fetch_studio_lesson(lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return lesson


def _canonical_upload_endpoint(media_asset_id: str) -> str:
    return f"/api/media-assets/{media_asset_id}/upload-bytes"


def _canonical_upload_completion_endpoint(media_asset_id: str) -> str:
    return f"/api/media-assets/{media_asset_id}/upload-completion"


def _canonical_home_player_chunk_upload_endpoint(
    *,
    media_asset_id: str,
    upload_session_id: str,
    chunk_index: int,
) -> str:
    return (
        f"/api/media-assets/{media_asset_id}/upload-sessions/"
        f"{upload_session_id}/chunks/{chunk_index}"
    )


def _canonical_home_player_chunk_upload_url_template(
    *,
    media_asset_id: str,
    upload_session_id: str,
) -> str:
    return (
        f"/api/media-assets/{media_asset_id}/upload-sessions/"
        f"{upload_session_id}/chunks/{{chunk_index}}"
    )


def _canonical_home_player_session_status_endpoint(
    *,
    media_asset_id: str,
    upload_session_id: str,
) -> str:
    return (
        f"/api/media-assets/{media_asset_id}/upload-sessions/"
        f"{upload_session_id}/status"
    )


def _canonical_home_player_finalize_endpoint(
    *,
    media_asset_id: str,
    upload_session_id: str,
) -> str:
    return (
        f"/api/media-assets/{media_asset_id}/upload-sessions/"
        f"{upload_session_id}/finalize"
    )


def _home_player_upload_session_response(
    *,
    media_asset_id: UUID,
    session: dict[str, Any],
) -> schemas.CanonicalHomePlayerMediaUploadUrlResponse:
    upload_session_id = UUID(str(session["id"]))
    media_asset_id_str = str(media_asset_id)
    upload_session_id_str = str(upload_session_id)
    return schemas.CanonicalHomePlayerMediaUploadUrlResponse(
        media_asset_id=media_asset_id,
        asset_state="pending_upload",
        upload_session_id=upload_session_id,
        upload_endpoint=_canonical_home_player_chunk_upload_endpoint(
            media_asset_id=media_asset_id_str,
            upload_session_id=upload_session_id_str,
            chunk_index=0,
        ),
        chunk_upload_url_template=_canonical_home_player_chunk_upload_url_template(
            media_asset_id=media_asset_id_str,
            upload_session_id=upload_session_id_str,
        ),
        session_status_endpoint=_canonical_home_player_session_status_endpoint(
            media_asset_id=media_asset_id_str,
            upload_session_id=upload_session_id_str,
        ),
        finalize_endpoint=_canonical_home_player_finalize_endpoint(
            media_asset_id=media_asset_id_str,
            upload_session_id=upload_session_id_str,
        ),
        chunk_size=int(session["chunk_size"]),
        expected_chunks=int(session["expected_chunks"]),
        expires_at=session["expires_at"],
    )


def _home_player_direct_storage_upload_session_response(
    *,
    media_asset_id: UUID,
    session_result: dict[str, Any],
) -> schemas.CanonicalHomePlayerDirectStorageUploadUrlResponse:
    session = dict(session_result["session"])
    transport = dict(session_result["transport"])
    upload_session_id = UUID(str(session["id"]))
    media_asset_id_str = str(media_asset_id)
    upload_session_id_str = str(upload_session_id)
    return schemas.CanonicalHomePlayerDirectStorageUploadUrlResponse(
        media_asset_id=media_asset_id,
        asset_state="pending_upload",
        upload_session_id=upload_session_id,
        upload_protocol="supabase_tus_signed",
        transport=schemas.CanonicalHomePlayerTusUploadTransport(**transport),
        session_status_endpoint=_canonical_home_player_session_status_endpoint(
            media_asset_id=media_asset_id_str,
            upload_session_id=upload_session_id_str,
        ),
        finalize_endpoint=_canonical_home_player_finalize_endpoint(
            media_asset_id=media_asset_id_str,
            upload_session_id=upload_session_id_str,
        ),
        expires_at=session["expires_at"],
    )


def _home_player_direct_storage_subject_allowlist() -> tuple[set[str], str | None]:
    raw_allowlist = str(
        settings.home_player_direct_storage_uploads_subject_allowlist or ""
    ).strip()
    if not raw_allowlist:
        return set(), None

    normalized_subjects: set[str] = set()
    for raw_item in raw_allowlist.replace("\n", ",").split(","):
        item = raw_item.strip().lower()
        if not item:
            continue
        if item in {"*", "all"}:
            return set(), "wildcard_not_allowed"
        try:
            normalized_subjects.add(str(UUID(item)))
        except ValueError:
            return set(), "invalid_subject_id"
    return normalized_subjects, None


def _home_player_direct_storage_uploads_enabled_for_subject(
    subject_user_id: object,
) -> bool:
    if not bool(settings.home_player_direct_storage_uploads_enabled):
        return False
    allowlisted_subjects, allowlist_error = (
        _home_player_direct_storage_subject_allowlist()
    )
    if allowlist_error or not allowlisted_subjects:
        return False
    try:
        normalized_subject = str(UUID(str(subject_user_id)))
    except (TypeError, ValueError):
        return False
    return normalized_subject in allowlisted_subjects


def _content_length_from_request(request: Request) -> int | None:
    raw = request.headers.get("content-length")
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid content length",
        ) from exc
    if value <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File payload is empty",
        )
    return value


def _raise_upload_session_http_error(exc: Exception) -> NoReturn:
    if isinstance(exc, media_upload_sessions_service.UploadSessionNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, media_upload_sessions_service.UploadChunkRangeError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, media_upload_sessions_service.UploadChunkChecksumError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, media_upload_sessions_service.UploadSessionIncompleteError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, media_upload_sessions_service.UploadSourceVerificationError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, storage_service.StorageServiceError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage upload transport unavailable",
        ) from exc
    if isinstance(
        exc,
        (
            media_upload_sessions_service.UploadSessionConflictError,
            media_upload_sessions_service.UploadChunkConflictError,
        ),
    ):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


def _canonical_upload_storage_bucket(media_asset: dict[str, Any]) -> str:
    return storage_service.canonical_upload_bucket_for_media_asset(media_asset)


def _canonical_upload_content_type(media_asset: dict[str, Any]) -> str:
    media_type = str(media_asset.get("media_type") or "").strip().lower()
    ingest_format = str(media_asset.get("ingest_format") or "").strip().lower()
    if media_type == "audio":
        return {
            "mp3": "audio/mpeg",
            "m4a": "audio/mp4",
            "wav": "audio/wav",
        }.get(ingest_format, "application/octet-stream")
    if media_type == "image":
        return {
            "jpeg": "image/jpeg",
            "jpg": "image/jpeg",
            "png": "image/png",
            "webp": "image/webp",
        }.get(ingest_format, "application/octet-stream")
    if media_type == "video":
        return f"video/{ingest_format}" if ingest_format else "application/octet-stream"
    if media_type == "document":
        return (
            "application/pdf" if ingest_format == "pdf" else "application/octet-stream"
        )
    return "application/octet-stream"


def _max_upload_bytes_for_asset(media_asset: dict[str, Any]) -> int:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if purpose == "course_cover" or (
        purpose in {"profile_media", "teacher_presence_asset"}
        and media_type == "image"
    ):
        return _MAX_COURSE_COVER_BYTES
    if purpose == "special_offer_video":
        return int(settings.special_offer_video_max_bytes)
    return _MAX_MEDIA_BYTES


async def _assert_canonical_media_storage_write(media_asset: dict[str, Any]) -> None:
    media_asset_id = str(media_asset.get("id") or "").strip()
    verification_started_at = time.monotonic()
    bucket = _canonical_upload_storage_bucket(media_asset)
    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    if not bucket or not object_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset storage target is incomplete",
        )

    _media_latency_trace(
        "backend_storage_existence_verification_start",
        media_asset_id=media_asset_id or None,
        upload_session_id=media_asset_id or None,
        media_type=str(media_asset.get("media_type") or ""),
        asset_state=str(media_asset.get("state") or ""),
        purpose=str(media_asset.get("purpose") or ""),
        storage_bucket=bucket,
    )
    existence, table_available = await storage_objects.fetch_storage_object_existence(
        [(bucket, object_path)]
    )
    if table_available:
        if not existence.get((bucket, object_path), False):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Uploaded file is missing from storage",
            )
        _media_latency_trace(
            "backend_storage_existence_verification_end",
            media_asset_id=media_asset_id or None,
            upload_session_id=media_asset_id or None,
            media_type=str(media_asset.get("media_type") or ""),
            asset_state=str(media_asset.get("state") or ""),
            purpose=str(media_asset.get("purpose") or ""),
            storage_bucket=bucket,
            elapsed_ms=_media_latency_elapsed_ms(verification_started_at),
            storage_table_available=True,
        )
        return

    try:
        service = storage_service.get_storage_service(bucket)
        await service.get_presigned_url(object_path, ttl=60, download=False)
    except storage_service.StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Uploaded file is missing from storage",
        ) from exc
    except storage_service.StorageServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage verification unavailable",
        ) from exc
    _media_latency_trace(
        "backend_storage_existence_verification_end",
        media_asset_id=media_asset_id or None,
        upload_session_id=media_asset_id or None,
        media_type=str(media_asset.get("media_type") or ""),
        asset_state=str(media_asset.get("state") or ""),
        purpose=str(media_asset.get("purpose") or ""),
        storage_bucket=bucket,
        elapsed_ms=_media_latency_elapsed_ms(verification_started_at),
        storage_table_available=False,
    )


async def _issue_canonical_media_upload_session(
    *,
    mime_type: str,
    media_type: str,
    purpose: str,
    ingest_format: str,
    original_filename: str | None = None,
    lesson_id: str | None = None,
    exercise_id: str | None = None,
    course_id: str | None = None,
    owner_user_id: str | None = None,
    conn: Any | None = None,
) -> tuple[dict[str, Any], datetime]:
    del mime_type
    media_asset_id = str(uuid4())
    object_path = upload_routes.media_paths.build_media_asset_source_object_path(
        media_asset_id
    )
    try:
        validated_object_path = (
            upload_routes.media_paths.validate_new_upload_object_path(object_path)
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    media_asset = await media_assets_repo.create_media_asset(
        media_asset_id=media_asset_id,
        media_type=media_type,
        purpose=purpose,
        original_filename=original_filename,
        lesson_id=lesson_id,
        exercise_id=exercise_id,
        course_id=course_id,
        owner_user_id=owner_user_id,
        original_object_path=validated_object_path,
        ingest_format=ingest_format,
        state="pending_upload",
        conn=conn,
    )
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=_UPLOAD_SESSION_EXPIRES_SECONDS
    )
    return media_asset, expires_at


async def canonical_media_upload_url_response(
    *,
    media_asset: dict[str, Any],
    expires_at: datetime,
    mime_type: str,
) -> schemas.CanonicalLessonMediaUploadUrlResponse:
    """Sign an upload target using the lesson media bucket, response format and completion flow."""
    media_asset_id_str = str(media_asset["id"])
    bucket = _canonical_upload_storage_bucket(media_asset)
    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    if not object_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset storage target is incomplete",
        )
    storage = storage_service.get_storage_service(bucket)
    try:
        upload = await storage.create_upload_url(
            object_path,
            content_type=mime_type,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
    except storage_service.StorageServiceError as exc:
        log_fields = exc.to_log_fields()
        log_fields.update(
            {
                "event": "MEDIA_UPLOAD_SIGNING_FAILURE",
                "media_asset_id": media_asset_id_str,
            }
        )
        log_fields.setdefault("bucket", bucket)
        log_fields.setdefault("content_type", mime_type)
        logger.warning(
            "MEDIA_UPLOAD_SIGNING_FAILURE media_asset_id=%s phase=%s upstream_status_code=%s bucket=%s",
            media_asset_id_str,
            log_fields.get("phase"),
            log_fields.get("upstream_status_code"),
            log_fields.get("bucket"),
            extra=log_fields,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage upload URL unavailable",
        ) from exc
    media_asset_uuid = UUID(media_asset_id_str)
    return schemas.CanonicalLessonMediaUploadUrlResponse(
        media_asset_id=media_asset_uuid,
        asset_state="pending_upload",
        upload_session_id=media_asset_uuid,
        upload_endpoint=upload.url,
        upload_method="PUT",
        upload_headers=dict(upload.headers),
        expires_at=expires_at,
        completion_endpoint=_canonical_upload_completion_endpoint(media_asset_id_str),
    )


def _preview_file_name(row: dict[str, Any]) -> str | None:
    value = str(row.get("original_name") or "").strip()
    return value or None


def _normalized_studio_media_state(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in _STUDIO_MEDIA_STATES:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical studio media state is unavailable",
        )
    return normalized


def _normalized_lesson_video_display_orientation(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in _LESSON_VIDEO_DISPLAY_ORIENTATIONS:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical lesson video display orientation is unavailable",
        )
    return normalized


def _lesson_video_display_orientation_from_row(row: Mapping[str, Any]) -> str | None:
    media_type = str(row.get("media_type") or "").strip().lower()
    if media_type != "video":
        return None
    return _normalized_lesson_video_display_orientation(row.get("display_orientation"))


def _normalized_resolved_url(playback: dict[str, Any]) -> str | None:
    resolved = str(playback.get("resolved_url") or "").strip()
    return resolved or None


async def _compose_studio_media(
    *,
    lesson_media_id: str,
    media_asset_id: str | None,
    media_state: str,
    user_id: str,
) -> schemas.ResolvedMedia | None:
    exact_media_asset_id = str(media_asset_id or "").strip()
    if not exact_media_asset_id:
        return None

    normalized_state = _normalized_studio_media_state(media_state)
    if normalized_state != "ready":
        return None

    resolved_url: str | None = None
    try:
        playback = await lesson_playback_service.resolve_lesson_media_playback(
            lesson_media_id=lesson_media_id,
            user_id=user_id,
        )
    except HTTPException:
        return None
    resolved_url = _normalized_resolved_url(playback)
    if resolved_url is None:
        return None

    return schemas.ResolvedMedia(
        media_id=UUID(exact_media_asset_id),
        state=normalized_state,
        resolved_url=resolved_url,
    )


async def _studio_lesson_media_item_from_row(
    *,
    row: dict[str, Any],
    user_id: str,
) -> schemas.StudioLessonMediaItem:
    lesson_media_id = str(row.get("lesson_media_id") or "").strip()
    if not lesson_media_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical studio lesson media identity is unavailable",
        )

    payload = dict(row)
    payload["state"] = _normalized_studio_media_state(row.get("state"))
    payload["preview_ready"] = bool(row.get("preview_ready"))
    payload["media"] = await _compose_studio_media(
        lesson_media_id=lesson_media_id,
        media_asset_id=str(row.get("media_asset_id") or "").strip() or None,
        media_state=payload["state"],
        user_id=user_id,
    )
    return schemas.StudioLessonMediaItem(**payload)


def _preview_failure_item(
    *,
    media_type: str,
    row: dict[str, Any],
    failure_reason: str,
) -> schemas.MediaPreviewItem:
    return schemas.MediaPreviewItem(
        media_type=media_type,
        authoritative_editor_ready=False,
        resolved_preview_url=None,
        file_name=_preview_file_name(row),
        failure_reason=failure_reason,
    )


async def _preview_item_from_row(
    *,
    lesson_media_id: str,
    row: dict[str, Any],
    user_id: str,
) -> schemas.MediaPreviewItem:
    media_type = str(row.get("media_type") or "").strip().lower()
    if media_type not in {"audio", "image", "video"}:
        return _preview_failure_item(
            media_type=media_type,
            row=row,
            failure_reason="unsupported_media_type",
        )

    try:
        playback = await lesson_playback_service.resolve_lesson_media_playback(
            lesson_media_id=lesson_media_id,
            user_id=user_id,
        )
    except HTTPException:
        return _preview_failure_item(
            media_type=media_type,
            row=row,
            failure_reason="unresolvable",
        )

    resolved_url = str(playback.get("resolved_url") or "").strip()
    if media_type in {"image", "video"} and not resolved_url:
        return _preview_failure_item(
            media_type=media_type,
            row=row,
            failure_reason="unresolvable",
        )

    return schemas.MediaPreviewItem(
        media_type=media_type,
        authoritative_editor_ready=True,
        resolved_preview_url=resolved_url if media_type in {"image", "video"} else None,
        file_name=_preview_file_name(row),
        failure_reason=None,
    )


@router.get("/status")
async def studio_status(current: TeacherEntryUser):
    info = await models.teacher_status(current["id"])
    return info


@router.post(
    "/referrals/create",
    response_model=schemas.ReferralCodeCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_referral_invitation(
    payload: schemas.ReferralCodeCreateRequest,
    current: TeacherEntryUser,
):
    try:
        referral, delivery = await referral_service.create_referral_invitation(
            teacher_id=str(current["id"]),
            email=payload.email,
            free_days=payload.free_days,
            free_months=payload.free_months,
        )
    except email_service.EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to send referral invitation email",
        ) from exc

    return schemas.ReferralCodeCreateResponse(
        referral=schemas.ReferralCodeRecord(**referral),
        email_delivery=delivery.mode,
    )


@router.post(
    "/invitations",
    response_model=schemas.InvitationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_invitation(
    payload: schemas.CreateInvitationRequest,
    current: TeacherEntryUser,
    send_email: bool = True,
):
    try:
        response = await invitation_service.create_invitation(
            teacher_id=str(current["id"]),
            email=payload.email,
            course_ids=payload.course_ids,
            free_days=payload.free_days,
            free_months=payload.free_months,
            send_email=send_email,
        )
    except InvitationServiceError as exc:
        raise HTTPException(
            status_code=_INVITATION_CREATION_ERROR_STATUS.get(
                exc.code,
                status.HTTP_400_BAD_REQUEST,
            ),
            detail={"code": exc.code},
        ) from exc
    return schemas.InvitationResponse(**response)


@router.post(
    "/direct-access-grants",
    response_model=schemas.DirectAccessGrantResponse,
)
async def create_direct_access_grant(
    current: TeacherEntryUser,
    payload: schemas.DirectAccessGrantRequest = Depends(
        _parse_direct_access_grant_payload
    ),
):
    try:
        response = await direct_access_grant_service.create_direct_access_grant(
            teacher_id=str(current["id"]),
            payload=payload,
        )
    except DirectAccessGrantServiceError as exc:
        raise HTTPException(
            status_code=_DIRECT_ACCESS_GRANT_ERROR_STATUS.get(
                exc.code,
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            ),
            detail={"code": exc.code},
        ) from exc
    return schemas.DirectAccessGrantResponse(**response)


@course_lesson_router.post("/courses", response_model=schemas.StudioCourseDetail)
async def create_course(payload: schemas.StudioCourseCreate, current: TeacherEntryUser):
    try:
        row = await courses_service.create_course(
            payload.model_dump(),
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except courses_service.CourseCreationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except RuntimeError as exc:
        logger.exception("Course create runtime error")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=courses_service.COURSE_CREATE_TECHNICAL_DETAIL,
        ) from exc
    except ValueError as exc:
        logger.warning("Course create validation error: %s", exc)
        raise HTTPException(
            status_code=422,
            detail=courses_service.COURSE_CREATE_INVALID_DATA_DETAIL,
        ) from exc
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=courses_service.COURSE_CREATE_INVALID_DATA_DETAIL,
        )
    detail = await courses_service.fetch_studio_course(str(row["id"]))
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Studio course detail is unavailable",
        )
    return _studio_course_detail_response(detail)


@media_pipeline_router.post(
    "/lessons/{lesson_id}/media-assets/upload-url",
    response_model=schemas.CanonicalLessonMediaUploadUrlResponse,
)
async def canonical_issue_lesson_media_upload_url(
    lesson_id: UUID,
    payload: schemas.CanonicalLessonMediaUploadUrlRequest,
    current: TeacherEntryUser,
):
    lesson_id_str = str(lesson_id)
    request_started_at = time.monotonic()
    _media_latency_trace(
        "backend_upload_url_request_received",
        lesson_id=lesson_id_str,
        media_type=str(payload.media_type or ""),
        bytes=int(payload.size_bytes or 0),
    )
    course_id = await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id_str,
        current=current,
    )
    if payload.size_bytes > _MAX_MEDIA_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    normalized_media_type = _normalize_studio_media_type(payload.media_type)
    exact_mime_type = _require_studio_mime_type(payload.mime_type)
    if normalized_media_type == "audio":
        ingest_format = _studio_audio_ingest_format(
            filename=payload.filename,
            mime_type=exact_mime_type,
        )
        exact_mime_type = _normalize_studio_audio_mime_type(
            filename=payload.filename,
            mime_type=exact_mime_type,
        )
    else:
        ingest_format = _studio_passthrough_ingest_format(
            media_type=normalized_media_type,
            filename=payload.filename,
            mime_type=exact_mime_type,
        )

    media_asset, expires_at = await _issue_canonical_media_upload_session(
        mime_type=exact_mime_type,
        media_type=normalized_media_type,
        purpose="lesson_media",
        ingest_format=ingest_format,
        original_filename=payload.filename,
        lesson_id=lesson_id_str,
        course_id=course_id,
    )
    media_asset_id = UUID(str(media_asset["id"]))
    media_asset_id_str = str(media_asset_id)
    _media_latency_trace(
        "backend_media_asset_row_created",
        lesson_id=lesson_id_str,
        media_asset_id=media_asset_id_str,
        upload_session_id=media_asset_id_str,
        media_type=normalized_media_type,
        asset_state=str(media_asset.get("state") or "pending_upload"),
        elapsed_ms=_media_latency_elapsed_ms(request_started_at),
    )
    bucket = _canonical_upload_storage_bucket(media_asset)
    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    if not object_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset storage target is incomplete",
        )
    storage = storage_service.get_storage_service(bucket)
    signing_started_at = time.monotonic()
    try:
        upload = await storage.create_upload_url(
            object_path,
            content_type=exact_mime_type,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
    except storage_service.StorageServiceError as exc:
        log_fields = exc.to_log_fields()
        log_fields.update(
            {
                "event": "MEDIA_UPLOAD_SIGNING_FAILURE",
                "media_asset_id": media_asset_id_str,
            }
        )
        log_fields.setdefault("bucket", bucket)
        log_fields.setdefault("object_path", object_path)
        log_fields.setdefault("content_type", exact_mime_type)
        logger.warning(
            "MEDIA_UPLOAD_SIGNING_FAILURE media_asset_id=%s phase=%s upstream_status_code=%s bucket=%s object_path=%s"
            " content_type=%s elapsed_ms=%s supabase_request_id=%s",
            media_asset_id_str,
            log_fields.get("phase"),
            log_fields.get("upstream_status_code"),
            log_fields.get("bucket"),
            log_fields.get("object_path"),
            log_fields.get("content_type"),
            log_fields.get("elapsed_ms"),
            log_fields.get("supabase_request_id"),
            extra=log_fields,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage upload URL unavailable",
        ) from exc
    _media_latency_trace(
        "backend_storage_upload_url_signed",
        lesson_id=lesson_id_str,
        media_asset_id=media_asset_id_str,
        upload_session_id=media_asset_id_str,
        media_type=normalized_media_type,
        asset_state=str(media_asset.get("state") or "pending_upload"),
        elapsed_ms=_media_latency_elapsed_ms(signing_started_at),
    )
    _media_latency_trace(
        "backend_upload_url_response_ready",
        lesson_id=lesson_id_str,
        media_asset_id=media_asset_id_str,
        upload_session_id=media_asset_id_str,
        media_type=normalized_media_type,
        asset_state=str(media_asset.get("state") or "pending_upload"),
        elapsed_ms=_media_latency_elapsed_ms(request_started_at),
    )
    return schemas.CanonicalLessonMediaUploadUrlResponse(
        media_asset_id=media_asset_id,
        asset_state="pending_upload",
        upload_session_id=media_asset_id,
        upload_endpoint=upload.url,
        upload_method="PUT",
        upload_headers=dict(upload.headers),
        expires_at=expires_at,
        completion_endpoint=_canonical_upload_completion_endpoint(media_asset_id_str),
    )


@media_pipeline_router.post(
    "/exercises/{exercise_id}/media-assets/upload-url",
    response_model=schemas.CanonicalExerciseMediaUploadUrlResponse,
)
async def canonical_issue_exercise_media_upload_url(
    exercise_id: UUID,
    payload: schemas.CanonicalExerciseMediaUploadUrlRequest,
    current: TeacherEntryUser,
):
    exercise_id_str = str(exercise_id)
    exercise = await _require_canonical_exercise_media_authoring_context(
        exercise_id=exercise_id_str,
        current=current,
    )
    if payload.size_bytes > _MAX_MEDIA_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    normalized_media_type = _normalize_studio_media_type(payload.media_type)
    exact_mime_type = _require_studio_mime_type(payload.mime_type)
    if normalized_media_type == "audio":
        ingest_format = _studio_audio_ingest_format(
            filename=payload.filename,
            mime_type=exact_mime_type,
        )
        exact_mime_type = _normalize_studio_audio_mime_type(
            filename=payload.filename,
            mime_type=exact_mime_type,
        )
    else:
        ingest_format = _studio_passthrough_ingest_format(
            media_type=normalized_media_type,
            filename=payload.filename,
            mime_type=exact_mime_type,
        )

    media_asset, expires_at = await _issue_canonical_media_upload_session(
        mime_type=exact_mime_type,
        media_type=normalized_media_type,
        purpose="lesson_exercise_media",
        ingest_format=ingest_format,
        original_filename=payload.filename,
        lesson_id=str(exercise["lesson_id"]),
        exercise_id=exercise_id_str,
        course_id=str(exercise["course_id"]),
    )
    media_asset_id = UUID(str(media_asset["id"]))
    media_asset_id_str = str(media_asset_id)
    bucket = _canonical_upload_storage_bucket(media_asset)
    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    if not object_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset storage target is incomplete",
        )
    storage = storage_service.get_storage_service(bucket)
    try:
        upload = await storage.create_upload_url(
            object_path,
            content_type=exact_mime_type,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
    except storage_service.StorageServiceError as exc:
        log_fields = exc.to_log_fields()
        log_fields.update(
            {
                "event": "EXERCISE_MEDIA_UPLOAD_SIGNING_FAILURE",
                "media_asset_id": media_asset_id_str,
            }
        )
        logger.warning(
            "EXERCISE_MEDIA_UPLOAD_SIGNING_FAILURE media_asset_id=%s phase=%s upstream_status_code=%s elapsed_ms=%s",
            media_asset_id_str,
            log_fields.get("phase"),
            log_fields.get("upstream_status_code"),
            log_fields.get("elapsed_ms"),
            extra=log_fields,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage upload URL unavailable",
        ) from exc
    return schemas.CanonicalExerciseMediaUploadUrlResponse(
        media_asset_id=media_asset_id,
        asset_state="pending_upload",
        upload_session_id=media_asset_id,
        upload_endpoint=upload.url,
        upload_method="PUT",
        upload_headers=dict(upload.headers),
        expires_at=expires_at,
        completion_endpoint=_canonical_upload_completion_endpoint(media_asset_id_str),
    )


@media_pipeline_router.post(
    "/courses/{course_id}/cover-media-assets/upload-url",
    response_model=schemas.CanonicalCourseCoverUploadUrlResponse,
)
async def canonical_issue_course_cover_upload_url(
    course_id: UUID,
    payload: schemas.CanonicalCourseCoverUploadUrlRequest,
    current: TeacherEntryUser,
):
    course_id_str = await _require_canonical_course_cover_authoring_context(
        course_id=str(course_id),
        current=current,
    )
    if payload.size_bytes > _MAX_COURSE_COVER_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    exact_mime_type = _require_studio_mime_type(payload.mime_type)
    ingest_format = _studio_course_cover_ingest_format(
        filename=payload.filename,
        mime_type=exact_mime_type,
    )
    media_asset, expires_at = await _issue_canonical_media_upload_session(
        mime_type=exact_mime_type,
        media_type="image",
        purpose="course_cover",
        ingest_format=ingest_format,
        original_filename=payload.filename,
        course_id=course_id_str,
    )
    media_asset_id = UUID(str(media_asset["id"]))
    return schemas.CanonicalCourseCoverUploadUrlResponse(
        media_asset_id=media_asset_id,
        asset_state="pending_upload",
        upload_session_id=media_asset_id,
        upload_endpoint=_canonical_upload_endpoint(str(media_asset_id)),
        expires_at=expires_at,
    )


@media_pipeline_router.post(
    "/home-player/media-assets/upload-url",
    response_model=schemas.CanonicalHomePlayerUploadUrlResponse,
)
async def canonical_issue_home_player_upload_url(
    payload: schemas.CanonicalHomePlayerMediaUploadUrlRequest,
    current: TeacherEntryUser,
):
    if payload.size_bytes > _MAX_HOME_PLAYER_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    exact_mime_type = _require_studio_mime_type(payload.mime_type)
    ingest_format = _studio_audio_ingest_format(
        filename=payload.filename,
        mime_type=exact_mime_type,
    )
    exact_mime_type = _normalize_studio_audio_mime_type(
        filename=payload.filename,
        mime_type=exact_mime_type,
    )
    media_asset, expires_at = await _issue_canonical_media_upload_session(
        mime_type=exact_mime_type,
        media_type="audio",
        purpose="home_player_audio",
        ingest_format=ingest_format,
        original_filename=payload.filename,
        owner_user_id=str(current["id"]),
    )
    del expires_at
    media_asset_id = UUID(str(media_asset["id"]))
    try:
        if _home_player_direct_storage_uploads_enabled_for_subject(current.get("id")):
            direct_session = await media_upload_sessions_service.create_home_player_direct_storage_upload_session(
                media_asset=media_asset,
                owner_user_id=str(current["id"]),
                total_bytes=payload.size_bytes,
                content_type=exact_mime_type,
            )
            return _home_player_direct_storage_upload_session_response(
                media_asset_id=media_asset_id,
                session_result=direct_session,
            )
        session = await media_upload_sessions_service.create_home_player_upload_session(
            media_asset=media_asset,
            owner_user_id=str(current["id"]),
            total_bytes=payload.size_bytes,
            content_type=exact_mime_type,
        )
    except Exception as exc:
        _raise_upload_session_http_error(exc)
    return _home_player_upload_session_response(
        media_asset_id=media_asset_id,
        session=session,
    )


@media_pipeline_router.post(
    "/media-assets/{media_asset_id}/upload-session",
    response_model=schemas.CanonicalHomePlayerMediaUploadUrlResponse,
)
async def canonical_create_home_player_media_upload_session(
    media_asset_id: UUID,
    payload: schemas.CanonicalMediaUploadSessionCreateRequest,
    current: AppEntryUser,
):
    media_asset_id_str = str(media_asset_id)
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    try:
        session = await media_upload_sessions_service.create_home_player_upload_session(
            media_asset=media_asset,
            owner_user_id=str(current["id"]),
            total_bytes=payload.total_bytes,
            content_type=payload.content_type,
        )
    except Exception as exc:
        _raise_upload_session_http_error(exc)
    return _home_player_upload_session_response(
        media_asset_id=media_asset_id,
        session=session,
    )


@media_pipeline_router.put(
    "/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/chunks/{chunk_index}",
    response_model=schemas.CanonicalMediaUploadChunkResponse,
)
async def canonical_upload_home_player_media_chunk(
    media_asset_id: UUID,
    upload_session_id: UUID,
    chunk_index: int,
    request: Request,
    current: AppEntryUser,
):
    media_asset_id_str = str(media_asset_id)
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    if str(media_asset.get("purpose") or "").strip().lower() != "home_player_audio":
        raise HTTPException(status_code=422, detail="Invalid media purpose")
    content_length = _content_length_from_request(request)
    try:
        result = await media_upload_sessions_service.receive_home_player_upload_chunk(
            media_asset_id=media_asset_id_str,
            upload_session_id=str(upload_session_id),
            owner_user_id=str(current["id"]),
            chunk_index=chunk_index,
            content=request.stream(),
            content_range=request.headers.get("content-range"),
            content_length=content_length,
            content_type=request.headers.get("content-type"),
            chunk_sha256=request.headers.get("x-aveli-chunk-sha256"),
        )
    except Exception as exc:
        _raise_upload_session_http_error(exc)
    return schemas.CanonicalMediaUploadChunkResponse(**result)


@media_pipeline_router.get(
    "/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/status",
    response_model=schemas.CanonicalMediaUploadSessionStatusResponse,
)
async def canonical_get_home_player_upload_session_status(
    media_asset_id: UUID,
    upload_session_id: UUID,
    current: AppEntryUser,
):
    media_asset_id_str = str(media_asset_id)
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    try:
        result = (
            await media_upload_sessions_service.get_home_player_upload_session_status(
                media_asset=media_asset,
                media_asset_id=media_asset_id_str,
                upload_session_id=str(upload_session_id),
                owner_user_id=str(current["id"]),
            )
        )
    except Exception as exc:
        _raise_upload_session_http_error(exc)
    return schemas.CanonicalMediaUploadSessionStatusResponse(**result)


@media_pipeline_router.post(
    "/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/finalize",
    response_model=schemas.CanonicalMediaUploadFinalizeResponse,
)
async def canonical_finalize_home_player_upload_session(
    media_asset_id: UUID,
    upload_session_id: UUID,
    current: AppEntryUser,
):
    media_asset_id_str = str(media_asset_id)
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    try:
        result = (
            await media_upload_sessions_service.finalize_home_player_upload_session(
                media_asset=media_asset,
                media_asset_id=media_asset_id_str,
                upload_session_id=str(upload_session_id),
                owner_user_id=str(current["id"]),
            )
        )
    except Exception as exc:
        _raise_upload_session_http_error(exc)
    emit_upload_completed_event = bool(result.pop("emit_upload_completed_event", True))
    upload_flow = str(result.pop("upload_flow", "chunked"))
    if emit_upload_completed_event:
        await media_pipeline_events_repo.record_media_pipeline_event_safely(
            media_asset_id=media_asset_id_str,
            event_type="upload_completed",
            pipeline_stage="uploaded",
            asset_state=str(result.get("asset_state") or "uploaded"),
            emitted_by="api",
            metadata={
                "upload_flow": upload_flow,
                "purpose": str(media_asset.get("purpose") or ""),
                "media_type": str(media_asset.get("media_type") or ""),
                "ingest_format": str(media_asset.get("ingest_format") or ""),
            },
        )
    return schemas.CanonicalMediaUploadFinalizeResponse(**result)


@media_pipeline_router.put(
    "/media-assets/{media_asset_id}/upload-bytes",
    response_model=schemas.CanonicalMediaAssetUploadBytesResponse,
)
async def canonical_upload_media_asset_bytes(
    media_asset_id: UUID,
    request: Request,
    current: CurrentUser,
):
    media_asset_id_str = str(media_asset_id)
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    await _require_app_entry_unless_onboarding_avatar_asset(
        media_asset=media_asset,
        current=current,
    )
    asset_state = str(media_asset.get("state") or "").strip().lower()
    if asset_state != "pending_upload":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset cannot receive upload bytes from its current state",
        )

    content_length: int | None = None
    content_length_raw = request.headers.get("content-length")
    if content_length_raw:
        try:
            content_length = int(content_length_raw)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid content length",
            ) from exc
        if content_length <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File payload is empty",
            )
        if content_length > _max_upload_bytes_for_asset(media_asset):
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="File too large",
            )

    object_path = str(media_asset.get("original_object_path") or "").strip().lstrip("/")
    if not object_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset storage target is incomplete",
        )
    bucket = _canonical_upload_storage_bucket(media_asset)
    content_type = request.headers.get(
        "content-type"
    ) or _canonical_upload_content_type(media_asset)
    storage = storage_service.get_storage_service(bucket)

    try:
        await storage.upload_object(
            object_path,
            content=request.stream(),
            content_type=content_type,
            content_length=content_length,
            media_asset_id=media_asset_id_str,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
    except storage_service.StorageServiceError as exc:
        request_id = getattr(getattr(request, "state", None), "request_id", None)
        request_id = request_id or request.headers.get("x-request-id")
        upload_session_id = (
            request.headers.get("x-aveli-upload-session")
            or request.headers.get("x-upload-session-id")
            or media_asset_id_str
        )
        user_id = str(current.get("id") or "").strip() or None
        log_fields = exc.to_log_fields()
        log_fields.update(
            {
                "event": "MEDIA_UPLOAD_STORAGE_FAILURE",
                "media_asset_id": media_asset_id_str,
                "upload_session_id": upload_session_id,
                "user_id": user_id,
                "request_id": request_id,
            }
        )
        log_fields.setdefault("bucket", bucket)
        log_fields.setdefault("object_path", object_path)
        log_fields.setdefault("content_type", content_type)
        log_fields.setdefault("content_length", content_length)
        logger.warning(
            "MEDIA_UPLOAD_STORAGE_FAILURE media_asset_id=%s upload_session_id=%s user_id=%s request_id=%s phase=%s"
            " upstream_status_code=%s bucket=%s object_path=%s content_type=%s content_length=%s elapsed_ms=%s"
            " supabase_request_id=%s",
            media_asset_id_str,
            upload_session_id,
            user_id,
            request_id,
            log_fields.get("phase"),
            log_fields.get("upstream_status_code"),
            log_fields.get("bucket"),
            log_fields.get("object_path"),
            log_fields.get("content_type"),
            log_fields.get("content_length"),
            log_fields.get("elapsed_ms"),
            log_fields.get("supabase_request_id"),
            extra=log_fields,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage upload failed",
        ) from exc

    await _assert_canonical_media_storage_write(media_asset)
    return schemas.CanonicalMediaAssetUploadBytesResponse(
        media_asset_id=media_asset_id,
        uploaded=True,
    )


@media_pipeline_router.post(
    "/media-assets/{media_asset_id}/upload-completion",
    response_model=schemas.CanonicalMediaAssetUploadCompletionResponse,
)
async def canonical_complete_lesson_media_upload(
    media_asset_id: UUID,
    payload: schemas.CanonicalMediaAssetUploadCompletionRequest,
    current: CurrentUser,
):
    del payload
    media_asset_id_str = str(media_asset_id)
    request_started_at = time.monotonic()
    _media_latency_trace(
        "backend_completion_request_received",
        media_asset_id=media_asset_id_str,
        upload_session_id=media_asset_id_str,
    )
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    await _require_app_entry_unless_onboarding_avatar_asset(
        media_asset=media_asset,
        current=current,
    )
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    if purpose == "home_player_audio":
        try:
            result = await media_upload_sessions_service.finalize_active_home_player_upload_session(
                media_asset=media_asset,
                media_asset_id=media_asset_id_str,
                owner_user_id=str(current["id"]),
            )
        except media_upload_sessions_service.UploadSessionNotFoundError:
            pass
        except Exception as exc:
            _raise_upload_session_http_error(exc)
        else:
            await media_pipeline_events_repo.record_media_pipeline_event_safely(
                media_asset_id=str(result["media_asset_id"]),
                event_type="upload_completed",
                pipeline_stage="uploaded",
                asset_state=str(result["asset_state"]),
                emitted_by="api",
                metadata={
                    "upload_flow": "chunked",
                    "purpose": purpose,
                    "media_type": str(media_asset.get("media_type") or ""),
                    "ingest_format": str(media_asset.get("ingest_format") or ""),
                },
            )
            return schemas.CanonicalMediaAssetUploadCompletionResponse(
                media_asset_id=UUID(str(result["media_asset_id"])),
                asset_state=result["asset_state"],
            )
    await _assert_canonical_media_storage_write(media_asset)
    if purpose in {
        "course_cover",
        "profile_media",
        "teacher_presence_asset",
        "classroom_course_material",
    }:
        updated = await media_assets_repo.mark_media_asset_uploaded(
            media_id=media_asset_id_str,
        )
    else:
        updated = await media_assets_repo.mark_lesson_media_pipeline_asset_uploaded(
            media_id=media_asset_id_str,
        )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset cannot be marked uploaded from its current state",
        )
    _media_latency_trace(
        "backend_uploaded_transition_committed",
        media_asset_id=media_asset_id_str,
        upload_session_id=media_asset_id_str,
        media_type=str(media_asset.get("media_type") or ""),
        asset_state=str(updated.get("state") or "uploaded"),
        purpose=purpose,
        elapsed_ms=_media_latency_elapsed_ms(request_started_at),
    )
    await media_pipeline_events_repo.record_media_pipeline_event_safely(
        media_asset_id=media_asset_id_str,
        event_type="upload_completed",
        pipeline_stage="uploaded",
        asset_state=str(updated.get("state") or "uploaded"),
        emitted_by="api",
        metadata={
            "upload_flow": "direct",
            "purpose": purpose,
            "media_type": str(media_asset.get("media_type") or ""),
            "ingest_format": str(media_asset.get("ingest_format") or ""),
        },
    )
    return schemas.CanonicalMediaAssetUploadCompletionResponse(
        media_asset_id=media_asset_id,
        asset_state="uploaded",
    )


@media_pipeline_router.get(
    "/media-assets/{media_asset_id}/status",
    response_model=schemas.CanonicalMediaAssetStatusResponse,
)
async def canonical_read_media_asset_status(
    media_asset_id: UUID,
    current: CurrentUser,
):
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=str(media_asset_id),
        current=current,
    )
    await _require_app_entry_unless_onboarding_avatar_asset(
        media_asset=media_asset,
        current=current,
    )
    asset_state = _normalized_studio_media_state(media_asset.get("state"))
    failure_reason = None
    failure_timestamp = None
    if asset_state == "failed":
        failure_reason = (
            str(
                media_asset.get("failure_reason")
                or media_asset.get("error_message")
                or ""
            ).strip()
            or None
        )
        failure_timestamp = media_asset.get("failure_timestamp")
    return schemas.CanonicalMediaAssetStatusResponse(
        media_asset_id=media_asset_id,
        asset_state=asset_state,
        failure_reason=failure_reason,
        failure_timestamp=failure_timestamp,
    )


@media_pipeline_router.post(
    "/media-assets/{media_asset_id}/retry-processing",
    response_model=schemas.CanonicalMediaAssetStatusResponse,
)
async def canonical_retry_media_asset_processing(
    media_asset_id: UUID,
    current: AppEntryUser,
):
    media_asset_id_str = str(media_asset_id)
    await _authorize_canonical_media_upload_asset(
        media_asset_id=media_asset_id_str,
        current=current,
    )
    try:
        updated = await media_transcode_worker.retry_media_processing(
            media_asset_id_str
        )
    except media_assets_repo.MediaProcessingRetryNotAllowedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Media asset not found")

    return schemas.CanonicalMediaAssetStatusResponse(
        media_asset_id=media_asset_id,
        asset_state=_normalized_studio_media_state(updated.get("state")),
        failure_reason=(str(updated.get("failure_reason") or "").strip() or None),
        failure_timestamp=updated.get("failure_timestamp"),
    )


@media_pipeline_router.get(
    "/media-assets/{media_asset_id}/pipeline-status",
    response_model=schemas.CanonicalMediaPipelineStatusResponse,
)
async def canonical_read_media_asset_pipeline_status(
    media_asset_id: UUID,
    current: AppEntryUser,
):
    media_asset = await _authorize_canonical_media_upload_asset(
        media_asset_id=str(media_asset_id),
        current=current,
    )
    result = await media_pipeline_events_repo.get_media_pipeline_status(
        str(media_asset_id),
        media_asset=media_asset,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Media asset not found")
    return schemas.CanonicalMediaPipelineStatusResponse(**result)


@media_pipeline_router.post(
    "/lessons/{lesson_id}/media-placements",
    response_model=schemas.CanonicalLessonMediaPlacementResponse,
)
async def canonical_create_lesson_media_placement(
    lesson_id: UUID,
    payload: schemas.CanonicalLessonMediaPlacementCreate,
    current: TeacherEntryUser,
):
    lesson_id_str = str(lesson_id)
    request_started_at = time.monotonic()
    _media_latency_trace(
        "backend_placement_create_request_received",
        lesson_id=lesson_id_str,
        media_asset_id=str(payload.media_asset_id),
        upload_session_id=str(payload.media_asset_id),
    )
    await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id_str,
        current=current,
    )
    media_asset_id = str(payload.media_asset_id)
    media_asset = await _authorize_canonical_lesson_media_asset(
        media_asset_id=media_asset_id,
        current=current,
        expected_lesson_id=lesson_id_str,
    )
    asset_state = str(media_asset.get("state") or "").strip().lower()
    asset_media_type = str(media_asset.get("media_type") or "").strip().lower()
    if asset_state in {"pending_upload", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset cannot be placed from its current state",
        )
    if asset_state not in {"uploaded", "processing", "ready"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset has an unsupported lifecycle state",
        )
    if payload.display_orientation is not None and asset_media_type != "video":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="display_orientation is valid only for lesson video placements",
        )
    if await courses_repo.lesson_media_asset_is_linked(media_asset_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is already attached to lesson media",
        )

    create_kwargs: dict[str, Any] = {
        "lesson_id": lesson_id_str,
        "media_asset_id": media_asset_id,
    }
    if payload.display_orientation is not None:
        create_kwargs["display_orientation"] = payload.display_orientation
    row = await courses_repo.create_lesson_media(
        **create_kwargs,
    )
    _media_latency_trace(
        "backend_placement_creation_committed",
        lesson_id=lesson_id_str,
        media_asset_id=media_asset_id,
        lesson_media_id=str(row["lesson_media_id"]),
        upload_session_id=media_asset_id,
        media_type=str(row["media_type"]),
        asset_state=str(row["state"]),
        elapsed_ms=_media_latency_elapsed_ms(request_started_at),
    )
    return schemas.CanonicalLessonMediaPlacementResponse(
        lesson_media_id=UUID(str(row["lesson_media_id"])),
        lesson_id=lesson_id,
        media_asset_id=payload.media_asset_id,
        position=int(row["position"]),
        media_type=str(row["media_type"]),
        display_orientation=_lesson_video_display_orientation_from_row(row),
        asset_state=str(row["state"]),
    )


@media_pipeline_router.get(
    "/lessons/{lesson_id}/media-placements",
    response_model=schemas.StudioLessonMediaListResponse,
)
async def canonical_list_lesson_media_placements(
    lesson_id: UUID,
    current: TeacherEntryUser,
):
    lesson_id_str = str(lesson_id)
    await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id_str,
        current=current,
    )
    rows = await courses_repo.list_lesson_media_for_studio(lesson_id_str)
    return schemas.StudioLessonMediaListResponse(
        items=[
            await _studio_lesson_media_item_from_row(
                row=dict(row),
                user_id=str(current["id"]),
            )
            for row in rows
        ]
    )


@media_pipeline_router.get(
    "/media-placements/{lesson_media_id}",
    response_model=schemas.CanonicalMediaPlacementReadResponse,
)
async def canonical_get_lesson_media_placement(
    lesson_media_id: UUID,
    current: TeacherEntryUser,
):
    row = await courses_repo.get_lesson_media_by_id_for_studio(str(lesson_media_id))
    if not row:
        raise HTTPException(status_code=404, detail="Lesson media not found")
    lesson_id = str(row["lesson_id"])
    await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id,
        current=current,
    )
    media = await _compose_studio_media(
        lesson_media_id=str(lesson_media_id),
        media_asset_id=str(row.get("media_asset_id") or "").strip() or None,
        media_state=str(row.get("state") or "").strip(),
        user_id=str(current["id"]),
    )
    return schemas.CanonicalMediaPlacementReadResponse(
        lesson_media_id=lesson_media_id,
        lesson_id=UUID(lesson_id),
        media_asset_id=UUID(str(row["media_asset_id"])),
        position=int(row["position"]),
        media_type=str(row["media_type"]),
        display_orientation=_lesson_video_display_orientation_from_row(row),
        asset_state=str(row["state"]),
        media=media,
    )


@media_pipeline_router.patch(
    "/media-placements/{lesson_media_id}",
    response_model=schemas.CanonicalLessonMediaPlacementPatchResponse,
)
async def canonical_update_lesson_media_placement(
    lesson_media_id: UUID,
    payload: schemas.CanonicalLessonMediaPlacementPatch,
    current: TeacherEntryUser,
):
    row = await courses_repo.get_lesson_media_by_id_for_studio(str(lesson_media_id))
    if not row:
        raise HTTPException(status_code=404, detail="Lesson media not found")

    lesson_id = str(row["lesson_id"])
    await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id,
        current=current,
    )
    if str(row.get("media_type") or "").strip().lower() != "video":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="display_orientation is valid only for lesson video placements",
        )

    requested_orientation = _normalized_lesson_video_display_orientation(
        payload.display_orientation
    )
    current_orientation = _lesson_video_display_orientation_from_row(row)
    if current_orientation == requested_orientation:
        updated = dict(row)
        updated["orientation_changed"] = False
        updated["reprocess_triggered"] = False
    else:
        try:
            updated = await courses_repo.update_lesson_media_display_orientation_with_reprocess(
                lesson_media_id=str(lesson_media_id),
                display_orientation=requested_orientation,
            )
        except courses_repo.SharedVideoAssetOrientationConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "shared_video_asset_orientation_conflict",
                    "message": str(exc),
                },
            ) from exc
        except courses_repo.LessonVideoOrientationReprocessError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "lesson_video_orientation_reprocess_unavailable",
                    "message": str(exc),
                },
            ) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Lesson media not found")

    if updated.get("reprocess_triggered"):
        stale_hls_asset = updated.get("stale_hls_asset") or {}
        artifact_report = (
            await media_cleanup.delete_lesson_video_hls_playback_artifacts(
                stale_hls_asset
            )
        )
        await media_pipeline_events_repo.record_media_pipeline_event_safely(
            media_asset_id=str(updated["media_asset_id"]),
            event_type="retry_scheduled",
            pipeline_stage="retry_scheduled",
            asset_state="processing",
            attempt_number=0,
            next_retry_at=updated.get("next_retry_at"),
            emitted_by="api",
            severity="info",
            metadata={
                "reason": "lesson_video_display_orientation_changed",
                "lesson_media_id": str(lesson_media_id),
                "display_orientation": requested_orientation,
                "artifact_invalidation": {
                    "strategy": "delete_canonical_hls_prefix_and_playlist",
                    "deleted": len(artifact_report.get("deleted", [])),
                    "remaining": len(artifact_report.get("remaining", [])),
                },
            },
        )

    return schemas.CanonicalLessonMediaPlacementPatchResponse(
        lesson_media_id=lesson_media_id,
        lesson_id=UUID(str(updated["lesson_id"])),
        media_asset_id=UUID(str(updated["media_asset_id"])),
        position=int(updated["position"]),
        media_type="video",
        display_orientation=_normalized_lesson_video_display_orientation(
            updated.get("display_orientation")
        ),
        asset_state=str(updated["state"]),
    )


@media_pipeline_router.patch("/lessons/{lesson_id}/media-placements/reorder")
async def canonical_reorder_lesson_media_placements(
    lesson_id: UUID,
    payload: schemas.StudioLessonMediaReorder,
    current: TeacherEntryUser,
):
    await _require_canonical_lesson_media_authoring_context(
        lesson_id=str(lesson_id),
        current=current,
    )
    ordered_ids = [str(item) for item in payload.lesson_media_ids]
    if not ordered_ids:
        return {"ok": True}
    if len(set(ordered_ids)) != len(ordered_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Duplicate lesson media id in reorder payload",
        )
    try:
        await courses_repo.reorder_lesson_media(str(lesson_id), ordered_ids)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True}


@media_pipeline_router.delete("/media-placements/{lesson_media_id}")
async def canonical_delete_lesson_media_placement(
    lesson_media_id: UUID,
    current: TeacherEntryUser,
):
    row = await courses_repo.get_lesson_media_by_id_for_studio(str(lesson_media_id))
    if not row:
        raise HTTPException(status_code=404, detail="Lesson media not found")

    lesson_id = str(row["lesson_id"])
    await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id,
        current=current,
    )
    if await courses_service.lesson_content_references_lesson_media(
        lesson_id,
        str(lesson_media_id),
        str(current["id"]),
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lesson media is still referenced by lesson content",
        )
    asset_state = str(row.get("state") or "").strip().lower()
    if asset_state not in {"pending_upload", "uploaded", "failed"}:
        if asset_state == "processing":
            detail = "Media asset is still processing and cannot be deleted"
        elif asset_state == "ready":
            detail = "Ready media deletion is handled by media lifecycle cleanup"
        else:
            detail = "Media asset cannot be deleted from its current state"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )
    deleted = await courses_repo.delete_lesson_media(
        lesson_id,
        str(lesson_media_id),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Lesson media not found")
    await media_cleanup.request_lifecycle_evaluation(
        media_asset_ids=[str(deleted.get("media_asset_id") or "")],
        trigger_source="placement_delete",
        subject_type="lesson_media",
        subject_id=str(lesson_media_id),
    )
    return {"deleted": True}


@media_pipeline_router.delete(
    "/media-placements/{lesson_media_id}/delete-all",
    response_model=schemas.CanonicalLessonMediaDeleteAllResponse,
)
async def canonical_delete_lesson_media_placement_and_asset(
    lesson_media_id: UUID,
    current: TeacherEntryUser,
):
    row = await courses_repo.get_lesson_media_by_id_for_studio(str(lesson_media_id))
    if not row:
        raise HTTPException(status_code=404, detail="Lesson media not found")

    lesson_id = str(row["lesson_id"])
    course_id = await _require_canonical_lesson_media_authoring_context(
        lesson_id=lesson_id,
        current=current,
    )
    media_asset_id = str(row.get("media_asset_id") or "").strip()
    media_asset = await media_assets_repo.get_lesson_media_pipeline_asset(
        media_asset_id
    )
    if not media_asset:
        raise HTTPException(status_code=404, detail="Media asset not found")

    _, asset_lesson_id, asset_course_id = _canonical_lesson_media_asset_scope(
        media_asset
    )
    if asset_lesson_id != lesson_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different lesson",
        )
    if asset_course_id is not None and asset_course_id != course_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is bound to a different course",
        )

    if await courses_service.lesson_content_references_lesson_media(
        lesson_id,
        str(lesson_media_id),
        str(current["id"]),
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lesson media is still referenced by lesson content",
        )

    asset_state = (
        str(media_asset.get("state") or row.get("state") or "").strip().lower()
    )
    if asset_state == "processing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is still processing and cannot be deleted",
        )
    if asset_state not in {"pending_upload", "uploaded", "ready", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset cannot be deleted from its current state",
        )

    result = await media_cleanup.delete_lesson_media_placement_and_asset(
        lesson_id=lesson_id,
        lesson_media_id=str(lesson_media_id),
        media_asset_id=media_asset_id,
    )
    if result.get("deleted") is not True:
        reason = str(result.get("reason") or "").strip()
        if reason == "not_found":
            raise HTTPException(status_code=404, detail="Lesson media not found")
        if reason == "content_referenced":
            detail = "Lesson media is still referenced by lesson content"
        elif reason == "processing":
            detail = "Media asset is still processing and cannot be deleted"
        elif reason == "asset_referenced":
            detail = "Media asset is still referenced by another surface"
        else:
            detail = "Lesson media and asset cannot be deleted"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    storage_cleanup = result.get("storage_cleanup") or {}
    storage_deleted = list(storage_cleanup.get("deleted") or [])
    storage_remaining = list(storage_cleanup.get("remaining") or [])
    return schemas.CanonicalLessonMediaDeleteAllResponse(
        deleted=True,
        lesson_media_id=lesson_media_id,
        lesson_id=UUID(lesson_id),
        media_asset_id=UUID(media_asset_id),
        storage_targets_deleted=len(storage_deleted),
        storage_targets_remaining=len(storage_remaining),
    )


@media_pipeline_router.post(
    "/exercises/{exercise_id}/media-placements",
    response_model=schemas.CanonicalExerciseMediaPlacementResponse,
)
async def canonical_create_exercise_media_placement(
    exercise_id: UUID,
    payload: schemas.CanonicalExerciseMediaPlacementCreate,
    current: TeacherEntryUser,
):
    try:
        row = await courses_service.create_exercise_media_placement(
            str(exercise_id),
            media_asset_id=str(payload.media_asset_id),
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail == "Media asset not found" else 422
        raise HTTPException(status_code=status_code, detail=detail) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return schemas.CanonicalExerciseMediaPlacementResponse(
        exercise_media_id=UUID(str(row["exercise_media_id"])),
        exercise_id=UUID(str(row["exercise_id"])),
        position=int(row["position"]),
        media_type=str(row["media_type"]),
        asset_state=str(row["state"]),
    )


@media_pipeline_router.get(
    "/exercises/{exercise_id}/media-placements",
    response_model=schemas.StudioExerciseMediaListResponse,
)
async def canonical_list_exercise_media_placements(
    exercise_id: UUID,
    current: TeacherEntryUser,
):
    try:
        rows = await courses_service.list_studio_exercise_media(
            str(exercise_id),
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if rows is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return schemas.StudioExerciseMediaListResponse(
        items=[schemas.StudioExerciseMediaItem(**row) for row in rows]
    )


@media_pipeline_router.get(
    "/exercise-media-placements/{exercise_media_id}",
    response_model=schemas.CanonicalExerciseMediaPlacementReadResponse,
)
async def canonical_get_exercise_media_placement(
    exercise_media_id: UUID,
    current: TeacherEntryUser,
):
    try:
        row = await courses_service.read_exercise_media_placement(
            str(exercise_media_id),
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Exercise media not found")
    return schemas.CanonicalExerciseMediaPlacementReadResponse(
        exercise_media_id=UUID(str(row["exercise_media_id"])),
        exercise_id=UUID(str(row["exercise_id"])),
        position=int(row["position"]),
        media_type=str(row["media_type"]),
        asset_state=str(row["state"]),
        media=row.get("media"),
    )


@media_pipeline_router.patch("/exercises/{exercise_id}/media-placements/reorder")
async def canonical_reorder_exercise_media_placements(
    exercise_id: UUID,
    payload: schemas.StudioExerciseMediaReorderRequest,
    current: TeacherEntryUser,
):
    ordered_entries: list[schemas.StudioExerciseMediaReorderItem] = []
    seen_ids: set[str] = set()
    positions: set[int] = set()
    for item in payload.items:
        exercise_media_id = str(item.exercise_media_id).strip()
        if exercise_media_id in seen_ids:
            raise HTTPException(
                status_code=422,
                detail="Duplicate exercise media id in reorder payload",
            )
        if item.position in positions:
            raise HTTPException(
                status_code=422,
                detail="Duplicate exercise media position in reorder payload",
            )
        seen_ids.add(exercise_media_id)
        positions.add(item.position)
        ordered_entries.append(item)
    if positions and positions != set(range(1, len(positions) + 1)):
        raise HTTPException(
            status_code=422,
            detail="Exercise media positions must be contiguous starting at 1",
        )
    ordered_entries.sort(key=lambda entry: entry.position)
    try:
        rows = await courses_service.reorder_exercise_media_placements(
            str(exercise_id),
            [str(entry.exercise_media_id) for entry in ordered_entries],
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if rows is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return schemas.StudioExerciseMediaListResponse(
        items=[schemas.StudioExerciseMediaItem(**row) for row in rows]
    )


@media_pipeline_router.delete("/exercise-media-placements/{exercise_media_id}")
async def canonical_delete_exercise_media_placement(
    exercise_media_id: UUID,
    current: TeacherEntryUser,
):
    try:
        deleted = await courses_service.delete_exercise_media_placement(
            str(exercise_media_id),
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if deleted is None:
        raise HTTPException(status_code=404, detail="Exercise media not found")
    return {"deleted": True}


@lesson_media_router.get(
    "/{lesson_id}",
    include_in_schema=False,
)
async def studio_list_lesson_media(
    lesson_id: UUID,
    current: TeacherEntryUser,
):
    del lesson_id, current
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy lesson media listing endpoint removed from canonical runtime",
    )


@lesson_media_router.get(
    "/{lesson_id}/{lesson_media_id}/preview",
    response_model=schemas.StudioLessonMediaPreviewResponse,
)
async def studio_preview_lesson_media(
    lesson_id: UUID,
    lesson_media_id: UUID,
    current: TeacherEntryUser,
):
    user_id = str(current["id"])
    await _require_studio_lesson(str(lesson_id))
    row = await courses_repo.get_lesson_media_for_studio(
        str(lesson_id),
        str(lesson_media_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Lesson media not found")
    row_lesson_media_id = str(row.get("lesson_media_id") or "").strip()
    try:
        canonical_lesson_media_id = UUID(row_lesson_media_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical studio lesson media identity is unavailable",
        ) from exc
    if canonical_lesson_media_id != lesson_media_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical studio lesson media identity is unavailable",
        )
    row_lesson_id = str(row.get("lesson_id") or "").strip()
    row_media_asset_id = str(row.get("media_asset_id") or "").strip()
    try:
        canonical_lesson_id = UUID(row_lesson_id)
        canonical_media_asset_id = UUID(row_media_asset_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical studio lesson media identity is unavailable",
        ) from exc
    if canonical_lesson_id != lesson_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical studio lesson media identity is unavailable",
        )
    media_type = str(row.get("media_type") or "").strip().lower()
    media_state = _normalized_studio_media_state(row.get("state"))
    display_orientation = _lesson_video_display_orientation_from_row(row)
    if row.get("preview_ready") is not True:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Preview is not ready",
        )

    playback = await lesson_playback_service.resolve_lesson_media_playback(
        lesson_media_id=str(canonical_lesson_media_id),
        user_id=user_id,
    )
    resolved_url = str(playback.get("resolved_url") or "").strip()
    expires_at = playback.get("expires_at")
    if not resolved_url or not isinstance(expires_at, datetime):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Preview storage is unavailable",
        )
    return schemas.StudioLessonMediaPreviewResponse(
        lesson_media_id=canonical_lesson_media_id,
        lesson_id=canonical_lesson_id,
        media_asset_id=canonical_media_asset_id,
        media_type=media_type,
        asset_state=media_state,
        display_orientation=display_orientation,
        resolved_url=resolved_url,
        preview_url=resolved_url,
        expires_at=expires_at,
    )


@lesson_media_router.post("/previews", response_model=schemas.MediaPreviewBatchResponse)
async def studio_request_lesson_media_previews(
    payload: schemas.MediaPreviewBatchRequest,
    current: TeacherEntryUser,
):
    requested_ids: list[str] = []
    seen_ids: set[str] = set()
    preview_items: dict[str, schemas.MediaPreviewItem] = {}
    for lesson_media_id in payload.ids:
        requested_id = str(lesson_media_id)
        if requested_id in seen_ids:
            continue
        seen_ids.add(requested_id)
        requested_ids.append(requested_id)

    if not requested_ids:
        return schemas.MediaPreviewBatchResponse(items={})

    rows = await courses_repo.list_lesson_media_by_ids_for_studio(requested_ids)
    rows_by_id = {
        str(row["lesson_media_id"]): dict(row)
        for row in rows
        if row.get("lesson_media_id") is not None
    }

    for lesson_media_id in requested_ids:
        row = rows_by_id.get(lesson_media_id)
        if row is None:
            continue

        lesson_id_value = str(row.get("lesson_id") or "").strip()
        _, course_id = await courses_service.lesson_course_ids(lesson_id_value)
        if not course_id or not await models.is_course_owner(current["id"], course_id):
            preview_items[lesson_media_id] = _preview_failure_item(
                media_type=str(row.get("media_type") or "").strip().lower(),
                row=row,
                failure_reason="unavailable",
            )
            continue

        preview_items[lesson_media_id] = await _preview_item_from_row(
            lesson_media_id=lesson_media_id,
            row=row,
            user_id=str(current["id"]),
        )

    ordered_items = {
        lesson_media_id: preview_items[lesson_media_id]
        for lesson_media_id in requested_ids
        if lesson_media_id in preview_items
    }
    return schemas.MediaPreviewBatchResponse(items=ordered_items)


@router.get("/lessons/{lesson_id}/media", include_in_schema=False)
async def list_lesson_media(
    request: Request, lesson_id: UUID, current: TeacherEntryUser
):
    del request, lesson_id, current
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy lesson media listing endpoint removed from canonical runtime",
    )


@router.get(
    "/profile/media",
    response_model=schemas.TeacherProfileMediaListResponse,
)
async def studio_profile_media(current: TeacherEntryUser):
    teacher_id = str(current["id"])
    rows = await profile_media_repo.list_teacher_profile_media(teacher_id)
    return schemas.TeacherProfileMediaListResponse(
        items=[await profile_media_item_from_row(row) for row in rows],
    )


@router.post(
    "/profile/media",
    response_model=schemas.TeacherProfileMediaItem,
    status_code=201,
)
async def studio_create_profile_media(
    payload: schemas.TeacherProfileMediaCreate,
    current: TeacherEntryUser,
):
    row = await profile_media_repo.create_teacher_profile_media(
        teacher_id=str(current["id"]),
        media_asset_id=str(payload.media_asset_id),
        visibility=payload.visibility.value,
    )
    if not row:
        raise HTTPException(
            status_code=400, detail="Failed to create profile media item"
        )
    return await profile_media_item_from_row(row)


@router.patch(
    "/profile/media/{item_id}",
    response_model=schemas.TeacherProfileMediaItem,
)
async def studio_update_profile_media(
    item_id: UUID,
    payload: schemas.TeacherProfileMediaUpdate,
    current: TeacherEntryUser,
):
    fields: Dict[str, Any] = {}
    if payload.media_asset_id is not None:
        fields["media_asset_id"] = str(payload.media_asset_id)
    if payload.visibility is not None:
        fields["visibility"] = payload.visibility.value

    row = await profile_media_repo.update_teacher_profile_media(
        item_id=str(item_id),
        teacher_id=str(current["id"]),
        fields=fields,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Profile media item not found")
    return await profile_media_item_from_row(row)


@router.delete("/profile/media/{item_id}", status_code=204)
async def studio_delete_profile_media(item_id: UUID, current: TeacherEntryUser):
    existing = await profile_media_repo.get_teacher_profile_media(
        item_id=str(item_id),
        teacher_id=str(current["id"]),
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Profile media item not found")
    deleted = await profile_media_repo.delete_teacher_profile_media(
        item_id=str(item_id),
        teacher_id=str(current["id"]),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Profile media item not found")
    media_asset_id = str(existing.get("media_asset_id") or "").strip()
    if media_asset_id:
        await media_cleanup.request_lifecycle_evaluation(
            media_asset_ids=[media_asset_id],
            trigger_source="profile_media_delete",
            subject_type="profile_media",
            subject_id=str(item_id),
        )
    return Response(status_code=204)


@router.get(
    "/home-player/library",
    response_model=schemas.HomePlayerLibraryResponse,
)
async def studio_home_player_library(current: TeacherEntryUser):
    payload = await studio_home_player_library_repo.get_home_player_library(
        teacher_id=str(current["id"]),
    )
    text_bundle = studio_home_player_text_catalog.build_studio_home_player_text_bundle()
    return schemas.HomePlayerLibraryResponse(
        uploads=[
            schemas.HomePlayerLibraryUploadItem(**item) for item in payload["uploads"]
        ],
        course_links=[
            schemas.HomePlayerLibraryCourseLinkItem(**item)
            for item in payload["course_links"]
        ],
        course_media=[
            schemas.HomePlayerLibraryCourseMediaItem(**item)
            for item in payload["course_media"]
        ],
        text_bundle={
            text_id: schemas.HomePlayerCatalogTextValue(**entry)
            for text_id, entry in text_bundle.items()
        },
    )


@router.post(
    "/home-player/uploads",
    response_model=schemas.HomePlayerUploadItem,
    status_code=status.HTTP_201_CREATED,
)
async def studio_create_home_player_upload(
    payload: schemas.HomePlayerUploadCreate,
    current: TeacherEntryUser,
):
    teacher_id = str(current["id"])
    normalized_title = (payload.title or "").strip()
    if not normalized_title:
        raise HTTPException(status_code=422, detail="title is required")
    await _authorize_studio_home_player_upload_asset(
        media_asset_id=str(payload.media_asset_id),
        current=current,
    )

    created = await home_audio_sources_repo.create_home_player_upload(
        teacher_id=teacher_id,
        media_asset_id=str(payload.media_asset_id),
        title=normalized_title,
        active=bool(payload.active),
    )
    if not created:
        raise HTTPException(status_code=400, detail="Failed to create upload")
    return schemas.HomePlayerUploadItem(**created)


@router.patch(
    "/home-player/uploads/{upload_id}",
    response_model=schemas.HomePlayerUploadItem,
)
async def studio_update_home_player_upload(
    upload_id: UUID,
    payload: schemas.HomePlayerUploadUpdate,
    current: TeacherEntryUser,
):
    if payload.title is not None and not payload.title.strip():
        raise HTTPException(status_code=422, detail="title cannot be empty")
    fields: dict[str, Any] = {}
    if payload.title is not None:
        fields["title"] = payload.title
    if payload.active is not None:
        fields["active"] = payload.active
    row = await home_audio_sources_repo.update_home_player_upload(
        upload_id=str(upload_id),
        teacher_id=str(current["id"]),
        fields=fields,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Home upload not found")
    return schemas.HomePlayerUploadItem(**row)


@router.delete(
    "/home-player/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def studio_delete_home_player_upload(upload_id: UUID, current: TeacherEntryUser):
    deleted = await home_audio_sources_repo.delete_home_player_upload(
        upload_id=str(upload_id),
        teacher_id=str(current["id"]),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Home upload not found")
    media_asset_id = deleted.get("media_asset_id")
    if media_asset_id:
        await media_cleanup.request_lifecycle_evaluation(
            media_asset_ids=[str(media_asset_id)],
            trigger_source="home_player_upload_delete",
            subject_type="home_player_upload",
            subject_id=str(upload_id),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/home-player/course-links",
    response_model=schemas.HomePlayerCourseLinkItem,
    status_code=status.HTTP_201_CREATED,
)
async def studio_create_home_player_course_link(
    payload: schemas.HomePlayerCourseLinkCreate,
    current: TeacherEntryUser,
):
    teacher_id = str(current["id"])
    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="title is required")

    resolved = await home_audio_sources_repo.resolve_lesson_media_course_owner(
        str(payload.lesson_media_id),
    )
    if not resolved:
        raise HTTPException(status_code=404, detail="Lesson media not found")
    if str(resolved.get("teacher_id")) != teacher_id:
        raise HTTPException(status_code=403, detail="Not course owner")
    if str(resolved.get("media_type") or "").strip().lower() != "audio":
        raise HTTPException(status_code=422, detail="Only audio can be linked")
    if str(resolved.get("media_purpose") or "").strip().lower() != "lesson_media":
        raise HTTPException(status_code=422, detail="Invalid media purpose")

    row = await home_audio_sources_repo.upsert_home_player_course_link(
        teacher_id=teacher_id,
        lesson_media_id=str(payload.lesson_media_id),
        title=title,
        enabled=bool(payload.enabled),
    )
    if not row:
        raise HTTPException(status_code=400, detail="Failed to create course link")
    return schemas.HomePlayerCourseLinkItem(**row)


@router.patch(
    "/home-player/course-links/{link_id}",
    response_model=schemas.HomePlayerCourseLinkItem,
)
async def studio_update_home_player_course_link(
    link_id: UUID,
    payload: schemas.HomePlayerCourseLinkUpdate,
    current: TeacherEntryUser,
):
    if payload.title is not None and not payload.title.strip():
        raise HTTPException(status_code=422, detail="title cannot be empty")

    fields: dict[str, Any] = {}
    if payload.enabled is not None:
        fields["enabled"] = payload.enabled
    if payload.title is not None:
        fields["title"] = payload.title

    row = await home_audio_sources_repo.update_home_player_course_link(
        link_id=str(link_id),
        teacher_id=str(current["id"]),
        fields=fields,
    )
    if not row:
        raise HTTPException(status_code=404, detail="Course link not found")
    return schemas.HomePlayerCourseLinkItem(**row)


@router.delete(
    "/home-player/course-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def studio_delete_home_player_course_link(
    link_id: UUID, current: TeacherEntryUser
):
    deleted = await home_audio_sources_repo.delete_home_player_course_link(
        link_id=str(link_id),
        teacher_id=str(current["id"]),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Course link not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _ensure_host_access(seminar: Dict[str, Any], user_id: str) -> None:
    if str(seminar["host_id"]) != user_id:
        seminar_id = seminar.get("id")
        _log_seminar_host_denied(
            user_id,
            str(seminar_id) if seminar_id else None,
        )
        raise HTTPException(status_code=403, detail="Not seminar host")


@router.get("/seminars", response_model=schemas.SeminarListResponse)
async def studio_list_seminars(current: TeacherEntryUser):
    del current
    _raise_v2_feature_disabled("Studio seminars")


@router.post("/seminars", response_model=schemas.SeminarResponse)
async def studio_create_seminar(
    payload: schemas.SeminarCreateRequest,
    current: TeacherEntryUser,
):
    del payload, current
    _raise_v2_feature_disabled("Studio seminars")


@router.get("/seminars/{seminar_id}", response_model=schemas.SeminarDetailResponse)
async def studio_get_seminar(seminar_id: UUID, current: TeacherEntryUser):
    del seminar_id, current
    _raise_v2_feature_disabled("Studio seminars")


@router.post(
    "/seminars/{seminar_id}/attendees",
    response_model=schemas.SeminarRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def studio_grant_seminar_access(
    seminar_id: UUID,
    payload: schemas.SeminarAttendeeGrantRequest,
    current: TeacherEntryUser,
):
    del seminar_id, payload, current
    _raise_v2_feature_disabled("Studio seminars")


@router.delete(
    "/seminars/{seminar_id}/attendees/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def studio_revoke_seminar_access(
    seminar_id: UUID,
    user_id: UUID,
    current: TeacherEntryUser,
):
    del seminar_id, user_id, current
    _raise_v2_feature_disabled("Studio seminars")


@router.patch("/seminars/{seminar_id}", response_model=schemas.SeminarResponse)
async def studio_update_seminar(
    seminar_id: UUID,
    payload: schemas.SeminarUpdateRequest,
    current: TeacherEntryUser,
):
    del seminar_id, payload, current
    _raise_v2_feature_disabled("Studio seminars")


@router.post("/seminars/{seminar_id}/publish", response_model=schemas.SeminarResponse)
async def studio_publish_seminar(seminar_id: UUID, current: TeacherEntryUser):
    del seminar_id, current
    _raise_v2_feature_disabled("Studio seminars")


@router.post("/seminars/{seminar_id}/cancel", response_model=schemas.SeminarResponse)
async def studio_cancel_seminar(seminar_id: UUID, current: TeacherEntryUser):
    del seminar_id, current
    _raise_v2_feature_disabled("Studio seminars")


@router.post(
    "/seminars/{seminar_id}/sessions/start",
    response_model=schemas.SeminarSessionStartResponse,
)
async def studio_start_seminar_session(
    seminar_id: UUID,
    payload: schemas.SeminarSessionStartRequest,
    current: TeacherEntryUser,
):
    del seminar_id, payload, current
    _raise_v2_feature_disabled("Studio seminars")


@router.post(
    "/seminars/{seminar_id}/sessions/{session_id}/end",
    response_model=schemas.SeminarSessionResponse,
)
async def studio_end_seminar_session(
    seminar_id: UUID,
    session_id: UUID,
    current: TeacherEntryUser,
    payload: schemas.SeminarSessionEndRequest | None = None,
):
    del seminar_id, session_id, current, payload
    _raise_v2_feature_disabled("Studio seminars")


@router.post(
    "/seminars/{seminar_id}/recordings/reserve",
    response_model=schemas.SeminarRecordingResponse,
)
async def studio_reserve_recording(
    seminar_id: UUID,
    payload: schemas.SeminarRecordingReserveRequest,
    current: TeacherEntryUser,
):
    del seminar_id, payload, current
    _raise_v2_feature_disabled("Studio seminars")


@course_lesson_router.get("/courses", response_model=schemas.StudioCourseListResponse)
async def studio_courses(current: TeacherEntryUser):
    rows = list(
        await courses_service.list_studio_courses(teacher_id=str(current["id"]))
    )
    return _studio_course_list_response(rows)


@course_lesson_router.get(
    "/courses/{course_id}", response_model=schemas.StudioCourseDetail
)
async def course_meta(course_id: str, current: TeacherEntryUser):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    row = await courses_service.fetch_studio_course(course_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return _studio_course_detail_response(row)


@course_lesson_router.get(
    "/courses/{course_id}/public",
    response_model=schemas.StudioCoursePublicContent,
)
async def course_public_content(course_id: str, current: TeacherEntryUser):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    public_content = await courses_service.fetch_course_public_content(course_id)
    return schemas.StudioCoursePublicContent(**public_content)


@course_lesson_router.post(
    "/courses/{course_id}/public",
    response_model=schemas.StudioCoursePublicContent,
)
async def upsert_course_public_content(
    course_id: str,
    payload: schemas.StudioCoursePublicContentUpsert,
    current: TeacherEntryUser,
):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    dependency_plan = None
    current_public_content = await courses_service.fetch_course_public_content(
        course_id
    )
    if _package_input_text(
        current_public_content.get("description")
    ) != _package_input_text(payload.description):
        dependency_plan = await _require_special_offer_course_dependency_confirmation(
            course_id=course_id,
            mutation_kind="course_public_description_change",
            confirmation_hash=payload.special_offer_dependency_confirmation_hash,
            mutation_fingerprint={
                "description": _package_input_text(payload.description)
            },
        )
    public_content = await courses_service.upsert_course_public_content(
        course_id,
        description=payload.description,
    )
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return schemas.StudioCoursePublicContent(**public_content)


@course_lesson_router.post(
    "/courses/{course_id}/publish",
    response_model=schemas.StudioCoursePublishResult,
)
async def publish_course(
    course_id: str,
    request: Request,
    current: TeacherEntryUser,
):
    request_id = _studio_publish_request_id(request)
    teacher_id = str(current["id"])
    _course_publish_started_log(
        course_id=course_id,
        teacher_id=teacher_id,
        request_id=request_id,
    )
    try:
        outcome = await courses_service.publish_course_authority(
            course_id,
            teacher_id=teacher_id,
            request_id=request_id,
        )
    except courses_service.CoursePublishFailure as exc:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase=exc.phase,
            error_code=exc.error_code,
            message=exc.detail,
            status_code=exc.status_code,
        )
    except PermissionError as exc:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="permission_failed",
            error_code="course_publish_permission_failed",
            message=str(exc),
            status_code=status.HTTP_403_FORBIDDEN,
        )
    except ValueError as exc:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="validation_failed",
            error_code="course_publish_validation_failed",
            message=str(exc),
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    except RuntimeError:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="failed",
            error_code="course_publish_failed",
            message="Kunde inte publicera kursen",
            status_code=status.HTTP_502_BAD_GATEWAY,
        )
    if not outcome:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="not_found",
            error_code="course_publish_not_found",
            message="Kursen hittades inte",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    result = courses_service.build_course_publish_result(
        outcome,
        course_id=course_id,
        request_id=request_id,
    )
    _course_publish_response_ready_log(
        course_id=course_id,
        teacher_id=teacher_id,
        request_id=request_id,
        phase=str(result["phase"]),
        status_value=str(result["status"]),
    )
    return result


@course_lesson_router.post(
    "/courses/{course_id}/set-draft",
    response_model=schemas.StudioCourseSetDraftResult,
)
async def set_course_draft(
    course_id: str,
    request: Request,
    current: TeacherEntryUser,
):
    request_id = _studio_publish_request_id(request)
    teacher_id = str(current["id"])
    _course_set_draft_started_log(
        course_id=course_id,
        teacher_id=teacher_id,
        request_id=request_id,
    )
    try:
        result = await courses_service.set_intro_course_to_draft_authority(
            course_id,
            teacher_id=teacher_id,
            request_id=request_id,
        )
    except courses_service.CourseSetDraftFailure as exc:
        return _course_set_draft_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase=exc.phase,
            error_code=exc.error_code,
            message=exc.detail,
            status_code=exc.status_code,
        )
    except PermissionError as exc:
        return _course_set_draft_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="permission_failed",
            error_code="course_set_draft_permission_failed",
            message=str(exc),
            status_code=status.HTTP_403_FORBIDDEN,
        )
    except ValueError as exc:
        return _course_set_draft_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="validation_failed",
            error_code="course_set_draft_validation_failed",
            message=str(exc),
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    except RuntimeError:
        return _course_set_draft_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="failed",
            error_code="course_set_draft_failed",
            message="Kunde inte sätta kursen som utkast",
            status_code=status.HTTP_502_BAD_GATEWAY,
        )
    except Exception:
        logger.exception(
            "COURSE_SET_DRAFT_UNHANDLED course_id=%s phase=failed",
            course_id,
            extra={
                "event": "COURSE_SET_DRAFT_UNHANDLED",
                "operation": "course_set_draft",
                "course_id": course_id,
                "teacher_id": teacher_id,
                "request_id": request_id,
                "phase": "failed",
            },
        )
        return _course_set_draft_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="failed",
            error_code="course_set_draft_failed",
            message="Kunde inte sätta kursen som utkast",
            status_code=status.HTTP_502_BAD_GATEWAY,
        )
    if not result:
        return _course_set_draft_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="not_found",
            error_code="course_set_draft_not_found",
            message="Kursen hittades inte",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    _course_set_draft_response_ready_log(
        course_id=course_id,
        teacher_id=teacher_id,
        request_id=request_id,
        phase=result.phase,
        notification_count=result.notification_count,
    )
    return result


@course_lesson_router.get(
    "/courses/{course_id}/publish-status",
    response_model=schemas.StudioCoursePublishResult,
)
async def course_publish_status(
    course_id: str,
    request: Request,
    current: TeacherEntryUser,
):
    request_id = _studio_publish_request_id(request)
    teacher_id = str(current["id"])
    try:
        outcome = await courses_service.read_course_publish_status(
            course_id,
            teacher_id=teacher_id,
            request_id=request_id,
        )
    except PermissionError as exc:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="permission_failed",
            error_code="course_publish_status_permission_failed",
            message=str(exc),
            status_code=status.HTTP_403_FORBIDDEN,
        )
    except ValueError as exc:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="validation_failed",
            error_code="course_publish_status_validation_failed",
            message=str(exc),
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    if not outcome:
        return _course_publish_error_response(
            course_id=course_id,
            teacher_id=teacher_id,
            request_id=request_id,
            phase="not_found",
            error_code="course_publish_status_not_found",
            message="Kursen hittades inte",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    result = courses_service.build_course_publish_result(
        outcome,
        course_id=course_id,
        request_id=request_id,
    )
    _course_publish_response_ready_log(
        course_id=course_id,
        teacher_id=teacher_id,
        request_id=request_id,
        phase=str(result["phase"]),
        status_value=str(result["status"]),
    )
    return result


@course_lesson_router.get(
    "/course-families",
    response_model=schemas.CourseFamilyListResponse,
)
async def list_course_families(current: TeacherEntryUser):
    rows = await courses_service.list_course_families(teacher_id=str(current["id"]))
    return {"items": rows}


@course_lesson_router.get(
    "/course-family-operational-index",
    response_model=schemas.TeacherCourseFamilyOperationalIndexResponse,
)
async def teacher_course_family_operational_index(
    request: Request,
    response: Response,
    current: TeacherEntryUser,
):
    projection = await (
        teacher_course_family_operational_index_service
        .read_teacher_course_family_operational_index(teacher_id=str(current["id"]))
    )
    request.state.teacher_course_family_index_serialization_started = True
    request.state.teacher_course_family_index_serialization_started_at = (
        teacher_course_family_operational_index_observability.start_boundary(
            "response_serialization_started",
            "response_serialization",
            request=request,
        )
    )
    payload_size_bytes = len(
        JSONResponse(content=jsonable_encoder(projection)).body
    )
    response.headers[PAYLOAD_BYTES_HEADER] = str(payload_size_bytes)
    return projection


@course_lesson_router.post(
    "/course-families",
    response_model=schemas.CourseFamily,
    status_code=status.HTTP_201_CREATED,
)
async def create_course_family(
    payload: schemas.StudioCourseFamilyCreate,
    current: TeacherEntryUser,
):
    try:
        return await courses_service.create_course_family(
            name=payload.name,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@course_lesson_router.patch(
    "/course-families/{course_family_id}",
    response_model=schemas.CourseFamily,
)
async def rename_course_family(
    course_family_id: str,
    payload: schemas.StudioCourseFamilyUpdate,
    current: TeacherEntryUser,
):
    dependency_plan = None
    existing_family = await courses_repo.get_course_family(course_family_id)
    if (
        existing_family is not None
        and str(existing_family.get("teacher_id")) == str(current["id"])
        and _package_input_text(existing_family.get("name"))
        != _package_input_text(payload.name)
    ):
        family_course_ids = (
            await special_offer_course_dependency_guard.course_ids_for_family(
                course_family_id=course_family_id,
                teacher_id=str(current["id"]),
            )
        )
        if family_course_ids:
            dependency_plan = await _require_special_offer_courses_dependency_confirmation(
                course_ids=family_course_ids,
                mutation_kind="course_family_name_change",
                confirmation_hash=payload.special_offer_dependency_confirmation_hash,
                mutation_fingerprint={"name": _package_input_text(payload.name)},
            )
    try:
        row = await courses_service.rename_course_family(
            course_family_id,
            name=payload.name,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Course family not found")
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return row


@course_lesson_router.delete("/course-families/{course_family_id}")
async def delete_course_family(course_family_id: str, current: TeacherEntryUser):
    try:
        deleted = await courses_service.delete_course_family(
            course_family_id,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Course family not found")
    return {"deleted": True}


@course_lesson_router.patch(
    "/courses/{course_id}",
    response_model=schemas.StudioCourseDetail,
)
async def update_course(
    course_id: str,
    payload: schemas.StudioCourseUpdate,
    current: TeacherEntryUser,
):
    course = await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    patch = payload.model_dump(exclude_unset=True)
    confirmation_hash = patch.pop("special_offer_dependency_confirmation_hash", None)
    dependency_plan = None
    if "title" in patch and _package_input_text(
        course.get("title")
    ) != _package_input_text(patch.get("title")):
        dependency_plan = await _require_special_offer_course_dependency_confirmation(
            course_id=course_id,
            mutation_kind="course_title_change",
            confirmation_hash=confirmation_hash,
            mutation_fingerprint={"title": _package_input_text(patch.get("title"))},
        )
    try:
        row = await courses_service.update_course(
            course_id,
            patch,
            teacher_id=str(current["id"]),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail="Course not found")
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    detail = await courses_service.fetch_studio_course(course_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return _studio_course_detail_response(detail)


@course_lesson_router.put(
    "/courses/{course_id}/drip-authoring",
    response_model=schemas.StudioCourseDetail,
    responses={409: {"model": schemas.StudioCourseScheduleLockError}},
)
async def update_course_drip_authoring(
    course_id: str,
    payload: schemas.StudioCourseDripAuthoringPut,
    current: TeacherEntryUser,
):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    try:
        row = await courses_service.set_studio_course_drip_authoring(
            course_id,
            payload.model_dump(),
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError:
        return _studio_course_schedule_locked_response(course_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return _studio_course_detail_response(row)


@course_lesson_router.post(
    "/courses/{course_id}/reorder",
    response_model=schemas.StudioCourseDetail,
)
async def reorder_course_within_family(
    course_id: str,
    payload: schemas.StudioCourseFamilyReorder,
    current: TeacherEntryUser,
):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    try:
        row = await courses_service.reorder_course_within_family(
            course_id,
            group_position=payload.group_position,
            teacher_id=str(current["id"]),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail="Course not found")
    detail = await courses_service.fetch_studio_course(course_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return _studio_course_detail_response(detail)


@course_lesson_router.delete("/courses/{course_id}")
async def delete_course(course_id: str, current: TeacherEntryUser):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    try:
        deleted = await courses_service.delete_course(
            course_id=course_id,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioDestructiveDeleteBlockedError as exc:
        return _studio_destructive_delete_blocked_response(exc)
    if not deleted:
        raise HTTPException(status_code=404, detail="Course not found")
    return {"deleted": True}


@course_lesson_router.get(
    "/courses/{course_id}/lessons",
    response_model=schemas.StudioLessonListResponse,
)
async def course_lessons(course_id: str, current: TeacherEntryUser):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    lessons = await courses_service.list_studio_course_lessons(course_id)
    return schemas.StudioLessonListResponse(
        items=[schemas.StudioLesson(**lesson) for lesson in lessons]
    )


@course_lesson_router.post(
    "/courses/{course_id}/lessons",
    response_model=schemas.StudioLessonStructure,
)
async def create_lesson_structure(
    course_id: str,
    payload: schemas.StudioLessonStructureCreate,
    current: TeacherEntryUser,
):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )
    dependency_plan = await _require_special_offer_course_dependency_confirmation(
        course_id=course_id,
        mutation_kind="lesson_create",
        confirmation_hash=payload.special_offer_dependency_confirmation_hash,
        mutation_fingerprint={
            "lesson_title": _package_input_text(payload.lesson_title),
            "position": payload.position,
        },
    )
    try:
        row = await courses_service.create_lesson_structure(
            course_id=course_id,
            lesson_title=payload.lesson_title,
            position=payload.position,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError:
        return _studio_course_schedule_locked_response(course_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=400, detail="Failed to create lesson structure")
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return schemas.StudioLessonStructure(**row)


@course_lesson_router.patch("/courses/{course_id}/lessons/reorder")
async def reorder_course_lessons(
    course_id: str,
    payload: schemas.LessonReorder,
    current: TeacherEntryUser,
):
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        str(current["id"]),
    )

    requested = payload.lessons
    if not requested:
        return {"ok": True}

    positions: set[int] = set()
    ordered_entries: list[schemas.LessonReorderItem] = []
    seen_ids: set[str] = set()
    for item in requested:
        lesson_id = item.id.strip()
        if not lesson_id:
            raise HTTPException(status_code=422, detail="Lesson id cannot be empty")
        if lesson_id in seen_ids:
            raise HTTPException(
                status_code=422, detail="Duplicate lesson id in reorder payload"
            )
        if item.position in positions:
            raise HTTPException(
                status_code=422, detail="Duplicate lesson position in reorder payload"
            )
        seen_ids.add(lesson_id)
        positions.add(item.position)
        ordered_entries.append(
            schemas.LessonReorderItem(id=lesson_id, position=item.position)
        )

    existing = await courses_service.list_studio_course_lessons(course_id)
    existing_ids = {
        str(row.get("id")).strip()
        for row in existing
        if row.get("id") is not None and str(row.get("id")).strip()
    }
    if seen_ids != existing_ids:
        raise HTTPException(
            status_code=422,
            detail="Reorder payload must include every lesson in the course exactly once",
        )

    ordered_entries.sort(key=lambda entry: entry.position)
    ordered_lesson_ids = [entry.id for entry in ordered_entries]
    current_ordered_lesson_ids = [
        str(row.get("id"))
        for row in sorted(
            existing,
            key=lambda row: (int(row.get("position") or 0), str(row.get("id") or "")),
        )
    ]
    dependency_plan = None
    if ordered_lesson_ids != current_ordered_lesson_ids:
        dependency_plan = await _require_special_offer_course_dependency_confirmation(
            course_id=course_id,
            mutation_kind="lesson_reorder",
            confirmation_hash=payload.special_offer_dependency_confirmation_hash,
            mutation_fingerprint={"ordered_lesson_ids": ordered_lesson_ids},
        )
    try:
        await courses_service.reorder_lessons(
            course_id=course_id,
            ordered_lesson_ids=ordered_lesson_ids,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError:
        return _studio_course_schedule_locked_response(course_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return {"ok": True}


@course_lesson_router.patch(
    "/lessons/{lesson_id}/structure",
    response_model=schemas.StudioLessonStructure,
)
async def update_lesson_structure(
    lesson_id: str,
    payload: schemas.StudioLessonStructureUpdate,
    current: TeacherEntryUser,
):
    lesson = await studio_authority.get_lesson_for_teacher_or_404(
        lesson_id,
        str(current["id"]),
    )
    patch = payload.model_dump(exclude_unset=True)
    confirmation_hash = patch.pop("special_offer_dependency_confirmation_hash", None)
    title_changes = "lesson_title" in patch and _package_input_text(
        lesson.get("lesson_title")
    ) != _package_input_text(patch.get("lesson_title"))
    position_changes = False
    if "position" in patch:
        try:
            position_changes = int(lesson.get("position") or 0) != int(
                patch.get("position") or 0
            )
        except (TypeError, ValueError):
            position_changes = True
    dependency_plan = None
    if title_changes or position_changes:
        dependency_plan = await _require_special_offer_course_dependency_confirmation(
            course_id=str(lesson["course_id"]),
            mutation_kind=(
                "lesson_title_change" if title_changes else "lesson_reorder"
            ),
            confirmation_hash=confirmation_hash,
            mutation_fingerprint={
                "lesson_id": lesson_id,
                "lesson_title": _package_input_text(patch.get("lesson_title"))
                if "lesson_title" in patch
                else _package_input_text(lesson.get("lesson_title")),
                "position": patch.get("position", lesson.get("position")),
            },
        )
    try:
        row = await courses_service.update_lesson_structure(
            lesson_id,
            patch,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError as exc:
        return _studio_course_schedule_locked_response(exc.course_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail="Lesson not found")
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return schemas.StudioLessonStructure(**row)


@course_lesson_router.get(
    "/lessons/{lesson_id}/content",
    response_model=schemas.StudioLessonContentRead,
)
async def read_lesson_content(
    lesson_id: str,
    response: Response,
    current: TeacherEntryUser,
):
    try:
        result = await courses_service.read_studio_lesson_content(
            lesson_id,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    response.headers["ETag"] = str(result["etag"])
    return schemas.StudioLessonContentRead(**result["body"])


@course_lesson_router.patch(
    "/lessons/{lesson_id}/content",
    response_model=schemas.StudioLessonContent,
)
async def update_lesson_content(
    lesson_id: str,
    payload: schemas.StudioLessonContentUpdate,
    request: Request,
    response: Response,
    current: TeacherEntryUser,
):
    try:
        row = await courses_service.update_lesson_content(
            lesson_id,
            content_document=payload.content_document,
            if_match=request.headers.get("if-match"),
            teacher_id=str(current["id"]),
        )
    except courses_service.LessonContentPreconditionRequired as exc:
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail=str(exc),
        ) from exc
    except courses_service.LessonContentPreconditionFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_412_PRECONDITION_FAILED,
            detail=str(exc),
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail="Lesson not found")
    response.headers["ETag"] = str(row["etag"])
    return schemas.StudioLessonContent(**row["body"])


@course_lesson_router.get(
    "/lessons/{lesson_id}/exercises",
    response_model=schemas.StudioLessonExerciseListResponse,
)
async def list_lesson_exercises(lesson_id: str, current: TeacherEntryUser):
    try:
        rows = await courses_service.list_studio_lesson_exercises(
            lesson_id,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if rows is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return schemas.StudioLessonExerciseListResponse(
        items=[schemas.StudioLessonExercise(**row) for row in rows]
    )


@course_lesson_router.post(
    "/lessons/{lesson_id}/exercises",
    response_model=schemas.StudioLessonExercise,
)
async def create_lesson_exercise(
    lesson_id: str,
    payload: schemas.StudioLessonExerciseCreate,
    current: TeacherEntryUser,
):
    try:
        row = await courses_service.create_lesson_exercise_structure(
            lesson_id,
            exercise_title=payload.exercise_title,
            requested_position=payload.position,
            unlock_offset_days=payload.unlock_offset_days,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError as exc:
        return _studio_course_schedule_locked_response(exc.course_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return schemas.StudioLessonExercise(**row)


@course_lesson_router.patch(
    "/exercises/{exercise_id}/structure",
    response_model=schemas.StudioLessonExercise,
)
async def update_lesson_exercise_structure(
    exercise_id: str,
    payload: schemas.StudioLessonExerciseStructurePatch,
    current: TeacherEntryUser,
):
    patch = payload.model_dump(exclude_unset=True)
    try:
        row = await courses_service.update_lesson_exercise_structure(
            exercise_id,
            patch,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return schemas.StudioLessonExercise(**row)


@course_lesson_router.patch(
    "/exercises/{exercise_id}/timing",
    response_model=schemas.StudioLessonExercise,
)
async def update_lesson_exercise_timing(
    exercise_id: str,
    payload: schemas.StudioLessonExerciseTimingPatch,
    current: TeacherEntryUser,
):
    try:
        row = await courses_service.update_lesson_exercise_timing(
            exercise_id,
            unlock_offset_days=payload.unlock_offset_days,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError as exc:
        return _studio_course_schedule_locked_response(exc.course_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return schemas.StudioLessonExercise(**row)


@course_lesson_router.patch(
    "/lessons/{lesson_id}/exercises/reorder",
    response_model=schemas.StudioLessonExerciseListResponse,
)
async def reorder_lesson_exercises(
    lesson_id: str,
    payload: schemas.StudioLessonExerciseReorderRequest,
    current: TeacherEntryUser,
):
    requested = payload.items
    positions: set[int] = set()
    ordered_entries: list[schemas.StudioLessonExerciseReorderItem] = []
    seen_ids: set[str] = set()
    for item in requested:
        exercise_id = item.id.strip()
        if not exercise_id:
            raise HTTPException(status_code=422, detail="Exercise id cannot be empty")
        if exercise_id in seen_ids:
            raise HTTPException(
                status_code=422,
                detail="Duplicate exercise id in reorder payload",
            )
        if item.position in positions:
            raise HTTPException(
                status_code=422,
                detail="Duplicate exercise position in reorder payload",
            )
        seen_ids.add(exercise_id)
        positions.add(item.position)
        ordered_entries.append(
            schemas.StudioLessonExerciseReorderItem(
                id=exercise_id,
                position=item.position,
            )
        )

    if positions and positions != set(range(1, len(positions) + 1)):
        raise HTTPException(
            status_code=422,
            detail="Exercise positions must be contiguous starting at 1",
        )

    ordered_entries.sort(key=lambda entry: entry.position)
    ordered_exercise_ids = [entry.id for entry in ordered_entries]
    try:
        rows = await courses_service.reorder_lesson_exercises(
            lesson_id,
            ordered_exercise_ids,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError as exc:
        return _studio_course_schedule_locked_response(exc.course_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if rows is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return schemas.StudioLessonExerciseListResponse(
        items=[schemas.StudioLessonExercise(**row) for row in rows]
    )


@course_lesson_router.delete("/exercises/{exercise_id}")
async def delete_lesson_exercise(exercise_id: str, current: TeacherEntryUser):
    try:
        deleted = await courses_service.delete_lesson_exercise(
            exercise_id,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioCourseScheduleLockedError as exc:
        return _studio_course_schedule_locked_response(exc.course_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if deleted is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    if not deleted:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return {"deleted": True}


@course_lesson_router.post(
    "/exercises/{exercise_id}/correction-remove",
    response_model=schemas.StudioCorrectionRemoveResponse,
)
async def correction_remove_lesson_exercise(
    exercise_id: str,
    payload: schemas.StudioCorrectionRemoveRequest,
    current: TeacherEntryUser,
):
    try:
        removed = await courses_service.correction_remove_lesson_exercise(
            exercise_id,
            teacher_id=str(current["id"]),
            reason=payload.reason,
        )
    except courses_service.StudioSafeRemovalBlockedError as exc:
        return _studio_correction_remove_blocked_response(exc)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if removed is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    hard_delete_audit_id = removed.get("hard_delete_audit_id")
    return schemas.StudioCorrectionRemoveResponse(
        target="exercise",
        target_id=UUID(str(removed["id"])),
        course_id=UUID(str(removed["course_id"])),
        lesson_id=UUID(str(removed["lesson_id"])),
        exercise_id=UUID(str(removed["id"])),
        audit_id=UUID(str(removed["audit_id"])),
        hard_deleted=bool(removed.get("hard_deleted")),
        hard_delete_audit_id=(
            UUID(str(hard_delete_audit_id)) if hard_delete_audit_id else None
        ),
    )


@course_lesson_router.post(
    "/exercises/{exercise_id}/retire",
    response_model=schemas.StudioCorrectionRemoveResponse,
)
async def retire_lesson_exercise(
    exercise_id: str,
    payload: schemas.StudioCorrectionRemoveRequest,
    current: TeacherEntryUser,
):
    # The exercise twin of `retire_lesson` (LR-J1). Unlike
    # `correction_remove_lesson_exercise` above it carries the Special Offer
    # dependency confirmation, in the shape of the lesson route: the offer binds
    # the course, and the exercise belongs to it.
    exercise = await courses_repo.get_lesson_exercise(exercise_id)
    if exercise is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    course_id = str(exercise.get("course_id") or "").strip()
    await studio_authority.enforce_teacher_owns_course(str(current["id"]), course_id)
    dependency_plan = await _require_special_offer_course_dependency_confirmation(
        course_id=course_id,
        mutation_kind="lesson_delete",
        confirmation_hash=payload.special_offer_dependency_confirmation_hash,
        mutation_fingerprint={"exercise_id": exercise_id, "reason": payload.reason},
    )
    try:
        retired = await courses_service.retire_lesson_exercise(
            exercise_id,
            teacher_id=str(current["id"]),
            reason=payload.reason,
        )
    except courses_service.StudioSafeRemovalBlockedError as exc:
        return _studio_correction_remove_blocked_response(exc)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if retired is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    response = schemas.StudioCorrectionRemoveResponse(
        target="exercise",
        target_id=UUID(str(retired["id"])),
        course_id=UUID(str(retired["course_id"])),
        lesson_id=UUID(str(retired["lesson_id"])),
        exercise_id=UUID(str(retired["id"])),
        audit_id=UUID(str(retired["audit_id"])),
        hard_deleted=False,
        hard_delete_audit_id=None,
    )
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return response


@course_lesson_router.get(
    "/exercises/{exercise_id}/content",
    response_model=schemas.StudioExerciseContentRead,
)
async def read_exercise_content(
    exercise_id: str,
    response: Response,
    current: TeacherEntryUser,
):
    try:
        result = await courses_service.read_studio_exercise_content(
            exercise_id,
            teacher_id=str(current["id"]),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    response.headers["ETag"] = str(result["etag"])
    return schemas.StudioExerciseContentRead(**result["body"])


@course_lesson_router.patch(
    "/exercises/{exercise_id}/content",
    response_model=schemas.StudioExerciseContentWriteResult,
)
async def update_exercise_content(
    exercise_id: str,
    payload: schemas.StudioExerciseContentPatch,
    request: Request,
    response: Response,
    current: TeacherEntryUser,
):
    try:
        row = await courses_service.update_exercise_content(
            exercise_id,
            content_document=payload.content_document,
            if_match=request.headers.get("if-match"),
            teacher_id=str(current["id"]),
        )
    except courses_service.ExerciseContentPreconditionRequired as exc:
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail=str(exc),
        ) from exc
    except courses_service.ExerciseContentPreconditionFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_412_PRECONDITION_FAILED,
            detail=str(exc),
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail="Exercise not found")
    response.headers["ETag"] = str(row["etag"])
    return schemas.StudioExerciseContentWriteResult(**row["body"])


@course_lesson_router.post(
    "/lessons/{lesson_id}/correction-remove",
    response_model=schemas.StudioCorrectionRemoveResponse,
)
async def correction_remove_lesson(
    lesson_id: str,
    payload: schemas.StudioCorrectionRemoveRequest,
    current: TeacherEntryUser,
):
    lesson = await studio_authority.get_lesson_for_teacher_or_404(
        lesson_id,
        str(current["id"]),
    )
    dependency_plan = await _require_special_offer_course_dependency_confirmation(
        course_id=str(lesson["course_id"]),
        mutation_kind="lesson_delete",
        confirmation_hash=payload.special_offer_dependency_confirmation_hash,
        mutation_fingerprint={"lesson_id": lesson_id, "reason": payload.reason},
    )
    try:
        removed = await courses_service.correction_remove_lesson(
            lesson_id,
            teacher_id=str(current["id"]),
            reason=payload.reason,
        )
    except courses_service.StudioSafeRemovalBlockedError as exc:
        return _studio_correction_remove_blocked_response(exc)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if removed is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    hard_delete_audit_id = removed.get("hard_delete_audit_id")
    response = schemas.StudioCorrectionRemoveResponse(
        target="lesson",
        target_id=UUID(str(removed["id"])),
        course_id=UUID(str(removed["course_id"])),
        lesson_id=UUID(str(removed["id"])),
        exercise_id=None,
        audit_id=UUID(str(removed["audit_id"])),
        hard_deleted=bool(removed.get("hard_deleted")),
        hard_delete_audit_id=(
            UUID(str(hard_delete_audit_id)) if hard_delete_audit_id else None
        ),
    )
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return response


@course_lesson_router.post(
    "/lessons/{lesson_id}/retire",
    response_model=schemas.StudioCorrectionRemoveResponse,
)
async def retire_lesson(
    lesson_id: str,
    payload: schemas.StudioCorrectionRemoveRequest,
    current: TeacherEntryUser,
):
    lesson = await studio_authority.get_lesson_for_teacher_or_404(
        lesson_id,
        str(current["id"]),
    )
    dependency_plan = await _require_special_offer_course_dependency_confirmation(
        course_id=str(lesson["course_id"]),
        mutation_kind="lesson_delete",
        confirmation_hash=payload.special_offer_dependency_confirmation_hash,
        mutation_fingerprint={"lesson_id": lesson_id, "reason": payload.reason},
    )
    try:
        retired = await courses_service.retire_lesson(
            lesson_id,
            teacher_id=str(current["id"]),
            reason=payload.reason,
        )
    except courses_service.StudioSafeRemovalBlockedError as exc:
        return _studio_correction_remove_blocked_response(exc)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if retired is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    response = schemas.StudioCorrectionRemoveResponse(
        target="lesson",
        target_id=UUID(str(retired["id"])),
        course_id=UUID(str(retired["course_id"])),
        lesson_id=UUID(str(retired["id"])),
        exercise_id=None,
        audit_id=UUID(str(retired["audit_id"])),
        hard_deleted=False,
        hard_delete_audit_id=None,
    )
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return response


@course_lesson_router.delete("/lessons/{lesson_id}")
async def delete_lesson(
    lesson_id: str,
    current: TeacherEntryUser,
    special_offer_dependency_confirmation_hash: str | None = Query(default=None),
):
    lesson = await studio_authority.get_lesson_for_teacher_or_404(
        lesson_id,
        str(current["id"]),
    )
    dependency_plan = await _require_special_offer_course_dependency_confirmation(
        course_id=str(lesson["course_id"]),
        mutation_kind="lesson_delete",
        confirmation_hash=special_offer_dependency_confirmation_hash,
        mutation_fingerprint={"lesson_id": lesson_id},
    )
    try:
        deleted = await courses_service.delete_lesson(
            lesson_id=lesson_id,
            teacher_id=str(current["id"]),
        )
    except courses_service.StudioDestructiveDeleteBlockedError as exc:
        return _studio_destructive_delete_blocked_response(exc)
    if not deleted:
        raise HTTPException(status_code=404, detail="Lesson not found")
    await _append_special_offer_package_description_invalidation(
        dependency_plan,
        actor_subject_id=str(current["id"]),
    )
    return {"deleted": True}


@router.get("/media/{media_id}")
async def media_file(
    media_id: str,
    request: Request,
    current: TeacherEntryUser,
):
    del media_id, request, current
    raise HTTPException(
        status_code=410,
        detail="Legacy media endpoint removed from canonical runtime",
    )
