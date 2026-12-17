
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
import logging
from typing import Any, Mapping

from psycopg.errors import ForeignKeyViolation

from ..db import pool
from ..repositories import audience_resolutions as audience_repo
from ..repositories import gathering_conversations as conversation_repo
from ..schemas import gathering_conversations as schemas
from ..utils import profile_media
from .conversation_author_display import (
    AUTHOR_DISPLAY_NAME_FALLBACK,
    TOMBSTONED_AUTHOR_DISPLAY_NAME,
)


logger = logging.getLogger(__name__)




class GatheringConversationNotFoundError(LookupError):
    pass


class GatheringConversationForbiddenError(PermissionError):
    pass


ELIGIBILITY_AUTHORITY_AUDIENCE_RESOLUTION = "gathering_audience_resolution"
ELIGIBILITY_AUTHORITY_GATHERING_TEACHER = "gathering_teacher_ownership"

REASON_GATHERING_NOT_FOUND = "gathering_not_found"
REASON_UNAUTHENTICATED_SUBJECT = "unauthenticated_subject"
REASON_SUBJECT_UNKNOWN = "subject_not_an_application_subject"
REASON_DELETION_STATE_BLOCKS = "account_deletion_state_blocks_participation"
REASON_AUDIENCE_CONTEXT_UNAVAILABLE = "gathering_audience_context_unavailable"
REASON_AUDIENCE_RESOLUTION_UNAVAILABLE = "gathering_audience_resolution_unavailable"
REASON_NOT_ELIGIBLE = "subject_not_eligible_for_gathering"
REASON_AUTHORING_WINDOW_CLOSED = "authoring_window_not_open"
REASON_READ_TARGET_NOT_VISIBLE = "read_state_message_not_visible"
REASON_NOT_GATHERING_OWNER = "subject_does_not_own_parent_gathering"


def _emit_conversation_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    conversation_id: str | None = None,
    message_id: str | None = None,
    subject_id: str | None = None,
    authority_source: str | None = None,
    reason_code: str | None = None,
    message_sequence: int | None = None,
) -> None:
    """Structured evidence, with the boundaries of this slice stated as data.

    Mirrors the shipped Classroom Conversation observability shape. No message
    body is ever logged, and no field below is authority for anything.
    """
    logger.info(
        "gathering_conversation_%s",
        event_type,
        extra={
            "gathering_conversation": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "conversation_id": conversation_id,
                "message_id": message_id,
                "subject_id": subject_id,
                "authority_source": authority_source,
                "reason_code": reason_code,
                "message_sequence": message_sequence,
                "raw_content_logged": False,
                "frontend_authority": False,
                "eligibility_created": False,
                "lifecycle_read_as_conversation_truth": False,
                "classroom_keyed_substrate_repointed": False,
                "classroom_conversation_authority": False,
                "delivery": False,
                "socket_transport": False,
                "write_intake": False,
                "reconnect": False,
                "register_surface": False,
                "moderation_transition": False,
                "notification_dependency": False,
                "provider_dependency": False,
                "substrate_defined": False,
            }
        },
    )


@dataclass(frozen=True, slots=True)
class BroadcastAuthoringWindow:

    is_open: bool
    authority_source: str


@dataclass(frozen=True, slots=True)
class GatheringModerationAuthority:

    gathering_id: str
    subject_id: str
    is_owning_teacher: bool
    authority_source: str
    reason_code: str | None = None


def _owns_parent_gathering(
    context: Mapping[str, Any] | None,
    subject_id: str,
) -> bool:
    """The one comparison §6.2 turns on, written once.

    The Gathering's own `teacher_subject_id` against this subject. Fails closed
    on an unresolvable context and on an unauthenticated subject: an unanswered
    question has not said yes, and §6.2 admits no second ground on which
    moderation authority could arise.
    """
    if context is None:
        return False
    normalized_subject_id = _normalized(subject_id)
    if not normalized_subject_id:
        return False
    return _normalized(context.get("teacher_subject_id")) == normalized_subject_id


