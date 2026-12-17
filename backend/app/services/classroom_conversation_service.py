from __future__ import annotations

import hashlib
import logging
import time
from typing import Any, Mapping

from .. import schemas
from ..db import pool
from .membership_access import read_current_membership_tier
from ..repositories import classroom_conversations as conversation_repo
from ..utils import profile_media

from .conversation_author_display import (
    AUTHOR_DISPLAY_NAME_FALLBACK,
    TOMBSTONED_AUTHOR_DISPLAY_NAME,
)


logger = logging.getLogger(__name__)


class ConversationNotFoundError(LookupError):
    pass


class ConversationForbiddenError(PermissionError):
    pass


class ConversationConflictError(RuntimeError):
    pass


class ConversationUnprocessableError(ValueError):
    pass


def _emit_conversation_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    conversation_id: str | None = None,
    thread_id: str | None = None,
    message_id: str | None = None,
    subject_id: str | None = None,
    authority_source: str | None = None,
    reason_code: str | None = None,
    message_sequence: int | None = None,
) -> None:
    logger.info(
        "classroom_conversation_%s",
        event_type,
        extra={
            "classroom_conversation": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "conversation_id": conversation_id,
                "thread_id": thread_id,
                "message_id": message_id,
                "subject_id": subject_id,
                "authority_source": authority_source,
                "reason_code": reason_code,
                "message_sequence": message_sequence,
                "raw_content_logged": False,
                "frontend_authority": False,
                "legacy_community_authority": False,
                "conversation_health_dependency": False,
                "notification_dependency": False,
                "provider_dependency": False,
                "course_material_mutation": False,
                "live_mutation": False,
                "replay_mutation": False,
                "home_mutation": False,
            }
        },
    )


def _content_hash(message_body: str) -> str:
    return hashlib.sha256(message_body.encode("utf-8")).hexdigest()


def _is_teacher_authority(evaluation: Any) -> bool:
    return (
        evaluation.access.allowed
        and evaluation.access.role == "teacher"
        and evaluation.access.authority_source
        == "teacher_rights_course_family_ownership"
    )


