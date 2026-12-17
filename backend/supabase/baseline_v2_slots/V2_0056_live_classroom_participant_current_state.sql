create table if not exists app.classroom_participants (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  subject_id uuid not null,
  participant_role text not null,
  participant_status text not null default 'active',
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_participants_pkey primary key (id),

  constraint classroom_participants_classroom_subject_key
    unique (classroom_id, subject_id),

  constraint classroom_participants_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id),

  constraint classroom_participants_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id),

  constraint classroom_participants_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id),

  constraint classroom_participants_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id),

  constraint classroom_participants_role_check
    check (participant_role in ('teacher', 'learner', 'moderator')),

  constraint classroom_participants_status_check
    check (participant_status in ('active', 'blocked', 'removed', 'archived'))
);

create index if not exists classroom_participants_classroom_role_status_idx
  on app.classroom_participants (
    classroom_id,
    participant_role,
    participant_status,
    updated_at desc,
    id desc
  );

create index if not exists classroom_participants_classroom_status_idx
  on app.classroom_participants (
    classroom_id,
    participant_status,
    updated_at desc,
    id desc
  );

create index if not exists classroom_participants_subject_status_idx
  on app.classroom_participants (
    subject_id,
    participant_status,
    updated_at desc,
    id desc
  );

drop trigger if exists classroom_participants_touch_timestamps
  on app.classroom_participants;

create trigger classroom_participants_touch_timestamps
before update
on app.classroom_participants
for each row
execute function app.touch_classroom_current_state_row();

comment on table app.classroom_participants is
  'Canonical live classroom participant identity, role, and status current-state. This table does not store provider, LiveKit, room, token, presence, attendance, chat, completion, media, notification, frontend, invitation, eligibility, course title, lesson title, slug, position, or drip truth.';

comment on column app.classroom_participants.classroom_id is
  'Stable classroom identity reference. Classroom participant truth remains scoped to the classroom domain and does not mutate classroom identity, course truth, lesson truth, enrollment truth, or provider state.';

comment on column app.classroom_participants.subject_id is
  'Backend-authenticated app subject identity for the classroom participant. This is Aveli participant identity, not provider participant identity or presence truth.';

comment on column app.classroom_participants.participant_role is
  'Backend-owned classroom role: teacher, learner, or moderator. This is classroom-scoped runtime authority and does not derive automatically from course enrollment, provider state, or frontend claims.';

comment on column app.classroom_participants.participant_status is
  'Backend-owned participant current status: active, blocked, removed, or archived. This is not presence, attendance, invitation, eligibility, completion, or transport state.';

comment on column app.classroom_participants.created_by_subject_id is
  'Optional backend-authenticated app subject provenance for participant row creation. This is provenance only and not an event ledger.';

comment on column app.classroom_participants.updated_by_subject_id is
  'Optional backend-authenticated app subject provenance for participant current-state updates. This is provenance only and not an event ledger.';
