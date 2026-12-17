alter table app.special_offers
  add column prepared_commerce_terms_hash text,
  add column commerce_prepared_at timestamptz;

alter table app.special_offers
  add constraint special_offers_prepared_commerce_evidence_check
  check (
    (
      prepared_commerce_terms_hash is null
      and commerce_prepared_at is null
    )
    or (
      prepared_commerce_terms_hash ~ '^[0-9a-f]{64}$'
      and commerce_prepared_at is not null
    )
  );

alter table app.special_offer_stripe_price_mappings
  add column commerce_terms_hash text;

alter table app.special_offer_stripe_price_mappings
  add constraint special_offer_stripe_price_mappings_commerce_hash_check
  check (
    commerce_terms_hash is null
    or commerce_terms_hash ~ '^[0-9a-f]{64}$'
  );

create index special_offer_stripe_price_mappings_commerce_idx
  on app.special_offer_stripe_price_mappings (
    special_offer_id,
    commerce_terms_hash,
    mapped_at desc
  )
  where commerce_terms_hash is not null;

create or replace function app.reject_special_offer_stripe_price_mapping_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_op = 'UPDATE'
     and old.commerce_terms_hash is null
     and new.commerce_terms_hash ~ '^[0-9a-f]{64}$'
     and row(
       new.id,
       new.special_offer_id,
       new.stripe_product_id,
       new.stripe_price_id,
       new.price_amount_cents,
       new.price_currency,
       new.state_hash,
       new.mapped_at,
       new.created_at
     ) is not distinct from row(
       old.id,
       old.special_offer_id,
       old.stripe_product_id,
       old.stripe_price_id,
       old.price_amount_cents,
       old.price_currency,
       old.state_hash,
       old.mapped_at,
       old.created_at
     ) then
    return new;
  end if;
  raise exception 'special_offer_stripe_price_mappings rows are append-only';
end;
$$;

alter table app.special_offer_composite_image_outputs
  add column rendered_facts_hash text,
  add column rendered_facts_hash_version text;

alter table app.special_offer_composite_image_outputs
  add constraint special_offer_composite_outputs_rendered_facts_check
  check (
    (
      rendered_facts_hash is null
      and rendered_facts_hash_version is null
    )
    or (
      rendered_facts_hash ~ '^[0-9a-f]{64}$'
      and btrim(rendered_facts_hash_version) <> ''
    )
  );

