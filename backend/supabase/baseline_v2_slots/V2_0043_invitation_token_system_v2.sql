alter type app.course_enrollment_source add value if not exists 'invitation';
alter type app.membership_source add value if not exists 'invitation';

create type app.invitation_status as enum (
  'pending_delivery',
  'active',
  'redeemed',
  'expired',
  'revoked',
  'delivery_failed'
);

create type app.invitation_membership_duration_unit as enum (
  'days',
  'months'
);

create type app.invitation_course_grant_kind as enum (
  'purchased_equivalent_access'
);

alter table app.courses
  add constraint courses_required_enrollment_source_no_invitation_check
  check (
    required_enrollment_source is null
    or required_enrollment_source::text <> 'invitation'
  );

alter table app.memberships
  add constraint memberships_invitation_expires_at_check
  check (
    source::text <> 'invitation'
    or expires_at is not null
  );

comment on column app.course_enrollments.source is
  'Canonical access source: purchase for premium purchases, intro for introduction courses, invitation for Invitation Token System v2 selected-course grants.';

comment on column app.courses.required_enrollment_source is
  'Canonical protected course enrollment source: purchase for premium courses, intro for introduction courses, null before classification. Invitation is provenance only and must not classify courses.';

comment on column app.memberships.source is
  'Canonical membership source: purchase, coupon, referral, or invitation. Invitation source is non-purchase Invitation Token System v2 provenance.';

create table app.invitations (
  id uuid not null default gen_random_uuid(),
  token_hash text not null,
  issuing_teacher_id uuid not null,
  recipient_email_normalized text not null,
  status app.invitation_status not null default 'active'::app.invitation_status,
  membership_grant_enabled boolean not null default false,
  membership_duration_unit app.invitation_membership_duration_unit,
  membership_duration_value integer,
  token_expires_at timestamptz not null,
  redeemed_by_user_id uuid,
  redeemed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint invitations_pkey primary key (id),

  constraint invitations_token_hash_key unique (token_hash),

  constraint invitations_issuing_teacher_id_fkey
    foreign key (issuing_teacher_id)
    references app.auth_subjects (user_id),

  constraint invitations_redeemed_by_user_id_fkey
    foreign key (redeemed_by_user_id)
    references app.auth_subjects (user_id),

  constraint invitations_token_hash_not_blank_check
    check (btrim(token_hash) <> ''),

  constraint invitations_recipient_email_normalized_check
    check (
      recipient_email_normalized = lower(btrim(recipient_email_normalized))
      and btrim(recipient_email_normalized) <> ''
      and position('@' in recipient_email_normalized) > 1
      and position(' ' in recipient_email_normalized) = 0
    ),

  constraint invitations_membership_duration_check
    check (
      (
        membership_grant_enabled = false
        and membership_duration_unit is null
        and membership_duration_value is null
      )
      or
      (
        membership_grant_enabled = true
        and membership_duration_unit is not null
        and membership_duration_value is not null
        and membership_duration_value > 0
      )
    ),

  constraint invitations_token_expires_after_created_check
    check (token_expires_at > created_at),

  constraint invitations_redeemed_state_check
    check (
      (
        status::text = 'redeemed'
        and redeemed_by_user_id is not null
        and redeemed_at is not null
      )
      or
      (
        status::text <> 'redeemed'
        and redeemed_by_user_id is null
        and redeemed_at is null
      )
    )
);

create index invitations_issuing_teacher_listing_idx
  on app.invitations (issuing_teacher_id, status, created_at desc);

create index invitations_recipient_email_status_idx
  on app.invitations (recipient_email_normalized, status);

create index invitations_active_expiry_idx
  on app.invitations (status, token_expires_at);

create index invitations_redeemed_by_user_id_idx
  on app.invitations (redeemed_by_user_id)
  where redeemed_by_user_id is not null;

comment on table app.invitations is
  'Canonical Invitation Token System v2 invitation identity, lifecycle, token-hash authority, recipient binding, teacher authority, and redemption marker.';

comment on column app.invitations.token_hash is
  'Unique token/code hash. Plaintext invitation tokens are transport credentials only and must not be stored as authority.';

comment on column app.invitations.issuing_teacher_id is
  'Authenticated teacher subject that issued the invitation. Selected-course grants must belong to this teacher.';

comment on column app.invitations.recipient_email_normalized is
  'Lowercase trimmed recipient email binding used for backend-authoritative redemption validation.';

comment on column app.invitations.membership_grant_enabled is
  'When true, this invitation carries a time-limited membership grant using the duration fields.';

