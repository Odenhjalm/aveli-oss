create function app.intro_final_unlock_timeout_at(
  p_final_unlock_at timestamptz
)
returns timestamptz
language sql
stable
as $$
  select case
    when p_final_unlock_at is null then null
    else date_trunc(
      'day',
      (p_final_unlock_at + interval '7 days') at time zone 'Europe/Stockholm'
    ) at time zone 'Europe/Stockholm'
  end
$$;

create or replace function app.intro_enrollment_end_state(
  p_user_id uuid,
  p_course_id uuid
) returns table (
  ended_at timestamptz,
  end_cause app.intro_course_end_cause
)
language sql
stable
as $$
  with final_lesson as (
    select l.id
    from app.lessons l
    where l.course_id = p_course_id
      and l.retired = false
    order by l.position desc, l.id desc
    limit 1
  ),
  arms as (
    select
      least(
        (select fo.first_opened_at
           from app.lesson_first_opens fo, final_lesson fl
          where fo.user_id = p_user_id
            and fo.lesson_id = fl.id),
        (select min(lc.completed_at)
           from app.lesson_completions lc, final_lesson fl
          where lc.user_id = p_user_id
            and lc.lesson_id = fl.id
            and lc.completion_source = 'manual')
      ) as opened_at,
      (select app.intro_final_unlock_timeout_at(a.granted_at)
         from app.enrollment_lesson_access a, final_lesson fl
        where a.user_id = p_user_id
          and a.lesson_id = fl.id) as timeout_at,
      exists (select 1 from final_lesson) as has_final_lesson,
      (select ce.granted_at
         from app.course_enrollments ce
        where ce.user_id = p_user_id
          and ce.course_id = p_course_id) as enrolled_at
  )
  select
    case
      when enrolled_at is null then null
      when not has_final_lesson then enrolled_at
      when opened_at is not null
        and (timeout_at is null or opened_at <= timeout_at) then opened_at
      when timeout_at is not null and timeout_at <= now() then timeout_at
      else null
    end as ended_at,
    case
      when enrolled_at is null then null
      when not has_final_lesson
        then 'final_unlock_timeout'::app.intro_course_end_cause
      when opened_at is not null
        and (timeout_at is null or opened_at <= timeout_at)
        then 'opened_final_lesson'::app.intro_course_end_cause
      when timeout_at is not null and timeout_at <= now()
        then 'final_unlock_timeout'::app.intro_course_end_cause
      else null
    end as end_cause
  from arms
$$;
