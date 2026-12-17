create table if not exists app.gathering_audience_resolutions (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  audience_definition_id uuid not null,
  resolution_status text not null default 'current',
  audience_type text not null,
  criteria_fingerprint text not null,
  input_fingerprint text not null,
  request_id text not null,
  request_fingerprint text not null,
  eligible_classroom_count integer not null default 0,
  eligible_learner_count integer not null default 0,
  failure_code text,
  failure_detail text,
  resolution_metadata jsonb not null default '{}'::jsonb,
  resolved_by_subject_id uuid,
  resolved_at timestamptz not null default now(),
  stale_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_audience_resolutions_pkey primary key (id),

  constraint gathering_audience_resolutions_audience_key
    unique (audience_definition_id),

  constraint gathering_audience_resolutions_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade,

  constraint gathering_audience_resolutions_audience_definition_id_fkey
    foreign key (audience_definition_id)
    references app.gathering_audience_definitions (id)
    on delete cascade,

  constraint gathering_audience_resolutions_resolved_by_subject_id_fkey
    foreign key (resolved_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gathering_audience_resolutions_status_check
    check (resolution_status in ('current', 'blocked', 'stale', 'unavailable')),

  constraint gathering_audience_resolutions_audience_type_check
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

  constraint gathering_audience_resolutions_criteria_fingerprint_check
    check (criteria_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_audience_resolutions_input_fingerprint_check
    check (input_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_audience_resolutions_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint gathering_audience_resolutions_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_audience_resolutions_counts_check
    check (eligible_classroom_count >= 0 and eligible_learner_count >= 0),

  constraint gathering_audience_resolutions_failure_code_check
    check (
      failure_code is null
      or (failure_code ~ '^[a-z0-9_.:-]+$' and length(failure_code) <= 128)
    ),

  constraint gathering_audience_resolutions_failure_status_check
    check (
      (resolution_status = 'current' and failure_code is null)
      or (resolution_status <> 'current')
    ),

  constraint gathering_audience_resolutions_metadata_check
    check (jsonb_typeof(resolution_metadata) = 'object')
);

create table if not exists app.gathering_audience_resolution_classrooms (
  id uuid not null default gen_random_uuid(),
  resolution_id uuid not null,
  gathering_id uuid not null,
  audience_definition_id uuid not null,
  classroom_id uuid not null,
  eligibility_state text not null default 'eligible',
  reason_code text not null,
  source_authority text not null,
  source_snapshot jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint gathering_audience_resolution_classrooms_pkey primary key (id),

  constraint gathering_audience_resolution_classrooms_resolution_classroom_key
    unique (resolution_id, classroom_id),

  constraint gathering_audience_resolution_classrooms_resolution_id_fkey
    foreign key (resolution_id)
    references app.gathering_audience_resolutions (id)
    on delete cascade,

  constraint gathering_audience_resolution_classrooms_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade,

  constraint gathering_audience_resolution_classrooms_audience_definition_id_fkey
    foreign key (audience_definition_id)
    references app.gathering_audience_definitions (id)
    on delete cascade,

  constraint gathering_audience_resolution_classrooms_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint gathering_audience_resolution_classrooms_state_check
    check (eligibility_state = 'eligible'),

  constraint gathering_audience_resolution_classrooms_reason_code_check
    check (reason_code ~ '^[a-z0-9_.:-]+$' and length(reason_code) <= 128),

  constraint gathering_audience_resolution_classrooms_source_authority_check
    check (btrim(source_authority) <> '' and length(source_authority) <= 160),

  constraint gathering_audience_resolution_classrooms_source_snapshot_check
    check (jsonb_typeof(source_snapshot) = 'object')
);

create table if not exists app.gathering_audience_resolution_learners (
  id uuid not null default gen_random_uuid(),
  resolution_id uuid not null,
  gathering_id uuid not null,
  audience_definition_id uuid not null,
  learner_subject_id uuid not null,
  eligibility_state text not null default 'eligible',
  reason_code text not null,
  source_authority text not null,
  source_snapshot jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint gathering_audience_resolution_learners_pkey primary key (id),

  constraint gathering_audience_resolution_learners_resolution_learner_key
    unique (resolution_id, learner_subject_id),

  constraint gathering_audience_resolution_learners_resolution_id_fkey
    foreign key (resolution_id)
    references app.gathering_audience_resolutions (id)
    on delete cascade,

  constraint gathering_audience_resolution_learners_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade,

  constraint gathering_audience_resolution_learners_audience_definition_id_fkey
    foreign key (audience_definition_id)
    references app.gathering_audience_definitions (id)
    on delete cascade,

  constraint gathering_audience_resolution_learners_learner_subject_id_fkey
    foreign key (learner_subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint gathering_audience_resolution_learners_state_check
    check (eligibility_state = 'eligible'),

  constraint gathering_audience_resolution_learners_reason_code_check
    check (reason_code ~ '^[a-z0-9_.:-]+$' and length(reason_code) <= 128),

  constraint gathering_audience_resolution_learners_source_authority_check
    check (btrim(source_authority) <> '' and length(source_authority) <= 160),

  constraint gathering_audience_resolution_learners_source_snapshot_check
    check (jsonb_typeof(source_snapshot) = 'object')
);

create table if not exists app.gathering_audience_resolution_events (
  id uuid not null default gen_random_uuid(),
  resolution_id uuid,
  gathering_id uuid not null,
  audience_definition_id uuid not null,
  event_sequence bigint generated always as identity,
  resolution_event_sequence bigint not null,
  event_type text not null,
  previous_resolution_status text,
  next_resolution_status text not null,
  actor_subject_id uuid,
  request_id text,
  request_fingerprint text,
  input_fingerprint text,
  event_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_audience_resolution_events_pkey primary key (id),

  constraint gathering_audience_resolution_events_sequence_key
    unique (event_sequence),

  constraint gathering_audience_resolution_events_audience_sequence_key
    unique (audience_definition_id, resolution_event_sequence),

  constraint gathering_audience_resolution_events_resolution_id_fkey
    foreign key (resolution_id)
    references app.gathering_audience_resolutions (id)
    on delete set null,

  constraint gathering_audience_resolution_events_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade,

  constraint gathering_audience_resolution_events_audience_definition_id_fkey
    foreign key (audience_definition_id)
    references app.gathering_audience_definitions (id)
    on delete cascade,

  constraint gathering_audience_resolution_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gathering_audience_resolution_events_type_check
    check (
      event_type in (
        'resolution_completed',
        'resolution_blocked',
        'resolution_unavailable'
      )
    ),

  constraint gathering_audience_resolution_events_previous_status_check
    check (
      previous_resolution_status is null
      or previous_resolution_status in ('current', 'blocked', 'stale', 'unavailable')
    ),

  constraint gathering_audience_resolution_events_next_status_check
    check (next_resolution_status in ('current', 'blocked', 'stale', 'unavailable')),

  constraint gathering_audience_resolution_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint gathering_audience_resolution_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_audience_resolution_events_input_fingerprint_check
    check (input_fingerprint is null or input_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint gathering_audience_resolution_events_metadata_check
    check (jsonb_typeof(event_metadata) = 'object')
);

create unique index if not exists gathering_audience_resolution_events_request_idx
  on app.gathering_audience_resolution_events (audience_definition_id, request_id)
  where request_id is not null;

create index if not exists gathering_audience_resolutions_gathering_idx
  on app.gathering_audience_resolutions (
    gathering_id,
    resolution_status,
    updated_at desc,
    id desc
  );

create index if not exists gathering_audience_resolution_classrooms_classroom_idx
  on app.gathering_audience_resolution_classrooms (
    classroom_id,
    resolution_id
  );

create index if not exists gathering_audience_resolution_learners_learner_idx
  on app.gathering_audience_resolution_learners (
    learner_subject_id,
    resolution_id
  );

create index if not exists gathering_audience_resolution_events_audience_idx
  on app.gathering_audience_resolution_events (
    audience_definition_id,
    event_sequence desc
  );

create or replace function app.touch_gathering_audience_resolution_row()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create or replace function app.reject_gathering_audience_resolution_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'gathering_audience_resolution_events rows are append-only';
end;
$$;

drop trigger if exists gathering_audience_resolutions_touch_updated_at
  on app.gathering_audience_resolutions;

create trigger gathering_audience_resolutions_touch_updated_at
before update
on app.gathering_audience_resolutions
for each row
execute function app.touch_gathering_audience_resolution_row();

drop trigger if exists gathering_audience_resolution_events_append_only
  on app.gathering_audience_resolution_events;

create trigger gathering_audience_resolution_events_append_only
before update or delete
on app.gathering_audience_resolution_events
for each row
execute function app.reject_gathering_audience_resolution_event_mutation();

comment on table app.gathering_audience_resolutions is
  'Current backend-owned Audience Resolution state for one Gathering Audience definition. Owns resolution state and eligibility counts only; does not own Gathering, Audience definition, Classroom, Learner, Home, Replay, Recording, Live Broadcast, Notification, provider, media, or frontend truth.';

comment on table app.gathering_audience_resolution_classrooms is
  'Eligible Classroom output rows produced by Backend Audience Resolution Authority. Classroom identity remains owned by Classroom Authority.';

comment on table app.gathering_audience_resolution_learners is
  'Eligible Learner output rows produced by Backend Audience Resolution Authority. Learner identity remains owned by app subject/auth authority and enrollment/membership source authorities.';

comment on table app.gathering_audience_resolution_events is
  'Append-only audit evidence for Audience Resolution runs. Events do not project Home, Classroom, Replay, Recording, Notification, provider, media, or frontend truth.';

comment on column app.gathering_audience_resolutions.input_fingerprint is
  'SHA-256 fingerprint of Gathering identity, Audience definition identity, Audience type, and criteria fingerprint consumed by the resolver.';

comment on column app.gathering_audience_resolution_classrooms.classroom_id is
  'Resolved eligible Classroom identity reference. This row owns only eligibility membership for the Gathering Audience.';

comment on column app.gathering_audience_resolution_learners.learner_subject_id is
  'Resolved eligible learner app subject reference. This row owns only eligibility membership for the Gathering Audience.';
