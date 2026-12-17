
from __future__ import annotations

import ast
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.config import settings
from app.repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from app.services import gathering_replay_auto_publication_sweep as sweep
from app.services import gathering_replay_publication_service as publication
from app.services import live_lesson_closure_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database
from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    seed_ready_media,
)

pytestmark = pytest.mark.anyio("asyncio")

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = REPO_ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
ADMIN = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"
SWEEP_PATH = BACKEND_ROOT / "app/services/gathering_replay_auto_publication_sweep.py"
TRIGGER_PATH = (
    BACKEND_ROOT / "app/services/gathering_replay_creation_trigger_worker.py"
)

SHORT_TEST_MS = 35_700
REAL_LESSON_MS = 3_272_800

# What the real-schema seeding chain produces, written once by the Media
# pipeline into a relation that is append-only canonical evidence and therefore
# cannot be adjusted afterwards. The tests below move the guard around this
# number rather than the number around the guard, which is the comparison the
# guard actually is.
SEEDED_LINEAGE_DURATION_MS = 60_000


@contextmanager
def _full_lock_database():
    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_autopub_{uuid4().hex[:8]}"
    conninfo = f"postgresql://postgres:postgres@127.0.0.1:5432/{name}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(conninfo, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            for entry in lock["slots"]:
                conn.execute((REPO_ROOT / entry["path"]).read_text(encoding="utf-8"))
        yield conninfo
    finally:
        drop_scratch_database(ADMIN, name)


@pytest.fixture(scope="module")
def auto_publication_database():
    with _full_lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def conn(auto_publication_database):
    connection = await psycopg.AsyncConnection.connect(
        auto_publication_database, row_factory=dict_row
    )
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def _gates_on(monkeypatch):
    """The beat's gate, on, without editing the shipped defaults."""

    monkeypatch.setattr(
        settings, "gathering_replay_creation_trigger_enabled", True, raising=False
    )
    monkeypatch.setattr(
        settings, "gathering_replay_auto_publication_enabled", True, raising=False
    )


@pytest.fixture(autouse=True)
def _closed_live_lessons(monkeypatch):
    """Publication condition 5, answered for a scratch database.

    ``resolve_lesson_closure`` takes no connection and opens its own from the
    application pool, so on a scratch database it reports ``gathering_not_found``
    for every seeded Gathering. The other five conditions run for real.
    """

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


