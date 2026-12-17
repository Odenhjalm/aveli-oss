from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any, Mapping
from uuid import uuid4

from fastapi import HTTPException, status

from .. import schemas
from ..config import settings
from ..db import pool
from ..repositories import classroom_conversations as conversation_repo
from ..repositories import classrooms as classrooms_repo
from ..repositories import courses as courses_repo
from . import (
    audience_resolution_service,
    classroom_live_projection_service,
    classroom_provider_room_lifecycle_service,
    gathering_audience_preview,
    gathering_recording_provider_service,
    gathering_recording_service,
    gathering_identity_service,
    studio_authority,
)


logger = logging.getLogger(__name__)


class ClassroomScheduleValidationError(ValueError):
    pass


class ClassroomLessonCourseMismatchError(ValueError):
    pass


class ClassroomCourseFamilyMismatchError(ValueError):
    pass


class ClassroomCourseFamilyAlreadyExistsError(RuntimeError):
    pass


class ClassroomCanonicalIdentityMissingError(RuntimeError):
    pass


class ClassroomNotFoundError(LookupError):
    pass


class ClassroomArchivedError(RuntimeError):
    pass


class ClassroomSessionNotFoundError(LookupError):
    pass


class ClassroomSessionTransitionError(ValueError):
    pass


class ClassroomGatheringNotFoundError(LookupError):
    pass


class ClassroomAudienceConfirmationRequiredError(RuntimeError):
    """The save carried no confirmed audience, so there is nothing to create."""


class ClassroomAudienceConfirmationMismatchError(RuntimeError):
    """The confirmation does not describe the audience it claims to describe."""


class ClassroomAudienceConfirmationStaleError(RuntimeError):
    """The audience moved between the preview and the save.

    Carries the difference so the teacher can be shown what changed and confirm
    again against the new picture, rather than being told only that something
    did.
    """

    def __init__(
        self,
        difference: "gathering_audience_preview.AudienceDifference",
        *,
        resolved: "gathering_audience_preview.ResolvedAudience",
    ) -> None:
        super().__init__("audience_confirmation_stale")
        self.difference = difference
        self.resolved = resolved


class ClassroomLifecycleRequestConflictError(RuntimeError):
    pass


class ClassroomLiveTransitionError(ValueError):
    pass


class _ProviderRoomActivationFailed(ClassroomLiveTransitionError):
    def __init__(self, *, provider_effect_observed: bool) -> None:
        super().__init__("provider_room_activation_failed")
        self.provider_effect_observed = provider_effect_observed


def _classroom_response(row: Mapping[str, object]) -> schemas.StudioClassroomResponse:
    return schemas.StudioClassroomResponse(
        classroom_id=row["id"],
        course_group_id=row["course_group_id"],
        course_id=row.get("course_id"),
        lesson_id=row.get("lesson_id"),
        classroom_status=row["lifecycle_status"],
    )


def _classroom_response_from_schedule(
    row: Mapping[str, object],
) -> schemas.StudioClassroomResponse:
    return schemas.StudioClassroomResponse(
        classroom_id=row["classroom_id"],
        course_group_id=row["course_group_id"],
        course_id=row.get("course_id"),
        lesson_id=row.get("lesson_id"),
        classroom_status=row["classroom_lifecycle_status"],
    )


def _schedule_summary(row: Mapping[str, object]) -> schemas.ClassroomScheduleSummary:
    return schemas.ClassroomScheduleSummary(
        schedule_id=row["id"],
        classroom_id=row["classroom_id"],
        title=row.get("title"),
        description=row.get("description"),
        scheduled_start_at=row["scheduled_start_at"],
        scheduled_end_at=row["scheduled_end_at"],
        schedule_status=row["schedule_status"],
    )


