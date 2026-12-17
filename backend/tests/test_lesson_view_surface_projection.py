from __future__ import annotations

import inspect
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.services import courses_service


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_ID = "33333333-3333-3333-3333-333333333333"
PREVIOUS_LESSON_ID = "33333333-3333-3333-3333-333333333331"
NEXT_LESSON_ID = "33333333-3333-3333-3333-333333333334"
LESSON_MEDIA_ID = "44444444-4444-4444-4444-444444444444"
ENROLLMENT_ID = "44444444-4444-4444-4444-444444444445"
MEDIA_ID = "55555555-5555-5555-5555-555555555555"
EXERCISE_ID = "66666666-6666-6666-6666-666666666666"
EXERCISE_MEDIA_ID = "77777777-7777-7777-7777-777777777777"
EXERCISE_AUDIO_MEDIA_ID = "88888888-8888-8888-8888-888888888888"
EXERCISE_DOCUMENT_MEDIA_ID = "99999999-9999-9999-9999-999999999999"


@pytest.fixture(autouse=True)
def _stub_completion_evidence(monkeypatch):
    reads: list[tuple[str, str]] = []

    async def fake_completion(*, user_id: str, lesson_id: str):
        reads.append((user_id, lesson_id))
        return None

    monkeypatch.setattr(
        courses_service.lesson_completions_repo,
        "get_lesson_completion",
        fake_completion,
    )
    return reads


@pytest.fixture(autouse=True)
def _stub_identity_lesson_access(monkeypatch):
    async def fake_read_identity_lesson_access(
        user_id: str,
        course_id: str,
        lesson_id: str,
        *,
        conn=None,
    ):
        del user_id, course_id, lesson_id, conn
        return True

    monkeypatch.setattr(
        courses_service,
        "_read_identity_lesson_access",
        fake_read_identity_lesson_access,
        raising=True,
    )


def _lesson_shell(*, position: int = 2) -> dict[str, object]:
    return {
        "id": LESSON_ID,
        "course_id": COURSE_ID,
        "lesson_title": "Lesson View",
        "position": position,
    }


def _navigation() -> dict[str, object]:
    return {
        "lesson_id": LESSON_ID,
        "course_id": COURSE_ID,
        "previous_lesson_id": PREVIOUS_LESSON_ID,
        "next_lesson_id": NEXT_LESSON_ID,
    }


def _premium_pricing() -> dict[str, object]:
    return {
        "course_id": COURSE_ID,
        "price_amount_cents": 12345,
        "price_currency": "sek",
        "sellable": True,
        "required_enrollment_source": "purchase",
        "active_stripe_price_id": "price_123",
    }


def _intro_pricing() -> dict[str, object]:
    return {
        "course_id": COURSE_ID,
        "price_amount_cents": None,
        "price_currency": "sek",
        "sellable": False,
        "required_enrollment_source": "intro",
        "active_stripe_price_id": None,
    }


async def _install_base_repo_fakes(monkeypatch, *, shell: dict[str, object] | None = None):
    lesson_shell = shell or _lesson_shell()

    async def fake_shell(lesson_id: str, *, learner_visible_only: bool = True):
        del learner_visible_only
        assert lesson_id == LESSON_ID
        return lesson_shell

    async def fake_navigation(lesson_id: str):
        assert lesson_id == LESSON_ID
        return _navigation()

    async def fake_course_entry_lessons(
        course_id: str,
        *,
        user_id: str | None = None,
    ):
        assert course_id == COURSE_ID
        assert user_id in {None, USER_ID}
        return [
            {
                **lesson_shell,
                "created_at": "2026-01-01T00:00:00Z",
                "completed_at": None,
                "identity_access_granted": True,
            }
        ]

    async def fake_course_entry_enrollment(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "enrollment_id": ENROLLMENT_ID,
            "granted_at": "2026-01-01T00:00:00Z",
            "current_unlock_position": int(lesson_shell.get("position") or 1),
        }

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_lesson_shell",
        fake_shell,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_navigation",
        fake_navigation,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_course_entry_lessons",
        fake_course_entry_lessons,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_course_entry_enrollment",
        fake_course_entry_enrollment,
        raising=True,
    )

    async def fake_exercise_shells(lesson_id: str):
        assert lesson_id == LESSON_ID
        return []

    async def fake_exercise_content_rows(lesson_id: str):
        assert lesson_id == LESSON_ID
        return []

    async def fake_parent_unlock_offset_days(*, lesson_id: str, course_id: str):
        assert lesson_id == LESSON_ID
        assert course_id == COURSE_ID
        return 0

    async def fake_exercise_media_rows(exercise_id: str):
        assert exercise_id == EXERCISE_ID
        return []

    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_exercises",
        fake_exercise_shells,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_view_exercise_content_rows",
        fake_exercise_content_rows,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_parent_unlock_offset_days",
        fake_parent_unlock_offset_days,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_exercise_media_for_playback",
        fake_exercise_media_rows,
        raising=True,
    )