async def resolve_moderation_authority(
    *,
    gathering_id: str,
    subject_id: str,
) -> GatheringModerationAuthority:
    normalized_gathering_id = _normalized(gathering_id)
    normalized_subject_id = _normalized(subject_id)

    context = await audience_repo.get_audience_context(
        gathering_id=normalized_gathering_id,
    )
    if context is None:
        _emit_conversation_event(
            event_type="moderation_authority_resolved",
            result="denied",
            gathering_id=normalized_gathering_id or None,
            subject_id=normalized_subject_id or None,
            reason_code=REASON_AUDIENCE_CONTEXT_UNAVAILABLE,
        )
        return GatheringModerationAuthority(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            is_owning_teacher=False,
            authority_source=ELIGIBILITY_AUTHORITY_GATHERING_TEACHER,
            reason_code=REASON_AUDIENCE_CONTEXT_UNAVAILABLE,
        )

    owns = _owns_parent_gathering(context, normalized_subject_id)
    _emit_conversation_event(
        event_type="moderation_authority_resolved",
        result="accepted" if owns else "denied",
        gathering_id=normalized_gathering_id or None,
        subject_id=normalized_subject_id or None,
        authority_source=ELIGIBILITY_AUTHORITY_GATHERING_TEACHER,
        reason_code=None if owns else REASON_NOT_GATHERING_OWNER,
    )
    return GatheringModerationAuthority(
        gathering_id=normalized_gathering_id,
        subject_id=normalized_subject_id,
        is_owning_teacher=owns,
        authority_source=ELIGIBILITY_AUTHORITY_GATHERING_TEACHER,
        reason_code=None if owns else REASON_NOT_GATHERING_OWNER,
    )


@dataclass(frozen=True, slots=True)
class GatheringConversationEligibility:
    """One subject's proven standing in one Gathering Conversation.

    Produced only by consuming Audience Resolution output or the parent
    Gathering's teacher ownership. It is never widened, cached, or inferred.
    """

    gathering_id: str
    subject_id: str
    authority_source: str
    moderation_authority: bool


def _normalized(value: Any) -> str:
    return str(value or "").strip()


def content_hash(message_body: str) -> str:
    return hashlib.sha256(message_body.encode("utf-8")).hexdigest()


@asynccontextmanager
async def _write_connection(conn: Any | None):
    """Run a write under the caller's transaction, or under one of our own."""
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


async def _require_participating_subject(
    subject_id: str,
    *,
    gathering_id: str,
    conn: Any | None,
) -> Mapping[str, Any]:
    if not subject_id:
        _emit_conversation_event(
            event_type="participant_eligibility_evaluated",
            result="denied",
            gathering_id=gathering_id or None,
            reason_code=REASON_UNAUTHENTICATED_SUBJECT,
        )
        raise GatheringConversationForbiddenError(REASON_UNAUTHENTICATED_SUBJECT)

    subject = await conversation_repo.get_subject_participation_state(
        subject_id,
        conn=conn,
    )
    if subject is None:
        _emit_conversation_event(
            event_type="participant_eligibility_evaluated",
            result="denied",
            gathering_id=gathering_id or None,
            subject_id=subject_id,
            reason_code=REASON_SUBJECT_UNKNOWN,
        )
        raise GatheringConversationForbiddenError(REASON_SUBJECT_UNKNOWN)
    return subject


