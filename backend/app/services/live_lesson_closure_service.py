
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any, Mapping

from ..repositories import gathering_conversations as conversation_repo
from ..repositories import live_lesson_closure as closure_repo


logger = logging.getLogger(__name__)


# Who answered. The closure fact is the session lifecycle's, and this names it
# as consumed rather than owned (LLCA §3.1: "reads both and owns neither").
CLOSURE_FACT_AUTHORITY_SOURCE = "classroom_session_lifecycle"

# The one value of `app.classroom_sessions.lifecycle_status` that is a closed
# Broadcast. The column's domain is fixed by slot `0055`'s check constraint
# (`draft`, `scheduled`, `live`, `ended`, `cancelled`) and by
# `studio_classroom_service._live_action_transition`, where `end_live` is the
# only transition whose target is `ended`. This constant selects from that
# domain; it does not extend it.
SESSION_LIFECYCLE_ENDED = "ended"

# Grounds on which this read could not resolve a closure. Not closure reason
# codes — see the module docstring.
UNRESOLVED_GATHERING_NOT_FOUND = "gathering_not_found"
UNRESOLVED_SESSION_ABSENT = "gathering_has_no_session"
UNRESOLVED_SESSION_NOT_ENDED = "session_lifecycle_is_not_ended"
UNRESOLVED_CLOSURE_FACT_UNAVAILABLE = "closure_fact_unavailable"
UNRESOLVED_CONVERSATION_ABSENT = "gathering_has_no_conversation"


def _emit_closure_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    conversation_id: str | None = None,
    session_lifecycle_status: str | None = None,
    unresolved_reason: str | None = None,
) -> None:
    logger.info(
        "live_lesson_closure",
        extra={
            "live_lesson_closure": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "conversation_id": conversation_id,
                "session_lifecycle_status": session_lifecycle_status,
                "unresolved_reason": unresolved_reason,
                "authority_source": CLOSURE_FACT_AUTHORITY_SOURCE,
                # Stated as evidence that this slice claims none of them.
                "closure_timing_authority": False,
                "removal_authority": False,
                "selection_authority": False,
                "promotion_authority": False,
            }
        },
    )


def _normalized(value: Any) -> str:
    return str(value or "").strip()


@dataclass(frozen=True, slots=True)
class LessonClosure:

    gathering_id: str
    is_closed: bool
    session_lifecycle_status: str | None
    ended_at: datetime | None
    authority_source: str
    unresolved_reason: str | None = None
    originating_classroom_id: str | None = None


@dataclass(frozen=True, slots=True)
class ClosureSequenceEntry:

    closure: LessonClosure
    conversation_id: str | None = None
    unresolved_reason: str | None = None

    @property
    def has_conversation(self) -> bool:
        return self.conversation_id is not None

    @property
    def should_begin(self) -> bool:
        """The sequence begins for a closed lesson that has a conversation.

        A closed lesson with no conversation is not an error and needs no
        handling: there is nothing to offer and nothing to remove. It resolves
        exactly as LLCA §3.5's no-action default resolves — quietly, with
        nothing preserved and nothing left behind.
        """
        return self.closure.is_closed and self.has_conversation


def _closure_from_basis(
    *,
    gathering_id: str,
    row: Mapping[str, Any] | None,
) -> LessonClosure:
    if row is None:
        return LessonClosure(
            gathering_id=gathering_id,
            is_closed=False,
            session_lifecycle_status=None,
            ended_at=None,
            authority_source=CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=UNRESOLVED_GATHERING_NOT_FOUND,
        )

    lifecycle_status = row.get("session_lifecycle_status")
    if lifecycle_status is None:
        # The Gathering exists and has no session. Not started is not closed.
        return LessonClosure(
            gathering_id=gathering_id,
            is_closed=False,
            session_lifecycle_status=None,
            ended_at=None,
            authority_source=CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=UNRESOLVED_SESSION_ABSENT,
        )

    lifecycle_status = str(lifecycle_status)
    if lifecycle_status != SESSION_LIFECYCLE_ENDED:
        # Every other value of the domain, including `cancelled`. A cancelled
        # session never broadcast: `_live_action_transition` admits `abort_live`
        # only from `draft`/`scheduled`, so `cancelled` cannot follow `live` and
        # a cancelled lesson has no contents to remove. It is not a closure and
        # is not treated as one.
        return LessonClosure(
            gathering_id=gathering_id,
            is_closed=False,
            session_lifecycle_status=lifecycle_status,
            ended_at=row.get("session_ended_at"),
            authority_source=CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=UNRESOLVED_SESSION_NOT_ENDED,
            originating_classroom_id=row.get("originating_classroom_id"),
        )

    return LessonClosure(
        gathering_id=gathering_id,
        is_closed=True,
        session_lifecycle_status=lifecycle_status,
        ended_at=row.get("session_ended_at"),
        authority_source=CLOSURE_FACT_AUTHORITY_SOURCE,
        originating_classroom_id=row.get("originating_classroom_id"),
    )


