create table if not exists app.learner_continue_learning_state (
  user_id uuid not null,
  course_id uuid not null,
  lesson_id uuid not null,
  last_opened_at timestamptz not null default now(),
  update_source text not null default 'lesson_view_open',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint learner_continue_learning_state_pkey
    primary key (user_id),

  constraint learner_continue_learning_state_user_id_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint learner_continue_learning_state_lesson_course_fkey
    foreign key (lesson_id, course_id)
    references app.lessons (id, course_id)
    on delete restrict,

  constraint learner_continue_learning_state_update_source_check
    check (update_source = 'lesson_view_open')
);

create index if not exists learner_continue_learning_state_course_lesson_idx
  on app.learner_continue_learning_state (course_id, lesson_id);

revoke all on table app.learner_continue_learning_state
  from public, anon, authenticated;
grant select, insert, update on table app.learner_continue_learning_state
  to service_role;

comment on table app.learner_continue_learning_state is
  'Canonical mutable backend-owned Continue Learning current state. One row per learner records the exact last successful backend-authorized Lesson View open. It is not enrollment truth, completion truth, lesson.position truth, current_unlock_position truth, route-history truth, frontend cache truth, or media source truth. Home must revalidate the target and fail closed when stale or unavailable; SQL must not select fallback lessons.';

comment on column app.learner_continue_learning_state.user_id is
  'Learner auth subject identity. Primary key gives one global current Continue Learning pointer per learner.';

comment on column app.learner_continue_learning_state.course_id is
  'Course identity for the last opened lesson. The paired lesson_id/course_id foreign key validates lesson membership without making course_enrollments authority for this state.';

comment on column app.learner_continue_learning_state.lesson_id is
  'Stable lesson identity for the last successful Lesson View open. lesson.position is not Continue Learning authority.';

comment on column app.learner_continue_learning_state.last_opened_at is
  'Server-authored timestamp for the successful Lesson View open. Client timestamps, completions, lesson.position, and current_unlock_position are not authority.';

comment on column app.learner_continue_learning_state.created_at is
  'Database insertion timestamp for the learner Continue Learning current-state row.';
