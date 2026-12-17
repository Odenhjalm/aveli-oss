from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Mapping

from .. import schemas
from ..repositories import classrooms as classrooms_repo


logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _empty_projection() -> schemas.ClassroomNextGatheringProjection:
    return schemas.ClassroomNextGatheringProjection(
        state="empty",
        visibility="visible",
        reason_code="next_gathering_empty",
    )


def _scheduled_projection(
    *,
    row: Mapping[str, object],
    now: datetime,
) -> schemas.ClassroomNextGatheringProjection:
    starts_at = _as_aware_utc(row["scheduled_start_at"])  # type: ignore[arg-type]
    ends_at = _as_aware_utc(row["scheduled_end_at"])  # type: ignore[arg-type]
    status = str(row.get("schedule_status") or "").strip().lower()

    if status == "cancelled":
        return schemas.ClassroomNextGatheringProjection(
            state="cancelled",
            visibility="visible",
            reason_code="next_gathering_cancelled",
            gathering_id=row["id"],
            title=row.get("title"),
            description=row.get("description"),
            starts_at=starts_at,
            ends_at=ends_at,
        )

    if status != "scheduled":
        return schemas.ClassroomNextGatheringProjection(
            state="unavailable",
            visibility="visible",
            reason_code="next_gathering_unavailable",
            gathering_id=row["id"],
            title=row.get("title"),
            description=row.get("description"),
            starts_at=starts_at,
            ends_at=ends_at,
        )

    if starts_at <= now < ends_at:
        return schemas.ClassroomNextGatheringProjection(
            state="unavailable",
            visibility="visible",
            reason_code="next_gathering_live_transition_deferred",
            gathering_id=row["id"],
            title=row.get("title"),
            description=row.get("description"),
            starts_at=starts_at,
            ends_at=ends_at,
        )

    countdown_seconds = max(0, int((starts_at - now).total_seconds()))
    return schemas.ClassroomNextGatheringProjection(
        state="scheduled",
        visibility="visible",
        reason_code="next_gathering_scheduled",
        gathering_id=row["id"],
        title=row.get("title"),
        description=row.get("description"),
        starts_at=starts_at,
        ends_at=ends_at,
        countdown_seconds=countdown_seconds,
        all_registered_accounts=bool(row.get("all_registered_accounts")),
    )


def _emit_next_gathering_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    gathering_id: str | None = None,
    subject_id: str | None = None,
    authority_source: str | None = None,
    legacy_session_evidence_count: int | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_next_gathering_%s",
        event_type,
        extra={
            "classroom_next_gathering": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "authority_source": authority_source,
                "legacy_session_evidence_count": legacy_session_evidence_count,
                "reason_code": reason_code,
                "course_mutation": False,
                "lesson_mutation": False,
                "session_identity_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def read_next_gathering_projection(
    classroom_id: str,
    *,
    now: datetime | None = None,
) -> schemas.ClassroomNextGatheringProjection:
    evaluated_at = _as_aware_utc(now or _utc_now())
    _emit_next_gathering_event(
        event_type="next_gathering_evaluated",
        result="started",
        classroom_id=classroom_id,
    )
    _emit_next_gathering_event(
        event_type="authority_source_selected",
        result="schedule_authority",
        classroom_id=classroom_id,
        authority_source="classroom_schedule",
    )

    schedule = await classrooms_repo.get_next_gathering_schedule(
        classroom_id=classroom_id,
        as_of=evaluated_at,
    )
    if schedule is None:
        projection = _empty_projection()
        _emit_next_gathering_event(
            event_type="legacy_session_evidence_used",
            result="absent",
            classroom_id=classroom_id,
            authority_source="classroom_schedule",
            legacy_session_evidence_count=0,
        )
        _emit_next_gathering_event(
            event_type="gathering_unavailable",
            result="empty",
            classroom_id=classroom_id,
            authority_source="classroom_schedule",
            reason_code=projection.reason_code,
        )
        _emit_next_gathering_event(
            event_type="projection_completed",
            result=projection.state,
            classroom_id=classroom_id,
            authority_source="classroom_schedule",
            reason_code=projection.reason_code,
        )
        return projection

    gathering_id = str(schedule["id"])
    session_evidence = await classrooms_repo.list_session_evidence_for_schedule(
        classroom_id=classroom_id,
        schedule_id=gathering_id,
    )
    _emit_next_gathering_event(
        event_type="legacy_session_evidence_used",
        result="present" if session_evidence else "absent",
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        authority_source="classroom_schedule",
        legacy_session_evidence_count=len(session_evidence),
    )

    projection = _scheduled_projection(row=schedule, now=evaluated_at)
    if projection.state == "cancelled":
        _emit_next_gathering_event(
            event_type="gathering_cancelled",
            result="accepted",
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            authority_source="classroom_schedule",
            legacy_session_evidence_count=len(session_evidence),
            reason_code=projection.reason_code,
        )
    elif projection.state == "unavailable":
        _emit_next_gathering_event(
            event_type="gathering_unavailable",
            result="accepted",
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            authority_source="classroom_schedule",
            legacy_session_evidence_count=len(session_evidence),
            reason_code=projection.reason_code,
        )
    else:
        _emit_next_gathering_event(
            event_type="gathering_resolved",
            result="accepted",
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            authority_source="classroom_schedule",
            legacy_session_evidence_count=len(session_evidence),
            reason_code=projection.reason_code,
        )
    _emit_next_gathering_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        authority_source="classroom_schedule",
        legacy_session_evidence_count=len(session_evidence),
        reason_code=projection.reason_code,
    )
    return projection


async def read_next_gathering_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
    now: datetime | None = None,
) -> schemas.ClassroomNextGatheringProjection | None:
    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
        app_entry_allowed=app_entry_allowed,
    )
    if evaluation is None or not evaluation.access.allowed:
        return None
    if evaluation.access.role == "learner":
        from . import learner_classroom_gathering_projection_service

        return await (
            learner_classroom_gathering_projection_service.read_projection_for_entry_view(
                str(evaluation.classroom["id"]),
                learner_subject_id=user_id,
                now=now,
            )
        )
    return await read_next_gathering_projection(
        str(evaluation.classroom["id"]),
        now=now,
    )
