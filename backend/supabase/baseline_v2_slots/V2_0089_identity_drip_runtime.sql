create or replace function app.assert_course_custom_drip_schedule(
  p_course_id uuid
)
returns void
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_drip_enabled boolean;
  v_drip_interval_days integer;
  v_lesson_count integer := 0;
  v_offset_count integer := 0;
  v_invalid_row_count integer := 0;
begin
  if p_course_id is null then
    raise exception 'custom drip schedule validation requires course id';
  end if;

  if not exists (
    select 1
    from app.course_custom_drip_configs
    where course_id = p_course_id
  ) then
    raise exception 'course % lacks custom drip config', p_course_id;
  end if;

  select c.drip_enabled, c.drip_interval_days
    into v_drip_enabled, v_drip_interval_days
  from app.courses as c
  where c.id = p_course_id;

  if not found then
    raise exception 'course % does not exist', p_course_id;
  end if;

  if v_drip_enabled or v_drip_interval_days is not null then
    raise exception 'custom drip course % requires legacy drip fields disabled',
      p_course_id;
  end if;

  select count(*)
    into v_lesson_count
  from app.lessons
  where course_id = p_course_id;

  select count(*)
    into v_offset_count
  from app.course_custom_drip_lesson_offsets
  where course_id = p_course_id;

  if v_offset_count <> v_lesson_count then
    raise exception 'course % custom drip requires one offset row per lesson',
      p_course_id;
  end if;

  select count(*)
    into v_invalid_row_count
  from app.lessons as l
  left join app.course_custom_drip_lesson_offsets as offsets
    on offsets.lesson_id = l.id
   and offsets.course_id = p_course_id
  where l.course_id = p_course_id
    and (
      offsets.lesson_id is null
      or offsets.unlock_offset_days is null
      or offsets.unlock_offset_days < 0
    );

  if v_invalid_row_count > 0 then
    raise exception
      'course % custom drip offsets must be complete, non-null, and non-negative',
      p_course_id;
  end if;
end;
$$;

comment on function app.assert_course_custom_drip_schedule(uuid) is
  'Validates custom drip identity schedule integrity. Offsets are attached to lesson_id and are not required to be first-zero or nondecreasing by lesson.position.';

create or replace function app.compute_custom_drip_initial_unlock_position(
  p_course_id uuid
)
returns integer
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_initial_unlock_position integer := 0;
begin
  perform app.assert_course_custom_drip_schedule(p_course_id);

  with ordered_lessons as (
    select
      l.id,
      l.position,
      offsets.unlock_offset_days,
      bool_and(offsets.unlock_offset_days = 0) over (
        order by l.position asc, l.id asc
        rows between unbounded preceding and current row
      ) as zero_offset_prefix
    from app.lessons as l
    join app.course_custom_drip_lesson_offsets as offsets
      on offsets.lesson_id = l.id
     and offsets.course_id = p_course_id
    where l.course_id = p_course_id
  )
  select coalesce(max(position), 0)::integer
    into v_initial_unlock_position
  from ordered_lessons
  where zero_offset_prefix is true;

  return v_initial_unlock_position;
end;
$$;

comment on function app.compute_custom_drip_initial_unlock_position(uuid) is
  'Returns compatibility current_unlock_position metadata for the contiguous lesson-position prefix whose custom identity offsets unlock immediately.';

create or replace function app.compute_custom_drip_unlock_position(
  p_course_id uuid,
  p_drip_started_at timestamptz,
  p_evaluated_at timestamptz
)
returns integer
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_elapsed_days integer := 0;
  v_unlock_position integer := 0;
begin
  if p_course_id is null then
    raise exception 'custom drip unlock computation requires course id';
  end if;

  if p_drip_started_at is null then
    raise exception 'custom drip unlock computation requires drip_started_at';
  end if;

  if p_evaluated_at is null then
    raise exception 'custom drip unlock computation requires evaluated_at';
  end if;

  perform app.assert_course_custom_drip_schedule(p_course_id);

  v_elapsed_days := greatest(
    0,
    floor(
      extract(epoch from (p_evaluated_at - p_drip_started_at)) / 86400.0
    )::integer
  );

  with ordered_lessons as (
    select
      l.id,
      l.position,
      offsets.unlock_offset_days,
      bool_and(offsets.unlock_offset_days <= v_elapsed_days) over (
        order by l.position asc, l.id asc
        rows between unbounded preceding and current row
      ) as due_prefix
    from app.lessons as l
    join app.course_custom_drip_lesson_offsets as offsets
      on offsets.lesson_id = l.id
     and offsets.course_id = p_course_id
    where l.course_id = p_course_id
  )
  select coalesce(max(position), 0)::integer
    into v_unlock_position
  from ordered_lessons
  where due_prefix is true;

  return v_unlock_position;
