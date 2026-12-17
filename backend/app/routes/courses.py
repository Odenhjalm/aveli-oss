import asyncio
import logging
from time import perf_counter
from typing import Any, Mapping
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .. import schemas
from ..auth import AppEntryUser, OptionalCurrentUser
from ..beta_route_dependencies import BetaPublicRoute
from ..logging_context import get_request_context
from ..services import (
    continue_learning_service,
    intro_transition_milestone_service,
    courses_read_service,
    courses_service,
    intro_course_progression_service,
    lesson_completion_service,
    text_catalog_service,
)
from ..services.lesson_completion_service import LessonCompletionServiceInvariantError

router = APIRouter(prefix="/courses", tags=["courses"])
api_router = APIRouter(prefix="/api/courses", tags=["courses"])
logger = logging.getLogger(__name__)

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
)
_CANONICAL_COURSE_LIST_FIELDS = (
    *_CANONICAL_COURSE_FIELDS,
    "description",
)

_COURSE_NOT_FOUND_DETAIL = "Kursen kunde inte hittas."
_COURSE_PUBLIC_CONTENT_NOT_FOUND_DETAIL = "Kursinnehållet kunde inte hittas."
_COURSE_PRICING_UNAVAILABLE_DETAIL = "Priset är inte tillgängligt just nu."
_COURSE_PURCHASE_REQUIRED_DETAIL = "Kursen kräver köp innan du kan fortsätta."
_LESSON_NOT_FOUND_DETAIL = "Lektionen kunde inte hittas."
_LESSON_ACCESS_DENIED_DETAIL = "Du har inte åtkomst till den här lektionen."
_LESSON_CONTENT_UNAVAILABLE_DETAIL = "Lektionen kunde inte laddas just nu."
_LESSON_DETAIL_ROUTE = "/courses/lessons/{lesson_id}"


def _canonical_course_payload(course: Mapping[str, Any]) -> dict[str, Any]:
    courses_service.reject_legacy_course_cover_output_fields(course)
    courses_service.reject_legacy_course_progression_output_fields(course)
    normalized = dict(course)
    courses_service.attach_course_access_model(normalized)
    courses_service.attach_course_teacher_read_contract(normalized)
    return {field: normalized[field] for field in _CANONICAL_COURSE_FIELDS}


def _course_response(course: Mapping[str, Any]) -> schemas.Course:
    return schemas.Course(**_canonical_course_payload(course))


def _course_list_item_response(course: Mapping[str, Any]) -> schemas.CourseListItem:
    normalized = dict(course)
    courses_service.reject_legacy_course_cover_output_fields(normalized)
    courses_service.reject_legacy_course_progression_output_fields(normalized)
    courses_service.attach_course_access_model(normalized)
    courses_service.attach_course_teacher_read_contract(normalized)
    return schemas.CourseListItem(
        **{field: normalized[field] for field in _CANONICAL_COURSE_LIST_FIELDS}
    )


def _course_list_response(
    rows: list[Mapping[str, Any]] | tuple[Mapping[str, Any], ...],
) -> schemas.CourseListResponse:
    return schemas.CourseListResponse(
        items=[_course_list_item_response(row) for row in rows]
    )


def _lesson_content_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=_LESSON_CONTENT_UNAVAILABLE_DETAIL,
    )


def _current_request_id() -> str | None:
    request_id = get_request_context().get("request_id")
    normalized = str(request_id or "").strip()
    return normalized or None


def _log_lesson_detail_request(
    event: str,
    *,
    lesson_id: str,
    user_id: str,
    request_id: str | None,
    phase: str,
    stage: str | None = None,
    status_code: int | None = None,
    duration_ms: float | None = None,
    failure_classification: str | None = None,
    exception_type: str | None = None,
) -> None:
    logger.info(
        "%s lesson_id=%s phase=%s status_code=%s duration_ms=%s",
        event,
        lesson_id,
        phase,
        status_code,
        duration_ms,
        extra={
            "event": event,
            "route": _LESSON_DETAIL_ROUTE,
            "route_class": "lesson_detail",
            "method": "GET",
            "lesson_id": lesson_id,
            "user_id": user_id,
            "request_id": request_id,
            "phase": phase,
            "stage": stage,
            "status_code": status_code,
            "duration_ms": duration_ms,
            "failure_classification": failure_classification,
            "exception_type": exception_type,
        },
    )


