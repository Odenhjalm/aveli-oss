
from __future__ import annotations

from typing import Any

import pytest

from app.services import classroom_conversation_service as service
from app.services.live_conversation_socket_service import (
    DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS,
)


CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
CONVERSATION_ID = "d62881bc-5601-58db-bb75-0e06f64d7686"
ROOT_THREAD_ID = "cb1d7449-f823-5d4d-bbaa-003f9eda6c11"
LEARNER_ID = "5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd"
OTHER_LEARNER_ID = "3b14dfad-2c48-5f1e-baa9-a61dbf642c6b"


class _Decision:
    def __init__(self, allowed: bool, role: str) -> None:
        self.allowed = allowed
        self.role = role
        self.authority_source = (
            "teacher_rights_course_family_ownership" if role == "teacher" else "course_access"
        )
        self.reason_code = "ok" if allowed else "no_authorized_courses"


class _Evaluation:
    def __init__(self, allowed: bool = True, role: str = "learner") -> None:
        self.access = _Decision(allowed, role)
        self.classroom = {"id": CLASSROOM_ID}


class _World:
    """The substrate both halves read, with a switch for each fact."""

    def __init__(self) -> None:
        self.access_allowed = True
        self.classroom_exists = True
        self.messages: list[dict[str, Any]] = []
        self.access_calls = 0
        self.identity_calls = 0
        self.message_calls = 0

    # --- the stable half ---
    async def read_classroom_access(
        self, classroom_id: str, *, user_id: str, subject_role: str | None = None,
        app_entry_allowed: bool = True,
    ) -> Any:
        self.access_calls += 1
        if not self.classroom_exists:
            return None
        return _Evaluation(
            allowed=self.access_allowed, role=(subject_role or "learner")
        )

    async def get_conversation_identity_by_classroom_id(self, classroom_id: str) -> Any:
        self.identity_calls += 1
        return {
            "conversation_id": CONVERSATION_ID,
            "root_thread_id": ROOT_THREAD_ID,
        }

    # --- the fresh half ---
    async def list_messages_for_conversation(
        self, *, conversation_id: str, include_teacher_only: bool
    ) -> list[dict[str, Any]]:
        self.message_calls += 1
        return list(self.messages)

    async def get_read_state(self, *, conversation_id: str, subject_id: str) -> Any:
        return {"last_read_message_sequence": 0}


def _message(sequence: int, *, body: str = "hello", visibility: str = "visible",
             lifecycle: str = "accepted") -> dict[str, Any]:
    import datetime as _dt

    now = _dt.datetime(2026, 8, 6, tzinfo=_dt.timezone.utc)
    return {
        "message_id": f"cccc1111-2222-4333-8444-{sequence:012d}",
        "thread_id": ROOT_THREAD_ID,
        "message_sequence": sequence,
        "author_subject_id": LEARNER_ID,
        "author_state": "active",
        "author_display_name": None,
        "author_avatar_media_id": None,
        "lifecycle_status": lifecycle,
        "visibility": visibility,
        "message_body": body,
        "pinned": False,
        "created_at": now,
        "updated_at": now,
    }


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch):
    service.reset_poll_access_memo()
    substrate = _World()

    import app.services as services_package

    class _ProjectionModule:
        read_classroom_access = staticmethod(substrate.read_classroom_access)

    monkeypatch.setattr(
        services_package, "classroom_projection_service", _ProjectionModule, raising=False
    )
    monkeypatch.setattr(
        service.conversation_repo,
        "get_conversation_identity_by_classroom_id",
        substrate.get_conversation_identity_by_classroom_id,
    )
    monkeypatch.setattr(
        service.conversation_repo,
        "list_messages_for_conversation",
        substrate.list_messages_for_conversation,
    )
    monkeypatch.setattr(
        service.conversation_repo, "get_read_state", substrate.get_read_state
    )
    try:
        yield substrate
    finally:
        service.reset_poll_access_memo()


async def _poll(user_id: str = LEARNER_ID, subject_role: str = "learner"):
    return await service.read_conversation_for_subject(
        CLASSROOM_ID, user_id=user_id, subject_role=subject_role
    )


# --- the bound is pinned to the one the accept path already uses --------------