async def resolve_eligibility(
    *,
    gathering_id: str,
    subject_id: str,
) -> GatheringConversationEligibility:
    normalized_gathering_id = _normalized(gathering_id)
    normalized_subject_id = _normalized(subject_id)

    context = await audience_repo.get_audience_context(
        gathering_id=normalized_gathering_id,
    )
    if context is None:
        _emit_conversation_event(
            event_type="eligibility_consumed",
            result="denied",
            gathering_id=normalized_gathering_id or None,
            subject_id=normalized_subject_id or None,
            reason_code=REASON_AUDIENCE_CONTEXT_UNAVAILABLE,
        )
        raise GatheringConversationForbiddenError(REASON_AUDIENCE_CONTEXT_UNAVAILABLE)

    # §6.2's comparison, through the one place it lives. The teacher who owns
    # the parent Gathering reads under teacher authority (§5.2) and is the
    # moderation authority (§6.2); both follow from the same answer, so neither
    # can drift from the other.
    if _owns_parent_gathering(context, normalized_subject_id):
        _emit_conversation_event(
            event_type="eligibility_consumed",
            result="accepted",
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            authority_source=ELIGIBILITY_AUTHORITY_GATHERING_TEACHER,
        )
        return GatheringConversationEligibility(
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id,
            authority_source=ELIGIBILITY_AUTHORITY_GATHERING_TEACHER,
            moderation_authority=True,
        )

    resolution = await audience_repo.get_current_resolution(
        audience_definition_id=_normalized(context.get("audience_definition_id")),
    )
    # Current, and about this Gathering. A resolution that is stale, blocked,
    # unavailable, or about another Gathering proves nothing, and unproven is
    # refused (§5.1).
    if (
        resolution is None
        or _normalized(resolution.get("resolution_status")) != "current"
        or _normalized(resolution.get("gathering_id")) != normalized_gathering_id
    ):
        _emit_conversation_event(
            event_type="eligibility_consumed",
            result="denied",
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id or None,
            reason_code=REASON_AUDIENCE_RESOLUTION_UNAVAILABLE,
        )
        raise GatheringConversationForbiddenError(REASON_AUDIENCE_RESOLUTION_UNAVAILABLE)

    learners = await audience_repo.list_resolution_learners(
        resolution_id=_normalized(resolution.get("resolution_id")),
    )
    # A subject eligible through several Classrooms appears once in that
    # authority's output, and this is a membership test over one identity: there
    # is no Classroom on either side of the comparison, so no second standing,
    # order or read position can arise from a second Classroom (§3.2).
    eligible = any(
        _normalized(learner.get("learner_subject_id")) == normalized_subject_id
        and _normalized(learner.get("eligibility_state")) == "eligible"
        and _normalized(learner.get("gathering_id")) == normalized_gathering_id
        for learner in learners
    )
    if not eligible:
        _emit_conversation_event(
            event_type="eligibility_consumed",
            result="denied",
            gathering_id=normalized_gathering_id,
            subject_id=normalized_subject_id or None,
            reason_code=REASON_NOT_ELIGIBLE,
        )
        raise GatheringConversationForbiddenError(REASON_NOT_ELIGIBLE)

    _emit_conversation_event(
        event_type="eligibility_consumed",
        result="accepted",
        gathering_id=normalized_gathering_id,
        subject_id=normalized_subject_id,
        authority_source=ELIGIBILITY_AUTHORITY_AUDIENCE_RESOLUTION,
    )
    return GatheringConversationEligibility(
        gathering_id=normalized_gathering_id,
        subject_id=normalized_subject_id,
        authority_source=ELIGIBILITY_AUTHORITY_AUDIENCE_RESOLUTION,
        moderation_authority=False,
    )


async def resolve_conversation_identity(
    gathering_id: str,
    *,
    conn: Any | None = None,
) -> Mapping[str, Any]:
    normalized_gathering_id = _normalized(gathering_id)
    identity = await conversation_repo.get_conversation_identity_by_gathering_id(
        normalized_gathering_id,
        conn=conn,
    )
    if identity is None:
        try:
            identity = await conversation_repo.ensure_gathering_conversation_identity(
                gathering_id=normalized_gathering_id,
                conn=conn,
            )
        except ForeignKeyViolation as exc:
            # There is no conversation without a canonical Gathering to belong
            # to (§3.1). The substrate's own foreign key says so; this reports
            # that answer and invents no identity beside it.
            _emit_conversation_event(
                event_type="conversation_resolved",
                result="missing",
                gathering_id=normalized_gathering_id,
                reason_code=REASON_GATHERING_NOT_FOUND,
            )
            raise GatheringConversationNotFoundError(
                REASON_GATHERING_NOT_FOUND
            ) from exc
    _emit_conversation_event(
        event_type="conversation_resolved",
        result="accepted",
        gathering_id=normalized_gathering_id,
        conversation_id=_normalized(identity.get("conversation_id")),
    )
    return identity


def _author_display_from_row(
    row: Mapping[str, Any],
    *,
    avatar_urls: Mapping[str, str | None],
) -> schemas.GatheringConversationAuthorDisplayProjection:
    if _normalized(row.get("author_state")) == "tombstoned":
        return schemas.GatheringConversationAuthorDisplayProjection(
            display_name=TOMBSTONED_AUTHOR_DISPLAY_NAME,
            avatar_url=None,
        )

    avatar_media_id = _normalized(row.get("author_avatar_media_id"))
    return schemas.GatheringConversationAuthorDisplayProjection(
        display_name=(
            _normalized(row.get("author_display_name"))
            or AUTHOR_DISPLAY_NAME_FALLBACK
        ),
        avatar_url=avatar_urls.get(avatar_media_id) if avatar_media_id else None,
    )