def _lesson_detail_http_failure_classification(exc: HTTPException) -> str:
    if exc.status_code in {
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
    }:
        return "auth_failure"
    if exc.status_code == status.HTTP_404_NOT_FOUND:
        return "not_found"
    if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
        return "lesson_content_unavailable"
    if exc.status_code == status.HTTP_504_GATEWAY_TIMEOUT:
        return "timeout"
    if exc.status_code >= 500:
        return "backend_exception"
    if exc.status_code >= 400:
        return "http_client_error"
    return "http_exception"


def _course_access_response(payload: dict) -> schemas.CourseAccessStateResponse:
    enrollment = payload.get("enrollment")
    return schemas.CourseAccessStateResponse(
        course_id=payload["course_id"],
        group_position=payload["group_position"],
        required_enrollment_source=payload.get("required_enrollment_source"),
        is_intro_course=payload["is_intro_course"],
        selection_locked=payload["selection_locked"],
        enrollable=payload["enrollable"],
        purchasable=payload["purchasable"],
        can_access=payload["can_access"],
        next_unlock_at=payload.get("next_unlock_at"),
        enrollment=(
            schemas.CourseEnrollmentRecord(**enrollment)
            if enrollment is not None
            else None
        ),
    )


def _cta_text_response(response: Any) -> JSONResponse:
    payload = text_catalog_service.attach_text_bundles(
        response,
        [
            text_catalog_service.COURSE_CTA_BUNDLE_ID,
            text_catalog_service.COURSE_LESSON_CHROME_BUNDLE_ID,
        ],
        text_catalog_service.DEFAULT_LOCALE,
    )
    lesson = payload.get("lesson")
    if isinstance(lesson, dict) and lesson.get("content_document") is None:
        lesson.pop("content_document", None)
    exercises = payload.get("exercises")
    if isinstance(exercises, list):
        for exercise in exercises:
            if isinstance(exercise, dict) and exercise.get("content_document") is None:
                exercise.pop("content_document", None)
    return JSONResponse(content=jsonable_encoder(payload))


@router.get("", response_model=schemas.CourseListResponse)
async def list_courses(
    _beta_policy: BetaPublicRoute,
    search: str | None = Query(default=None, min_length=2),
    limit: int | None = Query(default=None, ge=1, le=100),
):
    del _beta_policy
    rows = await courses_service.list_public_courses(
        search=search,
        limit=limit,
        order_mode="catalog",
    )
    normalized_rows = list(rows)
    await courses_service.attach_course_cover_read_contract(normalized_rows)
    return _course_list_response(normalized_rows)


router.add_api_route("/", list_courses, methods=["GET"], include_in_schema=False)

_CANONICAL_COURSE_CURRENCY = "sek"


def _course_pricing_response(payload: dict) -> schemas.CoursePricingResponse:
    amount_cents = payload.get("amount_cents")
    if amount_cents is None or int(amount_cents) <= 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_COURSE_PRICING_UNAVAILABLE_DETAIL,
        )
    return schemas.CoursePricingResponse(
        amount_cents=amount_cents,
        currency=_CANONICAL_COURSE_CURRENCY,
    )


@router.get("/{slug}/pricing", response_model=schemas.CoursePricingResponse)
async def course_pricing(slug: str):
    row = await courses_service.fetch_course_pricing(slug)
    if not row:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL)
    return _course_pricing_response(row)


@api_router.get("/{slug}/pricing", response_model=schemas.CoursePricingResponse)
async def course_pricing_api(slug: str):
    return await course_pricing(slug)


