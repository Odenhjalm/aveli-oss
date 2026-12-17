
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import Sequence

from ..db import pool
from ..repositories import live_lesson_closure_removal as removal_repo
from . import live_lesson_closure_service
from . import live_lesson_promotion_service


logger = logging.getLogger(__name__)


# Grounds on which the act did nothing. None of them is an error, and none
# produces a dead end for anyone.
DID_NOT_RUN_NOT_CLOSED = "lesson_not_closed"
DID_NOT_RUN_NO_CONVERSATION = "gathering_has_no_conversation"
DID_NOT_RUN_NO_DEFAULT_TARGET = "originating_classroom_unresolved"


def _emit_closure_act_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    conversation_id: str | None = None,
    promoted_count: int | None = None,
    removed: dict[str, int] | None = None,
    did_not_run_reason: str | None = None,
) -> None:
    logger.info(
        "live_lesson_closure_act",
        extra={
            "live_lesson_closure_act": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "conversation_id": conversation_id,
                "promoted_count": promoted_count,
                "removed": removed,
                "did_not_run_reason": did_not_run_reason,
                "authority_source": "live_lesson_closure_authority",
                # Stated as evidence that this act claims none of them.
                "closure_timing_authority": False,
                "account_deletion_authority": False,
                "moderation_authority": False,
            }
        },
    )


@dataclass(frozen=True, slots=True)
class ClosureActOutcome:
    """What the closure act did for one lesson.

    `did_not_run_reason` is set when the act declined to run at all. It is never
    an error: a lesson that has not closed is simply not ready, and a closed
    lesson nobody wrote in has nothing to do.
    """

    gathering_id: str
    conversation_id: str | None = None
    ran: bool = False
    promotion: live_lesson_promotion_service.PromotionOutcome | None = None
    removed: dict[str, int] | None = None
    did_not_run_reason: str | None = None

    @property
    def promoted_count(self) -> int:
        return self.promotion.promoted_count if self.promotion is not None else 0


async def remove_conversation_contents(*, conversation_id: str) -> dict[str, int]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            counts = await removal_repo.remove_conversation_contents(
                conversation_id=str(conversation_id or "").strip(),
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return counts


async def run_closure_sequence(
    *,
    gathering_id: str,
    kept_message_ids: Sequence[str] = (),
    target_classroom_id: str | None = None,
    acting_subject_id: str | None = None,
) -> ClosureActOutcome:
    normalized_gathering_id = str(gathering_id or "").strip()

    entry = await live_lesson_closure_service.enter_closure_sequence(
        gathering_id=normalized_gathering_id,
    )
    if target_classroom_id is None:
        target_classroom_id = entry.closure.originating_classroom_id

    if not entry.closure.is_closed:
        _emit_closure_act_event(
            event_type="closure_act",
            result="did_not_run",
            gathering_id=normalized_gathering_id,
            did_not_run_reason=DID_NOT_RUN_NOT_CLOSED,
        )
        return ClosureActOutcome(
            gathering_id=normalized_gathering_id,
            did_not_run_reason=DID_NOT_RUN_NOT_CLOSED,
        )

    if not entry.has_conversation:
        # A closed lesson nobody wrote in. `LLCA` §3.5's default with nothing to
        # apply it to: nothing preserved, nothing removed, nothing to report to
        # anyone.
        _emit_closure_act_event(
            event_type="closure_act",
            result="did_not_run",
            gathering_id=normalized_gathering_id,
            did_not_run_reason=DID_NOT_RUN_NO_CONVERSATION,
        )
        return ClosureActOutcome(
            gathering_id=normalized_gathering_id,
            did_not_run_reason=DID_NOT_RUN_NO_CONVERSATION,
        )

    conversation_id = str(entry.conversation_id)
    promotion: live_lesson_promotion_service.PromotionOutcome | None = None

    # 1. Promote what was kept. `LLCA` §4: created once, at closure, before the
    #    source is removed.
    if kept_message_ids:
        if not target_classroom_id or not acting_subject_id:
            # A kept set with nowhere to put it is not something to resolve by
            # guessing. Refusing here leaves the contents intact and the act
            # retryable; removing anyway would destroy what the teacher kept.
            raise ValueError(
                "kept_message_ids requires target_classroom_id and "
                "acting_subject_id; the promotion target is not defaulted "
                "(LCE-0-A4 §4 is open)"
            )
        try:
            promotion = await live_lesson_promotion_service.promote_items(
                gathering_id=normalized_gathering_id,
                conversation_id=conversation_id,
                source_message_ids=kept_message_ids,
                target_classroom_id=target_classroom_id,
                acting_subject_id=acting_subject_id,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            # Promotion failed, so removal does not run. The source is still
            # there and the act can be retried; the opposite order would have
            # lost the kept content for good.
            logger.exception(
                "live_lesson_closure_act_promotion_failed",
                extra={
                    "live_lesson_closure_act": {
                        "event_type": "closure_act",
                        "result": "promotion_failed",
                        "gathering_id": normalized_gathering_id,
                        "conversation_id": conversation_id,
                    }
                },
            )
            raise

    # 2. Remove the rest — which, after step 1, is everything still on the
    #    Gathering side. See the module docstring on why this needs no filter.
    removed = await remove_conversation_contents(conversation_id=conversation_id)

    _emit_closure_act_event(
        event_type="closure_act",
        result="ran",
        gathering_id=normalized_gathering_id,
        conversation_id=conversation_id,
        promoted_count=promotion.promoted_count if promotion is not None else 0,
        removed=removed,
    )
    return ClosureActOutcome(
        gathering_id=normalized_gathering_id,
        conversation_id=conversation_id,
        ran=True,
        promotion=promotion,
        removed=removed,
    )
