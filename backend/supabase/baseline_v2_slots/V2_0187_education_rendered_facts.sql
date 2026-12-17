create or replace function app.compute_special_offer_composite_rendered_facts_hash(
  p_special_offer_id uuid,
  p_compositor_version text,
  p_output_width integer,
  p_output_height integer
)
returns text
language sql
stable
set search_path = pg_catalog, app
as $$
  select encode(
    sha256(
      convert_to(
        (jsonb_build_array(
          'special_offer_composite_rendered_facts_v1',
          p_compositor_version,
          case p_compositor_version
            when 'landscape_luxury_hybrid_v1' then 'landscape_luxury_hybrid_layout_v1'
            else 'unsupported'
          end,
          p_output_width,
          p_output_height,
          'aveli_logo_clean_v1',
          'noto_sans_bold_v1',
          'aveli_brand_palette_v1',
          cb.generation_id::text,
          cb.source_media_asset_id::text,
          cb.source_media_content_hash,
          so.product_title,
          so.product_tagline,
          so.price_amount_cents,
          lower(btrim(so.price_currency)),
          case
            when lower(btrim(so.price_currency)) = 'sek'
             and mod(so.price_amount_cents, 100) = 0
              then (so.price_amount_cents / 100)::text || ' kr'
            when lower(btrim(so.price_currency)) = 'sek'
              then (so.price_amount_cents / 100)::text || ','
                || lpad(mod(so.price_amount_cents, 100)::text, 2, '0') || ' kr'
            else (so.price_amount_cents / 100)::text || '.'
              || lpad(mod(so.price_amount_cents, 100)::text, 2, '0') || ' '
              || upper(lower(btrim(so.price_currency)))
          end,
          coalesce(
            (
              select jsonb_agg(
                jsonb_build_array(
                  soc.position,
                  soc.course_id::text,
                  c.cover_media_id::text,
                  ma.content_hash
                ) order by soc.position
              )
              from app.special_offer_courses as soc
              join app.courses as c on c.id = soc.course_id
              left join app.media_assets as ma on ma.id = c.cover_media_id
              where soc.special_offer_id = p_special_offer_id
            ),
            '[]'::jsonb
          )
        ) || case when so.terms_version='education_package_v3' then jsonb_build_array(
          'education_package_v3',so.education_duration_months,so.included_membership_months,
          'education_commercial_overlay_v1',comparison.separate_amount_cents,
          case when comparison.separate_amount_cents is null then null
            else greatest(0,comparison.separate_amount_cents-so.price_amount_cents) end
        ) else '[]'::jsonb end)::text,
        'UTF8'
      )
    ),
    'hex'
  )
  from app.special_offers as so
  left join app.special_offer_key_art_current_binding as cb
    on cb.special_offer_id = so.id
  left join lateral (
    select case when count(*)>0 and bool_and(c.price_amount_cents is not null
      and c.price_amount_cents>=0 and c.price_currency is not null
      and lower(c.price_currency)=lower(btrim(so.price_currency)))
      then sum(c.price_amount_cents) else null end as separate_amount_cents
    from app.special_offer_courses soc join app.courses c on c.id=soc.course_id
    where soc.special_offer_id=so.id
  ) comparison on true
  where so.id = p_special_offer_id;
$$;
