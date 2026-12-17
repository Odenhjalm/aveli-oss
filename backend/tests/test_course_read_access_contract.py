from __future__ import annotations

import pytest

from app.repositories import courses as courses_repo


pytestmark = pytest.mark.anyio("asyncio")


class _FakeCursor:
    def __init__(self) -> None:
        self.executed: list[tuple[str, tuple[object, ...]]] = []

    async def execute(
        self,
        query: str,
        params: tuple[object, ...] | list[object] | None = None,
    ) -> None:
        normalized_query = " ".join(query.split())
        self.executed.append((normalized_query, tuple(params or ())))

    async def fetchone(self) -> dict[str, object] | None:
        return {"exists": 1}

    async def fetchall(self) -> list[dict[str, object]]:
        return []


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    async def __aenter__(self) -> "_FakeConnection":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    def cursor(self, *args, **kwargs):
        del args, kwargs
        return _FakeCursorContext(self._cursor)


class _FakeCursorContext:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    async def __aenter__(self) -> _FakeCursor:
        return self._cursor

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakePool:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    def connection(self) -> _FakeConnection:
        return _FakeConnection(self._cursor)


async def test_is_course_owner_uses_canonical_teacher_id(monkeypatch):
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    result = await courses_repo.is_course_owner("course-1", "teacher-1")

    assert result is True
    assert len(cursor.executed) == 1
    query, params = cursor.executed[0]
    assert "c.teacher_id = %s::uuid" in query
    assert "created_by" not in query
    assert "group_position" not in query
    assert params == ("course-1", "teacher-1")


async def test_public_discovery_query_only_exposes_actionable_courses(monkeypatch):
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    await courses_repo.list_public_course_discovery()

    assert len(cursor.executed) == 1
    query, params = cursor.executed[0]
    assert "c.content_ready is true" in query
    assert "c.sellable is true" in query
    assert "c.sellable is false" in query
    assert "coalesce(c.price_amount_cents, 0) <= 0" in query
    assert "c.teacher_id" in query
    assert "p.display_name" in query
    assert "jsonb_build_object( 'id', cf.id::text, 'name', cf.name ) as family" in query
    assert "join app.course_families as cf on cf.id = cds.course_group_id" in query
    assert "left join app.profiles as p on p.user_id = c.teacher_id" in query
    assert "order by cds.slug asc" in query
    assert "'intro'::app.course_enrollment_source then 0" not in query
    assert params == ()


async def test_public_discovery_catalog_order_places_intro_before_purchase(
    monkeypatch,
):
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    await courses_repo.list_public_course_discovery(order_mode="catalog")

    assert len(cursor.executed) == 1
    query, params = cursor.executed[0]
    assert (
        "when cds.required_enrollment_source = "
        "'intro'::app.course_enrollment_source and exists"
    ) in query
    assert (
        "when cds.required_enrollment_source = "
        "'intro'::app.course_enrollment_source then 1"
    ) in query
    assert (
        "when cds.required_enrollment_source = "
        "'purchase'::app.course_enrollment_source then 2"
    ) in query
    assert "else 3 end asc" in query
    assert "cds.slug asc" in query
    assert "cds.id asc" in query
    assert params == ()


async def test_public_discovery_catalog_order_lifts_intro_with_premium_family(
    monkeypatch,
):
    """Rank an introductory course first when its family has a publicly discoverable premium course."""
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    await courses_repo.list_public_course_discovery(order_mode="catalog")

    query, _ = cursor.executed[0]
    assert "from app.courses as premium_sibling" in query
    assert "premium_sibling.course_group_id = cds.course_group_id" in query
    assert (
        "premium_sibling.required_enrollment_source = "
        "'purchase'::app.course_enrollment_source"
    ) in query
    assert "premium_sibling.visibility = 'public'::app.course_visibility" in query
    assert "premium_sibling.content_ready is true" in query
    assert "coalesce(premium_sibling.price_amount_cents, 0) <= 0" in query


async def test_public_discovery_catalog_order_rotates_between_teachers(
    monkeypatch,
):
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    await courses_repo.list_public_course_discovery(order_mode="catalog")

    query, _ = cursor.executed[0]
    partition = query.split("row_number() over ( partition by ", 1)[1]
    partition = partition.split(" order by ", 1)[0]
    assert partition.startswith("case when cds.required_enrollment_source")
    assert partition.rstrip().endswith(", c.teacher_id")
    assert (
        "row_number() over ( partition by" in query
        and ") asc, cds.slug asc, cds.id asc" in query
    )


async def test_public_discovery_slug_order_keeps_no_ranking(monkeypatch):
    """Preserve the unranked list when searching by slug."""
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    await courses_repo.list_public_course_discovery(order_mode="slug")

    query, _ = cursor.executed[0]
    assert query.rstrip().endswith("order by cds.slug asc")
    assert "row_number() over" not in query
    assert "premium_sibling" not in query


async def test_public_course_detail_query_only_exposes_actionable_courses(monkeypatch):
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor), raising=True)

    await courses_repo.get_public_course_detail_rows(course_id="course-1")

    assert len(cursor.executed) == 1
    query, params = cursor.executed[0]
    assert "c.content_ready is true" in query
    assert "c.sellable is true" in query
    assert "c.sellable is false" in query
    assert "coalesce(c.price_amount_cents, 0) <= 0" in query
    assert "c.teacher_id" in query
    assert "p.display_name" in query
    assert "jsonb_build_object( 'id', cf.id::text, 'name', cf.name ) as family" in query
    assert "join app.course_families as cf on cf.id = cd.course_group_id" in query
    assert "left join app.profiles as p on p.user_id = c.teacher_id" in query
    assert params == ("course-1",)
