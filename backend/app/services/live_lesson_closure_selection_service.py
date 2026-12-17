
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any, Mapping

from ..repositories import gathering_conversations as conversation_repo
from ..repositories import live_lesson_closure as closure_repo
from . import gathering_conversation_service
from . import live_lesson_closure_service


logger = logging.getLogger(__name__)


SELECTABLE_VISIBILITY_STATES = (
    conversation_repo.VISIBILITY_ACCEPTED,
    conversation_repo.VISIBILITY_RESTORED,
)

SELECTION_AUTHORITY_SOURCE = "gathering_teacher_ownership"

# Grounds on which no offer is made. None of them is an error, and none produces
# a dead end: an absent offer is simply an absent offer.
NOT_OFFERED_GATHERING_NOT_FOUND = "gathering_not_found"
NOT_OFFERED_NO_CONVERSATION = "gathering_has_no_conversation"
NOT_OFFERED_ALREADY_REMOVED = "contents_already_removed"
NOT_OFFERED_NOT_GATHERING_OWNER = "subject_does_not_own_parent_gathering"
NOT_OFFERED_UNAVAILABLE = "selection_offer_unavailable"


def _emit_selection_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    conversation_id: str | None = None,
    subject_id: str | None = None,
    item_count: int | None = None,
    not_offered_reason: str | None = None,
) -> None:
    logger.info(
        "live_lesson_closure_selection",
        extra={
            "live_lesson_closure_selection": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "conversation_id": conversation_id,
                "subject_id": subject_id,
                "item_count": item_count,
                "not_offered_reason": not_offered_reason,
                "authority_source": SELECTION_AUTHORITY_SOURCE,
                # Stated as evidence that this slice claims none of them.
                "target_authority": False,
                "promotion_authority": False,
                "removal_authority": False,
                "moderation_authority": False,
            }
        },
    )


def _normalized(value: Any) -> str:
    return str(value or "").strip()


@dataclass(frozen=True, slots=True)
class SelectableItem:

    message_id: str
    message_sequence: int
    author_subject_id: str | None
    author_state: str
    author_display_name: str | None
    message_body: str | None
    visibility_state: str
    created_at: datetime | None


@dataclass(frozen=True, slots=True)
class SelectionOffer:
    """§3.2's offer, resolved for one subject and one lesson.

    `is_offered` is the single predicate a surface should branch on. When it is
    `False`, `items` is empty and `not_offered_reason` names the ground — never
    as an error, and never as something the subject must resolve.

    `is_closed` and `closure` are carried so a surface may choose to present at
    close (`C2` §4's modal form) without this module deciding that it must.
    """

    gathering_id: str
    conversation_id: str | None
    subject_id: str
    is_offered: bool
    items: tuple[SelectableItem, ...]
    is_closed: bool
    authority_source: str
    not_offered_reason: str | None = None

    @property
    def item_count(self) -> int:
        return len(self.items)


def _not_offered(
    *,
    gathering_id: str,
    subject_id: str,
    reason: str,
    conversation_id: str | None = None,
    is_closed: bool = False,
) -> SelectionOffer:
    return SelectionOffer(
        gathering_id=gathering_id,
        conversation_id=conversation_id,
        subject_id=subject_id,
        is_offered=False,
        items=(),
        is_closed=is_closed,
        authority_source=SELECTION_AUTHORITY_SOURCE,
        not_offered_reason=reason,
    )


def _selectable_item(row: Mapping[str, Any]) -> SelectableItem:
    return SelectableItem(
        message_id=str(row["message_id"]),
        message_sequence=int(row["message_sequence"]),
        author_subject_id=(
            str(row["author_subject_id"])
            if row.get("author_subject_id") is not None
            else None
        ),
        author_state=str(row.get("author_state") or "active"),
        author_display_name=row.get("author_display_name"),
        message_body=row.get("message_body"),
        visibility_state=str(row["visibility_state"]),
        created_at=row.get("created_at"),
    )


