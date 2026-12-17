from __future__ import annotations

import inspect
import json
from datetime import datetime, timezone

import pytest

from app.routes.courses import _cta_text_response
from app.services import courses_service


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
OTHER_COURSE_ID = "22222222-2222-2222-2222-222222222223"
LESSON_1_ID = "33333333-3333-3333-3333-333333333331"
LESSON_2_ID = "33333333-3333-3333-3333-333333333332"
LESSON_3_ID = "33333333-3333-3333-3333-333333333333"


def _course_base(
    *,
    required_enrollment_source: str = "intro",
    sellable: bool = False,
    price_amount_cents: int | None = None,
    price_currency: str = "sek",
    active_stripe_price_id: str | None = None,
) -> dict[str, object]:
    return {
        "id": COURSE_ID,
        "slug": "course-entry",
        "title": "Course Entry",
        "required_enrollment_source": required_enrollment_source,
        "sellable": sellable,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "active_stripe_price_id": active_stripe_price_id,
        "content_ready": True,
        "visibility": "public",
        "cover_media_id": None,
        "description": "Backend-authored course description.",
    }


def _lessons() -> list[dict[str, object]]:
    return [
        {"id": LESSON_1_ID, "lesson_title": "Lesson 1", "position": 1},
        {"id": LESSON_2_ID, "lesson_title": "Lesson 2", "position": 2},
        {"id": LESSON_3_ID, "lesson_title": "Lesson 3", "position": 3},
    ]


def _enrollment(
    *,
    current_unlock_position: int = 1,
    granted_at: str = "2026-01-01T00:00:00Z",
) -> dict[str, object]:
    return {
        "enrollment_exists": True,
        "enrollment_id": "44444444-4444-4444-4444-444444444444",
        "granted_at": granted_at,
        "drip_started_at": "2026-01-01T00:00:00Z",
        "current_unlock_position": current_unlock_position,
    }


def _lessons_with_default_identity_access(
    lessons: list[dict[str, object]],
    enrollment: dict[str, object] | None,
) -> list[dict[str, object]]:
    if enrollment is None:
        current_unlock_position = 0
    else:
        current_unlock_position = int(enrollment.get("current_unlock_position") or 0)
    projected: list[dict[str, object]] = []
    for lesson in lessons:
        if "identity_access_granted" in lesson:
            projected.append(lesson)
            continue
        position = int(lesson.get("position") or 0)
        projected.append(
            {
                **lesson,
                "identity_access_granted": bool(
                    enrollment is not None
                    and position >= 1
                    and position <= current_unlock_position
                ),
            }
        )
    return projected


async def _install_entry_fakes(
    monkeypatch,
    *,
    course: dict[str, object] | None = None,
    lessons: list[dict[str, object]] | None = None,
    enrollment: dict[str, object] | None = None,
    intro_drip_state: dict[str, object] | None = None,
    resolved_cover: dict[str, object] | None = None,
) -> None:
    async def fake_get_course_entry_view_base(course_id_or_slug: str):
        assert course_id_or_slug == "course-entry"
        return course or _course_base()

    async def fake_list_course_entry_lessons(
        course_id: str,
        *,
        user_id: str | None = None,
    ):
        assert course_id == COURSE_ID
        if user_id is not None:
            assert user_id == USER_ID
        return _lessons_with_default_identity_access(
            lessons or _lessons(),
            enrollment,
        )

    async def fake_get_course_entry_enrollment(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return enrollment

    async def fake_get_active_intro_drip_state(user_id: str):
        assert user_id == USER_ID
        return intro_drip_state or {
            "is_in_any_intro_drip": False,
            "active_course_id": None,
        }

    async def fake_resolve_course_cover(**kwargs: object):
        if resolved_cover is not None:
            assert kwargs["course_id"] == COURSE_ID
        return resolved_cover

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_course_entry_view_base",
        fake_get_course_entry_view_base,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_course_entry_lessons",
        fake_list_course_entry_lessons,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_course_entry_enrollment",
        fake_get_course_entry_enrollment,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_active_intro_drip_state",
        fake_get_active_intro_drip_state,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "resolve_course_cover",
        fake_resolve_course_cover,
        raising=True,
    )


