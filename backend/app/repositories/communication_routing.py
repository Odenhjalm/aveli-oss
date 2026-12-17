from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationChannelRoutingRow = dict[str, Any]
CommunicationRouteDecisionRow = dict[str, Any]
CommunicationChannelRoutingEventRow = dict[str, Any]
CommunicationRoutingPreferenceRow = dict[str, Any]


_ROUTING_RETURNING = """
    id::text as channel_routing_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    recipient_resolution_id::text as recipient_resolution_id,
    communication_schedule_id::text as communication_schedule_id,
    routing_status,
    channel_policy_ref,
    routing_strategy,
    allowed_channel_count,
    blocked_channel_count,
    selected_decision_count,
    request_id,
    request_fingerprint,
    routing_metadata,
    failure_code,
    failure_detail,
    routed_by_subject_id::text as routed_by_subject_id,
    routed_at,
    stale_at,
    failed_at,
    superseded_at,
    created_at,
    updated_at
"""


_DECISION_RETURNING = """
    id::text as communication_route_decision_id,
    channel_routing_id::text as channel_routing_id,
    communication_intent_id::text as communication_intent_id,
    communication_recipient_id::text as communication_recipient_id,
    subject_id::text as subject_id,
    communication_preference_id::text as communication_preference_id,
    communication_schedule_id::text as communication_schedule_id,
    channel_ref,
    decision_state,
    eligibility_state,
    preference_state,
    decision_reason,
    fallback_rank,
    priority_rank,
    eligible_for_delivery,
    routing_evidence,
    created_at,
    updated_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    channel_routing_id::text as channel_routing_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    event_sequence,
    routing_event_sequence,
    event_type,
    previous_routing_status,
    next_routing_status,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


_PREFERENCE_RETURNING = """
    id::text as communication_preference_id,
    subject_id::text as subject_id,
    preference_scope,
    preference_key,
    communication_category,
    channel_ref,
    allowed_channels,
    disabled_channels,
    priority_overrides,
    delivery_windows,
    quiet_hours,
    digest_participation,
    preference_status,
    policy_override_ref,
    source_kind,
    request_id,
    request_fingerprint,
    preference_metadata,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    revoked_at,
    changed_at,
    inherited_at,
    overridden_at,
    created_at,
    updated_at
