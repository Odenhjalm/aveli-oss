
from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
import re
from typing import Any

from psycopg.rows import dict_row

from ..db import pool


Row = dict[str, Any]

# The only columns any `set` clause in this module may assign.  Deliberately
# frozen and deliberately short: `last_proven_entity_state` is absent because
# §4.10 forbids this phase from ever writing it, and the timestamp columns are
# absent because the guard trigger stamps them itself (`V2_0150:781-791`).
# `test_..._publication_cg11_3.py` lints every `update` statement here against
# this tuple.
_TRANSITION_WRITABLE_COLUMNS: tuple[str, ...] = ("entity_state", "authority_version")

PERMITTED_SOURCE_STATES: dict[str, tuple[str, ...]] = {
    "publish": ("hidden",),
    "hide": ("published",),
    "archive": ("hidden", "published"),
    "remove": ("hidden", "archived"),
    "restore": ("archived", "removed"),
    "delete": ("removed",),
}

DECISION_TARGET_STATE: dict[str, str] = {
    "publish": "published",
    "hide": "hidden",
    "archive": "archived",
    "remove": "removed",
    "restore": "hidden",
    "delete": "deleted",
}

_REASON = re.compile(r"^[a-z0-9_.:,-]+$")

_REPLAY_BASIS_SELECT = """
    select
      replay.id::text as replay_id,
      replay.gathering_id::text as gathering_id,
      replay.recording_id::text as recording_id,
      replay.completed_recording_version,
      replay.recording_artifact_id::text as recording_artifact_id,
      replay.media_id::text as media_id,
      replay.entity_state,
      replay.last_proven_entity_state,
      replay.authority_version,
      replay.creation_envelope_id::text as creation_envelope_id,
      replay.created_event_id::text as created_event_id,
      replay.policy_version,
      media.state::text as media_state,
      media.purpose::text as media_purpose,
      binding.id::text as source_binding_event_id,
      binding.event_type as source_binding_event_type,
      binding.recording_id::text as bound_recording_id,
      binding.completed_recording_version as bound_completed_recording_version,
      binding.recording_artifact_id::text as bound_recording_artifact_id,
      binding.media_id::text as bound_media_id
    from app.gathering_replays replay
    join app.media_assets media
      on media.id = replay.media_id
    left join app.gathering_replay_source_binding_events binding
      on binding.replay_id = replay.id
    where replay.gathering_id = %s::uuid
    -- Gate point 3 reads current Media truth, so the row is frozen for the
    -- duration of the decision.  Only these two relations are locked: the
    -- Replay this decision concerns and the exact Media it is bound to.
    -- Widening it would take write locks on other authorities' relations for a
    -- decision that is none of their business.
    for update of replay, media
"""


@asynccontextmanager
async def _postgres_transaction() -> AsyncIterator[Any]:

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            yield conn
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


async def _fetchone(conn: Any, query: str, params: Sequence[Any] = ()) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _next_sequence(
    conn: Any, *, table: str, owner_column: str, owner_id: str
) -> int:

    row = await _fetchone(
        conn,
        f"select coalesce(max(event_sequence), 0) + 1 as next_sequence "
        f"from app.{table} where {owner_column} = %s::uuid",
        (owner_id,),
    )
    return int(row["next_sequence"]) if row else 1


def _safe_reason(value: Any, fallback: str) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    return normalized if _REASON.fullmatch(normalized) else fallback


