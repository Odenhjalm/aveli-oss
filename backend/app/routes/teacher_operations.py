from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from ..permissions import TeacherEntryUser
from ..schemas.teacher_operations import (
    TeacherLearnerDetailProjection,
    TeacherOperationsProjection,
)
from ..services.teacher_operations_projection import (
    TeacherOperationsFilters,
    build_teacher_learner_detail_projection,
    build_teacher_operations_projection,
)
from ..services import teacher_operations_observability


router = APIRouter(prefix="/teacher/operations", tags=["teacher-operations"])


@router.get("", response_model=TeacherOperationsProjection)
async def read_teacher_operations_projection(
    request: Request,
    current: TeacherEntryUser,
    course_id: Annotated[list[UUID] | None, Query()] = None,
    course_family_id: Annotated[list[UUID] | None, Query()] = None,
):
    filters = TeacherOperationsFilters(
        course_ids=tuple(str(value) for value in (course_id or ())),
        course_family_ids=tuple(str(value) for value in (course_family_id or ())),
    )
    token = teacher_operations_observability.activate()
    try:
        projection = await build_teacher_operations_projection(current, filters)
    finally:
        teacher_operations_observability.deactivate(token)
    request.state.teacher_operations_response_serialization_started = True
    request.state.teacher_operations_response_serialization_started_at = (
        teacher_operations_observability.start_boundary(
            "response_serialization_started",
            "response_serialization",
            request=request,
        )
    )
    return projection


@router.get(
    "/learners/{learner_id}/courses/{course_id}",
    response_model=TeacherLearnerDetailProjection,
)
async def read_teacher_learner_detail_projection(
    learner_id: UUID,
    course_id: UUID,
    current: TeacherEntryUser,
):
    return await build_teacher_learner_detail_projection(
        current,
        learner_id=str(learner_id),
        course_id=str(course_id),
    )


__all__ = ["router"]
