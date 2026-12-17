update app.special_offers
   set lifecycle_status = 'archived',
       sellable = false
 where lifecycle_status = 'stopped';

alter table app.special_offers
  alter column lifecycle_status set default 'draft';

alter table app.special_offers
  drop constraint if exists special_offers_lifecycle_status_check;

alter table app.special_offers
  add constraint special_offers_lifecycle_status_check
  check (lifecycle_status in ('draft', 'prepared', 'active', 'archived'));

alter table app.special_offers
  drop constraint if exists special_offers_stopped_archived_not_sellable_check;

alter table app.special_offers
  drop constraint if exists special_offers_archived_not_sellable_check;

alter table app.special_offers
  add constraint special_offers_archived_not_sellable_check
  check (
    lifecycle_status <> 'archived'
    or sellable = false
  );

alter table app.special_offers
  drop constraint if exists special_offers_phase4b_sellable_readiness_check;

alter table app.special_offers
  add constraint special_offers_phase4b_sellable_readiness_check
  check (
    sellable = false
    or (
      lifecycle_status in ('prepared', 'active')
      and prepared_state_hash is not null
      and prepared_state_hash = state_hash
      and prepared_at is not null
      and stripe_product_id is not null
      and btrim(stripe_product_id) <> ''
      and active_stripe_price_id is not null
      and btrim(active_stripe_price_id) <> ''
    )
  );

alter table app.special_offer_lifecycle_events
  drop constraint if exists special_offer_lifecycle_events_previous_status_check;

alter table app.special_offer_lifecycle_events
  add constraint special_offer_lifecycle_events_previous_status_check
  check (previous_lifecycle_status in ('draft', 'prepared', 'active', 'archived'));

alter table app.special_offer_lifecycle_events
  drop constraint if exists special_offer_lifecycle_events_next_status_check;

alter table app.special_offer_lifecycle_events
  add constraint special_offer_lifecycle_events_next_status_check
  check (next_lifecycle_status in ('draft', 'prepared', 'active', 'archived'));

alter table app.special_offer_lifecycle_events
  drop constraint if exists special_offer_lifecycle_events_transition_check;

alter table app.special_offer_lifecycle_events
  add constraint special_offer_lifecycle_events_transition_check
  check (
    (
      previous_lifecycle_status = 'draft'
      and next_lifecycle_status in ('prepared', 'archived')
    )
    or (
      previous_lifecycle_status = 'prepared'
      and next_lifecycle_status in ('active', 'archived')
    )
    or (
      previous_lifecycle_status = 'active'
      and next_lifecycle_status = 'archived'
    )
  );

create or replace function app.apply_special_offer_state_hash()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_next_state_hash text;
  v_image_current boolean := false;
begin
  if new.id is null then
    new.id := gen_random_uuid();
  end if;

  if tg_op = 'INSERT' then
    new.created_at := coalesce(new.created_at, clock_timestamp());
  end if;

  new.price_currency := lower(btrim(coalesce(new.price_currency, 'sek')));
  new.lifecycle_status := coalesce(new.lifecycle_status, 'draft');
  new.product_title := nullif(btrim(new.product_title), '');
  new.product_description := nullif(btrim(new.product_description), '');
  new.product_tagline := nullif(btrim(new.product_tagline), '');

  v_next_state_hash := app.compute_special_offer_state_hash(
    new.id,
    new.teacher_id,
    new.price_amount_cents,
    new.price_currency,
    new.product_title,
    new.product_description,
    new.product_tagline
  );

  if tg_op = 'UPDATE' and old.state_hash is distinct from v_next_state_hash then
    new.sellable := false;
    new.prepared_state_hash := null;
    new.prepared_at := null;
    new.active_stripe_price_id := null;
  end if;

  if new.lifecycle_status = 'archived' then
    new.sellable := false;
  end if;

  if new.sellable is true and new.product_title is null then
    raise exception 'sellable special offer requires product_title';
  end if;

  if new.sellable is true then
    select exists (
      select 1
        from app.special_offer_composite_image_outputs as o
        join app.media_assets as ma
          on ma.id = o.media_asset_id
       where o.special_offer_id = new.id
         and o.state_hash = v_next_state_hash
         and ma.purpose::text = 'special_offer_composite_image'
         and ma.media_type = 'image'::app.media_type
         and ma.state = 'ready'::app.media_state
         and ma.playback_format = 'jpg'
         and ma.playback_object_path is not null
         and btrim(ma.playback_object_path) <> ''
    ) into v_image_current;

    if v_image_current is not true then
      raise exception 'sellable special offer requires current ready composite image output';
    end if;
  end if;

  new.updated_at := clock_timestamp();
  new.state_hash := v_next_state_hash;

  return new;
end;
$$;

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
    o.source_art_generation_id as active_output_source_art_generation_id,
    cb.generation_id as active_source_art_generation_id,
    cb.source_art_profile as active_source_art_profile,
    cb.source_art_input_hash as active_source_art_input_hash,
    pdc.generation_id as package_description_generation_id,
    pdc.input_hash as package_description_input_hash,
    pdc.prompt_template_version as package_description_prompt_template_version,
    pdc.prompt_template_hash as package_description_prompt_template_hash,
    pdc.generated_text_hash as package_description_generated_text_hash,
    pdc.runtime_language as package_description_runtime_language,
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
      pdc.generation_id is not null
      and pdc.runtime_language = 'sv-SE'
    ) as product_description_ready,
    (
      o.id is not null
      and o.state_hash = so.state_hash
      and o.compositor_version = 'landscape_luxury_hybrid_v1'
      and o.output_width = 1600
      and o.output_height = 1000
      and o.source_art_generation_id is not null
      and cb.generation_id is not null
      and cb.generation_id = o.source_art_generation_id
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
  left join app.special_offer_key_art_current_binding as cb
    on cb.special_offer_id = so.id
  left join app.special_offer_package_description_current_binding as pdc
    on pdc.special_offer_id = so.id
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
    and readiness.product_description_ready is true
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
  readiness.active_output_aspect_ratio,
  readiness.active_output_source_art_generation_id,
  readiness.active_source_art_generation_id,
  readiness.active_source_art_profile,
  readiness.active_source_art_input_hash,
  readiness.package_description_generation_id,
  readiness.package_description_input_hash,
  readiness.package_description_prompt_template_version,
  readiness.package_description_prompt_template_hash,
  readiness.package_description_generated_text_hash,
  readiness.package_description_runtime_language
from readiness;

alter view app.special_offer_prepare_readiness_surface
  set (security_invoker = true);

comment on column app.special_offers.lifecycle_status is
  'Backend-owned Special Offer lifecycle current state. Canonical states are draft, prepared, active, and archived. Only backend lifecycle actions may move prepared offers to active or non-destructively archive offers.';

comment on view app.special_offer_prepare_readiness_surface is
  'Backend-readable Special Offer readiness projection. Activation requires prepared current state, current governed hybrid key art, current approved package description, valid course refs, and no stale blockers. checkout_available remains false.';

comment on table app.special_offer_lifecycle_events is
  'Append-only Special Offer lifecycle transition audit ledger. It preserves explicit draft/prepared/active/archive transition history only; checkout, orders, payments, settlement, fulfillment, enrollment, and mixed-feed authority remain out of scope.';