async def _resolve_author_avatar_urls(
    rows: list[Mapping[str, Any]],
) -> dict[str, str | None]:
    media_ids = {
        media_id
        for row in rows
        if (media_id := _normalized(row.get("author_avatar_media_id")))
    }
    resolved: dict[str, str | None] = {}
    for media_id in sorted(media_ids):
        resolved[media_id] = await profile_media.resolve_profile_avatar_photo_url(
            media_id,
        )
    return resolved


def _projection_message_from_row(
    row: Mapping[str, Any],
    *,
    avatar_urls: Mapping[str, str | None] | None = None,
) -> schemas.GatheringConversationMessageProjection:
    visibility_state = _normalized(row.get("visibility_state"))
    message_body = row.get("message_body")
    if visibility_state in {"redacted", "deleted"}:
        message_body = None
    return schemas.GatheringConversationMessageProjection(
        message_id=row["message_id"],
        message_sequence=int(row["message_sequence"]),
        author_subject_id=row.get("author_subject_id"),
        author_state=row.get("author_state") or "active",
        author_display=_author_display_from_row(
            row,
            avatar_urls=avatar_urls or {},
        ),
        visibility_state=visibility_state,
        message_body=message_body,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _summary_from_projection(
    *,
    identity: Mapping[str, Any],
    messages: list[schemas.GatheringConversationMessageProjection],
    last_read_message_sequence: int,
) -> schemas.GatheringConversationSummaryProjection:
    if not messages:
        return schemas.GatheringConversationSummaryProjection(
            state="empty",
            reason_code="gathering_conversation_empty",
            conversation_id=identity["conversation_id"],
            gathering_id=identity["gathering_id"],
            unread_count=0,
            latest_message_sequence=None,
        )

    return schemas.GatheringConversationSummaryProjection(
        state="active",
        reason_code="gathering_conversation_active",
        conversation_id=identity["conversation_id"],
        gathering_id=identity["gathering_id"],
        unread_count=len(
            [
                message
                for message in messages
                if message.message_sequence > last_read_message_sequence
            ]
        ),
        latest_message_sequence=max(
            message.message_sequence for message in messages
        ),
    )


async def _read_projection_for_identity(
    *,
    identity: Mapping[str, Any],
    subject_id: str,
    include_moderator_visibility: bool,
    conn: Any | None = None,
) -> schemas.GatheringConversationProjection:
    """Compose the read model over the identity — one order, one read position.

    The projection is the order-preserving subsequence of the single canonical
    order (§4.3). It is composed from the conversation and the subject, and from
    nothing else: no Classroom is read, passed, or recorded anywhere along this
    path, so a per-Classroom copy, order or visibility divergence has nowhere to
    come from (§3.2).
    """
    conversation_id = _normalized(identity["conversation_id"])
    rows = await conversation_repo.list_messages_for_conversation(
        conversation_id=conversation_id,
        include_moderator_visibility=include_moderator_visibility,
        conn=conn,
    )
    # The author display is resolved before the messages are composed, and the
    # composition below is unchanged by it: same rows, same order, same
    # subsequence. Enrichment adds who a message reads as, and nothing else.
    avatar_urls = await _resolve_author_avatar_urls(rows)
    messages = [
        _projection_message_from_row(row, avatar_urls=avatar_urls) for row in rows
    ]
    read_state = await conversation_repo.get_read_state(
        conversation_id=conversation_id,
        subject_id=subject_id,
        conn=conn,
    )
    last_read = int((read_state or {}).get("last_read_message_sequence") or 0)
    return schemas.GatheringConversationProjection(
        summary=_summary_from_projection(
            identity=identity,
            messages=messages,
            last_read_message_sequence=last_read,
        ),
        messages=messages,
    )


async def _authorized_identity(
    *,
    gathering_id: str,
    subject_id: str,
    conn: Any | None,
) -> tuple[Mapping[str, Any], GatheringConversationEligibility, Mapping[str, Any]]:
    """Subject, then eligibility, then identity — in that order, fail-closed."""
    normalized_subject_id = _normalized(subject_id)
    subject = await _require_participating_subject(
        normalized_subject_id,
        gathering_id=_normalized(gathering_id),
        conn=conn,
    )
    eligibility = await resolve_eligibility(
        gathering_id=gathering_id,
        subject_id=normalized_subject_id,
    )
    identity = await resolve_conversation_identity(
        eligibility.gathering_id,
        conn=conn,
    )
    return subject, eligibility, identity


async def read_conversation_for_subject(
    *,
    gathering_id: str,
    subject_id: str,
    conn: Any | None = None,
) -> schemas.GatheringConversationProjection:
    """Read the one conversation, once, in one order (§5.2, §3.2, §4.3)."""
    _subject, eligibility, identity = await _authorized_identity(
        gathering_id=gathering_id,
        subject_id=subject_id,
        conn=conn,
    )
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=eligibility.subject_id,
        include_moderator_visibility=eligibility.moderation_authority,
        conn=conn,
    )
    _emit_conversation_event(
        event_type="projection_complete",
        result=projection.summary.state,
        gathering_id=eligibility.gathering_id,
        conversation_id=str(projection.summary.conversation_id),
        subject_id=eligibility.subject_id,
        authority_source=eligibility.authority_source,
        message_sequence=projection.summary.latest_message_sequence,
    )
    return projection