create table if not exists app.special_offer_direct_product_description_moderation_events (
  id uuid not null default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  special_offer_id uuid not null,
  normalized_text text not null,
  normalized_text_hash text not null,
  normalization_version text not null default 'special_offer_product_surface_v1',
  moderation_policy_version text not null,
  moderation_status text not null,
  moderation_reason_code text,
  moderation_provider text,
  moderation_provider_version text,
  moderation_payload_hash text,
  actor_subject_id uuid not null,
  request_id text,
  occurred_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_direct_description_moderation_pkey primary key (id),
  constraint special_offer_direct_description_moderation_offer_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_direct_description_moderation_actor_fkey
    foreign key (actor_subject_id) references app.auth_subjects (user_id),
  constraint special_offer_direct_description_moderation_text_check
    check (
      normalized_text = btrim(normalized_text)
      and char_length(normalized_text) between 1 and 600
      and normalized_text !~ '[[:cntrl:]]'
    ),
  constraint special_offer_direct_description_moderation_hash_check
    check (normalized_text_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_direct_description_moderation_hash_match_check
    check (
      normalized_text_hash = encode(
        sha256(convert_to(normalized_text, 'UTF8')),
        'hex'
      )
    ),
  constraint special_offer_direct_description_moderation_normalization_check
    check (normalization_version = 'special_offer_product_surface_v1'),
  constraint special_offer_direct_description_moderation_policy_check
    check (btrim(moderation_policy_version) <> ''),
  constraint special_offer_direct_description_moderation_status_check
    check (moderation_status in ('approved', 'rejected', 'blocked', 'error')),
  constraint special_offer_direct_description_moderation_reason_check
    check (
      moderation_reason_code is null
      or btrim(moderation_reason_code) <> ''
    ),
  constraint special_offer_direct_description_moderation_provider_check
    check (
      moderation_provider is null
      or btrim(moderation_provider) <> ''
    ),
  constraint special_offer_direct_description_moderation_provider_version_check
    check (
      moderation_provider_version is null
      or btrim(moderation_provider_version) <> ''
    ),
  constraint special_offer_direct_description_moderation_payload_hash_check
    check (
      moderation_payload_hash is null
      or moderation_payload_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint special_offer_direct_description_moderation_request_check
    check (request_id is null or btrim(request_id) <> ''),
  constraint special_offer_direct_description_moderation_metadata_check
    check (
      jsonb_typeof(metadata) = 'object'
      and pg_column_size(metadata) <= 16384
    )
);

create unique index special_offer_direct_description_moderation_request_key
  on app.special_offer_direct_product_description_moderation_events (
    special_offer_id,
    request_id
  )
  where request_id is not null;

create index special_offer_direct_description_moderation_lookup_idx
  on app.special_offer_direct_product_description_moderation_events (
    special_offer_id,
    normalized_text_hash,
    event_sequence desc
  );

create or replace function app.reject_special_offer_direct_description_moderation_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_direct_product_description_moderation_events rows are append-only';
end;
$$;

create trigger special_offer_direct_description_moderation_append_only
before update or delete
on app.special_offer_direct_product_description_moderation_events
for each row
execute function app.reject_special_offer_direct_description_moderation_mutation();

alter table app.special_offer_direct_product_description_moderation_events
  enable row level security;

revoke all on table app.special_offer_direct_product_description_moderation_events
  from public, anon, authenticated;
grant select, insert
  on table app.special_offer_direct_product_description_moderation_events
  to service_role;

revoke all
  on sequence app.special_offer_direct_product_description_mod_event_sequence_seq
  from public, anon, authenticated;
grant usage, select
  on sequence app.special_offer_direct_product_description_mod_event_sequence_seq
  to service_role;

revoke all on function app.reject_special_offer_direct_description_moderation_mutation()
  from public;

alter table app.teacher_offer_campaign_content_generations
  add column package_description_source_kind text not null
    default 'selected_package_description_binding',
  add column package_description_text_snapshot text,
  add column package_description_binding_event_id uuid,
  add column package_description_moderation_event_id uuid,
  add column direct_product_description_moderation_event_id uuid;

alter table app.teacher_offer_campaign_content_generations
  alter column package_description_generation_id drop not null,
  alter column package_description_input_hash drop not null;

alter table app.teacher_offer_campaign_content_generations
  drop constraint teacher_offer_campaign_content_generations_input_schema_check,
  drop constraint teacher_offer_campaign_content_generations_package_hashes_check;

alter table app.teacher_offer_campaign_content_generations
  add constraint teacher_offer_campaign_content_generations_input_schema_check
    check (
      input_schema_version in (
        'teacher_offer_campaign_occurrence_sequence_input_v1',
        'teacher_offer_campaign_occurrence_sequence_input_v2'
      )
    ),
  add constraint teacher_offer_campaign_content_generations_source_kind_check
    check (
      package_description_source_kind in (
        'selected_package_description_binding',
        'direct_product_description'
      )
    ),
  add constraint teacher_offer_campaign_content_generations_package_hashes_check
    check (
      package_description_text_hash ~ '^[0-9a-f]{64}$'
      and (
        package_description_input_hash is null
        or package_description_input_hash ~ '^[0-9a-f]{64}$'
      )
    ),
  add constraint teacher_offer_campaign_content_generations_source_shape_check
    check (
      (
        input_schema_version = 'teacher_offer_campaign_occurrence_sequence_input_v1'
        and package_description_source_kind = 'selected_package_description_binding'
        and package_description_generation_id is not null
        and package_description_input_hash is not null
        and package_description_binding_event_id is null
        and package_description_moderation_event_id is null
        and direct_product_description_moderation_event_id is null
      )
      or (
        input_schema_version = 'teacher_offer_campaign_occurrence_sequence_input_v2'
        and package_description_text_snapshot is not null
        and char_length(btrim(package_description_text_snapshot)) between 1 and 4000
        and package_description_text_snapshot !~ '[[:cntrl:]]'
        and package_description_text_hash = encode(
          sha256(convert_to(package_description_text_snapshot, 'UTF8')),
          'hex'
        )
        and (
          (
            package_description_source_kind = 'selected_package_description_binding'
            and package_description_generation_id is not null
            and package_description_input_hash is not null
            and package_description_binding_event_id is not null
            and package_description_moderation_event_id is not null
            and direct_product_description_moderation_event_id is null
          )
          or (
            package_description_source_kind = 'direct_product_description'
            and package_description_generation_id is null
            and package_description_input_hash is null
            and package_description_binding_event_id is null
            and package_description_moderation_event_id is null
            and direct_product_description_moderation_event_id is not null
          )
        )
      )
    ),
  add constraint teacher_offer_campaign_content_generations_package_binding_fkey
    foreign key (package_description_binding_event_id)
    references app.special_offer_package_description_binding_events (id),
  add constraint teacher_offer_campaign_content_generations_package_moderation_fkey
    foreign key (package_description_moderation_event_id)
    references app.special_offer_package_description_moderation_events (id),
  add constraint teacher_offer_campaign_content_generations_direct_moderation_fkey
    foreign key (direct_product_description_moderation_event_id)
    references app.special_offer_direct_product_description_moderation_events (id);

create or replace function app.compute_special_offer_commerce_terms_hash(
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
        jsonb_build_array(
          'special_offer_commerce_terms_v1',
          p_special_offer_id::text,
          p_teacher_id::text,
          p_price_amount_cents,
          lower(btrim(p_price_currency)),
          coalesce(
            (
              select jsonb_agg(soc.course_id::text order by soc.position)
              from app.special_offer_courses as soc
              where soc.special_offer_id = p_special_offer_id
            ),
            '[]'::jsonb
          )
        )::text,
        'UTF8'
      )
    ),
    'hex'
  );
