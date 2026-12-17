
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import logging
from typing import Any, Mapping, Sequence

from ..db import pool
from ..repositories import classroom_conversations as classroom_conversation_repo
from ..repositories import gathering_conversations as conversation_repo
from ..repositories import live_lesson_promotion as promotion_repo


logger = logging.getLogger(__name__)


# The promotion's own name, used for this module's structured events and for
# CONV-A's pin `reason_code`. It is NOT written to CONV-A's `authority_source`
# column — see below.
PROMOTION_REASON_CODE = "live_lesson_closure_promotion"

PROMOTION_CONV_A_AUTHORITY_SOURCE = "teacher_rights_course_family_ownership"

PROMOTABLE_VISIBILITY_STATES = (
    conversation_repo.VISIBILITY_ACCEPTED,
    conversation_repo.VISIBILITY_RESTORED,
)

# Grounds on which one item is not promoted. Each is a refusal to act, never a
# partial act: an item that is refused leaves nothing behind.
REFUSED_MESSAGE_NOT_FOUND = "source_message_not_found"
REFUSED_NOT_PROMOTABLE = "source_message_not_accepted_or_restored"
REFUSED_NO_AUTHOR_ANCHOR = "author_erasure_anchor_absent"
REFUSED_NO_BODY = "source_message_has_no_body"


def _content_hash(message_body: str) -> str:
    """CONV-A's own hash, computed the way its service computes it.

    Mirrors `classroom_conversation_service._content_hash:74-76` rather than
    inventing a second definition, so a promoted message's `content_hash` is
    indistinguishable from any other CONV-A message's.
    """
    return hashlib.sha256(message_body.encode("utf-8")).hexdigest()


def _emit_promotion_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    source_message_id: str | None = None,
    target_classroom_id: str | None = None,
    promoted_message_id: str | None = None,
    refused_reason: str | None = None,
) -> None:
    logger.info(
        "live_lesson_promotion",
        extra={
            "live_lesson_promotion": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "source_message_id": source_message_id,
                "target_classroom_id": target_classroom_id,
                "promoted_message_id": promoted_message_id,
                "refused_reason": refused_reason,
                "authority_source": PROMOTION_REASON_CODE,
                # Stated as evidence that this slice claims none of them.
                "target_composition_authority": False,
                "removal_authority": False,
                "moderation_authority": False,
            }
        },
    )


@dataclass(frozen=True, slots=True)
class PromotedItem:
    """One durable copy, and where it came from."""

    source_message_id: str
    promoted_message_id: str
    target_classroom_id: str
    target_conversation_id: str
    author_subject_id: str
    message_sequence: int
    promoted_at: datetime | None


@dataclass(frozen=True, slots=True)
class RefusedItem:
    """One item that was not promoted, and the ground.

    A refusal is not an error for the closure sequence: the item simply is not
    kept, and `LLCA` §3.5's default takes it — it is removed with everything
    else. Recorded so the refusal is visible rather than silent.
    """

    source_message_id: str
    refused_reason: str


@dataclass(frozen=True, slots=True)
class PromotionOutcome:
    gathering_id: str
    target_classroom_id: str
    promoted: tuple[PromotedItem, ...] = ()
    refused: tuple[RefusedItem, ...] = field(default=())

    @property
    def promoted_count(self) -> int:
        return len(self.promoted)


def _promotable(row: Mapping[str, Any]) -> str | None:
    visibility_state = str(row.get("visibility_state") or "")
    if visibility_state not in PROMOTABLE_VISIBILITY_STATES:
        return REFUSED_NOT_PROMOTABLE
    if row.get("author_subject_id") is None:
        return REFUSED_NO_AUTHOR_ANCHOR
    body = row.get("message_body")
    if body is None or not str(body).strip():
        # Structurally unreachable for accepted/restored under slot `0134`'s body
        # check constraint. Asserted rather than assumed: CONV-A's own body
        # constraint would reject the copy, and failing here names why.
        return REFUSED_NO_BODY
    return None