async def test_intro_course_enroll_cta_enabled_without_active_intro_drip(monkeypatch):
    await _install_entry_fakes(monkeypatch)

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["access"]["can_enroll"] is True
    assert payload["access"]["can_purchase"] is False
    assert response.cta.authentication is None
    assert payload["cta"]["type"] == "enroll"
    assert payload["cta"]["enabled"] is True
    assert response.cta.secondary is None


async def test_course_entry_view_returns_none_for_draft_course(monkeypatch):
    await _install_entry_fakes(
        monkeypatch,
        course={**_course_base(), "visibility": "draft"},
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is None


async def test_intro_course_blocked_when_another_intro_drip_is_active(monkeypatch):
    await _install_entry_fakes(
        monkeypatch,
        intro_drip_state={
            "is_in_any_intro_drip": True,
            "active_course_id": OTHER_COURSE_ID,
        },
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    assert response.access.is_in_any_intro_drip is True
    assert response.access.can_enroll is False
    assert response.cta.type == "blocked"
    assert response.cta.enabled is False
    assert response.cta.reason_code == "active_intro_drip"
    assert response.cta.secondary is None


@pytest.mark.parametrize(
    ("selection_available_at", "expected_reason_text"),
    [
        (
            datetime(2026, 10, 4, 22, 0, tzinfo=timezone.utc),
            "Du går redan Stilla morgnar. Du kan välja en ny introduktionskurs "
            "när du har gått klart den, senast den 5 oktober.",
        ),
        (
            datetime(2026, 11, 2, 23, 0, tzinfo=timezone.utc),
            "Du går redan Stilla morgnar. Du kan välja en ny introduktionskurs "
            "när du har gått klart den, senast den 3 november.",
        ),
        # Leave the date unset until the last lesson unlocks.
        (
            None,
            "Du går redan Stilla morgnar. Du kan välja en ny introduktionskurs "
            "när du har gått klart den.",
        ),
    ],
)
async def test_blocked_intro_course_says_which_course_and_when(
    monkeypatch,
    selection_available_at,
    expected_reason_text,
):
    """Explain why the action is unavailable beside the disabled button."""
    await _install_entry_fakes(
        monkeypatch,
        intro_drip_state={
            "is_in_any_intro_drip": True,
            "active_course_id": OTHER_COURSE_ID,
            "active_course_title": "Stilla morgnar",
            "selection_available_at": selection_available_at,
        },
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    assert response.cta.type == "blocked"
    assert response.cta.reason_code == "active_intro_drip"
    assert response.cta.reason_text == expected_reason_text


async def test_blocked_intro_course_without_the_course_title_keeps_no_reason_text(
    monkeypatch,
):
    await _install_entry_fakes(
        monkeypatch,
        intro_drip_state={
            "is_in_any_intro_drip": True,
            "active_course_id": OTHER_COURSE_ID,
            "selection_available_at": datetime(2026, 10, 4, 22, 0, tzinfo=timezone.utc),
        },
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    assert response.cta.type == "blocked"
    assert response.cta.reason_text is None


async def test_own_active_intro_course_gets_no_blocked_reason(monkeypatch):
    """Apply the restriction only to other courses, preserving the learner's active course."""
    await _install_entry_fakes(
        monkeypatch,
        enrollment=_enrollment(current_unlock_position=1),
        intro_drip_state={
            "is_in_any_intro_drip": True,
            "active_course_id": COURSE_ID,
            "active_course_title": "Course Entry",
            "selection_available_at": None,
        },
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    assert response.cta.type != "blocked"
    assert response.cta.reason_text is None


async def test_premium_course_buy_cta_with_valid_pricing(monkeypatch):
    await _install_entry_fakes(
        monkeypatch,
        course=_course_base(
            required_enrollment_source="purchase",
            sellable=True,
            price_amount_cents=12345,
            price_currency="sek",
            active_stripe_price_id="price_test",
        ),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    assert response.access.can_purchase is True
    assert response.cta.type == "buy"
    assert response.cta.enabled is True
    assert response.pricing is not None
    assert response.pricing.price_amount_cents == 12345
    assert response.pricing.price_currency == "sek"
    assert response.pricing.formatted_price == "123,45 kr"
    assert response.course.formatted_price == "123,45 kr"


def test_course_entry_projection_does_not_use_group_position():
    sources = "\n".join(
        inspect.getsource(obj)
        for obj in (
            courses_service.read_course_entry_view_surface,
            courses_service._course_entry_access_projection,
            courses_service._course_entry_cta_projection,
            courses_service._course_entry_sellable_course,
        )
    )

    assert "group_position" not in sources


async def test_gateway_response_contains_no_lesson_content_or_media_fields(
    monkeypatch,
):
    async def fail_lesson_view(*_: object, **__: object):
        raise AssertionError("entry-view projection must not read lesson runtime")

    monkeypatch.setattr(
        courses_service,
        "read_lesson_view_surface",
        fail_lesson_view,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_lesson_view,
        raising=True,
    )
    await _install_entry_fakes(
        monkeypatch,
        enrollment=_enrollment(current_unlock_position=2),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    text = str(payload)
    assert "content_document" not in text
    assert "content_markdown" not in text
    assert "lesson_media_id" not in text
    assert "media_id" not in text
    assert "resolved_url" not in text


async def test_next_recommended_lesson_is_derived_backend_side(monkeypatch):
    await _install_entry_fakes(
        monkeypatch,
        enrollment=_enrollment(current_unlock_position=2),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"user_id": USER_ID},
    )

    assert response is not None
    assert response.next_recommended_lesson is not None
    assert str(response.next_recommended_lesson.id) == LESSON_1_ID
    assert response.cta.type == "continue"
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_1_ID}
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    assert lesson_payloads[0]["progression"]["is_next_recommended"] is True
    assert lesson_payloads[0]["progression"]["state"] == "current"
    assert lesson_payloads[1]["progression"]["state"] == "upcoming"
    assert lesson_payloads[1]["availability"]["state"] == "locked"
    assert lesson_payloads[1]["availability"]["can_open"] is False
    assert (
        lesson_payloads[1]["availability"]["reason_code"]
        == "completion_order_blocked"
    )
    assert lesson_payloads[2]["availability"]["state"] == "locked"
    assert lesson_payloads[2]["progression"]["state"] == "upcoming"


async def test_enrolled_unlocked_incomplete_lesson_gets_continue_cta(monkeypatch):
    completed_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    lessons = _lessons()
    lessons[0] = {
        **lessons[0],
        "completed_at": completed_at,
    }
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(current_unlock_position=2),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"id": USER_ID},
    )

    assert response is not None
    assert response.next_recommended_lesson is not None
    assert str(response.next_recommended_lesson.id) == LESSON_2_ID
    assert response.cta.type == "continue"
    assert response.cta.label == "course.cta.continue"
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_2_ID}


async def test_enrolled_completed_accessible_lessons_continue_to_latest_accessible(
    monkeypatch,
):
    lessons = _lessons()
    lessons[0] = {
        **lessons[0],
        "completed_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
    }
    lessons[1] = {
        **lessons[1],
        "completed_at": datetime(2026, 1, 3, tzinfo=timezone.utc),
    }
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(current_unlock_position=2),
        intro_drip_state={
            "is_in_any_intro_drip": True,
            "active_course_id": COURSE_ID,
        },
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"id": USER_ID},
    )

    assert response is not None
    assert response.access.is_enrolled is True
    assert response.access.is_in_drip is True
    assert response.next_recommended_lesson is None
    assert response.cta.type == "continue"
    assert response.cta.enabled is True
    assert response.cta.label == "course.cta.continue"
    assert response.cta.reason_code is None
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_2_ID}
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    assert lesson_payloads[0]["availability"]["can_open"] is True
    assert lesson_payloads[0]["progression"]["state"] == "completed"
    assert lesson_payloads[1]["availability"]["can_open"] is True
    assert lesson_payloads[1]["progression"]["state"] == "completed"
    assert lesson_payloads[2]["availability"]["can_open"] is False
    assert lesson_payloads[2]["availability"]["reason_code"] == "drip"