@router.get("/lessons/{lesson_id}")
async def lesson_detail(
    lesson_id: str,
    current: AppEntryUser,
    preview: bool = False,
):
    started_at = perf_counter()
    user_id = str((current or {}).get("id") or "")
    request_id = _current_request_id()
    _log_lesson_detail_request(
        "LESSON_VIEW_REQUEST_START",
        lesson_id=lesson_id,
        user_id=user_id,
        request_id=request_id,
        phase="start",
    )
    try:
        try:
            response = await courses_service.read_lesson_view_surface(
                lesson_id,
                user_id=user_id,
                preview=preview,
                teacher_id=user_id if preview else None,
            )
        except PermissionError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_LESSON_ACCESS_DENIED_DETAIL,
            ) from exc
        except HTTPException as exc:
            if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
                raise _lesson_content_unavailable() from exc
            raise

        if response is None:
            raise HTTPException(status_code=404, detail=_LESSON_NOT_FOUND_DETAIL)
        if (
            not preview
            and response.access.has_access
            and response.progression.unlocked
            and response.lesson.content_document is not None
        ):
            await continue_learning_service.record_successful_lesson_view_open(
                user_id=user_id,
                course_id=str(response.lesson.course_id),
                lesson_id=str(response.lesson.id),
            )
            await intro_transition_milestone_service.evaluate_after_final_lesson_opened_safely(
                user_id=user_id,
                course_id=str(response.lesson.course_id),
                lesson_id=str(response.lesson.id),
                trigger_source=(
                    intro_transition_milestone_service.FINAL_LESSON_OPENED_TRIGGER_SOURCE
                ),
            )
        result = _cta_text_response(response)
    except courses_service.LessonViewProtectedContentTimeout as exc:
        _log_lesson_detail_request(
            "LESSON_VIEW_REQUEST_TIMEOUT",
            lesson_id=lesson_id,
            user_id=user_id,
            request_id=request_id,
            phase="timeout",
            stage=exc.stage,
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            duration_ms=(perf_counter() - started_at) * 1000,
            failure_classification="timeout",
            exception_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=_LESSON_CONTENT_UNAVAILABLE_DETAIL,
        ) from exc
    except HTTPException as exc:
        _log_lesson_detail_request(
            "LESSON_VIEW_REQUEST_FAILED",
            lesson_id=lesson_id,
            user_id=user_id,
            request_id=request_id,
            phase="failed",
            status_code=exc.status_code,
            duration_ms=(perf_counter() - started_at) * 1000,
            failure_classification=_lesson_detail_http_failure_classification(exc),
            exception_type=type(exc).__name__,
        )
        raise
    except asyncio.CancelledError as exc:
        _log_lesson_detail_request(
            "LESSON_VIEW_REQUEST_CANCELLED",
            lesson_id=lesson_id,
            user_id=user_id,
            request_id=request_id,
            phase="cancelled",
            duration_ms=(perf_counter() - started_at) * 1000,
            failure_classification="cancelled",
            exception_type=type(exc).__name__,
        )
        raise
    except Exception as exc:
        _log_lesson_detail_request(
            "LESSON_VIEW_REQUEST_FAILED",
            lesson_id=lesson_id,
            user_id=user_id,
            request_id=request_id,
            phase="failed",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            duration_ms=(perf_counter() - started_at) * 1000,
            failure_classification="backend_exception",
            exception_type=type(exc).__name__,
        )
        raise

    _log_lesson_detail_request(
        "LESSON_VIEW_REQUEST_COMPLETE",
        lesson_id=lesson_id,
        user_id=user_id,
        request_id=request_id,
        phase="complete",
        status_code=status.HTTP_200_OK,
        duration_ms=(perf_counter() - started_at) * 1000,
    )
    return result


@router.post(
    "/lessons/{lesson_id}/complete",
    response_model=schemas.LessonCompletionCommandResponse,
)
async def complete_lesson_route(
    lesson_id: str,
    current: AppEntryUser,
) -> schemas.LessonCompletionCommandResponse:
    try:
        result = await lesson_completion_service.complete_lesson(
            user_id=str(current["id"]),
            lesson_id=lesson_id,
            app_entry_validated=True,
        )
    except LessonCompletionServiceInvariantError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal Server Error",
        ) from exc

    if result["status"] == "completed":
        return schemas.LessonCompletionCommandResponse(**result)
    if result["status"] == "already_completed":
        return schemas.LessonCompletionCommandResponse(**result)
    if result["status"] == "lesson_not_found":
        raise HTTPException(status_code=404, detail=_LESSON_NOT_FOUND_DETAIL)
    if result["status"] == "access_denied":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=_LESSON_ACCESS_DENIED_DETAIL,
        )


