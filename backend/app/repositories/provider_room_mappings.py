from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ProviderRoomMappingRow = dict[str, Any]
ProviderEvidenceAuditRow = dict[str, Any]


_ROOM_MAPPING_COLUMNS = """
    mapping.id::text as id,
    mapping.provider_name,
    mapping.classroom_id::text as classroom_id,
    mapping.backend_live_activity_key,
    mapping.provider_room_id,
    mapping.provider_room_name,
    mapping.mapping_status,
    mapping.idempotency_key,
    mapping.evidence_metadata,
    mapping.accepted_at,
    mapping.ended_at,
    mapping.cleaned_up_at,
    mapping.updated_at
"""


async def list_room_mapping_reconciliation_candidates(
    *,
    provider_name: str,
    limit: int,
    eligible_at: Any | None = None,
    conn: Any | None = None,
) -> list[ProviderRoomMappingRow]:
    """Discover a finite reconciliation batch without claiming product truth."""

    query = f"""
        select
            {_ROOM_MAPPING_COLUMNS}
        from app.provider_room_mappings as mapping
        left join lateral (
            select audit.audit_metadata
            from app.provider_evidence_audit_events as audit
            where audit.provider_name = mapping.provider_name
              and audit.room_mapping_id = mapping.id
              and audit.audit_metadata ->> 'reconciliation_service'
                  = 'provider_room_reconciliation'
            order by audit.occurred_at desc, audit.id desc
            limit 1
        ) as latest_reconciliation on true
        where mapping.provider_name = %s
          and mapping.mapping_status in ('active', 'ending')
          and coalesce(
              latest_reconciliation.audit_metadata ->> 'failure_class',
              ''
          ) not in (
              'permanent',
              'integrity_invalid',
              'operator_review',
              'exhausted'
          )
          and (
              nullif(
                  latest_reconciliation.audit_metadata ->> 'next_eligible_at',
                  ''
              ) is null
              or (
                  latest_reconciliation.audit_metadata ->> 'next_eligible_at'
              )::timestamptz <= coalesce(%s::timestamptz, now())
          )
        order by mapping.updated_at asc, mapping.accepted_at asc, mapping.id asc
        limit %s
    """
    params = (provider_name, eligible_at, max(1, min(int(limit), 100)))
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        async with owned_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def lock_room_mapping_for_reconciliation(
    *,
    provider_name: str,
    room_mapping_id: str,
    conn: Any,
) -> ProviderRoomMappingRow | None:
    """Claim an existing candidate after its canonical rows have been locked."""

    query = f"""
        select
            {_ROOM_MAPPING_COLUMNS}
        from app.provider_room_mappings as mapping
        where mapping.provider_name = %s
          and mapping.id = %s::uuid
          and mapping.mapping_status in ('active', 'ending')
        for update of mapping skip locked
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_name, room_mapping_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def compare_and_set_room_mapping_status(
    *,
    provider_name: str,
    room_mapping_id: str,
    expected_status: str,
    target_status: str,
    evidence_metadata: dict[str, Any] | None,
    conn: Any,
) -> ProviderRoomMappingRow | None:
    """Apply one mapping-state transition only when the locked state still wins."""

    query = f"""
        update app.provider_room_mappings as mapping
           set mapping_status = %s,
               ended_at = case
                   when %s in ('ending', 'ended')
                   then coalesce(mapping.ended_at, now())
                   else mapping.ended_at
               end,
               cleaned_up_at = case
                   when %s = 'cleaned_up'
                   then coalesce(mapping.cleaned_up_at, now())
                   else mapping.cleaned_up_at
               end,
               updated_at = now(),
               evidence_metadata = mapping.evidence_metadata || %s::jsonb
         where mapping.provider_name = %s
           and mapping.id = %s::uuid
           and mapping.mapping_status = %s
        returning
            {_ROOM_MAPPING_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                target_status,
                target_status,
                target_status,
                Jsonb(evidence_metadata or {}),
                provider_name,
                room_mapping_id,
                expected_status,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def read_room_mapping_reconciliation_state(
    *,
    provider_name: str,
    room_mapping_id: str,
    conn: Any,
) -> dict[str, Any] | None:
    """Read the latest append-only retry/outcome evidence for one mapping."""

    query = """
        select
            audit.audit_metadata,
            audit.audit_event_type,
            audit.occurred_at
        from app.provider_evidence_audit_events as audit
        where audit.provider_name = %s
          and audit.room_mapping_id = %s::uuid
          and audit.audit_metadata ->> 'reconciliation_service'
              = 'provider_room_reconciliation'
        order by audit.occurred_at desc, audit.id desc
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_name, room_mapping_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def read_provider_room_reconciliation_operational_counts(
    *,
    provider_name: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Expose bounded, secret-safe mapping posture for operational summaries."""

    query = """
        select
            count(*) filter (where mapping_status = 'active')::int
                as active_count,
            count(*) filter (where mapping_status = 'ending')::int
                as ending_count,
            count(*) filter (where mapping_status = 'ended')::int
                as ended_count,
            count(*) filter (where mapping_status = 'failed')::int
                as failed_count,
            min(updated_at) filter (
                where mapping_status in ('active', 'ending')
            ) as oldest_candidate_at,
            (
                select audit.audit_metadata ->> 'failure_class'
                from app.provider_evidence_audit_events as audit
                where audit.provider_name = %s
                  and audit.audit_metadata ->> 'reconciliation_service'
                      = 'provider_room_reconciliation'
                  and audit.audit_metadata ->> 'failure_class' is not null
                order by audit.occurred_at desc, audit.id desc
                limit 1
            ) as last_safe_failure_class
        from app.provider_room_mappings
        where provider_name = %s
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (provider_name, provider_name))
            row = await cur.fetchone()
        return dict(row or {})

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        async with owned_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (provider_name, provider_name))
            row = await cur.fetchone()
    return dict(row or {})


async def list_active_room_mappings(
    *,
    provider_name: str,
    classroom_id: str,
    backend_live_activity_key: str,
    conn: Any | None = None,
) -> list[ProviderRoomMappingRow]:
    query = """
        select
            mapping.id::text as id,
            mapping.provider_name,
            mapping.classroom_id::text as classroom_id,
            mapping.backend_live_activity_key,
            mapping.provider_room_id,
            mapping.provider_room_name,
            mapping.mapping_status,
            mapping.idempotency_key,
            mapping.evidence_metadata,
            mapping.accepted_at,
            mapping.ended_at,
            mapping.cleaned_up_at,
            mapping.updated_at
        from app.provider_room_mappings as mapping
        where mapping.provider_name = %s
          and mapping.classroom_id = %s::uuid
          and mapping.backend_live_activity_key = %s
          and mapping.mapping_status = 'active'
        order by mapping.accepted_at desc, mapping.id desc
        limit 2
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    provider_name,
                    classroom_id,
                    backend_live_activity_key,
                ),
            )
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        async with owned_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    provider_name,
                    classroom_id,
                    backend_live_activity_key,
                ),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_active_room_mappings_for_gathering(
    *,
    provider_name: str,
    gathering_id: str,
    conn: Any | None = None,
) -> list[ProviderRoomMappingRow]:
    query = f"""
        select
            {_ROOM_MAPPING_COLUMNS}
        from app.provider_room_mappings as mapping
        where mapping.provider_name = %s
          and split_part(mapping.backend_live_activity_key, ':gathering:', 2) = %s
          and mapping.mapping_status = 'active'
        order by mapping.accepted_at desc, mapping.id desc
        limit 2
    """
    params = (provider_name, gathering_id)
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        async with owned_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_room_mappings_for_live_activity(
    *,
    provider_name: str,
    classroom_id: str,
    backend_live_activity_key: str,
    mapping_statuses: tuple[str, ...] | None = None,
    limit: int = 5,
    conn: Any | None = None,
) -> list[ProviderRoomMappingRow]:
    params: list[Any] = [
        provider_name,
        classroom_id,
        backend_live_activity_key,
    ]
    status_filter = ""
    if mapping_statuses:
        placeholders = ", ".join(["%s"] * len(mapping_statuses))
        status_filter = f"and mapping.mapping_status in ({placeholders})"
        params.extend(mapping_statuses)
    params.append(max(1, min(int(limit), 25)))
    query = f"""
        select
            mapping.id::text as id,
            mapping.provider_name,
            mapping.classroom_id::text as classroom_id,
            mapping.backend_live_activity_key,
            mapping.provider_room_id,
            mapping.provider_room_name,
            mapping.mapping_status,
            mapping.idempotency_key,
            mapping.evidence_metadata,
            mapping.accepted_at,
            mapping.ended_at,
            mapping.cleaned_up_at,
            mapping.updated_at
        from app.provider_room_mappings as mapping
        where mapping.provider_name = %s
          and mapping.classroom_id = %s::uuid
          and mapping.backend_live_activity_key = %s
          {status_filter}
        order by mapping.updated_at desc, mapping.accepted_at desc, mapping.id desc
        limit %s
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        async with owned_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def persist_room_mapping_evidence(
    *,
    provider_name: str,
    classroom_id: str,
    backend_live_activity_key: str,
    provider_room_id: str,
    provider_room_name: str | None,
    idempotency_key: str,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderRoomMappingRow:
    query = """
        with attempted_insert as (
            insert into app.provider_room_mappings (
                provider_name,
                classroom_id,
                backend_live_activity_key,
                provider_room_id,
                provider_room_name,
                mapping_status,
                idempotency_key,
                evidence_metadata
            )
            values (
                %s,
                %s::uuid,
                %s,
                %s,
                %s,
                'active',
                %s,
                %s::jsonb
            )
            on conflict (provider_name, idempotency_key) do nothing
            returning
                id::text as id,
                provider_name,
                classroom_id::text as classroom_id,
                backend_live_activity_key,
                provider_room_id,
                provider_room_name,
                mapping_status,
                idempotency_key,
                evidence_metadata,
                accepted_at,
                ended_at,
                cleaned_up_at,
                updated_at
        )
        select *
        from attempted_insert
        union all
        select
            existing_mapping.id::text as id,
            existing_mapping.provider_name,
            existing_mapping.classroom_id::text as classroom_id,
            existing_mapping.backend_live_activity_key,
            existing_mapping.provider_room_id,
            existing_mapping.provider_room_name,
            existing_mapping.mapping_status,
            existing_mapping.idempotency_key,
            existing_mapping.evidence_metadata,
            existing_mapping.accepted_at,
            existing_mapping.ended_at,
            existing_mapping.cleaned_up_at,
            existing_mapping.updated_at
        from app.provider_room_mappings as existing_mapping
        where existing_mapping.provider_name = %s
          and existing_mapping.idempotency_key = %s
          and not exists (select 1 from attempted_insert)
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_name,
                classroom_id,
                backend_live_activity_key,
                provider_room_id,
                provider_room_name,
                idempotency_key,
                Jsonb(evidence_metadata or {}),
                provider_name,
                idempotency_key,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert/select invariant
        raise RuntimeError("provider room mapping persistence returned no row")
    return dict(row)


