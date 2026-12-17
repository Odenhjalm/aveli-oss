from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app import schemas
from app.services import learner_course_family_progression_observability
from app.services import learner_course_family_progression_service as service
from app.services import text_catalog_service


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
SOURCE_COURSE_ID = "22222222-2222-2222-2222-222222222222"
SOURCE_LESSON_ID = "33333333-3333-3333-3333-333333333333"
COMPLETION_ID = "44444444-4444-4444-4444-444444444444"
FAMILY_ID = "55555555-5555-5555-5555-555555555555"
SUCCESSOR_COURSE_ID = "66666666-6666-6666-6666-666666666666"
TARGET_LESSON_ID = "77777777-7777-7777-7777-777777777777"
LATER_COURSE_ID = "88888888-8888-8888-8888-888888888888"
RECOVERY_LESSON_ID = "99999999-9999-9999-9999-999999999999"
ENROLLMENT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


def _completion() -> dict[str, object]:
    return {
        "id": COMPLETION_ID,
        "course_id": SOURCE_COURSE_ID,
        "lesson_id": SOURCE_LESSON_ID,
        "completed_at": datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        "completion_source": "manual",
    }


def _basis(
    *,
    source_course_id: str = SOURCE_COURSE_ID,
    family_id: str | None = FAMILY_ID,
    group_position: int | None = 1,
    final: bool = True,
    required_enrollment_source: str = "purchase",
) -> dict[str, object]:
    return {
        "source_lesson_id": SOURCE_LESSON_ID,
        "source_course_id": source_course_id,
        "source_lesson_position": 3,
        "source_course_group_id": family_id,
        "source_group_position": group_position,
        "source_required_enrollment_source": required_enrollment_source,
        "source_lesson_is_final": final,
    }


def _successor_course(
    *,
    course_id: str = SUCCESSOR_COURSE_ID,
    visibility: str = "public",
    content_ready: bool = True,
    slug: str = "successor-course",
    title: str = "Successor Course",
    description: str | None = "Successor course description.",
    sellable: bool = True,
    price_amount_cents: int | None = 12000,
    price_currency: str | None = "sek",
    active_stripe_price_id: str | None = "price_successor",
) -> dict[str, object]:
    return {
        "id": course_id,
        "slug": slug,
        "title": title,
        "course_group_id": FAMILY_ID,
        "group_position": 2,
        "visibility": visibility,
        "content_ready": content_ready,
        "required_enrollment_source": "purchase",
        "description": description,
        "sellable": sellable,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "active_stripe_price_id": active_stripe_price_id,
    }


def _target_lesson(*, position: int = 1) -> dict[str, object]:
    return {
        "id": TARGET_LESSON_ID,
        "course_id": SUCCESSOR_COURSE_ID,
        "position": position,
    }


def _course_access(
    *,
    can_access: bool = True,
    enrollment_source: str | None = "purchase",
    course: dict[str, object] | None = None,
) -> dict[str, object]:
    enrollment = (
        None
        if enrollment_source is None
        else {
            "id": "enrollment-1",
            "source": enrollment_source,
            "current_unlock_position": 1,
        }
    )
    return {
        "course": course or _successor_course(),
        "enrollment": enrollment,
        "required_enrollment_source": "purchase",
        "is_intro_course": False,
        "selection_locked": False,
        "can_access": can_access,
        "next_unlock_at": None,
    }


def _lesson_access(
    *,
    can_access: bool = True,
    current_unlock_position: int = 1,
) -> dict[str, object]:
    return {
        "course": _successor_course(),
        "lesson": _target_lesson(),
        "enrollment": {
            "id": ENROLLMENT_ID,
            "source": "purchase",
            "current_unlock_position": current_unlock_position,
        },
        "required_enrollment_source": "purchase",
        "current_unlock_position": current_unlock_position,
        "can_access": can_access,
        "next_unlock_at": None,
    }