async def test_lesson_view_returns_none_when_learner_shell_is_hidden(monkeypatch):
    captured: list[bool] = []

    async def fake_shell(lesson_id: str, *, learner_visible_only: bool = True):
        assert lesson_id == LESSON_ID
        captured.append(learner_visible_only)
        return None

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_lesson_shell",
        fake_shell,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is None
    assert captured == [True]


async def test_lesson_view_locked_no_access_omits_content_and_media(
    monkeypatch, _stub_completion_evidence
):
    await _install_base_repo_fakes(monkeypatch)

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": None,
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": False,
        }

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("locked Lesson View must not read protected content/media")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    assert "completion" not in response.model_dump(mode="json")
    assert _stub_completion_evidence == []
    payload = response.model_dump(mode="json", exclude_none=True)
    assert "content_document" not in payload["lesson"]
    assert payload["media"] == []
    assert "lesson_media_id" not in str(payload)
    assert "resolved_url" not in str(payload)
    assert payload["access"] == {
        "has_access": False,
        "is_enrolled": False,
        "is_in_drip": False,
        "is_premium": True,
        "can_enroll": False,
        "can_purchase": True,
    }
    assert payload["cta"]["type"] == "buy"
    assert payload["pricing"]["price_currency"] == "sek"
    assert payload["pricing"]["formatted"] == "123,45 kr"
    assert payload["navigation"]["previous_lesson_id"] == PREVIOUS_LESSON_ID
    assert payload["navigation"]["next_lesson_id"] == NEXT_LESSON_ID
    assert payload["progression"] == {"unlocked": False, "reason": "no_access"}


async def test_lesson_view_locked_parent_projects_safe_exercise_structure(monkeypatch):
    await _install_base_repo_fakes(monkeypatch)

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": None,
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": False,
        }

    async def fake_exercises(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "exercise_title": "Locked exercise",
                "position": 1,
                "unlock_offset_days": 0,
            }
        ]

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("locked Lesson View must not read protected content/media")

    async def fail_exercise_content(*args, **kwargs):
        raise AssertionError("locked exercise projection must not read exercise content")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_exercises",
        fake_exercises,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_view_exercise_content_rows",
        fail_exercise_content,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["exercises"] == [
        {
            "exercise_id": EXERCISE_ID,
            "lesson_id": LESSON_ID,
            "exercise_title": "Locked exercise",
            "position": 1,
            "progression": {
                "unlocked": False,
                "reason": "no_access",
                "is_optional": False,
            },
            "media": [],
        }
    ]
    assert "content_document" not in payload["exercises"][0]
    assert "exercise_media_id" not in str(payload)


async def test_lesson_view_completion_order_blocked_omits_content_and_media(
    monkeypatch,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=2))

    async def fake_completion(*, user_id: str, lesson_id: str):
        assert (user_id, lesson_id) == (USER_ID, LESSON_ID)
        return {"completed_at": datetime(2026, 1, 2, tzinfo=timezone.utc)}

    monkeypatch.setattr(
        courses_service.lesson_completions_repo,
        "get_lesson_completion",
        fake_completion,
    )

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": ENROLLMENT_ID,
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "granted_at": "2026-01-01T00:00:00Z",
                "drip_started_at": datetime.now(timezone.utc),
                "current_unlock_position": 2,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_course_entry_lessons(
        course_id: str,
        *,
        user_id: str | None = None,
    ):
        assert course_id == COURSE_ID
        assert user_id == USER_ID
        return [
            {
                "id": PREVIOUS_LESSON_ID,
                "course_id": COURSE_ID,
                "lesson_title": "Lesson 1",
                "position": 1,
                "created_at": "2026-01-01T00:00:00Z",
                "completed_at": None,
                "identity_access_granted": True,
            },
            {
                **_lesson_shell(position=2),
                "created_at": "2026-01-01T00:00:00Z",
                "completed_at": None,
                "identity_access_granted": True,
            },
        ]

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("completion-order blocked Lesson View must not read content")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_course_entry_lessons",
        fake_course_entry_lessons,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert "content_document" not in payload["lesson"]
    assert payload["media"] == []
    assert payload["progression"] == {
        "unlocked": False,
        "reason": "completion_order_blocked",
    }
    assert payload["cta"]["type"] == "blocked"
    assert payload["cta"]["enabled"] is False
    assert payload["cta"]["reason_code"] == "completion_order_blocked"
    assert payload["completion"] == {
        "completed": True,
        "completed_at": "2026-01-02T00:00:00Z",
    }


