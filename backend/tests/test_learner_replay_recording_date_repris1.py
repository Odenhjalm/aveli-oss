
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.repositories import learner_replay_read
from app.repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from app.services import classroom_projection_service
from app.services import gathering_replay_eligible_classroom_projection_service
from app.services import gathering_replay_publication_service as publication
from app.services import hls_playback_tokens
from app.services import learner_replay_surface_service as surface
from app.services import live_lesson_closure_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database
from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    seed_ready_media,
)

pytestmark = pytest.mark.anyio("asyncio")

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO_ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
ADMIN = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"

HELANDE_FARGER = datetime(2026, 9, 8, 16, 0, 5, tzinfo=UTC)
FARGERNAS_FREKVENSER = datetime(2026, 9, 9, 16, 19, 5, tzinfo=UTC)
INTUITION_TILL_MEDIAL = datetime(2026, 9, 10, 16, 1, 2, tzinfo=UTC)

_P285_CANDIDATES_SQL = """
    select replay.id::text as replay_id,
           replay.created_at as published_at
      from app.gathering_replays replay
      join app.gatherings gathering
        on gathering.id = replay.gathering_id
      join app.gathering_audience_resolutions res
        on res.gathering_id = replay.gathering_id
       and res.resolution_status = 'current'
      join app.gathering_audience_resolution_classrooms rc
        on rc.resolution_id = res.id
     where rc.classroom_id = %s::uuid
       and replay.entity_state = 'published'
     order by replay.created_at desc, replay.id desc
"""


@contextmanager
def _full_lock_database():
    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_rec_date_{uuid4().hex[:8]}"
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
def recording_date_database():
    with _full_lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def conn(recording_date_database):
    connection = await psycopg.AsyncConnection.connect(
        recording_date_database, row_factory=dict_row
    )
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def _closed_live_lessons(monkeypatch):

    async def closed(*, gathering_id):
        return live_lesson_closure_service.LessonClosure(
            gathering_id=gathering_id,
            is_closed=True,
            session_lifecycle_status="ended",
            ended_at=datetime.now(UTC),
            authority_source=live_lesson_closure_service.CLOSURE_FACT_AUTHORITY_SOURCE,
            unresolved_reason=None,
        )

    monkeypatch.setattr(publication.live_lesson_closure_service, "resolve_lesson_closure", closed)


async def _publish(conn, gathering_id: str) -> None:

    await publication.publish_replay(
        gathering_id=gathering_id,
        repository=PostgresGatheringReplayPublicationRepository(),
        conn=conn,
    )
    await conn.commit()


async def _bind_audience(conn, *, gathering_id: str, classroom_id: str) -> None:
    teacher = await (
        await conn.execute(
            "select teacher_subject_id::text as teacher_id from app.gatherings"
            " where id = %s::uuid",
            (gathering_id,),
        )
    ).fetchone()
    definition_id = str(uuid4())
    resolution_id = str(uuid4())
    fingerprint = "0" * 64
    await conn.execute(
        "insert into app.gathering_audience_definitions"
        " (id, gathering_id, audience_type, criteria, criteria_fingerprint,"
        "  definition_status, created_by_subject_id)"
        " values (%s::uuid, %s::uuid, 'specific_classrooms', %s::jsonb, %s,"
        "  'active', %s::uuid)",
        (
            definition_id,
            gathering_id,
            json.dumps({"classroom_ids": [classroom_id]}),
            fingerprint,
            teacher["teacher_id"],
        ),
    )
    await conn.execute(
        "insert into app.gathering_audience_resolutions"
        " (id, gathering_id, audience_definition_id, resolution_status,"
        "  audience_type, criteria_fingerprint, input_fingerprint, request_id,"
        "  request_fingerprint, eligible_classroom_count,"
        "  eligible_learner_count, resolved_by_subject_id)"
        " values (%s::uuid, %s::uuid, %s::uuid, 'current',"
        "  'specific_classrooms', %s, %s, %s, %s, 1, 0, %s::uuid)",
        (
            resolution_id,
            gathering_id,
            definition_id,
            fingerprint,
            fingerprint,
            f"repris1:{uuid4().hex}",
            fingerprint,
            teacher["teacher_id"],
        ),
    )
    await conn.execute(
        "insert into app.gathering_audience_resolution_classrooms"
        " (resolution_id, gathering_id, audience_definition_id, classroom_id,"
        "  reason_code, source_authority)"
        " values (%s::uuid, %s::uuid, %s::uuid, %s::uuid,"
        "  'specific_classroom_enrollment', 'test')",
        (resolution_id, gathering_id, definition_id, classroom_id),
    )
    await conn.commit()


