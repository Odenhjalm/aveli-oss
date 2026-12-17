-- Use synthetic enrollments to exercise prospective-only access and ordinary repairs.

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
  where course_id = p_course_id
    and retired = false;

  select count(*)
    into v_offset_count
  from app.course_custom_drip_lesson_offsets as offsets
  join app.lessons as l on l.id = offsets.lesson_id
  where offsets.course_id = p_course_id
    and l.course_id = p_course_id
    and l.retired = false;

  if v_offset_count <> v_lesson_count then
    raise exception 'course % custom drip requires one offset row per active lesson',
      p_course_id;
  end if;

  select count(*)
    into v_invalid_row_count
  from app.lessons as l
  left join app.course_custom_drip_lesson_offsets as offsets
    on offsets.lesson_id = l.id
   and offsets.course_id = p_course_id
  where l.course_id = p_course_id
    and l.retired = false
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
      and l.retired = false
  )
  select coalesce(max(position), 0)::integer
    into v_initial_unlock_position
  from ordered_lessons
  where zero_offset_prefix is true;

  return v_initial_unlock_position;
end;
$$;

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
      and l.retired = false
  )
  select coalesce(max(position), 0)::integer
    into v_unlock_position
  from ordered_lessons
  where due_prefix is true;

  return v_unlock_position;
end;
$$;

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
    and l.retired = false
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

create or replace function app.canonical_create_course_enrollment(
  p_enrollment_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_source app.course_enrollment_source,
  p_granted_at timestamptz default clock_timestamp(),
  p_enrollment_origin app.course_enrollment_origin
    default 'explicit'::app.course_enrollment_origin
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_required_enrollment_source app.course_enrollment_source;
  v_drip_mode text;
  v_max_lesson_position integer := 0;
  v_initial_unlock_position integer := 0;
  v_enrollment_row app.course_enrollments%rowtype;
  v_existing_course_row app.course_enrollments%rowtype;
  v_existing_intro record;
  v_course_teacher_id uuid;
begin
  perform app.assessment_lock_protocol();
  if p_enrollment_id is null then
    raise exception
      'canonical course enrollment creation requires an explicit enrollment id';
  end if;

  if p_user_id is null then
    raise exception
      'canonical course enrollment creation requires an explicit user id';
  end if;

  if p_course_id is null then
    raise exception
      'canonical course enrollment creation requires an explicit course id';
  end if;

  if p_source is null then
    raise exception
      'canonical course enrollment creation requires an explicit source';
  end if;

  if p_granted_at is null then
    raise exception
      'canonical course enrollment creation requires an explicit granted_at';
  end if;

  if p_enrollment_origin is null then
    raise exception
      'canonical course enrollment creation requires an explicit enrollment origin';
  end if;

  perform app.prepare_course_achievement_mutation(array[p_user_id],array[p_course_id],'{}'::uuid[]);

  if p_source <> 'intro'::app.course_enrollment_source then
    perform 1 from app.auth_subjects where user_id=p_user_id for key share;
  end if;

  if p_source = 'intro'::app.course_enrollment_source then
    perform 1
    from app.auth_subjects
    where user_id = p_user_id
    for update;

    if not found then
      raise exception
        'auth subject % does not exist',
        p_user_id;
    end if;

    if not app.has_active_membership(p_user_id) then
      raise exception
        'intro enrollment requires an active membership for user %',
        p_user_id;
    end if;
  end if;

  perform 1 from app.courses where id=p_course_id for share;

  select
    c.required_enrollment_source,
    coalesce(max(l.position), 0)::integer,
    c.teacher_id
  into
    v_required_enrollment_source,
    v_max_lesson_position,
    v_course_teacher_id
  from app.courses as c
  left join app.lessons as l
    on l.course_id = c.id
   and l.retired = false
  where c.id = p_course_id
  group by c.id, c.required_enrollment_source, c.teacher_id;

  if not found then
    raise exception
      'courses row % does not exist',
      p_course_id;
  end if;

  if v_required_enrollment_source is null then
    raise exception
      'course % lacks required enrollment source',
      p_course_id;
  end if;

  if p_source <> v_required_enrollment_source then
    raise exception
      'course % requires enrollment source %',
      p_course_id,
      v_required_enrollment_source;
  end if;

  if p_source = 'intro'::app.course_enrollment_source then
    if v_max_lesson_position <= 0 then
      raise exception
        'intro course % requires at least one lesson before enrollment',
        p_course_id;
    end if;

    select *
    into v_existing_course_row
    from app.course_enrollments
    where user_id = p_user_id
      and course_id = p_course_id;

    if found then
      if not (
        p_enrollment_origin = 'explicit'::app.course_enrollment_origin
        and v_existing_course_row.enrollment_origin
          = 'reach_only'::app.course_enrollment_origin
      ) then
        raise exception
          'user % already has an intro enrollment for course %',
          p_user_id,
          p_course_id;
      end if;
    end if;

    if p_enrollment_origin = 'explicit'::app.course_enrollment_origin then
      for v_existing_intro in
        select
          ce.id,
          ce.course_id,
          ce.current_unlock_position,
          coalesce(max(l.position), 0)::integer as max_lesson_position,
          count(l.id)::integer as lesson_count
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        left join app.lessons as l
          on l.course_id = ce.course_id
        where ce.user_id = p_user_id
          and c.required_enrollment_source = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
          and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
        group by ce.id, ce.course_id, ce.current_unlock_position
        order by ce.course_id
      loop
        if v_existing_intro.lesson_count <= 0
           or v_existing_intro.max_lesson_position <= 0 then
          raise exception
            'existing intro enrollment % lacks canonical lesson progression state',
            v_existing_intro.id;
        end if;

        if (select s.ended_at
              from app.intro_enrollment_end_state(p_user_id, v_existing_intro.course_id) s
           ) is null
           and not app.teacher_student_import_intro_authorized(p_user_id,p_course_id) then
          raise exception
            'intro course selection locked by incomplete drip for course % '
            'with teacher %',
            v_existing_intro.course_id,
            v_course_teacher_id;
        end if;

      end loop;
    end if;

  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  v_initial_unlock_position := case
    when v_drip_mode = 'custom_lesson_offsets' then
      app.compute_custom_drip_initial_unlock_position(p_course_id)
    when v_max_lesson_position = 0 then 0
    when v_drip_mode = 'legacy_uniform_drip' then
      (select min(position) from app.lessons where course_id=p_course_id and retired=false)
    else v_max_lesson_position
  end;

  perform pg_catalog.set_config(
    'app.canonical_enrollment_function_context',
    'on',
    true
  );

  begin
    if v_existing_course_row.id is not null then
      update app.course_enrollments
      set enrollment_origin = 'explicit'::app.course_enrollment_origin
      where id = v_existing_course_row.id
      returning * into v_enrollment_row;
    else
      insert into app.course_enrollments (
        id,
        user_id,
        course_id,
        source,
        granted_at,
        drip_started_at,
        current_unlock_position,
        enrollment_origin
      )
      values (
        p_enrollment_id,
        p_user_id,
        p_course_id,
        p_source,
        p_granted_at,
        p_granted_at,
        v_initial_unlock_position,
        p_enrollment_origin
      )
      on conflict (user_id, course_id) do nothing
      returning * into v_enrollment_row;
    end if;

    perform pg_catalog.set_config(
      'app.canonical_enrollment_function_context',
      'off',
      true
    );
  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_enrollment_function_context',
        'off',
        true
      );
      raise;
  end;

  if v_enrollment_row.id is not null then
    perform app.canonical_grant_initial_enrollment_lesson_access(
      v_enrollment_row.user_id,
      v_enrollment_row.course_id,
      v_enrollment_row.current_unlock_position,
      v_enrollment_row.granted_at,
      'enrollment_initial_unlock_dual_write'
    );
    return v_enrollment_row;
  end if;

  if p_source = 'intro'::app.course_enrollment_source then
    raise exception
      'intro course enrollment for user % and course % was not created',
      p_user_id,
      p_course_id;
  end if;

  select *
  into v_enrollment_row
  from app.course_enrollments
  where user_id = p_user_id
    and course_id = p_course_id;

  if v_enrollment_row.id is null then
    raise exception
      'course_enrollments row for user % and course % was not persisted',
      p_user_id,
      p_course_id;
  end if;

  perform app.canonical_grant_initial_enrollment_lesson_access(
    v_enrollment_row.user_id,
    v_enrollment_row.course_id,
    v_enrollment_row.current_unlock_position,
    v_enrollment_row.granted_at,
    'enrollment_initial_unlock_dual_write'
  );

  return v_enrollment_row;
