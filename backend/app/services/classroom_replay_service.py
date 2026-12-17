from __future__ import annotations

import logging
from typing import Any, NoReturn

from .. import schemas


logger = logging.getLogger(__name__)

LEGACY_REPLAY_SURFACE_RETIRED_REASON = "legacy_classroom_replay_surface_retired"
LEGACY_REPLAY_QUARANTINE_AUTHORITY = "cg11_entry_legacy_replay_quarantine"


class ReplayNotFoundError(LookupError):
    pass


class ReplayForbiddenError(PermissionError):
    pass


class ReplayConflictError(RuntimeError):
    pass


class ReplayRetiredError(ReplayConflictError):
    pass


def _empty_projection() -> schemas.ClassroomReplayProjection:
    return schemas.ClassroomReplayProjection(
        state="unavailable",
        visibility="visible",
        reason_code="classroom.replay.unavailable",
        items=[],
        pending_count=0,
    )


def _empty_teacher_projection() -> schemas.StudioReplayTeacherProjection:
    return schemas.StudioReplayTeacherProjection(
        state="unavailable",
        reason_code="classroom.replay.unavailable",
        items=[],
    )


def _emit_replay_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    replay_id: str | None = None,
    recording_artifact_id: str | None = None,
    subject_id: str | None = None,
    media_asset_id: str | None = None,
    authority_source: str | None = None,
    state: str | None = None,
    reason_code: str | None = None,
    item_count: int | None = None,
) -> None:
    logger.info(
        "classroom_replay_%s",
        event_type,
        extra={
            "classroom_replay": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "replay_id": replay_id,
                "recording_artifact_id": recording_artifact_id,
                "subject_id": subject_id,
                "media_asset_id": media_asset_id,
                "authority_source": authority_source,
                "state": state,
                "reason_code": reason_code,
                "item_count": item_count,
                "provider_truth": False,
                "provider_url_exposed": False,
                "provider_recording_id_exposed": False,
                "provider_room_id_exposed": False,
                "storage_url_exposed": False,
                "storage_path_exposed": False,
                "frontend_authority": False,
                "conversation_mutation": False,
                "teacher_board_mutation": False,
                "course_material_mutation": False,
                "next_gathering_mutation": False,
                "live_projection_mutation": False,
                "home_mutation": False,
                "worker_mutation": False,
                "webhook_mutation": False,
                "token_mutation": False,
                "room_mapping_mutation": False,
            }
        },
    )


def record_legacy_replay_surface_quarantined(
    *,
    route_template: str,
    operation: str,
) -> None:
    """Record a privacy-safe CG11-ENTRY denial without entity identifiers."""

    _emit_replay_event(
        event_type="legacy_surface_quarantined",
        result="failed_closed",
        authority_source=LEGACY_REPLAY_QUARANTINE_AUTHORITY,
        reason_code=LEGACY_REPLAY_SURFACE_RETIRED_REASON,
    )
    logger.info(
        "classroom_replay_legacy_surface_boundary",
        extra={
            "classroom_replay_legacy_surface": {
                "route_template": str(route_template or "").strip()
                or "unresolved_legacy_replay_surface",
                "operation": str(operation or "").strip().upper() or "UNKNOWN",
                "result": "failed_closed",
                "reason_code": LEGACY_REPLAY_SURFACE_RETIRED_REASON,
                "authority_source": LEGACY_REPLAY_QUARANTINE_AUTHORITY,
                "entity_identifier_logged": False,
                "subject_identifier_logged": False,
                "provider_identifier_logged": False,
                "storage_coordinate_logged": False,
                "canonical_replay_mutation": False,
                "legacy_replay_mutation": False,
            }
        },
    )


def _retire_legacy_replay_operation(
    *,
    route_template: str,
    operation: str,
) -> NoReturn:
    record_legacy_replay_surface_quarantined(
        route_template=route_template,
        operation=operation,
    )
    raise ReplayRetiredError(LEGACY_REPLAY_SURFACE_RETIRED_REASON)


def _teacher_allowed(evaluation: Any) -> bool:
    return (
        evaluation.access.allowed
        and evaluation.access.role == "teacher"
        and evaluation.access.authority_source
        == "teacher_rights_course_family_ownership"
    )


async def _require_teacher_replay_access(
    classroom_id: str,
    teacher_id: str,
) -> Any:
    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=str(teacher_id or "").strip(),
        subject_role="teacher",
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise ReplayNotFoundError("classroom_not_found")
    allowed = _teacher_allowed(evaluation)
    _emit_replay_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if allowed else "denied",
        classroom_id=str(evaluation.classroom["id"]),
        subject_id=str(teacher_id or "").strip(),
        authority_source=evaluation.access.authority_source,
        reason_code=evaluation.access.reason_code,
    )
    if not allowed:
        raise ReplayForbiddenError("replay_forbidden")
    return evaluation


