create or replace function app.media_pipeline_metadata_has_forbidden_key(
  p_metadata jsonb
)
returns boolean
language sql
immutable
set search_path = pg_catalog, app
as $$
  with recursive walk(value) as (
    select coalesce(p_metadata, '{}'::jsonb)
    union all
    select child.value
    from walk
    cross join lateral (
      select each_value.value
      from jsonb_each(
        case
          when jsonb_typeof(walk.value) = 'object' then walk.value
          else '{}'::jsonb
        end
      ) as each_value(key, value)
      union all
      select array_value.value
      from jsonb_array_elements(
        case
          when jsonb_typeof(walk.value) = 'array' then walk.value
          else '[]'::jsonb
        end
      ) as array_value(value)
    ) as child
  )
  select exists (
    select 1
    from walk
    cross join lateral jsonb_object_keys(
      case
        when jsonb_typeof(walk.value) = 'object' then walk.value
        else '{}'::jsonb
      end
    ) as keys(key)
    where lower(keys.key) = any (
      array[
        'access_token',
        'authorization',
        'auth_header',
        'bucket',
        'download_url',
        'email',
        'headers',
        'input_path',
        'local_path',
        'object_path',
        'original_object_path',
        'output_path',
        'path',
        'playback_object_path',
        'playback_path',
        'playback_url',
        'public_url',
        'refresh_token',
        'resolved_url',
        'signed_url',
        'source_path',
        'stack_trace',
        'storage_bucket',
        'storage_path',
        'storage_url',
        'temp_path',
        'token',
        'traceback',
        'upload_url'
      ]::text[]
    )
  );
$$;

create table app.media_pipeline_events (
  event_id uuid primary key default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  media_asset_id uuid not null,
  event_type text not null,
  pipeline_stage text not null,
  asset_state app.media_state,
  attempt_number integer,
  next_retry_at timestamptz,
  failure_reason text,
  emitted_by text not null default 'system',
  severity text not null default 'info',
  occurred_at timestamptz not null default clock_timestamp(),
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint media_pipeline_events_event_type_check check (
    event_type in (
      'upload_completed',
      'processing_started',
      'attempt_started',
      'source_materialized',
      'transcode_started',
      'transcode_completed',
      'derived_upload_completed',
      'ready',
      'deferred',
      'retry_scheduled',
      'failed'
    )
  ),
  constraint media_pipeline_events_pipeline_stage_check check (
    pipeline_stage in (
      'uploaded',
      'processing',
      'attempting',
      'source_materialized',
      'transcoding',
      'transcoded',
      'derived_uploaded',
      'ready',
      'deferred',
      'retry_scheduled',
      'failed'
    )
  ),
  constraint media_pipeline_events_severity_check check (
    severity in ('info', 'warning', 'error')
  ),
  constraint media_pipeline_events_emitted_by_check check (
    length(trim(emitted_by)) > 0
  ),
  constraint media_pipeline_events_attempt_number_check check (
    attempt_number is null or attempt_number >= 0
  ),
  constraint media_pipeline_events_metadata_object_check check (
    jsonb_typeof(metadata) = 'object'
  ),
  constraint media_pipeline_events_metadata_forbidden_keys_check check (
    not app.media_pipeline_metadata_has_forbidden_key(metadata)
  ),
  constraint media_pipeline_events_failed_reason_check check (
    event_type <> 'failed'
    or failure_reason is not null
    or metadata ? 'failure_kind'
  )
);

create or replace function app.enforce_media_pipeline_events_insert_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if not exists (
    select 1
    from app.media_assets
    where id = new.media_asset_id
  ) then
    raise exception 'media_pipeline_events requires an existing media_asset_id'
      using errcode = 'foreign_key_violation';
  end if;

  if jsonb_typeof(new.metadata) <> 'object' then
    raise exception 'media_pipeline_events metadata must be a JSON object'
      using errcode = 'check_violation';
  end if;

  if app.media_pipeline_metadata_has_forbidden_key(new.metadata) then
    raise exception 'media_pipeline_events metadata contains forbidden key'
      using errcode = 'check_violation';
  end if;

  return new;
end;
$$;

create trigger media_pipeline_events_insert_contract
before insert on app.media_pipeline_events
for each row
execute function app.enforce_media_pipeline_events_insert_contract();

create or replace function app.prevent_media_pipeline_events_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'media_pipeline_events is append-only'
    using errcode = 'object_not_in_prerequisite_state';
end;
$$;

create trigger media_pipeline_events_append_only_update
before update on app.media_pipeline_events
for each row
execute function app.prevent_media_pipeline_events_mutation();

create trigger media_pipeline_events_append_only_delete
before delete on app.media_pipeline_events
for each row
execute function app.prevent_media_pipeline_events_mutation();

create or replace function app.record_media_pipeline_event(
  p_media_asset_id uuid,
  p_event_type text,
  p_pipeline_stage text,
  p_asset_state app.media_state default null,
  p_attempt_number integer default null,
  p_next_retry_at timestamptz default null,
  p_failure_reason text default null,
  p_emitted_by text default 'system',
  p_severity text default 'info',
  p_metadata jsonb default '{}'::jsonb,
  p_occurred_at timestamptz default clock_timestamp()
)
returns app.media_pipeline_events
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  recorded app.media_pipeline_events;
begin
  insert into app.media_pipeline_events (
    media_asset_id,
    event_type,
    pipeline_stage,
    asset_state,
    attempt_number,
    next_retry_at,
    failure_reason,
    emitted_by,
    severity,
    occurred_at,
    metadata
  )
  values (
    p_media_asset_id,
    p_event_type,
    p_pipeline_stage,
    p_asset_state,
    p_attempt_number,
    p_next_retry_at,
    nullif(trim(coalesce(p_failure_reason, '')), ''),
    coalesce(nullif(trim(p_emitted_by), ''), 'system'),
    coalesce(nullif(trim(p_severity), ''), 'info'),
    coalesce(p_occurred_at, clock_timestamp()),
    coalesce(p_metadata, '{}'::jsonb)
  )
  returning * into recorded;

  return recorded;
end;
$$;

create index media_pipeline_events_media_asset_sequence_idx
  on app.media_pipeline_events (media_asset_id, event_sequence);

create index media_pipeline_events_asset_recent_idx
  on app.media_pipeline_events (
    media_asset_id,
    occurred_at desc,
    event_sequence desc
  );

create index media_pipeline_events_event_type_recent_idx
  on app.media_pipeline_events (event_type, occurred_at desc);

create index media_pipeline_events_stage_recent_idx
  on app.media_pipeline_events (pipeline_stage, occurred_at desc);

create index media_pipeline_events_failed_idx
  on app.media_pipeline_events (media_asset_id, occurred_at desc)
  where event_type = 'failed';

create index media_pipeline_events_attempt_idx
  on app.media_pipeline_events (media_asset_id, attempt_number)
  where attempt_number is not null;

comment on table app.media_pipeline_events is
  'Append-only durable media pipeline event ledger. Observability authority only; app.media_assets remains state authority.';

comment on column app.media_pipeline_events.metadata is
  'Sanitized diagnostic metadata. Must not contain storage paths, buckets, signed URLs, auth material, local paths, or user PII.';