end;
$$;

create or replace function app.canonical_create_invitation_course_enrollment(
  p_enrollment_id uuid,
  p_invitation_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_granted_at timestamptz default clock_timestamp()
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_invitation app.invitations%rowtype;
  v_required_enrollment_source text;
  v_max_lesson_position integer := 0;
  v_drip_mode text;
  v_initial_unlock_position integer := 0;
  v_enrollment_row app.course_enrollments%rowtype;
begin
  perform app.assessment_lock_protocol();
  if p_enrollment_id is null then
    raise exception
      'invitation course enrollment creation requires an explicit enrollment id';
  end if;

  if p_invitation_id is null then
    raise exception
      'invitation course enrollment creation requires invitation id';
  end if;

  if p_user_id is null then
    raise exception
      'invitation course enrollment creation requires user id';
  end if;

  if p_course_id is null then
    raise exception
      'invitation course enrollment creation requires course id';
  end if;

  if p_granted_at is null then
    raise exception
      'invitation course enrollment creation requires granted_at';
  end if;

  if app.course_achievement_lock_protocol() then
    perform 1 from app.auth_subjects where user_id=p_user_id for update;
  else
    perform 1 from app.auth_subjects where user_id=p_user_id for key share;
  end if;

  select *
  into v_invitation
  from app.invitations
  where id = p_invitation_id
  for update;

  if not found then
    raise exception
      'invitation % does not exist',
      p_invitation_id;
  end if;

  perform app.prepare_course_achievement_mutation(array[p_user_id],array[p_course_id],'{}'::uuid[]);

  perform 1 from app.courses where id=p_course_id for share;

  select *
  into v_enrollment_row
  from app.course_enrollments
  where user_id = p_user_id
    and course_id = p_course_id
  for update;

  if found then
    if v_enrollment_row.source::text <> 'invitation' then
      raise exception
        'existing course enrollment is not invitation-sourced';
    end if;

    perform app.canonical_grant_initial_enrollment_lesson_access(
      v_enrollment_row.user_id,
      v_enrollment_row.course_id,
      v_enrollment_row.current_unlock_position,
      v_enrollment_row.granted_at,
      'enrollment_initial_unlock_dual_write'
    );

    return v_enrollment_row;
  end if;

  if v_invitation.status::text <> 'active' then
    raise exception
      'invitation course enrollment creation requires active invitation';
  end if;

  if v_invitation.delivery_state::text <> 'deliverable' then
    raise exception
      'invitation course enrollment creation requires deliverable invitation';
  end if;

  if not exists (
    select 1
    from app.invitation_course_grants as icg
    where icg.invitation_id = p_invitation_id
      and icg.course_id = p_course_id
  ) then
    raise exception
      'invitation % does not grant course %',
      p_invitation_id,
      p_course_id;
  end if;

  select
    c.required_enrollment_source::text,
    coalesce(max(l.position), 0)::integer
  into
    v_required_enrollment_source,
    v_max_lesson_position
  from app.courses as c
  left join app.lessons as l
    on l.course_id = c.id
   and l.retired = false
  where c.id = p_course_id
  group by c.id, c.required_enrollment_source;

  if not found then
    raise exception
      'course % does not exist',
      p_course_id;
  end if;

  if v_required_enrollment_source is distinct from 'purchase' then
    raise exception
      'invitation course enrollments require purchase-classified courses';
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  v_initial_unlock_position := case
    when v_drip_mode = 'custom_lesson_offsets' then
      app.compute_custom_drip_initial_unlock_position(p_course_id)
    when v_max_lesson_position = 0 then 0
    when v_drip_mode = 'legacy_uniform_drip' then
      (select min(position) from app.lessons where course_id=p_course_id and retired=false)
    else v_max_lesson_position
  end;

  perform pg_catalog.set_config(
    'app.canonical_enrollment_function_context',
    'on',
    true
  );

  begin
    insert into app.course_enrollments (
      id,
      user_id,
      course_id,
      source,
      granted_at,
      drip_started_at,
      current_unlock_position
    )
    values (
      p_enrollment_id,
      p_user_id,
      p_course_id,
      'invitation'::app.course_enrollment_source,
      p_granted_at,
      p_granted_at,
      v_initial_unlock_position
    )
    returning * into v_enrollment_row;

    perform pg_catalog.set_config(
      'app.canonical_enrollment_function_context',
      'off',
      true
    );
  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_enrollment_function_context',
        'off',
        true
      );
      raise;
  end;

  perform app.canonical_grant_initial_enrollment_lesson_access(
    v_enrollment_row.user_id,
    v_enrollment_row.course_id,
    v_enrollment_row.current_unlock_position,
    v_enrollment_row.granted_at,
    'enrollment_initial_unlock_dual_write'
  );

  return v_enrollment_row;
end;
$$;

create or replace function app.canonical_create_teacher_grant_course_enrollment(
  p_enrollment_id uuid,
  p_teacher_user_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_granted_at timestamptz default clock_timestamp()
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_teacher_role app.auth_subject_role;
  v_course_teacher_id uuid;
  v_required_enrollment_source text;
  v_max_lesson_position integer := 0;
  v_drip_mode text;
  v_initial_unlock_position integer := 0;
  v_enrollment_row app.course_enrollments%rowtype;
begin
  perform app.assessment_lock_protocol();
  if p_enrollment_id is null then
    raise exception
      'teacher grant course enrollment creation requires explicit enrollment id';
  end if;

  if p_teacher_user_id is null then
    raise exception
      'teacher grant course enrollment creation requires teacher user id';
  end if;

  if p_user_id is null then
    raise exception
      'teacher grant course enrollment creation requires target user id';
  end if;

  if p_course_id is null then
    raise exception
      'teacher grant course enrollment creation requires course id';
  end if;

  if p_granted_at is null then
    raise exception
      'teacher grant course enrollment creation requires granted_at';
  end if;

  if app.course_achievement_lock_protocol() then
    perform 1 from app.auth_subjects
      where user_id in (p_teacher_user_id,p_user_id) order by user_id for update;
  else
    perform 1
    from app.auth_subjects
    where user_id in (p_teacher_user_id, p_user_id)
    order by user_id
    for no key update;
  end if;

  select role
  into v_teacher_role
  from app.auth_subjects
  where user_id = p_teacher_user_id;

  if not found or v_teacher_role <> 'teacher'::app.auth_subject_role then
    raise exception
      'teacher grant course enrollment creation requires teacher actor';
  end if;

  perform 1
  from app.auth_subjects
  where user_id = p_user_id;

  if not found then
    raise exception
      'teacher grant course enrollment creation requires existing target user';
  end if;

  perform app.prepare_course_achievement_mutation(array[p_teacher_user_id,p_user_id],array[p_course_id],'{}'::uuid[]);

  perform 1 from app.courses where id=p_course_id for share;

  select
    c.teacher_id,
    c.required_enrollment_source::text,
    coalesce(max(l.position), 0)::integer
  into
    v_course_teacher_id,
    v_required_enrollment_source,
    v_max_lesson_position
  from app.courses as c
  left join app.lessons as l
    on l.course_id = c.id
   and l.retired = false
  where c.id = p_course_id
  group by c.id, c.teacher_id, c.required_enrollment_source;

  if not found then
    raise exception
      'course % does not exist',
      p_course_id;
  end if;

  if v_course_teacher_id <> p_teacher_user_id then
    raise exception
      'teacher grant course enrollment requires teacher-owned course';
  end if;

  if v_required_enrollment_source is distinct from 'purchase' then
    raise exception
      'teacher grant course enrollments require purchase-classified courses';
  end if;

  select *
  into v_enrollment_row
  from app.course_enrollments
  where user_id = p_user_id
    and course_id = p_course_id
  for update;

  if found then
    return v_enrollment_row;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  v_initial_unlock_position := case
    when v_drip_mode = 'custom_lesson_offsets' then
      app.compute_custom_drip_initial_unlock_position(p_course_id)
    when v_max_lesson_position = 0 then 0
    when v_drip_mode = 'legacy_uniform_drip' then
      (select min(position) from app.lessons where course_id=p_course_id and retired=false)
    else v_max_lesson_position
  end;

  perform pg_catalog.set_config(
    'app.canonical_enrollment_function_context',
    'on',
    true
  );

  begin
    insert into app.course_enrollments (
      id,
      user_id,
      course_id,
      source,
      granted_at,
      drip_started_at,
      current_unlock_position
    )
    values (
      p_enrollment_id,
      p_user_id,
      p_course_id,
      'teacher_manual_grant'::app.course_enrollment_source,
      p_granted_at,
      p_granted_at,
      v_initial_unlock_position
    )
    returning * into v_enrollment_row;

    perform pg_catalog.set_config(
      'app.canonical_enrollment_function_context',
      'off',
      true
    );
  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_enrollment_function_context',
        'off',
        true
      );
      raise;
  end;

  perform app.canonical_grant_initial_enrollment_lesson_access(
    v_enrollment_row.user_id,
    v_enrollment_row.course_id,
    v_enrollment_row.current_unlock_position,
    v_enrollment_row.granted_at,
    'teacher_manual_grant_initial_unlock'
  );

  return v_enrollment_row;
