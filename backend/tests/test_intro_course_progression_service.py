from __future__ import annotations

from uuid import UUID

import pytest

from app.services import intro_course_progression_service


pytestmark = pytest.mark.anyio("asyncio")


INTRO_COURSE_ID_1 = "11111111-1111-1111-1111-111111111111"
INTRO_COURSE_ID_2 = "22222222-2222-2222-2222-222222222222"
PURCHASE_COURSE_ID = "33333333-3333-3333-3333-333333333333"


def _progress_row(
    *,
    enrollment_id: str,
    course_id: str,
    current_unlock_position: int,
    max_lesson_position: int,
    lesson_count: int,
    completed_lesson_count: int,
    has_active_transition_window: bool = False,
    has_incomplete_drip: bool | None = None,
    course_slug: str = "pagaende-kurs",
    course_title: str = "Pågående kurs",
    selection_blocked_until_latest: object | None = None,
    teacher_id: str = "teacher-1",
) -> dict[str, object]:
    # The verdict now comes from the query, not from Python. The fixture models
    # what `list_intro_selection_progress_rows` returns, so it derives the flag
    # the same way the SQL does rather than leaving the service to recompute it.
    if has_incomplete_drip is None:
        has_incomplete_drip = current_unlock_position < max_lesson_position
    return {
        "enrollment_id": UUID(enrollment_id),
        "course_id": UUID(course_id),
        "course_slug": course_slug,
        "course_title": course_title,
        "teacher_id": teacher_id,
        "current_unlock_position": current_unlock_position,
        "max_lesson_position": max_lesson_position,
        "has_incomplete_drip": has_incomplete_drip,
        "selection_blocked_until_latest": selection_blocked_until_latest,
        "lesson_count": lesson_count,
        "completed_lesson_count": completed_lesson_count,
        "has_active_transition_window": has_active_transition_window,
    }


def _course_row(
    *,
    course_id: str,
    required_enrollment_source: str,
    slug: str,
) -> dict[str, object]:
    return {
        "id": UUID(course_id),
        "slug": slug,
        "title": f"title-{slug}",
        "teacher": {"user_id": "teacher-1", "display_name": "Teacher"},
        "course_group_id": UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        "group_position": 0,
        "cover_media_id": None,
        "cover": None,
        "price_amount_cents": None,
        "drip_enabled": False,
        "drip_interval_days": None,
        "required_enrollment_source": required_enrollment_source,
        "enrollable": required_enrollment_source == "intro",
        "purchasable": required_enrollment_source == "purchase",
    }


def _patch_qualified_teachers(monkeypatch, teacher_ids: list[str]) -> None:

    async def _fake_list_qualified_intro_teacher_picks(**kwargs):
        del kwargs
        return [
            {"teacher_id": teacher_id, "course_id": f"course-of-{teacher_id}"}
            for teacher_id in teacher_ids
        ]

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_qualified_intro_teacher_picks",
        _fake_list_qualified_intro_teacher_picks,
        raising=True,
    )


@pytest.fixture(autouse=True)
def _held_intro_courses_follow_the_progress_rows(monkeypatch) -> None:
    """V2_0168: the catalog the service offers excludes every intro course she
    holds in ANY origin, read from `list_learner_intro_course_ids` — the three
    reach_only auto-enrollments are hers already. These unit tests state her
    enrollments through the mocked progress rows (all explicit), so the held
    set is derived from that same mock, resolved at call time so each test's
    own patch of `list_intro_selection_progress_rows` is the one read."""

    async def _fake_list_learner_intro_course_ids(*, user_id, **kwargs):
        del kwargs
        rows = await intro_course_progression_service.courses_repo.list_intro_selection_progress_rows(
            user_id=user_id
        )
        return [str(row["course_id"]) for row in rows]

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_learner_intro_course_ids",
        _fake_list_learner_intro_course_ids,
        raising=True,
    )


