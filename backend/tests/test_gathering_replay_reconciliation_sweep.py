
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

import asyncio

from backend.app.repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from backend.app.services import gathering_replay_publication_service as publication
from backend.app.services import gathering_replay_reconciliation_sweep as sweep
from backend.app.services import classroom_replay_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database
from .test_baseline_v2_cutover_narration import _python_code_text
from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    seed_ready_media,
)

pytestmark = pytest.mark.anyio("asyncio")

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO_ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
ADMIN = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"

SWEEP_MODULE = REPO_ROOT / "backend" / "app" / "services" / (
    "gathering_replay_reconciliation_sweep.py"
)
WORKER_MODULE = REPO_ROOT / "backend" / "app" / "services" / (
    "gathering_replay_creation_trigger_worker.py"
)


@contextmanager
def _full_lock_database():
    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_swp_{uuid4().hex[:10]}"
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
def sweep_database():
    with _full_lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def conn(sweep_database):
    connection = await psycopg.AsyncConnection.connect(
        sweep_database, row_factory=dict_row
    )
    try:
        yield connection
    finally:
        await connection.close()


async def _published_replay_with_media_state(
    conninfo: str, conn, media_state: str
) -> dict:
    """One real Replay, published, whose Media is then moved off `ready`."""
    lineage = await seed_ready_media(conninfo, conn)
    created = await create_replay(conn, lineage)
    replay_id = str(created["envelope"]["replay_id"])
    row = await (
        await conn.execute(
            "select gathering_id::text as gathering_id, media_id::text as media_id"
            " from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    await conn.execute(
        "update app.gathering_replays"
        " set entity_state = 'published', authority_version = authority_version + 1"
        " where id = %s::uuid",
        (replay_id,),
    )
    # The media lifecycle trigger admits state changes only in the canonical
    # worker context, requires the authority version to advance exactly once,
    # and forbids a non-ready Media to keep its playback identity — the
    # arrangement follows the same law _transition_media does: a real
    # regression, not a stub.
    playback = await (
        await conn.execute(
            "select playback_object_path, playback_format"
            " from app.media_assets where id = %s::uuid",
            (row["media_id"],),
        )
    ).fetchone()
    await conn.execute(
        "select set_config('app.canonical_worker_function_context', 'on', false)"
    )
    await conn.execute(
        "update app.media_assets set state = %s::app.media_state,"
        " playback_object_path = null, playback_format = null,"
        " recording_media_authority_version ="
        " recording_media_authority_version + 1,"
        " recording_media_deleted_at ="
        " case when %s then now() else recording_media_deleted_at end,"
        " updated_at = now() where id = %s::uuid",
        (media_state, media_state == "deleted", row["media_id"]),
    )
    await conn.commit()
    return {"replay_id": replay_id, "playback": dict(playback), **row}


def _gate(monkeypatch, value: bool) -> None:
    monkeypatch.setattr(
        sweep.settings, "replay_media_reconciliation_sweep_enabled", value
    )


async def _entity_state(conn, replay_id: str) -> str:
    row = await (
        await conn.execute(
            "select entity_state from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    return row["entity_state"]


# --- gate row 1 ---
async def test_a_regressed_media_replay_is_discovered_and_reconciled_by_the_sweep(
    sweep_database, conn, monkeypatch
) -> None:
    made = await _published_replay_with_media_state(
        sweep_database, conn, "reconciliation_required"
    )
    _gate(monkeypatch, True)
    reconciled = await sweep.sweep_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()
    assert reconciled >= 1
    assert await _entity_state(conn, made["replay_id"]) == "reconciliation_required"


# --- gate row 2 ---
async def test_the_sweep_names_the_measured_media_state_in_its_reason_code(
    sweep_database, conn, monkeypatch
) -> None:
    made = await _published_replay_with_media_state(sweep_database, conn, "deleted")
    _gate(monkeypatch, True)
    await sweep.sweep_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()
    row = await (
        await conn.execute(
            "select reason_code from app.gathering_replay_lifecycle_events"
            " where replay_id = %s::uuid and event_type = 'reconciliation_required'"
            " order by created_at desc limit 1",
            (made["replay_id"],),
        )
    ).fetchone()
    assert row["reason_code"] == "replay_media_state_deleted"


# --- gate row 3 ---
async def test_the_sweep_touches_no_media_truth(
    sweep_database, conn, monkeypatch
) -> None:
    made = await _published_replay_with_media_state(
        sweep_database, conn, "reconciliation_required"
    )
    before = await (
        await conn.execute(
            "select row_to_json(m) from app.media_assets m where id = %s::uuid",
            (made["media_id"],),
        )
    ).fetchone()
    _gate(monkeypatch, True)
    await sweep.sweep_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()
    after = await (
        await conn.execute(
            "select row_to_json(m) from app.media_assets m where id = %s::uuid",
            (made["media_id"],),
        )
    ).fetchone()
    assert after == before, "the sweep must write no media truth"


# --- gate row 4 ---
async def test_resolve_restores_the_last_proven_state_and_removes_nothing(
    sweep_database, conn, monkeypatch
) -> None:
    made = await _published_replay_with_media_state(
        sweep_database, conn, "reconciliation_required"
    )
    _gate(monkeypatch, True)
    repo = PostgresGatheringReplayPublicationRepository()
    await sweep.sweep_once(repository=repo, conn=conn)
    await conn.commit()
    assert await _entity_state(conn, made["replay_id"]) == "reconciliation_required"

    # The conflict is repaired first; resolution is never clean-up.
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
            made["playback"]["playback_object_path"],
            made["playback"]["playback_format"],
            made["media_id"],
        ),
    )
    result = await publication.resolve_entity_reconciliation(
        gathering_id=made["gathering_id"],
        reason_code="replay_media_state_repaired",
        repository=repo,
        conn=conn,
    )
    await conn.commit()
    assert result.entity_state == "published", (
        "resolve must restore the last proven state — for a published Replay,"
        " published"
    )
    assert await _entity_state(conn, made["replay_id"]) == "published"


# --- gate row 5 ---
async def test_no_automatic_removal_chain_exists_on_any_path(conn) -> None:
    """No worker or sweep path drives hide/remove/delete — code and substrate."""
    for path in (SWEEP_MODULE, WORKER_MODULE):
        code = _python_code_text(path)
        for token in ("remove_replay", "delete_replay", "hide_replay"):
            assert token not in code, f"{path.name} drives {token}"
    counts = await (
        await conn.execute(
            "select count(*) from app.gathering_replays"
            " where entity_state in ('removed', 'deleted')"
        )
    ).fetchone()
    assert counts["count"] == 0, "nothing in this build removes or deletes"


# --- gate row 6 ---
async def test_published_to_removed_is_never_attempted(
    sweep_database, conn, monkeypatch
) -> None:
    """The guard's boundary is respected, not probed: the sweep's only write
    is the built exit, and a swept Replay lands in reconciliation_required."""
    code = _python_code_text(SWEEP_MODULE)
    assert "update app.gathering_replays" not in code, (
        "the sweep must not carry a write path of its own"
    )
    assert "'removed'" not in code and '"removed"' not in code
    made = await _published_replay_with_media_state(
        sweep_database, conn, "reconciliation_required"
    )
    _gate(monkeypatch, True)
    await sweep.sweep_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()
    assert await _entity_state(conn, made["replay_id"]) == "reconciliation_required"


# --- gate row 7 ---
async def test_the_inner_gate_off_sweeps_nothing_and_writes_nothing(
    sweep_database, conn, monkeypatch
) -> None:
    made = await _published_replay_with_media_state(
        sweep_database, conn, "reconciliation_required"
    )
    _gate(monkeypatch, False)
    reconciled = await sweep.sweep_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    assert reconciled == 0
    assert await _entity_state(conn, made["replay_id"]) == "published", (
        "gate off must leave the standing state untouched"
    )
    # leave no standing hit behind for later tests: reconcile it now
    _gate(monkeypatch, True)
    await sweep.sweep_once(
        repository=PostgresGatheringReplayPublicationRepository(), conn=conn
    )
    await conn.commit()


async def test_the_inner_gate_on_runs_the_sweep_inside_the_living_worker_process(
    monkeypatch,
) -> None:
    """Gate on: `start_worker` mounts the sweep as its own task in the
    running process, and the task beats. Gate off: no task is mounted — the
    bootstrap behaves exactly as before. And nowhere else: the only
    production mounter is the worker composition (mvp_worker); CG.11.3's
    frozen modules carry nothing.
    """
    calls: list[int] = []

    async def _recording_sweep(**_: object) -> int:
        calls.append(1)
        return 0

    monkeypatch.setattr(sweep, "sweep_once", _recording_sweep)

    _gate(monkeypatch, True)
    await sweep.start_worker(poll_interval_seconds=3600)
    try:
        await asyncio.sleep(0.05)
        assert calls, "the mounted task must beat at least once"
        assert sweep._worker_task is not None and not sweep._worker_task.done()
    finally:
        await sweep.stop_worker()
    assert sweep._worker_task is None, "stop_worker must unmount the task"

    _gate(monkeypatch, False)
    await sweep.start_worker()
    assert sweep._worker_task is None, (
        "gate off must mount nothing — the bootstrap behaves as before"
    )

    mounters = []
    for path in (REPO_ROOT / "backend" / "app").rglob("*.py"):
        if any(part.startswith(".") for part in path.relative_to(REPO_ROOT).parts):
            continue
        if path == SWEEP_MODULE:
            continue
        if "gathering_replay_reconciliation_sweep" in _python_code_text(path):
            mounters.append(path.name)
    assert mounters == ["mvp_worker.py"], f"unexpected mounters: {mounters}"


# --- gate row 9 ---
async def test_closing_the_sweep_gate_leaves_the_learner_surface_unchanged(
    monkeypatch,
) -> None:
    _gate(monkeypatch, True)
    with_gate_on = await classroom_replay_service.read_replay_projection(
        str(uuid4())
    )
    _gate(monkeypatch, False)
    with_gate_off = await classroom_replay_service.read_replay_projection(
        str(uuid4())
    )
    assert with_gate_on == with_gate_off, (
        "the sweep gate must not reach the learner surface"
    )


# --- gate row 16 ---
def test_the_sweeps_writes_have_no_consumer_outside_the_build() -> None:
    """The sweep's reason codes are read by nothing outside build and tests."""
    hits = []
    for root in ("backend", "ops"):
        for path in (REPO_ROOT / root).rglob("*.py"):
            parts = path.relative_to(REPO_ROOT).parts
            if "tests" in parts or any(part.startswith(".") for part in parts):
                continue
            if "replay_media_state_" in _python_code_text(path):
                hits.append(path.resolve())
    assert hits == [SWEEP_MODULE.resolve()], (
        "unexpected consumers of the sweep's writes: "
        f"{[str(p.relative_to(REPO_ROOT)) for p in hits]}"
    )
