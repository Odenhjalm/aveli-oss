
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.errors import RaiseException, UniqueViolation
from psycopg.rows import dict_row

from app.repositories import gathering_recording_media as media_repository
from app.repositories import gathering_replay_persistence as replay_repository
from app.services import gathering_recording_media_service as media_service
from backend.bootstrap import baseline_v2
from tests.test_canonical_recording_artifact_real_schema_rp3i import (
    _UNSET as _SEED_UNSET,
    _seed_product_home,
    _seed_recording_lineage,
)
from tests.test_canonical_recording_media_real_schema_rp4i import (
    _output_members,
    _promote_artifact,
    _readiness,
)

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / "backend" / "supabase" / "baseline_v2_slots"
CG11_2_FINAL_SLOT = 150

# The six append-only histories §4.6 requires and §11 requirement 8 counts.
REPLAY_HISTORIES = (
    "gathering_replay_creation_events",
    "gathering_replay_source_binding_events",
    "gathering_replay_lifecycle_events",
    "gathering_replay_publication_events",
    "gathering_replay_metadata_events",
    "gathering_replay_ordering_events",
)


def _database_urls(database_name: str) -> tuple[str, str]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is required for isolated CG.11.2 schema tests")
    values = conninfo_to_dict(database_url)
    host = str(values.get("host") or "")
    if (
        host
        and host not in {"localhost", "127.0.0.1", "::1"}
        and not host.startswith("/")
    ):
        pytest.skip("CG.11.2 real-schema tests require a local PostgreSQL server")
    return (
        make_conninfo(**{**values, "dbname": "postgres"}),
        make_conninfo(**{**values, "dbname": database_name}),
    )


def _slot_number(path: Path) -> int:
    return int(path.name.split("_", 2)[1])


@contextmanager
def isolated_replay_database():
    """One scratch database carrying every locked slot through ``V2_0150``."""

    database_name = f"aveli_cg11_2_{uuid4().hex[:12]}"
    admin_conninfo, database_conninfo = _database_urls(database_name)
    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    try:
        with psycopg.connect(
            database_conninfo, autocommit=True, row_factory=dict_row
        ) as conn:
            baseline_v2._ensure_local_substrate(conn)
            for path in sorted(SLOTS.glob("V2_*.sql")):
                if _slot_number(path) > CG11_2_FINAL_SLOT:
                    continue
                conn.execute(path.read_text(encoding="utf-8"))
        yield database_conninfo
    finally:
        drop_scratch_database(admin_conninfo, database_name)


@dataclass(frozen=True, slots=True)
class ReplaySourceLineage:
    """Exactly the five fields the frozen entry registration names, plus context."""

    gathering_id: str
    recording_id: str
    completed_recording_version: int
    recording_artifact_id: str
    media_id: str

    def as_lineage(self) -> dict[str, Any]:
        return {
            "gathering_id": self.gathering_id,
            "recording_id": self.recording_id,
            "completed_recording_version": self.completed_recording_version,
            "recording_artifact_id": self.recording_artifact_id,
            "media_id": self.media_id,
        }


