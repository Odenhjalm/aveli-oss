
from __future__ import annotations

import logging

from .. import capability_route_registry
from ..schemas import classrooms as schemas


logger = logging.getLogger(__name__)


# The route group whose posture C1 §7 names: the Classroom mutation the beta
# segment is denied. Read from the registry, never redefined here.
CLASSROOM_CONVERSATION_MUTATION_METHOD = "POST"
CLASSROOM_CONVERSATION_MUTATION_ROUTE = (
    "/classrooms/{classroom_id}/conversation/messages"
)

# Who decided, named as the composition's own sources.
AUTHORITY_CAPABILITY_POSTURE = "capability_route_registry"
AUTHORITY_CLASSROOM_ACCESS = "classroom_access_authority"

REASON_AUTHORING_AVAILABLE = "authoring_available"
REASON_CLASSROOM_ACCESS_WITHOUT_AUTHORING = "classroom_access_without_authoring"
REASON_CAPABILITY_POSTURE_UNREADABLE = "capability_posture_unreadable"
REASON_RUNTIME_SEGMENT_UNRESOLVED = "runtime_segment_unresolved"

READ_ONLY_MESSAGE = (
    "Du följer lektionen live. Just nu kan du läsa samtalet men inte skriva."
)

AUTHORING_ACCESS_ROLES = frozenset({"learner", "teacher"})


def _emit_authoring_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None,
    subject_id: str | None,
    runtime_segment: str | None,
    reason_code: str,
    authority_source: str,
) -> None:
    """Structured evidence. No field below is authority for anything."""
    logger.info(
        "classroom_live_conversation_authoring_%s",
        event_type,
        extra={
            "classroom_live_conversation_authoring": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "subject_id": subject_id,
                "runtime_segment": runtime_segment,
                "reason_code": reason_code,
                "authority_source": authority_source,
                # None of these are true of this composition, and the event says
                # so rather than leaving it to be read in.
                "segment_policy_changed": False,
                "capability_granted": False,
                "eligibility_created": False,
                "acceptance_decided": False,
                "frontend_authority": False,
                "message_authored_by_frontend": False,
                "media_grant_touched": False,
                "moderation_transition": False,
                "resting_conversation_surface_touched": False,
            }
        },
    )


def _read_only(
    *,
    reason_code: str,
    authority_source: str,
) -> schemas.ClassroomLiveConversationAuthoringProjection:
    return schemas.ClassroomLiveConversationAuthoringProjection(
        state="read_only",
        reason_code=reason_code,
        authority_source=authority_source,
        message=READ_ONLY_MESSAGE,
    )


def capability_posture_denial(runtime_segment: str | None) -> str | None:
    segment = str(runtime_segment or "").strip()
    if not segment:
        return REASON_RUNTIME_SEGMENT_UNRESOLVED

    record = capability_route_registry.lookup_capability_route_classification(
        CLASSROOM_CONVERSATION_MUTATION_METHOD,
        CLASSROOM_CONVERSATION_MUTATION_ROUTE,
    )
    if record is None:
        return REASON_CAPABILITY_POSTURE_UNREADABLE

    decisions = dict(record.runtime_posture_decisions)
    decision = str(decisions.get(segment) or "").strip()
    if not decision:
        # A segment the posture does not classify is not a segment this
        # projection offers authoring to.
        return REASON_CAPABILITY_POSTURE_UNREADABLE
    if decision.startswith("deny_"):
        return decision
    return None


def compose_authoring_availability_for_entry_view(
    *,
    classroom_id: str,
    subject_id: str,
    access: schemas.ClassroomAccessDecision,
    runtime_segment: str | None,
) -> schemas.ClassroomLiveConversationAuthoringProjection:
    """Compose the entry projection's authoring availability, fail-closed.

    Order is deliberate: the capability posture is the denial C1 §7 names, and it
    is decided for the runtime segment regardless of who the subject is, so it is
    read first. What follows is the Classroom access authority's answer for this
    subject, consumed as given.
    """
    normalized_classroom_id = str(classroom_id or "").strip() or None
    normalized_subject_id = str(subject_id or "").strip() or None
    normalized_segment = str(runtime_segment or "").strip() or None

    posture_denial = capability_posture_denial(runtime_segment)
    if posture_denial is not None:
        _emit_authoring_event(
            event_type="availability_composed",
            result="read_only",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_subject_id,
            runtime_segment=normalized_segment,
            reason_code=posture_denial,
            authority_source=AUTHORITY_CAPABILITY_POSTURE,
        )
        return _read_only(
            reason_code=posture_denial,
            authority_source=AUTHORITY_CAPABILITY_POSTURE,
        )

    if not access.allowed or str(access.role or "") not in AUTHORING_ACCESS_ROLES:
        _emit_authoring_event(
            event_type="availability_composed",
            result="read_only",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_subject_id,
            runtime_segment=normalized_segment,
            reason_code=REASON_CLASSROOM_ACCESS_WITHOUT_AUTHORING,
            authority_source=AUTHORITY_CLASSROOM_ACCESS,
        )
        return _read_only(
            reason_code=REASON_CLASSROOM_ACCESS_WITHOUT_AUTHORING,
            authority_source=AUTHORITY_CLASSROOM_ACCESS,
        )

    _emit_authoring_event(
        event_type="availability_composed",
        result="available",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_subject_id,
        runtime_segment=normalized_segment,
        reason_code=REASON_AUTHORING_AVAILABLE,
        authority_source=AUTHORITY_CLASSROOM_ACCESS,
    )
    return schemas.ClassroomLiveConversationAuthoringProjection(
        state="available",
        reason_code=REASON_AUTHORING_AVAILABLE,
        authority_source=AUTHORITY_CLASSROOM_ACCESS,
        message=None,
    )
