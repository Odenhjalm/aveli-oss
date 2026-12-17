from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationCampaignRow = dict[str, Any]
CommunicationCampaignEventRow = dict[str, Any]
CommunicationCampaignIntentMembershipRow = dict[str, Any]


_CAMPAIGN_RETURNING = """
    id::text as communication_campaign_id,
    source_product_type,
    source_product_id,
    source_reference,
    source_reference_fingerprint,
    campaign_category,
    objective,
    priority_ref,
    policy_ref,
    schedule_kind,
    schedule_anchor_at,
    schedule_end_at,
    cadence,
    recurrence,
    sequencing,
    success_criteria,
    reporting_refs,
    analytics_refs,
    audience_refs,
    campaign_metadata,
    progress_state,
    lifecycle_status,
    governance_refs,
    request_id,
    request_fingerprint,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    scheduled_at,
    activated_at,
    paused_at,
    completed_at,
    cancelled_at,
    expired_at,
    superseded_at,
    failed_at,
    archived_at,
    created_at,
    updated_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    communication_campaign_id::text as communication_campaign_id,
    communication_intent_id::text as communication_intent_id,
    event_sequence,
    campaign_event_sequence,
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


_MEMBERSHIP_RETURNING = """
    id::text as campaign_intent_membership_id,
    communication_campaign_id::text as communication_campaign_id,
    communication_intent_id::text as communication_intent_id,
    membership_status,
    orchestration_role,
    sequence_position,
    sequence_key,
    orchestration_metadata,
    request_id,
    request_fingerprint,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    created_at,
    updated_at
