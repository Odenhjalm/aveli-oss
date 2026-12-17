from __future__ import annotations

import hashlib
from uuid import uuid4

from psycopg.rows import dict_row

from app.services.special_offer_package_description_input_service import (
    build_special_offer_package_description_input_from_rows,
)


def _package_description_input_hash(conn, offer_id: str) -> str:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select teacher_id::text, product_title, product_tagline, terms_version, education_duration_months, included_membership_months "
            "from app.special_offers where id = %s::uuid",
            (offer_id,),
        )
        offer = cur.fetchone()
        cur.execute(
            """
            select
                soc.course_id,
                soc.position as selection_position,
                c.title,
                cf.name as family_name,
                cpc.description as course_description,
                coalesce(
                    jsonb_agg(
                        jsonb_build_object(
                            'lesson_title', l.lesson_title,
                            'position', l.position
                        )
                        order by l.position asc, l.id asc
                    ) filter (where l.id is not null),
                    '[]'::jsonb
                ) as lesson_title_signals
            from app.special_offer_courses as soc
            join app.courses as c on c.id = soc.course_id
            left join app.course_families as cf on cf.id = c.course_group_id
            left join app.course_public_content as cpc on cpc.course_id = c.id
            left join app.lessons as l
              on l.course_id = c.id and l.retired = false
            where soc.special_offer_id = %s::uuid
            group by soc.course_id, soc.position, c.title, cf.name,
                     cpc.description
            order by soc.position asc, soc.course_id asc
            """,
            (offer_id,),
        )
        course_rows = [dict(row) for row in cur.fetchall()]

    return build_special_offer_package_description_input_from_rows(
        special_offer_id=offer_id,
        teacher_id=offer["teacher_id"],
        product_title=offer["product_title"],
        product_tagline=offer["product_tagline"],
        course_rows=course_rows,
        education_terms=offer,
    ).input_hash


