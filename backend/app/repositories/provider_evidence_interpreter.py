from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ProviderEvidenceQueueRow = dict[str, Any]
ProviderRuntimeEvidenceRow = dict[str, Any]
ProviderFailureEvidenceRow = dict[str, Any]
ProviderCleanupEvidenceRow = dict[str, Any]
ProviderDownstreamHandoffEvidenceRow = dict[str, Any]
ProviderEvidenceAuditRow = dict[str, Any]


async def claim_next_queue_item(
    *,
    provider_name: str,
    conn: Any,
) -> ProviderEvidenceQueueRow | None:
    query = """
        with candidate as (
            select queue.id
            from app.provider_evidence_queue as queue
            left join app.provider_webhook_event_evidence as webhook_evidence
              on webhook_evidence.id = queue.webhook_event_evidence_id
            left join app.provider_runtime_evidence as runtime_evidence
              on runtime_evidence.id = queue.runtime_evidence_id
            where queue.queue_status in ('queued', 'retry_scheduled')
              and queue.attempts < queue.max_attempts
              and (
                queue.next_attempt_at is null
                or queue.next_attempt_at <= now()
              )
              and (
                webhook_evidence.provider_name = %s
                or runtime_evidence.provider_name = %s
              )
            order by queue.created_at asc, queue.id asc
            limit 1
            for update of queue skip locked
        ),
        claimed as (
            update app.provider_evidence_queue as queue
               set queue_status = 'processing',
                   attempts = queue.attempts + 1,
                   locked_at = now(),
                   updated_at = now()
              from candidate
             where queue.id = candidate.id
            returning
                queue.id,
                queue.webhook_event_evidence_id,
                queue.runtime_evidence_id,
                queue.queue_status,
                queue.attempts,
                queue.max_attempts,
                queue.next_attempt_at,
                queue.locked_at,
                queue.processed_at,
                queue.last_error_code,
                queue.cleaned_up_at,
                queue.created_at,
                queue.updated_at
        )
        select
            claimed.id::text as id,
            claimed.webhook_event_evidence_id::text as webhook_event_evidence_id,
            claimed.runtime_evidence_id::text as runtime_evidence_id,
            claimed.queue_status,
            claimed.attempts,
            claimed.max_attempts,
            claimed.next_attempt_at,
            claimed.locked_at,
            claimed.processed_at,
            claimed.last_error_code,
            claimed.cleaned_up_at,
            claimed.created_at,
            claimed.updated_at,
            webhook_evidence.provider_name as webhook_provider_name,
            webhook_evidence.provider_event_id,
            webhook_evidence.event_type as webhook_event_type,
            webhook_evidence.signature_status as webhook_signature_status,
            webhook_evidence.acceptance_status as webhook_acceptance_status,
            webhook_evidence.replay_status as webhook_replay_status,
            webhook_evidence.payload_hash as webhook_payload_hash,
            webhook_evidence.evidence_metadata as webhook_evidence_metadata,
            webhook_evidence.received_at as webhook_received_at,
            runtime_evidence.provider_name as runtime_provider_name,
            runtime_evidence.evidence_kind as runtime_evidence_kind,
            runtime_evidence.evidence_status as runtime_evidence_status,
            runtime_evidence.provider_reference_id as runtime_provider_reference_id,
            runtime_evidence.evidence_hash as runtime_evidence_hash,
            runtime_evidence.evidence_metadata as runtime_evidence_metadata,
            runtime_evidence.observed_at as runtime_observed_at
        from claimed
        left join app.provider_webhook_event_evidence as webhook_evidence
          on webhook_evidence.id = claimed.webhook_event_evidence_id
        left join app.provider_runtime_evidence as runtime_evidence
          on runtime_evidence.id = claimed.runtime_evidence_id
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_name, provider_name))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_runtime_evidence(
    *,
    provider_name: str,
    evidence_kind: str,
    evidence_status: str,
    provider_reference_id: str | None = None,
    evidence_hash: str | None = None,
    evidence_metadata: dict[str, Any] | None = None,
    room_mapping_id: str | None = None,
    conn: Any,
) -> ProviderRuntimeEvidenceRow:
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
                evidence_kind,
                evidence_status,
                provider_reference_id,
                evidence_hash,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider runtime evidence insert returned no row")
    return dict(row)


async def get_latest_runtime_evidence(
    *,
    provider_name: str,
    room_mapping_id: str,
    evidence_kind: str,
    evidence_status: str,
    metadata_key: str | None = None,
    metadata_value: str | None = None,
    conn: Any | None = None,
) -> ProviderRuntimeEvidenceRow | None:
    params: list[Any] = [
        provider_name,
        room_mapping_id,
        evidence_kind,
        evidence_status,
    ]
    metadata_filter = ""
    if metadata_key is not None:
        metadata_filter = "and evidence.evidence_metadata ->> %s = %s"
        params.extend([metadata_key, metadata_value])
    query = f"""
        select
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
        from app.provider_runtime_evidence as evidence
        where evidence.provider_name = %s
          and evidence.room_mapping_id = %s::uuid
          and evidence.evidence_kind = %s
          and evidence.evidence_status = %s
          {metadata_filter}
        order by evidence.observed_at desc, evidence.created_at desc, evidence.id desc
        limit 1
    """

    async def _fetch(active_conn: Any) -> ProviderRuntimeEvidenceRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _fetch(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _fetch(active_conn)


async def mark_queue_succeeded(
    *,
    queue_id: str,
    conn: Any,
) -> ProviderEvidenceQueueRow:
    query = """
        update app.provider_evidence_queue
           set queue_status = 'succeeded',
               processed_at = now(),
               locked_at = null,
               updated_at = now()
         where id = %s::uuid
        returning
            id::text as id,
            webhook_event_evidence_id::text as webhook_event_evidence_id,
            runtime_evidence_id::text as runtime_evidence_id,
            queue_status,
            attempts,
            max_attempts,
            next_attempt_at,
            locked_at,
            processed_at,
            last_error_code,
            cleaned_up_at,
            created_at,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (queue_id,))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("provider queue success update returned no row")
    return dict(row)


