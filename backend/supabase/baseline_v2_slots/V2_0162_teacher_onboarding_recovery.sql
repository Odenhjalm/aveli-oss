-- The public operator identity is an authorization label, not a user account.

create table app.teacher_membership_recovery_evidence (
  evidence_id uuid primary key,
  teacher_id uuid not null references app.auth_subjects(user_id),
  user_id uuid not null references app.auth_subjects(user_id),
  membership_id uuid not null,
  expected_updated_at timestamptz not null,
  provider text not null check (provider = 'stripe'),
  provider_customer_id text not null check (btrim(provider_customer_id) <> ''),
  provider_subscription_id text not null check (btrim(provider_subscription_id) <> ''),
  verified_by text not null check (btrim(verified_by) <> ''),
  verification_reference text not null check (btrim(verification_reference) <> ''),
  verified_at timestamptz not null,
  valid_until timestamptz not null,
  observation jsonb not null,
  created_at timestamptz not null default clock_timestamp(),
  check (valid_until = verified_at + interval '15 minutes')
);

create table app.teacher_membership_recovery_audit (
  request_id uuid primary key,
  evidence_id uuid not null unique references app.teacher_membership_recovery_evidence(evidence_id),
  teacher_id uuid not null references app.auth_subjects(user_id),
  user_id uuid not null references app.auth_subjects(user_id),
  membership_id uuid not null,
  reason text not null check (btrim(reason) <> ''),
  retired_provider text not null check (retired_provider = 'stripe'),
  retired_provider_subscription_id text not null,
  retired_provider_subscription_ids text[] not null,
  membership_before jsonb not null,
  result jsonb not null,
  created_at timestamptz not null default clock_timestamp()
);
create index teacher_membership_recovery_retired_subscription_idx
  on app.teacher_membership_recovery_audit(user_id, retired_provider_subscription_id);

alter table app.teacher_membership_recovery_evidence enable row level security;
alter table app.teacher_membership_recovery_audit enable row level security;
revoke all on app.teacher_membership_recovery_evidence,
  app.teacher_membership_recovery_audit from public, anon, authenticated, service_role;
grant select on app.teacher_membership_recovery_evidence,
  app.teacher_membership_recovery_audit to service_role;

create function app.prevent_teacher_membership_recovery_evidence_mutation()
returns trigger language plpgsql set search_path = pg_catalog, app as $$
begin
  raise exception 'teacher_membership_recovery_evidence_is_append_only';
end;
$$;
revoke all on function app.prevent_teacher_membership_recovery_evidence_mutation() from public;
create trigger teacher_membership_recovery_evidence_append_only
  before update or delete on app.teacher_membership_recovery_evidence
  for each row execute function app.prevent_teacher_membership_recovery_evidence_mutation();
create trigger teacher_membership_recovery_audit_append_only
  before update or delete on app.teacher_membership_recovery_audit
  for each row execute function app.prevent_teacher_membership_recovery_evidence_mutation();

create function app.canonical_record_teacher_membership_recovery_evidence(
  p_evidence_id uuid, p_teacher_id uuid, p_user_id uuid, p_membership_id uuid,
  p_expected_updated_at timestamptz, p_verified_by text,
  p_verification_reference text, p_verified_at timestamptz, p_observation jsonb
)
returns uuid language plpgsql set search_path = pg_catalog, app as $$
declare
  v_member app.memberships%rowtype;
  v_now timestamptz := clock_timestamp();
  v_customer text;
  v_subscription text;
begin
  if p_evidence_id is null or p_teacher_id is null or p_user_id is null
     or p_membership_id is null or p_expected_updated_at is null
     or nullif(btrim(p_verified_by), '') is null
     or nullif(btrim(p_verification_reference), '') is null then
    raise exception 'teacher_membership_recovery_invalid_request';
  end if;
  if p_verified_at is null or p_verified_at > v_now
     or p_verified_at + interval '15 minutes' <= v_now then
    raise exception 'teacher_membership_recovery_evidence_stale';
  end if;
  if jsonb_typeof(p_observation) is distinct from 'object'
     or p_observation->>'provider' is distinct from 'stripe'
     or p_observation->>'mode' is distinct from 'live'
     or p_observation->'subscriptions_complete' is distinct from 'true'::jsonb
     or p_observation->'invoices_complete' is distinct from 'true'::jsonb
     or p_observation->'checkouts_complete' is distinct from 'true'::jsonb
     or jsonb_typeof(p_observation->'subscriptions') is distinct from 'array'
     or p_observation->'unsettled_invoice_ids' is distinct from '[]'::jsonb
     or p_observation->'pending_checkout_ids' is distinct from '[]'::jsonb
     or (p_observation - array['provider','mode','customer_id','subscriptions_complete',
         'invoices_complete','checkouts_complete','subscriptions',
         'unsettled_invoice_ids','pending_checkout_ids']) <> '{}'::jsonb then
    raise exception 'teacher_membership_recovery_provider_unverified';
  end if;
  if exists (
    select 1 from jsonb_array_elements(p_observation->'subscriptions') s
    where jsonb_typeof(s) is distinct from 'object'
       or nullif(btrim(s->>'id'), '') is null
       or coalesce(s->>'status', '') not in ('canceled','incomplete_expired')
       or (s - array['id','status']) <> '{}'::jsonb
  ) then
    raise exception 'teacher_membership_recovery_provider_not_ended';
  end if;
  select * into v_member from app.memberships where user_id = p_user_id;
  if not found or v_member.membership_id <> p_membership_id
     or v_member.updated_at is distinct from p_expected_updated_at then
    raise exception 'teacher_membership_recovery_membership_changed';
  end if;
  v_customer := v_member.provider_customer_id;
  v_subscription := v_member.provider_subscription_id;
  if v_member.provider is distinct from 'stripe'
     or v_member.source::text <> 'purchase' or v_member.status::text <> 'expired'
     or v_member.expires_at is null or v_member.expires_at > v_now
     or nullif(btrim(v_customer), '') is null
     or nullif(btrim(v_subscription), '') is null
     or p_observation->>'customer_id' is distinct from v_customer
     or not exists (
       select 1 from jsonb_array_elements(p_observation->'subscriptions') s
       where s->>'id' = v_subscription
     ) then
    raise exception 'teacher_membership_recovery_provider_unverified';
  end if;
  insert into app.teacher_membership_recovery_evidence (
    evidence_id, teacher_id, user_id, membership_id, expected_updated_at,
    provider, provider_customer_id, provider_subscription_id, verified_by,
    verification_reference, verified_at, valid_until, observation
  ) values (
    p_evidence_id, p_teacher_id, p_user_id, p_membership_id, p_expected_updated_at,
    'stripe', v_customer, v_subscription, btrim(p_verified_by),
    btrim(p_verification_reference), p_verified_at,
    p_verified_at + interval '15 minutes', p_observation
  );
  return p_evidence_id;
