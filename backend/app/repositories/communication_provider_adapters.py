from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationProviderAdapterRow = dict[str, Any]
CommunicationProviderAdapterHandoffRow = dict[str, Any]
CommunicationProviderAdapterEventRow = dict[str, Any]


_ADAPTER_RETURNING = """
    id::text as communication_provider_adapter_id,
    provider_adapter_ref,
    channel_ref,
    adapter_kind,
    transport_family,
    lifecycle_status,
    capability_refs,
    adapter_metadata,
    request_id,
    request_fingerprint,
    registered_by_subject_id::text as registered_by_subject_id,
    registered_at,
    activated_at,
    disabled_at,
    deprecated_at,
    retired_at,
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


_EVENT_RETURNING = """
    id::text as event_id,
    communication_provider_adapter_id::text as communication_provider_adapter_id,
    communication_provider_adapter_handoff_id::text as communication_provider_adapter_handoff_id,
    communication_delivery_id::text as communication_delivery_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    adapter_event_sequence,
    event_type,
    previous_lifecycle_status,
    next_lifecycle_status,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def get_adapter_by_ref_for_update(
    *,
    provider_adapter_ref: str,
    conn: Any,
) -> CommunicationProviderAdapterRow | None:
    query = f"""
        select {_ADAPTER_RETURNING}
          from app.communication_provider_adapters
         where provider_adapter_ref = %s
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_adapter_ref,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_provider_adapter(
    *,
    provider_adapter_ref: str,
    channel_ref: str,
    adapter_kind: str,
    transport_family: str,
    lifecycle_status: str,
    capability_refs: dict[str, Any],
    adapter_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    registered_by_subject_id: str | None,
    conn: Any,
) -> CommunicationProviderAdapterRow:
    query = f"""
        insert into app.communication_provider_adapters (
            provider_adapter_ref,
            channel_ref,
            adapter_kind,
            transport_family,
            lifecycle_status,
            capability_refs,
            adapter_metadata,
            request_id,
            request_fingerprint,
            registered_by_subject_id,
            registered_at,
            activated_at,
            disabled_at,
            deprecated_at,
            retired_at
        )
        values (
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s::jsonb,
            %s,
            %s,
            %s::uuid,
            clock_timestamp(),
            case when %s = 'active' then clock_timestamp() else null end,
            case when %s = 'disabled' then clock_timestamp() else null end,
            case when %s = 'deprecated' then clock_timestamp() else null end,
            case when %s = 'retired' then clock_timestamp() else null end
        )
        on conflict (provider_adapter_ref)
        do update set
            channel_ref = excluded.channel_ref,
            adapter_kind = excluded.adapter_kind,
            transport_family = excluded.transport_family,
            lifecycle_status = excluded.lifecycle_status,
            capability_refs = excluded.capability_refs,
            adapter_metadata = excluded.adapter_metadata,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            registered_by_subject_id = excluded.registered_by_subject_id,
            registered_at = clock_timestamp(),
            activated_at = case
                when excluded.lifecycle_status = 'active' then clock_timestamp()
                else null
            end,
            disabled_at = case
                when excluded.lifecycle_status = 'disabled' then clock_timestamp()
                else null
            end,
            deprecated_at = case
                when excluded.lifecycle_status = 'deprecated' then clock_timestamp()
                else null
            end,
            retired_at = case
                when excluded.lifecycle_status = 'retired' then clock_timestamp()
                else null
            end,
            updated_at = clock_timestamp()
        returning {_ADAPTER_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_adapter_ref,
                channel_ref,
                adapter_kind,
                transport_family,
                lifecycle_status,
                Jsonb(capability_refs),
                Jsonb(adapter_metadata),
                request_id,
                request_fingerprint,
                registered_by_subject_id,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("communication provider adapter upsert returned no row")
    return dict(row)


async def list_provider_adapters_for_channels(
    *,
    channel_refs: tuple[str, ...],
    conn: Any,
) -> list[CommunicationProviderAdapterRow]:
    if not channel_refs:
        return []
    query = f"""
        select {_ADAPTER_RETURNING}
          from app.communication_provider_adapters
         where channel_ref = any(%s::text[])
         order by
           case lifecycle_status when 'active' then 0 else 1 end,
           channel_ref asc,
           provider_adapter_ref asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(channel_refs),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def replace_adapter_handoffs(
    *,
    communication_delivery_id: str,
    communication_intent_id: str,
    handoffs: tuple[dict[str, Any], ...],
    conn: Any,
) -> list[CommunicationProviderAdapterHandoffRow]:
    delete_query = """
        delete from app.communication_provider_adapter_handoffs
         where communication_delivery_id = %s::uuid
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(delete_query, (communication_delivery_id,))

    inserted: list[CommunicationProviderAdapterHandoffRow] = []
    insert_query = f"""
        insert into app.communication_provider_adapter_handoffs (
            communication_provider_adapter_id,
            provider_adapter_ref,
            communication_delivery_id,
            communication_delivery_request_id,
            communication_intent_id,
            channel_ref,
            handoff_state,
            handoff_reason,
            transport_instruction_ref,
            adapter_policy_ref,
            adapter_context,
            request_id,
            request_fingerprint,
            prepared_by_subject_id
        )
        values (
            %s::uuid,
            %s,
            %s::uuid,
            %s::uuid,
            %s::uuid,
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
        returning {_HANDOFF_RETURNING}
    """
    for handoff in handoffs:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    handoff.get("communication_provider_adapter_id"),
                    handoff["provider_adapter_ref"],
                    communication_delivery_id,
                    handoff["communication_delivery_request_id"],
                    communication_intent_id,
                    handoff["channel_ref"],
                    handoff["handoff_state"],
                    handoff["handoff_reason"],
                    handoff["transport_instruction_ref"],
                    handoff["adapter_policy_ref"],
                    Jsonb(handoff.get("adapter_context") or {}),
                    handoff["request_id"],
                    handoff["request_fingerprint"],
                    handoff.get("prepared_by_subject_id"),
                ),
            )
            row = await cur.fetchone()
        if row is None:  # pragma: no cover - insert invariant
            raise RuntimeError("communication provider adapter handoff returned no row")
        inserted.append(dict(row))
    return inserted