async def schedule_queue_retry(
    *,
    queue_id: str,
    last_error_code: str,
    retry_delay_seconds: int,
    conn: Any,
) -> ProviderEvidenceQueueRow:
    query = """
        update app.provider_evidence_queue
           set queue_status = 'retry_scheduled',
               next_attempt_at = now() + (%s::integer * interval '1 second'),
               locked_at = null,
               last_error_code = %s,
               updated_at = now()
         where id = %s::uuid
        returning
            id::text as id,
            webhook_event_evidence_id::text as webhook_event_evidence_id,
            runtime_evidence_id::text as runtime_evidence_id,
            queue_status,
            attempts,
            max_attempts,
            next_attempt_at,
            locked_at,
            processed_at,
            last_error_code,
            cleaned_up_at,
            created_at,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (retry_delay_seconds, last_error_code, queue_id))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("provider queue retry update returned no row")
    return dict(row)


async def mark_queue_failed(
    *,
    queue_id: str,
    last_error_code: str,
    conn: Any,
) -> ProviderEvidenceQueueRow:
    query = """
        update app.provider_evidence_queue
           set queue_status = 'failed',
               locked_at = null,
               last_error_code = %s,
               updated_at = now()
         where id = %s::uuid
        returning
            id::text as id,
            webhook_event_evidence_id::text as webhook_event_evidence_id,
            runtime_evidence_id::text as runtime_evidence_id,
            queue_status,
            attempts,
            max_attempts,
            next_attempt_at,
            locked_at,
            processed_at,
            last_error_code,
            cleaned_up_at,
            created_at,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (last_error_code, queue_id))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("provider queue failed update returned no row")
    return dict(row)


