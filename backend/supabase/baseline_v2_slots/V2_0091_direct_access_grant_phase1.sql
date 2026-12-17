alter type app.membership_source add value if not exists 'teacher_manual_grant';
alter type app.course_enrollment_source add value if not exists 'teacher_manual_grant';

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'courses'
      and c.conname = 'courses_required_enrollment_source_not_teacher_manual_grant_check'
  ) then
    alter table app.courses
      add constraint courses_required_enrollment_source_not_teacher_manual_grant_check
      check (
        required_enrollment_source is null
        or required_enrollment_source::text <> 'teacher_manual_grant'
      );
  end if;
end $$;

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'memberships'
      and c.conname = 'memberships_teacher_manual_grant_expires_at_check'
  ) then
    alter table app.memberships
      add constraint memberships_teacher_manual_grant_expires_at_check
      check (
        source::text <> 'teacher_manual_grant'
        or expires_at is not null
      );
  end if;
end $$;

create table if not exists app.direct_access_grant_audit_events (
  event_id uuid not null default gen_random_uuid(),
  request_id uuid not null,
  actor_teacher_user_id uuid not null,
  target_user_id uuid not null,
  requested_email text,
  requested_course_ids uuid[] not null default '{}'::uuid[],
  requested_course_family_ids uuid[] not null default '{}'::uuid[],
  expanded_course_ids uuid[] not null default '{}'::uuid[],
  membership_duration_days integer,
  reason text not null,
  note text,
  membership_result jsonb not null default '{}'::jsonb,
  course_result jsonb not null default '{}'::jsonb,
  outcome text not null,
  created_at timestamptz not null default now(),
  constraint direct_access_grant_audit_events_pkey primary key (event_id),
  constraint direct_access_grant_audit_events_request_id_key unique (request_id),
  constraint direct_access_grant_audit_events_actor_teacher_user_id_fkey
    foreign key (actor_teacher_user_id) references app.auth_subjects (user_id),
  constraint direct_access_grant_audit_events_target_user_id_fkey
    foreign key (target_user_id) references app.auth_subjects (user_id),
  constraint direct_access_grant_audit_events_reason_not_blank_check
    check (btrim(reason) <> ''),
  constraint direct_access_grant_audit_events_requested_email_not_blank_check
    check (requested_email is null or btrim(requested_email) <> ''),
  constraint direct_access_grant_audit_events_membership_duration_days_check
    check (membership_duration_days is null or membership_duration_days > 0),
  constraint direct_access_grant_audit_events_outcome_check
    check (outcome in ('succeeded', 'failed'))
);

create index if not exists direct_access_grant_audit_events_actor_idx
  on app.direct_access_grant_audit_events (actor_teacher_user_id, created_at desc);

create index if not exists direct_access_grant_audit_events_target_idx
  on app.direct_access_grant_audit_events (target_user_id, created_at desc);

create index if not exists direct_access_grant_audit_events_created_at_idx
  on app.direct_access_grant_audit_events (created_at desc);

revoke all on table app.direct_access_grant_audit_events
  from public, anon, authenticated;
grant select, insert on table app.direct_access_grant_audit_events
  to service_role;

comment on table app.direct_access_grant_audit_events is
  'Append-only Direct Access Grant audit evidence. This table has no billing, payment, invitation, membership, or enrollment authority.';

comment on column app.direct_access_grant_audit_events.request_id is
  'Backend request identity for one future all-or-nothing Direct Access Grant operation.';

comment on column app.direct_access_grant_audit_events.actor_teacher_user_id is
  'Teacher actor who requested the direct access grant.';

comment on column app.direct_access_grant_audit_events.target_user_id is
  'Existing Aveli member targeted by the direct access grant.';

comment on column app.direct_access_grant_audit_events.requested_course_ids is
  'Course ids requested before deterministic course-family expansion and dedupe.';

comment on column app.direct_access_grant_audit_events.requested_course_family_ids is
  'Course family ids requested before deterministic backend expansion.';

comment on column app.direct_access_grant_audit_events.expanded_course_ids is
  'Stable final course id list after deterministic backend expansion and dedupe.';

comment on column app.direct_access_grant_audit_events.membership_result is
  'JSON evidence summary for membership writer outcome. Evidence only; not membership authority.';

comment on column app.direct_access_grant_audit_events.course_result is
  'JSON evidence summary for enrollment writer outcomes. Evidence only; not course-access authority.';

create or replace function app.prevent_direct_access_grant_audit_events_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'app.direct_access_grant_audit_events is append-only audit evidence';
end;
$$;

drop trigger if exists direct_access_grant_audit_events_append_only
  on app.direct_access_grant_audit_events;

create trigger direct_access_grant_audit_events_append_only
before update or delete on app.direct_access_grant_audit_events
for each row
execute function app.prevent_direct_access_grant_audit_events_mutation();

revoke all on function app.prevent_direct_access_grant_audit_events_mutation()
  from public;

