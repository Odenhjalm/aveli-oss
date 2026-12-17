from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from .. import schemas
from ..schemas.teaching_operational_summary import (
    BACKEND_AUTHORIZED_COURSES_PROJECTION_AUTHORITY,
    BACKEND_CLASSROOM_ACCESS_AUTHORITY,
    BACKEND_CLASSROOM_AUTHORITY,
    BACKEND_CLASSROOM_CHAT_MODERATION_DOMAIN,
    BACKEND_CLASSROOM_COURSE_MATERIAL_AUTHORITY,
    BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
    BACKEND_CLASSROOM_PRESENCE_ATTENDANCE_DOMAIN,
    BACKEND_CLASSROOM_RECORDING_ARTIFACT_DOMAIN,
    BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY,
    BACKEND_LIVE_BROADCAST_AUTHORITY,
    BACKEND_LIVE_CLASSROOM_DOMAIN_AUTHORITY,
    BACKEND_NEXT_GATHERING_AUTHORITY,
    BACKEND_REPLAY_AUTHORITY,
    BACKEND_TEACHER_BOARD_AUTHORITY,
    TeachingOperationalSummaryDelegatedActionReference,
    TeachingOperationalSummaryEnvelope,
    TeachingOperationalSummaryFreshness,
    TeachingOperationalSummaryMeaning,
    TeachingOperationalSummaryProjectionReference,
    TeachingOperationalSummarySourceReference,
)
from . import classroom_projection_service


AUTHORITY_PHASE = "TEACH-SPH.1"
AUTHORITY_OWNER = "teaching_authority"

_DEGRADED_LIVE_STATES = {"unavailable", "cancelled"}
_RECOVERING_REPLAY_STATES = {"pending"}
_DEGRADED_REPLAY_STATES = {"hidden", "archived", "removed", "unavailable"}
_DEGRADED_RECORDING_STATES = {
    "unavailable",
    "failed",
    "support_required",
}
_RECOVERING_RECORDING_STATES = {
    "starting",
    "stopping",
    "finalizing",
}


