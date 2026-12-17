alter type app.media_purpose add value if not exists 'special_offer_video';

alter table app.media_assets drop constraint media_assets_ready_canonical_format_matrix_check;
alter table app.media_assets add constraint media_assets_ready_canonical_format_matrix_check check (
 state::text<>'ready' or
 (media_type::text='audio' and playback_format='mp3') or
 (media_type::text='image' and purpose::text in ('lesson_media','lesson_exercise_media','teacher_identity_media','teacher_presence_asset') and playback_format in ('jpg','png')) or
 (media_type::text='video' and purpose::text in ('lesson_media','lesson_exercise_media','teacher_identity_media','classroom_recording_artifact') and playback_format='hls' and playback_object_path='media/'||id::text||'/playback/hls/index.m3u8') or
 (media_type::text='video' and purpose::text='special_offer_video' and playback_format='hls' and playback_object_path='media/'||id::text||'/playback/hls/index.m3u8') or
 (media_type::text='document' and purpose::text in ('lesson_media','lesson_exercise_media','teacher_identity_media','credential_document','practice_material') and playback_format='pdf') or
 (media_type::text='image' and purpose::text in ('course_cover','profile_media','special_offer_composite_image','special_offer_key_art_source') and playback_format='jpg')
);

do $special_offer_video_worker_ready$
declare
  v_source text;
  v_before constant text := $before$v_asset.media_type = 'video'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media')
          and v_playback_format = 'hls'$before$;
  v_after constant text := $after$v_asset.media_type = 'video'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media', 'special_offer_video')
          and v_playback_format = 'hls'$after$;
begin
  select pg_get_functiondef(
    'app.canonical_worker_transition_media_asset(uuid,app.media_state,text,text,text,timestamptz,text,timestamptz)'::regprocedure
  ) into v_source;

  if (length(v_source) - length(replace(v_source, v_before, ''))) <> length(v_before)
     or position(v_after in v_source) <> 0 then
    raise exception 'special offer video worker readiness requires the exact unmodified predecessor video branch';
  end if;

  execute replace(v_source, v_before, v_after);
end $special_offer_video_worker_ready$;