create or replace function app.canonical_create_teacher_grant_membership(
  p_membership_id uuid,
  p_teacher_user_id uuid,
  p_user_id uuid,
  p_duration_days integer,
  p_effective_at timestamptz default clock_timestamp()
)
returns app.memberships
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_teacher_role app.auth_subject_role;
  v_membership app.memberships%rowtype;
  v_expires_at timestamptz;
  v_is_active boolean;
  v_provider_backed boolean;
begin
  if p_membership_id is null then
    raise exception
      'teacher grant membership creation requires explicit membership id';
  end if;

  if p_teacher_user_id is null then
    raise exception
      'teacher grant membership creation requires teacher user id';
  end if;

  if p_user_id is null then
    raise exception
      'teacher grant membership creation requires target user id';
  end if;

  if p_duration_days is null or p_duration_days <= 0 then
    raise exception
      'teacher grant membership creation requires positive duration days';
  end if;

  if p_effective_at is null then
    raise exception
      'teacher grant membership creation requires effective_at';
  end if;

  select role
  into v_teacher_role
  from app.auth_subjects
  where user_id = p_teacher_user_id
  for share;

  if not found or v_teacher_role <> 'teacher'::app.auth_subject_role then
    raise exception
      'teacher grant membership creation requires teacher actor';
  end if;

  perform 1
  from app.auth_subjects
  where user_id = p_user_id
  for share;

  if not found then
    raise exception
      'teacher grant membership creation requires existing target user';
  end if;

  v_expires_at := p_effective_at + make_interval(days => p_duration_days);

  if v_expires_at <= p_effective_at then
    raise exception
      'teacher grant membership expiry must be after effective time';
  end if;

  select *
  into v_membership
  from app.memberships
  where user_id = p_user_id
  for update;

  if found then
    v_is_active :=
      (
        v_membership.status = 'active'::app.membership_status
        and v_membership.expires_at is null
      )
      or (
        v_membership.status in (
          'active'::app.membership_status,
          'canceled'::app.membership_status
        )
        and v_membership.expires_at is not null
        and v_membership.expires_at > p_effective_at
      );

    v_provider_backed :=
      nullif(btrim(coalesce(v_membership.provider, '')), '') is not null
      or nullif(btrim(coalesce(v_membership.provider_customer_id, '')), '') is not null
      or nullif(btrim(coalesce(v_membership.provider_subscription_id, '')), '') is not null;

    if v_is_active then
      return v_membership;
    end if;

    if v_provider_backed then
      raise exception
        'expired provider-backed membership cannot be overwritten by teacher grant';
    end if;

    update app.memberships
    set status = 'active'::app.membership_status,
        source = 'teacher_manual_grant'::app.membership_source,
        effective_at = p_effective_at,
        expires_at = v_expires_at,
        canceled_at = null,
        ended_at = null,
        provider_customer_id = null,
        provider_subscription_id = null,
        provider = null,
        updated_at = p_effective_at
    where membership_id = v_membership.membership_id
    returning * into v_membership;

    return v_membership;
  end if;

  insert into app.memberships (
    membership_id,
    user_id,
    status,
    source,
    effective_at,
    expires_at,
    canceled_at,
    ended_at,
    provider_customer_id,
    provider_subscription_id,
    provider,
    created_at,
    updated_at
  )
  values (
    p_membership_id,
    p_user_id,
    'active'::app.membership_status,
    'teacher_manual_grant'::app.membership_source,
    p_effective_at,
    v_expires_at,
    null,
    null,
    null,
    null,
    null,
    p_effective_at,
    p_effective_at
  )
  returning * into v_membership;

  return v_membership;
end;
$$;

revoke all on function app.canonical_create_teacher_grant_membership(
  uuid,
  uuid,
  uuid,
  integer,
  timestamptz
) from public;

comment on function app.canonical_create_teacher_grant_membership(
  uuid,
  uuid,
  uuid,
  integer,
  timestamptz
) is
  'Isolated Phase 1 Direct Access Grant membership writer. Creates or reactivates time-limited teacher_manual_grant membership state only for existing users, no-ops active memberships, rejects expired provider-backed rows, and creates no orders, payments, billing logs, or invitations.';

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

  select role
  into v_teacher_role
  from app.auth_subjects
  where user_id = p_teacher_user_id
  for share;

  if not found or v_teacher_role <> 'teacher'::app.auth_subject_role then
    raise exception
      'teacher grant course enrollment creation requires teacher actor';
  end if;

  perform 1
  from app.auth_subjects
  where user_id = p_user_id
  for share;

  if not found then
    raise exception
      'teacher grant course enrollment creation requires existing target user';
  end if;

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

revoke all on function app.canonical_create_teacher_grant_course_enrollment(
  uuid,
  uuid,
  uuid,
  uuid,
  timestamptz
) from public;

comment on function app.canonical_create_teacher_grant_course_enrollment(
  uuid,
  uuid,
  uuid,
  uuid,
  timestamptz
) is
  'Isolated Phase 1 Direct Access Grant course writer. Creates teacher_manual_grant enrollments only for existing users and teacher-owned purchase-classified courses, idempotently returns existing enrollments without source rewrite, and materializes initial lesson access using teacher_manual_grant_initial_unlock provenance.';
