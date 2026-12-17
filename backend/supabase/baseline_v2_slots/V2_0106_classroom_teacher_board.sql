create table if not exists app.classroom_teacher_board_versions (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  board_version bigint not null,
  message text not null,
  visibility text not null default 'visible',
  publication_status text not null default 'published',
  published_by_subject_id uuid not null,
  published_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint classroom_teacher_board_versions_pkey primary key (id),

  constraint classroom_teacher_board_versions_classroom_version_key
    unique (classroom_id, board_version),

  constraint classroom_teacher_board_versions_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_teacher_board_versions_published_by_subject_id_fkey
    foreign key (published_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_teacher_board_versions_version_check
    check (board_version > 0),

  constraint classroom_teacher_board_versions_visibility_check
    check (visibility in ('visible', 'hidden')),

  constraint classroom_teacher_board_versions_publication_status_check
    check (publication_status in ('published')),

  constraint classroom_teacher_board_versions_message_check
    check (
      length(btrim(message)) >= 1
      and length(message) <= 2000
    )
);

create index if not exists classroom_teacher_board_versions_current_idx
  on app.classroom_teacher_board_versions (
    classroom_id,
    publication_status,
    board_version desc,
    published_at desc,
    id desc
  );

create index if not exists classroom_teacher_board_versions_teacher_idx
  on app.classroom_teacher_board_versions (
    published_by_subject_id,
    published_at desc,
    id desc
  );

comment on table app.classroom_teacher_board_versions is
  'Append-only backend-owned Teacher Board publication versions for Course Family Classrooms. This is not Conversation, chat, feed, notifications, Live, Replay, media, lesson progression, completion, or frontend truth.';

comment on column app.classroom_teacher_board_versions.board_version is
  'Backend-owned Teacher Board effective ordering version within one Classroom.';

comment on column app.classroom_teacher_board_versions.message is
  'Teacher-authored board message accepted by backend authority. This is not chat, a reply, comment, notification, lesson, exercise, or generated fallback text.';

comment on column app.classroom_teacher_board_versions.visibility is
  'Backend-owned Teacher Board visibility: visible or hidden.';

comment on column app.classroom_teacher_board_versions.publication_status is
  'Backend-owned publication state for accepted Teacher Board versions. Phase 5 stores published versions only.';