def _require_text(value: Any, reason: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(reason)
    return normalized


# --------------------------------------------------------------------------
# The port members
# --------------------------------------------------------------------------


def transaction() -> Any:
    return _postgres_transaction()


async def load_publication_basis_for_update(
    *, gathering_id: str, conn: Any, **_: Any
) -> Row | None:

    gathering_id = _require_text(
        gathering_id, "replay_publication_gathering_identity_missing"
    )
    basis = await _fetchone(conn, _REPLAY_BASIS_SELECT, (gathering_id,))
    if basis is None:
        return None
    basis["unresolved_reconciliation"] = await _has_unresolved_reconciliation(
        conn, replay_id=str(basis["replay_id"])
    )
    return basis


async def _has_unresolved_reconciliation(conn: Any, *, replay_id: str) -> bool:
    """Gate point 6, at entity scope.

    The last entity-scoped reconciliation row for this identity decides: a
    ``reconciliation_required`` with no later ``reconciliation_resolved`` is an
    unresolved lifecycle conflict.  The entity state alone is not enough,
    because a reconciliation can be recorded against an identity that has since
    been moved back to its last proven state by something other than a
    recorded resolution.
    """

    row = await _fetchone(
        conn,
        """
        select event_type
        from app.gathering_replay_lifecycle_events
        where replay_id = %s::uuid
          and event_scope = 'entity'
          and event_type in ('reconciliation_required', 'reconciliation_resolved')
        order by event_sequence desc
        limit 1
        """,
        (replay_id,),
    )
    return bool(row) and row["event_type"] == "reconciliation_required"


async def load_last_publication_decision(
    *, replay_id: str, conn: Any, **_: Any
) -> Row | None:

    replay_id = _require_text(replay_id, "replay_publication_identity_missing")
    return await _fetchone(
        conn,
        """
        select event_type, from_state, to_state, authority_version
        from app.gathering_replay_publication_events
        where replay_id = %s::uuid
        order by event_sequence desc
        limit 1
        """,
        (replay_id,),
    )


async def apply_publication_decision(
    *,
    replay_id: str,
    gathering_id: str,
    decision: str,
    reason_code: str | None = None,
    conn: Any,
    **_: Any,
) -> Row | None:

    if decision not in PERMITTED_SOURCE_STATES:
        raise ValueError(f"replay_publication_unknown_decision:{decision}")

    target_state = DECISION_TARGET_STATE[decision]
    sources = PERMITTED_SOURCE_STATES[decision]
    safe = _safe_reason(reason_code, f"replay_publication_{decision}")

    transitioned = await _fetchone(
        conn,
        """
        with prev as (
          select id, entity_state
          from app.gathering_replays
          where id = %s::uuid
        )
        update app.gathering_replays replay
        set entity_state = %s,
            authority_version = authority_version + 1
        from prev
        where replay.id = prev.id
          and replay.gathering_id = %s::uuid
          and replay.entity_state = any(%s)
        returning replay.id::text as replay_id, prev.entity_state as from_state,
          replay.entity_state as entity_state, replay.authority_version,
          replay.last_proven_entity_state
        """,
        (replay_id, target_state, gathering_id, list(sources)),
    )
    if transitioned is None:
        return None

    from_state = transitioned["from_state"]
    authority_version = int(transitioned["authority_version"])

    await _fetchone(
        conn,
        """
        insert into app.gathering_replay_publication_events (
          id, replay_id, gathering_id, event_sequence, event_type,
          from_state, to_state, authority_version, reason_code
        ) values (
          gen_random_uuid(), %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s
        ) returning id::text as id
        """,
        (
            replay_id,
            gathering_id,
            await _next_sequence(
                conn,
                table="gathering_replay_publication_events",
                owner_column="replay_id",
                owner_id=replay_id,
            ),
            decision,
            from_state,
            transitioned["entity_state"],
            authority_version,
            safe,
        ),
    )

    await _append_entity_lifecycle_event(
        conn,
        replay_id=replay_id,
        gathering_id=gathering_id,
        event_type="lifecycle_transition",
        from_state=from_state,
        to_state=str(transitioned["entity_state"]),
        authority_version=authority_version,
        reason_code=safe,
    )
    return transitioned


async def require_entity_reconciliation(
    *,
    replay_id: str,
    gathering_id: str,
    reason_code: str,
    conn: Any,
    **_: Any,
) -> Row | None:

    safe = _safe_reason(reason_code, "replay_publication_reconciliation_required")
    transitioned = await _fetchone(
        conn,
        """
        with prev as (
          select id, entity_state
          from app.gathering_replays
          where id = %s::uuid
        )
        update app.gathering_replays replay
        set entity_state = 'reconciliation_required',
            authority_version = authority_version + 1
        from prev
        where replay.id = prev.id
          and replay.gathering_id = %s::uuid
          and replay.entity_state in ('hidden', 'published', 'archived', 'removed')
        returning replay.id::text as replay_id, prev.entity_state as from_state,
          replay.entity_state as entity_state, replay.authority_version,
          replay.last_proven_entity_state
        """,
        (replay_id, gathering_id),
    )
    if transitioned is None:
        return None
    await _append_entity_lifecycle_event(
        conn,
        replay_id=replay_id,
        gathering_id=gathering_id,
        event_type="reconciliation_required",
        from_state=transitioned["from_state"],
        to_state="reconciliation_required",
        authority_version=int(transitioned["authority_version"]),
        reason_code=safe,
    )
    return transitioned


async def resolve_entity_reconciliation(
    *,
    replay_id: str,
    gathering_id: str,
    reason_code: str,
    conn: Any,
    **_: Any,
) -> Row | None:
    """Exit reconciliation to the last proven safe state, and only to it.

    The statement *reads* ``last_proven_entity_state`` as the assigned value
    rather than being told a destination.  RP.5 permits exit "only to the last
    proven safe meaning" (``:334-335``), and this way the service never asserts
    what that meaning was — the column the trigger maintains decides, and a
    caller cannot get it wrong.
    """

    safe = _safe_reason(reason_code, "replay_publication_reconciliation_resolved")
    transitioned = await _fetchone(
        conn,
        """
        update app.gathering_replays
        set entity_state = last_proven_entity_state,
            authority_version = authority_version + 1
        where id = %s::uuid
          and gathering_id = %s::uuid
          and entity_state = 'reconciliation_required'
        returning id::text as replay_id, entity_state, authority_version,
          last_proven_entity_state
        """,
        (replay_id, gathering_id),
    )
    # No `prev` CTE here: the state being left is `reconciliation_required` by
    # the `where` clause, so it is known without reading it back.
    if transitioned is None:
        return None
    await _append_entity_lifecycle_event(
        conn,
        replay_id=replay_id,
        gathering_id=gathering_id,
        event_type="reconciliation_resolved",
        from_state="reconciliation_required",
        to_state=str(transitioned["entity_state"]),
        authority_version=int(transitioned["authority_version"]),
        reason_code=safe,
    )
    return transitioned


async def _append_entity_lifecycle_event(
    conn: Any,
    *,
    replay_id: str,
    gathering_id: str,
    event_type: str,
    from_state: str | None,
    to_state: str | None,
    authority_version: int,
    reason_code: str | None,
) -> None:

    sequence = await _next_sequence(
        conn,
        table="gathering_replay_lifecycle_events",
        owner_column="gathering_id",
        owner_id=gathering_id,
    )
    await _fetchone(
        conn,
        """
        insert into app.gathering_replay_lifecycle_events (
          id, event_scope, envelope_id, replay_id, gathering_id,
          event_sequence, event_type, from_state, to_state, authority_version,
          reason_code
        ) values (
          gen_random_uuid(), 'entity', null, %s::uuid, %s::uuid,
          %s, %s, %s, %s, %s, %s
        ) returning id::text as id
        """,
        (
            replay_id,
            gathering_id,
            sequence,
            event_type,
            from_state,
            to_state,
            authority_version,
            reason_code,
        ),
    )


class PostgresGatheringReplayPublicationRepository:
    """Satisfies ``BackendGatheringReplayPublicationRepository``.

    ``__getattr__`` delegation to this module's own functions, the shape
    ``PostgresBackendGatheringReplayRepository`` established one phase earlier.
    The port is a ``Protocol``, so nothing needs inheriting.
    """

    def transaction(self) -> Any:
        return _postgres_transaction()

    def __getattr__(self, name: str) -> Any:
        try:
            return globals()[name]
        except KeyError as exc:  # pragma: no cover - defensive
            raise AttributeError(name) from exc


__all__ = [
    "DECISION_TARGET_STATE",
    "PERMITTED_SOURCE_STATES",
    "PostgresGatheringReplayPublicationRepository",
    "apply_publication_decision",
    "load_last_publication_decision",
    "load_publication_basis_for_update",
    "require_entity_reconciliation",
    "resolve_entity_reconciliation",
    "transaction",
]