create table app.special_offer_videos (
  id uuid not null default gen_random_uuid(),
  special_offer_id uuid not null,
  media_asset_id uuid not null,
  uploaded_by_subject_id uuid not null,
  original_filename text not null,
  size_bytes bigint not null,
  created_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_videos_pkey primary key (id),
  constraint special_offer_videos_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_videos_media_asset_id_fkey
    foreign key (media_asset_id) references app.media_assets (id),
  constraint special_offer_videos_media_asset_id_key unique (media_asset_id),
  constraint special_offer_videos_uploaded_by_subject_id_fkey
    foreign key (uploaded_by_subject_id) references app.auth_subjects (user_id),
  constraint special_offer_videos_original_filename_check
    check (btrim(original_filename) <> ''),
  constraint special_offer_videos_size_bytes_check
    check (size_bytes > 0),
  constraint special_offer_videos_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index special_offer_videos_offer_created_idx
  on app.special_offer_videos (special_offer_id, created_at desc, id desc);

create or replace function app.enforce_special_offer_video_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_media_purpose text;
  v_media_type app.media_type;
  v_media_state app.media_state;
  v_media_owner uuid;
  v_offer_teacher uuid;
begin
  if tg_op in ('UPDATE', 'DELETE') then
    raise exception 'special_offer_videos rows are immutable';
  end if;

  select ma.purpose::text, ma.media_type, ma.state, ma.owner_user_id
    into v_media_purpose, v_media_type, v_media_state, v_media_owner
  from app.media_assets as ma
  where ma.id = new.media_asset_id;

  if not found then
    raise exception 'special offer video media asset % does not exist', new.media_asset_id;
  end if;

  if v_media_purpose <> 'special_offer_video' or v_media_type <> 'video'::app.media_type then
    raise exception 'special offer video media must be video with purpose special_offer_video';
  end if;

  if v_media_state <> 'pending_upload'::app.media_state then
    raise exception 'special offer video media must be pending_upload when its record is created';
  end if;

  select so.teacher_id
    into v_offer_teacher
  from app.special_offers as so
  where so.id = new.special_offer_id;

  if v_media_owner is distinct from new.uploaded_by_subject_id
     or v_offer_teacher is distinct from new.uploaded_by_subject_id then
    raise exception 'special offer video must be uploaded by the offer teacher who owns its media';
  end if;

  return new;
end;
$$;

create trigger special_offer_videos_contract
before insert or update or delete
on app.special_offer_videos
for each row
execute function app.enforce_special_offer_video_contract();

create table app.special_offer_video_moderation_events (
  id uuid not null default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  video_id uuid not null,
  moderation_status text not null,
  moderation_provider text,
  moderation_provider_version text,
  reason_code text,
  sampled_frame_count integer,
  moderation_payload_hash text,
  actor_subject_id uuid,
  occurred_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_video_moderation_events_pkey primary key (id),
  constraint special_offer_video_moderation_events_video_id_fkey
    foreign key (video_id) references app.special_offer_videos (id),
  constraint special_offer_video_moderation_events_actor_subject_id_fkey
    foreign key (actor_subject_id) references app.auth_subjects (user_id),
  constraint special_offer_video_moderation_events_status_check
    check (moderation_status in ('approved', 'rejected', 'error')),
  constraint special_offer_video_moderation_events_provider_check
    check (moderation_provider is null or btrim(moderation_provider) <> ''),
  constraint special_offer_video_moderation_events_provider_version_check
    check (moderation_provider_version is null or btrim(moderation_provider_version) <> ''),
  constraint special_offer_video_moderation_events_reason_code_check
    check (reason_code is null or btrim(reason_code) <> ''),
  constraint special_offer_video_moderation_events_frame_count_check
    check (sampled_frame_count is null or sampled_frame_count >= 0),
  constraint special_offer_video_moderation_events_payload_hash_check
    check (moderation_payload_hash is null or moderation_payload_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_video_moderation_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index special_offer_video_moderation_video_sequence_idx
  on app.special_offer_video_moderation_events (video_id, event_sequence desc);

create or replace function app.reject_special_offer_video_moderation_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_video_moderation_events rows are append-only';
end;
$$;

create trigger special_offer_video_moderation_events_append_only
before update or delete
on app.special_offer_video_moderation_events
for each row
execute function app.reject_special_offer_video_moderation_event_mutation();

create table app.special_offer_video_binding_events (
  id uuid not null default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  special_offer_id uuid not null,
  video_id uuid not null,
  binding_status text not null,
  actor_subject_id uuid,
  request_id text,
  occurred_at timestamptz not null default now(),
  reason_code text,
  metadata jsonb not null default '{}'::jsonb,
  constraint special_offer_video_binding_events_pkey primary key (id),
  constraint special_offer_video_binding_events_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),
  constraint special_offer_video_binding_events_video_id_fkey
    foreign key (video_id) references app.special_offer_videos (id),
  constraint special_offer_video_binding_events_actor_subject_id_fkey
    foreign key (actor_subject_id) references app.auth_subjects (user_id),
  constraint special_offer_video_binding_events_status_check
    check (binding_status in ('bound', 'unbound')),
  constraint special_offer_video_binding_events_reason_code_check
    check (
      (reason_code is null or btrim(reason_code) <> '')
      and (binding_status <> 'unbound' or reason_code is not null)
    ),
  constraint special_offer_video_binding_events_request_id_check
    check (request_id is null or btrim(request_id) <> ''),
  constraint special_offer_video_binding_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index special_offer_video_binding_events_request_key
  on app.special_offer_video_binding_events (special_offer_id, request_id)
  where request_id is not null;

create index special_offer_video_binding_offer_sequence_idx
  on app.special_offer_video_binding_events (special_offer_id, event_sequence desc);

create index special_offer_video_binding_video_sequence_idx
  on app.special_offer_video_binding_events (video_id, event_sequence desc);

create or replace function app.enforce_special_offer_video_binding_event_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_video_offer_id uuid;
  v_media_purpose text;
  v_media_state app.media_state;
  v_playback_format text;
  v_latest_moderation_status text;
begin
  if tg_op in ('UPDATE', 'DELETE') then
    raise exception 'special_offer_video_binding_events rows are append-only';
  end if;

  select v.special_offer_id, ma.purpose::text, ma.state, ma.playback_format
    into v_video_offer_id, v_media_purpose, v_media_state, v_playback_format
  from app.special_offer_videos as v
  join app.media_assets as ma
    on ma.id = v.media_asset_id
  where v.id = new.video_id;

  if not found then
    raise exception 'special offer video binding video % does not exist', new.video_id;
  end if;

  if v_video_offer_id is distinct from new.special_offer_id then
    raise exception 'special offer video binding must belong to the same special offer';
  end if;

  if new.binding_status = 'bound' then
    if v_media_purpose <> 'special_offer_video'
       or v_media_state <> 'ready'::app.media_state
       or v_playback_format is distinct from 'hls' then
      raise exception 'only ready HLS special offer video media may be bound';
    end if;

    select me.moderation_status
      into v_latest_moderation_status
    from app.special_offer_video_moderation_events as me
    where me.video_id = new.video_id
    order by me.event_sequence desc
    limit 1;

    if v_latest_moderation_status is distinct from 'approved' then
      raise exception 'only approved special offer video may be bound';
    end if;
  end if;

  return new;
end;
$$;

create trigger special_offer_video_binding_events_contract
before insert or update or delete
on app.special_offer_video_binding_events
for each row
execute function app.enforce_special_offer_video_binding_event_contract();

create or replace function app.canonical_retire_special_offer_video_media_asset(
  p_media_asset_id uuid,
  p_reason_code text
)
returns void
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_asset app.media_assets%rowtype;
  v_video_id uuid;
  v_latest_binding_status text;
  v_latest_reason_code text;
  v_updated integer;
begin
  if p_media_asset_id is null then
    raise exception 'special offer video retire requires media_asset_id';
  end if;

  if p_reason_code is null or btrim(p_reason_code) = '' then
    raise exception 'special offer video retire requires reason_code';
  end if;

  select *
    into v_asset
  from app.media_assets
  where id = p_media_asset_id
  for update;

  if not found then
    raise exception 'media asset % does not exist', p_media_asset_id;
  end if;

  if v_asset.purpose::text <> 'special_offer_video' then
    raise exception 'only special_offer_video media may be retired by this transition';
  end if;

  if v_asset.state <> 'ready'::app.media_state then
    raise exception 'special offer video media % must be ready before deleted', p_media_asset_id;
  end if;

  select v.id
    into v_video_id
  from app.special_offer_videos as v
  where v.media_asset_id = p_media_asset_id;

  if not found then
    raise exception 'special offer video media % has no offer-video record', p_media_asset_id;
  end if;

  select be.binding_status, be.reason_code
    into v_latest_binding_status, v_latest_reason_code
  from app.special_offer_video_binding_events as be
  where be.video_id = v_video_id
  order by be.event_sequence desc
  limit 1;

  if v_latest_binding_status is distinct from 'unbound'
     or v_latest_reason_code is distinct from btrim(p_reason_code) then
    raise exception 'special offer video must be unbound with the same reason before it is retired';
  end if;

  perform pg_catalog.set_config('app.canonical_worker_function_context', 'on', true);

  begin
    update app.media_assets
       set state = 'deleted'::app.media_state,
           updated_at = clock_timestamp()
     where id = p_media_asset_id
       and state = 'ready'::app.media_state;

    get diagnostics v_updated = row_count;
  exception
    when others then
      perform pg_catalog.set_config('app.canonical_worker_function_context', 'off', true);
      raise;
  end;

  perform pg_catalog.set_config('app.canonical_worker_function_context', 'off', true);

  if v_updated <> 1 then
    raise exception 'special offer video retire changed % rows for media asset %', v_updated, p_media_asset_id;
  end if;
end;
$$;

revoke all on function app.canonical_retire_special_offer_video_media_asset(uuid, text)
  from public, anon, authenticated;

create view app.special_offer_video_current_binding
with (security_barrier = true)
as
with latest_binding as (
  select distinct on (be.special_offer_id)
    be.special_offer_id,
    be.video_id,
    be.binding_status,
    be.event_sequence as binding_event_sequence,
    be.occurred_at as bound_at
  from app.special_offer_video_binding_events as be
  order by be.special_offer_id, be.event_sequence desc
),
latest_moderation as (
  select distinct on (me.video_id)
    me.video_id,
    me.moderation_status,
    me.event_sequence as moderation_event_sequence,
    me.occurred_at as moderated_at
  from app.special_offer_video_moderation_events as me
  order by me.video_id, me.event_sequence desc
)
select
  lb.special_offer_id,
  v.id as video_id,
  v.media_asset_id,
  ma.playback_object_path,
  ma.playback_format,
  lb.binding_event_sequence,
  lm.moderation_event_sequence,
  lm.moderation_status,
  lb.bound_at,
  lm.moderated_at
from latest_binding as lb
join app.special_offer_videos as v
  on v.id = lb.video_id
 and v.special_offer_id = lb.special_offer_id
join latest_moderation as lm
  on lm.video_id = v.id
join app.media_assets as ma
  on ma.id = v.media_asset_id
where lb.binding_status = 'bound'
  and lm.moderation_status = 'approved'
  and ma.purpose::text = 'special_offer_video'
  and ma.media_type = 'video'::app.media_type
  and ma.state = 'ready'::app.media_state
  and ma.playback_format = 'hls'
  and ma.playback_object_path = ('media/' || ma.id::text || '/playback/hls/index.m3u8');

alter view app.special_offer_video_current_binding
  set (security_invoker = true);

revoke all on app.special_offer_videos, app.special_offer_video_moderation_events,
  app.special_offer_video_binding_events, app.special_offer_video_current_binding
  from public, anon, authenticated;

revoke all on function app.enforce_special_offer_video_contract(),
  app.reject_special_offer_video_moderation_event_mutation(),
  app.enforce_special_offer_video_binding_event_contract()
  from public, anon, authenticated;
