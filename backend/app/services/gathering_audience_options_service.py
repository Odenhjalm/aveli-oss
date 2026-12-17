from __future__ import annotations

from typing import Mapping

from fastapi import HTTPException, status

from .. import schemas
from ..db import pool
from ..repositories import classrooms as classrooms_repo
from ..repositories import courses as courses_repo
from ..repositories import gathering_audience_options as options_repo
from . import gathering_audience_expansion, gathering_audience_preview


class GatheringAudienceOptionsNotFoundError(RuntimeError):
    pass


class GatheringAudienceOptionsForbiddenError(RuntimeError):
    pass


class GatheringAudienceOptionsConflictError(RuntimeError):
    pass


def _canonical_course_group_id(row: Mapping[str, object]) -> str:
    course_group_id = str(row.get("course_group_id") or "").strip()
    if not course_group_id:
        raise GatheringAudienceOptionsConflictError(
            "classroom_course_family_identity_missing"
        )
    return course_group_id


async def _ensure_teacher_classroom(
    *,
    classroom_id: str,
    teacher_id: str,
) -> None:
    classroom = await classrooms_repo.get_classroom_by_id(classroom_id)
    if classroom is None:
        raise GatheringAudienceOptionsNotFoundError("classroom_not_found")
    if str(classroom.get("lifecycle_status")) == "archived":
        raise GatheringAudienceOptionsNotFoundError("classroom_not_found")

    family = await courses_repo.get_course_family(_canonical_course_group_id(classroom))
    if family is None:
        raise GatheringAudienceOptionsNotFoundError("course_family_not_found")
    if str(family.get("teacher_id") or "") != teacher_id:
        raise GatheringAudienceOptionsForbiddenError("teacher_classroom_forbidden")


def _group_criteria(row: Mapping[str, object]) -> dict[str, object]:
    if str(row["audience_type"]) != "progression_stage":
        return {}
    stage_position = int(row["stage_position"])
    return {
        "stage_code": f"step_{stage_position}",
        "group_position": stage_position,
    }


async def _coverage(
    *,
    classroom_ids: list[str],
    teacher_id: str,
    conn: object,
) -> tuple[int, int]:
    """How many Classrooms and learners an option covers, counted right now.

    Counted per request rather than cached: the teacher reads these numbers to
    decide what to tick, so a figure from an earlier visit would be worse than
    no figure at all. Both sides come from the CG.3 repository the resolver
    uses, so the menu cannot disagree with the resolution that follows.
    """
    learner_count = await gathering_audience_expansion.learner_count_for_classrooms(
        classroom_ids=classroom_ids,
        teacher_id=teacher_id,
        conn=conn,
    )
    return len(classroom_ids), learner_count


async def read_options(
    *,
    classroom_id: str,
    teacher_id: str,
) -> schemas.StudioGatheringAudienceOptionsResponse:
    try:
        await _ensure_teacher_classroom(classroom_id=classroom_id, teacher_id=teacher_id)
    except HTTPException:
        raise

    course_families = await options_repo.list_active_course_family_options(
        teacher_id=teacher_id
    )
    audience_groups = await options_repo.list_audience_group_options(
        teacher_id=teacher_id
    )

    family_options: list[schemas.StudioGatheringAudienceCourseFamilyOption] = []
    group_options: list[schemas.StudioGatheringAudienceGroupOption] = []
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        for row in course_families:
            course_family_id = str(row["course_family_id"])
            classroom_ids = (
                await gathering_audience_expansion.course_family_classroom_ids(
                    course_family_ids=[course_family_id],
                    teacher_id=teacher_id,
                    conn=conn,
                )
            )
            classroom_count, learner_count = await _coverage(
                classroom_ids=classroom_ids,
                teacher_id=teacher_id,
                conn=conn,
            )
            family_options.append(
                schemas.StudioGatheringAudienceCourseFamilyOption(
                    course_family_id=course_family_id,
                    label=str(row["label"]).strip(),
                    classroom_count=classroom_count,
                    learner_count=learner_count,
                )
            )

        for row in audience_groups:
            audience_type = str(row["audience_type"])
            criteria = _group_criteria(row)
            classroom_ids = await gathering_audience_expansion.group_classroom_ids(
                audience_type=audience_type,
                criteria=criteria,
                teacher_id=teacher_id,
                conn=conn,
            )
            classroom_count, learner_count = await _coverage(
                classroom_ids=classroom_ids,
                teacher_id=teacher_id,
                conn=conn,
            )
            group_options.append(
                schemas.StudioGatheringAudienceGroupOption(
                    audience_type=audience_type,
                    label=str(row["label"]).strip(),
                    criteria=criteria,
                    classroom_count=classroom_count,
                    learner_count=learner_count,
                )
            )

    return schemas.StudioGatheringAudienceOptionsResponse(
        course_families=family_options,
        audience_groups=group_options,
    )


def _preview_classroom(
    classroom: gathering_audience_preview.AudiencePreviewClassroom,
) -> schemas.StudioGatheringAudiencePreviewClassroom:
    return schemas.StudioGatheringAudiencePreviewClassroom(
        classroom_id=classroom.classroom_id,
        label=classroom.label,
        learner_count=classroom.learner_count,
        purchase_sourced_learner_count=classroom.purchase_sourced_learner_count,
    )


def preview_response(
    resolved: gathering_audience_preview.ResolvedAudience,
) -> schemas.StudioGatheringAudiencePreviewResponse:
    return schemas.StudioGatheringAudiencePreviewResponse(
        audience_type=resolved.audience_type,
        audience_source=resolved.audience_source,
        criteria=dict(resolved.criteria),
        classrooms=[_preview_classroom(item) for item in resolved.classrooms],
        learner_count=resolved.learner_count,
        purchase_sourced_learner_count=resolved.purchase_sourced_learner_count,
        learner_subject_ids=[] if resolved.is_registered_invitation else list(resolved.learner_subject_ids),
        audience_fingerprint=resolved.audience_fingerprint,
    )


async def read_preview(
    *,
    classroom_id: str,
    payload: schemas.StudioGatheringAudiencePreviewRequest,
    teacher_id: str,
) -> schemas.StudioGatheringAudiencePreviewResponse:
    """The audience this selection produces, resolved and counted, saving nothing.

    Same ownership check as the options menu beside it, then the same expansion
    and the same resolver plan the save runs. An empty selection is answered
    rather than rejected: the backend's silent fallback to this Classroom alone
    is an outcome the teacher has to see, not an empty field.
    """
    await _ensure_teacher_classroom(classroom_id=classroom_id, teacher_id=teacher_id)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        resolved = await gathering_audience_preview.preview(
            classroom_id=classroom_id,
            selection=payload.audience_selection,
            audience=payload.audience,
            teacher_id=teacher_id,
            conn=conn,
        )
    return preview_response(resolved)


def error_to_http(exc: Exception) -> HTTPException:
    if isinstance(exc, GatheringAudienceOptionsNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "gathering_audience_options_not_found",
        )
    if isinstance(exc, GatheringAudienceOptionsForbiddenError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "gathering_audience_options_forbidden",
        )
    if isinstance(exc, GatheringAudienceOptionsConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "gathering_audience_options_conflict",
        )
    if isinstance(exc, gathering_audience_preview.AudiencePreviewError):
        # The selection covers nothing, or resolves to nothing the resolver can
        # produce. Both are the teacher's answer, not a server fault: she is
        # told the selection is empty rather than shown a confident zero.
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc) or "gathering_audience_preview_unavailable",
        )
    raise exc