@pytest.mark.parametrize("completed_at", [None, datetime(2026, 1, 2, tzinfo=timezone.utc)])
async def test_lesson_view_unlocked_includes_canonical_content_and_media(
    monkeypatch, completed_at
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))

    content_document = {"schema_version": "lesson_document_v1", "blocks": []}
    completion_reads: list[tuple[str, str]] = []

    async def fake_completion(*, user_id: str, lesson_id: str):
        completion_reads.append((user_id, lesson_id))
        return {"completed_at": completed_at} if completed_at is not None else None

    monkeypatch.setattr(
        courses_service.lesson_completions_repo,
        "get_lesson_completion",
        fake_completion,
    )

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": content_document,
            },
            "media": [
                {
                    "id": LESSON_MEDIA_ID,
                    "lesson_id": LESSON_ID,
                    "media_asset_id": MEDIA_ID,
                    "position": 3,
                    "media_type": "video",
                    "display_orientation": "portrait",
                    "state": "ready",
                    "media": {
                        "media_id": MEDIA_ID,
                        "state": "ready",
                        "resolved_url": "https://media.local/video.mp4",
                    },
                }
            ],
        }

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    completion_payload = response.model_dump(mode="json")["completion"]
    assert completion_payload == {
        "completed": completed_at is not None,
        "completed_at": "2026-01-02T00:00:00Z" if completed_at is not None else None,
    }
    reread = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )
    assert reread is not None
    assert reread.model_dump(mode="json")["completion"] == completion_payload
    assert completion_reads == [(USER_ID, LESSON_ID), (USER_ID, LESSON_ID)]
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["lesson"]["content_document"] == content_document
    assert payload["access"]["has_access"] is True
    assert payload["access"]["can_purchase"] is False
    assert payload["progression"] == {"unlocked": True, "reason": "available"}
    assert payload["media"] == [
        {
            "lesson_media_id": LESSON_MEDIA_ID,
            "position": 3,
            "media_type": "video",
            "display_orientation": "portrait",
            "media": {
                "media_id": MEDIA_ID,
                "state": "ready",
                "resolved_url": "https://media.local/video.mp4",
            },
        }
    ]
    assert "media_asset_id" not in str(payload)
    assert "lesson_release" not in payload


async def test_lesson_view_non_preview_learner_records_access_authority_comparison(
    monkeypatch,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))
    comparisons: list[dict[str, object]] = []

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_observe(**kwargs):
        comparisons.append(kwargs)
        return True

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": {
                    "schema_version": "lesson_document_v1",
                    "blocks": [],
                },
            },
            "media": [],
        }

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_observe_lesson_access_authority_comparison",
        fake_observe,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    assert comparisons == [
        {
            "surface": "lesson_view_surface",
            "user_id": USER_ID,
            "course_id": COURSE_ID,
            "lesson_id": LESSON_ID,
            "ordinal_result": True,
            "course_access_can_access": True,
        }
    ]


async def test_lesson_view_uses_identity_when_ordinal_is_locked(monkeypatch):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=2))
    comparisons: list[dict[str, object]] = []
    lesson_document = {"schema_version": "lesson_document_v1", "blocks": []}

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    def fake_record_comparison(**kwargs):
        comparisons.append(kwargs)

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=2),
                "content_document": lesson_document,
            },
            "media": [],
        }

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.lesson_access_authority_observability,
        "record_comparison",
        fake_record_comparison,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["access"]["has_access"] is True
    assert payload["progression"] == {"unlocked": True, "reason": "available"}
    assert payload["lesson"]["content_document"] == lesson_document
    assert comparisons[-1]["surface"] == "lesson_view_surface"
    assert comparisons[-1]["ordinal_result"] is False
    assert comparisons[-1]["identity_result"] is True


