"""Terminal occurrence and campaign reconciliation.

All callers already own the campaign serialization boundary and lock the
campaign before an occurrence. This repository only derives terminal state
from canonical notification-delivery and provider-attempt evidence.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any


async def mark_planned_occurrence_completed_without_work(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    completed_at: datetime,
) -> bool:
    """Complete an in-window occurrence whose durable evaluation made no work."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences
               set lifecycle_status = 'completed',
                   completed_at = %s
             where campaign_id = %s::uuid
               and id = %s::uuid
               and lifecycle_status = 'planned'
               and draft_removed_at is null
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_occurrence_recipients as recipient
                  where recipient.campaign_id = %s::uuid
                    and recipient.occurrence_id = %s::uuid
                    and recipient.eligibility_outcome = 'eligible'
               )
            """,
            (
                completed_at,
                campaign_id,
                occurrence_id,
                campaign_id,
                occurrence_id,
            ),
        )
        return int(cur.rowcount or 0) == 1


async def reconcile_materialized_occurrence(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    completed_at: datetime,
) -> bool:
    """Move materialized -> completed only when no actionable child remains."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences as occurrence
               set lifecycle_status = 'completed',
                   completed_at = %s
             where occurrence.campaign_id = %s::uuid
               and occurrence.id = %s::uuid
               and occurrence.lifecycle_status = 'materialized'
               and occurrence.draft_removed_at is null
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_occurrence_recipients as recipient
                   left join app.notification_deliveries as delivery
                     on delivery.notification_id = recipient.notification_id
                    and delivery.channel = 'email'
                  where recipient.campaign_id = occurrence.campaign_id
                    and recipient.occurrence_id = occurrence.id
                    and recipient.eligibility_outcome = 'eligible'
                    and (
                      delivery.id is null
                      or delivery.status not in ('sent', 'failed', 'suppressed')
                    )
               )
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_delivery_attempts as attempt
                  where attempt.campaign_id = occurrence.campaign_id
                    and attempt.occurrence_id = occurrence.id
                    and attempt.attempt_status in (
                      'claimed', 'provider_handoff', 'indeterminate'
                    )
               )
            """,
            (completed_at, campaign_id, occurrence_id),
        )
        return int(cur.rowcount or 0) == 1


async def reconcile_campaign_completion(
    conn: Any,
    *,
    campaign_id: str,
    completed_at: datetime,
) -> bool:
    """Move sending -> sent iff every active occurrence is normally terminal."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaigns as campaign
               set lifecycle_status = 'sent',
                   recurrence_completed_at = %s
             where campaign.id = %s::uuid
               and campaign.lifecycle_status = 'sending'
               and campaign.content_source_kind = 'occurrence'
               and exists (
                 select 1
                   from app.teacher_offer_campaign_occurrences as occurrence
                  where occurrence.campaign_id = campaign.id
                    and occurrence.draft_removed_at is null
               )
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_occurrences as occurrence
                  where occurrence.campaign_id = campaign.id
                    and occurrence.draft_removed_at is null
                    and occurrence.lifecycle_status not in ('completed', 'missed')
               )
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_delivery_attempts as attempt
                  where attempt.campaign_id = campaign.id
                    and attempt.attempt_status in (
                      'claimed', 'provider_handoff', 'indeterminate'
                    )
               )
            """,
            (completed_at, campaign_id),
        )
        return int(cur.rowcount or 0) == 1


async def finalize_expired_occurrence_work(
    conn: Any,
    *,
    campaign_id: str,
    expired_at: datetime,
) -> dict[str, int]:
    """Close all not-yet-terminal occurrence work at the exclusive campaign end."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.notification_deliveries as delivery
               set status = 'failed',
                   attempts = attempts + 1,
                   last_attempt_at = %s,
                   error_text = 'campaign_window_elapsed'
              from app.notifications as notification
              join app.teacher_offer_campaign_occurrence_recipients as recipient
                on recipient.notification_id = notification.id
             where delivery.notification_id = notification.id
               and recipient.campaign_id = %s::uuid
               and delivery.channel = 'email'
               and delivery.status = 'pending'
            """,
            (expired_at, campaign_id),
        )
        deliveries = int(cur.rowcount or 0)

        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences
               set lifecycle_status = 'missed',
                   missed_at = %s
             where campaign_id = %s::uuid
               and lifecycle_status = 'planned'
               and draft_removed_at is null
            """,
            (expired_at, campaign_id),
        )
        missed = int(cur.rowcount or 0)

        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences as occurrence
               set lifecycle_status = 'completed',
                   completed_at = %s
             where occurrence.campaign_id = %s::uuid
               and occurrence.lifecycle_status = 'materialized'
               and occurrence.draft_removed_at is null
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_occurrence_recipients as recipient
                   left join app.notification_deliveries as delivery
                     on delivery.notification_id = recipient.notification_id
                    and delivery.channel = 'email'
                  where recipient.campaign_id = occurrence.campaign_id
                    and recipient.occurrence_id = occurrence.id
                    and recipient.eligibility_outcome = 'eligible'
                    and (
                      delivery.id is null
                      or delivery.status not in ('sent', 'failed', 'suppressed')
                    )
               )
               and not exists (
                 select 1
                   from app.teacher_offer_campaign_delivery_attempts as attempt
                  where attempt.campaign_id = occurrence.campaign_id
                    and attempt.occurrence_id = occurrence.id
                    and attempt.attempt_status in (
                      'claimed', 'provider_handoff', 'indeterminate'
                    )
               )
            """,
            (expired_at, campaign_id),
        )
        completed = int(cur.rowcount or 0)
    return {
        "deliveries_failed": deliveries,
        "occurrences_missed": missed,
        "occurrences_completed": completed,
    }


__all__ = [
    "finalize_expired_occurrence_work",
    "mark_planned_occurrence_completed_without_work",
    "reconcile_campaign_completion",
    "reconcile_materialized_occurrence",
]
