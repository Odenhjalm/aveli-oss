create table if not exists app.special_offer_package_description_generations (
  id uuid not null default gen_random_uuid(),
  generation_sequence bigint generated always as identity unique,
  special_offer_id uuid not null,
  description_profile text not null default 'special_offer_package_description_v1',
  runtime_language text not null default 'sv-SE',
  input_hash text not null,
  input_payload jsonb not null,
  prompt_template_version text not null,
  prompt_template_hash text not null,
  provider_name text not null,
  provider_model text not null,
  provider_model_version text,
  provider_generation_id text not null,
  generated_text text not null,
  generated_text_hash text not null,
  parent_generation_id uuid,
  created_by_subject_id uuid,
  created_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_package_description_generations_pkey
    primary key (id),
  constraint special_offer_package_description_generations_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_package_description_generations_parent_fkey
    foreign key (parent_generation_id)
    references app.special_offer_package_description_generations (id),
  constraint special_offer_package_description_generations_created_by_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id),
  constraint special_offer_package_description_generations_profile_check
    check (description_profile = 'special_offer_package_description_v1'),
  constraint special_offer_package_description_generations_language_check
    check (runtime_language = 'sv-SE'),
  constraint special_offer_package_description_generations_input_hash_check
    check (input_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_package_description_generations_input_object_check
    check (jsonb_typeof(input_payload) = 'object'),
  constraint special_offer_package_description_generations_prompt_version_check
    check (btrim(prompt_template_version) <> ''),
  constraint special_offer_package_description_generations_prompt_hash_check
    check (prompt_template_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_package_description_generations_provider_name_check
    check (btrim(provider_name) <> ''),
  constraint special_offer_package_description_generations_provider_model_check
    check (btrim(provider_model) <> ''),
  constraint special_offer_package_description_generations_provider_version_check
    check (
      provider_model_version is null
      or btrim(provider_model_version) <> ''
    ),
  constraint special_offer_package_description_generations_provider_id_check
    check (btrim(provider_generation_id) <> ''),
  constraint special_offer_package_description_generations_text_check
    check (
      char_length(btrim(generated_text)) between 80 and 4000
    ),
  constraint special_offer_package_description_generations_text_hash_check
    check (generated_text_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_package_description_generations_text_hash_match_check
    check (
      generated_text_hash = encode(sha256(convert_to(generated_text, 'UTF8')), 'hex')
    ),
  constraint special_offer_package_description_generations_no_self_parent_check
    check (
      parent_generation_id is null
      or parent_generation_id <> id
    ),
  constraint special_offer_package_description_generations_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index if not exists special_offer_package_description_generations_offer_idx
  on app.special_offer_package_description_generations (
    special_offer_id,
    generation_sequence desc
  );

create index if not exists special_offer_package_description_generations_input_idx
  on app.special_offer_package_description_generations (
    special_offer_id,
    description_profile,
    runtime_language,
    input_hash
  );

create index if not exists special_offer_package_description_generations_parent_idx
  on app.special_offer_package_description_generations (parent_generation_id)
  where parent_generation_id is not null;

create or replace function app.reject_special_offer_package_description_generation_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_package_description_generations rows are append-only';
end;
$$;

drop trigger if exists special_offer_package_description_generations_append_only
  on app.special_offer_package_description_generations;

create trigger special_offer_package_description_generations_append_only
before update or delete
on app.special_offer_package_description_generations
for each row
execute function app.reject_special_offer_package_description_generation_mutation();

create table if not exists app.special_offer_package_description_moderation_events (
  id uuid not null default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  generation_id uuid not null,
  moderation_status text not null,
  moderation_reason_code text,
  moderation_provider text,
  moderation_provider_version text,
  moderation_payload_hash text,
  actor_subject_id uuid,
  occurred_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_package_description_moderation_events_pkey
    primary key (id),
  constraint special_offer_package_description_moderation_events_generation_fkey
    foreign key (generation_id)
    references app.special_offer_package_description_generations (id),
  constraint special_offer_package_description_moderation_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id),
  constraint special_offer_package_description_moderation_events_status_check
    check (moderation_status in ('approved', 'rejected', 'blocked', 'error')),
  constraint special_offer_package_description_moderation_events_reason_check
    check (
      moderation_reason_code is null
      or btrim(moderation_reason_code) <> ''
    ),
  constraint special_offer_package_description_moderation_events_provider_check
    check (
      moderation_provider is null
      or btrim(moderation_provider) <> ''
    ),
  constraint special_offer_package_description_moderation_events_provider_version_check
    check (
      moderation_provider_version is null
      or btrim(moderation_provider_version) <> ''
    ),
  constraint special_offer_package_description_moderation_events_payload_hash_check
    check (
      moderation_payload_hash is null
      or moderation_payload_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint special_offer_package_description_moderation_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index if not exists special_offer_package_description_moderation_generation_idx
  on app.special_offer_package_description_moderation_events (
    generation_id,
    event_sequence desc
  );

create index if not exists special_offer_package_description_moderation_status_idx
  on app.special_offer_package_description_moderation_events (
    moderation_status,
    event_sequence desc
  );

create or replace function app.reject_special_offer_package_description_moderation_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_package_description_moderation_events rows are append-only';
end;
$$;

drop trigger if exists special_offer_package_description_moderation_events_append_only
  on app.special_offer_package_description_moderation_events;

create trigger special_offer_package_description_moderation_events_append_only
before update or delete
on app.special_offer_package_description_moderation_events
for each row
execute function app.reject_special_offer_package_description_moderation_event_mutation();

create table if not exists app.special_offer_package_description_binding_events (
  id uuid not null default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  special_offer_id uuid not null,
  generation_id uuid not null,
  binding_status text not null,
  actor_subject_id uuid,
  occurred_at timestamptz not null default now(),
  reason_code text,
  request_id text,
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_package_description_binding_events_pkey
    primary key (id),
  constraint special_offer_package_description_binding_events_offer_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_package_description_binding_events_generation_fkey
    foreign key (generation_id)
    references app.special_offer_package_description_generations (id),
  constraint special_offer_package_description_binding_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id),
  constraint special_offer_package_description_binding_events_status_check
    check (binding_status in ('bound', 'unbound')),
  constraint special_offer_package_description_binding_events_reason_check
    check (
      reason_code is null
      or btrim(reason_code) <> ''
    ),
  constraint special_offer_package_description_binding_events_request_id_check
    check (
      request_id is null
      or btrim(request_id) <> ''
    ),
  constraint special_offer_package_description_binding_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index if not exists special_offer_package_description_binding_events_request_key
  on app.special_offer_package_description_binding_events (special_offer_id, request_id)
  where request_id is not null;

create index if not exists special_offer_package_description_binding_offer_idx
  on app.special_offer_package_description_binding_events (
    special_offer_id,
    event_sequence desc
  );

create index if not exists special_offer_package_description_binding_generation_idx
  on app.special_offer_package_description_binding_events (
    generation_id,
    event_sequence desc
  );

create or replace function app.enforce_special_offer_package_description_binding_event_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_generation_offer_id uuid;
  v_latest_moderation_status text;
begin
  if tg_op in ('UPDATE', 'DELETE') then
    raise exception 'special_offer_package_description_binding_events rows are append-only';
  end if;

  select g.special_offer_id
    into v_generation_offer_id
  from app.special_offer_package_description_generations as g
  where g.id = new.generation_id;

  if not found then
    raise exception 'package-description binding generation % does not exist',
      new.generation_id;
  end if;

  if v_generation_offer_id is distinct from new.special_offer_id then
    raise exception 'package-description binding generation must belong to the same special offer';
  end if;

  if new.binding_status = 'bound' then
    select me.moderation_status
      into v_latest_moderation_status
    from app.special_offer_package_description_moderation_events as me
    where me.generation_id = new.generation_id
    order by me.event_sequence desc
    limit 1;

    if v_latest_moderation_status is distinct from 'approved' then
      raise exception 'only approved package-description generations may be bound';
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists special_offer_package_description_binding_events_contract
  on app.special_offer_package_description_binding_events;

create trigger special_offer_package_description_binding_events_contract
before insert or update or delete
on app.special_offer_package_description_binding_events
for each row
execute function app.enforce_special_offer_package_description_binding_event_contract();

create or replace view app.special_offer_package_description_current_binding
with (security_barrier = true)
as
with latest_binding as (
  select distinct on (be.special_offer_id)
    be.special_offer_id,
    be.generation_id,
    be.binding_status,
    be.event_sequence as binding_event_sequence,
    be.occurred_at as bound_at
  from app.special_offer_package_description_binding_events as be
  order by be.special_offer_id, be.event_sequence desc
),
latest_moderation as (
  select distinct on (me.generation_id)
    me.generation_id,
    me.moderation_status,
    me.event_sequence as moderation_event_sequence,
    me.occurred_at as moderated_at
  from app.special_offer_package_description_moderation_events as me
  order by me.generation_id, me.event_sequence desc
)
select
  lb.special_offer_id,
  g.id as generation_id,
  g.description_profile,
  g.runtime_language,
  g.input_hash,
  g.prompt_template_version,
  g.prompt_template_hash,
  g.provider_name,
  g.provider_model,
  g.provider_model_version,
  g.provider_generation_id,
  g.generated_text,
  g.generated_text_hash,
  lb.binding_event_sequence,
  lm.moderation_event_sequence,
  lm.moderation_status,
  lb.bound_at,
  lm.moderated_at
from latest_binding as lb
join app.special_offer_package_description_generations as g
  on g.id = lb.generation_id
join latest_moderation as lm
  on lm.generation_id = g.id
where lb.binding_status = 'bound'
  and lm.moderation_status = 'approved'
  and g.description_profile = 'special_offer_package_description_v1'
  and g.runtime_language = 'sv-SE'
  and g.input_hash ~ '^[0-9a-f]{64}$'
  and g.prompt_template_hash ~ '^[0-9a-f]{64}$'
  and g.generated_text_hash ~ '^[0-9a-f]{64}$'
  and g.generated_text_hash = encode(sha256(convert_to(g.generated_text, 'UTF8')), 'hex')
  and btrim(g.generated_text) <> '';

alter view app.special_offer_package_description_current_binding
  set (security_invoker = true);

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
      and (
        (
          o.compositor_version = 'legacy_square_v1'
          and o.output_width = 1600
          and o.output_height = 1600
          and o.source_art_generation_id is null
        )
        or (
          o.compositor_version = 'landscape_luxury_v1'
          and o.output_width = 1600
          and o.output_height = 1000
          and o.source_art_generation_id is null
        )
        or (
          o.compositor_version = 'landscape_luxury_hybrid_v1'
          and o.output_width = 1600
          and o.output_height = 1000
          and o.source_art_generation_id is not null
          and cb.generation_id is not null
          and cb.generation_id = o.source_art_generation_id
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

comment on table app.special_offer_package_description_generations is
  'Append-only backend-owned AI package-description artifact lineage for Special Offers. Rows preserve canonical input hash, prompt template identity, provider identity, Swedish generated text, regeneration parent, and generated text hash. Runtime must not mutate these rows or generate text live.';

comment on table app.special_offer_package_description_moderation_events is
  'Append-only moderation evidence for AI-generated Special Offer package descriptions. Only an approved latest moderation event may support current runtime binding.';

comment on table app.special_offer_package_description_binding_events is
  'Append-only current-binding ledger for approved Special Offer package descriptions. Binding is explicit and never caused by frontend synthesis, login, package view reads, or backend startup.';

comment on view app.special_offer_package_description_current_binding is
  'Backend-readable current approved Special Offer package-description binding. Latest unbound events suppress runtime projection; runtime service still verifies the canonical input hash before returning text.';

comment on view app.special_offer_prepare_readiness_surface is
  'Backend-readable Phase 4B readiness projection. Discovery description readiness now requires an approved package-description binding; checkout_available remains false and checkout readiness is not activated by this text lifecycle.';