"""


async def get_routing_by_intent_for_update(
    *,
    communication_intent_id: str,
    conn: Any,
) -> CommunicationChannelRoutingRow | None:
    query = f"""
        select {_ROUTING_RETURNING}
          from app.communication_channel_routings
         where communication_intent_id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_routing_by_intent(
    *,
    communication_intent_id: str,
) -> CommunicationChannelRoutingRow | None:
    query = f"""
        select {_ROUTING_RETURNING}
          from app.communication_channel_routings
         where communication_intent_id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_intent_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_routing(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    recipient_resolution_id: str,
    communication_schedule_id: str | None,
    routing_status: str,
    channel_policy_ref: str,
    routing_strategy: str,
    allowed_channel_count: int,
    blocked_channel_count: int,
    selected_decision_count: int,
    request_id: str,
    request_fingerprint: str,
    routing_metadata: dict[str, Any],
    failure_code: str | None,
    failure_detail: str | None,
    routed_by_subject_id: str | None,
    conn: Any,
) -> CommunicationChannelRoutingRow:
    query = f"""
        insert into app.communication_channel_routings (
            communication_intent_id,
            communication_campaign_id,
            recipient_resolution_id,
            communication_schedule_id,
            routing_status,
            channel_policy_ref,
            routing_strategy,
            allowed_channel_count,
            blocked_channel_count,
            selected_decision_count,
            request_id,
            request_fingerprint,
            routing_metadata,
            failure_code,
            failure_detail,
            routed_by_subject_id,
            routed_at,
            stale_at,
            failed_at,
            superseded_at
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
            %s::jsonb,
            %s,
            %s,
            %s::uuid,
            clock_timestamp(),
            null,
            case when %s = 'failed' then clock_timestamp() else null end,
            null
        )
        on conflict (communication_intent_id)
        do update set
            communication_campaign_id = excluded.communication_campaign_id,
            recipient_resolution_id = excluded.recipient_resolution_id,
            communication_schedule_id = excluded.communication_schedule_id,
            routing_status = excluded.routing_status,
            channel_policy_ref = excluded.channel_policy_ref,
            routing_strategy = excluded.routing_strategy,
            allowed_channel_count = excluded.allowed_channel_count,
            blocked_channel_count = excluded.blocked_channel_count,
            selected_decision_count = excluded.selected_decision_count,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            routing_metadata = excluded.routing_metadata,
            failure_code = excluded.failure_code,
            failure_detail = excluded.failure_detail,
            routed_by_subject_id = excluded.routed_by_subject_id,
            routed_at = clock_timestamp(),
            stale_at = null,
            failed_at = case
                when excluded.routing_status = 'failed' then clock_timestamp()
                else null
            end,
            superseded_at = null,
            updated_at = clock_timestamp()
        returning {_ROUTING_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_intent_id,
                communication_campaign_id,
                recipient_resolution_id,
                communication_schedule_id,
                routing_status,
                channel_policy_ref,
                routing_strategy,
                allowed_channel_count,
                blocked_channel_count,
                selected_decision_count,
                request_id,
                request_fingerprint,
                Jsonb(routing_metadata),
                failure_code,
                failure_detail,
                routed_by_subject_id,
                routing_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("communication channel routing upsert returned no row")
    return dict(row)


async def replace_route_decisions(
    *,
    channel_routing_id: str,
    communication_intent_id: str,
    decisions: tuple[dict[str, Any], ...],
    conn: Any,
) -> list[CommunicationRouteDecisionRow]:
    delete_query = """
        delete from app.communication_channel_route_decisions
         where channel_routing_id = %s::uuid
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(delete_query, (channel_routing_id,))

    inserted: list[CommunicationRouteDecisionRow] = []
    insert_query = f"""
        insert into app.communication_channel_route_decisions (
            channel_routing_id,
            communication_intent_id,
            communication_recipient_id,
            subject_id,
            communication_preference_id,
            communication_schedule_id,
            channel_ref,
            decision_state,
            eligibility_state,
            preference_state,
            decision_reason,
            fallback_rank,
            priority_rank,
            eligible_for_delivery,
            routing_evidence
        )
        values (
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
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning {_DECISION_RETURNING}
    """
    for decision in decisions:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    channel_routing_id,
                    communication_intent_id,
                    decision["communication_recipient_id"],
                    decision["subject_id"],
                    decision.get("communication_preference_id"),
                    decision.get("communication_schedule_id"),
                    decision["channel_ref"],
                    decision["decision_state"],
                    decision["eligibility_state"],
                    decision["preference_state"],
                    decision["decision_reason"],
                    decision["fallback_rank"],
                    decision["priority_rank"],
                    decision["eligible_for_delivery"],
                    Jsonb(decision.get("routing_evidence") or {}),
                ),
            )
            row = await cur.fetchone()
        if row is None:  # pragma: no cover - insert invariant
            raise RuntimeError("communication route decision insert returned no row")
        inserted.append(dict(row))
    return inserted


async def list_route_decisions_for_routing(
    *,
    channel_routing_id: str,
    conn: Any | None = None,
) -> list[CommunicationRouteDecisionRow]:
    query = f"""
        select {_DECISION_RETURNING}
          from app.communication_channel_route_decisions
         where channel_routing_id = %s::uuid
         order by subject_id::text asc, fallback_rank asc, channel_ref asc
    """

    async def _execute(active_conn: Any) -> list[CommunicationRouteDecisionRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (channel_routing_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def list_active_preferences_for_subjects(
    *,
    subject_ids: tuple[str, ...],
    conn: Any,
) -> list[CommunicationRoutingPreferenceRow]:
    if not subject_ids:
        return []
    query = f"""
        select {_PREFERENCE_RETURNING}
          from app.communication_preferences
         where subject_id = any(%s::uuid[])
           and preference_status in (
               'active',
               'changed',
               'inherited',
               'overridden_by_policy'
           )
         order by subject_id::text asc, updated_at desc, id
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(subject_ids),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationChannelRoutingEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_channel_routing_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_routing_event(
    *,
    channel_routing_id: str | None,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    event_type: str,
    previous_routing_status: str | None,
    next_routing_status: str,
    actor_subject_id: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationChannelRoutingEventRow:
    query = f"""
        insert into app.communication_channel_routing_events (
            channel_routing_id,
            communication_intent_id,
            communication_campaign_id,
            routing_event_sequence,
            event_type,
            previous_routing_status,
            next_routing_status,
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
                select coalesce(max(existing.routing_event_sequence), 0) + 1
                  from app.communication_channel_routing_events as existing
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
                channel_routing_id,
                communication_intent_id,
                communication_campaign_id,
                communication_intent_id,
                event_type,
                previous_routing_status,
                next_routing_status,
                actor_subject_id,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication channel routing event insert returned no row")
    return dict(row)
