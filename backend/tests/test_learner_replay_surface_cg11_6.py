
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from backend.app.repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from backend.app.services import (
    gathering_replay_eligible_classroom_projection_service as projection_service,
)
from backend.app.services import gathering_replay_publication_service as publication
from backend.app.services import learner_replay_surface_service as surface
from backend.app.services import teacher_replay_publication_service as teacher_surface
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
ROUTES_MODULE = REPO_ROOT / "backend" / "app" / "routes" / "classrooms.py"


@contextmanager
def _full_lock_database():
    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_lrn_{uuid4().hex[:10]}"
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
def surface_database():
    with _full_lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def conn(surface_database):
    connection = await psycopg.AsyncConnection.connect(
        surface_database, row_factory=dict_row
    )
    try:
        yield connection
    finally:
        await connection.close()


def _gates_on(monkeypatch) -> None:
    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_delivery_enabled", lambda: True)
    monkeypatch.setattr(projection_service, "_projection_enabled", lambda: True)


async def _seed_surface(conninfo: str, conn, *, learner_ids: list[str]) -> dict:
    """One published Replay whose CURRENT resolution names the seed classroom
    and exactly the given learners."""

    lineage = await seed_ready_media(conninfo, conn)
    created = await create_replay(conn, lineage)
    replay_id = str(created["envelope"]["replay_id"])
    row = await (
        await conn.execute(
            "select gathering_id::text as gathering_id, media_id::text as media_id,"
            " recording_artifact_id::text as recording_artifact_id"
            " from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    teacher = await (
        await conn.execute(
            "select teacher_subject_id::text as teacher_id from app.gatherings"
            " where id = %s::uuid",
            (row["gathering_id"],),
        )
    ).fetchone()
    classroom = await (
        await conn.execute(
            "select id::text as classroom_id from app.classrooms"
            " where owner_subject_id = %s::uuid order by created_at desc limit 1",
            (teacher["teacher_id"],),
        )
    ).fetchone()
    await conn.execute(
        "update app.gathering_replays set entity_state = 'published',"
        " authority_version = authority_version + 1 where id = %s::uuid",
        (replay_id,),
    )
    # The teacher surface joins gathering.id = schedule.id; the creation seed
    # builds no schedule row, so the shared-identity row is arranged here.
    await conn.execute(
        "insert into app.classroom_schedules"
        " (id, classroom_id, scheduled_start_at, scheduled_end_at)"
        " select g.id, %s::uuid, g.scheduled_start_at, g.scheduled_end_at"
        " from app.gatherings g where g.id = %s::uuid"
        " on conflict (id) do nothing",
        (classroom["classroom_id"], row["gathering_id"]),
    )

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
            row["gathering_id"],
            json.dumps({"classroom_ids": [classroom["classroom_id"]]}),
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
        "  'specific_classrooms', %s, %s, %s, %s, 1, %s, %s::uuid)",
        (
            resolution_id,
            row["gathering_id"],
            definition_id,
            fingerprint,
            fingerprint,
            f"test:{uuid4().hex}",
            fingerprint,
            len(learner_ids),
            teacher["teacher_id"],
        ),
    )
    await conn.execute(
        "insert into app.gathering_audience_resolution_classrooms"
        " (resolution_id, gathering_id, audience_definition_id, classroom_id,"
        "  reason_code, source_authority)"
        " values (%s::uuid, %s::uuid, %s::uuid, %s::uuid,"
        "  'specific_classroom_enrollment', 'test')",
        (
            resolution_id,
            row["gathering_id"],
            definition_id,
            classroom["classroom_id"],
        ),
    )
    for learner_id in learner_ids:
        await conn.execute(
            "insert into app.auth_subjects (user_id, email, role,"
            " onboarding_state) values (%s::uuid, %s, 'learner', 'completed')"
            " on conflict (user_id) do nothing",
            (learner_id, f"{learner_id}@example.com"),
        )
        await conn.execute(
            "insert into app.gathering_audience_resolution_learners"
            " (resolution_id, gathering_id, audience_definition_id,"
            "  learner_subject_id, reason_code, source_authority)"
            " values (%s::uuid, %s::uuid, %s::uuid, %s::uuid,"
            "  'specific_classroom_enrollment', 'test')",
            (
                resolution_id,
                row["gathering_id"],
                definition_id,
                learner_id,
            ),
        )
    await conn.commit()
    return {
        "replay_id": replay_id,
        "classroom_id": classroom["classroom_id"],
        "teacher_id": teacher["teacher_id"],
        **row,
    }


async def _regress_media(conn, media_id: str) -> None:
    await conn.execute(
        "select set_config('app.canonical_worker_function_context', 'on', false)"
    )
    await conn.execute(
        "update app.media_assets set state = 'reconciliation_required'::app.media_state,"
        " playback_object_path = null, playback_format = null,"
        " recording_media_authority_version ="
        " recording_media_authority_version + 1,"
        " updated_at = now() where id = %s::uuid",
        (media_id,),
    )
    await conn.commit()


