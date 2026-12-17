from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app.services import lesson_completion_service


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_ID = "33333333-3333-3333-3333-333333333333"
COMPLETION_ID = "44444444-4444-4444-4444-444444444444"
PROGRESSION_EVALUATED_AT = datetime(2026, 1, 2, 3, 5, 0, tzinfo=timezone.utc)


class _FakeConnection:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    async def __aenter__(self) -> _FakeConnection:
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _FakePool:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def connection(self) -> _FakeConnectionContext:
        return _FakeConnectionContext(self._conn)


def _access_result(*, can_access: bool) -> dict[str, object]:
    return {
        "lesson": {
            "id": LESSON_ID,
            "course_id": COURSE_ID,
            "lesson_title": "Lesson",
            "position": 1,
        },
        "course": {"id": COURSE_ID},
        "enrollment": {"id": "enrollment-1"},
        "required_enrollment_source": "purchase",
        "current_unlock_position": 1,
        "can_access": can_access,
    }


def _completion_row(*, source: str = "manual") -> dict[str, object]:
    return {
        "id": UUID(COMPLETION_ID),
        "user_id": UUID(USER_ID),
        "course_id": UUID(COURSE_ID),
        "lesson_id": UUID(LESSON_ID),
        "completed_at": datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        "completion_source": source,
    }


def _progression_payload(
    *,
    outcome: str = "not_applicable",
    reason_code: str = "source_lesson_not_final",
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "policy_version": "learner_course_family_progression.v1",
        "source_authority": "learner_course_family_progression",
        "outcome": outcome,
        "reason_code": reason_code,
        "source_course_id": COURSE_ID,
        "source_lesson_id": LESSON_ID,
        "source_completion_id": COMPLETION_ID,
        "target_course_id": None,
        "target_lesson_id": None,
        "action": {
            "type": "none",
            "route": None,
            "lesson_id": None,
            "course_id": None,
            "course_slug": None,
            "course_title": None,
            "enabled": False,
            "label_text_id": None,
        },
        "evidence": {
            "source_course_group_id": None,
            "source_group_position": None,
            "successor_group_position": None,
            "successor_course_id": None,
            "access_source": None,
            "app_entry_status": "valid",
            "membership_status": None,
            "lesson_access_source": None,
            "drip_status": None,
            "course_renderable": None,
            "lesson_renderable": None,
            "evaluated_at": PROGRESSION_EVALUATED_AT,
            "details": {"completion_status": "completed"},
        },
        "blocked_reason": None,
    }


@pytest.fixture
def fake_pool(monkeypatch) -> _FakeConnection:
    conn = _FakeConnection()
    monkeypatch.setattr(
        lesson_completion_service,
        "pool",
        _FakePool(conn),
        raising=True,
    )

    async def _fake_progression(**kwargs):
        del kwargs
        return _progression_payload()

    monkeypatch.setattr(
        lesson_completion_service.learner_course_family_progression_service,
        "evaluate_after_completion_safely",
        _fake_progression,
        raising=True,
    )
    return conn


async def test_complete_lesson_returns_not_found_without_repository_calls(
    monkeypatch,
    fake_pool,
) -> None:
    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        return {
            "lesson": None,
            "course": None,
            "enrollment": None,
            "required_enrollment_source": None,
            "current_unlock_position": 0,
            "can_access": False,
        }

    async def _fail_get_lesson_completion(**kwargs):
        del kwargs
        raise AssertionError("repository read must not run when lesson is missing")

    async def _fail_create_lesson_completion(**kwargs):
        del kwargs
        raise AssertionError("repository write must not run when lesson is missing")

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fail_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fail_create_lesson_completion,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {"status": "lesson_not_found", "completion": None}
    assert fake_pool.commits == 0


async def test_complete_lesson_returns_access_denied_without_repository_write(
    monkeypatch,
    fake_pool,
) -> None:
    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        return _access_result(can_access=False)

    async def _fail_get_lesson_completion(**kwargs):
        del kwargs
        raise AssertionError("repository read must not run when access is denied")

    async def _fail_create_lesson_completion(**kwargs):
        del kwargs
        raise AssertionError("repository write must not run when access is denied")

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fail_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fail_create_lesson_completion,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {"status": "access_denied", "completion": None}
    assert fake_pool.commits == 0


