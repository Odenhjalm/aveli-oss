from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row

from ..services.special_offer_key_art_storage_service import SpecialOfferKeyArtStorageWrite


async def insert_key_art_generation_requested(
    conn: Any,
    *,
    generation_id: UUID | str,
    special_offer_id: UUID | str,
    source_art_profile: str,
    source_art_input_hash: str,
    prompt_template_version: str,
    prompt_template_hash: str,
    provider_name: str,
    provider_model: str,
    provider_model_version: str | None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.special_offer_key_art_generations (
            id,
            special_offer_id,
            source_art_profile,
            source_art_input_hash,
            prompt_template_version,
            prompt_template_hash,
            provider_name,
            provider_model,
            provider_model_version,
            generation_status,
            metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            'requested',
            %s::jsonb
        )
        returning *
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(generation_id),
                str(special_offer_id),
                source_art_profile,
                source_art_input_hash,
                prompt_template_version,
                prompt_template_hash,
                provider_name,
                provider_model,
                provider_model_version,
                json.dumps(metadata or {}, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_key_art_generation_missing_row")
    return dict(row)


async def mark_key_art_generation_generated(
    conn: Any,
    *,
    generation_id: UUID | str,
    provider_generation_id: str,
    source_media_asset_id: UUID | str,
    source_media_content_hash: str,
) -> dict[str, Any]:
    query = """
        update app.special_offer_key_art_generations
           set generation_status = 'generated',
               completed_at = now(),
               provider_generation_id = %s,
               source_media_asset_id = %s::uuid,
               source_media_content_hash = %s
         where id = %s::uuid
           and generation_status = 'requested'
        returning *
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_generation_id,
                str(source_media_asset_id),
                source_media_content_hash,
                str(generation_id),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_key_art_generation_transition_failed")
    return dict(row)


async def mark_key_art_generation_failed(
    conn: Any,
    *,
    generation_id: UUID | str,
    provider_generation_id: str | None = None,
) -> dict[str, Any]:
    query = """
        update app.special_offer_key_art_generations
           set generation_status = 'failed',
               completed_at = now(),
               provider_generation_id = coalesce(%s, provider_generation_id)
         where id = %s::uuid
           and generation_status = 'requested'
        returning *
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (provider_generation_id, str(generation_id)))
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_key_art_generation_transition_failed")
    return dict(row)


async def insert_key_art_source_media_asset(
    conn: Any,
    *,
    storage_write: SpecialOfferKeyArtStorageWrite,
) -> dict[str, Any]:
    query = """
        insert into app.media_assets (
            id,
            media_type,
            purpose,
            original_object_path,
            ingest_format,
            state,
            file_size,
            content_hash,
            content_hash_algorithm,
            content_identity_computed_at
        )
        values (
            %s::uuid,
            'image'::app.media_type,
            'special_offer_key_art_source'::app.media_purpose,
            %s,
            'jpg',
            'pending_upload'::app.media_state,
            %s,
            %s,
            'sha256',
            now()
        )
        returning
            id,
            media_type::text as media_type,
            purpose::text as purpose,
            original_object_path,
            ingest_format,
            playback_object_path,
            playback_format,
            state::text as state,
            file_size,
            content_hash,
            content_hash_algorithm
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(storage_write.media_asset_id),
                storage_write.original_object_path,
                storage_write.size_bytes,
                storage_write.content_hash,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_key_art_media_missing_row")
    return dict(row)


async def insert_key_art_moderation_event(
    conn: Any,
    *,
    generation_id: UUID | str,
    moderation_status: str,
    moderation_reason_code: str | None = None,
    moderation_provider: str | None = None,
    moderation_provider_version: str | None = None,
    moderation_payload_hash: str | None = None,
    actor_subject_id: UUID | str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.special_offer_key_art_moderation_events (
            generation_id,
            moderation_status,
            moderation_reason_code,
            moderation_provider,
            moderation_provider_version,
            moderation_payload_hash,
            actor_subject_id,
            metadata
        )
        values (
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::uuid,
            %s::jsonb
        )
        returning *
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(generation_id),
                moderation_status,
                moderation_reason_code,
                moderation_provider,
                moderation_provider_version,
                moderation_payload_hash,
                str(actor_subject_id) if actor_subject_id is not None else None,
                json.dumps(metadata or {}, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_key_art_moderation_missing_row")
    return dict(row)


async def insert_key_art_binding_event(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    generation_id: UUID | str,
    binding_status: str,
    actor_subject_id: UUID | str | None = None,
    reason_code: str | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.special_offer_key_art_binding_events (
            special_offer_id,
            generation_id,
            binding_status,
            actor_subject_id,
            reason_code,
            request_id,
            metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s::uuid,
            %s,
            %s,
            %s::jsonb
        )
        returning *
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(special_offer_id),
                str(generation_id),
                binding_status,
                str(actor_subject_id) if actor_subject_id is not None else None,
                reason_code,
                request_id,
                json.dumps(metadata or {}, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_key_art_binding_missing_row")
    return dict(row)


async def get_key_art_status(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any]:
    query = """
        with latest_generation as (
          select distinct on (g.special_offer_id)
              g.id,
              g.special_offer_id,
              g.source_art_profile,
              g.source_art_input_hash,
              g.prompt_template_version,
              g.prompt_template_hash,
              g.provider_name,
              g.provider_model,
              g.provider_model_version,
              g.provider_generation_id,
              g.source_media_asset_id,
              g.source_media_content_hash,
              g.generation_status,
              g.created_at,
              g.completed_at
          from app.special_offer_key_art_generations as g
          where g.special_offer_id = %s::uuid
          order by g.special_offer_id, g.created_at desc, g.id desc
        ),
        latest_moderation as (
          select distinct on (me.generation_id)
              me.generation_id,
              me.moderation_status,
              me.moderation_reason_code,
              me.occurred_at as moderated_at
          from app.special_offer_key_art_moderation_events as me
          join latest_generation as lg
            on lg.id = me.generation_id
          order by me.generation_id, me.event_sequence desc
        )
        select
            %s::uuid as special_offer_id,
            lg.id as generation_id,
            lg.source_art_profile,
            lg.source_art_input_hash,
            lg.prompt_template_version,
            lg.prompt_template_hash,
            lg.provider_name,
            lg.provider_model,
            lg.provider_model_version,
            lg.provider_generation_id,
            lg.source_media_asset_id,
            lg.source_media_content_hash,
            lg.generation_status,
            lg.created_at,
            lg.completed_at,
            lm.moderation_status,
            lm.moderation_reason_code,
            lm.moderated_at,
            cb.generation_id as active_source_art_generation_id,
            cb.source_art_profile as active_source_art_profile,
            cb.source_art_input_hash as active_source_art_input_hash
        from (select %s::uuid as special_offer_id) as anchor
        left join latest_generation as lg
          on lg.special_offer_id = anchor.special_offer_id
        left join latest_moderation as lm
          on lm.generation_id = lg.id
        left join app.special_offer_key_art_current_binding as cb
          on cb.special_offer_id = anchor.special_offer_id
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (str(special_offer_id), str(special_offer_id), str(special_offer_id)),
        )
        row = await cur.fetchone()
    return dict(row or {"special_offer_id": str(special_offer_id)})


