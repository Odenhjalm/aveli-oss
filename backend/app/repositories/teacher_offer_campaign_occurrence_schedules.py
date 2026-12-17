"""Persistence boundary for explicit Teacher Offer Campaign schedules.

All semantic validation lives in the schedule service. This module owns the
locked, atomic replacement mechanics and never physically deletes an
occurrence; removed draft rows become retained tombstones.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from psycopg.rows import dict_row


_OCCURRENCE_COLUMNS = """
    o.id::text as id,
    o.campaign_id::text as campaign_id,
    o.ordinal,
    o.stockholm_local_date,
    o.stockholm_local_time,
    o.timezone,
    o.due_at,
    o.send_until_at,
    o.lifecycle_status,
    o.materialized_at,
    o.completed_at,
    o.missed_at,
    o.cancelled_at,
    o.draft_removed_at,
    o.draft_removed_by::text as draft_removed_by,
    o.draft_removal_reason,
    o.created_at,
    o.updated_at,
    (
      select count(*)::int
        from app.teacher_offer_campaign_occurrence_recipients as recipient
       where recipient.occurrence_id = o.id
         and recipient.eligibility_outcome = 'eligible'
    ) as eligible_count,
    (
      select count(*)::int
        from app.teacher_offer_campaign_occurrence_recipients as recipient
        join app.notification_deliveries as delivery
          on delivery.notification_id = recipient.notification_id
         and delivery.channel = 'email'
       where recipient.occurrence_id = o.id
         and delivery.status = 'sent'
    ) as sent_count,
    (
      select count(*)::int
        from app.teacher_offer_campaign_occurrence_recipients as recipient
        join app.notification_deliveries as delivery
          on delivery.notification_id = recipient.notification_id
         and delivery.channel = 'email'
       where recipient.occurrence_id = o.id
         and delivery.status = 'failed'
    ) as failed_count,
    (
      select count(*)::int
        from app.teacher_offer_campaign_occurrence_recipients as recipient
        join app.notification_deliveries as delivery
          on delivery.notification_id = recipient.notification_id
         and delivery.channel = 'email'
       where recipient.occurrence_id = o.id
         and delivery.status = 'suppressed'
    ) as stopped_count
"""


async def list_occurrences(
    conn: Any,
    *,
    campaign_id: str,
    include_removed: bool = False,
    for_update: bool = False,
) -> list[dict[str, Any]]:
    removed_filter = "" if include_removed else "and o.draft_removed_at is null"
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_OCCURRENCE_COLUMNS}
              from app.teacher_offer_campaign_occurrences as o
             where o.campaign_id = %s::uuid
               {removed_filter}
             order by o.ordinal, o.id
             {"for update of o" if for_update else ""}
            """,
            (campaign_id,),
        )
        return [dict(row) for row in await cur.fetchall()]


async def replace_active_occurrences(
    conn: Any,
    *,
    campaign_id: str,
    teacher_id: str,
    occurrences: Sequence[Mapping[str, Any]],
) -> None:
    """Replace the active draft schedule while retaining removed rows.

    Active rows are tombstoned first inside the surrounding transaction. Rows
    selected for reuse are then reactivated with their stable IDs. This also
    permits two existing dates to swap without transiently violating either
    partial unique index.
    """
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences
               set draft_removed_at = clock_timestamp(),
                   draft_removed_by = %(teacher_id)s::uuid,
                   draft_removal_reason = 'teacher_removed_draft_occurrence'
             where campaign_id = %(campaign_id)s::uuid
               and draft_removed_at is null
            """,
            {"campaign_id": campaign_id, "teacher_id": teacher_id},
        )
        for occurrence in occurrences:
            if bool(occurrence["exists"]):
                await cur.execute(
                    """
                    update app.teacher_offer_campaign_occurrences
                       set ordinal = %(ordinal)s,
                           stockholm_local_date = %(stockholm_local_date)s,
                           stockholm_local_time = %(stockholm_local_time)s,
                           timezone = 'Europe/Stockholm',
                           due_at = %(due_at)s,
                           send_until_at = %(send_until_at)s,
                           draft_removed_at = null,
                           draft_removed_by = null,
                           draft_removal_reason = null
                     where id = %(id)s::uuid
                       and campaign_id = %(campaign_id)s::uuid
                    """,
                    {**occurrence, "campaign_id": campaign_id},
                )
                if int(cur.rowcount or 0) != 1:
                    raise RuntimeError("campaign occurrence identity disappeared")
            else:
                await cur.execute(
                    """
                    insert into app.teacher_offer_campaign_occurrences (
                        id,
                        campaign_id,
                        ordinal,
                        stockholm_local_date,
                        stockholm_local_time,
                        timezone,
                        due_at,
                        send_until_at
                    ) values (
                        %(id)s::uuid,
                        %(campaign_id)s::uuid,
                        %(ordinal)s,
                        %(stockholm_local_date)s,
                        %(stockholm_local_time)s,
                        'Europe/Stockholm',
                        %(due_at)s,
                        %(send_until_at)s
                    )
                    """,
                    {**occurrence, "campaign_id": campaign_id},
                )


async def update_schedule_evidence(
    conn: Any,
    *,
    campaign_id: str,
    expected_revision: int,
    next_revision: int,
    schedule_hash: str | None,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaigns
               set occurrence_schedule_revision = %(next_revision)s,
                   occurrence_schedule_hash = %(schedule_hash)s
             where id = %(campaign_id)s::uuid
               and lifecycle_status = 'draft'
               and occurrence_schedule_revision = %(expected_revision)s
            """,
            {
                "campaign_id": campaign_id,
                "expected_revision": expected_revision,
                "next_revision": next_revision,
                "schedule_hash": schedule_hash,
            },
        )
        return int(cur.rowcount or 0) == 1


__all__ = [
    "list_occurrences",
    "replace_active_occurrences",
    "update_schedule_evidence",
]
