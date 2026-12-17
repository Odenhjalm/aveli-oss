import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from .. import models, schemas
from ..services import courses_service, teacher_identity_service

router = APIRouter(prefix="/landing", tags=["landing"])
logger = logging.getLogger(__name__)

_LANDING_TEACHERS_LIMIT = 24
_ROBIN_TEACHER_ID = UUID("648bc367-2d99-535c-9bf4-63b79aaf3362")

_CANONICAL_COURSE_FIELDS = (
    "id",
    "slug",
    "title",
    "teacher",
    "family",
    "course_group_id",
    "group_position",
    "cover_media_id",
    "cover",
    "price_amount_cents",
    "drip_enabled",
    "drip_interval_days",
    "required_enrollment_source",
    "enrollable",
    "purchasable",
    "description",
)


def _course_list_response(rows) -> schemas.CourseListResponse:
    normalized_rows = [dict(row) for row in rows]
    courses_service.attach_course_access_model(normalized_rows)
    courses_service.attach_course_teacher_read_contract(normalized_rows)
    return schemas.CourseListResponse(
        items=[
            schemas.CourseListItem(
                **{field: row[field] for field in _CANONICAL_COURSE_FIELDS}
            )
            for row in normalized_rows
        ]
    )


@router.get("/intro-courses", response_model=schemas.CourseListResponse)
async def intro_courses(
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
):
    rows = await models.list_intro_courses(limit=limit)
    return _course_list_response(rows)


@router.get("/popular-courses", response_model=schemas.CourseListResponse)
async def popular_courses():
    rows = await models.list_popular_courses()
    return _course_list_response(rows)


@router.get(
    "/teachers",
    response_model=schemas.LandingTeacherSectionResponse,
)
async def teachers():
    try:
        compact_profiles = await teacher_identity_service.list_compact_public_projections(
            limit=_LANDING_TEACHERS_LIMIT,
            excluded_teacher_id=_ROBIN_TEACHER_ID,
        )
    except Exception:
        _log_empty_teachers("projection_error")
        raise
    items = [
        schemas.LandingTeacherCard(
            id=str(profile.teacher_id),
            display_name=profile.display_name,
            avatar_url=profile.profile_image_url,
            featured_image_url=profile.featured_image_url,
            bio=profile.short_bio or None,
        )
        for profile in compact_profiles
    ]
    if not items:
        _log_empty_teachers("no_eligible_published_teacher_identity")
    return schemas.LandingTeacherSectionResponse(items=items)


def _log_empty_teachers(empty_reason: str) -> None:
    logger.info(
        "landing_teachers_empty",
        extra={
            "empty_reason": empty_reason,
            "eligible_count": 0,
            "limit": _LANDING_TEACHERS_LIMIT,
            "source": "teacher_identity_projection",
        },
    )
