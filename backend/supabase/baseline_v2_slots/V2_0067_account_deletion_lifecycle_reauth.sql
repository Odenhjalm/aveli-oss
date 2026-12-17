do $$
begin
  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'account_deletion_reauth_method'
  ) then
    create type app.account_deletion_reauth_method as enum (
      'password'
    );
  end if;

  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'account_deletion_lifecycle_status'
  ) then
    create type app.account_deletion_lifecycle_status as enum (
      'not_requested',
      'preflight_blocked',
      'preflight_ready',
      'reauth_required',
      'confirmed',
      'deletion_requested',
      'access_disabled',
      'billing_pending',
      'provider_auth_pending',
      'cleanup_pending',
      'completed',
      'failed_retryable',
      'recovery_required',
      'blocked_terminal'
    );
  end if;
end $$;

alter type app.account_deletion_event_type
  add value if not exists 'reauth_proof_issued';

alter type app.account_deletion_event_type
  add value if not exists 'reauth_proof_failed';

alter type app.account_deletion_event_type
  add value if not exists 'reauth_proof_consumed';

alter type app.account_deletion_event_type
  add value if not exists 'reauth_proof_expired';

alter type app.account_deletion_event_type
  add value if not exists 'lifecycle_projection_read';

alter type app.account_deletion_event_type
  add value if not exists 'self_service_replay_returned';

alter type app.account_deletion_event_type
  add value if not exists 'billing_resolution_pending';

alter type app.account_deletion_event_type
  add value if not exists 'cleanup_pending';

create table app.account_deletion_reauth_proofs (
  id uuid primary key default gen_random_uuid(),
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  method app.account_deletion_reauth_method not null,
  preflight_digest text not null,
  proof_token_hash text not null,
  access_token_hash text not null,
  issued_at timestamptz not null default now(),
  expires_at timestamptz not null,
  consumed_at timestamptz,
  revoked_at timestamptz,
  failure_count integer not null default 0,
  metadata jsonb not null default '{}'::jsonb,
  constraint account_deletion_reauth_preflight_digest_sha256_check
    check (preflight_digest ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_reauth_proof_hash_sha256_check
    check (proof_token_hash ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_reauth_access_hash_sha256_check
    check (access_token_hash ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_reauth_expires_after_issued_check
    check (expires_at > issued_at),
  constraint account_deletion_reauth_failure_count_check
    check (failure_count >= 0),
  constraint account_deletion_reauth_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index account_deletion_reauth_proofs_token_hash_idx
  on app.account_deletion_reauth_proofs (proof_token_hash);

create index account_deletion_reauth_proofs_subject_idx
  on app.account_deletion_reauth_proofs (subject_user_id, issued_at desc);

create index account_deletion_reauth_proofs_active_idx
  on app.account_deletion_reauth_proofs (
    subject_user_id,
    preflight_digest,
    access_token_hash,
    expires_at desc
  )
  where consumed_at is null and revoked_at is null;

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
)
select
  a.user_id as subject_user_id,
  case
    when coalesce(er.recovery_required, false)
      then 'recovery_required'::app.account_deletion_lifecycle_status
    when coalesce(er.execution_failed, false)
      then 'failed_retryable'::app.account_deletion_lifecycle_status
    when coalesce(er.blocked_terminal, false)
      then 'blocked_terminal'::app.account_deletion_lifecycle_status
    when coalesce(er.billing_pending, false)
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
left join event_rollup er on er.subject_user_id = a.user_id;

comment on view app.account_deletion_lifecycle_projection is
  'Backend-owned account deletion lifecycle projection for self-service status; frontend must not consume raw request status.';

revoke all on app.account_deletion_reauth_proofs from anon, authenticated;
revoke all on app.account_deletion_lifecycle_projection from anon, authenticated;
grant select, insert, update on app.account_deletion_reauth_proofs to service_role;
grant select on app.account_deletion_lifecycle_projection to service_role;
