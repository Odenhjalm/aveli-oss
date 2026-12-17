from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationRetryRow = dict[str, Any]
CommunicationRetryEventRow = dict[str, Any]
CommunicationRetryHistoryContextRow = dict[str, Any]


_RETRY_RETURNING = """
    id::text as communication_retry_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_delivery_request_id::text as communication_delivery_request_id,
    communication_delivery_evidence_id::text as communication_delivery_evidence_id,
    communication_history_id::text as communication_history_id,
    communication_recipient_id::text as communication_recipient_id,
    subject_id::text as subject_id,
    channel_ref,
    retry_sequence,
    intent_retry_sequence,
    delivery_request_retry_attempt,
    retry_lifecycle_state,
    retry_policy_ref,
    retry_reason,
    source_history_event_state,
    source_evidence_state,
    correlation_ref,
    retry_scheduled_for,
    retry_metadata,
    request_id,
    request_fingerprint,
    scheduled_by_subject_id::text as scheduled_by_subject_id,
    scheduled_at,
    created_at
"""

_EVENT_RETURNING = """
    id::text as event_id,
    communication_retry_id::text as communication_retry_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    retry_event_sequence,
    event_type,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""

_HISTORY_CONTEXT_RETURNING = """
    history.id::text as communication_history_id,
    history.communication_intent_id::text as communication_intent_id,
    history.communication_campaign_id::text as communication_campaign_id,
    history.communication_delivery_id::text as communication_delivery_id,
    history.communication_delivery_request_id::text
      as communication_delivery_request_id,
    history.communication_delivery_evidence_id::text
      as communication_delivery_evidence_id,
    history.communication_recipient_id::text as communication_recipient_id,
    history.subject_id::text as subject_id,
    history.channel_ref,
    history.history_event_state,
    history.history_event_reason,
    history.correlation_ref,
    evidence.evidence_state,
    evidence.evidence_reason
"""


async def get_history_context_for_retry(
    *,
    communication_history_id: str,
    conn: Any,
) -> CommunicationRetryHistoryContextRow | None:
    query = f"""
        select {_HISTORY_CONTEXT_RETURNING}
          from app.communication_history_entries as history
          join app.communication_delivery_evidence as evidence
            on evidence.id = history.communication_delivery_evidence_id
         where history.id = %s::uuid
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_history_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_retry_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationRetryEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_retry_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_retry_by_id(
    *,
    communication_retry_id: str,
    conn: Any | None = None,
) -> CommunicationRetryRow | None:
    query = f"""
        select {_RETRY_RETURNING}
          from app.communication_retries
         where id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> CommunicationRetryRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_retry_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_retry_by_history_id(
    *,
    communication_history_id: str,
    conn: Any,
) -> CommunicationRetryRow | None:
    query = f"""
        select {_RETRY_RETURNING}
          from app.communication_retries
         where communication_history_id = %s::uuid
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_history_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def count_retries_for_delivery_request(
    *,
    communication_delivery_request_id: str,
    conn: Any,
) -> int:
    query = """
        select count(*)
          from app.communication_retries
         where communication_delivery_request_id = %s::uuid
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_delivery_request_id,))
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def insert_retry(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    communication_delivery_id: str,
    communication_delivery_request_id: str,
    communication_delivery_evidence_id: str,
    communication_history_id: str,
    communication_recipient_id: str,
    subject_id: str,
    channel_ref: str,
    delivery_request_retry_attempt: int,
    retry_policy_ref: str,
    retry_reason: str,
    source_history_event_state: str,
    source_evidence_state: str,
    correlation_ref: str | None,
    retry_scheduled_for: Any,
    retry_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    scheduled_by_subject_id: str | None,
    conn: Any,
) -> CommunicationRetryRow:
    query = f"""
        insert into app.communication_retries (
            communication_intent_id,
            communication_campaign_id,
            communication_delivery_id,
            communication_delivery_request_id,
            communication_delivery_evidence_id,
            communication_history_id,
            communication_recipient_id,
            subject_id,
            channel_ref,
            intent_retry_sequence,
            delivery_request_retry_attempt,
            retry_policy_ref,
            retry_reason,
            source_history_event_state,
            source_evidence_state,
            correlation_ref,
            retry_scheduled_for,
            retry_metadata,
            request_id,
            request_fingerprint,
            scheduled_by_subject_id
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.intent_retry_sequence), 0) + 1
                  from app.communication_retries as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            %s,
            %s,
            %s,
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
        returning {_RETRY_RETURNING}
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
                communication_history_id,
                communication_recipient_id,
                subject_id,
                channel_ref,
                communication_intent_id,
                delivery_request_retry_attempt,
                retry_policy_ref,
                retry_reason,
                source_history_event_state,
                source_evidence_state,
                correlation_ref,
                retry_scheduled_for,
                Jsonb(retry_metadata),
                request_id,
                request_fingerprint,
                scheduled_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication retry insert returned no row")
    return dict(row)


async def append_retry_event(
    *,
    communication_retry_id: str,
    communication_intent_id: str,
    event_type: str,
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str,
    audit_metadata: dict[str, Any],
    conn: Any,
) -> CommunicationRetryEventRow:
    query = f"""
        insert into app.communication_retry_events (
            communication_retry_id,
            communication_intent_id,
            retry_event_sequence,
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
                select coalesce(max(existing.retry_event_sequence), 0) + 1
                  from app.communication_retry_events as existing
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
                communication_retry_id,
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
        raise RuntimeError("communication retry event returned no row")
    return dict(row)
