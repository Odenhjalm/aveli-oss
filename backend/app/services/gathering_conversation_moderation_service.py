
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from typing import Any

from ..db import pool
from ..repositories import gathering_conversations as conversation_repo
from ..schemas import gathering_conversations as schemas
from . import gathering_conversation_service


logger = logging.getLogger(__name__)


class GatheringModerationNotFoundError(LookupError):
    pass


class GatheringModerationForbiddenError(PermissionError):
    pass


class GatheringModerationConflictError(RuntimeError):
    pass


# The four moderation actions slot `0134`'s visibility states admit. Pin is not
# among them and cannot become one: the substrate carries no pinned column
# (§7.2 has no substrate here), so there is nothing for a pin action to write.
ACTION_HIDE = "hide"
ACTION_RESTORE = "restore"
ACTION_REDACT = "redact"
ACTION_DELETE = "delete"

MODERATION_ACTIONS = (ACTION_HIDE, ACTION_RESTORE, ACTION_REDACT, ACTION_DELETE)


_AUTHORIZED_TRANSITIONS: dict[tuple[str, str], str] = {
    (conversation_repo.VISIBILITY_ACCEPTED, ACTION_HIDE): (
        conversation_repo.VISIBILITY_HIDDEN
    ),
    (conversation_repo.VISIBILITY_RESTORED, ACTION_HIDE): (
        conversation_repo.VISIBILITY_HIDDEN
    ),
    (conversation_repo.VISIBILITY_HIDDEN, ACTION_RESTORE): (
        conversation_repo.VISIBILITY_RESTORED
    ),
    (conversation_repo.VISIBILITY_ACCEPTED, ACTION_REDACT): (
        conversation_repo.VISIBILITY_REDACTED
    ),
    (conversation_repo.VISIBILITY_HIDDEN, ACTION_REDACT): (
        conversation_repo.VISIBILITY_REDACTED
    ),
    (conversation_repo.VISIBILITY_ACCEPTED, ACTION_DELETE): (
        conversation_repo.VISIBILITY_DELETED
    ),
    (conversation_repo.VISIBILITY_HIDDEN, ACTION_DELETE): (
        conversation_repo.VISIBILITY_DELETED
    ),
}

_BODY_BEARING_STATES = frozenset(
    {
        conversation_repo.VISIBILITY_HIDDEN,
        conversation_repo.VISIBILITY_RESTORED,
    }
)

AUTHORITY_TEACHER_MODERATION = "gathering_teacher_moderation"


_EVENT_TYPE_BY_RESULTING_STATE: dict[str, str] = {
    conversation_repo.VISIBILITY_HIDDEN: conversation_repo.EVENT_MESSAGE_HIDDEN,
    conversation_repo.VISIBILITY_RESTORED: conversation_repo.EVENT_MESSAGE_RESTORED,
    conversation_repo.VISIBILITY_REDACTED: conversation_repo.EVENT_MESSAGE_REDACTED,
    conversation_repo.VISIBILITY_DELETED: conversation_repo.EVENT_MESSAGE_DELETED,
}

# Slot `0134` names the message column `visibility_state`; slot `0135` names the
# ledger columns `previous_lifecycle_status` / `next_lifecycle_status`, after
# CONV-A's own. For the states a transition can begin or end in the two
# vocabularies use the same words, and this table says so explicitly rather than
# passing one through as the other.
#
# `submitted` and `rejected` are deliberately absent. They are acceptance-time
# states of slot `0134`'s domain that no authorized transition begins or ends in
# (§5.3 creates no ledger row for a refusal, and `submitted -> accepted` is the
# acceptance point's genesis, not a moderation transition), and slot `0135`'s
# own lifecycle check would refuse either. A value with no entry raises inside
# the write transaction rather than reaching the column.
_LIFECYCLE_STATUS_BY_VISIBILITY_STATE: dict[str, str] = {
    conversation_repo.VISIBILITY_ACCEPTED: "accepted",
    conversation_repo.VISIBILITY_HIDDEN: "hidden",
    conversation_repo.VISIBILITY_REDACTED: "redacted",
    conversation_repo.VISIBILITY_DELETED: "deleted",
    conversation_repo.VISIBILITY_RESTORED: "restored",
}

