from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationRecoveryRow = dict[str, Any]
CommunicationRecoveryActionRow = dict[str, Any]
CommunicationRecoveryEventRow = dict[str, Any]
CommunicationRecoveryHistoryContextRow = dict[str, Any]


_RECOVERY_RETURNING = """
    recovery.id::text as communication_recovery_id,
    action.id::text as communication_recovery_action_id,
    recovery.communication_intent_id::text as communication_intent_id,
    recovery.communication_campaign_id::text as communication_campaign_id,
    recovery.communication_delivery_id::text as communication_delivery_id,
    recovery.communication_delivery_request_id::text
      as communication_delivery_request_id,
    recovery.communication_delivery_evidence_id::text
      as communication_delivery_evidence_id,
    recovery.communication_history_id::text as communication_history_id,
    recovery.communication_recipient_id::text as communication_recipient_id,
    recovery.subject_id::text as subject_id,
    recovery.channel_ref,
    recovery.recovery_sequence,
    recovery.intent_recovery_sequence,
    recovery.recovery_lifecycle_state,
    recovery.recovery_policy_ref,
    recovery.recovery_reason,
    recovery.recovery_action_kind,
    action.action_state as recovery_action_state,
    recovery.escalation_eligible,
    recovery.source_history_event_state,
    recovery.source_evidence_state,
    recovery.correlation_ref,
    recovery.planned_for,
    recovery.recovery_metadata,
    recovery.request_id,
    recovery.request_fingerprint,
    recovery.planned_by_subject_id::text as planned_by_subject_id,
    recovery.planned_at,
    recovery.created_at
"""

_EVENT_RETURNING = """
    id::text as event_id,
    communication_recovery_id::text as communication_recovery_id,
    communication_recovery_action_id::text as communication_recovery_action_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    recovery_event_sequence,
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


async def get_history_context_for_recovery(
    *,
    communication_history_id: str,
    conn: Any,
) -> CommunicationRecoveryHistoryContextRow | None:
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


async def get_recovery_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationRecoveryEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_recovery_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_recovery_by_id(
    *,
    communication_recovery_id: str,
    conn: Any | None = None,
) -> CommunicationRecoveryRow | None:
    query = f"""
        select {_RECOVERY_RETURNING}
          from app.communication_recoveries as recovery
          join app.communication_recovery_actions as action
            on action.communication_recovery_id = recovery.id
         where recovery.id = %s::uuid
         order by action.recovery_action_sequence
         limit 1
    """

    async def _execute(active_conn: Any) -> CommunicationRecoveryRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_recovery_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_recovery_by_history_id(
    *,
    communication_history_id: str,
    conn: Any,
) -> CommunicationRecoveryRow | None:
    query = f"""
        select {_RECOVERY_RETURNING}
          from app.communication_recoveries as recovery
          join app.communication_recovery_actions as action
            on action.communication_recovery_id = recovery.id
         where recovery.communication_history_id = %s::uuid
         order by action.recovery_action_sequence
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_history_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_recovery(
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
    recovery_policy_ref: str,
    recovery_reason: str,
    recovery_action_kind: str,
    escalation_eligible: bool,
    source_history_event_state: str,
    source_evidence_state: str,
    correlation_ref: str | None,
    planned_for: Any,
    recovery_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    planned_by_subject_id: str | None,
    conn: Any,
) -> CommunicationRecoveryRow:
    query = """
        insert into app.communication_recoveries (
            communication_intent_id,
            communication_campaign_id,
            communication_delivery_id,
            communication_delivery_request_id,
            communication_delivery_evidence_id,
            communication_history_id,
            communication_recipient_id,
            subject_id,
            channel_ref,
            intent_recovery_sequence,
            recovery_policy_ref,
            recovery_reason,
            recovery_action_kind,
            escalation_eligible,
            source_history_event_state,
            source_evidence_state,
            correlation_ref,
            planned_for,
            recovery_metadata,
            request_id,
            request_fingerprint,
            planned_by_subject_id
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
                select coalesce(max(existing.intent_recovery_sequence), 0) + 1
                  from app.communication_recoveries as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            %s,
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
        returning id::text as communication_recovery_id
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
                recovery_policy_ref,
                recovery_reason,
                recovery_action_kind,
                escalation_eligible,
                source_history_event_state,
                source_evidence_state,
                correlation_ref,
                planned_for,
                Jsonb(recovery_metadata),
                request_id,
                request_fingerprint,
                planned_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication recovery insert returned no row")
    recovery = await get_recovery_by_id(
        communication_recovery_id=str(row["communication_recovery_id"]),
        conn=conn,
    )
    if recovery is None:  # pragma: no cover - insert trigger invariant
        raise RuntimeError("communication recovery insert missing action row")
    return recovery


async def append_recovery_event(
    *,
    communication_recovery_id: str,
    communication_recovery_action_id: str,
    communication_intent_id: str,
    event_type: str,
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str,
    audit_metadata: dict[str, Any],
    conn: Any,
) -> CommunicationRecoveryEventRow:
    query = f"""
        insert into app.communication_recovery_events (
            communication_recovery_id,
            communication_recovery_action_id,
            communication_intent_id,
            recovery_event_sequence,
            event_type,
            actor_subject_id,
            request_id,
            request_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.recovery_event_sequence), 0) + 1
                  from app.communication_recovery_events as existing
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
                communication_recovery_id,
                communication_recovery_action_id,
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
        raise RuntimeError("communication recovery event returned no row")
    return dict(row)