async def _seed_published_replay(
    conninfo: str,
    conn,
    *,
    active_at,
    scheduled_start_at=None,
    classroom_id: str | None = None,
) -> dict:
    """One published Replay whose Recording carries the given instant."""

    lineage = await seed_ready_media(
        conninfo,
        conn,
        active_at=active_at,
        scheduled_start_at=scheduled_start_at,
        classroom_id=classroom_id,
    )
    created = await create_replay(conn, lineage)
    replay_id = str(created["envelope"]["replay_id"])
    row = await (
        await conn.execute(
            "select replay.gathering_id::text as gathering_id,"
            " replay.media_id::text as media_id, replay.created_at,"
            " recording.active_at, recording.completed_at,"
            " gathering.scheduled_start_at,"
            " gathering.teacher_subject_id::text as teacher_id"
            " from app.gathering_replays replay"
            " join app.gathering_recordings recording"
            "   on recording.id = replay.recording_id"
            " join app.gatherings gathering on gathering.id = replay.gathering_id"
            " where replay.id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    owned = await (
        await conn.execute(
            "select id::text as classroom_id from app.classrooms"
            " where owner_subject_id = %s::uuid order by created_at desc limit 1",
            (row["teacher_id"],),
        )
    ).fetchone()
    target_classroom = classroom_id or owned["classroom_id"]
    await _bind_audience(
        conn, gathering_id=row["gathering_id"], classroom_id=target_classroom
    )
    await _publish(conn, row["gathering_id"])
    return {"replay_id": replay_id, "classroom_id": target_classroom, **row}


# ---------------------------------------------------------------------------
# The closed hypothesis set, proven against the substrate rather than asserted.
# ---------------------------------------------------------------------------


async def test_the_fallback_chain_can_never_be_null_for_any_replay(conn) -> None:

    nullable = await (
        await conn.execute(
            "select is_nullable from information_schema.columns"
            " where table_schema='app' and table_name='gatherings'"
            "   and column_name='scheduled_start_at'"
        )
    ).fetchone()
    assert nullable["is_nullable"] == "NO"

    completed_at_required = await (
        await conn.execute(
            "select count(*)::int as n from pg_constraint"
            " where conrelid='app.gathering_recordings'::regclass and contype='c'"
            "   and pg_get_constraintdef(oid) like"
            "       '%%lifecycle_state <> ''completed''%%'"
            "   and pg_get_constraintdef(oid) like '%%completed_at IS NOT NULL%%'"
        )
    ).fetchone()
    assert completed_at_required["n"] == 1

    recording_id_required = await (
        await conn.execute(
            "select is_nullable from information_schema.columns"
            " where table_schema='app' and table_name='gathering_replays'"
            "   and column_name='recording_id'"
        )
    ).fetchone()
    assert recording_id_required["is_nullable"] == "NO"


async def test_a_recording_that_never_went_active_falls_back_to_completed_at(
    recording_date_database, conn
) -> None:
    """H2. The second link of the chain, exercised end to end."""

    made = await _seed_published_replay(
        recording_date_database, conn, active_at=None
    )
    assert made["active_at"] is None
    assert made["completed_at"] is not None

    rows = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=made["classroom_id"], conn=conn
    )

    assert [row["replay_id"] for row in rows] == [made["replay_id"]]
    assert rows[0]["published_at"] == made["completed_at"]


# ---------------------------------------------------------------------------
# The rule itself.
# ---------------------------------------------------------------------------


async def test_the_learner_date_is_the_recording_instant_not_the_replay_row(
    recording_date_database, conn
) -> None:

    made = await _seed_published_replay(
        recording_date_database, conn, active_at=HELANDE_FARGER
    )
    assert made["active_at"] == HELANDE_FARGER
    assert made["created_at"].date() != HELANDE_FARGER.date()

    rows = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=made["classroom_id"], conn=conn
    )

    assert len(rows) == 1
    assert rows[0]["published_at"] == HELANDE_FARGER
    assert rows[0]["published_at"] != made["created_at"]


async def test_the_three_are_ordered_by_recording_date_newest_first(
    recording_date_database, conn
) -> None:

    first = await _seed_published_replay(
        recording_date_database, conn, active_at=HELANDE_FARGER
    )
    classroom_id = first["classroom_id"]
    second = await _seed_published_replay(
        recording_date_database,
        conn,
        active_at=FARGERNAS_FREKVENSER,
        classroom_id=classroom_id,
    )
    third = await _seed_published_replay(
        recording_date_database,
        conn,
        active_at=INTUITION_TILL_MEDIAL,
        classroom_id=classroom_id,
    )
    assert first["created_at"] < second["created_at"] < third["created_at"]

    rows = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, conn=conn
    )

    assert [row["replay_id"] for row in rows] == [
        third["replay_id"],
        second["replay_id"],
        first["replay_id"],
    ]
    assert [row["published_at"] for row in rows] == [
        INTUITION_TILL_MEDIAL,
        FARGERNAS_FREKVENSER,
        HELANDE_FARGER,
    ]
    # 10, 9 and 8 September. The rendering of these instants into the pill's
    # Swedish date is the frontend's, and is bound by its own widget test.
    assert [row["published_at"].astimezone(UTC).day for row in rows] == [10, 9, 8]


