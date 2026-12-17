do $$
begin
  if not exists (
    select 1
    from pg_type t
    join pg_namespace n
      on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'invitation_delivery_state'
  ) then
    create type app.invitation_delivery_state as enum (
      'deliverable',
      'undeliverable'
    );
  end if;
end;
$$;

alter table app.invitations
  add column if not exists delivery_state app.invitation_delivery_state
    not null default 'deliverable'::app.invitation_delivery_state,
  add column if not exists delivery_state_reason text,
  add column if not exists delivery_state_updated_at timestamptz
    not null default now();

alter table app.invitations
  drop constraint if exists invitations_delivery_state_reason_check;

alter table app.invitations
  add constraint invitations_delivery_state_reason_check
  check (
    delivery_state::text = 'deliverable'
    or (
      delivery_state::text = 'undeliverable'
      and delivery_state_reason is not null
      and btrim(delivery_state_reason) <> ''
    )
  );

update app.invitations
   set delivery_state = 'undeliverable'::app.invitation_delivery_state,
       delivery_state_reason = 'legacy_delivery_failed_status',
       delivery_state_updated_at = clock_timestamp()
 where status::text = 'delivery_failed'
   and delivery_state::text <> 'undeliverable';

create index if not exists invitations_business_active_idx
  on app.invitations (
    recipient_email_normalized,
    token_expires_at,
    created_at desc
  )
  where status = 'active'::app.invitation_status
    and delivery_state = 'deliverable'::app.invitation_delivery_state
    and redeemed_by_user_id is null
    and redeemed_at is null;

create index if not exists invitations_delivery_state_status_idx
  on app.invitations (delivery_state, status, token_expires_at);

comment on column app.invitations.delivery_state is
  'Operational Invitation v2 deliverability state. Only deliverable active unexpired unredeemed invitations may participate in active business logic.';

comment on column app.invitations.delivery_state_reason is
  'Reason for the current invitation delivery_state, such as email_delivery_succeeded, email_delivery_failed, or plaintext_token_not_persisted.';

comment on column app.invitations.delivery_state_updated_at is
  'Timestamp when invitation delivery_state was last changed.';