async def seed_ready_media(
    database_conninfo: str,
    conn: psycopg.AsyncConnection[dict[str, Any]],
    *,
    active_at: Any = _SEED_UNSET,
    scheduled_start_at: Any | None = None,
    classroom_id: str | None = None,
) -> ReplaySourceLineage:
    """Drive one Gathering all the way to a `ready` classroom_recording_artifact.

    Every step goes through the owning authority's own service, so the resulting
    rows are the ones Replay's creation gate was written to read.
    """

    with psycopg.connect(
        database_conninfo, autocommit=True, row_factory=dict_row
    ) as seed_conn:
        teacher_id, seeded_classroom_id = _seed_product_home(seed_conn)
        lineage = _seed_recording_lineage(
            seed_conn,
            teacher_id=teacher_id,
            classroom_id=classroom_id or seeded_classroom_id,
            active_at=active_at,
            scheduled_start_at=scheduled_start_at,
        )

    artifact_id, promotion_request_id = await _promote_artifact(
        conn, handoff_id=lineage.handoff_id
    )

    intake_claim = await media_repository.claim_next_promotion_intake(conn=conn)
    assert intake_claim is not None
    await conn.commit()
    intake = await media_service.accept_claimed_intake(
        promotion_request_id=promotion_request_id,
        claim_token=str(intake_claim["claim_token"]),
        repository=media_repository,
        conn=conn,
    )
    media_id = str(intake.media_id)
    attempt_id = str(intake.processing_attempt_id)
    await conn.commit()

    media_claim = await media_repository.claim_next_media_work(conn=conn)
    assert media_claim is not None
    media_claim_token = str(media_claim["claim_token"])
    await conn.commit()
    await media_service.begin_processing(
        processing_attempt_id=attempt_id,
        claim_token=media_claim_token,
        repository=media_repository,
        conn=conn,
    )
    await conn.commit()
    await media_service.accept_ingest_completion(
        processing_attempt_id=attempt_id,
        claim_token=media_claim_token,
        execution_kind="encode_transcode",
        storage_locator="private/cg11-2/attempt/source.mkv",
        storage_version="version-1",
        sha256_digest="3" * 64,
        byte_count=1024,
        repository=media_repository,
        conn=conn,
    )
    await conn.commit()
    await media_service.accept_output_family(
        processing_attempt_id=attempt_id,
        claim_token=media_claim_token,
        output_members=_output_members(),
        repository=media_repository,
        conn=conn,
    )
    await conn.commit()

    validation_claim = await media_repository.claim_next_postprocessing(conn=conn)
    assert validation_claim is not None
    validation_claim_token = str(validation_claim["validation_claim_token"])
    await conn.commit()
    readiness = _readiness(media_id, attempt_id)
    validated = await media_service.accept_validation(
        media_id=media_id,
        attempt_id=attempt_id,
        validation_claim_token=validation_claim_token,
        toolchain_version="ffmpeg-test-build-v1",
        evidence=readiness,
        repository=media_repository,
        conn=conn,
    )
    validation_evidence_id = str(validated.validation_evidence_id)
    await conn.commit()

    delivery_claim = await media_repository.claim_next_postprocessing(conn=conn)
    assert delivery_claim is not None
    await conn.commit()
    ready = await media_service.accept_ready(
        media_id=media_id,
        attempt_id=attempt_id,
        validation_evidence_id=validation_evidence_id,
        validation_claim_token=str(delivery_claim["validation_claim_token"]),
        evidence=readiness,
        repository=media_repository,
        conn=conn,
    )
    assert ready.media is not None
    assert ready.media.state == "ready"
    await conn.commit()

    row = await (
        await conn.execute(
            """
            select artifact.gathering_id::text as gathering_id,
                   artifact.recording_id::text as recording_id,
                   artifact.completed_recording_version,
                   artifact.id::text as recording_artifact_id
            from app.gathering_recording_artifacts artifact
            where artifact.id = %s::uuid
            """,
            (artifact_id,),
        )
    ).fetchone()
    assert row is not None
    return ReplaySourceLineage(
        gathering_id=str(row["gathering_id"]),
        recording_id=str(row["recording_id"]),
        completed_recording_version=int(row["completed_recording_version"]),
        recording_artifact_id=str(row["recording_artifact_id"]),
        media_id=media_id,
    )


async def create_replay(
    conn: psycopg.AsyncConnection[dict[str, Any]],
    lineage: ReplaySourceLineage,
    *,
    request_id: str | None = None,
    fingerprint: str | None = None,
) -> dict[str, Any]:
    """Create one Replay identity through the real adapter."""

    result = await replay_repository.accept_or_reuse_replay_creation(
        **lineage.as_lineage(),
        request_id=request_id or f"cg11-2-{uuid4().hex[:12]}",
        request_fingerprint=fingerprint or ("a" * 64),
        entity_state="hidden",
        authority_version=1,
        policy_version="replay_lifecycle_authority_v1",
        conn=conn,
    )
    await conn.commit()
    return result


@contextmanager
def _expect_substrate_refusal(*errors: type[Exception]):
    with pytest.raises(errors or (RaiseException,)):
        yield


# --------------------------------------------------------------------------
# One database for the file.  Applying 150 slots per test would dominate the
# runtime and prove nothing extra: every test seeds its own Gathering, and the
# cardinality key is `gathering_id`, so the tests do not collide.
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def replay_database():
    with isolated_replay_database() as database_conninfo:
        yield database_conninfo


@pytest.fixture
async def seeded(replay_database):
    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        yield conn, lineage
    finally:
        await conn.close()


