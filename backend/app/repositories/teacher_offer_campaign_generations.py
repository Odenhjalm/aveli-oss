"""Persistence boundary for campaign generation request/call/item lineage."""

from __future__ import annotations

from typing import Any, Mapping

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


_GENERATION_EXECUTION_LOCK_SEED = 917_583_261


async def get_by_request_id(
    conn: Any, *, campaign_id: str, request_id: str
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select *
              from app.teacher_offer_campaign_content_generations
             where campaign_id = %s::uuid and request_id = %s
             limit 1
            """,
            (campaign_id, request_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_generation(
    conn, *, generation_id: str, for_update: bool = False
) -> dict[str, Any] | None:
    suffix = " for update" if for_update else ""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select * from app.teacher_offer_campaign_content_generations "
            "where id = %s::uuid" + suffix,
            (generation_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_generation(
    conn: Any,
    *,
    generation_id: str,
    campaign_id: str,
    request_id: str,
    actor_subject_id: str,
    input_payload: Mapping[str, Any],
    input_hash: str,
    input_schema_version: str,
    schedule_revision: int,
    schedule_hash: str,
    package_description_source_kind: str,
    package_description_generation_id: str | None,
    package_description_input_hash: str | None,
    package_description_text_hash: str,
    package_description_text_snapshot: str,
    package_description_binding_event_id: str | None,
    package_description_moderation_event_id: str | None,
    direct_product_description_moderation_event_id: str | None,
    metadata: Mapping[str, Any],
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            insert into app.teacher_offer_campaign_content_generations (
              id, campaign_id, request_id, actor_subject_id,
              input_payload, input_hash, input_schema_version,
              schedule_revision, schedule_hash,
              package_description_source_kind,
              package_description_generation_id,
              package_description_input_hash, package_description_text_hash,
              package_description_text_snapshot,
              package_description_binding_event_id,
              package_description_moderation_event_id,
              direct_product_description_moderation_event_id,
              metadata
            ) values (
              %s::uuid, %s::uuid, %s, %s::uuid,
              %s::jsonb, %s, %s, %s, %s,
              %s, %s::uuid, %s, %s,
              %s, %s::uuid, %s::uuid, %s::uuid,
              %s::jsonb
            )
            on conflict (campaign_id, request_id) do nothing
            returning *
            """,
            (
                generation_id,
                campaign_id,
                request_id,
                actor_subject_id,
                Jsonb(dict(input_payload)),
                input_hash,
                input_schema_version,
                schedule_revision,
                schedule_hash,
                package_description_source_kind,
                package_description_generation_id,
                package_description_input_hash,
                package_description_text_hash,
                package_description_text_snapshot,
                package_description_binding_event_id,
                package_description_moderation_event_id,
                direct_product_description_moderation_event_id,
                Jsonb(dict(metadata)),
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def claim_next_generation(conn: Any) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            with candidate as (
              select id
                from app.teacher_offer_campaign_content_generations
               where request_status = 'accepted'
               order by accepted_at asc, id asc
               for update skip locked
               limit 1
            )
            update app.teacher_offer_campaign_content_generations as generation
               set request_status = 'running',
                   started_at = clock_timestamp(),
                   updated_at = clock_timestamp()
              from candidate
             where generation.id = candidate.id
            returning generation.*
            """
        )
        row = await cur.fetchone()
        if row is not None:
            await cur.execute(
                "select pg_advisory_lock(hashtextextended(%s, %s))",
                (str(row["id"]), _GENERATION_EXECUTION_LOCK_SEED),
            )
    return dict(row) if row else None


async def claim_interrupted_generation(conn: Any) -> dict[str, Any] | None:
    """Claim a running request only when no live worker owns its session lock."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select *
              from app.teacher_offer_campaign_content_generations
             where request_status = 'running'
             order by started_at asc, id asc
             for update skip locked
             limit 25
            """
        )
        for row in await cur.fetchall():
            await cur.execute(
                "select pg_try_advisory_lock(hashtextextended(%s, %s)) as acquired",
                (str(row["id"]), _GENERATION_EXECUTION_LOCK_SEED),
            )
            lock_row = await cur.fetchone()
            if lock_row is not None and lock_row["acquired"] is True:
                return dict(row)
    return None


async def release_generation_execution(conn: Any, *, generation_id: str) -> None:
    await conn.rollback()
    async with conn.cursor() as cur:
        await cur.execute(
            "select pg_advisory_unlock(hashtextextended(%s, %s))",
            (generation_id, _GENERATION_EXECUTION_LOCK_SEED),
        )
        row = await cur.fetchone()
    await conn.commit()
    if row is None or row[0] is not True:
        raise RuntimeError("campaign generation execution lock was not held")


async def update_generation_terminal(
    conn: Any,
    *,
    generation_id: str,
    status: str,
    metadata: Mapping[str, Any],
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_content_generations
               set request_status = %s,
                   completed_at = clock_timestamp(),
                   metadata = %s::jsonb,
                   updated_at = clock_timestamp()
             where id = %s::uuid and request_status = 'running'
            returning *
            """,
            (status, Jsonb(dict(metadata)), generation_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_call(
    conn: Any,
    *,
    call_id: str,
    generation_id: str,
    call_ordinal: int,
    assigned_occurrence_set_hash: str,
    prompt_template_version: str,
    prompt_template_hash: str,
    provider_name: str,
    provider_model: str,
    provider_model_version: str | None,
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            insert into app.teacher_offer_campaign_content_generation_calls (
              id, generation_id, call_ordinal, assigned_occurrence_set_hash,
              prompt_template_version, prompt_template_hash,
              provider_name, provider_model, provider_model_version, metadata
            ) values (
              %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s::jsonb
            )
            returning *
            """,
            (
                call_id,
                generation_id,
                call_ordinal,
                assigned_occurrence_set_hash,
                prompt_template_version,
                prompt_template_hash,
                provider_name,
                provider_model,
                provider_model_version,
                Jsonb(dict(metadata)),
            ),
        )
        row = await cur.fetchone()
    return dict(row)


async def mark_call_running(conn: Any, *, call_id: str) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_content_generation_calls
               set call_status = 'running', updated_at = clock_timestamp()
             where id = %s::uuid and call_status = 'accepted'
            """,
            (call_id,),
        )
        return cur.rowcount == 1


async def complete_call(
    conn: Any,
    *,
    call_id: str,
    provider_generation_id: str | None,
    metadata: Mapping[str, Any],
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_content_generation_calls
               set call_status = 'completed',
                   provider_generation_id = %s,
                   generated_at = clock_timestamp(),
                   completed_at = clock_timestamp(),
                   metadata = %s::jsonb,
                   updated_at = clock_timestamp()
             where id = %s::uuid and call_status = 'running'
            """,
            (provider_generation_id, Jsonb(dict(metadata)), call_id),
        )
        return cur.rowcount == 1


async def fail_call(
    conn: Any,
    *,
    call_id: str,
    reason: str,
    metadata: Mapping[str, Any],
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_content_generation_calls
               set call_status = 'failed', failure_reason = %s,
                   completed_at = clock_timestamp(), metadata = %s::jsonb,
                   updated_at = clock_timestamp()
             where id = %s::uuid and call_status in ('accepted', 'running')
            """,
            (reason, Jsonb(dict(metadata)), call_id),
        )
        return cur.rowcount == 1


async def insert_item(conn: Any, *, values: Mapping[str, Any]) -> dict[str, Any]:
    columns = (
        "id",
        "generation_id",
        "call_id",
        "campaign_id",
        "occurrence_id",
        "captured_content_revision",
        "captured_content_hash",
        "result_status",
        "result_reason",
        "normalized_content_hash",
        "subject_hash",
        "heading_hash",
        "body_hash",
        "closing_hash",
        "cta_label_hash",
        "validation_status",
        "validation_reason",
        "moderation_status",
        "moderation_reason",
        "persisted_content_revision",
        "parent_generation_item_id",
    )
    params = tuple(values.get(column) for column in columns)
    casts = ("::uuid", "::uuid", "::uuid", "::uuid", "::uuid") + ("",) * 16
    placeholders = ", ".join(
        f"%s{cast}" for cast in casts
    )
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "insert into app.teacher_offer_campaign_content_generation_items ("
            + ", ".join(columns)
            + ") values ("
            + placeholders
            + ") returning *",
            params,
        )
        row = await cur.fetchone()
    return dict(row)


async def list_items(conn: Any, *, generation_id: str) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select item.*, occurrence.ordinal
              from app.teacher_offer_campaign_content_generation_items as item
              join app.teacher_offer_campaign_occurrences as occurrence
                on occurrence.id = item.occurrence_id
             where item.generation_id = %s::uuid
             order by occurrence.ordinal asc, item.id asc
            """,
            (generation_id,),
        )
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_calls(conn: Any, *, generation_id: str) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select *
              from app.teacher_offer_campaign_content_generation_calls
             where generation_id = %s::uuid
             order by call_ordinal asc, id asc
            """,
            (generation_id,),
        )
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


__all__ = [
    "claim_next_generation",
    "claim_interrupted_generation",
    "complete_call",
    "fail_call",
    "get_by_request_id",
    "get_generation",
    "insert_call",
    "insert_generation",
    "insert_item",
    "list_items",
    "list_calls",
    "mark_call_running",
    "release_generation_execution",
    "update_generation_terminal",
]
