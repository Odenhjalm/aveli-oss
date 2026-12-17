"""Persistence boundary for one JIT campaign occurrence transaction."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row


async def list_due_occurrence_ids(
    conn: Any,
    *,
    now: datetime,
    limit: int,
) -> list[str]:
    """Return bounded candidates; eligibility is rechecked under row locks."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            select occurrence.id::text
              from app.teacher_offer_campaign_occurrences as occurrence
              join app.teacher_offer_campaigns as campaign
                on campaign.id = occurrence.campaign_id
             where occurrence.lifecycle_status = 'planned'
               and occurrence.draft_removed_at is null
               and occurrence.due_at <= %s
               and campaign.content_source_kind = 'occurrence'
               and campaign.lifecycle_status = 'sending'
             order by occurrence.due_at, occurrence.id
             limit %s
            """,
            (now, max(1, int(limit))),
        )
        return [str(row[0]) for row in await cur.fetchall()]


async def get_occurrence_for_update(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select id::text as id,
                   campaign_id::text as campaign_id,
                   supplement_id::text as supplement_id,
                   ordinal,
                   due_at,
                   send_until_at,
                   lifecycle_status,
                   materialized_at,
                   completed_at,
                   missed_at,
                   cancelled_at,
                   draft_removed_at
              from app.teacher_offer_campaign_occurrences
             where campaign_id = %s::uuid
               and id = %s::uuid
             for update
            """,
            (campaign_id, occurrence_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def find_occurrence_campaign_id(
    conn: Any,
    *,
    occurrence_id: str,
) -> str | None:
    async with conn.cursor() as cur:
        await cur.execute(
            "select campaign_id::text from app.teacher_offer_campaign_occurrences "
            "where id=%s::uuid",
            (occurrence_id,),
        )
        row = await cur.fetchone()
    return str(row[0]) if row else None


async def list_frozen_recipients(
    conn: Any,
    *,
    campaign_id: str,
) -> list[dict[str, Any]]:
    """Read retained audience identities in stable order; later joins are append-only."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select recipient.id::text as base_recipient_id,
                   recipient.user_id::text as user_id,
                   recipient.outcome,
                   recipient.outcome_reason,
                   exists (
                     select 1
                       from app.auth_subjects as subject
                       join auth.users as auth_user
                         on auth_user.id = subject.user_id
                      where subject.user_id = recipient.user_id
                        and coalesce(
                              to_jsonb(subject) ->> 'deletion_state',
                              'active'
                            ) = 'active'
                        and nullif(btrim(auth_user.email), '') is not null
                   ) as has_usable_email
              from app.teacher_offer_campaign_recipients as recipient
             where recipient.campaign_id = %s::uuid
             order by recipient.id
            """,
            (campaign_id,),
        )
        return [dict(row) for row in await cur.fetchall()]


async def insert_occurrence_recipient(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    base_recipient_id: str | None,
    supplement_recipient_id: str | None = None,
    user_id: str,
    eligibility_outcome: str,
    eligibility_reason: str | None,
    eligibility_evaluated_at: datetime,
    notification_id: str | None,
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            insert into app.teacher_offer_campaign_occurrence_recipients (
                campaign_id,
                occurrence_id,
                base_recipient_id,
                supplement_recipient_id,
                user_id,
                eligibility_outcome,
                eligibility_reason,
                eligibility_evaluated_at,
                notification_id
            ) values (
                %s::uuid,
                %s::uuid,
                %s::uuid,
                %s::uuid,
                %s::uuid,
                %s,
                %s,
                %s,
                %s::uuid
            )
            on conflict (occurrence_id, user_id) do nothing
            """,
            (
                campaign_id,
                occurrence_id,
                base_recipient_id,
                supplement_recipient_id,
                user_id,
                eligibility_outcome,
                eligibility_reason,
                eligibility_evaluated_at,
                notification_id,
            ),
        )


async def mark_occurrence_materialized(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    materialized_at: datetime,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences
               set lifecycle_status = 'materialized',
                   materialized_at = %s
             where campaign_id = %s::uuid
               and id = %s::uuid
               and lifecycle_status = 'planned'
               and draft_removed_at is null
            """,
            (materialized_at, campaign_id, occurrence_id),
        )
        return int(cur.rowcount or 0) == 1


async def mark_occurrence_missed(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    missed_at: datetime,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences
               set lifecycle_status = 'missed',
                   missed_at = %s
             where campaign_id = %s::uuid
               and id = %s::uuid
               and lifecycle_status = 'planned'
               and draft_removed_at is null
            """,
            (missed_at, campaign_id, occurrence_id),
        )
        return int(cur.rowcount or 0) == 1


__all__ = [
    "find_occurrence_campaign_id",
    "get_occurrence_for_update",
    "insert_occurrence_recipient",
    "list_due_occurrence_ids",
    "list_frozen_recipients",
    "mark_occurrence_materialized",
    "mark_occurrence_missed",
]
