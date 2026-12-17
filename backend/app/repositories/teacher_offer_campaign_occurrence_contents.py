"""Persistence boundary for occurrence-owned Teacher Offer Campaign letters."""

from __future__ import annotations

from typing import Any, Mapping

from psycopg.rows import dict_row

from .teacher_offer_campaigns import COMPOSITION_VERSION


_PROJECTION_COLUMNS = """
    o.id::text as occurrence_id,
    o.campaign_id::text as campaign_id,
    o.ordinal,
    o.stockholm_local_date,
    o.stockholm_local_time,
    o.timezone,
    o.due_at,
    o.send_until_at,
    o.lifecycle_status as occurrence_status,
    cc.letter_subject,
    cc.letter_heading,
    cc.letter_body,
    cc.letter_paragraph_secondary,
    cc.letter_cta_label,
    cc.content_revision,
    cc.content_hash,
    cc.content_updated_at,
    cc.preview_sent_at,
    cc.preview_content_revision,
    cc.preview_composition_version,
    cc.provenance,
    cc.current_generation_item_id::text as current_generation_item_id,
    cc.seeded_from_legacy_content_hash,
    cc.created_at as content_created_at,
    cc.updated_at as content_updated_row_at
"""


async def create_missing_contents(conn: Any, *, campaign_id: str) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            insert into app.teacher_offer_campaign_occurrence_contents (
                occurrence_id,
                campaign_id
            )
            select o.id, o.campaign_id
              from app.teacher_offer_campaign_occurrences as o
             where o.campaign_id = %s::uuid
               and o.draft_removed_at is null
            on conflict (occurrence_id) do nothing
            """,
            (campaign_id,),
        )


async def list_contents(
    conn: Any,
    *,
    campaign_id: str,
    for_update: bool = False,
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_PROJECTION_COLUMNS}
              from app.teacher_offer_campaign_occurrences as o
              join app.teacher_offer_campaign_occurrence_contents as cc
                on cc.occurrence_id = o.id
               and cc.campaign_id = o.campaign_id
             where o.campaign_id = %s::uuid
               and o.draft_removed_at is null
             order by o.ordinal, o.id
             {"for update of cc" if for_update else ""}
            """,
            (campaign_id,),
        )
        return [dict(row) for row in await cur.fetchall()]


async def get_content(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    for_update: bool = False,
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_PROJECTION_COLUMNS}
              from app.teacher_offer_campaign_occurrences as o
              join app.teacher_offer_campaign_occurrence_contents as cc
                on cc.occurrence_id = o.id
               and cc.campaign_id = o.campaign_id
             where o.campaign_id = %(campaign_id)s::uuid
               and o.id = %(occurrence_id)s::uuid
               and o.draft_removed_at is null
             {"for update of cc" if for_update else ""}
            """,
            {"campaign_id": campaign_id, "occurrence_id": occurrence_id},
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def seed_legacy_content(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    letter: Mapping[str, str],
    content_hash: str,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrence_contents
               set letter_subject = %(subject)s,
                   letter_heading = %(heading)s,
                   letter_body = %(body)s,
                   letter_paragraph_secondary = %(paragraph_secondary)s,
                   letter_cta_label = %(cta_label)s,
                   content_revision = 1,
                   content_hash = %(content_hash)s,
                   content_updated_at = clock_timestamp(),
                   provenance = 'manual',
                   seeded_from_legacy_content_hash = %(content_hash)s
             where campaign_id = %(campaign_id)s::uuid
               and occurrence_id = %(occurrence_id)s::uuid
               and content_revision = 0
               and content_hash is null
            """,
            {
                **letter,
                "campaign_id": campaign_id,
                "occurrence_id": occurrence_id,
                "content_hash": content_hash,
            },
        )
        return int(cur.rowcount or 0) == 1