async def test_course_entry_summary_reuses_cover_continue_lesson_and_cta_authority(
    monkeypatch,
):
    lessons = _lessons()
    lessons[0] = {
        **lessons[0],
        "completed_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
    }
    await _install_entry_fakes(
        monkeypatch,
        course={**_course_base(), "cover_media_id": "55555555-5555-5555-5555-555555555555"},
        lessons=lessons,
        enrollment=_enrollment(current_unlock_position=2),
        resolved_cover={"resolved_url": "https://cdn.example/course-cover.jpg"},
    )

    summary = await courses_service.read_course_entry_summary(
        "course-entry",
        USER_ID,
    )

    assert summary is not None
    payload = summary.model_dump(mode="json")
    assert payload == {
        "cover": {
            "url": "https://cdn.example/course-cover.jpg",
            "alt": "Course Entry cover",
        },
        "lesson_title": "Lesson 2",
        "lesson_label": "Steg 1",
        "cta": {
            "type": "open_course_entry",
            "label": "Fortsätt",
            "enabled": True,
            "reason_code": None,
            "reason_text": None,
            "action": {
                "type": "open_course_entry",
                "route": "/course/course-entry",
                "course_id": COURSE_ID,
                "course_slug": "course-entry",
            },
        },
    }
    payload_text = str(payload).lower()
    for forbidden in (
        "lesson_id",
        "lesson_position",
        "progression",
        "completion",
        "media_id",
        "lesson_content",
        "lesson_media",
        "provider",
        "storage",
    ):
        assert forbidden not in payload_text