end;
$$;

create or replace function app.enforce_course_custom_drip_schedule_mutation_lock()
returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare
  v_course_id uuid;
  v_scope jsonb;
begin
  v_course_id := case when tg_op = 'DELETE' then old.course_id else new.course_id end;
  if app.course_custom_drip_schedule_is_locked(v_course_id) then
    begin
      v_scope := nullif(current_setting('app.living_course_structure_context', true), '')::jsonb;
    exception when invalid_text_representation then
      v_scope := null;
    end;
    if tg_op = 'INSERT' and v_scope->>'course_id' = v_course_id::text then
      if v_scope->>'authority' = 'living_course_legacy_identity_conversion' then
        if tg_table_name = 'course_custom_drip_configs' then
          return new;
        elsif tg_table_name = 'course_custom_drip_lesson_offsets'
          and v_scope->'offsets'->>new.lesson_id::text = new.unlock_offset_days::text
          and exists (select 1 from app.lessons l where l.id=new.lesson_id
                      and l.course_id=v_course_id and l.retired=false) then
          return new;
        end if;
      elsif v_scope->>'authority' = 'living_course_identity_append'
        and tg_table_name = 'course_custom_drip_lesson_offsets'
        and v_scope->>'lesson_id' = new.lesson_id::text
        and v_scope->>'offset' = new.unlock_offset_days::text then
        return new;
      end if;
    end if;
    raise exception 'custom drip schedule-affecting edits are locked after first enrollment for course %', v_course_id;
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end;
$$;

create or replace function app.enforce_custom_drip_lesson_structure_lock()
returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare
  v_safe_authority text := coalesce(current_setting('app.safe_removal_authority',true),'');
  v_reorder_authority text := coalesce(current_setting('app.lesson_reorder_authority',true),'');
  v_safe_course_id uuid;
  v_safe_lesson_id uuid;
  v_reorder_course_id uuid;
  v_scope jsonb;
begin
  begin v_safe_course_id := nullif(current_setting('app.safe_removal_course_id',true),'')::uuid;
  exception when invalid_text_representation then v_safe_course_id := null; end;
  begin v_safe_lesson_id := nullif(current_setting('app.safe_removal_lesson_id',true),'')::uuid;
  exception when invalid_text_representation then v_safe_lesson_id := null; end;
  begin v_reorder_course_id := nullif(current_setting('app.lesson_reorder_course_id',true),'')::uuid;
  exception when invalid_text_representation then v_reorder_course_id := null; end;
  begin v_scope := nullif(current_setting('app.living_course_structure_context',true),'')::jsonb;
  exception when invalid_text_representation then v_scope := null; end;

  if tg_op = 'INSERT' then
    if exists (select 1 from app.course_custom_drip_configs where course_id=new.course_id)
       and app.course_custom_drip_schedule_is_locked(new.course_id) then
      if v_scope->>'authority' = 'living_course_identity_append'
         and v_scope->>'course_id' = new.course_id::text
         and v_scope->>'lesson_id' = new.id::text
         and v_scope->>'position' = new.position::text
         and new.retired=false then
        return new;
      end if;
      raise exception 'custom drip schedule-affecting edits are locked after first enrollment for course %', new.course_id;
    end if;
    return new;
  end if;
  if tg_op = 'DELETE' then
    if exists (select 1 from app.course_custom_drip_configs where course_id=old.course_id)
       and app.course_custom_drip_schedule_is_locked(old.course_id) then
      if v_safe_authority='phase_2a_deferred_hard_delete'
         and v_safe_course_id=old.course_id and v_safe_lesson_id=old.id and old.retired=true then
        return old;
      end if;
      raise exception 'custom drip schedule-affecting edits are locked after first enrollment for course %', old.course_id;
    end if;
    return old;
  end if;
  if new.course_id is distinct from old.course_id or new.position is distinct from old.position then
    if (exists (select 1 from app.course_custom_drip_configs where course_id=old.course_id)
        and app.course_custom_drip_schedule_is_locked(old.course_id))
       or (exists (select 1 from app.course_custom_drip_configs where course_id=new.course_id)
           and app.course_custom_drip_schedule_is_locked(new.course_id)) then
      if new.course_id is not distinct from old.course_id
         and new.position is distinct from old.position then
        if v_reorder_authority='whole_course_existing_lesson_reorder'
           and v_reorder_course_id=old.course_id then
          return new;
        end if;
        if v_scope->>'authority'='living_course_identity_append'
           and v_scope->>'course_id'=old.course_id::text
           and v_scope->>'parked_lesson_id'=old.id::text
           and old.retired=true and new.retired=true
           and v_scope->>'parked_position'=new.position::text then
          return new;
        end if;
      end if;
      raise exception 'custom drip schedule-affecting edits are locked after first enrollment for course %', old.course_id;
    end if;
  end if;
  return new;
end;
$$;

create or replace function app.living_course_freeze_legacy_dates(p_course_id uuid)
returns boolean language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  v_interval integer;
  v_before jsonb;
  v_after jsonb;
  v_offsets jsonb;
  v_previous text := coalesce(current_setting('app.living_course_structure_context',true),'');
