create or replace function app.canonical_worker_advance_course_enrollment_drip(
  p_enrollment_id uuid,
  p_evaluated_at timestamptz default clock_timestamp()
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_enrollment app.course_enrollments%rowtype;
  v_drip_mode text;
  v_drip_interval_days integer;
  v_max_lesson_position integer := 0;
  v_elapsed_intervals integer := 0;
  v_computed_unlock_position integer := 0;
  v_previous_unlock_position integer := 0;
begin
  if p_enrollment_id is null then
    raise exception 'course enrollment drip advancement requires enrollment id';
  end if;

  if p_evaluated_at is null then
    raise exception 'course enrollment drip advancement requires evaluated_at';
  end if;

  select *
    into v_enrollment
  from app.course_enrollments
  where id = p_enrollment_id
  for update;

  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(v_enrollment.course_id);

  if v_drip_mode = 'no_drip_immediate_access' then
    return v_enrollment;
  end if;

  if v_drip_mode = 'custom_lesson_offsets' then
    v_computed_unlock_position := app.compute_custom_drip_unlock_position(
      v_enrollment.course_id,
      v_enrollment.drip_started_at,
      p_evaluated_at
    );
  else
    select
      c.drip_interval_days,
      coalesce(max(l.position), 0)::integer
    into
      v_drip_interval_days,
      v_max_lesson_position
    from app.courses as c
    left join app.lessons as l
      on l.course_id = c.id
     and l.retired = false
    where c.id = v_enrollment.course_id
    group by c.id, c.drip_interval_days;

    if not found then
      raise exception 'course % does not exist for enrollment %',
        v_enrollment.course_id,
        p_enrollment_id;
    end if;

    if v_drip_interval_days is null or v_drip_interval_days <= 0 then
      raise exception 'drip-enabled course % requires positive drip_interval_days',
        v_enrollment.course_id;
    end if;

    if v_max_lesson_position = 0 then
      v_computed_unlock_position := 0;
    else
      v_elapsed_intervals := greatest(
        0,
        floor(
          extract(epoch from (p_evaluated_at - v_enrollment.drip_started_at))
          / (v_drip_interval_days * 86400.0)
        )::integer
      );

      v_computed_unlock_position := least(
        v_max_lesson_position,
        1 + v_elapsed_intervals
      );
    end if;
  end if;

  if v_computed_unlock_position <= v_enrollment.current_unlock_position then
    return v_enrollment;
  end if;

  v_previous_unlock_position := v_enrollment.current_unlock_position;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    update app.course_enrollments
       set current_unlock_position = v_computed_unlock_position,
           updated_at = p_evaluated_at
     where id = p_enrollment_id
    returning * into v_enrollment;

    insert into app.enrollment_lesson_access (
      user_id,
      course_id,
      lesson_id,
      granted_at,
      grant_source
    )
    select
      v_enrollment.user_id,
      v_enrollment.course_id,
      l.id,
      p_evaluated_at,
      'drip_unlock_dual_write'
    from app.lessons as l
    where l.course_id = v_enrollment.course_id
      and l.position > v_previous_unlock_position
      and l.position <= v_enrollment.current_unlock_position
    on conflict (user_id, course_id, lesson_id) do nothing;

  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_worker_function_context',
        'off',
        true
      );
      raise;
  end;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'off',
    true
  );

  return v_enrollment;
end;
$$;

revoke all on function app.canonical_worker_advance_course_enrollment_drip(
  uuid,
  timestamptz
) from public;

comment on function app.canonical_worker_advance_course_enrollment_drip(
  uuid,
  timestamptz
) is
  'Canonical worker authority for advancing drip enrollment unlock state. It remains ordinal-authoritative on app.course_enrollments.current_unlock_position and idempotently dual-writes app.enrollment_lesson_access rows for newly unlocked lesson identities.';
