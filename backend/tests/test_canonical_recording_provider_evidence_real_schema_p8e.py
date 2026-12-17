
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
import hashlib
import os
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.services import gathering_recording_provider_service as provider_service
from backend.bootstrap import baseline_v2
from tests.test_canonical_recording_artifact_real_schema_rp3i import (
    _seed_product_home,
    _seed_recording_lineage,
)

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / "backend" / "supabase" / "baseline_v2_slots"
# The queue table and both disputed constraints are created by slot 130 and are
# never altered afterwards; 131 is where the lineage fixture this module reuses
# becomes seedable. Matching RP3-I's boundary keeps the two modules replaying
# the same substrate.
P8E_FINAL_SLOT = 131

SCOPE_HASH = "1" * 64
ROOM_ID = "RM_p8e_protected"

# `pg_get_constraintdef` renders an IN-list as
# `= ANY (ARRAY['a'::text, 'b'::text])`; this lifts the literals back out.
_ALLOWED_LITERAL = re.compile(r"'([a-z_]+)'::text")


def _database_urls(database_name: str) -> tuple[str, str]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is required for isolated P8e schema tests")
    values = conninfo_to_dict(database_url)
    host = str(values.get("host") or "")
    if (
        host
        and host not in {"localhost", "127.0.0.1", "::1"}
        and not host.startswith("/")
    ):
        pytest.skip("P8e real-schema tests require a local PostgreSQL server")
    admin_values = {**values, "dbname": "postgres"}
    database_values = {**values, "dbname": database_name}
    return make_conninfo(**admin_values), make_conninfo(**database_values)


def _slot_number(path: Path) -> int:
    return int(path.name.split("_", 2)[1])


def _apply_slots(conn: psycopg.Connection[dict[str, object]]) -> None:
    baseline_v2._ensure_local_substrate(conn)
    for path in sorted(SLOTS.glob("V2_*.sql")):
        if _slot_number(path) > P8E_FINAL_SLOT:
            continue
        conn.execute(path.read_text(encoding="utf-8"))


@contextmanager
def _isolated_p8e_database():
    database_name = f"aveli_p8e_real_{uuid4().hex[:12]}"
    admin_conninfo, database_conninfo = _database_urls(database_name)
    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    try:
        with psycopg.connect(
            database_conninfo,
            autocommit=True,
            row_factory=dict_row,
        ) as conn:
            _apply_slots(conn)
        yield database_conninfo
    finally:
        drop_scratch_database(admin_conninfo, database_name)


class _SingleConnectionPool:

    def __init__(self, conn: psycopg.AsyncConnection[dict[str, Any]]) -> None:
        self._conn = conn

    def connection(self):
        @asynccontextmanager
        async def _ctx():
            try:
                yield self._conn
            except BaseException:
                await self._conn.rollback()
                raise

        return _ctx()


