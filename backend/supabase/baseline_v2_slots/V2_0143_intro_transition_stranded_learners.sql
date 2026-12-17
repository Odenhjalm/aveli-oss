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
  course_final_position as (
    select l.course_id, max(l.position)::integer as final_lesson_position
    from app.lessons as l
    group by l.course_id
  ),
  classified as (
    select
      ie.*,
      cfp.final_lesson_position,
      (ie.current_unlock_position >= cfp.final_lesson_position) as drip_complete
    from intro_enrollment as ie
    join course_final_position as cfp
      on cfp.course_id = ie.course_id
  ),
  learner_with_unfinished_intro as (
    select distinct user_id
    from classified
    where drip_complete is false
  )
  select
    c.user_id,
    c.enrollment_id as intro_enrollment_id,
    c.course_id as intro_course_id,
    c.current_unlock_position as drip_completed_position,
    c.final_lesson_position,
    (m.id is not null) as has_milestone,
    m.transition_window_ends_at,
    case
      when m.id is null then 'no_milestone'
      when m.transition_window_ends_at <= p_evaluated_at then 'transition_window_expired'
      else 'blocked_for_unknown_reason'
    end as stranded_reason
  from classified as c
  left join app.intro_transition_milestones as m
    on m.intro_enrollment_id = c.enrollment_id
  where c.drip_complete
    and not exists (
      select 1
      from learner_with_unfinished_intro as w
      where w.user_id = c.user_id
    )
    and (
      exists (
        select 1
        from learner_with_unfinished_intro as w
        where w.user_id = c.user_id
      )
    )
$$;

revoke all on function app.intro_transition_stranded_learners(timestamptz) from public;

grant execute on function app.intro_transition_stranded_learners(timestamptz)
  to service_role;
