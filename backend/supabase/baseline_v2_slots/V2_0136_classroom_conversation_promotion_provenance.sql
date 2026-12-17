create table if not exists app.classroom_conversation_message_promotions (
  id uuid not null default gen_random_uuid(),
  message_id uuid not null,
  source_gathering_id uuid not null,
  source_message_id uuid not null,
  promoted_at timestamptz not null default now(),

  constraint classroom_conversation_message_promotions_pkey primary key (id),

  constraint classroom_conversation_message_promotions_message_id_key
    unique (message_id),

  constraint classroom_conversation_message_promotions_message_id_fkey
    foreign key (message_id)
    references app.classroom_conversation_messages (id)
    on delete cascade
);

create index if not exists classroom_conversation_message_promotions_source_idx
  on app.classroom_conversation_message_promotions (
    source_message_id,
    promoted_at desc,
    id desc
  );

create index if not exists classroom_conversation_message_promotions_gathering_idx
  on app.classroom_conversation_message_promotions (
    source_gathering_id,
    promoted_at desc,
    id desc
  );

alter table app.gathering_conversations
  add column if not exists offer_opened_at timestamptz;
