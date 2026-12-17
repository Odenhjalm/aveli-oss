from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationHistoryRow = dict[str, Any]
CommunicationHistoryEventRow = dict[str, Any]
CommunicationHistoryEvidenceRow = dict[str, Any]


_HISTORY_RETURNING = """
    id::text as communication_history_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_delivery_request_id::text as communication_delivery_request_id,
    communication_delivery_evidence_id::text as communication_delivery_evidence_id,
    communication_recipient_id::text as communication_recipient_id,
    subject_id::text as subject_id,
    channel_ref,
    history_sequence,
    intent_history_sequence,
    history_lifecycle_state,
    history_event_type,
    history_event_state,
    history_event_reason,
    correlation_ref,
    history_occurred_at,
    history_metadata,
    request_id,
    request_fingerprint,
    recorded_by_subject_id::text as recorded_by_subject_id,
    recorded_at,
    created_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    communication_history_id::text as communication_history_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    history_event_sequence,
    event_type,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


_EVIDENCE_FOR_HISTORY_RETURNING = """
    evidence.id::text as communication_delivery_evidence_id,
    evidence.communication_delivery_id::text as communication_delivery_id,
    evidence.communication_delivery_request_id::text
      as communication_delivery_request_id,
    evidence.communication_intent_id::text as communication_intent_id,
    evidence.channel_ref,
    evidence.evidence_state,
    evidence.evidence_reason,
    evidence.correlation_ref,
    evidence.provider_event_at,
    evidence.evidence_observed_at,
    evidence.recorded_at as evidence_recorded_at,
    delivery.communication_campaign_id::text as communication_campaign_id,
    delivery_request.communication_recipient_id::text as communication_recipient_id,
    delivery_request.subject_id::text as subject_id
"""


async def get_delivery_evidence_for_history_for_update(
    *,
    communication_delivery_evidence_id: str,
    conn: Any,
) -> CommunicationHistoryEvidenceRow | None:
    query = f"""
        select {_EVIDENCE_FOR_HISTORY_RETURNING}
          from app.communication_delivery_evidence as evidence
          join app.communication_deliveries as delivery
            on delivery.id = evidence.communication_delivery_id
          join app.communication_delivery_requests as delivery_request
            on delivery_request.id = evidence.communication_delivery_request_id
         where evidence.id = %s::uuid
         for update of evidence
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_delivery_evidence_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_history_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationHistoryEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_history_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_history_by_id(
    *,
    communication_history_id: str,
    conn: Any | None = None,
) -> CommunicationHistoryRow | None:
    query = f"""
        select {_HISTORY_RETURNING}
          from app.communication_history_entries
         where id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> CommunicationHistoryRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_history_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_history_by_delivery_evidence_id(
    *,
    communication_delivery_evidence_id: str,
    conn: Any,
) -> CommunicationHistoryRow | None:
    query = f"""
        select {_HISTORY_RETURNING}
          from app.communication_history_entries
         where communication_delivery_evidence_id = %s::uuid
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_delivery_evidence_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_history_for_intent(
    *,
    communication_intent_id: str,
    conn: Any | None = None,
) -> list[CommunicationHistoryRow]:
    query = f"""
        select {_HISTORY_RETURNING}
          from app.communication_history_entries
         where communication_intent_id = %s::uuid
         order by history_occurred_at asc, intent_history_sequence asc, id asc
    """

    async def _execute(active_conn: Any) -> list[CommunicationHistoryRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_intent_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def insert_history_entry(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    communication_delivery_id: str,
    communication_delivery_request_id: str,
    communication_delivery_evidence_id: str,
    communication_recipient_id: str,
    subject_id: str,
    channel_ref: str,
    history_event_type: str,
    history_event_state: str,
    history_event_reason: str,
    correlation_ref: str | None,
    history_occurred_at: Any,
    history_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    recorded_by_subject_id: str | None,
    conn: Any,
) -> CommunicationHistoryRow:
    query = f"""
        insert into app.communication_history_entries (
            communication_intent_id,
            communication_campaign_id,
            communication_delivery_id,
            communication_delivery_request_id,
            communication_delivery_evidence_id,
            communication_recipient_id,
            subject_id,
            channel_ref,
            intent_history_sequence,
            history_event_type,
            history_event_state,
            history_event_reason,
            correlation_ref,
            history_occurred_at,
            history_metadata,
            request_id,
            request_fingerprint,
            recorded_by_subject_id
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            (
                select coalesce(max(existing.intent_history_sequence), 0) + 1
                  from app.communication_history_entries as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s,
            %s::timestamptz,
            %s::jsonb,
            %s,
            %s,
            %s::uuid
        )
        returning {_HISTORY_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_intent_id,
                communication_campaign_id,
                communication_delivery_id,
                communication_delivery_request_id,
                communication_delivery_evidence_id,
                communication_recipient_id,
                subject_id,
                channel_ref,
                communication_intent_id,
                history_event_type,
                history_event_state,
                history_event_reason,
                correlation_ref,
                history_occurred_at,
                Jsonb(history_metadata),
                request_id,
                request_fingerprint,
                recorded_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication history insert returned no row")
    return dict(row)


async def append_history_event(
    *,
    communication_history_id: str,
    communication_intent_id: str,
    event_type: str,
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str,
    audit_metadata: dict[str, Any],
    conn: Any,
) -> CommunicationHistoryEventRow:
    query = f"""
        insert into app.communication_history_events (
            communication_history_id,
            communication_intent_id,
            history_event_sequence,
            event_type,
            actor_subject_id,
            request_id,
            request_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.history_event_sequence), 0) + 1
                  from app.communication_history_events as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            %s,
            %s::uuid,
            %s,
            %s,
            %s::jsonb
        )
        returning {_EVENT_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_history_id,
                communication_intent_id,
                communication_intent_id,
                event_type,
                actor_subject_id,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication history event returned no row")
    return dict(row)
