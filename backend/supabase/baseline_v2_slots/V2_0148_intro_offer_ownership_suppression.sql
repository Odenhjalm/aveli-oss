create function app.intro_offer_ownership_suppression(
  p_user_id uuid,
  p_course_group_id uuid
)
returns table (
  suppressed boolean,
  reason text
)
language sql
stable
as $$
  select
    case
      when p_user_id is null or p_course_group_id is null then true
      when not exists (
        select 1 from app.courses c
         where c.course_group_id = p_course_group_id
      ) then true
      when exists (
        select 1
          from app.course_enrollments ce
          join app.courses pc on pc.id = ce.course_id
         where ce.user_id = p_user_id
           and pc.course_group_id = p_course_group_id
           and pc.required_enrollment_source
               = 'purchase'::app.course_enrollment_source
      ) then true
      else false
    end as suppressed,
    case
      when p_user_id is null or p_course_group_id is null
        then 'undeterminable_missing_input'
      when not exists (
        select 1 from app.courses c
         where c.course_group_id = p_course_group_id
      ) then 'undeterminable_unknown_family'
      when exists (
        select 1
          from app.course_enrollments ce
          join app.courses pc on pc.id = ce.course_id
         where ce.user_id = p_user_id
           and pc.course_group_id = p_course_group_id
           and pc.required_enrollment_source
               = 'purchase'::app.course_enrollment_source
      ) then 'owns_family_paid_course'
      else 'no_owned_paid_course'
    end as reason
$$;