"""


async def create_campaign(
    *,
    communication_campaign_id: str | None = None,
    source_product_type: str,
    source_product_id: str | None,
    source_reference: dict[str, Any],
    source_reference_fingerprint: str,
    campaign_category: str,
    objective: str,
    priority_ref: str,
    policy_ref: str,
    schedule_kind: str,
    schedule_anchor_at: Any,
    schedule_end_at: Any,
    cadence: dict[str, Any],
    recurrence: dict[str, Any],
    sequencing: dict[str, Any],
    success_criteria: dict[str, Any],
    reporting_refs: dict[str, Any],
    analytics_refs: dict[str, Any],
    audience_refs: dict[str, Any],
    campaign_metadata: dict[str, Any],
    progress_state: dict[str, Any],
    lifecycle_status: str,
    governance_refs: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    created_by_subject_id: str | None,
    conn: Any,
) -> CommunicationCampaignRow:
    query = f"""
        insert into app.communication_campaigns (
            id,
            source_product_type,
            source_product_id,
            source_reference,
            source_reference_fingerprint,
            campaign_category,
            objective,
            priority_ref,
            policy_ref,
            schedule_kind,
            schedule_anchor_at,
            schedule_end_at,
            cadence,
            recurrence,
            sequencing,
            success_criteria,
            reporting_refs,
            analytics_refs,
            audience_refs,
            campaign_metadata,
            progress_state,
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
            %s::timestamptz,
            %s::timestamptz,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s::uuid
        )
        returning {_CAMPAIGN_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_campaign_id,
                source_product_type,
                source_product_id,
                Jsonb(source_reference),
                source_reference_fingerprint,
                campaign_category,
                objective,
                priority_ref,
                policy_ref,
                schedule_kind,
                schedule_anchor_at,
                schedule_end_at,
                Jsonb(cadence),
                Jsonb(recurrence),
                Jsonb(sequencing),
                Jsonb(success_criteria),
                Jsonb(reporting_refs),
                Jsonb(analytics_refs),
                Jsonb(audience_refs),
                Jsonb(campaign_metadata),
                Jsonb(progress_state),
                lifecycle_status,
                Jsonb(governance_refs),
                request_id,
                request_fingerprint,
                created_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication campaign insert returned no row")
    return dict(row)


async def get_campaign_by_source_request(
    *,
    source_product_type: str,
    request_id: str,
    conn: Any,
) -> CommunicationCampaignRow | None:
    query = f"""
        select {_CAMPAIGN_RETURNING}
          from app.communication_campaigns
         where source_product_type = %s
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (source_product_type, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_campaign_by_id(
    *,
    communication_campaign_id: str,
) -> CommunicationCampaignRow | None:
    query = f"""
        select {_CAMPAIGN_RETURNING}
          from app.communication_campaigns
         where id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_campaign_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_campaign_by_id_for_update(
    *,
    communication_campaign_id: str,
    conn: Any,
) -> CommunicationCampaignRow | None:
    query = f"""
        select {_CAMPAIGN_RETURNING}
          from app.communication_campaigns
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_campaign_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_campaign_lifecycle(
    *,
    communication_campaign_id: str,
    next_lifecycle_status: str,
    updated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationCampaignRow | None:
    query = f"""
        update app.communication_campaigns
           set lifecycle_status = %s,
               updated_by_subject_id = %s::uuid,
               updated_at = now(),
               scheduled_at = case
                   when %s = 'scheduled' then coalesce(scheduled_at, now())
                   else scheduled_at
               end,
               activated_at = case
                   when %s = 'active' then coalesce(activated_at, now())
                   else activated_at
               end,
               paused_at = case
                   when %s = 'paused' then coalesce(paused_at, now())
                   else paused_at
               end,
               completed_at = case
                   when %s = 'completed' then coalesce(completed_at, now())
                   else completed_at
               end,
               cancelled_at = case
                   when %s = 'cancelled' then coalesce(cancelled_at, now())
                   else cancelled_at
               end,
               expired_at = case
                   when %s = 'expired' then coalesce(expired_at, now())
                   else expired_at
               end,
               superseded_at = case
                   when %s = 'superseded' then coalesce(superseded_at, now())
                   else superseded_at
               end,
               failed_at = case
                   when %s = 'failed' then coalesce(failed_at, now())
                   else failed_at
               end,
               archived_at = case
                   when %s = 'archived' then coalesce(archived_at, now())
                   else archived_at
               end
         where id = %s::uuid
         returning {_CAMPAIGN_RETURNING}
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
                next_lifecycle_status,
                next_lifecycle_status,
                next_lifecycle_status,
                next_lifecycle_status,
                communication_campaign_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_campaign_event_by_request_id(
    *,
    communication_campaign_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationCampaignEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_campaign_events
         where communication_campaign_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_campaign_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_campaign_event(
    *,
    communication_campaign_id: str,
    communication_intent_id: str | None,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    actor_subject_id: str | None,
    reason_code: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationCampaignEventRow:
    query = f"""
        insert into app.communication_campaign_events (
            communication_campaign_id,
            communication_intent_id,
            campaign_event_sequence,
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
                select coalesce(max(existing.campaign_event_sequence), 0) + 1
                  from app.communication_campaign_events as existing
                 where existing.communication_campaign_id = %s::uuid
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
                communication_campaign_id,
                communication_intent_id,
                communication_campaign_id,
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
        raise RuntimeError("communication campaign event insert returned no row")
    return dict(row)


async def get_intent_membership_by_request_id(
    *,
    communication_campaign_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationCampaignIntentMembershipRow | None:
    query = f"""
        select {_MEMBERSHIP_RETURNING}
          from app.communication_campaign_intents
         where communication_campaign_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_campaign_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_intent_membership_by_campaign_intent(
    *,
    communication_campaign_id: str,
    communication_intent_id: str,
    conn: Any,
) -> CommunicationCampaignIntentMembershipRow | None:
    query = f"""
        select {_MEMBERSHIP_RETURNING}
          from app.communication_campaign_intents
         where communication_campaign_id = %s::uuid
           and communication_intent_id = %s::uuid
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_campaign_id, communication_intent_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def create_intent_membership(
    *,
    communication_campaign_id: str,
    communication_intent_id: str,
    membership_status: str,
    orchestration_role: str,
    sequence_position: int | None,
    sequence_key: str | None,
    orchestration_metadata: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    created_by_subject_id: str | None,
    conn: Any,
) -> CommunicationCampaignIntentMembershipRow:
    query = f"""
        insert into app.communication_campaign_intents (
            communication_campaign_id,
            communication_intent_id,
            membership_status,
            orchestration_role,
            sequence_position,
            sequence_key,
            orchestration_metadata,
            request_id,
            request_fingerprint,
            created_by_subject_id
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s::uuid
        )
        returning {_MEMBERSHIP_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_campaign_id,
                communication_intent_id,
                membership_status,
                orchestration_role,
                sequence_position,
                sequence_key,
                Jsonb(orchestration_metadata),
                request_id,
                request_fingerprint,
                created_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication campaign intent membership returned no row")
    return dict(row)