# --- row 10's retained one-item compatibility proof ---
async def test_one_published_replay_reaches_both_existing_learner_paths(
    surface_database, conn, monkeypatch
) -> None:
    learner = str(uuid4())
    made = await _seed_surface(surface_database, conn, learner_ids=[learner])
    _gates_on(monkeypatch)

    answer = await surface.read_for_subject(
        classroom_id=made["classroom_id"], learner_subject_id=learner, conn=conn
    )
    assert answer.reason_code == surface.REASON_PROJECTED
    assert answer.projection.state == "published"
    assert len(answer.projection.items) == 1
    item = answer.projection.items[0]
    assert str(item.replay_id) == made["replay_id"]
    assert str(item.media_asset_id) == made["media_id"]
    assert item.playback_endpoint == (
        f"/classrooms/{made['classroom_id']}/replay/{made['replay_id']}/media"
    )

    # ...and through the existing path. §11.3 measured which path that is: the
    # learner reaches the surface through entry-view, and no client calls
    # `/classrooms/{id}/replay` at all. The app.* module identities are
    # patched — they are the ones the delegation resolves.
    from app.services import classroom_projection_service
    from app.services import classroom_replay_service
    from app.services import learner_replay_surface_service as app_surface

    async def _allowed(*_args, **_kwargs):
        return SimpleNamespace(access=SimpleNamespace(allowed=True))

    async def _computed_answer(**_kwargs):
        return answer

    monkeypatch.setattr(classroom_projection_service, "read_classroom_access", _allowed)
    monkeypatch.setattr(app_surface, "read_for_subject", _computed_answer)

    via_entry_view = await classroom_replay_service.read_replay_summary_for_entry_view(
        classroom_id=made["classroom_id"], user_id=learner, subject_role="learner"
    )
    assert via_entry_view == answer.projection

    # The learner audience alone, per §4.8: every other role keeps the
    # quarantine's honest-empty placeholder, field for field.
    for other_role in ("teacher", "admin", "", None):
        not_a_learner = (
            await classroom_replay_service.read_replay_summary_for_entry_view(
                classroom_id=made["classroom_id"],
                user_id=learner,
                subject_role=other_role,
            )
        )
        assert not_a_learner == classroom_replay_service._empty_projection(), other_role

    # A second, explicitly separate check: the `/replay` route path still
    # exists and still delegates to the composition. The entry-view wiring
    # adds a consumer; it removes none.
    via_route_path = await classroom_replay_service.read_replay_for_subject(
        made["classroom_id"], user_id=learner, subject_role="learner"
    )
    assert via_route_path == answer.projection


# --- gate row 11 ---
async def test_the_classroom_door_alone_decides_who_sees_the_replay(
    surface_database, conn, monkeypatch
) -> None:

    eligible = str(uuid4())
    stranger = str(uuid4())
    made = await _seed_surface(surface_database, conn, learner_ids=[eligible])
    _gates_on(monkeypatch)

    # The half H1 changed: absence from the audience no longer refuses.
    answer = await surface.read_for_subject(
        classroom_id=made["classroom_id"], learner_subject_id=stranger, conn=conn
    )
    assert answer.reason_code == surface.REASON_PROJECTED
    assert answer.reason_code not in surface.REFUSAL_REASONS
    assert answer.projection.state == "published"
    assert answer.projection.items != []

    # The refusing half is bound in the seam module, by
    # `test_a_subject_who_cannot_reach_the_classroom_is_refused_the_replay`:
    # this file imports the services as `backend.app.services...` while the
    # delivery path imports them as `app.services...`, so calling it from here
    # would load the chain twice under two identities. That is a pre-existing
    # property of this file, not of the rule.


# --- gate row 12 ---
async def test_an_empty_audience_is_shown_honestly_and_distinguishably_from_a_refusal(
    surface_database, conn, monkeypatch
) -> None:
    """Step 0's earned row: "no eligible learners" and "the surface is
    broken" stay tellable apart — in the composition's typed answer, without
    logs. The locked schema words both as `unavailable`, honestly."""

    anyone = str(uuid4())
    made = await _seed_surface(surface_database, conn, learner_ids=[])
    _gates_on(monkeypatch)

    empty = await surface.read_for_subject(
        classroom_id=made["classroom_id"], learner_subject_id=anyone, conn=conn
    )
    assert empty.reason_code == surface.REASON_AUDIENCE_EMPTY
    assert empty.reason_code in surface.EMPTY_TRUTH_REASONS
    assert empty.reason_code not in surface.REFUSAL_REASONS
    assert empty.projection.state == "unavailable"
    assert empty.projection.items == []

    # The refusal, for contrast — the shipped form while the flags stand
    # False: a refusal with this phase's own code (CG.11.5 row 9's shape).
    monkeypatch.setattr(surface, "_projection_enabled", lambda: False)
    refused = await surface.read_for_subject(
        classroom_id=made["classroom_id"], learner_subject_id=anyone, conn=conn
    )
    assert refused.reason_code == surface.REASON_PROJECTION_DISABLED
    assert refused.reason_code in surface.REFUSAL_REASONS
    assert refused.reason_code != empty.reason_code
    assert refused.projection.state == empty.projection.state == "unavailable"