def _lesson_release_projection(
    *,
    unlock_at: datetime,
) -> schemas.CourseAccessLessonReleaseProjection:
    display_unlock_at = unlock_at.replace(hour=5, minute=30, second=0, microsecond=0)
    message_args = text_catalog_service.lesson_release_message_args(
        display_unlock_at=display_unlock_at
    )
    return schemas.CourseAccessLessonReleaseProjection(
        projection_version="course_access_lesson_release_v1",
        source_authority="course_access",
        source_id=f"course_access:lesson_release:{ENROLLMENT_ID}:{TARGET_LESSON_ID}",
        course_id=SUCCESSOR_COURSE_ID,
        enrollment_id=ENROLLMENT_ID,
        lesson_id=TARGET_LESSON_ID,
        lesson_position=1,
        lesson_title="Target lesson",
        state="locked_by_drip",
        reason_code="drip_locked",
        unlock_at=unlock_at,
        display_unlock_at=display_unlock_at,
        message_text_id=text_catalog_service.LESSON_RELEASE_DRIP_LOCKED_TEXT_ID,
        message_args=message_args,
        message=text_catalog_service.resolve_lesson_release_message(
            text_id=text_catalog_service.LESSON_RELEASE_DRIP_LOCKED_TEXT_ID,
            message_args=message_args,
        ),
        action=schemas.CourseAccessLessonReleaseAction(
            type="none",
            enabled=False,
            target=None,
        ),
    )


class _Harness:
    def __init__(self) -> None:
        self.source_basis: dict[str, object] | None = _basis()
        self.successor_course: dict[str, object] | None = _successor_course()
        self.target_lesson: dict[str, object] | None = _target_lesson()
        self.target_renderable = True
        self.course_access = _course_access()
        self.lesson_access = _lesson_access()
        self.lesson_access_evidence: dict[str, object] | None = {
            "grant_source": "initial_enrollment_grant",
            "granted_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
        }
        self.successor_calls: list[dict[str, object]] = []
        self.course_access_calls: list[str] = []
        self.lesson_access_calls: list[str] = []
        self.lesson_release_projection: (
            schemas.CourseAccessLessonReleaseProjection | None
        ) = None
        self.lesson_release_calls: list[dict[str, str]] = []
        self.enrollment_calls: list[dict[str, str]] = []
        self.intro_selection_state: dict[str, object] = {
            "selection_locked": False,
            "selection_lock_reason": None,
            "eligible_courses": [],
        }
        self.intro_selection_calls: list[dict[str, object]] = []

    async def get_source_lesson_basis(self, lesson_id: str, *, conn: Any):
        del conn
        assert lesson_id == SOURCE_LESSON_ID
        return self.source_basis

    async def get_immediate_successor_course(
        self,
        *,
        source_course_id: str,
        course_group_id: str,
        source_group_position: int,
        conn: Any,
    ):
        del conn
        self.successor_calls.append(
            {
                "source_course_id": source_course_id,
                "course_group_id": course_group_id,
                "source_group_position": source_group_position,
            }
        )
        return self.successor_course

    async def get_first_successor_lesson_candidate(
        self,
        course_id: str,
        *,
        conn: Any,
    ):
        del conn
        assert course_id == SUCCESSOR_COURSE_ID
        return self.target_lesson

    async def get_target_lesson_renderability(
        self,
        *,
        course_id: str,
        lesson_id: str,
        conn: Any,
    ) -> bool:
        del conn
        assert course_id == SUCCESSOR_COURSE_ID
        assert lesson_id == TARGET_LESSON_ID
        return self.target_renderable

    async def get_enrollment_lesson_access_evidence(
        self,
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        conn: Any,
    ):
        del conn
        assert user_id == USER_ID
        assert course_id == SUCCESSOR_COURSE_ID
        assert lesson_id == TARGET_LESSON_ID
        return self.lesson_access_evidence

    async def read_canonical_course_access(
        self,
        user_id: str,
        course_id: str,
        *,
        conn: Any,
    ) -> dict[str, object]:
        del conn
        assert user_id == USER_ID
        self.course_access_calls.append(course_id)
        return self.course_access

    async def read_canonical_lesson_access(
        self,
        user_id: str,
        lesson_id: str,
        *,
        conn: Any,
    ) -> dict[str, object]:
        del conn
        assert user_id == USER_ID
        self.lesson_access_calls.append(lesson_id)
        return self.lesson_access

    async def read_course_access_lesson_release_projection(
        self,
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        conn: Any,
    ) -> schemas.CourseAccessLessonReleaseProjection | None:
        del conn
        assert user_id == USER_ID
        self.lesson_release_calls.append(
            {"course_id": course_id, "lesson_id": lesson_id}
        )
        return self.lesson_release_projection

    async def read_intro_selection_state(self, *, user_id: str, conn: Any):
        self.intro_selection_calls.append({"user_id": user_id, "conn": conn})
        return self.intro_selection_state

    async def create_intro_course_enrollment(
        self,
        *,
        user_id: str,
        course_id: str,
    ):
        self.enrollment_calls.append({"user_id": user_id, "course_id": course_id})
        raise AssertionError("progression action must not create intro enrollment")


