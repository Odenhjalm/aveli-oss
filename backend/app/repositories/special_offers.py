from __future__ import annotations

import json
from typing import Any, Sequence
from uuid import UUID

from psycopg.rows import dict_row

# Reuse the service's visibility rule here to keep queries consistent.
from ..services.family_offer_display_resolution import (
    DISPLAYED_FAMILY_OFFER_LATERAL_SQL,
)

# Apply the domain rule for package course ordering at the write boundary.
from ..services.special_offer_course_order import canonical_course_order


SpecialOfferRow = dict[str, Any]
SpecialOfferCourseRow = dict[str, Any]
SpecialOfferPackageLessonRow = dict[str, Any]
SpecialOfferPackageStructureRow = dict[str, Any]
SpecialOfferPackageStructureSummary = dict[str, int | None]
SpecialOfferAggregate = dict[str, Any]

_SPECIAL_OFFER_COLUMNS = """
    so.id,
    so.teacher_id,
    so.price_amount_cents,
    so.price_currency,
    so.product_title,
    so.product_description,
    so.product_tagline,
    so.state_hash,
    so.prepared_state_hash,
    so.prepared_at,
    so.prepared_commerce_terms_hash,
    so.commerce_prepared_at,
    so.stripe_product_id,
    so.active_stripe_price_id,
    so.sellable,
    so.lifecycle_status,
    so.offer_class,
    so.course_group_id,
    so.generation_ordinal,
    so.terms_version,
    so.education_duration_months,
    so.included_membership_months,
    so.created_at,
    so.updated_at
"""

_SPECIAL_OFFER_COURSE_COLUMNS = """
    soc.special_offer_id,
    soc.course_id,
    soc.position
"""


