
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from .. import schemas
from ..repositories import audience_resolutions as audience_repo
from . import audience_resolution_service


class AudienceExpansionError(RuntimeError):
    pass


class AudienceExpansionEmptyError(AudienceExpansionError):
    """The teacher ticked something that currently covers no active Classroom."""


class AudienceExpansionUnknownClassroomError(AudienceExpansionError):
    """A requested Classroom is not an active Classroom of this teacher."""


class AudienceExpansionUnknownGroupError(AudienceExpansionError):
    """A group marker carries criteria this backend cannot expand."""


def _classroom_ids(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    return [str(row["classroom_id"]) for row in rows]


async def _group_classroom_ids(
    *,
    audience_type: str,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> list[str]:
    if audience_type == "intro_learners":
        return _classroom_ids(
            await audience_repo.list_active_intro_classrooms(
                teacher_id=teacher_id,
                conn=conn,
            )
        )
    if audience_type == "progression_stage":
        group_position = audience_resolution_service.stage_position_from_criteria(
            criteria
        )
        if group_position is None:
            raise AudienceExpansionUnknownGroupError("progression_stage_missing")
        return _classroom_ids(
            await audience_repo.list_active_progression_classrooms(
                teacher_id=teacher_id,
                group_position=group_position,
                conn=conn,
            )
        )
    raise AudienceExpansionUnknownGroupError("audience_group_unavailable")


async def course_family_classroom_ids(
    *,
    course_family_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[str]:
    if not course_family_ids:
        return []
    return _classroom_ids(
        await audience_repo.list_active_classrooms_for_course_families(
            course_family_ids=list(course_family_ids),
            teacher_id=teacher_id,
            reason_code="course_family_match",
            conn=conn,
        )
    )


async def group_classroom_ids(
    *,
    audience_type: str,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> list[str]:
    return await _group_classroom_ids(
        audience_type=audience_type,
        criteria=criteria,
        teacher_id=teacher_id,
        conn=conn,
    )


async def learner_count_for_classrooms(
    *,
    classroom_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> int:
    """How many learners the given Classrooms currently cover.

    Uses the resolver's own learner predicate, so the number the teacher reads
    in the menu is the number the resolution will produce for that selection.
    """
    if not classroom_ids:
        return 0
    learners = await audience_repo.list_learners_for_classrooms(
        classroom_ids=list(classroom_ids),
        teacher_id=teacher_id,
        reason_code="audience_option_coverage",
        conn=conn,
    )
    return len({str(row["learner_subject_id"]) for row in learners})


async def expand_selection(
    selection: schemas.StudioGatheringAudienceSelectionRequest,
    *,
    teacher_id: str,
    conn: Any,
) -> list[str]:
    """Return the deduped, sorted Classroom id union for one selection.

    Raises rather than narrowing: a selection that currently covers no active
    Classroom is a failure, not a silent fallback to the current Classroom.
    """
    union: set[str] = set()

    requested_classroom_ids = [str(item) for item in selection.classroom_ids]
    if requested_classroom_ids:
        rows = await audience_repo.list_active_classrooms_for_ids(
            classroom_ids=requested_classroom_ids,
            teacher_id=teacher_id,
            conn=conn,
        )
        resolved = set(_classroom_ids(rows))
        if sorted(set(requested_classroom_ids) - resolved):
            raise AudienceExpansionUnknownClassroomError(
                "one_or_more_classrooms_not_active_for_teacher"
            )
        union.update(resolved)

    union.update(
        await course_family_classroom_ids(
            course_family_ids=[str(item) for item in selection.course_family_ids],
            teacher_id=teacher_id,
            conn=conn,
        )
    )

    for group in selection.audience_groups:
        union.update(
            await _group_classroom_ids(
                audience_type=group.audience_type,
                criteria=group.criteria,
                teacher_id=teacher_id,
                conn=conn,
            )
        )

    if not union:
        raise AudienceExpansionEmptyError("audience_selection_covers_no_classroom")
    return sorted(union)