$$;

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
        jsonb_build_array(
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
        )::text,
        'UTF8'
      )
    ),
    'hex'
  )
  from app.special_offers as so
  left join app.special_offer_key_art_current_binding as cb
    on cb.special_offer_id = so.id
  where so.id = p_special_offer_id;
$$;

revoke all on function app.compute_special_offer_commerce_terms_hash(uuid, uuid, integer, text)
  from public;
grant execute on function app.compute_special_offer_commerce_terms_hash(uuid, uuid, integer, text)
  to service_role;
revoke all on function app.compute_special_offer_composite_rendered_facts_hash(uuid, text, integer, integer)
  from public;
grant execute on function app.compute_special_offer_composite_rendered_facts_hash(uuid, text, integer, integer)
  to service_role;

create or replace function app.apply_special_offer_state_hash()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_next_state_hash text;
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

  if new.lifecycle_status = 'archived' then
    new.sellable := false;
  end if;

  if new.sellable is true and new.product_title is null then
    raise exception 'sellable special offer requires product_title';
  end if;

  new.updated_at := clock_timestamp();
  new.state_hash := v_next_state_hash;
  return new;
end;
$$;

revoke all on function app.apply_special_offer_state_hash() from public;

alter table app.special_offers
  drop constraint special_offers_phase4b_sellable_readiness_check;

alter table app.special_offers
  add constraint special_offers_phase4b_sellable_readiness_check
  check (
    sellable = false
    or (
      lifecycle_status in ('prepared', 'active')
      and stripe_product_id is not null
      and btrim(stripe_product_id) <> ''
      and active_stripe_price_id is not null
      and btrim(active_stripe_price_id) <> ''
    )
  );

