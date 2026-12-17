create table if not exists app.enrollment_lesson_access (
  user_id uuid not null,
  course_id uuid not null,
  lesson_id uuid not null,
  granted_at timestamptz not null,
  grant_source text not null,
  constraint enrollment_lesson_access_pkey
    primary key (user_id, course_id, lesson_id),
  constraint enrollment_lesson_access_enrollment_fkey
    foreign key (user_id, course_id)
    references app.course_enrollments (user_id, course_id)
    on delete cascade,
  constraint enrollment_lesson_access_lesson_course_fkey
    foreign key (lesson_id, course_id)
    references app.lessons (id, course_id)
    on delete cascade,
  constraint enrollment_lesson_access_grant_source_not_blank_check
    check (btrim(grant_source) <> '')
);

create index if not exists enrollment_lesson_access_lesson_user_idx
  on app.enrollment_lesson_access (lesson_id, user_id);

create index if not exists enrollment_lesson_access_user_course_granted_idx
  on app.enrollment_lesson_access (user_id, course_id, granted_at);

revoke all on table app.enrollment_lesson_access
  from public, anon, authenticated;
grant select, insert on table app.enrollment_lesson_access
  to service_role;

comment on table app.enrollment_lesson_access is
  'Additive identity-based lesson access substrate. One row records that an enrollment has been granted access to a stable lesson_id. This table is not runtime access authority until later RLS/backend switch phases.';

comment on column app.enrollment_lesson_access.user_id is
  'Learner auth subject identity. Paired with course_id through app.course_enrollments.';

comment on column app.enrollment_lesson_access.course_id is
  'Course identity for the enrollment and lesson access grant.';

comment on column app.enrollment_lesson_access.lesson_id is
  'Stable lesson identity granted to the enrollment. The composite lesson/course foreign key ensures the lesson belongs to course_id.';

comment on column app.enrollment_lesson_access.granted_at is
  'Backend-authored timestamp for when this lesson identity access was granted or backfilled.';

comment on column app.enrollment_lesson_access.grant_source is
  'Deterministic source for the access row, such as legacy_current_unlock_position_backfill.';

insert into app.enrollment_lesson_access (
  user_id,
  course_id,
  lesson_id,
  granted_at,
  grant_source
)
select
  ce.user_id,
  ce.course_id,
  l.id as lesson_id,
  ce.granted_at,
  'legacy_current_unlock_position_backfill'
from app.course_enrollments as ce
join app.lessons as l
  on l.course_id = ce.course_id
where l.position <= ce.current_unlock_position
on conflict (user_id, course_id, lesson_id) do nothing;
