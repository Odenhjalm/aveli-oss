
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import RaiseException
from psycopg.rows import dict_row

from app.repositories import gathering_recording_media as media_repository
from app.repositories import gathering_replay_creation_candidates as candidates_repo
from app.repositories import gathering_replay_persistence as creation_repository
from app.repositories import (
    gathering_replay_publication_persistence as publication_repository,
)
from app.repositories import live_lesson_closure as closure_repo
from app.services import gathering_recording_media_service as media_service
from app.services import gathering_replay_creation_trigger_worker as trigger_worker
from app.services import gathering_replay_publication_service as service
from app.services import live_lesson_closure_service

from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    isolated_replay_database,
    seed_ready_media,
)
from .test_canonical_recording_artifact_real_schema_rp3i import _seed_product_home


pytestmark = pytest.mark.anyio("asyncio")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SERVICE_PATH = BACKEND_ROOT / "app/services/gathering_replay_publication_service.py"
PERSISTENCE_PATH = (
    BACKEND_ROOT / "app/repositories/gathering_replay_publication_persistence.py"
)


@dataclass(frozen=True, slots=True)
class _Closure:
    """The shape `resolve_lesson_closure` returns, reduced to what the gate reads."""

    is_closed: bool
    unresolved_reason: str | None = None


def _closure(monkeypatch: pytest.MonkeyPatch, *, closed: bool, reason: str | None = None):
    async def _resolve(*, gathering_id: str):  # noqa: ARG001
        return _Closure(is_closed=closed, unresolved_reason=reason)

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
async def published_ready(replay_database):
    """One Gathering with a `hidden` Replay over a `ready` Media."""

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        created = await create_replay(conn, lineage)
        yield conn, lineage, created["envelope"]["replay_id"]
    finally:
        await conn.close()


async def _state(conn: Any, gathering_id: str) -> dict[str, Any]:
    row = await (
        await conn.execute(
            "select entity_state, last_proven_entity_state, authority_version "
            "from app.gathering_replays where gathering_id = %s::uuid",
            (gathering_id,),
        )
    ).fetchone()
    return dict(row)


# --------------------------------------------------------------------------
# The six publication-gate conditions, each failing alone
# --------------------------------------------------------------------------


async def test_publication_accepts_when_all_six_conditions_are_proven(
    published_ready, monkeypatch
) -> None:
    conn, lineage, replay_id = published_ready
    _closure(monkeypatch, closed=True)

    result = await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    assert result.decision == "publish"
    assert result.from_state == "hidden"
    assert result.entity_state == "published"
    assert result.authority_version == 2
    assert result.replay_id == replay_id

    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == "published"
    # The trigger maintains this column; the service never writes it.
    assert after["last_proven_entity_state"] == "published"

    events = await (
        await conn.execute(
            "select event_type, from_state, to_state, authority_version "
            "from app.gathering_replay_publication_events "
            "where replay_id = %s::uuid order by event_sequence",
            (replay_id,),
        )
    ).fetchall()
    assert [e["event_type"] for e in events] == ["publish"]
    assert events[0]["from_state"] == "hidden"
    assert events[0]["to_state"] == "published"
    assert events[0]["authority_version"] == 2

    lifecycle = await (
        await conn.execute(
            "select event_scope, event_type, from_state, to_state "
            "from app.gathering_replay_lifecycle_events "
            "where replay_id = %s::uuid order by event_sequence",
            (replay_id,),
        )
    ).fetchall()
    assert [e["event_type"] for e in lifecycle] == ["lifecycle_transition"]
    assert lifecycle[0]["event_scope"] == "entity"


async def test_condition_1_refuses_when_the_replay_is_not_hidden(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)
    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    # A second publish departs from `published`, not `hidden`.
    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.publish_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == "replay_publication_not_hidden"
    await conn.rollback()


async def test_condition_2_refuses_when_the_source_binding_is_absent(
    published_ready, monkeypatch
) -> None:
    conn, lineage, replay_id = published_ready
    _closure(monkeypatch, closed=True)

    basis = await publication_repository.load_publication_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    assert basis["source_binding_event_type"] == "created"
    assert basis["bound_media_id"] == lineage.media_id

    broken = dict(basis)
    broken["source_binding_event_type"] = None
    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        service._validated_publication_basis(
            broken, closure_is_closed=True, closure_reason=None
        )
    assert str(raised.value) == "replay_publication_source_binding_missing"

    divergent = dict(basis)
    divergent["bound_media_id"] = str(uuid4())
    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        service._validated_publication_basis(
            divergent, closure_is_closed=True, closure_reason=None
        )
    assert str(raised.value) == "replay_publication_source_binding_conflict"
    await conn.rollback()


