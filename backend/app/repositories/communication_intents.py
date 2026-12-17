from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationIntentRow = dict[str, Any]
CommunicationIntentLifecycleEventRow = dict[str, Any]


_INTENT_RETURNING = """
    id::text as communication_intent_id,
    source_product_type,
    source_product_id,
    source_reference,
    source_reference_fingerprint,
    intent_category,
    intent_purpose,
    priority_ref,
    policy_ref,
    template_family_ref,
    lifecycle_status,
    governance_refs,
    request_id,
    request_fingerprint,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    cancelled_at,
    completed_at,
    superseded_at,
    expired_at,
    failed_at,
    created_at,
    updated_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    intent_event_sequence,
    event_type,
    previous_lifecycle_status,
    next_lifecycle_status,
    actor_subject_id::text as actor_subject_id,
    reason_code,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def create_communication_intent(
    *,
    communication_intent_id: str | None = None,
    source_product_type: str,
    source_product_id: str | None,
    source_reference: dict[str, Any],
    source_reference_fingerprint: str,
    intent_category: str,
    intent_purpose: str,
    priority_ref: str,
    policy_ref: str,
    template_family_ref: str | None,
    lifecycle_status: str,
    governance_refs: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    created_by_subject_id: str | None,
    conn: Any,
) -> CommunicationIntentRow:
    query = f"""
        insert into app.communication_intents (
            id,
            source_product_type,
            source_product_id,
            source_reference,
            source_reference_fingerprint,
            intent_category,
            intent_purpose,
            priority_ref,
            policy_ref,
            template_family_ref,
            lifecycle_status,
            governance_refs,
            request_id,
            request_fingerprint,
            created_by_subject_id
        )
        values (
            coalesce(%s::uuid, gen_random_uuid()),
            %s,
            %s,
            %s::jsonb,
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
        returning {_INTENT_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_intent_id,
                source_product_type,
                source_product_id,
                Jsonb(source_reference),
                source_reference_fingerprint,
                intent_category,
                intent_purpose,
                priority_ref,
                policy_ref,
                template_family_ref,
                lifecycle_status,
                Jsonb(governance_refs),
                request_id,
                request_fingerprint,
                created_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication intent insert returned no row")
    return dict(row)


async def get_intent_by_source_request(
    *,
    source_product_type: str,
    request_id: str,
    conn: Any,
) -> CommunicationIntentRow | None:
    query = f"""
        select {_INTENT_RETURNING}
          from app.communication_intents
         where source_product_type = %s
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (source_product_type, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_intent_by_id(
    *,
    communication_intent_id: str,
) -> CommunicationIntentRow | None:
    query = f"""
        select {_INTENT_RETURNING}
          from app.communication_intents
         where id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_intent_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_intent_by_id_for_update(
    *,
    communication_intent_id: str,
    conn: Any,
) -> CommunicationIntentRow | None:
    query = f"""
        select {_INTENT_RETURNING}
          from app.communication_intents
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_intent_lifecycle(
    *,
    communication_intent_id: str,
    next_lifecycle_status: str,
    updated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationIntentRow | None:
    query = f"""
        update app.communication_intents
           set lifecycle_status = %s,
               updated_by_subject_id = %s::uuid,
               updated_at = now(),
               cancelled_at = case
                   when %s = 'cancelled' then coalesce(cancelled_at, now())
                   else cancelled_at
               end,
               completed_at = case
                   when %s = 'completed' then coalesce(completed_at, now())
                   else completed_at
               end,
               superseded_at = case
                   when %s = 'superseded' then coalesce(superseded_at, now())
                   else superseded_at
               end,
               expired_at = case
                   when %s = 'expired' then coalesce(expired_at, now())
                   else expired_at
               end,
               failed_at = case
                   when %s = 'failed' then coalesce(failed_at, now())
                   else failed_at
               end
         where id = %s::uuid
         returning {_INTENT_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                next_lifecycle_status,
                updated_by_subject_id,
                next_lifecycle_status,
                next_lifecycle_status,
                next_lifecycle_status,
                next_lifecycle_status,
                next_lifecycle_status,
                communication_intent_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_lifecycle_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationIntentLifecycleEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_intent_lifecycle_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_lifecycle_event(
    *,
    communication_intent_id: str,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    actor_subject_id: str | None,
    reason_code: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationIntentLifecycleEventRow:
    query = f"""
        insert into app.communication_intent_lifecycle_events (
            communication_intent_id,
            intent_event_sequence,
            event_type,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            reason_code,
            request_id,
            request_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            (
                select coalesce(max(existing.intent_event_sequence), 0) + 1
                  from app.communication_intent_lifecycle_events as existing
                 where existing.communication_intent_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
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
                communication_intent_id,
                communication_intent_id,
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id,
                reason_code,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication intent lifecycle event insert returned no row")
    return dict(row)