async def test_complete_lesson_returns_completed_on_first_success(
    monkeypatch,
    fake_pool,
) -> None:
    created_row = _completion_row(source="manual")
    call_order: list[str] = []

    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        call_order.append("access")
        return _access_result(can_access=True)

    async def _fake_get_lesson_completion(
        *,
        user_id: str,
        lesson_id: str,
        conn,
    ) -> None:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        call_order.append("get")
        return None

    async def _fake_create_lesson_completion(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        completion_source: str,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        assert lesson_id == LESSON_ID
        assert completion_source == "manual"
        assert conn is fake_pool
        call_order.append("create")
        return created_row

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fake_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fake_create_lesson_completion,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {
        "status": "completed",
        "completion": created_row,
        "course_family_progression": _progression_payload(),
    }
    assert call_order == ["access", "get", "create"]
    assert fake_pool.commits == 1


async def test_complete_lesson_invokes_intro_completion_offer_dry_run_hook(
    monkeypatch,
    fake_pool,
) -> None:
    created_row = _completion_row(source="manual")
    captured: dict[str, object] = {}

    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert conn is fake_pool
        return _access_result(can_access=True)

    async def _fake_get_lesson_completion(
        *,
        user_id: str,
        lesson_id: str,
        conn,
    ) -> None:
        assert conn is fake_pool
        return None

    async def _fake_create_lesson_completion(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        completion_source: str,
        conn,
    ) -> dict[str, object]:
        assert conn is fake_pool
        return created_row

    async def _fake_dry_run_hook(**kwargs):
        captured.update(kwargs)
        return None

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fake_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fake_create_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.intro_completion_special_offer_eligibility_service,
        "evaluate_after_lesson_completion_safely",
        _fake_dry_run_hook,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {
        "status": "completed",
        "completion": created_row,
        "course_family_progression": _progression_payload(),
    }
    assert captured["user_id"] == USER_ID
    assert captured["course_id"] == COURSE_ID
    assert captured["lesson_id"] == LESSON_ID
    assert captured["completion"] == created_row
    assert captured["trigger_source"] == "manual_lesson_completion"
    assert captured["conn"] is fake_pool
    assert fake_pool.commits == 1


async def test_complete_lesson_invokes_course_family_progression_authority(
    monkeypatch,
    fake_pool,
) -> None:
    created_row = _completion_row(source="manual")
    captured: dict[str, object] = {}

    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert conn is fake_pool
        return _access_result(can_access=True)

    async def _fake_get_lesson_completion(
        *,
        user_id: str,
        lesson_id: str,
        conn,
    ) -> None:
        assert conn is fake_pool
        return None

    async def _fake_create_lesson_completion(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        completion_source: str,
        conn,
    ) -> dict[str, object]:
        assert conn is fake_pool
        return created_row

    async def _fake_progression(**kwargs):
        captured.update(kwargs)
        return _progression_payload()

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fake_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fake_create_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.learner_course_family_progression_service,
        "evaluate_after_completion_safely",
        _fake_progression,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
        app_entry_validated=True,
    )

    assert result["course_family_progression"] == _progression_payload()
    assert captured["user_id"] == USER_ID
    assert captured["source_course_id"] == COURSE_ID
    assert captured["source_lesson_id"] == LESSON_ID
    assert captured["completion"] == created_row
    assert captured["completion_status"] == "completed"
    assert captured["app_entry_validated"] is True
    assert captured["conn"] is fake_pool


async def test_complete_lesson_commits_when_intro_completion_offer_hook_fails(
    monkeypatch,
    fake_pool,
) -> None:
    created_row = _completion_row(source="manual")

    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert conn is fake_pool
        return _access_result(can_access=True)

    async def _fake_get_lesson_completion(
        *,
        user_id: str,
        lesson_id: str,
        conn,
    ) -> None:
        assert conn is fake_pool
        return None

    async def _fake_create_lesson_completion(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        completion_source: str,
        conn,
    ) -> dict[str, object]:
        assert conn is fake_pool
        return created_row

    async def _failing_dry_run_hook(**kwargs):
        del kwargs
        raise RuntimeError("dry-run failure")

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fake_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fake_create_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.intro_completion_special_offer_eligibility_service,
        "evaluate_after_lesson_completion_safely",
        _failing_dry_run_hook,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {
        "status": "completed",
        "completion": created_row,
        "course_family_progression": _progression_payload(),
    }
    assert fake_pool.commits == 1


async def test_complete_lesson_returns_already_completed_on_preread_duplicate(
    monkeypatch,
    fake_pool,
) -> None:
    existing_row = _completion_row(source="manual")
    call_order: list[str] = []

    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        call_order.append("access")
        return _access_result(can_access=True)

    async def _fake_get_lesson_completion(
        *,
        user_id: str,
        lesson_id: str,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        call_order.append("get")
        return existing_row

    async def _fail_create_lesson_completion(**kwargs):
        del kwargs
        raise AssertionError("repository write must not run when preread finds a row")

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fake_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fail_create_lesson_completion,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {
        "status": "already_completed",
        "completion": existing_row,
        "course_family_progression": _progression_payload(),
    }
    assert call_order == ["access", "get"]
    assert fake_pool.commits == 0


async def test_complete_lesson_returns_already_completed_on_race_duplicate(
    monkeypatch,
    fake_pool,
) -> None:
    existing_row = _completion_row(source="manual")
    call_order: list[str] = []
    get_calls = 0

    async def _fake_read_canonical_lesson_access(
        user_id: str,
        lesson_id: str,
        *,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        call_order.append("access")
        return _access_result(can_access=True)

    async def _fake_get_lesson_completion(
        *,
        user_id: str,
        lesson_id: str,
        conn,
    ) -> dict[str, object] | None:
        nonlocal get_calls
        assert user_id == USER_ID
        assert lesson_id == LESSON_ID
        assert conn is fake_pool
        call_order.append("get")
        get_calls += 1
        if get_calls == 1:
            return None
        return existing_row

    async def _fake_create_lesson_completion(
        *,
        user_id: str,
        course_id: str,
        lesson_id: str,
        completion_source: str,
        conn,
    ) -> dict[str, object]:
        assert user_id == USER_ID
        assert course_id == COURSE_ID
        assert lesson_id == LESSON_ID
        assert completion_source == "manual"
        assert conn is fake_pool
        call_order.append("create")
        raise lesson_completion_service.lesson_completions.LessonCompletionAlreadyExistsError()

    monkeypatch.setattr(
        lesson_completion_service.courses_service,
        "read_canonical_lesson_access",
        _fake_read_canonical_lesson_access,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "get_lesson_completion",
        _fake_get_lesson_completion,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_completion_service.lesson_completions,
        "create_lesson_completion",
        _fake_create_lesson_completion,
        raising=True,
    )

    result = await lesson_completion_service.complete_lesson(
        user_id=USER_ID,
        lesson_id=LESSON_ID,
    )

    assert result == {
        "status": "already_completed",
        "completion": existing_row,
        "course_family_progression": _progression_payload(),
    }
    assert call_order == ["access", "get", "create", "get"]
    assert fake_pool.commits == 0