end;
$$;

comment on function app.compute_custom_drip_unlock_position(uuid, timestamptz, timestamptz) is
  'Returns compatibility current_unlock_position metadata for the contiguous lesson-position prefix whose custom identity offsets are due.';

create or replace function app.canonical_grant_initial_enrollment_lesson_access(
  p_user_id uuid,
  p_course_id uuid,
  p_current_unlock_position integer,
  p_granted_at timestamptz,
  p_grant_source text default 'enrollment_initial_unlock_dual_write'
)
returns integer
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_inserted_rows integer := 0;
  v_drip_mode text;
begin
  if p_user_id is null then
    raise exception 'initial lesson access grant requires user id';
  end if;

  if p_course_id is null then
    raise exception 'initial lesson access grant requires course id';
  end if;

  if p_current_unlock_position is null then
    raise exception 'initial lesson access grant requires current unlock position';
  end if;

  if p_granted_at is null then
    raise exception 'initial lesson access grant requires granted_at';
  end if;

  if p_current_unlock_position < 0 then
    raise exception 'initial lesson access grant requires non-negative current unlock position';
  end if;

  if nullif(btrim(coalesce(p_grant_source, '')), '') is null then
    raise exception 'initial lesson access grant requires grant_source';
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  insert into app.enrollment_lesson_access (
    user_id,
    course_id,
    lesson_id,
    granted_at,
    grant_source
  )
  select
    p_user_id,
    p_course_id,
    l.id,
    p_granted_at,
    p_grant_source
  from app.lessons as l
  left join app.course_custom_drip_lesson_offsets as offsets
    on offsets.course_id = l.course_id
   and offsets.lesson_id = l.id
  where l.course_id = p_course_id
    and (
      (
        v_drip_mode = 'custom_lesson_offsets'
        and offsets.unlock_offset_days = 0
      )
      or (
        v_drip_mode <> 'custom_lesson_offsets'
        and l.position <= p_current_unlock_position
      )
    )
  on conflict (user_id, course_id, lesson_id) do nothing;

  get diagnostics v_inserted_rows = row_count;
  return v_inserted_rows;
end;
$$;

revoke all on function app.canonical_grant_initial_enrollment_lesson_access(
  uuid,
  uuid,
  integer,
  timestamptz,
  text
) from public;

comment on function app.canonical_grant_initial_enrollment_lesson_access(
  uuid,
  uuid,
  integer,
  timestamptz,
  text
) is
  'Internal enrollment helper. Custom drip initial access is granted by lesson_id offset=0; other modes preserve the current_unlock_position compatibility cursor.';

create or replace function app.compute_enrollment_next_lesson_unlock_at(
  p_user_id uuid,
  p_course_id uuid,
  p_drip_started_at timestamptz,
  p_window_start_at timestamptz default clock_timestamp()
)
returns timestamptz
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_drip_mode text;
  v_drip_interval_days integer;
  v_next_unlock_at timestamptz;
