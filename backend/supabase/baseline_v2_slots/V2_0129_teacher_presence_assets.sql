alter type app.media_purpose add value if not exists 'teacher_presence_asset';

create type app.teacher_presence_asset_status as enum (
  'pending_media',
  'available',
  'removed'
);

create type app.teacher_presence_asset_visibility as enum (
  'visible',
  'hidden',
  'removed'
);

create type app.teacher_presence_mode as enum (
  'live_camera',
  'blur',
  'background',
  'presence_image'
);

create table app.teacher_presence_asset_libraries (
  teacher_id uuid not null,
  max_assets integer not null default 12,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_presence_asset_libraries_pkey
    primary key (teacher_id),

  constraint teacher_presence_asset_libraries_teacher_id_fkey
    foreign key (teacher_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint teacher_presence_asset_libraries_max_assets_check
    check (max_assets between 1 and 12)
);

create table app.teacher_presence_assets (
  id uuid not null default gen_random_uuid(),
  teacher_id uuid not null,
  media_asset_id uuid not null,
  asset_version bigint not null default 1,
  display_name text,
  library_status app.teacher_presence_asset_status not null default 'pending_media',
  visibility app.teacher_presence_asset_visibility not null default 'visible',
  sort_order integer not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  removed_at timestamptz,
  removed_by_subject_id uuid,

  constraint teacher_presence_assets_pkey
    primary key (id),

  constraint teacher_presence_assets_id_teacher_key
    unique (id, teacher_id),

  constraint teacher_presence_assets_teacher_media_key
    unique (teacher_id, media_asset_id),

  constraint teacher_presence_assets_teacher_id_fkey
    foreign key (teacher_id)
    references app.teacher_presence_asset_libraries (teacher_id)
    on delete cascade,

  constraint teacher_presence_assets_media_asset_id_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,

  constraint teacher_presence_assets_removed_by_subject_id_fkey
    foreign key (removed_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint teacher_presence_assets_asset_version_check
    check (asset_version > 0),

  constraint teacher_presence_assets_sort_order_check
    check (sort_order > 0),

  constraint teacher_presence_assets_display_name_check
    check (display_name is null or btrim(display_name) <> ''),

  constraint teacher_presence_assets_removed_status_check
    check (
      (
        library_status = 'removed'::app.teacher_presence_asset_status
        and visibility = 'removed'::app.teacher_presence_asset_visibility
        and removed_at is not null
      )
      or (
        library_status <> 'removed'::app.teacher_presence_asset_status
        and visibility <> 'removed'::app.teacher_presence_asset_visibility
        and removed_at is null
        and removed_by_subject_id is null
      )
    )
);

create index teacher_presence_assets_teacher_status_order_idx
  on app.teacher_presence_assets (
    teacher_id,
    library_status,
    visibility,
    sort_order,
    created_at
  );

create index teacher_presence_assets_media_asset_idx
  on app.teacher_presence_assets (media_asset_id);

create table app.teacher_presence_asset_selections (
  teacher_id uuid not null,
  presence_asset_id uuid not null,
  selected_at timestamptz not null default now(),
  selected_by_subject_id uuid not null,
  updated_at timestamptz not null default now(),

  constraint teacher_presence_asset_selections_pkey
    primary key (teacher_id),

  constraint teacher_presence_asset_selections_teacher_id_fkey
    foreign key (teacher_id)
    references app.teacher_presence_asset_libraries (teacher_id)
    on delete cascade,

  constraint teacher_presence_asset_selections_asset_teacher_fkey
    foreign key (presence_asset_id, teacher_id)
    references app.teacher_presence_assets (id, teacher_id)
    on delete restrict,

  constraint teacher_presence_asset_selections_selected_by_subject_id_fkey
    foreign key (selected_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict
);

create table app.teacher_presence_asset_activation_history (
  id uuid not null default gen_random_uuid(),
  teacher_id uuid not null,
  activation_version bigint not null,
  presence_mode app.teacher_presence_mode not null,
  presence_asset_id uuid,
  presence_asset_version bigint,
  activated_at timestamptz not null default now(),
  activated_by_subject_id uuid not null,
  audit_reason text not null default 'explicit_teacher_activation',
  created_at timestamptz not null default now(),

  constraint teacher_presence_asset_activation_history_pkey
    primary key (id),

  constraint teacher_presence_asset_activation_history_teacher_version_key
    unique (teacher_id, activation_version),

  constraint teacher_presence_asset_activation_history_id_teacher_key
    unique (id, teacher_id),

  constraint teacher_presence_asset_activation_history_teacher_id_fkey
    foreign key (teacher_id)
    references app.teacher_presence_asset_libraries (teacher_id)
    on delete cascade,

  constraint teacher_presence_asset_activation_history_asset_teacher_fkey
    foreign key (presence_asset_id, teacher_id)
    references app.teacher_presence_assets (id, teacher_id)
    on delete restrict,

  constraint teacher_presence_asset_activation_history_actor_fkey
    foreign key (activated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint teacher_presence_asset_activation_history_version_check
    check (activation_version > 0),

  constraint teacher_presence_asset_activation_history_audit_reason_check
    check (btrim(audit_reason) <> ''),

  constraint teacher_presence_asset_activation_history_mode_asset_check
    check (
      (
        presence_mode in (
          'background'::app.teacher_presence_mode,
          'presence_image'::app.teacher_presence_mode
        )
        and presence_asset_id is not null
        and presence_asset_version is not null
        and presence_asset_version > 0
      )
      or (
        presence_mode in (
          'live_camera'::app.teacher_presence_mode,
          'blur'::app.teacher_presence_mode
        )
        and presence_asset_id is null
        and presence_asset_version is null
      )
    )
);

create index teacher_presence_asset_activation_history_teacher_idx
  on app.teacher_presence_asset_activation_history (
    teacher_id,
    activation_version desc,
    activated_at desc
  );

create table app.teacher_presence_active_states (
  teacher_id uuid not null,
  current_presence_mode app.teacher_presence_mode not null,
  current_presence_asset_id uuid,
  activation_version bigint not null,
  activation_history_id uuid not null,
  activated_at timestamptz not null,
  updated_at timestamptz not null default now(),

  constraint teacher_presence_active_states_pkey
    primary key (teacher_id),

  constraint teacher_presence_active_states_teacher_id_fkey
    foreign key (teacher_id)
    references app.teacher_presence_asset_libraries (teacher_id)
    on delete cascade,

  constraint teacher_presence_active_states_asset_teacher_fkey
    foreign key (current_presence_asset_id, teacher_id)
    references app.teacher_presence_assets (id, teacher_id)
    on delete restrict,

  constraint teacher_presence_active_states_history_teacher_fkey
    foreign key (activation_history_id, teacher_id)
    references app.teacher_presence_asset_activation_history (id, teacher_id)
    on delete restrict,

  constraint teacher_presence_active_states_version_check
    check (activation_version > 0),

  constraint teacher_presence_active_states_mode_asset_check
    check (
      (
        current_presence_mode in (
          'background'::app.teacher_presence_mode,
          'presence_image'::app.teacher_presence_mode
        )
        and current_presence_asset_id is not null
      )
      or (
        current_presence_mode in (
          'live_camera'::app.teacher_presence_mode,
          'blur'::app.teacher_presence_mode
        )
        and current_presence_asset_id is null
      )
    )
);

create table app.teacher_presence_asset_audit_events (
  id uuid not null default gen_random_uuid(),
  teacher_id uuid not null,
  presence_asset_id uuid,
  activation_history_id uuid,
  event_type text not null,
  event_at timestamptz not null default now(),
  actor_subject_id uuid not null,
  audit_detail text,

  constraint teacher_presence_asset_audit_events_pkey
    primary key (id),

  constraint teacher_presence_asset_audit_events_teacher_id_fkey
    foreign key (teacher_id)
    references app.teacher_presence_asset_libraries (teacher_id)
    on delete cascade,

  constraint teacher_presence_asset_audit_events_asset_teacher_fkey
    foreign key (presence_asset_id, teacher_id)
    references app.teacher_presence_assets (id, teacher_id)
    on delete restrict,

  constraint teacher_presence_asset_audit_events_activation_teacher_fkey
    foreign key (activation_history_id, teacher_id)
    references app.teacher_presence_asset_activation_history (id, teacher_id)
    on delete restrict,

  constraint teacher_presence_asset_audit_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint teacher_presence_asset_audit_events_type_check
    check (
      event_type in (
        'upload_intent_created',
        'asset_available',
        'selection_changed',
        'activation_committed',
        'asset_removed',
        'media_deletion_delegated'
      )
    ),

  constraint teacher_presence_asset_audit_events_detail_check
    check (audit_detail is null or btrim(audit_detail) <> '')
);

create index teacher_presence_asset_audit_events_teacher_idx
  on app.teacher_presence_asset_audit_events (teacher_id, event_at desc, id);

create or replace function app.touch_teacher_presence_asset_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

create or replace function app.enforce_teacher_presence_asset_media_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_media app.media_assets%rowtype;
begin
  select *
    into v_media
  from app.media_assets
  where id = new.media_asset_id;

  if not found then
    raise exception 'teacher presence asset requires canonical media identity';
  end if;

  if v_media.purpose::text <> 'teacher_presence_asset' then
    raise exception 'teacher presence asset requires teacher_presence_asset media purpose';
  end if;

  if v_media.media_type <> 'image'::app.media_type then
    raise exception 'teacher presence asset requires image media';
  end if;

  if v_media.owner_user_id is distinct from new.teacher_id then
    raise exception 'teacher presence asset media must be owned by the same teacher';
  end if;

  if new.library_status = 'available'::app.teacher_presence_asset_status
     and v_media.state <> 'ready'::app.media_state then
    raise exception 'teacher presence asset availability requires canonical media readiness';
  end if;

  return new;
end;
$$;

create or replace function app.enforce_teacher_presence_asset_identity_immutability()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if new.id is distinct from old.id
     or new.teacher_id is distinct from old.teacher_id
     or new.media_asset_id is distinct from old.media_asset_id
     or new.asset_version is distinct from old.asset_version
     or new.created_at is distinct from old.created_at then
    raise exception 'teacher presence asset identity fields are immutable';
  end if;

  if old.library_status = 'removed'::app.teacher_presence_asset_status
     and (
       new.library_status is distinct from old.library_status
       or new.visibility is distinct from old.visibility
       or new.removed_at is distinct from old.removed_at
       or new.removed_by_subject_id is distinct from old.removed_by_subject_id
     ) then
    raise exception 'removed teacher presence assets cannot be restored or rewritten';
  end if;

  return new;
end;
$$;

create or replace function app.enforce_teacher_presence_asset_library_limit()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_max_assets integer;
  v_asset_count integer;
begin
  if new.library_status = 'removed'::app.teacher_presence_asset_status then
    return new;
  end if;

  select max_assets
    into v_max_assets
  from app.teacher_presence_asset_libraries
  where teacher_id = new.teacher_id;

  if v_max_assets is null then
    raise exception 'teacher presence asset library is missing';
  end if;

  select count(*)
    into v_asset_count
  from app.teacher_presence_assets
  where teacher_id = new.teacher_id
    and library_status <> 'removed'::app.teacher_presence_asset_status
    and (
      tg_op <> 'UPDATE'
      or id <> old.id
    );

  if v_asset_count + 1 > v_max_assets then
    raise exception 'teacher presence asset library limit exceeded';
  end if;

  return new;
end;
$$;

create or replace function app.enforce_teacher_presence_asset_selection_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_asset app.teacher_presence_assets%rowtype;
  v_media_state app.media_state;
begin
  select *
    into v_asset
  from app.teacher_presence_assets
  where id = new.presence_asset_id
    and teacher_id = new.teacher_id;

  if not found then
    raise exception 'teacher presence selection requires a teacher-owned asset';
  end if;

  if v_asset.library_status <> 'available'::app.teacher_presence_asset_status
     or v_asset.visibility <> 'visible'::app.teacher_presence_asset_visibility then
    raise exception 'teacher presence selection requires an available visible asset';
  end if;

  select state
    into v_media_state
  from app.media_assets
  where id = v_asset.media_asset_id;

  if v_media_state <> 'ready'::app.media_state then
    raise exception 'teacher presence selection requires canonical media readiness';
  end if;

  return new;
end;
$$;

create or replace function app.enforce_teacher_presence_asset_activation_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_asset app.teacher_presence_assets%rowtype;
  v_media_state app.media_state;
begin
  if new.presence_asset_id is null then
    return new;
  end if;

  select *
    into v_asset
  from app.teacher_presence_assets
  where id = new.presence_asset_id
    and teacher_id = new.teacher_id;

  if not found then
    raise exception 'teacher presence activation requires a teacher-owned asset';
  end if;

  if v_asset.library_status <> 'available'::app.teacher_presence_asset_status
     or v_asset.visibility <> 'visible'::app.teacher_presence_asset_visibility then
    raise exception 'teacher presence activation requires an available visible asset';
  end if;

  if new.presence_asset_version <> v_asset.asset_version then
    raise exception 'teacher presence activation version must match asset version';
  end if;

  select state
    into v_media_state
  from app.media_assets
  where id = v_asset.media_asset_id;

  if v_media_state <> 'ready'::app.media_state then
    raise exception 'teacher presence activation requires canonical media readiness';
  end if;

  return new;
end;
$$;

create or replace function app.enforce_teacher_presence_active_state_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_history app.teacher_presence_asset_activation_history%rowtype;
begin
  select *
    into v_history
  from app.teacher_presence_asset_activation_history
  where id = new.activation_history_id
    and teacher_id = new.teacher_id;

  if not found then
    raise exception 'teacher presence active state requires activation history';
  end if;

  if new.activation_version <> v_history.activation_version
     or new.current_presence_mode <> v_history.presence_mode
     or new.current_presence_asset_id is distinct from v_history.presence_asset_id
     or new.activated_at <> v_history.activated_at then
    raise exception 'teacher presence active state must mirror activation history';
  end if;

  return new;
end;
$$;

create or replace function app.block_teacher_presence_activation_history_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'teacher presence activation history is append-only';
end;
$$;

create or replace function app.block_teacher_presence_asset_audit_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'teacher presence asset audit events are append-only';
end;
$$;

create trigger teacher_presence_asset_libraries_touch_updated_at
before update on app.teacher_presence_asset_libraries
for each row
execute function app.touch_teacher_presence_asset_updated_at();

create trigger teacher_presence_assets_identity_immutability
before update on app.teacher_presence_assets
for each row
execute function app.enforce_teacher_presence_asset_identity_immutability();

create trigger teacher_presence_assets_media_contract
before insert or update on app.teacher_presence_assets
for each row
execute function app.enforce_teacher_presence_asset_media_contract();

create trigger teacher_presence_assets_library_limit
before insert or update on app.teacher_presence_assets
for each row
execute function app.enforce_teacher_presence_asset_library_limit();

create trigger teacher_presence_assets_touch_updated_at
before update on app.teacher_presence_assets
for each row
execute function app.touch_teacher_presence_asset_updated_at();

create trigger teacher_presence_asset_selections_contract
before insert or update on app.teacher_presence_asset_selections
for each row
execute function app.enforce_teacher_presence_asset_selection_contract();

create trigger teacher_presence_asset_selections_touch_updated_at
before update on app.teacher_presence_asset_selections
for each row
execute function app.touch_teacher_presence_asset_updated_at();

create trigger teacher_presence_asset_activation_history_contract
before insert on app.teacher_presence_asset_activation_history
for each row
execute function app.enforce_teacher_presence_asset_activation_contract();

create trigger teacher_presence_asset_activation_history_append_only_update
before update on app.teacher_presence_asset_activation_history
for each row
execute function app.block_teacher_presence_activation_history_mutation();

create trigger teacher_presence_asset_activation_history_append_only_delete
before delete on app.teacher_presence_asset_activation_history
for each row
execute function app.block_teacher_presence_activation_history_mutation();

create trigger teacher_presence_active_states_contract
before insert or update on app.teacher_presence_active_states
for each row
execute function app.enforce_teacher_presence_active_state_contract();

create trigger teacher_presence_active_states_touch_updated_at
before update on app.teacher_presence_active_states
for each row
execute function app.touch_teacher_presence_asset_updated_at();

create trigger teacher_presence_asset_audit_events_append_only_update
before update on app.teacher_presence_asset_audit_events
for each row
execute function app.block_teacher_presence_asset_audit_event_mutation();

create trigger teacher_presence_asset_audit_events_append_only_delete
before delete on app.teacher_presence_asset_audit_events
for each row
execute function app.block_teacher_presence_asset_audit_event_mutation();

alter table app.media_assets
  add constraint media_assets_teacher_presence_asset_image_only_check
  check (
    purpose::text <> 'teacher_presence_asset'
    or media_type = 'image'::app.media_type
  );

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
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media',
          'teacher_presence_asset'
        )
        and playback_format in ('jpg', 'png')
      )
      or (
        media_type = 'video'::app.media_type
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media'
        )
        and playback_format = 'hls'
        and playback_object_path = ('media/' || id::text || '/playback/hls/index.m3u8')
      )
      or (
        media_type = 'document'::app.media_type
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media'
        )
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
        and purpose::text in (
          'special_offer_composite_image',
          'special_offer_key_art_source'
        )
        and playback_format = 'jpg'
      )
    )
  );