async def resolve_selection_offer(
    *,
    gathering_id: str,
    subject_id: str,
) -> SelectionOffer:
    """Is this subject offered selection for this lesson, and over what?

    Fail-closed in the direction that matters for an offer: any question that
    cannot be answered produces no offer. A subject is never shown a selection
    they may not make, and no item is ever offered on an unresolved visibility.
    """
    normalized_gathering_id = _normalized(gathering_id)
    normalized_subject_id = _normalized(subject_id)

    if not normalized_gathering_id or not normalized_subject_id:
        return _not_offered(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            reason=NOT_OFFERED_GATHERING_NOT_FOUND,
        )

    # The closure state is read for presentation, never as the gate. §3.2's gate
    # is the removal, resolved immediately below.
    closure = await live_lesson_closure_service.resolve_lesson_closure(
        gathering_id=normalized_gathering_id,
    )

    try:
        removal_state = await closure_repo.get_removal_state_by_gathering_id(
            normalized_gathering_id,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "live_lesson_closure_selection_unavailable",
            extra={
                "live_lesson_closure_selection": {
                    "event_type": "selection_offer_resolved",
                    "result": "not_offered",
                    "gathering_id": normalized_gathering_id,
                    "not_offered_reason": NOT_OFFERED_UNAVAILABLE,
                }
            },
        )
        return _not_offered(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            reason=NOT_OFFERED_UNAVAILABLE,
            is_closed=closure.is_closed,
        )

    if removal_state is None:
        # Nobody wrote in this lesson. Nothing to offer, and not an error.
        _emit_selection_event(
            event_type="selection_offer_resolved",
            result="not_offered",
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            not_offered_reason=NOT_OFFERED_NO_CONVERSATION,
        )
        return _not_offered(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            reason=NOT_OFFERED_NO_CONVERSATION,
            is_closed=closure.is_closed,
        )

    conversation_id = str(removal_state["conversation_id"])

    if removal_state.get("contents_cleared_at") is not None:
        # §3.2's bound, reached. The offer was "before removal", and removal has
        # run. Nothing is offered over contents that are gone.
        _emit_selection_event(
            event_type="selection_offer_resolved",
            result="not_offered",
            gathering_id=normalized_gathering_id,
            conversation_id=conversation_id,
            subject_id=normalized_subject_id,
            not_offered_reason=NOT_OFFERED_ALREADY_REMOVED,
        )
        return _not_offered(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            reason=NOT_OFFERED_ALREADY_REMOVED,
            conversation_id=conversation_id,
            is_closed=closure.is_closed,
        )

    authority = await gathering_conversation_service.resolve_moderation_authority(
        gathering_id=normalized_gathering_id,
        subject_id=normalized_subject_id,
    )
    if not authority.is_owning_teacher:
        _emit_selection_event(
            event_type="selection_offer_resolved",
            result="not_offered",
            gathering_id=normalized_gathering_id,
            conversation_id=conversation_id,
            subject_id=normalized_subject_id,
            not_offered_reason=NOT_OFFERED_NOT_GATHERING_OWNER,
        )
        return _not_offered(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            reason=NOT_OFFERED_NOT_GATHERING_OWNER,
            conversation_id=conversation_id,
            is_closed=closure.is_closed,
        )

    try:
        rows = await conversation_repo.list_messages_for_conversation(
            conversation_id=conversation_id,
            include_moderator_visibility=True,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "live_lesson_closure_selection_items_unavailable",
            extra={
                "live_lesson_closure_selection": {
                    "event_type": "selection_offer_resolved",
                    "result": "not_offered",
                    "gathering_id": normalized_gathering_id,
                    "conversation_id": conversation_id,
                    "not_offered_reason": NOT_OFFERED_UNAVAILABLE,
                }
            },
        )
        return _not_offered(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            reason=NOT_OFFERED_UNAVAILABLE,
            conversation_id=conversation_id,
            is_closed=closure.is_closed,
        )

    items = tuple(
        _selectable_item(row)
        for row in rows
        if str(row.get("visibility_state")) in SELECTABLE_VISIBILITY_STATES
    )

    _emit_selection_event(
        event_type="selection_offer_resolved",
        result="offered",
        gathering_id=normalized_gathering_id,
        conversation_id=conversation_id,
        subject_id=normalized_subject_id,
        item_count=len(items),
    )
    return SelectionOffer(
        gathering_id=normalized_gathering_id,
        conversation_id=conversation_id,
        subject_id=normalized_subject_id,
        is_offered=True,
        items=items,
        is_closed=closure.is_closed,
        authority_source=SELECTION_AUTHORITY_SOURCE,
    )