@router.get("/me", response_model=schemas.CourseListResponse)
async def my_courses(current: AppEntryUser):
    rows = await courses_service.list_my_courses(str(current["id"]))
    normalized_rows = list(rows)
    await courses_service.attach_course_cover_read_contract(normalized_rows)
    return _course_list_response(normalized_rows)


@router.get(
    "/intro-selection",
    response_model=schemas.IntroSelectionStateResponse,
)
async def intro_selection_state(current: AppEntryUser):
    state = await intro_course_progression_service.read_intro_selection_state(
        user_id=str(current["id"]),
    )
    active_intro_course = state.get("active_intro_course")
    return schemas.IntroSelectionStateResponse(
        selection_locked=state["selection_locked"],
        selection_lock_reason=state["selection_lock_reason"],
        eligible_courses=[
            _course_list_item_response(row) for row in state["eligible_courses"]
        ],
        recovery_action=state.get("recovery_action"),
        active_intro_course=(
            schemas.IntroSelectionActiveCourse(**active_intro_course)
            if active_intro_course
            else None
        ),
        blocked_teacher_ids=list(state.get("blocked_teacher_ids") or []),
    )


async def _read_course_state_or_404(*, user_id: str, course_id: str) -> dict:
    state = await courses_service.read_canonical_course_state(user_id, course_id)
    if state is None:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL)
    return state


@router.get(
    "/{course_id}/enrollment",
    response_model=schemas.CourseAccessStateResponse,
)
async def enrollment_status(course_id: UUID, current: AppEntryUser):
    state = await _read_course_state_or_404(
        user_id=str(current["id"]),
        course_id=str(course_id),
    )
    return _course_access_response(state)


@router.get("/{course_id}/access", response_model=schemas.CourseAccessStateResponse)
async def course_access(course_id: UUID, current: AppEntryUser):
    state = await _read_course_state_or_404(
        user_id=str(current["id"]),
        course_id=str(course_id),
    )
    return _course_access_response(state)


@router.post("/{course_id}/enroll", response_model=schemas.CourseAccessStateResponse)
async def enroll_course(course_id: UUID, current: AppEntryUser):
    normalized_course_id = str(course_id)
    try:
        state = await courses_service.create_intro_course_enrollment(
            user_id=str(current["id"]),
            course_id=normalized_course_id,
        )
        return _course_access_response(state)
    except courses_service.IntroCourseSelectionLockedByIncompleteDripError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"reason": "incomplete_drip"},
        ) from exc
    except courses_service.IntroCourseSelectionLockedByInactiveTransitionWindowError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"reason": "inactive_transition_window"},
        ) from exc
    except courses_service.IntroEnrollmentRequiresActiveMembershipError as exc:
        # The app displays the message field verbatim.
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "status": "error",
                "error_code": exc.error_code,
                "message": exc.message,
            },
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=_COURSE_PURCHASE_REQUIRED_DETAIL,
        ) from exc


@router.get("/by-slug/{slug}", response_model=schemas.CourseDetailResponse)
async def course_detail_by_slug(slug: str, current: OptionalCurrentUser = None):
    del current
    detail = await courses_read_service.read_course_detail(slug=slug)
    if detail is None:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL)
    return detail


@router.get(
    "/{course_id_or_slug}/entry-view",
)
async def course_entry_view(
    course_id_or_slug: str,
    current: OptionalCurrentUser = None,
):
    response = await courses_service.read_course_entry_view_surface(
        course_id_or_slug,
        current,
    )
    if response is None:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL)
    return _cta_text_response(response)


@router.get("/{course_id}/public", response_model=schemas.CoursePublicContent)
async def course_public_content(course_id: UUID):
    row = await courses_read_service.read_public_course_content(str(course_id))
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=_COURSE_PUBLIC_CONTENT_NOT_FOUND_DETAIL,
        )
    return schemas.CoursePublicContent(**row)


@router.get("/{course_id}", response_model=schemas.CourseDetailResponse)
async def course_detail(course_id: UUID, current: OptionalCurrentUser = None):
    del current
    detail = await courses_read_service.read_course_detail(course_id=str(course_id))
    if detail is None:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL)
    return detail
