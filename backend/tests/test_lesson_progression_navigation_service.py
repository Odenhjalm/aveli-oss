from __future__ import annotations

from app.services import lesson_progression_navigation_service as service


COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_1_ID = "33333333-3333-3333-3333-333333333331"
LESSON_2_ID = "33333333-3333-3333-3333-333333333332"
LESSON_3_ID = "33333333-3333-3333-3333-333333333333"


def _lesson(
    lesson_id: str,
    *,
    position: int,
    completed: bool = False,
    identity_access_granted: bool = True,
    created_at: str = "2026-01-01T00:00:00Z",
) -> dict[str, object]:
    return {
        "id": lesson_id,
        "course_id": COURSE_ID,
        "lesson_title": f"Lesson {position}",
        "position": position,
        "created_at": created_at,
        "completed_at": "2026-01-02T00:00:00Z" if completed else None,
        "identity_access_granted": identity_access_granted,
    }


def _enrollment() -> dict[str, object]:
    return {
        "enrollment_id": "44444444-4444-4444-4444-444444444444",
        "granted_at": "2026-01-01T00:00:00Z",
        "current_unlock_position": 3,
    }


def test_navigation_state_selects_earliest_incomplete_and_blocks_later_required():
    state = service.build_navigation_state_from_lessons(
        course_id=COURSE_ID,
        lessons=[
            _lesson(LESSON_1_ID, position=1),
            _lesson(LESSON_2_ID, position=2),
            _lesson(LESSON_3_ID, position=3),
        ],
        enrollment=_enrollment(),
        target_lesson_id=LESSON_2_ID,
    )

    assert state.policy_version == service.POLICY_VERSION
    assert state.required_lesson_count == 3
    assert state.completed_required_lesson_count == 0
    assert state.missing_required_count == 3
    assert state.earliest_incomplete_lesson is not None
    assert state.earliest_incomplete_lesson["lesson_id"] == LESSON_1_ID
    assert state.recovery_lesson == state.earliest_incomplete_lesson
    assert state.progression_safe_target_ids == frozenset({LESSON_1_ID})
    assert state.target_progression_safe is False
    assert state.reason_code == "completion_order_blocked"


def test_navigation_state_allows_next_required_after_previous_completion():
    state = service.build_navigation_state_from_lessons(
        course_id=COURSE_ID,
        lessons=[
            _lesson(LESSON_1_ID, position=1, completed=True),
            _lesson(LESSON_2_ID, position=2),
            _lesson(LESSON_3_ID, position=3),
        ],
        enrollment=_enrollment(),
        target_lesson_id=LESSON_2_ID,
    )

    assert state.state == "in_progress"
    assert state.earliest_incomplete_lesson is not None
    assert state.earliest_incomplete_lesson["lesson_id"] == LESSON_2_ID
    assert state.progression_safe_target_ids == frozenset(
        {LESSON_1_ID, LESSON_2_ID}
    )
    assert state.target_progression_safe is True
    assert state.reason_code is None


def test_optional_lesson_does_not_become_required_recovery_target():
    state = service.build_navigation_state_from_lessons(
        course_id=COURSE_ID,
        lessons=[
            _lesson(LESSON_1_ID, position=1, completed=True),
            _lesson(
                LESSON_2_ID,
                position=2,
                created_at="2026-01-03T00:00:00Z",
            ),
            _lesson(LESSON_3_ID, position=3),
        ],
        enrollment=_enrollment(),
        target_lesson_id=LESSON_2_ID,
    )

    assert state.earliest_incomplete_lesson is not None
    assert state.earliest_incomplete_lesson["lesson_id"] == LESSON_3_ID
    assert LESSON_2_ID in state.progression_safe_target_ids
    assert state.target_progression_safe is True


def _premium_enrollment() -> dict[str, object]:
    enrollment = _enrollment()
    enrollment["required_enrollment_source"] = "purchase"
    return enrollment


def test_premium_course_opens_every_granted_lesson_at_once():
    state = service.build_navigation_state_from_lessons(
        course_id=COURSE_ID,
        lessons=[
            _lesson(LESSON_1_ID, position=1),
            _lesson(LESSON_2_ID, position=2),
            _lesson(LESSON_3_ID, position=3),
        ],
        enrollment=_premium_enrollment(),
        target_lesson_id=LESSON_3_ID,
    )

    assert state.progression_safe_target_ids == frozenset(
        {LESSON_1_ID, LESSON_2_ID, LESSON_3_ID}
    )
    assert state.target_progression_safe is True
    assert state.reason_code is None
    assert state.state == "in_progress"
    # The recommendation is unchanged: the first incomplete lesson is still the
    # one the learner is pointed at, it is simply no longer the only one open.
    assert state.earliest_incomplete_lesson is not None
    assert state.earliest_incomplete_lesson["lesson_id"] == LESSON_1_ID


def test_premium_course_still_respects_ungranted_lesson_access():
    state = service.build_navigation_state_from_lessons(
        course_id=COURSE_ID,
        lessons=[
            _lesson(LESSON_1_ID, position=1),
            _lesson(LESSON_2_ID, position=2, identity_access_granted=False),
            _lesson(LESSON_3_ID, position=3),
        ],
        enrollment=_premium_enrollment(),
        target_lesson_id=LESSON_2_ID,
    )

    assert state.progression_safe_target_ids == frozenset(
        {LESSON_1_ID, LESSON_3_ID}
    )
    assert state.target_progression_safe is False
    assert state.reason_code == "completion_order_blocked"


def test_intro_course_keeps_completion_order_rule():
    enrollment = _enrollment()
    enrollment["required_enrollment_source"] = "intro"
    state = service.build_navigation_state_from_lessons(
        course_id=COURSE_ID,
        lessons=[
            _lesson(LESSON_1_ID, position=1),
            _lesson(LESSON_2_ID, position=2),
            _lesson(LESSON_3_ID, position=3),
        ],
        enrollment=enrollment,
        target_lesson_id=LESSON_2_ID,
    )

    assert state.progression_safe_target_ids == frozenset({LESSON_1_ID})
    assert state.target_progression_safe is False
    assert state.reason_code == "completion_order_blocked"