end;
$$;
revoke all on function app.canonical_record_teacher_membership_recovery_evidence(
  uuid,uuid,uuid,uuid,timestamptz,text,text,timestamptz,jsonb
) from public, anon, authenticated, service_role;

create function app.canonical_recover_teacher_grant_membership(
  p_request_id uuid, p_teacher_id uuid, p_user_id uuid, p_evidence_id uuid, p_reason text
)
returns jsonb language plpgsql security definer
set search_path = pg_catalog, app set timezone = 'UTC' as $$
declare
  v_member app.memberships%rowtype;
  v_evidence app.teacher_membership_recovery_evidence%rowtype;
  v_audit app.teacher_membership_recovery_audit%rowtype;
  v_now timestamptz;
  v_result jsonb;
  v_reason text := btrim(p_reason);
begin
  if p_request_id is null or p_teacher_id is null or p_user_id is null
     or nullif(v_reason, '') is null then
    raise exception 'teacher_membership_recovery_invalid_request';
  end if;
  if p_evidence_id is null then
    raise exception 'teacher_membership_recovery_provider_unverified';
  end if;
  perform 1 from app.auth_subjects where user_id in (p_teacher_id, p_user_id)
    order by user_id for no key update;
  if not exists (select 1 from app.auth_subjects where user_id = p_teacher_id
      and role::text = 'teacher' and deletion_state::text = 'active')
     or not exists (select 1 from app.auth_subjects where user_id = p_user_id
      and deletion_state::text = 'active') then
    raise exception 'teacher_membership_recovery_invalid_actor';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('teacher_membership_recovery:' || p_request_id::text, 0));
  select * into v_audit from app.teacher_membership_recovery_audit where request_id = p_request_id;
  if found then
    if v_audit.teacher_id <> p_teacher_id or v_audit.user_id <> p_user_id
       or v_audit.evidence_id <> p_evidence_id or v_audit.reason <> v_reason then
      raise exception 'teacher_membership_recovery_request_conflict';
    end if;
    return v_audit.result;
  end if;
  select * into v_evidence from app.teacher_membership_recovery_evidence where evidence_id = p_evidence_id;
  if not found or v_evidence.teacher_id <> p_teacher_id or v_evidence.user_id <> p_user_id then
    raise exception 'teacher_membership_recovery_provider_unverified';
  end if;
  select * into v_member from app.memberships where user_id = p_user_id for update;
  v_now := clock_timestamp();
  if not found or v_member.membership_id <> v_evidence.membership_id
     or v_member.updated_at is distinct from v_evidence.expected_updated_at
     or v_member.provider is distinct from v_evidence.provider
     or v_member.provider_customer_id is distinct from v_evidence.provider_customer_id
     or v_member.provider_subscription_id is distinct from v_evidence.provider_subscription_id
     or v_member.source::text <> 'purchase' or v_member.status::text <> 'expired'
     or v_member.expires_at is null or v_member.expires_at > v_now then
    raise exception 'teacher_membership_recovery_membership_changed';
  end if;
  if v_evidence.valid_until <= v_now then
    raise exception 'teacher_membership_recovery_evidence_stale';
  end if;
  if exists (select 1 from app.teacher_membership_recovery_audit where evidence_id = p_evidence_id) then
    raise exception 'teacher_membership_recovery_evidence_used';
  end if;
  if exists (
    select 1 from app.checkout_attempts c where c.user_id = p_user_id and c.provider = 'stripe'
      and (c.state::text in ('creating','creation_unknown')
        or (c.state::text in ('open','settlement_pending','operator_review')
          and greatest(c.created_at,c.updated_at) >= v_evidence.verified_at))
  ) then
    raise exception 'teacher_membership_recovery_checkout_changed';
  end if;
  if exists (select 1 from app.orders o where o.user_id=p_user_id
      and o.order_type::text='subscription' and o.course_id is null
      and o.bundle_id is null and o.special_offer_id is null
      and (o.provider is null or o.provider='stripe')
      and o.metadata->>'membership_flow' is distinct from 'special_offer_acquisition'
      and o.status::text in ('pending','requires_action','processing')
      and (greatest(o.created_at,o.updated_at)>=v_evidence.verified_at
        or (o.status::text='pending' and o.stripe_checkout_id is null))) then
    raise exception 'teacher_membership_recovery_checkout_changed';
  end if;
  v_result := jsonb_build_object(
    'status', 'recovered', 'request_id', p_request_id, 'evidence_id', p_evidence_id,
    'user_id', p_user_id, 'membership_id', v_member.membership_id,
    'source', 'teacher_manual_grant', 'effective_at', v_now,
    'expires_at', v_now + interval '12 months', 'duration_months', 12
  );
  insert into app.teacher_membership_recovery_audit (
    request_id,evidence_id,teacher_id,user_id,membership_id,reason,
    retired_provider,retired_provider_subscription_id,retired_provider_subscription_ids,membership_before,result
  ) values (
    p_request_id,p_evidence_id,p_teacher_id,p_user_id,v_member.membership_id,v_reason,
    'stripe',v_member.provider_subscription_id,
    array(select s->>'id' from jsonb_array_elements(v_evidence.observation->'subscriptions') s),
    to_jsonb(v_member),v_result
  );
  update app.memberships set status = 'active', source = 'teacher_manual_grant',
    effective_at = v_now, expires_at = v_now + interval '12 months',
    canceled_at = null, ended_at = null, provider = null,
    provider_customer_id = null, provider_subscription_id = null, updated_at = v_now
    where membership_id = v_member.membership_id;
  return v_result;
