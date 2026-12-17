alter type app.media_purpose
  add value if not exists 'special_offer_key_art_source';

alter table app.media_assets
  drop constraint if exists media_assets_ready_canonical_format_matrix_check;

alter table app.media_assets
  add constraint media_assets_ready_canonical_format_matrix_check
  check (
    state <> 'ready'::app.media_state
    or (
      (
        media_type = 'audio'::app.media_type
        and playback_format = 'mp3'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose::text in ('lesson_media', 'lesson_exercise_media')
        and playback_format in ('jpg', 'png')
      )
      or (
        media_type = 'video'::app.media_type
        and purpose::text in ('lesson_media', 'lesson_exercise_media')
        and playback_format = 'hls'
        and playback_object_path = ('media/' || id::text || '/playback/hls/index.m3u8')
      )
      or (
        media_type = 'document'::app.media_type
        and purpose::text in ('lesson_media', 'lesson_exercise_media')
        and playback_format = 'pdf'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose = 'course_cover'::app.media_purpose
        and playback_format = 'jpg'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose = 'profile_media'::app.media_purpose
        and playback_format = 'jpg'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose::text = 'special_offer_composite_image'
        and playback_format = 'jpg'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose::text = 'special_offer_key_art_source'
        and playback_format = 'jpg'
      )
    )
  );

comment on constraint media_assets_ready_canonical_format_matrix_check on app.media_assets is
  'Canonical ready playback-format matrix. Special Offer key-art source media is governed image media and may become ready only as jpg without becoming final composite-image output authority.';

create or replace function app.canonical_worker_transition_media_asset(
  p_media_asset_id uuid,
  p_target_state app.media_state,
  p_playback_object_path text default null,
  p_playback_format text default null,
  p_error_message text default null,
  p_next_retry_at timestamptz default null,
  p_failure_reason text default null,
  p_transitioned_at timestamptz default clock_timestamp()
)
returns app.media_assets
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_asset app.media_assets%rowtype;
  v_playback_format text;
  v_error_message text;
  v_failure_reason text;
  v_is_lesson_or_exercise_video boolean;
  v_is_unsupported_ready_video_failure boolean;
