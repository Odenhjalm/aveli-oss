from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationPreferenceRow = dict[str, Any]
CommunicationPreferenceEventRow = dict[str, Any]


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


_EVENT_RETURNING = """
    id::text as event_id,
    communication_preference_id::text as communication_preference_id,
    subject_id::text as subject_id,
    event_sequence,
    preference_event_sequence,
    event_type,
    previous_preference_status,
    next_preference_status,
    actor_subject_id::text as actor_subject_id,
    reason_code,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def get_preference_by_subject_key_for_update(
    *,
    subject_id: str,
    preference_key: str,
    conn: Any,
) -> CommunicationPreferenceRow | None:
    query = f"""
        select {_PREFERENCE_RETURNING}
          from app.communication_preferences
         where subject_id = %s::uuid
           and preference_key = %s
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (subject_id, preference_key))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_preference_by_id_for_update(
    *,
    communication_preference_id: str,
    conn: Any,
) -> CommunicationPreferenceRow | None:
    query = f"""
        select {_PREFERENCE_RETURNING}
          from app.communication_preferences
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_preference_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_preference_by_id(
    *,
    communication_preference_id: str,
) -> CommunicationPreferenceRow | None:
    query = f"""
        select {_PREFERENCE_RETURNING}
          from app.communication_preferences
         where id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_preference_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_preference(
    *,
    subject_id: str,
    preference_scope: str,
    preference_key: str,
    communication_category: str | None,
    channel_ref: str | None,
    allowed_channels: tuple[str, ...],
    disabled_channels: tuple[str, ...],
    priority_overrides: dict[str, Any],
    delivery_windows: tuple[dict[str, Any], ...],
    quiet_hours: tuple[dict[str, Any], ...],
    digest_participation: str,
    preference_status: str,
    policy_override_ref: str | None,
    source_kind: str,
    request_id: str,
    request_fingerprint: str,
    preference_metadata: dict[str, Any],
    created_or_updated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationPreferenceRow:
    query = f"""
        insert into app.communication_preferences (
            subject_id,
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
            created_by_subject_id,
            updated_by_subject_id,
            changed_at,
            inherited_at,
            overridden_at
        )
        values (
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s::uuid,
            %s::uuid,
            case when %s = 'changed' then clock_timestamp() else null end,
            case when %s = 'inherited' then clock_timestamp() else null end,
            case when %s = 'overridden_by_policy' then clock_timestamp() else null end
        )
        on conflict (subject_id, preference_key)
        do update set
            preference_scope = excluded.preference_scope,
            communication_category = excluded.communication_category,
            channel_ref = excluded.channel_ref,
            allowed_channels = excluded.allowed_channels,
            disabled_channels = excluded.disabled_channels,
            priority_overrides = excluded.priority_overrides,
            delivery_windows = excluded.delivery_windows,
            quiet_hours = excluded.quiet_hours,
            digest_participation = excluded.digest_participation,
            preference_status = excluded.preference_status,
            policy_override_ref = excluded.policy_override_ref,
            source_kind = excluded.source_kind,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            preference_metadata = excluded.preference_metadata,
            updated_by_subject_id = excluded.updated_by_subject_id,
            revoked_at = null,
            changed_at = case
                when excluded.preference_status = 'changed' then clock_timestamp()
                else app.communication_preferences.changed_at
            end,
            inherited_at = case
                when excluded.preference_status = 'inherited' then clock_timestamp()
                else app.communication_preferences.inherited_at
            end,
            overridden_at = case
                when excluded.preference_status = 'overridden_by_policy' then clock_timestamp()
                else app.communication_preferences.overridden_at
            end,
            updated_at = clock_timestamp()
        returning {_PREFERENCE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                subject_id,
                preference_scope,
                preference_key,
                communication_category,
                channel_ref,
                Jsonb(list(allowed_channels)),
                Jsonb(list(disabled_channels)),
                Jsonb(priority_overrides),
                Jsonb(list(delivery_windows)),
                Jsonb(list(quiet_hours)),
                digest_participation,
                preference_status,
                policy_override_ref,
                source_kind,
                request_id,
                request_fingerprint,
                Jsonb(preference_metadata),
                created_or_updated_by_subject_id,
                created_or_updated_by_subject_id,
                preference_status,
                preference_status,
                preference_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("communication preference upsert returned no row")
    return dict(row)


async def update_preference_status(
    *,
    communication_preference_id: str,
    next_preference_status: str,
    updated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationPreferenceRow | None:
    query = f"""
        update app.communication_preferences
           set preference_status = %s,
               updated_by_subject_id = %s::uuid,
               updated_at = clock_timestamp(),
               revoked_at = case
                   when %s = 'revoked' then coalesce(revoked_at, clock_timestamp())
                   else revoked_at
               end,
               changed_at = case
                   when %s = 'changed' then coalesce(changed_at, clock_timestamp())
                   else changed_at
               end,
               inherited_at = case
                   when %s = 'inherited' then coalesce(inherited_at, clock_timestamp())
                   else inherited_at
               end,
               overridden_at = case
                   when %s = 'overridden_by_policy'
                     then coalesce(overridden_at, clock_timestamp())
                   else overridden_at
               end
         where id = %s::uuid
         returning {_PREFERENCE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                next_preference_status,
                updated_by_subject_id,
                next_preference_status,
                next_preference_status,
                next_preference_status,
                next_preference_status,
                communication_preference_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_preference_event_by_request_id(
    *,
    communication_preference_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationPreferenceEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_preference_events
         where communication_preference_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_preference_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_preference_event(
    *,
    communication_preference_id: str,
    subject_id: str,
    event_type: str,
    previous_preference_status: str | None,
    next_preference_status: str,
    actor_subject_id: str | None,
    reason_code: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationPreferenceEventRow:
    query = f"""
        insert into app.communication_preference_events (
            communication_preference_id,
            subject_id,
            preference_event_sequence,
            event_type,
            previous_preference_status,
            next_preference_status,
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
                select coalesce(max(existing.preference_event_sequence), 0) + 1
                  from app.communication_preference_events as existing
                 where existing.communication_preference_id = %s::uuid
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
                communication_preference_id,
                subject_id,
                communication_preference_id,
                event_type,
                previous_preference_status,
                next_preference_status,
                actor_subject_id,
                reason_code,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication preference event insert returned no row")
    return dict(row)