# --------------------------------------------------------------------------
# §11 requirement 1 — one identity per Gathering, refused by the substrate
# --------------------------------------------------------------------------


async def test_second_replay_identity_is_refused_by_the_substrate(seeded) -> None:
    conn, lineage = seeded
    first = await create_replay(conn, lineage)
    assert first["inserted"] is True

    # Not through the service, and not through the adapter's own conflict
    # handling: straight at the relation, so what refuses is the constraint.
    with pytest.raises(UniqueViolation):
        await conn.execute(
            """
            insert into app.gathering_replays (
              id, gathering_id, recording_id, completed_recording_version,
              recording_artifact_id, media_id, creation_envelope_id,
              created_event_id, request_id, request_fingerprint
            ) values (
              gen_random_uuid(), %s::uuid, %s::uuid, %s, %s::uuid, %s::uuid,
              gen_random_uuid(), gen_random_uuid(), 'second', %s
            )
            """,
            (
                lineage.gathering_id,
                lineage.recording_id,
                lineage.completed_recording_version,
                lineage.recording_artifact_id,
                lineage.media_id,
                "b" * 64,
            ),
        )
    await conn.rollback()

    count = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert count["n"] == 1


# --------------------------------------------------------------------------
# §11 requirement 2 — a tombstone still admits no identity
# --------------------------------------------------------------------------


