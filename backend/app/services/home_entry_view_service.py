from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import schemas
from ..config import settings
from ..db import pool
from ..logging_context import get_request_context
from ..repositories import audience_resolutions
from ..repositories import courses as courses_repo
from ..repositories import classrooms as classrooms_repo
from ..repositories import (
    intro_completion_special_offer_eligibilities as eligibility_repo,
)
from ..repositories import special_offers as special_offers_repo
from . import continue_learning_service
from . import classroom_projection_service
from . import courses_service
from . import celestial_gathering_timeline_service
from . import intro_exploration_recommendation_service
from . import intro_course_progression_service
from . import lesson_progression_navigation_service
from . import home_entry_view_observability
from . import special_offer_checkout_availability

logger = logging.getLogger(__name__)

_HOME_ENTRY_MAX_ONGOING_COURSES = 2
_HOME_ENTRY_MAX_CLASSROOMS = 12
_HOME_ENTRY_CELESTIAL_WINDOW_DAYS = 30
_HOME_ENTRY_CELESTIAL_MAX_EVENTS = 12
_HOME_ENTRY_CELESTIAL_GATHERING_LIMIT = 12
_HOME_ENTRY_CELESTIAL_NEXT_LESSON_RELEASE_LIMIT = 1
_HOME_ENTRY_CELESTIAL_SPECIAL_OFFER_LIMIT = 1
_HOME_ENTRY_CELESTIAL_PROJECTION_VERSION = "home_constellation_events_v1"
_HOME_ENTRY_CELESTIAL_DENSITY_POLICY_VERSION = "home_constellation_density_v2"
_HOME_ENTRY_CONTINUE_LABEL = "Forts\u00e4tt"
_HOME_ENTRY_START_LABEL = "B\u00f6rja"
_HOME_ENTRY_CONTINUE_LEARNING_UNAVAILABLE_REASON = "target_unavailable"
_HOME_ENTRY_CONTINUE_LEARNING_RECOVERY_REASON = "completion_order_blocked"
_HOME_ENTRY_NEXT_LESSON_RELEASE_TITLE = "N\u00e4sta lektion"
_HOME_ENTRY_INTRO_NEXT_STEP_KIND = "lesson_unlock"
_HOME_ENTRY_INTRO_NEXT_STEP_SOURCE_AUTHORITY = "intro_next_step"
_HOME_ENTRY_INTRO_COURSE_ENTRY_SOURCE_AUTHORITY = "intro_course_entry"
_HOME_ENTRY_INTRO_COURSE_ENTRY_ACTION_LABEL = "G\u00e5 till kursen"
_HOME_ENTRY_INTRO_COURSE_ENTRY_SUBTITLE_IGANG = "Din introkurs"
_HOME_ENTRY_INTRO_COURSE_ENTRY_SUBTITLE_LATEST = "Din senaste introkurs"
_HOME_ENTRY_INTRO_NEXT_STEP_REASON_EMITTED = "emitted"
_HOME_ENTRY_INTRO_NEXT_STEP_REASON_NO_OWN_COURSE = "no_own_igang_course"
_HOME_ENTRY_INTRO_NEXT_STEP_REASON_NO_OPEN_LESSON = "no_open_lesson"
_HOME_ENTRY_INTRO_NEXT_STEP_REASON_FALLBACK = "fallback_course_entry"
_HOME_ENTRY_INTRO_NEXT_STEP_REASON_SILENT = "silent"
_HOME_ENTRY_INTRO_COURSE_ENTRY_REASON_PURPLE_PRESENT = "purple_present"
_HOME_ENTRY_INTRO_SELECTION_EVENT_ID = "intro_selection_available"
_HOME_ENTRY_INTRO_SELECTION_SOURCE_AUTHORITY = "intro_selection_state"
_HOME_ENTRY_INTRO_SELECTION_SOURCE_ID = "current_user"
_HOME_ENTRY_INTRO_SELECTION_TITLE = "V\u00e4lj en introduktionskurs"
_HOME_ENTRY_INTRO_SELECTION_DESCRIPTION = (
    "I katalogen ser du alla som \u00e4r \u00f6ppna f\u00f6r dig."
)
# No label_text_id. It used to carry
# `learner_course_family_progression.cta.open_intro_selection`, whose catalog
# entry IS the sentence above that was removed \u2014 the lesson page renders that
# entry (and correctly, because that surface only appears after a completed
# course). The home card renders `label` and never resolves the id, so the
# pointer changed nothing on screen while it lived here; it was a copy of the
# false sentence bound to the surface, waiting for the first renderer that
# resolves ids.
_HOME_ENTRY_INTRO_SELECTION_ACTION_LABEL_TEXT_ID = None
_HOME_ENTRY_INTRO_SELECTION_ACTION_ROUTE = "/course-intro-redirect"
_HOME_ENTRY_LIVE_EVENT_ACTION_LABEL = "G\u00e5 till klassrummet"
_HOME_ENTRY_SPECIAL_OFFER_SOURCE_AUTHORITY = "intro_transition_milestone"
_HOME_ENTRY_SPECIAL_OFFER_ELIGIBILITY_SOURCE_AUTHORITY = "intro_transition_milestone"
_HOME_ENTRY_SPECIAL_OFFER_ACTION_LABEL_TEXT_ID = (
    "discovery.special_offer.cta.view_package"
)
_HOME_ENTRY_SPECIAL_OFFER_ACTION_LABEL = "Visa erbjudandet"
_HOME_ENTRY_SPECIAL_OFFER_OBSERVABILITY_EVENT = (
    "home_constellation_special_offer_evaluation"
)
_HOME_ENTRY_SPECIAL_OFFER_OBSERVABILITY_MESSAGE = (
    "HOME_CONSTELLATION_SPECIAL_OFFER_OBSERVABILITY"
)
_HOME_CONSTELLATION_SPECIAL_OFFER_MODE_DISABLED = "disabled"
_HOME_CONSTELLATION_SPECIAL_OFFER_MODE_SHADOW = "shadow"
_HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_DISABLED = "emit_disabled"
_HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_ACTION = "emit_action"
_HOME_CONSTELLATION_SPECIAL_OFFER_MODES = {
    _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_DISABLED,
    _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_SHADOW,
    _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_DISABLED,
    _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_ACTION,
}
_CELESTIAL_STATE_PRECEDENCE = {
    "current": 0,
    "upcoming": 1,
    "past": 2,
}
_CELESTIAL_CATEGORY_PRECEDENCE = {
    "lesson_release": 0,
    "special_offer": 1,
    "live_event": 2,
    "teacher_event": 3,
    "community_event": 4,
}


def _emit_home_classrooms_projection_event(
    *,
    event_type: str,
    result: str,
    subject_id: str | None = None,
    candidate_count: int | None = None,
    visible_count: int | None = None,
) -> None:
    logger.info(
        "home_classrooms_projection_%s",
        event_type,
        extra={
            "home_classrooms_projection": {
                "event_type": event_type,
                "result": result,
                "subject_id": subject_id,
                "candidate_count": candidate_count,
                "visible_count": visible_count,
                "home_owns_classroom_content": False,
                "client_authority": False,
            }
        },
    )


