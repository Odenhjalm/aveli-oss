alter type app.media_purpose add value if not exists 'lesson_exercise_media';

alter table app.media_assets
  add column if not exists exercise_id uuid;

comment on column app.media_assets.exercise_id is
  'Optional immutable ingest ownership metadata for exercise-scoped media assets. Exercise media placement authority remains app.lesson_exercise_media.';

alter table app.media_assets
  drop constraint if exists media_assets_lesson_exercise_media_scope_check;

alter table app.media_assets
  add constraint media_assets_lesson_exercise_media_scope_check
  check (
    (
      purpose::text = 'lesson_exercise_media'
      and exercise_id is not null
    )
    or (
      purpose::text <> 'lesson_exercise_media'
      and exercise_id is null
    )
  );

create index if not exists media_assets_exercise_id_idx
  on app.media_assets (exercise_id)
  where exercise_id is not null;

create index if not exists media_assets_exercise_worker_idx
  on app.media_assets (exercise_id, state, next_retry_at, processing_locked_at, id)
  where exercise_id is not null;

create or replace function app.enforce_media_asset_exercise_scope_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_lesson_id uuid;
  v_course_id uuid;
begin
  if tg_op = 'UPDATE'
     and (
       new.purpose is distinct from old.purpose
       or new.exercise_id is distinct from old.exercise_id
       or new.lesson_id is distinct from old.lesson_id
       or new.course_id is distinct from old.course_id
     ) then
    raise exception 'canonical media identity fields are immutable after insert';
  end if;

  if new.purpose::text = 'lesson_exercise_media' then
    if new.exercise_id is null then
      raise exception 'lesson_exercise_media assets require exercise_id';
    end if;

    select e.lesson_id, l.course_id
      into v_lesson_id, v_course_id
    from app.lesson_exercises as e
    join app.lessons as l
      on l.id = e.lesson_id
    where e.id = new.exercise_id;

    if not found then
      raise exception 'lesson_exercise_media asset exercise % does not exist', new.exercise_id;
    end if;

    if new.lesson_id is not null and new.lesson_id is distinct from v_lesson_id then
      raise exception 'lesson_exercise_media asset lesson_id does not match exercise parent lesson';
    end if;

    if new.course_id is not null and new.course_id is distinct from v_course_id then
      raise exception 'lesson_exercise_media asset course_id does not match exercise parent course';
    end if;

    return new;
  end if;

  if new.exercise_id is not null then
    raise exception 'only lesson_exercise_media assets may carry exercise_id';
  end if;

  return new;
end;
$$;

drop trigger if exists media_assets_exercise_scope_contract on app.media_assets;

create trigger media_assets_exercise_scope_contract
before insert or update of purpose, exercise_id, lesson_id, course_id
on app.media_assets
for each row
execute function app.enforce_media_asset_exercise_scope_contract();

comment on function app.enforce_media_asset_exercise_scope_contract() is
  'DB-level guard for exercise-scoped media asset metadata. Exercise media assets must bind immutably to one existing exercise and may not hide behind lesson media.';

create or replace function app.enforce_media_assets_lifecycle_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  in_worker_context boolean :=
    coalesce(current_setting('app.canonical_worker_function_context', true), '') = 'on';
begin
  if new.id is distinct from old.id
     or new.media_type is distinct from old.media_type
     or new.purpose is distinct from old.purpose
     or new.original_filename is distinct from old.original_filename
     or new.lesson_id is distinct from old.lesson_id
     or new.course_id is distinct from old.course_id
     or new.owner_user_id is distinct from old.owner_user_id
     or new.exercise_id is distinct from old.exercise_id
     or new.original_object_path is distinct from old.original_object_path
     or new.ingest_format is distinct from old.ingest_format
     or new.created_at is distinct from old.created_at then
    raise exception 'canonical media identity fields are immutable after insert';
  end if;

  if new.state is distinct from old.state
     or new.playback_object_path is distinct from old.playback_object_path
     or new.playback_format is distinct from old.playback_format
     or new.error_message is distinct from old.error_message
     or new.failure_reason is distinct from old.failure_reason
     or new.failure_timestamp is distinct from old.failure_timestamp
     or new.processing_attempts is distinct from old.processing_attempts
     or new.processing_locked_at is distinct from old.processing_locked_at
     or new.next_retry_at is distinct from old.next_retry_at
     or new.updated_at is distinct from old.updated_at then
    if not in_worker_context then
      raise exception 'media lifecycle fields may be mutated only through the canonical worker context';
    end if;
  end if;

  return new;
