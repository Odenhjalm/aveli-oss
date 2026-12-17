alter table app.special_offers
  add column if not exists product_title text,
  add column if not exists product_description text,
  add column if not exists product_tagline text;

do $$
begin
  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_product_title_format_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_product_title_format_check
      check (
        product_title is null
        or (
          btrim(product_title) <> ''
          and char_length(btrim(product_title)) <= 96
          and product_title !~ '[[:cntrl:]]'
        )
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_product_description_format_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_product_description_format_check
      check (
        product_description is null
        or (
          btrim(product_description) <> ''
          and char_length(btrim(product_description)) <= 600
          and product_description !~ '[[:cntrl:]]'
        )
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_product_tagline_format_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_product_tagline_format_check
      check (
        product_tagline is null
        or (
          btrim(product_tagline) <> ''
          and char_length(btrim(product_tagline)) <= 140
          and product_tagline !~ '[[:cntrl:]]'
        )
      );
  end if;
end $$;

drop function if exists app.compute_special_offer_state_hash(uuid, uuid, integer, text);

create function app.compute_special_offer_state_hash(
  p_special_offer_id uuid,
  p_teacher_id uuid,
  p_price_amount_cents integer,
  p_price_currency text,
  p_product_title text,
  p_product_description text,
  p_product_tagline text
)
returns text
language sql
stable
set search_path = pg_catalog, app
as $$
  select encode(
    sha256(
      convert_to(
        format(
          'teacher_id=%s|price_amount_cents=%s|price_currency=%s|product_title=%s|product_description=%s|product_tagline=%s|courses=%s',
          p_teacher_id::text,
          p_price_amount_cents::text,
          lower(btrim(coalesce(p_price_currency, 'sek'))),
          to_jsonb(coalesce(nullif(btrim(p_product_title), ''), ''))::text,
          to_jsonb(coalesce(nullif(btrim(p_product_description), ''), ''))::text,
          to_jsonb(coalesce(nullif(btrim(p_product_tagline), ''), ''))::text,
          coalesce(
            (
              select string_agg(
                format('%s:%s', soc.position, soc.course_id::text),
                ',' order by soc.position
              )
              from app.special_offer_courses as soc
              where soc.special_offer_id = p_special_offer_id
            ),
            ''
          )
        ),
        'UTF8'
      )
    ),
    'hex'
  );
$$;

comment on function app.compute_special_offer_state_hash(uuid, uuid, integer, text, text, text, text) is
  'Canonical Special Offer hash function. The hash is derived from teacher_id, price_amount_cents, price_currency, normalized product_title, normalized product_description, normalized product_tagline, and ordered selected courses.';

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
  new.lifecycle_status := coalesce(new.lifecycle_status, 'active');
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

  if new.lifecycle_status in ('stopped', 'archived') then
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

comment on function app.apply_special_offer_state_hash() is
  'Canonical Special Offer state-hash/invalidation guard. Price, currency, product-surface, or selected-course changes clear Phase 4B prepare/sellable state; sellable requires product_title and a current ready composite image.';

create or replace function app.assert_special_offer_course_set(
  p_special_offer_id uuid
)
returns void
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_teacher_id uuid;
  v_price_amount_cents integer;
  v_price_currency text;
  v_product_title text;
  v_product_description text;
  v_product_tagline text;
  v_state_hash text;
  v_expected_hash text;
  v_course_count integer;
  v_min_position integer;
  v_max_position integer;
  v_distinct_positions integer;
  v_cross_teacher_count integer;
begin
  if p_special_offer_id is null then
    return;
  end if;

  select so.teacher_id,
         so.price_amount_cents,
         so.price_currency,
         so.product_title,
         so.product_description,
         so.product_tagline,
         so.state_hash,
         count(soc.id)::integer,
         min(soc.position)::integer,
         max(soc.position)::integer,
         count(distinct soc.position)::integer,
         count(*) filter (
           where soc.id is not null
             and c.teacher_id is distinct from so.teacher_id
         )::integer
    into v_teacher_id,
         v_price_amount_cents,
         v_price_currency,
         v_product_title,
         v_product_description,
         v_product_tagline,
         v_state_hash,
         v_course_count,
         v_min_position,
         v_max_position,
         v_distinct_positions,
         v_cross_teacher_count
  from app.special_offers as so
  left join app.special_offer_courses as soc
    on soc.special_offer_id = so.id
  left join app.courses as c
    on c.id = soc.course_id
  where so.id = p_special_offer_id
  group by so.id,
           so.teacher_id,
           so.price_amount_cents,
           so.price_currency,
           so.product_title,
           so.product_description,
           so.product_tagline,
           so.state_hash;

  if not found then
    return;
  end if;

  if v_course_count < 1 or v_course_count > 5 then
    raise exception 'special offers require 1..5 selected courses';
  end if;

  if v_min_position <> 1
     or v_max_position <> v_course_count
     or v_distinct_positions <> v_course_count then
    raise exception 'special_offer_courses positions must be contiguous from 1 for offer %',
      p_special_offer_id;
  end if;

  if v_cross_teacher_count > 0 then
    raise exception 'special-offer courses must all belong to the offer teacher';
  end if;

  v_expected_hash := app.compute_special_offer_state_hash(
    p_special_offer_id,
    v_teacher_id,
    v_price_amount_cents,
    v_price_currency,
    v_product_title,
    v_product_description,
    v_product_tagline
  );

  if v_state_hash is distinct from v_expected_hash then
    raise exception 'special_offer.state_hash must match teacher, price, currency, product surface, and ordered selected courses';
  end if;
end;
$$;

comment on function app.assert_special_offer_course_set(uuid) is
  'Deferred Special Offer course-set assertion. The accepted state hash includes teacher, price amount, price currency, normalized product surface, and ordered selected courses.';

update app.special_offers as so
   set state_hash = app.compute_special_offer_state_hash(
         so.id,
         so.teacher_id,
         so.price_amount_cents,
         so.price_currency,
         so.product_title,
         so.product_description,
         so.product_tagline
       ),
       sellable = false,
       prepared_state_hash = null,
       prepared_at = null,
       active_stripe_price_id = null,
       updated_at = clock_timestamp()
 where so.state_hash is distinct from app.compute_special_offer_state_hash(
         so.id,
         so.teacher_id,
         so.price_amount_cents,
         so.price_currency,
         so.product_title,
         so.product_description,
         so.product_tagline
       );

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
  ) as product_surface_ready_for_discovery
from readiness;

alter view app.special_offer_prepare_readiness_surface
  set (security_invoker = true);

comment on table app.special_offers is
  'Canonical Special Offer domain state. Phase 4B owns teacher binding, product-surface draft content, price truth, deterministic state hash, prepare freshness, provider mapping readiness, sellable state, and passive stop/archive compatibility only.';

comment on column app.special_offers.product_title is
  'Nullable draft Special Offer product title. Backend-owned DB domain content after validation/normalization. Required before compositor v2 output or prepare may make an offer sellable; no selected-course-title fallback is allowed.';

comment on column app.special_offers.product_description is
  'Nullable draft Special Offer product description. Backend-owned DB domain content after validation/normalization. Required before future public discovery or product-card rendering; not rendered inside the initial compositor v2 generated image.';

comment on column app.special_offers.product_tagline is
  'Optional nullable Special Offer product tagline. Backend-owned DB domain content after validation/normalization. Missing tagline omits tagline rendering deterministically and must not create fallback copy.';

comment on column app.special_offers.state_hash is
  'Deterministic SHA-256 over teacher_id, price_amount_cents, price_currency, normalized product_title, normalized product_description, normalized product_tagline, and ordered selected courses. Image and prepare freshness exist only when their captured hashes match this current hash.';

comment on view app.special_offer_prepare_readiness_surface is
  'Backend-readable Phase 4B readiness projection. Product-surface readiness is projected from backend-owned product_title/product_description; checkout_ready remains projection-only and checkout_available remains false in Phase 4B.';
