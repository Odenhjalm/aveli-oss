from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationProjectionRow = dict[str, Any]
CommunicationProjectionEventRow = dict[str, Any]
CommunicationProjectionContextRow = dict[str, Any]


_PROJECTION_RETURNING = """
    projection.id::text as communication_projection_id,
    projection.communication_intent_id::text as communication_intent_id,
    projection.communication_campaign_id::text as communication_campaign_id,
    projection.communication_delivery_id::text as communication_delivery_id,
    projection.communication_delivery_request_id::text
      as communication_delivery_request_id,
    projection.communication_delivery_evidence_id::text
      as communication_delivery_evidence_id,
    projection.communication_history_id::text as communication_history_id,
    projection.communication_retry_id::text as communication_retry_id,
    projection.communication_recovery_id::text as communication_recovery_id,
    projection.communication_recovery_action_id::text
      as communication_recovery_action_id,
    projection.communication_recipient_id::text as communication_recipient_id,
    projection.subject_id::text as subject_id,
    projection.channel_ref,
    projection.surface_ref,
    projection.projection_context_ref,
    projection.projection_sequence,
    projection.intent_projection_sequence,
    projection.surface_projection_sequence,
    projection.projection_lifecycle_state,
    projection.visibility_state,
    projection.presentation_state,
    projection.projection_reason,
    projection.source_history_event_state,
    projection.source_evidence_state,
    projection.retry_lifecycle_state,
    projection.recovery_lifecycle_state,
    projection.recovery_action_state,
    projection.correlation_ref,
    projection.projection_metadata,
    projection.request_id,
    projection.request_fingerprint,
    projection.projected_by_subject_id::text as projected_by_subject_id,
    projection.projected_at,
    projection.created_at
"""

_EVENT_RETURNING = """
    id::text as event_id,
    communication_projection_id::text as communication_projection_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    projection_event_sequence,
    event_type,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""

_CONTEXT_RETURNING = """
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
    evidence.evidence_reason,
    retry.id::text as communication_retry_id,
    retry.retry_lifecycle_state,
    recovery.id::text as communication_recovery_id,
    recovery_action.id::text as communication_recovery_action_id,
    recovery.recovery_lifecycle_state,
    recovery_action.action_state as recovery_action_state
