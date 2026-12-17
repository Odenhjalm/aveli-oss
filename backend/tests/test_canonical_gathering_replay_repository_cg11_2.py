
from __future__ import annotations

import ast
import inspect
from pathlib import Path
import re
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.repositories import gathering_replay_persistence as replay_repository
from app.services import gathering_replay_service as service

from .test_canonical_gathering_replay_real_schema_cg11_2 import (
    create_replay,
    isolated_replay_database,
    seed_ready_media,
)


pytestmark = pytest.mark.anyio("asyncio")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ADAPTER_PATH = BACKEND_ROOT / "app/repositories/gathering_replay_persistence.py"
BASIS_PATH = BACKEND_ROOT / "app/repositories/gathering_replays.py"
SLOT_PATH = (
    BACKEND_ROOT
    / "supabase/baseline_v2_slots/V2_0150_canonical_gathering_replay_runtime.sql"
)

# Every member the port declares (`gathering_replay_service.py:88-112`).
PORT_MEMBERS = (
    "transaction",
    "load_replay_creation_basis_for_update",
    "record_creation_requested",
    "record_rejected_creation",
    "record_cancelled_creation",
    "require_creation_reconciliation",
    "resolve_creation_reconciliation",
    "accept_or_reuse_replay_creation",
)

ENVELOPE_RETURNING_MEMBERS = (
    "record_rejected_creation",
    "record_cancelled_creation",
    "require_creation_reconciliation",
    "resolve_creation_reconciliation",
)

# PAUSED / NONCANONICAL, per §9. Neither read, written, migrated nor dropped.
FORBIDDEN_LEGACY_RELATIONS = (
    "classroom_replays",
    "classroom_recording_artifacts",
    "classroom_replay_audit_events",
)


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
# §11 requirement 10 — the adapter satisfies the port
# --------------------------------------------------------------------------


def test_the_port_declares_exactly_the_members_under_test() -> None:
    """If CG.11.1's port grows a member, this file must grow a case with it."""

    declared = {
        name
        for name, value in vars(service.BackendGatheringReplayRepository).items()
        if not name.startswith("_") and callable(value)
    }
    assert declared == set(PORT_MEMBERS)


def test_the_adapter_supplies_every_port_member() -> None:
    adapter = replay_repository.PostgresBackendGatheringReplayRepository()
    for member in PORT_MEMBERS:
        assert hasattr(adapter, member), member
        assert callable(getattr(adapter, member)), member

    missing = [
        name
        for name in PORT_MEMBERS
        if not callable(getattr(adapter, name, None))
    ]
    assert missing == []


def test_every_port_member_takes_conn_as_a_keyword() -> None:
    for member in PORT_MEMBERS:
        if member == "transaction":
            continue
        signature = inspect.signature(getattr(replay_repository, member))
        parameter = signature.parameters.get("conn")
        assert parameter is not None, member
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY, member
        # `**kwargs`-tolerant: the service passes whatever the call site fixes,
        # and an adapter that rejected an extra keyword would fail at runtime
        # rather than here.
        assert any(
            p.kind is inspect.Parameter.VAR_KEYWORD
            for p in signature.parameters.values()
        ), member


async def test_transaction_yields_a_connection_not_a_cursor() -> None:
    """`_transaction_scope` hands whatever this yields to every port call as `conn`.

    `app.db.get_conn` yields a cursor, so reusing it here would have produced an
    adapter whose every method received the wrong object.
    """

    adapter = replay_repository.PostgresBackendGatheringReplayRepository()
    scope = adapter.transaction()
    assert hasattr(scope, "__aenter__") and hasattr(scope, "__aexit__")

    source = inspect.getsource(replay_repository._postgres_transaction)
    assert "pool.connection()" in source
    assert "await conn.commit()" in source
    assert "await conn.rollback()" in source


