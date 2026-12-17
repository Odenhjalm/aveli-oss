from __future__ import annotations

from datetime import datetime, timezone

from app import schemas


COURSE_ID = "11111111-1111-1111-1111-111111111111"
LESSON_ID = "22222222-2222-2222-2222-222222222222"
COMPLETION_ID = "33333333-3333-3333-3333-333333333333"


def _base_payload() -> dict[str, object]:
    return {
        "schema_version": 1,
        "policy_version": "learner_course_family_progression.v1",
        "source_authority": "learner_course_family_progression",
        "outcome": "blocked",
        "reason_code": "successor_not_owned",
        "source_course_id": COURSE_ID,
        "source_lesson_id": LESSON_ID,
        "source_completion_id": COMPLETION_ID,
        "target_course_id": COURSE_ID,
        "target_lesson_id": None,
        "action": {
            "type": "open_course_entry",
            "route": "/course/successor-course",
            "lesson_id": None,
            "course_id": COURSE_ID,
            "course_slug": "successor-course",
            "course_title": "Successor Course",
            "enabled": True,
            "label_text_id": "learner_course_family_progression.cta.open_course_entry",
        },
        "evidence": {
            "source_course_group_id": None,
            "source_group_position": None,
            "successor_group_position": 1,
            "successor_course_id": COURSE_ID,
            "access_source": None,
            "app_entry_status": "valid",
            "membership_status": None,
            "lesson_access_source": None,
            "drip_status": None,
            "course_renderable": True,
            "lesson_renderable": None,
            "evaluated_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
            "details": {},
        },
        "blocked_reason": {
            "code": "successor_not_owned",
            "message_text_id": (
                "learner_course_family_progression.blocked.successor_not_owned"
            ),
            "retry_after": None,
            "details": {},
        },
    }


def test_open_course_entry_progression_action_validates() -> None:
    response = schemas.LearnerCourseFamilyProgressionOutcome(**_base_payload())

    assert response.action.type == "open_course_entry"
    assert response.action.course_slug == "successor-course"
    assert response.action.course_title == "Successor Course"


def test_open_intro_selection_progression_action_validates() -> None:
    payload = _base_payload()
    payload["outcome"] = "allowed"
    payload["reason_code"] = "intro_selection_available"
    payload["target_course_id"] = None
    payload["action"] = {
        "type": "open_intro_selection",
        "route": "/course-intro-redirect",
        "lesson_id": None,
        "course_id": None,
        "course_slug": None,
        "course_title": None,
        "enabled": True,
        "label_text_id": "learner_course_family_progression.cta.open_intro_selection",
    }
    payload["blocked_reason"] = None

    response = schemas.LearnerCourseFamilyProgressionOutcome(**payload)

    assert response.action.type == "open_intro_selection"
    assert response.action.route == "/course-intro-redirect"
    assert response.action.label_text_id == (
        "learner_course_family_progression.cta.open_intro_selection"
    )


def test_locked_intro_selection_progression_recovery_action_validates() -> None:
    payload = _base_payload()
    payload["reason_code"] = "intro_selection_locked"
    payload["target_course_id"] = None
    payload["action"] = {
        "type": "none",
        "route": None,
        "lesson_id": None,
        "course_id": None,
        "course_slug": None,
        "course_title": None,
        "enabled": False,
        "label_text_id": None,
    }
    payload["recovery_action"] = {
        "type": "open_lesson",
        "route": f"/lesson/{LESSON_ID}",
        "lesson_id": LESSON_ID,
        "course_id": COURSE_ID,
        "course_slug": "intro-1",
        "course_title": None,
        "enabled": True,
        "label": "Fortsätt till öppen lektion",
        "label_text_id": "learner_course_family_progression.cta.open_lesson",
    }
    payload["blocked_reason"] = {
        "code": "intro_selection_locked",
        "message_text_id": (
            "learner_course_family_progression.blocked.intro_selection_locked"
        ),
        "retry_after": None,
        "details": {},
    }

    response = schemas.LearnerCourseFamilyProgressionOutcome(**payload)

    assert response.recovery_action is not None
    assert response.recovery_action.type == "open_lesson"
    assert response.recovery_action.lesson_id is not None
    assert str(response.recovery_action.lesson_id) == LESSON_ID
    assert response.recovery_action.label == "Fortsätt till öppen lektion"
