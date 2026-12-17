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
    when v_drip_mode = 'legacy_uniform_drip' then 1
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

comment on function app.canonical_create_invitation_course_enrollment(
  uuid,
  uuid,
  uuid,
  uuid,
  timestamptz
) is
  'Schema helper for Invitation Token System v2 atomic redemption. Creates or observes invitation-sourced selected-course learner access only from active deliverable invitations and idempotently materializes initial app.enrollment_lesson_access rows.';
