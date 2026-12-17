do $$
begin
  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'checkout_attempt_state'
  ) then
    create type app.checkout_attempt_state as enum (
      'creating',
      'open',
      'settlement_pending',
      'paid_applied',
      'expired',
      'canceled',
      'superseded',
      'create_failed',
      'creation_unknown',
      'operator_review'
    );
  end if;

  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'checkout_recovery_action'
  ) then
    create type app.checkout_recovery_action as enum (
      'none',
      'resume_checkout',
      'restart_checkout',
      'wait_for_settlement',
      'contact_support'
    );
  end if;
end $$;

create table if not exists app.checkout_attempts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  email text not null,
  order_id uuid
    references app.orders (id)
    on delete restrict,
  product_key text not null,
  interval text not null,
  runtime_channel text not null default 'ordinary_self_signup',
  provider text not null default 'stripe',
  stripe_customer_id text,
  stripe_checkout_id text,
  provider_idempotency_key_hash text not null,
  state app.checkout_attempt_state not null default 'creating',
  recovery_action app.checkout_recovery_action not null default 'none',
  expires_at timestamptz,
  provider_created_at timestamptz,
  superseded_by_attempt_id uuid,
  last_error_code text,
  last_error_at timestamptz,
  operator_review_reason text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint checkout_attempts_superseded_by_fkey
    foreign key (superseded_by_attempt_id)
    references app.checkout_attempts (id)
    on delete restrict,

  constraint checkout_attempts_email_normalized_check
    check (email = lower(email) and btrim(email) <> ''),
  constraint checkout_attempts_product_key_not_blank_check
    check (btrim(product_key) <> ''),
  constraint checkout_attempts_interval_check
    check (interval in ('month', 'year')),
  constraint checkout_attempts_runtime_channel_not_blank_check
    check (btrim(runtime_channel) <> ''),
  constraint checkout_attempts_provider_check
    check (provider = 'stripe'),
  constraint checkout_attempts_stripe_customer_not_blank_check
    check (stripe_customer_id is null or btrim(stripe_customer_id) <> ''),
  constraint checkout_attempts_stripe_checkout_not_blank_check
    check (stripe_checkout_id is null or btrim(stripe_checkout_id) <> ''),
  constraint checkout_attempts_idempotency_hash_not_blank_check
    check (btrim(provider_idempotency_key_hash) <> ''),
  constraint checkout_attempts_metadata_object_check
    check (jsonb_typeof(metadata) = 'object'),
  constraint checkout_attempts_open_requires_provider_session_check
    check (
      state <> 'open'::app.checkout_attempt_state
      or (
        order_id is not null
        and stripe_customer_id is not null
        and stripe_checkout_id is not null
        and expires_at is not null
      )
    ),
  constraint checkout_attempts_settled_states_require_order_check
    check (
      state not in (
        'settlement_pending'::app.checkout_attempt_state,
        'paid_applied'::app.checkout_attempt_state,
        'expired'::app.checkout_attempt_state,
        'canceled'::app.checkout_attempt_state,
        'superseded'::app.checkout_attempt_state
      )
      or order_id is not null
    ),
  constraint checkout_attempts_superseded_target_check
    check (
      (
        state = 'superseded'::app.checkout_attempt_state
        and superseded_by_attempt_id is not null
        and superseded_by_attempt_id <> id
      )
      or (
        state <> 'superseded'::app.checkout_attempt_state
        and superseded_by_attempt_id is null
      )
    ),
  constraint checkout_attempts_operator_review_reason_check
    check (
      state <> 'operator_review'::app.checkout_attempt_state
      or (
        operator_review_reason is not null
        and btrim(operator_review_reason) <> ''
      )
    )
);

create unique index if not exists checkout_attempts_order_id_key
  on app.checkout_attempts (order_id)
  where order_id is not null;

create unique index if not exists checkout_attempts_provider_checkout_id_key
  on app.checkout_attempts (provider, stripe_checkout_id)
  where stripe_checkout_id is not null;

create unique index if not exists checkout_attempts_provider_idempotency_key_idx
  on app.checkout_attempts (provider, provider_idempotency_key_hash);

create unique index if not exists checkout_attempts_active_compatible_attempt_idx
  on app.checkout_attempts (
    user_id,
    product_key,
    interval,
    runtime_channel
  )
  where state in (
    'creating'::app.checkout_attempt_state,
    'open'::app.checkout_attempt_state,
    'settlement_pending'::app.checkout_attempt_state,
    'creation_unknown'::app.checkout_attempt_state,
    'operator_review'::app.checkout_attempt_state
  );

create index if not exists checkout_attempts_user_created_idx
  on app.checkout_attempts (user_id, created_at desc);

create index if not exists checkout_attempts_state_expires_idx
  on app.checkout_attempts (state, expires_at)
  where expires_at is not null;

create index if not exists checkout_attempts_stripe_customer_idx
  on app.checkout_attempts (stripe_customer_id)
  where stripe_customer_id is not null;

comment on type app.checkout_attempt_state is
  'Backend-owned onboarding checkout attempt lifecycle vocabulary. It is recovery orchestration only and not membership, payment, or onboarding authority.';

comment on type app.checkout_recovery_action is
  'Backend-owned recovery projection vocabulary for checkout UI instructions. It is not app-entry authority.';

comment on table app.checkout_attempts is
  'Backend-owned checkout attempt authority for idempotent onboarding checkout recovery. Orders, payments, memberships, billing logs, and Stripe customers remain their existing authorities.';

comment on column app.checkout_attempts.provider_idempotency_key_hash is
  'Hash of the backend-owned provider idempotency key. Raw provider idempotency keys must not be stored.';

comment on column app.checkout_attempts.recovery_action is
  'Backend-owned current recovery instruction for the attempt. Frontend may render it but must not derive membership or app-entry authority from it.';

comment on column app.checkout_attempts.superseded_by_attempt_id is
  'Replacement checkout attempt id for unpaid provider-safe supersede flows. Supersede never deletes retained order or billing evidence.';