end;
$$;
revoke all on function app.canonical_recover_teacher_grant_membership(uuid,uuid,uuid,uuid,text)
  from public, anon, authenticated;
grant execute on function app.canonical_recover_teacher_grant_membership(uuid,uuid,uuid,uuid,text)
  to service_role;

create function app.guard_teacher_membership_provider_transition()
returns trigger language plpgsql security definer set search_path = pg_catalog, app as $$
declare
  v_reason text;
begin
  if new.source::text <> 'purchase' or new.provider is distinct from 'stripe' then
    return new;
  end if;
  if exists (select 1 from app.teacher_membership_recovery_audit a
      where a.user_id = old.user_id
        and new.provider_subscription_id = any(a.retired_provider_subscription_ids)) then
    v_reason := 'retired_provider_subscription';
  elsif old.status::text in ('active','canceled')
      and (old.expires_at > clock_timestamp()
        or (old.status::text = 'active' and old.expires_at is null))
      and (old.source::text in ('teacher_manual_grant','invitation')
        or (old.source::text in ('coupon','referral') and old.provider_subscription_id is null)) then
    v_reason := 'active_granted_membership';
  end if;
  if v_reason is not null then
    insert into app.billing_logs(user_id,step,info) values (
      old.user_id, 'membership_provider_transition_refused',
      jsonb_build_object('reason',v_reason,'membership_id',old.membership_id,
        'kept_source',old.source,'incoming_subscription_id',new.provider_subscription_id)
    );
    return old;
  end if;
  return new;
end;
$$;
revoke all on function app.guard_teacher_membership_provider_transition() from public;
create trigger memberships_teacher_recovery_provider_guard
  before update on app.memberships for each row
  execute function app.guard_teacher_membership_provider_transition();

create function app.guard_teacher_grant_checkout_attempt()
returns trigger language plpgsql security definer set search_path = pg_catalog, app as $$
begin
  if new.product_key <> 'ordinary_membership' then
    return new;
  end if;
  perform 1 from app.auth_subjects where user_id = new.user_id for no key update;
  if new.state::text in ('creating','open') and exists (
    select 1 from app.memberships m where m.user_id = new.user_id
      and m.status::text in ('active','canceled')
      and (m.expires_at > clock_timestamp() or (m.status::text = 'active' and m.expires_at is null))
      and (m.source::text in ('teacher_manual_grant','invitation')
        or (m.source::text in ('coupon','referral') and m.provider_subscription_id is null))
  ) then
    raise exception 'checkout_active_granted_membership';
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;
revoke all on function app.guard_teacher_grant_checkout_attempt() from public;
create trigger checkout_attempts_teacher_grant_guard
  before insert or update on app.checkout_attempts for each row
  execute function app.guard_teacher_grant_checkout_attempt();

create function app.guard_teacher_grant_checkout_order()
returns trigger language plpgsql security definer
set search_path = pg_catalog, app as $$
declare
  v_start boolean;
begin
  if new.order_type::text <> 'subscription'
     or new.course_id is not null or new.bundle_id is not null
     or new.special_offer_id is not null
     or new.metadata->>'membership_flow' = 'special_offer_acquisition'
     or (new.provider is not null and new.provider <> 'stripe') then
    return new;
  end if;
  perform 1 from app.auth_subjects where user_id = new.user_id for no key update;
  v_start := new.status::text = 'pending' and
    (tg_op = 'INSERT' or old.status::text is distinct from 'pending');
  if v_start and exists (
    select 1 from app.memberships m where m.user_id = new.user_id
      and m.status::text in ('active','canceled')
      and (m.expires_at > clock_timestamp()
        or (m.status::text = 'active' and m.expires_at is null))
      and (m.source::text in ('teacher_manual_grant','invitation')
        or (m.source::text in ('coupon','referral')
          and m.provider_subscription_id is null))
  ) then
    raise exception 'checkout_active_granted_membership';
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;
revoke all on function app.guard_teacher_grant_checkout_order() from public;
create trigger orders_teacher_grant_guard
  before insert or update on app.orders for each row
  execute function app.guard_teacher_grant_checkout_order();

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

  perform 1
  from app.auth_subjects
  where user_id in (p_teacher_user_id, p_user_id)
  order by user_id
  for no key update;

  select role
  into v_teacher_role
  from app.auth_subjects
  where user_id = p_teacher_user_id;

  if not found or v_teacher_role <> 'teacher'::app.auth_subject_role then
    raise exception
      'teacher grant membership creation requires teacher actor';
  end if;

  perform 1
  from app.auth_subjects
  where user_id = p_user_id;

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

  perform 1
  from app.auth_subjects
  where user_id in (p_teacher_user_id, p_user_id)
  order by user_id
  for no key update;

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

create table app.teacher_student_import_batches (
  batch_id uuid primary key,
  teacher_id uuid not null references app.auth_subjects(user_id),
  intro_course_id uuid not null references app.courses(id),
  approved_by text not null check (approved_by = 'person:owner'),
  reason text not null check (length(btrim(reason)) between 1 and 2000),
  approved_intent jsonb not null check (jsonb_typeof(approved_intent) = 'object'),
  approved_at timestamptz not null default clock_timestamp()
);