REASON_UNAUTHENTICATED_SUBJECT = "unauthenticated_subject"
REASON_SUBJECT_UNKNOWN = "subject_not_an_application_subject"
REASON_DELETION_STATE_BLOCKS = "account_deletion_state_blocks_moderation"
REASON_NOT_GATHERING_OWNER = gathering_conversation_service.REASON_NOT_GATHERING_OWNER
REASON_CONVERSATION_NOT_FOUND = "gathering_conversation_not_found"
REASON_MESSAGE_NOT_FOUND = "gathering_conversation_message_not_found"
REASON_INVALID_TRANSITION = "invalid_gathering_conversation_message_transition"
REASON_UNKNOWN_ACTION = "unknown_gathering_conversation_moderation_action"


def _emit_moderation_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    conversation_id: str | None = None,
    message_id: str | None = None,
    actor_subject_id: str | None = None,
    action: str | None = None,
    previous_visibility_state: str | None = None,
    next_visibility_state: str | None = None,
    authority_source: str | None = None,
    reason_code: str | None = None,
) -> None:
    """The transition's evidence, with this act's boundaries stated as data.

    Mirrors the shipped Classroom Conversation observability shape. No message
    body is ever logged, and no field below is authority for anything: the
    `False` flags are assertions about what this transition did **not** do, so
    that "content-bounded" is observable rather than merely intended (§6.1).
    """
    logger.info(
        "gathering_conversation_moderation_%s",
        event_type,
        extra={
            "gathering_conversation_moderation": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "conversation_id": conversation_id,
                "message_id": message_id,
                "actor_subject_id": actor_subject_id,
                "action": action,
                "previous_visibility_state": previous_visibility_state,
                "next_visibility_state": next_visibility_state,
                "authority_source": authority_source,
                "reason_code": reason_code,
                "raw_content_logged": False,
                # §6.1, content-bounded. None of these is created, written, or
                # reachable from a moderation transition.
                "account_sanction": False,
                "classroom_removal": False,
                "course_access_change": False,
                "billing_effect": False,
                "platform_enforcement": False,
                # §6.2 and §3.2: one conversation, one moderation authority.
                "per_classroom_moderation_view": False,
                "per_classroom_visibility_divergence": False,
                "independent_moderator_role": False,
                # The boundaries this slice keeps.
                "frontend_authority": False,
                "frontend_visibility_decision": False,
                "eligibility_created": False,
                "pin_transition": False,
                "substrate_defined": False,
                "socket_transport": False,
                "fan_out_touched": False,
                "subject_scoped_delivery": False,
                "notification_dependency": False,
                "provider_dependency": False,
                "classroom_conversation_authority": False,
            }
        },
    )


@asynccontextmanager
async def _write_connection(conn: Any | None):
    """Run the transition under the caller's transaction, or under one of ours."""
    if conn is not None:
        yield conn
        return
    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        try:
            yield pool_conn
            await pool_conn.commit()
        except Exception:
            await pool_conn.rollback()
            raise


@dataclass(frozen=True, slots=True)
class _ResolvedTransition:
    next_visibility_state: str
    message_body: str | None


def _normalized(value: Any) -> str:
    return str(value or "").strip()


def _lifecycle_status(visibility_state: str) -> str:
    """Translate slot `0134`'s visibility word into slot `0135`'s lifecycle word."""
    try:
        return _LIFECYCLE_STATUS_BY_VISIBILITY_STATE[_normalized(visibility_state)]
    except KeyError as exc:  # pragma: no cover - unreachable under §6.1's set
        raise RuntimeError(
            "Gathering Conversation transition produced no lifecycle status: "
            f"{visibility_state!r}"
        ) from exc


def require_transition(
    *,
    current_visibility_state: str,
    action: str,
    current_message_body: str | None,
) -> _ResolvedTransition:
    normalized_action = _normalized(action)
    if normalized_action not in MODERATION_ACTIONS:
        raise GatheringModerationConflictError(REASON_UNKNOWN_ACTION)

    next_state = _AUTHORIZED_TRANSITIONS.get(
        (_normalized(current_visibility_state), normalized_action)
    )
    if next_state is None:
        raise GatheringModerationConflictError(REASON_INVALID_TRANSITION)

    return _ResolvedTransition(
        next_visibility_state=next_state,
        message_body=(
            current_message_body if next_state in _BODY_BEARING_STATES else None
        ),
    )


