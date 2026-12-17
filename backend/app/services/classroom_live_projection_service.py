from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
from typing import Any, Mapping

from psycopg_pool import PoolClosed

from .. import schemas
from ..config import settings
from . import shared_gathering_broadcast_service


logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _empty_projection() -> schemas.ClassroomLiveProjection:
    return schemas.ClassroomLiveProjection(
        state="unavailable",
        visibility="visible",
        reason_code="live_unavailable",
    )


def _reason_for_state(
    state: schemas.ClassroomLiveState,
) -> schemas.ClassroomLiveReasonCode:
    return {
        "unavailable": "live_unavailable",
        "scheduled": "live_scheduled",
        "preparing": "live_preparing",
        "opening": "live_opening",
        "live": "live_active",
        "ending": "live_ending",
        "ended": "live_ended",
        "cancelled": "live_cancelled",
    }[state]


def _state_from_basis(
    *,
    row: Mapping[str, Any],
    now: datetime,
) -> schemas.ClassroomLiveState:
    starts_at = _as_aware_utc(row["scheduled_start_at"])  # type: ignore[arg-type]
    ends_at = _as_aware_utc(row["scheduled_end_at"])  # type: ignore[arg-type]
    schedule_status = _normalize_text(row.get("schedule_status"))
    session_lifecycle = _normalize_text(row.get("session_lifecycle_status"))

    if schedule_status == "cancelled" or session_lifecycle == "cancelled":
        return "cancelled"
    if session_lifecycle == "ended":
        return "ended"
    if session_lifecycle == "live":
        return "ending" if now >= ends_at else "live"
    if schedule_status == "draft" or session_lifecycle == "draft":
        return "preparing"
    if starts_at <= now < ends_at:
        return "opening"
    if now >= ends_at:
        return "ended"
    return "scheduled"


def _overtime_closure_pending(
    *,
    row: Mapping[str, Any],
    now: datetime,
) -> bool:
    if _normalize_text(row.get("session_lifecycle_status")) != "live":
        return False
    ends_at = _as_aware_utc(row["scheduled_end_at"])  # type: ignore[arg-type]
    grace = timedelta(minutes=settings.classroom_overtime_closure_grace_minutes)
    if now >= ends_at + grace:
        return True
    started_at = row.get("started_at")
    if started_at is not None:
        cap = timedelta(
            hours=settings.classroom_overtime_closure_absolute_cap_hours
        )
        if now >= _as_aware_utc(started_at) + cap:
            return True
    return False


def _projection_from_basis(
    *,
    row: Mapping[str, Any] | None,
    now: datetime,
) -> schemas.ClassroomLiveProjection:
    if row is None:
        return _empty_projection()

    state = _state_from_basis(row=row, now=now)
    reason_code = _reason_for_state(state)
    if state in ("live", "ending") and _overtime_closure_pending(row=row, now=now):
        state = "ending"
        reason_code = "live_overtime_closure_pending"
    return schemas.ClassroomLiveProjection(
        state=state,
        visibility="visible",
        reason_code=reason_code,
        gathering_id=row["gathering_id"],
        starts_at=_as_aware_utc(row["scheduled_start_at"]),  # type: ignore[arg-type]
        ends_at=_as_aware_utc(row["scheduled_end_at"]),  # type: ignore[arg-type]
    )


def allowed_teacher_live_actions(
    projection: schemas.ClassroomLiveProjection,
) -> list[schemas.StudioClassroomLiveAction]:
    if projection.state == "scheduled":
        return ["start_live", "abort_live"]
    if projection.state in {"preparing", "opening"}:
        return ["start_live", "abort_live"]
    if projection.state in {"live", "ending"}:
        return ["end_live"]
    return []


def _with_allowed_teacher_actions(
    projection: schemas.ClassroomLiveProjection,
    *,
    subject_role: str | None,
) -> schemas.ClassroomLiveProjection:
    if _normalize_text(subject_role) != "teacher":
        return projection
    return projection.model_copy(
        update={"allowed_actions": allowed_teacher_live_actions(projection)}
    )