async def promote_campaign_source(
    conn: Any,
    *,
    campaign_id: str,
    expected_schedule_revision: int,
    expected_schedule_hash: str,
    seed_occurrence_id: str,
    legacy_content_hash: str,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaigns
               set content_source_kind = 'occurrence',
                   legacy_content_promoted_at = clock_timestamp(),
                   legacy_seed_occurrence_id = %(seed_occurrence_id)s::uuid,
                   legacy_seed_content_hash = %(legacy_content_hash)s
             where id = %(campaign_id)s::uuid
               and lifecycle_status = 'draft'
               and content_source_kind = 'legacy_campaign'
               and occurrence_schedule_revision = %(expected_schedule_revision)s
               and occurrence_schedule_hash = %(expected_schedule_hash)s
               and legacy_content_promoted_at is null
            """,
            {
                "campaign_id": campaign_id,
                "expected_schedule_revision": expected_schedule_revision,
                "expected_schedule_hash": expected_schedule_hash,
                "seed_occurrence_id": seed_occurrence_id,
                "legacy_content_hash": legacy_content_hash,
            },
        )
        return int(cur.rowcount or 0) == 1


async def update_content_cas(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    expected_revision: int,
    expected_hash: str | None,
    letter: Mapping[str, str],
    next_hash: str,
    next_provenance: str,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrence_contents
               set letter_subject = %(subject)s,
                   letter_heading = %(heading)s,
                   letter_body = %(body)s,
                   letter_paragraph_secondary = %(paragraph_secondary)s,
                   letter_cta_label = %(cta_label)s,
                   content_revision = %(expected_revision)s + 1,
                   content_hash = %(next_hash)s,
                   content_updated_at = clock_timestamp(),
                   provenance = %(next_provenance)s
             where campaign_id = %(campaign_id)s::uuid
               and occurrence_id = %(occurrence_id)s::uuid
               and content_revision = %(expected_revision)s
               and content_hash is not distinct from %(expected_hash)s
            """,
            {
                **letter,
                "campaign_id": campaign_id,
                "occurrence_id": occurrence_id,
                "expected_revision": expected_revision,
                "expected_hash": expected_hash,
                "next_hash": next_hash,
                "next_provenance": next_provenance,
            },
        )
        return int(cur.rowcount or 0) == 1


async def write_generated_content_cas(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    expected_revision: int,
    expected_hash: str | None,
    expected_provenance: str | None,
    expected_generation_item_id: str | None,
    letter: Mapping[str, str],
    next_hash: str,
    generation_item_id: str,
) -> bool:
    """Bind validated provider text only to the exact captured draft row."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrence_contents as cc
               set letter_subject = %(subject)s,
                   letter_heading = %(heading)s,
                   letter_body = %(body)s,
                   letter_paragraph_secondary = %(paragraph_secondary)s,
                   letter_cta_label = %(cta_label)s,
                   content_revision = %(expected_revision)s + 1,
                   content_hash = %(next_hash)s,
                   content_updated_at = clock_timestamp(),
                   provenance = 'generated',
                   current_generation_item_id = %(generation_item_id)s::uuid
              from app.teacher_offer_campaigns as campaign
             where cc.campaign_id = %(campaign_id)s::uuid
               and cc.occurrence_id = %(occurrence_id)s::uuid
               and cc.content_revision = %(expected_revision)s
               and cc.content_hash is not distinct from %(expected_hash)s
               and cc.provenance is not distinct from %(expected_provenance)s
               and cc.current_generation_item_id is not distinct from
                   %(expected_generation_item_id)s::uuid
               and campaign.id = cc.campaign_id
               and campaign.lifecycle_status = 'draft'
               and campaign.content_source_kind = 'occurrence'
            """,
            {
                **letter,
                "campaign_id": campaign_id,
                "occurrence_id": occurrence_id,
                "expected_revision": expected_revision,
                "expected_hash": expected_hash,
                "expected_provenance": expected_provenance,
                "expected_generation_item_id": expected_generation_item_id,
                "next_hash": next_hash,
                "generation_item_id": generation_item_id,
            },
        )
        return int(cur.rowcount or 0) == 1


async def record_preview_success(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    expected_revision: int,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrence_contents as cc
               set preview_sent_at = clock_timestamp(),
                   preview_content_revision = %(expected_revision)s,
                   preview_composition_version = %(composition_version)s
              from app.teacher_offer_campaigns as c
             where cc.campaign_id = %(campaign_id)s::uuid
               and cc.occurrence_id = %(occurrence_id)s::uuid
               and cc.content_revision = %(expected_revision)s
               and c.id = cc.campaign_id
               and c.lifecycle_status = 'draft'
               and c.content_source_kind = 'occurrence'
            """,
            {
                "campaign_id": campaign_id,
                "occurrence_id": occurrence_id,
                "expected_revision": expected_revision,
                "composition_version": COMPOSITION_VERSION,
            },
        )
        return int(cur.rowcount or 0) == 1


__all__ = [
    "create_missing_contents",
    "get_content",
    "list_contents",
    "promote_campaign_source",
    "record_preview_success",
    "seed_legacy_content",
    "update_content_cas",
    "write_generated_content_cas",
]