create table app.teacher_student_import_recipients (
  recipient_id uuid primary key,
  batch_id uuid not null references app.teacher_student_import_batches(batch_id),
  email_normalized text not null check (
    email_normalized = lower(btrim(email_normalized))
    and position('@' in email_normalized) > 1
    and position(' ' in email_normalized) = 0
  ),
  premium_course_ids uuid[] not null default '{}',
  allow_concurrent_intro boolean not null default false,
  send_welcome_email boolean not null,
  invitation_id uuid unique references app.invitations(id),
  applied_user_id uuid references app.auth_subjects(user_id),
  applied_at timestamptz,
  applied_result jsonb,
  created_at timestamptz not null default clock_timestamp(),
  unique(batch_id, email_normalized),
  check ((applied_user_id is null and applied_at is null and applied_result is null)
    or (applied_user_id is not null and applied_at is not null and applied_result is not null))
);

create table app.teacher_student_import_dispatches (
  recipient_id uuid primary key references app.teacher_student_import_recipients(recipient_id),
  attempt_id uuid not null unique,
  state text not null check (state in ('prepared','sending','accepted','delivered','failed','review','retry_ready')),
  invitation_id uuid references app.invitations(id),
  provider_message_id text,
  failure_code text,
  created_at timestamptz not null default clock_timestamp(),
  updated_at timestamptz not null default clock_timestamp()
);

create table app.teacher_student_import_audience_refreshes (
  recipient_id uuid primary key references app.teacher_student_import_recipients(recipient_id),
  teacher_id uuid not null references app.auth_subjects(user_id),
  completed_at timestamptz,
  attempts integer not null default 0 check (attempts >= 0),
  last_error_code text,
  created_at timestamptz not null default clock_timestamp()
);

create table app.teacher_student_import_dispatch_events (
  event_id uuid primary key,
  recipient_id uuid not null references app.teacher_student_import_recipients(recipient_id),
  attempt_id uuid not null,
  outcome text not null check(outcome in ('accepted','delivered','bounced','not_sent')),
  provider_message_id text,
  operator_identity text not null check(operator_identity='person:owner'),
  evidence jsonb not null check(jsonb_typeof(evidence)='object'),
  recorded_at timestamptz not null default clock_timestamp()
);
alter table app.teacher_student_import_dispatch_events enable row level security;
revoke all on app.teacher_student_import_dispatch_events from public,anon,authenticated,service_role;
create trigger teacher_student_import_dispatch_events_append_only
before update or delete on app.teacher_student_import_dispatch_events
for each row execute function app.prevent_invitation_lifecycle_event_mutation();

alter table app.teacher_student_import_batches enable row level security;
alter table app.teacher_student_import_recipients enable row level security;
alter table app.teacher_student_import_dispatches enable row level security;
alter table app.teacher_student_import_audience_refreshes enable row level security;
revoke all on app.teacher_student_import_batches,
  app.teacher_student_import_recipients, app.teacher_student_import_dispatches,
  app.teacher_student_import_audience_refreshes from public, anon, authenticated, service_role;

create function app.guard_teacher_student_import_intent()
returns trigger language plpgsql set search_path = pg_catalog, app as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher import intent is immutable';
  end if;
  if tg_table_name = 'teacher_student_import_batches' then
    raise exception 'teacher import approval is immutable';
  end if;
  if new.recipient_id is distinct from old.recipient_id
    or new.batch_id is distinct from old.batch_id
    or new.email_normalized is distinct from old.email_normalized
    or new.premium_course_ids is distinct from old.premium_course_ids
    or new.allow_concurrent_intro is distinct from old.allow_concurrent_intro
    or new.send_welcome_email is distinct from old.send_welcome_email
    or (old.applied_at is not null and (
      new.applied_at is distinct from old.applied_at
      or new.applied_user_id is distinct from old.applied_user_id
      or new.applied_result is distinct from old.applied_result)) then
    raise exception 'teacher import recipient intent and applied result are immutable';
  end if;
  return new;
end;
$$;
create trigger teacher_student_import_batches_immutable
before update or delete on app.teacher_student_import_batches
for each row execute function app.guard_teacher_student_import_intent();
create trigger teacher_student_import_recipients_immutable
before update or delete on app.teacher_student_import_recipients
for each row execute function app.guard_teacher_student_import_intent();

create function app.canonical_approve_teacher_student_import(
  p_batch_id uuid, p_teacher_id uuid, p_intro_course_id uuid,
  p_recipients jsonb, p_approved_by text, p_reason text
) returns uuid language plpgsql security definer
set search_path = pg_catalog, app as $$
declare
  v_intent jsonb;
  v_existing app.teacher_student_import_batches%rowtype;
  v_recipient jsonb;
  v_courses uuid[];