async def resolve_lesson_closure(*, gathering_id: str) -> LessonClosure:
    normalized_gathering_id = _normalized(gathering_id)
    if not normalized_gathering_id:
        _emit_closure_event(
            event_type="closure_resolved",
            result="unresolved",
            unresolved_reason=UNRESOLVED_GATHERING_NOT_FOUND,
        )
        return LessonClosure(
            gathering_id=normalized_gathering_id,
            is_closed=False,
            session_lifecycle_status=None,
            ended_at=None,
            authority_source=CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=UNRESOLVED_GATHERING_NOT_FOUND,
        )

    try:
        row = await closure_repo.get_closure_basis_by_gathering_id(
            normalized_gathering_id,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        # An authority that could not answer has not said the lesson closed.
        # Nothing is inferred, and nothing downstream removes anything on an
        # unanswered question.
        logger.exception(
            "live_lesson_closure_fact_unavailable",
            extra={
                "live_lesson_closure": {
                    "event_type": "closure_resolved",
                    "result": "unresolved",
                    "gathering_id": normalized_gathering_id,
                    "unresolved_reason": UNRESOLVED_CLOSURE_FACT_UNAVAILABLE,
                }
            },
        )
        return LessonClosure(
            gathering_id=normalized_gathering_id,
            is_closed=False,
            session_lifecycle_status=None,
            ended_at=None,
            authority_source=CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=UNRESOLVED_CLOSURE_FACT_UNAVAILABLE,
        )

    closure = _closure_from_basis(gathering_id=normalized_gathering_id, row=row)
    _emit_closure_event(
        event_type="closure_resolved",
        result="closed" if closure.is_closed else "unresolved",
        gathering_id=normalized_gathering_id,
        session_lifecycle_status=closure.session_lifecycle_status,
        unresolved_reason=closure.unresolved_reason,
    )
    return closure


async def enter_closure_sequence(*, gathering_id: str) -> ClosureSequenceEntry:
    """Begin the closure sequence for one Gathering, if its lesson has closed.

    "Begin" here means: resolve the closure, and resolve which conversation the
    sequence would act over. The acts themselves are the later slices'. This
    function is a pure read and is safe to call repeatedly — calling it twice
    for the same Gathering changes nothing and produces the same answer.
    """
    closure = await resolve_lesson_closure(gathering_id=gathering_id)
    if not closure.is_closed:
        return ClosureSequenceEntry(
            closure=closure,
            conversation_id=None,
            unresolved_reason=closure.unresolved_reason,
        )

    try:
        identity = await conversation_repo.get_conversation_identity_by_gathering_id(
            closure.gathering_id,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "live_lesson_closure_conversation_unavailable",
            extra={
                "live_lesson_closure": {
                    "event_type": "closure_sequence_entered",
                    "result": "unresolved",
                    "gathering_id": closure.gathering_id,
                    "unresolved_reason": UNRESOLVED_CLOSURE_FACT_UNAVAILABLE,
                }
            },
        )
        return ClosureSequenceEntry(
            closure=closure,
            conversation_id=None,
            unresolved_reason=UNRESOLVED_CLOSURE_FACT_UNAVAILABLE,
        )

    if identity is None:
        # A closed lesson nobody wrote in. Not an error, and nothing to do.
        _emit_closure_event(
            event_type="closure_sequence_entered",
            result="no_conversation",
            gathering_id=closure.gathering_id,
            session_lifecycle_status=closure.session_lifecycle_status,
            unresolved_reason=UNRESOLVED_CONVERSATION_ABSENT,
        )
        return ClosureSequenceEntry(
            closure=closure,
            conversation_id=None,
            unresolved_reason=UNRESOLVED_CONVERSATION_ABSENT,
        )

    conversation_id = str(identity["conversation_id"])
    _emit_closure_event(
        event_type="closure_sequence_entered",
        result="entered",
        gathering_id=closure.gathering_id,
        conversation_id=conversation_id,
        session_lifecycle_status=closure.session_lifecycle_status,
    )
    return ClosureSequenceEntry(closure=closure, conversation_id=conversation_id)


# --- When removal is due — the whole rule, in one place ----------------------


@dataclass(frozen=True, slots=True)
class RemovalSchedule:

    due_at: datetime
    basis: str
    offer_opened_at: datetime | None = None


# The two bases, named once.
REMOVAL_BASIS_PATIENCE = "patience_bound_elapsed"
REMOVAL_BASIS_CEILING = "ceiling_elapsed"


def removal_due_at(
    *,
    ended_at: datetime,
    offer_opened_at: datetime | None,
    patience_bound: timedelta,
    ceiling: timedelta,
) -> RemovalSchedule:
    if offer_opened_at is None:
        return RemovalSchedule(
            due_at=ended_at + patience_bound,
            basis=REMOVAL_BASIS_PATIENCE,
        )
    return RemovalSchedule(
        due_at=ended_at + ceiling,
        basis=REMOVAL_BASIS_CEILING,
        offer_opened_at=offer_opened_at,
    )