async def test_course_entry_summary_intro_label_is_backend_owned(monkeypatch):
    await _install_entry_fakes(
        monkeypatch,
        enrollment=_enrollment(current_unlock_position=1),
    )

    summary = await courses_service.read_course_entry_summary(
        "course-entry",
        USER_ID,
    )

    assert summary is not None
    assert summary.lesson_title == "Lesson 1"
    assert summary.lesson_label == "Introduktion"


async def test_course_entry_summary_fails_closed_without_continue_lesson(monkeypatch):
    await _install_entry_fakes(monkeypatch)

    summary = await courses_service.read_course_entry_summary(
        "course-entry",
        USER_ID,
    )

    assert summary is None


@pytest.mark.parametrize(
    ("course", "intent", "text_id"),
    [
        (_course_base(), "enroll", "course.cta.enroll"),
        (
            _course_base(required_enrollment_source="purchase", sellable=True,
                         price_amount_cents=99000, active_stripe_price_id="price_test"),
            "purchase",
            "course.cta.buy",
        ),
        (_course_base(required_enrollment_source="purchase"), None, None),
        (
            _course_base(required_enrollment_source="purchase", sellable=True,
                         price_amount_cents=99000),
            None,
            None,
        ),
    ],
)
async def test_anonymous_course_entry_public_cta_remains_auth_required(
    monkeypatch, course, intent, text_id,
):
    await _install_entry_fakes(monkeypatch, course=course)

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        None,
    )

    assert response is not None
    assert response.access.is_enrolled is False
    assert response.cta.type == "unavailable"
    assert response.cta.enabled is False
    assert response.cta.reason_code == "auth_required"
    assert response.cta.label == "course.cta.unavailable"
    wire = json.loads(_cta_text_response(response).body)
    if intent:
        assert wire["cta"]["authentication"] == {"intent": intent, "text_id": text_id}
        assert wire["text_bundles"][0]["texts"][text_id] in {"Börja kursen", "Köp kursen"}
    else:
        assert "authentication" not in wire["cta"]
    assert not response.access.can_enroll
    assert not response.access.can_purchase
    assert all(not lesson.availability.can_open for lesson in response.lessons)
    assert response.cta.action is None
    assert response.cta.secondary is None