begin
  if p_user_id is null then
    raise exception 'enrollment next unlock computation requires user id';
  end if;

  if p_course_id is null then
    raise exception 'enrollment next unlock computation requires course id';
  end if;

  if p_drip_started_at is null then
    raise exception 'enrollment next unlock computation requires drip_started_at';
  end if;

  if p_window_start_at is null then
    raise exception 'enrollment next unlock computation requires window_start_at';
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  if v_drip_mode = 'no_drip_immediate_access' then
    return null;
  end if;

  if v_drip_mode = 'legacy_uniform_drip' then
    select c.drip_interval_days
      into v_drip_interval_days
    from app.courses as c
    where c.id = p_course_id;

    if v_drip_interval_days is null or v_drip_interval_days <= 0 then
      raise exception 'drip-enabled course % requires positive drip_interval_days',
        p_course_id;
    end if;
  end if;

  with ordered_lessons as (
    select
      l.id,
      l.position,
      row_number() over (order by l.position asc, l.id asc)::integer as order_index
    from app.lessons as l
    where l.course_id = p_course_id
      and l.retired = false
  ),
  candidate_releases as (
    select
      ol.id as lesson_id,
      ol.position,
      case
        when v_drip_mode = 'legacy_uniform_drip' then
          p_drip_started_at
          + make_interval(days => ((ol.order_index - 1) * v_drip_interval_days)::integer)
        when v_drip_mode = 'custom_lesson_offsets' then
          p_drip_started_at
          + make_interval(days => offsets.unlock_offset_days)
        else null
      end as unlock_at
    from ordered_lessons as ol
    left join app.course_custom_drip_lesson_offsets as offsets
      on offsets.course_id = p_course_id
     and offsets.lesson_id = ol.id
    left join app.enrollment_lesson_access as ela
      on ela.user_id = p_user_id
     and ela.course_id = p_course_id
     and ela.lesson_id = ol.id
    where ela.lesson_id is null
      and (
        v_drip_mode = 'legacy_uniform_drip'
        or (
          v_drip_mode = 'custom_lesson_offsets'
          and offsets.lesson_id is not null
        )
      )
  )
  select unlock_at
    into v_next_unlock_at
  from candidate_releases
  where unlock_at is not null
    and unlock_at > p_window_start_at
  order by unlock_at asc, position asc, lesson_id asc
  limit 1;

  return v_next_unlock_at;
end;
$$;

revoke all on function app.compute_enrollment_next_lesson_unlock_at(
  uuid,
  uuid,
  timestamptz,
  timestamptz
) from public;
grant execute on function app.compute_enrollment_next_lesson_unlock_at(
  uuid,
  uuid,
  timestamptz,
  timestamptz
) to service_role;

comment on function app.compute_enrollment_next_lesson_unlock_at(
  uuid,
  uuid,
  timestamptz,
  timestamptz
) is
  'Computes next future drip release from not-yet-granted lesson identities for one enrollment. Legacy uniform drip uses current teacher order; custom drip uses lesson_id offsets.';