"""


async def get_projection_context(
    *,
    communication_history_id: str,
    conn: Any,
) -> CommunicationProjectionContextRow | None:
    query = f"""
        select {_CONTEXT_RETURNING}
          from app.communication_history_entries as history
          join app.communication_delivery_evidence as evidence
            on evidence.id = history.communication_delivery_evidence_id
          left join lateral (
            select retry_row.*
              from app.communication_retries as retry_row
             where retry_row.communication_history_id = history.id
             order by retry_row.created_at desc, retry_row.id desc
             limit 1
          ) as retry on true
          left join lateral (
            select recovery_row.*
              from app.communication_recoveries as recovery_row
             where recovery_row.communication_history_id = history.id
             order by recovery_row.created_at desc, recovery_row.id desc
             limit 1
          ) as recovery on true
          left join lateral (
            select action_row.*
              from app.communication_recovery_actions as action_row
             where action_row.communication_recovery_id = recovery.id
             order by action_row.recovery_action_sequence asc, action_row.id asc
             limit 1
          ) as recovery_action on true
         where history.id = %s::uuid
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_history_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_projection_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationProjectionEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_projection_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_projection_by_id(
    *,
    communication_projection_id: str,
    conn: Any | None = None,
) -> CommunicationProjectionRow | None:
    query = f"""
        select {_PROJECTION_RETURNING}
          from app.communication_projections as projection
         where projection.id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> CommunicationProjectionRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_projection_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_projection_by_history_surface_context(
    *,
    communication_history_id: str,
    surface_ref: str,
    projection_context_ref: str,
    conn: Any,
) -> CommunicationProjectionRow | None:
    query = f"""
        select {_PROJECTION_RETURNING}
          from app.communication_projections as projection
         where projection.communication_history_id = %s::uuid
           and projection.surface_ref = %s
           and projection.projection_context_ref = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (communication_history_id, surface_ref, projection_context_ref),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_projections_for_surface(
    *,
    surface_ref: str,
    projection_context_ref: str | None = None,
    limit: int = 100,
    conn: Any | None = None,
) -> list[CommunicationProjectionRow]:
    context_filter = (
        "and projection.projection_context_ref = %s"
        if projection_context_ref is not None
        else ""
    )
    query = f"""
        select {_PROJECTION_RETURNING}
          from app.communication_projections as projection
         where projection.surface_ref = %s
           {context_filter}
         order by projection.projected_at desc,
                  projection.surface_projection_sequence desc,
                  projection.id desc
         limit %s
    """
    params: tuple[Any, ...]
    if projection_context_ref is not None:
        params = (surface_ref, projection_context_ref, limit)
    else:
        params = (surface_ref, limit)

    async def _execute(active_conn: Any) -> list[CommunicationProjectionRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def insert_projection(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    communication_delivery_id: str,
    communication_delivery_request_id: str,
    communication_delivery_evidence_id: str,
    communication_history_id: str,
    communication_retry_id: str | None,
    communication_recovery_id: str | None,
    communication_recovery_action_id: str | None,
    communication_recipient_id: str,
    subject_id: str,
    channel_ref: str,
    surface_ref: str,
    projection_context_ref: str,
    projection_lifecycle_state: str,
    visibility_state: str,
    presentation_state: str,
    projection_reason: str,
    source_history_event_state: str,
    source_evidence_state: str,
    retry_lifecycle_state: str | None,
    recovery_lifecycle_state: str | None,
    recovery_action_state: str | None,
    correlation_ref: str | None,
    projection_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    projected_by_subject_id: str | None,
    conn: Any,
) -> CommunicationProjectionRow:
    query = f"""
        insert into app.communication_projections (
            communication_intent_id,
            communication_campaign_id,
            communication_delivery_id,
            communication_delivery_request_id,
            communication_delivery_evidence_id,
            communication_history_id,
            communication_retry_id,
            communication_recovery_id,
            communication_recovery_action_id,
            communication_recipient_id,
            subject_id,
            channel_ref,
            surface_ref,
            projection_context_ref,
            intent_projection_sequence,
            surface_projection_sequence,
            projection_lifecycle_state,
            visibility_state,
            presentation_state,
            projection_reason,
            source_history_event_state,
            source_evidence_state,
            retry_lifecycle_state,
            recovery_lifecycle_state,
            recovery_action_state,
            correlation_ref,
            projection_metadata,
            request_id,
            request_fingerprint,
            projected_by_subject_id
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
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            (
                select coalesce(max(existing.intent_projection_sequence), 0) + 1
                  from app.communication_projections as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            (
                select coalesce(max(existing.surface_projection_sequence), 0) + 1
                  from app.communication_projections as existing
                 where existing.surface_ref = %s
                   and existing.projection_context_ref = %s
            ),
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
            %s::jsonb,
            %s,
            %s,
            %s::uuid
        )
        returning {_PROJECTION_RETURNING}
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
                communication_retry_id,
                communication_recovery_id,
                communication_recovery_action_id,
                communication_recipient_id,
                subject_id,
                channel_ref,
                surface_ref,
                projection_context_ref,
                communication_intent_id,
                surface_ref,
                projection_context_ref,
                projection_lifecycle_state,
                visibility_state,
                presentation_state,
                projection_reason,
                source_history_event_state,
                source_evidence_state,
                retry_lifecycle_state,
                recovery_lifecycle_state,
                recovery_action_state,
                correlation_ref,
                Jsonb(projection_metadata),
                request_id,
                request_fingerprint,
                projected_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication projection insert returned no row")
    return dict(row)


async def append_projection_event(
    *,
    communication_projection_id: str,
    communication_intent_id: str,
    event_type: str,
    actor_subject_id: str | None,
    request_id: str,
    request_fingerprint: str,
    audit_metadata: dict[str, Any],
    conn: Any,
) -> CommunicationProjectionEventRow:
    query = f"""
        insert into app.communication_projection_events (
            communication_projection_id,
            communication_intent_id,
            projection_event_sequence,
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
                select coalesce(max(existing.projection_event_sequence), 0) + 1
                  from app.communication_projection_events as existing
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
                communication_projection_id,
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
        raise RuntimeError("communication projection event returned no row")
    return dict(row)