async def read_message_for_delivery(
    *,
    gathering_id: str,
    message_id: str,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageProjection | None:
    identity = await conversation_repo.get_conversation_identity_by_gathering_id(
        _normalized(gathering_id),
        conn=conn,
    )
    if identity is None:
        return None

    rows = await conversation_repo.list_messages_for_conversation(
        conversation_id=_normalized(identity["conversation_id"]),
        include_moderator_visibility=False,
        conn=conn,
    )
    normalized_message_id = _normalized(message_id)
    row = next(
        (
            candidate
            for candidate in rows
            if _normalized(candidate.get("message_id")) == normalized_message_id
        ),
        None,
    )
    if row is None:
        return None

    # One row, so one author, so at most one avatar resolved — the same
    # enrichment the projection performs, over the one message being delivered
    # rather than over the whole conversation.
    avatar_urls = await _resolve_author_avatar_urls([row])
    return _projection_message_from_row(row, avatar_urls=avatar_urls)


async def accept_message(
    *,
    gathering_id: str,
    subject_id: str,
    payload: schemas.GatheringConversationAcceptMessageRequest,
    broadcast_window: BroadcastAuthoringWindow,
    conn: Any | None = None,
) -> schemas.GatheringConversationMessageResponse:
    normalized_subject_id = _normalized(subject_id)
    subject, eligibility, identity = await _authorized_identity(
        gathering_id=gathering_id,
        subject_id=normalized_subject_id,
        conn=conn,
    )
    conversation_id = _normalized(identity["conversation_id"])

    _emit_conversation_event(
        event_type="message_intent_received",
        result="started",
        gathering_id=eligibility.gathering_id,
        conversation_id=conversation_id,
        subject_id=eligibility.subject_id,
        authority_source=eligibility.authority_source,
    )

    if _normalized(subject.get("deletion_state")) != "active":
        _emit_conversation_event(
            event_type="posting_decision",
            result="rejected",
            gathering_id=eligibility.gathering_id,
            conversation_id=conversation_id,
            subject_id=eligibility.subject_id,
            reason_code=REASON_DELETION_STATE_BLOCKS,
        )
        raise GatheringConversationForbiddenError(REASON_DELETION_STATE_BLOCKS)

    if not broadcast_window.is_open or not _normalized(
        broadcast_window.authority_source
    ):
        _emit_conversation_event(
            event_type="posting_decision",
            result="rejected",
            gathering_id=eligibility.gathering_id,
            conversation_id=conversation_id,
            subject_id=eligibility.subject_id,
            authority_source=_normalized(broadcast_window.authority_source) or None,
            reason_code=REASON_AUTHORING_WINDOW_CLOSED,
        )
        raise GatheringConversationForbiddenError(REASON_AUTHORING_WINDOW_CLOSED)

    async with _write_connection(conn) as write_conn:
        row = await conversation_repo.append_message(
            conversation_id=conversation_id,
            author_subject_id=eligibility.subject_id,
            message_body=payload.message_body,
            conn=write_conn,
        )
        # The genesis audit row, in the acceptance's own transaction (§6.1,
        # slot `0135`). CONV-A writes its genesis inside the very statement that
        # inserts the message (`classroom_conversations.append_message:283-307`);
        # the Gathering-keyed acceptance is already a sequence of statements
        # under one lock rather than one statement, so this is the third of
        # them, and the property CONV-A's CTE has is the property this
        # transaction has: an accepted message and the evidence that it was
        # accepted commit together or not at all, and neither can exist without
        # the other.
        #
        # The actor is the **author**, not a moderator — acceptance is the
        # author's act — read from the insert's own receipt exactly as CONV-A
        # reads `inserted_message.author_subject_id`. The authority is the one
        # that admitted the write, which is §5.1's consumed eligibility, mirroring
        # CONV-A's `evaluation.access.authority_source`.
        event = await conversation_repo.append_gathering_message_event(
            message=row,
            event_type=conversation_repo.EVENT_MESSAGE_ACCEPTED,
            previous_lifecycle_status=None,
            next_lifecycle_status=conversation_repo.VISIBILITY_ACCEPTED,
            actor_subject_id=_normalized(row["author_subject_id"]),
            authority_source=eligibility.authority_source,
            reason_code=None,
            content_hash=content_hash(payload.message_body),
            conn=write_conn,
        )
        if int(event["event_sequence"]) != conversation_repo.GENESIS_EVENT_SEQUENCE:
            raise RuntimeError(
                "Gathering Conversation acceptance produced a non-genesis event"
            )

    _emit_conversation_event(
        event_type="message_ordering",
        result="assigned",
        gathering_id=eligibility.gathering_id,
        conversation_id=conversation_id,
        message_id=_normalized(row["message_id"]),
        subject_id=eligibility.subject_id,
        authority_source=eligibility.authority_source,
        message_sequence=int(row["message_sequence"]),
    )
    _emit_conversation_event(
        event_type="posting_decision",
        result="accepted",
        gathering_id=eligibility.gathering_id,
        conversation_id=conversation_id,
        message_id=_normalized(row["message_id"]),
        subject_id=eligibility.subject_id,
        authority_source=broadcast_window.authority_source,
        message_sequence=int(row["message_sequence"]),
    )

    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=eligibility.subject_id,
        include_moderator_visibility=eligibility.moderation_authority,
        conn=conn,
    )
    accepted = next(
        message
        for message in projection.messages
        if str(message.message_id) == _normalized(row["message_id"])
    )
    return schemas.GatheringConversationMessageResponse(
        conversation=projection,
        message=accepted,
    )


