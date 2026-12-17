from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from ..schemas.learners_operational_summary import (
    ACCEPTED_COURSE_AND_LESSON_AUTHORITY,
    COMMUNICATION_INTENT_PLATFORM_AUTHORITY,
    CONTINUE_LEARNING_AUTHORITY,
    COURSE_AND_LESSON_STRUCTURE_AUTHORITY,
    COURSE_ENROLLMENT_ACCESS_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY,
    LESSON_COMPLETIONS_AUTHORITY,
    STUDIO_COURSE_SCOPE_AUTHORITY,
    TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
    LearnersOperationalSummaryDelegatedActionReference,
    LearnersOperationalSummaryEnvelope,
    LearnersOperationalSummaryFreshness,
    LearnersOperationalSummaryMeaning,
    LearnersOperationalSummaryProjectionReference,
    LearnersOperationalSummarySourceReference,
)
from ..schemas.teacher_operations import (
    SourceProvenance,
    TeacherLearnerRow,
    TeacherOperationsProjection,
    TeacherProjectionAction,
)


AUTHORITY_PHASE = "LEARN-SPH.1"
AUTHORITY_OWNER = "learner_authority"

_SOURCE_PROVENANCE_AUTHORITY_MAP = {
    "studio_course_scope": STUDIO_COURSE_SCOPE_AUTHORITY,
    "course_and_lesson_structure": COURSE_AND_LESSON_STRUCTURE_AUTHORITY,
    "course_enrollment_access": COURSE_ENROLLMENT_ACCESS_AUTHORITY,
    "lesson_completions": LESSON_COMPLETIONS_AUTHORITY,
    "continue_learning": CONTINUE_LEARNING_AUTHORITY,
    "course_family_progression": LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY,
}

_ACTION_TARGET_AUTHORITY_MAP = {
    "create_direct_access_grant": DIRECT_ACCESS_GRANT_AUTHORITY,
    "create_invitation": COMMUNICATION_INTENT_PLATFORM_AUTHORITY,
    "open_learner_detail": TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
    "open_course_in_studio": ACCEPTED_COURSE_AND_LESSON_AUTHORITY,
    "open_lesson_preview": ACCEPTED_COURSE_AND_LESSON_AUTHORITY,
}

_ACTION_TEACHER_INTENT = {
    "create_direct_access_grant": "preserve_learner_access_grant_intent",
    "create_invitation": "preserve_learner_invitation_intent",
    "open_learner_detail": "review_learner_context",
    "open_course_in_studio": "review_learning_structure_context",
    "open_lesson_preview": "review_lesson_context",
}

_ACCESS_ATTENTION_CODES = {"access_missing", "course_access_denied"}
_READINESS_ATTENTION_CODES = {
    "intro_selection_locked",
    "course_family_progression_blocked",
}