async def test_lesson_view_denies_identity_false_when_ordinal_is_unlocked(monkeypatch):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))
    comparisons: list[dict[str, object]] = []

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_read_identity_lesson_access(*args, **kwargs):
        del args, kwargs
        return False

    def fake_record_comparison(**kwargs):
        comparisons.append(kwargs)

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("identity-locked Lesson View must not read protected content")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_read_identity_lesson_access",
        fake_read_identity_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.lesson_access_authority_observability,
        "record_comparison",
        fake_record_comparison,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["access"]["has_access"] is False
    assert payload["progression"] == {"unlocked": False, "reason": "drip"}
    assert "content_document" not in payload["lesson"]
    assert comparisons[-1]["surface"] == "lesson_view_surface"
    assert comparisons[-1]["ordinal_result"] is True
    assert comparisons[-1]["identity_result"] is False


async def test_lesson_view_identity_read_failure_fails_closed(monkeypatch):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))
    errors: list[dict[str, str]] = []

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_read_identity_lesson_access(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("identity read failed")

    def fake_record_comparison_error(**kwargs):
        errors.append(kwargs)

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("identity-error Lesson View must not read protected content")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_read_identity_lesson_access",
        fake_read_identity_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.lesson_access_authority_observability,
        "record_comparison_error",
        fake_record_comparison_error,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["access"]["has_access"] is False
    assert payload["progression"] == {"unlocked": False, "reason": "drip"}
    assert errors == [
        {
            "surface": "lesson_view_surface",
            "reason": "identity_read_failed",
        }
    ]


async def test_lesson_view_unlocked_includes_available_exercise_content_without_media(
    monkeypatch,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))

    lesson_document = {"schema_version": "lesson_document_v1", "blocks": []}
    exercise_document = {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "paragraph",
                "children": [{"text": "Exercise body"}],
            }
        ],
    }

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "drip_started_at": datetime.now(timezone.utc),
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": lesson_document,
            },
            "media": [],
        }

    async def fake_exercise_content_rows(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "exercise_title": "Unlocked exercise",
                "position": 1,
                "unlock_offset_days": 0,
                "content_document": exercise_document,
            }
        ]

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_view_exercise_content_rows",
        fake_exercise_content_rows,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["lesson"]["content_document"] == lesson_document
    assert payload["exercises"] == [
        {
            "exercise_id": EXERCISE_ID,
            "lesson_id": LESSON_ID,
            "exercise_title": "Unlocked exercise",
            "position": 1,
            "progression": {
                "unlocked": True,
                "reason": "available",
                "is_optional": False,
            },
            "content_document": exercise_document,
            "media": [],
        }
    ]
    assert "exercise_media_id" not in str(payload)
    assert "media_asset_id" not in str(payload)


async def test_lesson_view_exercise_optionality_is_enrollment_relative(
    monkeypatch,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))

    lesson_document = {"schema_version": "lesson_document_v1", "blocks": []}
    exercise_document = {"schema_version": "lesson_document_v1", "blocks": []}
    exercise_created_at = "2026-01-03T00:00:00Z"
    enrollment_granted_at = "2026-01-02T00:00:00Z"

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "granted_at": enrollment_granted_at,
                "drip_started_at": datetime.now(timezone.utc),
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": lesson_document,
            },
            "media": [],
        }

    async def fake_exercise_content_rows(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "exercise_title": "Additive exercise",
                "position": 1,
                "created_at": exercise_created_at,
                "unlock_offset_days": 0,
                "content_document": exercise_document,
            }
        ]

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_view_exercise_content_rows",
        fake_exercise_content_rows,
        raising=True,
    )

    existing_learner_response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert existing_learner_response is not None
    existing_payload = existing_learner_response.model_dump(mode="json")
    assert existing_payload["exercises"][0]["progression"]["is_optional"] is True

    enrollment_granted_at = "2026-01-04T00:00:00Z"
    future_learner_response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert future_learner_response is not None
    future_payload = future_learner_response.model_dump(mode="json")
    assert future_payload["exercises"][0]["progression"]["is_optional"] is False


