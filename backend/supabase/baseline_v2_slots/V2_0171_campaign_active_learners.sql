begin;

alter table app.teacher_offer_campaigns
  drop constraint teacher_offer_campaigns_audience_kind_check;
alter table app.teacher_offer_campaigns
  add constraint teacher_offer_campaigns_audience_kind_check
    check (audience_kind in ('all_active_learners', 'all_members', 'own_learners')),
  alter column audience_kind set default 'all_active_learners';

create or replace function app.teacher_offer_campaign_suppression(
  p_user_id uuid,
  p_special_offer_id uuid
)
returns table (suppressed boolean, reason text)
language sql
stable
security invoker
as $$
  with package_ownership as (
    select count(*) as course_count,
           count(*) filter (where exists (
             select 1
               from app.course_enrollments as e
              where e.user_id = p_user_id
                and e.course_id = c.course_id
           )) as owned_count
      from app.special_offer_courses as c
     where c.special_offer_id = p_special_offer_id
  )
  select
    p_user_id is null or p_special_offer_id is null
      or course_count = 0 or owned_count = course_count,
    case
      when p_user_id is null or p_special_offer_id is null
        then 'undeterminable_missing_input'
      when course_count = 0 then 'undeterminable_package_without_courses'
      when owned_count = course_count then 'owns_all_package_courses'
      else 'missing_package_courses'
    end
  from package_ownership
$$;

commit;