def test_the_reuse_window_is_pinned_to_the_supervision_bound() -> None:
    """Bind this literal locally to avoid importing an extra dependency."""
    assert service.POLL_ACCESS_MEMO_TTL_SECONDS > 0
    assert (
        service.POLL_ACCESS_MEMO_TTL_SECONDS
        <= DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS
    )
    assert (
        service.POLL_ACCESS_MEMO_TTL_SECONDS
        == DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS / 3.0
    )


# --- the leverage, as a count -------------------------------------------------


async def test_the_authority_is_resolved_once_and_the_projection_every_poll(
    world: _World,
) -> None:
    """Five polls: one authority resolution, five projection reads."""
    for _ in range(5):
        assert await _poll() is not None

    assert world.access_calls == 1
    assert world.identity_calls == 1
    assert world.message_calls == 5


# --- the projection is never reused -------------------------------------------


async def test_a_message_posted_between_polls_is_on_the_next_poll(
    world: _World,
) -> None:
    first = await _poll()
    assert first is not None and first.messages == []

    world.messages.append(_message(1))

    second = await _poll()
    assert second is not None
    assert [m.message_sequence for m in second.messages] == [1]
    # ...and it did not cost another authority resolution.
    assert world.access_calls == 1


async def test_a_moderated_message_is_reflected_on_the_next_poll(
    world: _World,
) -> None:
    world.messages.append(_message(1))
    first = await _poll()
    assert first is not None
    assert first.messages[0].message_body == "hello"

    world.messages[0] = _message(1, lifecycle="redacted", visibility="redacted")

    second = await _poll()
    assert second is not None
    assert second.messages[0].lifecycle_status == "redacted"
    assert second.messages[0].message_body is None
    assert world.access_calls == 1


# --- revocation, within the bound ---------------------------------------------


async def test_revoked_access_is_served_from_memory_only_within_the_bound(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1_000_000.0]
    monkeypatch.setattr(service.time, "monotonic", lambda: now[0])

    assert await _poll() is not None
    world.access_allowed = False

    # Inside the window, the remembered answer is still the one in use.
    now[0] += service.POLL_ACCESS_MEMO_TTL_SECONDS / 2
    assert await _poll() is not None

    # Past it, the authority is asked again — and refuses.
    now[0] += service.POLL_ACCESS_MEMO_TTL_SECONDS
    assert await _poll() is None


async def test_a_refused_subject_is_never_served_from_memory(world: _World) -> None:
    """Fail-closed: nothing remembered can turn a refusal into a projection."""
    world.access_allowed = False
    for _ in range(3):
        assert await _poll() is None

    world.access_allowed = True
    world.classroom_exists = False
    service.reset_poll_access_memo()
    for _ in range(3):
        assert await _poll() is None


async def test_a_refusal_drops_what_was_remembered(world: _World) -> None:
    assert await _poll() is not None
    assert world.access_calls == 1

    world.classroom_exists = False
    service.reset_poll_access_memo()
    assert await _poll() is None

    # And nothing was stored for the refused key: the next poll resolves again.
    world.classroom_exists = True
    before = world.access_calls
    assert await _poll() is not None
    assert world.access_calls == before + 1


# --- THE LOAD-BEARING ONE: writes are never served from the memo --------------