begin
  if p_batch_id is null or p_teacher_id is null or p_intro_course_id is null
    or p_approved_by is distinct from 'person:owner'
    or p_reason is null or length(btrim(p_reason)) not between 1 and 2000
    or jsonb_typeof(p_recipients) is distinct from 'array'
    or jsonb_array_length(p_recipients) not between 1 and 2000 then
    raise exception 'TEACHER_IMPORT_INVALID_INTENT';
  end if;
  v_intent := jsonb_build_object('teacher_id',p_teacher_id,
    'intro_course_id',p_intro_course_id,'recipients',p_recipients,
    'approved_by',p_approved_by,'reason',p_reason,'membership_months',12);
  perform pg_advisory_xact_lock(hashtextextended('teacher-import:' || p_batch_id::text, 0));
  select * into v_existing from app.teacher_student_import_batches where batch_id=p_batch_id;
  if found then
    if v_existing.approved_intent is distinct from v_intent then
      raise exception 'TEACHER_IMPORT_REQUEST_CONFLICT';
    end if;
    return p_batch_id;
  end if;
  if not exists (select 1 from app.auth_subjects where user_id=p_teacher_id
    and role::text='teacher' and deletion_state::text='active') then
    raise exception 'TEACHER_IMPORT_TEACHER_REQUIRED';
  end if;
  if not exists (select 1 from app.courses where id=p_intro_course_id
    and teacher_id=p_teacher_id and required_enrollment_source::text='intro') then
    raise exception 'TEACHER_IMPORT_OWNED_INTRO_REQUIRED';
  end if;
  insert into app.teacher_student_import_batches
    (batch_id,teacher_id,intro_course_id,approved_by,reason,approved_intent)
  values (p_batch_id,p_teacher_id,p_intro_course_id,p_approved_by,p_reason,v_intent);
  for v_recipient in select value from jsonb_array_elements(p_recipients) loop
    if jsonb_typeof(v_recipient) is distinct from 'object'
      or v_recipient->>'recipient_id' is null
      or jsonb_typeof(v_recipient->'premium_course_ids') is distinct from 'array'
      or jsonb_typeof(v_recipient->'send_welcome_email') is distinct from 'boolean'
      or jsonb_typeof(v_recipient->'allow_concurrent_intro') is distinct from 'boolean' then
      raise exception 'TEACHER_IMPORT_INVALID_RECIPIENT';
    end if;
    select coalesce(array_agg(value::uuid order by value), '{}') into v_courses
      from jsonb_array_elements_text(v_recipient->'premium_course_ids');
    if cardinality(v_courses) <> (select count(distinct id) from unnest(v_courses) id)
      or cardinality(v_courses) <> (select count(*) from app.courses where id=any(v_courses)
        and teacher_id=p_teacher_id and required_enrollment_source::text='purchase') then
      raise exception 'TEACHER_IMPORT_OWNED_PREMIUM_REQUIRED';
    end if;
    insert into app.teacher_student_import_recipients
      (recipient_id,batch_id,email_normalized,premium_course_ids,allow_concurrent_intro,send_welcome_email)
    values ((v_recipient->>'recipient_id')::uuid,p_batch_id,
      v_recipient->>'email',v_courses,(v_recipient->>'allow_concurrent_intro')::boolean,
      (v_recipient->>'send_welcome_email')::boolean);
  end loop;
  return p_batch_id;
end;
$$;
revoke all on function app.canonical_approve_teacher_student_import(uuid,uuid,uuid,jsonb,text,text)
  from public, anon, authenticated, service_role;

create function app.teacher_student_import_intro_authorized(p_user_id uuid,p_course_id uuid)
returns boolean language sql stable security definer
set search_path = pg_catalog, app as $$
  select exists (
    select 1 from app.teacher_student_import_recipients r
    join app.teacher_student_import_batches b using(batch_id)
    join app.auth_subjects s on lower(btrim(s.email))=r.email_normalized
    join app.courses c on c.id=b.intro_course_id and c.teacher_id=b.teacher_id
    where r.recipient_id::text=current_setting('app.teacher_student_import_recipient_id',true)
      and s.user_id=p_user_id and s.deletion_state::text='active' and c.id=p_course_id
      and c.required_enrollment_source::text='intro'
      and r.allow_concurrent_intro and b.approved_by='person:owner'
      and (r.applied_user_id is null or r.applied_user_id=p_user_id)
  )
$$;
revoke all on function app.teacher_student_import_intro_authorized(uuid,uuid) from public;

create function app.canonical_create_teacher_grant_membership_months(
  p_membership_id uuid,p_teacher_id uuid,p_user_id uuid,p_months integer,
  p_effective_at timestamptz default clock_timestamp()
) returns app.memberships language plpgsql security definer
set search_path = pg_catalog, app set timezone = 'UTC' as $$
declare v_days integer;
begin
  if p_months is null or p_months not between 1 and 120 or p_effective_at is null then
    raise exception 'teacher grant requires explicit calendar months and effective time';
  end if;
  v_days := (p_effective_at + make_interval(months=>p_months))::date-p_effective_at::date;
  return app.canonical_create_teacher_grant_membership(
    p_membership_id,p_teacher_id,p_user_id,v_days,p_effective_at);
end;
$$;
revoke all on function app.canonical_create_teacher_grant_membership_months(uuid,uuid,uuid,integer,timestamptz)
  from public;

create function app.canonical_apply_teacher_student_import_recipient(
  p_recipient_id uuid,p_user_id uuid,p_invitation_id uuid default null,
  p_recovery_evidence_id uuid default null
) returns jsonb language plpgsql security definer
set search_path = pg_catalog, app set timezone = 'UTC' as $$
declare
  v_recipient app.teacher_student_import_recipients%rowtype;
  v_batch app.teacher_student_import_batches%rowtype;
  v_member app.memberships%rowtype;
  v_email text;
  v_now timestamptz;
  v_invitation app.invitations%rowtype;
  v_context text;
  v_enrollment app.course_enrollments%rowtype;
  v_course_id uuid;
  v_courses jsonb := '[]'::jsonb;
  v_result jsonb;
  v_membership_result text;
