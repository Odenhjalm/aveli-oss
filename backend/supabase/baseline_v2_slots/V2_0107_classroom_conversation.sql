create table if not exists app.classroom_conversations (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  lifecycle_status text not null default 'active',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_conversations_pkey primary key (id),

  constraint classroom_conversations_classroom_id_key
    unique (classroom_id),

  constraint classroom_conversations_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_conversations_lifecycle_status_check
    check (lifecycle_status in ('active', 'archived'))
);

create table if not exists app.classroom_conversation_threads (
  id uuid not null default gen_random_uuid(),
  conversation_id uuid not null,
  thread_kind text not null default 'root',
  thread_status text not null default 'active',
  created_at timestamptz not null default now(),

  constraint classroom_conversation_threads_pkey primary key (id),

  constraint classroom_conversation_threads_conversation_kind_key
    unique (conversation_id, thread_kind),

  constraint classroom_conversation_threads_conversation_id_fkey
    foreign key (conversation_id)
    references app.classroom_conversations (id)
    on delete cascade,

  constraint classroom_conversation_threads_thread_kind_check
    check (thread_kind = 'root'),

  constraint classroom_conversation_threads_thread_status_check
    check (thread_status in ('active'))
);

create table if not exists app.classroom_conversation_messages (
  id uuid not null default gen_random_uuid(),
  conversation_id uuid not null,
  thread_id uuid not null,
  message_sequence bigint not null,
  author_subject_id uuid not null,
  message_body text,
  content_hash text,
  lifecycle_status text not null default 'accepted',
  visibility text not null default 'visible',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_conversation_messages_pkey primary key (id),

  constraint classroom_conversation_messages_conversation_sequence_key
    unique (conversation_id, message_sequence),

  constraint classroom_conversation_messages_conversation_id_fkey
    foreign key (conversation_id)
    references app.classroom_conversations (id)
    on delete cascade,

  constraint classroom_conversation_messages_thread_id_fkey
    foreign key (thread_id)
    references app.classroom_conversation_threads (id)
    on delete cascade,

  constraint classroom_conversation_messages_author_subject_id_fkey
    foreign key (author_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_conversation_messages_sequence_check
    check (message_sequence > 0),

  constraint classroom_conversation_messages_lifecycle_status_check
    check (
      lifecycle_status in (
        'accepted',
        'rejected',
        'hidden',
        'redacted',
        'deleted',
        'restored'
      )
    ),

  constraint classroom_conversation_messages_visibility_check
    check (visibility in ('visible', 'teacher_only', 'redacted', 'deleted')),

  constraint classroom_conversation_messages_body_check
    check (
      (
        lifecycle_status in ('accepted', 'hidden', 'restored')
        and message_body is not null
        and length(btrim(message_body)) >= 1
        and length(message_body) <= 4000
      )
      or (
        lifecycle_status in ('rejected', 'redacted', 'deleted')
        and message_body is null
      )
    ),

  constraint classroom_conversation_messages_visibility_lifecycle_check
    check (
      (lifecycle_status in ('accepted', 'restored') and visibility = 'visible')
      or (lifecycle_status = 'hidden' and visibility = 'teacher_only')
      or (lifecycle_status = 'redacted' and visibility = 'redacted')
      or (lifecycle_status = 'deleted' and visibility = 'deleted')
      or (lifecycle_status = 'rejected' and visibility = 'teacher_only')
    )
);

create table if not exists app.classroom_conversation_message_events (
  id uuid not null default gen_random_uuid(),
  conversation_id uuid not null,
  thread_id uuid not null,
  message_id uuid not null,
  event_sequence bigint not null,
  event_type text not null,
  previous_lifecycle_status text,
  next_lifecycle_status text not null,
  actor_subject_id uuid not null,
  authority_source text not null,
  reason_code text,
  content_hash text,
  notification_intent_status text not null default 'suppressed_not_implemented',
  occurred_at timestamptz not null default now(),

  constraint classroom_conversation_message_events_pkey primary key (id),

  constraint classroom_conversation_message_events_message_sequence_key
    unique (message_id, event_sequence),

  constraint classroom_conversation_message_events_conversation_id_fkey
    foreign key (conversation_id)
    references app.classroom_conversations (id)
    on delete cascade,

  constraint classroom_conversation_message_events_thread_id_fkey
    foreign key (thread_id)
    references app.classroom_conversation_threads (id)
    on delete cascade,

  constraint classroom_conversation_message_events_message_id_fkey
    foreign key (message_id)
    references app.classroom_conversation_messages (id)
    on delete cascade,

  constraint classroom_conversation_message_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_conversation_message_events_sequence_check
    check (event_sequence > 0),

  constraint classroom_conversation_message_events_event_type_check
    check (
      event_type in (
        'message_accepted',
        'message_rejected',
        'message_hidden',
        'message_restored',
        'message_redacted',
        'message_deleted',
        'message_pinned',
        'message_unpinned',
        'read_state_updated'
      )
    ),

  constraint classroom_conversation_message_events_lifecycle_check
    check (
      next_lifecycle_status in (
        'accepted',
        'rejected',
        'hidden',
        'redacted',
        'deleted',
        'restored'
      )
    ),

  constraint classroom_conversation_message_events_authority_source_check
    check (
      authority_source in (
        'course_access',
        'teacher_rights_course_family_ownership',
        'classroom_participant_state',
        'author_delete',
        'teacher_moderation',
        'read_state_authority'
      )
    ),

  constraint classroom_conversation_message_events_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint classroom_conversation_message_events_notification_status_check
    check (
      notification_intent_status in (
        'suppressed_not_implemented',
        'suppressed_rejected',
        'suppressed_hidden',
        'suppressed_deleted',
        'suppressed_redacted'
      )
    )
);

create table if not exists app.classroom_conversation_read_states (
  conversation_id uuid not null,
  subject_id uuid not null,
  last_read_message_sequence bigint not null default 0,
  read_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_conversation_read_states_pkey
    primary key (conversation_id, subject_id),

  constraint classroom_conversation_read_states_conversation_id_fkey
    foreign key (conversation_id)
    references app.classroom_conversations (id)
    on delete cascade,

  constraint classroom_conversation_read_states_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_conversation_read_states_sequence_check
    check (last_read_message_sequence >= 0)
);

create table if not exists app.classroom_conversation_pins (
  id uuid not null default gen_random_uuid(),
  conversation_id uuid not null,
  message_id uuid not null,
  pinned_by_subject_id uuid not null,
  pin_status text not null default 'active',
  pinned_at timestamptz not null default now(),
  unpinned_at timestamptz,
  reason_code text,

  constraint classroom_conversation_pins_pkey primary key (id),

  constraint classroom_conversation_pins_conversation_id_fkey
    foreign key (conversation_id)
    references app.classroom_conversations (id)
    on delete cascade,

  constraint classroom_conversation_pins_message_id_fkey
    foreign key (message_id)
    references app.classroom_conversation_messages (id)
    on delete cascade,

  constraint classroom_conversation_pins_pinned_by_subject_id_fkey
    foreign key (pinned_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_conversation_pins_status_check
    check (pin_status in ('active', 'removed')),

  constraint classroom_conversation_pins_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint classroom_conversation_pins_unpinned_at_check
    check (
      (pin_status = 'active' and unpinned_at is null)
      or (pin_status = 'removed' and unpinned_at is not null)
    )
);

create unique index if not exists classroom_conversation_pins_active_message_key
  on app.classroom_conversation_pins (message_id)
  where pin_status = 'active';

create index if not exists classroom_conversation_messages_projection_idx
  on app.classroom_conversation_messages (
    conversation_id,
    message_sequence asc,
    id asc
  );

create index if not exists classroom_conversation_messages_author_idx
  on app.classroom_conversation_messages (
    author_subject_id,
    created_at desc,
    id desc
  );

create index if not exists classroom_conversation_message_events_audit_idx
  on app.classroom_conversation_message_events (
    conversation_id,
    occurred_at desc,
    id desc
  );

create index if not exists classroom_conversation_pins_projection_idx
  on app.classroom_conversation_pins (
    conversation_id,
    pin_status,
    pinned_at desc,
    id desc
  );

insert into app.classroom_conversations (classroom_id)
select classroom_row.id
  from app.classrooms as classroom_row
on conflict (classroom_id) do nothing;

insert into app.classroom_conversation_threads (conversation_id, thread_kind)
select conversation_row.id, 'root'
  from app.classroom_conversations as conversation_row
on conflict (conversation_id, thread_kind) do nothing;

create or replace function app.ensure_classroom_conversation_identity()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_conversation_id uuid;
begin
  insert into app.classroom_conversations (classroom_id)
  values (new.id)
  on conflict (classroom_id) do update
     set updated_at = app.classroom_conversations.updated_at
  returning id into v_conversation_id;

  insert into app.classroom_conversation_threads (
    conversation_id,
    thread_kind
  )
  values (
    v_conversation_id,
    'root'
  )
  on conflict (conversation_id, thread_kind) do nothing;

  return new;
end;
$$;

drop trigger if exists classrooms_conversation_identity
  on app.classrooms;

create trigger classrooms_conversation_identity
after insert
on app.classrooms
for each row
execute function app.ensure_classroom_conversation_identity();

comment on table app.classroom_conversations is
  'Canonical backend-owned Conversation identity for one Course Family Classroom. This is not legacy community messaging, a channel, direct message, feed, Home, Live, Replay, provider, notification, AI, or frontend truth.';

comment on table app.classroom_conversation_threads is
  'Canonical root Conversation thread identity. Phase 7 allows exactly one root thread per Course Family Classroom Conversation.';

comment on table app.classroom_conversation_messages is
  'Backend-assigned Conversation message source truth with deterministic order, lifecycle state, and visibility. Client timestamps, legacy channels, provider ids, notifications, and frontend cache are not authority.';

comment on table app.classroom_conversation_message_events is
  'Content-minimized append-only Conversation audit evidence for accepted lifecycle, pin, and read-state authority events. Raw message content must not be stored here.';

comment on table app.classroom_conversation_read_states is
  'Backend-owned Conversation read/unread truth. Frontend focus, scroll, local cache, and notification delivery are not authority.';

comment on table app.classroom_conversation_pins is
  'Backend-owned pinned Conversation item state. Pins remain Conversation items and never replace Teacher Board, Course Material, Home, Live, Replay, or notifications.';