def _gathering_summary(row: Mapping[str, object]) -> schemas.ClassroomGatheringSummary:
    starts_at = row["scheduled_start_at"]
    ends_at = row["scheduled_end_at"]
    duration = ends_at - starts_at  # type: ignore[operator]
    return schemas.ClassroomGatheringSummary(
        gathering_id=row["id"],
        classroom_id=row["classroom_id"],
        title=row.get("title"),
        description=row.get("description"),
        starts_at=starts_at,
        ends_at=ends_at,
        duration_minutes=max(1, int(duration.total_seconds() // 60)),
        gathering_status=row["schedule_status"],
    )


def _session_summary(
    *,
    session_row: Mapping[str, object],
    schedule_row: Mapping[str, object],
    latest_session_event_sequence: int,
) -> schemas.ClassroomSessionSummary:
    return schemas.ClassroomSessionSummary(
        session_id=session_row["id"],
        classroom_id=session_row["classroom_id"],
        schedule_id=session_row["schedule_id"],
        scheduled_start_at=schedule_row["scheduled_start_at"],
        scheduled_end_at=schedule_row["scheduled_end_at"],
        lifecycle_status=session_row["lifecycle_status"],
        started_at=session_row.get("started_at"),
        ended_at=session_row.get("ended_at"),
        cancelled_at=session_row.get("cancelled_at"),
        latest_session_event_sequence=latest_session_event_sequence,
    )


def _event_summary(
    row: Mapping[str, object],
) -> schemas.ClassroomSessionLifecycleEventSummary:
    return schemas.ClassroomSessionLifecycleEventSummary(
        event_id=row["id"],
        session_id=row["session_id"],
        classroom_id=row["classroom_id"],
        event_type=row["event_type"],
        previous_lifecycle_status=row.get("previous_lifecycle_status"),
        next_lifecycle_status=row["next_lifecycle_status"],
        session_event_sequence=row["session_event_sequence"],
        occurred_at=row["occurred_at"],
    )


def _lifecycle_action_state(
    *,
    session_row: Mapping[str, object],
    latest_session_event_sequence: int,
) -> schemas.ClassroomSessionLifecycleActionState:
    return schemas.ClassroomSessionLifecycleActionState(
        session_id=session_row["id"],
        classroom_id=session_row["classroom_id"],
        lifecycle_status=session_row["lifecycle_status"],
        started_at=session_row.get("started_at"),
        ended_at=session_row.get("ended_at"),
        cancelled_at=session_row.get("cancelled_at"),
        latest_session_event_sequence=latest_session_event_sequence,
    )


def _lifecycle_action_response(
    *,
    session_row: Mapping[str, object],
    event_row: Mapping[str, object],
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    return schemas.StudioClassroomSessionLifecycleActionResponse(
        session=_lifecycle_action_state(
            session_row=session_row,
            latest_session_event_sequence=int(event_row["session_event_sequence"]),
        ),
        event=_event_summary(event_row),
    )


def _live_lifecycle_action_response(
    projection: schemas.ClassroomLiveProjection,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    allowed_actions = classroom_live_projection_service.allowed_teacher_live_actions(
        projection
    )
    teacher_projection = projection.model_copy(
        update={"allowed_actions": allowed_actions}
    )
    return schemas.StudioClassroomLiveLifecycleActionResponse(
        live_state=teacher_projection,
        allowed_actions=allowed_actions,
    )


async def _validate_classroom_course_attachment(
    *,
    teacher_id: str,
    course_id: str,
    lesson_id: str | None,
) -> None:
    await studio_authority.get_course_for_teacher_or_404(
        course_id,
        teacher_id,
    )
    if lesson_id is None:
        return

    lesson = await studio_authority.get_lesson_for_teacher_or_404(
        lesson_id,
        teacher_id,
    )
    lesson_course_id = str(lesson.get("course_id") or "").strip()
    if lesson_course_id != str(course_id):
        raise ClassroomLessonCourseMismatchError(
            "lesson_id must belong to classroom course_id"
        )


def _emit_substrate_alignment_event(
    *,
    event_type: str,
    result: str,
    authority_class: str = "course_family_classroom_identity",
    course_group_id: str | None = None,
    classroom_id: str | None = None,
    conversation_id: str | None = None,
    root_thread_id: str | None = None,
    course_id: str | None = None,
    lesson_id: str | None = None,
) -> None:
    logger.info(
        "classroom_substrate_alignment_%s",
        event_type,
        extra={
            "classroom_substrate_alignment": {
                "event_type": event_type,
                "result": result,
                "authority_class": authority_class,
                "course_group_id": course_group_id,
                "classroom_id": classroom_id,
                "conversation_id": conversation_id,
                "root_thread_id": root_thread_id,
                "legacy_course_id": course_id,
                "legacy_lesson_id": lesson_id,
                "course_mutation": False,
                "lesson_mutation": False,
            }
        },
    )


async def _get_course_family_for_teacher_or_404(
    *,
    course_group_id: str,
    teacher_id: str,
) -> Mapping[str, object]:
    family = await courses_repo.get_course_family(course_group_id)
    if family is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course family not found",
        )
    if str(family.get("teacher_id") or "") != str(teacher_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not course family owner",
        )
    return family


async def _resolve_classroom_create_identity(
    payload: schemas.StudioClassroomCreateRequest,
    *,
    teacher_id: str,
) -> tuple[str, str | None, str | None]:
    requested_course_group_id = (
        str(payload.course_group_id) if payload.course_group_id is not None else None
    )
    legacy_course_id = str(payload.course_id) if payload.course_id is not None else None
    legacy_lesson_id = str(payload.lesson_id) if payload.lesson_id is not None else None

    legacy_course_group_id: str | None = None
    if legacy_course_id is not None:
        legacy_course = await studio_authority.get_course_for_teacher_or_404(
            legacy_course_id,
            teacher_id,
        )
        legacy_course_group_id = str(legacy_course.get("course_group_id") or "").strip()
        if not legacy_course_group_id:
            _emit_substrate_alignment_event(
                event_type="legacy_mapping_evaluated",
                result="denied_missing_course_group_id",
                course_id=legacy_course_id,
                lesson_id=legacy_lesson_id,
            )
            raise ClassroomCourseFamilyMismatchError(
                "course_id cannot be mapped to course_group_id"
            )
        _emit_substrate_alignment_event(
            event_type="legacy_mapping_evaluated",
            result="mapped",
            course_group_id=legacy_course_group_id,
            course_id=legacy_course_id,
            lesson_id=legacy_lesson_id,
        )

    if requested_course_group_id and legacy_course_group_id:
        if requested_course_group_id != legacy_course_group_id:
            _emit_substrate_alignment_event(
                event_type="ambiguous_legacy_mapping_denied",
                result="denied_mismatched_course_group_id",
                course_group_id=requested_course_group_id,
                course_id=legacy_course_id,
                lesson_id=legacy_lesson_id,
            )
            raise ClassroomCourseFamilyMismatchError(
                "course_id must belong to classroom course_group_id"
            )

    course_group_id = requested_course_group_id or legacy_course_group_id
    if not course_group_id:
        raise ClassroomCourseFamilyMismatchError("course_group_id is required")

    await _get_course_family_for_teacher_or_404(
        course_group_id=course_group_id,
        teacher_id=teacher_id,
    )

    if legacy_lesson_id is not None and legacy_course_id is None:
        raise ClassroomLessonCourseMismatchError("lesson_id requires course_id")

    if legacy_course_id is not None and legacy_lesson_id is not None:
        lesson = await studio_authority.get_lesson_for_teacher_or_404(
            legacy_lesson_id,
            teacher_id,
        )
        lesson_course_id = str(lesson.get("course_id") or "").strip()
        if lesson_course_id != legacy_course_id:
            raise ClassroomLessonCourseMismatchError(
                "lesson_id must belong to classroom course_id"
            )

    _emit_substrate_alignment_event(
        event_type="substrate_alignment_evaluated",
        result="accepted",
        course_group_id=course_group_id,
        course_id=legacy_course_id,
        lesson_id=legacy_lesson_id,
    )
    return course_group_id, legacy_course_id, legacy_lesson_id


def _canonical_course_group_id(row: Mapping[str, object]) -> str:
    course_group_id = str(row.get("course_group_id") or "").strip()
    if not course_group_id:
        _emit_substrate_alignment_event(
            event_type="substrate_alignment_evaluated",
            result="denied_missing_course_group_id",
            classroom_id=str(row.get("id") or row.get("classroom_id") or "") or None,
            course_id=str(row.get("course_id") or "") or None,
            lesson_id=str(row.get("lesson_id") or "") or None,
        )
        raise ClassroomCanonicalIdentityMissingError(
            "classroom course_group_id is required"
        )
    return course_group_id


async def create_classroom(
    payload: schemas.StudioClassroomCreateRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomCreateResponse:
    course_group_id, course_id, lesson_id = await _resolve_classroom_create_identity(
        payload,
        teacher_id=teacher_id,
    )
    existing_classroom = await classrooms_repo.get_current_classroom_by_course_group_id(
        course_group_id
    )
    if existing_classroom is not None:
        _emit_substrate_alignment_event(
            event_type="substrate_alignment_evaluated",
            result="denied_existing_current_classroom",
            course_group_id=course_group_id,
            classroom_id=str(existing_classroom.get("id") or "") or None,
            course_id=course_id,
            lesson_id=lesson_id,
        )
        raise ClassroomCourseFamilyAlreadyExistsError("course_family_classroom_exists")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            classroom = await classrooms_repo.create_classroom(
                course_group_id=course_group_id,
                course_id=course_id,
                lesson_id=lesson_id,
                owner_subject_id=teacher_id,
                created_by_subject_id=teacher_id,
                lifecycle_status=payload.classroom_status,
                conn=conn,
            )
            await classrooms_repo.create_active_teacher_participant(
                classroom_id=str(classroom["id"]),
                subject_id=teacher_id,
                created_by_subject_id=teacher_id,
                updated_by_subject_id=teacher_id,
                conn=conn,
            )
            conversation_identity = (
                await conversation_repo.ensure_classroom_conversation_identity(
                    classroom_id=str(classroom["id"]),
                    conn=conn,
                )
            )
            _emit_substrate_alignment_event(
                event_type="conversation_identity_bootstrapped",
                result="accepted",
                authority_class="classroom_conversation_identity",
                course_group_id=course_group_id,
                classroom_id=str(classroom["id"]),
                conversation_id=str(conversation_identity["conversation_id"]),
                root_thread_id=str(conversation_identity["root_thread_id"]),
                course_id=course_id,
                lesson_id=lesson_id,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return schemas.StudioClassroomCreateResponse(
        classroom=_classroom_response(classroom),
    )


async def create_scheduled_session(
    classroom_id: str,
    payload: schemas.StudioClassroomSessionCreateRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomSessionCreateResponse:
    if payload.scheduled_start_at >= payload.scheduled_end_at:
        raise ClassroomScheduleValidationError(
            "scheduled_start_at must be before scheduled_end_at"
        )

    classroom = await classrooms_repo.get_classroom_by_id(classroom_id)
    if classroom is None:
        raise ClassroomNotFoundError("classroom_not_found")
    if classroom.get("lifecycle_status") == "archived":
        raise ClassroomArchivedError("classroom_archived")

    course_group_id = _canonical_course_group_id(classroom)
    await _get_course_family_for_teacher_or_404(
        course_group_id=course_group_id,
        teacher_id=teacher_id,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            locked_classroom = await classrooms_repo.get_classroom_by_id_for_update(
                classroom_id,
                conn=conn,
            )
            if locked_classroom is None:
                raise ClassroomNotFoundError("classroom_not_found")
            if locked_classroom.get("lifecycle_status") == "archived":
                raise ClassroomArchivedError("classroom_archived")
            locked_course_group_id = _canonical_course_group_id(locked_classroom)
            if locked_course_group_id != course_group_id:
                raise ClassroomCourseFamilyMismatchError(
                    "classroom course_group_id changed during scheduling"
                )

            schedule = await classrooms_repo.create_schedule(
                classroom_id=str(locked_classroom["id"]),
                scheduled_start_at=payload.scheduled_start_at,
                scheduled_end_at=payload.scheduled_end_at,
                schedule_status="scheduled",
                conn=conn,
            )
            session = await classrooms_repo.create_session(
                classroom_id=str(locked_classroom["id"]),
                schedule_id=str(schedule["id"]),
                lifecycle_status="scheduled",
                conn=conn,
            )
            created_event = await classrooms_repo.append_session_lifecycle_event(
                session_id=str(session["id"]),
                classroom_id=str(locked_classroom["id"]),
                event_type="created",
                previous_lifecycle_status=None,
                next_lifecycle_status="draft",
                actor_subject_id=teacher_id,
                conn=conn,
            )
            scheduled_event = await classrooms_repo.append_session_lifecycle_event(
                session_id=str(session["id"]),
                classroom_id=str(locked_classroom["id"]),
                event_type="scheduled",
                previous_lifecycle_status="draft",
                next_lifecycle_status="scheduled",
                actor_subject_id=teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    latest_sequence = int(scheduled_event["session_event_sequence"])
    return schemas.StudioClassroomSessionCreateResponse(
        classroom=_classroom_response(locked_classroom),
        schedule=_schedule_summary(schedule),
        session=_session_summary(
            session_row=session,
            schedule_row=schedule,
            latest_session_event_sequence=latest_sequence,
        ),
        events=[
            _event_summary(created_event),
            _event_summary(scheduled_event),
        ],
    )


def _gathering_end_at(
    payload: schemas.StudioClassroomGatheringRequest,
):
    return payload.starts_at + timedelta(minutes=payload.duration_minutes)


async def _resolved_audience_definition(
    *,
    classroom_id: str,
    payload: schemas.StudioClassroomGatheringRequest,
    teacher_id: str,
    conn: Any,
) -> schemas.StudioGatheringAudienceDefinitionRequest:
    confirmation = payload.audience_confirmation
    if confirmation is None:
        raise ClassroomAudienceConfirmationRequiredError(
            "audience_confirmation_required"
        )

    confirmed_learner_ids = [str(item) for item in confirmation.learner_subject_ids]
    try:
        resolved = await gathering_audience_preview.preview(
            classroom_id=classroom_id,
            selection=payload.audience_selection,
            audience=payload.audience,
            teacher_id=teacher_id,
            conn=conn,
        )
    except gathering_audience_preview.AudiencePreviewSelectionError as exc:
        # Fail closed. A selection that covers nothing must not quietly fall
        # back to the current Classroom — that is the silent narrowing this
        # surface already suffers from when nothing is ticked at all.
        raise ClassroomScheduleValidationError(str(exc)) from exc
    except gathering_audience_preview.AudiencePreviewUnresolvableError as exc:
        raise ClassroomScheduleValidationError(str(exc)) from exc

    if not resolved.is_registered_invitation and (
        gathering_audience_preview.fingerprint_for_learner_ids(confirmed_learner_ids)
        != confirmation.audience_fingerprint
    ):
        # The confirmation contradicts itself. Nothing here can be trusted to
        # describe what she was shown, so there is no confirmed audience.
        raise ClassroomAudienceConfirmationMismatchError(
            "audience_confirmation_fingerprint_mismatch"
        )

    if resolved.audience_fingerprint != confirmation.audience_fingerprint:
        if resolved.is_registered_invitation:
            raise ClassroomAudienceConfirmationStaleError(
                gathering_audience_preview.AudienceDifference((), (), (), ()),
                resolved=resolved,
            )
        difference = await gathering_audience_preview.describe_difference(
            confirmed_learner_ids=confirmed_learner_ids,
            confirmed_classroom_ids=[
                str(item) for item in confirmation.classroom_ids
            ],
            resolved=resolved,
            teacher_id=teacher_id,
            conn=conn,
        )
        raise ClassroomAudienceConfirmationStaleError(difference, resolved=resolved)

    return schemas.StudioGatheringAudienceDefinitionRequest(
        audience_type=resolved.audience_type,
        criteria=dict(resolved.criteria),
    )


async def _gathering_identity_payload(
    *,
    classroom_id: str,
    payload: schemas.StudioClassroomGatheringRequest,
    action: str,
    teacher_id: str,
    conn: Any,
) -> schemas.StudioGatheringIdentityRequest:
    return schemas.StudioGatheringIdentityRequest(
        request_id=f"tcg:{action}:{uuid4().hex}",
        title=payload.title,
        description=payload.description,
        starts_at=payload.starts_at,
        duration_minutes=payload.duration_minutes,
        audience=await _resolved_audience_definition(
            classroom_id=classroom_id,
            payload=payload,
            teacher_id=teacher_id,
            conn=conn,
        ),
    )


def _teacher_classroom_gathering_metadata(
    *,
    classroom_id: str,
) -> dict[str, object]:
    return {
        "authority_phase": "CG.7",
        "teacher_classroom_intent_surface": True,
        "compatibility_classroom_schedule_id": True,
        "source_classroom_id": classroom_id,
        "audience_definition_only": True,
    }


def _audience_resolution_handoff_payload(
    *,
    action: str,
) -> schemas.StudioAudienceResolutionRequest:
    return schemas.StudioAudienceResolutionRequest(
        request_id=f"tcg:{action}:audience_resolution:{uuid4().hex}",
    )


async def create_gathering(
    classroom_id: str,
    payload: schemas.StudioClassroomGatheringRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomGatheringMutationResponse:
    scheduled_end_at = _gathering_end_at(payload)
    if payload.starts_at >= scheduled_end_at:
        raise ClassroomScheduleValidationError("gathering start must be before end")

    classroom = await classrooms_repo.get_classroom_by_id(classroom_id)
    if classroom is None:
        raise ClassroomNotFoundError("classroom_not_found")
    if classroom.get("lifecycle_status") == "archived":
        raise ClassroomArchivedError("classroom_archived")

    course_group_id = _canonical_course_group_id(classroom)
    await _get_course_family_for_teacher_or_404(
        course_group_id=course_group_id,
        teacher_id=teacher_id,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            if (
                payload.audience_selection
                and payload.audience_selection.all_registered_accounts
            ):
                await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            locked_classroom = await classrooms_repo.get_classroom_by_id_for_update(
                classroom_id,
                conn=conn,
            )
            if locked_classroom is None:
                raise ClassroomNotFoundError("classroom_not_found")
            if locked_classroom.get("lifecycle_status") == "archived":
                raise ClassroomArchivedError("classroom_archived")
            locked_course_group_id = _canonical_course_group_id(locked_classroom)
            if locked_course_group_id != course_group_id:
                raise ClassroomCourseFamilyMismatchError(
                    "classroom course_group_id changed during gathering scheduling"
                )

            canonical_gathering = (
                await gathering_identity_service.create_gathering_in_transaction(
                    await _gathering_identity_payload(
                        classroom_id=str(locked_classroom["id"]),
                        payload=payload,
                        action="create",
                        teacher_id=teacher_id,
                        conn=conn,
                    ),
                    teacher_id=teacher_id,
                    conn=conn,
                    teacher_intent_metadata=_teacher_classroom_gathering_metadata(
                        classroom_id=str(locked_classroom["id"])
                    ),
                )
            )
            schedule = await classrooms_repo.create_schedule(
                schedule_id=str(canonical_gathering.gathering.gathering_id),
                classroom_id=str(locked_classroom["id"]),
                title=payload.title,
                description=payload.description,
                scheduled_start_at=payload.starts_at,
                scheduled_end_at=scheduled_end_at,
                schedule_status="scheduled",
                conn=conn,
            )
            session = await classrooms_repo.create_session(
                classroom_id=str(locked_classroom["id"]),
                schedule_id=str(schedule["id"]),
                lifecycle_status="scheduled",
                conn=conn,
            )
            await classrooms_repo.append_session_lifecycle_event(
                session_id=str(session["id"]),
                classroom_id=str(locked_classroom["id"]),
                event_type="created",
                previous_lifecycle_status=None,
                next_lifecycle_status="draft",
                actor_subject_id=teacher_id,
                conn=conn,
            )
            await classrooms_repo.append_session_lifecycle_event(
                session_id=str(session["id"]),
                classroom_id=str(locked_classroom["id"]),
                event_type="scheduled",
                previous_lifecycle_status="draft",
                next_lifecycle_status="scheduled",
                actor_subject_id=teacher_id,
                conn=conn,
            )
            await audience_resolution_service.resolve_audience_in_transaction(
                str(canonical_gathering.gathering.gathering_id),
                _audience_resolution_handoff_payload(action="create"),
                teacher_id=teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    logger.info(
        "teacher_classroom_gathering_created",
        extra={
            "teacher_classroom_gathering": {
                "event_type": "gathering_created",
                "classroom_id": classroom_id,
                "gathering_id": str(schedule["id"]),
                "teacher_id": teacher_id,
                "session_identity_authority": False,
                "provider_authority": False,
            }
        },
    )
    return schemas.StudioClassroomGatheringMutationResponse(
        classroom=_classroom_response(locked_classroom),
        gathering=_gathering_summary(schedule),
    )


async def update_gathering(
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomGatheringRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomGatheringMutationResponse:
    scheduled_end_at = _gathering_end_at(payload)
    if payload.starts_at >= scheduled_end_at:
        raise ClassroomScheduleValidationError("gathering start must be before end")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            if (
                payload.audience_selection
                and payload.audience_selection.all_registered_accounts
            ):
                await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            schedule = await classrooms_repo.get_schedule_by_id_for_update(
                classroom_id=classroom_id,
                schedule_id=gathering_id,
                conn=conn,
            )
            if schedule is None:
                raise ClassroomGatheringNotFoundError("classroom_gathering_not_found")
            if schedule.get("classroom_lifecycle_status") == "archived":
                raise ClassroomArchivedError("classroom_archived")
            await _get_course_family_for_teacher_or_404(
                course_group_id=_canonical_course_group_id(schedule),
                teacher_id=teacher_id,
            )
            if str(schedule.get("schedule_status")) != "scheduled":
                raise ClassroomScheduleValidationError(
                    "classroom_gathering_not_editable"
                )

            session_evidence = await classrooms_repo.list_session_evidence_for_schedule(
                classroom_id=classroom_id,
                schedule_id=gathering_id,
                conn=conn,
            )
            if any(
                str(row.get("lifecycle_status")) in {"live", "ended", "cancelled"}
                for row in session_evidence
            ):
                raise ClassroomScheduleValidationError(
                    "classroom_gathering_not_editable"
                )

            updated = await classrooms_repo.update_schedule(
                classroom_id=classroom_id,
                schedule_id=gathering_id,
                title=payload.title,
                description=payload.description,
                scheduled_start_at=payload.starts_at,
                scheduled_end_at=scheduled_end_at,
                conn=conn,
            )
            if updated is None:
                raise ClassroomGatheringNotFoundError("classroom_gathering_not_found")
            await gathering_identity_service.update_gathering_in_transaction(
                gathering_id,
                await _gathering_identity_payload(
                    classroom_id=classroom_id,
                    payload=payload,
                    action="update",
                    teacher_id=teacher_id,
                    conn=conn,
                ),
                teacher_id=teacher_id,
                conn=conn,
                create_if_missing=True,
                teacher_intent_metadata=_teacher_classroom_gathering_metadata(
                    classroom_id=classroom_id
                ),
            )
            await audience_resolution_service.resolve_audience_in_transaction(
                gathering_id,
                _audience_resolution_handoff_payload(action="update"),
                teacher_id=teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    logger.info(
        "teacher_classroom_gathering_updated",
        extra={
            "teacher_classroom_gathering": {
                "event_type": "gathering_updated",
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "teacher_id": teacher_id,
                "session_identity_authority": False,
                "provider_authority": False,
            }
        },
    )
    return schemas.StudioClassroomGatheringMutationResponse(
        classroom=_classroom_response_from_schedule(schedule),
        gathering=_gathering_summary(updated),
    )


async def cancel_gathering(
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomGatheringCancelRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomGatheringMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            schedule = await classrooms_repo.get_schedule_by_id_for_update(
                classroom_id=classroom_id,
                schedule_id=gathering_id,
                conn=conn,
            )
            if schedule is None:
                raise ClassroomGatheringNotFoundError("classroom_gathering_not_found")
            if schedule.get("classroom_lifecycle_status") == "archived":
                raise ClassroomArchivedError("classroom_archived")
            await _get_course_family_for_teacher_or_404(
                course_group_id=_canonical_course_group_id(schedule),
                teacher_id=teacher_id,
            )

            status_value = str(schedule.get("schedule_status"))
            if status_value == "cancelled":
                cancelled = dict(schedule)
            elif status_value in {"draft", "scheduled"}:
                previous_sessions = (
                    await classrooms_repo.list_session_evidence_for_schedule(
                        classroom_id=classroom_id,
                        schedule_id=gathering_id,
                        conn=conn,
                    )
                )
                previous_status_by_session_id = {
                    str(row["id"]): str(row["lifecycle_status"])
                    for row in previous_sessions
                }
                updated = await classrooms_repo.update_schedule_status(
                    classroom_id=classroom_id,
                    schedule_id=gathering_id,
                    schedule_status="cancelled",
                    conn=conn,
                )
                if updated is None:
                    raise ClassroomGatheringNotFoundError(
                        "classroom_gathering_not_found"
                    )
                cancelled = dict(updated)
                cancelled_sessions = (
                    await classrooms_repo.cancel_scheduled_sessions_for_schedule(
                        classroom_id=classroom_id,
                        schedule_id=gathering_id,
                        conn=conn,
                    )
                )
                for session in cancelled_sessions:
                    await classrooms_repo.append_session_lifecycle_event(
                        session_id=str(session["id"]),
                        classroom_id=classroom_id,
                        event_type="cancelled",
                        previous_lifecycle_status=previous_status_by_session_id.get(
                            str(session["id"]),
                            "scheduled",
                        ),
                        next_lifecycle_status="cancelled",
                        actor_subject_id=teacher_id,
                        reason_code=payload.reason_code,
                        conn=conn,
                    )
            else:
                raise ClassroomScheduleValidationError(
                    "classroom_gathering_not_cancellable"
                )
            await gathering_identity_service.cancel_gathering_in_transaction(
                gathering_id,
                schemas.StudioGatheringCancelRequest(
                    request_id=f"tcg:cancel:{uuid4().hex}",
                    reason_code=payload.reason_code,
                ),
                teacher_id=teacher_id,
                conn=conn,
                missing_ok=True,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    logger.info(
        "teacher_classroom_gathering_cancelled",
        extra={
            "teacher_classroom_gathering": {
                "event_type": "gathering_cancelled",
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "teacher_id": teacher_id,
                "session_identity_authority": False,
                "provider_authority": False,
            }
        },
    )
    return schemas.StudioClassroomGatheringMutationResponse(
        classroom=_classroom_response_from_schedule(schedule),
        gathering=_gathering_summary(cancelled),
    )


def _single_runtime_session(
    rows: list[Mapping[str, object]],
) -> Mapping[str, object]:
    if len(rows) != 1:
        raise ClassroomLiveTransitionError("classroom_live_runtime_ambiguous")
    return rows[0]


def _live_action_event_type(
    *,
    action: schemas.StudioClassroomLiveAction,
    previous_status: str,
) -> str:
    if action == "prepare_live":
        return "correction_recorded"
    if action == "start_live":
        return "started" if previous_status == "scheduled" else "correction_recorded"
    if action == "end_live":
        return "ended"
    if action == "abort_live":
        return "cancelled"
    raise ClassroomLiveTransitionError("unsupported_classroom_live_action")


def _live_action_reason_code(
    *,
    action: schemas.StudioClassroomLiveAction,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
) -> str:
    if payload.reason_code:
        return payload.reason_code
    return {
        "prepare_live": "teacher_live_prepare",
        "start_live": "teacher_live_start",
        "end_live": "teacher_live_end",
        "abort_live": "teacher_live_abort",
    }[action]


def _live_action_transition(
    action: schemas.StudioClassroomLiveAction,
) -> tuple[tuple[str, ...], str]:
    if action == "prepare_live":
        return (("scheduled",), "draft")
    if action == "start_live":
        return (("draft", "scheduled"), "live")
    if action == "end_live":
        return (("live",), "ended")
    if action == "abort_live":
        return (("draft", "scheduled"), "cancelled")
    raise ClassroomLiveTransitionError("unsupported_classroom_live_action")


async def _transition_live_lifecycle(
    *,
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    teacher_id: str | None,
    action: schemas.StudioClassroomLiveAction,
    event_metadata: Mapping[str, object] | None = None,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    # `teacher_id is None` means an automated system transition: there is no human
    # principal to authorize against and none is attributed. Every other step of
    # this function -- guards, recording obligation, provider shutdown mapping,
    # lifecycle event, post-commit provider delete -- is identical for both
    # actors, so automated closure runs the canonical end path, not a copy of it.
    allowed_previous_statuses, next_lifecycle_status = _live_action_transition(action)
    recording_command_id: str | None = None
    recording_obligation_disposition: str | None = None
    provider_effect_observed = False

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            schedule = await classrooms_repo.get_schedule_by_id_for_update(
                classroom_id=classroom_id,
                schedule_id=gathering_id,
                conn=conn,
            )
            if schedule is None:
                raise ClassroomGatheringNotFoundError("classroom_gathering_not_found")
            if schedule.get("classroom_lifecycle_status") == "archived":
                raise ClassroomArchivedError("classroom_archived")
            if schedule.get("schedule_status") == "cancelled":
                raise ClassroomLiveTransitionError("classroom_gathering_cancelled")

            if teacher_id is not None:
                await _get_course_family_for_teacher_or_404(
                    course_group_id=_canonical_course_group_id(schedule),
                    teacher_id=teacher_id,
                )

            sessions = (
                await classrooms_repo.list_session_evidence_for_schedule_for_update(
                    classroom_id=classroom_id,
                    schedule_id=gathering_id,
                    conn=conn,
                )
            )
            session = _single_runtime_session(sessions)
            session_id = str(session["id"])

            existing_event = (
                await classrooms_repo.get_session_lifecycle_event_by_request_id(
                    session_id=session_id,
                    request_id=payload.request_id,
                    conn=conn,
                )
            )
            if existing_event is not None:
                if (
                    existing_event.get("next_lifecycle_status") == next_lifecycle_status
                    and session.get("lifecycle_status") == next_lifecycle_status
                ):
                    await conn.commit()
                    projection = (
                        await classroom_live_projection_service.read_live_projection(
                            classroom_id
                        )
                    )
                    return _live_lifecycle_action_response(projection)
                raise ClassroomLifecycleRequestConflictError(
                    "classroom_lifecycle_request_conflict"
                )

            previous_status = str(session["lifecycle_status"])
            if previous_status not in allowed_previous_statuses:
                raise ClassroomLiveTransitionError("invalid_classroom_live_transition")

            reason_code = _live_action_reason_code(action=action, payload=payload)
            if action == "start_live":
                provider_decision = await _create_provider_room_before_live_start(
                    classroom_id=classroom_id,
                    gathering_id=gathering_id,
                    reason_code=reason_code,
                    conn=conn,
                )
                provider_effect_observed = provider_decision.provider_effect_observed
            elif action == "end_live":
                recording_obligation = (
                    await gathering_recording_service.ensure_end_live_obligation(
                        gathering_id=gathering_id,
                        actor_subject_id=teacher_id,
                        request_id=f"{payload.request_id}:recording_end_live",
                        conn=conn,
                    )
                )
                recording_command_id = recording_obligation.command_id
                recording_obligation_disposition = recording_obligation.disposition
                await classroom_provider_room_lifecycle_service.prepare_provider_room_shutdown_for_live(
                    classroom_id=classroom_id,
                    gathering_id=gathering_id,
                    reason_code=reason_code,
                    authorized_live_state="live",
                    conn=conn,
                )

            updated_session = await classrooms_repo.update_session_lifecycle_state(
                session_id=session_id,
                lifecycle_status=next_lifecycle_status,
                conn=conn,
            )
            event_type = _live_action_event_type(
                action=action,
                previous_status=previous_status,
            )
            await classrooms_repo.append_session_lifecycle_event(
                session_id=session_id,
                classroom_id=classroom_id,
                event_type=event_type,
                previous_lifecycle_status=previous_status,
                next_lifecycle_status=next_lifecycle_status,
                actor_subject_id=teacher_id,
                reason_code=reason_code,
                request_id=payload.request_id,
                metadata=event_metadata,
                conn=conn,
            )
            await conn.commit()
        except Exception as exc:
            await conn.rollback()
            cleanup_required = provider_effect_observed or bool(
                getattr(exc, "provider_effect_observed", False)
            )
            if action == "start_live" and cleanup_required:
                try:
                    await classroom_provider_room_lifecycle_service.cleanup_provider_room_after_failed_start(
                        classroom_id=classroom_id,
                        gathering_id=gathering_id,
                    )
                except Exception:
                    logger.exception(
                        "teacher_classroom_live_failed_start_cleanup_deferred",
                        extra={
                            "teacher_classroom_live": {
                                "event_type": "failed_start_cleanup_deferred",
                                "classroom_id": classroom_id,
                                "gathering_id": gathering_id,
                                "provider_authority": False,
                                "provider_identifier_logged": False,
                                "live_lifecycle_rollback": True,
                            }
                        },
                    )
            raise

    logger.info(
        "teacher_classroom_live_lifecycle_transitioned",
        extra={
            "teacher_classroom_live": {
                "event_type": "live_lifecycle_transition_completed",
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "teacher_id": teacher_id,
                "action": action,
                "previous_lifecycle_status": previous_status,
                "next_lifecycle_status": updated_session["lifecycle_status"],
                "session_identity_authority": False,
                "provider_authority": False,
                "recording_obligation_disposition": recording_obligation_disposition,
                "recording_mutation": action == "end_live"
                and recording_obligation_disposition != "no_recording",
                "replay_mutation": False,
            }
        },
    )
    if action == "end_live":
        if recording_command_id and settings.recording_provider_runtime_enabled:
            try:
                await gathering_recording_provider_service.dispatch_semantic_command(
                    recording_command_id
                )
            except Exception:
                logger.warning(
                    "teacher_classroom_live_recording_dispatch_deferred",
                    extra={
                        "teacher_classroom_live": {
                            "event_type": "recording_dispatch_deferred",
                            "recording_command_identifier_logged": False,
                            "provider_identifier_logged": False,
                            "recording_obligation_durable": True,
                            "live_lifecycle_rollback": False,
                        }
                    },
                )
        await _shutdown_provider_room_after_live_end(
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            reason_code=reason_code,
        )
    projection = await classroom_live_projection_service.read_live_projection(
        classroom_id
    )
    return _live_lifecycle_action_response(projection)


AUTOMATIC_OVERTIME_CLOSURE_REASON_CODE = "automatic_overtime_closure"
AUTOMATIC_OVERTIME_CLOSURE_ACTOR_CLASS = "system"
AUTOMATIC_OVERTIME_CLOSURE_POLICY = "D-GRACE-LIVE-SESSION-CLOSURE-2026-07-28-v1"

GRACE_BOUND = "grace"
ABSOLUTE_CAP_BOUND = "absolute_cap"


def closure_bound_for_row(row: Mapping[str, object]) -> str:
    if row.get("grace_bound_passed"):
        return GRACE_BOUND
    if row.get("absolute_cap_passed"):
        return ABSOLUTE_CAP_BOUND
    return GRACE_BOUND


def automatic_overtime_closure_request_id(session_id: str) -> str:
    """Deterministic request identity for one session's automated closure.

    `classroom_session_events` carries UNIQUE (session_id, request_id), and the
    transition re-reads the event by request id before acting, so repeating the
    sweep over the same session is a no-op rather than a second transition.
    """
    return f"{AUTOMATIC_OVERTIME_CLOSURE_REASON_CODE}:{session_id}"


async def close_live_session_for_overtime(
    *,
    classroom_id: str,
    gathering_id: str,
    session_id: str,
    bound: str,
    trigger: str | None = None,
    closure_policy: str = AUTOMATIC_OVERTIME_CLOSURE_POLICY,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    metadata: dict[str, object] = {
        "actor_class": AUTOMATIC_OVERTIME_CLOSURE_ACTOR_CLASS,
        "actor_subject_id": None,
        "closure_policy": closure_policy,
        "closure_bound": bound,
        "automated": True,
    }
    if trigger is not None:
        metadata["closure_trigger"] = trigger
    return await _transition_live_lifecycle(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=schemas.StudioClassroomLiveLifecycleActionRequest(
            request_id=automatic_overtime_closure_request_id(session_id),
            reason_code=AUTOMATIC_OVERTIME_CLOSURE_REASON_CODE,
        ),
        teacher_id=None,
        action="end_live",
        event_metadata=metadata,
    )


STALE_START_RESOLUTION_POLICY = "D-STALE-START-RESOLVE-2026-07-30-v1"
STALE_START_RESOLUTION_TRIGGER = "start_live_stale_guard"


async def _auto_resolve_stale_live_sessions_before_start(
    *,
    classroom_id: str,
    gathering_id: str,
) -> None:
    rows = await classrooms_repo.list_overtime_live_sessions(
        grace_minutes=settings.classroom_overtime_closure_grace_minutes,
        absolute_cap_hours=settings.classroom_overtime_closure_absolute_cap_hours,
        limit=max(1, int(settings.classroom_overtime_closure_batch_size)),
        classroom_id=classroom_id,
        exclude_schedule_id=gathering_id,
    )
    for row in rows:
        stale_session_id = str(row["session_id"])
        stale_gathering_id = str(row["schedule_id"])
        bound = closure_bound_for_row(row)
        try:
            await close_live_session_for_overtime(
                classroom_id=classroom_id,
                gathering_id=stale_gathering_id,
                session_id=stale_session_id,
                bound=bound,
                trigger=STALE_START_RESOLUTION_TRIGGER,
                closure_policy=STALE_START_RESOLUTION_POLICY,
            )
        except Exception:
            logger.exception(
                "classroom_start_live_stale_resolution_failed",
                extra={
                    "classroom_start_live_stale_resolution": {
                        "event_type": "stale_resolution_failed",
                        "classroom_id": classroom_id,
                        "starting_gathering_id": gathering_id,
                        "stale_gathering_id": stale_gathering_id,
                        "stale_session_id": stale_session_id,
                        "closure_bound": bound,
                        "closure_trigger": STALE_START_RESOLUTION_TRIGGER,
                        "start_blocked": False,
                        "provider_authority": False,
                    }
                },
            )
            continue

        logger.info(
            "classroom_start_live_stale_resolution_completed",
            extra={
                "classroom_start_live_stale_resolution": {
                    "event_type": "stale_resolution_completed",
                    "classroom_id": classroom_id,
                    "starting_gathering_id": gathering_id,
                    "stale_gathering_id": stale_gathering_id,
                    "stale_session_id": stale_session_id,
                    "closure_bound": bound,
                    "closure_trigger": STALE_START_RESOLUTION_TRIGGER,
                    "actor_class": AUTOMATIC_OVERTIME_CLOSURE_ACTOR_CLASS,
                    "reason_code": AUTOMATIC_OVERTIME_CLOSURE_REASON_CODE,
                    "provider_authority": False,
                }
            },
        )


async def _create_provider_room_before_live_start(
    *,
    classroom_id: str,
    gathering_id: str,
    reason_code: str,
    conn: object,
) -> classroom_provider_room_lifecycle_service.ProviderRoomLifecycleDecision:
    try:
        decision = (
            await classroom_provider_room_lifecycle_service.create_provider_room_for_live(
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                reason_code=reason_code,
                authorized_live_state="opening",
                conn=conn,
            )
        )
    except Exception as exc:
        logger.warning(
            "teacher_classroom_live_provider_room_activation_failed",
            extra={
                "teacher_classroom_live": {
                    "event_type": "provider_room_activation_failed",
                    "classroom_id": classroom_id,
                    "gathering_id": gathering_id,
                    "provider_authority": False,
                    "provider_identifier_logged": False,
                    "live_lifecycle_committed": False,
                    "live_lifecycle_rollback": False,
                    "recording_mutation": False,
                    "replay_mutation": False,
                    "failure_class": type(exc).__name__,
                }
            },
        )
        raise _ProviderRoomActivationFailed(
            provider_effect_observed=bool(
                getattr(exc, "provider_effect_observed", False)
            )
        ) from exc
    logger.info(
        "teacher_classroom_live_provider_room_ready_before_live_commit",
        extra={
            "teacher_classroom_live": {
                "event_type": "provider_room_ready_before_live_commit",
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "provider_authority": False,
                "provider_identifier_logged": False,
                "provider_room_status": decision.status,
                "provider_room_reason_code": decision.reason_code,
            }
        },
    )
    return decision


async def _shutdown_provider_room_after_live_end(
    *,
    classroom_id: str,
    gathering_id: str,
    reason_code: str,
) -> None:
    try:
        decision = await classroom_provider_room_lifecycle_service.shutdown_provider_room_for_live(
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            reason_code=reason_code,
        )
    except Exception as exc:
        logger.warning(
            "teacher_classroom_live_provider_shutdown_deferred",
            extra={
                "teacher_classroom_live": {
                    "event_type": "provider_shutdown_deferred",
                    "classroom_id": classroom_id,
                    "gathering_id": gathering_id,
                    "provider_authority": False,
                    "provider_identifier_logged": False,
                    "live_lifecycle_rollback": False,
                    "recording_mutation": False,
                    "replay_mutation": False,
                    "failure_class": type(exc).__name__,
                }
            },
        )
        return

    logger.info(
        "teacher_classroom_live_provider_shutdown_completed",
        extra={
            "teacher_classroom_live": {
                "event_type": "provider_shutdown_completed",
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "room_mapping_id": decision.room_mapping_id,
                "provider_shutdown_status": decision.status,
                "provider_shutdown_reason_code": decision.reason_code,
                "provider_authority": False,
                "provider_identifier_logged": False,
                "live_lifecycle_rollback": False,
                "recording_mutation": False,
                "replay_mutation": False,
            }
        },
    )


async def prepare_live(
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    return await _transition_live_lifecycle(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        action="prepare_live",
    )


async def start_live(
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    await _auto_resolve_stale_live_sessions_before_start(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    return await _transition_live_lifecycle(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        action="start_live",
    )


async def end_live(
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    return await _transition_live_lifecycle(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        action="end_live",
    )


async def abort_live(
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    return await _transition_live_lifecycle(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        action="abort_live",
    )


async def _transition_session_lifecycle(
    *,
    session_id: str,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    teacher_id: str,
    event_type: str,
    allowed_previous_statuses: tuple[str, ...],
    next_lifecycle_status: str,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    session = await classrooms_repo.get_session_by_id(session_id)
    if session is None:
        raise ClassroomSessionNotFoundError("classroom_session_not_found")
    if session.get("classroom_lifecycle_status") == "archived":
        raise ClassroomArchivedError("classroom_archived")

    await _get_course_family_for_teacher_or_404(
        course_group_id=_canonical_course_group_id(session),
        teacher_id=teacher_id,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            locked_session = await classrooms_repo.get_session_by_id_for_update(
                session_id,
                conn=conn,
            )
            if locked_session is None:
                raise ClassroomSessionNotFoundError("classroom_session_not_found")
            if locked_session.get("classroom_lifecycle_status") == "archived":
                raise ClassroomArchivedError("classroom_archived")
            _canonical_course_group_id(locked_session)

            existing_event = (
                await classrooms_repo.get_session_lifecycle_event_by_request_id(
                    session_id=session_id,
                    request_id=payload.request_id,
                    conn=conn,
                )
            )
            if existing_event is not None:
                if (
                    existing_event.get("event_type") == event_type
                    and existing_event.get("next_lifecycle_status")
                    == next_lifecycle_status
                    and locked_session.get("lifecycle_status") == next_lifecycle_status
                ):
                    await conn.commit()
                    return _lifecycle_action_response(
                        session_row=locked_session,
                        event_row=existing_event,
                    )
                raise ClassroomLifecycleRequestConflictError(
                    "classroom_lifecycle_request_conflict"
                )

            previous_status = str(locked_session["lifecycle_status"])
            if previous_status not in allowed_previous_statuses:
                raise ClassroomSessionTransitionError(
                    "invalid_classroom_session_transition"
                )

            updated_session = await classrooms_repo.update_session_lifecycle_state(
                session_id=session_id,
                lifecycle_status=next_lifecycle_status,
                conn=conn,
            )
            event = await classrooms_repo.append_session_lifecycle_event(
                session_id=session_id,
                classroom_id=str(locked_session["classroom_id"]),
                event_type=event_type,
                previous_lifecycle_status=previous_status,
                next_lifecycle_status=next_lifecycle_status,
                actor_subject_id=teacher_id,
                reason_code=payload.reason_code,
                request_id=payload.request_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return _lifecycle_action_response(
        session_row=updated_session,
        event_row=event,
    )


async def start_session(
    session_id: str,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    return await _transition_session_lifecycle(
        session_id=session_id,
        payload=payload,
        teacher_id=teacher_id,
        event_type="started",
        allowed_previous_statuses=("scheduled",),
        next_lifecycle_status="live",
    )


async def end_session(
    session_id: str,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    return await _transition_session_lifecycle(
        session_id=session_id,
        payload=payload,
        teacher_id=teacher_id,
        event_type="ended",
        allowed_previous_statuses=("live",),
        next_lifecycle_status="ended",
    )


async def cancel_session(
    session_id: str,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    return await _transition_session_lifecycle(
        session_id=session_id,
        payload=payload,
        teacher_id=teacher_id,
        event_type="cancelled",
        allowed_previous_statuses=("draft", "scheduled"),
        next_lifecycle_status="cancelled",
    )