begin
  if p_media_asset_id is null then
    raise exception 'media worker transition requires media_asset_id';
  end if;

  if p_target_state is null then
    raise exception 'media worker transition requires target state';
  end if;

  if p_transitioned_at is null then
    raise exception 'media worker transition requires transitioned_at';
  end if;

  select *
    into v_asset
  from app.media_assets
  where id = p_media_asset_id
  for update;

  if not found then
    raise exception 'media asset % does not exist', p_media_asset_id;
  end if;

  v_is_lesson_or_exercise_video :=
    v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
    and v_asset.media_type = 'video'::app.media_type;

  if p_target_state not in (
    'uploaded'::app.media_state,
    'processing'::app.media_state,
    'ready'::app.media_state,
    'failed'::app.media_state
  ) then
    raise exception 'media worker may transition only to uploaded, processing, ready, or failed';
  end if;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    if p_target_state = 'uploaded'::app.media_state then
      if v_asset.state <> 'pending_upload'::app.media_state then
        raise exception 'media asset % must be pending_upload before uploaded', p_media_asset_id;
      end if;

      if p_playback_object_path is not null
         or p_playback_format is not null
         or p_error_message is not null
         or p_failure_reason is not null
         or p_next_retry_at is not null then
        raise exception 'uploaded transition must not set playback, error, or retry fields';
      end if;

      update app.media_assets
         set state = 'uploaded'::app.media_state,
             error_message = null,
             failure_reason = null,
             failure_timestamp = null,
             processing_locked_at = null,
             next_retry_at = null,
             updated_at = p_transitioned_at
       where id = p_media_asset_id
      returning * into v_asset;

    elsif p_target_state = 'processing'::app.media_state then
      if v_asset.state <> 'uploaded'::app.media_state then
        raise exception 'media asset % must be uploaded before processing', p_media_asset_id;
      end if;

      if p_playback_object_path is not null
         or p_playback_format is not null
         or p_error_message is not null
         or p_failure_reason is not null
         or p_next_retry_at is not null then
        raise exception 'processing transition must not set playback, error, or retry fields';
      end if;

      update app.media_assets
         set state = 'processing'::app.media_state,
             error_message = null,
             failure_reason = null,
             failure_timestamp = null,
             processing_locked_at = p_transitioned_at,
             next_retry_at = null,
             updated_at = p_transitioned_at
       where id = p_media_asset_id
      returning * into v_asset;

    elsif p_target_state = 'ready'::app.media_state then
      if v_asset.purpose::text in (
        'special_offer_composite_image',
        'special_offer_key_art_source'
      ) then
        if p_playback_object_path is null or btrim(p_playback_object_path) = '' then
          raise exception 'ready media requires playback_object_path';
        end if;

        if p_playback_format is null or btrim(p_playback_format) = '' then
          raise exception 'ready media requires playback_format';
        end if;

        v_playback_format := btrim(p_playback_format);

        if v_asset.media_type <> 'image'::app.media_type then
          raise exception 'ready special-offer generated image media requires image media_type';
        end if;

        if v_asset.state <> 'pending_upload'::app.media_state then
          raise exception 'special-offer generated image media asset % must be pending_upload before ready', p_media_asset_id;
        end if;

        if v_playback_format <> 'jpg' then
          raise exception 'ready special-offer generated image media requires playback_format jpg';
        end if;

      else
        if v_asset.state <> 'processing'::app.media_state then
          raise exception 'media asset % must be processing before ready', p_media_asset_id;
        end if;

        if v_is_lesson_or_exercise_video then
          v_playback_format := coalesce(btrim(p_playback_format), '');
          if v_playback_format <> 'hls'
             or p_playback_object_path is null
             or btrim(p_playback_object_path) <> ('media/' || p_media_asset_id::text || '/playback/hls/index.m3u8') then
            update app.media_assets
               set state = 'failed'::app.media_state,
                   playback_object_path = null,
                   playback_format = null,
                   error_message = 'video requires HLS playback',
                   failure_reason = 'unsupported_media_contract',
                   failure_timestamp = p_transitioned_at,
                   processing_locked_at = null,
                   next_retry_at = null,
                   updated_at = p_transitioned_at
             where id = p_media_asset_id
            returning * into v_asset;

            perform pg_catalog.set_config(
              'app.canonical_worker_function_context',
              'off',
              true
            );
            return v_asset;
          end if;
        else
          if p_playback_object_path is null or btrim(p_playback_object_path) = '' then
            raise exception 'ready media requires playback_object_path';
          end if;

          if p_playback_format is null or btrim(p_playback_format) = '' then
            raise exception 'ready media requires playback_format';
          end if;

          v_playback_format := btrim(p_playback_format);
        end if;
      end if;

      if v_asset.media_type = 'audio'::app.media_type
         and v_playback_format <> 'mp3' then
        raise exception 'ready audio media requires playback_format mp3';
      end if;

      if v_asset.purpose = 'course_cover'::app.media_purpose
         and v_asset.media_type = 'image'::app.media_type
         and v_playback_format <> 'jpg' then
        raise exception 'ready course cover media requires playback_format jpg';
      end if;

      if v_asset.purpose = 'profile_media'::app.media_purpose
         and v_asset.media_type = 'image'::app.media_type
         and v_playback_format <> 'jpg' then
        raise exception 'ready profile media image requires playback_format jpg';
      end if;

      if v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
         and v_asset.media_type = 'image'::app.media_type
         and v_playback_format not in ('jpg', 'png') then
        if v_asset.purpose::text = 'lesson_media' then
          raise exception 'ready lesson image media requires playback_format jpg or png';
        end if;
        raise exception 'ready exercise image media requires playback_format jpg or png';
      end if;

      if v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
         and v_asset.media_type = 'video'::app.media_type
         and v_playback_format <> 'hls' then
        if v_asset.purpose::text = 'lesson_media' then
          raise exception 'ready lesson video media requires playback_format hls';
        end if;
        raise exception 'ready exercise video media requires playback_format hls';
      end if;

      if v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
         and v_asset.media_type = 'document'::app.media_type
         and v_playback_format <> 'pdf' then
        if v_asset.purpose::text = 'lesson_media' then
          raise exception 'ready lesson document media requires playback_format pdf';
        end if;
        raise exception 'ready exercise document media requires playback_format pdf';
      end if;

      if not (
        (
          v_asset.media_type = 'audio'::app.media_type
          and v_playback_format = 'mp3'
        )
        or (
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
          and v_playback_format in ('jpg', 'png')
        )
        or (
          v_asset.media_type = 'video'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
          and v_playback_format = 'hls'
          and btrim(p_playback_object_path) = ('media/' || p_media_asset_id::text || '/playback/hls/index.m3u8')
        )
        or (
          v_asset.media_type = 'document'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
          and v_playback_format = 'pdf'
        )
        or (
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose = 'course_cover'::app.media_purpose
          and v_playback_format = 'jpg'
        )
        or (
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose = 'profile_media'::app.media_purpose
          and v_playback_format = 'jpg'
        )
        or (
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose::text in (
            'special_offer_composite_image',
            'special_offer_key_art_source'
          )
          and v_playback_format = 'jpg'
        )
      ) then
        raise exception 'ready media violates canonical playback format matrix';
      end if;

      update app.media_assets
         set state = 'ready'::app.media_state,
             playback_object_path = btrim(p_playback_object_path),
             playback_format = v_playback_format,
             error_message = null,
             failure_reason = null,
             failure_timestamp = null,
             processing_locked_at = null,
             next_retry_at = null,
             updated_at = p_transitioned_at
       where id = p_media_asset_id
      returning * into v_asset;

    elsif p_target_state = 'failed'::app.media_state then
      v_error_message := nullif(btrim(coalesce(p_error_message, '')), '');
      v_failure_reason := nullif(btrim(coalesce(p_failure_reason, '')), '');

      if v_error_message is null and v_failure_reason is null then
        raise exception 'failed media requires failure_reason';
      end if;

      v_error_message := coalesce(v_error_message, v_failure_reason);
      v_failure_reason := coalesce(v_failure_reason, v_error_message);

      v_is_unsupported_ready_video_failure :=
        v_asset.state = 'ready'::app.media_state
        and v_is_lesson_or_exercise_video
        and v_failure_reason = 'unsupported_media_contract';

      if v_asset.state <> 'processing'::app.media_state
         and not v_is_unsupported_ready_video_failure then
        raise exception 'media asset % must be processing before failed', p_media_asset_id;
      end if;

      update app.media_assets
         set state = 'failed'::app.media_state,
             playback_object_path = case
               when v_is_unsupported_ready_video_failure then null
               else playback_object_path
             end,
             playback_format = case
               when v_is_unsupported_ready_video_failure then null
               else playback_format
             end,
             error_message = v_error_message,
             failure_reason = v_failure_reason,
             failure_timestamp = p_transitioned_at,
             processing_locked_at = null,
             next_retry_at = p_next_retry_at,
             updated_at = p_transitioned_at
       where id = p_media_asset_id
      returning * into v_asset;
    end if;

  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_worker_function_context',
        'off',
        true
      );
      raise;
  end;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'off',
    true
  );

  return v_asset;