begin
  select b.* into v_batch from app.teacher_student_import_batches b
    join app.teacher_student_import_recipients r using(batch_id)
    where r.recipient_id=p_recipient_id;
  if not found then raise exception 'TEACHER_IMPORT_RECIPIENT_NOT_FOUND'; end if;
  if p_invitation_id is not null then
    select * into v_invitation from app.invitations where id=p_invitation_id for update;
    if not found then raise exception 'TEACHER_IMPORT_INVITATION_NOT_FOUND'; end if;
  end if;
  perform 1 from app.auth_subjects
    where user_id in (p_user_id,v_batch.teacher_id) order by user_id for no key update;
  perform pg_advisory_xact_lock(hashtextextended(
    'teacher_membership_recovery:' || p_recipient_id::text,0));
  select lower(btrim(email)) into v_email from app.auth_subjects
    where user_id=p_user_id and deletion_state::text='active';
  if not found then raise exception 'TEACHER_IMPORT_IDENTITY_REQUIRED'; end if;
  select * into v_recipient from app.teacher_student_import_recipients
    where recipient_id=p_recipient_id for update;
  if not found then raise exception 'TEACHER_IMPORT_RECIPIENT_NOT_FOUND'; end if;
  if v_email is distinct from v_recipient.email_normalized then
    raise exception 'TEACHER_IMPORT_EMAIL_MISMATCH';
  end if;
  if v_recipient.applied_user_id is not null then
    if v_recipient.applied_user_id <> p_user_id then
      raise exception 'TEACHER_IMPORT_IDENTITY_MISMATCH';
    end if;
    return v_recipient.applied_result;
  end if;
  if v_recipient.invitation_id is distinct from p_invitation_id then
    raise exception 'TEACHER_IMPORT_INVITATION_BOUND';
  end if;
  select * into strict v_batch from app.teacher_student_import_batches
    where batch_id=v_recipient.batch_id;
  if not exists (select 1 from app.auth_subjects where user_id=v_batch.teacher_id
    and role::text='teacher' and deletion_state::text='active')
    or not exists (select 1 from app.courses where id=v_batch.intro_course_id
      and teacher_id=v_batch.teacher_id and required_enrollment_source::text='intro') then
    raise exception 'TEACHER_IMPORT_OWNERSHIP_CHANGED';
  end if;
  select * into v_member from app.memberships where user_id=p_user_id for update;
  v_now := clock_timestamp();
  if p_invitation_id is not null and (
    v_invitation.issuing_teacher_id<>v_batch.teacher_id
    or v_invitation.recipient_email_normalized<>v_email
    or v_invitation.status::text<>'active'
    or v_invitation.delivery_state::text<>'deliverable'
    or v_invitation.token_expires_at<=v_now
    or v_invitation.redeemed_by_user_id is not null) then
    raise exception 'TEACHER_IMPORT_INVITATION_NOT_REDEEMABLE';
  end if;
  if found and ((v_member.status::text='active' and v_member.expires_at is null)
    or (v_member.status::text in ('active','canceled') and v_member.expires_at>v_now)) then
    v_membership_result := 'preserved';
  else
    if v_member.membership_id is not null and (
      nullif(btrim(v_member.provider),'') is not null
      or nullif(btrim(v_member.provider_customer_id),'') is not null
      or nullif(btrim(v_member.provider_subscription_id),'') is not null) then
      perform app.canonical_recover_teacher_grant_membership(
        p_recipient_id,v_batch.teacher_id,p_user_id,p_recovery_evidence_id,v_batch.reason);
      select * into strict v_member from app.memberships where user_id=p_user_id;
      v_membership_result := 'recovered';
    else
      if exists (select 1 from app.checkout_attempts c where c.user_id=p_user_id
          and c.provider='stripe' and c.product_key='ordinary_membership'
          and c.state::text in
            ('creating','open','creation_unknown','settlement_pending','operator_review'))
        or exists (select 1 from app.orders o where o.user_id=p_user_id
          and o.order_type::text='subscription' and o.course_id is null
          and o.bundle_id is null and o.special_offer_id is null
          and (o.provider is null or o.provider='stripe')
          and o.metadata->>'membership_flow' is distinct from 'special_offer_acquisition'
          and o.status::text in ('pending','requires_action','processing')) then
        raise exception 'TEACHER_IMPORT_CHECKOUT_RECONCILIATION_REQUIRED';
      end if;
      if p_invitation_id is not null then
        v_member := app.canonical_create_invitation_membership(
          gen_random_uuid(),p_invitation_id,p_user_id,v_now);
      else
        v_member := app.canonical_create_teacher_grant_membership_months(
          gen_random_uuid(),v_batch.teacher_id,p_user_id,12,v_now);
      end if;
      v_membership_result := 'granted';
    end if;
  end if;

  select * into v_enrollment from app.course_enrollments
    where user_id=p_user_id and course_id=v_batch.intro_course_id;
  if not found then
    v_context := current_setting('app.teacher_student_import_recipient_id',true);
    perform set_config('app.teacher_student_import_recipient_id',p_recipient_id::text,true);
    v_enrollment := app.canonical_create_course_enrollment(
      gen_random_uuid(),p_user_id,v_batch.intro_course_id,'intro',v_now);
    perform set_config('app.teacher_student_import_recipient_id',coalesce(v_context,''),true);
  end if;
  if v_enrollment.source::text <> 'intro' then
    raise exception 'TEACHER_IMPORT_EXISTING_INTRO_PROVENANCE_CONFLICT';
  end if;
  v_courses := v_courses || jsonb_build_array(jsonb_build_object(
    'course_id',v_enrollment.course_id,'enrollment_id',v_enrollment.id,'source',v_enrollment.source));
  foreach v_course_id in array v_recipient.premium_course_ids loop
    perform 1 from app.courses where id=v_course_id and teacher_id=v_batch.teacher_id
      and required_enrollment_source::text='purchase' for share;
    if not found then raise exception 'TEACHER_IMPORT_OWNERSHIP_CHANGED'; end if;
    select * into v_enrollment from app.course_enrollments
      where user_id=p_user_id and course_id=v_course_id for update;
    if not found then
      if p_invitation_id is not null then
        v_enrollment := app.canonical_create_invitation_course_enrollment(
          gen_random_uuid(),p_invitation_id,p_user_id,v_course_id,v_now);
      else
        v_enrollment := app.canonical_create_teacher_grant_course_enrollment(
          gen_random_uuid(),v_batch.teacher_id,p_user_id,v_course_id,v_now);
      end if;
    end if;
    v_courses := v_courses || jsonb_build_array(jsonb_build_object(
      'course_id',v_enrollment.course_id,'enrollment_id',v_enrollment.id,'source',v_enrollment.source));
  end loop;
  v_result := jsonb_build_object('recipient_id',p_recipient_id,'user_id',p_user_id,
    'membership',jsonb_build_object('result',v_membership_result,
      'membership_id',v_member.membership_id,'source',v_member.source,
      'expires_at',v_member.expires_at),'courses',v_courses,'applied_at',v_now);
  update app.teacher_student_import_recipients set applied_user_id=p_user_id,
    applied_at=v_now,applied_result=v_result where recipient_id=p_recipient_id;
  insert into app.teacher_student_import_audience_refreshes(recipient_id,teacher_id)
    values(p_recipient_id,v_batch.teacher_id) on conflict do nothing;
  return v_result;
