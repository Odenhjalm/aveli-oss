
from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import subprocess
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import settings
from app.repositories import (
    gathering_replay_publication_persistence as publication_repository,
)
from app.repositories import teacher_replay_publication_read as read_adapter
from app.services import gathering_replay_publication_service as publication_service
from app.services import teacher_replay_publication_service as surface

from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    isolated_replay_database,
    seed_ready_media,
)


pytestmark = pytest.mark.anyio("asyncio")

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
READ_PATH = BACKEND_ROOT / "app/repositories/teacher_replay_publication_read.py"
SERVICE_PATH = BACKEND_ROOT / "app/services/teacher_replay_publication_service.py"
ROUTES_PATH = BACKEND_ROOT / "app/routes/classrooms.py"

# Check direct dependencies of the teacher read and service modules.
PHASE_MODULES = (READ_PATH, SERVICE_PATH)

ALLOWED_READ_RELATIONS = frozenset(
    {
        "gathering_replays",
        "gathering_replay_publication_events",
        "gathering_replay_metadata_events",
        "gatherings",
        "classroom_schedules",
        "classrooms",
        "course_families",
        "gathering_recording_media_source_registrations",
    }
)

# Registration metadata supplies byte counts, duration and a digest.
# Media processing state remains outside this read. Hold the timing guard
# open for seeded rows to isolate the selection rules under test.
_GUARD_MS = 10 ** 12

MEDIA_RELATIONS = (
    "media_assets",
    "gathering_recording_media_intakes",
    "gathering_recording_media_processing_attempts",
    "gathering_recording_media_events",
    "gathering_recording_media_decisions",
)
AUDIENCE_RELATIONS = ("gathering_audience_resolution", "gathering_audience_definitions")

FROZEN_MODULES = (
    "backend/app/services/gathering_replay_service.py",
    "backend/app/services/gathering_replay_creation_trigger_worker.py",
    "backend/app/services/gathering_replay_publication_service.py",
    "backend/app/services/audience_resolution_service.py",
    "backend/app/repositories/audience_resolutions.py",
    "backend/app/gathering_replay_entry.py",
)

@pytest.fixture(scope="module")
def replay_revisions() -> tuple[str, str]:
    """Optionally compare a contributor's local commit with its sole parent."""
    base = os.environ.get("AVELI_REPLAY_BASE")
    change = os.environ.get("AVELI_REPLAY_CHANGE")
    if base is None and change is None:
        pytest.skip("Set AVELI_REPLAY_BASE and AVELI_REPLAY_CHANGE to local commit IDs")
    for value in (base, change):
        if not value or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", value):
            pytest.fail("Supply two complete lowercase Git object IDs")
    parents = subprocess.run(
        ["git", "--no-lazy-fetch", "rev-list", "--parents", "-1", change],
        cwd=REPO_ROOT, capture_output=True, check=True, text=True,
    ).stdout.split()
    assert parents == [change, base], "Expected one change and its direct parent"
    return base, change


def _git_show(commit: str, path: str) -> bytes:
    return subprocess.run(
        ["git", "--no-lazy-fetch", "show", f"{commit}:{path}"],
        cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout


def _git_commit_paths(commit: str) -> set[str]:
    out = subprocess.run(
        ["git", "--no-lazy-fetch", "show", "--name-only", "--format=", commit],
        cwd=REPO_ROOT, capture_output=True, check=True, text=True,
    ).stdout
    return {line.strip() for line in out.splitlines() if line.strip()}


def _sql_constants(source: str) -> str:
    """Inspect named SQL constants without matching module documentation."""

    return "\n".join(
        re.findall(r'^_[A-Z0-9_]+\s*=\s*"""(.*?)"""', source, re.S | re.M)
    )


# --------------------------------------------------------------------------
# Static requirements
# --------------------------------------------------------------------------


def test_requirement_1_the_teacher_read_issues_only_select() -> None:
    sql = _sql_constants(READ_PATH.read_text(encoding="utf-8"))
    assert sql.strip(), "the read module must carry named SQL constants"
    lowered = sql.lower()
    for verb in ("insert into", "update ", "delete from", " set "):
        assert verb not in lowered, verb
    assert "for update" not in lowered, "a teacher read takes no write locks"


def test_requirement_2_the_teacher_read_names_exactly_the_allowed_relations() -> None:
    sql = _sql_constants(READ_PATH.read_text(encoding="utf-8"))
    named = set(re.findall(r"\bapp\.([a-z_]+)", sql))
    assert named == set(ALLOWED_READ_RELATIONS), named


@pytest.mark.parametrize("path", PHASE_MODULES, ids=lambda p: p.name)
def test_requirement_3_no_module_of_this_phase_names_a_media_relation(path: Path) -> None:
    """The teacher modules delegate all media decisions to the publication service."""

    source = path.read_text(encoding="utf-8").lower()
    for relation in MEDIA_RELATIONS:
        assert relation not in source, (path.name, relation)
    assert "media.state" not in source, path.name
    assert "media_state" not in source, path.name


def _imported_names(source: str) -> set[str]:

    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[-1] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[-1])
            names.update(alias.name for alias in node.names)
    return names