async def test_lesson_view_unlocked_includes_governed_exercise_media_without_asset_leak(
    monkeypatch,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))

    lesson_document = {"schema_version": "lesson_document_v1", "blocks": []}
    exercise_document = {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "media",
                "media_type": "image",
                "exercise_media_id": EXERCISE_MEDIA_ID,
            }
        ],
    }

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "drip_started_at": datetime.now(timezone.utc),
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": lesson_document,
            },
            "media": [],
        }

    async def fake_exercise_content_rows(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "exercise_title": "Exercise with media",
                "position": 1,
                "unlock_offset_days": 0,
                "content_document": exercise_document,
            }
        ]

    async def fake_exercise_media_rows(exercise_id: str):
        assert exercise_id == EXERCISE_ID
        return [
            {
                "exercise_media_id": EXERCISE_MEDIA_ID,
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "position": 1,
                "media_asset_id": MEDIA_ID,
                "asset_exercise_id": EXERCISE_ID,
                "purpose": "lesson_exercise_media",
                "media_type": "image",
                "state": "ready",
                "playback_object_path": "media-assets/image.jpg",
                "playback_format": "jpg",
            },
            {
                "exercise_media_id": EXERCISE_AUDIO_MEDIA_ID,
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "position": 2,
                "media_asset_id": "55555555-5555-5555-5555-555555555556",
                "asset_exercise_id": EXERCISE_ID,
                "purpose": "lesson_exercise_media",
                "media_type": "audio",
                "state": "processing",
                "playback_object_path": None,
                "playback_format": None,
            },
            {
                "exercise_media_id": EXERCISE_DOCUMENT_MEDIA_ID,
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "position": 3,
                "media_asset_id": "55555555-5555-5555-5555-555555555557",
                "asset_exercise_id": EXERCISE_ID,
                "purpose": "lesson_exercise_media",
                "media_type": "document",
                "state": "ready",
                "playback_object_path": "media-assets/document.pdf",
                "playback_format": "pdf",
            },
        ]

    class FakeStorage:
        async def get_presigned_url(self, path: str, **kwargs):
            del kwargs
            return courses_service.storage_service.PresignedUrl(
                url=f"https://media.local/{path}",
                expires_in=60,
                headers={},
            )

    async def fail_runtime_media(*args, **kwargs):
        raise AssertionError("exercise media resolver must not use runtime_media")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_view_exercise_content_rows",
        fake_exercise_content_rows,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_exercise_media_for_playback",
        fake_exercise_media_rows,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.storage_service,
        "get_storage_service",
        lambda bucket: FakeStorage(),
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_runtime_media",
        fail_runtime_media,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        fail_runtime_media,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    exercise = payload["exercises"][0]
    assert exercise["media"] == [
        {
            "exercise_media_id": EXERCISE_MEDIA_ID,
            "position": 1,
            "media_type": "image",
            "media": {
                "media_id": EXERCISE_MEDIA_ID,
                "state": "ready",
                "resolved_url": "https://media.local/media-assets/image.jpg",
            },
        },
        {
            "exercise_media_id": EXERCISE_AUDIO_MEDIA_ID,
            "position": 2,
            "media_type": "audio",
            "media": {
                "media_id": EXERCISE_AUDIO_MEDIA_ID,
                "state": "processing",
            },
        },
        {
            "exercise_media_id": EXERCISE_DOCUMENT_MEDIA_ID,
            "position": 3,
            "media_type": "document",
            "media": {
                "media_id": EXERCISE_DOCUMENT_MEDIA_ID,
                "state": "ready",
                "resolved_url": "https://media.local/media-assets/document.pdf",
            },
        },
    ]
    assert "lesson_media_id" not in str(exercise["media"])
    assert "media_asset_id" not in str(payload)


async def test_exercise_media_resolver_rejects_cross_course_scope(monkeypatch):
    async def fake_media_by_id(exercise_media_id: str):
        assert exercise_media_id == EXERCISE_MEDIA_ID
        return {
            "exercise_media_id": EXERCISE_MEDIA_ID,
            "exercise_id": EXERCISE_ID,
            "lesson_id": LESSON_ID,
            "course_id": "22222222-2222-2222-2222-222222222223",
            "position": 1,
            "media_asset_id": MEDIA_ID,
            "asset_exercise_id": EXERCISE_ID,
            "purpose": "lesson_exercise_media",
            "media_type": "image",
            "state": "ready",
            "playback_object_path": "media-assets/image.jpg",
            "playback_format": "jpg",
        }

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_exercise_media_by_id_for_playback",
        fake_media_by_id,
        raising=True,
    )

    with pytest.raises(HTTPException) as exc_info:
        await courses_service.resolve_exercise_media(
            EXERCISE_MEDIA_ID,
            {
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "unlocked": True,
            },
        )

    assert exc_info.value.status_code == 503