async def get_current_key_art_binding(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any] | None:
    query = """
        select
            cb.special_offer_id,
            cb.generation_id,
            cb.source_art_profile,
            cb.source_art_input_hash,
            cb.prompt_template_version,
            cb.prompt_template_hash,
            cb.provider_name,
            cb.provider_model,
            cb.provider_model_version,
            cb.provider_generation_id,
            cb.source_media_asset_id,
            cb.source_media_content_hash,
            cb.source_media_playback_object_path,
            cb.source_media_playback_format,
            cb.moderation_status,
            cb.bound_at,
            cb.moderated_at
        from app.special_offer_key_art_current_binding as cb
        where cb.special_offer_id = %s::uuid
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_selected_key_art_evidence(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any]:

    query = """
        with latest_binding as (
          select distinct on (binding.special_offer_id)
              binding.special_offer_id,
              binding.id as binding_event_id,
              binding.generation_id,
              binding.binding_status,
              binding.event_sequence as binding_event_sequence,
              binding.occurred_at as bound_at
          from app.special_offer_key_art_binding_events as binding
          where binding.special_offer_id = %s::uuid
          order by binding.special_offer_id, binding.event_sequence desc
        ),
        selected_generation as (
          select generation.*
          from app.special_offer_key_art_generations as generation
          join latest_binding as binding
            on binding.generation_id = generation.id
        ),
        latest_moderation as (
          select distinct on (moderation.generation_id)
              moderation.id as moderation_event_id,
              moderation.generation_id,
              moderation.moderation_status,
              moderation.moderation_reason_code,
              moderation.event_sequence as moderation_event_sequence,
              moderation.occurred_at as moderated_at
          from app.special_offer_key_art_moderation_events as moderation
          join selected_generation as generation
            on generation.id = moderation.generation_id
          order by moderation.generation_id, moderation.event_sequence desc
        )
        select
            anchor.special_offer_id,
            binding.binding_event_id,
            binding.binding_status,
            binding.binding_event_sequence,
            binding.bound_at,
            generation.id as generation_id,
            generation.special_offer_id as generation_special_offer_id,
            generation.generation_status,
            generation.source_art_profile,
            generation.source_art_input_hash,
            generation.provider_name,
            generation.provider_model,
            generation.provider_model_version,
            generation.provider_generation_id,
            generation.source_media_asset_id,
            generation.source_media_content_hash,
            moderation.moderation_event_id,
            moderation.moderation_status,
            moderation.moderation_reason_code,
            moderation.moderation_event_sequence,
            moderation.moderated_at,
            media.media_type::text as media_type,
            media.purpose::text as media_purpose,
            media.state::text as media_state,
            media.original_object_path,
            media.playback_object_path,
            media.playback_format,
            media.content_hash as media_content_hash,
            media.content_hash_algorithm
        from (select %s::uuid as special_offer_id) as anchor
        left join latest_binding as binding
          on binding.special_offer_id = anchor.special_offer_id
        left join selected_generation as generation
          on generation.id = binding.generation_id
        left join latest_moderation as moderation
          on moderation.generation_id = generation.id
        left join app.media_assets as media
          on media.id = generation.source_media_asset_id
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id), str(special_offer_id)))
        row = await cur.fetchone()
    return dict(row or {"special_offer_id": str(special_offer_id)})


__all__ = [
    "get_current_key_art_binding",
    "get_key_art_status",
    "get_selected_key_art_evidence",
    "insert_key_art_binding_event",
    "insert_key_art_generation_requested",
    "insert_key_art_moderation_event",
    "insert_key_art_source_media_asset",
    "mark_key_art_generation_failed",
    "mark_key_art_generation_generated",
]