async def test_the_recording_join_adds_no_row_and_drops_no_row(
    recording_date_database, conn
) -> None:

    seeded = await _seed_published_replay(
        recording_date_database, conn, active_at=HELANDE_FARGER
    )
    classroom_id = seeded["classroom_id"]
    await _seed_published_replay(
        recording_date_database,
        conn,
        active_at=FARGERNAS_FREKVENSER,
        classroom_id=classroom_id,
    )
    # A hidden Replay in the same classroom, so the comparison is not trivially
    # over an all-published population.
    hidden = await seed_ready_media(
        recording_date_database, conn, active_at=INTUITION_TILL_MEDIAL
    )
    created = await create_replay(conn, hidden)
    hidden_gathering = await (
        await conn.execute(
            "select gathering_id::text as gathering_id from app.gathering_replays"
            " where id = %s::uuid",
            (str(created["envelope"]["replay_id"]),),
        )
    ).fetchone()
    await _bind_audience(
        conn,
        gathering_id=hidden_gathering["gathering_id"],
        classroom_id=classroom_id,
    )

    p285 = await (await conn.execute(_P285_CANDIDATES_SQL, (classroom_id,))).fetchall()
    amended = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, conn=conn
    )

    assert len(amended) == len(p285) == 2
    assert {row["replay_id"] for row in amended} == {row["replay_id"] for row in p285}
    # Same population, different date and therefore different order.
    assert [row["published_at"] for row in amended] != [
        row["published_at"] for row in p285
    ]


async def test_hiding_and_republishing_moves_neither_the_date_nor_the_order(
    recording_date_database, conn
) -> None:

    older = await _seed_published_replay(
        recording_date_database, conn, active_at=HELANDE_FARGER
    )
    classroom_id = older["classroom_id"]
    newer = await _seed_published_replay(
        recording_date_database,
        conn,
        active_at=INTUITION_TILL_MEDIAL,
        classroom_id=classroom_id,
    )
    before = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, conn=conn
    )
    assert [row["replay_id"] for row in before] == [
        newer["replay_id"],
        older["replay_id"],
    ]

    port = PostgresGatheringReplayPublicationRepository()
    await publication.hide_replay(
        gathering_id=newer["gathering_id"], repository=port, conn=conn
    )
    await conn.commit()
    await publication.publish_replay(
        gathering_id=newer["gathering_id"], repository=port, conn=conn
    )
    await conn.commit()

    after = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, conn=conn
    )
    assert after == before


# ---------------------------------------------------------------------------
# The surface service carries the value out unchanged.
# ---------------------------------------------------------------------------


async def test_the_surface_service_passes_the_recording_date_through_unchanged(
    monkeypatch,
) -> None:
    candidates = [
        {
            "replay_id": str(uuid4()),
            "gathering_id": str(uuid4()),
            "recording_artifact_id": str(uuid4()),
            "media_id": str(uuid4()),
            "gathering_title": title,
            "published_at": recorded_at,
        }
        for title, recorded_at in (
            ("Från intuition till medial", INTUITION_TILL_MEDIAL),
            ("FÄRGER - hur man arbetar med färgernas frekvenser", FARGERNAS_FREKVENSER),
            ("Helande färger", HELANDE_FARGER),
        )
    ]

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return candidates

    async def compose(*, replay_id, read, conn=None):
        return SimpleNamespace(projected=True, eligible_learners=["learner"])

    async def load_media(*, media_id, conn=None):
        return {"media_state": "ready", "media_type": "video"}

    async def allowed(*_args, **_kwargs):
        return SimpleNamespace(access=SimpleNamespace(allowed=True))

    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_delivery_enabled", lambda: True)
    monkeypatch.setattr(classroom_projection_service, "read_classroom_access", allowed)
    monkeypatch.setattr(
        gathering_replay_eligible_classroom_projection_service,
        "compose_replay_eligible_classroom_projection",
        compose,
    )
    monkeypatch.setattr(learner_replay_read, "load_replay_media", load_media)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    monkeypatch.setattr(
        hls_playback_tokens, "create_replay_playback_token", lambda **_: "proof"
    )
    try:
        answer = await surface.read_for_subject(
            classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
        )
    finally:
        surface.reset_delivery_provider()

    assert [item.published_at for item in answer.projection.items] == [
        INTUITION_TILL_MEDIAL,
        FARGERNAS_FREKVENSER,
        HELANDE_FARGER,
    ]
    assert [item.display_order for item in answer.projection.items] == [0, 1, 2]


def test_the_read_adapter_selects_and_orders_by_the_recording_chain() -> None:
    """The exact expression, in both places, and `created_at` in neither."""

    chain = (
        "coalesce(\n"
        "             recording.active_at,\n"
        "             recording.completed_at,\n"
        "             gathering.scheduled_start_at\n"
        "           ) as published_at"
    )
    sql_text = learner_replay_read._CANDIDATES_SQL
    assert chain in sql_text
    assert "order by coalesce(" in sql_text
    assert "recording.active_at,\n                recording.completed_at,\n" in sql_text
    assert "gathering.scheduled_start_at\n              ) desc,\n" in sql_text
    assert "replay.id desc" in sql_text
    assert "replay.created_at" not in sql_text
    assert "join app.gathering_recordings recording" in sql_text