comment on constraint media_assets_ready_canonical_format_matrix_check on app.media_assets is
  'Canonical ready playback-format matrix. Teacher Presence Assets consume Canonical Media image readiness only as jpg/png and never own media readiness.';

do $teacher_presence_asset_worker_contract$
declare
  v_source text;
  v_modified text;
begin
  select pg_get_functiondef(
    'app.canonical_worker_transition_media_asset(uuid,app.media_state,text,text,text,timestamptz,text,timestamptz)'::regprocedure
  )
    into v_source;

  v_modified := replace(
    v_source,
    $$if v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media')
         and v_asset.media_type = 'image'::app.media_type
         and v_playback_format not in ('jpg', 'png') then
        if v_asset.purpose::text = 'lesson_media' then
          raise exception 'ready lesson image media requires playback_format jpg or png';
        end if;
        raise exception 'ready exercise image media requires playback_format jpg or png';
      end if;$$,
    $$if v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media', 'teacher_presence_asset')
         and v_asset.media_type = 'image'::app.media_type
         and v_playback_format not in ('jpg', 'png') then
        if v_asset.purpose::text = 'lesson_media' then
          raise exception 'ready lesson image media requires playback_format jpg or png';
        end if;
        if v_asset.purpose::text = 'teacher_presence_asset' then
          raise exception 'ready teacher presence asset image media requires playback_format jpg or png';
        end if;
        raise exception 'ready exercise image media requires playback_format jpg or png';
      end if;$$
  );

  v_modified := replace(
    v_modified,
    $$(
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media')
          and v_playback_format in ('jpg', 'png')
        )$$,
    $$(
          v_asset.media_type = 'image'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media', 'teacher_presence_asset')
          and v_playback_format in ('jpg', 'png')
        )$$
  );

  if v_modified = v_source then
    raise exception 'teacher presence asset worker contract patch did not modify canonical worker function';
  end if;

  execute v_modified;
end $teacher_presence_asset_worker_contract$;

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
  'Canonical worker authority for media lifecycle transitions. Teacher Presence Asset media consumes image readiness only through Canonical Media.';

comment on table app.teacher_presence_asset_libraries is
  'Single canonical Teacher Presence Asset library per teacher. Owns visual identity library semantics only.';

comment on table app.teacher_presence_assets is
  'Canonical Teacher Presence Asset identity table. References Canonical Media identity without owning media lifecycle or physical storage.';

comment on table app.teacher_presence_asset_selections is
  'Teacher Presence Asset selection state. Selection is reversible teacher intent and never activates active Presence identity.';

comment on table app.teacher_presence_asset_activation_history is
  'Append-only Teacher Presence activation history. Activation is explicit, versioned, teacher-controlled, and preserves historical identity.';

comment on table app.teacher_presence_active_states is
  'Current active Teacher Presence state derived from explicit activation history.';

comment on table app.teacher_presence_asset_audit_events is
  'Append-only Teacher Presence Asset audit events for identity, selection, activation, removal, and delegated media lifecycle boundaries.';