end;
$$;
revoke all on function app.canonical_apply_teacher_student_import_recipient(uuid,uuid,uuid,uuid)
  from public;

create function app.canonical_prepare_teacher_import_invitation(
  p_recipient_id uuid,p_invitation_id uuid,p_token_hash text,p_attempt_id uuid
) returns uuid language plpgsql security definer
set search_path = pg_catalog, app as $$
declare
  v_recipient app.teacher_student_import_recipients%rowtype;
  v_batch app.teacher_student_import_batches%rowtype;
  v_now timestamptz := clock_timestamp();
begin
  if p_invitation_id is null or p_attempt_id is null
    or p_token_hash is null or p_token_hash !~ '^[a-f0-9]{64}$' then
    raise exception 'TEACHER_IMPORT_INVALID_DISPATCH';
  end if;
  select * into v_recipient from app.teacher_student_import_recipients
    where recipient_id=p_recipient_id for update;
  if not found then raise exception 'TEACHER_IMPORT_RECIPIENT_NOT_FOUND'; end if;
  if not v_recipient.send_welcome_email then
    raise exception 'TEACHER_IMPORT_NEW_LEARNER_REQUIRES_NOTIFICATION';
  end if;
  if v_recipient.applied_at is not null or v_recipient.invitation_id is not null
    or exists(select 1 from app.teacher_student_import_dispatches
      where recipient_id=p_recipient_id and state<>'retry_ready') then
    return null;
  end if;
  if exists(select 1 from app.auth_subjects
    where lower(btrim(email))=v_recipient.email_normalized) then
    return null;
  end if;
  select * into strict v_batch from app.teacher_student_import_batches
    where batch_id=v_recipient.batch_id;
  insert into app.invitations(id,token_hash,issuing_teacher_id,recipient_email_normalized,
    membership_grant_enabled,membership_duration_unit,membership_duration_value,
    token_expires_at,delivery_state,delivery_state_reason,delivery_state_updated_at,
    created_at,updated_at)
  values(p_invitation_id,p_token_hash,v_batch.teacher_id,v_recipient.email_normalized,
    true,'months',12,v_now+interval '30 days','undeliverable','email_delivery_pending',v_now,v_now,v_now);
  insert into app.invitation_course_grants(invitation_id,course_id)
    select p_invitation_id,id from unnest(v_recipient.premium_course_ids) id;
  update app.teacher_student_import_recipients set invitation_id=p_invitation_id
    where recipient_id=p_recipient_id;
  insert into app.teacher_student_import_dispatches(recipient_id,attempt_id,state,invitation_id)
    values(p_recipient_id,p_attempt_id,'prepared',p_invitation_id)
    on conflict(recipient_id) do update set attempt_id=excluded.attempt_id,state='prepared',
      invitation_id=excluded.invitation_id,provider_message_id=null,failure_code=null,
      updated_at=clock_timestamp()
    where app.teacher_student_import_dispatches.state='retry_ready';
  return p_invitation_id;
end;
$$;
revoke all on function app.canonical_prepare_teacher_import_invitation(uuid,uuid,text,uuid) from public;

create function app.canonical_reconcile_teacher_import_dispatch(
  p_event_id uuid,p_recipient_id uuid,p_attempt_id uuid,p_outcome text,
  p_provider_message_id text,p_operator_identity text,p_evidence jsonb
) returns text language plpgsql security definer
set search_path = pg_catalog, app as $$
declare
  v_dispatch app.teacher_student_import_dispatches%rowtype;
  v_event app.teacher_student_import_dispatch_events%rowtype;
  v_invitation app.invitations%rowtype;
  v_state text;
  v_delivery app.invitation_delivery_state;
