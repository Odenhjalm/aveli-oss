create table if not exists app.classroom_live_recording_controls (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  gathering_id uuid not null,
  live_activity_key text not null,
  recording_status text not null default 'recording_disabled',
  last_actor_subject_id uuid,
  last_request_id text,
  provider_name text,
  provider_command_status text not null default 'not_requested',
  provider_failure_reason_code text,
  reason_code text,
  enabled_at timestamptz,
  disabled_at timestamptz,
  start_requested_at timestamptz,
  started_at timestamptz,
  stop_requested_at timestamptz,
  stopped_at timestamptz,
  failed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_live_recording_controls_pkey primary key (id),

  constraint classroom_live_recording_controls_id_classroom_key
    unique (id, classroom_id),

  constraint classroom_live_recording_controls_classroom_gathering_key
    unique (classroom_id, gathering_id),

  constraint classroom_live_recording_controls_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_live_recording_controls_gathering_classroom_fkey
    foreign key (gathering_id, classroom_id)
    references app.classroom_schedules (id, classroom_id)
    on delete cascade,

  constraint classroom_live_recording_controls_actor_subject_id_fkey
    foreign key (last_actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_live_recording_controls_activity_key_check
    check (btrim(live_activity_key) <> ''),

  constraint classroom_live_recording_controls_status_check
    check (
      recording_status in (
        'recording_disabled',
        'recording_enabled',
        'recording_start_requested',
        'recording_active',
        'recording_stop_requested',
        'recording_stopped',
        'recording_unavailable',
        'recording_start_failed',
        'recording_stop_failed'
      )
    ),

  constraint classroom_live_recording_controls_provider_status_check
    check (
      provider_command_status in (
        'not_requested',
        'requested',
        'accepted',
        'rejected',
        'failed_closed'
      )
    ),

  constraint classroom_live_recording_controls_request_id_check
    check (last_request_id is null or btrim(last_request_id) <> ''),

  constraint classroom_live_recording_controls_provider_name_check
    check (provider_name is null or btrim(provider_name) <> ''),

  constraint classroom_live_recording_controls_failure_reason_check
    check (
      provider_failure_reason_code is null
      or provider_failure_reason_code ~ '^[a-z0-9_.:-]+$'
    ),

  constraint classroom_live_recording_controls_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.classroom_live_recording_control_events (
  id uuid not null default gen_random_uuid(),
  control_id uuid not null,
  classroom_id uuid not null,
  event_sequence bigint generated always as identity,
  control_event_sequence bigint not null,
  action text not null,
  event_type text not null,
  previous_recording_status text,
  next_recording_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  provider_name text,
  provider_command_status text not null default 'not_requested',
  provider_failure_reason_code text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint classroom_live_recording_control_events_pkey primary key (id),

  constraint classroom_live_recording_control_events_sequence_key
    unique (event_sequence),

  constraint classroom_live_recording_control_events_control_sequence_key
    unique (control_id, control_event_sequence),

  constraint classroom_live_recording_control_events_control_request_key
    unique (control_id, request_id),

  constraint classroom_live_recording_control_events_control_classroom_fkey
    foreign key (control_id, classroom_id)
    references app.classroom_live_recording_controls (id, classroom_id)
    on delete cascade,

  constraint classroom_live_recording_control_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_live_recording_control_events_action_check
    check (
      action in (
        'enable_recording',
        'disable_recording',
        'start_recording',
        'stop_recording',
        'project_recording_status'
      )
    ),

  constraint classroom_live_recording_control_events_type_check
    check (
      event_type in (
        'recording_transition_requested',
        'recording_transition_accepted',
        'recording_transition_rejected',
        'recording_transition_completed',
        'provider_command_accepted',
        'provider_command_rejected',
        'provider_command_failed_closed',
        'recording_status_projected'
      )
    ),

  constraint classroom_live_recording_control_events_previous_status_check
    check (
      previous_recording_status is null
      or previous_recording_status in (
        'recording_disabled',
        'recording_enabled',
        'recording_start_requested',
        'recording_active',
        'recording_stop_requested',
        'recording_stopped',
        'recording_unavailable',
        'recording_start_failed',
        'recording_stop_failed'
      )
    ),

  constraint classroom_live_recording_control_events_next_status_check
    check (
      next_recording_status in (
        'recording_disabled',
        'recording_enabled',
        'recording_start_requested',
        'recording_active',
        'recording_stop_requested',
        'recording_stopped',
        'recording_unavailable',
        'recording_start_failed',
        'recording_stop_failed'
      )
    ),

  constraint classroom_live_recording_control_events_provider_status_check
    check (
      provider_command_status in (
        'not_requested',
        'requested',
        'accepted',
        'rejected',
        'failed_closed'
      )
    ),

  constraint classroom_live_recording_control_events_request_id_check
    check (request_id is null or btrim(request_id) <> ''),

  constraint classroom_live_recording_control_events_provider_name_check
    check (provider_name is null or btrim(provider_name) <> ''),

  constraint classroom_live_recording_control_events_failure_reason_check
    check (
      provider_failure_reason_code is null
      or provider_failure_reason_code ~ '^[a-z0-9_.:-]+$'
    ),

  constraint classroom_live_recording_control_events_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint classroom_live_recording_control_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object')
);

create index if not exists classroom_live_recording_controls_classroom_status_idx
  on app.classroom_live_recording_controls (
    classroom_id,
    gathering_id,
    recording_status,
    updated_at desc
  );

create index if not exists classroom_live_recording_control_events_classroom_idx
  on app.classroom_live_recording_control_events (
    classroom_id,
    occurred_at desc,
    event_sequence desc
  );

create or replace function app.prevent_classroom_live_recording_control_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'classroom live recording control events are append-only evidence';
end;
$$;

drop trigger if exists classroom_live_recording_control_events_append_only
  on app.classroom_live_recording_control_events;

create trigger classroom_live_recording_control_events_append_only
before update or delete
on app.classroom_live_recording_control_events
for each row
execute function app.prevent_classroom_live_recording_control_event_mutation();

drop trigger if exists classroom_live_recording_controls_touch_updated_at
  on app.classroom_live_recording_controls;

create trigger classroom_live_recording_controls_touch_updated_at
before update
on app.classroom_live_recording_controls
for each row
execute function app.touch_classroom_current_state_row();

comment on table app.classroom_live_recording_controls is
  'Backend-owned Teacher Classroom recording control state for an active Classroom Live gathering. It stores teacher intent and status only; it is not Recording Artifact, Replay, Media, provider recording, provider room, transport, worker, webhook, attendance, presence, notification, or frontend truth.';

comment on table app.classroom_live_recording_control_events is
  'Append-only audit evidence for Teacher Classroom recording control transitions. Provider outcomes are subordinate evidence only and never publish Replay or create Recording Artifacts.';

comment on column app.classroom_live_recording_controls.live_activity_key is
  'Backend Classroom Live activity key used to correlate subordinate provider evidence. It is not provider room identity or Replay identity.';

comment on column app.classroom_live_recording_controls.recording_status is
  'Backend-owned teacher recording control status. Provider recording state, Recording Artifact review, Media promotion, and Replay publication are outside this substrate.';