async def _require_moderating_teacher(
    *,
    gathering_id: str,
    actor_subject_id: str,
) -> gathering_conversation_service.GatheringModerationAuthority:
    normalized_gathering_id = _normalized(gathering_id)
    normalized_actor_id = _normalized(actor_subject_id)

    if not normalized_actor_id:
        _emit_moderation_event(
            event_type="moderation_authority_evaluated",
            result="denied",
            gathering_id=normalized_gathering_id or None,
            reason_code=REASON_UNAUTHENTICATED_SUBJECT,
        )
        raise GatheringModerationForbiddenError(REASON_UNAUTHENTICATED_SUBJECT)

    subject = await conversation_repo.get_subject_participation_state(
        normalized_actor_id,
    )
    if subject is None:
        _emit_moderation_event(
            event_type="moderation_authority_evaluated",
            result="denied",
            gathering_id=normalized_gathering_id or None,
            actor_subject_id=normalized_actor_id,
            reason_code=REASON_SUBJECT_UNKNOWN,
        )
        raise GatheringModerationForbiddenError(REASON_SUBJECT_UNKNOWN)
    if _normalized(subject.get("deletion_state")) != "active":
        _emit_moderation_event(
            event_type="moderation_authority_evaluated",
            result="denied",
            gathering_id=normalized_gathering_id or None,
            actor_subject_id=normalized_actor_id,
            reason_code=REASON_DELETION_STATE_BLOCKS,
        )
        raise GatheringModerationForbiddenError(REASON_DELETION_STATE_BLOCKS)

    authority = await gathering_conversation_service.resolve_moderation_authority(
        gathering_id=normalized_gathering_id,
        subject_id=normalized_actor_id,
    )
    if not authority.is_owning_teacher:
        _emit_moderation_event(
            event_type="moderation_authority_evaluated",
            result="denied",
            gathering_id=normalized_gathering_id or None,
            actor_subject_id=normalized_actor_id,
            authority_source=authority.authority_source,
            reason_code=authority.reason_code or REASON_NOT_GATHERING_OWNER,
        )
        raise GatheringModerationForbiddenError(
            authority.reason_code or REASON_NOT_GATHERING_OWNER
        )

    _emit_moderation_event(
        event_type="moderation_authority_evaluated",
        result="accepted",
        gathering_id=normalized_gathering_id,
        actor_subject_id=normalized_actor_id,
        authority_source=authority.authority_source,
    )
    return authority