create or replace function app.guard_teacher_offer_campaign_generation_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_source_valid boolean := false;
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign generation evidence is retained';
  end if;

  if tg_op = 'UPDATE' and row(
       new.id,
       new.campaign_id,
       new.request_id,
       new.actor_subject_id,
       new.request_origin,
       new.generation_profile,
       new.input_schema_version,
       new.input_payload,
       new.input_hash,
       new.schedule_revision,
       new.schedule_hash,
       new.package_description_generation_id,
       new.package_description_input_hash,
       new.package_description_text_hash,
       new.package_description_source_kind,
       new.package_description_text_snapshot,
       new.package_description_binding_event_id,
       new.package_description_moderation_event_id,
       new.direct_product_description_moderation_event_id,
       new.accepted_at,
       new.created_at
     ) is distinct from row(
       old.id,
       old.campaign_id,
       old.request_id,
       old.actor_subject_id,
       old.request_origin,
       old.generation_profile,
       old.input_schema_version,
       old.input_payload,
       old.input_hash,
       old.schedule_revision,
       old.schedule_hash,
       old.package_description_generation_id,
       old.package_description_input_hash,
       old.package_description_text_hash,
       old.package_description_source_kind,
       old.package_description_text_snapshot,
       old.package_description_binding_event_id,
       old.package_description_moderation_event_id,
       old.direct_product_description_moderation_event_id,
       old.accepted_at,
       old.created_at
     ) then
    raise exception 'teacher offer campaign generation input is immutable';
  end if;

  if tg_op = 'UPDATE'
     and old.request_status in ('completed', 'partial', 'failed', 'stale')
     and new.request_status is distinct from old.request_status then
    raise exception 'teacher offer campaign generation is terminal';
  end if;

  if new.input_schema_version = 'teacher_offer_campaign_occurrence_sequence_input_v2' then
    if new.package_description_source_kind = 'selected_package_description_binding' then
      select exists (
        select 1
        from app.teacher_offer_campaigns as campaign
        join app.special_offer_package_description_binding_events as binding
          on binding.id = new.package_description_binding_event_id
         and binding.special_offer_id = campaign.special_offer_id
         and binding.generation_id = new.package_description_generation_id
         and binding.binding_status = 'bound'
        join app.special_offer_package_description_generations as generation
          on generation.id = binding.generation_id
         and generation.input_hash = new.package_description_input_hash
         and generation.generated_text = new.package_description_text_snapshot
         and generation.generated_text_hash = new.package_description_text_hash
        join app.special_offer_package_description_moderation_events as moderation
          on moderation.id = new.package_description_moderation_event_id
         and moderation.generation_id = generation.id
         and moderation.moderation_status = 'approved'
        where campaign.id = new.campaign_id
      ) into v_source_valid;
    elsif new.package_description_source_kind = 'direct_product_description' then
      select exists (
        select 1
        from app.teacher_offer_campaigns as campaign
        join app.special_offers as offer
          on offer.id = campaign.special_offer_id
         and offer.product_description = new.package_description_text_snapshot
         and encode(
               sha256(convert_to(offer.product_description, 'UTF8')),
               'hex'
             ) = new.package_description_text_hash
        join app.special_offer_direct_product_description_moderation_events as moderation
          on moderation.id = new.direct_product_description_moderation_event_id
         and moderation.special_offer_id = campaign.special_offer_id
         and moderation.moderation_status = 'approved'
         and moderation.normalized_text = new.package_description_text_snapshot
         and moderation.normalized_text_hash = new.package_description_text_hash
        where campaign.id = new.campaign_id
      ) into v_source_valid;
    end if;

    if v_source_valid is not true then
      raise exception 'teacher offer campaign generation package-description source evidence is invalid';
    end if;
  end if;

  if tg_op = 'UPDATE' then
    new.updated_at := clock_timestamp();
  end if;
  return new;
end;
$$;

revoke all on function app.guard_teacher_offer_campaign_generation_write()
  from public;

