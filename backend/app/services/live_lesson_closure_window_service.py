
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from ..repositories import live_lesson_closure_offer as offer_repo
from . import text_catalog_service
from ..schemas import live_lesson_closure as schemas
from . import live_lesson_closure_act_service as act_service
from . import live_lesson_closure_selection_service as selection_service


logger = logging.getLogger(__name__)


class ClosureWindowEmptySaveError(ValueError):
    pass


class ClosureWindowForbiddenError(PermissionError):
    """The subject does not own this Gathering.

    Distinguished from "no window to show" so the route can answer 403 rather
    than describing a conversation to someone with no standing to hear about it.
    """


def _item(item: selection_service.SelectableItem) -> schemas.ClosureWindowItem:
    return schemas.ClosureWindowItem(
        message_id=UUID(item.message_id),
        message_sequence=item.message_sequence,
        author_display_name=item.author_display_name,
        author_state="tombstoned" if item.author_state == "tombstoned" else "active",
        message_body=item.message_body,
        created_at=item.created_at,
        # Finding B, surfaced before the choice rather than after it: an item
        # whose author has deleted their account has no erasure anchor, so
        # `LLCA` §4 makes it unpromotable. The teacher sees that in the list
        # instead of discovering it in the result.
        promotable=item.author_subject_id is not None,
    )


def _window_text_bundle() -> dict[str, Any]:
    """The window's copy, from the catalog, on every projection.

    Composed backend-side so the surface renders text it never originates
    (`system_text_authority_contract.md` §1, §2). It is attached to every state
    — offered, removed, empty — because the surface needs words in all of them
    and the contract forbids it inventing any.
    """
    return text_catalog_service.get_bundle(
        text_catalog_service.LIVE_LESSON_CLOSURE_WINDOW_BUNDLE_ID,
        text_catalog_service.DEFAULT_LOCALE,
    )


def _state_for(offer: selection_service.SelectionOffer) -> schemas.ClosureWindowState:
    if offer.is_offered:
        return "offered"
    if offer.not_offered_reason == selection_service.NOT_OFFERED_ALREADY_REMOVED:
        # A.2(a): the teacher arrived after the contents were removed. The
        # surface must say so; an empty list here would read as a bug.
        return "already_removed"
    if offer.not_offered_reason == selection_service.NOT_OFFERED_NO_CONVERSATION:
        return "no_conversation"
    return "not_offered"


async def read_closure_window(
    *,
    gathering_id: str,
    subject_id: str,
) -> schemas.ClosureWindowResponse:
    """The window's projection for one teacher and one closed lesson."""
    offer = await selection_service.resolve_selection_offer(
        gathering_id=gathering_id,
        subject_id=subject_id,
    )

    if offer.not_offered_reason == selection_service.NOT_OFFERED_NOT_GATHERING_OWNER:
        # No learner ever reaches this surface (`LLCA` §5), and a teacher who
        # does not own the Gathering is told nothing about its conversation —
        # not even that it is empty.
        raise ClosureWindowForbiddenError("subject_does_not_own_parent_gathering")

    target_classroom_id: UUID | None = None
    if offer.is_offered:
        closure = await act_service.live_lesson_closure_service.resolve_lesson_closure(
            gathering_id=gathering_id,
        )
        if closure.originating_classroom_id:
            target_classroom_id = UUID(closure.originating_classroom_id)

    return schemas.ClosureWindowResponse(
        gathering_id=UUID(offer.gathering_id),
        state=_state_for(offer),
        items=[_item(item) for item in offer.items],
        target_classroom_id=target_classroom_id,
        text_bundles=[_window_text_bundle()],
    )


async def open_closure_window(
    *,
    gathering_id: str,
    subject_id: str,
) -> schemas.ClosureWindowResponse:
    window = await read_closure_window(
        gathering_id=gathering_id,
        subject_id=subject_id,
    )
    if window.state != "offered":
        return window

    opened_at = await offer_repo.mark_offer_opened(gathering_id=gathering_id)
    logger.info(
        "live_lesson_closure_window",
        extra={
            "live_lesson_closure_window": {
                "event_type": "closure_window_opened",
                "result": "recorded",
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "offer_opened_at": opened_at.isoformat() if opened_at else None,
                "item_count": len(window.items),
            }
        },
    )
    return window


async def save_closure_window(
    *,
    gathering_id: str,
    subject_id: str,
    saved_message_ids: list[str],
) -> schemas.ClosureWindowSaveResponse:
    if not saved_message_ids:
        raise ClosureWindowEmptySaveError("closure_window_save_carries_no_messages")

    offer = await selection_service.resolve_selection_offer(
        gathering_id=gathering_id,
        subject_id=subject_id,
    )
    if offer.not_offered_reason == selection_service.NOT_OFFERED_NOT_GATHERING_OWNER:
        raise ClosureWindowForbiddenError("subject_does_not_own_parent_gathering")

    outcome = await act_service.run_closure_sequence(
        gathering_id=gathering_id,
        kept_message_ids=[str(value) for value in saved_message_ids],
        # No target passed: the closure act resolves the `RP2`-bounded default.
        acting_subject_id=subject_id,
    )

    promotion = outcome.promotion
    refused = (
        [UUID(item.source_message_id) for item in promotion.refused]
        if promotion is not None
        else []
    )
    target = (
        UUID(promotion.target_classroom_id)
        if promotion is not None and promotion.target_classroom_id
        else None
    )

    logger.info(
        "live_lesson_closure_window",
        extra={
            "live_lesson_closure_window": {
                "event_type": "closure_window_saved",
                "result": "ran" if outcome.ran else "did_not_run",
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "requested_count": len(saved_message_ids),
                "saved_count": outcome.promoted_count,
                "refused_count": len(refused),
                "did_not_run_reason": outcome.did_not_run_reason,
            }
        },
    )

    return schemas.ClosureWindowSaveResponse(
        gathering_id=UUID(gathering_id),
        saved_count=outcome.promoted_count,
        refused_message_ids=refused,
        target_classroom_id=target,
        contents_removed=outcome.ran,
    )