async def test_a_gathering_carrying_only_a_tombstone_admits_no_identity(
    seeded,
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    # Walk the contract's destruction chain to the tombstone:
    # hidden -> removed -> deleted (contract:287-320).
    for state in ("removed", "deleted"):
        await conn.execute(
            "update app.gathering_replays set entity_state = %s, "
            "authority_version = authority_version + 1 where id = %s::uuid",
            (state, replay_id),
        )
    await conn.commit()

    tombstone = await (
        await conn.execute(
            "select entity_state, deleted_at, gathering_id::text as gathering_id, "
            "recording_id::text as recording_id, media_id::text as media_id "
            "from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    assert tombstone["entity_state"] == "deleted"
    assert tombstone["deleted_at"] is not None

    # The row is gone as an active Replay but present as a tombstone, so the
    # unique key is still taken.  That is the whole of §4.1's "including deleted
    # tombstone": there is no second relation to consult.
    with pytest.raises(UniqueViolation):
        await conn.execute(
            """
            insert into app.gathering_replays (
              id, gathering_id, recording_id, completed_recording_version,
              recording_artifact_id, media_id, creation_envelope_id,
              created_event_id, request_id, request_fingerprint
            ) values (
              gen_random_uuid(), %s::uuid, %s::uuid, %s, %s::uuid, %s::uuid,
              gen_random_uuid(), gen_random_uuid(), 'after-tombstone', %s
            )
            """,
            (
                lineage.gathering_id,
                lineage.recording_id,
                lineage.completed_recording_version,
                lineage.recording_artifact_id,
                lineage.media_id,
                "c" * 64,
            ),
        )
    await conn.rollback()


async def test_the_tombstone_row_cannot_be_physically_deleted(seeded) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    # Identity nonreuse is only true if the row cannot leave: a delete would
    # free the unique key and re-admit a second identity.
    with pytest.raises(RaiseException):
        await conn.execute(
            "delete from app.gathering_replays where id = %s::uuid", (replay_id,)
        )
    await conn.rollback()

    with pytest.raises(RaiseException):
        await conn.execute(
            "delete from app.gathering_replay_creation_envelopes "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    await conn.rollback()


# --------------------------------------------------------------------------
# §11 requirement 3 — the five lineage fields cannot be rewritten
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "gathering_id",
        "recording_id",
        "completed_recording_version",
        "recording_artifact_id",
        "media_id",
    ],
)
async def test_lineage_fields_cannot_be_rewritten_after_accepted_creation(
    seeded, field: str
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    replacement = (
        lineage.completed_recording_version + 1
        if field == "completed_recording_version"
        else str(uuid4())
    )
    cast = "" if field == "completed_recording_version" else "::uuid"

    # The refusal must come from the trigger, not from a foreign key that
    # happens to have nothing to point at: a rewrite to a *valid* other value
    # would be exactly the "materially different source silently replacing an
    # accepted one" that §4.2 forbids.
    with pytest.raises(RaiseException) as raised:
        await conn.execute(
            f"update app.gathering_replays "
            f"set {field} = %s{cast}, authority_version = authority_version + 1 "
            f"where id = %s::uuid",
            (replacement, replay_id),
        )
    assert "source lineage are immutable" in str(raised.value)
    await conn.rollback()


async def test_the_five_immutable_fields_are_the_registered_five(seeded) -> None:
    conn, lineage = seeded
    await create_replay(conn, lineage)

    # The substrate's columns and the frozen registration name the same five.
    assert set(lineage.as_lineage()) == set(
        replay_repository.IMMUTABLE_LINEAGE_FIELDS
    )
    columns = await (
        await conn.execute(
            "select column_name from information_schema.columns "
            "where table_schema = 'app' and table_name = 'gathering_replays'"
        )
    ).fetchall()
    names = {row["column_name"] for row in columns}
    assert set(replay_repository.IMMUTABLE_LINEAGE_FIELDS) <= names


# --------------------------------------------------------------------------
# §11 requirement 4 — initial version 1, then exactly one, monotonically
# --------------------------------------------------------------------------


async def test_authority_version_starts_at_one_and_advances_by_exactly_one(
    seeded,
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]
    assert created["authority_version"] == 1

    for expected in (2, 3):
        await conn.execute(
            "update app.gathering_replays set authority_version = "
            "authority_version + 1 where id = %s::uuid",
            (replay_id,),
        )
        row = await (
            await conn.execute(
                "select authority_version from app.gathering_replays "
                "where id = %s::uuid",
                (replay_id,),
            )
        ).fetchone()
        assert row["authority_version"] == expected
    await conn.commit()


@pytest.mark.parametrize("step", [0, 2, -1])
async def test_authority_version_refuses_any_step_other_than_one(
    seeded, step: int
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    with pytest.raises(RaiseException) as raised:
        await conn.execute(
            "update app.gathering_replays set authority_version = "
            "authority_version + %s where id = %s::uuid",
            (step, replay_id),
        )
    assert "increase by exactly one" in str(raised.value)
    await conn.rollback()


async def test_illegal_lifecycle_transitions_are_refused(seeded) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    # `hidden -> deleted` skips the chain the contract requires
    # (hidden -> removed -> deleted, contract:287-320).
    with pytest.raises(RaiseException) as raised:
        await conn.execute(
            "update app.gathering_replays set entity_state = 'deleted', "
            "authority_version = authority_version + 1 where id = %s::uuid",
            (replay_id,),
        )
    assert "illegal canonical Replay lifecycle transition" in str(raised.value)
    await conn.rollback()


async def test_reconciliation_exits_only_to_the_last_proven_state(seeded) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    async def advance(state: str) -> None:
        await conn.execute(
            "update app.gathering_replays set entity_state = %s, "
            "authority_version = authority_version + 1 where id = %s::uuid",
            (state, replay_id),
        )

    await advance("published")
    await advance("reconciliation_required")
    await conn.commit()

    # RP.5 permits exit "only to the last proven safe ... state or a proven
    # terminal result" (contract:281).  `published` was proven; `archived` was
    # not, and guessing it is exactly what reconciliation exists to prevent.
    with pytest.raises(RaiseException):
        await advance("archived")
    await conn.rollback()

    await advance("published")
    await conn.commit()
    row = await (
        await conn.execute(
            "select entity_state, last_proven_entity_state from "
            "app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    assert row["entity_state"] == "published"
    assert row["last_proven_entity_state"] == "published"


# --------------------------------------------------------------------------
# §11 requirement 5 — deleted is terminal and preserves the tombstone
# --------------------------------------------------------------------------


async def test_deleted_is_terminal_and_preserves_lineage_version_and_history(
    seeded,
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    for state in ("removed", "deleted"):
        await conn.execute(
            "update app.gathering_replays set entity_state = %s, "
            "authority_version = authority_version + 1 where id = %s::uuid",
            (state, replay_id),
        )
    await conn.commit()

    tombstone = await (
        await conn.execute(
            "select entity_state, authority_version, gathering_id::text as "
            "gathering_id, recording_id::text as recording_id, "
            "completed_recording_version, recording_artifact_id::text as "
            "recording_artifact_id, media_id::text as media_id, "
            "created_event_id::text as created_event_id "
            "from app.gathering_replays where id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()

    # The minimum permitted lineage and version survive deletion intact.
    assert tombstone["entity_state"] == "deleted"
    assert tombstone["authority_version"] == 3
    assert tombstone["gathering_id"] == lineage.gathering_id
    assert tombstone["recording_id"] == lineage.recording_id
    assert (
        tombstone["completed_recording_version"]
        == lineage.completed_recording_version
    )
    assert tombstone["recording_artifact_id"] == lineage.recording_artifact_id
    assert tombstone["media_id"] == lineage.media_id

    binding = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replay_source_binding_events "
            "where replay_id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    assert binding["n"] == 1

    # Terminal means no exit at all, not even back to `removed`.
    for attempt in ("removed", "hidden", "published", "archived"):
        with pytest.raises(RaiseException) as raised:
            await conn.execute(
                "update app.gathering_replays set entity_state = %s, "
                "authority_version = authority_version + 1 where id = %s::uuid",
                (attempt, replay_id),
            )
        assert "tombstone is terminal" in str(raised.value)
        await conn.rollback()


# --------------------------------------------------------------------------
# §11 requirement 8 — each of the six histories appends and refuses rewrites
# --------------------------------------------------------------------------


async def test_exactly_six_append_only_replay_histories_exist(seeded) -> None:
    conn, _ = seeded
    rows = await (
        await conn.execute(
            """
            select c.relname as table_name
            from pg_trigger t
            join pg_class c on c.oid = t.tgrelid
            join pg_proc p on p.oid = t.tgfoid
            join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'app'
              and not t.tgisinternal
              and p.proname =
                'reject_canonical_gathering_replay_append_only_mutation'
            """
        )
    ).fetchall()
    assert sorted(row["table_name"] for row in rows) == sorted(REPLAY_HISTORIES)


@pytest.mark.parametrize("history", REPLAY_HISTORIES)
async def test_each_history_refuses_update_and_delete(
    seeded, history: str
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    await _seed_history_row(conn, history, lineage=lineage, replay_id=replay_id)
    await conn.commit()

    row = await (
        await conn.execute(
            f"select id::text as id from app.{history} "
            "where gathering_id = %s::uuid limit 1",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert row is not None, f"{history} accepted no append"

    # `occurred_at` rather than a more interesting column, because it is the one
    # column all six histories share and it carries no check constraint of its
    # own: what must refuse the write is the append-only trigger, not a column
    # that happened not to exist on one of the six.
    with pytest.raises(RaiseException) as updated:
        await conn.execute(
            f"update app.{history} set occurred_at = now() where id = %s::uuid",
            (row["id"],),
        )
    assert "append-only canonical Replay history" in str(updated.value)
    await conn.rollback()

    with pytest.raises(RaiseException) as deleted:
        await conn.execute(
            f"delete from app.{history} where id = %s::uuid", (row["id"],)
        )
    assert "append-only canonical Replay history" in str(deleted.value)
    await conn.rollback()


async def _seed_history_row(
    conn: psycopg.AsyncConnection[dict[str, Any]],
    history: str,
    *,
    lineage: ReplaySourceLineage,
    replay_id: str,
) -> None:

    if history in {
        "gathering_replay_creation_events",
        "gathering_replay_source_binding_events",
    }:
        return

    if history == "gathering_replay_lifecycle_events":
        await conn.execute(
            """
            insert into app.gathering_replay_lifecycle_events (
              event_scope, replay_id, gathering_id, event_sequence, event_type,
              from_state, to_state, authority_version
            ) values (
              'entity', %s::uuid, %s::uuid,
              (select coalesce(max(event_sequence), 0) + 1
                 from app.gathering_replay_lifecycle_events
                where gathering_id = %s::uuid),
              'lifecycle_transition', 'hidden', 'published', 2
            )
            """,
            (replay_id, lineage.gathering_id, lineage.gathering_id),
        )
        return

    if history == "gathering_replay_publication_events":
        await conn.execute(
            """
            insert into app.gathering_replay_publication_events (
              replay_id, gathering_id, event_sequence, event_type,
              from_state, to_state, authority_version
            ) values (%s::uuid, %s::uuid, 1, 'publish', 'hidden', 'published', 2)
            """,
            (replay_id, lineage.gathering_id),
        )
        return

    column = (
        "display_metadata_accepted"
        if history == "gathering_replay_metadata_events"
        else "ordering_accepted"
    )
    await conn.execute(
        f"""
        insert into app.{history} (
          replay_id, gathering_id, event_sequence, event_type, authority_version
        ) values (%s::uuid, %s::uuid, 1, %s, 2)
        """,
        (replay_id, lineage.gathering_id, column),
    )


async def test_creation_and_source_binding_history_is_written_by_acceptance(
    seeded,
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    binding = await (
        await conn.execute(
            "select event_type, authority_version, gathering_id::text as "
            "gathering_id, recording_id::text as recording_id, "
            "completed_recording_version, recording_artifact_id::text as "
            "recording_artifact_id, media_id::text as media_id "
            "from app.gathering_replay_source_binding_events "
            "where replay_id = %s::uuid",
            (replay_id,),
        )
    ).fetchall()
    assert len(binding) == 1
    # `created` is an immutable event, never an entity state
    # (gathering_replay_entry.py:70).
    assert binding[0]["event_type"] == "created"
    assert binding[0]["authority_version"] == 1
    # The recorded lineage is the identity's lineage, bound field for field.
    for field, value in lineage.as_lineage().items():
        assert binding[0][field] == value

    events = await (
        await conn.execute(
            "select event_type, resulting_envelope_state from "
            "app.gathering_replay_creation_events e "
            "join app.gathering_replay_creation_envelopes v "
            "  on v.id = e.envelope_id "
            "where v.gathering_id = %s::uuid order by e.event_sequence",
            (lineage.gathering_id,),
        )
    ).fetchall()
    assert [row["event_type"] for row in events][-1] == "accepted"


async def test_the_source_binding_history_cannot_disagree_with_the_identity(
    seeded,
) -> None:
    conn, lineage = seeded
    created = await create_replay(conn, lineage)
    replay_id = created["envelope"]["replay_id"]

    # Two constraints hold this shut, and both are worth naming.
    #
    # First, uniqueness: exactly one binding event per identity, forever. A
    # divergent *second* row is refused before its lineage is even considered.
    with pytest.raises(UniqueViolation):
        await conn.execute(
            """
            insert into app.gathering_replay_source_binding_events (
              replay_id, envelope_id, gathering_id, recording_id,
              completed_recording_version, recording_artifact_id, media_id,
              request_id, request_fingerprint
            ) values (
              %s::uuid,
              (select creation_envelope_id from app.gathering_replays
                where id = %s::uuid),
              %s::uuid, %s::uuid, %s, %s::uuid, %s::uuid, 'divergent', %s
            )
            """,
            (
                replay_id,
                replay_id,
                lineage.gathering_id,
                str(uuid4()),
                lineage.completed_recording_version,
                lineage.recording_artifact_id,
                lineage.media_id,
                "d" * 64,
            ),
        )
    await conn.rollback()

    # Second, the composite foreign key: the binding's six columns reference the
    # identity's six, so a row whose lineage differs from the identity it names
    # has no referent at all. Uniqueness above means no *second* row can ever
    # reach this check, which is exactly why it is asserted structurally rather
    # than by trying to insert one.
    definition = await (
        await conn.execute(
            """
            select pg_get_constraintdef(c.oid) as definition
            from pg_constraint c
            join pg_class t on t.oid = c.conrelid
            join pg_namespace n on n.oid = t.relnamespace
            where n.nspname = 'app'
              and t.relname = 'gathering_replay_source_binding_events'
              and c.conname =
                'gathering_replay_source_binding_events_replay_fkey'
            """
        )
    ).fetchone()
    assert definition is not None, "the composite lineage foreign key must exist"
    for field in ("replay_id", *replay_repository.IMMUTABLE_LINEAGE_FIELDS):
        assert field in definition["definition"], (field, definition["definition"])
    assert "app.gathering_replays" in definition["definition"]


# --------------------------------------------------------------------------
# No Row Level Security, on any of the eight relations (§2.2 of the plan).
# --------------------------------------------------------------------------


async def test_no_replay_relation_carries_row_level_security(seeded) -> None:
    conn, _ = seeded
    rows = await (
        await conn.execute(
            """
            select c.relname as table_name, c.relrowsecurity
            from pg_class c
            join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'app' and c.relname like 'gathering_replay%'
            """
        )
    ).fetchall()
    assert rows, "the Replay relations must exist"
    assert [row["table_name"] for row in rows if row["relrowsecurity"]] == []