end;
$$;

comment on function app.enforce_media_assets_lifecycle_contract() is
  'DB-level guard for media identity immutability and canonical worker-only media lifecycle mutations. Exercise upload-scope metadata is immutable.';

drop trigger if exists lesson_exercise_media_disabled on app.lesson_exercise_media;

comment on function app.reject_lesson_exercise_media_mutation_until_enabled() is
  'Historical Phase 2 guard. V2_0047 removes its trigger and replaces it with exercise media purpose/scope validation.';

create or replace function app.enforce_lesson_exercise_media_asset_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_asset record;
  v_exercise record;
begin
  select
    ma.id,
    ma.purpose::text as purpose,
    ma.exercise_id,
    ma.lesson_id,
    ma.course_id
    into v_asset
  from app.media_assets as ma
  where ma.id = new.media_asset_id;

  if not found then
    raise exception 'lesson exercise media asset % does not exist', new.media_asset_id;
  end if;

  select
    e.id as exercise_id,
    e.lesson_id,
    l.course_id
    into v_exercise
  from app.lesson_exercises as e
  join app.lessons as l
    on l.id = e.lesson_id
  where e.id = new.exercise_id;

  if not found then
    raise exception 'lesson exercise % does not exist', new.exercise_id;
  end if;

  if v_asset.purpose <> 'lesson_exercise_media' then
    raise exception 'lesson exercise media must have purpose lesson_exercise_media';
  end if;

  if v_asset.exercise_id is null then
    raise exception 'lesson exercise media asset must be exercise-scoped';
  end if;

  if v_asset.exercise_id is distinct from new.exercise_id then
    raise exception 'lesson exercise media asset is scoped to a different exercise';
  end if;

  if v_asset.lesson_id is not null and v_asset.lesson_id is distinct from v_exercise.lesson_id then
    raise exception 'lesson exercise media asset is scoped to a different lesson';
  end if;

  if v_asset.course_id is not null and v_asset.course_id is distinct from v_exercise.course_id then
    raise exception 'lesson exercise media asset is scoped to a different course';
  end if;

  return new;
end;
$$;

drop trigger if exists lesson_exercise_media_asset_contract on app.lesson_exercise_media;

create trigger lesson_exercise_media_asset_contract
before insert or update of exercise_id, media_asset_id
on app.lesson_exercise_media
for each row
execute function app.enforce_lesson_exercise_media_asset_contract();

comment on function app.enforce_lesson_exercise_media_asset_contract() is
  'DB-level guard for exercise-owned media placement isolation. Exercise placements accept only lesson_exercise_media assets scoped to the same exercise.';

create or replace function app.enforce_lesson_media_asset_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_asset record;
begin
  select purpose::text as purpose, exercise_id
    into v_asset
  from app.media_assets
  where id = new.media_asset_id;

  if not found then
    raise exception 'lesson media asset % does not exist', new.media_asset_id;
  end if;

  if v_asset.purpose <> 'lesson_media' then
    raise exception 'lesson media must have purpose lesson_media';
  end if;

  if v_asset.exercise_id is not null then
    raise exception 'lesson media must not use exercise-scoped media assets';
  end if;

  return new;
end;
$$;

comment on function app.enforce_lesson_media_asset_contract() is
  'DB-level guard for lesson-media placement isolation. Lesson placements accept only lesson_media assets and never exercise-scoped assets.';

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
    )
  );

comment on constraint media_assets_ready_canonical_format_matrix_check on app.media_assets is
  'Canonical ready playback-format matrix. Lesson and exercise video ready requires HLS playlist identity; MP4 ready video is unsupported_media_contract.';