def _row_text(row: Mapping[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def _author_display_from_row(
    row: Mapping[str, Any],
    *,
    avatar_urls: Mapping[str, str | None],
) -> schemas.ClassroomConversationAuthorDisplayProjection:
    if _row_text(row, "author_state") == "tombstoned":
        return schemas.ClassroomConversationAuthorDisplayProjection(
            display_name=TOMBSTONED_AUTHOR_DISPLAY_NAME,
            avatar_url=None,
        )

    avatar_media_id = _row_text(row, "author_avatar_media_id")
    return schemas.ClassroomConversationAuthorDisplayProjection(
        display_name=(
            _row_text(row, "author_display_name") or AUTHOR_DISPLAY_NAME_FALLBACK
        ),
        avatar_url=avatar_urls.get(avatar_media_id) if avatar_media_id else None,
    )


async def _resolve_author_avatar_urls(
    rows: list[Mapping[str, Any]],
) -> dict[str, str | None]:
    media_ids = {
        media_id
        for row in rows
        if (media_id := _row_text(row, "author_avatar_media_id"))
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
) -> schemas.ClassroomConversationMessageProjection:
    lifecycle = _row_text(row, "lifecycle_status")
    visibility = _row_text(row, "visibility")
    message_body = row.get("message_body")
    if lifecycle in {"redacted", "deleted"}:
        message_body = None
    return schemas.ClassroomConversationMessageProjection(
        message_id=row["message_id"],
        thread_id=row["thread_id"],
        message_sequence=int(row["message_sequence"]),
        author_subject_id=row.get("author_subject_id"),
        author_state=row.get("author_state") or "active",
        author_display=_author_display_from_row(
            row,
            avatar_urls=avatar_urls or {},
        ),
        lifecycle_status=lifecycle,
        visibility=visibility,
        message_body=message_body,
        pinned=bool(row.get("pinned")),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _summary_from_projection(
    *,
    identity: Mapping[str, Any],
    messages: list[schemas.ClassroomConversationMessageProjection],
    last_read_message_sequence: int,
) -> schemas.ClassroomConversationSummaryProjection:
    latest_sequence = (
        max(message.message_sequence for message in messages) if messages else None
    )
    unread_count = len(
        [
            message
            for message in messages
            if message.message_sequence > last_read_message_sequence
            and message.visibility in {"visible", "redacted", "deleted", "teacher_only"}
        ]
    )
    pinned_count = len([message for message in messages if message.pinned])

    if not messages:
        return schemas.ClassroomConversationSummaryProjection(
            state="empty",
            visibility="visible",
            reason_code="conversation_empty",
            conversation_id=identity["conversation_id"],
            root_thread_id=identity["root_thread_id"],
            lifecycle_status="active",
            unread_count=0,
            latest_message_sequence=None,
            pinned_count=0,
        )

    return schemas.ClassroomConversationSummaryProjection(
        state="active",
        visibility="visible",
        reason_code="conversation_active",
        conversation_id=identity["conversation_id"],
        root_thread_id=identity["root_thread_id"],
        lifecycle_status="active",
        unread_count=unread_count,
        latest_message_sequence=latest_sequence,
        pinned_count=pinned_count,
    )


async def _read_projection_for_identity(
    *,
    identity: Mapping[str, Any],
    subject_id: str,
    include_teacher_only: bool,
) -> schemas.ClassroomConversationProjection:
    rows = await conversation_repo.list_messages_for_conversation(
        conversation_id=str(identity["conversation_id"]),
        include_teacher_only=include_teacher_only,
    )
    # The author display is resolved before the messages are composed, and the
    # composition below is unchanged by it: same rows, same order, same
    # subsequence. Enrichment adds who a message reads as, and nothing else.
    avatar_urls = await _resolve_author_avatar_urls(rows)
    messages = [
        _projection_message_from_row(row, avatar_urls=avatar_urls) for row in rows
    ]
    read_state = await conversation_repo.get_read_state(
        conversation_id=str(identity["conversation_id"]),
        subject_id=subject_id,
    )
    last_read = int((read_state or {}).get("last_read_message_sequence") or 0)
    summary = _summary_from_projection(
        identity=identity,
        messages=messages,
        last_read_message_sequence=last_read,
    )
    pinned_messages = [message for message in messages if message.pinned]
    return schemas.ClassroomConversationProjection(
        summary=summary,
        messages=messages,
        pinned_messages=pinned_messages,
    )


POLL_ACCESS_MEMO_TTL_SECONDS = 5.0

# A bound on the map, so a process serving many classrooms cannot grow it
# without limit. Entries expire on their own; this only stops expired ones
# accumulating.
_POLL_ACCESS_MEMO_MAX_ENTRIES = 4096

# Process-local, keyed on (classroom, subject, declared role). The role is part
# of the key because it is an input to the authority and decides teacher-only
# visibility: a role that changes resolves its own answer rather than being
# served one that was decided for a different role.
_POLL_ACCESS_MEMO: dict[tuple[str, str, str], tuple[float, Any, Mapping[str, Any]]] = {}


def reset_poll_access_memo() -> None:
    """Forget every reused authority answer. For tests and for teardown."""
    _POLL_ACCESS_MEMO.clear()


def _poll_access_memo_get(
    key: tuple[str, str, str],
) -> tuple[Any, Mapping[str, Any]] | None:
    entry = _POLL_ACCESS_MEMO.get(key)
    if entry is None:
        return None
    expires_at, evaluation, identity = entry
    if time.monotonic() >= expires_at:
        _POLL_ACCESS_MEMO.pop(key, None)
        return None
    return evaluation, identity


def _poll_access_memo_put(
    key: tuple[str, str, str],
    evaluation: Any,
    identity: Mapping[str, Any],
) -> None:
    if len(_POLL_ACCESS_MEMO) >= _POLL_ACCESS_MEMO_MAX_ENTRIES:
        now = time.monotonic()
        for stale in [k for k, (exp, _, _) in _POLL_ACCESS_MEMO.items() if now >= exp]:
            _POLL_ACCESS_MEMO.pop(stale, None)
        if len(_POLL_ACCESS_MEMO) >= _POLL_ACCESS_MEMO_MAX_ENTRIES:
            _POLL_ACCESS_MEMO.clear()
    _POLL_ACCESS_MEMO[key] = (
        time.monotonic() + POLL_ACCESS_MEMO_TTL_SECONDS,
        evaluation,
        identity,
    )


def _poll_access_memo_drop(key: tuple[str, str, str]) -> None:
    _POLL_ACCESS_MEMO.pop(key, None)


def _emit_authorized_identity_events(
    *,
    evaluation: Any,
    identity: Mapping[str, Any],
    subject_id: str,
) -> None:
    classroom_id = str(evaluation.classroom["id"])
    conversation_id = str(identity["conversation_id"])
    thread_id = str(identity["root_thread_id"])
    _emit_conversation_event(
        event_type="conversation_requested",
        result="started",
        classroom_id=classroom_id,
        subject_id=subject_id,
    )
    _emit_conversation_event(
        event_type="conversation_resolved",
        result="accepted",
        classroom_id=classroom_id,
        conversation_id=conversation_id,
        subject_id=subject_id,
        authority_source=evaluation.access.authority_source,
    )
    _emit_conversation_event(
        event_type="thread_resolved",
        result="root",
        classroom_id=classroom_id,
        conversation_id=conversation_id,
        thread_id=thread_id,
        subject_id=subject_id,
    )
    _emit_conversation_event(
        event_type="authority_source_selected",
        result="accepted",
        classroom_id=classroom_id,
        conversation_id=conversation_id,
        thread_id=thread_id,
        subject_id=subject_id,
        authority_source=evaluation.access.authority_source,
    )


async def _evaluate_access(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None,
) -> Any | None:
    from . import classroom_projection_service

    return await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
        app_entry_allowed=True,
    )


async def _read_authorized_identity(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None,
    access_evaluation: Any | None = None,
) -> tuple[Any, Mapping[str, Any]]:
    normalized_user_id = str(user_id or "").strip()
    _emit_conversation_event(
        event_type="conversation_requested",
        result="started",
        classroom_id=str(classroom_id or "").strip() or None,
        subject_id=normalized_user_id,
    )
    evaluation = access_evaluation
    if evaluation is None:
        evaluation = await _evaluate_access(
            classroom_id,
            user_id=normalized_user_id,
            subject_role=subject_role,
        )
    if evaluation is None:
        _emit_conversation_event(
            event_type="conversation_resolved",
            result="missing",
            classroom_id=classroom_id,
            subject_id=normalized_user_id,
            reason_code="classroom_not_found",
        )
        raise ConversationNotFoundError("classroom_not_found")
    if not evaluation.access.allowed:
        _emit_conversation_event(
            event_type="visibility_evaluation",
            result="denied",
            classroom_id=classroom_id,
            subject_id=normalized_user_id,
            authority_source=evaluation.access.authority_source,
            reason_code=evaluation.access.reason_code,
        )
        raise ConversationForbiddenError(evaluation.access.reason_code)

    identity = await conversation_repo.get_conversation_identity_by_classroom_id(
        str(evaluation.classroom["id"])
    )
    if identity is None:
        _emit_conversation_event(
            event_type="conversation_resolved",
            result="missing",
            classroom_id=str(evaluation.classroom["id"]),
            subject_id=normalized_user_id,
            reason_code="conversation_identity_missing",
        )
        raise ConversationNotFoundError("conversation_identity_missing")

    _emit_conversation_event(
        event_type="conversation_resolved",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        subject_id=normalized_user_id,
        authority_source=evaluation.access.authority_source,
    )
    _emit_conversation_event(
        event_type="thread_resolved",
        result="root",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=normalized_user_id,
    )
    _emit_conversation_event(
        event_type="authority_source_selected",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=normalized_user_id,
        authority_source=evaluation.access.authority_source,
    )
    return evaluation, identity


async def read_conversation_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    access_evaluation: Any | None = None,
) -> schemas.ClassroomConversationProjection | None:
    normalized_user_id = str(user_id or "").strip()
    memo_key = (
        str(classroom_id or "").strip(),
        normalized_user_id,
        str(subject_role or "").strip(),
    )
    memoized = _poll_access_memo_get(memo_key)
    if memoized is not None:
        evaluation, identity = memoized
        # The authority's own evidence is re-emitted rather than skipped: the
        # database work is what is being avoided, not the record that this read
        # happened and on whose authority. The event stream a reader sees is the
        # same whether or not the answer was remembered.
        _emit_authorized_identity_events(
            evaluation=evaluation,
            identity=identity,
            subject_id=normalized_user_id,
        )
    else:
        try:
            evaluation, identity = await _read_authorized_identity(
                classroom_id,
                user_id=user_id,
                subject_role=subject_role,
                access_evaluation=access_evaluation,
            )
        except (ConversationNotFoundError, ConversationForbiddenError):
            # Refused or missing: nothing is remembered, and anything remembered
            # for this key is let go. A subject the authority has just refused is
            # never served out of an answer it gave before.
            _poll_access_memo_drop(memo_key)
            return None
        _poll_access_memo_put(memo_key, evaluation, identity)

    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=str(user_id),
        include_teacher_only=_is_teacher_authority(evaluation),
    )
    _emit_conversation_event(
        event_type="read_state_evaluation",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=str(user_id),
        authority_source=evaluation.access.authority_source,
    )
    _emit_conversation_event(
        event_type="projection_complete",
        result=projection.summary.state,
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=str(user_id),
        authority_source=evaluation.access.authority_source,
        message_sequence=projection.summary.latest_message_sequence,
    )
    return projection


