create table if not exists app.classrooms (
  id uuid not null default gen_random_uuid(),
  course_id uuid not null,
  lesson_id uuid,
  owner_subject_id uuid not null,
  created_by_subject_id uuid not null,
  lifecycle_status text not null default 'draft',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classrooms_pkey primary key (id),

  constraint classrooms_course_id_fkey
    foreign key (course_id)
    references app.courses (id),

  constraint classrooms_lesson_id_fkey
    foreign key (lesson_id)
    references app.lessons (id),

  constraint classrooms_owner_subject_id_fkey
    foreign key (owner_subject_id)
    references app.auth_subjects (user_id),

  constraint classrooms_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id),

  constraint classrooms_lifecycle_status_check
    check (lifecycle_status in ('draft', 'active', 'archived'))
);

create index if not exists classrooms_course_status_idx
  on app.classrooms (course_id, lifecycle_status, created_at desc, id desc);

create index if not exists classrooms_lesson_idx
  on app.classrooms (lesson_id)
  where lesson_id is not null;

create index if not exists classrooms_owner_status_idx
  on app.classrooms (
    owner_subject_id,
    lifecycle_status,
    updated_at desc,
    id desc
  );

create table if not exists app.classroom_schedules (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  scheduled_start_at timestamptz not null,
  scheduled_end_at timestamptz not null,
  schedule_status text not null default 'draft',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_schedules_pkey primary key (id),

  constraint classroom_schedules_id_classroom_id_key
    unique (id, classroom_id),

  constraint classroom_schedules_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id),

  constraint classroom_schedules_status_check
    check (schedule_status in ('draft', 'scheduled', 'cancelled', 'archived')),

  constraint classroom_schedules_time_order_check
    check (scheduled_start_at < scheduled_end_at)
);

create index if not exists classroom_schedules_classroom_time_idx
  on app.classroom_schedules (
    classroom_id,
    scheduled_start_at,
    scheduled_end_at,
    id
  );

create index if not exists classroom_schedules_status_time_idx
  on app.classroom_schedules (
    schedule_status,
    scheduled_start_at,
    id
  );

create table if not exists app.classroom_sessions (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  schedule_id uuid not null,
  lifecycle_status text not null default 'draft',
  started_at timestamptz,
  ended_at timestamptz,
  cancelled_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_sessions_pkey primary key (id),

  constraint classroom_sessions_id_classroom_id_key
    unique (id, classroom_id),

  constraint classroom_sessions_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id),

  constraint classroom_sessions_schedule_id_classroom_id_fkey
    foreign key (schedule_id, classroom_id)
    references app.classroom_schedules (id, classroom_id),

  constraint classroom_sessions_lifecycle_status_check
    check (
      lifecycle_status in ('draft', 'scheduled', 'live', 'ended', 'cancelled')
    ),

  constraint classroom_sessions_lifecycle_timestamp_check
    check (
      (
        lifecycle_status in ('draft', 'scheduled')
        and started_at is null
        and ended_at is null
        and cancelled_at is null
      )
      or (
        lifecycle_status = 'live'
        and started_at is not null
        and ended_at is null
        and cancelled_at is null
      )
      or (
        lifecycle_status = 'ended'
        and started_at is not null
        and ended_at is not null
        and cancelled_at is null
        and started_at <= ended_at
      )
      or (
        lifecycle_status = 'cancelled'
        and started_at is null
        and ended_at is null
        and cancelled_at is not null
      )
    )
);

create index if not exists classroom_sessions_classroom_status_idx
  on app.classroom_sessions (
    classroom_id,
    lifecycle_status,
    updated_at desc,
    id desc
  );

create index if not exists classroom_sessions_schedule_idx
  on app.classroom_sessions (schedule_id, id);