drop function if exists app.canonical_worker_transition_media_asset(
  uuid,
  app.media_state,
  text,
  text,
  text,
  timestamptz,
  text,
  timestamptz
);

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
      if v_asset.purpose::text = 'special_offer_composite_image' then
        if p_playback_object_path is null or btrim(p_playback_object_path) = '' then
          raise exception 'ready media requires playback_object_path';
        end if;

        if p_playback_format is null or btrim(p_playback_format) = '' then
          raise exception 'ready media requires playback_format';
        end if;

        v_playback_format := btrim(p_playback_format);

        if v_asset.media_type <> 'image'::app.media_type then
          raise exception 'ready special-offer composite image media requires image media_type';
        end if;

        if v_asset.state <> 'pending_upload'::app.media_state then
          raise exception 'special-offer composite image media asset % must be pending_upload before ready', p_media_asset_id;
        end if;

        if v_playback_format <> 'jpg' then
          raise exception 'ready special-offer composite image media requires playback_format jpg';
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
          and v_asset.purpose::text = 'special_offer_composite_image'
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
  'Canonical worker authority for media lifecycle transitions. Lesson and exercise video ready requires HLS; unsupported ready attempts become failed with unsupported_media_contract.';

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

create or replace function app.canonical_worker_release_stale_media_asset_locks(
  p_stale_after_seconds integer,
  p_released_at timestamptz default clock_timestamp()
)
returns integer
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_released integer := 0;
begin
  if p_stale_after_seconds is null or p_stale_after_seconds < 1 then
    raise exception 'media worker stale lock release requires positive stale_after_seconds';
  end if;

  if p_released_at is null then
    raise exception 'media worker stale lock release requires released_at';
  end if;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    update app.media_assets
       set processing_locked_at = null,
           next_retry_at = case
             when next_retry_at is null or next_retry_at > p_released_at
               then p_released_at
             else next_retry_at
           end,
           updated_at = p_released_at
     where state = 'processing'::app.media_state
       and processing_locked_at is not null
       and processing_locked_at < p_released_at - make_interval(secs => p_stale_after_seconds)
       and (
         media_type = 'audio'::app.media_type
         or (
           media_type = 'image'::app.media_type
           and purpose::text in (
             'course_cover',
             'profile_media',
             'lesson_media',
             'lesson_exercise_media'
           )
         )
         or (
           media_type in (
             'video'::app.media_type,
             'document'::app.media_type
           )
           and purpose::text in ('lesson_media', 'lesson_exercise_media')
         )
       );

    get diagnostics v_released = row_count;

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

  return v_released;
end;
$$;

revoke all on function app.canonical_worker_release_stale_media_asset_locks(
  integer,
  timestamptz
) from public;

comment on function app.canonical_worker_release_stale_media_asset_locks(
  integer,
  timestamptz
) is
  'Canonical worker authority for releasing stale media processing locks. Release eligibility includes lesson and exercise media worker classes and must match the active worker fetch/lock media class set.';

create or replace function app.canonical_worker_requeue_failed_media_asset(
  p_media_asset_id uuid,
  p_requeued_at timestamptz default clock_timestamp()
) returns app.media_assets
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_asset app.media_assets%rowtype;
begin
  if p_media_asset_id is null then
    raise exception 'media worker requeue requires media_asset_id';
  end if;

  if p_requeued_at is null then
    raise exception 'media worker requeue requires requeued_at';
  end if;

  select *
    into v_asset
  from app.media_assets
  where id = p_media_asset_id
  for update;

  if not found then
    raise exception 'media asset % does not exist', p_media_asset_id;
  end if;

  if v_asset.state = 'ready'::app.media_state then
    raise exception 'ready media retry is not allowed';
  end if;

  if v_asset.purpose::text not in ('lesson_media', 'lesson_exercise_media')
     or v_asset.media_type <> 'video'::app.media_type then
    raise exception 'media processing retry is only supported for lesson video media or exercise video media';
  end if;

  if v_asset.state = 'processing'::app.media_state then
    return v_asset;
  end if;

  if v_asset.state <> 'failed'::app.media_state then
    raise exception 'media processing retry requires failed media state';
  end if;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    update app.media_assets
       set state = 'processing'::app.media_state,
           playback_object_path = null,
           playback_format = null,
           error_message = null,
           failure_reason = null,
           failure_timestamp = null,
           processing_attempts = 0,
           processing_locked_at = null,
           next_retry_at = p_requeued_at,
           updated_at = p_requeued_at
     where id = p_media_asset_id
    returning * into v_asset;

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

revoke all on function app.canonical_worker_requeue_failed_media_asset(
  uuid,
  timestamptz
) from public;

comment on function app.canonical_worker_requeue_failed_media_asset(
  uuid,
  timestamptz
) is
  'Canonical worker authority for retrying failed lesson/exercise video processing only. It reuses the existing media_asset_id and re-enters the HLS transcode queue without affecting ready media.';
