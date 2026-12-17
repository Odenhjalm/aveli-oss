create or replace function app.enforce_intro_transition_milestone_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_enrollment_user_id uuid;
  v_enrollment_course_id uuid;
  v_enrollment_source text;
  v_required_enrollment_source text;
  v_access_granted_at timestamptz;
  v_access_grant_source text;
begin
  if tg_op = 'DELETE' then
    raise exception
      'intro_transition_milestones rows are non-deletable source truth';
  end if;

  if tg_op = 'UPDATE' then
    raise exception
      'intro_transition_milestones rows are immutable source truth in M1';
  end if;

  new.created_at := coalesce(new.created_at, clock_timestamp());
  new.updated_at := coalesce(new.updated_at, new.created_at);

  select
      ce.user_id,
      ce.course_id,
      ce.source::text,
      c.required_enrollment_source::text
    into
      v_enrollment_user_id,
      v_enrollment_course_id,
      v_enrollment_source,
      v_required_enrollment_source
  from app.course_enrollments as ce
  join app.courses as c
    on c.id = ce.course_id
  where ce.id = new.intro_enrollment_id
  for key share;

  if not found then
    raise exception
      'intro transition milestone requires an existing intro enrollment';
  end if;

  if v_enrollment_user_id is distinct from new.user_id then
    raise exception
      'intro transition milestone user_id must match enrollment user_id';
  end if;

  if v_enrollment_course_id is distinct from new.intro_course_id then
    raise exception
      'intro transition milestone intro_course_id must match enrollment course_id';
  end if;

  if v_required_enrollment_source is distinct from 'intro'
     or v_enrollment_source is distinct from v_required_enrollment_source then
    raise exception
      'intro transition milestone requires an intro-classified enrollment';
  end if;

  select
      ela.granted_at,
      ela.grant_source
    into
      v_access_granted_at,
      v_access_grant_source
  from app.enrollment_lesson_access as ela
  where ela.user_id = new.user_id
    and ela.course_id = new.intro_course_id
    and ela.lesson_id = new.final_lesson_id
  for key share;

  if not found then
    raise exception
      'intro transition milestone requires final lesson identity access evidence';
  end if;

  if new.source_quality
     = 'operator_accepted_historical'::app.intro_transition_milestone_source_quality
  then
    if new.observed_at < v_access_granted_at then
      raise exception
        'operator accepted historical observed_at must not predate final lesson access granted_at';
    end if;
  elsif v_access_granted_at is distinct from new.observed_at then
    raise exception
      'intro transition milestone observed_at must match final lesson access granted_at';
  end if;

  if v_access_grant_source is distinct from new.grant_source then
    raise exception
      'intro transition milestone grant_source must match final lesson access grant_source';
  end if;

  return new;
end;
$$;

revoke all on function app.enforce_intro_transition_milestone_contract()
  from public;

comment on function app.enforce_intro_transition_milestone_contract() is
  'Contract trigger for app.intro_transition_milestones: rows are non-deletable and immutable, must reference an intro-classified enrollment and final lesson access evidence, and must copy the access row grant_source. observed_at must equal the final lesson access granted_at for every source quality except operator_accepted_historical, which instead carries an operator-authored activation timestamp that must not predate the access granted_at.';

comment on column app.intro_transition_milestones.observed_at is
  'Observed milestone timestamp. For runtime grants this must equal app.enrollment_lesson_access.granted_at for the final lesson. For operator_accepted_historical rows this is the operator-authored activation timestamp of a governed historical repair window and must not predate that granted_at.';
