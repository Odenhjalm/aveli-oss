from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


GatheringRow = dict[str, Any]
GatheringAudienceDefinitionRow = dict[str, Any]
GatheringLifecycleEventRow = dict[str, Any]


_GATHERING_RETURNING = """
    id::text as gathering_id,
    teacher_subject_id::text as teacher_subject_id,
    title,
    description,
    scheduled_start_at,
    scheduled_end_at,
    lifecycle_status,
    visibility_status,
    teacher_intent_metadata,
    request_id,
    request_fingerprint,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    cancelled_at,
    archived_at,
    created_at,
    updated_at
"""


_AUDIENCE_RETURNING = """
    id::text as audience_definition_id,
    gathering_id::text as gathering_id,
    audience_type,
    criteria,
    criteria_fingerprint,
    definition_status,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    created_at,
    updated_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    gathering_id::text as gathering_id,
    audience_definition_id::text as audience_definition_id,
    event_sequence,
    gathering_event_sequence,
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


async def create_gathering(
    *,
    gathering_id: str | None = None,
    teacher_subject_id: str,
    title: str,
    description: str | None,
    scheduled_start_at: Any,
    scheduled_end_at: Any,
    lifecycle_status: str,
    visibility_status: str,
    teacher_intent_metadata: dict[str, Any] | None,
    request_id: str,
    request_fingerprint: str,
    created_by_subject_id: str,
    conn: Any,
) -> GatheringRow:
    query = f"""
        insert into app.gatherings (
            id,
            teacher_subject_id,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            lifecycle_status,
            visibility_status,
            teacher_intent_metadata,
            request_id,
            request_fingerprint,
            created_by_subject_id
        )
        values (
            coalesce(%s::uuid, gen_random_uuid()),
            %s::uuid,
            %s,
            %s,
            %s::timestamptz,
            %s::timestamptz,
            %s,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s::uuid
        )
        returning {_GATHERING_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                gathering_id,
                teacher_subject_id,
                title,
                description,
                scheduled_start_at,
                scheduled_end_at,
                lifecycle_status,
                visibility_status,
                Jsonb(teacher_intent_metadata or {}),
                request_id,
                request_fingerprint,
                created_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("gathering insert returned no row")
    return dict(row)


async def get_gathering_by_request_id(
    *,
    teacher_subject_id: str,
    request_id: str,
    conn: Any,
) -> GatheringRow | None:
    query = f"""
        select {_GATHERING_RETURNING}
          from app.gatherings
         where teacher_subject_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (teacher_subject_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_gathering_by_id(
    *,
    gathering_id: str,
) -> GatheringRow | None:
    query = f"""
        select {_GATHERING_RETURNING}
          from app.gatherings
         where id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_gathering_by_id_for_update(
    *,
    gathering_id: str,
    conn: Any,
) -> GatheringRow | None:
    query = f"""
        select {_GATHERING_RETURNING}
          from app.gatherings
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (gathering_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_gathering(
    *,
    gathering_id: str,
    title: str,
    description: str | None,
    scheduled_start_at: Any,
    scheduled_end_at: Any,
    request_fingerprint: str,
    updated_by_subject_id: str,
    conn: Any,
) -> GatheringRow | None:
    query = f"""
        update app.gatherings
           set title = %s,
               description = %s,
               scheduled_start_at = %s::timestamptz,
               scheduled_end_at = %s::timestamptz,
               request_fingerprint = %s,
               updated_by_subject_id = %s::uuid
         where id = %s::uuid
         returning {_GATHERING_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                title,
                description,
                scheduled_start_at,
                scheduled_end_at,
                request_fingerprint,
                updated_by_subject_id,
                gathering_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def cancel_gathering(
    *,
    gathering_id: str,
    updated_by_subject_id: str,
    conn: Any,
) -> GatheringRow | None:
    query = f"""
        update app.gatherings
           set lifecycle_status = 'cancelled',
               cancelled_at = clock_timestamp(),
               updated_by_subject_id = %s::uuid
         where id = %s::uuid
         returning {_GATHERING_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (updated_by_subject_id, gathering_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def create_audience_definition(
    *,
    gathering_id: str,
    audience_type: str,
    criteria: dict[str, Any],
    criteria_fingerprint: str,
    created_by_subject_id: str,
    conn: Any,
) -> GatheringAudienceDefinitionRow:
    query = f"""
        insert into app.gathering_audience_definitions (
            gathering_id,
            audience_type,
            criteria,
            criteria_fingerprint,
            created_by_subject_id
        )
        values (
            %s::uuid,
            %s,
            %s::jsonb,
            %s,
            %s::uuid
        )
        returning {_AUDIENCE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                gathering_id,
                audience_type,
                Jsonb(criteria),
                criteria_fingerprint,
                created_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("gathering audience definition insert returned no row")
    return dict(row)


async def get_audience_definition_for_gathering(
    *,
    gathering_id: str,
    conn: Any | None = None,
) -> GatheringAudienceDefinitionRow | None:
    query = f"""
        select {_AUDIENCE_RETURNING}
          from app.gathering_audience_definitions
         where gathering_id = %s::uuid
           and definition_status = 'active'
         limit 1
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def update_audience_definition(
    *,
    gathering_id: str,
    audience_type: str,
    criteria: dict[str, Any],
    criteria_fingerprint: str,
    updated_by_subject_id: str,
    conn: Any,
) -> GatheringAudienceDefinitionRow | None:
    query = f"""
        update app.gathering_audience_definitions
           set audience_type = %s,
               criteria = %s::jsonb,
               criteria_fingerprint = %s,
               updated_by_subject_id = %s::uuid
         where gathering_id = %s::uuid
           and definition_status = 'active'
         returning {_AUDIENCE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                audience_type,
                Jsonb(criteria),
                criteria_fingerprint,
                updated_by_subject_id,
                gathering_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_event_by_request_id(
    *,
    gathering_id: str,
    request_id: str,
    conn: Any,
) -> GatheringLifecycleEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.gathering_lifecycle_events
         where gathering_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (gathering_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_lifecycle_event(
    *,
    gathering_id: str,
    audience_definition_id: str | None,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    actor_subject_id: str,
    reason_code: str | None,
    request_id: str,
    request_fingerprint: str,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> GatheringLifecycleEventRow:
    query = f"""
        insert into app.gathering_lifecycle_events (
            gathering_id,
            audience_definition_id,
            gathering_event_sequence,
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
            %s::uuid,
            (
                select coalesce(max(existing.gathering_event_sequence), 0) + 1
                  from app.gathering_lifecycle_events as existing
                 where existing.gathering_id = %s::uuid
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
                gathering_id,
                audience_definition_id,
                gathering_id,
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
        raise RuntimeError("gathering lifecycle event insert returned no row")
    return dict(row)
