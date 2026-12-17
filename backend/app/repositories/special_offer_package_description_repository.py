from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row


async def insert_package_description_generation(
    conn: Any,
    *,
    generation_id: UUID | str,
    special_offer_id: UUID | str,
    description_profile: str,
    runtime_language: str,
    input_hash: str,
    input_payload: dict[str, Any],
    prompt_template_version: str,
    prompt_template_hash: str,
    provider_name: str,
    provider_model: str,
    provider_model_version: str | None,
    provider_generation_id: str,
    generated_text: str,
    generated_text_hash: str,
    parent_generation_id: UUID | str | None = None,
    created_by_subject_id: UUID | str | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.special_offer_package_description_generations (
            id,
            special_offer_id,
            description_profile,
            runtime_language,
            input_hash,
            input_payload,
            prompt_template_version,
            prompt_template_hash,
            provider_name,
            provider_model,
            provider_model_version,
            provider_generation_id,
            generated_text,
            generated_text_hash,
            parent_generation_id,
            created_by_subject_id,
            request_id,
            metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::uuid,
            %s::uuid,
            %s,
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
                description_profile,
                runtime_language,
                input_hash,
                json.dumps(input_payload, ensure_ascii=False, sort_keys=True),
                prompt_template_version,
                prompt_template_hash,
                provider_name,
                provider_model,
                provider_model_version,
                provider_generation_id,
                generated_text,
                generated_text_hash,
                str(parent_generation_id) if parent_generation_id is not None else None,
                (
                    str(created_by_subject_id)
                    if created_by_subject_id is not None
                    else None
                ),
                request_id,
                json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_package_description_generation_missing_row")
    return dict(row)


async def get_package_description_generation_by_request_id(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    request_id: str,
) -> dict[str, Any] | None:
    query = """
        with latest_moderation as (
          select distinct on (me.generation_id)
            me.generation_id,
            me.moderation_status,
            me.moderation_reason_code
          from app.special_offer_package_description_moderation_events as me
          order by me.generation_id, me.event_sequence desc
        ),
        latest_binding as (
          select distinct on (be.special_offer_id)
            be.special_offer_id,
            be.generation_id,
            be.binding_status
          from app.special_offer_package_description_binding_events as be
          order by be.special_offer_id, be.event_sequence desc
        )
        select
          g.*,
          lm.moderation_status,
          lm.moderation_reason_code,
          (
            lb.generation_id = g.id
            and lb.binding_status = 'bound'
            and lm.moderation_status = 'approved'
          ) as current_binding_applied
        from app.special_offer_package_description_generations as g
        left join latest_moderation as lm
          on lm.generation_id = g.id
        left join latest_binding as lb
          on lb.special_offer_id = g.special_offer_id
        where g.special_offer_id = %s::uuid
          and g.request_id = %s
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id), request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_package_description_moderation_event(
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
        insert into app.special_offer_package_description_moderation_events (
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
                json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_package_description_moderation_missing_row")
    return dict(row)


async def insert_package_description_binding_event(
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
        insert into app.special_offer_package_description_binding_events (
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
                json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_package_description_binding_missing_row")
    return dict(row)


async def get_current_package_description_binding(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any] | None:
    query = """
        select
            cb.special_offer_id,
            cb.generation_id,
            cb.description_profile,
            cb.runtime_language,
            cb.input_hash,
            cb.prompt_template_version,
            cb.prompt_template_hash,
            cb.provider_name,
            cb.provider_model,
            cb.provider_model_version,
            cb.provider_generation_id,
            cb.generated_text,
            cb.generated_text_hash,
            cb.moderation_status,
            cb.binding_event_sequence,
            cb.moderation_event_sequence,
            cb.bound_at,
            cb.moderated_at
        from app.special_offer_package_description_current_binding as cb
        where cb.special_offer_id = %s::uuid
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_selected_package_description_evidence(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any] | None:

    query = """
        with latest_binding as (
          select
            binding.id as binding_event_id,
            binding.special_offer_id,
            binding.generation_id,
            binding.binding_status,
            binding.event_sequence as binding_event_sequence,
            binding.occurred_at as bound_at
          from app.special_offer_package_description_binding_events as binding
          where binding.special_offer_id = %s::uuid
          order by binding.event_sequence desc
          limit 1
        )
        select
          binding.binding_event_id,
          binding.special_offer_id,
          binding.generation_id,
          binding.binding_status,
          binding.binding_event_sequence,
          binding.bound_at,
          generation.special_offer_id as generation_special_offer_id,
          generation.description_profile,
          generation.runtime_language,
          generation.input_hash,
          offer.terms_version,
          offer.education_duration_months,
          offer.included_membership_months,
          generation.provider_name,
          generation.provider_model,
          generation.provider_model_version,
          generation.provider_generation_id,
          generation.generated_text,
          generation.generated_text_hash,
          moderation.id as moderation_event_id,
          moderation.event_sequence as moderation_event_sequence,
          moderation.moderation_status,
          moderation.moderation_reason_code,
          moderation.occurred_at as moderated_at
        from latest_binding as binding
        join app.special_offers as offer on offer.id = binding.special_offer_id
        left join app.special_offer_package_description_generations as generation
          on generation.id = binding.generation_id
        left join lateral (
          select event.*
          from app.special_offer_package_description_moderation_events as event
          where event.generation_id = binding.generation_id
          order by event.event_sequence desc
          limit 1
        ) as moderation on true
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_direct_product_description_evidence(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any] | None:
    """Return current direct text plus its newest exact-hash moderation act."""

    query = """
        select
          offer.id as special_offer_id,
          offer.product_description,
          offer.terms_version,
          offer.education_duration_months,
          offer.included_membership_months,
          moderation.id as moderation_event_id,
          moderation.normalized_text,
          moderation.normalized_text_hash,
          moderation.normalization_version,
          moderation.moderation_policy_version,
          moderation.moderation_status,
          moderation.moderation_reason_code,
          moderation.moderation_provider,
          moderation.moderation_provider_version,
          moderation.moderation_payload_hash,
          moderation.actor_subject_id,
          moderation.event_sequence as moderation_event_sequence,
          moderation.occurred_at as moderated_at
        from app.special_offers as offer
        left join lateral (
          select event.*
          from app.special_offer_direct_product_description_moderation_events as event
          where event.special_offer_id = offer.id
            and event.normalized_text_hash = encode(
              sha256(convert_to(offer.product_description, 'UTF8')),
              'hex'
            )
          order by event.event_sequence desc
          limit 1
        ) as moderation on true
        where offer.id = %s::uuid
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_direct_product_description_moderation_event(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    normalized_text: str,
    normalized_text_hash: str,
    normalization_version: str,
    moderation_policy_version: str,
    moderation_status: str,
    moderation_reason_code: str | None,
    moderation_provider: str | None,
    moderation_provider_version: str | None,
    moderation_payload_hash: str | None,
    actor_subject_id: UUID | str,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.special_offer_direct_product_description_moderation_events (
          special_offer_id,
          normalized_text,
          normalized_text_hash,
          normalization_version,
          moderation_policy_version,
          moderation_status,
          moderation_reason_code,
          moderation_provider,
          moderation_provider_version,
          moderation_payload_hash,
          actor_subject_id,
          request_id,
          metadata
        )
        values (
          %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s,
          %s::uuid, %s, %s::jsonb
        )
        returning *
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(special_offer_id),
                normalized_text,
                normalized_text_hash,
                normalization_version,
                moderation_policy_version,
                moderation_status,
                moderation_reason_code,
                moderation_provider,
                moderation_provider_version,
                moderation_payload_hash,
                str(actor_subject_id),
                request_id,
                json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_direct_description_moderation_missing_row")
    return dict(row)


__all__ = [
    "get_direct_product_description_evidence",
    "get_current_package_description_binding",
    "get_selected_package_description_evidence",
    "insert_direct_product_description_moderation_event",
    "insert_package_description_binding_event",
    "insert_package_description_generation",
    "insert_package_description_moderation_event",
]