def _dedupe_strings(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(sorted({value for value in values if value}))


def _produced_at(
    projection: TeacherOperationsProjection | None,
    produced_at: datetime | None,
) -> datetime:
    if produced_at is not None:
        return produced_at
    if projection is not None:
        return projection.generated_at
    return datetime.now(UTC)


def _projection_is_accepted(projection: TeacherOperationsProjection) -> bool:
    return projection.source_authority == TEACHER_OPERATIONS_PROJECTION_AUTHORITY


def _row_identity(row: TeacherLearnerRow) -> tuple[str, str]:
    return (str(row.learner.user_id), str(row.course.course_id))


def _has_duplicate_row_identity(projection: TeacherOperationsProjection) -> bool:
    identities = [_row_identity(row) for row in projection.learners]
    return len(identities) != len(set(identities))


def _has_orphaned_attention(projection: TeacherOperationsProjection) -> bool:
    row_identities = {_row_identity(row) for row in projection.learners}
    return any(
        (str(item.learner_id), str(item.course_id)) not in row_identities
        for item in projection.attention
    )


def _freshness_for(
    projection: TeacherOperationsProjection | None,
) -> LearnersOperationalSummaryFreshness:
    if projection is None:
        return "absent"
    if not _projection_is_accepted(projection):
        return "conflicting"
    if _has_duplicate_row_identity(projection) or _has_orphaned_attention(projection):
        return "conflicting"
    if not projection.sources:
        return "degraded"
    return "fresh"


def _availability_for(freshness: LearnersOperationalSummaryFreshness) -> str:
    if freshness == "absent":
        return "absent"
    if freshness in {"unavailable", "conflicting"}:
        return "unavailable"
    if freshness in {"stale", "degraded", "recovering", "unknown"}:
        return "degraded"
    return "available"


def _lifecycle_for(freshness: LearnersOperationalSummaryFreshness) -> str:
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


def _relevance_for(
    freshness: LearnersOperationalSummaryFreshness,
    projection: TeacherOperationsProjection | None,
) -> str:
    if projection is None or freshness == "absent":
        return "none"
    if freshness in {"unavailable", "conflicting"}:
        return "blocked"
    if any(item.severity == "blocked" for item in projection.attention):
        return "blocked"
    if projection.attention:
        return "high"
    if projection.learners or projection.courses:
        return "normal"
    return "none"


def _summary_meaning(
    freshness: LearnersOperationalSummaryFreshness,
    projection: TeacherOperationsProjection | None,
) -> str:
    if projection is None:
        return (
            "Learners has no accepted Operational Summary Envelope available "
            "for TOS consumption."
        )
    if freshness == "conflicting":
        return (
            "Learners projection meaning is conflicting and must remain with "
            "Learner Authority for resolution."
        )
    if freshness == "degraded":
        return (
            "Learners has accepted learner meaning with weakened source "
            "provenance or trust."
        )
    if any(item.severity == "blocked" for item in projection.attention):
        return "Learners has accepted learner-care meaning with blocked learner risk."
    if projection.attention:
        return "Learners has accepted learner-care meaning that may need awareness."
    if projection.learners:
        return "Learners has accepted learner progress and care meaning."
    return "Learners has accepted teacher-facing meaning for TOS composition."


def _orientation(
    freshness: LearnersOperationalSummaryFreshness,
    projection: TeacherOperationsProjection | None,
) -> tuple[str, ...]:
    if projection is None:
        return (
            "No accepted Learners envelope is currently available.",
            "Absence is not proof that Learners has no meaningful work.",
        )
    orientation = [
        "Learners meaning is available through accepted Teacher Operations projection.",
        "Source truth remains with learner Source Authorities.",
    ]
    if freshness in {"stale", "degraded", "recovering", "conflicting", "unavailable"}:
        orientation.append(
            "Freshness, degradation, recovery, or conflict must remain visible to TOS."
        )
    return tuple(orientation)


def _projection_reference(
    projection: TeacherOperationsProjection | None,
    accepted_at: datetime,
) -> tuple[LearnersOperationalSummaryProjectionReference, ...]:
    if projection is None:
        return ()
    return (
        LearnersOperationalSummaryProjectionReference(
            projection_ref=(
                f"{TEACHER_OPERATIONS_PROJECTION_AUTHORITY}:"
                f"{projection.scope.teacher_id}"
            ),
            projection_type="teacher_operations_projection",
            projection_version=projection.projection_version,
            accepted_at=accepted_at,
        ),
    )


def _source_references(
    projection: TeacherOperationsProjection | None,
) -> tuple[LearnersOperationalSummarySourceReference, ...]:
    if projection is None:
        return ()
    refs: dict[tuple[str, str, str], LearnersOperationalSummarySourceReference] = {}

    def add(authority: str, reference_type: str, reference_id: str | None) -> None:
        if reference_id is None:
            return
        key = (authority, reference_type, reference_id)
        refs[key] = LearnersOperationalSummarySourceReference(
            source_authority=authority,
            source_reference_type=reference_type,
            source_reference_id=reference_id,
        )

    add(
        TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
        "teacher_operations_projection",
        f"{TEACHER_OPERATIONS_PROJECTION_AUTHORITY}:{projection.scope.teacher_id}",
    )
    for source in projection.sources:
        authority = _authority_for_source_provenance(source)
        add(authority, "source_provenance", authority)
    for item in projection.attention:
        add(
            item.source_authority,
            "learner_attention",
            item.attention_id,
        )
    return tuple(refs[key] for key in sorted(refs))


def _authority_for_source_provenance(source: SourceProvenance) -> str:
    return _SOURCE_PROVENANCE_AUTHORITY_MAP.get(source.source, source.source)


def _source_reference_ids_for_attention(
    projection: TeacherOperationsProjection,
) -> tuple[str, ...]:
    return tuple(item.attention_id for item in projection.attention)


def _meaning(
    freshness: LearnersOperationalSummaryFreshness,
    projection: TeacherOperationsProjection | None,
) -> tuple[LearnersOperationalSummaryMeaning, ...]:
    if projection is None:
        return ()

    projection_ref = f"{TEACHER_OPERATIONS_PROJECTION_AUTHORITY}:{projection.scope.teacher_id}"
    attention_refs = _source_reference_ids_for_attention(projection)
    items: list[LearnersOperationalSummaryMeaning] = [
        LearnersOperationalSummaryMeaning(
            meaning_id="learner_care",
            kind="learner_care",
            source_authority=TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
            teacher_meaning="Learners has accepted learner-care orientation.",
            reason=(
                "Accepted Teacher Operations projection is available for "
                "Learners envelope production."
            ),
            source_reference_ids=(projection_ref,),
        ),
    ]

    if projection.learners:
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="learner_progress",
                kind="learner_progress",
                source_authority=TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
                teacher_meaning="Learners has accepted learner progress meaning.",
                reason="Teacher Operations projection contains accepted learner progress rows.",
                source_reference_ids=(projection_ref,),
            )
        )

    if any(row.progress.state == "completed" for row in projection.learners):
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="learner_milestone",
                kind="learner_milestone",
                source_authority=LESSON_COMPLETIONS_AUTHORITY,
                teacher_meaning="Learners has accepted learner milestone meaning.",
                reason="At least one accepted learner progress row is completed.",
                source_reference_ids=(projection_ref,),
            )
        )

    if projection.attention:
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="learner_risk",
                kind="learner_risk",
                source_authority=TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
                teacher_meaning="Learners has accepted learner risk or attention meaning.",
                reason="Teacher Operations projection contains accepted learner attention.",
                source_reference_ids=attention_refs,
            )
        )
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="follow_up_need",
                kind="follow_up_need",
                source_authority=TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
                teacher_meaning="Learners has accepted follow-up meaning.",
                reason="Accepted learner attention can later inform teacher follow-up.",
                source_reference_ids=attention_refs,
            )
        )

    if any(item.code in _ACCESS_ATTENTION_CODES for item in projection.attention):
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="access_effect",
                kind="access_effect",
                source_authority=COURSE_ENROLLMENT_ACCESS_AUTHORITY,
                teacher_meaning="Learners has accepted access-effect meaning.",
                reason="Accepted learner attention includes access-related effects.",
                source_reference_ids=attention_refs,
            )
        )

    if any(item.code in _READINESS_ATTENTION_CODES for item in projection.attention):
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="learner_readiness",
                kind="learner_readiness",
                source_authority=LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY,
                teacher_meaning="Learners has accepted readiness or progression meaning.",
                reason="Accepted learner attention includes Intro or progression readiness.",
                source_reference_ids=attention_refs,
            )
        )

    if freshness in {"degraded", "recovering", "conflicting"}:
        items.append(
            LearnersOperationalSummaryMeaning(
                meaning_id="safe_wait",
                kind="safe_wait",
                source_authority=TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
                teacher_meaning=(
                    "Some Learners meaning may need to stay quiet until source "
                    "freshness or conflict is trustworthy."
                ),
                reason="Learners envelope freshness is not fully fresh.",
                source_reference_ids=(projection_ref,),
            )
        )

    return tuple(items)


