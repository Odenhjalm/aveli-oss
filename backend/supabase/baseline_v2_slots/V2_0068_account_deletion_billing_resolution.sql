do $$
begin
  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'account_deletion_billing_provider'
  ) then
    create type app.account_deletion_billing_provider as enum (
      'stripe',
      'apple_iap',
      'google_play_billing'
    );
  end if;

  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'account_deletion_billing_resolution_status'
  ) then
    create type app.account_deletion_billing_resolution_status as enum (
      'not_required',
      'resolution_required',
      'resolution_pending',
      'future_billing_blocked',
      'storekit_guidance_required',
      'retained_evidence_confirmed',
      'failed_retryable',
      'recovery_required',
      'blocked_terminal'
    );
  end if;
end $$;

create table app.account_deletion_billing_resolutions (
  id uuid primary key default gen_random_uuid(),
  request_id uuid not null
    references app.account_deletion_requests (id)
    on delete restrict,
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  provider app.account_deletion_billing_provider not null,
  resolution_status app.account_deletion_billing_resolution_status not null
    default 'resolution_required',
  idempotency_key text not null,
  provider_customer_id text,
  provider_subscription_id text,
  provider_order_id text,
  provider_payment_reference text,
  order_id uuid
    references app.orders (id)
    on delete restrict,
  payment_id uuid
    references app.payments (id)
    on delete restrict,
  retained_billing_evidence_confirmed boolean not null default false,
  future_billing_blocked boolean not null default false,
  storekit_guidance_required boolean not null default false,
  retry_count integer not null default 0,
  next_retry_at timestamptz,
  last_error_code text,
  last_error_at timestamptz,
  recovery_required_at timestamptz,
  resolved_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint account_deletion_billing_idempotency_key_not_blank_check
    check (btrim(idempotency_key) <> ''),
  constraint account_deletion_billing_provider_customer_not_blank_check
    check (provider_customer_id is null or btrim(provider_customer_id) <> ''),
  constraint account_deletion_billing_provider_subscription_not_blank_check
    check (provider_subscription_id is null or btrim(provider_subscription_id) <> ''),
  constraint account_deletion_billing_provider_order_not_blank_check
    check (provider_order_id is null or btrim(provider_order_id) <> ''),
  constraint account_deletion_billing_provider_payment_not_blank_check
    check (provider_payment_reference is null or btrim(provider_payment_reference) <> ''),
  constraint account_deletion_billing_retry_count_check
    check (retry_count >= 0),
  constraint account_deletion_billing_last_error_not_blank_check
    check (last_error_code is null or btrim(last_error_code) <> ''),
  constraint account_deletion_billing_metadata_object_check
    check (jsonb_typeof(metadata) = 'object'),
  constraint account_deletion_billing_storekit_guidance_provider_check
    check (
      storekit_guidance_required = false
      or provider in (
        'apple_iap'::app.account_deletion_billing_provider,
        'google_play_billing'::app.account_deletion_billing_provider
      )
    ),
  constraint account_deletion_billing_resolved_status_check
    check (
      resolved_at is null
      or resolution_status in (
        'not_required'::app.account_deletion_billing_resolution_status,
        'future_billing_blocked'::app.account_deletion_billing_resolution_status,
        'retained_evidence_confirmed'::app.account_deletion_billing_resolution_status
      )
    )
);

create unique index account_deletion_billing_resolutions_idempotency_key_idx
  on app.account_deletion_billing_resolutions (idempotency_key);

create unique index account_deletion_billing_resolutions_request_provider_subscription_idx
  on app.account_deletion_billing_resolutions (
    request_id,
    provider,
    provider_subscription_id
  )
  where provider_subscription_id is not null;

create unique index account_deletion_billing_resolutions_request_provider_customer_idx
  on app.account_deletion_billing_resolutions (
    request_id,
    provider,
    provider_customer_id
  )
  where provider_subscription_id is null
    and provider_customer_id is not null;

create index account_deletion_billing_resolutions_subject_idx
  on app.account_deletion_billing_resolutions (subject_user_id, created_at desc);

create index account_deletion_billing_resolutions_request_status_idx
  on app.account_deletion_billing_resolutions (request_id, resolution_status);

create index account_deletion_billing_resolutions_next_retry_idx
  on app.account_deletion_billing_resolutions (next_retry_at)
  where next_retry_at is not null;

create index account_deletion_billing_resolutions_provider_subscription_idx
  on app.account_deletion_billing_resolutions (provider, provider_subscription_id)
  where provider_subscription_id is not null;

comment on table app.account_deletion_billing_resolutions is
  'Non-public account deletion billing resolution substrate. Models retained evidence, future billing prevention, and idempotency only; no provider mutation.';

comment on column app.account_deletion_billing_resolutions.idempotency_key is
  'Future request-scoped/provider-scoped idempotency key; not a provider API call by itself.';

