
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app import schemas
from app.config import settings
from app.routes import classrooms as classrooms_routes
from app.services import live_lesson_closure_service
from app.services import teacher_replay_publication_service as surface

from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    isolated_replay_database,
    seed_ready_media,
)
from .test_teacher_replay_publication_surface_cg11_3t import _seed_origin_classroom


pytestmark = pytest.mark.anyio("asyncio")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ROUTES_PATH = BACKEND_ROOT / "app/routes/classrooms.py"

PUBLISH_ROUTE_PATH = '"/{classroom_id}/replays/{replay_id}/publish"'
LEGACY_ROUTE_MARKER = "async def studio_publish_replay("


@dataclass(frozen=True, slots=True)
class _Closure:
    """The shape ``resolve_lesson_closure`` returns, reduced to what the gate reads."""

    is_closed: bool
    unresolved_reason: str | None = None


def _closure(monkeypatch: pytest.MonkeyPatch, *, closed: bool) -> None:
    async def _resolve(*, gathering_id: str):  # noqa: ARG001
        return _Closure(is_closed=closed)

    monkeypatch.setattr(live_lesson_closure_service, "resolve_lesson_closure", _resolve)


async def _granted(*args: Any, **kwargs: Any) -> None:
    return None


def _flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the surface's own flag reader to answer `True`.

    The seam is `_surface_enabled`, the same single reader requirement 14 pins
    every public entry point to consult; the settings field itself is not
    edited.  A2 runs against the real shipped default instead, and asserts it.
    """

    monkeypatch.setattr(surface, "_surface_enabled", lambda: True)


@pytest.fixture(scope="module")
def replay_database():
    with isolated_replay_database() as database_conninfo:
        yield database_conninfo


@pytest.fixture
async def teacher_surface(replay_database):
    """One Gathering with a `hidden` Replay, reachable from its origin Classroom."""

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        created = await create_replay(conn, lineage)
        teacher_id, classroom_id = _seed_origin_classroom(
            replay_database, gathering_id=lineage.gathering_id
        )
        yield conn, lineage, teacher_id, classroom_id, created["envelope"]["replay_id"]
    finally:
        await conn.close()


def _publish_route_block() -> str:
    source = ROUTES_PATH.read_text(encoding="utf-8")
    assert source.count(PUBLISH_ROUTE_PATH) == 1, "successor path once, exactly"
    return source.split(PUBLISH_ROUTE_PATH)[1].split("def _conversation_action_error")[0]


async def test_the_publish_route_returns_the_teacher_projection(
    teacher_surface, monkeypatch
) -> None:

    block = _publish_route_block()
    assert "response_model=schemas.StudioReplayTeacherProjectionResponse" in block
    assert "include_in_schema=False" in block
    assert '_studio_replay_decision("publish", classroom_id, replay_id, current)' in block

    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface
    _flag_on(monkeypatch)
    monkeypatch.setattr(surface, "_require_teacher_access", _granted)
    _closure(monkeypatch, closed=True)

    response = await surface.publish_replay(
        replay_id=replay_id,
        origin_classroom_id=classroom_id,
        teacher_subject_id=teacher_id,
        conn=conn,
    )
    assert isinstance(response, schemas.StudioReplayTeacherProjectionResponse)
    assert response.replay.state == "published"
    assert [item.publication_status for item in response.replay.items] == ["published"]
    item = response.replay.items[0]
    assert str(item.replay_id) == replay_id
    assert item.can_remove is True
    assert item.can_publish is False
    assert item.awaiting_teacher_publish is False


async def test_the_publish_route_disabled_answers_as_the_quarantine_did(
    teacher_surface, monkeypatch
) -> None:
    """A2 — the shipped default is `False`, and the refusal is the quarantine's.

    The flag is read for real — nothing is substituted for it — and the
    disabled-surface error is passed through the route's own translation,
    which must produce the same status and detail the legacy retirement
    answers with.
    """

    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface
    assert settings.teacher_replay_publication_surface_enabled is False
    monkeypatch.setattr(surface, "_require_teacher_access", _granted)

    with pytest.raises(surface.TeacherReplaySurfaceDisabledError) as caught:
        await surface.publish_replay(
            replay_id=replay_id,
            origin_classroom_id=classroom_id,
            teacher_subject_id=teacher_id,
            conn=conn,
        )

    translated = classrooms_routes._teacher_replay_decision_error(caught.value)
    legacy = classrooms_routes._legacy_replay_retired_exception()
    assert translated.status_code == legacy.status_code
    assert translated.detail == legacy.detail


async def test_the_publish_route_fails_closed_on_unknown_replay_id(
    teacher_surface, monkeypatch
) -> None:

    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface
    _flag_on(monkeypatch)
    monkeypatch.setattr(surface, "_require_teacher_access", _granted)

    async def _events() -> int:
        row = await (
            await conn.execute(
                "select count(*) as n from app.gathering_replay_publication_events "
                "where gathering_id = %s::uuid",
                (lineage.gathering_id,),
            )
        ).fetchone()
        return int(row["n"])

    before = await _events()

    with pytest.raises(surface.TeacherReplayNotInClassroomError) as unknown:
        await surface.publish_replay(
            replay_id=str(uuid4()),
            origin_classroom_id=classroom_id,
            teacher_subject_id=teacher_id,
            conn=conn,
        )
    with pytest.raises(surface.TeacherReplayNotInClassroomError):
        await surface.publish_replay(
            replay_id=replay_id,
            origin_classroom_id=str(uuid4()),
            teacher_subject_id=teacher_id,
            conn=conn,
        )

    assert await _events() == before, "no decision was reached"

    translated = classrooms_routes._teacher_replay_decision_error(unknown.value)
    assert translated.status_code == 404
    assert translated.detail == surface.REPLAY_NOT_IN_CLASSROOM_REASON


def test_the_legacy_publish_route_still_answers_retired() -> None:
    """A4 — the legacy create-and-publish route is untouched by the amendment.

    Measured in the route source at the working tree: the path without a
    `replay_id` still carries its legacy response model, still depends on the
    retirement dependency, and still raises the retirement — and it is a
    different route from the successor, which exists exactly once.
    """

    source = ROUTES_PATH.read_text(encoding="utf-8")
    assert source.count(LEGACY_ROUTE_MARKER) == 1, "legacy route once, exactly"
    decorator = source.split(LEGACY_ROUTE_MARKER)[0].rsplit("@studio_router.post", 1)[1]
    assert '"/{classroom_id}/replays",' in decorator
    assert "response_model=schemas.StudioReplayPublishResponse" in decorator

    body = source.split(LEGACY_ROUTE_MARKER)[1].split("@studio_router.post")[0]
    assert "_retired: LegacyTeacherReplayRetired" in body
    assert "_legacy_replay_retired_exception()" in body
    assert "_studio_replay_decision" not in body

    assert source.count(PUBLISH_ROUTE_PATH) == 1
