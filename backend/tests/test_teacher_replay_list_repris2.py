
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import settings
from app.repositories import teacher_replay_publication_read as read_adapter
from app.repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from app.routes import classrooms as classrooms_routes
from app.services import gathering_replay_publication_service as publication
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

SEEDED_LINEAGE_DURATION_MS = 60_000
GUARD_ABOVE_MS = SEEDED_LINEAGE_DURATION_MS * 10
GUARD_BELOW_MS = SEEDED_LINEAGE_DURATION_MS // 2


@pytest.fixture(scope="module")
def replay_database():
    with isolated_replay_database() as database_conninfo:
        yield database_conninfo


@pytest.fixture
async def conn(replay_database):
    connection = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def _surface_on(monkeypatch):
    monkeypatch.setattr(surface, "_surface_enabled", lambda: True)

    async def granted(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(surface, "_require_teacher_access", granted)

    async def closed(*, gathering_id):
        return live_lesson_closure_service.LessonClosure(
            gathering_id=gathering_id,
            is_closed=True,
            session_lifecycle_status="ended",
            ended_at=datetime.now(UTC),
            authority_source=live_lesson_closure_service.CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=None,
        )

    monkeypatch.setattr(
        publication.live_lesson_closure_service, "resolve_lesson_closure", closed
    )


def _guard_seconds(monkeypatch, seconds: int) -> None:
    monkeypatch.setattr(
        settings, "minimum_auto_publish_seconds", seconds, raising=False
    )


async def _seed(replay_database, conn) -> dict:
    """One `hidden` Replay reachable from its origin Classroom."""

    lineage = await seed_ready_media(replay_database, conn)
    created = await create_replay(conn, lineage)
    replay_id = str(created["envelope"]["replay_id"])
    teacher_id, classroom_id = _seed_origin_classroom(
        replay_database, gathering_id=lineage.gathering_id
    )
    return {
        "replay_id": replay_id,
        "gathering_id": lineage.gathering_id,
        "teacher_id": teacher_id,
        "classroom_id": classroom_id,
    }


async def _entity_state(conn, replay_id: str) -> str:
    row = await (
        await conn.execute(
            "select entity_state from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    return str(row["entity_state"])


async def _surface_items(seeded, conn):
    response = await surface.read_teacher_replay_surface(
        origin_classroom_id=seeded["classroom_id"],
        teacher_subject_id=seeded["teacher_id"],
        conn=conn,
    )
    return response.replay.items


# ---------------------------------------------------------------------------
# What the list shows.
# ---------------------------------------------------------------------------


async def test_a_published_replay_is_listed_with_remove_and_without_publish(
    replay_database, conn, monkeypatch
) -> None:
    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_BELOW_MS // 1000)
    await publication.publish_replay(
        gathering_id=seeded["gathering_id"],
        repository=PostgresGatheringReplayPublicationRepository(),
        conn=conn,
    )
    await conn.commit()

    items = await _surface_items(seeded, conn)

    assert [item.publication_status for item in items] == ["published"]
    item = items[0]
    assert item.can_remove is True
    assert item.can_publish is False
    assert item.awaiting_teacher_publish is False


async def test_a_guard_held_replay_is_listed_and_flagged(
    replay_database, conn, monkeypatch
) -> None:
    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_ABOVE_MS // 1000)

    items = await _surface_items(seeded, conn)

    assert [item.publication_status for item in items] == ["hidden"]
    item = items[0]
    assert item.awaiting_teacher_publish is True
    assert item.can_publish is True
    assert item.can_remove is True


async def test_a_hidden_replay_the_guard_does_not_hold_is_not_listed(
    replay_database, conn, monkeypatch
) -> None:
    """It is on its way to learners by itself; the list is not a waiting room."""

    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_BELOW_MS // 1000)

    assert await _entity_state(conn, seeded["replay_id"]) == "hidden"
    assert await _surface_items(seeded, conn) == []


async def test_a_parked_replay_still_reaches_the_teachers_eyes(
    replay_database, conn, monkeypatch
) -> None:

    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_BELOW_MS // 1000)
    port = PostgresGatheringReplayPublicationRepository()
    await publication.publish_replay(
        gathering_id=seeded["gathering_id"], repository=port, conn=conn
    )
    await publication.require_entity_reconciliation(
        gathering_id=seeded["gathering_id"],
        reason_code="replay_media_state_deleted",
        repository=port,
        conn=conn,
    )
    await conn.commit()

    items = await _surface_items(seeded, conn)
    assert [item.publication_status for item in items] == [
        "reconciliation_required"
    ]


@pytest.mark.parametrize("decision", ["archive", "remove"])
async def test_an_archived_or_removed_replay_is_not_listed(
    replay_database, conn, monkeypatch, decision
) -> None:
    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_ABOVE_MS // 1000)
    assert len(await _surface_items(seeded, conn)) == 1

    await getattr(publication, f"{decision}_replay")(
        gathering_id=seeded["gathering_id"],
        repository=PostgresGatheringReplayPublicationRepository(),
        conn=conn,
    )
    await conn.commit()

    assert await _surface_items(seeded, conn) == []


# ---------------------------------------------------------------------------
# Remove.
# ---------------------------------------------------------------------------


async def test_remove_of_a_published_replay_hides_then_removes(
    replay_database, conn, monkeypatch
) -> None:
    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_BELOW_MS // 1000)
    port = PostgresGatheringReplayPublicationRepository()
    await publication.publish_replay(
        gathering_id=seeded["gathering_id"], repository=port, conn=conn
    )
    await conn.commit()

    response = await surface.remove_replay(
        replay_id=seeded["replay_id"],
        origin_classroom_id=seeded["classroom_id"],
        teacher_subject_id=seeded["teacher_id"],
        conn=conn,
    )
    await conn.commit()

    assert await _entity_state(conn, seeded["replay_id"]) == "removed"
    assert response.replay.items == []

    rows = await (
        await conn.execute(
            "select event_type from app.gathering_replay_publication_events"
            " where replay_id = %s::uuid order by event_sequence",
            (seeded["replay_id"],),
        )
    ).fetchall()
    assert [str(row["event_type"]) for row in rows] == ["publish", "hide", "remove"]


async def test_remove_of_a_hidden_replay_removes_directly(
    replay_database, conn, monkeypatch
) -> None:
    seeded = await _seed(replay_database, conn)
    _guard_seconds(monkeypatch, GUARD_ABOVE_MS // 1000)

    await surface.remove_replay(
        replay_id=seeded["replay_id"],
        origin_classroom_id=seeded["classroom_id"],
        teacher_subject_id=seeded["teacher_id"],
        conn=conn,
    )
    await conn.commit()

    assert await _entity_state(conn, seeded["replay_id"]) == "removed"
    rows = await (
        await conn.execute(
            "select event_type from app.gathering_replay_publication_events"
            " where replay_id = %s::uuid order by event_sequence",
            (seeded["replay_id"],),
        )
    ).fetchall()
    assert [str(row["event_type"]) for row in rows] == ["remove"]


class _RecordingPort:
    """Records the order of the decisions and the connection each received."""

    def __init__(self, entity_state: str):
        self.entity_state = entity_state
        self.calls: list[tuple[str, Any]] = []
        self.transactions = 0
        self.exited_with: BaseException | None = None

    @asynccontextmanager
    async def transaction(self):
        self.transactions += 1
        try:
            yield self
        except BaseException as exc:
            self.exited_with = exc
            raise

    async def load_publication_basis_for_update(self, *, gathering_id, conn, **_):
        self.calls.append(("basis", conn))
        return {"entity_state": self.entity_state, "replay_id": str(uuid4())}


async def test_both_transitions_share_one_connection_and_one_transaction(
    monkeypatch,
) -> None:
    """A teacher's one action never comes to rest between hide and remove."""

    port = _RecordingPort("published")
    seen: list[tuple[str, Any]] = []

    async def decision(name):
        async def _call(*, gathering_id, reason_code, repository, conn):
            seen.append((name, conn))

        return _call

    monkeypatch.setattr(publication, "hide_replay", await decision("hide"))
    monkeypatch.setattr(publication, "remove_replay", await decision("remove"))

    class _Read:
        async def load_gathering_id_for_replay(self, **_kwargs):
            return {"gathering_id": str(uuid4())}

        async def list_teacher_replays(self, **_kwargs):
            return []

    await surface.remove_replay(
        replay_id=str(uuid4()),
        origin_classroom_id=str(uuid4()),
        teacher_subject_id=str(uuid4()),
        read=_Read(),
        repository=port,
    )

    assert [name for name, _ in seen] == ["hide", "remove"]
    assert port.transactions == 1, "one boundary, not one per decision"
    connections = {id(conn) for _, conn in seen} | {id(port.calls[0][1])}
    assert len(connections) == 1, "both decisions and the basis read share it"


async def test_a_refusal_rolls_the_hide_back_with_the_removal(monkeypatch) -> None:
    """If the removal cannot be accepted, the hide goes back with it.

    Proven on the owned-transaction path, which is the path this claim is
    about: when the caller hands in its own connection the caller owns the
    boundary, and the surface's promise is precisely what it does when it owns
    the boundary itself.
    """

    port = _RecordingPort("published")
    hidden: list[str] = []

    async def hide(*, gathering_id, reason_code, repository, conn):
        hidden.append(gathering_id)

    async def refuse(*, gathering_id, reason_code, repository, conn):
        raise publication.ReplayPublicationRejectedError("replay_publication_refused")

    monkeypatch.setattr(publication, "hide_replay", hide)
    monkeypatch.setattr(publication, "remove_replay", refuse)

    class _Read:
        async def load_gathering_id_for_replay(self, **_kwargs):
            return {"gathering_id": str(uuid4())}

        async def list_teacher_replays(self, **_kwargs):
            raise AssertionError("the surface is not re-read after a refusal")

    with pytest.raises(surface.TeacherReplayDecisionRefusedError) as refused:
        await surface.remove_replay(
            replay_id=str(uuid4()),
            origin_classroom_id=str(uuid4()),
            teacher_subject_id=str(uuid4()),
            read=_Read(),
            repository=port,
        )

    assert refused.value.reason_code == "replay_publication_refused"
    assert hidden, "the hide was attempted"
    # The refusal left the port's transaction, so the boundary the hide was
    # written inside is the one that unwound.
    assert port.transactions == 1
    # The translated refusal is what leaves the boundary — the service converts
    # Replay Authority's reason inside the transaction and then lets it out —
    # so the hide written in that boundary unwinds with it.
    assert isinstance(port.exited_with, surface.TeacherReplayDecisionRefusedError)


# ---------------------------------------------------------------------------
# The withdrawn actions.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("decision", ["hide_replay", "archive_replay"])
async def test_hide_and_archive_are_withdrawn_with_a_swedish_refusal(
    decision,
) -> None:
    with pytest.raises(surface.TeacherReplayActionWithdrawnError) as withdrawn:
        await getattr(surface, decision)(
            replay_id=str(uuid4()),
            origin_classroom_id=str(uuid4()),
            teacher_subject_id=str(uuid4()),
        )
    assert str(withdrawn.value) == "Åtgärden finns inte längre"

    translated = classrooms_routes._teacher_replay_decision_error(withdrawn.value)
    assert translated.status_code == 410
    assert translated.detail == "Åtgärden finns inte längre"


def test_the_withdrawn_routes_still_exist_and_the_remove_route_is_mounted() -> None:
    source = (BACKEND_ROOT / "app/routes/classrooms.py").read_text(encoding="utf-8")
    for path in (
        '"/{classroom_id}/replays/{replay_id}/hide"',
        '"/{classroom_id}/replays/{replay_id}/archive"',
        '"/{classroom_id}/replays/{replay_id}/remove"',
    ):
        assert source.count(path) == 1, path
    assert '_studio_replay_decision("remove", classroom_id, replay_id, current)' in source

    from app.capability_route_registry import CAPABILITY_ROUTE_REGISTRY

    for key in (
        ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/remove"),
        ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/hide"),
        ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/archive"),
    ):
        assert key in CAPABILITY_ROUTE_REGISTRY, key


def test_the_transitions_themselves_are_untouched_on_replay_authority() -> None:

    from app.repositories import gathering_replay_publication_persistence as persistence

    assert persistence.PERMITTED_SOURCE_STATES["hide"] == ("published",)
    assert persistence.PERMITTED_SOURCE_STATES["archive"] == ("hidden", "published")
    assert persistence.PERMITTED_SOURCE_STATES["remove"] == ("hidden", "archived")
    assert hasattr(publication, "hide_replay")
    assert hasattr(publication, "archive_replay")


async def test_the_read_requires_the_guard_and_names_the_eighth_relation() -> None:
    sql_text = read_adapter._TEACHER_REPLAY_LIST_SELECT
    assert "app.gathering_recording_media_source_registrations" in sql_text
    assert "accepted_source_duration_ms" in sql_text
    assert "replay.published_at is null" in sql_text
    assert "replay.entity_state in ('published', 'reconciliation_required')" in sql_text
    # No Media state word, which is what §5's exclusion is about.
    assert "media.state" not in sql_text
    assert "app.media_assets" not in sql_text

    with pytest.raises(TypeError):
        await read_adapter.list_teacher_replays(
            origin_classroom_id=str(uuid4()), teacher_subject_id=str(uuid4())
        )