create or replace function app.canonical_worker_grant_due_enrollment_lesson_access(
  p_enrollment_id uuid,
  p_evaluated_at timestamptz default clock_timestamp()
)
returns table (
  enrollment_id uuid,
  user_id uuid,
  course_id uuid,
  lesson_id uuid,
  lesson_title text,
  lesson_position integer,
  due_at timestamptz,
  grant_source text,
  previous_current_unlock_position integer,
  current_unlock_position integer
)
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_enrollment app.course_enrollments%rowtype;
  v_drip_mode text;
  v_drip_interval_days integer;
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

  v_previous_unlock_position := v_enrollment.current_unlock_position;
  v_drip_mode := app.resolve_course_drip_mode(v_enrollment.course_id);

  if v_drip_mode = 'no_drip_immediate_access' then
    return;
  end if;

  if v_drip_mode = 'legacy_uniform_drip' then
    select c.drip_interval_days
      into v_drip_interval_days
    from app.courses as c
    where c.id = v_enrollment.course_id;

    if v_drip_interval_days is null or v_drip_interval_days <= 0 then
      raise exception 'drip-enabled course % requires positive drip_interval_days',
        v_enrollment.course_id;
    end if;
  end if;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    return query
    with ordered_active_lessons as (
      select
        l.id as lesson_id,
        l.lesson_title,
        l.position as lesson_position,
        row_number() over (order by l.position asc, l.id asc)::integer as order_index
      from app.lessons as l
      where l.course_id = v_enrollment.course_id
        and l.retired = false
    ),
    ordered_due_candidates as (
      select
        oal.lesson_id,
        oal.lesson_title,
        oal.lesson_position,
        case
          when v_drip_mode = 'legacy_uniform_drip' then
            v_enrollment.drip_started_at
            + make_interval(
                days => (
                  (oal.order_index - 1) * v_drip_interval_days
                )::integer
              )
          when v_drip_mode = 'custom_lesson_offsets' then
            v_enrollment.drip_started_at
            + make_interval(days => offsets.unlock_offset_days)
          else null
        end as due_at,
        case
          when v_drip_mode = 'custom_lesson_offsets' then
            'custom_drip_identity_grant'
          else
            'legacy_uniform_drip_identity_grant'
        end as grant_source
      from ordered_active_lessons as oal
      left join app.course_custom_drip_lesson_offsets as offsets
        on offsets.course_id = v_enrollment.course_id
       and offsets.lesson_id = oal.lesson_id
      left join app.enrollment_lesson_access as ela
        on ela.user_id = v_enrollment.user_id
       and ela.course_id = v_enrollment.course_id
       and ela.lesson_id = oal.lesson_id
      where ela.lesson_id is null
        and (
          v_drip_mode = 'legacy_uniform_drip'
          or (
            v_drip_mode = 'custom_lesson_offsets'
            and offsets.lesson_id is not null
          )
        )
    ),
    due_now as (
      select odc.*
      from ordered_due_candidates as odc
      where odc.due_at is not null
        and odc.due_at <= p_evaluated_at
    ),
    inserted as (
      insert into app.enrollment_lesson_access as inserted_access (
        user_id,
        course_id,
        lesson_id,
        granted_at,
        grant_source
      )
      select
        v_enrollment.user_id,
        v_enrollment.course_id,
        dn.lesson_id,
        p_evaluated_at,
        dn.grant_source
      from due_now as dn
      order by dn.due_at asc, dn.lesson_position asc, dn.lesson_id asc
      on conflict on constraint enrollment_lesson_access_pkey do nothing
      returning inserted_access.lesson_id
    ),
    lesson_access_prefix as (
      select
        l.position,
        bool_and(
          ela.lesson_id is not null
          or inserted_prefix.lesson_id is not null
        ) over (
          order by l.position asc, l.id asc
          rows between unbounded preceding and current row
        ) as granted_prefix
      from app.lessons as l
      left join app.enrollment_lesson_access as ela
        on ela.user_id = v_enrollment.user_id
       and ela.course_id = v_enrollment.course_id
       and ela.lesson_id = l.id
      left join inserted as inserted_prefix
        on inserted_prefix.lesson_id = l.id
      where l.course_id = v_enrollment.course_id
    ),
    cursor_value as (
      select coalesce(max(position), 0)::integer as next_current_unlock_position
      from lesson_access_prefix
      where granted_prefix is true
    ),
    updated_enrollment as (
      update app.course_enrollments as ce
         set current_unlock_position = greatest(
               ce.current_unlock_position,
               cursor_value.next_current_unlock_position
             ),
             updated_at = case
               when cursor_value.next_current_unlock_position > ce.current_unlock_position
                 then p_evaluated_at
               else ce.updated_at
             end
      from cursor_value
      where ce.id = p_enrollment_id
        and exists (select 1 from inserted)
      returning ce.current_unlock_position
    )
    select
      v_enrollment.id as enrollment_id,
      v_enrollment.user_id,
      v_enrollment.course_id,
      i.lesson_id,
      dn.lesson_title,
      dn.lesson_position,
      dn.due_at,
      dn.grant_source,
      v_previous_unlock_position as previous_current_unlock_position,
      coalesce(
        (
          select ue.current_unlock_position
          from updated_enrollment as ue
          limit 1
        ),
        v_enrollment.current_unlock_position
      ) as current_unlock_position
    from inserted as i
    join due_now as dn
      on dn.lesson_id = i.lesson_id
    order by dn.due_at asc, dn.lesson_position asc, i.lesson_id asc;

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
end;
$$;

revoke all on function app.canonical_worker_grant_due_enrollment_lesson_access(
  uuid,
  timestamptz
) from public;

comment on function app.canonical_worker_grant_due_enrollment_lesson_access(
  uuid,
  timestamptz
) is
  'Canonical worker drip runtime. Grants due app.enrollment_lesson_access rows by lesson identity and returns the actual newly granted lessons. current_unlock_position remains monotonic compatibility metadata.';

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
begin
  if p_enrollment_id is null then
    raise exception 'course enrollment drip advancement requires enrollment id';
  end if;

  if p_evaluated_at is null then
    raise exception 'course enrollment drip advancement requires evaluated_at';
  end if;

  perform 1
  from app.canonical_worker_grant_due_enrollment_lesson_access(
    p_enrollment_id,
    p_evaluated_at
  );

  select *
    into v_enrollment
  from app.course_enrollments
  where id = p_enrollment_id;

  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;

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
  'Compatibility wrapper for drip advancement. Identity grants are performed by app.canonical_worker_grant_due_enrollment_lesson_access; current_unlock_position remains metadata.';