async def promote_items(
    *,
    gathering_id: str,
    conversation_id: str,
    source_message_ids: Sequence[str],
    target_classroom_id: str,
    acting_subject_id: str,
) -> PromotionOutcome:
    normalized_gathering_id = str(gathering_id or "").strip()
    normalized_conversation_id = str(conversation_id or "").strip()
    normalized_classroom_id = str(target_classroom_id or "").strip()

    promoted: list[PromotedItem] = []
    refused: list[RefusedItem] = []

    if not source_message_ids:
        # `LLCA` §3.5's default. Nothing kept is not an error and does no work.
        return PromotionOutcome(
            gathering_id=normalized_gathering_id,
            target_classroom_id=normalized_classroom_id,
        )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            identity = (
                await classroom_conversation_repo.ensure_classroom_conversation_identity(
                    classroom_id=normalized_classroom_id,
                    conn=conn,
                )
            )
            target_conversation_id = str(identity["conversation_id"])
            root_thread_id = str(identity["root_thread_id"])

            for source_message_id in source_message_ids:
                normalized_source_id = str(source_message_id or "").strip()
                row = await conversation_repo.get_message_by_id(
                    conversation_id=normalized_conversation_id,
                    message_id=normalized_source_id,
                    conn=conn,
                )
                if row is None:
                    refused.append(
                        RefusedItem(
                            source_message_id=normalized_source_id,
                            refused_reason=REFUSED_MESSAGE_NOT_FOUND,
                        )
                    )
                    _emit_promotion_event(
                        event_type="item_promotion",
                        result="refused",
                        gathering_id=normalized_gathering_id,
                        source_message_id=normalized_source_id,
                        target_classroom_id=normalized_classroom_id,
                        refused_reason=REFUSED_MESSAGE_NOT_FOUND,
                    )
                    continue

                refusal = _promotable(row)
                if refusal is not None:
                    refused.append(
                        RefusedItem(
                            source_message_id=normalized_source_id,
                            refused_reason=refusal,
                        )
                    )
                    _emit_promotion_event(
                        event_type="item_promotion",
                        result="refused",
                        gathering_id=normalized_gathering_id,
                        source_message_id=normalized_source_id,
                        target_classroom_id=normalized_classroom_id,
                        refused_reason=refusal,
                    )
                    continue

                body = str(row["message_body"])
                author_subject_id = str(row["author_subject_id"])

                # The copy. CONV-A's own append, over CONV-A's own substrate,
                # carrying the ORIGINAL author — never the acting teacher.
                message = await classroom_conversation_repo.append_message(
                    conversation_id=target_conversation_id,
                    root_thread_id=root_thread_id,
                    author_subject_id=author_subject_id,
                    message_body=body,
                    content_hash=_content_hash(body),
                    authority_source=PROMOTION_CONV_A_AUTHORITY_SOURCE,
                    conn=conn,
                )
                promoted_message_id = str(message["message_id"])

                # §3.3: "pinned among its pinned items". CONV-A's pin model,
                # unamended.
                await classroom_conversation_repo.append_active_pin(
                    conversation_id=target_conversation_id,
                    message_id=promoted_message_id,
                    pinned_by_subject_id=str(acting_subject_id or "").strip(),
                    reason_code=PROMOTION_REASON_CODE,
                    conn=conn,
                )

                # §3.3: "marked with its Gathering provenance". Slot `0136`.
                provenance = await promotion_repo.append_promotion_provenance(
                    message_id=promoted_message_id,
                    source_gathering_id=normalized_gathering_id,
                    source_message_id=normalized_source_id,
                    conn=conn,
                )

                promoted.append(
                    PromotedItem(
                        source_message_id=normalized_source_id,
                        promoted_message_id=promoted_message_id,
                        target_classroom_id=normalized_classroom_id,
                        target_conversation_id=target_conversation_id,
                        author_subject_id=author_subject_id,
                        message_sequence=int(message["message_sequence"]),
                        promoted_at=provenance.get("promoted_at"),
                    )
                )
                _emit_promotion_event(
                    event_type="item_promotion",
                    result="promoted",
                    gathering_id=normalized_gathering_id,
                    source_message_id=normalized_source_id,
                    target_classroom_id=normalized_classroom_id,
                    promoted_message_id=promoted_message_id,
                )

            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return PromotionOutcome(
        gathering_id=normalized_gathering_id,
        target_classroom_id=normalized_classroom_id,
        promoted=tuple(promoted),
        refused=tuple(refused),
    )