async def mark_read(
    *,
    gathering_id: str,
    subject_id: str,
    payload: schemas.GatheringConversationReadStateRequest,
    conn: Any | None = None,
) -> schemas.GatheringConversationReadStateResponse:
    _subject, eligibility, identity = await _authorized_identity(
        gathering_id=gathering_id,
        subject_id=subject_id,
        conn=conn,
    )
    conversation_id = _normalized(identity["conversation_id"])
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=eligibility.subject_id,
        include_moderator_visibility=eligibility.moderation_authority,
        conn=conn,
    )

    if payload.through_message_id is None:
        through_sequence = max(
            (message.message_sequence for message in projection.messages),
            default=0,
        )
    else:
        through_message_id = str(payload.through_message_id)
        visible = [
            message
            for message in projection.messages
            if str(message.message_id) == through_message_id
        ]
        if not visible:
            _emit_conversation_event(
                event_type="read_state_evaluation",
                result="denied",
                gathering_id=eligibility.gathering_id,
                conversation_id=conversation_id,
                subject_id=eligibility.subject_id,
                reason_code=REASON_READ_TARGET_NOT_VISIBLE,
            )
            raise GatheringConversationForbiddenError(REASON_READ_TARGET_NOT_VISIBLE)
        through_sequence = visible[0].message_sequence

    async with _write_connection(conn) as write_conn:
        read_state = await conversation_repo.upsert_read_state(
            conversation_id=conversation_id,
            subject_id=eligibility.subject_id,
            last_read_message_sequence=through_sequence,
            conn=write_conn,
        )

    _emit_conversation_event(
        event_type="read_state_evaluation",
        result="accepted",
        gathering_id=eligibility.gathering_id,
        conversation_id=conversation_id,
        subject_id=eligibility.subject_id,
        authority_source=eligibility.authority_source,
        message_sequence=int(read_state["last_read_message_sequence"]),
    )
    updated = await _read_projection_for_identity(
        identity=identity,
        subject_id=eligibility.subject_id,
        include_moderator_visibility=eligibility.moderation_authority,
        conn=conn,
    )
    return schemas.GatheringConversationReadStateResponse(
        conversation=updated,
        last_read_message_sequence=int(read_state["last_read_message_sequence"]),
    )
