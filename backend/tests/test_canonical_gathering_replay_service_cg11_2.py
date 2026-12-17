
from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.repositories import gathering_replay_persistence as replay_repository
from app.repositories import gathering_replays
from app.services import gathering_replay_service as service

from .test_canonical_recording_artifact_real_schema_rp3i import (
    _seed_product_home,
    _seed_recording_lineage,
)
from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    isolated_replay_database,
    seed_ready_media,
)


pytestmark = pytest.mark.anyio("asyncio")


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


def adapter() -> replay_repository.PostgresBackendGatheringReplayRepository:
    return replay_repository.PostgresBackendGatheringReplayRepository()


# --------------------------------------------------------------------------
# §11 requirement 9 — `_replay_identity_presence` reports real substrate truth
# --------------------------------------------------------------------------


async def test_identity_presence_reports_absence_before_any_creation(
    seeded,
) -> None:
    conn, lineage = seeded
    basis = await gathering_replays.load_replay_creation_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    assert basis is not None
    # Absent, and measured rather than assumed: this is the case the constant
    # stub used to return for every input.
    assert basis["replay_identity_exists"] is False
    assert basis["replay_tombstone_exists"] is False
    await conn.rollback()


async def test_identity_presence_reports_a_live_identity(seeded) -> None:
    conn, lineage = seeded
    await create_replay(conn, lineage)

    basis = await gathering_replays.load_replay_creation_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    assert basis["replay_identity_exists"] is True
    assert basis["replay_tombstone_exists"] is False
    await conn.rollback()