begin
  if p_event_id is null or p_recipient_id is null or p_attempt_id is null
    or p_operator_identity is distinct from 'person:owner'
    or p_outcome is null or p_outcome not in ('accepted','delivered','bounced','not_sent')
    or jsonb_typeof(p_evidence) is distinct from 'object'
    or coalesce(length(btrim(p_evidence->>'reference')),0)=0
    or p_evidence->>'provider' is distinct from 'resend'
    or p_evidence->'sender_stopped' is distinct from 'true'::jsonb then
    raise exception 'TEACHER_IMPORT_RECONCILIATION_EVIDENCE_REQUIRED';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('teacher-import-reconcile:' || p_event_id::text,0));
  select * into v_event from app.teacher_student_import_dispatch_events where event_id=p_event_id;
  if found then
    if v_event.recipient_id<>p_recipient_id or v_event.attempt_id<>p_attempt_id
      or v_event.outcome<>p_outcome or v_event.provider_message_id is distinct from p_provider_message_id
      or v_event.operator_identity<>p_operator_identity or v_event.evidence<>p_evidence then
      raise exception 'TEACHER_IMPORT_RECONCILIATION_CONFLICT';
    end if;
    return case when p_outcome='not_sent' then 'retry_ready' when p_outcome='bounced' then 'failed' else p_outcome end;
  end if;
  select * into v_dispatch from app.teacher_student_import_dispatches where recipient_id=p_recipient_id;
  if not found then raise exception 'TEACHER_IMPORT_DISPATCH_NOT_FOUND'; end if;
  if v_dispatch.invitation_id is not null then
    select * into v_invitation from app.invitations where id=v_dispatch.invitation_id for update;
  end if;
  perform 1 from app.teacher_student_import_recipients where recipient_id=p_recipient_id for update;
  select * into strict v_dispatch from app.teacher_student_import_dispatches
    where recipient_id=p_recipient_id for update;
  if v_dispatch.attempt_id<>p_attempt_id then raise exception 'TEACHER_IMPORT_ATTEMPT_CHANGED'; end if;
  if coalesce((p_evidence->>'verified_at')::timestamptz,'-infinity')<clock_timestamp()-interval '15 minutes'
    or (p_evidence->>'verified_at')::timestamptz>clock_timestamp() then
    raise exception 'TEACHER_IMPORT_RECONCILIATION_EVIDENCE_STALE';
  end if;
  if p_outcome='not_sent' then
    if v_dispatch.state not in ('prepared','sending','review') or v_invitation.redeemed_at is not null
      or v_dispatch.provider_message_id is not null
      or nullif(p_provider_message_id,'') is not null
      or p_evidence->'provider_confirmed_not_accepted' is distinct from 'true'::jsonb then
      raise exception 'TEACHER_IMPORT_RETRY_NOT_AUTHORIZED';
    end if;
    v_state:='retry_ready';
    if v_invitation.id is not null then
      update app.invitations set status='revoked',updated_at=clock_timestamp() where id=v_invitation.id;
      update app.teacher_student_import_recipients set invitation_id=null where recipient_id=p_recipient_id;
    end if;
  else
    if v_dispatch.state='retry_ready'
      or (v_dispatch.state='delivered' and p_outcome<>'delivered')
      or (v_dispatch.state='failed' and p_outcome<>'bounced') then
      raise exception 'TEACHER_IMPORT_DISPATCH_STATE_CONFLICT';
    end if;
    if coalesce(length(btrim(p_provider_message_id)),0)=0
      or (v_dispatch.provider_message_id is not null and v_dispatch.provider_message_id<>p_provider_message_id) then
      raise exception 'TEACHER_IMPORT_PROVIDER_MESSAGE_MISMATCH';
    end if;
    v_state:=case when p_outcome='bounced' then 'failed' else p_outcome end;
    if v_invitation.id is not null then
      v_delivery:=case when p_outcome='bounced' then 'undeliverable'::app.invitation_delivery_state
        else 'deliverable'::app.invitation_delivery_state end;
      update app.invitations set delivery_state=v_delivery,
        delivery_state_reason='operator_verified_' || p_outcome,
        delivery_state_updated_at=clock_timestamp(),updated_at=clock_timestamp() where id=v_invitation.id;
    end if;
  end if;
  if v_invitation.id is not null then
    insert into app.invitation_lifecycle_events(invitation_id,event_type,previous_status,next_status,
      previous_delivery_state,next_delivery_state,reason,actor_kind,metadata)
    select i.id,'teacher_import_dispatch_reconciled',v_invitation.status::text,i.status::text,
      v_invitation.delivery_state,i.delivery_state,'operator_verified_' || p_outcome,'operator',
      jsonb_build_object('event_id',p_event_id,'attempt_id',p_attempt_id,'provider_message_id',p_provider_message_id)
      from app.invitations i where i.id=v_invitation.id;
  end if;
  update app.teacher_student_import_dispatches set state=v_state,
    provider_message_id=p_provider_message_id,
    failure_code=case when p_outcome='bounced' then 'provider_confirmed_bounce' else null end,
    updated_at=clock_timestamp() where recipient_id=p_recipient_id;
  insert into app.teacher_student_import_dispatch_events
    (event_id,recipient_id,attempt_id,outcome,provider_message_id,operator_identity,evidence)
    values(p_event_id,p_recipient_id,p_attempt_id,p_outcome,p_provider_message_id,p_operator_identity,p_evidence);
  return v_state;
end;
$$;
revoke all on function app.canonical_reconcile_teacher_import_dispatch(uuid,uuid,uuid,text,text,text,jsonb)
  from public,anon,authenticated,service_role;

create or replace function app.canonical_create_course_enrollment(
  p_enrollment_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_source app.course_enrollment_source,
  p_granted_at timestamptz default clock_timestamp()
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
  v_existing_intro record;
begin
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

  select
    c.required_enrollment_source,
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

    if exists (
      select 1
      from app.course_enrollments
      where user_id = p_user_id
        and course_id = p_course_id
    ) then
      raise exception
        'user % already has an intro enrollment for course %',
        p_user_id,
        p_course_id;
    end if;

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
          'intro course selection locked by incomplete drip for course %',
          v_existing_intro.course_id;
      end if;

    end loop;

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
      p_source,
      p_granted_at,
      p_granted_at,
      v_initial_unlock_position
    )
    on conflict (user_id, course_id) do nothing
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
set timezone = 'UTC'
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

  perform 1 from app.auth_subjects where user_id=p_user_id and deletion_state::text='active' for no key update;
  if not found then raise exception 'invitation membership requires existing subject'; end if;

  select *
  into v_membership
  from app.memberships
  where user_id = p_user_id
  for update;

  if v_invitation.status::text = 'redeemed'
     and v_invitation.redeemed_by_user_id = p_user_id
     and v_membership.membership_id is not null then
    return v_membership;
  end if;
  if v_invitation.status::text <> 'active'
    or v_invitation.redeemed_by_user_id is not null
    or v_invitation.token_expires_at <= p_effective_at then
    raise exception 'invitation membership creation requires active invitation';
  end if;
  if v_invitation.delivery_state::text <> 'deliverable' then
    raise exception 'invitation membership creation requires deliverable invitation';
  end if;
  if not exists (select 1 from app.auth_subjects where user_id=p_user_id
    and lower(btrim(email))=v_invitation.recipient_email_normalized) then
    raise exception 'invitation membership recipient email mismatch';
  end if;
  if v_membership.membership_id is not null then
    if (v_membership.status::text='active' and v_membership.expires_at is null)
      or (v_membership.status::text in ('active','canceled') and v_membership.expires_at>p_effective_at) then
      return v_membership;
    end if;
    if v_membership.status::text not in ('active','canceled','expired')
      or nullif(btrim(v_membership.provider),'') is not null
      or nullif(btrim(v_membership.provider_customer_id),'') is not null
      or nullif(btrim(v_membership.provider_subscription_id),'') is not null then
      raise exception 'existing membership blocks invitation membership grant';
    end if;
    update app.memberships set status='active',source='invitation',
      effective_at=p_effective_at,expires_at=v_expires_at,canceled_at=null,
      ended_at=null,updated_at=p_effective_at
      where membership_id=v_membership.membership_id returning * into v_membership;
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