async def read_quarantined_replay_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomReplayProjection | None:
    """Preserve the authenticated product surface without legacy persistence."""

    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=str(user_id or "").strip(),
        subject_role=subject_role,
        app_entry_allowed=True,
    )
    if evaluation is None or not evaluation.access.allowed:
        return None
    # CG.11.6 Part B (gate rows 10-12): the learner's existing path consumes
    # the canonical composition instead of the quarantine's honest-empty
    # placeholder. The composition's typed reason codes keep a refusal and a
    # genuinely empty audience tellable apart; the shared schema stays as is.
    from . import learner_replay_surface_service

    answer = await learner_replay_surface_service.read_for_subject(
        classroom_id=classroom_id,
        learner_subject_id=str(user_id or "").strip(),
    )
    return answer.projection


async def read_replay_projection(
    classroom_id: str,
    *,
    user_id: str | None = None,
) -> schemas.ClassroomReplayProjection:
    _ = (classroom_id, user_id)
    record_legacy_replay_surface_quarantined(
        route_template="internal:classroom_replay_projection",
        operation="READ",
    )
    return _empty_projection()


async def read_replay_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomReplayProjection | None:
    return await read_quarantined_replay_for_subject(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
    )


async def read_replay_summary_for_entry_view(
    *,
    classroom_id: str,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomReplayProjection:
    # CG.11.6 §11.3: the learner's existing path is entry-view, not
    # `/classrooms/{id}/replay` — measured false in the client and in
    # Production traffic alike. The composition is consumed here, for the
    # learner audience alone (§4.8's wording); every other role keeps the
    # quarantine's honest-empty placeholder. Access is already decided at the
    # call site, so no second gate is opened on a surface that does not own
    # one.
    if str(subject_role or "").strip().lower() == "learner":
        from . import learner_replay_surface_service

        answer = await learner_replay_surface_service.read_for_subject(
            classroom_id=classroom_id,
            learner_subject_id=str(user_id or "").strip(),
        )
        return answer.projection
    record_legacy_replay_surface_quarantined(
        route_template="/classrooms/{classroom_id}/entry-view#replay",
        operation="COMPOSE",
    )
    return _empty_projection()


async def read_quarantined_teacher_replay_projection(
    classroom_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioReplayTeacherProjectionResponse:
    """Return an honest empty teacher surface after the existing access gate."""

    await _require_teacher_replay_access(classroom_id, teacher_id)
    record_legacy_replay_surface_quarantined(
        route_template="/studio/classrooms/{classroom_id}/replays",
        operation="GET",
    )
    return schemas.StudioReplayTeacherProjectionResponse(
        replay=_empty_teacher_projection()
    )


async def read_teacher_replay_projection(
    classroom_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioReplayTeacherProjectionResponse:
    return await read_quarantined_teacher_replay_projection(
        classroom_id,
        teacher_id=teacher_id,
    )


async def publish_replay(
    classroom_id: str,
    payload: schemas.StudioReplayPublishRequest,
    *,
    teacher_id: str,
) -> NoReturn:
    _ = (classroom_id, payload, teacher_id)
    _retire_legacy_replay_operation(
        route_template="/studio/classrooms/{classroom_id}/replays",
        operation="PUBLISH",
    )


async def hide_replay(
    classroom_id: str,
    replay_id: str,
    *,
    teacher_id: str,
) -> NoReturn:
    _ = (classroom_id, replay_id, teacher_id)
    _retire_legacy_replay_operation(
        route_template="/studio/classrooms/{classroom_id}/replays/{replay_id}/hide",
        operation="HIDE",
    )


async def archive_replay(
    classroom_id: str,
    replay_id: str,
    *,
    teacher_id: str,
) -> NoReturn:
    _ = (classroom_id, replay_id, teacher_id)
    _retire_legacy_replay_operation(
        route_template=(
            "/studio/classrooms/{classroom_id}/replays/{replay_id}/archive"
        ),
        operation="ARCHIVE",
    )


async def authorize_replay_media(
    classroom_id: str,
    replay_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> NoReturn:
    _ = (classroom_id, replay_id, user_id, subject_role)
    _retire_legacy_replay_operation(
        route_template="/classrooms/{classroom_id}/replay/{replay_id}/media",
        operation="DELIVER",
    )


async def sign_replay_media(authorization: Any) -> NoReturn:
    _ = authorization
    _retire_legacy_replay_operation(
        route_template="internal:legacy_replay_media_signing",
        operation="SIGN",
    )