async def test_read_intro_selection_state_returns_incomplete_drip_and_skips_catalog(
    monkeypatch,
) -> None:
    async def _fake_list_intro_selection_progress_rows(
        *, user_id: str
    ) -> list[dict[str, object]]:
        assert user_id == "user-1"
        return [
            _progress_row(
                enrollment_id="aaaaaaaa-1111-1111-1111-111111111111",
                course_id=INTRO_COURSE_ID_1,
                current_unlock_position=1,
                max_lesson_position=3,
                lesson_count=3,
                completed_lesson_count=1,
            )
        ]

    async def _fail_list_public_courses(**kwargs):
        del kwargs
        raise AssertionError("catalog must not be read when drip is incomplete")

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_intro_selection_progress_rows",
        _fake_list_intro_selection_progress_rows,
        raising=True,
    )
    _patch_qualified_teachers(monkeypatch, ["teacher-1"])
    monkeypatch.setattr(
        intro_course_progression_service.courses_service,
        "list_public_courses",
        _fail_list_public_courses,
        raising=True,
    )
    result = await intro_course_progression_service.read_intro_selection_state(
        user_id="user-1"
    )

    assert result == {
        "selection_locked": True,
        "selection_lock_reason": "incomplete_drip",
        "eligible_courses": [],
        "active_intro_course": {
            "course_slug": "pagaende-kurs",
            "course_title": "Pågående kurs",
            "teacher_id": "teacher-1",
            "selection_available_at": None,
        },
        # Her only qualified teacher is the one she is busy with, so the global
        # verdict is locked — and the surface is told which teacher it is.
        "blocked_teacher_ids": ["teacher-1"],
    }


async def test_read_intro_selection_state_unlocks_when_drip_is_done_without_milestone(
    monkeypatch,
) -> None:

    async def _fake_list_intro_selection_progress_rows(
        *, user_id: str
    ) -> list[dict[str, object]]:
        assert user_id == "user-1"
        return [
            _progress_row(
                enrollment_id="bbbbbbbb-1111-1111-1111-111111111111",
                course_id=INTRO_COURSE_ID_1,
                current_unlock_position=3,
                max_lesson_position=3,
                lesson_count=3,
                completed_lesson_count=2,
            )
        ]

    async def _fake_list_public_courses(**kwargs):
        del kwargs
        return []

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_intro_selection_progress_rows",
        _fake_list_intro_selection_progress_rows,
        raising=True,
    )
    _patch_qualified_teachers(monkeypatch, ["teacher-1"])
    monkeypatch.setattr(
        intro_course_progression_service.courses_service,
        "list_public_courses",
        _fake_list_public_courses,
        raising=True,
    )
    result = await intro_course_progression_service.read_intro_selection_state(
        user_id="user-1"
    )

    assert result["selection_locked"] is False
    assert result["selection_lock_reason"] is None


async def test_read_intro_selection_state_unlocks_with_active_transition_window_without_completion_rows(
    monkeypatch,
) -> None:
    course_rows = [
        _course_row(
            course_id=INTRO_COURSE_ID_2,
            required_enrollment_source="intro",
            slug="intro-2",
        ),
    ]

    async def _fake_list_intro_selection_progress_rows(
        *, user_id: str
    ) -> list[dict[str, object]]:
        assert user_id == "user-1"
        return [
            _progress_row(
                enrollment_id="bbbbbbbb-1111-1111-1111-111111111111",
                course_id=INTRO_COURSE_ID_1,
                current_unlock_position=3,
                max_lesson_position=3,
                lesson_count=3,
                completed_lesson_count=0,
                has_active_transition_window=True,
            )
        ]

    async def _fake_list_public_courses(
        *,
        search: str | None,
        limit: int | None,
        group_position: int | None,
    ) -> list[dict[str, object]]:
        assert search is None
        assert limit is None
        assert group_position is None
        return course_rows

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_intro_selection_progress_rows",
        _fake_list_intro_selection_progress_rows,
        raising=True,
    )
    _patch_qualified_teachers(monkeypatch, ["teacher-1"])
    monkeypatch.setattr(
        intro_course_progression_service.courses_service,
        "list_public_courses",
        _fake_list_public_courses,
        raising=True,
    )

    result = await intro_course_progression_service.read_intro_selection_state(
        user_id="user-1"
    )

    assert result == {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": course_rows,
        "blocked_teacher_ids": [],
    }