def _action_target_authority(action: TeacherProjectionAction) -> str | None:
    if action.action is None:
        return None
    return _ACTION_TARGET_AUTHORITY_MAP.get(action.action)


def _action_teacher_intent(action: TeacherProjectionAction) -> str:
    if action.action is None:
        return "preserve_learner_intent"
    return _ACTION_TEACHER_INTENT.get(action.action, "preserve_learner_intent")


def _action_availability(action: TeacherProjectionAction) -> str:
    return "available" if action.enabled else "blocked"


def _delegated_action_references(
    projection: TeacherOperationsProjection | None,
) -> tuple[LearnersOperationalSummaryDelegatedActionReference, ...]:
    if projection is None:
        return ()
    refs: dict[str, LearnersOperationalSummaryDelegatedActionReference] = {}
    projection_ref = f"{TEACHER_OPERATIONS_PROJECTION_AUTHORITY}:{projection.scope.teacher_id}"

    def add(action: TeacherProjectionAction, *, source_reference_id: str) -> None:
        if action.action is None:
            return
        target = _action_target_authority(action)
        if target is None:
            return
        action_ref = f"learners:{action.action}:{source_reference_id}"
        refs[action_ref] = LearnersOperationalSummaryDelegatedActionReference(
            action_ref=action_ref,
            target_source_authority=target,
            teacher_intent=_action_teacher_intent(action),
            availability=_action_availability(action),
            reason=(
                "Teacher Operations projection exposes this as source-owned "
                "teacher intent only; execution remains delegated."
            ),
            source_reference_ids=(source_reference_id,),
        )

    for action in projection.actions:
        add(action, source_reference_id=projection_ref)

    for row in projection.learners:
        row_ref = f"{row.learner.user_id}:{row.course.course_id}"
        for action in row.actions:
            add(action, source_reference_id=row_ref)

    for attention in projection.attention:
        for action in attention.allowed_actions:
            add(action, source_reference_id=attention.attention_id)

    return tuple(refs[key] for key in sorted(refs))