def _egress_payload(
    *,
    event: str,
    event_id: str,
    egress_id: str,
    room_name: str,
    status: str,
    file_results: list[dict[str, Any]] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """One LiveKit `WebhookEvent`, in the provider's own field spelling."""

    info: dict[str, Any] = {
        "egressId": egress_id,
        "roomId": ROOM_ID,
        "roomName": room_name,
        "status": status,
        "startedAt": 1_779_000_000_000_000_000,
    }
    if file_results is not None:
        info["fileResults"] = file_results
    if error is not None:
        info["error"] = error
        info["endedAt"] = 1_779_000_120_000_000_000
    return {
        "event": event,
        "id": event_id,
        "createdAt": 1_779_000_000,
        "egressInfo": info,
    }


def _file_result(object_key: str) -> dict[str, Any]:
    return {
        "filename": object_key,
        "startedAt": 1_779_000_000_000_000_000,
        "endedAt": 1_779_000_120_000_000_000,
        "duration": 120_000_000_000,
        "size": 8192,
        "location": "https://storage.example.test/out.mp4?token=never-persist",
    }


async def _fetch_queue_row(
    conn: psycopg.AsyncConnection[dict[str, Any]], queue_id: str
) -> dict[str, Any]:
    row = await (
        await conn.execute(
            "select * from app.recording_provider_evidence_queue where id = %s::uuid",
            (queue_id,),
        )
    ).fetchone()
    assert row is not None, f"queue row {queue_id} was not committed"
    return row


async def _allowed_values(
    conn: psycopg.AsyncConnection[dict[str, Any]], constraint_name: str
) -> frozenset[str]:
    row = await (
        await conn.execute(
            """
            select pg_get_constraintdef(c.oid) as definition
              from pg_constraint c
              join pg_class t on t.oid = c.conrelid
              join pg_namespace n on n.oid = t.relnamespace
             where n.nspname = 'app'
               and t.relname = 'recording_provider_evidence_queue'
               and c.conname = %s
            """,
            (constraint_name,),
        )
    ).fetchone()
    assert row is not None, f"{constraint_name} is not present in this schema"
    values = frozenset(_ALLOWED_LITERAL.findall(str(row["definition"])))
    assert values, f"could not read allowed values out of {constraint_name}"
    return values


async def test_p8e_real_schema_verified_livekit_evidence_reaches_the_queue() -> None:
    """The five webhook shapes a recording actually produces, end to end.

    Nothing here asserts that the values are "correct strings" — the insert
    either happened under the real constraints or the call raised. What the
    assertions add is that the row carries the meaning the contract gives it.
    """

    with _isolated_p8e_database() as database_conninfo:
        with psycopg.connect(
            database_conninfo,
            autocommit=True,
            row_factory=dict_row,
        ) as seed_conn:
            teacher_id, classroom_id = _seed_product_home(seed_conn)
            lineage = _seed_recording_lineage(
                seed_conn,
                teacher_id=teacher_id,
                classroom_id=classroom_id,
            )
            attempt = seed_conn.execute(
                """
                select provider_egress_reference
                  from app.gathering_recording_attempts
                 where id = %s::uuid
                """,
                (lineage.attempt_id,),
            ).fetchone()
            assert attempt is not None
            egress_id = str(attempt["provider_egress_reference"])
            gathering_room = seed_conn.execute(
                """
                select provider_room_id
                  from app.provider_room_mappings
                 where classroom_id = %s::uuid
                """,
                (classroom_id,),
            ).fetchone()
            assert gathering_room is not None
            room_name = str(gathering_room["provider_room_id"])

        conn = await psycopg.AsyncConnection.connect(
            database_conninfo,
            row_factory=dict_row,
        )
        try:
            pool = _SingleConnectionPool(conn)
            object_key = f"live-recordings/{lineage.recording_id}/output.mp4"

            events: list[tuple[str, str, str, dict[str, Any], str, str]] = [
                (
                    "capture start observed",
                    "egress_started",
                    "EV_p8e_started",
                    _egress_payload(
                        event="egress_started",
                        event_id="EV_p8e_started",
                        egress_id=egress_id,
                        room_name=room_name,
                        status="EGRESS_STARTING",
                    ),
                    "egress_starting",
                    "nonterminal",
                ),
                (
                    "recording active",
                    "egress_updated",
                    "EV_p8e_active",
                    _egress_payload(
                        event="egress_updated",
                        event_id="EV_p8e_active",
                        egress_id=egress_id,
                        room_name=room_name,
                        status="EGRESS_ACTIVE",
                        file_results=[_file_result(object_key)],
                    ),
                    "egress_active",
                    "nonterminal",
                ),
                (
                    "recording winding down",
                    "egress_updated",
                    "EV_p8e_ending",
                    _egress_payload(
                        event="egress_updated",
                        event_id="EV_p8e_ending",
                        egress_id=egress_id,
                        room_name=room_name,
                        status="EGRESS_ENDING",
                        file_results=[_file_result(object_key)],
                    ),
                    "egress_ending",
                    "nonterminal",
                ),
                (
                    "terminal success with one declared output",
                    "egress_ended",
                    "EV_p8e_complete",
                    _egress_payload(
                        event="egress_ended",
                        event_id="EV_p8e_complete",
                        egress_id=egress_id,
                        room_name=room_name,
                        status="EGRESS_COMPLETE",
                        file_results=[_file_result(object_key)],
                    ),
                    "egress_complete",
                    "success",
                ),
                (
                    "terminal failure",
                    "egress_ended",
                    "EV_p8e_failed",
                    _egress_payload(
                        event="egress_ended",
                        event_id="EV_p8e_failed",
                        egress_id=egress_id,
                        room_name=room_name,
                        status="EGRESS_FAILED",
                        error="egress worker died",
                    ),
                    "egress_failed",
                    "failure",
                ),
            ]

            for (
                label,
                event_class,
                event_id,
                payload,
                expected_status,
                expected_class,
            ) in events:
                decision = (
                    await provider_service.persist_verified_livekit_recording_evidence(
                        provider_scope_hash=SCOPE_HASH,
                        provider_event_id=event_id,
                        payload_hash=hashlib.sha256(
                            event_id.encode("utf-8")
                        ).hexdigest(),
                        event_class=event_class,
                        payload=payload,
                        connection_pool=pool,
                    )
                )
                assert decision.status == "accepted", label
                assert decision.queued is True, label
                assert decision.queue_id is not None

                row = await _fetch_queue_row(conn, decision.queue_id)
                assert row["normalized_status"] == expected_status, label
                assert row["terminal_outcome_class"] == expected_class, label
                # Correlation resolved off the seeded attempt, so the row also
                # had to satisfy `..._lineage_shape_check`, which demands the
                # full Gathering/Recording/attempt/command lineage when the
                # status is `exact`.
                assert row["correlation_status"] == "exact", label
                assert str(row["recording_id"]) == lineage.recording_id, label
                assert row["queue_status"] == "queued", label

            # The five rows this module wrote, on top of the two the lineage
            # fixture seeds for its own purposes.
            written = await (
                await conn.execute(
                    """
                    select count(*)::int as total
                      from app.recording_provider_evidence_queue
                     where recording_id = %s::uuid
                    """,
                    (lineage.recording_id,),
                )
            ).fetchone()
            assert written is not None
            assert written["total"] == 7

            # The declared output reached its own table for the terminal
            # success, and the signed URL did not follow it there.
            outputs = await (
                await conn.execute(
                    """
                    select output.provider_object_identity
                      from app.recording_provider_output_evidence output
                      join app.recording_provider_evidence_queue queue
                        on queue.id = output.evidence_id
                     where queue.normalized_status = 'egress_complete'
                       and queue.recording_id = %s::uuid
                       and queue.queue_status = 'queued'
                    """,
                    (lineage.recording_id,),
                )
            ).fetchall()
            assert [row["provider_object_identity"] for row in outputs] == [object_key]
        finally:
            await conn.close()


async def test_p8e_producible_vocabulary_is_inside_the_schema_constraints() -> None:
    """Every value the producer can emit, against the sets the schema allows.

    The five events above sample the space. This walks all of it: each pinned
    status plus the unknown fallback, crossed with every event class and both
    output shapes, checked against the literals read out of the two CHECK
    constraints in the schema that was just replayed. It is the test that would
    have caught the original clash on the first status it tried.
    """

    with _isolated_p8e_database() as database_conninfo:
        conn = await psycopg.AsyncConnection.connect(
            database_conninfo,
            row_factory=dict_row,
        )
        try:
            allowed_status = await _allowed_values(
                conn, "recording_provider_evidence_queue_normalized_status_check"
            )
            allowed_class = await _allowed_values(
                conn, "recording_provider_evidence_queue_terminal_class_check"
            )

            assert allowed_class == {
                "nonterminal",
                "success",
                "failure",
                "indeterminate",
            }
            assert "egress_status_unknown" not in allowed_status
            assert "indeterminate" in allowed_status

            wire_values: list[Any] = [
                *range(-1, 9),
                *provider_service._PINNED_STATUS_BY_PROVIDER_NAME,
                "egress_active",
                "COMPLETE",
                "",
                True,
                None,
                12.5,
            ]
            seen_statuses: set[str] = set()
            for wire in wire_values:
                status, known = provider_service._normalize_status(wire)
                seen_statuses.add(status)
                assert status in allowed_status, (wire, status)
                for event_class in sorted(provider_service.SUPPORTED_EVENT_CLASSES):
                    for output_count, output_resolved in (
                        (0, False),
                        (1, True),
                        (1, False),
                        (2, False),
                    ):
                        outcome, reason = provider_service._classify(
                            event_class=event_class,
                            status=status,
                            status_known=known,
                            output_count=output_count,
                            output_resolved=output_resolved,
                        )
                        assert outcome in allowed_class, (
                            wire,
                            event_class,
                            outcome,
                        )
                        assert reason.startswith("recording_provider_evidence_")

            # The walk really did reach every pinned status and the fallback,
            # so "all values are allowed" is not vacuously true.
            assert seen_statuses == set(
                provider_service._PINNED_STATUS_BY_NUMBER.values()
            ) | {"indeterminate"}
        finally:
            await conn.close()
