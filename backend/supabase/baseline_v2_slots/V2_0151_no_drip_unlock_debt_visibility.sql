create or replace function app.enrollment_lesson_owed_at(
  p_enrollment_id uuid,
  p_lesson_id uuid
)
returns timestamptz
language plpgsql
stable
security definer
set search_path = pg_catalog, app
as $$
declare
  v_enrollment app.course_enrollments%rowtype;
  v_drip_mode text;
  v_lesson_created_at timestamptz;
  v_lesson_retired boolean;
begin
  if p_enrollment_id is null then
    raise exception 'enrollment lesson owed-at resolution requires enrollment id';
  end if;

  if p_lesson_id is null then
    raise exception 'enrollment lesson owed-at resolution requires lesson id';
  end if;

  select *
    into v_enrollment
  from app.course_enrollments
  where id = p_enrollment_id;

  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(v_enrollment.course_id);

  if v_drip_mode <> 'no_drip_immediate_access' then
    return app.enrollment_lesson_due_at(p_enrollment_id, p_lesson_id);
  end if;

  select l.created_at, l.retired
    into v_lesson_created_at, v_lesson_retired
  from app.lessons as l
  where l.id = p_lesson_id
    and l.course_id = v_enrollment.course_id;

  if not found then
    return null;
  end if;

  if v_lesson_retired then
    return null;
  end if;

  return greatest(v_lesson_created_at, v_enrollment.granted_at);
end;
$$;

create or replace function app.drip_unlock_debt(
  p_evaluated_at timestamptz default now()
)
returns table (
  enrollment_id uuid,
  user_id uuid,
  course_id uuid,
  overdue_missing integer,
  oldest_due_at timestamptz
)
language sql
stable
security definer
set search_path = pg_catalog, app
as $$
  with missing as materialized (
    select
      ce.id as enrollment_id,
      ce.user_id,
      ce.course_id,
      l.id as lesson_id
    from app.course_enrollments as ce
    join app.lessons as l
      on l.course_id = ce.course_id
     and l.retired = false
    left join app.enrollment_lesson_access as ela
      on ela.user_id = ce.user_id
     and ela.course_id = ce.course_id
     and ela.lesson_id = l.id
    where ela.lesson_id is null
  ),
  owed as materialized (
    select
      m.enrollment_id,
      m.user_id,
      m.course_id,
      app.enrollment_lesson_owed_at(m.enrollment_id, m.lesson_id) as owed_at
    from missing as m
  )
  select
    o.enrollment_id,
    o.user_id,
    o.course_id,
    count(*)::integer as overdue_missing,
    min(o.owed_at) as oldest_due_at
  from owed as o
  where o.owed_at <= p_evaluated_at
  group by o.enrollment_id, o.user_id, o.course_id
$$;

revoke all on function app.enrollment_lesson_owed_at(uuid, uuid) from public;
grant execute on function app.enrollment_lesson_owed_at(uuid, uuid) to service_role;
