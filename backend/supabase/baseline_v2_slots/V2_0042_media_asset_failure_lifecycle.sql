alter table app.media_assets
  add column if not exists failure_reason text,
  add column if not exists failure_timestamp timestamptz;

update app.media_assets
   set error_message = coalesce(
         nullif(btrim(error_message), ''),
         nullif(btrim(failure_reason), ''),
         'legacy_failed_without_failure_reason'
       ),
       failure_reason = coalesce(
         nullif(btrim(failure_reason), ''),
         nullif(btrim(error_message), ''),
         'legacy_failed_without_failure_reason'
       ),
       failure_timestamp = coalesce(failure_timestamp, updated_at, now())
 where state = 'failed'::app.media_state;

update app.media_assets
   set failure_reason = null,
       failure_timestamp = null
 where state <> 'failed'::app.media_state
   and (failure_reason is not null or failure_timestamp is not null);

alter table app.media_assets
  drop constraint if exists media_assets_failed_metadata_check,
  add constraint media_assets_failed_metadata_check
    check (
      (
        state = 'failed'::app.media_state
        and failure_reason is not null
        and btrim(failure_reason) <> ''
        and failure_timestamp is not null
      )
      or (
        state <> 'failed'::app.media_state
        and failure_reason is null
        and failure_timestamp is null
      )
    );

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

create or replace function app.canonical_worker_transition_media_asset(
  p_media_asset_id uuid,
  p_target_state app.media_state,
  p_playback_object_path text default null,
  p_playback_format text default null,
  p_error_message text default null,
  p_next_retry_at timestamptz default null,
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
      if p_playback_object_path is null or btrim(p_playback_object_path) = '' then
        raise exception 'ready media requires playback_object_path';
      end if;

      if p_playback_format is null or btrim(p_playback_format) = '' then
        raise exception 'ready media requires playback_format';
      end if;

      v_playback_format := btrim(p_playback_format);

      if v_asset.purpose::text = 'special_offer_composite_image' then
        if v_asset.media_type <> 'image'::app.media_type then
          raise exception 'ready special-offer composite image media requires image media_type';
        end if;

        if v_asset.state <> 'pending_upload'::app.media_state then
          raise exception 'special-offer composite image media asset % must be pending_upload before ready', p_media_asset_id;
        end if;

        if v_playback_format <> 'jpg' then
          raise exception 'ready special-offer composite image media requires playback_format jpg';
        end if;

      elsif v_asset.state <> 'processing'::app.media_state then
        raise exception 'media asset % must be processing before ready', p_media_asset_id;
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

      if v_asset.purpose = 'lesson_media'::app.media_purpose
         and v_asset.media_type = 'image'::app.media_type
         and v_playback_format not in ('jpg', 'png') then
        raise exception 'ready lesson image media requires playback_format jpg or png';
      end if;

      if v_asset.purpose = 'lesson_media'::app.media_purpose
         and v_asset.media_type = 'video'::app.media_type
         and v_playback_format not in ('mp4', 'hls') then
        raise exception 'ready lesson video media requires playback_format mp4 or hls';
      end if;

      if v_asset.purpose = 'lesson_media'::app.media_purpose
         and v_asset.media_type = 'document'::app.media_type
         and v_playback_format <> 'pdf' then
        raise exception 'ready lesson document media requires playback_format pdf';
      end if;

      if not (
        (
          v_asset.media_type = 'audio'::app.media_type
          and v_playback_format = 'mp3'
        )
        or (
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose = 'lesson_media'::app.media_purpose
          and v_playback_format in ('jpg', 'png')
        )
        or (
          v_asset.media_type = 'video'::app.media_type
          and v_asset.purpose = 'lesson_media'::app.media_purpose
          and v_playback_format in ('mp4', 'hls')
        )
        or (
          v_asset.media_type = 'document'::app.media_type
          and v_asset.purpose = 'lesson_media'::app.media_purpose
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
      if v_asset.state <> 'processing'::app.media_state then
        raise exception 'media asset % must be processing before failed', p_media_asset_id;
      end if;

      if p_error_message is null or btrim(p_error_message) = '' then
        raise exception 'failed media requires failure_reason';
      end if;

      update app.media_assets
         set state = 'failed'::app.media_state,
             error_message = btrim(p_error_message),
             failure_reason = btrim(p_error_message),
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

comment on column app.media_assets.failure_reason is
  'Canonical worker-owned reason for terminal failed media processing.';

comment on column app.media_assets.failure_timestamp is
  'Canonical worker-owned timestamp for terminal failed media processing.';

comment on function app.canonical_worker_transition_media_asset(
  uuid,
  app.media_state,
  text,
  text,
  text,
  timestamptz,
  timestamptz
) is
  'Canonical worker authority for media upload-completion and terminal processing transitions. Failed transitions populate failure_reason and failure_timestamp.';