create table if not exists app.invitation_lifecycle_events (
  id uuid not null default gen_random_uuid(),
  invitation_id uuid not null,
  event_type text not null,
  previous_status text,
  next_status text,
  previous_delivery_state app.invitation_delivery_state,
  next_delivery_state app.invitation_delivery_state not null,
  reason text not null,
  actor_kind text not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint invitation_lifecycle_events_pkey
    primary key (id),

  constraint invitation_lifecycle_events_invitation_id_fkey
    foreign key (invitation_id)
    references app.invitations (id)
    on delete cascade,

  constraint invitation_lifecycle_events_event_type_check
    check (btrim(event_type) <> ''),

  constraint invitation_lifecycle_events_reason_check
    check (btrim(reason) <> ''),

  constraint invitation_lifecycle_events_actor_kind_check
    check (actor_kind in ('service', 'operator', 'system')),

  constraint invitation_lifecycle_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index if not exists invitation_lifecycle_events_invitation_created_idx
  on app.invitation_lifecycle_events (invitation_id, created_at desc, id);

create index if not exists invitation_lifecycle_events_event_type_idx
  on app.invitation_lifecycle_events (event_type, created_at desc, id);

create or replace function app.prevent_invitation_lifecycle_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'invitation_lifecycle_events rows are append-only';
end;
$$;

drop trigger if exists invitation_lifecycle_events_append_only
  on app.invitation_lifecycle_events;

create trigger invitation_lifecycle_events_append_only
before update or delete
on app.invitation_lifecycle_events
for each row
execute function app.prevent_invitation_lifecycle_event_mutation();

alter table app.invitation_lifecycle_events
  enable row level security;

revoke all on table app.invitation_lifecycle_events
  from public, anon, authenticated;

grant select, insert
  on table app.invitation_lifecycle_events
  to service_role;

revoke all on function app.prevent_invitation_lifecycle_event_mutation()
  from public;

comment on table app.invitation_lifecycle_events is
  'Append-only Invitation v2 lifecycle and deliverability evidence. It is audit evidence only; app.invitations remains invitation authority.';

comment on column app.invitation_lifecycle_events.invitation_id is
  'Invitation row whose lifecycle or deliverability changed.';

comment on column app.invitation_lifecycle_events.event_type is
  'Stable lifecycle event name, such as invitation_created, invitation_delivery_succeeded, invitation_delivery_failed, or operator_invitation_marked_undeliverable.';

comment on column app.invitation_lifecycle_events.reason is
  'Reason for the lifecycle or deliverability transition. This is audit evidence and not entitlement authority.';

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

  return v_enrollment_row;
end;
$$;

revoke all on function app.canonical_create_invitation_course_enrollment(
  uuid,
  uuid,
  uuid,
  uuid,
  timestamptz
) from public;

comment on function app.canonical_create_invitation_course_enrollment(
  uuid,
  uuid,
  uuid,
  uuid,
  timestamptz
) is
  'Schema helper for Invitation Token System v2 atomic redemption. Creates or observes invitation-sourced selected-course learner access only from active deliverable invitations.';

create or replace function app.canonical_create_invitation_membership(
  p_membership_id uuid,
  p_invitation_id uuid,
  p_user_id uuid,
  p_effective_at timestamptz default clock_timestamp()
)
returns app.memberships
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_invitation app.invitations%rowtype;
  v_membership app.memberships%rowtype;
  v_expires_at timestamptz;
begin
  if p_membership_id is null then
    raise exception
      'invitation membership creation requires explicit membership id';
  end if;

  if p_invitation_id is null then
    raise exception
      'invitation membership creation requires invitation id';
  end if;

  if p_user_id is null then
    raise exception
      'invitation membership creation requires user id';
  end if;

  if p_effective_at is null then
    raise exception
      'invitation membership creation requires effective_at';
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

  if v_invitation.membership_grant_enabled = false then
    raise exception
      'invitation does not grant membership';
  end if;

  if v_invitation.membership_duration_unit::text = 'days' then
    v_expires_at := p_effective_at + make_interval(days => v_invitation.membership_duration_value);
  elsif v_invitation.membership_duration_unit::text = 'months' then
    v_expires_at := p_effective_at + make_interval(months => v_invitation.membership_duration_value);
  else
    raise exception
      'invitation membership duration unit is invalid';
  end if;

  if v_expires_at <= p_effective_at then
    raise exception
      'invitation membership expiry must be after effective time';
  end if;

  select *
  into v_membership
  from app.memberships
  where user_id = p_user_id
  for update;

  if found then
    if v_invitation.status::text = 'redeemed'
       and v_invitation.redeemed_by_user_id = p_user_id
       and v_membership.source::text = 'invitation' then
      return v_membership;
    end if;

    raise exception
      'existing membership blocks invitation membership grant';
  end if;

  if v_invitation.status::text <> 'active' then
    raise exception
      'invitation membership creation requires active invitation';
  end if;

  if v_invitation.delivery_state::text <> 'deliverable' then
    raise exception
      'invitation membership creation requires deliverable invitation';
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
    created_at,
    updated_at
  )
  values (
    p_membership_id,
    p_user_id,
    'active'::app.membership_status,
    'invitation'::app.membership_source,
    p_effective_at,
    v_expires_at,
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

revoke all on function app.canonical_create_invitation_membership(
  uuid,
  uuid,
  uuid,
  timestamptz
) from public;

comment on function app.canonical_create_invitation_membership(
  uuid,
  uuid,
  uuid,
  timestamptz
) is
  'Schema helper for Invitation Token System v2 atomic redemption. Creates or observes invitation-sourced time-limited membership only from active deliverable invitations.';