async def _apply_moderation_transition(
    *,
    gathering_id: str,
    message_id: str,
    actor_subject_id: str,
    action: str,
    reason_code: str | None,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageResponse:
    normalized_gathering_id = _normalized(gathering_id)
    normalized_message_id = _normalized(message_id)
    normalized_actor_id = _normalized(actor_subject_id)

    authority = await _require_moderating_teacher(
        gathering_id=normalized_gathering_id,
        actor_subject_id=normalized_actor_id,
    )

    identity = await conversation_repo.get_conversation_identity_by_gathering_id(
        normalized_gathering_id,
        conn=conn,
    )
    if identity is None:
        _emit_moderation_event(
            event_type="moderation_transition",
            result="not_found",
            gathering_id=normalized_gathering_id,
            actor_subject_id=normalized_actor_id,
            message_id=normalized_message_id or None,
            action=action,
            reason_code=REASON_CONVERSATION_NOT_FOUND,
        )
        raise GatheringModerationNotFoundError(REASON_CONVERSATION_NOT_FOUND)
    conversation_id = _normalized(identity["conversation_id"])

    async with _write_connection(conn) as write_conn:
        message = await conversation_repo.get_message_for_update(
            conversation_id=conversation_id,
            message_id=normalized_message_id,
            conn=write_conn,
        )
        if message is None:
            _emit_moderation_event(
                event_type="moderation_transition",
                result="not_found",
                gathering_id=normalized_gathering_id,
                conversation_id=conversation_id,
                message_id=normalized_message_id or None,
                actor_subject_id=normalized_actor_id,
                action=action,
                reason_code=REASON_MESSAGE_NOT_FOUND,
            )
            raise GatheringModerationNotFoundError(REASON_MESSAGE_NOT_FOUND)

        previous_state = _normalized(message.get("visibility_state"))
        try:
            transition = require_transition(
                current_visibility_state=previous_state,
                action=action,
                current_message_body=message.get("message_body"),
            )
        except GatheringModerationConflictError as exc:
            _emit_moderation_event(
                event_type="moderation_transition",
                result="refused",
                gathering_id=normalized_gathering_id,
                conversation_id=conversation_id,
                message_id=normalized_message_id,
                actor_subject_id=normalized_actor_id,
                action=action,
                previous_visibility_state=previous_state,
                authority_source=AUTHORITY_TEACHER_MODERATION,
                reason_code=str(exc),
            )
            raise

        updated = await conversation_repo.update_message_visibility(
            message_id=normalized_message_id,
            next_visibility_state=transition.next_visibility_state,
            message_body=transition.message_body,
            conn=write_conn,
        )

        try:
            event_type = _EVENT_TYPE_BY_RESULTING_STATE[
                transition.next_visibility_state
            ]
        except KeyError as exc:  # pragma: no cover - unreachable under §6.1's set
            raise RuntimeError(
                "Gathering Conversation transition produced no event type: "
                f"{transition.next_visibility_state!r}"
            ) from exc

        previous_body = message.get("message_body")
        await conversation_repo.append_gathering_message_event(
            message=updated,
            event_type=event_type,
            previous_lifecycle_status=_lifecycle_status(previous_state),
            next_lifecycle_status=_lifecycle_status(
                _normalized(updated["visibility_state"])
            ),
            actor_subject_id=normalized_actor_id,
            authority_source=AUTHORITY_TEACHER_MODERATION,
            reason_code=_normalized(reason_code) or None,
            content_hash=(
                gathering_conversation_service.content_hash(previous_body)
                if previous_body
                else None
            ),
            conn=write_conn,
        )

    _emit_moderation_event(
        event_type="moderation_transition",
        result="applied",
        gathering_id=normalized_gathering_id,
        conversation_id=conversation_id,
        message_id=_normalized(updated["message_id"]),
        actor_subject_id=normalized_actor_id,
        action=action,
        previous_visibility_state=previous_state,
        next_visibility_state=_normalized(updated["visibility_state"]),
        authority_source=AUTHORITY_TEACHER_MODERATION,
        reason_code=reason_code,
    )

    # The moderated message, as the projection produces it. The read re-applies
    # §5.1/§5.2 for this subject, so the moderator's own teacher-only visibility
    # of a hidden item is the projection's property (§6.1) rather than something
    # this function granted. The teacher's surface merges this message on its
    # `message_id`; nothing else is delivered by this act.
    projection = await gathering_conversation_service.read_conversation_for_subject(
        gathering_id=authority.gathering_id,
        subject_id=authority.subject_id,
        conn=conn,
    )
    moderated = next(
        (
            item
            for item in projection.messages
            if str(item.message_id) == _normalized(updated["message_id"])
        ),
        None,
    )
    if moderated is None:  # pragma: no cover - unreachable under §6.1's set
        raise GatheringModerationNotFoundError(REASON_MESSAGE_NOT_FOUND)
    return schemas.GatheringConversationMessageResponse(
        conversation=projection,
        message=moderated,
    )


async def hide_message(  # noqa: D401 - mirrors the shipped moderation form
    gathering_id: str,
    message_id: str,
    payload: schemas.GatheringConversationModerationRequest,
    *,
    teacher_id: str,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageResponse:
    return await _apply_moderation_transition(
        gathering_id=gathering_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        action=ACTION_HIDE,
        reason_code=payload.reason_code,
        conn=conn,
    )


async def restore_message(
    gathering_id: str,
    message_id: str,
    payload: schemas.GatheringConversationModerationRequest,
    *,
    teacher_id: str,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageResponse:
    """`hidden -> restored` (§6.1) — the item returns to accepted visibility."""
    return await _apply_moderation_transition(
        gathering_id=gathering_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        action=ACTION_RESTORE,
        reason_code=payload.reason_code,
        conn=conn,
    )


async def redact_message(
    gathering_id: str,
    message_id: str,
    payload: schemas.GatheringConversationModerationRequest,
    *,
    teacher_id: str,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageResponse:
    """`accepted -> redacted`, `hidden -> redacted` (§6.1).

    The item keeps its position in the canonical order and loses its raw
    content, which is what *"visible only as an approved redaction projection"*
    means over slot `0134`'s body check.
    """
    return await _apply_moderation_transition(
        gathering_id=gathering_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        action=ACTION_REDACT,
        reason_code=payload.reason_code,
        conn=conn,
    )


async def delete_message(
    gathering_id: str,
    message_id: str,
    payload: schemas.GatheringConversationModerationRequest,
    *,
    teacher_id: str,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageResponse:
    """`accepted -> deleted`, `hidden -> deleted` (§6.1).

    Included because the transition set carries it. It is a **conversation
    content** state and nothing beyond one: no account, Classroom, Course-access,
    billing or platform effect follows from it (§6.1).
    """
    return await _apply_moderation_transition(
        gathering_id=gathering_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        action=ACTION_DELETE,
        reason_code=payload.reason_code,
        conn=conn,
    )
