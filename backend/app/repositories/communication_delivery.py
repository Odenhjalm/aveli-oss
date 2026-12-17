from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationDeliveryRow = dict[str, Any]
CommunicationDeliveryRequestRow = dict[str, Any]
CommunicationDeliveryEventRow = dict[str, Any]


_DELIVERY_RETURNING = """
    id::text as communication_delivery_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    recipient_resolution_id::text as recipient_resolution_id,
    channel_routing_id::text as channel_routing_id,
    communication_schedule_id::text as communication_schedule_id,
    delivery_status,
    delivery_strategy,
    selected_request_count,
    deferred_request_count,
    blocked_request_count,
    request_id,
    request_fingerprint,
    orchestration_metadata,
    failure_code,
    failure_detail,
    orchestrated_by_subject_id::text as orchestrated_by_subject_id,
    orchestrated_at,
    ready_at,
    deferred_at,
    blocked_at,
    cancelled_at,
    failed_at,
    completed_at,
    superseded_at,
    created_at,
    updated_at
"""


_REQUEST_RETURNING = """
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


_EVENT_RETURNING = """
    id::text as event_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    event_sequence,
    delivery_event_sequence,
    event_type,
    previous_delivery_status,
    next_delivery_status,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def get_delivery_by_intent_for_update(
    *,
    communication_intent_id: str,
    conn: Any,
) -> CommunicationDeliveryRow | None:
    query = f"""
        select {_DELIVERY_RETURNING}
          from app.communication_deliveries
         where communication_intent_id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_delivery_by_intent(
    *,
    communication_intent_id: str,
) -> CommunicationDeliveryRow | None:
    query = f"""
        select {_DELIVERY_RETURNING}
          from app.communication_deliveries
         where communication_intent_id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_intent_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_delivery(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    recipient_resolution_id: str,
    channel_routing_id: str,
    communication_schedule_id: str | None,
    delivery_status: str,
    delivery_strategy: str,
    selected_request_count: int,
    deferred_request_count: int,
    blocked_request_count: int,
    request_id: str,
    request_fingerprint: str,
    orchestration_metadata: dict[str, Any],
    failure_code: str | None,
    failure_detail: str | None,
    orchestrated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationDeliveryRow:
    query = f"""
        insert into app.communication_deliveries (
            communication_intent_id,
            communication_campaign_id,
            recipient_resolution_id,
            channel_routing_id,
            communication_schedule_id,
            delivery_status,
            delivery_strategy,
            selected_request_count,
            deferred_request_count,
            blocked_request_count,
            request_id,
            request_fingerprint,
            orchestration_metadata,
            failure_code,
            failure_detail,
            orchestrated_by_subject_id,
            orchestrated_at,
            ready_at,
            deferred_at,
            blocked_at,
            cancelled_at,
            failed_at,
            completed_at,
            superseded_at
        )
        values (
            %s::uuid,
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
            %s::jsonb,
            %s,
            %s,
            %s::uuid,
            clock_timestamp(),
            case when %s = 'ready_for_provider' then clock_timestamp() else null end,
            case when %s = 'deferred' then clock_timestamp() else null end,
            case when %s = 'blocked' then clock_timestamp() else null end,
            case when %s = 'cancelled' then clock_timestamp() else null end,
            case when %s = 'failed' then clock_timestamp() else null end,
            case when %s = 'completed' then clock_timestamp() else null end,
            case when %s = 'superseded' then clock_timestamp() else null end
        )
        on conflict (communication_intent_id)
        do update set
            communication_campaign_id = excluded.communication_campaign_id,
            recipient_resolution_id = excluded.recipient_resolution_id,
            channel_routing_id = excluded.channel_routing_id,
            communication_schedule_id = excluded.communication_schedule_id,
            delivery_status = excluded.delivery_status,
            delivery_strategy = excluded.delivery_strategy,
            selected_request_count = excluded.selected_request_count,
            deferred_request_count = excluded.deferred_request_count,
            blocked_request_count = excluded.blocked_request_count,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            orchestration_metadata = excluded.orchestration_metadata,
            failure_code = excluded.failure_code,
            failure_detail = excluded.failure_detail,
            orchestrated_by_subject_id = excluded.orchestrated_by_subject_id,
            orchestrated_at = clock_timestamp(),
            ready_at = case
                when excluded.delivery_status = 'ready_for_provider' then clock_timestamp()
                else null
            end,
            deferred_at = case
                when excluded.delivery_status = 'deferred' then clock_timestamp()
                else null
            end,
            blocked_at = case
                when excluded.delivery_status = 'blocked' then clock_timestamp()
                else null
            end,
            cancelled_at = case
                when excluded.delivery_status = 'cancelled' then clock_timestamp()
                else null
            end,
            failed_at = case
                when excluded.delivery_status = 'failed' then clock_timestamp()
                else null
            end,
            completed_at = case
                when excluded.delivery_status = 'completed' then clock_timestamp()
                else null
            end,
            superseded_at = case
                when excluded.delivery_status = 'superseded' then clock_timestamp()
                else null
            end,
            updated_at = clock_timestamp()
        returning {_DELIVERY_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_intent_id,
                communication_campaign_id,
                recipient_resolution_id,
                channel_routing_id,
                communication_schedule_id,
                delivery_status,
                delivery_strategy,
                selected_request_count,
                deferred_request_count,
                blocked_request_count,
                request_id,
                request_fingerprint,
                Jsonb(orchestration_metadata),
                failure_code,
                failure_detail,
                orchestrated_by_subject_id,
                delivery_status,
                delivery_status,
                delivery_status,
                delivery_status,
                delivery_status,
                delivery_status,
                delivery_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("communication delivery upsert returned no row")
    return dict(row)


async def replace_delivery_requests(
    *,
    communication_delivery_id: str,
    communication_intent_id: str,
    channel_routing_id: str,
    requests: tuple[dict[str, Any], ...],
    conn: Any,
) -> list[CommunicationDeliveryRequestRow]:
    delete_query = """
        delete from app.communication_delivery_requests
         where communication_delivery_id = %s::uuid
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(delete_query, (communication_delivery_id,))

    inserted: list[CommunicationDeliveryRequestRow] = []
    insert_query = f"""
        insert into app.communication_delivery_requests (
            communication_delivery_id,
            communication_intent_id,
            channel_routing_id,
            communication_route_decision_id,
            communication_recipient_id,
            subject_id,
            communication_preference_id,
            communication_schedule_id,
            channel_ref,
            delivery_request_state,
            orchestration_reason,
            orchestration_rank,
            priority_rank,
            delivery_orchestration_context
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
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning {_REQUEST_RETURNING}
    """
    for request in requests:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    communication_delivery_id,
                    communication_intent_id,
                    channel_routing_id,
                    request["communication_route_decision_id"],
                    request["communication_recipient_id"],
                    request["subject_id"],
                    request.get("communication_preference_id"),
                    request.get("communication_schedule_id"),
                    request["channel_ref"],
                    request["delivery_request_state"],
                    request["orchestration_reason"],
                    request["orchestration_rank"],
                    request["priority_rank"],
                    Jsonb(request.get("delivery_orchestration_context") or {}),
                ),
            )
            row = await cur.fetchone()
        if row is None:  # pragma: no cover - insert invariant
            raise RuntimeError("communication delivery request insert returned no row")
        inserted.append(dict(row))
    return inserted