@pytest.mark.parametrize("member", ENVELOPE_RETURNING_MEMBERS)
async def test_envelope_returning_members_return_a_valid_envelope(
    seeded, member: str
) -> None:
    conn, lineage = seeded
    result = await getattr(replay_repository, member)(
        gathering_id=lineage.gathering_id,
        request_id=f"cg11-2-{member}-{uuid4().hex[:8]}",
        request_fingerprint="a" * 64,
        reason_code="replay_creation_contract_probe",
        conn=conn,
    )
    await conn.commit()

    # The service validates every envelope through exactly this classmethod, so
    # this is the contract, not an approximation of it.
    envelope = service.ReplayCreationEnvelope.from_mapping(result)
    assert envelope.gathering_id == lineage.gathering_id
    assert envelope.envelope_version >= 1
    assert len(envelope.request_fingerprint) == 64
    # No identity is created by any of the four.
    assert envelope.replay_id is None

    row = await (
        await conn.execute(
            "select count(*) as n from app.gathering_replays "
            "where gathering_id = %s::uuid",
            (lineage.gathering_id,),
        )
    ).fetchone()
    assert row["n"] == 0


async def test_record_cancelled_creation_never_carries_an_identity(seeded) -> None:
    conn, lineage = seeded
    result = await replay_repository.record_cancelled_creation(
        gathering_id=lineage.gathering_id,
        request_id=f"cg11-2-cancel-{uuid4().hex[:8]}",
        request_fingerprint="b" * 64,
        reason_code="replay_creation_cancelled_by_requester",
        conn=conn,
    )
    await conn.commit()
    # §4.7 fixes this one specially: "an envelope Mapping with replay_id absent".
    assert result["replay_id"] is None
    assert result["envelope_state"] == "cancelled"


async def test_record_creation_requested_opens_an_envelope(seeded) -> None:
    conn, lineage = seeded
    request_id = f"cg11-2-requested-{uuid4().hex[:8]}"
    result = await replay_repository.record_creation_requested(
        gathering_id=lineage.gathering_id,
        request_id=request_id,
        request_fingerprint="c" * 64,
        policy_version="replay_lifecycle_authority_v1",
        conn=conn,
    )
    await conn.commit()
    # §4.7: "any value; result unused" -- but a valid envelope costs nothing and
    # keeps every member's return shape the same.
    envelope = service.ReplayCreationEnvelope.from_mapping(result)
    assert envelope.envelope_state == "creation_requested"
    assert envelope.replay_id is None


async def test_load_basis_returns_a_mapping_and_a_non_mapping_when_absent(
    seeded,
) -> None:
    conn, lineage = seeded
    adapter = replay_repository.PostgresBackendGatheringReplayRepository()

    present = await adapter.load_replay_creation_basis_for_update(
        gathering_id=lineage.gathering_id, conn=conn
    )
    from collections.abc import Mapping

    assert isinstance(present, Mapping)

    absent = await adapter.load_replay_creation_basis_for_update(
        gathering_id=str(uuid4()), conn=conn
    )
    # The service tests `isinstance(basis, Mapping)` (`:369`), so anything
    # non-mapping is the contract for absence.
    assert not isinstance(absent, Mapping)
    await conn.rollback()


async def test_accept_or_reuse_returns_every_key_the_service_reads(
    seeded,
) -> None:
    conn, lineage = seeded
    result = await create_replay(conn, lineage)

    # Exactly the keys `_accepted_result` reads (`:523-552`).
    for key in (
        "envelope",
        "entity_state",
        "authority_version",
        "inserted",
        "created_event_recorded",
        "conflict",
    ):
        assert key in result, key

    assert result["entity_state"] == service.ACCEPTED_CREATION_ENTITY_STATE
    assert result["authority_version"] == (
        service.INITIAL_REPLAY_AUTHORITY_VERSION
    )
    assert result["created_event_recorded"] is True

    # And the whole result survives the service's own reader.
    accepted = service._accepted_result(result, lineage.as_lineage())
    assert accepted.disposition == "replay_created"
    assert accepted.entity_state == "hidden"
    assert accepted.authority_version == 1


