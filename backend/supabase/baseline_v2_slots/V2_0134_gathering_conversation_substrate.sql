create table if not exists app.gathering_conversations (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  contents_cleared_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_conversations_pkey primary key (id),

  constraint gathering_conversations_gathering_id_key
    unique (gathering_id),

  constraint gathering_conversations_gathering_id_fkey
    foreign key (gathering_id)
    references app.gatherings (id)
    on delete cascade
);

create table if not exists app.gathering_conversation_messages (
  id uuid not null default gen_random_uuid(),
  conversation_id uuid not null,
  message_sequence bigint not null,
  author_subject_id uuid not null,
  message_body text,
  visibility_state text not null default 'submitted',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_conversation_messages_pkey primary key (id),

  constraint gathering_conversation_messages_conversation_sequence_key
    unique (conversation_id, message_sequence),

  constraint gathering_conversation_messages_conversation_id_fkey
    foreign key (conversation_id)
    references app.gathering_conversations (id)
    on delete cascade,

  constraint gathering_conversation_messages_author_subject_id_fkey
    foreign key (author_subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint gathering_conversation_messages_sequence_check
    check (message_sequence > 0),

  constraint gathering_conversation_messages_visibility_state_check
    check (
      visibility_state in (
        'submitted',
        'accepted',
        'rejected',
        'hidden',
        'redacted',
        'deleted',
        'restored'
      )
    ),

  constraint gathering_conversation_messages_body_check
    check (
      (
        visibility_state in ('submitted', 'accepted', 'hidden', 'restored')
        and message_body is not null
        and length(btrim(message_body)) >= 1
        and length(message_body) <= 4000
      )
      or (
        visibility_state in ('rejected', 'redacted', 'deleted')
        and message_body is null
      )
    )
);

create table if not exists app.gathering_conversation_read_states (
  conversation_id uuid not null,
  subject_id uuid not null,
  last_read_message_sequence bigint not null default 0,
  read_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_conversation_read_states_pkey
    primary key (conversation_id, subject_id),

  constraint gathering_conversation_read_states_conversation_id_fkey
    foreign key (conversation_id)
    references app.gathering_conversations (id)
    on delete cascade,

  constraint gathering_conversation_read_states_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint gathering_conversation_read_states_sequence_check
    check (last_read_message_sequence >= 0)
);

create index if not exists gathering_conversation_messages_projection_idx
  on app.gathering_conversation_messages (
    conversation_id,
    message_sequence asc,
    id asc
  );

create index if not exists gathering_conversation_messages_author_idx
  on app.gathering_conversation_messages (
    author_subject_id,
    created_at desc,
    id desc
  );

comment on column app.gathering_conversations.contents_cleared_at is
  'Set by the Live Lesson Closure Authority when the ephemeral contents of this conversation were removed at Broadcast end. Null means no removal has been recorded. This column records that a removal happened; it does not perform, own, or trigger one, and it is not a lifecycle state for the conversation identity.';

comment on table app.gathering_conversation_read_states is
  'Backend-owned Gathering Conversation read truth, per subject over the single shared order (GCA-01 7.1). A subject eligible through more than one Classroom has one read position. Frontend focus, scroll, viewport, notification open, and device receipts are evidence only, never authority. This is not Classroom Conversation read state, Course Material read state, Replay watched state, or attendance.';
