from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ClassroomLiveRecordingControlRow = dict[str, Any]
ClassroomLiveRecordingControlEventRow = dict[str, Any]


_CONTROL_RETURNING = """
    id::text as id,
    classroom_id::text as classroom_id,
    gathering_id::text as gathering_id,
    live_activity_key,
    recording_status,
    last_actor_subject_id::text as last_actor_subject_id,
    last_request_id,
    provider_name,
    provider_command_status,
    provider_failure_reason_code,
    reason_code,
    enabled_at,
    disabled_at,
    start_requested_at,
    started_at,
    stop_requested_at,
    stopped_at,
    failed_at,
    created_at,
    updated_at
"""


async def get_recording_control(
    *,
    classroom_id: str,
    gathering_id: str,
) -> ClassroomLiveRecordingControlRow | None:
    query = f"""
        select {_CONTROL_RETURNING}
        from app.classroom_live_recording_controls
        where classroom_id = %s::uuid
          and gathering_id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, gathering_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_recording_controls_for_gathering(
    *,
    gathering_id: str,
) -> list[ClassroomLiveRecordingControlRow]:
    query = f"""
        select {_CONTROL_RETURNING}
        from app.classroom_live_recording_controls
        where gathering_id = %s::uuid
        order by created_at asc, id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_recording_controls_for_gathering_for_update(
    *,
    gathering_id: str,
    conn: Any,
) -> list[ClassroomLiveRecordingControlRow]:
    query = f"""
        select {_CONTROL_RETURNING}
        from app.classroom_live_recording_controls
        where gathering_id = %s::uuid
        order by created_at asc, id asc
        for update
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (gathering_id,))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def ensure_recording_control(
    *,
    classroom_id: str,
    gathering_id: str,
    live_activity_key: str,
    conn: Any,
) -> ClassroomLiveRecordingControlRow:
    insert_query = """
        insert into app.classroom_live_recording_controls (
            classroom_id,
            gathering_id,
            live_activity_key,
            recording_status
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            'recording_disabled'
        )
        on conflict (classroom_id, gathering_id) do nothing
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(insert_query, (classroom_id, gathering_id, live_activity_key))

    control = await get_recording_control_for_update(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        conn=conn,
    )
    if control is None:  # pragma: no cover - insert/select invariant
        raise RuntimeError("recording control create did not return a row")
    return control


async def get_recording_control_for_update(
    *,
    classroom_id: str,
    gathering_id: str,
    conn: Any,
) -> ClassroomLiveRecordingControlRow | None:
    query = f"""
        select {_CONTROL_RETURNING}
        from app.classroom_live_recording_controls
        where classroom_id = %s::uuid
          and gathering_id = %s::uuid
        for update
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, gathering_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_recording_control_status(
    *,
    control_id: str,
    recording_status: str,
    actor_subject_id: str,
    request_id: str | None,
    provider_name: str | None,
    provider_command_status: str,
    provider_failure_reason_code: str | None,
    reason_code: str | None,
    conn: Any,
) -> ClassroomLiveRecordingControlRow:
    query = f"""
        update app.classroom_live_recording_controls
           set recording_status = %s,
               last_actor_subject_id = %s::uuid,
               last_request_id = %s,
               provider_name = %s,
               provider_command_status = %s,
               provider_failure_reason_code = %s,
               reason_code = %s,
               enabled_at = case
                   when %s = 'recording_enabled' then coalesce(enabled_at, clock_timestamp())
                   else enabled_at
               end,
               disabled_at = case
                   when %s = 'recording_disabled' then clock_timestamp()
                   else disabled_at
               end,
               start_requested_at = case
                   when %s = 'recording_start_requested' then clock_timestamp()
                   else start_requested_at
               end,
               started_at = case
                   when %s = 'recording_active' then clock_timestamp()
                   else started_at
               end,
               stop_requested_at = case
                   when %s = 'recording_stop_requested' then clock_timestamp()
                   else stop_requested_at
               end,
               stopped_at = case
                   when %s = 'recording_stopped' then clock_timestamp()
                   else stopped_at
               end,
               failed_at = case
                   when %s in ('recording_start_failed', 'recording_stop_failed', 'recording_unavailable')
                     then clock_timestamp()
                   else failed_at
               end
         where id = %s::uuid
         returning {_CONTROL_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                recording_status,
                actor_subject_id,
                request_id,
                provider_name,
                provider_command_status,
                provider_failure_reason_code,
                reason_code,
                recording_status,
                recording_status,
                recording_status,
                recording_status,
                recording_status,
                recording_status,
                recording_status,
                control_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("recording control update did not return a row")
    return dict(row)


async def append_recording_control_event(
    *,
    control_id: str,
    classroom_id: str,
    action: str,
    event_type: str,
    previous_recording_status: str | None,
    next_recording_status: str,
    actor_subject_id: str,
    reason_code: str | None,
    request_id: str | None,
    provider_name: str | None,
    provider_command_status: str,
    provider_failure_reason_code: str | None,
    audit_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ClassroomLiveRecordingControlEventRow:
    query = """
        insert into app.classroom_live_recording_control_events (
            control_id,
            classroom_id,
            control_event_sequence,
            action,
            event_type,
            previous_recording_status,
            next_recording_status,
            actor_subject_id,
            reason_code,
            request_id,
            provider_name,
            provider_command_status,
            provider_failure_reason_code,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.control_event_sequence), 0) + 1
                from app.classroom_live_recording_control_events as existing
                where existing.control_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            control_id::text as control_id,
            classroom_id::text as classroom_id,
            event_sequence,
            control_event_sequence,
            action,
            event_type,
            previous_recording_status,
            next_recording_status,
            actor_subject_id::text as actor_subject_id,
            reason_code,
            request_id,
            provider_name,
            provider_command_status,
            provider_failure_reason_code,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                control_id,
                classroom_id,
                control_id,
                action,
                event_type,
                previous_recording_status,
                next_recording_status,
                actor_subject_id,
                reason_code,
                request_id,
                provider_name,
                provider_command_status,
                provider_failure_reason_code,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("recording control event append did not return a row")
    return dict(row)


async def get_recording_control_event_by_request_id(
    *,
    control_id: str,
    request_id: str,
    conn: Any,
) -> ClassroomLiveRecordingControlEventRow | None:
    query = """
        select
            id::text as id,
            control_id::text as control_id,
            classroom_id::text as classroom_id,
            event_sequence,
            control_event_sequence,
            action,
            event_type,
            previous_recording_status,
            next_recording_status,
            actor_subject_id::text as actor_subject_id,
            reason_code,
            request_id,
            provider_name,
            provider_command_status,
            provider_failure_reason_code,
            occurred_at
        from app.classroom_live_recording_control_events
        where control_id = %s::uuid
          and request_id = %s
        order by control_event_sequence asc
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (control_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None
