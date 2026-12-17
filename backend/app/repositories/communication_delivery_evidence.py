from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationDeliveryEvidenceRow = dict[str, Any]
CommunicationDeliveryEvidenceEventRow = dict[str, Any]
CommunicationDeliveryRequestRow = dict[str, Any]
CommunicationProviderAdapterHandoffRow = dict[str, Any]


_DELIVERY_REQUEST_RETURNING = """
    id::text as communication_delivery_request_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_intent_id::text as communication_intent_id,
    channel_routing_id::text as channel_routing_id,
    communication_route_decision_id::text as communication_route_decision_id,
    communication_recipient_id::text as communication_recipient_id,
    subject_id::text as subject_id,
    communication_preference_id::text as communication_preference_id,
    communication_schedule_id::text as communication_schedule_id,
    channel_ref,
    delivery_request_state,
    orchestration_reason,
    orchestration_rank,
    priority_rank,
    delivery_orchestration_context,
    created_at,
    updated_at
"""


_HANDOFF_RETURNING = """
    id::text as communication_provider_adapter_handoff_id,
    communication_provider_adapter_id::text as communication_provider_adapter_id,
    provider_adapter_ref,
    communication_delivery_id::text as communication_delivery_id,
    communication_delivery_request_id::text as communication_delivery_request_id,
    communication_intent_id::text as communication_intent_id,
    channel_ref,
    handoff_state,
    handoff_reason,
    transport_instruction_ref,
    adapter_policy_ref,
    adapter_context,
    request_id,
    request_fingerprint,
    prepared_by_subject_id::text as prepared_by_subject_id,
    prepared_at,
    created_at,
    updated_at
"""


_EVIDENCE_RETURNING = """
    id::text as communication_delivery_evidence_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_delivery_request_id::text as communication_delivery_request_id,
    communication_intent_id::text as communication_intent_id,
    communication_provider_adapter_handoff_id::text
      as communication_provider_adapter_handoff_id,
    provider_adapter_ref,
    channel_ref,
    evidence_state,
    evidence_lifecycle_state,
    evidence_source_kind,
    evidence_source_ref,
    evidence_signal_kind,
    evidence_reason,
    provider_message_ref,
    correlation_ref,
    provider_event_at,
    evidence_observed_at,
    evidence_metadata,
    request_id,
    request_fingerprint,
    recorded_by_subject_id::text as recorded_by_subject_id,
    recorded_at,
    created_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    communication_delivery_evidence_id::text as communication_delivery_evidence_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_delivery_request_id::text as communication_delivery_request_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    evidence_event_sequence,
    event_type,
    evidence_state,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def get_delivery_request_for_update(
    *,
    communication_delivery_request_id: str,
    conn: Any,
) -> CommunicationDeliveryRequestRow | None:
    query = f"""
        select {_DELIVERY_REQUEST_RETURNING}
          from app.communication_delivery_requests
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_delivery_request_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_provider_adapter_handoff_for_update(
    *,
    communication_provider_adapter_handoff_id: str,
    conn: Any,
) -> CommunicationProviderAdapterHandoffRow | None:
    query = f"""
        select {_HANDOFF_RETURNING}
          from app.communication_provider_adapter_handoffs
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_provider_adapter_handoff_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_evidence_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationDeliveryEvidenceEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_delivery_evidence_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_evidence_by_id(
    *,
    communication_delivery_evidence_id: str,
    conn: Any | None = None,
) -> CommunicationDeliveryEvidenceRow | None:
    query = f"""
        select {_EVIDENCE_RETURNING}
          from app.communication_delivery_evidence
         where id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> CommunicationDeliveryEvidenceRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_delivery_evidence_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_evidence_by_source_identity(
    *,
    communication_delivery_request_id: str,
    evidence_state: str,
    evidence_source_kind: str,
    evidence_source_ref: str,
    conn: Any,
) -> CommunicationDeliveryEvidenceRow | None:
    query = f"""
        select {_EVIDENCE_RETURNING}
          from app.communication_delivery_evidence
         where communication_delivery_request_id = %s::uuid
           and evidence_state = %s
           and evidence_source_kind = %s
           and evidence_source_ref = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_delivery_request_id,
                evidence_state,
                evidence_source_kind,
                evidence_source_ref,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_delivery_evidence(
    *,
    communication_delivery_id: str,
    communication_delivery_request_id: str,
    communication_intent_id: str,
    communication_provider_adapter_handoff_id: str | None,
    provider_adapter_ref: str | None,
    channel_ref: str,
    evidence_state: str,
    evidence_source_kind: str,
    evidence_source_ref: str,
    evidence_signal_kind: str,
    evidence_reason: str,
    provider_message_ref: str | None,
    correlation_ref: str | None,
    provider_event_at: Any | None,
    evidence_observed_at: Any | None,
    evidence_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    recorded_by_subject_id: str | None,
    conn: Any,
) -> CommunicationDeliveryEvidenceRow:
    query = f"""
        insert into app.communication_delivery_evidence (
            communication_delivery_id,
            communication_delivery_request_id,
            communication_intent_id,
            communication_provider_adapter_handoff_id,
            provider_adapter_ref,
            channel_ref,
            evidence_state,
            evidence_source_kind,
            evidence_source_ref,
            evidence_signal_kind,
            evidence_reason,
            provider_message_ref,
            correlation_ref,
            provider_event_at,
            evidence_observed_at,
            evidence_metadata,
            request_id,
            request_fingerprint,
            recorded_by_subject_id
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            coalesce(%s::timestamptz, now()),
            %s::jsonb,
            %s,
            %s,
            %s::uuid
        )
        returning {_EVIDENCE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_delivery_id,
                communication_delivery_request_id,
                communication_intent_id,
                communication_provider_adapter_handoff_id,
                provider_adapter_ref,
                channel_ref,
                evidence_state,
                evidence_source_kind,
                evidence_source_ref,
                evidence_signal_kind,
                evidence_reason,
                provider_message_ref,
                correlation_ref,
                provider_event_at,
                evidence_observed_at,
                Jsonb(evidence_metadata),
                request_id,
                request_fingerprint,
                recorded_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication delivery evidence insert returned no row")
    return dict(row)


async def append_delivery_evidence_event(
    *,
    communication_delivery_evidence_id: str,
    communication_delivery_id: str,
    communication_delivery_request_id: str,
    communication_intent_id: str,
    event_type: str,
    evidence_state: str,
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str,
    audit_metadata: dict[str, Any],
    conn: Any,
) -> CommunicationDeliveryEvidenceEventRow:
    query = f"""
        insert into app.communication_delivery_evidence_events (
            communication_delivery_evidence_id,
            communication_delivery_id,
            communication_delivery_request_id,
            communication_intent_id,
            evidence_event_sequence,
            event_type,
            evidence_state,
            actor_subject_id,
            request_id,
            request_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.evidence_event_sequence), 0) + 1
                  from app.communication_delivery_evidence_events as existing
                 where existing.communication_delivery_id = %s::uuid
            ),
            %s,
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
                communication_delivery_evidence_id,
                communication_delivery_id,
                communication_delivery_request_id,
                communication_intent_id,
                communication_delivery_id,
                event_type,
                evidence_state,
                actor_subject_id,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication delivery evidence event returned no row")
    return dict(row)
