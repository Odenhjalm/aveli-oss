from __future__ import annotations

import inspect

import pytest

from app import models
from app.routes import landing as landing_routes

pytestmark = pytest.mark.anyio("asyncio")


def _uuid(seed: int) -> str:
    return f"00000000-0000-0000-0000-{seed:012d}"


def _course_row(
    index: int,
    *,
    required_enrollment_source: str = "intro",
    title: str | None = None,
    enrollable: bool | None = None,
) -> dict[str, object]:
    source = required_enrollment_source
    return {
        "id": _uuid(index),
        "slug": f"{source}-course-{index:02d}",
        "title": title or f"{source.title()} Course {index:02d}",
        "teacher": {
            "user_id": _uuid(index + 1000),
            "display_name": f"Teacher {index:02d}",
        },
        "family": {
            "id": _uuid(index + 2000),
            "name": f"Family {index:02d}",
        },
        "course_group_id": _uuid(index + 2000),
        "group_position": index,
        "cover_media_id": None,
        "cover": None,
        "price_amount_cents": None if source == "intro" else 9900,
        "drip_enabled": False,
        "drip_interval_days": None,
        "required_enrollment_source": source,
        "enrollable": (source == "intro") if enrollable is None else enrollable,
        "purchasable": source == "purchase",
        "description": f"Description {index:02d}",
    }


async def test_models_list_intro_courses_uses_direct_required_source_filter(
    monkeypatch,
):
    captured: dict[str, object] = {}
    expected_rows = [
        _course_row(1, required_enrollment_source="intro", enrollable=False),
    ]

    async def fake_list_public_courses(**kwargs):
        captured.update(kwargs)
        return expected_rows

    monkeypatch.setattr(
        models.courses_service,
        "list_public_courses",
        fake_list_public_courses,
        raising=True,
    )

    rows = await models.list_intro_courses()

    assert rows == expected_rows
    assert captured["limit"] is None
    assert captured["required_enrollment_source"] == "intro"

    source = inspect.getsource(models.list_intro_courses)
    assert "required_enrollment_source" in source
    assert '"intro"' in source
    assert "enrollable" not in source
    assert "[:limit]" not in source


async def test_intro_route_default_is_uncapped(monkeypatch):
    async def fake_list_intro_courses(limit=None):
        assert limit is None
        return [_course_row(index) for index in range(1, 8)]

    monkeypatch.setattr(
        landing_routes.models,
        "list_intro_courses",
        fake_list_intro_courses,
        raising=True,
    )

    response = await landing_routes.intro_courses()

    assert len(response.items) == 7


async def test_intro_route_explicit_limit_is_forwarded(monkeypatch):
    captured: dict[str, int | None] = {}

    async def fake_list_intro_courses(limit=None):
        captured["limit"] = limit
        rows = [_course_row(index) for index in range(1, 8)]
        return rows[:limit] if limit is not None else rows

    monkeypatch.setattr(
        landing_routes.models,
        "list_intro_courses",
        fake_list_intro_courses,
        raising=True,
    )

    response = await landing_routes.intro_courses(limit=5)

    assert captured["limit"] == 5
    assert len(response.items) == 5


async def test_popular_route_and_model_default_remain_unchanged(monkeypatch):
    signature = inspect.signature(models.list_popular_courses)
    assert signature.parameters["limit"].default == 6

    async def fake_list_popular_courses():
        return [_course_row(1, required_enrollment_source="purchase")]

    monkeypatch.setattr(
        landing_routes.models,
        "list_popular_courses",
        fake_list_popular_courses,
        raising=True,
    )

    response = await landing_routes.popular_courses()

    assert len(response.items) == 1
    assert response.items[0].required_enrollment_source == "purchase"
