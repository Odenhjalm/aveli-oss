from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ProviderWebhookIdentityRow = dict[str, Any]
ProviderWebhookEvidenceRow = dict[str, Any]
ProviderEvidenceQueueRow = dict[str, Any]
ProviderEvidenceAuditRow = dict[str, Any]


async def get_webhook_identity_for_update(
    *,
    provider_name: str,
    idempotency_key: str,
    conn: Any,
) -> ProviderWebhookIdentityRow | None:
    query = """
        select
            identity.id::text as id,
            identity.provider_name,
            identity.idempotency_key,
            identity.provider_event_id,
            identity.first_payload_hash,
            identity.identity_status,
            identity.first_seen_at,
            identity.last_seen_at
        from app.provider_webhook_event_identities as identity
        where identity.provider_name = %s
          and identity.idempotency_key = %s
        for update
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_name, idempotency_key))
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_webhook_identity(
    *,
    provider_name: str,
    idempotency_key: str,
    provider_event_id: str | None,
    first_payload_hash: str,
    identity_status: str,
    conn: Any,
) -> ProviderWebhookIdentityRow:
    query = """
        with attempted_insert as (
            insert into app.provider_webhook_event_identities (
                provider_name,
                idempotency_key,
                provider_event_id,
                first_payload_hash,
                identity_status
            )
            values (
                %s,
                %s,
                %s,
                %s,
                %s
            )
            on conflict (provider_name, idempotency_key) do nothing
            returning
                id::text as id,
                provider_name,
                idempotency_key,
                provider_event_id,
                first_payload_hash,
                identity_status,
                first_seen_at,
                last_seen_at,
                true as inserted
        )
        select *
        from attempted_insert
        union all
        select
            existing_identity.id::text as id,
            existing_identity.provider_name,
            existing_identity.idempotency_key,
            existing_identity.provider_event_id,
            existing_identity.first_payload_hash,
            existing_identity.identity_status,
            existing_identity.first_seen_at,
            existing_identity.last_seen_at,
            false as inserted
        from app.provider_webhook_event_identities as existing_identity
        where existing_identity.provider_name = %s
          and existing_identity.idempotency_key = %s
          and not exists (select 1 from attempted_insert)
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_name,
                idempotency_key,
                provider_event_id,
                first_payload_hash,
                identity_status,
                provider_name,
                idempotency_key,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider webhook identity insert returned no row")
    return dict(row)


async def update_webhook_identity_status(
    *,
    identity_id: str,
    identity_status: str,
    conn: Any,
) -> ProviderWebhookIdentityRow:
    query = """
        update app.provider_webhook_event_identities
           set identity_status = %s,
               last_seen_at = now()
         where id = %s::uuid
        returning
            id::text as id,
            provider_name,
            idempotency_key,
            provider_event_id,
            first_payload_hash,
            identity_status,
            first_seen_at,
            last_seen_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (identity_status, identity_id))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("provider webhook identity update returned no row")
    return dict(row)


async def append_webhook_event_evidence(
    *,
    webhook_identity_id: str,
    provider_name: str,
    provider_event_id: str | None,
    event_type: str,
    signature_status: str,
    acceptance_status: str,
    replay_status: str,
    payload_hash: str | None,
    evidence_metadata: dict[str, Any] | None,
    conn: Any,
) -> ProviderWebhookEvidenceRow:
    query = """
        insert into app.provider_webhook_event_evidence (
            webhook_identity_id,
            provider_name,
            provider_event_id,
            event_type,
            signature_status,
            acceptance_status,
            replay_status,
            payload_hash,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            webhook_identity_id::text as webhook_identity_id,
            provider_name,
            provider_event_id,
            event_type,
            signature_status,
            acceptance_status,
            replay_status,
            payload_hash,
            evidence_metadata,
            received_at,
            created_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                webhook_identity_id,
                provider_name,
                provider_event_id,
                event_type,
                signature_status,
                acceptance_status,
                replay_status,
                payload_hash,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider webhook evidence insert returned no row")
    return dict(row)


async def enqueue_webhook_evidence(
    *,
    webhook_event_evidence_id: str,
    conn: Any,
) -> ProviderEvidenceQueueRow:
    query = """
        insert into app.provider_evidence_queue (
            webhook_event_evidence_id,
            queue_status
        )
        values (
            %s::uuid,
            'queued'
        )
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
        await cur.execute(query, (webhook_event_evidence_id,))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider webhook queue insert returned no row")
    return dict(row)


async def append_audit_event(
    *,
    provider_name: str,
    audit_event_type: str,
    webhook_event_evidence_id: str | None = None,
    queue_id: str | None = None,
    audit_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderEvidenceAuditRow:
    query = """
        insert into app.provider_evidence_audit_events (
            provider_name,
            audit_event_type,
            webhook_event_evidence_id,
            queue_id,
            audit_metadata
        )
        values (
            %s,
            %s,
            %s::uuid,
            %s::uuid,
            %s::jsonb
        )
        returning
            id::text as id,
            provider_name,
            audit_event_type,
            webhook_event_evidence_id::text as webhook_event_evidence_id,
            queue_id::text as queue_id,
            audit_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_name,
                audit_event_type,
                webhook_event_evidence_id,
                queue_id,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider webhook audit insert returned no row")
    return dict(row)
