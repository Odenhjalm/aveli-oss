from __future__ import annotations

import logging
from typing import Mapping

from .. import schemas
from ..db import pool
from ..repositories import classrooms as classrooms_repo
from ..utils.profile_media import resolve_profile_avatar_photo_url


logger = logging.getLogger(__name__)
_TEACHER_DISPLAY_NAME_FALLBACK = "Läraren"


class TeacherBoardNotFoundError(LookupError):
    pass


class TeacherBoardForbiddenError(PermissionError):
    pass


def _empty_projection() -> schemas.ClassroomTeacherBoardProjection:
    return schemas.ClassroomTeacherBoardProjection(
        state="empty",
        visibility="visible",
        reason_code="teacher_board_empty",
    )


def _nonblank(value: object) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


async def _teacher_avatar_projection(
    row: Mapping[str, object],
) -> schemas.ClassroomTeacherBoardAvatarProjection | None:
    avatar_media_id = _nonblank(row.get("teacher_avatar_media_id"))
    if avatar_media_id is None:
        return None
    resolved_url = await resolve_profile_avatar_photo_url(avatar_media_id)
    if resolved_url is None:
        return None
    return schemas.ClassroomTeacherBoardAvatarProjection(
        url=resolved_url,
    )


async def _teacher_projection_from_row(
    row: Mapping[str, object],
) -> schemas.ClassroomTeacherBoardTeacherProjection | None:
    teacher_id = _nonblank(row.get("published_by_subject_id"))
    if teacher_id is None:
        return None
    display_name = _nonblank(row.get("teacher_display_name"))
    return schemas.ClassroomTeacherBoardTeacherProjection(
        id=teacher_id,
        display_name=display_name or _TEACHER_DISPLAY_NAME_FALLBACK,
        avatar=await _teacher_avatar_projection(row),
    )


async def _projection_from_row(
    row: Mapping[str, object] | None,
) -> schemas.ClassroomTeacherBoardProjection:
    if row is None:
        return _empty_projection()

    version = int(row["board_version"])
    visibility = str(row.get("visibility") or "").strip().lower()
    if visibility == "hidden":
        return schemas.ClassroomTeacherBoardProjection(
            state="hidden",
            visibility="hidden",
            reason_code="teacher_board_hidden",
            message=None,
            effective_version=version,
            published_at=row["published_at"],
        )

    teacher = await _teacher_projection_from_row(row)
    return schemas.ClassroomTeacherBoardProjection(
        state="published",
        visibility="visible",
        reason_code="teacher_board_published",
        message=str(row.get("message") or ""),
        effective_version=version,
        published_at=row["published_at"],
        teacher=teacher,
    )


def _emit_teacher_board_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    subject_id: str | None = None,
    effective_version: int | None = None,
    visibility: str | None = None,
    authority_source: str | None = None,
) -> None:
    logger.info(
        "classroom_teacher_board_%s",
        event_type,
        extra={
            "classroom_teacher_board": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "subject_id": subject_id,
                "effective_version": effective_version,
                "visibility": visibility,
                "authority_source": authority_source,
                "course_mutation": False,
                "lesson_mutation": False,
                "conversation_mutation": False,
                "frontend_authority": False,
            }
        },
    )


async def read_teacher_board_projection(
    classroom_id: str,
) -> schemas.ClassroomTeacherBoardProjection:
    _emit_teacher_board_event(
        event_type="teacher_board_requested",
        result="started",
        classroom_id=classroom_id,
    )
    row = await classrooms_repo.get_current_teacher_board(classroom_id)
    projection = await _projection_from_row(row)
    _emit_teacher_board_event(
        event_type="teacher_board_version_selected",
        result=projection.state,
        classroom_id=classroom_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
    )
    _emit_teacher_board_event(
        event_type="teacher_board_visibility_selected",
        result=projection.visibility,
        classroom_id=classroom_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
    )
    _emit_teacher_board_event(
        event_type="teacher_board_resolved",
        result=projection.state,
        classroom_id=classroom_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
    )
    _emit_teacher_board_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=classroom_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
    )
    return projection


async def read_teacher_board_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
) -> schemas.ClassroomTeacherBoardProjection | None:
    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
        app_entry_allowed=app_entry_allowed,
    )
    if evaluation is None or not evaluation.access.allowed:
        return None
    return await read_teacher_board_projection(str(evaluation.classroom["id"]))


async def _require_teacher_board_teacher_authority(
    classroom_id: str,
    *,
    teacher_id: str,
):
    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=teacher_id,
        subject_role="teacher",
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise TeacherBoardNotFoundError("classroom_not_found")

    teacher_allowed = (
        evaluation.access.allowed
        and evaluation.access.role == "teacher"
        and evaluation.access.authority_source
        == "teacher_rights_course_family_ownership"
    )
    _emit_teacher_board_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if teacher_allowed else "denied",
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        authority_source=evaluation.access.authority_source,
    )
    if not teacher_allowed:
        raise TeacherBoardForbiddenError("teacher_board_forbidden")
    return evaluation


async def publish_teacher_board(
    classroom_id: str,
    payload: schemas.StudioTeacherBoardPublishRequest,
    *,
    teacher_id: str,
) -> schemas.StudioTeacherBoardPublishResponse:
    _emit_teacher_board_event(
        event_type="teacher_board_requested",
        result="publish_intent",
        classroom_id=classroom_id,
        subject_id=teacher_id,
    )
    evaluation = await _require_teacher_board_teacher_authority(
        classroom_id,
        teacher_id=teacher_id,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            row = await classrooms_repo.append_teacher_board_version(
                classroom_id=str(evaluation.classroom["id"]),
                message=payload.message,
                visibility=payload.visibility,
                published_by_subject_id=teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    projection_row = await classrooms_repo.get_current_teacher_board(
        str(evaluation.classroom["id"])
    )
    projection = await _projection_from_row(projection_row or row)
    _emit_teacher_board_event(
        event_type="teacher_board_version_selected",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    _emit_teacher_board_event(
        event_type="teacher_board_visibility_selected",
        result=projection.visibility,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    _emit_teacher_board_event(
        event_type="teacher_board_resolved",
        result=projection.state,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    _emit_teacher_board_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    return schemas.StudioTeacherBoardPublishResponse(teacher_board=projection)


async def remove_teacher_board(
    classroom_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioTeacherBoardRemoveResponse:
    _emit_teacher_board_event(
        event_type="teacher_board_requested",
        result="remove_intent",
        classroom_id=classroom_id,
        subject_id=teacher_id,
    )
    evaluation = await _require_teacher_board_teacher_authority(
        classroom_id,
        teacher_id=teacher_id,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            row = await classrooms_repo.append_teacher_board_removal_version(
                classroom_id=str(evaluation.classroom["id"]),
                published_by_subject_id=teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    projection = await _projection_from_row(row)
    _emit_teacher_board_event(
        event_type="teacher_board_version_selected",
        result=projection.state,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    _emit_teacher_board_event(
        event_type="teacher_board_visibility_selected",
        result=projection.visibility,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    _emit_teacher_board_event(
        event_type="teacher_board_resolved",
        result=projection.state,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    _emit_teacher_board_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=teacher_id,
        effective_version=projection.effective_version,
        visibility=projection.visibility,
        authority_source=evaluation.access.authority_source,
    )
    return schemas.StudioTeacherBoardRemoveResponse(teacher_board=projection)
