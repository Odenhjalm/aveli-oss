from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.routes import courses as course_routes


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_A_ID = "33333333-3333-3333-3333-333333333333"
LESSON_B_ID = "44444444-4444-4444-4444-444444444444"
LESSON_DOCUMENT = {
    "schema_version": "lesson_document_v1",
    "blocks": [{"type": "paragraph", "children": [{"text": "Lesson"}]}],
}


def _json_payload(response) -> dict:
    return json.loads(response.body.decode("utf-8"))


def _lesson_view_response(
    *,
    lesson_id: str = LESSON_A_ID,
    course_id: str = COURSE_ID,
    unlocked: bool = True,
) -> course_routes.schemas.LessonViewResponse:
    return course_routes.schemas.LessonViewResponse(
        lesson=course_routes.schemas.LessonViewLesson(
            id=lesson_id,
            course_id=course_id,
            lesson_title="Lesson",
            position=1,
            content_document=LESSON_DOCUMENT if unlocked else None,
        ),
        navigation=course_routes.schemas.LessonViewNavigation(
            previous_lesson_id=None,
            next_lesson_id=None,
        ),
        access=course_routes.schemas.LessonViewAccess(
            has_access=unlocked,
            is_enrolled=unlocked,
            is_in_drip=not unlocked,
            is_premium=True,
            can_enroll=False,
            can_purchase=False,
        ),
        cta=course_routes.schemas.LessonViewCTA(
            type="continue" if unlocked else "blocked",
            label="lesson.cta.continue"
            if unlocked
            else "lesson.cta.unavailable",
            enabled=unlocked,
            reason_code=None if unlocked else "drip",
            reason_text=None,
            action={"type": "continue"} if unlocked else None,
        ),
        pricing=course_routes.schemas.LessonViewPricing(
            price_amount_cents=12000,
            price_currency="sek",
            formatted="120 kr",
        ),
        progression=course_routes.schemas.LessonViewProgression(
            unlocked=unlocked,
            reason="available" if unlocked else "drip",
        ),
        media=[],
        exercises=[],
    )


async def test_successful_learner_lesson_view_records_continue_learning(
    monkeypatch,
) -> None:
    events: list[str] = []
    calls: list[dict[str, str]] = []

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_A_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        events.append("lesson_view_authorized")
        return _lesson_view_response(lesson_id=LESSON_A_ID)

    async def _record_continue_learning(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
    ):
        assert events == ["lesson_view_authorized"]
        events.append("continue_learning_recorded")
        calls.append(
            {
                "user_id": user_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
            }
        )

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    response = await course_routes.lesson_detail(
        LESSON_A_ID,
        {"id": UUID(USER_ID), "role": "learner"},
    )

    assert events == ["lesson_view_authorized", "continue_learning_recorded"]
    assert calls == [
        {
            "user_id": USER_ID,
            "course_id": COURSE_ID,
            "lesson_id": LESSON_A_ID,
        }
    ]
    payload = _json_payload(response)
    assert set(payload) == {
        "lesson",
        "navigation",
        "access",
        "cta",
        "pricing",
        "progression",
        "media",
        "exercises",
        "text_bundles",
    }
    assert "continue_learning" not in payload


async def test_successful_teacher_learner_style_lesson_view_records_continue_learning(
    monkeypatch,
) -> None:
    calls: list[dict[str, str]] = []

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_A_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        return _lesson_view_response(lesson_id=LESSON_A_ID)

    async def _record_continue_learning(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
    ):
        calls.append(
            {
                "user_id": user_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
            }
        )

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    response = await course_routes.lesson_detail(
        LESSON_A_ID,
        {"id": UUID(USER_ID), "role": "teacher"},
    )

    assert calls == [
        {
            "user_id": USER_ID,
            "course_id": COURSE_ID,
            "lesson_id": LESSON_A_ID,
        }
    ]
    payload = _json_payload(response)
    assert payload["access"]["has_access"] is True
    assert payload["progression"]["unlocked"] is True
    assert payload["lesson"]["id"] == LESSON_A_ID


async def test_opening_second_lesson_replaces_current_continue_learning_pointer(
    monkeypatch,
) -> None:
    current_pointer: dict[str, str] = {}

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        return _lesson_view_response(lesson_id=lesson_id)

    async def _record_continue_learning(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
    ):
        current_pointer.clear()
        current_pointer.update(
            {
                "user_id": user_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
            }
        )

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    await course_routes.lesson_detail(
        LESSON_A_ID,
        {"id": UUID(USER_ID), "role": "learner"},
    )
    await course_routes.lesson_detail(
        LESSON_B_ID,
        {"id": UUID(USER_ID), "role": "learner"},
    )

    assert current_pointer == {
        "user_id": USER_ID,
        "course_id": COURSE_ID,
        "lesson_id": LESSON_B_ID,
    }


async def test_locked_lesson_view_does_not_record_continue_learning(
    monkeypatch,
) -> None:
    calls: list[dict[str, str]] = []

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        del lesson_id, user_id, preview, teacher_id
        return _lesson_view_response(unlocked=False)

    async def _record_continue_learning(**kwargs):
        calls.append(dict(kwargs))

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    response = await course_routes.lesson_detail(
        LESSON_A_ID,
        {"id": UUID(USER_ID), "role": "learner"},
    )

    assert calls == []
    payload = _json_payload(response)
    assert payload["access"]["has_access"] is False
    assert payload["progression"]["unlocked"] is False
    assert "content_document" not in payload["lesson"]


async def test_unauthorized_lesson_view_does_not_record_continue_learning(
    monkeypatch,
) -> None:
    calls: list[dict[str, str]] = []

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        del lesson_id, user_id, preview, teacher_id
        raise PermissionError("not authorized")

    async def _record_continue_learning(**kwargs):
        calls.append(dict(kwargs))

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    with pytest.raises(HTTPException) as excinfo:
        await course_routes.lesson_detail(
            LESSON_A_ID,
            {"id": UUID(USER_ID), "role": "learner"},
        )

    assert excinfo.value.status_code == 403
    assert calls == []


async def test_not_found_lesson_view_does_not_record_continue_learning(
    monkeypatch,
) -> None:
    calls: list[dict[str, str]] = []

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        del lesson_id, user_id, preview, teacher_id
        return None

    async def _record_continue_learning(**kwargs):
        calls.append(dict(kwargs))

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    with pytest.raises(HTTPException) as excinfo:
        await course_routes.lesson_detail(
            LESSON_A_ID,
            {"id": UUID(USER_ID), "role": "learner"},
        )

    assert excinfo.value.status_code == 404
    assert calls == []


async def test_preview_lesson_view_does_not_record_continue_learning(
    monkeypatch,
) -> None:
    calls: list[dict[str, str]] = []

    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_A_ID
        assert user_id == USER_ID
        if preview:
            assert teacher_id == USER_ID
        return _lesson_view_response(lesson_id=lesson_id)

    async def _record_continue_learning(**kwargs):
        calls.append(dict(kwargs))

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_continue_learning,
        raising=True,
    )

    await course_routes.lesson_detail(
        LESSON_A_ID,
        {"id": UUID(USER_ID), "role": "teacher"},
        preview=True,
    )

    assert calls == []


def test_studio_routes_do_not_record_continue_learning() -> None:
    studio_route_source = (
        Path(course_routes.__file__).with_name("studio.py").read_text()
    )

    assert "record_successful_lesson_view_open" not in studio_route_source
    assert "learner_continue_learning_state" not in studio_route_source
