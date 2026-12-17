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

  if not (
    (
      v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')
      and v_asset.media_type = 'video'::app.media_type
    )
    or (
      v_asset.purpose::text in (
        'lesson_media',
        'lesson_exercise_media',
        'home_player_audio'
      )
      and v_asset.media_type = 'audio'::app.media_type
      and btrim(lower(coalesce(v_asset.ingest_format, ''))) = 'm4a'
    )
  ) then
    raise exception 'media processing retry is only supported for lesson video media, exercise video media, or failed m4a audio media';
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
  'Canonical worker authority for retrying failed lesson/exercise video processing and failed m4a audio processing. It reuses the existing media_asset_id and re-enters the worker queue without affecting ready media.';
