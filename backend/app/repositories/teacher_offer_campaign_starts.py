"""Atomic accepted-start persistence for explicit Teacher Offer Campaigns."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


async def transaction_time(conn: Any):
    """Return PostgreSQL transaction time, the start-window authority."""
    async with conn.cursor() as cur:
        await cur.execute("select transaction_timestamp()")
        row = await cur.fetchone()
    return row[0]


async def accept_occurrence_start(
    conn: Any,
    *,
    campaign_id: str,
    teacher_id: str,
    expected_schedule_revision: int,
    expected_schedule_hash: str,
    content_freeze_hash: str,
) -> dict[str, Any] | None:
    """Persist freeze evidence and perform only ``draft -> sending``."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaigns
               set occurrence_content_freeze_hash = %(content_freeze_hash)s,
                   dispatched_at = transaction_timestamp(),
                   lifecycle_status = 'sending'
             where id = %(campaign_id)s::uuid
               and teacher_id = %(teacher_id)s::uuid
               and lifecycle_status = 'draft'
               and content_source_kind = 'occurrence'
               and occurrence_schedule_revision = %(expected_schedule_revision)s
               and occurrence_schedule_hash = %(expected_schedule_hash)s
               and occurrence_content_freeze_hash is null
            returning id::text as campaign_id,
                      lifecycle_status,
                      dispatched_at as started_at,
                      occurrence_schedule_revision as schedule_revision,
                      occurrence_schedule_hash as schedule_hash,
                      occurrence_content_freeze_hash as content_freeze_hash,
                      audience_total,
                      audience_reachable,
                      audience_suppressed_ownership
            """,
            {
                "campaign_id": campaign_id,
                "teacher_id": teacher_id,
                "expected_schedule_revision": expected_schedule_revision,
                "expected_schedule_hash": expected_schedule_hash,
                "content_freeze_hash": content_freeze_hash,
            },
        )
        row = await cur.fetchone()
    return dict(row) if row else None


__all__ = ["accept_occurrence_start", "transaction_time"]
