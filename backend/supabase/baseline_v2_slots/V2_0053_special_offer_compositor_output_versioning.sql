alter table app.special_offer_composite_image_outputs
  add column if not exists compositor_version text not null default 'legacy_square_v1',
  add column if not exists output_width integer not null default 1600,
  add column if not exists output_height integer not null default 1600;

alter table app.special_offer_composite_image_outputs
  alter column compositor_version set default 'legacy_square_v1',
  alter column output_width set default 1600,
  alter column output_height set default 1600;

update app.special_offer_composite_image_outputs
   set compositor_version = coalesce(nullif(btrim(compositor_version), ''), 'legacy_square_v1'),
       output_width = coalesce(output_width, 1600),
       output_height = coalesce(output_height, 1600)
 where compositor_version is null
    or btrim(compositor_version) = ''
    or output_width is null
    or output_height is null;

alter table app.special_offer_composite_image_outputs
  alter column compositor_version set not null,
  alter column output_width set not null,
  alter column output_height set not null;

do $$
begin
  if not exists (
    select 1
    from pg_constraint as con
    join pg_class as cls
      on cls.oid = con.conrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'special_offer_composite_image_outputs'
      and con.conname = 'special_offer_composite_image_outputs_version_check'
  ) then
    execute $sql$
      alter table app.special_offer_composite_image_outputs
        add constraint special_offer_composite_image_outputs_version_check
        check (compositor_version in ('legacy_square_v1', 'landscape_luxury_v1'))
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_constraint as con
    join pg_class as cls
      on cls.oid = con.conrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'special_offer_composite_image_outputs'
      and con.conname = 'special_offer_composite_image_outputs_dimensions_positive_check'
  ) then
    execute $sql$
      alter table app.special_offer_composite_image_outputs
        add constraint special_offer_composite_image_outputs_dimensions_positive_check
        check (output_width > 0 and output_height > 0)
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_constraint as con
    join pg_class as cls
      on cls.oid = con.conrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'special_offer_composite_image_outputs'
      and con.conname = 'special_offer_composite_image_outputs_version_dimensions_check'
  ) then
    execute $sql$
      alter table app.special_offer_composite_image_outputs
        add constraint special_offer_composite_image_outputs_version_dimensions_check
        check (
          (
            compositor_version = 'legacy_square_v1'
            and output_width = 1600
            and output_height = 1600
          )
          or (
            compositor_version = 'landscape_luxury_v1'
            and output_width = 1600
            and output_height = 1000
          )
        )
    $sql$;
  end if;
end;
$$;

comment on column app.special_offer_composite_image_outputs.compositor_version is
  'Backend-owned deterministic compositor version captured at active binding time. legacy_square_v1 is readable historical square output; landscape_luxury_v1 is the canonical landscape target after runtime migration.';

comment on column app.special_offer_composite_image_outputs.output_width is
  'Backend-owned rendered output width in pixels captured with the compositor version.';

comment on column app.special_offer_composite_image_outputs.output_height is
  'Backend-owned rendered output height in pixels captured with the compositor version.';

comment on table app.special_offer_composite_image_outputs is
  'Canonical active special-offer composite-image placement truth. Output currentness requires the offer state hash plus backend-owned compositor version and dimensions; runtime_media must project from this table, never from app.media_assets alone.';

create or replace view app.special_offer_prepare_readiness_surface
with (security_barrier = true)
as
with readiness as (
  select
    so.id as special_offer_id,
    so.teacher_id,
    so.price_amount_cents,
    so.price_currency,
    so.product_title,
    so.product_description,
    so.product_tagline,
    so.state_hash,
    so.prepared_state_hash,
    so.prepared_at,
    so.stripe_product_id,
    so.active_stripe_price_id,
    so.sellable,
    so.lifecycle_status,
    o.id as active_output_id,
    o.media_asset_id as active_media_asset_id,
    o.compositor_version as active_compositor_version,
    o.output_width as active_output_width,
    o.output_height as active_output_height,
    case
      when o.output_width is not null
       and o.output_height is not null
       and o.output_height > 0
      then round(o.output_width::numeric / o.output_height::numeric, 6)
      else null
    end as active_output_aspect_ratio,
    (
      so.product_title is not null
      and btrim(so.product_title) <> ''
    ) as product_title_ready,
    (
      so.product_description is not null
      and btrim(so.product_description) <> ''
    ) as product_description_ready,
    (
      o.id is not null
      and o.state_hash = so.state_hash
      and (
        (
          o.compositor_version = 'legacy_square_v1'
          and o.output_width = 1600
          and o.output_height = 1600
        )
        or (
          o.compositor_version = 'landscape_luxury_v1'
          and o.output_width = 1600
          and o.output_height = 1000
        )
      )
      and ma.id is not null
      and ma.purpose::text = 'special_offer_composite_image'
      and ma.media_type = 'image'::app.media_type
      and ma.state = 'ready'::app.media_state
      and ma.playback_format = 'jpg'
      and ma.playback_object_path is not null
      and btrim(ma.playback_object_path) <> ''
    ) as image_current
  from app.special_offers as so
  left join app.special_offer_composite_image_outputs as o
    on o.special_offer_id = so.id
  left join app.media_assets as ma
    on ma.id = o.media_asset_id
)
select
  readiness.special_offer_id,
  readiness.teacher_id,
  readiness.price_amount_cents,
  readiness.price_currency,
  readiness.state_hash,
  readiness.prepared_state_hash,
  readiness.prepared_at,
  readiness.stripe_product_id,
  readiness.active_stripe_price_id,
  readiness.sellable,
  readiness.lifecycle_status,
  readiness.active_output_id,
  readiness.active_media_asset_id,
  readiness.image_current,
  (
    readiness.sellable is true
    and readiness.lifecycle_status = 'active'
    and readiness.product_title_ready is true
    and readiness.prepared_state_hash = readiness.state_hash
    and readiness.prepared_at is not null
    and readiness.stripe_product_id is not null
    and btrim(readiness.stripe_product_id) <> ''
    and readiness.active_stripe_price_id is not null
    and btrim(readiness.active_stripe_price_id) <> ''
    and readiness.image_current is true
  ) as checkout_ready,
  false::boolean as checkout_available,
  readiness.product_title,
  readiness.product_description,
  readiness.product_tagline,
  readiness.product_title_ready,
  readiness.product_description_ready,
  readiness.product_title_ready as product_surface_ready_for_prepare,
  (
    readiness.product_title_ready is true
    and readiness.product_description_ready is true
  ) as product_surface_ready_for_discovery,
  readiness.active_compositor_version,
  readiness.active_output_width,
  readiness.active_output_height,
  readiness.active_output_aspect_ratio
from readiness;

alter view app.special_offer_prepare_readiness_surface
  set (security_invoker = true);

comment on view app.special_offer_prepare_readiness_surface is
  'Backend-readable Phase 4B readiness projection. Image readiness exposes compositor version and dimensions so runtime can distinguish legacy square output from canonical landscape output; checkout_ready remains projection-only and checkout_available remains false in Phase 4B.';