create table if not exists app.classroom_session_events (
  id uuid not null default gen_random_uuid(),
  session_id uuid not null,
  classroom_id uuid not null,
  event_sequence bigint generated always as identity unique,
  session_event_sequence bigint not null,
  event_type text not null,
  previous_lifecycle_status text,
  next_lifecycle_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint classroom_session_events_pkey primary key (id),

  constraint classroom_session_events_session_sequence_key
    unique (session_id, session_event_sequence),

  constraint classroom_session_events_request_key
    unique (session_id, request_id),

  constraint classroom_session_events_session_id_classroom_id_fkey
    foreign key (session_id, classroom_id)
    references app.classroom_sessions (id, classroom_id),

  constraint classroom_session_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id),

  constraint classroom_session_events_session_sequence_check
    check (session_event_sequence > 0),

  constraint classroom_session_events_event_type_check
    check (
      event_type in (
        'created',
        'scheduled',
        'started',
        'ended',
        'cancelled',
        'correction_recorded'
      )
    ),

  constraint classroom_session_events_previous_status_check
    check (
      previous_lifecycle_status is null
      or previous_lifecycle_status in (
        'draft',
        'scheduled',
        'live',
        'ended',
        'cancelled'
      )
    ),

  constraint classroom_session_events_next_status_check
    check (
      next_lifecycle_status in (
        'draft',
        'scheduled',
        'live',
        'ended',
        'cancelled'
      )
    ),

  constraint classroom_session_events_transition_check
    check (
      (
        event_type = 'created'
        and previous_lifecycle_status is null
        and next_lifecycle_status = 'draft'
      )
      or (
        event_type = 'scheduled'
        and previous_lifecycle_status = 'draft'
        and next_lifecycle_status = 'scheduled'
      )
      or (
        event_type = 'started'
        and previous_lifecycle_status = 'scheduled'
        and next_lifecycle_status = 'live'
      )
      or (
        event_type = 'ended'
        and previous_lifecycle_status = 'live'
        and next_lifecycle_status = 'ended'
      )
      or (
        event_type = 'cancelled'
        and previous_lifecycle_status in ('draft', 'scheduled')
        and next_lifecycle_status = 'cancelled'
      )
      or (
        event_type = 'correction_recorded'
        and previous_lifecycle_status is not null
        and previous_lifecycle_status <> next_lifecycle_status
        and reason_code is not null
      )
    ),

  constraint classroom_session_events_reason_code_check
    check (
      reason_code is null
      or (
        btrim(reason_code) <> ''
        and reason_code = lower(reason_code)
        and reason_code ~ '^[a-z0-9_.:-]+$'
      )
    ),

  constraint classroom_session_events_request_id_check
    check (
      request_id is null
      or (
        btrim(request_id) <> ''
        and char_length(request_id) <= 128
      )
    ),

  constraint classroom_session_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index if not exists classroom_session_events_session_sequence_idx
  on app.classroom_session_events (
    session_id,
    session_event_sequence,
    event_sequence
  );

create index if not exists classroom_session_events_classroom_recent_idx
  on app.classroom_session_events (
    classroom_id,
    occurred_at desc,
    event_sequence desc
  );

create index if not exists classroom_session_events_type_recent_idx
  on app.classroom_session_events (
    event_type,
    occurred_at desc,
    event_sequence desc
  );

create index if not exists classroom_session_events_actor_recent_idx
  on app.classroom_session_events (
    actor_subject_id,
    occurred_at desc,
    event_sequence desc
  )
  where actor_subject_id is not null;

create or replace function app.touch_classroom_current_state_row()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create or replace function app.enforce_classrooms_lesson_course_match()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_lesson_course_id uuid;
begin
  if new.lesson_id is null then
    return new;
  end if;

  select l.course_id
    into v_lesson_course_id
  from app.lessons as l
  where l.id = new.lesson_id;

  if v_lesson_course_id is distinct from new.course_id then
    raise exception 'classroom lesson_id must belong to classroom course_id';
  end if;

  return new;
end;
$$;

create or replace function app.reject_classroom_session_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'classroom_session_events rows are append-only';
end;
$$;

drop trigger if exists classrooms_lesson_course_match
  on app.classrooms;

create trigger classrooms_lesson_course_match
before insert or update
on app.classrooms
for each row
execute function app.enforce_classrooms_lesson_course_match();

drop trigger if exists classrooms_touch_timestamps
  on app.classrooms;

create trigger classrooms_touch_timestamps
before update
on app.classrooms
for each row
execute function app.touch_classroom_current_state_row();

drop trigger if exists classroom_schedules_touch_timestamps
  on app.classroom_schedules;

create trigger classroom_schedules_touch_timestamps
before update
on app.classroom_schedules
for each row
execute function app.touch_classroom_current_state_row();

drop trigger if exists classroom_sessions_touch_timestamps
  on app.classroom_sessions;

