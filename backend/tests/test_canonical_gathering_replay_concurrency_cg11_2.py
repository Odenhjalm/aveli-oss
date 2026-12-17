
from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.repositories import gathering_replay_persistence as replay_repository

from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    ReplaySourceLineage,
    isolated_replay_database,
    seed_ready_media,
)


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(scope="module")
def replay_database():
    with isolated_replay_database() as database_conninfo:
        yield database_conninfo


@pytest.fixture
async def lineage(replay_database):
    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        yield await seed_ready_media(replay_database, conn)
    finally:
        await conn.close()


async def _attempt_creation(
    conninfo: str,
    lineage: ReplaySourceLineage,
    *,
    request_id: str,
    fingerprint: str,
    barrier: asyncio.Barrier,
) -> dict[str, Any]:
    """One competing creation on its own connection and its own transaction."""

    conn = await psycopg.AsyncConnection.connect(conninfo, row_factory=dict_row)
    try:
        # Force both transactions to be open before either writes. Without this
        # the two calls would very likely serialize by luck and the test would
        # prove nothing about concurrency.
        await conn.execute("select 1")
        await barrier.wait()
        result = await replay_repository.accept_or_reuse_replay_creation(
            **lineage.as_lineage(),
            request_id=request_id,
            request_fingerprint=fingerprint,
            entity_state="hidden",
            authority_version=1,
            policy_version="replay_lifecycle_authority_v1",
            conn=conn,
        )
        await conn.commit()
        return result
    finally:
        await conn.close()


async def test_concurrent_identical_requests_converge_on_one_identity(
    replay_database, lineage
) -> None:
    request_id = f"cg11-2-concurrent-{uuid4().hex[:8]}"
    fingerprint = "a" * 64
    barrier = asyncio.Barrier(2)

    first, second = await asyncio.gather(
        _attempt_creation(
            replay_database,
            lineage,
            request_id=request_id,
            fingerprint=fingerprint,
            barrier=barrier,
        ),
        _attempt_creation(
            replay_database,
            lineage,
            request_id=request_id,
            fingerprint=fingerprint,
            barrier=barrier,
        ),
    )

    # Exactly one insert, whichever transaction won the index.
    inserted = [result for result in (first, second) if result.get("inserted")]
    reused = [result for result in (first, second) if not result.get("inserted")]
    assert len(inserted) == 1, (first, second)
    assert len(reused) == 1, (first, second)
    assert reused[0]["conflict"] is False
    assert reused[0]["idempotent"] is True

    # And both callers were told about the same identity.
    assert (
        inserted[0]["envelope"]["replay_id"] == reused[0]["envelope"]["replay_id"]
    )
    assert reused[0]["entity_state"] == "hidden"
    assert reused[0]["authority_version"] == 1

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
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

        # One `created` event, not two: the loser recorded no second creation.
        row = await (
            await conn.execute(
                "select count(*) as n from "
                "app.gathering_replay_creation_events e "
                "join app.gathering_replay_creation_envelopes v "
                "  on v.id = e.envelope_id "
                "where v.gathering_id = %s::uuid and e.event_type = 'accepted'",
                (lineage.gathering_id,),
            )
        ).fetchone()
        assert row["n"] == 1
    finally:
        await conn.close()


async def test_concurrent_conflicting_requests_create_no_second_identity(
    replay_database, lineage
) -> None:
    """Different evidence, run concurrently: at most one accepts, none duplicates."""

    barrier = asyncio.Barrier(2)
    first, second = await asyncio.gather(
        _attempt_creation(
            replay_database,
            lineage,
            request_id=f"cg11-2-race-a-{uuid4().hex[:8]}",
            fingerprint="a" * 64,
            barrier=barrier,
        ),
        _attempt_creation(
            replay_database,
            lineage,
            request_id=f"cg11-2-race-b-{uuid4().hex[:8]}",
            fingerprint="b" * 64,
            barrier=barrier,
        ),
        return_exceptions=True,
    )

    results = [r for r in (first, second) if isinstance(r, dict)]
    assert len(results) == 2, (first, second)
    accepted = [r for r in results if not r.get("conflict")]
    conflicted = [r for r in results if r.get("conflict")]

    # One identity accepted; the materially different one is inconclusive, which
    # the service records as envelope-scoped `reconciliation_required`. Never a
    # second identity, never a replacement.
    assert len(accepted) == 1, results
    assert len(conflicted) == 1, results
    assert conflicted[0] == {"conflict": True}

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        row = await (
            await conn.execute(
                "select count(*) as n, min(request_fingerprint) as fingerprint "
                "from app.gathering_replays where gathering_id = %s::uuid",
                (lineage.gathering_id,),
            )
        ).fetchone()
        assert row["n"] == 1
        # The surviving identity kept the evidence it was created with.
        assert row["fingerprint"] == accepted[0]["envelope"]["request_fingerprint"]
    finally:
        await conn.close()