@pytest.fixture
def harness(monkeypatch) -> _Harness:
    harness = _Harness()
    monkeypatch.setattr(
        service.progression_repo,
        "get_source_lesson_basis",
        harness.get_source_lesson_basis,
        raising=True,
    )
    monkeypatch.setattr(
        service.progression_repo,
        "get_immediate_successor_course",
        harness.get_immediate_successor_course,
        raising=True,
    )
    monkeypatch.setattr(
        service.progression_repo,
        "get_first_successor_lesson_candidate",
        harness.get_first_successor_lesson_candidate,
        raising=True,
    )
    monkeypatch.setattr(
        service.progression_repo,
        "get_target_lesson_renderability",
        harness.get_target_lesson_renderability,
        raising=True,
    )
    monkeypatch.setattr(
        service.progression_repo,
        "get_enrollment_lesson_access_evidence",
        harness.get_enrollment_lesson_access_evidence,
        raising=True,
    )
    monkeypatch.setattr(
        service.courses_service,
        "read_canonical_course_access",
        harness.read_canonical_course_access,
        raising=True,
    )
    monkeypatch.setattr(
        service.courses_service,
        "read_canonical_lesson_access",
        harness.read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        service.courses_service,
        "read_course_access_lesson_release_projection",
        harness.read_course_access_lesson_release_projection,
        raising=True,
    )
    monkeypatch.setattr(
        service.intro_course_progression_service,
        "read_intro_selection_state",
        harness.read_intro_selection_state,
        raising=True,
    )
    monkeypatch.setattr(
        service.courses_service,
        "create_intro_course_enrollment",
        harness.create_intro_course_enrollment,
        raising=True,
    )
    return harness


async def _evaluate(
    *,
    completion_status: str = "completed",
    app_entry_validated: bool = True,
) -> dict[str, object]:
    return await service.evaluate_after_completion(
        user_id=USER_ID,
        source_course_id=SOURCE_COURSE_ID,
        source_lesson_id=SOURCE_LESSON_ID,
        completion=_completion(),
        completion_status=completion_status,
        app_entry_validated=app_entry_validated,
        conn=object(),
    )


async def test_owned_immediate_successor_returns_allowed(harness) -> None:
    result = await _evaluate()

    assert result["outcome"] == "allowed"
    assert result["reason_code"] == "successor_allowed"
    assert result["target_course_id"] == SUCCESSOR_COURSE_ID
    assert result["target_lesson_id"] == TARGET_LESSON_ID
    assert result["action"] == {
        "type": "open_lesson",
        "route": f"/lesson/{TARGET_LESSON_ID}",
        "lesson_id": TARGET_LESSON_ID,
        "course_id": SUCCESSOR_COURSE_ID,
        "course_slug": None,
        "course_title": None,
        "enabled": True,
        "label_text_id": "learner_course_family_progression.cta.open_lesson",
    }
    assert result["recovery_action"] is None
    assert result["evidence"]["successor_course_id"] == SUCCESSOR_COURSE_ID
    assert result["evidence"]["access_source"] == "purchase"
    assert result["evidence"]["lesson_access_source"] == "initial_enrollment_grant"
    assert result["evidence"]["course_renderable"] is True
    assert result["evidence"]["lesson_renderable"] is True
    assert harness.successor_calls == [
        {
            "source_course_id": SOURCE_COURSE_ID,
            "course_group_id": FAMILY_ID,
            "source_group_position": 1,
        }
    ]
    assert harness.course_access_calls == [SUCCESSOR_COURSE_ID]
    assert harness.lesson_access_calls == [TARGET_LESSON_ID]


async def test_multiple_future_courses_selects_immediate_successor_only(
    harness,
) -> None:
    harness.successor_course = _successor_course(course_id=SUCCESSOR_COURSE_ID)
    result = await _evaluate()

    assert result["outcome"] == "allowed"
    assert result["target_course_id"] == SUCCESSOR_COURSE_ID
    assert result["target_course_id"] != LATER_COURSE_ID
    assert result["evidence"]["successor_group_position"] == 2


async def test_no_successor_returns_complete_no_destination(harness) -> None:
    harness.successor_course = None

    result = await _evaluate()

    assert result["outcome"] == "complete_no_destination"
    assert result["reason_code"] == "course_complete_no_successor"
    assert result["target_course_id"] is None
    assert result["action"]["type"] == "none"
    assert harness.course_access_calls == []