@pytest.mark.parametrize("path", PHASE_MODULES, ids=lambda p: p.name)
def test_requirement_4_no_module_of_this_phase_reads_audience_resolution(path: Path) -> None:
    """Relations are measured in the SQL; modules are measured in the imports."""

    source = path.read_text(encoding="utf-8")
    sql = _sql_constants(source).lower()
    for relation in AUDIENCE_RELATIONS:
        assert relation not in sql, (path.name, relation)
    imported = _imported_names(source)
    for module in (
        "audience_eligibility_read",
        "audience_resolutions",
        "audience_resolution_service",
        "eligible_classroom_projection_service",
        "gathering_replay_audience_composition_service",
    ):
        assert module not in imported, (path.name, module)


def test_requirement_8_the_three_actions_call_and_do_not_copy() -> None:
    """The decisions are asked for, and neither gate nor transition law is copied."""

    source = SERVICE_PATH.read_text(encoding="utf-8")
    assert "publication_service" in source, "the service must delegate publication decisions"
    # The gate is never invoked, only pinned by requirement 9's test.
    assert "_validated_publication_basis(" not in source
    # The transition law is read from its constant, never restated as literals.
    assert "PERMITTED_SOURCE_STATES" in source
    rights = source.split("def _rights(")[1].split("\ndef ")[0]
    for literal in ('"published"', '"hidden"', '"archived"'):
        assert literal not in rights, literal
    # No SQL at all in the service layer.
    assert "select " not in source.lower()


def test_requirement_9_the_publication_gate_function_still_exists_under_that_name() -> None:
    import inspect

    gate = getattr(publication_service, "_validated_publication_basis")
    assert callable(gate)
    assert list(inspect.signature(gate).parameters) == [
        "basis",
        "closure_is_closed",
        "closure_reason",
    ]


def test_requirement_13_the_presentation_vocabulary_is_never_an_entity_state() -> None:

    assert surface.ENTITY_STATE_TO_TEACHER_STATUS == {
        "hidden": "hidden",
        "published": "published",
        "archived": "archived",
        "removed": "removed",
        "reconciliation_required": "reconciliation_required",
        "deleted": "deleted",
    }
    for state, word in surface.ENTITY_STATE_TO_TEACHER_STATUS.items():
        assert word == state, (state, word)
    emitted = set(surface.ENTITY_STATE_TO_TEACHER_STATUS.values()) | {
        surface.EMPTY_SURFACE_STATE,
        "published",
        "hidden",
    }
    assert "pending" not in emitted
    assert "processing" not in emitted
    for path in PHASE_MODULES:
        source = path.read_text(encoding="utf-8")
        assert '"pending"' not in source, path.name
        assert '"processing"' not in source, path.name


def test_requirement_14_every_public_entry_point_consults_the_flag() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")
    public = re.findall(r"^async def ([a-z][a-z_]*)\(", source, re.M)
    withdrawn = {"archive_replay", "hide_replay"}
    assert sorted(public) == [
        "archive_replay",
        "hide_replay",
        "publish_replay",
        "read_teacher_replay_surface",
        "remove_replay",
    ], public
    for name in public:
        body = source.split(f"async def {name}(")[1].split("\nasync def ")[0]
        if name in withdrawn:
            assert "TeacherReplayActionWithdrawnError" in body, name
            continue
        assert "_surface_enabled()" in body or "_require_enabled()" in body, name