def test_exercise_media_resolver_does_not_reference_runtime_media() -> None:
    resolver_source = inspect.getsource(courses_service.resolve_exercise_media)
    assert "runtime_media" not in resolver_source
    helper_source = inspect.getsource(courses_service._resolve_exercise_media_row)
    assert "runtime_media" not in helper_source


async def test_lesson_view_exercise_drip_locks_future_offset_content(monkeypatch):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))

    lesson_document = {"schema_version": "lesson_document_v1", "blocks": []}
    hidden_exercise_document = {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "paragraph",
                "children": [{"text": "Future exercise body"}],
            }
        ],
    }

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "purchase",
                "drip_started_at": datetime.now(timezone.utc),
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "purchase",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": lesson_document,
            },
            "media": [],
        }

    async def fake_exercise_content_rows(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "exercise_id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "course_id": COURSE_ID,
                "exercise_title": "Future exercise",
                "position": 1,
                "unlock_offset_days": 999999,
                "content_document": hidden_exercise_document,
            }
        ]

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_view_exercise_content_rows",
        fake_exercise_content_rows,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["exercises"] == [
        {
            "exercise_id": EXERCISE_ID,
            "lesson_id": LESSON_ID,
            "exercise_title": "Future exercise",
            "position": 1,
            "progression": {
                "unlocked": False,
                "reason": "exercise_drip",
                "is_optional": False,
            },
            "media": [],
        }
    ]
    assert "Future exercise body" not in str(payload)


async def test_lesson_view_drip_lock_does_not_read_protected_content(monkeypatch):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=2))

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _intro_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": "enrollment-1",
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "intro",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "intro",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_read_identity_lesson_access(*args, **kwargs):
        del args, kwargs
        return False

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("drip-locked Lesson View must not read protected content/media")

    async def fake_exercises(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "id": EXERCISE_ID,
                "lesson_id": LESSON_ID,
                "exercise_title": "Parent-locked exercise",
                "position": 1,
                "unlock_offset_days": 0,
            }
        ]

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_read_identity_lesson_access",
        fake_read_identity_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_lesson_exercises",
        fake_exercises,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json", exclude_none=True)
    assert "content_document" not in payload["lesson"]
    assert payload["media"] == []
    assert payload["access"]["is_in_drip"] is True
    assert payload["access"]["can_enroll"] is False
    assert payload["progression"] == {"unlocked": False, "reason": "drip"}
    assert payload["exercises"][0]["progression"] == {
        "unlocked": False,
        "reason": "parent_locked",
        "is_optional": False,
    }
    assert payload["cta"]["type"] == "blocked"