async def test_final_intro_completion_returns_open_intro_selection_when_eligible(
    harness,
) -> None:
    harness.source_basis = _basis(
        family_id=None,
        group_position=None,
        required_enrollment_source="intro",
    )
    harness.intro_selection_state = {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": [{"id": "intro-course-2", "slug": "intro-2"}],
    }

    result = await _evaluate()

    assert result["outcome"] == "allowed"
    assert result["reason_code"] == "intro_selection_available"
    assert result["target_course_id"] is None
    assert result["target_lesson_id"] is None
    assert result["action"] == {
        "type": "open_intro_selection",
        "route": "/course-intro-redirect",
        "lesson_id": None,
        "course_id": None,
        "course_slug": None,
        "course_title": None,
        "enabled": True,
        "label_text_id": "learner_course_family_progression.cta.open_intro_selection",
    }
    assert result["recovery_action"] is None
    assert result["evidence"]["details"]["intro_selection_locked"] is False
    assert result["evidence"]["details"]["intro_selection_eligible_course_count"] == 1
    assert result["evidence"]["details"]["enrollment_side_effect"] is False
    assert len(harness.intro_selection_calls) == 1
    assert harness.intro_selection_calls[0]["user_id"] == USER_ID
    assert harness.intro_selection_calls[0]["conn"] is not None
    assert harness.successor_calls == []
    assert harness.course_access_calls == []
    assert harness.lesson_access_calls == []
    assert harness.enrollment_calls == []


async def test_final_intro_completion_locked_selection_blocks_without_action(
    harness,
) -> None:
    harness.source_basis = _basis(required_enrollment_source="intro")
    harness.intro_selection_state = {
        "selection_locked": True,
        "selection_lock_reason": "inactive_transition_window",
        "eligible_courses": [],
    }

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "intro_selection_locked"
    assert result["action"]["type"] == "none"
    assert result["recovery_action"] is None
    assert result["blocked_reason"]["code"] == "intro_selection_locked"
    assert (
        result["evidence"]["details"]["intro_selection_lock_reason"]
        == "inactive_transition_window"
    )
    assert harness.successor_calls == []


async def test_final_intro_completion_locked_transition_window_ignores_recovery_action(
    harness,
) -> None:
    harness.source_basis = _basis(required_enrollment_source="intro")
    harness.intro_selection_state = {
        "selection_locked": True,
        "selection_lock_reason": "inactive_transition_window",
        "eligible_courses": [],
        "recovery_action": {
            "type": "open_lesson",
            "enabled": True,
            "label": "Fortsätt till öppen lektion",
            "course_id": SOURCE_COURSE_ID,
            "course_slug": "intro-1",
            "lesson_id": RECOVERY_LESSON_ID,
        },
    }

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "intro_selection_locked"
    assert result["action"]["type"] == "none"
    assert result["recovery_action"] is None
    assert result["blocked_reason"]["code"] == "intro_selection_locked"
    assert (
        result["evidence"]["details"]["intro_selection_lock_reason"]
        == "inactive_transition_window"
    )
    assert harness.successor_calls == []


async def test_final_intro_completion_other_intro_lock_ignores_recovery_action(
    harness,
) -> None:
    harness.source_basis = _basis(required_enrollment_source="intro")
    harness.intro_selection_state = {
        "selection_locked": True,
        "selection_lock_reason": "incomplete_drip",
        "eligible_courses": [],
        "recovery_action": {
            "type": "open_lesson",
            "enabled": True,
            "label": "Fortsätt till öppen lektion",
            "course_id": SOURCE_COURSE_ID,
            "course_slug": "intro-1",
            "lesson_id": RECOVERY_LESSON_ID,
        },
    }

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "intro_selection_locked"
    assert result["action"]["type"] == "none"
    assert result["recovery_action"] is None
    assert (
        result["evidence"]["details"]["intro_selection_lock_reason"]
        == "incomplete_drip"
    )


async def test_final_intro_completion_without_eligible_courses_has_no_action(
    harness,
) -> None:
    harness.source_basis = _basis(required_enrollment_source="intro")
    harness.intro_selection_state = {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": [],
    }

    result = await _evaluate()

    assert result["outcome"] == "complete_no_destination"
    assert result["reason_code"] == "intro_selection_no_eligible_courses"
    assert result["action"]["type"] == "none"
    assert result["recovery_action"] is None
    assert result["evidence"]["details"]["intro_selection_eligible_course_count"] == 0
    assert harness.successor_calls == []


