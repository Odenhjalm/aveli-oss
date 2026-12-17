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
        and l.retired = false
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
