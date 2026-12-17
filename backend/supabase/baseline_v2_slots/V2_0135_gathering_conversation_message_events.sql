create table if not exists app.gathering_conversation_message_events (
  id uuid not null default gen_random_uuid(),
  conversation_id uuid not null,
  message_id uuid not null,
  event_sequence bigint not null,
  event_type text not null,
  previous_lifecycle_status text,
  next_lifecycle_status text not null,
  actor_subject_id uuid not null,
  authority_source text not null,
  reason_code text,
  content_hash text,
  occurred_at timestamptz not null default now(),

  constraint gathering_conversation_message_events_pkey primary key (id),

  constraint gathering_conversation_message_events_message_sequence_key
    unique (message_id, event_sequence),

  constraint gathering_conversation_message_events_conversation_id_fkey
    foreign key (conversation_id)
    references app.gathering_conversations (id)
    on delete cascade,

  constraint gathering_conversation_message_events_message_id_fkey
    foreign key (message_id)
    references app.gathering_conversation_messages (id)
    on delete cascade,

  constraint gathering_conversation_message_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint gathering_conversation_message_events_sequence_check
    check (event_sequence > 0),

  constraint gathering_conversation_message_events_event_type_check
    check (
      event_type in (
        'message_accepted',
        'message_hidden',
        'message_restored',
        'message_redacted',
        'message_deleted'
      )
    ),

  constraint gathering_conversation_message_events_lifecycle_check
    check (
      next_lifecycle_status in (
        'accepted',
        'hidden',
        'redacted',
        'deleted',
        'restored'
      )
    ),

  constraint gathering_conversation_message_events_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$')
);

create index if not exists gathering_conversation_message_events_audit_idx
  on app.gathering_conversation_message_events (
    conversation_id,
    occurred_at desc,
    id desc
  );

comment on table app.gathering_conversation_message_events is
  'Content-minimized append-only Gathering Conversation audit evidence for accepted acceptance and moderation transitions (GCA-01 5.3, 6.1). This is the durable ledger CONV-A already has (app.classroom_conversation_message_events) reused without variation for the Gathering-keyed conversation, and it is not a re-pointing of that one. Raw message content must not be stored here. It carries no thread reference because the Gathering Conversation has one root flow and no second materialized thread (GCA-01 3.4), and no pin or read-state event because neither has substrate here. Rows are removed with the conversation contents they are evidence of: they do not persist past the Broadcast that scoped them.';

comment on column app.gathering_conversation_message_events.authority_source is
  'The authority that answered for this transition, recorded as the acting authority named it. It is evidence and is authority for nothing; no vocabulary is closed here, because the authority names that reach this ledger belong to the authorities that produce them rather than to this substrate.';

comment on column app.gathering_conversation_message_events.content_hash is
  'Optional content-minimized fingerprint of the message body as it stood at the transition. Raw content is never stored in this ledger.';
