from __future__ import annotations

from pathlib import Path

import pytest

from app import permissions
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import gathering_audience_options_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
COURSE_FAMILY_ID = "44444444-4444-4444-4444-444444444444"


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


class _StubConn:
    pass


class _StubConnectionContext:
    async def __aenter__(self) -> _StubConn:
        return _StubConn()

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _StubPool:
    def connection(self):
        return _StubConnectionContext()


def _stub_option_coverage(monkeypatch) -> None:
    """Keep option coverage off the database for this projection test."""

    async def fake_family_classroom_ids(**kwargs):  # noqa: ANN003
        return ["77777777-7777-7777-7777-777777777777"]

    async def fake_group_classroom_ids(**kwargs):  # noqa: ANN003
        return ["77777777-7777-7777-7777-777777777777"]

    async def fake_learner_count(**kwargs):  # noqa: ANN003
        return 2

    monkeypatch.setattr(gathering_audience_options_service, "pool", _StubPool())
    monkeypatch.setattr(
        gathering_audience_options_service.gathering_audience_expansion,
        "course_family_classroom_ids",
        fake_family_classroom_ids,
    )
    monkeypatch.setattr(
        gathering_audience_options_service.gathering_audience_expansion,
        "group_classroom_ids",
        fake_group_classroom_ids,
    )
    monkeypatch.setattr(
        gathering_audience_options_service.gathering_audience_expansion,
        "learner_count_for_classrooms",
        fake_learner_count,
    )


def _override_teacher(user_id: str = TEACHER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


async def test_audience_options_are_definition_only_and_dynamic(monkeypatch) -> None:
    async def fake_get_classroom_by_id(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return {
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_FAMILY_ID,
            "lifecycle_status": "active",
        }

    async def fake_get_course_family(course_group_id: str):
        assert course_group_id == COURSE_FAMILY_ID
        return {"id": COURSE_FAMILY_ID, "teacher_id": TEACHER_ID}

    async def fake_course_family_options(**kwargs):  # noqa: ANN003
        assert kwargs["teacher_id"] == TEACHER_ID
        return [
            {"course_family_id": COURSE_FAMILY_ID, "label": "Healing"},
            {
                "course_family_id": "55555555-5555-5555-5555-555555555555",
                "label": "Meditation",
            },
        ]

    async def fake_group_options(**kwargs):  # noqa: ANN003
        assert kwargs["teacher_id"] == TEACHER_ID
        return [
            {
                "audience_type": "intro_learners",
                "label": "Alla Introkurser",
                "stage_position": None,
            },
            {
                "audience_type": "progression_stage",
                "label": "Alla Steg 4",
                "stage_position": 4,
            },
        ]

    monkeypatch.setattr(
        gathering_audience_options_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        gathering_audience_options_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        gathering_audience_options_service.options_repo,
        "list_active_course_family_options",
        fake_course_family_options,
    )
    monkeypatch.setattr(
        gathering_audience_options_service.options_repo,
        "list_audience_group_options",
        fake_group_options,
    )
    # Coverage counts are read per option through the CG.3 repository. Stubbed
    # here so this stays a projection test rather than a database test.
    _stub_option_coverage(monkeypatch)

    response = await gathering_audience_options_service.read_options(
        classroom_id=CLASSROOM_ID,
        teacher_id=TEACHER_ID,
    )

    assert [option.label for option in response.course_families] == [
        "Healing",
        "Meditation",
    ]
    assert [option.label for option in response.audience_groups] == [
        "Alla Introkurser",
        "Alla Steg 4",
    ]
    assert response.audience_groups[1].criteria == {
        "stage_code": "step_4",
        "group_position": 4,
    }
    assert [option.classroom_count for option in response.course_families] == [1, 1]
    assert [option.learner_count for option in response.course_families] == [2, 2]
    assert [option.classroom_count for option in response.audience_groups] == [1, 1]
    assert "eligible_learner_ids" not in str(response.model_dump())
    assert "eligible_classroom_ids" not in str(response.model_dump())


async def test_audience_options_route_is_teacher_only(async_client, monkeypatch):
    _override_teacher()

    async def fake_read_options(*, classroom_id: str, teacher_id: str):
        assert (classroom_id, teacher_id) == (CLASSROOM_ID, TEACHER_ID)
        return {
            "course_families": [
                {"course_family_id": COURSE_FAMILY_ID, "label": "Healing"}
            ],
            "audience_groups": [
                {
                    "audience_type": "progression_stage",
                    "label": "Alla Steg 4",
                    "criteria": {"stage_code": "step_4", "group_position": 4},
                }
            ],
        }

    monkeypatch.setattr(
        classroom_routes.gathering_audience_options_service,
        "read_options",
        fake_read_options,
    )

    response = await async_client.get(
        f"/studio/classrooms/{CLASSROOM_ID}/gathering-audience-options"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["course_families"][0]["label"] == "Healing"
    assert body["audience_groups"][0]["label"] == "Alla Steg 4"
    assert "eligible_learners" not in str(body)


def test_audience_options_do_not_resolve_audience() -> None:
    service_source = Path(
        "backend/app/services/gathering_audience_options_service.py"
    ).read_text(encoding="utf-8")

    assert "audience_resolution_service" not in service_source
    assert "resolve_audience(" not in service_source

    # The options surface counts coverage through the expansion helper. That
    # helper reads the CG.3 repository directly and must not run resolution
    # either, or the guard above would only have moved the call one file over.
    expansion_source = Path(
        "backend/app/services/gathering_audience_expansion.py"
    ).read_text(encoding="utf-8")

    assert "resolve_audience(" not in expansion_source
    assert "resolve_audience_in_transaction" not in expansion_source


def test_option_coverage_uses_only_the_resolution_repository() -> None:
    """One lookup path: the expansion helper writes no SQL of its own."""
    expansion_source = Path(
        "backend/app/services/gathering_audience_expansion.py"
    ).read_text(encoding="utf-8")

    for sql_verb in ("select ", "from app.", "join app."):
        assert sql_verb not in expansion_source.lower()