def make_special_offer_checkout_ready(
    conn,
    offer_id: str,
    *,
    cover_course_id: str,
    price_amount_cents: int = 349900,
    mark_sellable: bool = True,
) -> None:
    with conn.cursor() as cur:
        # Set stripe_product_id during preparation.
        cur.execute(
            """update app.special_offers
                  set stripe_product_id = coalesce(
                        stripe_product_id,
                        'prod_' || substr(md5(random()::text), 1, 12)
                      )
                where id = %s::uuid""",
            (offer_id,),
        )
        cur.execute(
            "select state_hash from app.special_offers where id=%s::uuid",
            (offer_id,),
        )
        state_hash = cur.fetchone()[0]

    composite_asset = str(uuid4())
    art_asset = str(uuid4())
    cover_asset = str(uuid4())
    art_gen = str(uuid4())
    desc_gen = str(uuid4())
    output_id = str(uuid4())
    # Use a new price per run to preserve stripe_price_id uniqueness.
    price_id = f"price_{uuid4().hex[:20]}"

    with conn.transaction(), conn.cursor() as cur:
        for asset_id, purpose in (
            (composite_asset, "special_offer_composite_image"),
            (art_asset, "special_offer_key_art_source"),
            (cover_asset, "course_cover"),
        ):
            cur.execute(
                """insert into app.media_assets (
                     id, media_type, purpose, original_object_path,
                     ingest_format, playback_object_path, playback_format,
                     state, content_hash, content_hash_algorithm)
                   values (%s::uuid, 'image'::app.media_type,
                           %s::app.media_purpose, %s, 'png', %s, 'jpg',
                           'ready'::app.media_state, %s, 'sha256')""",
                (
                    asset_id,
                    purpose,
                    f"m/{asset_id}.png",
                    f"m/{asset_id}.jpg",
                    hashlib.sha256(asset_id.encode()).hexdigest(),
                ),
            )
        cur.execute(
            "update app.courses set cover_media_id=%s::uuid where id=%s::uuid",
            (cover_asset, cover_course_id),
        )
        cur.execute(
            """insert into app.special_offer_key_art_generations (
                 id, special_offer_id, source_art_input_hash,
                 prompt_template_version, prompt_template_hash, provider_name,
                 provider_model, provider_generation_id, source_media_asset_id,
                 source_media_content_hash, generation_status, completed_at)
               values (%s::uuid, %s::uuid, %s,
                       'special_offer_key_art_prompt_v3', %s, 'openai',
                       'gpt-image-2.5-sunburst', %s, %s::uuid, %s, 'generated',
                       clock_timestamp())""",
            (
                art_gen,
                offer_id,
                "3" * 64,
                "4" * 64,
                f"openai-image:{art_gen[:8]}",
                art_asset,
                hashlib.sha256(art_asset.encode()).hexdigest(),
            ),
        )
        cur.execute(
            "insert into app.special_offer_key_art_moderation_events "
            "(generation_id, moderation_status) values (%s::uuid, 'approved')",
            (art_gen,),
        )
        cur.execute(
            "insert into app.special_offer_key_art_binding_events "
            "(special_offer_id, generation_id, binding_status) "
            "values (%s::uuid, %s::uuid, 'bound')",
            (offer_id, art_gen),
        )
        cur.execute(
            # A teacher can prepare an offer more than once. Keep one record per special_offer_id.
            """insert into app.special_offer_composite_image_outputs
                 (id, special_offer_id, media_asset_id, state_hash,
                  compositor_version, output_width, output_height,
                  source_art_generation_id)
               values (%s::uuid, %s::uuid, %s::uuid, %s,
                       'landscape_luxury_hybrid_v1', 1600, 1000, %s::uuid)
               on conflict (special_offer_id) do update
                  set media_asset_id = excluded.media_asset_id,
                      state_hash = excluded.state_hash,
                      source_art_generation_id =
                          excluded.source_art_generation_id""",
            (output_id, offer_id, composite_asset, state_hash, art_gen),
        )
        cur.execute(
            "select id::text from app.special_offer_composite_image_outputs "
            "where special_offer_id=%s::uuid",
            (offer_id,),
        )
        output_id = cur.fetchone()[0]
        cur.execute(
            """insert into app.special_offer_composite_image_sources
                 (output_id, source_position, source_course_id,
                  source_media_asset_id)
               values (%s::uuid, 1, %s::uuid, %s::uuid)
               on conflict (output_id, source_position) do update
                  set source_media_asset_id = excluded.source_media_asset_id""",
            (output_id, cover_course_id, cover_asset),
        )
        description_input_hash = _package_description_input_hash(conn, offer_id)
        desc_text = (
            "Svensk paketbeskrivning som fyller readiness-kravet for lararens "
            "egna paket i visningsregelns test, med tillrackligt manga ord."
        )
        cur.execute(
            """insert into app.special_offer_package_description_generations (
                 id, special_offer_id, input_hash, input_payload,
                 prompt_template_version, prompt_template_hash, provider_name,
                 provider_model, provider_generation_id, generated_text,
                 generated_text_hash)
               values (%s::uuid, %s::uuid, %s, '{}'::jsonb,
                       'special_offer_package_description_prompt_v1', %s,
                       'openai', 'gpt-5.4-mini', %s, %s, %s)""",
            (
                desc_gen,
                offer_id,
                description_input_hash,
                "6" * 64,
                f"openai-text:{desc_gen[:8]}",
                desc_text,
                hashlib.sha256(desc_text.encode()).hexdigest(),
            ),
        )
        cur.execute(
            "insert into app.special_offer_package_description_moderation_events "
            "(generation_id, moderation_status) values (%s::uuid, 'approved')",
            (desc_gen,),
        )
        cur.execute(
            "insert into app.special_offer_package_description_binding_events "
            "(special_offer_id, generation_id, binding_status) "
            "values (%s::uuid, %s::uuid, 'bound')",
            (offer_id, desc_gen),
        )
        cur.execute(
            """update app.special_offer_composite_image_outputs as output
                  set rendered_facts_hash =
                        app.compute_special_offer_composite_rendered_facts_hash(
                          output.special_offer_id,
                          output.compositor_version,
                          output.output_width,
                          output.output_height
                        ),
                      rendered_facts_hash_version =
                        'special_offer_composite_rendered_facts_v1'
                where output.special_offer_id = %s::uuid""",
            (offer_id,),
        )
        cur.execute(
            """insert into app.special_offer_stripe_price_mappings
                 (special_offer_id, stripe_product_id, stripe_price_id,
                  price_amount_cents, price_currency, state_hash,
                  commerce_terms_hash)
               values (%s::uuid,
                       (select stripe_product_id from app.special_offers
                         where id=%s::uuid),
                       %s, %s, 'sek', %s,
                       app.compute_special_offer_commerce_terms_hash(
                         %s::uuid,
                         (select teacher_id from app.special_offers
                           where id=%s::uuid),
                         %s,
                         'sek'
                       ))""",
            (
                offer_id,
                offer_id,
                price_id,
                price_amount_cents,
                state_hash,
                offer_id,
                offer_id,
                price_amount_cents,
            ),
        )

    if not mark_sellable:
        # The image and description are present but preparation is still pending.
        return

    with conn.cursor() as cur:
        cur.execute(
            """update app.special_offers
                  set prepared_state_hash=%s, prepared_at=now(),
                      active_stripe_price_id=%s, sellable=true,
                      prepared_commerce_terms_hash =
                        app.compute_special_offer_commerce_terms_hash(
                          id,
                          teacher_id,
                          price_amount_cents,
                          price_currency
                        ),
                      commerce_prepared_at=now()
                where id=%s::uuid""",
            (state_hash, price_id, offer_id),
        )
