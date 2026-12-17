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
  clock_timestamp(),
  'current_unlock_position_catchup_reconciliation'
from app.course_enrollments as ce
join app.lessons as l
  on l.course_id = ce.course_id
where l.position <= ce.current_unlock_position
on conflict (user_id, course_id, lesson_id) do nothing;