async def mark_room_mapping_ended(
    *,
    provider_name: str,
    room_mapping_id: str,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderRoomMappingRow:
    query = """
        update app.provider_room_mappings as mapping
           set mapping_status = 'ended',
               ended_at = coalesce(mapping.ended_at, now()),
               updated_at = now(),
               evidence_metadata = mapping.evidence_metadata || %s::jsonb
         where mapping.provider_name = %s
           and mapping.id = %s::uuid
           and mapping.mapping_status = 'active'
        returning
            mapping.id::text as id,
            mapping.provider_name,
            mapping.classroom_id::text as classroom_id,
            mapping.backend_live_activity_key,
            mapping.provider_room_id,
            mapping.provider_room_name,
            mapping.mapping_status,
            mapping.idempotency_key,
            mapping.evidence_metadata,
            mapping.accepted_at,
            mapping.ended_at,
            mapping.cleaned_up_at,
            mapping.updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                Jsonb(evidence_metadata or {}),
                provider_name,
                room_mapping_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("provider room mapping end update returned no active row")
    return dict(row)


async def mark_room_mapping_ending(
    *,
    provider_name: str,
    room_mapping_id: str,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderRoomMappingRow:
    query = """
        update app.provider_room_mappings as mapping
           set mapping_status = 'ending',
               ended_at = coalesce(mapping.ended_at, now()),
               updated_at = now(),
               evidence_metadata = mapping.evidence_metadata || %s::jsonb
         where mapping.provider_name = %s
           and mapping.id = %s::uuid
           and mapping.mapping_status = 'active'
        returning
            mapping.id::text as id,
            mapping.provider_name,
            mapping.classroom_id::text as classroom_id,
            mapping.backend_live_activity_key,
            mapping.provider_room_id,
            mapping.provider_room_name,
            mapping.mapping_status,
            mapping.idempotency_key,
            mapping.evidence_metadata,
            mapping.accepted_at,
            mapping.ended_at,
            mapping.cleaned_up_at,
            mapping.updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                Jsonb(evidence_metadata or {}),
                provider_name,
                room_mapping_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("provider room mapping ending update returned no active row")
    return dict(row)


async def append_room_lifecycle_runtime_evidence(
    *,
    provider_name: str,
    room_mapping_id: str,
    evidence_status: str,
    evidence_metadata: dict[str, Any] | None = None,
    provider_reference_id: str | None = None,
    evidence_hash: str | None = None,
    conn: Any,
) -> dict[str, Any]:
    query = """
        insert into app.provider_runtime_evidence (
            room_mapping_id,
            provider_name,
            evidence_kind,
            evidence_status,
            provider_reference_id,
            evidence_hash,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s,
            'transport',
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            room_mapping_id::text as room_mapping_id,
            provider_name,
            evidence_kind,
            evidence_status,
            provider_reference_id,
            evidence_hash,
            evidence_metadata,
            observed_at,
            created_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                room_mapping_id,
                provider_name,
                evidence_status,
                provider_reference_id,
                evidence_hash,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider room lifecycle runtime evidence returned no row")
    return dict(row)


async def append_room_lifecycle_failure_evidence(
    *,
    provider_name: str,
    failure_scope: str,
    failure_code: str,
    failure_status: str = "failed_closed",
    room_mapping_id: str | None = None,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> dict[str, Any]:
    query = """
        insert into app.provider_failure_evidence (
            room_mapping_id,
            provider_name,
            failure_scope,
            failure_status,
            failure_code,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            room_mapping_id::text as room_mapping_id,
            provider_name,
            failure_scope,
            failure_status,
            failure_code,
            evidence_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                room_mapping_id,
                provider_name,
                failure_scope,
                failure_status,
                failure_code,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider room lifecycle failure evidence returned no row")
    return dict(row)


async def append_room_cleanup_evidence(
    *,
    provider_name: str,
    cleanup_status: str,
    reason_code: str,
    room_mapping_id: str | None = None,
    failure_evidence_id: str | None = None,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> dict[str, Any]:
    query = """
        insert into app.provider_cleanup_evidence (
            room_mapping_id,
            failure_evidence_id,
            provider_name,
            cleanup_scope,
            cleanup_status,
            reason_code,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            'room_mapping',
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            room_mapping_id::text as room_mapping_id,
            failure_evidence_id::text as failure_evidence_id,
            provider_name,
            cleanup_scope,
            cleanup_status,
            reason_code,
            evidence_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                room_mapping_id,
                failure_evidence_id,
                provider_name,
                cleanup_status,
                reason_code,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider room cleanup evidence returned no row")
    return dict(row)


async def append_mapping_audit_event(
    *,
    provider_name: str,
    room_mapping_id: str | None,
    audit_event_type: str = "room_mapping_state_changed",
    runtime_evidence_id: str | None = None,
    failure_evidence_id: str | None = None,
    cleanup_evidence_id: str | None = None,
    audit_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderEvidenceAuditRow:
    query = """
        insert into app.provider_evidence_audit_events (
            provider_name,
            audit_event_type,
            room_mapping_id,
            runtime_evidence_id,
            failure_evidence_id,
            cleanup_evidence_id,
            audit_metadata
        )
        values (
            %s,
            %s,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::jsonb
        )
        returning
            id::text as id,
            provider_name,
            audit_event_type,
            room_mapping_id::text as room_mapping_id,
            runtime_evidence_id::text as runtime_evidence_id,
            failure_evidence_id::text as failure_evidence_id,
            cleanup_evidence_id::text as cleanup_evidence_id,
            audit_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_name,
                audit_event_type,
                room_mapping_id,
                runtime_evidence_id,
                failure_evidence_id,
                cleanup_evidence_id,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider room mapping audit insert returned no row")
    return dict(row)