create or replace view app.special_offer_usable_data_readiness
with (security_barrier = true)
as
with latest_key_art_selection as (
  select distinct on (binding.special_offer_id)
    binding.special_offer_id,
    binding.generation_id,
    binding.binding_status
  from app.special_offer_key_art_binding_events as binding
  order by binding.special_offer_id, binding.event_sequence desc
),
latest_key_art_moderation as (
  select distinct on (moderation.generation_id)
    moderation.generation_id,
    moderation.moderation_status
  from app.special_offer_key_art_moderation_events as moderation
  order by moderation.generation_id, moderation.event_sequence desc
),
latest_package_selection as (
  select distinct on (binding.special_offer_id)
    binding.special_offer_id,
    binding.id as binding_event_id,
    binding.generation_id,
    binding.binding_status
  from app.special_offer_package_description_binding_events as binding
  order by binding.special_offer_id, binding.event_sequence desc
),
latest_package_moderation as (
  select distinct on (moderation.generation_id)
    moderation.generation_id,
    moderation.moderation_status
  from app.special_offer_package_description_moderation_events as moderation
  order by moderation.generation_id, moderation.event_sequence desc
),
selected_package as (
  select
    current_binding.special_offer_id,
    current_binding.generation_id,
    current_binding.generated_text,
    current_binding.generated_text_hash,
    current_binding.input_hash,
    current_binding.prompt_template_version,
    current_binding.prompt_template_hash,
    current_binding.runtime_language,
    selection.binding_event_id,
    moderation.id as moderation_event_id,
    generation.provider_name,
    generation.metadata
  from app.special_offer_package_description_current_binding as current_binding
  join latest_package_selection as selection
    on selection.special_offer_id = current_binding.special_offer_id
   and selection.binding_status = 'bound'
   and selection.generation_id = current_binding.generation_id
  join app.special_offer_package_description_generations as generation
    on generation.id = current_binding.generation_id
  join lateral (
    select event.id
    from app.special_offer_package_description_moderation_events as event
    where event.generation_id = current_binding.generation_id
    order by event.event_sequence desc
    limit 1
  ) as moderation on true
),
offer_facts as (
  select
    offer.*,
    app.compute_special_offer_commerce_terms_hash(
      offer.id,
      offer.teacher_id,
      offer.price_amount_cents,
      offer.price_currency
    ) as commerce_terms_hash,
    output.id as active_output_id,
    output.media_asset_id as active_media_asset_id,
    output.compositor_version as active_compositor_version,
    output.output_width as active_output_width,
    output.output_height as active_output_height,
    output.source_art_generation_id as active_output_source_art_generation_id,
    output.rendered_facts_hash,
    output.rendered_facts_hash_version,
    output_media.content_hash as active_output_media_content_hash,
    output_media.playback_object_path as active_output_playback_object_path,
    output_media.state::text as active_output_media_state,
    key_art.generation_id as active_source_art_generation_id,
    key_art.source_art_profile as active_source_art_profile,
    key_art.source_art_input_hash as active_source_art_input_hash,
    key_art.source_media_asset_id as usable_image_media_asset_id,
    key_art.source_media_content_hash as usable_image_content_hash,
    key_art.source_media_playback_object_path as usable_image_playback_object_path,
    key_art.provider_name as usable_image_provider_name,
    key_art_selection.binding_status as key_art_selection_status,
    key_art_moderation.moderation_status as key_art_selection_moderation_status,
    package_selection.binding_status as package_selection_status,
    selected_package.generation_id as package_description_generation_id,
    selected_package.generated_text as selected_package_text,
    selected_package.generated_text_hash as selected_package_text_hash,
    selected_package.input_hash as package_description_input_hash,
    selected_package.prompt_template_version as package_description_prompt_template_version,
    selected_package.prompt_template_hash as package_description_prompt_template_hash,
    selected_package.runtime_language as package_description_runtime_language,
    selected_package.binding_event_id as package_description_binding_event_id,
    selected_package.moderation_event_id as package_description_moderation_event_id,
    selected_package.provider_name as package_description_provider_name,
    selected_package.metadata as package_description_metadata,
    package_moderation.moderation_status
      as package_description_selection_moderation_status,
    direct_moderation.id as direct_moderation_event_id,
    direct_moderation.normalized_text as direct_moderated_text,
    direct_moderation.normalized_text_hash as direct_moderated_text_hash,
    direct_moderation.moderation_status as direct_moderation_status,
    price_mapping.id as active_price_mapping_id,
    price_mapping.commerce_terms_hash as active_mapping_commerce_terms_hash
  from app.special_offers as offer
  left join app.special_offer_composite_image_outputs as output
    on output.special_offer_id = offer.id
  left join app.media_assets as output_media
    on output_media.id = output.media_asset_id
  left join app.special_offer_key_art_current_binding as key_art
    on key_art.special_offer_id = offer.id
  left join latest_key_art_selection as key_art_selection
    on key_art_selection.special_offer_id = offer.id
  left join latest_key_art_moderation as key_art_moderation
    on key_art_moderation.generation_id = key_art_selection.generation_id
  left join latest_package_selection as package_selection
    on package_selection.special_offer_id = offer.id
  left join selected_package
    on selected_package.special_offer_id = offer.id
  left join latest_package_moderation as package_moderation
    on package_moderation.generation_id = package_selection.generation_id
  left join lateral (
    select moderation.*
    from app.special_offer_direct_product_description_moderation_events as moderation
    where moderation.special_offer_id = offer.id
      and offer.product_description is not null
      and moderation.normalized_text_hash = encode(
        sha256(convert_to(offer.product_description, 'UTF8')),
        'hex'
      )
    order by moderation.event_sequence desc
    limit 1
  ) as direct_moderation on true
  left join app.special_offer_stripe_price_mappings as price_mapping
    on price_mapping.special_offer_id = offer.id
   and price_mapping.stripe_product_id = offer.stripe_product_id
   and price_mapping.stripe_price_id = offer.active_stripe_price_id
   and price_mapping.price_amount_cents = offer.price_amount_cents
   and price_mapping.price_currency = lower(btrim(offer.price_currency))
),
resolved as (
  select
    facts.*,
    (facts.usable_image_media_asset_id is not null) as usable_selected_key_art,
    case
      when facts.usable_image_media_asset_id is null then null
      when facts.usable_image_provider_name = 'teacher_upload' then 'teacher_upload'
      else 'generated'
    end as usable_image_source_kind,
    case
      when facts.usable_image_media_asset_id is not null then null
      when facts.key_art_selection_status is null
        then 'special_offer_image_missing'
      when facts.key_art_selection_status <> 'bound'
        then 'special_offer_image_unbound'
      when facts.key_art_selection_moderation_status in ('rejected', 'blocked')
        then 'special_offer_image_moderation_rejected'
      else 'special_offer_image_invalid'
    end as image_failure_reason,
    case
      when facts.package_selection_status = 'bound'
        then facts.package_description_generation_id is not null
      else (
        facts.product_description is not null
        and facts.direct_moderation_event_id is not null
        and facts.direct_moderation_status = 'approved'
        and facts.direct_moderated_text = facts.product_description
        and facts.direct_moderated_text_hash = encode(
          sha256(convert_to(facts.product_description, 'UTF8')),
          'hex'
        )
      )
    end as usable_package_description,
    case
      when facts.package_selection_status = 'bound'
       and facts.package_description_generation_id is not null
        then 'selected_package_description_binding'
      when facts.package_selection_status is distinct from 'bound'
       and facts.direct_moderation_event_id is not null
       and facts.direct_moderation_status = 'approved'
        then 'direct_product_description'
      else null
    end as package_description_source_kind,
    case
      when facts.package_selection_status = 'bound'
        then facts.selected_package_text
      when facts.package_selection_status is distinct from 'bound'
        then facts.direct_moderated_text
      else null
    end as usable_package_description_text,
    case
      when facts.package_selection_status = 'bound'
        then facts.selected_package_text_hash
      when facts.package_selection_status is distinct from 'bound'
        then facts.direct_moderated_text_hash
      else null
    end as usable_package_description_hash,
    case
      when facts.package_selection_status = 'bound'
       and facts.package_description_generation_id is not null then null
      when facts.package_selection_status = 'bound'
       and facts.package_description_selection_moderation_status
         in ('rejected', 'blocked')
        then 'special_offer_package_description_moderation_rejected'
      when facts.package_selection_status = 'bound'
       and facts.package_description_moderation_event_id is null
        then 'special_offer_package_description_invalid'
      when facts.package_selection_status = 'unbound'
       and (facts.product_description is null or btrim(facts.product_description) = '')
        then 'special_offer_package_description_unbound'
      when facts.product_description is null or btrim(facts.product_description) = ''
        then 'special_offer_package_description_missing'
      when facts.direct_moderation_status in ('rejected', 'blocked')
        then 'special_offer_package_description_moderation_rejected'
      when facts.direct_moderation_event_id is null
        then 'special_offer_package_description_direct_moderation_missing'
      else 'special_offer_package_description_invalid'
    end as package_failure_reason,
    (
      facts.rendered_facts_hash_version = 'special_offer_composite_rendered_facts_v1'
      and facts.rendered_facts_hash = app.compute_special_offer_composite_rendered_facts_hash(
        facts.id,
        facts.active_compositor_version,
        facts.active_output_width,
        facts.active_output_height
      )
      and facts.active_output_media_state = 'ready'
      and facts.active_output_playback_object_path is not null
      and btrim(facts.active_output_playback_object_path) <> ''
      and facts.active_output_media_content_hash ~ '^[0-9a-f]{64}$'
    ) as usable_customer_composite,
    (
      facts.prepared_commerce_terms_hash = facts.commerce_terms_hash
      and facts.commerce_prepared_at is not null
      and facts.stripe_product_id is not null
      and btrim(facts.stripe_product_id) <> ''
      and facts.active_stripe_price_id is not null
      and btrim(facts.active_stripe_price_id) <> ''
      and facts.active_price_mapping_id is not null
      and facts.active_mapping_commerce_terms_hash = facts.commerce_terms_hash
    ) as commerce_mapping_current
  from offer_facts as facts
)
select
  resolved.*,
  (resolved.lifecycle_status in ('prepared', 'active')) as lifecycle_eligible,
  (resolved.product_title is not null and btrim(resolved.product_title) <> '')
    as title_usable,
  resolved.usable_selected_key_art as usable_image,
  false::boolean as generation_context_stale,
  resolved.usable_customer_composite as composite_current,
  case when resolved.usable_customer_composite then null
    else 'special_offer_composite_stale' end as composite_blocker,
  (
    resolved.stripe_product_id is not null
    and btrim(resolved.stripe_product_id) <> ''
  ) as stripe_product_valid,
  (
    resolved.active_stripe_price_id is not null
    and btrim(resolved.active_stripe_price_id) <> ''
    and resolved.active_price_mapping_id is not null
    and resolved.active_mapping_commerce_terms_hash = resolved.commerce_terms_hash
  ) as active_price_valid,
  resolved.sellable as stored_sellable,
  (
    resolved.lifecycle_status = 'active'
    and resolved.product_title is not null
    and btrim(resolved.product_title) <> ''
    and resolved.usable_selected_key_art
    and resolved.usable_customer_composite
    and resolved.usable_package_description
    and resolved.sellable
    and resolved.commerce_mapping_current
  ) as checkout_ready,
  false::boolean as checkout_available,
  (
    resolved.lifecycle_status = 'active'
    and resolved.product_title is not null
    and btrim(resolved.product_title) <> ''
    and resolved.usable_selected_key_art
    and resolved.usable_package_description
    and resolved.commerce_mapping_current
    and resolved.sellable
  ) as campaign_ready,
  (
    resolved.lifecycle_status = 'active'
    and resolved.product_title is not null
    and btrim(resolved.product_title) <> ''
    and resolved.usable_customer_composite
    and resolved.usable_package_description
  ) as discovery_ready,
  array_remove(array[
    case when resolved.lifecycle_status not in ('prepared', 'active')
      then 'special_offer_lifecycle_ineligible' end,
    case when resolved.product_title is null or btrim(resolved.product_title) = ''
      then 'special_offer_title_missing' end,
    case when not resolved.usable_selected_key_art
      then resolved.image_failure_reason end,
    case when not resolved.usable_package_description
      then resolved.package_failure_reason end,
    case when not resolved.usable_customer_composite
      then 'special_offer_composite_stale' end,
    case when not resolved.commerce_mapping_current
      then 'special_offer_commerce_mapping_stale' end
  ]::text[], null) as blocker_codes,
  array[]::text[] as advisory_codes,
  array_remove(array[
    case when resolved.lifecycle_status <> 'active'
      then 'special_offer_lifecycle_ineligible' end,
    case when resolved.product_title is null or btrim(resolved.product_title) = ''
      then 'special_offer_title_missing' end,
    case when not resolved.usable_selected_key_art
      then resolved.image_failure_reason end,
    case when not resolved.usable_package_description
      then resolved.package_failure_reason end,
    case when not resolved.commerce_mapping_current
      then 'special_offer_commerce_mapping_stale' end,
    case when not resolved.sellable
      then 'special_offer_not_sellable' end
  ]::text[], null) as campaign_blocker_codes,
  case
    when resolved.lifecycle_status not in ('prepared', 'active')
      then 'special_offer_lifecycle_ineligible'
    when resolved.product_title is null or btrim(resolved.product_title) = ''
      then 'special_offer_title_missing'
    when not resolved.usable_selected_key_art
      then resolved.image_failure_reason
    when not resolved.usable_package_description
      then resolved.package_failure_reason
    when not resolved.usable_customer_composite
      then 'special_offer_composite_stale'
    when not resolved.commerce_mapping_current
      then 'special_offer_commerce_mapping_stale'
    else null
  end as primary_blocker