def _as_id(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _dedupe_strings(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(sorted({value for value in values if value}))


def _produced_at(
    entry_views: tuple[schemas.ClassroomEntryView, ...],
    produced_at: datetime | None,
) -> datetime:
    if produced_at is not None:
        return produced_at
    if entry_views:
        candidate_times = [
            entry.next_gathering.starts_at
            for entry in entry_views
            if entry.next_gathering.starts_at is not None
        ]
        if candidate_times:
            return min(candidate_times)
    return datetime.now(UTC)


def _has_lifecycle_conflict(entry: schemas.ClassroomEntryView) -> bool:
    return (
        entry.lifecycle_state.classroom_status != entry.classroom_status
        or entry.lifecycle_state.state_code != entry.classroom_status
    )


def _is_recovering(entry: schemas.ClassroomEntryView) -> bool:
    return (
        entry.replay.state in _RECOVERING_REPLAY_STATES
        or entry.recording.state in _RECOVERING_RECORDING_STATES
    )


def _is_degraded(entry: schemas.ClassroomEntryView) -> bool:
    return (
        entry.next_gathering.state == "unavailable"
        or entry.live_state.state in _DEGRADED_LIVE_STATES
        or entry.waiting_room.state == "unavailable"
        or entry.recording.state in _DEGRADED_RECORDING_STATES
        or entry.replay.state in _DEGRADED_REPLAY_STATES
        or entry.teacher_board.state == "hidden"
    )


def _freshness_for(
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> TeachingOperationalSummaryFreshness:
    if not entry_views:
        return "absent"
    if any(_has_lifecycle_conflict(entry) for entry in entry_views):
        return "conflicting"
    if any(_is_recovering(entry) for entry in entry_views):
        return "recovering"
    if any(_is_degraded(entry) for entry in entry_views):
        return "degraded"
    return "fresh"


def _availability_for(freshness: TeachingOperationalSummaryFreshness) -> str:
    if freshness == "absent":
        return "absent"
    if freshness in {"unavailable", "conflicting"}:
        return "unavailable"
    if freshness in {"stale", "degraded", "recovering", "unknown"}:
        return "degraded"
    return "available"


def _lifecycle_for(freshness: TeachingOperationalSummaryFreshness) -> str:
    if freshness in {
        "absent",
        "unavailable",
        "stale",
        "degraded",
        "conflicting",
        "recovering",
    }:
        return freshness
    return "accepted"


def _entry_is_teacher_relevant(entry: schemas.ClassroomEntryView) -> bool:
    return (
        entry.next_gathering.state in {"scheduled", "cancelled"}
        or entry.live_state.state in {"scheduled", "preparing", "opening", "live", "ending"}
        or entry.waiting_room.state in {"waiting", "ready"}
        or entry.teacher_board.state == "published"
        or entry.course_material.state == "available"
        or entry.conversation.state == "active"
        or entry.replay.state in {"pending", "published"}
        or entry.recording.state
        in {"recording", "finalizing", "completed", "failed", "support_required"}
    )


def _relevance_for(
    freshness: TeachingOperationalSummaryFreshness,
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> str:
    if freshness == "absent":
        return "none"
    if freshness in {"unavailable", "conflicting"}:
        return "blocked"
    if any(_entry_is_teacher_relevant(entry) for entry in entry_views):
        return "high"
    return "normal"


def _summary_meaning(
    freshness: TeachingOperationalSummaryFreshness,
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> str:
    if freshness == "absent":
        return (
            "Teaching has no accepted Operational Summary Envelope available "
            "for TOS consumption."
        )
    if freshness == "conflicting":
        return (
            "Teaching projection meaning is conflicting and must remain with "
            "Teaching Authority for resolution."
        )
    if freshness == "recovering":
        return (
            "Teaching has accepted meaning with source-owned recovery or "
            "continuation context available."
        )
    if freshness == "degraded":
        return (
            "Teaching has accepted meaning with degraded readiness, live, "
            "recording, replay, or classroom continuity context."
        )
    if any(entry.live_state.state in {"opening", "live", "ending"} for entry in entry_views):
        return "Teaching has accepted live teaching meaning available."
    if any(entry.next_gathering.state == "scheduled" for entry in entry_views):
        return "Teaching has accepted upcoming teaching meaning available."
    return "Teaching has accepted teacher-facing meaning for TOS composition."


def _orientation(
    freshness: TeachingOperationalSummaryFreshness,
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> tuple[str, ...]:
    if not entry_views:
        return (
            "No accepted Teaching envelope is currently available.",
            "Absence is not proof that Teaching has no meaningful work.",
        )
    orientation = [
        "Teaching meaning is available through accepted Classroom Entry View projections.",
        "Source truth remains with Teaching Source Authorities.",
    ]
    if freshness in {"stale", "degraded", "recovering", "conflicting", "unavailable"}:
        orientation.append(
            "Freshness, degradation, recovery, or conflict must remain visible to TOS."
        )
    return tuple(orientation)


def _projection_references(
    entry_views: tuple[schemas.ClassroomEntryView, ...],
    accepted_at: datetime,
) -> tuple[TeachingOperationalSummaryProjectionReference, ...]:
    return tuple(
        TeachingOperationalSummaryProjectionReference(
            projection_ref=str(entry.classroom_id),
            source_authority=BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
            projection_type="classroom_entry_view",
            accepted_at=accepted_at,
        )
        for entry in entry_views
    )


def _source_references(
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> tuple[TeachingOperationalSummarySourceReference, ...]:
    refs: dict[tuple[str, str, str], TeachingOperationalSummarySourceReference] = {}

    def add(authority: str, reference_type: str, reference_id: str | None) -> None:
        if reference_id is None:
            return
        key = (authority, reference_type, reference_id)
        refs[key] = TeachingOperationalSummarySourceReference(
            source_authority=authority,
            source_reference_type=reference_type,
            source_reference_id=reference_id,
        )

    for entry in entry_views:
        classroom_id = str(entry.classroom_id)
        add(BACKEND_CLASSROOM_AUTHORITY, "classroom", classroom_id)
        add(
            BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
            "classroom_entry_view",
            classroom_id,
        )
        add(BACKEND_CLASSROOM_ACCESS_AUTHORITY, "classroom_access", classroom_id)
        add(
            BACKEND_AUTHORIZED_COURSES_PROJECTION_AUTHORITY,
            "authorized_courses_projection",
            classroom_id,
        )
        add(BACKEND_TEACHER_BOARD_AUTHORITY, "teacher_board_projection", classroom_id)
        add(
            BACKEND_CLASSROOM_COURSE_MATERIAL_AUTHORITY,
            "classroom_course_material_projection",
            classroom_id,
        )
        add(
            BACKEND_NEXT_GATHERING_AUTHORITY,
            "next_gathering_projection",
            _as_id(entry.next_gathering.gathering_id) or classroom_id,
        )
        add(
            BACKEND_LIVE_BROADCAST_AUTHORITY,
            "live_broadcast_projection",
            _as_id(entry.live_state.gathering_id) or classroom_id,
        )
        add(
            BACKEND_CLASSROOM_PRESENCE_ATTENDANCE_DOMAIN,
            "waiting_room_projection",
            classroom_id,
        )
        add(
            BACKEND_CLASSROOM_CHAT_MODERATION_DOMAIN,
            "classroom_conversation_summary",
            _as_id(entry.conversation.conversation_id),
        )
        add(
            BACKEND_CLASSROOM_RECORDING_ARTIFACT_DOMAIN,
            "classroom_recording_projection",
            classroom_id,
        )
        add(BACKEND_REPLAY_AUTHORITY, "classroom_replay_projection", classroom_id)
        add(
            BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY,
            "classroom_read_projection",
            classroom_id,
        )
    return tuple(refs[key] for key in sorted(refs))


def _all_classroom_ids(
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> tuple[str, ...]:
    return tuple(str(entry.classroom_id) for entry in entry_views)


def _meaning(
    freshness: TeachingOperationalSummaryFreshness,
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> tuple[TeachingOperationalSummaryMeaning, ...]:
    if not entry_views:
        return ()

    classroom_ids = _all_classroom_ids(entry_views)
    items: list[TeachingOperationalSummaryMeaning] = [
        TeachingOperationalSummaryMeaning(
            meaning_id="instructional_continuity",
            kind="instructional_continuity",
            source_authority=BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
            teacher_meaning="Teaching has accepted classroom continuity meaning.",
            reason="Accepted Classroom Entry View projections are available for envelope production.",
            source_reference_ids=classroom_ids,
        ),
        TeachingOperationalSummaryMeaning(
            meaning_id="teaching_readiness",
            kind="teaching_readiness",
            source_authority=BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY,
            teacher_meaning="Teaching has accepted readiness meaning from classroom projections.",
            reason="Classroom read projection state is accepted as Teaching context.",
            source_reference_ids=classroom_ids,
        ),
    ]

    if any(entry.next_gathering.state == "scheduled" for entry in entry_views):
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="gathering_readiness",
                kind="gathering_readiness",
                source_authority=BACKEND_NEXT_GATHERING_AUTHORITY,
                teacher_meaning="Teaching has accepted upcoming gathering meaning.",
                reason="At least one Classroom Entry View references a scheduled gathering.",
                source_reference_ids=classroom_ids,
            )
        )

    if any(
        entry.live_state.state in {"scheduled", "preparing", "opening", "live", "ending"}
        for entry in entry_views
    ):
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="live_teaching",
                kind="live_teaching",
                source_authority=BACKEND_LIVE_BROADCAST_AUTHORITY,
                teacher_meaning="Teaching has accepted live-teaching meaning.",
                reason="At least one accepted live projection is active or preparing.",
                source_reference_ids=classroom_ids,
            )
        )

    if any(entry.teacher_board.state == "published" for entry in entry_views):
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="teacher_board",
                kind="teacher_board",
                source_authority=BACKEND_TEACHER_BOARD_AUTHORITY,
                teacher_meaning="Teaching has accepted Teacher Board meaning.",
                reason="At least one Teacher Board projection is published.",
                source_reference_ids=classroom_ids,
            )
        )

    if any(entry.course_material.state == "available" for entry in entry_views):
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="course_material",
                kind="course_material",
                source_authority=BACKEND_CLASSROOM_COURSE_MATERIAL_AUTHORITY,
                teacher_meaning="Teaching has accepted Course Material readiness meaning.",
                reason="At least one Course Material projection is available.",
                source_reference_ids=classroom_ids,
            )
        )

    if any(entry.replay.state in {"pending", "published"} for entry in entry_views):
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="replay_readiness",
                kind="replay_readiness",
                source_authority=BACKEND_REPLAY_AUTHORITY,
                teacher_meaning="Teaching has accepted replay readiness meaning.",
                reason="At least one Replay projection is pending or published.",
                source_reference_ids=classroom_ids,
            )
        )

    if freshness in {"degraded", "recovering", "conflicting"}:
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="teaching_risk",
                kind="teaching_risk",
                source_authority=BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
                teacher_meaning=(
                    "Teaching has source-owned degraded, recovering, or "
                    "conflicting readiness meaning."
                ),
                reason="Envelope freshness is not fully fresh.",
                source_reference_ids=classroom_ids,
            )
        )
        items.append(
            TeachingOperationalSummaryMeaning(
                meaning_id="safe_wait",
                kind="safe_wait",
                source_authority=BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY,
                teacher_meaning=(
                    "Some Teaching meaning may need to stay quiet until source "
                    "freshness or recovery is trustworthy."
                ),
                reason="Teaching envelope is degraded, recovering, or conflicting.",
                source_reference_ids=classroom_ids,
            )
        )

    return tuple(items)


