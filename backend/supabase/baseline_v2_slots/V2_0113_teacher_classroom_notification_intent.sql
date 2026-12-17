alter table app.notification_preferences
  drop constraint if exists notification_preferences_type_check;

alter table app.notification_preferences
  add constraint notification_preferences_type_check
  check (
    type in (
      'lesson_drip',
      'purchase',
      'message',
      'course_withdrawn',
      'classroom_teacher_intent'
    )
  );

comment on constraint notification_preferences_type_check
  on app.notification_preferences is
  'Backend-supported notification preference types. Classroom teacher notification intent remains backend-owned and does not expose delivery channels to teachers.';

create table if not exists app.classroom_notification_intents (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  teacher_subject_id uuid not null,
  intent_type text not null,
  intent_status text not null default 'pending',
  title text not null,
  message text,
  source_entity_type text,
  source_entity_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  dedup_key text not null,
  audience_count integer not null default 0,
  notification_count integer not null default 0,
  delivery_count integer not null default 0,
  preference_evaluation_status text not null default 'not_evaluated',
  rate_limit_key text not null,
  rate_limit_status text not null default 'not_limited',
  reason_code text,
  audit_metadata jsonb not null default '{}'::jsonb,
  queued_at timestamptz,
  delivered_at timestamptz,
  cancelled_at timestamptz,
  unavailable_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_notification_intents_pkey primary key (id),

  constraint classroom_notification_intents_id_classroom_key
    unique (id, classroom_id),

  constraint classroom_notification_intents_request_key
    unique (classroom_id, teacher_subject_id, request_id),

  constraint classroom_notification_intents_dedup_key_key
    unique (dedup_key),

  constraint classroom_notification_intents_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_notification_intents_teacher_subject_id_fkey
    foreign key (teacher_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_notification_intents_type_check
    check (
      intent_type in (
        'teacher_board_published',
        'live_starts_soon',
        'live_starts_now',
        'course_material_published',
        'replay_published',
        'important_announcement',
        'manual_message'
      )
    ),

  constraint classroom_notification_intents_status_check
    check (
      intent_status in (
        'pending',
        'queued',
        'delivered',
        'cancelled',
        'unavailable'
      )
    ),

  constraint classroom_notification_intents_source_type_check
    check (
      source_entity_type is null
      or source_entity_type in (
        'teacher_board',
        'live',
        'course_material',
        'replay',
        'manual'
      )
    ),

  constraint classroom_notification_intents_title_check
    check (btrim(title) <> '' and length(title) <= 160),

  constraint classroom_notification_intents_message_check
    check (message is null or length(message) <= 500),

  constraint classroom_notification_intents_request_id_check
    check (btrim(request_id) <> ''),

  constraint classroom_notification_intents_fingerprint_check
    check (btrim(request_fingerprint) <> ''),

  constraint classroom_notification_intents_dedup_key_check
    check (btrim(dedup_key) <> ''),

  constraint classroom_notification_intents_counts_check
    check (
      audience_count >= 0
      and notification_count >= 0
      and delivery_count >= 0
    ),

  constraint classroom_notification_intents_preference_status_check
    check (
      preference_evaluation_status in (
        'not_evaluated',
        'evaluated',
        'suppressed'
      )
    ),

  constraint classroom_notification_intents_rate_limit_key_check
    check (btrim(rate_limit_key) <> ''),

  constraint classroom_notification_intents_rate_limit_status_check
    check (
      rate_limit_status in (
        'not_limited',
        'limited'
      )
    ),

  constraint classroom_notification_intents_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint classroom_notification_intents_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object')
);

create table if not exists app.classroom_notification_intent_events (
  id uuid not null default gen_random_uuid(),
  intent_id uuid not null,
  classroom_id uuid not null,
  event_sequence bigint generated always as identity,
  intent_event_sequence bigint not null,
  event_type text not null,
  previous_status text,
  next_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint classroom_notification_intent_events_pkey primary key (id),

  constraint classroom_notification_intent_events_sequence_key
    unique (event_sequence),

  constraint classroom_notification_intent_events_intent_sequence_key
    unique (intent_id, intent_event_sequence),

  constraint classroom_notification_intent_events_intent_request_key
    unique (intent_id, request_id),

  constraint classroom_notification_intent_events_intent_classroom_fkey
    foreign key (intent_id, classroom_id)
    references app.classroom_notification_intents (id, classroom_id)
    on delete cascade,

  constraint classroom_notification_intent_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_notification_intent_events_type_check
    check (
      event_type in (
        'teacher_intent_received',
        'candidate_created',
        'candidate_rejected',
        'candidate_queued',
        'candidate_cancelled',
        'delivery_accepted',
        'status_projected'
      )
    ),

  constraint classroom_notification_intent_events_previous_status_check
    check (
      previous_status is null
      or previous_status in (
        'pending',
        'queued',
        'delivered',
        'cancelled',
        'unavailable'
      )
    ),

  constraint classroom_notification_intent_events_next_status_check
    check (
      next_status in (
        'pending',
        'queued',
        'delivered',
        'cancelled',
        'unavailable'
      )
    ),

  constraint classroom_notification_intent_events_request_id_check
    check (request_id is null or btrim(request_id) <> ''),

  constraint classroom_notification_intent_events_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint classroom_notification_intent_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object')
);

create index if not exists classroom_notification_intents_classroom_status_idx
  on app.classroom_notification_intents (
    classroom_id,
    intent_status,
    created_at desc
  );

create index if not exists classroom_notification_intents_teacher_idx
  on app.classroom_notification_intents (
    teacher_subject_id,
    created_at desc
  );

create index if not exists classroom_notification_intent_events_classroom_idx
  on app.classroom_notification_intent_events (
    classroom_id,
    occurred_at desc,
    event_sequence desc
  );

create or replace function app.prevent_classroom_notification_intent_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'classroom notification intent events are append-only evidence';
end;
$$;

drop trigger if exists classroom_notification_intent_events_append_only
  on app.classroom_notification_intent_events;

create trigger classroom_notification_intent_events_append_only
before update or delete
on app.classroom_notification_intent_events
for each row
execute function app.prevent_classroom_notification_intent_event_mutation();

drop trigger if exists classroom_notification_intents_touch_updated_at
  on app.classroom_notification_intents;

create trigger classroom_notification_intents_touch_updated_at
before update
on app.classroom_notification_intents
for each row
execute function app.touch_classroom_current_state_row();

comment on table app.classroom_notification_intents is
  'Backend-owned Teacher Classroom notification intent. Teachers express intent only; audience, preferences, delivery, channels, deduplication, rate limiting, queueing, provider transport, and devices remain backend-owned.';

comment on table app.classroom_notification_intent_events is
  'Append-only audit evidence for Teacher Classroom notification intent. This evidence does not own delivery truth and does not expose providers, devices, queues, or worker internals to teachers.';

comment on column app.classroom_notification_intents.intent_status is
  'Backend-owned notification intent status projected to Teacher Classroom. Delivery rows remain app.notification_deliveries authority.';

comment on column app.classroom_notification_intents.dedup_key is
  'Backend intent-level idempotency key. Recipient notification deduplication remains app.notifications authority.';