async def test_read_intro_selection_state_returns_unlocked_with_filtered_intro_catalog(
    monkeypatch,
) -> None:
    course_rows = [
        _course_row(
            course_id=INTRO_COURSE_ID_2,
            required_enrollment_source="intro",
            slug="intro-2",
        ),
        _course_row(
            course_id=PURCHASE_COURSE_ID,
            required_enrollment_source="purchase",
            slug="paid-1",
        ),
    ]

    async def _fake_list_intro_selection_progress_rows(
        *, user_id: str
    ) -> list[dict[str, object]]:
        assert user_id == "user-1"
        return []

    async def _fake_list_public_courses(
        *,
        search: str | None,
        limit: int | None,
        group_position: int | None,
    ) -> list[dict[str, object]]:
        assert search is None
        assert limit is None
        assert group_position is None
        return course_rows

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_intro_selection_progress_rows",
        _fake_list_intro_selection_progress_rows,
        raising=True,
    )
    _patch_qualified_teachers(monkeypatch, ["teacher-1"])
    monkeypatch.setattr(
        intro_course_progression_service.courses_service,
        "list_public_courses",
        _fake_list_public_courses,
        raising=True,
    )

    result = await intro_course_progression_service.read_intro_selection_state(
        user_id="user-1"
    )

    assert result == {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": [course_rows[0]],
        "blocked_teacher_ids": [],
    }


async def test_read_intro_selection_state_excludes_already_enrolled_intro_courses(
    monkeypatch,
) -> None:
    course_rows = [
        _course_row(
            course_id=INTRO_COURSE_ID_1,
            required_enrollment_source="intro",
            slug="intro-1",
        ),
        _course_row(
            course_id=INTRO_COURSE_ID_2,
            required_enrollment_source="intro",
            slug="intro-2",
        ),
    ]

    async def _fake_list_intro_selection_progress_rows(
        *, user_id: str
    ) -> list[dict[str, object]]:
        assert user_id == "user-1"
        return [
            _progress_row(
                enrollment_id="cccccccc-1111-1111-1111-111111111111",
                course_id=INTRO_COURSE_ID_1,
                current_unlock_position=3,
                max_lesson_position=3,
                lesson_count=3,
                completed_lesson_count=3,
                has_active_transition_window=True,
            )
        ]

    async def _fake_list_public_courses(
        *,
        search: str | None,
        limit: int | None,
        group_position: int | None,
    ) -> list[dict[str, object]]:
        assert search is None
        assert limit is None
        assert group_position is None
        return course_rows

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_intro_selection_progress_rows",
        _fake_list_intro_selection_progress_rows,
        raising=True,
    )
    _patch_qualified_teachers(monkeypatch, ["teacher-1"])
    monkeypatch.setattr(
        intro_course_progression_service.courses_service,
        "list_public_courses",
        _fake_list_public_courses,
        raising=True,
    )

    result = await intro_course_progression_service.read_intro_selection_state(
        user_id="user-1"
    )

    assert result == {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": [course_rows[1]],
        "blocked_teacher_ids": [],
    }


async def test_read_intro_selection_state_unlocks_degenerate_intro_with_no_lessons(
    monkeypatch,
) -> None:
    async def _fake_list_intro_selection_progress_rows(
        *, user_id: str
    ) -> list[dict[str, object]]:
        assert user_id == "user-1"
        return [
            _progress_row(
                enrollment_id="dddddddd-1111-1111-1111-111111111111",
                course_id=INTRO_COURSE_ID_1,
                current_unlock_position=0,
                max_lesson_position=0,
                lesson_count=0,
                completed_lesson_count=0,
            )
        ]

    async def _fake_list_public_courses(
        **kwargs,
    ):
        del kwargs
        return []

    monkeypatch.setattr(
        intro_course_progression_service.courses_repo,
        "list_intro_selection_progress_rows",
        _fake_list_intro_selection_progress_rows,
        raising=True,
    )
    _patch_qualified_teachers(monkeypatch, ["teacher-1"])
    monkeypatch.setattr(
        intro_course_progression_service.courses_service,
        "list_public_courses",
        _fake_list_public_courses,
        raising=True,
    )

    result = await intro_course_progression_service.read_intro_selection_state(
        user_id="user-1"
    )

    # An intro enrollment with no lessons at all has nothing left to finish, so
    # after slot 0142 nothing blocks selection. It used to be held by the
    # transition window, which is the rule this PR removed.
    assert result["selection_locked"] is False
    assert result["selection_lock_reason"] is None