async def test_final_non_intro_completion_does_not_return_intro_selection(
    harness,
) -> None:
    result = await _evaluate()

    assert result["action"]["type"] == "open_lesson"
    assert result["reason_code"] == "successor_allowed"
    assert harness.intro_selection_calls == []


async def test_unowned_immediate_successor_does_not_skip_later_owned_course(
    harness,
) -> None:
    harness.course_access = _course_access(can_access=False, enrollment_source=None)

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "successor_not_owned"
    assert result["target_course_id"] == SUCCESSOR_COURSE_ID
    assert result["target_course_id"] != LATER_COURSE_ID
    assert result["action"] == {
        "type": "open_course_entry",
        "route": "/course/successor-course",
        "lesson_id": None,
        "course_id": SUCCESSOR_COURSE_ID,
        "course_slug": "successor-course",
        "course_title": "Successor Course",
        "enabled": True,
        "label_text_id": "learner_course_family_progression.cta.open_course_entry",
    }
    assert result["recovery_action"] is None
    assert harness.lesson_access_calls == []


@pytest.mark.parametrize(
    ("successor_updates", "case_id"),
    [
        ({"sellable": False}, "not_sellable"),
        ({"price_amount_cents": None}, "missing_price"),
        ({"price_amount_cents": 0}, "zero_price"),
        ({"price_currency": None}, "missing_currency"),
        ({"active_stripe_price_id": None}, "missing_price_mapping"),
        ({"slug": ""}, "missing_slug"),
        ({"description": None}, "missing_public_description"),
    ],
)
async def test_unowned_unsellable_successor_remains_blocked_without_action(
    harness,
    successor_updates: dict[str, object],
    case_id: str,
) -> None:
    del case_id
    harness.successor_course = _successor_course(**successor_updates)
    harness.course_access = _course_access(
        can_access=False,
        enrollment_source=None,
        course=harness.successor_course,
    )

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "successor_not_owned"
    assert result["target_course_id"] == SUCCESSOR_COURSE_ID
    assert result["action"]["type"] == "none"
    assert harness.lesson_access_calls == []


@pytest.mark.parametrize(
    "enrollment_source",
    ["purchase", "invitation", "teacher_manual_grant"],
)
async def test_accepted_access_sources_are_consumed_as_course_access_evidence(
    harness,
    enrollment_source: str,
) -> None:
    harness.course_access = _course_access(enrollment_source=enrollment_source)

    result = await _evaluate()

    assert result["outcome"] == "allowed"
    assert result["evidence"]["access_source"] == enrollment_source


async def test_invalid_app_entry_blocks_before_progression_reads(harness) -> None:
    result = await _evaluate(app_entry_validated=False)

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "app_entry_invalid"
    assert harness.successor_calls == []
    assert harness.course_access_calls == []


async def test_non_final_source_lesson_returns_not_applicable(harness) -> None:
    harness.source_basis = _basis(final=False)

    result = await _evaluate()

    assert result["outcome"] == "not_applicable"
    assert result["reason_code"] == "source_lesson_not_final"
    assert harness.successor_calls == []


async def test_source_course_without_family_returns_not_applicable(harness) -> None:
    harness.source_basis = _basis(family_id=None)

    result = await _evaluate()

    assert result["outcome"] == "not_applicable"
    assert result["reason_code"] == "source_course_not_in_family"
    assert harness.successor_calls == []


async def test_source_lesson_course_mismatch_returns_not_applicable(harness) -> None:
    harness.source_basis = _basis(
        source_course_id="99999999-9999-9999-9999-999999999999",
    )

    result = await _evaluate()

    assert result["outcome"] == "not_applicable"
    assert result["reason_code"] == "source_lesson_not_in_source_course"
    assert harness.successor_calls == []


async def test_successor_course_not_renderable_blocks(harness) -> None:
    course = _successor_course(content_ready=False)
    harness.successor_course = course
    harness.course_access = _course_access(course=course)

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "successor_course_not_renderable"
    assert result["evidence"]["course_renderable"] is False
    assert harness.lesson_access_calls == []


async def test_successor_course_access_denied_blocks(harness) -> None:
    harness.course_access = _course_access(
        can_access=False,
        enrollment_source="intro",
    )

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "successor_course_access_denied"
    assert harness.lesson_access_calls == []


async def test_successor_course_without_lessons_blocks(harness) -> None:
    harness.target_lesson = None

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "successor_course_has_no_lessons"