async def test_enrolled_without_accessible_lessons_does_not_get_continue_cta(
    monkeypatch,
):
    await _install_entry_fakes(
        monkeypatch,
        enrollment=_enrollment(current_unlock_position=0),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"id": USER_ID},
    )

    assert response is not None
    assert response.access.is_enrolled is True
    assert response.next_recommended_lesson is None
    assert response.cta.type == "unavailable"
    assert response.cta.reason_code == "classification_unavailable"
    assert response.cta.action is None
    assert all(not lesson.availability.can_open for lesson in response.lessons)


async def test_course_entry_drip_locked_lesson_includes_lesson_release(monkeypatch):
    unlock_at = datetime(2026, 1, 6, 10, 15, tzinfo=timezone.utc)
    lessons = _lessons()
    lessons[1] = {
        **lessons[1],
        "lesson_release_unlock_at": unlock_at,
    }
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(current_unlock_position=1),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"user_id": USER_ID},
    )

    assert response is not None
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    availability = lesson_payloads[1]["availability"]
    assert availability["state"] == "locked"
    assert availability["can_open"] is False
    assert availability["next_unlock_at"] is None
    release = availability["lesson_release"]
    assert release["projection_version"] == "course_access_lesson_release_v1"
    assert release["source_authority"] == "course_access"
    assert release["source_id"] == (
        f"course_access:lesson_release:"
        f"{_enrollment()['enrollment_id']}:{LESSON_2_ID}"
    )
    assert release["course_id"] == COURSE_ID
    assert release["enrollment_id"] == _enrollment()["enrollment_id"]
    assert release["lesson_id"] == LESSON_2_ID
    assert release["lesson_position"] == 2
    assert release["lesson_title"] == "Lesson 2"
    assert release["state"] == "locked_by_drip"
    assert release["reason_code"] == "drip_locked"
    assert release["unlock_at"] == "2026-01-06T10:15:00Z"
    assert release["display_unlock_at"] == "2026-01-06T05:30:00Z"
    assert release["message_text_id"] == "course_lesson.lesson_release.drip_locked"
    assert release["message_args"] == {"display_unlock_at": "2026-01-06T05:30:00Z"}
    assert release["message"] == "Den här lektionen öppnas den 6 januari klockan 05:30."
    assert release["action"] == {"type": "none", "enabled": False, "target": None}
    for forbidden in ("drip_mode", "unlock_offset_days", "drip_interval_days"):
        assert forbidden not in str(release)


async def test_unlocked_prior_lesson_requires_completion_evidence_for_completed_state(
    monkeypatch,
):
    completed_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    lessons = _lessons()
    lessons[0] = {
        **lessons[0],
        "completed_at": completed_at,
    }
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(current_unlock_position=2),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"user_id": USER_ID},
    )

    assert response is not None
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    assert lesson_payloads[0]["progression"]["state"] == "completed"
    assert lesson_payloads[0]["progression"]["completed_at"] == ("2026-01-02T00:00:00Z")
    assert lesson_payloads[1]["progression"]["state"] == "current"


async def test_course_entry_identity_grant_opens_lesson_beyond_ordinal_cursor(
    monkeypatch,
):
    lessons = _lessons()
    lessons[0] = {**lessons[0], "identity_access_granted": False}
    lessons[1] = {**lessons[1], "identity_access_granted": True}
    lessons[2] = {**lessons[2], "identity_access_granted": False}
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(current_unlock_position=1),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"user_id": USER_ID},
    )

    assert response is not None
    assert response.next_recommended_lesson is not None
    assert str(response.next_recommended_lesson.id) == LESSON_2_ID
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    assert lesson_payloads[0]["availability"] == {
        "state": "locked",
        "can_open": False,
        "reason_code": "drip",
        "reason_text": None,
        "next_unlock_at": None,
    }
    assert lesson_payloads[1]["availability"]["state"] == "unlocked"
    assert lesson_payloads[1]["availability"]["can_open"] is True
    assert lesson_payloads[1]["progression"]["state"] == "current"
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_2_ID}