async def test_identity_presence_distinguishes_a_tombstone_from_an_identity(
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

    basis = await gathering_replays.load_replay_creation_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    # Two readings of one row, and they are not the same reading: a tombstone is
    # not a live identity, and the creation gate rejects on either.
    assert basis["replay_identity_exists"] is False
    assert basis["replay_tombstone_exists"] is True
    await conn.rollback()


async def test_the_basis_read_locks_request_and_intake_too(seeded) -> None:
    conn, lineage = seeded
    # §8.4, decided: the lock covers the two relations creation-gate point 4
    # reads and nothing else locked.
    assert (
        "for update of gathering, recording, artifact, media, request, intake"
        in gathering_replays._REPLAY_CREATION_BASIS_SELECT
    )
    basis = await gathering_replays.load_replay_creation_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    # The three fields that come only from `request` and `intake`, at the values
    # the real pipeline actually produces. `receiver_accepted` is Artifact's own
    # vocabulary (V2_0131:1084-1092) and is read here unmapped: §9 forbids
    # Replay Authority from status-mapping upstream truth.
    assert basis["promotion_request_state"] == "receiver_accepted"
    assert basis["promotion_readiness_decision_outcome"] == "promotion_ready"
    assert basis["intake_result"] == "accepted"
    await conn.rollback()


# --------------------------------------------------------------------------
# §11 requirement 6 — one envelope, one result, `inserted` false the second time
# --------------------------------------------------------------------------


async def test_exact_redelivery_converges_on_one_envelope_and_one_identity(
    seeded,
) -> None:
    conn, lineage = seeded
    request_id = f"cg11-2-redelivery-{uuid4().hex[:8]}"

    first = await create_replay(conn, lineage, request_id=request_id)
    second = await create_replay(conn, lineage, request_id=request_id)

    assert first["inserted"] is True
    assert second["inserted"] is False
    assert second["idempotent"] is True
    assert first["envelope"]["replay_id"] == second["envelope"]["replay_id"]
    assert first["envelope"]["envelope_id"] == second["envelope"]["envelope_id"]
    assert second["entity_state"] == "hidden"
    assert second["authority_version"] == 1

    for relation, expected in (
        ("gathering_replays", 1),
        ("gathering_replay_creation_envelopes", 1),
        ("gathering_replay_source_binding_events", 1),
    ):
        row = await (
            await conn.execute(
                f"select count(*) as n from app.{relation} "
                "where gathering_id = %s::uuid",
                (lineage.gathering_id,),
            )
        ).fetchone()
        assert row["n"] == expected, relation


async def test_a_materially_different_request_is_inconclusive_not_a_second_identity(
    seeded,
) -> None:
    conn, lineage = seeded
    await create_replay(conn, lineage, fingerprint="a" * 64)

    conflicted = await replay_repository.accept_or_reuse_replay_creation(
        **lineage.as_lineage(),
        request_id=f"cg11-2-other-{uuid4().hex[:8]}",
        request_fingerprint="b" * 64,
        entity_state="hidden",
        authority_version=1,
        policy_version="replay_lifecycle_authority_v1",
        conn=conn,
    )
    # The port reports a conflict; the service turns that into envelope-scoped
    # `reconciliation_required` (gathering_replay_service.py:418-433). It is
    # never a sixth envelope state and never a second identity.
    assert conflicted == {"conflict": True}
    await conn.rollback()

    row = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert row["n"] == 1


# --------------------------------------------------------------------------
# The service driving the real adapter, end to end.
# --------------------------------------------------------------------------


async def test_creation_gate_point_four_now_passes_against_the_real_substrate(
    seeded,
) -> None:

    conn, lineage = seeded
    basis = await gathering_replays.load_replay_creation_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )

    # Every gate input, measured against real upstream truth.
    assert basis["replay_identity_exists"] is False
    assert basis["replay_tombstone_exists"] is False
    assert basis["recording_state"] == "completed"
    assert basis["artifact_state"] == "promotion_ready"
    assert basis["media_state"] == "ready"
    assert basis["intake_result"] == "accepted"
    assert basis["promotion_readiness_decision_outcome"] == "promotion_ready"
    assert basis["recording_authority_version"] == (
        basis["completed_recording_version"]
    )
    assert basis["artifact_promotion_ready_version"] == (
        basis["promotion_ready_version"]
    )
    assert basis["registration_artifact_id"] == lineage.recording_artifact_id
    assert basis["registration_gathering_id"] == lineage.gathering_id
    assert basis["registration_recording_id"] == lineage.recording_id
    assert bool(basis["artifact_unresolved_conflict"]) is False
    assert bool(basis["intake_unresolved_conflict"]) is False

    assert basis["promotion_request_state"] == "receiver_accepted"

    result = await service.request_replay_creation(
        gathering_id=lineage.gathering_id,
        request_id=f"cg11-2-gate4-{uuid4().hex[:8]}",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()

    # The full accepted shape `_accepted_result` builds (`:523-552`), not merely
    # the absence of an exception.
    assert result.disposition == "replay_created"
    assert result.idempotent is False
    assert result.entity_state == service.ACCEPTED_CREATION_ENTITY_STATE == "hidden"
    assert result.authority_version == service.INITIAL_REPLAY_AUTHORITY_VERSION == 1
    assert result.envelope.envelope_state == "accepted"
    assert result.envelope.replay_id is not None
    assert result.envelope.gathering_id == lineage.gathering_id
    assert result.lineage == service.ReplayCreationLineage(**lineage.as_lineage())

    # The acceptance is durable evidence, and an identity actually landed.
    envelope = await (
        await conn.execute(
            "select envelope_state, reason_code, replay_id::text as replay_id "
            "from app.gathering_replay_creation_envelopes "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert envelope["envelope_state"] == "accepted"
    assert envelope["reason_code"] is None
    assert envelope["replay_id"] == result.envelope.replay_id

    replay = await (
        await conn.execute(
            "select id::text as id, entity_state, authority_version, "
            "gathering_id::text as gathering_id, recording_id::text as "
            "recording_id, completed_recording_version, "
            "recording_artifact_id::text as recording_artifact_id, "
            "media_id::text as media_id "
            "from app.gathering_replays where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchall()
    assert len(replay) == 1
    assert replay[0]["id"] == result.envelope.replay_id
    assert replay[0]["entity_state"] == "hidden"
    assert replay[0]["authority_version"] == 1
    for field, value in lineage.as_lineage().items():
        assert replay[0][field] == value


async def test_a_second_request_is_refused_by_creation_gate_point_one(
    seeded,
) -> None:
    conn, lineage = seeded
    # Created through the adapter, because the service's own gate cannot reach
    # acceptance -- see the test above.
    await create_replay(conn, lineage)

    # Worth stating plainly, because it differs from what the CG.11.1 test
    # double showed. Against a real substrate `_replay_identity_presence` now
    # reports the identity, so gate point 1
    # (gathering_replay_service.py:227-230) refuses a second *sequential*
    # request before `accept_or_reuse_replay_creation` is ever reached. The
    # reuse path is therefore the concurrency path, not the sequential
    # redelivery path -- which is precisely what §11 requirement 7 exercises.
    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id=lineage.gathering_id,
            request_id=f"cg11-2-second-{uuid4().hex[:8]}",
            repository=adapter(),
            conn=conn,
        )
    assert str(raised.value) == "replay_creation_identity_already_exists"
    await conn.commit()

    row = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert row["n"] == 1


async def test_a_tombstone_also_refuses_a_later_request(seeded) -> None:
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

    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id=lineage.gathering_id,
            request_id=f"cg11-2-after-tombstone-{uuid4().hex[:8]}",
            repository=adapter(),
            conn=conn,
        )
    assert str(raised.value) == "replay_creation_identity_already_exists"
    await conn.commit()


async def test_an_incomplete_upstream_chain_is_rejected_without_an_identity(
    replay_database,
) -> None:
    """Deterministic rejection on the basis read (`:369-381`), recorded durably.

    The Gathering exists; its Recording never completed, so there is no
    Artifact, no registration and no Media, and the basis join returns nothing.
    """

    with psycopg.connect(
        replay_database, autocommit=True, row_factory=dict_row
    ) as seed_conn:
        teacher_id, classroom_id = _seed_product_home(seed_conn)
        incomplete = _seed_recording_lineage(
            seed_conn,
            teacher_id=teacher_id,
            classroom_id=classroom_id,
            completed=False,
        )

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        with pytest.raises(service.ReplayCreationRejectedError) as raised:
            await service.request_replay_creation(
                gathering_id=incomplete.gathering_id,
                request_id=f"cg11-2-reject-{uuid4().hex[:8]}",
                repository=adapter(),
                conn=conn,
            )
        assert str(raised.value) == "replay_creation_basis_not_found"
        await conn.commit()

        envelope = await (
            await conn.execute(
                "select envelope_state, reason_code, replay_id from "
                "app.gathering_replay_creation_envelopes "
                "where gathering_id = %s::uuid",
                (incomplete.gathering_id,),
            )
        ).fetchone()
        assert envelope["envelope_state"] == "rejected"
        assert envelope["reason_code"] == "replay_creation_basis_not_found"
        assert envelope["replay_id"] is None

        row = await (
            await conn.execute(
                "select count(*) as n from app.gathering_replays "
                "where gathering_id = %s::uuid",
                (incomplete.gathering_id,),
            )
        ).fetchone()
        assert row["n"] == 0
    finally:
        await conn.close()


async def test_an_envelope_cannot_be_recorded_for_a_gathering_that_does_not_exist(
    seeded,
) -> None:

    conn, _ = seeded
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        await service.request_replay_creation(
            gathering_id=str(uuid4()),
            request_id=f"cg11-2-unknown-{uuid4().hex[:8]}",
            repository=adapter(),
            conn=conn,
        )
    await conn.rollback()


async def test_accepted_cancellation_leaves_replay_absent(seeded) -> None:
    conn, lineage = seeded
    envelope = await service.cancel_replay_creation(
        gathering_id=lineage.gathering_id,
        request_id=f"cg11-2-cancel-{uuid4().hex[:8]}",
        reason_code="replay_creation_cancelled_by_requester",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()
    assert envelope.envelope_state == "cancelled"
    assert envelope.replay_id is None

    row = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert row["n"] == 0

    states = await (
        await conn.execute(
            "select envelope_state, reason_code from "
            "app.gathering_replay_creation_envelopes "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchall()
    assert [row["envelope_state"] for row in states] == ["cancelled"]
    assert states[0]["reason_code"] == "replay_creation_cancelled_by_requester"


async def test_envelope_scoped_reconciliation_is_recorded_and_resolved(
    seeded,
) -> None:
    conn, lineage = seeded
    request_id = f"cg11-2-recon-{uuid4().hex[:8]}"

    envelope = await replay_repository.require_creation_reconciliation(
        gathering_id=lineage.gathering_id,
        request_id=request_id,
        request_fingerprint="e" * 64,
        reason_code="replay_creation_commit_evidence_inconclusive",
        conn=conn,
    )
    await conn.commit()
    assert envelope["envelope_state"] == "reconciliation_required"
    assert envelope["replay_id"] is None

    resolved = await service.resolve_replay_creation_reconciliation(
        gathering_id=lineage.gathering_id,
        request_id=request_id,
        reason_code="replay_creation_reconciliation_resolved",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()
    # RP.5: exit only to the last proven safe pre-identity meaning, which before
    # acceptance is `creation_requested` (contract:281).
    assert resolved.envelope_state == "creation_requested"
    assert resolved.replay_id is None

    rows = await (
        await conn.execute(
            "select event_scope, event_type, replay_id, envelope_id "
            "from app.gathering_replay_lifecycle_events "
            "where gathering_id = %s::uuid order by event_sequence",
            (lineage.gathering_id,),
        )
    ).fetchall()
    assert [row["event_type"] for row in rows] == [
        "reconciliation_required",
        "reconciliation_resolved",
    ]
    for row in rows:
        assert row["event_scope"] == "envelope"
        assert row["replay_id"] is None
        assert row["envelope_id"] is not None

    row = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert row["n"] == 0
