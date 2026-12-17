create or replace function app.intro_transition_stranded_learners(
  p_evaluated_at timestamptz default now()
)
returns table (
  user_id uuid,
  intro_enrollment_id uuid,
  intro_course_id uuid,
  drip_completed_position integer,
  final_lesson_position integer,
  has_milestone boolean,
  transition_window_ends_at timestamptz,
  stranded_reason text
)
language sql
stable
security definer
set search_path = pg_catalog, app
as $$
  with intro_enrollment as (
    select
      ce.id as enrollment_id,
      ce.user_id,
      ce.course_id,
      ce.current_unlock_position
    from app.course_enrollments as ce
    join app.courses as c
      on c.id = ce.course_id
    where c.required_enrollment_source = 'intro'::app.course_enrollment_source
      and ce.source = c.required_enrollment_source
  ),
  classified as (
    select
      ie.enrollment_id,
      ie.user_id,
      ie.course_id,
      ie.current_unlock_position,
      coalesce(max(l.position), 0)::integer as final_lesson_position,
      count(l.id)::integer as lesson_count
    from intro_enrollment as ie
    left join app.lessons as l
      on l.course_id = ie.course_id
    group by
      ie.enrollment_id,
      ie.user_id,
      ie.course_id,
      ie.current_unlock_position
  ),
  learner_with_unfinished_intro as (
    select distinct c.user_id
    from classified as c
    where c.lesson_count > 0
      and c.final_lesson_position > 0
      and c.current_unlock_position < c.final_lesson_position
  ),
  blocking_condition as (
    select
      c.user_id,
      'existing_intro_enrollment_without_lesson_progression'::text as stranded_reason
    from classified as c
    where c.lesson_count <= 0
       or c.final_lesson_position <= 0
  ),
  stranded_learner as (
    select distinct b.user_id, b.stranded_reason
    from blocking_condition as b
    where not exists (
      select 1
      from learner_with_unfinished_intro as w
      where w.user_id = b.user_id
    )
  )
  select
    c.user_id,
    c.enrollment_id as intro_enrollment_id,
    c.course_id as intro_course_id,
    c.current_unlock_position as drip_completed_position,
    c.final_lesson_position,
    (m.id is not null) as has_milestone,
    m.transition_window_ends_at,
    s.stranded_reason
  from classified as c
  join stranded_learner as s
    on s.user_id = c.user_id
  left join app.intro_transition_milestones as m
    on m.intro_enrollment_id = c.enrollment_id
  where p_evaluated_at is not null
$$;

revoke all on function app.intro_transition_stranded_learners(timestamptz) from public;

grant execute on function app.intro_transition_stranded_learners(timestamptz)
  to service_role;