async def create_special_offer(
    conn: Any,
    teacher_id: UUID | str,
    price_amount_cents: int,
    price_currency: str = "sek",
    product_title: str | None = None,
    product_description: str | None = None,
    product_tagline: str | None = None,
    education_duration_months: int | None = None,
) -> SpecialOfferRow:
    query = f"""
        INSERT INTO app.special_offers AS so (
            teacher_id,
            price_amount_cents,
            price_currency,
            product_title,
            product_description,
            product_tagline,
            lifecycle_status,
            terms_version,
            education_duration_months,
            included_membership_months
        )
        VALUES (%s::uuid, %s, %s, %s, %s, %s, 'draft', %s, %s, %s)
        RETURNING {_SPECIAL_OFFER_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(teacher_id),
                price_amount_cents,
                price_currency,
                product_title,
                product_description,
                product_tagline,
                'education_package_v3' if education_duration_months is not None else None,
                education_duration_months,
                education_duration_months,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_create_missing_row")
    return dict(row)


async def update_special_offer_education_terms(conn: Any, *, special_offer_id: str,
                                               education_duration_months: int) -> bool:
    """Only an unaccepted draft may change duration; clear prepared commerce."""
    async with conn.cursor() as cur:
        await cur.execute("""
            update app.special_offers set terms_version='education_package_v3',
                education_duration_months=%s,included_membership_months=%s,
                prepared_commerce_terms_hash=null,commerce_prepared_at=null,
                active_stripe_price_id=null,sellable=false,updated_at=now()
            where id=%s::uuid and lifecycle_status='draft'
              and not exists (select 1 from app.education_package_order_terms t where t.special_offer_id=app.special_offers.id)
            returning id
        """,(education_duration_months,education_duration_months,special_offer_id))
        return await cur.fetchone() is not None


async def list_course_family_positions(
    conn: Any,
    course_ids: Sequence[UUID | str],
) -> list[dict[str, Any]]:
    """`id`, `course_group_id` and `group_position` for a set of courses.

    The facts `canonical_course_order` needs and nothing more; an id with no
    row is simply absent, and the caller treats it as a family of its own.
    """
    ids = [str(course_id).strip() for course_id in course_ids if str(course_id).strip()]
    if not ids:
        return []
    query = """
        SELECT c.id::text AS id,
               c.course_group_id::text AS course_group_id,
               c.group_position
          FROM app.courses AS c
         WHERE c.id = ANY(%s::uuid[])
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (ids,))
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def replace_special_offer_courses(
    conn: Any,
    special_offer_id: UUID | str,
    ordered_course_ids: Sequence[UUID | str],
) -> None:
    # Persist courses in family group_position order regardless of the incoming order.
    requested_course_ids = [str(course_id) for course_id in ordered_course_ids]
    family_positions = await list_course_family_positions(conn, requested_course_ids)
    canonical_course_ids = canonical_course_order(
        requested_course_ids,
        family_positions,
    )
    rows = [
        (
            str(special_offer_id),
            str(course_id),
            position,
        )
        for position, course_id in enumerate(canonical_course_ids, start=1)
    ]
    delete_query = """
        DELETE FROM app.special_offer_courses
         WHERE special_offer_id = %s::uuid
    """
    insert_query = """
        INSERT INTO app.special_offer_courses (
            special_offer_id,
            course_id,
            position
        )
        VALUES (%s::uuid, %s::uuid, %s)
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(delete_query, (str(special_offer_id),))
        if rows:
            await cur.executemany(insert_query, rows)


async def update_special_offer_price(
    conn: Any,
    special_offer_id: UUID | str,
    price_amount_cents: int,
    price_currency: str,
) -> SpecialOfferRow:
    query = f"""
        UPDATE app.special_offers AS so
           SET price_amount_cents = %s,
               price_currency = %s
         WHERE so.id = %s::uuid
        RETURNING {_SPECIAL_OFFER_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                price_amount_cents,
                price_currency,
                str(special_offer_id),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise LookupError("special_offer_not_found")
    return dict(row)


async def update_special_offer_product_surface(
    conn: Any,
    special_offer_id: UUID | str,
    *,
    product_title: str | None,
    product_description: str | None,
    product_tagline: str | None,
) -> SpecialOfferRow:
    query = f"""
        UPDATE app.special_offers AS so
           SET product_title = %s,
               product_description = %s,
               product_tagline = %s
         WHERE so.id = %s::uuid
        RETURNING {_SPECIAL_OFFER_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                product_title,
                product_description,
                product_tagline,
                str(special_offer_id),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise LookupError("special_offer_not_found")
    return dict(row)


async def get_special_offer_for_update(
    conn: Any,
    special_offer_id: UUID | str,
) -> SpecialOfferRow | None:
    query = f"""
        SELECT {_SPECIAL_OFFER_COLUMNS}
          FROM app.special_offers AS so
         WHERE so.id = %s::uuid
         FOR UPDATE
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_special_offer_lifecycle_state(
    conn: Any,
    special_offer_id: UUID | str,
    *,
    expected_previous_lifecycle_status: str,
    next_lifecycle_status: str,
    sellable: bool | None = None,
) -> SpecialOfferRow:
    assignments = ["lifecycle_status = %s"]
    params: list[Any] = [next_lifecycle_status]
    if sellable is not None:
        assignments.append("sellable = %s")
        params.append(bool(sellable))
    query = f"""
        UPDATE app.special_offers AS so
           SET {", ".join(assignments)}
         WHERE so.id = %s::uuid
           AND so.lifecycle_status = %s
        RETURNING {_SPECIAL_OFFER_COLUMNS}
    """
    params.extend((str(special_offer_id), expected_previous_lifecycle_status))
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        row = await cur.fetchone()
    if row is None:
        raise LookupError("special_offer_lifecycle_transition_conflict")
    return dict(row)


async def insert_special_offer_lifecycle_event(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    previous_lifecycle_status: str,
    next_lifecycle_status: str,
    actor_subject_id: UUID | str | None,
    reason_code: str | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = """
        INSERT INTO app.special_offer_lifecycle_events (
            special_offer_id,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            reason_code,
            request_id,
            metadata
        )
        VALUES (
            %s::uuid,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s::jsonb
        )
        RETURNING
            id,
            event_sequence,
            special_offer_id,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            reason_code,
            request_id,
            metadata,
            occurred_at,
            created_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(special_offer_id),
                previous_lifecycle_status,
                next_lifecycle_status,
                # Preserve a null actor when no human initiated the transition.
                None if actor_subject_id is None else str(actor_subject_id),
                reason_code,
                request_id,
                json.dumps(metadata or {}, sort_keys=True),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("special_offer_lifecycle_event_missing_row")
    return dict(row)


async def get_special_offer_with_courses(
    conn: Any,
    special_offer_id: UUID | str,
) -> SpecialOfferAggregate:
    offer_row = await _get_special_offer_row(conn, special_offer_id)
    if offer_row is None:
        raise LookupError("special_offer_not_found")

    offer_teacher_id = str(offer_row.get("teacher_id") or "").strip()
    if not offer_teacher_id:
        raise RuntimeError("special_offer_missing_teacher_id")

    courses_query = f"""
        SELECT {_SPECIAL_OFFER_COURSE_COLUMNS}
          FROM app.special_offer_courses AS soc
          JOIN app.courses AS c
            ON c.id = soc.course_id
           AND c.teacher_id = %s::uuid
         WHERE soc.special_offer_id = %s::uuid
         ORDER BY soc.position ASC, soc.course_id ASC
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(courses_query, (offer_teacher_id, str(special_offer_id)))
        course_rows = await cur.fetchall()

    aggregate = dict(offer_row)
    aggregate["courses"] = [dict(row) for row in (course_rows or [])]
    return aggregate


async def list_teacher_special_offer_ids(
    conn: Any,
    *,
    teacher_id: UUID | str,
    limit: int = 25,
) -> list[str]:
    capped_limit = max(1, min(int(limit or 25), 100))
    query = """
        SELECT so.id
          FROM app.special_offers AS so
         WHERE so.teacher_id = %s::uuid
           AND so.lifecycle_status <> 'archived'
           AND so.offer_class = 'teacher_authored'
         ORDER BY
           CASE
             WHEN so.lifecycle_status = 'active'
              AND so.sellable IS TRUE
              AND so.prepared_at IS NOT NULL
              AND so.prepared_state_hash = so.state_hash
             THEN 0
             WHEN so.lifecycle_status = 'active'
              AND so.sellable IS TRUE
             THEN 1
             ELSE 2
           END,
           so.updated_at DESC,
           so.id DESC
         LIMIT %s
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(teacher_id), capped_limit))
        rows = await cur.fetchall()
    return [str(row["id"]) for row in (rows or []) if row.get("id") is not None]


async def list_teacher_active_special_offers(
    conn: Any,
    *,
    teacher_id: UUID | str,
) -> list[dict[str, Any]]:
    """List the teacher's active offers for the studio link list."""
    query = """
        SELECT so.id, so.product_title
          FROM app.special_offers AS so
         WHERE so.teacher_id = %s::uuid
           AND so.lifecycle_status = 'active'
         ORDER BY
           CASE WHEN so.offer_class = 'teacher_authored' THEN 0 ELSE 1 END,
           so.product_title ASC NULLS LAST,
           so.id DESC
         LIMIT 100
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(teacher_id),))
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def get_special_offer_readiness(
    conn: Any,
    special_offer_id: UUID | str,
) -> SpecialOfferRow | None:
    query = """
        SELECT
            r.special_offer_id,
            r.teacher_id,
            r.price_amount_cents,
            r.price_currency,
            so.terms_version,
            so.education_duration_months,
            so.included_membership_months,
            r.product_title,
            r.product_description,
            r.product_tagline,
            r.state_hash,
            r.prepared_state_hash,
            r.prepared_at,
            r.stripe_product_id,
            r.active_stripe_price_id,
            r.sellable,
            r.lifecycle_status,
            r.active_output_id,
            r.active_media_asset_id,
            r.active_compositor_version,
            r.active_output_width,
            r.active_output_height,
            r.active_output_aspect_ratio,
            r.active_output_source_art_generation_id,
            r.active_source_art_generation_id,
            r.active_source_art_profile,
            r.active_source_art_input_hash,
            r.package_description_generation_id,
            r.package_description_input_hash,
            r.package_description_prompt_template_version,
            r.package_description_prompt_template_hash,
            r.package_description_generated_text_hash,
            r.package_description_runtime_language,
            r.image_current,
            r.checkout_ready,
            r.checkout_available,
            r.product_title_ready,
            r.product_description_ready,
            r.product_surface_ready_for_prepare,
            r.product_surface_ready_for_discovery,
            r.commerce_terms_hash,
            r.prepared_commerce_terms_hash,
            r.commerce_prepared_at,
            r.commerce_mapping_current,
            r.usable_selected_key_art,
            r.usable_image_source_kind,
            r.usable_image_media_asset_id,
            r.usable_image_content_hash,
            r.usable_image_playback_object_path,
            r.usable_customer_composite,
            r.package_description_source_kind,
            r.usable_package_description,
            r.usable_package_description_text,
            r.usable_package_description_hash,
            r.package_description_binding_event_id,
            r.package_description_moderation_event_id,
            r.direct_product_description_moderation_event_id,
            r.campaign_ready,
            r.discovery_ready,
            r.blocker_codes,
            r.advisory_codes,
            r.lifecycle_eligible,
            r.title_usable,
            r.usable_image,
            r.image_failure_reason,
            r.package_failure_reason,
            r.generation_context_stale,
            r.composite_current,
            r.composite_blocker,
            r.stripe_product_valid,
            r.active_price_valid,
            r.stored_sellable,
            r.primary_blocker,
            r.campaign_blocker_codes
          FROM app.special_offer_prepare_readiness_surface AS r
          JOIN app.special_offers AS so ON so.id=r.special_offer_id
         WHERE r.special_offer_id = %s::uuid
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_special_offer_discovery_candidates(
    conn: Any,
    *,
    limit: int = 25,
    teacher_id: UUID | str | None = None,
) -> list[SpecialOfferRow]:
    capped_limit = max(1, min(int(limit or 25), 100))
    clauses = ["r.lifecycle_status = 'active'"]
    params: list[Any] = []
    if teacher_id:
        clauses.append("r.teacher_id = %s::uuid")
        params.append(str(teacher_id))
    params.append(capped_limit)
    query = """
        SELECT
            r.special_offer_id,
            (SELECT so.terms_version FROM app.special_offers so WHERE so.id=r.special_offer_id) AS terms_version,
            (SELECT so.education_duration_months FROM app.special_offers so WHERE so.id=r.special_offer_id) AS education_duration_months,
            (SELECT so.included_membership_months FROM app.special_offers so WHERE so.id=r.special_offer_id) AS included_membership_months,
            (SELECT so.course_group_id FROM app.special_offers so WHERE so.id=r.special_offer_id) AS course_group_id,
            (SELECT so.generation_ordinal FROM app.special_offers so WHERE so.id=r.special_offer_id) AS generation_ordinal,
            r.teacher_id,
            r.price_amount_cents,
            r.price_currency,
            r.product_title,
            r.product_description,
            r.product_tagline,
            r.state_hash,
            r.prepared_state_hash,
            r.prepared_at,
            r.stripe_product_id,
            r.active_stripe_price_id,
            r.sellable,
            r.lifecycle_status,
            r.active_output_id,
            r.active_media_asset_id,
            r.active_compositor_version,
            r.active_output_width,
            r.active_output_height,
            r.active_output_aspect_ratio,
            r.active_output_source_art_generation_id,
            r.active_source_art_generation_id,
            r.active_source_art_profile,
            r.active_source_art_input_hash,
            r.package_description_generation_id,
            r.package_description_input_hash,
            r.package_description_prompt_template_version,
            r.package_description_prompt_template_hash,
            r.package_description_generated_text_hash,
            r.package_description_runtime_language,
            r.image_current,
            r.checkout_ready,
            r.checkout_available,
            r.product_title_ready,
            r.product_description_ready,
            r.product_surface_ready_for_prepare,
            r.product_surface_ready_for_discovery,
            r.usable_selected_key_art,
            r.usable_customer_composite,
            r.usable_package_description,
            r.usable_package_description_text,
            r.package_description_source_kind,
            r.commerce_mapping_current,
            r.composite_current,
            r.discovery_ready,
            r.primary_blocker,
            r.blocker_codes,
            r.advisory_codes,
            nullif(btrim(p.display_name), '') as teacher_display_name,
            ma.media_type as active_media_type,
            ma.purpose as active_media_purpose,
            ma.state as active_media_state,
            ma.playback_format as active_media_playback_format,
            ma.playback_object_path as active_media_playback_object_path,
            ma.content_hash as active_media_content_hash,
            vb.media_asset_id::text as current_video_media_asset_id,
            vb.playback_object_path as current_video_playback_object_path
          FROM app.special_offer_prepare_readiness_surface AS r

          -- Reuse the family's resolved offer. A purchasable teacher offer takes precedence over the static binding.
          JOIN app.premium_offer_family_bindings AS pofb
            ON pofb.binding_state = 'active'::app.premium_offer_family_binding_state
          CROSS JOIN LATERAL ({{DISPLAYED_SQL}}) AS displayed

          -- The catalog lists teacher offers only. Introductory offers use separate windows.
          JOIN app.special_offers AS so_class
            ON so_class.id = r.special_offer_id
           AND so_class.offer_class = 'teacher_authored'
          LEFT JOIN app.profiles AS p
            ON p.user_id = r.teacher_id
          LEFT JOIN app.media_assets AS ma
            ON ma.id = r.active_media_asset_id
          -- Fetch at most one current video per offer from the slot 0192 view.
          LEFT JOIN app.special_offer_video_current_binding AS vb
            ON vb.special_offer_id = r.special_offer_id
         WHERE {where_sql}
           -- Keep only the offer currently displayed for this family.
           AND displayed.special_offer_id = r.special_offer_id::text
         ORDER BY
            lower(coalesce(nullif(btrim(r.product_title), ''), r.special_offer_id::text)) ASC,
            r.special_offer_id ASC
         LIMIT %s
    """.format(where_sql=" AND ".join(clauses))
    # Insert the fragment after formatting so str.format leaves its braces intact.
    query = query.replace("{DISPLAYED_SQL}", DISPLAYED_FAMILY_OFFER_LATERAL_SQL)
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def get_special_offer_discovery_candidate(
    conn: Any,
    special_offer_id: UUID | str,
    *,
    teacher_id: UUID | str | None = None,
) -> SpecialOfferRow | None:
    clauses = ["r.special_offer_id = %s::uuid"]
    params: list[Any] = [str(special_offer_id)]
    if teacher_id:
        clauses.append("r.teacher_id = %s::uuid")
        params.append(str(teacher_id))
    query = """
        SELECT
            r.special_offer_id,
            (SELECT so.terms_version FROM app.special_offers so WHERE so.id=r.special_offer_id) AS terms_version,
            (SELECT so.education_duration_months FROM app.special_offers so WHERE so.id=r.special_offer_id) AS education_duration_months,
            (SELECT so.included_membership_months FROM app.special_offers so WHERE so.id=r.special_offer_id) AS included_membership_months,
            (SELECT so.course_group_id FROM app.special_offers so WHERE so.id=r.special_offer_id) AS course_group_id,
            (SELECT so.generation_ordinal FROM app.special_offers so WHERE so.id=r.special_offer_id) AS generation_ordinal,
            (SELECT so.offer_class FROM app.special_offers so WHERE so.id=r.special_offer_id) AS offer_class,
            r.teacher_id,
            r.price_amount_cents,
            r.price_currency,
            r.product_title,
            r.product_description,
            r.product_tagline,
            r.state_hash,
            r.prepared_state_hash,
            r.prepared_at,
            r.stripe_product_id,
            r.active_stripe_price_id,
            r.sellable,
            r.lifecycle_status,
            r.active_output_id,
            r.active_media_asset_id,
            r.active_compositor_version,
            r.active_output_width,
            r.active_output_height,
            r.active_output_aspect_ratio,
            r.active_output_source_art_generation_id,
            r.active_source_art_generation_id,
            r.active_source_art_profile,
            r.active_source_art_input_hash,
            r.package_description_generation_id,
            r.package_description_input_hash,
            r.package_description_prompt_template_version,
            r.package_description_prompt_template_hash,
            r.package_description_generated_text_hash,
            r.package_description_runtime_language,
            r.image_current,
            r.checkout_ready,
            r.checkout_available,
            r.product_title_ready,
            r.product_description_ready,
            r.product_surface_ready_for_prepare,
            r.product_surface_ready_for_discovery,
            r.usable_selected_key_art,
            r.usable_customer_composite,
            r.usable_package_description,
            r.usable_package_description_text,
            r.package_description_source_kind,
            r.commerce_mapping_current,
            r.composite_current,
            r.discovery_ready,
            r.primary_blocker,
            r.blocker_codes,
            r.advisory_codes,
            nullif(btrim(p.display_name), '') as teacher_display_name,
            ma.media_type as active_media_type,
            ma.purpose as active_media_purpose,
            ma.state as active_media_state,
            ma.playback_format as active_media_playback_format,
            ma.playback_object_path as active_media_playback_object_path,
            ma.content_hash as active_media_content_hash,
            vb.media_asset_id::text as current_video_media_asset_id,
            vb.playback_object_path as current_video_playback_object_path,
            -- Evaluate campaign closure using database time and the same expiry predicate as the worker.
            (
              SELECT coalesce(min(c.ends_at) <= clock_timestamp(), false)
                FROM app.teacher_offer_campaigns AS c
               WHERE c.special_offer_id = r.special_offer_id
                 AND c.lifecycle_status IN ('draft', 'sending', 'sent')
            ) AS campaign_window_elapsed,
            EXISTS (
              SELECT 1
                FROM app.special_offer_lifecycle_events AS e
               WHERE e.special_offer_id = r.special_offer_id
                 AND e.previous_lifecycle_status = 'active'
                 AND e.next_lifecycle_status = 'archived'
            ) AS archived_from_active
          FROM app.special_offer_prepare_readiness_surface AS r
          LEFT JOIN app.profiles AS p
            ON p.user_id = r.teacher_id
          LEFT JOIN app.media_assets AS ma
            ON ma.id = r.active_media_asset_id
          -- Fetch at most one current video per offer from the slot 0192 view.
          LEFT JOIN app.special_offer_video_current_binding AS vb
            ON vb.special_offer_id = r.special_offer_id
         WHERE {where_sql}
         LIMIT 1
    """.format(where_sql=" AND ".join(clauses))
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_special_offer_discovery_course_previews(
    conn: Any,
    special_offer_ids: Sequence[UUID | str],
    *,
    teacher_id: UUID | str | None = None,
) -> list[SpecialOfferCourseRow]:
    exact_ids = [str(special_offer_id) for special_offer_id in special_offer_ids]
    if not exact_ids:
        return []

    teacher_clause = ""
    params: list[Any] = [exact_ids]
    if teacher_id:
        teacher_clause = "AND so.teacher_id = %s::uuid"
        params.append(str(teacher_id))

    query = """
        SELECT
            soc.special_offer_id,
            soc.course_id,
            soc.position,
            so.teacher_id as special_offer_teacher_id,
            c.teacher_id as course_teacher_id,
            c.slug,
            c.title,
            COALESCE(NULLIF(BTRIM(cpc.description), ''), '') AS description,
            c.price_amount_cents,
            c.price_currency,
            c.course_group_id,
            c.group_position,
            c.cover_media_id,
            COALESCE(lesson_counts.lesson_count, 0)::integer AS lesson_count,
            COALESCE(exercise_counts.exercise_count, 0)::integer AS exercise_count
          FROM app.special_offer_courses AS soc
          JOIN app.special_offers AS so
            ON so.id = soc.special_offer_id
          JOIN app.courses AS c
            ON c.id = soc.course_id
           AND c.teacher_id = so.teacher_id
          LEFT JOIN app.course_public_content AS cpc
            ON cpc.course_id = c.id
          LEFT JOIN LATERAL (
            SELECT count(*)::integer AS lesson_count
              FROM app.lessons AS l
             WHERE l.course_id = soc.course_id
               AND l.retired = false
          ) AS lesson_counts
            ON true
          LEFT JOIN LATERAL (
            SELECT count(*)::integer AS exercise_count
              FROM app.lessons AS l
              JOIN app.lesson_exercises AS e
                ON e.lesson_id = l.id
               AND e.retired = false
             WHERE l.course_id = soc.course_id
               AND l.retired = false
          ) AS exercise_counts
            ON true
         WHERE soc.special_offer_id = any(%s::uuid[])
           {teacher_clause}
         ORDER BY
            soc.special_offer_id ASC,
            c.group_position ASC NULLS LAST,
            soc.position ASC,
            soc.course_id ASC
    """.format(teacher_clause=teacher_clause)
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def get_special_offer_package_structure_summary(
    conn: Any,
    special_offer_id: UUID | str,
    *,
    teacher_id: UUID | str | None = None,
) -> SpecialOfferPackageStructureSummary:
    teacher_clause = ""
    params: list[Any] = [str(special_offer_id)]
    if teacher_id:
        teacher_clause = "AND so.teacher_id = %s::uuid"
        params.append(str(teacher_id))

    query = """
        WITH selected_courses AS (
            SELECT soc.course_id
              FROM app.special_offer_courses AS soc
              JOIN app.special_offers AS so
                ON so.id = soc.special_offer_id
              JOIN app.courses AS c
                ON c.id = soc.course_id
               AND c.teacher_id = so.teacher_id
             WHERE soc.special_offer_id = %s::uuid
               {teacher_clause}
        ),
        active_lessons AS (
            SELECT l.id
              FROM selected_courses AS sc
              JOIN app.lessons AS l
                ON l.course_id = sc.course_id
               AND l.retired = false
        )
        SELECT
            COALESCE(
                (SELECT count(*)::integer FROM active_lessons),
                0
            ) AS included_lesson_count,
            COALESCE(
                (
                    SELECT count(*)::integer
                      FROM active_lessons AS l
                      JOIN app.lesson_exercises AS e
                        ON e.lesson_id = l.id
                       AND e.retired = false
                ),
                0
            ) AS included_exercise_count,
            NULL::integer AS total_duration_seconds
    """.format(teacher_clause=teacher_clause)
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        row = await cur.fetchone()
    if row is None:
        return {
            "included_lesson_count": 0,
            "included_exercise_count": 0,
            "total_duration_seconds": None,
        }
    return {
        "included_lesson_count": int(row.get("included_lesson_count") or 0),
        "included_exercise_count": int(row.get("included_exercise_count") or 0),
        "total_duration_seconds": None,
    }


async def list_special_offer_package_structure(
    conn: Any,
    special_offer_id: UUID | str,
    *,
    teacher_id: UUID | str | None = None,
    include_titles: bool = False,
) -> list[SpecialOfferPackageStructureRow]:
    teacher_clause = ""
    params: list[Any] = [str(special_offer_id)]
    if teacher_id:
        teacher_clause = "AND so.teacher_id = %s::uuid"
        params.append(str(teacher_id))

    lesson_label_source = "l.lesson_title" if include_titles else "NULL::text"
    exercise_label_source = "e.exercise_title" if include_titles else "NULL::text"
    # Only identity and a fingerprint leave this query, never protected bodies.
    preview_sources = ""
    preview_content_join = ""
    if include_titles:
        preview_sources = """
            l.id AS preview_lesson_id,
            md5(jsonb_build_array(
                l.lesson_title, lc.content_document, lc.content_markdown
            )::text) AS preview_source_hash,
        """
        preview_content_join = "LEFT JOIN app.lesson_contents AS lc ON lc.lesson_id = l.id"
    query = """
        SELECT
            soc.position::integer AS course_position,
            c.title AS course_title,
            CASE
              WHEN l.id IS NULL THEN NULL::integer
              ELSE dense_rank() OVER (
                PARTITION BY soc.course_id
                ORDER BY l.position ASC, l.id ASC
              )::integer
            END AS lesson_position,
            {lesson_label_source} AS lesson_label_source,
            {preview_sources}
            CASE
              WHEN e.id IS NULL THEN NULL::integer
              ELSE row_number() OVER (
                PARTITION BY soc.course_id, l.id
                ORDER BY e.position ASC, e.id ASC
              )::integer
            END AS exercise_position,
            {exercise_label_source} AS exercise_label_source
          FROM app.special_offer_courses AS soc
          JOIN app.special_offers AS so
            ON so.id = soc.special_offer_id
          JOIN app.courses AS c
            ON c.id = soc.course_id
           AND c.teacher_id = so.teacher_id
          LEFT JOIN app.lessons AS l
            ON l.course_id = soc.course_id
           AND l.retired = false
          {preview_content_join}
          LEFT JOIN app.lesson_exercises AS e
            ON e.lesson_id = l.id
           AND e.retired = false
         WHERE soc.special_offer_id = %s::uuid
           {teacher_clause}
         ORDER BY
            c.group_position ASC NULLS LAST,
            soc.position ASC,
            soc.course_id ASC,
            l.position ASC NULLS LAST,
            l.id ASC NULLS LAST,
            e.position ASC NULLS LAST,
            e.id ASC NULLS LAST
    """.format(
        lesson_label_source=lesson_label_source,
        exercise_label_source=exercise_label_source,
        preview_sources=preview_sources,
        preview_content_join=preview_content_join,
        teacher_clause=teacher_clause,
    )
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def list_special_offer_package_lesson_overview(
    conn: Any,
    special_offer_id: UUID | str,
    *,
    teacher_id: UUID | str | None = None,
) -> list[SpecialOfferPackageLessonRow]:
    teacher_clause = ""
    params: list[Any] = [str(special_offer_id)]
    if teacher_id:
        teacher_clause = "AND so.teacher_id = %s::uuid"
        params.append(str(teacher_id))

    query = """
        SELECT
            soc.special_offer_id,
            soc.course_id,
            soc.position as course_position,
            so.teacher_id as special_offer_teacher_id,
            c.teacher_id as course_teacher_id,
            c.title as course_title,
            lss.id as lesson_id,
            lss.lesson_title,
            lss.position as lesson_position
          FROM app.special_offer_courses AS soc
          JOIN app.special_offers AS so
            ON so.id = soc.special_offer_id
          JOIN app.courses AS c
            ON c.id = soc.course_id
           AND c.teacher_id = so.teacher_id
          LEFT JOIN app.lesson_structure_surface AS lss
            ON lss.course_id = soc.course_id
         WHERE soc.special_offer_id = %s::uuid
           {teacher_clause}
         ORDER BY
            soc.position ASC,
            soc.course_id ASC,
            lss.position ASC NULLS LAST,
            lss.id ASC NULLS LAST
    """.format(teacher_clause=teacher_clause)
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def mark_special_offer_prepared(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    stripe_product_id: str,
    active_stripe_price_id: str,
    commerce_terms_hash: str,
) -> SpecialOfferRow:
    query = f"""
        UPDATE app.special_offers AS so
           SET prepared_state_hash = so.state_hash,
               prepared_at = now(),
               prepared_commerce_terms_hash = %s,
               commerce_prepared_at = now(),
               stripe_product_id = %s,
               active_stripe_price_id = %s,
               sellable = true,
               lifecycle_status = case
                   when so.lifecycle_status = 'active' then 'active'
                   else 'prepared'
               end
         WHERE so.id = %s::uuid
           AND so.teacher_id = %s::uuid
           AND so.lifecycle_status in ('draft', 'prepared', 'active')
           AND app.compute_special_offer_commerce_terms_hash(
                 so.id,
                 so.teacher_id,
                 so.price_amount_cents,
                 so.price_currency
               ) = %s
           AND EXISTS (
                 SELECT 1
                   FROM app.special_offer_usable_data_readiness AS readiness
                  WHERE readiness.id = so.id
                    AND readiness.usable_selected_key_art
                    AND readiness.usable_package_description
                    AND readiness.usable_customer_composite
               )
        RETURNING {_SPECIAL_OFFER_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                commerce_terms_hash,
                stripe_product_id,
                active_stripe_price_id,
                str(special_offer_id),
                str(teacher_id),
                commerce_terms_hash,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise LookupError("special_offer_prepare_conflict")
    return dict(row)


async def stamp_special_offer_commerce_terms(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    commerce_terms_hash: str,
) -> SpecialOfferRow:

    query = f"""
        UPDATE app.special_offers AS so
           SET prepared_commerce_terms_hash = %s,
               commerce_prepared_at = now()
         WHERE so.id = %s::uuid
           AND so.teacher_id = %s::uuid
           AND so.lifecycle_status in ('draft', 'prepared', 'active')
           AND app.compute_special_offer_commerce_terms_hash(
                 so.id,
                 so.teacher_id,
                 so.price_amount_cents,
                 so.price_currency
               ) = %s
        RETURNING {_SPECIAL_OFFER_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                commerce_terms_hash,
                str(special_offer_id),
                str(teacher_id),
                commerce_terms_hash,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise LookupError("special_offer_commerce_terms_stamp_conflict")
    return dict(row)


async def insert_special_offer_stripe_price_mapping(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    stripe_product_id: str,
    stripe_price_id: str,
    price_amount_cents: int,
    price_currency: str,
    state_hash: str,
    commerce_terms_hash: str,
) -> SpecialOfferRow | None:
    query = """
        INSERT INTO app.special_offer_stripe_price_mappings (
            special_offer_id,
            stripe_product_id,
            stripe_price_id,
            price_amount_cents,
            price_currency,
            state_hash,
            commerce_terms_hash
        )
        VALUES (
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s
        )
        ON CONFLICT DO NOTHING
        RETURNING
            id,
            special_offer_id,
            stripe_product_id,
            stripe_price_id,
            price_amount_cents,
            price_currency,
            state_hash,
            commerce_terms_hash,
            mapped_at,
            created_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                str(special_offer_id),
                stripe_product_id,
                stripe_price_id,
                price_amount_cents,
                price_currency,
                state_hash,
                commerce_terms_hash,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_active_special_offer_stripe_price_mapping(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> SpecialOfferRow | None:
    query = """
        SELECT
            mapping.id,
            mapping.special_offer_id,
            mapping.stripe_product_id,
            mapping.stripe_price_id,
            mapping.price_amount_cents,
            mapping.price_currency,
            mapping.state_hash,
            mapping.commerce_terms_hash,
            mapping.mapped_at,
            mapping.created_at
          FROM app.special_offers AS offer
          JOIN app.special_offer_stripe_price_mappings AS mapping
            ON mapping.special_offer_id = offer.id
           AND mapping.stripe_product_id = offer.stripe_product_id
           AND mapping.stripe_price_id = offer.active_stripe_price_id
         WHERE offer.id = %s::uuid
         ORDER BY mapping.mapped_at DESC, mapping.id DESC
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


async def reconcile_legacy_special_offer_stripe_price_mapping(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    stripe_product_id: str,
    stripe_price_id: str,
    price_amount_cents: int,
    price_currency: str,
    state_hash: str,
    commerce_terms_hash: str,
) -> SpecialOfferRow | None:
    """Complete legacy commerce evidence only under exact retained proof.

    The offer and mapping rows are locked in that order.  A second caller sees
    the same completed hash and receives the same evidence; any state, course,
    price, identity, or ownership race fails closed.
    """

    query = """
        WITH locked_offer AS MATERIALIZED (
            SELECT offer.id
              FROM app.special_offers AS offer
             WHERE offer.id = %s::uuid
               AND offer.teacher_id = %s::uuid
               AND offer.stripe_product_id = %s
               AND offer.active_stripe_price_id = %s
               AND offer.price_amount_cents = %s
               AND offer.price_currency = %s
               AND offer.state_hash = %s
               AND app.compute_special_offer_commerce_terms_hash(
                     offer.id,
                     offer.teacher_id,
                     offer.price_amount_cents,
                     offer.price_currency
                   ) = %s
             FOR UPDATE
        ),
        locked_mapping AS MATERIALIZED (
            SELECT mapping.*
              FROM app.special_offer_stripe_price_mappings AS mapping
              JOIN locked_offer ON locked_offer.id = mapping.special_offer_id
             WHERE mapping.stripe_product_id = %s
               AND mapping.stripe_price_id = %s
               AND mapping.price_amount_cents = %s
               AND mapping.price_currency = %s
               AND mapping.state_hash = %s
               AND (
                 mapping.commerce_terms_hash is null
                 or mapping.commerce_terms_hash = %s
               )
             FOR UPDATE
        ),
        completed AS (
            UPDATE app.special_offer_stripe_price_mappings AS mapping
               SET commerce_terms_hash = %s
              FROM locked_mapping
             WHERE mapping.id = locked_mapping.id
               AND locked_mapping.commerce_terms_hash is null
            RETURNING mapping.*
        )
        SELECT * FROM completed
        UNION ALL
        SELECT locked_mapping.*
          FROM locked_mapping
         WHERE locked_mapping.commerce_terms_hash = %s
           AND NOT EXISTS (SELECT 1 FROM completed)
         LIMIT 1
    """
    params = (
        str(special_offer_id),
        str(teacher_id),
        stripe_product_id,
        stripe_price_id,
        price_amount_cents,
        price_currency,
        state_hash,
        commerce_terms_hash,
        stripe_product_id,
        stripe_price_id,
        price_amount_cents,
        price_currency,
        state_hash,
        commerce_terms_hash,
        commerce_terms_hash,
        commerce_terms_hash,
    )
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        row = await cur.fetchone()
    return dict(row) if row else None


async def _get_special_offer_row(
    conn: Any,
    special_offer_id: UUID | str,
) -> SpecialOfferRow | None:
    query = f"""
        SELECT {_SPECIAL_OFFER_COLUMNS}
          FROM app.special_offers AS so
         WHERE so.id = %s::uuid
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


__all__ = [
    "SpecialOfferAggregate",
    "SpecialOfferCourseRow",
    "SpecialOfferPackageStructureRow",
    "SpecialOfferPackageStructureSummary",
    "SpecialOfferRow",
    "create_special_offer",
    "get_special_offer_package_structure_summary",
    "get_special_offer_discovery_candidate",
    "get_special_offer_for_update",
    "get_special_offer_readiness",
    "get_special_offer_with_courses",
    "insert_special_offer_lifecycle_event",
    "insert_special_offer_stripe_price_mapping",
    "get_active_special_offer_stripe_price_mapping",
    "reconcile_legacy_special_offer_stripe_price_mapping",
    "list_course_family_positions",
    "list_special_offer_discovery_candidates",
    "list_special_offer_discovery_course_previews",
    "list_special_offer_package_lesson_overview",
    "list_special_offer_package_structure",
    "list_teacher_special_offer_ids",
    "mark_special_offer_prepared",
    "replace_special_offer_courses",
    "update_special_offer_lifecycle_state",
    "update_special_offer_price",
    "update_special_offer_product_surface",
]