# --- gate row 13 ---
async def test_delivery_is_composed_only_while_media_is_ready(
    surface_database, conn, monkeypatch
) -> None:
    learner = str(uuid4())
    made = await _seed_surface(surface_database, conn, learner_ids=[learner])
    _gates_on(monkeypatch)

    playback = await (
        await conn.execute(
            "select playback_object_path, playback_format"
            " from app.media_assets where id = %s::uuid",
            (made["media_id"],),
        )
    ).fetchone()
    await _regress_media(conn, made["media_id"])

    parked = await surface.read_for_subject(
        classroom_id=made["classroom_id"], learner_subject_id=learner, conn=conn
    )
    assert parked.reason_code == surface.REASON_MEDIA_NOT_READY
    assert parked.projection.items == [], "no delivery field off `ready`"

    # repaired media delivers again
    await conn.execute(
        "select set_config('app.canonical_worker_function_context', 'on', false)"
    )
    await conn.execute(
        "update app.media_assets set state = 'ready'::app.media_state,"
        " playback_object_path = %s, playback_format = %s,"
        " recording_media_authority_version ="
        " recording_media_authority_version + 1,"
        " updated_at = now() where id = %s::uuid",
        (
            playback["playback_object_path"],
            playback["playback_format"],
            made["media_id"],
        ),
    )
    await conn.commit()
    delivered = await surface.read_for_subject(
        classroom_id=made["classroom_id"], learner_subject_id=learner, conn=conn
    )
    assert delivered.reason_code == surface.REASON_PROJECTED
    assert len(delivered.projection.items) == 1


# --- gate row 14 ---
async def test_the_media_route_is_lifted_for_the_learner_read_path_alone(
    monkeypatch,
) -> None:
    """The lift, its refusal shape, and its solitude.

    The deep composition is rows 10-13's; here the HTTP mapping is bound:
    an authorized delivery answers 200 with governed bytes, every refusal is
    a plain 404, and the lift touches the learner read handler alone — the
    other retired legacy handlers stay retired.
    """
    source = ROUTES_MODULE.read_text(encoding="utf-8")
    handler = source.split("async def classroom_replay_media(")[1].split("\n@router.")[
        0
    ]
    assert "LegacyAppReplayRetired" not in handler
    assert "_retired" not in handler
    assert source.count("raise _legacy_replay_retired_exception()") >= 2, (
        "the other retired handlers must stay retired — the lift is for the"
        " learner read path alone"
    )

    from app.main import app
    from app.routes import classrooms as classroom_routes
    from httpx import ASGITransport, AsyncClient

    async def _entry_user():
        return {"id": str(uuid4()), "email": "l@example.com", "role": "learner"}

    app.dependency_overrides[
        classroom_routes.require_app_entry_or_replay_playback_token
    ] = _entry_user
    try:
        delivery = surface.LearnerReplayMediaDelivery(
            body=b"#EXTM3U\n", content_type="application/vnd.apple.mpegurl"
        )

        async def _granted(**_kwargs):
            return delivery

        async def _refused(**_kwargs):
            return None

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            from app.services import (
                learner_replay_surface_service as app_surface,
            )

            monkeypatch.setattr(
                app_surface, "read_media_delivery_for_subject", _granted
            )
            granted = await client.get(f"/classrooms/{uuid4()}/replay/{uuid4()}/media")
            assert granted.status_code == 200
            assert granted.content == b"#EXTM3U\n"
            assert granted.headers["content-type"].startswith(
                "application/vnd.apple.mpegurl"
            )

            monkeypatch.setattr(
                app_surface, "read_media_delivery_for_subject", _refused
            )
            refused = await client.get(f"/classrooms/{uuid4()}/replay/{uuid4()}/media")
            assert refused.status_code == 404
    finally:
        app.dependency_overrides.clear()


# --- gate row 15 ---
async def test_the_parked_state_is_shown_on_the_teacher_surface(
    surface_database, conn, monkeypatch
) -> None:

    made = await _seed_surface(surface_database, conn, learner_ids=[str(uuid4())])
    repo = PostgresGatheringReplayPublicationRepository()
    await publication.require_entity_reconciliation(
        gathering_id=made["gathering_id"],
        reason_code="replay_media_state_deleted",
        repository=repo,
        conn=conn,
    )
    await conn.commit()

    async def _teacher_ok(*_args, **_kwargs):
        return None

    monkeypatch.setattr(teacher_surface, "_require_teacher_access", _teacher_ok)
    monkeypatch.setattr(teacher_surface, "_surface_enabled", lambda: True)
    response = await teacher_surface.read_teacher_replay_surface(
        origin_classroom_id=made["classroom_id"],
        teacher_subject_id=made["teacher_id"],
        conn=conn,
    )
    statuses = {
        str(item.replay_id): item.publication_status for item in response.replay.items
    }
    assert (
        statuses.get(made["replay_id"]) == "reconciliation_required"
    ), f"parked replay missing from the teacher surface: {statuses}"