create table app.invitation_course_grants (
  invitation_id uuid not null,
  course_id uuid not null,
  grant_kind app.invitation_course_grant_kind not null
    default 'purchased_equivalent_access'::app.invitation_course_grant_kind,
  created_at timestamptz not null default now(),

  constraint invitation_course_grants_pkey primary key (invitation_id, course_id),

  constraint invitation_course_grants_invitation_id_fkey
    foreign key (invitation_id)
    references app.invitations (id)
    on delete cascade,

  constraint invitation_course_grants_course_id_fkey
    foreign key (course_id)
    references app.courses (id)
    on delete cascade
);

create index invitation_course_grants_course_id_idx
  on app.invitation_course_grants (course_id);

comment on table app.invitation_course_grants is
  'Canonical Invitation Token System v2 selected-course grant intent. Grants are purchased-equivalent learner access only and never course authorship ownership.';

comment on column app.invitation_course_grants.grant_kind is
  'Fixed Invitation Token System v2 course grant kind: permanent purchased-equivalent learner access.';

create or replace function app.enforce_invitation_course_grant_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_issuing_teacher_id uuid;
  v_invitation_status text;
  v_course_teacher_id uuid;
  v_required_enrollment_source text;
begin
  if tg_op = 'UPDATE'
     and (
       new.invitation_id is distinct from old.invitation_id
       or new.course_id is distinct from old.course_id
     ) then
    raise exception
      'invitation course grant identity is immutable';
  end if;

  select
    i.issuing_teacher_id,
    i.status::text
  into
    v_issuing_teacher_id,
    v_invitation_status
  from app.invitations as i
  where i.id = new.invitation_id;

  if not found then
    raise exception
      'invitation % does not exist',
      new.invitation_id;
  end if;

  if v_invitation_status not in ('pending_delivery', 'active') then
    raise exception
      'invitation course grants may be changed only before redemption';
  end if;

  select
    c.teacher_id,
    c.required_enrollment_source::text
  into
    v_course_teacher_id,
    v_required_enrollment_source
  from app.courses as c
  where c.id = new.course_id;

  if not found then
    raise exception
      'course % does not exist',
      new.course_id;
  end if;

  if v_course_teacher_id is distinct from v_issuing_teacher_id then
    raise exception
      'invitation course grants must belong to the issuing teacher';
  end if;

  if v_required_enrollment_source is distinct from 'purchase' then
    raise exception
      'invitation course grants require purchase-classified courses';
  end if;

  return new;
end;
$$;

create trigger invitation_course_grants_contract
before insert or update on app.invitation_course_grants
for each row
execute function app.enforce_invitation_course_grant_contract();

create or replace function app.enforce_invitation_entitlement_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_invitation_id uuid;
  v_membership_grant_enabled boolean;
  v_has_course_grant boolean;
begin
  if tg_table_name = 'invitations' then
    if tg_op = 'DELETE' then
      v_invitation_id := old.id;
    else
      v_invitation_id := new.id;
    end if;
  elsif tg_op = 'DELETE' then
    v_invitation_id := old.invitation_id;
  else
    v_invitation_id := new.invitation_id;
  end if;

  select i.membership_grant_enabled
  into v_membership_grant_enabled
  from app.invitations as i
  where i.id = v_invitation_id;

  if not found then
    if tg_op = 'DELETE' then
      return old;
    end if;

    return new;
  end if;

  select exists (
    select 1
    from app.invitation_course_grants as icg
    where icg.invitation_id = v_invitation_id
  ) into v_has_course_grant;

  if v_membership_grant_enabled = false and v_has_course_grant = false then
    raise exception
      'invitation must contain at least one entitlement';
  end if;

  if tg_op = 'DELETE' then
    return old;
  end if;

  return new;
end;
$$;

create constraint trigger invitations_entitlement_contract
after insert or update of membership_grant_enabled, membership_duration_unit, membership_duration_value
on app.invitations
deferrable initially deferred
for each row
execute function app.enforce_invitation_entitlement_contract();

create constraint trigger invitation_course_grants_entitlement_contract
after insert or update or delete on app.invitation_course_grants
deferrable initially deferred
for each row
execute function app.enforce_invitation_entitlement_contract();

create or replace function app.set_invitation_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger invitations_updated_at
before update on app.invitations
for each row
execute function app.set_invitation_updated_at();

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
  'Schema helper for future Invitation Token System v2 atomic redemption. Creates or observes invitation-sourced selected-course learner access without creating purchase truth.';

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
  'Schema helper for future Invitation Token System v2 atomic redemption. Creates or observes invitation-sourced time-limited membership without creating purchase, coupon, referral, or legacy invite truth.';

comment on schema app is
  'App-owned canonical schema. Invitation Token System v2 full redemption must be implemented later as one backend-owned transaction or canonical database function that locks app.invitations, calls invitation entitlement helpers, and commits redeemed marker plus entitlements atomically.';