create or replace view app.account_deletion_lifecycle_projection as
with latest_request as (
  select distinct on (r.subject_user_id)
    r.id,
    r.subject_user_id,
    r.requested_at,
    r.request_status
  from app.account_deletion_requests r
  order by r.subject_user_id, r.requested_at desc, r.id desc
),
event_rollup as (
  select
    e.subject_user_id,
    count(*)::bigint as event_count,
    bool_or(e.event_type::text = 'preflight_blocked') as preflight_blocked,
    bool_or(e.event_type::text = 'preflight_ready') as preflight_ready,
    bool_or(e.event_type::text = 'execution_started') as execution_started,
    bool_or(e.event_type::text = 'app_subject_tombstoned') as access_disabled,
    bool_or(e.event_type::text = 'provider_auth_disable_planned') as provider_auth_pending,
    bool_or(e.event_type::text = 'provider_auth_disabled') as provider_auth_disabled,
    bool_or(e.event_type::text = 'billing_resolution_pending') as billing_pending,
    bool_or(e.event_type::text in ('cleanup_pending', 'media_lifecycle_cleanup_requested')) as cleanup_pending,
    bool_or(e.event_type::text = 'execution_completed') as execution_completed,
    bool_or(e.event_type::text = 'execution_failed') as execution_failed,
    bool_or(e.event_type::text = 'post_execution_verification_failed') as recovery_required,
    bool_or(e.event_type::text = 'execution_blocked') as blocked_terminal,
    max(e.created_at) as last_event_at
  from app.account_deletion_events e
  group by e.subject_user_id
),
billing_rollup as (
  select
    b.subject_user_id,
    bool_or(b.resolution_status::text = 'blocked_terminal') as billing_blocked_terminal,
    bool_or(b.resolution_status::text = 'recovery_required') as billing_recovery_required,
    bool_or(b.resolution_status::text = 'failed_retryable') as billing_failed_retryable,
    bool_or(
      b.resolution_status::text in (
        'resolution_required',
        'resolution_pending',
        'storekit_guidance_required'
      )
    ) as billing_pending
  from app.account_deletion_billing_resolutions b
  group by b.subject_user_id
)
select
  a.user_id as subject_user_id,
  case
    when coalesce(er.recovery_required, false)
      or coalesce(br.billing_recovery_required, false)
      then 'recovery_required'::app.account_deletion_lifecycle_status
    when coalesce(er.execution_failed, false)
      or coalesce(br.billing_failed_retryable, false)
      then 'failed_retryable'::app.account_deletion_lifecycle_status
    when coalesce(er.blocked_terminal, false)
      or coalesce(br.billing_blocked_terminal, false)
      then 'blocked_terminal'::app.account_deletion_lifecycle_status
    when coalesce(er.billing_pending, false)
      or coalesce(br.billing_pending, false)
      then 'billing_pending'::app.account_deletion_lifecycle_status
    when coalesce(er.cleanup_pending, false)
      then 'cleanup_pending'::app.account_deletion_lifecycle_status
    when coalesce(er.provider_auth_pending, false)
      and not coalesce(er.provider_auth_disabled, false)
      then 'provider_auth_pending'::app.account_deletion_lifecycle_status
    when a.deletion_state::text in ('tombstoned', 'anonymized')
      and coalesce(p.deletion_state::text, 'retained') in ('anonymized', 'retained')
      and coalesce(er.execution_completed, false)
      then 'completed'::app.account_deletion_lifecycle_status
    when a.deletion_state::text in ('deletion_requested', 'tombstoned', 'anonymized')
      or coalesce(er.access_disabled, false)
      then 'access_disabled'::app.account_deletion_lifecycle_status
    when coalesce(er.execution_started, false)
      then 'deletion_requested'::app.account_deletion_lifecycle_status
    when lr.request_status::text = 'approved'
      then 'confirmed'::app.account_deletion_lifecycle_status
    when lr.request_status::text in ('ready_for_review', 'preflight')
      or coalesce(er.preflight_ready, false)
      then 'reauth_required'::app.account_deletion_lifecycle_status
    when lr.request_status::text = 'blocked'
      or coalesce(er.preflight_blocked, false)
      then 'preflight_blocked'::app.account_deletion_lifecycle_status
    when lr.id is null
      then 'not_requested'::app.account_deletion_lifecycle_status
    else 'blocked_terminal'::app.account_deletion_lifecycle_status
  end as lifecycle_status,
  lr.id as latest_request_id,
  lr.requested_at as latest_request_at,
  coalesce(er.event_count, 0)::bigint as event_count,
  er.last_event_at,
  a.deletion_state::text as subject_deletion_state,
  coalesce(p.deletion_state::text, 'active') as profile_deletion_state
from app.auth_subjects a
left join app.profiles p on p.user_id = a.user_id
left join latest_request lr on lr.subject_user_id = a.user_id
left join event_rollup er on er.subject_user_id = a.user_id
left join billing_rollup br on br.subject_user_id = a.user_id;

comment on view app.account_deletion_lifecycle_projection is
  'Backend-owned account deletion lifecycle projection for self-service status; includes billing resolution rollup but never exposes raw billing rows.';

revoke all on app.account_deletion_billing_resolutions from anon, authenticated;
revoke all on app.account_deletion_lifecycle_projection from anon, authenticated;
grant select, insert, update on app.account_deletion_billing_resolutions to service_role;
grant select on app.account_deletion_lifecycle_projection to service_role;