begin
  perform 1 from app.courses where id=p_course_id for update;
  if not found then raise exception 'course % does not exist',p_course_id; end if;
  if not app.course_custom_drip_schedule_is_locked(p_course_id)
     or app.resolve_course_drip_mode(p_course_id)<>'legacy_uniform_drip' then
    return false;
  end if;
  perform 1 from app.lessons where course_id=p_course_id order by id for update;
  if exists (select 1 from app.course_enrollments where course_id=p_course_id and drip_started_at is null) then
    raise exception 'living_course_date_integrity: missing enrollment drip start for course %',p_course_id;
  end if;
  select drip_interval_days into strict v_interval from app.courses where id=p_course_id;
  select coalesce(jsonb_object_agg(q.id::text,q.offset_days),'{}'::jsonb) into v_offsets
  from (select id,((row_number() over(order by position,id)-1)*v_interval)::integer as offset_days
        from app.lessons where course_id=p_course_id and retired=false) q;
  select coalesce(jsonb_object_agg(ce.id::text||':'||l.id::text,
                                 app.enrollment_lesson_due_at(ce.id,l.id)),'{}'::jsonb)
    into v_before
  from app.course_enrollments ce join app.lessons l on l.course_id=ce.course_id and l.retired=false
  where ce.course_id=p_course_id;
  if exists (select 1 from jsonb_each(v_before) j where j.value='null'::jsonb) then
    raise exception 'living_course_date_integrity: missing scheduled date for course %',p_course_id;
  end if;
  perform set_config('app.living_course_structure_context',jsonb_build_object(
    'authority','living_course_legacy_identity_conversion','course_id',p_course_id,'offsets',v_offsets)::text,true);
  update app.courses set drip_enabled=false,drip_interval_days=null where id=p_course_id;
  insert into app.course_custom_drip_configs(course_id) values(p_course_id);
  insert into app.course_custom_drip_lesson_offsets(course_id,lesson_id,unlock_offset_days)
    select p_course_id,j.key::uuid,j.value::integer from jsonb_each_text(v_offsets) j;
  perform set_config('app.living_course_structure_context',v_previous,true);
  perform app.assert_course_custom_drip_schedule(p_course_id);
  select coalesce(jsonb_object_agg(ce.id::text||':'||l.id::text,
                                 app.enrollment_lesson_due_at(ce.id,l.id)),'{}'::jsonb)
    into v_after
  from app.course_enrollments ce join app.lessons l on l.course_id=ce.course_id and l.retired=false
  where ce.course_id=p_course_id;
  if v_before is distinct from v_after then
    raise exception 'living_course_date_integrity: conversion changed scheduled dates for course %',p_course_id;
  end if;
  return true;
exception when others then
  perform set_config('app.living_course_structure_context',v_previous,true);
  raise;
end;
$$;
revoke all on function app.living_course_freeze_legacy_dates(uuid) from public;

create or replace function app.living_course_insert_lesson(
  p_lesson_id uuid,p_course_id uuid,p_title text,p_position integer
) returns void language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  v_custom boolean;
  v_offset integer := 0;
  v_last integer;
  v_parked_id uuid;
  v_parked_position integer;
  v_previous text := coalesce(current_setting('app.living_course_structure_context',true),'');
begin
  perform app.living_course_freeze_legacy_dates(p_course_id);
  perform 1 from app.lessons where course_id=p_course_id order by id for update;
  select coalesce(max(position),0) into v_last from app.lessons where course_id=p_course_id and retired=false;
  if app.course_custom_drip_schedule_is_locked(p_course_id) and p_position<>v_last+1 then
    raise exception 'custom drip schedule-affecting edits are locked after first enrollment for course %',p_course_id;
  end if;
  v_custom := exists(select 1 from app.course_custom_drip_configs where course_id=p_course_id);
  if v_custom then
    perform app.assert_course_custom_drip_schedule(p_course_id);
    select coalesce((select o.unlock_offset_days from app.lessons l
      join app.course_custom_drip_lesson_offsets o on o.lesson_id=l.id and o.course_id=l.course_id
      where l.course_id=p_course_id and l.retired=false and l.position<p_position
      order by l.position desc,l.id desc limit 1),0) into v_offset;
  end if;
  select id into v_parked_id from app.lessons
    where course_id=p_course_id and retired=true and position=p_position;
  select greatest(coalesce(max(position),0),p_position)+1 into v_parked_position
    from app.lessons where course_id=p_course_id;
  perform set_config('app.living_course_structure_context',jsonb_build_object(
    'authority','living_course_identity_append','course_id',p_course_id,
    'lesson_id',p_lesson_id,'position',p_position,'offset',v_offset,
    'parked_lesson_id',v_parked_id,'parked_position',v_parked_position)::text,true);
  if v_parked_id is not null then
    update app.lessons set position=v_parked_position where id=v_parked_id;
  end if;
  insert into app.lessons(id,course_id,lesson_title,position)
    values(p_lesson_id,p_course_id,p_title,p_position);
  if v_custom then
    insert into app.course_custom_drip_lesson_offsets(course_id,lesson_id,unlock_offset_days)
      values(p_course_id,p_lesson_id,v_offset);
    perform app.assert_course_custom_drip_schedule(p_course_id);
  end if;
  perform set_config('app.living_course_structure_context',v_previous,true);
exception when others then
  perform set_config('app.living_course_structure_context',v_previous,true);
  raise;
end;
$$;
revoke all on function app.living_course_insert_lesson(uuid,uuid,text,integer) from public;

create table app.living_course_prospective_access (
  enrollment_id uuid not null references app.course_enrollments(id) on delete cascade,
  lesson_id uuid not null references app.lessons(id) on delete cascade,
  recorded_at timestamptz not null default clock_timestamp(),
  primary key (enrollment_id, lesson_id)
);
create index living_course_prospective_access_lesson_idx
  on app.living_course_prospective_access(lesson_id);
alter table app.living_course_prospective_access enable row level security;
revoke all on app.living_course_prospective_access from public, anon, authenticated, service_role;

create or replace function app.living_course_access_repair_eligible(
  p_enrollment_id uuid, p_lesson_id uuid
) returns boolean language sql stable security definer
set search_path = pg_catalog, app
as $$
  select p_enrollment_id not in (
    '00000000-0000-4000-8000-000000000101'::uuid,
    '00000000-0000-4000-8000-000000000102'::uuid,
    '00000000-0000-4000-8000-000000000103'::uuid
  ) or exists (
    select 1 from app.living_course_prospective_access p
    where p.enrollment_id = p_enrollment_id and p.lesson_id = p_lesson_id
  );
$$;
revoke all on function app.living_course_access_repair_eligible(uuid,uuid) from public;