from resolved;

alter view app.special_offer_usable_data_readiness
  set (security_invoker = true);

revoke all on table app.special_offer_usable_data_readiness
  from public, anon, authenticated;
grant select on table app.special_offer_usable_data_readiness to service_role;

create or replace view app.special_offer_prepare_readiness_surface
with (security_barrier = true)
as
select
  readiness.id as special_offer_id,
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
  readiness.usable_customer_composite as image_current,
  readiness.checkout_ready,
  readiness.checkout_available,
  readiness.product_title,
  readiness.product_description,
  readiness.product_tagline,
  (readiness.product_title is not null) as product_title_ready,
  readiness.usable_package_description as product_description_ready,
  (readiness.product_title is not null) as product_surface_ready_for_prepare,
  (
    readiness.product_title is not null
    and readiness.usable_package_description
  ) as product_surface_ready_for_discovery,
  readiness.active_compositor_version,
  readiness.active_output_width,
  readiness.active_output_height,
  case
    when readiness.active_output_width is not null
     and readiness.active_output_height > 0
      then round(
        readiness.active_output_width::numeric
          / readiness.active_output_height::numeric,
        6
      )
    else null
  end as active_output_aspect_ratio,
  readiness.active_output_source_art_generation_id,
  readiness.active_source_art_generation_id,
  readiness.active_source_art_profile,
  readiness.active_source_art_input_hash,
  readiness.package_description_generation_id,
  readiness.package_description_input_hash,
  readiness.package_description_prompt_template_version,
  readiness.package_description_prompt_template_hash,
  readiness.selected_package_text_hash as package_description_generated_text_hash,
  readiness.package_description_runtime_language,
  readiness.commerce_terms_hash,
  readiness.prepared_commerce_terms_hash,
  readiness.commerce_prepared_at,
  readiness.commerce_mapping_current,
  readiness.usable_selected_key_art,
  readiness.usable_image_source_kind,
  readiness.usable_image_media_asset_id,
  readiness.usable_image_content_hash,
  readiness.usable_image_playback_object_path,
  readiness.usable_customer_composite,
  readiness.package_description_source_kind,
  readiness.usable_package_description,
  readiness.usable_package_description_text,
  readiness.usable_package_description_hash,
  readiness.package_description_binding_event_id,
  readiness.package_description_moderation_event_id,
  readiness.direct_moderation_event_id as direct_product_description_moderation_event_id,
  readiness.campaign_ready,
  readiness.discovery_ready,
  readiness.blocker_codes,
  readiness.advisory_codes,
  readiness.lifecycle_eligible,
  readiness.title_usable,
  readiness.usable_image,
  readiness.image_failure_reason,
  readiness.package_failure_reason,
  readiness.generation_context_stale,
  readiness.composite_current,
  readiness.composite_blocker,
  readiness.stripe_product_valid,
  readiness.active_price_valid,
  readiness.stored_sellable,
  readiness.primary_blocker,
  readiness.campaign_blocker_codes
from app.special_offer_usable_data_readiness as readiness;

alter view app.special_offer_prepare_readiness_surface
  set (security_invoker = true);

revoke all on table app.special_offer_prepare_readiness_surface
  from public, anon, authenticated;
grant select on table app.special_offer_prepare_readiness_surface to service_role;