def _delegated_action_references(
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> tuple[TeachingOperationalSummaryDelegatedActionReference, ...]:
    refs: dict[str, TeachingOperationalSummaryDelegatedActionReference] = {}
    for entry in entry_views:
        classroom_id = str(entry.classroom_id)
        for action in entry.live_state.allowed_actions:
            action_ref = f"teaching_live:{action}:{classroom_id}"
            refs[action_ref] = TeachingOperationalSummaryDelegatedActionReference(
                action_ref=action_ref,
                target_source_authority=BACKEND_LIVE_CLASSROOM_DOMAIN_AUTHORITY,
                teacher_intent="preserve_live_teaching_intent",
                availability="available",
                reason=(
                    "Live teaching intent is source-owned and may be delegated "
                    "only to the Live Classroom authority."
                ),
                source_reference_ids=(classroom_id,),
            )
    return tuple(refs[key] for key in sorted(refs))


def _trust_limits(
    freshness: TeachingOperationalSummaryFreshness,
    entry_views: tuple[schemas.ClassroomEntryView, ...],
) -> tuple[str, ...]:
    if not entry_views:
        return (
            "Teaching Summary absence is not proof that Teaching source work is absent.",
            "TOS must not replace the absent envelope by reading raw Teaching projections.",
        )
    limits = [
        "Envelope meaning is limited to accepted Classroom Entry View meaning.",
        "The envelope does not expose raw Classroom projections, rows, lists, or provider state.",
        "TOS must not use this envelope to infer Primary Teacher Outcome or Teacher Capability.",
    ]
    if freshness in {"stale", "degraded", "unavailable", "conflicting", "recovering"}:
        limits.append(
            "TOS must preserve the envelope freshness and degradation state during composition."
        )
    return tuple(limits)


def produce_teaching_operational_summary_envelope(
    entry_views: Iterable[schemas.ClassroomEntryView],
    *,
    produced_at: datetime | None = None,
) -> TeachingOperationalSummaryEnvelope:
    accepted_entry_views = tuple(entry_views)
    accepted_at = _produced_at(accepted_entry_views, produced_at)
    freshness = _freshness_for(accepted_entry_views)
    source_references = _source_references(accepted_entry_views)
    delegated_actions = _delegated_action_references(accepted_entry_views)
    source_authorities = _dedupe_strings(
        (
            BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
            *(reference.source_authority for reference in source_references),
            *(action.target_source_authority for action in delegated_actions),
        )
    )
    return TeachingOperationalSummaryEnvelope(
        freshness=freshness,
        availability=_availability_for(freshness),
        lifecycle=_lifecycle_for(freshness),
        accepted_teacher_relevance=_relevance_for(freshness, accepted_entry_views),
        summary_meaning=_summary_meaning(freshness, accepted_entry_views),
        accepted_teacher_orientation=_orientation(freshness, accepted_entry_views),
        source_authorities=source_authorities,
        source_references=source_references,
        source_projection_references=_projection_references(
            accepted_entry_views,
            accepted_at,
        ),
        meaning=_meaning(freshness, accepted_entry_views),
        delegated_action_references=delegated_actions,
        trust_limits=_trust_limits(freshness, accepted_entry_views),
        produced_at=accepted_at,
    )


async def produce_teaching_operational_summary_envelope_for_classroom_entry(
    *,
    classroom_id: str,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
    produced_at: datetime | None = None,
) -> TeachingOperationalSummaryEnvelope:
    entry_view = await classroom_projection_service.read_classroom_entry_view(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
        app_entry_allowed=app_entry_allowed,
    )
    entry_views = () if entry_view is None else (entry_view,)
    return produce_teaching_operational_summary_envelope(
        entry_views,
        produced_at=produced_at,
    )


def read_teaching_operational_summary_capabilities() -> dict[str, object]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "operational_space": "teaching",
        "canonical_operational_summary_envelope": True,
        "source_authorities_own_truth": True,
        "teaching_authority_owns_envelope": True,
        "tos_owns_summary_composition_only": True,
        "consumes_accepted_classroom_entry_view": True,
        "raw_projection_exposure": False,
        "raw_database_rows": False,
        "raw_participant_lists": False,
        "frontend_inference": False,
        "dashboard_behavior": False,
        "provider_state": False,
        "primary_teacher_outcome": False,
        "teacher_capability": False,
        "summary_composition": False,
        "command_execution": False,
    }


__all__ = [
    "AUTHORITY_OWNER",
    "AUTHORITY_PHASE",
    "produce_teaching_operational_summary_envelope",
    "produce_teaching_operational_summary_envelope_for_classroom_entry",
    "read_teaching_operational_summary_capabilities",
]