def _int_value(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _progress_percent(*, completed: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return completed / total


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _celestial_event_state(
    *,
    occurs_at: datetime,
    generated_at: datetime,
    ends_at: datetime | None = None,
) -> str:
    if occurs_at > generated_at:
        return "upcoming"
    if ends_at is not None and generated_at < ends_at:
        return "current"
    return "past"


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _home_constellation_special_offer_events_mode() -> str:
    mode = (
        str(
            getattr(settings, "home_constellation_special_offer_events_mode", "")
            or _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_DISABLED
        )
        .strip()
        .lower()
    )
    if mode in _HOME_CONSTELLATION_SPECIAL_OFFER_MODES:
        return mode
    return _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_DISABLED


def _count_home_special_offer_observability_reason(
    counts: dict[str, int],
    reason: str | None,
) -> None:
    normalized = str(reason or "unknown").strip().lower() or "unknown"
    counts[normalized] = counts.get(normalized, 0) + 1


def _home_special_offer_request_trace_id() -> str | None:
    request_id = _optional_text(get_request_context().get("request_id"))
    if request_id is None or len(request_id) > 128:
        return None
    return request_id


def _new_home_special_offer_observability_payload(*, mode: str) -> dict[str, Any]:
    return {
        "event": _HOME_ENTRY_SPECIAL_OFFER_OBSERVABILITY_EVENT,
        "mode": mode,
        "request_trace_id": _home_special_offer_request_trace_id(),
        "user_identifier": "omitted",
        "active_eligibility_candidate_count": 0,
        "omitted_counts_by_reason": {},
        "would_emit_count": 0,
        "readiness_status_counts": {},
        "action_availability_counts": {},
        "emitted_count": 0,
        "read_only": True,
        "checkout_calls_invoked": False,
        "write_calls_invoked": False,
        "latency_ms": 0.0,
    }


def _log_home_special_offer_observability(
    payload: Mapping[str, Any],
    *,
    started_at: float,
    emitted_count: int,
) -> None:
    safe_payload = dict(payload)
    safe_payload["emitted_count"] = emitted_count
    safe_payload["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
    logger.info(
        _HOME_ENTRY_SPECIAL_OFFER_OBSERVABILITY_MESSAGE,
        extra={
            "home_constellation_special_offer": safe_payload,
            "user_id": "redacted",
        },
    )


def _cover_media_payload(
    *,
    cover_media_id: str | None,
    cover: Mapping[str, Any] | None,
) -> schemas.HomeEntryCoverMedia:
    if cover is not None:
        media_id = str(cover.get("media_id") or cover_media_id or "").strip() or None
        state = str(cover.get("state") or "").strip().lower()
        resolved_url = str(cover.get("resolved_url") or "").strip() or None
        if media_id and state == "ready" and resolved_url:
            return schemas.HomeEntryCoverMedia(
                media_id=media_id,
                state="ready",
                resolved_url=resolved_url,
            )

    normalized_media_id = str(cover_media_id or "").strip() or None
    return schemas.HomeEntryCoverMedia(
        media_id=normalized_media_id,
        state="unavailable" if normalized_media_id else "missing",
        resolved_url=None,
    )


async def _resolve_cover_media(row: Mapping[str, Any]) -> schemas.HomeEntryCoverMedia:
    course_id = str(row.get("course_id") or "").strip()
    cover_media_id = str(row.get("cover_media_id") or "").strip() or None
    cover = await courses_service.resolve_course_cover(
        course_id=course_id,
        cover_media_id=cover_media_id,
    )
    return _cover_media_payload(cover_media_id=cover_media_id, cover=cover)


async def _ongoing_course_payload(
    row: Mapping[str, Any],
) -> schemas.HomeEntryOngoingCourse:
    completed_lesson_count = _int_value(row.get("completed_lesson_count"))
    total_lesson_count = _int_value(row.get("total_lesson_count"))
    available_lesson_count = _int_value(row.get("available_lesson_count"))
    next_lesson_id = str(row.get("next_lesson_id") or "").strip()

    return schemas.HomeEntryOngoingCourse(
        course_id=row["course_id"],
        slug=str(row["slug"]),
        title=str(row["title"]),
        cover_media=await _resolve_cover_media(row),
        progress=schemas.HomeEntryProgress(
            state="in_progress" if completed_lesson_count > 0 else "not_started",
            completed_lesson_count=completed_lesson_count,
            total_lesson_count=total_lesson_count,
            available_lesson_count=available_lesson_count,
            percent=_progress_percent(
                completed=completed_lesson_count,
                total=total_lesson_count,
            ),
            last_activity_at=row.get("last_activity_at"),
        ),
        next_lesson=schemas.HomeEntryNextLesson(
            id=next_lesson_id,
            lesson_title=str(row["next_lesson_title"]),
            position=_int_value(row.get("next_lesson_position")),
        ),
        cta=schemas.HomeEntryCTA(
            type="continue",
            label=_HOME_ENTRY_CONTINUE_LABEL,
            enabled=True,
            action=schemas.HomeEntryCTAAction(
                type="lesson",
                lesson_id=next_lesson_id,
            ),
            reason_code=None,
            reason_text=None,
        ),
        status=schemas.HomeEntryStatus(
            eligibility="ongoing",
            reason_code=None,
        ),
    )


async def _home_classrooms_projection(
    *,
    user_id: str,
    subject_role: str | None,
) -> list[schemas.HomeEntryClassroom]:
    _emit_home_classrooms_projection_event(
        event_type="requested",
        result="started",
        subject_id=user_id,
    )
    candidate_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit(
        "home.entry_view.classrooms.candidate_discovery.begin"
    )
    try:
        candidates = await classrooms_repo.list_home_classroom_candidate_rows(
            subject_id=user_id,
            limit=_HOME_ENTRY_MAX_CLASSROOMS,
        )
    finally:
        home_entry_view_observability.emit(
            "home.entry_view.classrooms.candidate_discovery.end",
            duration_ms_value=home_entry_view_observability.duration_ms(
                candidate_started_at
            ),
            fields={
                "candidate_count": (
                    len(candidates) if "candidates" in locals() else None
                ),
                "limit": _HOME_ENTRY_MAX_CLASSROOMS,
            },
        )
    entries: list[schemas.HomeEntryClassroom] = []
    access_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit(
        "home.entry_view.classrooms.access_evaluation.begin"
    )
    access_facts = (
        await classroom_projection_service.build_home_classroom_access_facts(
            user_id=user_id,
            classroom_ids=[
                str(candidate.get("classroom_id") or "").strip()
                for candidate in candidates
            ],
            course_group_ids=[
                str(candidate.get("course_group_id") or "").strip()
                for candidate in candidates
            ],
        )
    )
    evaluated_count = 0
    allowed_count = 0
    assembly_duration_ms = 0.0
    for candidate in candidates:
        classroom_id = str(candidate.get("classroom_id") or "").strip()
        if not classroom_id:
            continue
        evaluated_count += 1
        summary = await classroom_projection_service.read_home_classroom_access_summary(
            classroom_id,
            user_id=user_id,
            subject_role=subject_role,
            app_entry_allowed=True,
            access_facts=access_facts,
        )
        if summary is None or not summary.visible or not summary.routable:
            continue
        allowed_count += 1
        assembly_started_at = home_entry_view_observability.mark()
        entries.append(
            schemas.HomeEntryClassroom(
                classroom_id=classroom_id,
                course_group_id=str(candidate.get("course_group_id") or "").strip(),
                title=str(candidate.get("course_family_title") or "").strip(),
                visibility="visible",
                order_index=len(entries),
                authorized_course_count=summary.authorized_course_count,
                notification_indicator=schemas.HomeEntryClassroomNotificationIndicator(
                    state="none",
                    count=0,
                    reason_code="notification_indicator_none",
                ),
                action=schemas.HomeEntryClassroomAction(
                    type="open_classroom",
                    classroom_id=classroom_id,
                    route=f"/classrooms/{classroom_id}",
                ),
            )
        )
        assembly_duration_ms += home_entry_view_observability.duration_ms(
            assembly_started_at
        )
    home_entry_view_observability.emit(
        "home.entry_view.classrooms.access_evaluation.end",
        duration_ms_value=home_entry_view_observability.duration_ms(access_started_at),
        fields={
            "candidate_count": len(candidates),
            "evaluated_count": evaluated_count,
            "allowed_count": allowed_count,
            "visible_classroom_count": len(entries),
        },
    )
    home_entry_view_observability.emit(
        "home.entry_view.classrooms.projection_assembly.end",
        duration_ms_value=assembly_duration_ms,
        fields={
            "assembled_classroom_count": len(entries),
            "visible_classroom_count": len(entries),
        },
    )
    _emit_home_classrooms_projection_event(
        event_type="completed",
        result="accepted",
        subject_id=user_id,
        candidate_count=len(candidates),
        visible_count=len(entries),
    )
    return entries


def _bind_live_event_classroom_actions(
    timeline: schemas.HomeEntryCelestialTimeline,
    classrooms: Sequence[schemas.HomeEntryClassroom],
) -> schemas.HomeEntryCelestialTimeline:
    updated_events: list[schemas.HomeEntryCelestialEvent] = []
    changed = False

    for event in timeline.events:
        action = event.action
        if (
            event.category != "live_event"
            or event.kind != "live_session"
            or event.style is None
            or event.style.token != "constellation.blue"
            or event.style.semantic_color != "blue"
            or action is None
            or action.type != "open_live_event"
            or action.enabled
        ):
            updated_events.append(event)
            continue

        eligible_values = action.target.get("eligible_classroom_ids")
        if not isinstance(eligible_values, list):
            updated_events.append(event)
            continue
        eligible_classroom_ids = {
            value.strip()
            for value in eligible_values
            if isinstance(value, str) and value.strip()
        }

        matched_classroom: schemas.HomeEntryClassroom | None = None
        for classroom in classrooms:
            classroom_id = str(classroom.classroom_id)
            action_classroom_id = str(classroom.action.classroom_id)
            if (
                classroom.visibility == "visible"
                and classroom.action.type == "open_classroom"
                and classroom_id == action_classroom_id
                and classroom_id in eligible_classroom_ids
            ):
                matched_classroom = classroom
                break

        if matched_classroom is None:
            updated_events.append(event)
            continue

        target = dict(action.target)
        target.update(
            {
                "classroom_id": str(matched_classroom.action.classroom_id),
                "route": matched_classroom.action.route,
            }
        )
        bound_action = schemas.HomeEntryCelestialAction(
            type="open_live_event",
            enabled=True,
            label_text_id=None,
            label=_HOME_ENTRY_LIVE_EVENT_ACTION_LABEL,
            target=target,
        )
        updated_events.append(event.model_copy(update={"action": bound_action}))
        changed = True

    if not changed:
        return timeline
    return timeline.model_copy(update={"events": updated_events})


def _bind_join_presence_to_home_classrooms(
    timeline: schemas.HomeEntryCelestialTimeline,
    classrooms: Sequence[schemas.HomeEntryClassroom],
) -> list[schemas.HomeEntryClassroom]:
    indicator_by_classroom_id: dict[
        str,
        schemas.HomeEntryJoinPresenceIndicator,
    ] = {}
    canonical_identity_by_gathering: dict[str, str] = {}
    preferred = {
        str(room.classroom_id): str(room.action.invited_lesson_id)
        for room in classrooms
        if room.action.invited_lesson_id
    }

    for event in timeline.events:
        action = event.action
        style = event.style
        if (
            event.category != "live_event"
            or event.kind != "live_session"
            or action is None
            or action.type != "open_live_event"
            or not action.enabled
            or style is None
            or style.token != "constellation.blue"
            or style.semantic_color != "blue"
        ):
            continue

        gathering_id = str(action.target.get("gathering_id") or "").strip()
        join_presence_id = str(action.target.get("join_presence_id") or "").strip()
        classroom_id = str(action.target.get("classroom_id") or "").strip()
        if (
            not gathering_id
            or join_presence_id != f"join_presence:{gathering_id}"
            or not classroom_id
        ):
            continue

        existing_identity = canonical_identity_by_gathering.setdefault(
            gathering_id,
            join_presence_id,
        )
        if existing_identity != join_presence_id:
            raise ValueError("conflicting Join Presence identity for Gathering")
        if classroom_id in preferred and preferred[classroom_id] != gathering_id:
            continue
        indicator_by_classroom_id.setdefault(
            classroom_id,
            schemas.HomeEntryJoinPresenceIndicator(
                join_presence_id=join_presence_id,
                gathering_id=gathering_id,
                style=style,
            ),
        )

    return [
        classroom.model_copy(
            update={
                "join_presence": indicator_by_classroom_id.get(
                    str(classroom.classroom_id)
                )
            }
        )
        for classroom in classrooms
    ]


def _invited_home_event(
    row: Mapping[str, Any], now: datetime
) -> schemas.HomeEntryCelestialEvent:
    lesson = row["gathering_id"]
    room = row["classroom_id"]
    return celestial_gathering_timeline_service.gathering_event(
        gathering_id=lesson,
        title=row["title"],
        description=row["description"],
        teacher_display_name=row["teacher_display_name"],
        occurs_at=row["scheduled_start_at"],
        ends_at=row["scheduled_end_at"],
        state="current"
        if row["is_live"] or row["scheduled_start_at"] <= now
        else "upcoming",
        classroom_ids=[room],
        payload={},
        action_label=_HOME_ENTRY_LIVE_EVENT_ACTION_LABEL,
        classroom_target={
            "classroom_id": room,
            "route": f"/classrooms/{room}",
            "invited_lesson_id": lesson,
        },
    )


async def read_invited_home(
    user_id: str,
    *,
    ordinary_home: schemas.HomeEntryViewResponse | None = None,
) -> schemas.HomeEntryViewResponse:
    home = ordinary_home or schemas.HomeEntryViewResponse(ongoing_courses=[])
    timeline = home.celestial_timeline
    now = timeline.generated_at or datetime.now(timezone.utc)
    rows = await audience_resolutions.registered_lesson_invitations(
        user_id=user_id, for_home=True
    )
    invited_ids = {row["gathering_id"] for row in rows}
    # A resolved audience row can survive revocation. Only the live invitation
    # read above can supply a currently valid registered invitation.
    events = []
    for event in timeline.events:
        gathering = (event.payload or {}).get("cross_classroom_gathering", {})
        registered = (
            gathering.get("learner_eligibility", {}).get("reason_code")
            == "registered_account_invitation"
        )
        if event.category == "live_event" and (
            event.source_id in invited_ids or (registered and event.state != "past")
        ):
            continue
        events.append(event)
    rooms = list(home.classrooms)
    known_rooms = {str(room.classroom_id) for room in rooms}
    # The invitation read is ordered by scheduled start. If a lesson is still
    # broadcasting, keep that lesson as the classroom row's first destination.
    for row in sorted(rows, key=lambda row: not row["is_live"]):
        room = row["classroom_id"]
        events.append(_invited_home_event(row, now))
        if room in known_rooms:
            continue
        known_rooms.add(room)
        rooms.append(
            schemas.HomeEntryClassroom(
                classroom_id=room,
                course_group_id=row["course_group_id"],
                title=row["course_family_name"],
                order_index=len(rooms),
                visibility="visible",
                authorized_course_count=0,
                notification_indicator=schemas.HomeEntryClassroomNotificationIndicator(
                    state="none"
                ),
                action=schemas.HomeEntryClassroomAction(
                    type="open_classroom",
                    classroom_id=room,
                    route=f"/classrooms/{room}",
                    invited_lesson_id=row["gathering_id"],
                ),
            )
        )
    # Ordinary events already passed Home's density policy. Keep every issued
    # invitation reachable, including a live session running beyond its end time.
    if rows or len(events) != len(timeline.events):
        events = _mark_next_celestial_event(events, limit=None)
        timeline = timeline.model_copy(
            update={
                "events": events,
                "generated_at": now,
                "window_end_at": max(
                    [
                        timeline.window_end_at,
                        *(e.ends_at or e.occurs_at for e in events),
                    ]
                ),
            }
        )
    return home.model_copy(
        update={
            "celestial_timeline": timeline,
            "classrooms": _bind_join_presence_to_home_classrooms(timeline, rooms),
        }
    )


def _ongoing_course_row_with_navigation(
    row: Mapping[str, Any],
    navigation_state: lesson_progression_navigation_service.LessonProgressionNavigationState,
) -> dict[str, Any] | None:
    next_lesson = navigation_state.earliest_incomplete_lesson
    if next_lesson is None:
        return None
    next_lesson_id = str(next_lesson.get("lesson_id") or "").strip()
    if not next_lesson_id:
        return None
    return {
        **dict(row),
        "next_lesson_id": next_lesson_id,
        "next_lesson_title": str(next_lesson.get("lesson_title") or ""),
        "next_lesson_position": _int_value(next_lesson.get("lesson_position")),
    }


def _home_ongoing_course_sort_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
    activity_sort_at = row.get("activity_sort_at")
    activity_timestamp = (
        activity_sort_at.timestamp() if isinstance(activity_sort_at, datetime) else 0.0
    )
    return (
        -activity_timestamp,
        _int_value(row.get("next_lesson_position")),
        -_int_value(row.get("completed_lesson_count")),
        _int_value(row.get("group_position")),
        str(row.get("course_id") or ""),
    )


def _continue_learning_disabled_cta(
    *,
    reason_code: str | None,
    label: str = _HOME_ENTRY_CONTINUE_LABEL,
) -> schemas.HomeEntryCTA:
    return schemas.HomeEntryCTA(
        type="unavailable",
        label=label,
        enabled=False,
        action=None,
        reason_code=reason_code,
        reason_text=None,
    )


def _continue_learning_none(
    *,
    start_target: schemas.HomeEntryContinueLearningTarget | None = None,
) -> schemas.HomeEntryContinueLearning:
    cta = _continue_learning_disabled_cta(
        reason_code=None,
        label=_HOME_ENTRY_START_LABEL,
    )
    if start_target is not None:
        cta = schemas.HomeEntryCTA(
            type="continue",
            label=_HOME_ENTRY_START_LABEL,
            enabled=True,
            action=schemas.HomeEntryCTAAction(
                type="lesson",
                lesson_id=str(start_target.lesson_id),
            ),
            reason_code=None,
            reason_text=None,
        )
    return schemas.HomeEntryContinueLearning(
        status="none",
        target=start_target,
        resume_state=None,
        cta=cta,
        reason_code=None,
        reason_text=None,
    )


def _continue_learning_unavailable() -> schemas.HomeEntryContinueLearning:
    return schemas.HomeEntryContinueLearning(
        status="unavailable",
        target=None,
        resume_state=None,
        cta=_continue_learning_disabled_cta(
            reason_code=_HOME_ENTRY_CONTINUE_LEARNING_UNAVAILABLE_REASON,
        ),
        reason_code=_HOME_ENTRY_CONTINUE_LEARNING_UNAVAILABLE_REASON,
        reason_text=None,
    )


def _continue_learning_available(
    *,
    course: Mapping[str, Any],
    lesson: Mapping[str, Any],
    course_id: str,
    lesson_id: str,
) -> schemas.HomeEntryContinueLearning:
    return schemas.HomeEntryContinueLearning(
        status="available",
        target=schemas.HomeEntryContinueLearningTarget(
            course_id=course_id,
            lesson_id=lesson_id,
            course_title=str(course.get("title") or "").strip() or None,
            lesson_title=str(lesson.get("lesson_title") or ""),
        ),
        resume_state=schemas.HomeEntryContinueLearningResumeState(),
        cta=schemas.HomeEntryCTA(
            type="continue",
            label=_HOME_ENTRY_CONTINUE_LABEL,
            enabled=True,
            action=schemas.HomeEntryCTAAction(
                type="lesson",
                lesson_id=lesson_id,
            ),
            reason_code=None,
            reason_text=None,
        ),
        reason_code=None,
        reason_text=None,
    )


def _continue_learning_target(
    *,
    course_id: str,
    lesson_id: str,
    course_title: str | None,
    lesson_title: str,
) -> schemas.HomeEntryContinueLearningTarget:
    return schemas.HomeEntryContinueLearningTarget(
        course_id=course_id,
        lesson_id=lesson_id,
        course_title=course_title,
        lesson_title=lesson_title,
    )


def _continue_learning_recovery_available(
    *,
    course: Mapping[str, Any],
    lesson: Mapping[str, Any],
    course_id: str,
    lesson_id: str,
    recovery_lesson: Mapping[str, Any],
) -> schemas.HomeEntryContinueLearning | None:
    recovery_lesson_id = str(recovery_lesson.get("lesson_id") or "").strip()
    if not recovery_lesson_id:
        return None

    course_title = str(course.get("title") or "").strip() or None
    recovery_course_id = (
        str(recovery_lesson.get("course_id") or "").strip() or course_id
    )
    recovery_course_title = (
        str(recovery_lesson.get("course_title") or "").strip() or course_title
    )
    recovery_lesson_title = str(recovery_lesson.get("lesson_title") or "").strip()
    if not recovery_lesson_title:
        return None

    return schemas.HomeEntryContinueLearning(
        status="recovery_available",
        target=_continue_learning_target(
            course_id=course_id,
            lesson_id=lesson_id,
            course_title=course_title,
            lesson_title=str(lesson.get("lesson_title") or ""),
        ),
        resume_state=schemas.HomeEntryContinueLearningResumeState(
            kind="progression_recovery",
        ),
        cta=_continue_learning_disabled_cta(
            reason_code=_HOME_ENTRY_CONTINUE_LEARNING_RECOVERY_REASON,
        ),
        recovery_target=_continue_learning_target(
            course_id=recovery_course_id,
            lesson_id=recovery_lesson_id,
            course_title=recovery_course_title,
            lesson_title=recovery_lesson_title,
        ),
        recovery_action=schemas.HomeEntryCTA(
            type="continue",
            label=_HOME_ENTRY_CONTINUE_LABEL,
            enabled=True,
            action=schemas.HomeEntryCTAAction(
                type="lesson",
                lesson_id=recovery_lesson_id,
            ),
            reason_code=None,
            reason_text=None,
        ),
        reason_code=_HOME_ENTRY_CONTINUE_LEARNING_RECOVERY_REASON,
        reason_text=None,
    )


def _course_valid_for_continue_learning(course: Mapping[str, Any] | None) -> bool:
    if course is None:
        return False
    return (
        str(course.get("visibility") or "").strip().lower() == "public"
        and course.get("content_ready") is True
    )


async def _enrollment_start_target(
    user_id: str,
    enrollment: Mapping[str, Any],
) -> schemas.HomeEntryContinueLearningTarget | None:
    """The START target one enrollment row yields, or None when it yields
    nothing: course not open to learners, not enrolled, ENDED, no openable
    lesson. The lesson is the first one the course entry surface says she can
    open, and its title is read from that same surface, so the chip names
    exactly the lesson the button opens."""
    course_id = str(enrollment.get("course_id") or "").strip()
    if not course_id:
        return None

    course_entry = await courses_service.read_course_entry_view_surface(
        course_id,
        user_id,
    )
    if course_entry is None or not course_entry.access.is_enrolled:
        return None
    # steg 7a (spec §2.3): an ENDED course is not a start target either — the
    # ended lessons stay openable, so without this the fallback would rebuild
    # the same invitation the ongoing list just stopped making.
    if course_entry.course_end is not None:
        return None

    course_title = (
        str(enrollment.get("title") or "").strip()
        or str(course_entry.course.title or "").strip()
        or None
    )
    for lesson in course_entry.lessons:
        if not lesson.availability.can_open:
            continue
        lesson_title = str(lesson.lesson_title or "").strip()
        if not lesson_title:
            # The published app requires a non-empty lesson_title in `target`
            # and fails the whole Home payload on a blank one. The database
            # forbids blank titles (lessons_lesson_title_not_blank_check), so
            # this is a guard, not a path: no target rather than no Home.
            return None
        return _continue_learning_target(
            course_id=course_id,
            lesson_id=str(lesson.id),
            course_title=course_title,
            lesson_title=lesson_title,
        )
    return None


async def _latest_enrollment_start_target(
    user_id: str,
) -> schemas.HomeEntryContinueLearningTarget | None:
    enrollments = await courses_repo.list_home_entry_start_enrollment_rows(
        user_id=user_id,
    )
    for enrollment in enrollments:
        target = await _enrollment_start_target(user_id, enrollment)
        if target is not None:
            return target
    return None


async def _continue_learning_projection(
    user_id: str,
) -> schemas.HomeEntryContinueLearning:
    state = await continue_learning_service.read_current_continue_learning_pointer(
        user_id=user_id,
    )
    if state is None:
        start_target = await _latest_enrollment_start_target(user_id)
        return _continue_learning_none(start_target=start_target)

    state_course_id = str(state.get("course_id") or "").strip()
    state_lesson_id = str(state.get("lesson_id") or "").strip()
    if not state_course_id or not state_lesson_id:
        return _continue_learning_unavailable()

    access = await courses_service.read_canonical_lesson_access(
        user_id,
        state_lesson_id,
        include_content=False,
    )
    if access.get("can_access") is not True:
        return _continue_learning_unavailable()

    course = access.get("course")
    lesson = access.get("lesson")
    if not isinstance(course, Mapping) or not isinstance(lesson, Mapping):
        return _continue_learning_unavailable()
    if not _course_valid_for_continue_learning(course):
        return _continue_learning_unavailable()
    if str(course.get("id") or "").strip() != state_course_id:
        return _continue_learning_unavailable()
    if str(lesson.get("id") or "").strip() != state_lesson_id:
        return _continue_learning_unavailable()
    if str(lesson.get("course_id") or "").strip() != state_course_id:
        return _continue_learning_unavailable()

    # Canonical access already read this lesson. After verifying its identity
    # and course mapping, navigation can use them without fetching it again.
    navigation_state = (
        await lesson_progression_navigation_service.read_course_navigation_state(
            user_id=user_id,
            course_id=state_course_id,
            target_lesson_id=state_lesson_id,
        )
    )

    # The saved pointer can still refer to a completed course.
    if (
        await courses_repo.get_intro_enrollment_end_state(
            user_id=user_id,
            course_id=state_course_id,
        )
        is not None
    ):
        start_target = await _latest_enrollment_start_target(user_id)
        return _continue_learning_none(start_target=start_target)

    if navigation_state.target_progression_safe is not True:
        recovery_projection = _continue_learning_recovery_available(
            course=course,
            lesson=lesson,
            course_id=state_course_id,
            lesson_id=state_lesson_id,
            recovery_lesson=navigation_state.recovery_lesson or {},
        )
        if recovery_projection is not None:
            return recovery_projection
        return _continue_learning_unavailable()

    return _continue_learning_available(
        course=course,
        lesson=lesson,
        course_id=state_course_id,
        lesson_id=state_lesson_id,
    )


def _next_lesson_release_description(
    *,
    lesson_title: str,
    course_title: str,
) -> str:
    return f"Din n\u00e4sta lektion, {lesson_title}, " f"\u00f6ppnas i {course_title}."


def _next_lesson_release_celestial_event(
    row: Mapping[str, Any],
    *,
    lesson_release: schemas.CourseAccessLessonReleaseProjection,
    generated_at: datetime,
) -> schemas.HomeEntryCelestialEvent | None:
    unlock_at = lesson_release.unlock_at
    display_unlock_at = lesson_release.display_unlock_at
    lesson_id = str(lesson_release.lesson_id)
    course_id = str(lesson_release.course_id)
    if unlock_at is None or display_unlock_at is None or not lesson_id or not course_id:
        return None

    lesson_title = str(
        lesson_release.lesson_title or row.get("lesson_title") or ""
    ).strip()
    course_title = str(row.get("course_title") or "").strip()
    if not lesson_title or not course_title:
        return None

    description = _next_lesson_release_description(
        lesson_title=lesson_title,
        course_title=course_title,
    )
    return schemas.HomeEntryCelestialEvent(
        event_id=f"next_lesson_release:{course_id}:{lesson_id}",
        kind="next_lesson_release",
        title=_HOME_ENTRY_NEXT_LESSON_RELEASE_TITLE,
        subtitle=" · ".join(part for part in (lesson_title, course_title) if part)
        or None,
        occurs_at=unlock_at,
        source_authority=lesson_release.source_authority,
        source_id=lesson_release.source_id,
        state=_celestial_event_state(
            occurs_at=unlock_at,
            generated_at=generated_at,
        ),
        is_next=False,
        course_id=course_id,
        lesson_id=lesson_id,
        course_title=course_title,
        lesson_title=lesson_title,
        unlock_at=unlock_at,
        display_unlock_at=display_unlock_at,
        event_type="next_lesson_release",
        event_title=_HOME_ENTRY_NEXT_LESSON_RELEASE_TITLE,
        event_description=description,
    )


async def _intro_selection_available_celestial_event(
    user_id: str,
    *,
    generated_at: datetime,
    intro_facts: intro_course_progression_service.HomeIntroSelectionFacts | None = None,
) -> schemas.HomeEntryCelestialEvent | None:
    selection_state = (
        await intro_facts.selection_state(user_id=user_id)
        if intro_facts is not None
        else await intro_course_progression_service.read_intro_selection_state(
            user_id=user_id,
        )
    )
    if bool(selection_state.get("selection_locked")):
        return None
    eligible_courses = selection_state.get("eligible_courses")
    eligible_course_count = (
        len(eligible_courses) if isinstance(eligible_courses, list) else 0
    )
    if eligible_course_count <= 0:
        return None

    return schemas.HomeEntryCelestialEvent(
        event_id=_HOME_ENTRY_INTRO_SELECTION_EVENT_ID,
        category="lesson_release",
        kind="intro_selection_available",
        source_authority=_HOME_ENTRY_INTRO_SELECTION_SOURCE_AUTHORITY,
        source_id=_HOME_ENTRY_INTRO_SELECTION_SOURCE_ID,
        title=_HOME_ENTRY_INTRO_SELECTION_TITLE,
        description=_HOME_ENTRY_INTRO_SELECTION_DESCRIPTION,
        occurs_at=generated_at,
        state="current",
        is_next=False,
        style=schemas.HomeEntryCelestialEventStyle(
            token="constellation.purple",
            semantic_color="purple",
        ),
        countdown=schemas.HomeEntryCelestialCountdown(mode="none"),
        action=schemas.HomeEntryCelestialAction(
            type="open_intro_selection",
            enabled=True,
            label_text_id=_HOME_ENTRY_INTRO_SELECTION_ACTION_LABEL_TEXT_ID,
            label=_HOME_ENTRY_INTRO_SELECTION_TITLE,
            target={"route": _HOME_ENTRY_INTRO_SELECTION_ACTION_ROUTE},
        ),
        payload={
            "intro_selection": {
                "selection_locked": False,
                "eligible_course_count": eligible_course_count,
            },
        },
    )


def _own_intro_row_sort_key(row: Mapping[str, Any]) -> tuple[float, str]:
    granted_at = row.get("granted_at")
    granted_timestamp = (
        granted_at.timestamp() if isinstance(granted_at, datetime) else 0.0
    )
    return (granted_timestamp, str(row.get("enrollment_id") or ""))


def _intro_next_step_candidate(
    rows: Sequence[Mapping[str, Any]],
    ongoing_rows_by_course_id: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    own_rows = sorted(
        (
            row
            for row in rows
            if str(row.get("required_enrollment_source") or "").strip() == "intro"
            and str(row.get("source") or "").strip() == "intro"
            and str(row.get("enrollment_origin") or "").strip() == "explicit"
        ),
        key=_own_intro_row_sort_key,
    )
    if not own_rows:
        return None

    def _base(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "enrollment_id": _optional_text(row.get("enrollment_id")),
            "course_id": _optional_text(row.get("course_id")),
            "course_slug": _optional_text(row.get("slug")),
            "course_title": _optional_text(row.get("title")),
            "lesson_count": _int_value(row.get("total_lesson_count")),
        }

    for row in own_rows:
        course_id = str(row.get("course_id") or "").strip()
        ongoing = ongoing_rows_by_course_id.get(course_id)
        if ongoing is None:
            continue
        lesson_id = str(ongoing.get("next_lesson_id") or "").strip()
        if not lesson_id:
            continue
        lesson_ids_in_order = [
            str(value) for value in (row.get("lesson_ids_in_order") or [])
        ]
        if lesson_id not in lesson_ids_in_order:
            continue
        lesson_ordinal = lesson_ids_in_order.index(lesson_id) + 1
        return {
            **_base(row),
            "lesson_id": lesson_id,
            "lesson_title": _optional_text(ongoing.get("next_lesson_title")),
            "lesson_ordinal": lesson_ordinal,
        }

    return {
        **_base(own_rows[0]),
        "lesson_id": None,
        "lesson_title": None,
        "lesson_ordinal": 0,
    }


def _purple_celestial_style() -> schemas.HomeEntryCelestialEventStyle:
    return schemas.HomeEntryCelestialEventStyle(
        token="constellation.purple",
        semantic_color="purple",
    )


def _intro_next_step_celestial_event(
    candidate: Mapping[str, Any],
    *,
    generated_at: datetime,
) -> schemas.HomeEntryCelestialEvent | None:
    enrollment_id = _optional_text(candidate.get("enrollment_id"))
    course_id = _optional_text(candidate.get("course_id"))
    course_slug = _optional_text(candidate.get("course_slug"))
    course_title = _optional_text(candidate.get("course_title"))
    lesson_id = _optional_text(candidate.get("lesson_id"))
    lesson_title = _optional_text(candidate.get("lesson_title"))
    lesson_ordinal = _int_value(candidate.get("lesson_ordinal"))
    lesson_count = _int_value(candidate.get("lesson_count"))
    if (
        enrollment_id is None
        or course_id is None
        or course_slug is None
        or course_title is None
        or lesson_id is None
        or lesson_title is None
        or lesson_ordinal <= 0
        or lesson_count < lesson_ordinal
    ):
        return None

    return schemas.HomeEntryCelestialEvent(
        event_id=f"intro_next_step:{course_id}:{lesson_id}",
        category="lesson_release",
        kind=_HOME_ENTRY_INTRO_NEXT_STEP_KIND,
        source_authority=_HOME_ENTRY_INTRO_NEXT_STEP_SOURCE_AUTHORITY,
        source_id=enrollment_id,
        title=course_title,
        subtitle=f"Lektion {lesson_ordinal} · {lesson_title} är öppen",
        description=(
            f"Lektion {lesson_ordinal} av {lesson_count} i din introkurs."
        ),
        occurs_at=generated_at,
        state="current",
        is_next=False,
        style=_purple_celestial_style(),
        countdown=schemas.HomeEntryCelestialCountdown(mode="none"),
        action=schemas.HomeEntryCelestialAction(
            type="open_lesson",
            enabled=True,
            label=f"Öppna lektion {lesson_ordinal}",
            target={
                "lesson_id": lesson_id,
                "course_id": course_id,
                "course_slug": course_slug,
            },
        ),
        payload={
            "path": _HOME_ENTRY_INTRO_NEXT_STEP_SOURCE_AUTHORITY,
            "lesson_ordinal": lesson_ordinal,
            "lesson_count": lesson_count,
        },
        course_id=course_id,
        lesson_id=lesson_id,
        course_title=course_title,
        lesson_title=lesson_title,
    )


def _intro_course_entry_celestial_event(
    row: Mapping[str, Any],
    *,
    generated_at: datetime,
    igang: bool,
) -> schemas.HomeEntryCelestialEvent | None:
    enrollment_id = _optional_text(row.get("enrollment_id"))
    course_id = _optional_text(row.get("course_id"))
    course_slug = _optional_text(row.get("course_slug"))
    course_title = _optional_text(row.get("course_title"))
    if (
        enrollment_id is None
        or course_id is None
        or course_slug is None
        or course_title is None
    ):
        return None

    return schemas.HomeEntryCelestialEvent(
        event_id=f"intro_course_entry:{course_id}",
        category="lesson_release",
        kind=_HOME_ENTRY_INTRO_NEXT_STEP_KIND,
        source_authority=_HOME_ENTRY_INTRO_COURSE_ENTRY_SOURCE_AUTHORITY,
        source_id=enrollment_id,
        title=course_title,
        subtitle=(
            _HOME_ENTRY_INTRO_COURSE_ENTRY_SUBTITLE_IGANG
            if igang
            else _HOME_ENTRY_INTRO_COURSE_ENTRY_SUBTITLE_LATEST
        ),
        occurs_at=generated_at,
        state="current",
        is_next=False,
        style=_purple_celestial_style(),
        countdown=schemas.HomeEntryCelestialCountdown(mode="none"),
        action=schemas.HomeEntryCelestialAction(
            type="open_course_entry",
            enabled=True,
            label=_HOME_ENTRY_INTRO_COURSE_ENTRY_ACTION_LABEL,
            target={
                "course_slug": course_slug,
                "course_id": course_id,
            },
        ),
        payload={
            "path": _HOME_ENTRY_INTRO_COURSE_ENTRY_SOURCE_AUTHORITY,
            "selection_locked": igang,
        },
        course_id=course_id,
        course_title=course_title,
    )


async def _home_intro_course_entry_fallback_event(
    *,
    user_id: str,
    generated_at: datetime,
    intro_facts: intro_course_progression_service.HomeIntroSelectionFacts | None = None,
) -> tuple[schemas.HomeEntryCelestialEvent | None, str]:
    rows = (
        await intro_facts.progress_rows(user_id=user_id)
        if intro_facts is not None
        else await courses_repo.list_intro_selection_progress_rows(user_id=user_id)
    )
    igang_rows = [row for row in rows if bool(row.get("has_incomplete_drip"))]
    if igang_rows:
        event = _intro_course_entry_celestial_event(
            igang_rows[0],
            generated_at=generated_at,
            igang=True,
        )
    elif rows:
        event = _intro_course_entry_celestial_event(
            rows[-1],
            generated_at=generated_at,
            igang=False,
        )
    else:
        event = None
    if event is None:
        return None, _HOME_ENTRY_INTRO_NEXT_STEP_REASON_SILENT
    return event, _HOME_ENTRY_INTRO_NEXT_STEP_REASON_FALLBACK


def _event_category_for_ordering(event: schemas.HomeEntryCelestialEvent) -> str:
    if event.category:
        return event.category
    if event.kind == "next_lesson_release":
        return "lesson_release"
    return str(event.kind)


def _celestial_event_sort_key(
    event: schemas.HomeEntryCelestialEvent,
) -> tuple[Any, ...]:
    category = _event_category_for_ordering(event)
    return (
        event.occurs_at,
        _CELESTIAL_STATE_PRECEDENCE.get(event.state, 99),
        _CELESTIAL_CATEGORY_PRECEDENCE.get(category, 99),
        event.source_authority or "",
        event.source_id or "",
        event.event_id,
    )


def _celestial_event_dedupe_key(
    event: schemas.HomeEntryCelestialEvent,
) -> tuple[Any, ...]:
    category = _event_category_for_ordering(event)
    if event.source_authority and event.source_id:
        return (category, event.source_authority, event.source_id, event.occurs_at)
    return (category, event.event_id, event.occurs_at)


def _mark_next_celestial_event(
    events: Sequence[schemas.HomeEntryCelestialEvent],
    *,
    limit: int | None = _HOME_ENTRY_CELESTIAL_MAX_EVENTS,
) -> list[schemas.HomeEntryCelestialEvent]:
    deduped: list[schemas.HomeEntryCelestialEvent] = []
    seen: set[tuple[Any, ...]] = set()
    for event in sorted(events, key=_celestial_event_sort_key):
        key = _celestial_event_dedupe_key(event)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(event)
    ordered = deduped
    next_event_id = next(
        (event.event_id for event in ordered if event.state in {"current", "upcoming"}),
        None,
    )
    limited = ordered[:limit]
    return [
        event.model_copy(update={"is_next": event.event_id == next_event_id})
        for event in limited
    ]


def _home_special_offer_policy_omit_reason(
    row: Mapping[str, Any],
    *,
    user_id: str,
    generated_at: datetime,
) -> str | None:
    if str(row.get("user_id") or "").strip() != str(user_id):
        return "user_mismatch"
    if (
        _optional_text(row.get("eligibility_source_authority"))
        != _HOME_ENTRY_SPECIAL_OFFER_ELIGIBILITY_SOURCE_AUTHORITY
    ):
        return "not_milestone_backed"
    if str(row.get("state") or "").strip().lower() != "active":
        return "inactive_state"
    if str(row.get("action_status") or "").strip().lower() == "blocked":
        return "action_blocked"
    if row.get("consumed_at") is not None or row.get("revoked_at") is not None:
        return "consumed_or_revoked"

    starts_at = _coerce_datetime(row.get("eligibility_started_at"))
    ends_at = _coerce_datetime(row.get("eligibility_ends_at"))
    if starts_at is None or ends_at is None:
        return "missing_eligibility_window"
    if starts_at > generated_at:
        return "eligibility_not_started"
    if generated_at >= ends_at:
        return "eligibility_expired"

    if _optional_text(row.get("id")) is None:
        return "missing_eligibility_id"
    if _optional_text(row.get("special_offer_id")) is None:
        return "missing_special_offer_id"
    if _optional_text(row.get("course_group_id")) is None:
        return "missing_course_group_id"
    if _optional_text(row.get("premium_offer_family_binding_id")) is None:
        return "missing_premium_offer_family_binding_id"
    return None


def _home_special_offer_action_target(
    row: Mapping[str, Any],
) -> dict[str, str] | None:
    eligibility_id = _optional_text(row.get("id"))
    course_group_id = _optional_text(row.get("course_group_id"))
    premium_offer_family_binding_id = _optional_text(
        row.get("premium_offer_family_binding_id")
    )
    special_offer_id = _optional_text(row.get("special_offer_id"))
    if (
        eligibility_id is None
        or course_group_id is None
        or premium_offer_family_binding_id is None
        or special_offer_id is None
    ):
        return None
    return {
        "eligibility_id": eligibility_id,
        "source_authority": _HOME_ENTRY_SPECIAL_OFFER_SOURCE_AUTHORITY,
        "course_group_id": course_group_id,
        "premium_offer_family_binding_id": premium_offer_family_binding_id,
        "special_offer_id": special_offer_id,
    }


async def _read_special_offer_readiness(
    special_offer_id: str,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        row = await special_offers_repo.get_special_offer_readiness(
            conn,
            special_offer_id=special_offer_id,
        )
        await conn.commit()
    return dict(row) if row is not None else None


def _special_offer_home_readiness(
    readiness: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if readiness is None:
        return {
            "safe_to_show": False,
            "action_available": False,
            "reason": "missing_readiness",
        }

    title = _optional_text(readiness.get("product_title"))
    subtitle = _optional_text(readiness.get("product_tagline"))
    description = _optional_text(
        readiness.get("usable_package_description_text")
        or readiness.get("product_description")
    )
    lifecycle_status = str(readiness.get("lifecycle_status") or "").strip().lower()
    package_description_current = readiness.get(
        "usable_package_description",
        readiness.get("product_description_ready"),
    ) is True
    composite_current = (
        readiness.get("usable_customer_composite", readiness.get("image_current"))
        is True
        and readiness.get("active_output_id") is not None
        and readiness.get("active_media_asset_id") is not None
    )
    safe_to_show = (
        lifecycle_status == "active"
        and bool(title)
        and readiness.get("product_title_ready") is True
        and package_description_current
        and composite_current
        and readiness.get("commerce_mapping_current", True) is True
        and readiness.get("sellable") is True
        and readiness.get("checkout_ready") is True
        and bool(_optional_text(readiness.get("stripe_product_id")))
        and bool(_optional_text(readiness.get("active_stripe_price_id")))
    )
    action_available = (
        safe_to_show
        and special_offer_checkout_availability.is_special_offer_checkout_available(
            readiness
        )
    )
    return {
        "safe_to_show": safe_to_show,
        "action_available": action_available,
        "reason": None if safe_to_show else "readiness_not_safe",
        "title": title,
        "subtitle": subtitle,
        "description": description,
    }


def _intro_completion_special_offer_celestial_event(
    row: Mapping[str, Any],
    *,
    readiness: Mapping[str, Any],
    generated_at: datetime,
    mode: str,
) -> schemas.HomeEntryCelestialEvent | None:
    if mode not in {
        _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_DISABLED,
        _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_ACTION,
    }:
        return None
    if readiness.get("safe_to_show") is not True:
        return None

    target = _home_special_offer_action_target(row)
    if target is None:
        return None
    eligibility_id = target["eligibility_id"]
    special_offer_id = target["special_offer_id"]
    starts_at = _coerce_datetime(row.get("eligibility_started_at"))
    ends_at = _coerce_datetime(row.get("eligibility_ends_at"))
    if (
        not eligibility_id
        or not special_offer_id
        or starts_at is None
        or ends_at is None
    ):
        return None

    state = _celestial_event_state(
        occurs_at=starts_at,
        generated_at=generated_at,
        ends_at=ends_at,
    )
    if state != "current":
        return None

    action_enabled = (
        mode == _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_ACTION
        and readiness.get("action_available") is True
    )
    if (
        mode == _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_ACTION
        and not action_enabled
    ):
        return None

    title = _optional_text(readiness.get("title"))
    if title is None:
        return None

    return schemas.HomeEntryCelestialEvent(
        event_id=f"special_offer:intro_completion:{eligibility_id}",
        category="special_offer",
        kind="intro_completion_special_offer",
        source_authority=_HOME_ENTRY_SPECIAL_OFFER_SOURCE_AUTHORITY,
        source_id=eligibility_id,
        title=title,
        subtitle=_optional_text(readiness.get("subtitle")),
        description=_optional_text(readiness.get("description")),
        occurs_at=starts_at,
        ends_at=ends_at,
        state=state,
        is_next=False,
        style=schemas.HomeEntryCelestialEventStyle(
            token="constellation.green",
            semantic_color="green",
        ),
        countdown=schemas.HomeEntryCelestialCountdown(
            mode="until_ends",
            target_at=ends_at,
            text_id=None,
        ),
        action=schemas.HomeEntryCelestialAction(
            type="open_special_offer",
            enabled=action_enabled,
            label_text_id=_HOME_ENTRY_SPECIAL_OFFER_ACTION_LABEL_TEXT_ID,
            label=_HOME_ENTRY_SPECIAL_OFFER_ACTION_LABEL,
            target=target,
        ),
        payload={
            "path": "deepen",
            "source_refs": {
                "intro_enrollment_id": _optional_text(row.get("intro_enrollment_id")),
                "intro_course_id": _optional_text(row.get("intro_course_id")),
                "eligibility_source_authority": _optional_text(
                    row.get("eligibility_source_authority")
                ),
                "milestone_id": _optional_text(row.get("milestone_id")),
                "course_group_id": target["course_group_id"],
                "premium_offer_family_binding_id": target[
                    "premium_offer_family_binding_id"
                ],
                "special_offer_id": special_offer_id,
                "package_id": _optional_text(row.get("package_id")),
                "offer_config_id": _optional_text(row.get("offer_config_id")),
                "campaign_id": _optional_text(row.get("campaign_id")),
            },
            "eligibility": {
                "started_at": starts_at.isoformat(),
                "ends_at": ends_at.isoformat(),
                "action_status": _optional_text(row.get("action_status")),
            },
        },
    )


async def _intro_completion_special_offer_celestial_events(
    *,
    user_id: str,
    generated_at: datetime,
    mode: str,
) -> list[schemas.HomeEntryCelestialEvent]:
    if mode == _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_DISABLED:
        return []

    started_at = time.perf_counter()
    observability = _new_home_special_offer_observability_payload(mode=mode)
    omitted_counts: dict[str, int] = {}
    readiness_counts: dict[str, int] = {}
    action_counts: dict[str, int] = {}

    rows = await eligibility_repo.list_home_entry_active_milestone_family_special_offer_eligibilities(
        user_id=user_id,
        generated_at=generated_at,
        limit=_HOME_ENTRY_CELESTIAL_SPECIAL_OFFER_LIMIT,
    )
    candidate_rows = list(rows[:_HOME_ENTRY_CELESTIAL_SPECIAL_OFFER_LIMIT])
    observability["active_eligibility_candidate_count"] = len(candidate_rows)

    events: list[schemas.HomeEntryCelestialEvent] = []
    for row in candidate_rows:
        omit_reason = _home_special_offer_policy_omit_reason(
            row,
            user_id=user_id,
            generated_at=generated_at,
        )
        if omit_reason is not None:
            _count_home_special_offer_observability_reason(
                omitted_counts,
                omit_reason,
            )
            continue
        readiness_row = await _read_special_offer_readiness(
            str(row.get("special_offer_id") or "")
        )
        readiness = _special_offer_home_readiness(readiness_row)
        if readiness.get("safe_to_show") is True:
            _count_home_special_offer_observability_reason(readiness_counts, "ready")
        else:
            _count_home_special_offer_observability_reason(
                readiness_counts,
                _optional_text(readiness.get("reason")) or "not_ready",
            )
        _count_home_special_offer_observability_reason(
            action_counts,
            "available" if readiness.get("action_available") is True else "unavailable",
        )
        would_emit_event = _intro_completion_special_offer_celestial_event(
            row,
            readiness=readiness,
            generated_at=generated_at,
            mode=_HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_DISABLED,
        )
        if would_emit_event is None:
            _count_home_special_offer_observability_reason(
                omitted_counts,
                _optional_text(readiness.get("reason")) or "event_not_emittable",
            )
        else:
            observability["would_emit_count"] = (
                int(observability["would_emit_count"]) + 1
            )
        if mode == _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_SHADOW:
            continue
        event = _intro_completion_special_offer_celestial_event(
            row,
            readiness=readiness,
            generated_at=generated_at,
            mode=mode,
        )
        if event is not None:
            events.append(event)
        elif (
            mode == _HOME_CONSTELLATION_SPECIAL_OFFER_MODE_EMIT_ACTION
            and would_emit_event is not None
        ):
            _count_home_special_offer_observability_reason(
                omitted_counts,
                "action_unavailable",
            )

    observability["omitted_counts_by_reason"] = omitted_counts
    observability["readiness_status_counts"] = readiness_counts
    observability["action_availability_counts"] = action_counts
    _log_home_special_offer_observability(
        observability,
        started_at=started_at,
        emitted_count=len(events),
    )
    return events


async def _home_next_lesson_release_events(
    *,
    user_id: str,
    generated_at: datetime,
    window_start_at: datetime,
) -> list[schemas.HomeEntryCelestialEvent]:
    candidate_rows = await courses_repo.list_home_entry_next_lesson_release_rows(
        user_id=user_id,
        window_start_at=window_start_at,
        limit=_HOME_ENTRY_CELESTIAL_NEXT_LESSON_RELEASE_LIMIT,
    )

    projected: list[
        tuple[schemas.CourseAccessLessonReleaseProjection, Mapping[str, Any]]
    ] = []
    for row in candidate_rows:
        course_id = str(row.get("course_id") or "").strip()
        lesson_id = str(row.get("lesson_id") or "").strip()
        if not course_id or not lesson_id:
            continue
        lesson_release = (
            await courses_service.read_course_access_lesson_release_projection(
                user_id=user_id,
                course_id=course_id,
                lesson_id=lesson_id,
            )
        )
        if lesson_release is None or lesson_release.state != "locked_by_drip":
            continue
        if (
            lesson_release.unlock_at is None
            or lesson_release.unlock_at <= window_start_at
        ):
            continue
        projected.append((lesson_release, row))

    projected.sort(
        key=lambda item: (
            item[0].unlock_at or datetime.max.replace(tzinfo=timezone.utc),
            item[0].lesson_position,
            str(item[0].lesson_id),
        )
    )

    events: list[schemas.HomeEntryCelestialEvent] = []
    for lesson_release, row in projected[
        :_HOME_ENTRY_CELESTIAL_NEXT_LESSON_RELEASE_LIMIT
    ]:
        event = _next_lesson_release_celestial_event(
            row,
            lesson_release=lesson_release,
            generated_at=generated_at,
        )
        if event is not None:
            events.append(event)
    return events


async def _celestial_timeline_projection(
    user_id: str,
    *,
    intro_next_step_candidate: Mapping[str, Any] | None = None,
) -> schemas.HomeEntryCelestialTimeline:
    """The constellation. `intro_next_step_candidate` is handed in by
    `read_home_entry_view` from the ongoing-course rows and navigation states
    it already holds (see `_intro_next_step_candidate`); None — the default the
    direct callers in the tests rely on — means no next-step orb is attempted
    and the legacy next-lesson orb, the stars and the reserve decide the purple
    slot among themselves."""
    generated_at = datetime.now(timezone.utc)
    window_start_at = generated_at
    window_end_at = generated_at + timedelta(days=_HOME_ENTRY_CELESTIAL_WINDOW_DAYS)
    intro_facts = intro_course_progression_service.HomeIntroSelectionFacts(
        user_id=user_id,
    )

    events: list[schemas.HomeEntryCelestialEvent] = []

    intro_next_step_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit(
        "home.entry_view.celestial.intro_next_step.begin"
    )
    intro_next_step_event: schemas.HomeEntryCelestialEvent | None = None
    intro_course_entry_event: schemas.HomeEntryCelestialEvent | None = None
    intro_next_step_reason = _HOME_ENTRY_INTRO_NEXT_STEP_REASON_NO_OWN_COURSE
    try:
        # Step 1 of the purple order: her open lesson in her own intro course.
        if intro_next_step_candidate is not None:
            intro_next_step_event = _intro_next_step_celestial_event(
                intro_next_step_candidate,
                generated_at=generated_at,
            )
            intro_next_step_reason = (
                _HOME_ENTRY_INTRO_NEXT_STEP_REASON_EMITTED
                if intro_next_step_event is not None
                else _HOME_ENTRY_INTRO_NEXT_STEP_REASON_NO_OPEN_LESSON
            )
        if intro_next_step_event is not None:
            events.append(intro_next_step_event)

        # Suppress the legacy next lesson prompt when the first step has already supplied one.
        next_release_started_at = home_entry_view_observability.mark()
        home_entry_view_observability.emit(
            "home.entry_view.celestial.next_lesson_release.begin"
        )
        next_release_suppressed = intro_next_step_event is not None
        try:
            next_release_events: list[schemas.HomeEntryCelestialEvent] = []
            if not next_release_suppressed:
                next_release_events = await _home_next_lesson_release_events(
                    user_id=user_id,
                    generated_at=generated_at,
                    window_start_at=window_start_at,
                )
            events.extend(next_release_events)
        finally:
            home_entry_view_observability.emit(
                "home.entry_view.celestial.next_lesson_release.end",
                duration_ms_value=home_entry_view_observability.duration_ms(
                    next_release_started_at
                ),
                fields={
                    "event_count": (
                        len(next_release_events)
                        if "next_release_events" in locals()
                        else None
                    ),
                    "suppressed_count": 1 if next_release_suppressed else 0,
                    "limit": _HOME_ENTRY_CELESTIAL_NEXT_LESSON_RELEASE_LIMIT,
                },
            )
        # The legacy prompt can establish that a course is active even when the previous query found none.
        if (
            intro_next_step_reason == _HOME_ENTRY_INTRO_NEXT_STEP_REASON_NO_OWN_COURSE
            and next_release_events
        ):
            intro_next_step_reason = _HOME_ENTRY_INTRO_NEXT_STEP_REASON_NO_OPEN_LESSON

        intro_explore_started_at = home_entry_view_observability.mark()
        home_entry_view_observability.emit(
            "home.entry_view.celestial.intro_explore.begin"
        )
        try:
            intro_explore_projection = await intro_exploration_recommendation_service.read_intro_explore_recommendation(
                user_id=user_id,
                generated_at=generated_at,
                intro_facts=intro_facts,
            )
            if intro_explore_projection.event is not None:
                events.append(intro_explore_projection.event)
        finally:
            home_entry_view_observability.emit(
                "home.entry_view.celestial.intro_explore.end",
                duration_ms_value=home_entry_view_observability.duration_ms(
                    intro_explore_started_at
                ),
                fields={
                    "event_count": (
                        1
                        if "intro_explore_projection" in locals()
                        and intro_explore_projection.event is not None
                        else 0
                    ),
                    "suppressed_intro_selection_count": (
                        1
                        if "intro_explore_projection" in locals()
                        and intro_explore_projection.suppress_intro_selection_available
                        else 0
                    ),
                },
            )

        intro_selection_started_at = home_entry_view_observability.mark()
        home_entry_view_observability.emit(
            "home.entry_view.celestial.intro_selection.begin"
        )
        intro_selection_skipped = bool(
            intro_explore_projection.suppress_intro_selection_available
        )
        try:
            intro_selection_event = None
            if not intro_selection_skipped:
                intro_selection_event = (
                    await _intro_selection_available_celestial_event(
                        user_id,
                        generated_at=generated_at,
                        intro_facts=intro_facts,
                    )
                )
            if intro_selection_event is not None:
                events.append(intro_selection_event)
        finally:
            home_entry_view_observability.emit(
                "home.entry_view.celestial.intro_selection.end",
                duration_ms_value=home_entry_view_observability.duration_ms(
                    intro_selection_started_at
                ),
                fields={
                    "event_count": 1 if intro_selection_event is not None else 0,
                    "skipped_count": 1 if intro_selection_skipped else 0,
                },
            )

        gatherings_started_at = home_entry_view_observability.mark()
        home_entry_view_observability.emit(
            "home.entry_view.celestial.gatherings.begin"
        )
        try:
            gathering_events = await celestial_gathering_timeline_service.list_celestial_gathering_events(
                subject_id=user_id,
                generated_at=generated_at,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                limit=_HOME_ENTRY_CELESTIAL_GATHERING_LIMIT,
            )
            events.extend(gathering_events)
        finally:
            home_entry_view_observability.emit(
                "home.entry_view.celestial.gatherings.end",
                duration_ms_value=home_entry_view_observability.duration_ms(
                    gatherings_started_at
                ),
                fields={
                    "event_count": (
                        len(gathering_events)
                        if "gathering_events" in locals()
                        else None
                    ),
                    "limit": _HOME_ENTRY_CELESTIAL_GATHERING_LIMIT,
                },
            )

        special_offer_mode = _home_constellation_special_offer_events_mode()
        special_offers_started_at = home_entry_view_observability.mark()
        home_entry_view_observability.emit(
            "home.entry_view.celestial.special_offers.begin"
        )
        try:
            special_offer_events = (
                await _intro_completion_special_offer_celestial_events(
                    user_id=user_id,
                    generated_at=generated_at,
                    mode=special_offer_mode,
                )
            )
            events.extend(special_offer_events)
        finally:
            home_entry_view_observability.emit(
                "home.entry_view.celestial.special_offers.end",
                duration_ms_value=home_entry_view_observability.duration_ms(
                    special_offers_started_at
                ),
                fields={
                    "event_count": (
                        len(special_offer_events)
                        if "special_offer_events" in locals()
                        else None
                    ),
                    "limit": _HOME_ENTRY_CELESTIAL_SPECIAL_OFFER_LIMIT,
                },
            )

        # Provide a fallback when no active course prompt is available.
        purple_present = any(
            _event_category_for_ordering(event) == "lesson_release"
            for event in events
        )
        intro_course_entry_started_at = home_entry_view_observability.mark()
        home_entry_view_observability.emit(
            "home.entry_view.celestial.intro_course_entry.begin"
        )
        intro_course_entry_reason = (
            _HOME_ENTRY_INTRO_COURSE_ENTRY_REASON_PURPLE_PRESENT
        )
        try:
            if not purple_present:
                steps_before_reserve_reason = intro_next_step_reason
                (
                    intro_course_entry_event,
                    intro_course_entry_reason,
                ) = await _home_intro_course_entry_fallback_event(
                    user_id=user_id,
                    generated_at=generated_at,
                    intro_facts=intro_facts,
                )
                intro_next_step_reason = intro_course_entry_reason
                if intro_course_entry_event is not None:
                    events.append(intro_course_entry_event)
                else:
                    logger.info(
                        "home_constellation_purple_silent",
                        extra={
                            "home_constellation_purple": {
                                "reason": intro_course_entry_reason,
                                "intro_next_step_reason": (
                                    steps_before_reserve_reason
                                ),
                                "user_identifier": "omitted",
                            }
                        },
                    )
        finally:
            home_entry_view_observability.emit(
                "home.entry_view.celestial.intro_course_entry.end",
                duration_ms_value=home_entry_view_observability.duration_ms(
                    intro_course_entry_started_at
                ),
                fields={
                    "event_count": (
                        1 if intro_course_entry_event is not None else 0
                    ),
                    "reason": intro_course_entry_reason,
                },
            )
    finally:
        home_entry_view_observability.emit(
            "home.entry_view.celestial.intro_next_step.end",
            duration_ms_value=home_entry_view_observability.duration_ms(
                intro_next_step_started_at
            ),
            fields={
                "event_count": (
                    (1 if intro_next_step_event is not None else 0)
                    + (1 if intro_course_entry_event is not None else 0)
                ),
                "reason": intro_next_step_reason,
            },
        )

    if events:
        window_end_at = max(
            window_end_at,
            max((event.ends_at or event.occurs_at) for event in events),
        )

    timeline_kwargs: dict[str, Any] = {}
    if any(event.category is not None for event in events):
        timeline_kwargs.update(
            {
                "projection_version": _HOME_ENTRY_CELESTIAL_PROJECTION_VERSION,
                "generated_at": generated_at,
                "density_policy_version": _HOME_ENTRY_CELESTIAL_DENSITY_POLICY_VERSION,
            }
        )

    return schemas.HomeEntryCelestialTimeline(
        **timeline_kwargs,
        window_start_at=window_start_at,
        window_end_at=window_end_at,
        events=_mark_next_celestial_event(events),
    )


async def read_home_entry_view(
    user_id: str,
    *,
    subject_role: str | None = None,
) -> schemas.HomeEntryViewResponse:
    # Home's audited read tree starts after route authentication. Other pool
    # users retain ordinary transaction semantics, including child tasks.
    with pool.home_read_scope():
        return await _read_home_entry_view(user_id, subject_role=subject_role)


async def _read_home_entry_view(
    user_id: str,
    *,
    subject_role: str | None = None,
) -> schemas.HomeEntryViewResponse:
    home_entry_view_observability.emit("home.entry_view.service_begin")

    ongoing_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit("home.entry_view.ongoing_courses.begin")
    intro_next_step_candidate: dict[str, Any] | None = None
    try:
        rows: Sequence[
            Mapping[str, Any]
        ] = await courses_repo.list_home_entry_ongoing_course_rows(
            user_id=str(user_id),
            limit=None,
        )
        ongoing_rows: list[dict[str, Any]] = []
        read_navigation_state = (
            lesson_progression_navigation_service.read_course_navigation_state
        )
        for row in rows:
            navigation_state = await read_navigation_state(
                user_id=str(user_id),
                course_id=str(row.get("course_id") or ""),
                course_slug=str(row.get("slug") or "") or None,
                course_title=str(row.get("title") or "") or None,
            )
            ongoing_row = _ongoing_course_row_with_navigation(row, navigation_state)
            if ongoing_row is not None:
                ongoing_rows.append(ongoing_row)
        intro_next_step_candidate = _intro_next_step_candidate(
            rows,
            {
                str(ongoing_row.get("course_id") or ""): ongoing_row
                for ongoing_row in ongoing_rows
            },
        )
        ongoing_rows = sorted(ongoing_rows, key=_home_ongoing_course_sort_key)
        ongoing_courses = [
            await _ongoing_course_payload(row)
            for row in ongoing_rows[:_HOME_ENTRY_MAX_ONGOING_COURSES]
        ]
    finally:
        home_entry_view_observability.emit(
            "home.entry_view.ongoing_courses.end",
            duration_ms_value=home_entry_view_observability.duration_ms(
                ongoing_started_at
            ),
            fields={
                "row_count": len(rows) if "rows" in locals() else None,
                "ongoing_course_count": (
                    len(ongoing_courses) if "ongoing_courses" in locals() else None
                ),
            },
        )

    continue_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit("home.entry_view.continue_learning.begin")
    try:
        async with pool.home_read_phase():
            continue_learning = await _continue_learning_projection(str(user_id))
    finally:
        home_entry_view_observability.emit(
            "home.entry_view.continue_learning.end",
            duration_ms_value=home_entry_view_observability.duration_ms(
                continue_started_at
            ),
            fields={
                "status": getattr(locals().get("continue_learning"), "status", None),
            },
        )

    celestial_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit("home.entry_view.celestial.begin")
    try:
        celestial_timeline = await _celestial_timeline_projection(
            str(user_id),
            intro_next_step_candidate=intro_next_step_candidate,
        )
    finally:
        home_entry_view_observability.emit(
            "home.entry_view.celestial.end",
            duration_ms_value=home_entry_view_observability.duration_ms(
                celestial_started_at
            ),
            fields={
                "event_count": (
                    len(celestial_timeline.events)
                    if "celestial_timeline" in locals()
                    else None
                ),
            },
        )

    classrooms_started_at = home_entry_view_observability.mark()
    home_entry_view_observability.emit("home.entry_view.classrooms.begin")
    try:
        classrooms = await _home_classrooms_projection(
            user_id=str(user_id),
            subject_role=subject_role,
        )
    finally:
        home_entry_view_observability.emit(
            "home.entry_view.classrooms.end",
            duration_ms_value=home_entry_view_observability.duration_ms(
                classrooms_started_at
            ),
            fields={
                "classroom_count": (
                    len(classrooms) if "classrooms" in locals() else None
                ),
                "visible_classroom_count": (
                    sum(
                        1
                        for classroom in classrooms
                        if classroom.visibility == "visible"
                    )
                    if "classrooms" in locals()
                    else None
                ),
            },
        )
    celestial_timeline = _bind_live_event_classroom_actions(
        celestial_timeline,
        classrooms,
    )
    ordinary_home = schemas.HomeEntryViewResponse(
        continue_learning=continue_learning,
        celestial_timeline=celestial_timeline,
        ongoing_courses=ongoing_courses,
        classrooms=classrooms,
    )
    return await read_invited_home(user_id, ordinary_home=ordinary_home)