async def test_condition_3_refuses_when_current_media_is_not_ready(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    basis = await publication_repository.load_publication_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    assert basis["media_state"] == "ready"

    for state in ("reconciliation_required", "deleted", "processing"):
        moved = dict(basis)
        moved["media_state"] = state
        with pytest.raises(service.ReplayPublicationRejectedError) as raised:
            service._validated_publication_basis(
                moved, closure_is_closed=True, closure_reason=None
            )
        assert str(raised.value) == "replay_publication_media_not_ready", state
    await conn.rollback()


async def test_condition_4_is_consulted_and_currently_permits(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    assert service.ACCEPTED_REPLAY_PUBLICATION_POLICIES == ()

    _closure(monkeypatch, closed=True)
    result = await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    assert result.entity_state == "published"

    basis = await publication_repository.load_publication_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    monkeypatch.setattr(
        service, "ACCEPTED_REPLAY_PUBLICATION_POLICIES", ("retention_v1",)
    )
    probe = dict(basis)
    probe["entity_state"] = "hidden"
    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        service._validated_publication_basis(
            probe, closure_is_closed=True, closure_reason=None
        )
    assert str(raised.value) == (
        "replay_publication_policy_not_permitted:retention_v1"
    )
    await conn.rollback()


async def test_condition_5_refuses_while_the_live_broadcast_is_not_closed(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=False, reason="session_not_ended")

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.publish_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == "replay_publication_live_not_closed:session_not_ended"
    await conn.rollback()

    # It refused and changed nothing.
    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == "hidden"
    assert after["authority_version"] == 1


async def test_condition_6_refuses_while_a_reconciliation_is_unresolved(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    await service.require_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_evidence_inconclusive",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.publish_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    # `reconciliation_required` is not `hidden`, so condition 1 refuses first —
    # which is the same fail-closed answer by a shorter route.
    assert str(raised.value) == "replay_publication_not_hidden"
    await conn.rollback()

    # And the unresolved flag itself is what condition 6 reads.
    basis = await publication_repository.load_publication_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    assert basis["unresolved_reconciliation"] is True
    probe = dict(basis)
    probe["entity_state"] = "hidden"
    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        service._validated_publication_basis(
            probe, closure_is_closed=True, closure_reason=None
        )
    assert str(raised.value) == "replay_publication_unresolved_reconciliation"
    await conn.rollback()


# --------------------------------------------------------------------------
# §4.10 (ii) — reconciliation_required -> deleted, refused atomically
# --------------------------------------------------------------------------


async def test_reconciliation_required_to_deleted_is_refused_atomically(
    published_ready,
) -> None:
    conn, lineage, replay_id = published_ready

    await service.require_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_evidence_inconclusive",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()
    assert (await _state(conn, lineage.gathering_id))["entity_state"] == (
        "reconciliation_required"
    )

    # The service refuses earlier, on condition 6, and that is defence in
    # depth rather than the invariant: a caller who never asked the service
    # would bypass it. So the adapter is called DIRECTLY here, which is the
    # only way to reach — and therefore to prove — the structural predicate.
    #
    # The substrate's own guard would ALLOW this: V2_0150:764-766 permits
    # `reconciliation_required -> deleted` unconditionally. The contract does
    # not (`:490-492`, "only from `removed`"). The refusal below is the
    # statement's own `where entity_state = any('{removed}')` predicate, and it
    # is what makes §4.10 (ii) structural rather than documented.
    refused = await publication_repository.apply_publication_decision(
        replay_id=replay_id,
        gathering_id=lineage.gathering_id,
        decision="delete",
        reason_code="replay_publication_deleted",
        conn=conn,
    )
    assert refused is None, "matched zero rows is the refusal"
    await conn.rollback()

    # And the service turns that same None into a typed rejection.
    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.delete_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == "replay_publication_unresolved_reconciliation"
    await conn.rollback()

    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == "reconciliation_required"
    assert after["authority_version"] == 2

    rows = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replay_publication_events "
            "where replay_id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    assert rows["n"] == 0, "a refused transition writes no publication history"


async def test_delete_is_reachable_only_through_removed(published_ready) -> None:
    conn, lineage, _ = published_ready

    await service.archive_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.remove_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    result = await service.delete_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    assert result.from_state == "removed"
    assert result.entity_state == "deleted"


# --------------------------------------------------------------------------
# §4.10 (i) — last_proven_entity_state is never written by this phase
# --------------------------------------------------------------------------


def _update_statements(source: str) -> list[str]:
    """Every `update ... ` statement body in the module, up to its `returning`.

    Scoped to UPDATE deliberately: the column name may legitimately appear in a
    comment, in a `returning` list, or as a value being *read* — CG.11.2's own
    creation INSERT writes it lawfully — so a blanket string ban would be both
    wrong here and wrong the moment it were copied.
    """

    return re.findall(
        r"update\s+app\.gathering_replays\b(.*?)(?:returning|\"\"\")",
        source,
        re.I | re.S,
    )


def test_no_update_in_this_phase_ever_sets_last_proven_entity_state() -> None:
    source = PERSISTENCE_PATH.read_text(encoding="utf-8")
    statements = _update_statements(source)
    assert statements, "the module must contain update statements"

    for statement in statements:
        set_clause = re.search(r"\bset\b(.*?)(?:\bfrom\b|\bwhere\b)", statement, re.I | re.S)
        assert set_clause, statement
        assigned = {
            name.strip()
            for name in re.findall(r"(\w+)\s*=", set_clause.group(1))
        }
        assert "last_proven_entity_state" not in assigned, statement
        assert assigned <= set(
            publication_repository._TRANSITION_WRITABLE_COLUMNS
        ), assigned


async def test_the_trigger_alone_maintains_last_proven_entity_state(
    published_ready,
) -> None:
    conn, lineage, _ = published_ready

    await service.archive_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    after = await _state(conn, lineage.gathering_id)
    # The service assigned only `entity_state`; the column below moved anyway,
    # because the guard trigger maintains it.
    assert after["entity_state"] == "archived"
    assert after["last_proven_entity_state"] == "archived"


async def test_reconciliation_resolves_to_the_last_proven_state_without_naming_it(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.require_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_evidence_inconclusive",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()

    resolved = await service.resolve_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_reconciliation_resolved",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()
    # `published` was the last proven state, and the service never said so.
    assert resolved.entity_state == "published"


# --------------------------------------------------------------------------
# Transition law coverage, and refusals preserving state and version
# --------------------------------------------------------------------------


async def test_restore_enters_hidden_only_and_does_not_republish(
    published_ready, monkeypatch
) -> None:
    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.archive_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    restored = await service.restore_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    assert restored.from_state == "archived"
    assert restored.entity_state == "hidden", "restore never republishes"

    events = await (
        await conn.execute(
            "select event_type, to_state from app.gathering_replay_publication_events "
            "where gathering_id = %s::uuid order by event_sequence",
            (lineage.gathering_id,),
        )
    ).fetchall()
    assert [e["event_type"] for e in events] == ["publish", "archive", "restore"]
    assert events[-1]["to_state"] == "hidden"


@pytest.mark.parametrize(
    ("decision", "expected_reason"),
    [
        ("hide", "replay_publication_transition_refused:hide"),
        ("restore", "replay_publication_transition_refused:restore"),
        ("delete", "replay_publication_transition_refused:delete"),
    ],
)
async def test_an_illegal_decision_preserves_state_and_version(
    published_ready, decision: str, expected_reason: str
) -> None:
    conn, lineage, _ = published_ready
    before = await _state(conn, lineage.gathering_id)

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await getattr(service, f"{decision}_replay")(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == expected_reason
    await conn.rollback()

    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == before["entity_state"]
    assert after["authority_version"] == before["authority_version"]


async def test_the_unbound_persistence_port_is_named_not_an_import_surprise() -> None:
    with pytest.raises(service.ReplayPublicationUnavailableError) as raised:
        await service.publish_replay(gathering_id=str(uuid4()))
    assert str(raised.value) == "replay_publication_persistence_port_unbound"


# --------------------------------------------------------------------------
# Boundary: this phase adds a worker, and no SQL to the service layer
# --------------------------------------------------------------------------


def test_the_publication_service_declares_no_sql_route_or_worker_surface() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8").lower()
    for forbidden in (
        "insert into",
        "update app.",
        "delete from",
        "apirouter",
        "backgroundtask",
        "add_route",
    ):
        assert forbidden not in source, forbidden


def test_the_publication_adapter_writes_only_relations_cg11_3_owns() -> None:
    source = PERSISTENCE_PATH.read_text(encoding="utf-8")
    written = set(
        re.findall(r"(?:insert\s+into|update)\s+app\.([a-z_]+)", source, re.I)
    )
    assert written == {
        "gathering_replays",
        "gathering_replay_publication_events",
        "gathering_replay_lifecycle_events",
    }, written


@pytest.mark.parametrize(
    "relation",
    ["classroom_replays", "classroom_recording_artifacts", "classroom_replay_audit_events"],
)
def test_no_cg11_3_module_names_a_legacy_replay_relation(relation: str) -> None:
    for path in (
        SERVICE_PATH,
        PERSISTENCE_PATH,
        BACKEND_ROOT / "app/services/gathering_replay_creation_trigger_worker.py",
        BACKEND_ROOT / "app/repositories/gathering_replay_creation_candidates.py",
    ):
        assert relation not in path.read_text(encoding="utf-8"), path.name


# --------------------------------------------------------------------------
# The creation-candidate selection (§4.12)
# --------------------------------------------------------------------------


async def test_a_ready_media_without_a_replay_is_a_candidate(
    replay_database,
) -> None:
    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        rows = await candidates_repo.list_creation_candidates(limit=25, conn=conn)
        selected = [r for r in rows if r["gathering_id"] == lineage.gathering_id]
        assert len(selected) == 1
        assert selected[0]["media_id"] == lineage.media_id
        assert selected[0]["media_state"] == "ready"

        await create_replay(conn, lineage)
        rows = await candidates_repo.list_creation_candidates(limit=25, conn=conn)
        assert not [
            r for r in rows if r["gathering_id"] == lineage.gathering_id
        ], "a Gathering that already carries an identity is never a candidate"
    finally:
        await conn.close()


async def test_a_tombstoned_gathering_is_never_a_candidate_again(
    replay_database,
) -> None:
    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        await create_replay(conn, lineage)
        for decision in ("archive_replay", "remove_replay", "delete_replay"):
            await getattr(service, decision)(
                gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
            )
        await conn.commit()

        rows = await candidates_repo.list_creation_candidates(limit=25, conn=conn)
        assert not [r for r in rows if r["gathering_id"] == lineage.gathering_id]
    finally:
        await conn.close()




async def _insert_refusal_envelope(
    conn: Any, *, gathering_id: str, envelope_state: str, age_seconds: int
) -> None:
    """One envelope at a controlled age.

    Inserted rather than transitioned into place: the envelope's own guard
    stamps `updated_at := clock_timestamp()` on every UPDATE (`V2_0150:839`), so
    an aged row can only be produced at insert time. `decided_at` is supplied
    for the states whose `decided_shape_check` requires it.
    """

    await conn.execute(
        """
        insert into app.gathering_replay_creation_envelopes (
          id, gathering_id, request_id, request_fingerprint, envelope_state,
          policy_version, decided_at, created_at, updated_at
        ) values (
          gen_random_uuid(), %s::uuid, %s, %s, %s,
          'replay_lifecycle_authority_v1',
          case when %s in ('creation_requested', 'reconciliation_required')
               then null else now() end,
          now() - (%s::int * interval '1 second'),
          now() - (%s::int * interval '1 second')
        )
        """,
        (
            gathering_id,
            f"cg11-3-p21-{uuid4().hex[:12]}",
            "b" * 64,
            envelope_state,
            envelope_state,
            age_seconds,
            age_seconds,
        ),
    )
    await conn.commit()


async def _candidate_ids(conn: Any, **kwargs: Any) -> list[str]:
    rows = await candidates_repo.list_creation_candidates(
        limit=25, conn=conn, **kwargs
    )
    return [r["gathering_id"] for r in rows]


@pytest.fixture
async def ready_media_without_replay(replay_database):
    """One Gathering with `ready` Media and no Replay identity — a candidate."""

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        assert lineage.gathering_id in await _candidate_ids(conn)
        yield conn, lineage
    finally:
        await conn.close()


@pytest.mark.parametrize("envelope_state", ["rejected", "reconciliation_required"])
async def test_a_refusal_inside_the_cooldown_excludes_the_gathering(
    ready_media_without_replay, envelope_state: str
) -> None:
    conn, lineage = ready_media_without_replay

    await _insert_refusal_envelope(
        conn,
        gathering_id=lineage.gathering_id,
        envelope_state=envelope_state,
        age_seconds=60,
    )

    assert lineage.gathering_id not in await _candidate_ids(conn)


@pytest.mark.parametrize("envelope_state", ["rejected", "reconciliation_required"])
async def test_a_refusal_older_than_the_cooldown_requalifies_the_gathering(
    ready_media_without_replay, envelope_state: str
) -> None:
    conn, lineage = ready_media_without_replay

    await _insert_refusal_envelope(
        conn,
        gathering_id=lineage.gathering_id,
        envelope_state=envelope_state,
        age_seconds=candidates_repo.DEFAULT_REJECTION_COOLDOWN_SECONDS + 60,
    )

    assert lineage.gathering_id in await _candidate_ids(conn)


@pytest.mark.parametrize("envelope_state", ["rejected", "reconciliation_required"])
async def test_the_window_is_the_only_thing_suppressing_a_fresh_refusal(
    ready_media_without_replay, envelope_state: str
) -> None:
    """A zero window restores the unbounded behaviour, on purpose and by request."""

    conn, lineage = ready_media_without_replay

    await _insert_refusal_envelope(
        conn,
        gathering_id=lineage.gathering_id,
        envelope_state=envelope_state,
        age_seconds=1,
    )

    assert lineage.gathering_id not in await _candidate_ids(conn)
    assert lineage.gathering_id in await _candidate_ids(
        conn, rejection_cooldown_seconds=0
    )


@pytest.mark.parametrize("envelope_state", ["creation_requested", "cancelled"])
async def test_only_the_two_refused_states_participate_in_the_cooldown(
    ready_media_without_replay, envelope_state: str
) -> None:

    conn, lineage = ready_media_without_replay
    assert envelope_state not in candidates_repo.REFUSED_ENVELOPE_STATES

    await _insert_refusal_envelope(
        conn,
        gathering_id=lineage.gathering_id,
        envelope_state=envelope_state,
        age_seconds=1,
    )

    assert lineage.gathering_id in await _candidate_ids(conn)


async def test_a_gathering_with_no_envelope_at_all_is_unaffected(
    ready_media_without_replay,
) -> None:
    conn, lineage = ready_media_without_replay

    envelopes = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replay_creation_envelopes "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert envelopes["n"] == 0

    assert lineage.gathering_id in await _candidate_ids(conn)
    assert lineage.gathering_id in await _candidate_ids(
        conn, rejection_cooldown_seconds=0
    )


async def test_an_existing_identity_is_excluded_by_the_anti_join_not_the_cooldown(
    ready_media_without_replay,
) -> None:
    """The accepted path: its envelope is never in a refused state, so the
    first conjunct is what excludes it — provably, since a zero window does
    not bring it back."""

    conn, lineage = ready_media_without_replay
    await create_replay(conn, lineage)

    state = await (
        await conn.execute(
            "select envelope_state from app.gathering_replay_creation_envelopes "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert state["envelope_state"] not in candidates_repo.REFUSED_ENVELOPE_STATES

    assert lineage.gathering_id not in await _candidate_ids(conn)
    assert lineage.gathering_id not in await _candidate_ids(
        conn, rejection_cooldown_seconds=0
    )


def test_the_cooldown_needed_no_new_relation_column_or_index() -> None:

    source = (
        BACKEND_ROOT / "app/repositories/gathering_replay_creation_candidates.py"
    ).read_text(encoding="utf-8")

    # DDL verbs, not the English word: the docstring legitimately says the
    # trigger "does not create one" about the obligation relation it declined.
    for forbidden in (
        "insert into",
        "update app.",
        "delete from",
        "create table",
        "create index",
        "alter table",
    ):
        assert forbidden not in source.lower(), forbidden

    read = set(re.findall(r"\bfrom\s+app\.([a-z_]+)|\bjoin\s+app\.([a-z_]+)", source))
    relations = {name for pair in read for name in pair if name}
    assert relations == {
        "gathering_recording_media_source_registrations",
        "media_assets",
        "gathering_replays",
        "gathering_replay_creation_envelopes",
    }, relations


# --------------------------------------------------------------------------
# §11 requirement 5 — publication is separated from creation, counted
# --------------------------------------------------------------------------


async def _relation_count(conn: Any, relation: str, gathering_id: str) -> int:
    row = await (
        await conn.execute(
            f"select count(*) as n from app.{relation} where gathering_id = %s::uuid",
            (gathering_id,),
        )
    ).fetchone()
    return int(row["n"])


async def test_publication_creates_no_identity_and_consumes_no_envelope(
    published_ready, monkeypatch
) -> None:
    """Requirement 5, counted rather than inferred.

    `test_the_publication_adapter_writes_only_relations_cg11_3_owns` proves the
    adapter never names the envelope relation, which is a statement about the
    *source*.  This is the statement about the *rows*: both cardinalities are
    counted on either side of an accepted publish, and the envelope's own state
    and version are read back to prove it was not consumed, advanced or decided
    a second time.
    """

    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    async def _envelope() -> dict[str, Any]:
        row = await (
            await conn.execute(
                "select envelope_state, envelope_version from "
                "app.gathering_replay_creation_envelopes where gathering_id = %s::uuid",
                (lineage.gathering_id,),
            )
        ).fetchone()
        return dict(row)

    counted = ("gathering_replays", "gathering_replay_creation_envelopes")
    before = {
        relation: await _relation_count(conn, relation, lineage.gathering_id)
        for relation in counted
    }
    envelope_before = await _envelope()
    assert before == {
        "gathering_replays": 1,
        "gathering_replay_creation_envelopes": 1,
    }

    result = await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    assert result.entity_state == "published"

    after = {
        relation: await _relation_count(conn, relation, lineage.gathering_id)
        for relation in counted
    }
    assert after == before, "publishing created an identity or an envelope"
    assert await _envelope() == envelope_before, "publishing consumed an envelope"


# --------------------------------------------------------------------------
# §11 requirement 3 — the closure fact, from the real authority, multi-session
# --------------------------------------------------------------------------


class _PinnedPool:

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def connection(self) -> Any:
        return _pinned_connection(self._conn)


@asynccontextmanager
async def _pinned_connection(conn: Any):
    yield conn


def _pin_closure_pool(monkeypatch: pytest.MonkeyPatch, conn: Any) -> None:
    monkeypatch.setattr(closure_repo, "pool", _PinnedPool(conn))


def _seed_schedule_and_sessions(
    database_conninfo: str, *, gathering_id: str, statuses: tuple[str, ...]
) -> None:

    with psycopg.connect(
        database_conninfo, autocommit=True, row_factory=dict_row
    ) as seed_conn:
        _, classroom_id = _seed_product_home(seed_conn)
        seed_conn.execute(
            """
            insert into app.classroom_schedules (
              id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
            ) values (
              %s::uuid, %s::uuid, now(), now() + interval '1 hour', 'scheduled'
            ) on conflict (id) do nothing
            """,
            (gathering_id, classroom_id),
        )
        for status in statuses:
            seed_conn.execute(
                """
                insert into app.classroom_sessions (
                  id, classroom_id, schedule_id, lifecycle_status,
                  started_at, ended_at, cancelled_at
                ) values (
                  %s::uuid, %s::uuid, %s::uuid, %s,
                  case when %s in ('live', 'ended') then now() else null end,
                  case when %s = 'ended' then now() else null end,
                  case when %s = 'cancelled' then now() else null end
                )
                """,
                (
                    str(uuid4()),
                    classroom_id,
                    gathering_id,
                    status,
                    status,
                    status,
                    status,
                ),
            )


async def test_the_closure_fact_is_the_real_authority_over_a_multi_session_gathering(
    replay_database, monkeypatch
) -> None:

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        await create_replay(conn, lineage)
        # Three sessions, three distinct lifecycle values, deliberately not in
        # the tie-break's preferred order. One of them is already `ended`, which
        # is what makes the first assertion discriminating: a read that took
        # "some session ended" for a closed lesson would pass on one session and
        # fail here.
        _seed_schedule_and_sessions(
            replay_database,
            gathering_id=lineage.gathering_id,
            statuses=("ended", "cancelled", "live"),
        )
        _pin_closure_pool(monkeypatch, conn)

        # One `ended` session among four is not a closed lesson: the tie-break
        # prefers `live`, and a lesson still live has not closed.
        closure = await live_lesson_closure_service.resolve_lesson_closure(
            gathering_id=lineage.gathering_id
        )
        assert closure.session_lifecycle_status == "live"
        assert closure.is_closed is False

        with pytest.raises(service.ReplayPublicationRejectedError) as raised:
            await service.publish_replay(
                gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
            )
        assert str(raised.value) == (
            "replay_publication_live_not_closed:"
            f"{live_lesson_closure_service.UNRESOLVED_SESSION_NOT_ENDED}"
        )
        await conn.rollback()
        assert (await _state(conn, lineage.gathering_id))["entity_state"] == "hidden"

        await conn.execute(
            "update app.classroom_sessions set lifecycle_status = 'ended', "
            "ended_at = now() where schedule_id = %s::uuid "
            "and lifecycle_status = 'live'",
            (lineage.gathering_id,),
        )
        await conn.commit()

        closure = await live_lesson_closure_service.resolve_lesson_closure(
            gathering_id=lineage.gathering_id
        )
        assert closure.session_lifecycle_status == "ended"
        assert closure.is_closed is True

        result = await service.publish_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
        await conn.commit()
        assert result.entity_state == "published"
    finally:
        await conn.close()


# --------------------------------------------------------------------------
# §11 requirement 4 — current Media truth, moved in the database
# --------------------------------------------------------------------------


def test_the_publication_basis_locks_the_replay_row_and_the_media_row_alone() -> None:
    """Requirement 4's second half: the lock is exactly two relations wide."""

    clause = re.search(
        r"for update of\s+([a-z, ]+)", publication_repository._REPLAY_BASIS_SELECT, re.I
    )
    assert clause, publication_repository._REPLAY_BASIS_SELECT
    assert [name.strip() for name in clause.group(1).split(",")] == ["replay", "media"]


async def test_media_leaving_ready_after_creation_refuses_publication(
    replay_database, monkeypatch
) -> None:

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    mover = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        await create_replay(conn, lineage)
        _closure(monkeypatch, closed=True)

        basis = await publication_repository.load_publication_basis_for_update(
            gathering_id=lineage.gathering_id, conn=conn
        )
        assert basis["media_state"] == "ready"
        await conn.commit()

        # A separate connection, and the Media authority's own act. `ready` is
        # not a terminal Media state: `reconciliation_required` is one of the
        # two states a `ready` Media may still become.
        await media_service.require_reconciliation(
            media_id=lineage.media_id,
            attempt_id=None,
            claim_token=None,
            reason_code="media_reconciliation_required",
            evidence_fingerprint="c" * 64,
            repository=media_repository,
            conn=mover,
        )
        await mover.commit()

        moved = await (
            await mover.execute(
                "select state::text as state from app.media_assets where id = %s::uuid",
                (lineage.media_id,),
            )
        ).fetchone()
        assert moved["state"] == "reconciliation_required"

        with pytest.raises(service.ReplayPublicationRejectedError) as raised:
            await service.publish_replay(
                gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
            )
        assert str(raised.value) == "replay_publication_media_not_ready"
        await conn.rollback()

        after = await _state(conn, lineage.gathering_id)
        assert after["entity_state"] == "hidden"
        assert after["authority_version"] == 1
    finally:
        await mover.close()
        await conn.close()


# --------------------------------------------------------------------------
# §11 requirement 6 — the legal pairs no test drove
# --------------------------------------------------------------------------


async def _publication_events(conn: Any, gathering_id: str) -> list[dict[str, Any]]:
    rows = await (
        await conn.execute(
            "select event_type, from_state, to_state, authority_version "
            "from app.gathering_replay_publication_events "
            "where gathering_id = %s::uuid order by event_sequence",
            (gathering_id,),
        )
    ).fetchall()
    return [dict(row) for row in rows]


async def test_published_to_hidden_is_a_driven_legal_transition(
    published_ready, monkeypatch
) -> None:
    """The pair `hide_replay` exists for, and which nothing drove successfully."""

    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    hidden = await service.hide_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    assert hidden.from_state == "published"
    assert hidden.entity_state == "hidden"
    assert hidden.authority_version == 3
    assert [e["event_type"] for e in await _publication_events(
        conn, lineage.gathering_id
    )] == ["publish", "hide"]

    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == "hidden"
    # Hiding is not restoring: the last proven state follows the transition.
    assert after["last_proven_entity_state"] == "hidden"


async def test_hidden_to_removed_is_a_driven_legal_transition(
    published_ready,
) -> None:
    conn, lineage, _ = published_ready

    removed = await service.remove_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    assert removed.from_state == "hidden"
    assert removed.entity_state == "removed"
    assert removed.authority_version == 2
    assert [e["event_type"] for e in await _publication_events(
        conn, lineage.gathering_id
    )] == ["remove"]


@pytest.mark.parametrize(
    ("route", "expected_from"),
    [
        (("archive_replay",), "archived"),
        (("remove_replay",), "removed"),
    ],
)
async def test_reconciliation_is_reachable_from_archived_and_from_removed(
    published_ready, route: tuple[str, ...], expected_from: str
) -> None:
    """The two `-> reconciliation_required` pairs no test drove.

    Reconciliation is permitted from all four proven states; `hidden` and
    `published` were already driven, and these are the other two.
    """

    conn, lineage, _ = published_ready
    for decision in route:
        await getattr(service, decision)(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    await conn.commit()
    assert (await _state(conn, lineage.gathering_id))["entity_state"] == expected_from

    required = await service.require_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_evidence_inconclusive",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()
    assert required.from_state == expected_from
    assert required.entity_state == "reconciliation_required"

    # And it exits to the state it was proven in, not to a state this phase
    # chose — which is the same claim requirement 11 makes about the exit.
    resolved = await service.resolve_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_reconciliation_resolved",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()
    assert resolved.entity_state == expected_from


# --------------------------------------------------------------------------
# §11 requirement 7 — the second restore path
# --------------------------------------------------------------------------


async def test_restore_from_removed_enters_hidden_only_and_does_not_republish(
    published_ready, monkeypatch
) -> None:
    """The other half of requirement 7.

    The existing restore test drives `archived -> hidden`.  The contract's
    `removed` row names `hidden` by restore just as explicitly, and this is the
    route to it: a Replay that was published, archived and then removed comes
    back `hidden`, never `published`.
    """

    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)

    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.archive_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.remove_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    restored = await service.restore_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    assert restored.from_state == "removed"
    assert restored.entity_state == "hidden", "restore never republishes"
    assert [e["event_type"] for e in await _publication_events(
        conn, lineage.gathering_id
    )] == ["publish", "archive", "remove", "restore"]

    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == "hidden"




async def test_no_decision_of_this_phase_can_leave_a_tombstone(
    published_ready, monkeypatch
) -> None:

    conn, lineage, replay_id = published_ready
    _closure(monkeypatch, closed=True)

    await service.remove_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.delete_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    tombstone = await _state(conn, lineage.gathering_id)
    assert tombstone["entity_state"] == "deleted"
    history_before = await _publication_events(conn, lineage.gathering_id)

    for decision, expected in (
        ("publish", "replay_publication_not_hidden"),
        ("hide", "replay_publication_transition_refused:hide"),
        ("archive", "replay_publication_transition_refused:archive"),
        ("remove", "replay_publication_transition_refused:remove"),
        ("restore", "replay_publication_transition_refused:restore"),
        ("delete", "replay_publication_transition_refused:delete"),
    ):
        with pytest.raises(service.ReplayPublicationRejectedError) as raised:
            await getattr(service, f"{decision}_replay")(
                gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
            )
        assert str(raised.value) == expected, decision
        await conn.rollback()

    # The two reconciliation acts are transitions this phase adds too, and a
    # tombstone is excluded from both.
    for act, expected in (
        ("require_entity_reconciliation", "replay_publication_reconciliation_refused"),
        (
            "resolve_entity_reconciliation",
            "replay_publication_reconciliation_not_resolvable",
        ),
    ):
        with pytest.raises(service.ReplayPublicationRejectedError) as raised:
            await getattr(service, act)(
                gathering_id=lineage.gathering_id,
                reason_code="replay_publication_evidence_inconclusive",
                repository=adapter(),
                conn=conn,
            )
        assert str(raised.value) == expected, act
        await conn.rollback()

    after = await _state(conn, lineage.gathering_id)
    assert after == tombstone, "a refused decision moved the tombstone"
    assert await _publication_events(conn, lineage.gathering_id) == history_before


# --------------------------------------------------------------------------
# §11 requirement 11 — the reconciliation records carry their own scope
# --------------------------------------------------------------------------


async def test_both_reconciliation_records_carry_entity_scope(
    published_ready, monkeypatch
) -> None:
    """Requirement 11, on the reconciliation rows rather than on a transition row.

    `test_publication_accepts_when_all_six_conditions_are_proven` asserts
    `event_scope == 'entity'` on the `lifecycle_transition` row an accepted
    publish writes.  The requirement is about the reconciliation records, and
    these are the two the phase writes: the one entering the state and the one
    leaving it.
    """

    conn, lineage, replay_id = published_ready
    _closure(monkeypatch, closed=True)

    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.require_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_evidence_inconclusive",
        repository=adapter(),
        conn=conn,
    )
    await service.resolve_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_reconciliation_resolved",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()

    rows = await (
        await conn.execute(
            "select event_scope, event_type, from_state, to_state, envelope_id "
            "from app.gathering_replay_lifecycle_events "
            "where replay_id = %s::uuid order by event_sequence",
            (replay_id,),
        )
    ).fetchall()
    records = {
        row["event_type"]: dict(row)
        for row in rows
        if row["event_type"] != "lifecycle_transition"
    }
    assert set(records) == {"reconciliation_required", "reconciliation_resolved"}

    for event_type, row in records.items():
        assert row["event_scope"] == "entity", event_type
        # Entity scope means the record is against a proven identity, not
        # against an evaluation envelope.
        assert row["envelope_id"] is None, event_type

    assert records["reconciliation_required"]["from_state"] == "published"
    assert records["reconciliation_required"]["to_state"] == (
        "reconciliation_required"
    )
    assert records["reconciliation_resolved"]["from_state"] == (
        "reconciliation_required"
    )
    # Exit is to the last proven state, and the record says which it was without
    # this phase ever having named it.
    assert records["reconciliation_resolved"]["to_state"] == "published"


# --------------------------------------------------------------------------
# §11 requirement 12 — the two histories this phase writes are append-only
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "history",
    ["gathering_replay_publication_events", "gathering_replay_lifecycle_events"],
)
async def test_the_two_histories_this_phase_writes_refuse_update_and_delete(
    published_ready, monkeypatch, history: str
) -> None:
    """Requirement 12's second half, on rows this phase actually wrote.

    CG.11.2 proved all six histories append-only against rows a fixture
    inserted, before any phase wrote them.  CG.11.3 is the first phase to write
    these two, so the rows under test here are the ones an accepted publish and
    an accepted hide produced — and it is those that must be unrewritable.
    """

    conn, lineage, replay_id = published_ready
    _closure(monkeypatch, closed=True)

    await service.publish_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await service.hide_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    rows = await (
        await conn.execute(
            f"select id::text as id from app.{history} "
            "where replay_id = %s::uuid order by event_sequence",
            (replay_id,),
        )
    ).fetchall()
    assert len(rows) == 2, f"{history} did not record both accepted decisions"

    for row in rows:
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

    still = await (
        await conn.execute(
            f"select count(*) as n from app.{history} where replay_id = %s::uuid",
            (replay_id,),
        )
    ).fetchone()
    assert still["n"] == 2


# --------------------------------------------------------------------------
# §11 requirement 14 — the trigger's own second pass, against the real schema
# --------------------------------------------------------------------------


@asynccontextmanager
async def _pinned_transaction(conn: Any):
    try:
        yield conn
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise


class _ScratchCreationRepository:
    """CG.11.1's real adapter, with the scratch connection as its transaction.

    Every port member below is the real module function running the real SQL
    against the real schema; only the connection the transaction opens is
    redirected, because `run_once` takes no connection and would otherwise reach
    the application pool.
    """

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def transaction(self) -> Any:
        return _pinned_transaction(self._conn)

    def __getattr__(self, name: str) -> Any:
        return getattr(creation_repository, name)


async def test_the_trigger_creates_one_identity_and_a_second_pass_creates_no_duplicate(
    replay_database, monkeypatch
) -> None:
    """Requirement 14's second pass, driven through `run_once` against real rows.

    `test_run_once_asks_for_creation_per_candidate` proves the worker's loop
    against stubs, and `test_a_ready_media_without_a_replay_is_a_candidate`
    proves the selection at query level.  Neither runs the worker against the
    substrate, so neither can prove that two consecutive cycles produce one
    identity — which is the thing requirement 14 names.
    """

    conn = await psycopg.AsyncConnection.connect(
        replay_database, row_factory=dict_row
    )
    try:
        lineage = await seed_ready_media(replay_database, conn)
        real_list = candidates_repo.list_creation_candidates

        async def _scratch_candidates(*, limit: int, **kwargs: Any):
            """The real selection on the scratch connection, this Gathering only.

            The filter is applied to the real query's output, never in place of
            it: the module-scoped database carries other tests' Gatherings, and
            creating identities for them would make this test's arithmetic
            depend on execution order.  Whether the real query still returns
            this Gathering is asserted separately below, unfiltered.
            """

            kwargs.pop("conn", None)
            rows = await real_list(limit=limit, conn=conn, **kwargs)
            return [r for r in rows if r["gathering_id"] == lineage.gathering_id]

        monkeypatch.setattr(
            trigger_worker.candidates_repo,
            "list_creation_candidates",
            _scratch_candidates,
        )
        monkeypatch.setattr(
            trigger_worker,
            "PostgresBackendGatheringReplayRepository",
            lambda: _ScratchCreationRepository(conn),
        )

        unfiltered = await real_list(limit=25, conn=conn)
        assert lineage.gathering_id in [r["gathering_id"] for r in unfiltered]

        assert await trigger_worker.run_once(batch_size=25) == 1
        await conn.commit()
        assert await _relation_count(
            conn, "gathering_replays", lineage.gathering_id
        ) == 1

        # The real selection no longer offers it, and a second cycle therefore
        # asks for nothing.
        unfiltered = await real_list(limit=25, conn=conn)
        assert lineage.gathering_id not in [r["gathering_id"] for r in unfiltered]

        assert await trigger_worker.run_once(batch_size=25) == 0
        await conn.commit()
        assert await _relation_count(
            conn, "gathering_replays", lineage.gathering_id
        ) == 1

        # One accepted creation, not two, and one envelope for the one question.
        accepted = await (
            await conn.execute(
                "select count(*) as n from app.gathering_replay_creation_events e "
                "join app.gathering_replay_creation_envelopes v on v.id = e.envelope_id "
                "where v.gathering_id = %s::uuid and e.event_type = 'accepted'",
                (lineage.gathering_id,),
            )
        ).fetchone()
        assert accepted["n"] == 1
        assert await _relation_count(
            conn, "gathering_replay_creation_envelopes", lineage.gathering_id
        ) == 1
    finally:
        await conn.close()




async def _drive_to(conn: Any, gathering_id: str, *decisions: str) -> None:
    for decision in decisions:
        await getattr(service, f"{decision}_replay")(
            gathering_id=gathering_id, repository=adapter(), conn=conn
        )
    await conn.commit()


@pytest.mark.parametrize(
    ("setup", "decision"),
    [
        (("publish",), "hide"),
        ((), "archive"),
        (("archive",), "remove"),
        (("archive", "remove"), "restore"),
    ],
)
async def test_an_exact_duplicate_decision_returns_the_accepted_result(
    published_ready, monkeypatch, setup: tuple[str, ...], decision: str
) -> None:
    """The guarantee is service-level: the substrate refuses both calls alike."""

    conn, lineage, replay_id = published_ready
    _closure(monkeypatch, closed=True)
    if setup:
        await _drive_to(conn, lineage.gathering_id, *setup)

    first = await getattr(service, f"{decision}_replay")(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    history_after_first = await _publication_events(conn, lineage.gathering_id)

    second = await getattr(service, f"{decision}_replay")(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()

    assert second.decision == first.decision == decision
    assert second.entity_state == first.entity_state
    assert second.authority_version == first.authority_version
    assert second.from_state == first.from_state
    assert second.replay_id == first.replay_id == replay_id

    # Nothing was decided a second time.
    assert await _publication_events(conn, lineage.gathering_id) == history_after_first
    state = await _state(conn, lineage.gathering_id)
    assert state["entity_state"] == first.entity_state
    assert state["authority_version"] == first.authority_version


@pytest.mark.parametrize("decision", ["hide", "restore"])
async def test_a_fresh_hidden_replay_still_refuses_hide_and_restore(
    published_ready, decision: str
) -> None:
    """The case that falsified a naive 'target state already reached' test.

    Both decisions target `hidden` and neither may depart from it, so a Replay
    that has only ever been `hidden` would report both as already done under
    that reading. It carries no publication row at all, and neither ever
    happened.
    """

    conn, lineage, _ = published_ready
    before = await _state(conn, lineage.gathering_id)
    assert before["entity_state"] == "hidden"
    assert await _publication_events(conn, lineage.gathering_id) == []

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await getattr(service, f"{decision}_replay")(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == f"replay_publication_transition_refused:{decision}"
    await conn.rollback()

    after = await _state(conn, lineage.gathering_id)
    assert after["entity_state"] == before["entity_state"]
    assert after["authority_version"] == before["authority_version"]


async def test_a_different_decision_than_the_last_one_is_still_refused(
    published_ready,
) -> None:
    """Condition 1 carries this: `archive` after `remove` is illegal, not a repeat."""

    conn, lineage, _ = published_ready
    await _drive_to(conn, lineage.gathering_id, "archive", "remove")
    before = await _state(conn, lineage.gathering_id)

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.archive_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == "replay_publication_transition_refused:archive"
    await conn.rollback()

    after = await _state(conn, lineage.gathering_id)
    assert after["authority_version"] == before["authority_version"]


async def test_an_intervening_reconciliation_defeats_the_duplicate_test(
    published_ready, monkeypatch
) -> None:
    """Condition 3 is the load-bearing one, and this is why.

    Entity-scoped reconciliation advances `authority_version` but writes no
    publication row, so the version comparison is the only one of the three that
    can see it.
    """

    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)
    await _drive_to(conn, lineage.gathering_id, "publish", "hide")
    hidden_version = (await _state(conn, lineage.gathering_id))["authority_version"]

    await service.require_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_evidence_inconclusive",
        repository=adapter(),
        conn=conn,
    )
    await service.resolve_entity_reconciliation(
        gathering_id=lineage.gathering_id,
        reason_code="replay_publication_reconciliation_resolved",
        repository=adapter(),
        conn=conn,
    )
    await conn.commit()

    resolved = await _state(conn, lineage.gathering_id)
    assert resolved["entity_state"] == "hidden"
    assert resolved["authority_version"] > hidden_version

    # `hide` still names the newest publication row and its `to_state` still
    # matches — only the version has moved, and that alone must refuse.
    last = await publication_repository.load_last_publication_decision(
        replay_id=str((await _state_replay_id(conn, lineage.gathering_id))),
        conn=conn,
    )
    assert last["event_type"] == "hide"
    assert last["to_state"] == resolved["entity_state"]
    assert last["authority_version"] != resolved["authority_version"]

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.hide_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == "replay_publication_transition_refused:hide"
    await conn.rollback()


async def test_idempotence_does_not_freeze_the_replay(
    published_ready, monkeypatch
) -> None:
    """hide, hide again, then a genuine archive still moves."""

    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)
    await _drive_to(conn, lineage.gathering_id, "publish")

    first = await service.hide_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    repeat = await service.hide_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    assert repeat.authority_version == first.authority_version

    archived = await service.archive_replay(
        gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
    )
    await conn.commit()
    assert archived.entity_state == "archived"
    assert archived.from_state == "hidden"
    assert archived.authority_version == first.authority_version + 1

    assert [e["event_type"] for e in
            await _publication_events(conn, lineage.gathering_id)] == [
        "publish",
        "hide",
        "archive",
    ]


async def test_a_repeated_delete_against_a_tombstone_is_still_refused(
    published_ready, monkeypatch
) -> None:
    """§11 requirements 8 and 9 disagree for `delete`; 8 wins.

    The substrate raises on any attempt to touch a tombstone, and the service
    does not answer more gently than the substrate on the one act that cannot be
    undone. `test_no_decision_of_this_phase_can_leave_a_tombstone` is the
    already-passing test that binds requirement 8, and it stays green.
    """

    conn, lineage, _ = published_ready
    _closure(monkeypatch, closed=True)
    await _drive_to(conn, lineage.gathering_id, "archive", "remove", "delete")
    assert (await _state(conn, lineage.gathering_id))["entity_state"] == "deleted"
    history_before = await _publication_events(conn, lineage.gathering_id)

    # All three duplicate conditions hold — and `delete` is still not eligible.
    last = await publication_repository.load_last_publication_decision(
        replay_id=await _state_replay_id(conn, lineage.gathering_id), conn=conn
    )
    state = await _state(conn, lineage.gathering_id)
    assert last["event_type"] == "delete"
    assert last["to_state"] == state["entity_state"]
    assert last["authority_version"] == state["authority_version"]
    assert "delete" not in service.IDEMPOTENT_REPEAT_DECISIONS

    with pytest.raises(service.ReplayPublicationRejectedError) as raised:
        await service.delete_replay(
            gathering_id=lineage.gathering_id, repository=adapter(), conn=conn
        )
    assert str(raised.value) == "replay_publication_transition_refused:delete"
    await conn.rollback()
    assert await _publication_events(conn, lineage.gathering_id) == history_before


async def test_publish_is_excluded_from_idempotence_by_construction() -> None:
    """§11's own requirements 1 and 9 disagree for `publish`; 1 wins.

    Requirement 1's binding test publishes the identical request twice and
    requires the second refused. This act resolves the contradiction in that
    requirement's favour, and the exclusion is structural: `publish_replay` does
    not route through `_decide`, which is the only place the duplicate test
    lives.
    """

    source = SERVICE_PATH.read_text(encoding="utf-8")
    publish_body = source.split("async def publish_replay(")[1].split(
        "\nasync def hide_replay("
    )[0]
    assert "_decide(" not in publish_body
    assert "_already_accepted" not in publish_body
    # And the duplicate test is reached from exactly one place.
    assert source.count("_already_accepted(") == 2  # definition, single call site


async def _state_replay_id(conn: Any, gathering_id: str) -> str:
    row = await (
        await conn.execute(
            "select id::text as id from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (gathering_id,),
        )
    ).fetchone()
    return str(row["id"])