def _learner_block(source: str) -> str:
    replay = '@router.get(\n    "/{classroom_id}/replay"'
    conversation = '@router.get(\n    "/{classroom_id}/conversation"'
    assert source.count(replay) == source.count(conversation) == 1
    assert source.index(replay) < source.index(conversation)
    return source.split(replay)[1].split(conversation)[0]


def _check_learner_routes(source: str) -> None:
    block = _learner_block(source)
    assert "read_quarantined_replay_for_subject" in block
    assert "teacher_replay_publication_service" not in block
    # The retired entry dependency remains declared separately. Current
    # playback goes through the learner delivery service and its access gate.
    assert "LegacyAppReplayRetired = Annotated[" in source
    assert "Depends(_retire_legacy_app_replay_surface)" in source
    assert "Depends(require_app_entry_or_replay_playback_token)" in block
    assert "learner_replay_surface_service.read_media_delivery_for_subject(" in block


def test_learner_routes_use_their_own_access_checks() -> None:
    _check_learner_routes(ROUTES_PATH.read_text(encoding="utf-8"))


def test_learner_routes_match_the_supplied_base(replay_revisions) -> None:
    base, change = replay_revisions
    path = ROUTES_PATH.relative_to(REPO_ROOT).as_posix()
    before = _git_show(base, path).decode("utf-8")
    after = _git_show(change, path).decode("utf-8")
    assert _learner_block(before) == _learner_block(after)
    _check_learner_routes(after)


@pytest.mark.parametrize("module", FROZEN_MODULES)
def test_shared_modules_do_not_import_teacher_publication(module: str) -> None:
    source = (REPO_ROOT / module).read_text(encoding="utf-8")
    assert "teacher_replay_publication_service" not in _imported_names(source)
    assert "teacher_replay_publication_read" not in _imported_names(source)


@pytest.mark.parametrize("module", FROZEN_MODULES)
def test_shared_modules_match_the_supplied_base(module: str, replay_revisions) -> None:
    base, change = replay_revisions
    assert module not in _git_commit_paths(change), module
    assert _git_show(base, module) == _git_show(change, module), module


def test_requirement_20_no_creation_path_is_reachable_from_this_phase() -> None:
    """Check imports and calls across both teacher modules."""

    for path in PHASE_MODULES:
        source = path.read_text(encoding="utf-8")
        imported = _imported_names(source)
        for module in (
            "gathering_replay_service",
            "gathering_replay_creation_trigger_worker",
            "gathering_replay_creation_candidates",
        ):
            assert module not in imported, (path.name, module)
        assert "request_replay_creation(" not in source, path.name


# --------------------------------------------------------------------------
# Real-schema requirements
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def replay_database():
    with isolated_replay_database() as database_conninfo:
        yield database_conninfo


def _seed_origin_classroom(
    database_conninfo: str, *, gathering_id: str
) -> tuple[str, str]:

    teacher_id = str(uuid4())
    course_id = str(uuid4())
    family_id = str(uuid4())
    classroom_id = str(uuid4())
    with psycopg.connect(
        database_conninfo, autocommit=True, row_factory=dict_row
    ) as conn:
        conn.execute(
            "insert into app.auth_subjects (user_id, email, role, onboarding_state) "
            "values (%s::uuid, %s, 'teacher', 'completed')",
            (teacher_id, f"cg11-3t-{teacher_id}@example.test"),
        )
        conn.execute(
            "insert into app.course_families (id, name, teacher_id) "
            "values (%s::uuid, %s, %s::uuid) on conflict (id) do nothing",
            (family_id, "Replay publication fixture family", teacher_id),
        )
        conn.execute(
            """
            insert into app.courses (
              id, teacher_id, title, slug, course_group_id, group_position,
              visibility, content_ready, sellable, drip_enabled
            ) values (
              %s::uuid, %s::uuid, 'Replay publication fixture', %s, %s::uuid, 0,
              'draft', false, false, false
            )
            """,
            (course_id, teacher_id, f"cg11-3t-{course_id}", family_id),
        )
        conn.execute(
            """
            insert into app.classrooms (
              id, course_id, course_group_id, owner_subject_id,
              created_by_subject_id, lifecycle_status
            ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
            """,
            (classroom_id, course_id, family_id, teacher_id, teacher_id),
        )
        conn.execute(
            """
            insert into app.classroom_schedules (
              id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
            ) values (
              %s::uuid, %s::uuid, now(), now() + interval '1 hour', 'scheduled'
            ) on conflict (id) do nothing
            """,
            (gathering_id, classroom_id),
        )
    return teacher_id, classroom_id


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