def _emit_live_projection_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    gathering_id: str | None = None,
    subject_id: str | None = None,
    authority_source: str | None = None,
    state: str | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_live_projection_%s",
        event_type,
        extra={
            "classroom_live_projection": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "authority_source": authority_source,
                "state": state,
                "reason_code": reason_code,
                "provider_dependency": False,
                "provider_identifier_exposed": False,
                "transport_dependency": False,
                "transport_identifier_exposed": False,
                "frontend_authority": False,
                "replay_mutation": False,
                "home_mutation": False,
            }
        },
    )


async def read_live_projection(
    classroom_id: str,
    *,
    now: datetime | None = None,
) -> schemas.ClassroomLiveProjection:
    normalized_classroom_id = str(classroom_id or "").strip()
    evaluated_at = _as_aware_utc(now or _utc_now())
    shared_authority_source = "shared_gathering_broadcast"

    _emit_live_projection_event(
        event_type="live_projection_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        authority_source=shared_authority_source,
    )
    try:
        shared_service = shared_gathering_broadcast_service
        shared_projection = (
            await shared_service.read_teacher_projection_for_classroom(
                normalized_classroom_id,
                now=evaluated_at,
            )
        )
    except PoolClosed:
        shared_projection = None

    if shared_projection is not None:
        gathering_id = (
            str(shared_projection.gathering_id)
            if shared_projection.gathering_id
            else None
        )
        _emit_live_projection_event(
            event_type="authority_source_selected",
            result="accepted",
            classroom_id=normalized_classroom_id,
            gathering_id=gathering_id,
            authority_source=shared_authority_source,
            state=shared_projection.state,
            reason_code=shared_projection.reason_code,
        )
        _emit_live_projection_event(
            event_type="projection_completed",
            result=shared_projection.state,
            classroom_id=normalized_classroom_id,
            gathering_id=gathering_id,
            authority_source=shared_authority_source,
            state=shared_projection.state,
            reason_code=shared_projection.reason_code,
        )
        return shared_projection

    projection = _empty_projection()
    _emit_live_projection_event(
        event_type="live_unavailable",
        result="accepted",
        classroom_id=normalized_classroom_id,
        authority_source=shared_authority_source,
        state=projection.state,
        reason_code=projection.reason_code,
    )
    _emit_live_projection_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=normalized_classroom_id,
        authority_source=shared_authority_source,
        state=projection.state,
        reason_code=projection.reason_code,
    )
    return projection


async def read_live_state_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
    access_evaluation: Any | None = None,
) -> schemas.ClassroomLiveProjection | None:
    from . import classroom_projection_service

    evaluation = access_evaluation
    if evaluation is None:
        evaluation = await classroom_projection_service.read_classroom_access(
            classroom_id,
            user_id=user_id,
            subject_role=subject_role,
            app_entry_allowed=app_entry_allowed,
        )
    if evaluation is None or not evaluation.access.allowed:
        return None
    if _normalize_text(evaluation.access.role) == "learner":
        try:
            shared_service = shared_gathering_broadcast_service
            return (
                await shared_service.read_learner_projection_for_classroom(
                    str(evaluation.classroom["id"]),
                    learner_subject_id=user_id,
                )
            )
        except PoolClosed:
            pass
    return await read_live_projection(str(evaluation.classroom["id"]))


async def read_live_state_summary_for_entry_view(
    *,
    classroom_id: str,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomLiveProjection:
    if _normalize_text(subject_role) == "learner":
        try:
            shared_service = shared_gathering_broadcast_service
            return (
                await shared_service.read_learner_projection_for_classroom(
                    classroom_id,
                    learner_subject_id=user_id,
                )
            )
        except PoolClosed:
            pass
    projection = await read_live_projection(classroom_id)
    return _with_allowed_teacher_actions(projection, subject_role=subject_role)