async def read_conversation_summary_for_entry_view(
    *,
    classroom_id: str,
    user_id: str,
    subject_role: str | None = None,
    access_evaluation: Any | None = None,
) -> schemas.ClassroomConversationSummaryProjection | None:
    """The conversation summary the entry view embeds.

    The composition has already resolved this subject's classroom access before
    it gets here, so it hands that evaluation down rather than paying for a
    second one. Every other caller of `read_conversation_for_subject` keeps
    resolving its own — the ability was not removed, only stopped being used
    twice in one request.
    """
    projection = await read_conversation_for_subject(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
        access_evaluation=access_evaluation,
    )
    return projection.summary if projection is not None else None


async def post_message(
    classroom_id: str,
    payload: schemas.ClassroomConversationPostMessageRequest,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomConversationMessageResponse:
    evaluation, identity = await _read_authorized_identity(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
    )
    normalized_user_id = str(user_id or "").strip()
    _emit_conversation_event(
        event_type="message_intent_received",
        result="started",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=normalized_user_id,
    )

    deletion_state = await conversation_repo.get_subject_deletion_state(
        normalized_user_id
    )
    if deletion_state != "active":
        _emit_conversation_event(
            event_type="posting_decision",
            result="rejected",
            classroom_id=str(evaluation.classroom["id"]),
            conversation_id=str(identity["conversation_id"]),
            thread_id=str(identity["root_thread_id"]),
            subject_id=normalized_user_id,
            authority_source="classroom_participant_state",
            reason_code="account_deletion_state_blocks_posting",
        )
        raise ConversationForbiddenError("account_deletion_state_blocks_posting")

    if (
        not _is_teacher_authority(evaluation)
        and await read_current_membership_tier(normalized_user_id) == "free"
    ):
        raise ConversationForbiddenError("membership_upgrade_required")

    _emit_conversation_event(
        event_type="participant_eligibility_evaluated",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=normalized_user_id,
        authority_source=evaluation.access.authority_source,
    )
    body = payload.message_body
    body_hash = _content_hash(body)
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            row = await conversation_repo.append_message(
                conversation_id=str(identity["conversation_id"]),
                root_thread_id=str(identity["root_thread_id"]),
                author_subject_id=normalized_user_id,
                message_body=body,
                content_hash=body_hash,
                authority_source=evaluation.access.authority_source,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_conversation_event(
        event_type="message_ordering",
        result="assigned",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        message_id=str(row["message_id"]),
        subject_id=normalized_user_id,
        authority_source=evaluation.access.authority_source,
        message_sequence=int(row["message_sequence"]),
    )
    _emit_conversation_event(
        event_type="posting_decision",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        message_id=str(row["message_id"]),
        subject_id=normalized_user_id,
        authority_source=evaluation.access.authority_source,
        message_sequence=int(row["message_sequence"]),
    )
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=normalized_user_id,
        include_teacher_only=_is_teacher_authority(evaluation),
    )
    message = next(
        item for item in projection.messages if str(item.message_id) == row["message_id"]
    )
    return schemas.ClassroomConversationMessageResponse(
        conversation=projection,
        message=message,
    )


def _require_transition(
    *,
    current: str,
    action: str,
) -> tuple[str, str, str | None]:
    if action == "hide" and current in {"accepted", "restored"}:
        return "hidden", "teacher_only", "__keep__"
    if action == "restore" and current == "hidden":
        return "restored", "visible", "__keep__"
    if action == "redact" and current in {"accepted", "hidden", "restored"}:
        return "redacted", "redacted", None
    if action == "delete" and current in {"accepted", "hidden", "restored"}:
        return "deleted", "deleted", None
    raise ConversationConflictError("invalid_conversation_message_transition")


async def _apply_lifecycle_action(
    *,
    classroom_id: str,
    message_id: str,
    actor_subject_id: str,
    subject_role: str | None,
    action: str,
    event_type: str,
    authority_source: str,
    reason_code: str | None,
    require_author: bool = False,
    require_teacher: bool = False,
) -> schemas.ClassroomConversationMessageResponse:
    evaluation, identity = await _read_authorized_identity(
        classroom_id,
        user_id=actor_subject_id,
        subject_role=subject_role,
    )
    if require_teacher:
        _emit_conversation_event(
            event_type="teacher_authority_evaluated",
            result="accepted" if _is_teacher_authority(evaluation) else "denied",
            classroom_id=str(evaluation.classroom["id"]),
            conversation_id=str(identity["conversation_id"]),
            thread_id=str(identity["root_thread_id"]),
            message_id=message_id,
            subject_id=actor_subject_id,
            authority_source=evaluation.access.authority_source,
        )
        if not _is_teacher_authority(evaluation):
            raise ConversationForbiddenError("teacher_conversation_authority_required")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            message = await conversation_repo.get_message_for_update(
                conversation_id=str(identity["conversation_id"]),
                message_id=message_id,
                conn=conn,
            )
            if message is None:
                raise ConversationNotFoundError("conversation_message_not_found")
            if require_author and str(message["author_subject_id"]) != actor_subject_id:
                raise ConversationForbiddenError("conversation_author_required")

            current_lifecycle = _row_text(message, "lifecycle_status")
            next_lifecycle, visibility, body = _require_transition(
                current=current_lifecycle,
                action=action,
            )
            if body == "__keep__":
                body = str(message.get("message_body") or "")
            updated = await conversation_repo.update_message_lifecycle(
                message_id=message_id,
                next_lifecycle_status=next_lifecycle,
                visibility=visibility,
                message_body=body,
                conn=conn,
            )
            if next_lifecycle in {"hidden", "redacted", "deleted"}:
                await conversation_repo.remove_active_pin_for_message(
                    message_id=message_id,
                    reason_code=f"{action}_removes_pin",
                    conn=conn,
                )
            await conversation_repo.append_message_event(
                message={**updated, "content_hash": message.get("content_hash")},
                event_type=event_type,
                previous_lifecycle_status=current_lifecycle,
                next_lifecycle_status=next_lifecycle,
                actor_subject_id=actor_subject_id,
                authority_source=authority_source,
                reason_code=reason_code,
                notification_intent_status=(
                    "suppressed_hidden"
                    if next_lifecycle == "hidden"
                    else "suppressed_redacted"
                    if next_lifecycle == "redacted"
                    else "suppressed_deleted"
                    if next_lifecycle == "deleted"
                    else "suppressed_not_implemented"
                ),
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_conversation_event(
        event_type="lifecycle_transition",
        result=next_lifecycle,
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        message_id=message_id,
        subject_id=actor_subject_id,
        authority_source=authority_source,
        reason_code=reason_code,
        message_sequence=int(updated["message_sequence"]),
    )
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=actor_subject_id,
        include_teacher_only=_is_teacher_authority(evaluation),
    )
    projected = next(
        item
        for item in projection.messages
        if str(item.message_id) == str(updated["message_id"])
    )
    return schemas.ClassroomConversationMessageResponse(
        conversation=projection,
        message=projected,
    )


async def hide_message(
    classroom_id: str,
    message_id: str,
    payload: schemas.ClassroomConversationReasonRequest,
    *,
    teacher_id: str,
) -> schemas.ClassroomConversationMessageResponse:
    return await _apply_lifecycle_action(
        classroom_id=classroom_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        subject_role="teacher",
        action="hide",
        event_type="message_hidden",
        authority_source="teacher_moderation",
        reason_code=payload.reason_code,
        require_teacher=True,
    )


async def restore_message(
    classroom_id: str,
    message_id: str,
    payload: schemas.ClassroomConversationReasonRequest,
    *,
    teacher_id: str,
) -> schemas.ClassroomConversationMessageResponse:
    return await _apply_lifecycle_action(
        classroom_id=classroom_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        subject_role="teacher",
        action="restore",
        event_type="message_restored",
        authority_source="teacher_moderation",
        reason_code=payload.reason_code,
        require_teacher=True,
    )


async def redact_message(
    classroom_id: str,
    message_id: str,
    payload: schemas.ClassroomConversationReasonRequest,
    *,
    teacher_id: str,
) -> schemas.ClassroomConversationMessageResponse:
    return await _apply_lifecycle_action(
        classroom_id=classroom_id,
        message_id=message_id,
        actor_subject_id=teacher_id,
        subject_role="teacher",
        action="redact",
        event_type="message_redacted",
        authority_source="teacher_moderation",
        reason_code=payload.reason_code,
        require_teacher=True,
    )


async def delete_own_message(
    classroom_id: str,
    message_id: str,
    payload: schemas.ClassroomConversationReasonRequest,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomConversationMessageResponse:
    return await _apply_lifecycle_action(
        classroom_id=classroom_id,
        message_id=message_id,
        actor_subject_id=user_id,
        subject_role=subject_role,
        action="delete",
        event_type="message_deleted",
        authority_source="author_delete",
        reason_code=payload.reason_code,
        require_author=True,
    )


async def pin_message(
    classroom_id: str,
    message_id: str,
    payload: schemas.ClassroomConversationReasonRequest,
    *,
    teacher_id: str,
) -> schemas.ClassroomConversationMessageResponse:
    evaluation, identity = await _read_authorized_identity(
        classroom_id,
        user_id=teacher_id,
        subject_role="teacher",
    )
    if not _is_teacher_authority(evaluation):
        raise ConversationForbiddenError("teacher_conversation_authority_required")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            message = await conversation_repo.get_message_for_update(
                conversation_id=str(identity["conversation_id"]),
                message_id=message_id,
                conn=conn,
            )
            if message is None:
                raise ConversationNotFoundError("conversation_message_not_found")
            if _row_text(message, "lifecycle_status") not in {"accepted", "restored"}:
                raise ConversationConflictError("conversation_message_not_pinnable")
            await conversation_repo.append_active_pin(
                conversation_id=str(identity["conversation_id"]),
                message_id=message_id,
                pinned_by_subject_id=teacher_id,
                reason_code=payload.reason_code,
                conn=conn,
            )
            await conversation_repo.append_message_event(
                message=message,
                event_type="message_pinned",
                previous_lifecycle_status=_row_text(message, "lifecycle_status"),
                next_lifecycle_status=_row_text(message, "lifecycle_status"),
                actor_subject_id=teacher_id,
                authority_source="teacher_moderation",
                reason_code=payload.reason_code,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_conversation_event(
        event_type="pinned_state_evaluated",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        message_id=message_id,
        subject_id=teacher_id,
        authority_source="teacher_moderation",
        reason_code=payload.reason_code,
    )
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=teacher_id,
        include_teacher_only=True,
    )
    projected = next(
        item for item in projection.messages if str(item.message_id) == message_id
    )
    return schemas.ClassroomConversationMessageResponse(
        conversation=projection,
        message=projected,
    )


async def unpin_message(
    classroom_id: str,
    message_id: str,
    payload: schemas.ClassroomConversationReasonRequest,
    *,
    teacher_id: str,
) -> schemas.ClassroomConversationMessageResponse:
    evaluation, identity = await _read_authorized_identity(
        classroom_id,
        user_id=teacher_id,
        subject_role="teacher",
    )
    if not _is_teacher_authority(evaluation):
        raise ConversationForbiddenError("teacher_conversation_authority_required")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            message = await conversation_repo.get_message_for_update(
                conversation_id=str(identity["conversation_id"]),
                message_id=message_id,
                conn=conn,
            )
            if message is None:
                raise ConversationNotFoundError("conversation_message_not_found")
            await conversation_repo.remove_active_pin_for_message(
                message_id=message_id,
                reason_code=payload.reason_code,
                conn=conn,
            )
            await conversation_repo.append_message_event(
                message=message,
                event_type="message_unpinned",
                previous_lifecycle_status=_row_text(message, "lifecycle_status"),
                next_lifecycle_status=_row_text(message, "lifecycle_status"),
                actor_subject_id=teacher_id,
                authority_source="teacher_moderation",
                reason_code=payload.reason_code,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_conversation_event(
        event_type="pinned_state_evaluated",
        result="removed",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        message_id=message_id,
        subject_id=teacher_id,
        authority_source="teacher_moderation",
        reason_code=payload.reason_code,
    )
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=teacher_id,
        include_teacher_only=True,
    )
    projected = next(
        item for item in projection.messages if str(item.message_id) == message_id
    )
    return schemas.ClassroomConversationMessageResponse(
        conversation=projection,
        message=projected,
    )


async def mark_read(
    classroom_id: str,
    payload: schemas.ClassroomConversationReadStateRequest,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomConversationReadStateResponse:
    evaluation, identity = await _read_authorized_identity(
        classroom_id,
        user_id=user_id,
        subject_role=subject_role,
    )
    include_teacher_only = _is_teacher_authority(evaluation)
    projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=user_id,
        include_teacher_only=include_teacher_only,
    )
    if payload.through_message_id is None:
        through_sequence = max(
            (message.message_sequence for message in projection.messages),
            default=0,
        )
        through_message_id = (
            str(
                max(
                    projection.messages,
                    key=lambda message: message.message_sequence,
                ).message_id
            )
            if projection.messages
            else None
        )
    else:
        through_message_id = str(payload.through_message_id)
        matching = [
            message
            for message in projection.messages
            if str(message.message_id) == through_message_id
        ]
        if not matching:
            raise ConversationForbiddenError("read_state_message_not_visible")
        through_sequence = matching[0].message_sequence

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            read_state = await conversation_repo.upsert_read_state(
                conversation_id=str(identity["conversation_id"]),
                subject_id=user_id,
                last_read_message_sequence=through_sequence,
                conn=conn,
            )
            if through_message_id is not None:
                message = await conversation_repo.get_message_for_update(
                    conversation_id=str(identity["conversation_id"]),
                    message_id=through_message_id,
                    conn=conn,
                )
                if message is not None:
                    await conversation_repo.append_message_event(
                        message=message,
                        event_type="read_state_updated",
                        previous_lifecycle_status=_row_text(
                            message,
                            "lifecycle_status",
                        ),
                        next_lifecycle_status=_row_text(message, "lifecycle_status"),
                        actor_subject_id=user_id,
                        authority_source="read_state_authority",
                        reason_code=None,
                        conn=conn,
                    )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_conversation_event(
        event_type="read_state_evaluation",
        result="accepted",
        classroom_id=str(evaluation.classroom["id"]),
        conversation_id=str(identity["conversation_id"]),
        thread_id=str(identity["root_thread_id"]),
        subject_id=user_id,
        authority_source="read_state_authority",
        message_sequence=int(read_state["last_read_message_sequence"]),
    )
    updated_projection = await _read_projection_for_identity(
        identity=identity,
        subject_id=user_id,
        include_teacher_only=include_teacher_only,
    )
    return schemas.ClassroomConversationReadStateResponse(
        conversation=updated_projection,
        last_read_message_sequence=int(read_state["last_read_message_sequence"]),
    )