async def list_delivery_requests_for_delivery(
    *,
    communication_delivery_id: str,
    conn: Any | None = None,
) -> list[CommunicationDeliveryRequestRow]:
    query = f"""
        select {_REQUEST_RETURNING}
          from app.communication_delivery_requests
         where communication_delivery_id = %s::uuid
         order by subject_id::text asc, orchestration_rank asc, channel_ref asc
    """

    async def _execute(active_conn: Any) -> list[CommunicationDeliveryRequestRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_delivery_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationDeliveryEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_delivery_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_delivery_event(
    *,
    communication_delivery_id: str | None,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    event_type: str,
    previous_delivery_status: str | None,
    next_delivery_status: str,
    actor_subject_id: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationDeliveryEventRow:
    query = f"""
        insert into app.communication_delivery_events (
            communication_delivery_id,
            communication_intent_id,
            communication_campaign_id,
            delivery_event_sequence,
            event_type,
            previous_delivery_status,
            next_delivery_status,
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
                select coalesce(max(existing.delivery_event_sequence), 0) + 1
                  from app.communication_delivery_events as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            %s,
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
                communication_delivery_id,
                communication_intent_id,
                communication_campaign_id,
                communication_intent_id,
                event_type,
                previous_delivery_status,
                next_delivery_status,
                actor_subject_id,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication delivery event insert returned no row")
    return dict(row)
