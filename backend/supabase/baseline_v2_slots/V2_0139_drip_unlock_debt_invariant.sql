create or replace function app.enrollment_lesson_due_at(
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
  v_drip_interval_days integer;
  v_order_index integer;
  v_unlock_offset_days integer;
begin
  if p_enrollment_id is null then
    raise exception 'enrollment lesson due-at resolution requires enrollment id';
  end if;

  if p_lesson_id is null then
    raise exception 'enrollment lesson due-at resolution requires lesson id';
  end if;

  select *
    into v_enrollment
  from app.course_enrollments
  where id = p_enrollment_id;

  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(v_enrollment.course_id);

  if v_drip_mode = 'no_drip_immediate_access' then
    return null;
  end if;

  select ordered.order_index
    into v_order_index
  from (
    select
      l.id as lesson_id,
      row_number() over (order by l.position asc, l.id asc)::integer as order_index
    from app.lessons as l
    where l.course_id = v_enrollment.course_id
      and l.retired = false
  ) as ordered
  where ordered.lesson_id = p_lesson_id;

  if v_order_index is null then
    return null;
  end if;

  if v_drip_mode = 'legacy_uniform_drip' then
    select c.drip_interval_days
      into v_drip_interval_days
    from app.courses as c
    where c.id = v_enrollment.course_id;

    if v_drip_interval_days is null or v_drip_interval_days <= 0 then
      return null;
    end if;

    return v_enrollment.drip_started_at
      + make_interval(days => ((v_order_index - 1) * v_drip_interval_days)::integer);
  end if;

  if v_drip_mode = 'custom_lesson_offsets' then
    select offsets.unlock_offset_days
      into v_unlock_offset_days
    from app.course_custom_drip_lesson_offsets as offsets
    where offsets.course_id = v_enrollment.course_id
      and offsets.lesson_id = p_lesson_id;

    if v_unlock_offset_days is null then
      return null;
    end if;

    return v_enrollment.drip_started_at
      + make_interval(days => v_unlock_offset_days);
  end if;

  return null;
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
  select
    ce.id as enrollment_id,
    ce.user_id,
    ce.course_id,
    count(*)::integer as overdue_missing,
    min(app.enrollment_lesson_due_at(ce.id, l.id)) as oldest_due_at
  from app.course_enrollments as ce
  join app.lessons as l
    on l.course_id = ce.course_id
   and l.retired = false
  left join app.enrollment_lesson_access as ela
    on ela.user_id = ce.user_id
   and ela.course_id = ce.course_id
   and ela.lesson_id = l.id
  where ela.lesson_id is null
    and app.resolve_course_drip_mode(ce.course_id) in (
          'legacy_uniform_drip',
          'custom_lesson_offsets'
        )
    and app.enrollment_lesson_due_at(ce.id, l.id) <= p_evaluated_at
  group by ce.id, ce.user_id, ce.course_id
$$;

revoke all on function app.enrollment_lesson_due_at(uuid, uuid) from public;
revoke all on function app.drip_unlock_debt(timestamptz) from public;

grant execute on function app.enrollment_lesson_due_at(uuid, uuid) to service_role;
grant execute on function app.drip_unlock_debt(timestamptz) to service_role;
