
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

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


@contextmanager
def _full_lock_database():
    """One scratch database carrying every locked slot, `V2_0155` included."""

    import json

    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_g155_{uuid4().hex[:10]}"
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
def hardened_database():
    with _full_lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def hidden_replay(hardened_database):
    """One `hidden` Replay created through the real creation path."""

    conn = await psycopg.AsyncConnection.connect(
        hardened_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(hardened_database, conn)
        created = await create_replay(conn, lineage)
        yield conn, created["envelope"]["replay_id"]
    finally:
        await conn.close()


async def _step(conn, replay_id: str, target: str) -> None:
    await conn.execute(
        """
        update app.gathering_replays
        set entity_state = %s, authority_version = authority_version + 1
        where id = %s::uuid
        """,
        (target, replay_id),
    )
    await conn.commit()


async def test_a_caller_writing_last_proven_entity_state_is_refused(
    hidden_replay,
) -> None:
    """The column is guard-maintained; a caller-supplied value must raise."""

    conn, replay_id = hidden_replay
    with pytest.raises(psycopg.errors.RaiseException) as caught:
        await conn.execute(
            """
            update app.gathering_replays
            set entity_state = 'published',
                authority_version = authority_version + 1,
                last_proven_entity_state = 'archived'
            where id = %s::uuid
            """,
            (replay_id,),
        )
    assert "last_proven_entity_state is guard-maintained" in str(caught.value)
    await conn.rollback()


async def test_reconciliation_required_to_deleted_is_refused(
    hidden_replay,
) -> None:
    """The direct road to the tombstone is closed; the proven exit stays open."""

    conn, replay_id = hidden_replay
    await _step(conn, replay_id, "reconciliation_required")

    with pytest.raises(psycopg.errors.RaiseException) as caught:
        await _step(conn, replay_id, "deleted")
    assert "illegal canonical Replay lifecycle transition" in str(caught.value)
    await conn.rollback()

    # Control: the exit V2_0155 preserves — to the last proven safe state —
    # still works, so the hardening removed the two behaviours and no more.
    await _step(conn, replay_id, "hidden")
    row = await (
        await conn.execute(
            "select entity_state, last_proven_entity_state "
            "from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    assert row["entity_state"] == "hidden"
    assert row["last_proven_entity_state"] == "hidden"