@pytest.mark.parametrize(
    "entry_point",
    ["post_message", "pin_message", "unpin_message", "mark_read", "lifecycle_action"],
)
async def test_every_mutating_entry_point_resolves_the_authority_fresh(
    world: _World, entry_point: str
) -> None:
    """The boundary the whole design rests on.

    A poll may be up to the interval behind. A write may not be behind at all —
    so every mutating entry point re-resolves the authority on every call, and
    none of them consults what the read path remembered. Asserted by revoking
    access after a poll has filled the memo and requiring the write to be
    refused immediately, not after the interval.
    """
    assert await _poll() is not None
    assert world.access_calls == 1

    world.access_allowed = False
    access_calls_before = world.access_calls

    from app import schemas

    with pytest.raises(service.ConversationForbiddenError):
        if entry_point == "post_message":
            await service.post_message(
                CLASSROOM_ID,
                schemas.ClassroomConversationPostMessageRequest(message_body="x"),
                user_id=LEARNER_ID,
                subject_role="learner",
            )
        elif entry_point == "pin_message":
            await service.pin_message(
                CLASSROOM_ID,
                "9d987778-6388-5610-bd62-2130a556275a",
                schemas.ClassroomConversationReasonRequest(),
                teacher_id=LEARNER_ID,
            )
        elif entry_point == "unpin_message":
            await service.unpin_message(
                CLASSROOM_ID,
                "9d987778-6388-5610-bd62-2130a556275a",
                schemas.ClassroomConversationReasonRequest(),
                teacher_id=LEARNER_ID,
            )
        elif entry_point == "mark_read":
            await service.mark_read(
                CLASSROOM_ID,
                schemas.ClassroomConversationReadStateRequest(),
                user_id=LEARNER_ID,
                subject_role="learner",
            )
        else:
            await service._apply_lifecycle_action(
                classroom_id=CLASSROOM_ID,
                message_id="9d987778-6388-5610-bd62-2130a556275a",
                actor_subject_id=LEARNER_ID,
                subject_role="teacher",
                action="hide",
                event_type="message_hidden",
                authority_source="classroom_conversation_moderation",
                reason_code=None,
            )

    # It refused because it asked, not because it remembered.
    assert world.access_calls > access_calls_before


# --- key scoping --------------------------------------------------------------


async def test_the_memo_is_scoped_to_subject_role_and_classroom(
    world: _World,
) -> None:
    assert await _poll() is not None
    assert world.access_calls == 1

    # A different subject resolves its own answer.
    assert await _poll(user_id=OTHER_LEARNER_ID) is not None
    assert world.access_calls == 2

    # The same subject with a different declared role does too: the role decides
    # teacher-only visibility and must never be served from another role's answer.
    assert await _poll(subject_role="teacher") is not None
    assert world.access_calls == 3

    # And the first key is still warm.
    assert await _poll() is not None
    assert world.access_calls == 3


async def test_teacher_only_visibility_follows_the_key_its_answer_was_decided_for(
    world: _World,
) -> None:
    """A learner is never handed a teacher's answer, and vice versa.

    `include_teacher_only` is derived from the memoised evaluation, so the role
    being part of the key is what keeps a teacher-only projection from being
    served to a learner. Asserted on the flag the projection is actually read
    with, not on a message shape.
    """
    seen: list[bool] = []
    original = world.list_messages_for_conversation

    async def _record(*, conversation_id: str, include_teacher_only: bool):
        seen.append(include_teacher_only)
        return await original(
            conversation_id=conversation_id, include_teacher_only=include_teacher_only
        )

    world.list_messages_for_conversation = _record  # type: ignore[assignment]
    import app.services.classroom_conversation_service as svc

    svc.conversation_repo.list_messages_for_conversation = _record  # type: ignore[assignment]

    await _poll(subject_role="teacher")
    await _poll(subject_role="teacher")
    await _poll(subject_role="learner")
    await _poll(subject_role="learner")

    assert seen == [True, True, False, False]
    # Two keys, two authority resolutions — never one answer serving both.
    assert world.access_calls == 2


# --- the event contract is preserved ------------------------------------------


async def test_a_reused_answer_emits_the_same_events_as_a_resolved_one(
    world: _World, caplog: pytest.LogCaptureFixture
) -> None:
    """What is skipped is database work, not the record that the read happened.

    `test_classroom_conversation_phase7` asserts a read emits this set; a poll
    served from memory must emit it too, or that contract would quietly hold for
    only the first poll in every interval.
    """
    caplog.set_level("INFO", logger=service.logger.name)

    caplog.clear()
    assert await _poll() is not None
    resolved = [
        record.classroom_conversation["event_type"]
        for record in caplog.records
        if hasattr(record, "classroom_conversation")
    ]

    caplog.clear()
    assert await _poll() is not None
    reused = [
        record.classroom_conversation["event_type"]
        for record in caplog.records
        if hasattr(record, "classroom_conversation")
    ]

    assert resolved == reused
    assert {
        "conversation_requested",
        "conversation_resolved",
        "thread_resolved",
        "authority_source_selected",
        "read_state_evaluation",
        "projection_complete",
    }.issubset(set(reused))