async def _seed_hidden_replay(conninfo: str, conn) -> dict:
    """One `hidden` Replay whose Media is `ready`, through the real chain."""

    lineage = await seed_ready_media(conninfo, conn)
    created = await create_replay(conn, lineage)
    replay_id = str(created["envelope"]["replay_id"])
    row = await (
        await conn.execute(
            "select replay.gathering_id::text as gathering_id,"
            " replay.media_id::text as media_id, replay.entity_state,"
            " replay.published_at,"
            " registration.accepted_source_duration_ms as duration_ms"
            " from app.gathering_replays replay"
            " join app.gathering_recording_media_source_registrations registration"
            "   on registration.media_asset_id = replay.media_id"
            " where replay.id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    await conn.commit()
    assert row["entity_state"] == "hidden"
    assert row["published_at"] is None
    assert int(row["duration_ms"]) == SEEDED_LINEAGE_DURATION_MS
    return {"replay_id": replay_id, **row}


def _guard_seconds(monkeypatch, seconds: int) -> None:
    monkeypatch.setattr(
        settings, "minimum_auto_publish_seconds", seconds, raising=False
    )


async def _selected_gathering_ids(conn) -> list[str]:
    """Exactly what the beat's own selection returns, run read-only.

    The statement is the module's, not a copy: a copy could drift from the one
    that runs and would then prove nothing about it.
    """

    cursor = await conn.execute(
        sweep._AUTO_PUBLISH_CANDIDATE_SQL,
        {
            "ready_state": sweep.READY_MEDIA_STATE,
            "recording_purpose": sweep.RECORDING_MEDIA_PURPOSE,
            "minimum_duration_ms": sweep.minimum_auto_publish_duration_ms(),
            "batch_size": 100,
        },
    )
    return [str(row["gathering_id"]) for row in await cursor.fetchall()]


async def _state(conn, replay_id: str) -> dict:
    return await (
        await conn.execute(
            "select entity_state, published_at from app.gathering_replays"
            " where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()


# ---------------------------------------------------------------------------
# What the beat publishes.
# ---------------------------------------------------------------------------


async def test_a_ready_recording_reaches_learners_with_no_teacher_action(
    auto_publication_database, conn, monkeypatch
) -> None:

    made = await _seed_hidden_replay(auto_publication_database, conn)
    _guard_seconds(monkeypatch, 30)
    assert int(made["duration_ms"]) >= sweep.minimum_auto_publish_duration_ms()

    published = await sweep.publish_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()

    assert published == 1
    after = await _state(conn, made["replay_id"])
    assert after["entity_state"] == "published"
    assert after["published_at"] is not None


async def test_the_guard_holds_a_short_recording_hidden(
    auto_publication_database, conn, monkeypatch
) -> None:
    """A recording under the guard stays hidden, whatever else is true of it."""

    made = await _seed_hidden_replay(auto_publication_database, conn)
    _guard_seconds(monkeypatch, 600)
    assert int(made["duration_ms"]) < sweep.minimum_auto_publish_duration_ms()

    published = await sweep.publish_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()

    assert published == 0
    after = await _state(conn, made["replay_id"])
    assert after["entity_state"] == "hidden"
    assert after["published_at"] is None


async def test_a_teacher_hidden_replay_is_never_republished_by_the_beat(
    auto_publication_database, conn, monkeypatch
) -> None:

    made = await _seed_hidden_replay(auto_publication_database, conn)
    _guard_seconds(monkeypatch, 30)
    port = PostgresGatheringReplayPublicationRepository()
    await publication.publish_replay(
        gathering_id=made["gathering_id"], repository=port, conn=conn
    )
    await publication.hide_replay(
        gathering_id=made["gathering_id"], repository=port, conn=conn
    )
    await conn.commit()

    hidden = await _state(conn, made["replay_id"])
    assert hidden["entity_state"] == "hidden"
    assert hidden["published_at"] is not None, "the stamp survives the hide"

    # The claim is about this Replay, not about the batch: the module-scoped
    # database also holds the Replays earlier tests seeded, and the beat is
    # entitled to publish those. What it must never do is select this one.
    for _ in range(3):
        assert made["gathering_id"] not in await _selected_gathering_ids(conn), (
            "a replay that was published and then hidden is never a candidate"
        )
        await sweep.publish_once(repository=port, conn=conn)
        await conn.commit()

    after = await _state(conn, made["replay_id"])
    assert after["entity_state"] == "hidden"
    assert after["published_at"] == hidden["published_at"]


async def test_the_gate_off_publishes_nothing_and_reads_nothing(
    auto_publication_database, conn, monkeypatch
) -> None:
    made = await _seed_hidden_replay(auto_publication_database, conn)
    _guard_seconds(monkeypatch, 30)
    monkeypatch.setattr(
        settings, "gathering_replay_auto_publication_enabled", False, raising=False
    )

    assert (
        await sweep.publish_once(
            repository=PostgresGatheringReplayPublicationRepository(), conn=conn
        )
        == 0
    )
    await conn.commit()
    assert (await _state(conn, made["replay_id"]))["entity_state"] == "hidden"

    monkeypatch.setattr(
        settings, "gathering_replay_auto_publication_enabled", True, raising=False
    )
    monkeypatch.setattr(
        settings, "gathering_replay_creation_trigger_enabled", False, raising=False
    )
    assert (
        await sweep.publish_once(
            repository=PostgresGatheringReplayPublicationRepository(), conn=conn
        )
        == 0
    )


# ---------------------------------------------------------------------------
# What the beat calls, and what it does with a refusal.
# ---------------------------------------------------------------------------


class _RecordingRepository:
    """A port that answers the detector and records nothing else."""

    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def execute(self, query, params=None):
        self.queries.append((query, params))
        return SimpleNamespace(fetchall=self._fetchall)

    async def _fetchall(self):
        return list(self.rows)


def _candidate(**overrides):
    row = {
        "gathering_id": str(uuid4()),
        "replay_id": str(uuid4()),
        "accepted_source_duration_ms": REAL_LESSON_MS,
    }
    row.update(overrides)
    return row


async def test_the_beat_calls_publish_replay_and_nothing_else(monkeypatch) -> None:
    rows = [_candidate(), _candidate()]
    repo = _RecordingRepository(rows)
    calls = []

    async def publish_replay(*, gathering_id, repository, conn):
        calls.append(("publish_replay", gathering_id, repository))
        return SimpleNamespace(entity_state="published")

    def forbidden(name):
        async def _refuse(**_kwargs):
            raise AssertionError(f"the beat reached {name}")

        return _refuse

    monkeypatch.setattr(publication, "publish_replay", publish_replay)
    for name in (
        "hide_replay",
        "archive_replay",
        "remove_replay",
        "restore_replay",
        "delete_replay",
        "require_entity_reconciliation",
        "resolve_entity_reconciliation",
    ):
        monkeypatch.setattr(publication, name, forbidden(name))

    assert await sweep.publish_once(repository=repo) == 2
    assert [call[0] for call in calls] == ["publish_replay", "publish_replay"]
    assert [call[1] for call in calls] == [row["gathering_id"] for row in rows]
    assert all(call[2] is repo for call in calls)


async def test_a_refusal_leaves_the_replay_hidden_and_never_blocks_the_batch(
    monkeypatch,
) -> None:
    """Fail-closed per Gathering, in the creation trigger's own form."""

    refused, accepted = _candidate(), _candidate()
    repo = _RecordingRepository([refused, accepted])
    published = []

    async def publish_replay(*, gathering_id, repository, conn):
        if gathering_id == refused["gathering_id"]:
            raise publication.ReplayPublicationRejectedError(
                "replay_publication_live_not_closed:unresolved"
            )
        published.append(gathering_id)
        return SimpleNamespace(entity_state="published")

    monkeypatch.setattr(publication, "publish_replay", publish_replay)

    assert await sweep.publish_once(repository=repo) == 1
    assert published == [accepted["gathering_id"]]


async def test_an_unexpected_failure_also_never_blocks_the_batch(monkeypatch) -> None:
    broken, accepted = _candidate(), _candidate()
    repo = _RecordingRepository([broken, accepted])
    published = []

    async def publish_replay(*, gathering_id, repository, conn):
        if gathering_id == broken["gathering_id"]:
            raise RuntimeError("synthetic")
        published.append(gathering_id)
        return SimpleNamespace(entity_state="published")

    monkeypatch.setattr(publication, "publish_replay", publish_replay)

    assert await sweep.publish_once(repository=repo) == 1
    assert published == [accepted["gathering_id"]]


# ---------------------------------------------------------------------------
# The shape, and the guard's one line.
# ---------------------------------------------------------------------------


def test_the_creation_trigger_is_not_edited_and_imports_no_publication_service() -> None:
    """§4.2 is honoured rather than excepted, and the freeze is measurable.

    Measured in the imports and the calls, never in the prose: the trigger's
    docstring says the word "publication" four times, because saying why it
    does not publish is the whole point of that paragraph.
    """

    source = TRIGGER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[-1] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module.split(".")[-1])
            imported.update(alias.name for alias in node.names)
    assert "gathering_replay_publication_service" not in imported
    assert "gathering_replay_auto_publication_sweep" not in imported
    assert not {name for name in imported if "publication" in name}, imported
    for called in ("publish_replay", "publication_service", "auto_publication"):
        assert called not in source.replace(
            "never imports the publication service", ""
        ).split('"""', 2)[-1], called


def test_the_guard_is_one_deletable_line_with_a_validated_settings_field() -> None:
    source = SWEEP_PATH.read_text(encoding="utf-8")
    statement = source.split("_AUTO_PUBLISH_CANDIDATE_SQL = \"\"\"")[1].split(
        '"""'
    )[0]
    marked = [line for line in statement.splitlines() if "REPRIS2 GUARD LINE" in line]
    assert len(marked) == 1, marked
    # The marker is a comment; the predicate it marks is the next line, and
    # deleting that one line is the whole of striking the guard.
    lines = statement.splitlines()
    predicate = lines[lines.index(marked[0]) + 1]
    assert "accepted_source_duration_ms >= %(minimum_duration_ms)s" in predicate

    field = type(settings).model_fields["minimum_auto_publish_seconds"]
    assert field.default == 600
    assert any(
        getattr(meta, "gt", None) == 0 for meta in field.metadata
    ), field.metadata
    assert "MINIMUM_AUTO_PUBLISH_SECONDS" in str(field.validation_alias)


def test_the_selection_excludes_a_replay_that_was_ever_published() -> None:
    """The discriminator, pinned in the statement that uses it."""

    source = SWEEP_PATH.read_text(encoding="utf-8")
    assert "replay.published_at is null" in source
    assert "replay.entity_state = 'hidden'" in source


def test_the_default_guard_holds_the_short_test_and_admits_the_real_lessons() -> None:

    assert settings.minimum_auto_publish_seconds == 600
    default_ms = 600 * 1000
    assert SHORT_TEST_MS < default_ms, "the 35-second test is held"
    assert REAL_LESSON_MS >= default_ms, "the shortest real lesson goes through"


def test_the_learner_surface_is_not_touched_by_this_act() -> None:

    from app.repositories import learner_replay_read

    sql_text = learner_replay_read._CANDIDATES_SQL
    assert "coalesce(\n             recording.active_at," in sql_text
    assert "order by coalesce(" in sql_text
    assert "replay.entity_state = 'published'" in sql_text
    for foreign in (
        "accepted_source_duration_ms",
        "minimum_auto_publish",
        "replay.published_at",
    ):
        assert foreign not in sql_text, foreign

    learner_source = (
        BACKEND_ROOT / "app/services/learner_replay_surface_service.py"
    ).read_text(encoding="utf-8")
    assert "auto_publication" not in learner_source
    assert "minimum_auto_publish" not in learner_source