create trigger classroom_sessions_touch_timestamps
before update
on app.classroom_sessions
for each row
execute function app.touch_classroom_current_state_row();

drop trigger if exists classroom_session_events_append_only
  on app.classroom_session_events;

create trigger classroom_session_events_append_only
before update or delete
on app.classroom_session_events
for each row
execute function app.reject_classroom_session_event_mutation();

comment on table app.classrooms is
  'Canonical live classroom identity and stable course/lesson attachment substrate. This table does not store provider, chat, presence, attendance, recording, media, notification, drip, completion, or frontend truth.';

comment on column app.classrooms.course_id is
  'Stable course identity reference. Classroom truth remains in the classroom domain and does not mutate course truth.';

comment on column app.classrooms.lesson_id is
  'Optional stable lesson identity reference. When supplied, it must belong to the classroom course and does not make the classroom a lesson subtype.';

comment on column app.classrooms.owner_subject_id is
  'Backend-authenticated app subject that owns the classroom management surface.';

comment on column app.classrooms.created_by_subject_id is
  'Backend-authenticated app subject that created the classroom identity row.';

comment on column app.classrooms.lifecycle_status is
  'Backend-owned classroom identity lifecycle: draft, active, or archived. This is not session live state and not provider state.';

comment on table app.classroom_schedules is
  'Canonical live classroom schedule substrate separate from course drip. This table does not store drip unlocks, course progression, provider state, LiveKit state, or frontend countdowns.';

comment on column app.classroom_schedules.scheduled_start_at is
  'Backend-owned scheduled start timestamp for the classroom event.';

comment on column app.classroom_schedules.scheduled_end_at is
  'Backend-owned scheduled end timestamp for the classroom event. It must be after scheduled_start_at.';

comment on column app.classroom_schedules.schedule_status is
  'Backend-owned schedule lifecycle: draft, scheduled, cancelled, or archived. This is schedule truth only, not provider or drip truth.';

comment on table app.classroom_sessions is
  'Current backend-owned classroom session lifecycle source row. This table does not store provider rooms, tokens, chat, presence, attendance, recordings, media, notifications, or completion.';

comment on column app.classroom_sessions.lifecycle_status is
  'Backend-owned session lifecycle: draft, scheduled, live, ended, or cancelled. Live means Aveli session lifecycle state only and does not activate LiveKit or WebRTC.';

comment on column app.classroom_sessions.started_at is
  'Backend-owned timestamp for the transition into live lifecycle state.';

comment on column app.classroom_sessions.ended_at is
  'Backend-owned timestamp for the transition into ended lifecycle state.';

comment on column app.classroom_sessions.cancelled_at is
  'Backend-owned timestamp for cancellation before live transport exists.';

comment on table app.classroom_session_events is
  'Append-only live classroom session lifecycle event ledger. It preserves lifecycle history for deterministic replay and does not store provider, chat, presence, attendance, recording, media, notification, completion, or frontend truth.';

comment on column app.classroom_session_events.event_sequence is
  'Database-generated global monotonic sequence for deterministic lifecycle-event ordering across the classroom substrate.';

comment on column app.classroom_session_events.session_event_sequence is
  'Backend-owned monotonic sequence scoped to one classroom session. Together with session_id it is unique and replayable.';

comment on column app.classroom_session_events.event_type is
  'Backend-owned lifecycle event type. Allowed values cover creation, scheduling, start, end, cancellation, and audited correction evidence only.';

comment on column app.classroom_session_events.previous_lifecycle_status is
  'Lifecycle status observed before the transition. Null is allowed only for the initial created event.';

comment on column app.classroom_session_events.next_lifecycle_status is
  'Lifecycle status observed after the transition.';

comment on column app.classroom_session_events.actor_subject_id is
  'Optional backend-authenticated actor subject for lifecycle audit context.';

comment on column app.classroom_session_events.reason_code is
  'Optional normalized backend-owned reason code for lifecycle audit and correction context.';

comment on column app.classroom_session_events.request_id is
  'Optional backend-owned idempotency/correlation key. When supplied, it is unique per classroom session.';

comment on column app.classroom_session_events.metadata is
  'Optional structured lifecycle audit metadata. It must be a JSON object and must not be used as current classroom state truth.';

comment on column app.classroom_session_events.occurred_at is
  'Backend-owned lifecycle event occurrence timestamp.';