async def test_existing_learner_optional_additive_lesson_is_not_progression_next(
    monkeypatch,
):
    lessons = [
        {
            "id": LESSON_1_ID,
            "lesson_title": "Lesson 1",
            "position": 1,
            "created_at": "2026-01-01T00:00:00Z",
        },
        {
            "id": LESSON_2_ID,
            "lesson_title": "Lesson 2",
            "position": 2,
            "created_at": "2026-01-01T00:00:00Z",
        },
        {
            "id": LESSON_3_ID,
            "lesson_title": "Optional Enrichment",
            "position": 3,
            "created_at": "2026-01-03T00:00:00Z",
        },
    ]
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(
            current_unlock_position=3,
            granted_at="2026-01-02T00:00:00Z",
        ),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"id": USER_ID},
    )

    assert response is not None
    assert response.next_recommended_lesson is not None
    assert str(response.next_recommended_lesson.id) == LESSON_1_ID
    assert response.cta.secondary is None
    assert response.access.is_in_drip is False
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_1_ID}
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    optional = lesson_payloads[2]["progression"]
    assert optional["is_optional"] is True
    assert optional["is_next_recommended"] is False
    assert optional["state"] == "available"
    assert optional["completed_at"] is None
    assert lesson_payloads[2]["availability"] == {
        "state": "unlocked",
        "can_open": True,
        "reason_code": None,
        "reason_text": None,
        "next_unlock_at": None,
    }


@pytest.mark.parametrize("end_cause", ["opened_final_lesson", "final_unlock_timeout"])
@pytest.mark.parametrize("origin", ["explicit", "reach_only"])
async def test_ended_intro_reuses_next_required_lesson_and_keeps_selector(
    monkeypatch, end_cause, origin,
):
    lessons = [
        {
            **_lessons()[0],
            "created_at": "2025-12-01T00:00:00Z",
            "completed_at": "2026-01-02T00:00:00Z",
        },
        {**_lessons()[1], "created_at": "2025-12-01T00:00:00Z"},
        {**_lessons()[2], "created_at": "2026-02-01T00:00:00Z"},
    ]
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment={**_enrollment(current_unlock_position=3), "enrollment_origin": origin},
        intro_drip_state={
            "is_in_any_intro_drip": True,
            "active_course_id": OTHER_COURSE_ID,
        },
    )

    async def ended(user_id, course_id):
        assert (user_id, course_id) == (USER_ID, COURSE_ID)
        return {
            "ended_at": datetime(2026, 2, 10, tzinfo=timezone.utc),
            "end_cause": end_cause,
        }

    response = await courses_service.read_course_entry_view_surface(
        "course-entry", USER_ID, intro_end_state_reader=ended,
    )

    assert response is not None
    assert response.course_end.cause == end_cause
    assert response.access.is_in_any_intro_drip is True
    assert response.cta.type == "continue"
    assert response.cta.label == "course.cta.continue"
    assert response.cta.enabled is True
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_2_ID}
    assert response.cta.secondary.model_dump(mode="json") == {
        "text_id": "course.cta.ended",
        "enabled": True,
        "action": {"type": "open_intro_selection"},
    }
    assert response.lessons[2].progression.is_optional is True
    assert response.lessons[2].progression.is_next_recommended is False


async def test_ended_intro_with_every_required_lesson_complete_keeps_openable_target(
    monkeypatch,
):
    await _install_entry_fakes(
        monkeypatch,
        lessons=[
            {**lesson, "completed_at": "2026-01-02T00:00:00Z"}
            for lesson in _lessons()
        ],
        enrollment=_enrollment(current_unlock_position=3),
    )

    async def ended(user_id, course_id):
        return {
            "ended_at": datetime(2026, 2, 10, tzinfo=timezone.utc),
            "end_cause": "opened_final_lesson",
        }

    response = await courses_service.read_course_entry_view_surface(
        "course-entry", USER_ID, intro_end_state_reader=ended,
    )

    assert response is not None
    assert response.next_recommended_lesson is None
    assert response.cta.action == {"type": "lesson", "lesson_id": LESSON_3_ID}
    assert response.cta.secondary is not None
    assert response.lessons[-1].availability.can_open is True