def _trust_limits(
    freshness: LearnersOperationalSummaryFreshness,
    projection: TeacherOperationsProjection | None,
) -> tuple[str, ...]:
    if projection is None:
        return (
            "Learners Summary absence is not proof that learner source work is absent.",
            "TOS must not replace the absent envelope by reading raw learner projections.",
        )
    limits = [
        "Envelope meaning is limited to accepted Teacher Operations projection meaning.",
        "The envelope does not expose raw learner rows, profile fields, course inventories, or repository data.",
        "TOS must not use this envelope to infer Primary Teacher Outcome or Teacher Capability.",
    ]
    if freshness in {"stale", "degraded", "unavailable", "conflicting", "recovering"}:
        limits.append(
            "TOS must preserve the envelope freshness and degradation state during composition."
        )
    return tuple(limits)


def produce_learners_operational_summary_envelope(
    projection: TeacherOperationsProjection | None,
    *,
    produced_at: datetime | None = None,
) -> LearnersOperationalSummaryEnvelope:
    if projection is not None and not _projection_is_accepted(projection):
        raise ValueError(
            "learners envelope requires an accepted Teacher Operations projection"
        )
    accepted_at = _produced_at(projection, produced_at)
    freshness = _freshness_for(projection)
    source_references = _source_references(projection)
    delegated_actions = _delegated_action_references(projection)
    source_authorities = _dedupe_strings(
        (
            TEACHER_OPERATIONS_PROJECTION_AUTHORITY if projection is not None else None,
            *(reference.source_authority for reference in source_references),
            *(action.target_source_authority for action in delegated_actions),
        )
    )
    return LearnersOperationalSummaryEnvelope(
        freshness=freshness,
        availability=_availability_for(freshness),
        lifecycle=_lifecycle_for(freshness),
        accepted_teacher_relevance=_relevance_for(freshness, projection),
        summary_meaning=_summary_meaning(freshness, projection),
        accepted_teacher_orientation=_orientation(freshness, projection),
        source_authorities=source_authorities,
        source_references=source_references,
        source_projection_references=_projection_reference(projection, accepted_at),
        meaning=_meaning(freshness, projection),
        delegated_action_references=delegated_actions,
        trust_limits=_trust_limits(freshness, projection),
        produced_at=accepted_at,
    )


def read_learners_operational_summary_capabilities() -> dict[str, object]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "operational_space": "learners",
        "canonical_operational_summary_envelope": True,
        "source_authorities_own_truth": True,
        "learner_authority_owns_envelope": True,
        "tos_owns_summary_composition_only": True,
        "consumes_accepted_teacher_operations_projection": True,
        "raw_projection_exposure": False,
        "raw_database_rows": False,
        "raw_learner_lists": False,
        "raw_course_inventories": False,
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
    "produce_learners_operational_summary_envelope",
    "read_learners_operational_summary_capabilities",
]