create or replace function app.canonical_grant_owed_enrollment_lesson_access(
  p_enrollment_id uuid,
  p_evaluated_at timestamptz,
  p_grant_source text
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
  v_course_id uuid;
  v_previous_unlock_position integer := 0;
  v_grant_source_override text;
begin
  v_grant_source_override := nullif(btrim(coalesce(p_grant_source, '')), '');

  if v_grant_source_override is null then
    raise exception 'owed access grant requires grant source';
  end if;

  if p_enrollment_id is null then
    raise exception 'course enrollment drip advancement requires enrollment id';
  end if;

  if p_evaluated_at is null then
    raise exception 'course enrollment drip advancement requires evaluated_at';
  end if;

  select ce.course_id into v_course_id from app.course_enrollments ce
    where ce.id=p_enrollment_id;
  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;
  perform 1 from app.courses where id=v_course_id for share;

  select *
    into v_enrollment
  from app.course_enrollments
  where id = p_enrollment_id
  for update;

  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;

  v_previous_unlock_position := v_enrollment.current_unlock_position;
  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    return query
    with ordered_due_candidates as (
      select l.id as lesson_id, l.lesson_title, l.position as lesson_position,
        app.enrollment_lesson_owed_at(v_enrollment.id, l.id) as due_at,
        v_grant_source_override as grant_source
      from app.lessons l
      left join app.enrollment_lesson_access ela
        on ela.user_id = v_enrollment.user_id
       and ela.course_id = v_enrollment.course_id
       and ela.lesson_id = l.id
      where l.course_id = v_enrollment.course_id and l.retired = false
        and ela.lesson_id is null
        and app.living_course_access_repair_eligible(v_enrollment.id, l.id)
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
    cursor_value as (
      select coalesce(max(l.position), 0)::integer as next_current_unlock_position
      from app.lessons l
      where l.course_id = v_enrollment.course_id and l.retired = false
        and (exists (
          select 1 from app.enrollment_lesson_access ela
          where ela.user_id = v_enrollment.user_id
            and ela.course_id = v_enrollment.course_id and ela.lesson_id = l.id
        ) or exists (select 1 from inserted i where i.lesson_id = l.id))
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

revoke all on function app.canonical_grant_owed_enrollment_lesson_access(
  uuid,
  timestamptz,
  text
) from public;

create or replace function app.canonical_worker_grant_due_enrollment_lesson_access(
  p_enrollment_id uuid,
  p_evaluated_at timestamptz default clock_timestamp(),
  p_grant_source_override text default null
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
language sql security definer
set search_path = pg_catalog, app
as $$
  select * from app.canonical_grant_owed_enrollment_lesson_access(
    p_enrollment_id, p_evaluated_at,
    coalesce(nullif(btrim(p_grant_source_override), ''), (
      select case app.resolve_course_drip_mode(ce.course_id)
        when 'custom_lesson_offsets' then 'custom_drip_identity_grant'
        when 'legacy_uniform_drip' then 'legacy_uniform_drip_identity_grant'
        else 'no_drip_identity_grant' end
      from app.course_enrollments ce where ce.id=p_enrollment_id
    ))
  );
$$;
revoke all on function app.canonical_worker_grant_due_enrollment_lesson_access(uuid,timestamptz,text) from public;

create or replace function app.living_course_grant_new_lesson_access()
returns trigger language plpgsql security definer
set search_path = pg_catalog, app
as $$
declare v_enrollment_id uuid;
begin
  perform 1 from app.courses where id=new.course_id for share;
  if not exists(select 1 from app.lessons where id=new.id and retired=false) then
    return null;
  end if;
  for v_enrollment_id in
    select ce.id from app.course_enrollments ce
    join app.auth_subjects subject on subject.user_id=ce.user_id
    where ce.course_id=new.course_id and subject.deletion_state='active'
    order by ce.granted_at,ce.id
  loop
    if tg_op = 'INSERT' and v_enrollment_id in (
      '00000000-0000-4000-8000-000000000101'::uuid,
      '00000000-0000-4000-8000-000000000102'::uuid,
      '00000000-0000-4000-8000-000000000103'::uuid
    ) then
      insert into app.living_course_prospective_access(enrollment_id,lesson_id)
      values(v_enrollment_id,new.id) on conflict do nothing;
    end if;
    perform * from app.canonical_grant_owed_enrollment_lesson_access(
      v_enrollment_id,clock_timestamp(),'living_course_lesson_write');
  end loop;
  return null;
end;
$$;
revoke all on function app.living_course_grant_new_lesson_access() from public;
create constraint trigger living_course_new_lesson_access
  after insert on app.lessons deferrable initially deferred
  for each row execute function app.living_course_grant_new_lesson_access();
create constraint trigger living_course_restored_lesson_access
  after update on app.lessons deferrable initially deferred
  for each row when(old.retired=true and new.retired=false)
  execute function app.living_course_grant_new_lesson_access();

alter table app.worker_heartbeats add column repaired_lesson_access_rows integer
  check (repaired_lesson_access_rows is null or repaired_lesson_access_rows >= 0);

create or replace function app.canonical_repair_initial_enrollment_lesson_access(
  p_enrollment_ids uuid[],
  p_execute boolean default false,
  p_repair_batch_id uuid default null,
  p_operator_identifier text default 'canonical_enrollment_lesson_access_repair',
  p_reason text default 'historical_initial_lesson_access_repair',
  p_actor_subject_id uuid default null
)
returns table (
  mode text,
  executed boolean,
  repair_batch_id uuid,
  enrollment_id uuid,
  user_id uuid,
  course_id uuid,
  current_unlock_position integer,
  expected_access_count integer,
  access_count_before integer,
  missing_access_count_before integer,
  expected_insert_count integer,
  inserted_access_count integer,
  access_count_after integer,
  missing_access_count_after integer,
  proposed_lesson_ids uuid[],
  preview_hash text,
  audit_event_id uuid,
  audit_payload jsonb
)
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_requested_ids uuid[];
  v_existing_batch_ids uuid[];
  v_requested_count integer := 0;
  v_found_count integer := 0;
  v_operator_identifier text;
  v_reason text;
  v_row record;
  v_after_access_count integer := 0;
  v_after_missing_count integer := 0;
  v_inserted_count integer := 0;
  v_audit_event_id uuid;
  v_payload jsonb;
begin
  if p_enrollment_ids is null then
    raise exception
      'initial enrollment lesson access repair requires explicit enrollment ids';
  end if;

  if exists (
    select 1
    from unnest(p_enrollment_ids) as supplied(enrollment_id)
    where supplied.enrollment_id is null
  ) then
    raise exception
      'initial enrollment lesson access repair does not accept null enrollment ids';
  end if;

  select coalesce(array_agg(distinct supplied.enrollment_id order by supplied.enrollment_id), '{}'::uuid[])
  into v_requested_ids
  from unnest(p_enrollment_ids) as supplied(enrollment_id);

  v_requested_count := coalesce(array_length(v_requested_ids, 1), 0);
  if v_requested_count = 0 then
    raise exception
      'initial enrollment lesson access repair requires at least one enrollment id';
  end if;

  if p_execute and p_repair_batch_id is null then
    raise exception
      'execute mode requires an explicit repair batch id';
  end if;

  v_operator_identifier := btrim(coalesce(p_operator_identifier, ''));
  if v_operator_identifier = '' then
    raise exception
      'initial enrollment lesson access repair requires an operator identifier';
  end if;

  v_reason := btrim(coalesce(p_reason, ''));
  if v_reason = '' then
    raise exception
      'initial enrollment lesson access repair requires a reason';
  end if;

  if p_execute and exists (
    select 1
    from app.enrollment_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
  ) then
    select array_agg(existing_event.enrollment_id order by existing_event.enrollment_id)
    into v_existing_batch_ids
    from app.enrollment_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id;

    if v_existing_batch_ids is distinct from v_requested_ids then
      raise exception
        'repair batch id % already exists for a different enrollment set',
        p_repair_batch_id;
    end if;

    return query
    select
      'execute'::text as mode,
      true as executed,
      existing_event.repair_batch_id,
      existing_event.enrollment_id,
      existing_event.user_id,
      existing_event.course_id,
      existing_event.current_unlock_position,
      existing_event.expected_access_count,
      existing_event.access_count_before,
      existing_event.missing_access_count_before,
      existing_event.missing_access_count_before as expected_insert_count,
      existing_event.inserted_access_count,
      existing_event.access_count_after,
      existing_event.missing_access_count_after,
      existing_event.proposed_lesson_ids,
      existing_event.preview_hash,
      existing_event.id as audit_event_id,
      existing_event.payload as audit_payload
    from app.enrollment_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
    order by existing_event.enrollment_id;

    return;
  end if;

  if p_execute then
    perform ce.id
    from app.course_enrollments as ce
    where ce.id = any (v_requested_ids)
    for update;
  end if;

  select count(*)
  into v_found_count
  from app.course_enrollments as ce
  where ce.id = any (v_requested_ids);

  if v_found_count <> v_requested_count then
    raise exception
      'initial enrollment lesson access repair enrollment id set contains unknown enrollments';
  end if;

  for v_row in
    select
      ce.id as enrollment_id,
      ce.user_id,
      ce.course_id,
      ce.current_unlock_position,
      ce.granted_at,
      expected.expected_access_count,
      expected.expected_lesson_ids,
      missing.missing_access_count_before,
      missing.proposed_lesson_ids,
      expected.expected_access_count - missing.missing_access_count_before
        as access_count_before,
      encode(
        sha256(
          convert_to(
            format(
              'enrollment_lesson_access_initial_repair:v1|enrollment_id=%s|user_id=%s|course_id=%s|current_unlock_position=%s|granted_at_utc=%s|expected_access_count=%s|access_count_before=%s|missing_access_count_before=%s|proposed_lesson_ids=%s',
              ce.id::text,
              ce.user_id::text,
              ce.course_id::text,
              ce.current_unlock_position::text,
              to_char(ce.granted_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
              expected.expected_access_count::text,
              (expected.expected_access_count - missing.missing_access_count_before)::text,
              missing.missing_access_count_before::text,
              missing.proposed_lesson_ids::text
            ),
            'UTF8'
          )
        ),
        'hex'
      ) as preview_hash
    from app.course_enrollments as ce
    cross join lateral (
      select app.resolve_course_drip_mode(ce.course_id) as drip_mode
    ) as mode
    cross join lateral (
      select
        count(*)::integer as expected_access_count,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as expected_lesson_ids
      from app.lessons as l
      left join app.course_custom_drip_lesson_offsets as offsets
        on offsets.course_id = l.course_id
       and offsets.lesson_id = l.id
      where l.course_id = ce.course_id
        and l.retired = false
        and (
          (
            mode.drip_mode = 'custom_lesson_offsets'
            and offsets.unlock_offset_days = 0
          )
          or (
            mode.drip_mode <> 'custom_lesson_offsets'
            and l.position <= ce.current_unlock_position
          )
        )
    ) as expected
    cross join lateral (
      select
        count(*)::integer as missing_access_count_before,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as proposed_lesson_ids
      from app.lessons as l
      left join app.course_custom_drip_lesson_offsets as offsets
        on offsets.course_id = l.course_id
       and offsets.lesson_id = l.id
      left join app.enrollment_lesson_access as ela
        on ela.user_id = ce.user_id
       and ela.course_id = ce.course_id
       and ela.lesson_id = l.id
      where l.course_id = ce.course_id
        and l.retired = false
        and ela.lesson_id is null
        and (
          (
            mode.drip_mode = 'custom_lesson_offsets'
            and offsets.unlock_offset_days = 0
          )
          or (
            mode.drip_mode <> 'custom_lesson_offsets'
            and l.position <= ce.current_unlock_position
          )
        )
    ) as missing
    where ce.id = any (v_requested_ids)
    order by ce.id
  loop
    if not p_execute then
      mode := 'preview';
      executed := false;
      repair_batch_id := p_repair_batch_id;
      enrollment_id := v_row.enrollment_id;
      user_id := v_row.user_id;
      course_id := v_row.course_id;
      current_unlock_position := v_row.current_unlock_position;
      expected_access_count := v_row.expected_access_count;
      access_count_before := v_row.access_count_before;
      missing_access_count_before := v_row.missing_access_count_before;
      expected_insert_count := v_row.missing_access_count_before;
      inserted_access_count := 0;
      access_count_after := v_row.expected_access_count;
      missing_access_count_after := 0;
      proposed_lesson_ids := v_row.proposed_lesson_ids;
      preview_hash := v_row.preview_hash;
      audit_event_id := null;
      audit_payload := jsonb_build_object(
        'mode', 'preview',
        'repair_authority', 'app.canonical_repair_initial_enrollment_lesson_access',
        'enrollment_id', v_row.enrollment_id,
        'user_id', v_row.user_id,
        'course_id', v_row.course_id,
        'current_unlock_position', v_row.current_unlock_position,
        'expected_access_count', v_row.expected_access_count,
        'access_count_before', v_row.access_count_before,
        'missing_access_count_before', v_row.missing_access_count_before,
        'expected_insert_count', v_row.missing_access_count_before,
        'projected_access_count_after', v_row.expected_access_count,
        'projected_missing_access_count_after', 0,
        'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
        'grant_source', 'historical_initial_lesson_access_repair',
        'preview_hash', v_row.preview_hash
      );

      return next;
      continue;
    end if;

    v_inserted_count := app.canonical_grant_initial_enrollment_lesson_access(
      v_row.user_id,
      v_row.course_id,
      v_row.current_unlock_position,
      v_row.granted_at,
      'historical_initial_lesson_access_repair'
    );

    if v_inserted_count <> v_row.missing_access_count_before then
      raise exception
        'initial enrollment lesson access repair inserted %, expected % for enrollment %',
        v_inserted_count,
        v_row.missing_access_count_before,
        v_row.enrollment_id;
    end if;

    select
      count(ela.lesson_id)::integer,
      count(*) filter (where ela.lesson_id is null)::integer
    into
      v_after_access_count,
      v_after_missing_count
    from unnest(v_row.expected_lesson_ids) as expected_lesson(lesson_id)
    left join app.enrollment_lesson_access as ela
      on ela.user_id = v_row.user_id
     and ela.course_id = v_row.course_id
     and ela.lesson_id = expected_lesson.lesson_id;

    if v_after_access_count <> v_row.expected_access_count then
      raise exception
        'initial enrollment lesson access repair after-count mismatch for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_after_missing_count <> 0 then
      raise exception
        'initial enrollment lesson access repair left % missing rows for enrollment %',
        v_after_missing_count,
        v_row.enrollment_id;
    end if;

    v_payload := jsonb_build_object(
      'mode', 'execute',
      'repair_authority', 'app.canonical_repair_initial_enrollment_lesson_access',
      'repair_batch_id', p_repair_batch_id,
      'enrollment_id', v_row.enrollment_id,
      'user_id', v_row.user_id,
      'course_id', v_row.course_id,
      'current_unlock_position', v_row.current_unlock_position,
      'expected_access_count', v_row.expected_access_count,
      'access_count_before', v_row.access_count_before,
      'missing_access_count_before', v_row.missing_access_count_before,
      'expected_insert_count', v_row.missing_access_count_before,
      'inserted_access_count', v_inserted_count,
      'access_count_after', v_after_access_count,
      'missing_access_count_after', v_after_missing_count,
      'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
      'grant_source', 'historical_initial_lesson_access_repair',
      'preview_hash', v_row.preview_hash
    );

    insert into app.enrollment_lesson_access_repair_events (
      repair_batch_id,
      enrollment_id,
      user_id,
      course_id,
      actor_subject_id,
      operator_identifier,
      reason,
      preview_hash,
      current_unlock_position,
      expected_access_count,
      access_count_before,
      missing_access_count_before,
      inserted_access_count,
      access_count_after,
      missing_access_count_after,
      proposed_lesson_ids,
      payload
    )
    values (
      p_repair_batch_id,
      v_row.enrollment_id,
      v_row.user_id,
      v_row.course_id,
      p_actor_subject_id,
      v_operator_identifier,
      v_reason,
      v_row.preview_hash,
      v_row.current_unlock_position,
      v_row.expected_access_count,
      v_row.access_count_before,
      v_row.missing_access_count_before,
      v_inserted_count,
      v_after_access_count,
      v_after_missing_count,
      v_row.proposed_lesson_ids,
      v_payload
    )
    returning id into v_audit_event_id;

    mode := 'execute';
    executed := true;
    repair_batch_id := p_repair_batch_id;
    enrollment_id := v_row.enrollment_id;
    user_id := v_row.user_id;
    course_id := v_row.course_id;
    current_unlock_position := v_row.current_unlock_position;
    expected_access_count := v_row.expected_access_count;
    access_count_before := v_row.access_count_before;
    missing_access_count_before := v_row.missing_access_count_before;
    expected_insert_count := v_row.missing_access_count_before;
    inserted_access_count := v_inserted_count;
    access_count_after := v_after_access_count;
    missing_access_count_after := v_after_missing_count;
    proposed_lesson_ids := v_row.proposed_lesson_ids;
    preview_hash := v_row.preview_hash;
    audit_event_id := v_audit_event_id;
    audit_payload := v_payload;

    return next;
  end loop;

  return;
end;
$$;

create or replace function app.canonical_repair_no_drip_late_added_lesson_access(
  p_enrollment_ids uuid[],
  p_execute boolean default false,
  p_repair_batch_id uuid default null,
  p_operator_identifier text default 'canonical_no_drip_late_added_lesson_access_repair',
  p_reason text default 'historical_no_drip_late_added_lesson_access_repair',
  p_actor_subject_id uuid default null,
  p_expected_preview_hashes jsonb default null
)
returns table (
  mode text,
  executed boolean,
  repair_batch_id uuid,
  enrollment_id uuid,
  user_id uuid,
  course_id uuid,
  drip_mode text,
  current_unlock_position integer,
  target_position integer,
  unlock_delta integer,
  access_count_before integer,
  expected_access_count_after integer,
  proposed_lesson_ids uuid[],
  expected_insert_count integer,
  projected_after_counts jsonb,
  grant_source text,
  preview_hash text,
  inserted_access_count integer,
  access_count_after integer,
  missing_access_count_after integer,
  audit_event_id uuid,
  audit_payload jsonb
)
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_requested_ids uuid[];
  v_existing_batch_ids uuid[];
  v_requested_count integer := 0;
  v_found_count integer := 0;
  v_operator_identifier text;
  v_reason text;
  v_grant_source constant text := 'historical_no_drip_late_added_lesson_access_repair';
  v_row record;
  v_expected_preview_hash text;
  v_after_access_count integer := 0;
  v_after_missing_count integer := 0;
  v_inserted_count integer := 0;
  v_audit_event_id uuid;
  v_payload jsonb;
begin
  if p_enrollment_ids is null then
    raise exception
      'no-drip late-added lesson access repair requires explicit enrollment ids';
  end if;

  if exists (
    select 1
    from unnest(p_enrollment_ids) as supplied(enrollment_id)
    where supplied.enrollment_id is null
  ) then
    raise exception
      'no-drip late-added lesson access repair does not accept null enrollment ids';
  end if;

  select coalesce(array_agg(distinct supplied.enrollment_id order by supplied.enrollment_id), '{}'::uuid[])
  into v_requested_ids
  from unnest(p_enrollment_ids) as supplied(enrollment_id);

  v_requested_count := coalesce(array_length(v_requested_ids, 1), 0);
  if v_requested_count = 0 then
    raise exception
      'no-drip late-added lesson access repair requires at least one enrollment id';
  end if;

  if p_execute and p_repair_batch_id is null then
    raise exception
      'execute mode requires an explicit repair batch id';
  end if;

  if p_expected_preview_hashes is not null
     and jsonb_typeof(p_expected_preview_hashes) <> 'object' then
    raise exception
      'expected preview hashes must be a JSON object keyed by enrollment id';
  end if;

  v_operator_identifier := btrim(coalesce(p_operator_identifier, ''));
  if v_operator_identifier = '' then
    raise exception
      'no-drip late-added lesson access repair requires an operator identifier';
  end if;

  v_reason := btrim(coalesce(p_reason, ''));
  if v_reason = '' then
    raise exception
      'no-drip late-added lesson access repair requires a reason';
  end if;

  if p_execute and exists (
    select 1
    from app.no_drip_late_added_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
  ) then
    select array_agg(existing_event.enrollment_id order by existing_event.enrollment_id)
    into v_existing_batch_ids
    from app.no_drip_late_added_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id;

    if v_existing_batch_ids is distinct from v_requested_ids then
      raise exception
        'no-drip late-added repair batch id % already exists for a different enrollment set',
        p_repair_batch_id;
    end if;

    return query
    select
      'execute'::text as mode,
      true as executed,
      existing_event.repair_batch_id,
      existing_event.enrollment_id,
      existing_event.user_id,
      existing_event.course_id,
      existing_event.drip_mode,
      existing_event.current_unlock_position_before as current_unlock_position,
      existing_event.target_position,
      existing_event.unlock_delta,
      existing_event.access_count_before,
      existing_event.expected_access_count_after,
      existing_event.proposed_lesson_ids,
      existing_event.expected_insert_count,
      existing_event.payload -> 'projected_after_counts' as projected_after_counts,
      existing_event.grant_source,
      existing_event.preview_hash,
      existing_event.inserted_access_count,
      existing_event.access_count_after,
      existing_event.missing_access_count_after,
      existing_event.id as audit_event_id,
      existing_event.payload as audit_payload
    from app.no_drip_late_added_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
    order by existing_event.enrollment_id;

    return;
  end if;

  if p_execute then
    perform ce.id
    from app.course_enrollments as ce
    where ce.id = any (v_requested_ids)
    for update;
  end if;

  select count(*)
  into v_found_count
  from app.course_enrollments as ce
  where ce.id = any (v_requested_ids);

  if v_found_count <> v_requested_count then
    raise exception
      'no-drip late-added lesson access repair enrollment id set contains unknown enrollments';
  end if;

  for v_row in
    select
      ce.id as enrollment_id,
      ce.user_id,
      ce.course_id,
      ce.current_unlock_position,
      mode.drip_mode,
      target.target_position,
      (target.target_position - ce.current_unlock_position)::integer as unlock_delta,
      expected.expected_access_count_after,
      expected.expected_lesson_ids,
      before_counts.access_count_before,
      before_counts.existing_unlocked_missing_count,
      proposed.expected_insert_count,
      proposed.proposed_lesson_ids,
      jsonb_build_object(
        'current_unlock_position', target.target_position,
        'access_count', expected.expected_access_count_after,
        'missing_access_count', 0
      ) as projected_after_counts,
      encode(
        sha256(
          convert_to(
            format(
              'no_drip_late_added_lesson_access_repair:v1|enrollment_id=%s|user_id=%s|course_id=%s|drip_mode=%s|current_unlock_position=%s|target_position=%s|unlock_delta=%s|access_count_before=%s|expected_access_count_after=%s|expected_insert_count=%s|proposed_lesson_ids=%s',
              ce.id::text,
              ce.user_id::text,
              ce.course_id::text,
              mode.drip_mode,
              ce.current_unlock_position::text,
              target.target_position::text,
              (target.target_position - ce.current_unlock_position)::text,
              before_counts.access_count_before::text,
              expected.expected_access_count_after::text,
              proposed.expected_insert_count::text,
              proposed.proposed_lesson_ids::text
            ),
            'UTF8'
          )
        ),
        'hex'
      ) as preview_hash
    from app.course_enrollments as ce
    cross join lateral (
      select app.resolve_course_drip_mode(ce.course_id) as drip_mode
    ) as mode
    cross join lateral (
      select coalesce(max(l.position), 0)::integer as target_position
      from app.lessons as l
      where l.course_id = ce.course_id
        and l.retired = false
    ) as target
    cross join lateral (
      select
        count(*)::integer as expected_access_count_after,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as expected_lesson_ids
      from app.lessons as l
      where l.course_id = ce.course_id
        and l.retired = false
        and l.position <= target.target_position
    ) as expected
    cross join lateral (
      select
        count(ela.lesson_id)::integer as access_count_before,
        count(*) filter (
          where l.position <= ce.current_unlock_position
            and ela.lesson_id is null
        )::integer as existing_unlocked_missing_count
      from app.lessons as l
      left join app.enrollment_lesson_access as ela
        on ela.user_id = ce.user_id
       and ela.course_id = ce.course_id
       and ela.lesson_id = l.id
      where l.course_id = ce.course_id
        and l.retired = false
        and l.position <= target.target_position
    ) as before_counts
    cross join lateral (
      select
        count(*)::integer as expected_insert_count,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as proposed_lesson_ids
      from app.lessons as l
      left join app.enrollment_lesson_access as ela
        on ela.user_id = ce.user_id
       and ela.course_id = ce.course_id
       and ela.lesson_id = l.id
      where l.course_id = ce.course_id
        and l.retired = false
        and l.position > ce.current_unlock_position
        and l.position <= target.target_position
        and ela.lesson_id is null
    ) as proposed
    where ce.id = any (v_requested_ids)
    order by ce.id
  loop
    if v_row.drip_mode <> 'no_drip_immediate_access' then
      raise exception
        'no-drip late-added lesson access repair does not own drip mode % for enrollment %',
        v_row.drip_mode,
        v_row.enrollment_id;
    end if;

    if v_row.current_unlock_position > v_row.target_position then
      raise exception
        'no-drip late-added lesson access repair will not decrease current_unlock_position for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_row.current_unlock_position = v_row.target_position then
      raise exception
        'no-drip late-added lesson access repair requires stale current_unlock_position for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_row.existing_unlocked_missing_count <> 0 then
      raise exception
        'no-drip late-added lesson access repair found % existing unlocked missing access rows for enrollment %; use initial access repair first',
        v_row.existing_unlocked_missing_count,
        v_row.enrollment_id;
    end if;

    if p_expected_preview_hashes is not null then
      v_expected_preview_hash :=
        p_expected_preview_hashes ->> v_row.enrollment_id::text;

      if v_expected_preview_hash is not null then
        if v_expected_preview_hash !~ '^[0-9a-f]{64}$' then
          raise exception
            'expected preview hash for enrollment % is not a SHA-256 hex digest',
            v_row.enrollment_id;
        end if;

        if v_expected_preview_hash <> v_row.preview_hash then
          raise exception
            'preview hash mismatch for no-drip late-added repair enrollment %',
            v_row.enrollment_id;
        end if;
      end if;
    end if;

    if not p_execute then
      mode := 'preview';
      executed := false;
      repair_batch_id := p_repair_batch_id;
      enrollment_id := v_row.enrollment_id;
      user_id := v_row.user_id;
      course_id := v_row.course_id;
      drip_mode := v_row.drip_mode;
      current_unlock_position := v_row.current_unlock_position;
      target_position := v_row.target_position;
      unlock_delta := v_row.unlock_delta;
      access_count_before := v_row.access_count_before;
      expected_access_count_after := v_row.expected_access_count_after;
      proposed_lesson_ids := v_row.proposed_lesson_ids;
      expected_insert_count := v_row.expected_insert_count;
      projected_after_counts := v_row.projected_after_counts;
      grant_source := v_grant_source;
      preview_hash := v_row.preview_hash;
      inserted_access_count := 0;
      access_count_after := v_row.expected_access_count_after;
      missing_access_count_after := 0;
      audit_event_id := null;
      audit_payload := jsonb_build_object(
        'mode', 'preview',
        'repair_authority', 'app.canonical_repair_no_drip_late_added_lesson_access',
        'enrollment_id', v_row.enrollment_id,
        'user_id', v_row.user_id,
        'course_id', v_row.course_id,
        'drip_mode', v_row.drip_mode,
        'current_unlock_position', v_row.current_unlock_position,
        'target_position', v_row.target_position,
        'unlock_delta', v_row.unlock_delta,
        'access_count_before', v_row.access_count_before,
        'expected_access_count_after', v_row.expected_access_count_after,
        'expected_insert_count', v_row.expected_insert_count,
        'projected_after_counts', v_row.projected_after_counts,
        'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
        'grant_source', v_grant_source,
        'preview_hash', v_row.preview_hash
      );

      return next;
      continue;
    end if;

    perform set_config('app.canonical_worker_function_context', 'on', true);

    update app.course_enrollments as ce
       set current_unlock_position = v_row.target_position,
           updated_at = clock_timestamp()
     where ce.id = v_row.enrollment_id
       and ce.current_unlock_position = v_row.current_unlock_position;

    perform set_config('app.canonical_worker_function_context', 'off', true);

    if not found then
      raise exception
        'no-drip late-added lesson access repair stale enrollment row for enrollment %',
        v_row.enrollment_id;
    end if;

    v_inserted_count := app.canonical_grant_initial_enrollment_lesson_access(
      v_row.user_id,
      v_row.course_id,
      v_row.target_position,
      clock_timestamp(),
      v_grant_source
    );

    if v_inserted_count <> v_row.expected_insert_count then
      raise exception
        'no-drip late-added lesson access repair inserted %, expected % for enrollment %',
        v_inserted_count,
        v_row.expected_insert_count,
        v_row.enrollment_id;
    end if;

    select
      count(ela.lesson_id)::integer,
      count(*) filter (where ela.lesson_id is null)::integer
    into
      v_after_access_count,
      v_after_missing_count
    from unnest(v_row.expected_lesson_ids) as expected_lesson(lesson_id)
    left join app.enrollment_lesson_access as ela
      on ela.user_id = v_row.user_id
     and ela.course_id = v_row.course_id
     and ela.lesson_id = expected_lesson.lesson_id;

    if v_after_access_count <> v_row.expected_access_count_after then
      raise exception
        'no-drip late-added lesson access repair after-count mismatch for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_after_missing_count <> 0 then
      raise exception
        'no-drip late-added lesson access repair left % missing rows for enrollment %',
        v_after_missing_count,
        v_row.enrollment_id;
    end if;

    v_payload := jsonb_build_object(
      'mode', 'execute',
      'repair_authority', 'app.canonical_repair_no_drip_late_added_lesson_access',
      'repair_batch_id', p_repair_batch_id,
      'enrollment_id', v_row.enrollment_id,
      'user_id', v_row.user_id,
      'course_id', v_row.course_id,
      'drip_mode', v_row.drip_mode,
      'current_unlock_position_before', v_row.current_unlock_position,
      'target_position', v_row.target_position,
      'unlock_delta', v_row.unlock_delta,
      'access_count_before', v_row.access_count_before,
      'expected_access_count_after', v_row.expected_access_count_after,
      'expected_insert_count', v_row.expected_insert_count,
      'inserted_access_count', v_inserted_count,
      'access_count_after', v_after_access_count,
      'missing_access_count_after', v_after_missing_count,
      'projected_after_counts', v_row.projected_after_counts,
      'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
      'grant_source', v_grant_source,
      'preview_hash', v_row.preview_hash
    );

    insert into app.no_drip_late_added_lesson_access_repair_events (
      repair_batch_id,
      enrollment_id,
      user_id,
      course_id,
      actor_subject_id,
      operator_identifier,
      reason,
      preview_hash,
      drip_mode,
      current_unlock_position_before,
      target_position,
      unlock_delta,
      access_count_before,
      expected_access_count_after,
      expected_insert_count,
      inserted_access_count,
      access_count_after,
      missing_access_count_after,
      proposed_lesson_ids,
      grant_source,
      payload
    )
    values (
      p_repair_batch_id,
      v_row.enrollment_id,
      v_row.user_id,
      v_row.course_id,
      p_actor_subject_id,
      v_operator_identifier,
      v_reason,
      v_row.preview_hash,
      v_row.drip_mode,
      v_row.current_unlock_position,
      v_row.target_position,
      v_row.unlock_delta,
      v_row.access_count_before,
      v_row.expected_access_count_after,
      v_row.expected_insert_count,
      v_inserted_count,
      v_after_access_count,
      v_after_missing_count,
      v_row.proposed_lesson_ids,
      v_grant_source,
      v_payload
    )
    returning id into v_audit_event_id;

    mode := 'execute';
    executed := true;
    repair_batch_id := p_repair_batch_id;
    enrollment_id := v_row.enrollment_id;
    user_id := v_row.user_id;
    course_id := v_row.course_id;
    drip_mode := v_row.drip_mode;
    current_unlock_position := v_row.current_unlock_position;
    target_position := v_row.target_position;
    unlock_delta := v_row.unlock_delta;
    access_count_before := v_row.access_count_before;
    expected_access_count_after := v_row.expected_access_count_after;
    proposed_lesson_ids := v_row.proposed_lesson_ids;
    expected_insert_count := v_row.expected_insert_count;
    projected_after_counts := v_row.projected_after_counts;
    grant_source := v_grant_source;
    preview_hash := v_row.preview_hash;
    inserted_access_count := v_inserted_count;
    access_count_after := v_after_access_count;
    missing_access_count_after := v_after_missing_count;
    audit_event_id := v_audit_event_id;
    audit_payload := v_payload;

    return next;
  end loop;

  return;
end;
$$;
