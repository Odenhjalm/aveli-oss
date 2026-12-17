alter table app.special_offers
  add column if not exists price_currency text not null default 'sek',
  add column if not exists prepared_state_hash text,
  add column if not exists prepared_at timestamptz,
  add column if not exists stripe_product_id text,
  add column if not exists active_stripe_price_id text,
  add column if not exists sellable boolean not null default false,
  add column if not exists lifecycle_status text not null default 'active';

do $$
begin
  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_price_currency_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_price_currency_check
      check (
        price_currency = lower(price_currency)
        and char_length(price_currency) = 3
        and price_currency ~ '^[a-z]{3}$'
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_lifecycle_status_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_lifecycle_status_check
      check (lifecycle_status in ('active', 'stopped', 'archived'));
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_prepared_state_hash_format_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_prepared_state_hash_format_check
      check (
        prepared_state_hash is null
        or prepared_state_hash ~ '^[0-9a-f]{64}$'
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_stripe_product_id_not_blank_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_stripe_product_id_not_blank_check
      check (
        stripe_product_id is null
        or btrim(stripe_product_id) <> ''
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_active_stripe_price_id_not_blank_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_active_stripe_price_id_not_blank_check
      check (
        active_stripe_price_id is null
        or btrim(active_stripe_price_id) <> ''
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_stopped_archived_not_sellable_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_stopped_archived_not_sellable_check
      check (
        lifecycle_status not in ('stopped', 'archived')
        or sellable = false
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_phase4b_sellable_readiness_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_phase4b_sellable_readiness_check
      check (
        sellable = false
        or (
          lifecycle_status = 'active'
          and prepared_state_hash is not null
          and prepared_state_hash = state_hash
          and prepared_at is not null
          and stripe_product_id is not null
          and btrim(stripe_product_id) <> ''
          and active_stripe_price_id is not null
          and btrim(active_stripe_price_id) <> ''
        )
      );
  end if;
end $$;

create unique index if not exists special_offers_one_active_sellable_per_teacher_idx
  on app.special_offers (teacher_id)
  where lifecycle_status = 'active'
    and sellable is true;

create unique index if not exists special_offers_stripe_product_id_key
  on app.special_offers (stripe_product_id)
  where stripe_product_id is not null;

create unique index if not exists special_offers_active_stripe_price_id_key
  on app.special_offers (active_stripe_price_id)
  where active_stripe_price_id is not null;

create index if not exists special_offers_teacher_lifecycle_updated_idx
  on app.special_offers (teacher_id, lifecycle_status, updated_at desc, id desc);

create index if not exists special_offers_prepare_lookup_idx
  on app.special_offers (
    id,
    lifecycle_status,
    sellable,
    prepared_state_hash,
    state_hash
  );

drop function if exists app.compute_special_offer_state_hash(uuid, uuid, integer);

create function app.compute_special_offer_state_hash(
  p_special_offer_id uuid,
  p_teacher_id uuid,
  p_price_amount_cents integer,
  p_price_currency text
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
          'teacher_id=%s|price_amount_cents=%s|price_currency=%s|courses=%s',
          p_teacher_id::text,
          p_price_amount_cents::text,
          lower(btrim(p_price_currency)),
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

comment on function app.compute_special_offer_state_hash(uuid, uuid, integer, text) is
  'Canonical Special Offer hash function. The hash is derived from teacher_id, price_amount_cents, price_currency, and ordered selected courses.';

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

  v_next_state_hash := app.compute_special_offer_state_hash(
    new.id,
    new.teacher_id,
    new.price_amount_cents,
    new.price_currency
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
  'Canonical Special Offer state-hash/invalidation guard. Price, currency, or selected-course changes clear Phase 4B prepare/sellable state; sellable requires a current ready composite image.';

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
    v_price_currency
  );

  if v_state_hash is distinct from v_expected_hash then
    raise exception 'special_offer.state_hash must match teacher, price, currency, and ordered selected courses';
  end if;
end;
$$;

comment on function app.assert_special_offer_course_set(uuid) is
  'Deferred Special Offer course-set assertion. The accepted state hash includes teacher, price amount, price currency, and ordered selected courses.';

update app.special_offers as so
   set state_hash = app.compute_special_offer_state_hash(
         so.id,
         so.teacher_id,
         so.price_amount_cents,
         so.price_currency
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
         so.price_currency
       );

create table if not exists app.special_offer_stripe_price_mappings (
  id uuid not null default gen_random_uuid(),
  special_offer_id uuid not null,
  stripe_product_id text not null,
  stripe_price_id text not null,
  price_amount_cents integer not null,
  price_currency text not null,
  state_hash text not null,
  mapped_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  constraint special_offer_stripe_price_mappings_pkey primary key (id),
  constraint special_offer_stripe_price_mappings_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_stripe_price_mappings_stripe_price_id_key
    unique (stripe_price_id),
  constraint special_offer_stripe_price_mappings_offer_state_price_key
    unique (
      special_offer_id,
      state_hash,
      price_amount_cents,
      price_currency
    ),
  constraint special_offer_stripe_price_mappings_product_id_not_blank_check
    check (btrim(stripe_product_id) <> ''),
  constraint special_offer_stripe_price_mappings_price_id_not_blank_check
    check (btrim(stripe_price_id) <> ''),
  constraint special_offer_stripe_price_mappings_amount_positive_check
    check (price_amount_cents > 0),
  constraint special_offer_stripe_price_mappings_currency_check
    check (
      price_currency = lower(price_currency)
      and char_length(price_currency) = 3
      and price_currency ~ '^[a-z]{3}$'
    ),
  constraint special_offer_stripe_price_mappings_state_hash_format_check
    check (state_hash ~ '^[0-9a-f]{64}$')
);

create index if not exists special_offer_stripe_price_mappings_offer_idx
  on app.special_offer_stripe_price_mappings (
    special_offer_id,
    mapped_at desc,
    id desc
  );

create index if not exists special_offer_stripe_price_mappings_product_idx
  on app.special_offer_stripe_price_mappings (stripe_product_id);

create or replace function app.reject_special_offer_stripe_price_mapping_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_stripe_price_mappings rows are append-only';
end;
$$;

drop trigger if exists special_offer_stripe_price_mappings_append_only
  on app.special_offer_stripe_price_mappings;

create trigger special_offer_stripe_price_mappings_append_only
before update or delete
on app.special_offer_stripe_price_mappings
for each row
execute function app.reject_special_offer_stripe_price_mapping_mutation();

create or replace function app.reject_special_offer_delete()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special offers must be stopped or archived instead of deleted';
end;
$$;

drop trigger if exists special_offers_no_destructive_delete
  on app.special_offers;

create trigger special_offers_no_destructive_delete
before delete
on app.special_offers
for each row
execute function app.reject_special_offer_delete();

create or replace view app.special_offer_prepare_readiness_surface
with (security_barrier = true)
as
with readiness as (
  select
    so.id as special_offer_id,
    so.teacher_id,
    so.price_amount_cents,
    so.price_currency,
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
    and readiness.prepared_state_hash = readiness.state_hash
    and readiness.prepared_at is not null
    and readiness.stripe_product_id is not null
    and btrim(readiness.stripe_product_id) <> ''
    and readiness.active_stripe_price_id is not null
    and btrim(readiness.active_stripe_price_id) <> ''
    and readiness.image_current is true
  ) as checkout_ready,
  false::boolean as checkout_available
from readiness;

alter view app.special_offer_prepare_readiness_surface
  set (security_invoker = true);

comment on table app.special_offers is
  'Canonical Special Offer domain state. Phase 4B owns teacher binding, price truth, deterministic state hash, prepare freshness, provider mapping readiness, sellable state, and passive stop/archive compatibility only.';

comment on column app.special_offers.price_amount_cents is
  'Canonical Special Offer price truth in minor units. Phase 4B prepare may map this amount to provider price readiness but does not activate checkout, orders, payments, settlement, or fulfillment.';

comment on column app.special_offers.price_currency is
  'Canonical Special Offer price currency. Lowercase 3-letter currency code included in the deterministic state hash and backend-authored price projection.';

comment on column app.special_offers.state_hash is
  'Deterministic SHA-256 over teacher_id, price_amount_cents, price_currency, and ordered selected courses. Image and prepare freshness exist only when their captured hashes match this current hash.';

comment on column app.special_offers.prepared_state_hash is
  'Last backend prepare state hash. It must equal state_hash before sellable or checkout-ready projection can be true.';

comment on column app.special_offers.prepared_at is
  'Backend prepare completion timestamp for the current prepared_state_hash. It is readiness evidence only and not checkout activation.';

comment on column app.special_offers.stripe_product_id is
  'Backend-owned Stripe Product mapping for this Special Offer. Provider identifiers are correlation evidence only.';

comment on column app.special_offers.active_stripe_price_id is
  'Backend-owned current Stripe Price mapping for the prepared Special Offer state. Historical mappings are preserved in app.special_offer_stripe_price_mappings.';

comment on column app.special_offers.sellable is
  'Backend-owned Phase 4B sellable state. It can be true only for an active lifecycle row prepared for the current state with provider mapping and current ready composite image.';

comment on column app.special_offers.lifecycle_status is
  'Passive lifecycle compatibility for future stop/archive/replacement flows. Phase 4B supports active, stopped, and archived states without public discovery or checkout activation.';

comment on table app.special_offer_stripe_price_mappings is
  'Append-only Phase 4B audit ledger of Special Offer Stripe Price mappings. It preserves price IDs across amount/currency/state rotation and does not create checkout, order, payment, settlement, fulfillment, or entitlement authority.';

comment on view app.special_offer_prepare_readiness_surface is
  'Backend-readable Phase 4B readiness projection. checkout_ready is derived from sellable, lifecycle, prepare hash, provider mapping, and current ready image; checkout_available remains false in Phase 4B.';
