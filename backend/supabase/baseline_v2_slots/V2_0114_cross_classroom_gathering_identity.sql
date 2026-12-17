create table if not exists app.gatherings (
  id uuid not null default gen_random_uuid(),
  teacher_subject_id uuid not null,
  title text not null,
  description text,
  scheduled_start_at timestamptz not null,
  scheduled_end_at timestamptz not null,
  lifecycle_status text not null default 'scheduled',
  visibility_status text not null default 'visible',
  teacher_intent_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  created_by_subject_id uuid not null,
  updated_by_subject_id uuid,
  cancelled_at timestamptz,
  archived_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gatherings_pkey primary key (id),

  constraint gatherings_teacher_request_key
    unique (teacher_subject_id, request_id),

  constraint gatherings_teacher_subject_id_fkey
    foreign key (teacher_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gatherings_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gatherings_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gatherings_title_check
    check (btrim(title) <> '' and length(title) <= 140),

  constraint gatherings_description_check
    check (description is null or length(description) <= 1200),

  constraint gatherings_schedule_order_check
    check (scheduled_start_at < scheduled_end_at),

  constraint gatherings_lifecycle_status_check
    check (lifecycle_status in ('scheduled', 'cancelled', 'archived')),

  constraint gatherings_visibility_status_check
    check (visibility_status in ('visible', 'hidden')),

  constraint gatherings_teacher_intent_metadata_check
    check (jsonb_typeof(teacher_intent_metadata) = 'object'),

  constraint gatherings_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint gatherings_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gatherings_cancelled_at_check
    check (
      (lifecycle_status = 'cancelled' and cancelled_at is not null)
      or (lifecycle_status <> 'cancelled')
    ),

  constraint gatherings_archived_at_check
    check (
      (lifecycle_status = 'archived' and archived_at is not null)
      or (lifecycle_status <> 'archived')
    )
);

create table if not exists app.gathering_audience_definitions (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  audience_type text not null,
  criteria jsonb not null default '{}'::jsonb,
  criteria_fingerprint text not null,
  definition_status text not null default 'active',
  created_by_subject_id uuid not null,
  updated_by_subject_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_audience_definitions_pkey primary key (id),

  constraint gathering_audience_definitions_gathering_key
    unique (gathering_id),

  constraint gathering_audience_definitions_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade,

  constraint gathering_audience_definitions_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gathering_audience_definitions_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gathering_audience_definitions_type_check
    check (
      audience_type in (
        'specific_classrooms',
        'course_families',
        'intro_learners',
        'progression_stage',
        'membership_tier',
        'teacher_selection',
        'dynamic_audience',
        'future_cohort'
      )
    ),

  constraint gathering_audience_definitions_criteria_check
    check (jsonb_typeof(criteria) = 'object'),

  constraint gathering_audience_definitions_fingerprint_check
    check (criteria_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_audience_definitions_status_check
    check (definition_status in ('active', 'archived'))
);

create table if not exists app.gathering_lifecycle_events (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  audience_definition_id uuid,
  event_sequence bigint generated always as identity,
  gathering_event_sequence bigint not null,
  event_type text not null,
  previous_lifecycle_status text,
  next_lifecycle_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_lifecycle_events_pkey primary key (id),

  constraint gathering_lifecycle_events_sequence_key
    unique (event_sequence),

  constraint gathering_lifecycle_events_gathering_sequence_key
    unique (gathering_id, gathering_event_sequence),

  constraint gathering_lifecycle_events_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade,

  constraint gathering_lifecycle_events_audience_definition_id_fkey
    foreign key (audience_definition_id)
    references app.gathering_audience_definitions (id)
    on delete set null,

  constraint gathering_lifecycle_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gathering_lifecycle_events_type_check
    check (
      event_type in (
        'gathering_created',
        'gathering_updated',
        'gathering_cancelled'
      )
    ),

  constraint gathering_lifecycle_events_previous_status_check
    check (
      previous_lifecycle_status is null
      or previous_lifecycle_status in ('scheduled', 'cancelled', 'archived')
    ),

  constraint gathering_lifecycle_events_next_status_check
    check (next_lifecycle_status in ('scheduled', 'cancelled', 'archived')),

  constraint gathering_lifecycle_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint gathering_lifecycle_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_lifecycle_events_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint gathering_lifecycle_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object')
);

create unique index if not exists gathering_lifecycle_events_request_idx
  on app.gathering_lifecycle_events (gathering_id, request_id)
  where request_id is not null;

create index if not exists gatherings_teacher_status_start_idx
  on app.gatherings (
    teacher_subject_id,
    lifecycle_status,
    scheduled_start_at desc,
    id desc
  );

create index if not exists gathering_audience_definitions_type_idx
  on app.gathering_audience_definitions (
    audience_type,
    created_at desc,
    id desc
  );

create index if not exists gathering_lifecycle_events_gathering_idx
  on app.gathering_lifecycle_events (
    gathering_id,
    event_sequence desc
  );

create or replace function app.touch_gathering_current_state_row()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create or replace function app.reject_gathering_lifecycle_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'gathering_lifecycle_events rows are append-only';
end;
$$;

drop trigger if exists gatherings_touch_updated_at
  on app.gatherings;

create trigger gatherings_touch_updated_at
before update
on app.gatherings
for each row
execute function app.touch_gathering_current_state_row();

drop trigger if exists gathering_audience_definitions_touch_updated_at
  on app.gathering_audience_definitions;

create trigger gathering_audience_definitions_touch_updated_at
before update
on app.gathering_audience_definitions
for each row
execute function app.touch_gathering_current_state_row();

drop trigger if exists gathering_lifecycle_events_append_only
  on app.gathering_lifecycle_events;

create trigger gathering_lifecycle_events_append_only
before update or delete
on app.gathering_lifecycle_events
for each row
execute function app.reject_gathering_lifecycle_event_mutation();

comment on table app.gatherings is
  'Canonical Cross-Classroom Live Gathering identity. Owns teacher intent, schedule meaning, lifecycle, and relationship to one Audience definition; does not own Classroom identity, eligible Classrooms, eligible Learners, Live Broadcast, Recording, Replay, Conversation, Home, Notification, provider, media, or frontend truth.';

comment on table app.gathering_audience_definitions is
  'Canonical Audience definition for one Gathering. Stores teacher targeting criteria only; does not resolve eligible Classrooms, eligible Learners, membership, progression, cohorts, Home visibility, Replay access, or Notification recipients.';

comment on table app.gathering_lifecycle_events is
  'Append-only audit evidence for Gathering identity and lifecycle changes. It does not resolve Audience or create downstream projection truth.';

comment on column app.gatherings.id is
  'Permanent Gathering identity owned by Backend Gathering Authority. It is not a Classroom id, schedule id, provider id, Recording id, Replay id, or Home event id.';

comment on column app.gatherings.teacher_subject_id is
  'Teacher intent author for the Gathering. Teacher identity is an input authority and does not transfer ownership to the frontend.';

comment on column app.gatherings.request_fingerprint is
  'SHA-256 fingerprint of canonical teacher intent and Audience definition for idempotent Gathering creation.';

comment on column app.gathering_audience_definitions.criteria is
  'Audience definition criteria only. Criteria may reference future audience types but must not contain resolved eligibility output.';