async def test_future_learner_receives_appended_lesson_as_current_path(
    monkeypatch,
):
    lessons = [
        {
            "id": LESSON_1_ID,
            "lesson_title": "Lesson 1",
            "position": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "completed_at": "2026-01-04T00:00:00Z",
        },
        {
            "id": LESSON_2_ID,
            "lesson_title": "Lesson 2",
            "position": 2,
            "created_at": "2026-01-01T00:00:00Z",
            "completed_at": "2026-01-04T00:00:00Z",
        },
        {
            "id": LESSON_3_ID,
            "lesson_title": "Lesson 3",
            "position": 3,
            "created_at": "2026-01-03T00:00:00Z",
        },
    ]
    await _install_entry_fakes(
        monkeypatch,
        lessons=lessons,
        enrollment=_enrollment(
            current_unlock_position=3,
            granted_at="2026-01-04T00:00:00Z",
        ),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"id": USER_ID},
    )

    assert response is not None
    assert response.next_recommended_lesson is not None
    assert str(response.next_recommended_lesson.id) == LESSON_3_ID
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    future_progression = lesson_payloads[2]["progression"]
    assert future_progression["is_optional"] is False
    assert future_progression["is_next_recommended"] is True
    assert future_progression["state"] == "current"


async def test_locked_lesson_availability_reason_text_fails_closed(monkeypatch):
    await _install_entry_fakes(monkeypatch, enrollment=None)

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    first_availability = response.lessons[0].availability
    assert first_availability.state == "locked"
    assert first_availability.reason_code == "not_enrolled"
    assert first_availability.reason_text is None

    await _install_entry_fakes(
        monkeypatch,
        enrollment=_enrollment(current_unlock_position=1),
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        USER_ID,
    )

    assert response is not None
    locked_availability = response.lessons[1].availability
    assert locked_availability.state == "locked"
    assert locked_availability.reason_code == "drip"
    assert locked_availability.reason_text is None


def test_lesson_availability_projection_has_no_english_reason_fallback_source():
    source = inspect.getsource(courses_service._course_entry_lesson_projections)

    assert "Enrollment is required." not in source
    assert "This lesson is not unlocked yet." not in source
    assert "Available later" not in source


def test_course_entry_completion_projection_does_not_depend_on_exercise_rows():
    source = inspect.getsource(courses_service._course_entry_lesson_projections)

    assert "lesson_exercise" not in source
    assert "completed_at" in source


async def test_premium_course_entry_opens_every_granted_lesson(monkeypatch):
    """A bought or granted premium course is open in full, not lesson by lesson."""
    enrollment = _enrollment(current_unlock_position=3)
    enrollment["required_enrollment_source"] = "purchase"
    await _install_entry_fakes(
        monkeypatch,
        course=_course_base(
            required_enrollment_source="purchase",
            sellable=True,
            price_amount_cents=49900,
            active_stripe_price_id="price_premium",
        ),
        enrollment=enrollment,
    )

    response = await courses_service.read_course_entry_view_surface(
        "course-entry",
        {"user_id": USER_ID},
    )

    assert response is not None
    lesson_payloads = response.model_dump(mode="json")["lessons"]
    assert [lesson["availability"]["state"] for lesson in lesson_payloads] == [
        "unlocked",
        "unlocked",
        "unlocked",
    ]
    assert all(
        lesson["availability"]["can_open"] is True for lesson in lesson_payloads
    )
    assert all(
        lesson["availability"]["reason_code"] is None for lesson in lesson_payloads
    )
    # The first lesson is still the recommended one; the rest are merely open.
    assert response.next_recommended_lesson is not None
    assert str(response.next_recommended_lesson.id) == LESSON_1_ID
    assert response.cta.secondary is None