async def test_requirement_5_the_schedule_key_equality_is_asserted_and_a_broken_one_is_not_returned(
    replay_database, teacher_surface
) -> None:
    """A schedule without a matching gathering must stay out of the result."""

    conn, lineage, teacher_id, classroom_id, _ = teacher_surface

    held = await (
        await conn.execute(
            "select count(*) as n from app.classroom_schedules s "
            "join app.gatherings g on g.id = s.id where s.id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert held["n"] == 1, "the production keying must hold for a seeded schedule"

    orphan_id = str(uuid4())
    await conn.execute(
        """
        insert into app.classroom_schedules (
          id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
        ) values (
          %s::uuid, %s::uuid, now(), now() + interval '1 hour', 'scheduled'
        )
        """,
        (orphan_id, classroom_id),
    )
    await conn.commit()
    named = await (
        await conn.execute(
            "select count(*) as n from app.gatherings where id = %s::uuid",
            (orphan_id,),
        )
    ).fetchone()
    assert named["n"] == 0, "the substrate accepts a schedule that names no Gathering"

    rows = await read_adapter.list_teacher_replays(
        minimum_auto_publish_duration_ms=_GUARD_MS,
        origin_classroom_id=classroom_id,
        teacher_subject_id=teacher_id,
        conn=conn,
    )
    assert [r["gathering_id"] for r in rows] == [lineage.gathering_id]


async def test_requirement_6_a_gathering_eligible_in_three_classrooms_appears_once_in_its_origin_classroom(
    replay_database, teacher_surface
) -> None:
    conn, lineage, teacher_id, classroom_id, _ = teacher_surface

    other_ids = []
    for _ in range(2):
        _, other = _seed_origin_classroom(replay_database, gathering_id=str(uuid4()))
        other_ids.append(other)

    origin = await read_adapter.list_teacher_replays(
        minimum_auto_publish_duration_ms=_GUARD_MS,
        origin_classroom_id=classroom_id, teacher_subject_id=teacher_id, conn=conn
    )
    assert len(origin) == 1
    assert origin[0]["gathering_id"] == lineage.gathering_id

    for other in other_ids:
        rows = await read_adapter.list_teacher_replays(
            minimum_auto_publish_duration_ms=_GUARD_MS,
            origin_classroom_id=other, teacher_subject_id=teacher_id, conn=conn
        )
        assert not [r for r in rows if r["gathering_id"] == lineage.gathering_id]


async def test_requirement_7_the_action_routes_translate_replay_id_through_the_identity_row_and_fail_closed(
    teacher_surface,
) -> None:
    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface

    found = await read_adapter.load_gathering_id_for_replay(
        replay_id=replay_id, origin_classroom_id=classroom_id, conn=conn
    )
    assert found is not None
    assert found["gathering_id"] == lineage.gathering_id

    unknown = await read_adapter.load_gathering_id_for_replay(
        replay_id=str(uuid4()), origin_classroom_id=classroom_id, conn=conn
    )
    assert unknown is None, "an unknown Replay reaches no decision"

    foreign = await read_adapter.load_gathering_id_for_replay(
        replay_id=replay_id, origin_classroom_id=str(uuid4()), conn=conn
    )
    assert foreign is None, "a Replay from another Classroom reaches no decision"


async def test_requirement_10_can_publish_is_condition_one_alone_and_never_authorization(
    teacher_surface,
) -> None:
    conn, lineage, teacher_id, classroom_id, _ = teacher_surface
    rows = await read_adapter.list_teacher_replays(
        minimum_auto_publish_duration_ms=_GUARD_MS,
        origin_classroom_id=classroom_id, teacher_subject_id=teacher_id, conn=conn
    )
    item = surface._item(rows[0], _GUARD_MS)
    assert item.publication_status == "hidden"
    assert item.can_publish is True
    assert item.can_remove is True
    assert not hasattr(item, "can_hide")
    assert not hasattr(item, "can_archive")

    permitted = publication_repository.PERMITTED_SOURCE_STATES
    for state in surface.ENTITY_STATE_TO_TEACHER_STATUS:
        rights = surface._rights(state)
        assert rights["can_publish"] is (state in permitted["publish"])
        # Removable from `hidden` or `archived` directly, and from `published`
        # through the law's own two-step. Still read from the law's constant,
        # never restated as literals.
        assert rights["can_remove"] is (
            state in permitted["remove"] or state in permitted["hide"]
        )
        assert set(rights) == {"can_publish", "can_remove"}


async def test_requirement_11_the_phase_writes_nothing_of_its_own(
    teacher_surface,
) -> None:
    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface

    async def counts() -> dict[str, int]:
        out: dict[str, int] = {}
        for relation in (
            "gathering_replays",
            "gathering_replay_publication_events",
            "gathering_replay_lifecycle_events",
            "gathering_replay_metadata_events",
            "gathering_replay_ordering_events",
        ):
            row = await (
                await conn.execute(
                    f"select count(*) as n from app.{relation} "
                    "where gathering_id = %s::uuid",
                    (lineage.gathering_id,),
                )
            ).fetchone()
            out[relation] = int(row["n"])
        return out

    before = await counts()
    await read_adapter.list_teacher_replays(
        minimum_auto_publish_duration_ms=_GUARD_MS,
        origin_classroom_id=classroom_id, teacher_subject_id=teacher_id, conn=conn
    )
    await read_adapter.load_gathering_id_for_replay(
        replay_id=replay_id, origin_classroom_id=classroom_id, conn=conn
    )
    assert await counts() == before
    assert before["gathering_replay_metadata_events"] == 0
    assert before["gathering_replay_ordering_events"] == 0


async def test_requirement_12_the_title_falls_back_to_the_gathering_title(
    teacher_surface,
) -> None:
    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface
    rows = await read_adapter.list_teacher_replays(
        minimum_auto_publish_duration_ms=_GUARD_MS,
        origin_classroom_id=classroom_id, teacher_subject_id=teacher_id, conn=conn
    )
    assert rows[0]["replay_display_metadata"] is None
    gathering = await (
        await conn.execute(
            "select title from app.gatherings where id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert surface._item(rows[0], _GUARD_MS).title == gathering["title"]

    # And the Replay-owned value wins when one exists.
    await conn.execute(
        """
        insert into app.gathering_replay_metadata_events (
          replay_id, gathering_id, event_sequence, event_type, authority_version,
          safe_metadata
        ) values (%s::uuid, %s::uuid, 1, 'display_metadata_accepted', 2, %s::jsonb)
        """,
        (replay_id, lineage.gathering_id, '{"title": "Lärarens egen titel"}'),
    )
    await conn.commit()
    rows = await read_adapter.list_teacher_replays(
        minimum_auto_publish_duration_ms=_GUARD_MS,
        origin_classroom_id=classroom_id, teacher_subject_id=teacher_id, conn=conn
    )
    assert surface._item(rows[0], _GUARD_MS).title == "Lärarens egen titel"


async def test_requirement_15_the_disabled_surface_answers_as_the_quarantine_did(
    teacher_surface, monkeypatch
) -> None:
    conn, lineage, teacher_id, classroom_id, replay_id = teacher_surface
    assert settings.teacher_replay_publication_surface_enabled is False

    async def _granted(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(surface, "_require_teacher_access", _granted)

    response = await surface.read_teacher_replay_surface(
        origin_classroom_id=classroom_id, teacher_subject_id=teacher_id, conn=conn
    )
    assert response.replay.state == "unavailable"
    assert response.replay.reason_code == "classroom.replay.unavailable"
    assert response.replay.items == []

    for decision in ("publish_replay", "remove_replay"):
        with pytest.raises(surface.TeacherReplaySurfaceDisabledError):
            await getattr(surface, decision)(
                replay_id=replay_id,
                origin_classroom_id=classroom_id,
                teacher_subject_id=teacher_id,
                conn=conn,
            )
    for decision in ("hide_replay", "archive_replay"):
        with pytest.raises(surface.TeacherReplayActionWithdrawnError) as withdrawn:
            await getattr(surface, decision)(
                replay_id=replay_id,
                origin_classroom_id=classroom_id,
                teacher_subject_id=teacher_id,
                conn=conn,
            )
        assert str(withdrawn.value) == "Åtgärden finns inte längre"
