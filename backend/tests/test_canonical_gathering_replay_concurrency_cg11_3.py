
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from app.repositories import (
    gathering_replay_publication_persistence as publication_repository,
)
from app.services import gathering_replay_publication_service as service
from app.services import live_lesson_closure_service

from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    ReplaySourceLineage,
    create_replay,
    isolated_replay_database,
    seed_ready_media,
)


pytestmark = pytest.mark.anyio("asyncio")


@dataclass(frozen=True, slots=True)
class _Closure:
    is_closed: bool
    unresolved_reason: str | None = None


def _closed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _resolve(*, gathering_id: str):  # noqa: ARG001
        return _Closure(is_closed=True)

    monkeypatch.setattr(
        live_lesson_closure_service, "resolve_lesson_closure", _resolve
    )


def adapter() -> publication_repository.PostgresGatheringReplayPublicationRepository:
    return publication_repository.PostgresGatheringReplayPublicationRepository()


@pytest.fixture(scope="module")
def replay_database():
    with isolated_replay_database() as database_conninfo:
        yield database_conninfo


@pytest.fixture
async def hidden_replay(replay_database):
    """One Gathering carrying a committed `hidden` Replay identity."""

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        await create_replay(conn, lineage)
        yield lineage
    finally:
        await conn.close()


async def _attempt(
    conninfo: str,
    lineage: ReplaySourceLineage,
    *,
    decision: str,
    barrier: asyncio.Barrier,
) -> Any:

    conn = await psycopg.AsyncConnection.connect(conninfo, row_factory=dict_row)
    try:
        # Force both transactions to be open before either writes. Without this
        # the two calls would very likely serialize by luck and the test would
        # prove nothing about concurrency.
        await conn.execute("select 1")
        await barrier.wait()
        try:
            result = await getattr(service, f"{decision}_replay")(
                gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
            )
            await conn.commit()
            return result
        except service.GatheringReplayPublicationError as rejection:
            await conn.rollback()
            return rejection
    finally:
        await conn.close()


async def _final(conninfo: str, gathering_id: str) -> dict[str, Any]:
    conn = await psycopg.AsyncConnection.connect(conninfo, row_factory=dict_row)
    try:
        state = await (
            await conn.execute(
                "select entity_state, authority_version from app.gathering_replays "
                "where gathering_id = %s::uuid",
                (gathering_id,),
            )
        ).fetchone()
        publication = await (
            await conn.execute(
                "select event_type, from_state, to_state from "
                "app.gathering_replay_publication_events "
                "where gathering_id = %s::uuid order by event_sequence",
                (gathering_id,),
            )
        ).fetchall()
        lifecycle = await (
            await conn.execute(
                "select event_type from app.gathering_replay_lifecycle_events "
                "where gathering_id = %s::uuid order by event_sequence",
                (gathering_id,),
            )
        ).fetchall()
        return {
            "state": dict(state),
            "publication": [dict(row) for row in publication],
            "lifecycle": [dict(row) for row in lifecycle],
        }
    finally:
        await conn.close()


async def test_concurrent_identical_publish_requests_converge_on_one_result(
    replay_database, hidden_replay, monkeypatch
) -> None:
    """Two publishes of the same `hidden` Replay: one transition, not two."""

    _closed(monkeypatch)
    barrier = asyncio.Barrier(2)

    first, second = await asyncio.gather(
        _attempt(replay_database, hidden_replay, decision="publish", barrier=barrier),
        _attempt(replay_database, hidden_replay, decision="publish", barrier=barrier),
    )

    accepted = [r for r in (first, second) if isinstance(r, service.ReplayPublicationResult)]
    refused = [r for r in (first, second) if isinstance(r, Exception)]
    assert len(accepted) == 1, (first, second)
    assert len(refused) == 1, (first, second)

    # The loser read the winner's committed state and was refused by the gate's
    # first condition, which is the fail-closed answer rather than a crash.
    assert isinstance(refused[0], service.ReplayPublicationRejectedError)
    assert str(refused[0]) == "replay_publication_not_hidden"

    assert accepted[0].from_state == "hidden"
    assert accepted[0].entity_state == "published"
    assert accepted[0].authority_version == 2

    final = await _final(replay_database, hidden_replay.gathering_id)
    # One version advance, not two: the refusal recorded nothing.
    assert final["state"] == {"entity_state": "published", "authority_version": 2}
    assert [e["event_type"] for e in final["publication"]] == ["publish"]
    assert [e["event_type"] for e in final["lifecycle"]] == ["lifecycle_transition"]


def _conflicting_pair() -> tuple[str, str]:

    sources = publication_repository.PERMITTED_SOURCE_STATES
    targets = publication_repository.DECISION_TARGET_STATE
    candidates = [
        (left, right)
        for left in sources
        for right in sources
        if left < right
        and "hidden" in sources[left]
        and "hidden" in sources[right]
        and targets[left] not in sources[right]
        and targets[right] not in sources[left]
    ]
    assert candidates, sources
    return candidates[0]


async def test_concurrent_conflicting_decisions_produce_one_transition(
    replay_database, hidden_replay, monkeypatch
) -> None:

    _closed(monkeypatch)
    left, right = _conflicting_pair()
    barrier = asyncio.Barrier(2)
    first, second = await asyncio.gather(
        _attempt(replay_database, hidden_replay, decision=left, barrier=barrier),
        _attempt(replay_database, hidden_replay, decision=right, barrier=barrier),
    )

    accepted = [
        r for r in (first, second) if isinstance(r, service.ReplayPublicationResult)
    ]
    refused = [r for r in (first, second) if isinstance(r, Exception)]
    assert len(accepted) == 1, (left, right, first, second)
    assert len(refused) == 1, (left, right, first, second)
    assert isinstance(refused[0], service.ReplayPublicationRejectedError)

    winner = accepted[0]
    loser = right if winner.decision == left else left
    assert str(refused[0]) == (
        "replay_publication_not_hidden"
        if loser == "publish"
        else f"replay_publication_transition_refused:{loser}"
    )

    assert winner.from_state == "hidden"
    assert winner.decision in {left, right}
    assert winner.entity_state == (
        publication_repository.DECISION_TARGET_STATE[winner.decision]
    )
    assert winner.authority_version == 2

    final = await _final(replay_database, hidden_replay.gathering_id)
    assert final["state"] == {
        "entity_state": winner.entity_state,
        "authority_version": 2,
    }
    assert [e["event_type"] for e in final["publication"]] == [winner.decision]
    assert final["publication"][0]["from_state"] == "hidden"
    assert final["publication"][0]["to_state"] == winner.entity_state
    assert [e["event_type"] for e in final["lifecycle"]] == ["lifecycle_transition"]