async def list_adapter_handoffs_for_delivery(
    *,
    communication_delivery_id: str,
    conn: Any | None = None,
) -> list[CommunicationProviderAdapterHandoffRow]:
    query = f"""
        select {_HANDOFF_RETURNING}
          from app.communication_provider_adapter_handoffs
         where communication_delivery_id = %s::uuid
         order by channel_ref asc, provider_adapter_ref asc, id
    """

    async def _execute(active_conn: Any) -> list[CommunicationProviderAdapterHandoffRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_delivery_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_adapter_event_by_request_id(
    *,
    provider_adapter_ref: str,
    request_id: str,
    conn: Any,
) -> CommunicationProviderAdapterEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_provider_adapter_events
         where provider_adapter_ref = %s
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_adapter_ref, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_handoff_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationProviderAdapterEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_provider_adapter_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_provider_adapter_event(
    *,
    communication_provider_adapter_id: str | None,
    provider_adapter_ref: str | None,
    communication_provider_adapter_handoff_id: str | None,
    communication_delivery_id: str | None,
    communication_intent_id: str | None,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str | None,
    actor_subject_id: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationProviderAdapterEventRow:
    query = f"""
        insert into app.communication_provider_adapter_events (
            communication_provider_adapter_id,
            provider_adapter_ref,
            communication_provider_adapter_handoff_id,
            communication_delivery_id,
            communication_intent_id,
            adapter_event_sequence,
            event_type,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            request_id,
            request_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            %s,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.adapter_event_sequence), 0) + 1
                  from app.communication_provider_adapter_events as existing
                 where (
                    existing.communication_provider_adapter_id is not distinct from %s::uuid
                    and existing.communication_intent_id is not distinct from %s::uuid
                 )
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
                communication_provider_adapter_id,
                provider_adapter_ref,
                communication_provider_adapter_handoff_id,
                communication_delivery_id,
                communication_intent_id,
                communication_provider_adapter_id,
                communication_intent_id,
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication provider adapter event returned no row")
    return dict(row)