async def test_the_adapter_reads_the_frozen_registration_rather_than_restating_it(
    seeded,
) -> None:
    conn, lineage = seeded
    # The values are the registration's, by identity not by equality of copies.
    from app.gathering_replay_entry import CANONICAL_GATHERING_REPLAY_ENTRY

    assert replay_repository.CARDINALITY_KEY is (
        CANONICAL_GATHERING_REPLAY_ENTRY.cardinality_key
    )
    assert replay_repository.IMMUTABLE_LINEAGE_FIELDS is (
        CANONICAL_GATHERING_REPLAY_ENTRY.immutable_lineage_requirements
    )
    # And they are load-bearing: the adapter keys its lineage off them.
    assert set(lineage.as_lineage()) == set(
        replay_repository.IMMUTABLE_LINEAGE_FIELDS
    )


# --------------------------------------------------------------------------
# §11 requirement 11 — the legacy relations are neither read nor written
# --------------------------------------------------------------------------


@pytest.mark.parametrize("relation", FORBIDDEN_LEGACY_RELATIONS)
def test_no_cg11_2_path_names_a_legacy_replay_relation(relation: str) -> None:
    for path in (ADAPTER_PATH, BASIS_PATH, SLOT_PATH):
        source = path.read_text(encoding="utf-8").lower()
        # The slot file names them once, in a comment, to say they are not
        # touched. Strip comments before asserting, so the guard measures code
        # rather than prose.
        if path is SLOT_PATH:
            source = "\n".join(
                line for line in source.splitlines() if not line.strip().startswith("--")
            )
        else:
            source = _strip_python_comments_and_docstrings(source)
        assert relation not in source, (path.name, relation)


def test_the_adapter_only_writes_canonical_replay_relations() -> None:
    """Every relation the adapter's SQL touches is one CG.11.2 owns."""

    source = ADAPTER_PATH.read_text(encoding="utf-8")
    written = set(
        re.findall(r"(?:insert\s+into|update)\s+app\.([a-z_]+)", source, re.I)
    )
    assert written, "the adapter must contain SQL"
    assert written <= {
        "gathering_replays",
        "gathering_replay_creation_envelopes",
        "gathering_replay_creation_events",
        "gathering_replay_source_binding_events",
        "gathering_replay_lifecycle_events",
    }, written

    # It writes nothing upstream: Recording, Artifact and Media truth is read
    # only, and read through `gathering_replays.py`'s basis query at that.
    for upstream in (
        "gathering_recordings",
        "gathering_recording_artifacts",
        "media_assets",
        "gathering_recording_media_intakes",
        "gathering_recording_artifact_media_promotion_requests",
    ):
        assert f"insert into app.{upstream}" not in source.lower()
        assert f"update app.{upstream}" not in source.lower()


def test_the_basis_query_remains_read_only() -> None:
    source = BASIS_PATH.read_text(encoding="utf-8").lower()
    for forbidden in ("insert into", "update app.", "delete from"):
        assert forbidden not in source, forbidden


def test_the_slot_creates_no_row_level_security() -> None:
    source = SLOT_PATH.read_text(encoding="utf-8").lower()
    for forbidden in ("enable row level security", "create policy"):
        assert forbidden not in source, forbidden


def _strip_python_comments_and_docstrings(source: str) -> str:
    lines = []
    for line in source.splitlines():
        lines.append(line.split("#", 1)[0])
    stripped = "\n".join(lines)
    try:
        tree = ast.parse(stripped)
    except SyntaxError:
        return stripped
    docstrings = []
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            doc = ast.get_docstring(node, clean=False)
            if doc:
                docstrings.append(doc)
    for doc in docstrings:
        stripped = stripped.replace(doc, "")
    return stripped
