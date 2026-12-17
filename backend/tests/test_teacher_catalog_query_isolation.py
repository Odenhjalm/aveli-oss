from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from app.repositories import courses as courses_repo
from app.repositories import special_offers as special_offers_repo

pytestmark = pytest.mark.anyio("asyncio")


class _CapturingCursor:
    def __init__(self, *, fetchone_rows=None, fetchall_rows=None) -> None:
        self.executions: list[tuple[str, object]] = []
        self._fetchone_rows = list(fetchone_rows or [])
        self._fetchall_rows = list(fetchall_rows or [])

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def execute(self, query: str, params: object = ()) -> None:
        self.executions.append((query, params))

    async def fetchone(self):
        if self._fetchone_rows:
            return self._fetchone_rows.pop(0)
        return None

    async def fetchall(self):
        if self._fetchall_rows:
            return self._fetchall_rows.pop(0)
        return []


class _FakeConnection:
    def __init__(self, cursor: _CapturingCursor) -> None:
        self.cursor_instance = cursor

    def cursor(self, **_kwargs: Any) -> _CapturingCursor:
        return self.cursor_instance


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, exc_type, exc, tb):
        return None


class _FakePool:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def connection(self):
        return _FakeConnectionContext(self._conn)


def _uuid(value: int) -> UUID:
    return UUID(int=value)


async def test_public_course_discovery_query_filters_by_teacher(monkeypatch):
    teacher_id = str(_uuid(900))
    cursor = _CapturingCursor(fetchall_rows=[[]])
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakePool(_FakeConnection(cursor)),
    )

    await courses_repo.list_public_course_discovery(
        teacher_id=teacher_id,
        order_mode="catalog",
    )

    query, params = cursor.executions[-1]
    assert "c.teacher_id = %s::uuid" in query
    assert params == [teacher_id]


async def test_special_offer_course_preview_query_requires_offer_teacher_courses():
    teacher_id = str(_uuid(900))
    offer_id = str(_uuid(100))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await special_offers_repo.list_special_offer_discovery_course_previews(
        _FakeConnection(cursor),
        [offer_id],
        teacher_id=teacher_id,
    )

    query, params = cursor.executions[-1]
    assert "JOIN app.special_offers AS so" in query
    assert "c.teacher_id = so.teacher_id" in query
    assert "so.teacher_id = %s::uuid" in query
    assert "cpc.description" in query
    assert "lesson_count" in query
    assert "exercise_count" in query
    assert "lesson_title" not in query
    assert "exercise_title" not in query
    assert "content_document" not in query
    assert "content_markdown" not in query
    assert "playback_object_path" not in query
    assert "content_hash" not in query
    assert " AS lesson_id" not in query
    assert " AS exercise_id" not in query
    assert params == [[offer_id], teacher_id]


async def test_special_offer_discovery_candidate_query_filters_by_teacher():
    teacher_id = str(_uuid(900))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await special_offers_repo.list_special_offer_discovery_candidates(
        _FakeConnection(cursor),
        limit=3,
        teacher_id=teacher_id,
    )

    query, params = cursor.executions[-1]
    assert "r.teacher_id = %s::uuid" in query
    assert params == [teacher_id, 3]


async def test_teacher_current_offer_query_prefers_active_sellable_current_offer():
    teacher_id = str(_uuid(900))
    active_offer_id = str(_uuid(100))
    cursor = _CapturingCursor(fetchall_rows=[[{"id": active_offer_id}]])

    result = await special_offers_repo.list_teacher_special_offer_ids(
        _FakeConnection(cursor),
        teacher_id=teacher_id,
        limit=1,
    )

    query, params = cursor.executions[-1]
    assert result == [active_offer_id]
    assert "so.teacher_id = %s::uuid" in query
    assert "so.lifecycle_status <> 'archived'" in query
    assert "so.lifecycle_status = 'active'" in query
    assert "so.sellable IS TRUE" in query
    assert "so.prepared_state_hash = so.state_hash" in query
    assert query.index("so.lifecycle_status = 'active'") < query.index(
        "so.updated_at DESC"
    )
    assert params == (teacher_id, 1)


async def test_special_offer_lesson_overview_query_requires_offer_teacher_courses():
    teacher_id = str(_uuid(900))
    offer_id = str(_uuid(100))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await special_offers_repo.list_special_offer_package_lesson_overview(
        _FakeConnection(cursor),
        offer_id,
        teacher_id=teacher_id,
    )

    query, params = cursor.executions[-1]
    assert "JOIN app.special_offers AS so" in query
    assert "c.teacher_id = so.teacher_id" in query
    assert "so.teacher_id = %s::uuid" in query
    assert params == [offer_id, teacher_id]


async def test_special_offer_package_structure_query_requires_offer_teacher_courses():
    teacher_id = str(_uuid(900))
    offer_id = str(_uuid(100))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await special_offers_repo.list_special_offer_package_structure(
        _FakeConnection(cursor),
        offer_id,
        teacher_id=teacher_id,
        include_titles=True,
    )

    query, params = cursor.executions[-1]
    assert "JOIN app.special_offers AS so" in query
    assert "c.teacher_id = so.teacher_id" in query
    assert "so.teacher_id = %s::uuid" in query
    assert "l.lesson_title AS lesson_label_source" in query
    assert "e.exercise_title AS exercise_label_source" in query
    assert " AS lesson_id" not in query
    assert " AS exercise_id" not in query
    fingerprint = (
        "md5(jsonb_build_array( l.lesson_title, lc.content_document, lc.content_markdown )::text)"
        " AS preview_source_hash"
    )
    assert fingerprint in " ".join(query.split())
    assert query.count("content_document") == query.count("content_markdown") == 1
    assert "playback_object_path" not in query
    assert params == [offer_id, teacher_id]


async def test_special_offer_read_model_courses_match_offer_teacher():
    teacher_id = str(_uuid(900))
    offer_id = str(_uuid(100))
    cursor = _CapturingCursor(
        fetchone_rows=[
            {
                "id": offer_id,
                "teacher_id": teacher_id,
                "price_amount_cents": 49000,
                "price_currency": "sek",
                "product_title": "Teacher package",
                "product_description": "Description",
                "product_tagline": None,
                "state_hash": "state-hash",
                "prepared_state_hash": None,
                "prepared_at": None,
                "stripe_product_id": None,
                "active_stripe_price_id": None,
                "sellable": False,
                "lifecycle_status": "draft",
                "created_at": None,
                "updated_at": None,
            },
        ],
        fetchall_rows=[[]],
    )

    aggregate = await special_offers_repo.get_special_offer_with_courses(
        _FakeConnection(cursor),
        offer_id,
    )

    query, params = cursor.executions[-1]
    assert aggregate["teacher_id"] == teacher_id
    assert "JOIN app.courses AS c" in query
    assert "c.teacher_id = %s::uuid" in query
    assert params == (teacher_id, offer_id)