async def mark_queue_dead_lettered(
    *,
    queue_id: str,
    last_error_code: str,
    conn: Any,
) -> ProviderEvidenceQueueRow:
    query = """
        update app.provider_evidence_queue
           set queue_status = 'dead_lettered',
               locked_at = null,
               last_error_code = %s,
               updated_at = now()
         where id = %s::uuid
        returning
            id::text as id,
            webhook_event_evidence_id::text as webhook_event_evidence_id,
            runtime_evidence_id::text as runtime_evidence_id,
            queue_status,
            attempts,
            max_attempts,
            next_attempt_at,
            locked_at,
            processed_at,
            last_error_code,
            cleaned_up_at,
            created_at,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (last_error_code, queue_id))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("provider queue dead-letter update returned no row")
    return dict(row)


async def mark_queue_cleaned_up(
    *,
    queue_id: str,
    conn: Any,
) -> ProviderEvidenceQueueRow:
    query = """
        update app.provider_evidence_queue
           set queue_status = 'cleaned_up',
               cleaned_up_at = now(),
               locked_at = null,
               updated_at = now()
         where id = %s::uuid
        returning
            id::text as id,
            webhook_event_evidence_id::text as webhook_event_evidence_id,
            runtime_evidence_id::text as runtime_evidence_id,
            queue_status,
            attempts,
            max_attempts,
            next_attempt_at,
            locked_at,
            processed_at,
            last_error_code,
            cleaned_up_at,
            created_at,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (queue_id,))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("provider queue cleanup update returned no row")
    return dict(row)


async def append_failure_evidence(
    *,
    provider_name: str,
    queue_id: str,
    failure_code: str,
    failure_status: str = "failed_closed",
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderFailureEvidenceRow:
    query = """
        insert into app.provider_failure_evidence (
            queue_id,
            provider_name,
            failure_scope,
            failure_status,
            failure_code,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s,
            'worker',
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            queue_id::text as queue_id,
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
                queue_id,
                provider_name,
                failure_status,
                failure_code,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider failure evidence insert returned no row")
    return dict(row)


async def append_cleanup_evidence(
    *,
    provider_name: str,
    queue_id: str,
    reason_code: str,
    failure_evidence_id: str | None = None,
    cleanup_status: str = "cleaned_up",
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderCleanupEvidenceRow:
    query = """
        insert into app.provider_cleanup_evidence (
            queue_id,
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
            'queue',
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            queue_id::text as queue_id,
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
                queue_id,
                failure_evidence_id,
                provider_name,
                cleanup_status,
                reason_code,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider cleanup evidence insert returned no row")
    return dict(row)


async def append_downstream_handoff_evidence(
    *,
    consumer_surface: str,
    queue_id: str,
    runtime_evidence_id: str,
    handoff_status: str,
    reason_code: str,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderDownstreamHandoffEvidenceRow:
    query = """
        insert into app.provider_downstream_handoff_evidence (
            queue_id,
            runtime_evidence_id,
            consumer_surface,
            handoff_status,
            reason_code,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            queue_id::text as queue_id,
            runtime_evidence_id::text as runtime_evidence_id,
            consumer_surface,
            handoff_status,
            reason_code,
            evidence_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                queue_id,
                runtime_evidence_id,
                consumer_surface,
                handoff_status,
                reason_code,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider downstream handoff insert returned no row")
    return dict(row)


async def append_audit_event(
    *,
    provider_name: str,
    audit_event_type: str,
    queue_id: str | None = None,
    runtime_evidence_id: str | None = None,
    failure_evidence_id: str | None = None,
    cleanup_evidence_id: str | None = None,
    handoff_evidence_id: str | None = None,
    audit_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderEvidenceAuditRow:
    query = """
        insert into app.provider_evidence_audit_events (
            provider_name,
            audit_event_type,
            runtime_evidence_id,
            queue_id,
            failure_evidence_id,
            cleanup_evidence_id,
            handoff_evidence_id,
            audit_metadata
        )
        values (
            %s,
            %s,
            %s::uuid,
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
            runtime_evidence_id::text as runtime_evidence_id,
            queue_id::text as queue_id,
            failure_evidence_id::text as failure_evidence_id,
            cleanup_evidence_id::text as cleanup_evidence_id,
            handoff_evidence_id::text as handoff_evidence_id,
            audit_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_name,
                audit_event_type,
                runtime_evidence_id,
                queue_id,
                failure_evidence_id,
                cleanup_evidence_id,
                handoff_evidence_id,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider evidence audit insert returned no row")
    return dict(row)
