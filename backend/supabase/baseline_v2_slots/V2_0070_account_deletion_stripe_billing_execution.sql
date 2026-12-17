alter table app.account_deletion_billing_resolutions
  add column if not exists execution_lease_token_hash text,
  add column if not exists execution_lease_expires_at timestamptz,
  add column if not exists provider_idempotency_key_hash text,
  add column if not exists provider_verification_snapshot jsonb not null default '{}'::jsonb,
  add column if not exists last_provider_checked_at timestamptz,
  add column if not exists webhook_reconciled_at timestamptz,
  add column if not exists recovery_reason text;

alter table app.account_deletion_billing_resolutions
  add constraint account_deletion_billing_execution_lease_hash_check
    check (execution_lease_token_hash is null or execution_lease_token_hash ~ '^[a-f0-9]{64}$'),
  add constraint account_deletion_billing_provider_idempotency_hash_check
    check (provider_idempotency_key_hash is null or provider_idempotency_key_hash ~ '^[a-f0-9]{64}$'),
  add constraint account_deletion_billing_provider_snapshot_object_check
    check (jsonb_typeof(provider_verification_snapshot) = 'object'),
  add constraint account_deletion_billing_recovery_reason_not_blank_check
    check (recovery_reason is null or btrim(recovery_reason) <> '');

create index account_deletion_billing_resolutions_execution_lease_idx
  on app.account_deletion_billing_resolutions (execution_lease_expires_at)
  where execution_lease_expires_at is not null;

create index account_deletion_billing_resolutions_provider_idempotency_hash_idx
  on app.account_deletion_billing_resolutions (provider_idempotency_key_hash)
  where provider_idempotency_key_hash is not null;

create index account_deletion_billing_resolutions_last_provider_checked_idx
  on app.account_deletion_billing_resolutions (last_provider_checked_at)
  where last_provider_checked_at is not null;

create index account_deletion_billing_resolutions_webhook_reconciled_idx
  on app.account_deletion_billing_resolutions (webhook_reconciled_at)
  where webhook_reconciled_at is not null;

comment on column app.account_deletion_billing_resolutions.execution_lease_token_hash is
  'Hash-only future worker lease token for account deletion billing execution substrate.';

comment on column app.account_deletion_billing_resolutions.provider_idempotency_key_hash is
  'Hash of deterministic Stripe provider idempotency key; raw provider keys must not be persisted.';

comment on column app.account_deletion_billing_resolutions.provider_verification_snapshot is
  'Non-authoritative provider/local evidence snapshot for future Stripe billing execution planning and reconciliation.';

comment on column app.account_deletion_billing_resolutions.webhook_reconciled_at is
  'Timestamp when Stripe webhook evidence was classified against this deletion billing resolution row.';