async def test_lesson_view_drip_locked_requested_lesson_emits_lesson_release(
    monkeypatch,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=2))
    unlock_at = datetime(2026, 1, 4, 9, 45, tzinfo=timezone.utc)

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _intro_pricing()

    async def fake_access(user_id: str, course_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        return {
            "course": {"id": COURSE_ID},
            "enrollment": {
                "id": ENROLLMENT_ID,
                "user_id": USER_ID,
                "course_id": COURSE_ID,
                "source": "intro",
                "current_unlock_position": 1,
            },
            "required_enrollment_source": "intro",
            "selection_locked": False,
            "can_access": True,
        }

    async def fake_read_identity_lesson_access(*args, **kwargs):
        del args, kwargs
        return False

    async def fake_lesson_release(*, user_id: str, course_id: str, lesson_id: str):
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        assert lesson_id == LESSON_ID
        return {
            "course_id": COURSE_ID,
            "enrollment_id": ENROLLMENT_ID,
            "lesson_id": LESSON_ID,
            "lesson_title": "Lesson View",
            "lesson_position": 2,
            "identity_access_granted": False,
            "lesson_release_unlock_at": unlock_at,
        }

    async def fail_protected_content(*args, **kwargs):
        raise AssertionError("drip-locked Lesson View must not read protected content")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fake_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_read_identity_lesson_access",
        fake_read_identity_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_course_access_lesson_release",
        fake_lesson_release,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fail_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert response is not None
    payload = response.model_dump(mode="json")
    release = payload["lesson_release"]
    assert release["projection_version"] == "course_access_lesson_release_v1"
    assert release["source_authority"] == "course_access"
    assert release["source_id"] == (
        f"course_access:lesson_release:{ENROLLMENT_ID}:{LESSON_ID}"
    )
    assert release["course_id"] == COURSE_ID
    assert release["enrollment_id"] == ENROLLMENT_ID
    assert release["lesson_id"] == LESSON_ID
    assert release["lesson_position"] == 2
    assert release["lesson_title"] == "Lesson View"
    assert release["state"] == "locked_by_drip"
    assert release["reason_code"] == "drip_locked"
    assert release["unlock_at"] == "2026-01-04T09:45:00Z"
    assert release["display_unlock_at"] == "2026-01-04T05:30:00Z"
    assert release["message_text_id"] == "course_lesson.lesson_release.drip_locked"
    assert release["message_args"] == {"display_unlock_at": "2026-01-04T05:30:00Z"}
    assert release["message"] == "Den här lektionen öppnas den 4 januari klockan 05:30."
    assert release["action"] == {"type": "none", "enabled": False, "target": None}
    assert payload["access"]["has_access"] is False
    assert payload["progression"] == {"unlocked": False, "reason": "drip"}
    for forbidden in ("drip_mode", "unlock_offset_days", "drip_interval_days"):
        assert forbidden not in str(release)


async def test_lesson_view_preview_uses_teacher_authorization_without_enrollment_claim(
    monkeypatch,
    _stub_completion_evidence,
):
    await _install_base_repo_fakes(monkeypatch, shell=_lesson_shell(position=1))

    content_document = {"schema_version": "lesson_document_v1", "blocks": []}

    async def fake_pricing(course_id: str):
        assert course_id == COURSE_ID
        return _premium_pricing()

    async def fake_is_course_owner(user_id: str, course_id: str):
        assert user_id == TEACHER_ID
        assert course_id == COURSE_ID
        return True

    async def fail_course_access(*args, **kwargs):
        raise AssertionError("preview must not claim learner enrollment access")

    async def fail_access_authority_comparison(*args, **kwargs):
        raise AssertionError("preview must not compare learner identity access")

    async def fake_protected_content(lesson_id: str, *, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == TEACHER_ID
        return {
            "lesson": {
                **_lesson_shell(position=1),
                "content_document": content_document,
            },
            "media": [],
        }

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_view_course_pricing",
        fake_pricing,
        raising=True,
    )
    monkeypatch.setattr(courses_service, "is_course_owner", fake_is_course_owner, raising=True)
    monkeypatch.setattr(
        courses_service,
        "read_canonical_course_access",
        fail_course_access,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_observe_lesson_access_authority_comparison",
        fail_access_authority_comparison,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "read_protected_lesson_content_surface",
        fake_protected_content,
        raising=True,
    )

    response = await courses_service.read_lesson_view_surface(
        LESSON_ID,
        preview=True,
        teacher_id=TEACHER_ID,
    )

    assert response is not None
    assert "completion" not in response.model_dump(mode="json")
    assert _stub_completion_evidence == []
    payload = response.model_dump(mode="json", exclude_none=True)
    assert payload["lesson"]["content_document"] == content_document
    assert payload["access"]["has_access"] is True
    assert payload["access"]["is_enrolled"] is False
    assert payload["access"]["can_purchase"] is False
    assert payload["progression"] == {"unlocked": True, "reason": "available"}


def test_lesson_view_projection_does_not_use_group_position_for_runtime_authority():
    source = inspect.getsource(courses_service.read_lesson_view_surface)
    source += inspect.getsource(courses_service._lesson_view_access_projection)

    assert "group_position" not in source


@pytest.mark.parametrize(
    "completed,completed_at",
    [(True, None), (False, datetime(2026, 1, 2, tzinfo=timezone.utc))],
)
def test_lesson_completion_projection_rejects_contradictory_evidence(
    completed, completed_at
):
    with pytest.raises(ValueError, match="matching timestamp evidence"):
        courses_service.schemas.LessonViewCompletion(
            completed=completed,
            completed_at=completed_at,
        )