end;
$$;

comment on function app.canonical_worker_transition_media_asset(
  uuid,
  app.media_state,
  text,
  text,
  text,
  timestamptz,
  text,
  timestamptz
) is
  'Canonical worker authority for media lifecycle transitions. Special Offer final composite and key-art source images may use pending_upload to ready JPG sync-ready flow; lesson and exercise video ready requires HLS.';

revoke all on function app.canonical_worker_transition_media_asset(
  uuid,
  app.media_state,
  text,
  text,
  text,
  timestamptz,
  text,
  timestamptz
) from public;

create table if not exists app.special_offer_key_art_generations (
  id uuid not null default gen_random_uuid(),
  special_offer_id uuid not null,
  source_art_profile text not null default 'special_offer_key_art_source_v1',
  source_art_input_hash text not null,
  prompt_template_version text not null,
  prompt_template_hash text not null,
  provider_name text not null,
  provider_model text not null,
  provider_model_version text,
  provider_generation_id text,
  source_media_asset_id uuid,
  source_media_content_hash text,
  generation_status text not null,
  created_at timestamptz not null default now(),
  completed_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_key_art_generations_pkey primary key (id),
  constraint special_offer_key_art_generations_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_key_art_generations_source_media_asset_id_fkey
    foreign key (source_media_asset_id) references app.media_assets (id),
  constraint special_offer_key_art_generations_profile_check
    check (source_art_profile = 'special_offer_key_art_source_v1'),
  constraint special_offer_key_art_generations_input_hash_check
    check (source_art_input_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_key_art_generations_prompt_template_version_check
    check (btrim(prompt_template_version) <> ''),
  constraint special_offer_key_art_generations_prompt_template_hash_check
    check (prompt_template_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_key_art_generations_provider_name_check
    check (btrim(provider_name) <> ''),
  constraint special_offer_key_art_generations_provider_model_check
    check (btrim(provider_model) <> ''),
  constraint special_offer_key_art_generations_provider_model_version_check
    check (
      provider_model_version is null
      or btrim(provider_model_version) <> ''
    ),
  constraint special_offer_key_art_generations_provider_generation_id_check
    check (
      provider_generation_id is null
      or btrim(provider_generation_id) <> ''
    ),
  constraint special_offer_key_art_generations_source_content_hash_check
    check (
      source_media_content_hash is null
      or source_media_content_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint special_offer_key_art_generations_status_check
    check (generation_status in ('requested', 'generated', 'failed', 'cancelled')),
  constraint special_offer_key_art_generations_completion_check
    check (
      (
        generation_status = 'requested'
        and completed_at is null
        and source_media_asset_id is null
        and source_media_content_hash is null
      )
      or (
        generation_status = 'generated'
        and completed_at is not null
        and source_media_asset_id is not null
        and source_media_content_hash is not null
      )
      or (
        generation_status in ('failed', 'cancelled')
        and completed_at is not null
        and source_media_asset_id is null
        and source_media_content_hash is null
      )
    ),
  constraint special_offer_key_art_generations_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index if not exists special_offer_key_art_generations_offer_status_idx
  on app.special_offer_key_art_generations (
    special_offer_id,
    generation_status,
    created_at desc,
    id desc
  );

create index if not exists special_offer_key_art_generations_input_hash_idx
  on app.special_offer_key_art_generations (
    special_offer_id,
    source_art_profile,
    source_art_input_hash
  );

create index if not exists special_offer_key_art_generations_source_media_idx
  on app.special_offer_key_art_generations (source_media_asset_id)
  where source_media_asset_id is not null;

create or replace function app.enforce_special_offer_key_art_generation_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_media_purpose text;
  v_media_type app.media_type;
  v_media_state app.media_state;
  v_playback_format text;
  v_playback_object_path text;
  v_content_hash text;
begin
  if tg_op = 'DELETE' then
    raise exception 'special_offer_key_art_generations rows are immutable';
  end if;

  if tg_op = 'UPDATE' then
    if old.id is distinct from new.id
       or old.special_offer_id is distinct from new.special_offer_id
       or old.source_art_profile is distinct from new.source_art_profile
       or old.source_art_input_hash is distinct from new.source_art_input_hash
       or old.prompt_template_version is distinct from new.prompt_template_version
       or old.prompt_template_hash is distinct from new.prompt_template_hash
       or old.provider_name is distinct from new.provider_name
       or old.provider_model is distinct from new.provider_model
       or old.provider_model_version is distinct from new.provider_model_version
       or old.created_at is distinct from new.created_at
       or old.metadata is distinct from new.metadata then
      raise exception 'special_offer_key_art_generations lineage fields are immutable';
    end if;

    if old.generation_status <> 'requested' then
      raise exception 'terminal special_offer_key_art_generations rows are immutable';
    end if;

    if new.generation_status = 'requested' then
      raise exception 'special_offer_key_art_generations updates must move requested rows to a terminal status';
    end if;

    if new.generation_status not in ('generated', 'failed', 'cancelled') then
      raise exception 'invalid special_offer_key_art generation status transition';
    end if;

    if old.provider_generation_id is not null
       and old.provider_generation_id is distinct from new.provider_generation_id then
      raise exception 'provider_generation_id is immutable once set';
    end if;
  end if;

  if new.source_media_asset_id is not null then
    select ma.purpose::text,
           ma.media_type,
           ma.state,
           ma.playback_format,
           ma.playback_object_path,
           ma.content_hash
      into v_media_purpose,
           v_media_type,
           v_media_state,
           v_playback_format,
           v_playback_object_path,
           v_content_hash
    from app.media_assets as ma
    where ma.id = new.source_media_asset_id;

    if not found then
      raise exception 'special-offer key-art source media asset % does not exist',
        new.source_media_asset_id;
    end if;

    if v_media_purpose <> 'special_offer_key_art_source' then
      raise exception 'special-offer key-art source media must have purpose special_offer_key_art_source';
    end if;

    if v_media_type <> 'image'::app.media_type then
      raise exception 'special-offer key-art source media must be image';
    end if;

    if v_media_state <> 'ready'::app.media_state then
      raise exception 'special-offer key-art source media must be ready';
    end if;

    if v_playback_format <> 'jpg'
       or v_playback_object_path is null
       or btrim(v_playback_object_path) = '' then
      raise exception 'special-offer key-art source media must expose ready jpg playback';
    end if;

    if v_content_hash is null
       or new.source_media_content_hash is null
       or v_content_hash is distinct from new.source_media_content_hash then
      raise exception 'special-offer key-art source media content hash must match generation lineage';
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists special_offer_key_art_generations_contract
  on app.special_offer_key_art_generations;

create trigger special_offer_key_art_generations_contract
before insert or update or delete
on app.special_offer_key_art_generations
for each row
execute function app.enforce_special_offer_key_art_generation_contract();

create table if not exists app.special_offer_key_art_moderation_events (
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
  constraint special_offer_key_art_moderation_events_pkey primary key (id),
  constraint special_offer_key_art_moderation_events_generation_id_fkey
    foreign key (generation_id) references app.special_offer_key_art_generations (id),
  constraint special_offer_key_art_moderation_events_actor_subject_id_fkey
    foreign key (actor_subject_id) references app.auth_subjects (user_id),
  constraint special_offer_key_art_moderation_events_status_check
    check (moderation_status in ('approved', 'rejected', 'blocked', 'error')),
  constraint special_offer_key_art_moderation_events_reason_code_check
    check (
      moderation_reason_code is null
      or btrim(moderation_reason_code) <> ''
    ),
  constraint special_offer_key_art_moderation_events_provider_check
    check (
      moderation_provider is null
      or btrim(moderation_provider) <> ''
    ),
  constraint special_offer_key_art_moderation_events_provider_version_check
    check (
      moderation_provider_version is null
      or btrim(moderation_provider_version) <> ''
    ),
  constraint special_offer_key_art_moderation_events_payload_hash_check
    check (
      moderation_payload_hash is null
      or moderation_payload_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint special_offer_key_art_moderation_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index if not exists special_offer_key_art_moderation_generation_sequence_idx
  on app.special_offer_key_art_moderation_events (
    generation_id,
    event_sequence desc
  );

create index if not exists special_offer_key_art_moderation_status_idx
  on app.special_offer_key_art_moderation_events (
    moderation_status,
    event_sequence desc
  );

create or replace function app.reject_special_offer_key_art_moderation_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_key_art_moderation_events rows are append-only';
end;
$$;

drop trigger if exists special_offer_key_art_moderation_events_append_only
  on app.special_offer_key_art_moderation_events;

create trigger special_offer_key_art_moderation_events_append_only
before update or delete
on app.special_offer_key_art_moderation_events
for each row
execute function app.reject_special_offer_key_art_moderation_event_mutation();

create table if not exists app.special_offer_key_art_binding_events (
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
  constraint special_offer_key_art_binding_events_pkey primary key (id),
  constraint special_offer_key_art_binding_events_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_key_art_binding_events_generation_id_fkey
    foreign key (generation_id) references app.special_offer_key_art_generations (id),
  constraint special_offer_key_art_binding_events_actor_subject_id_fkey
    foreign key (actor_subject_id) references app.auth_subjects (user_id),
  constraint special_offer_key_art_binding_events_status_check
    check (binding_status in ('bound', 'unbound')),
  constraint special_offer_key_art_binding_events_reason_code_check
    check (
      reason_code is null
      or btrim(reason_code) <> ''
    ),
  constraint special_offer_key_art_binding_events_request_id_check
    check (
      request_id is null
      or btrim(request_id) <> ''
    ),
  constraint special_offer_key_art_binding_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index if not exists special_offer_key_art_binding_events_request_key
  on app.special_offer_key_art_binding_events (special_offer_id, request_id)
  where request_id is not null;

create index if not exists special_offer_key_art_binding_offer_sequence_idx
  on app.special_offer_key_art_binding_events (
    special_offer_id,
    event_sequence desc
  );

create index if not exists special_offer_key_art_binding_generation_idx
  on app.special_offer_key_art_binding_events (
    generation_id,
    event_sequence desc
  );

create or replace function app.enforce_special_offer_key_art_binding_event_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_generation_offer_id uuid;
  v_generation_status text;
  v_latest_moderation_status text;
begin
  if tg_op in ('UPDATE', 'DELETE') then
    raise exception 'special_offer_key_art_binding_events rows are append-only';
  end if;

  select g.special_offer_id,
         g.generation_status
    into v_generation_offer_id,
         v_generation_status
  from app.special_offer_key_art_generations as g
  where g.id = new.generation_id;

  if not found then
    raise exception 'key-art binding generation % does not exist', new.generation_id;
  end if;

  if v_generation_offer_id is distinct from new.special_offer_id then
    raise exception 'key-art binding generation must belong to the same special offer';
  end if;

  if new.binding_status = 'bound' then
    if v_generation_status <> 'generated' then
      raise exception 'only generated key-art source generations may be bound';
    end if;

    select me.moderation_status
      into v_latest_moderation_status
    from app.special_offer_key_art_moderation_events as me
    where me.generation_id = new.generation_id
    order by me.event_sequence desc
    limit 1;

    if v_latest_moderation_status is distinct from 'approved' then
      raise exception 'only approved key-art source generations may be bound';
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists special_offer_key_art_binding_events_contract
  on app.special_offer_key_art_binding_events;

create trigger special_offer_key_art_binding_events_contract
before insert or update or delete
on app.special_offer_key_art_binding_events
for each row
execute function app.enforce_special_offer_key_art_binding_event_contract();

create or replace view app.special_offer_key_art_current_binding
with (security_barrier = true)
as
with latest_binding as (
  select distinct on (be.special_offer_id)
    be.special_offer_id,
    be.generation_id,
    be.binding_status,
    be.event_sequence as binding_event_sequence,
    be.occurred_at as bound_at
  from app.special_offer_key_art_binding_events as be
  order by be.special_offer_id, be.event_sequence desc
),
latest_moderation as (
  select distinct on (me.generation_id)
    me.generation_id,
    me.moderation_status,
    me.event_sequence as moderation_event_sequence,
    me.occurred_at as moderated_at
  from app.special_offer_key_art_moderation_events as me
  order by me.generation_id, me.event_sequence desc
)
select
  lb.special_offer_id,
  g.id as generation_id,
  g.source_art_profile,
  g.source_art_input_hash,
  g.prompt_template_version,
  g.prompt_template_hash,
  g.provider_name,
  g.provider_model,
  g.provider_model_version,
  g.provider_generation_id,
  g.source_media_asset_id,
  g.source_media_content_hash,
  ma.playback_object_path as source_media_playback_object_path,
  ma.playback_format as source_media_playback_format,
  lb.binding_event_sequence,
  lm.moderation_event_sequence,
  lm.moderation_status,
  lb.bound_at,
  lm.moderated_at
from latest_binding as lb
join app.special_offer_key_art_generations as g
  on g.id = lb.generation_id
join latest_moderation as lm
  on lm.generation_id = g.id
join app.media_assets as ma
  on ma.id = g.source_media_asset_id
where lb.binding_status = 'bound'
  and g.generation_status = 'generated'
  and lm.moderation_status = 'approved'
  and ma.purpose::text = 'special_offer_key_art_source'
  and ma.media_type = 'image'::app.media_type
  and ma.state = 'ready'::app.media_state
  and ma.playback_format = 'jpg'
  and ma.playback_object_path is not null
  and btrim(ma.playback_object_path) <> ''
  and ma.content_hash is not null
  and ma.content_hash = g.source_media_content_hash;

alter view app.special_offer_key_art_current_binding
  set (security_invoker = true);

alter table app.special_offer_composite_image_outputs
  add column if not exists source_art_generation_id uuid;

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
      and con.conname = 'special_offer_composite_image_outputs_source_art_generation_id_fkey'
  ) then
    execute $sql$
      alter table app.special_offer_composite_image_outputs
        add constraint special_offer_composite_image_outputs_source_art_generation_id_fkey
        foreign key (source_art_generation_id)
        references app.special_offer_key_art_generations (id)
    $sql$;
  end if;
end;
$$;

create index if not exists special_offer_composite_image_outputs_source_art_idx
  on app.special_offer_composite_image_outputs (source_art_generation_id)
  where source_art_generation_id is not null;

alter table app.special_offer_composite_image_outputs
  drop constraint if exists special_offer_composite_image_outputs_version_check;

alter table app.special_offer_composite_image_outputs
  add constraint special_offer_composite_image_outputs_version_check
  check (
    compositor_version in (
      'legacy_square_v1',
      'landscape_luxury_v1',
      'landscape_luxury_hybrid_v1'
    )
  );

alter table app.special_offer_composite_image_outputs
  drop constraint if exists special_offer_composite_image_outputs_version_dimensions_check;

alter table app.special_offer_composite_image_outputs
  add constraint special_offer_composite_image_outputs_version_dimensions_check
  check (
    (
      compositor_version = 'legacy_square_v1'
      and output_width = 1600
      and output_height = 1600
      and source_art_generation_id is null
    )
    or (
      compositor_version = 'landscape_luxury_v1'
      and output_width = 1600
      and output_height = 1000
      and source_art_generation_id is null
    )
    or (
      compositor_version = 'landscape_luxury_hybrid_v1'
      and output_width = 1600
      and output_height = 1000
      and source_art_generation_id is not null
    )
  );

comment on column app.special_offer_composite_image_outputs.source_art_generation_id is
  'Nullable approved key-art source generation used by future hybrid final compositors. Non-hybrid compositor versions must keep this null.';

comment on column app.special_offer_composite_image_outputs.compositor_version is
  'Backend-owned deterministic compositor version captured at active binding time. legacy_square_v1 and landscape_luxury_v1 are non-hybrid; landscape_luxury_hybrid_v1 is reserved for source-art-fed deterministic final output.';

comment on table app.special_offer_composite_image_outputs is
  'Canonical active special-offer composite-image placement truth. Output currentness requires offer state hash, compositor version/dimensions, and for hybrid output the exact approved source-art generation id relation.';

create or replace function app.enforce_special_offer_output_asset_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_offer_state_hash text;
  v_media_purpose app.media_purpose;
  v_media_type app.media_type;
  v_media_state app.media_state;
begin
  select so.state_hash,
         ma.purpose,
         ma.media_type,
         ma.state
    into v_offer_state_hash,
         v_media_purpose,
         v_media_type,
         v_media_state
  from app.special_offers as so
  join app.media_assets as ma
    on ma.id = new.media_asset_id
  where so.id = new.special_offer_id;

  if not found then
    raise exception 'special-offer composite output requires existing offer % and media asset %',
      new.special_offer_id, new.media_asset_id;
  end if;

  if v_media_purpose <> 'special_offer_composite_image'::app.media_purpose then
    raise exception 'special-offer composite output media must have purpose special_offer_composite_image';
  end if;

  if v_media_type <> 'image'::app.media_type then
    raise exception 'special-offer composite output media must be image';
  end if;

  if v_media_state <> 'ready'::app.media_state then
    raise exception 'special-offer composite output media must be ready before active binding';
  end if;

  if new.state_hash is distinct from v_offer_state_hash then
    raise exception 'special-offer composite output hash must match the current special-offer state at binding time';
  end if;

  if new.source_art_generation_id is not null
     and not exists (
       select 1
       from app.special_offer_key_art_current_binding as cb
       where cb.special_offer_id = new.special_offer_id
         and cb.generation_id = new.source_art_generation_id
     ) then
    raise exception 'hybrid special-offer composite output requires current approved key-art source binding';
  end if;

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
  readiness.active_source_art_input_hash
from readiness;

alter view app.special_offer_prepare_readiness_surface
  set (security_invoker = true);

comment on table app.special_offer_key_art_generations is
  'Canonical governed source-art generation lineage for future hybrid Special Offer imagery. Rows preserve backend prompt, provider, input hash, source media, and content hash evidence; AI output itself is not replay truth.';

comment on table app.special_offer_key_art_moderation_events is
  'Append-only moderation evidence for governed Special Offer key-art source generations. Only approved latest moderation may support current source-art binding.';

comment on table app.special_offer_key_art_binding_events is
  'Append-only Special Offer key-art source binding ledger. It preserves approved source-art binding history and does not own final composite output currentness.';

comment on view app.special_offer_key_art_current_binding is
  'Backend-readable current approved Special Offer key-art source binding. Latest bound events expose only generated, ready, approved source-art media; later unbound events suppress the binding.';

comment on view app.special_offer_prepare_readiness_surface is
  'Backend-readable Phase 4B readiness projection. Image readiness exposes compositor version/dimensions and optional hybrid source-art linkage; checkout_ready remains projection-only and checkout_available remains false in Phase 4B.';