async def test_target_lesson_not_renderable_blocks(harness) -> None:
    harness.target_renderable = False

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "target_lesson_not_renderable"
    assert result["evidence"]["lesson_renderable"] is False
    assert harness.lesson_access_calls == []


async def test_drip_blocked_target_lesson_blocks(harness) -> None:
    harness.lesson_access = _lesson_access(
        can_access=False,
        current_unlock_position=0,
    )

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "target_lesson_drip_blocked"
    assert result["evidence"]["drip_status"] == "blocked"


async def test_drip_blocked_target_lesson_retry_after_uses_lesson_release_projection(
    harness,
) -> None:
    projection_unlock_at = datetime(2026, 1, 8, 9, 45, tzinfo=timezone.utc)
    legacy_next_unlock_at = datetime(2026, 1, 9, 12, 0, tzinfo=timezone.utc)
    harness.lesson_access = {
        **_lesson_access(can_access=False, current_unlock_position=0),
        "next_unlock_at": legacy_next_unlock_at,
    }
    harness.lesson_release_projection = _lesson_release_projection(
        unlock_at=projection_unlock_at,
    )

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "target_lesson_drip_blocked"
    assert result["blocked_reason"]["retry_after"] == projection_unlock_at
    assert result["blocked_reason"]["retry_after"] != legacy_next_unlock_at
    assert harness.lesson_release_calls == [
        {"course_id": SUCCESSOR_COURSE_ID, "lesson_id": TARGET_LESSON_ID}
    ]
    assert (
        result["evidence"]["details"]["lesson_release_source_id"]
        == f"course_access:lesson_release:{ENROLLMENT_ID}:{TARGET_LESSON_ID}"
    )


async def test_missing_enrollment_lesson_access_blocks(harness) -> None:
    harness.lesson_access = _lesson_access(
        can_access=False,
        current_unlock_position=1,
    )
    harness.lesson_access_evidence = None

    result = await _evaluate()

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "target_lesson_access_missing"
    assert result["evidence"]["drip_status"] == "missing_identity_lesson_access"


async def test_already_completed_retry_recomputes_without_side_effect_targeting(
    harness,
) -> None:
    result = await _evaluate(completion_status="already_completed")

    assert result["outcome"] == "allowed"
    assert result["reason_code"] == "successor_allowed"
    assert result["evidence"]["details"]["completion_status"] == "already_completed"


async def test_safe_wrapper_fails_closed_and_records_observability(
    monkeypatch,
    harness,
) -> None:
    observed: list[dict[str, object]] = []

    async def _fail_source_basis(lesson_id: str, *, conn: Any):
        del lesson_id, conn
        raise RuntimeError("basis read failed")

    monkeypatch.setattr(
        service.progression_repo,
        "get_source_lesson_basis",
        _fail_source_basis,
        raising=True,
    )
    monkeypatch.setattr(
        service.learner_course_family_progression_observability,
        "record_evaluation",
        lambda outcome: observed.append(dict(outcome)),
        raising=True,
    )

    result = await service.evaluate_after_completion_safely(
        user_id=USER_ID,
        source_course_id=SOURCE_COURSE_ID,
        source_lesson_id=SOURCE_LESSON_ID,
        completion=_completion(),
        completion_status="completed",
        app_entry_validated=True,
        conn=object(),
    )

    assert result["outcome"] == "blocked"
    assert result["reason_code"] == "progression_basis_incomplete"
    assert observed == [result]


def test_observability_metric_labels_are_low_cardinality(monkeypatch) -> None:
    captured: list[dict[str, str]] = []

    class _Metric:
        def labels(self, **kwargs):
            captured.append(kwargs)
            return self

        def inc(self) -> None:
            return None

    monkeypatch.setattr(
        learner_course_family_progression_observability.metrics,
        "learner_course_family_progression_evaluation_total",
        _Metric(),
        raising=True,
    )

    learner_course_family_progression_observability.record_evaluation(
        {
            "schema_version": 1,
            "policy_version": "learner_course_family_progression.v1",
            "source_authority": "learner_course_family_progression",
            "outcome": "allowed",
            "reason_code": "successor_allowed",
            "source_course_id": SOURCE_COURSE_ID,
            "source_lesson_id": SOURCE_LESSON_ID,
            "target_course_id": SUCCESSOR_COURSE_ID,
            "target_lesson_id": TARGET_LESSON_ID,
            "blocked_reason": None,
        }
    )

    assert captured == [
        {
            "outcome": "allowed",
            "reason_code": "successor_allowed",
        }
    ]
