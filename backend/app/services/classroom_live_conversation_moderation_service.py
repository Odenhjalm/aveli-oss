
from __future__ import annotations

import logging

from ..schemas import classrooms as schemas
from . import gathering_conversation_service


logger = logging.getLogger(__name__)


AUTHORITY_GATHERING_OWNERSHIP = (
    gathering_conversation_service.ELIGIBILITY_AUTHORITY_GATHERING_TEACHER
)

REASON_MODERATION_AVAILABLE = "gathering_owner_moderation_available"
REASON_NO_LIVE_GATHERING = "no_live_gathering_for_classroom"
REASON_NOT_GATHERING_OWNER = (
    gathering_conversation_service.REASON_NOT_GATHERING_OWNER
)


def _emit_moderation_availability_event(
    *,
    result: str,
    classroom_id: str | None,
    gathering_id: str | None,
    subject_id: str | None,
    reason_code: str,
) -> None:
    """Structured evidence. No field below is authority for anything."""
    logger.info(
        "classroom_live_conversation_moderation_availability_composed",
        extra={
            "classroom_live_conversation_moderation": {
                "result": result,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "reason_code": reason_code,
                "authority_source": AUTHORITY_GATHERING_OWNERSHIP,
                # None of these is true of this composition, and the event says
                # so rather than leaving it to be read in.
                "moderation_authority_created": False,
                "moderation_transition": False,
                "moderation_granted": False,
                "eligibility_created": False,
                "per_classroom_moderation_view": False,
                "frontend_authority": False,
                "message_authored": False,
                "pin_composed": False,
                "lifecycle_read_as_conversation_truth": False,
            }
        },
    )


def _unavailable(reason_code: str) -> schemas.ClassroomLiveConversationModerationProjection:
    return schemas.ClassroomLiveConversationModerationProjection(
        state="unavailable",
        reason_code=reason_code,
        authority_source=AUTHORITY_GATHERING_OWNERSHIP,
    )


async def compose_moderation_availability_for_entry_view(
    *,
    classroom_id: str,
    subject_id: str,
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomLiveConversationModerationProjection:
    normalized_classroom_id = str(classroom_id or "").strip() or None
    normalized_subject_id = str(subject_id or "").strip() or None

    gathering_id = (
        str(live_state.gathering_id) if live_state.gathering_id is not None else ""
    )
    if not gathering_id or not normalized_subject_id:
        _emit_moderation_availability_event(
            result="unavailable",
            classroom_id=normalized_classroom_id,
            gathering_id=None,
            subject_id=normalized_subject_id,
            reason_code=REASON_NO_LIVE_GATHERING,
        )
        return _unavailable(REASON_NO_LIVE_GATHERING)

    authority = await gathering_conversation_service.resolve_moderation_authority(
        gathering_id=gathering_id,
        subject_id=normalized_subject_id,
    )
    if not authority.is_owning_teacher:
        # One ground, whoever the subject is: they do not own the parent
        # Gathering. A learner and a teacher of another eligible Classroom read
        # the same answer here, which is exactly §6.2's point.
        reason_code = authority.reason_code or REASON_NOT_GATHERING_OWNER
        _emit_moderation_availability_event(
            result="unavailable",
            classroom_id=normalized_classroom_id,
            gathering_id=gathering_id,
            subject_id=normalized_subject_id,
            reason_code=reason_code,
        )
        return _unavailable(reason_code)

    _emit_moderation_availability_event(
        result="available",
        classroom_id=normalized_classroom_id,
        gathering_id=gathering_id,
        subject_id=normalized_subject_id,
        reason_code=REASON_MODERATION_AVAILABLE,
    )
    return schemas.ClassroomLiveConversationModerationProjection(
        state="available",
        reason_code=REASON_MODERATION_AVAILABLE,
        authority_source=authority.authority_source,
    )
