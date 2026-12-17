alter type app.account_deletion_event_type
  add value if not exists 'self_service_request_created';

alter type app.account_deletion_event_type
  add value if not exists 'self_service_execution_started';

alter type app.account_deletion_event_type
  add value if not exists 'replay_token_issued';

alter type app.account_deletion_event_type
  add value if not exists 'replay_status_read';

alter type app.account_deletion_event_type
  add value if not exists 'saga_checkpoint_recorded';

alter type app.account_deletion_event_type
  add value if not exists 'saga_checkpoint_retried';

alter type app.account_deletion_event_type
  add value if not exists 'access_lock_started';

alter type app.account_deletion_event_type
  add value if not exists 'access_locked';

alter type app.account_deletion_event_type
  add value if not exists 'notifications_suppressed';

alter type app.account_deletion_event_type
  add value if not exists 'billing_resolution_started';

alter type app.account_deletion_event_type
  add value if not exists 'billing_resolution_completed';

alter type app.account_deletion_event_type
  add value if not exists 'provider_auth_disable_started';

alter type app.account_deletion_event_type
  add value if not exists 'provider_auth_disable_verified';

create table app.account_deletion_self_service_idempotency (
  id uuid primary key default gen_random_uuid(),
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  idempotency_key_hash text not null,
  request_id uuid
    references app.account_deletion_requests (id)
    on delete restrict,
  preflight_digest text not null,
  consumed_reauth_proof_id uuid
    references app.account_deletion_reauth_proofs (id)
    on delete restrict,
  confirmation_phrase_hash text,
  execution_lease_token_hash text,
  execution_lease_expires_at timestamptz,
  last_checkpoint_name text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint account_deletion_self_service_idempotency_hash_check
    check (idempotency_key_hash ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_self_service_idempotency_digest_check
    check (preflight_digest ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_self_service_confirmation_hash_check
    check (confirmation_phrase_hash is null or confirmation_phrase_hash ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_self_service_lease_hash_check
    check (execution_lease_token_hash is null or execution_lease_token_hash ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_self_service_checkpoint_not_blank_check
    check (last_checkpoint_name is null or btrim(last_checkpoint_name) <> ''),
  constraint account_deletion_self_service_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index account_deletion_self_service_idempotency_subject_key_idx
  on app.account_deletion_self_service_idempotency (
    subject_user_id,
    idempotency_key_hash
  );

create index account_deletion_self_service_idempotency_request_idx
  on app.account_deletion_self_service_idempotency (request_id)
  where request_id is not null;

create table app.account_deletion_replay_tokens (
  id uuid primary key default gen_random_uuid(),
  request_id uuid not null
    references app.account_deletion_requests (id)
    on delete restrict,
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  replay_token_hash text not null,
  issued_at timestamptz not null default now(),
  expires_at timestamptz not null,
  revoked_at timestamptz,
  consumed_at timestamptz,
  last_read_at timestamptz,
  read_count integer not null default 0,
  metadata jsonb not null default '{}'::jsonb,
  constraint account_deletion_replay_tokens_hash_check
    check (replay_token_hash ~ '^[a-f0-9]{64}$'),
  constraint account_deletion_replay_tokens_expires_after_issued_check
    check (expires_at > issued_at),
  constraint account_deletion_replay_tokens_read_count_check
    check (read_count >= 0),
  constraint account_deletion_replay_tokens_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index account_deletion_replay_tokens_hash_idx
  on app.account_deletion_replay_tokens (replay_token_hash);

create index account_deletion_replay_tokens_request_idx
  on app.account_deletion_replay_tokens (request_id, issued_at desc);

create index account_deletion_replay_tokens_active_idx
  on app.account_deletion_replay_tokens (subject_user_id, expires_at desc)
  where revoked_at is null and consumed_at is null;

create table app.account_deletion_saga_checkpoints (
  id uuid primary key default gen_random_uuid(),
  request_id uuid
    references app.account_deletion_requests (id)
    on delete restrict,
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  checkpoint_name text not null,
  checkpoint_status text not null default 'recorded',
  attempt integer not null default 1,
  idempotency_record_id uuid
    references app.account_deletion_self_service_idempotency (id)
    on delete restrict,
  recorded_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint account_deletion_saga_checkpoint_name_not_blank_check
    check (btrim(checkpoint_name) <> ''),
  constraint account_deletion_saga_checkpoint_status_check
    check (checkpoint_status in ('recorded', 'retried')),
  constraint account_deletion_saga_checkpoint_attempt_check
    check (attempt >= 1),
  constraint account_deletion_saga_checkpoint_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create index account_deletion_saga_checkpoints_subject_idx
  on app.account_deletion_saga_checkpoints (subject_user_id, recorded_at desc);

create index account_deletion_saga_checkpoints_request_idx
  on app.account_deletion_saga_checkpoints (request_id, recorded_at desc)
  where request_id is not null;

comment on table app.account_deletion_self_service_idempotency is
  'Non-public self-service account deletion idempotency substrate. Stores hashes only and does not create deletion requests by itself.';

comment on table app.account_deletion_replay_tokens is
  'Request-bound account deletion replay-token substrate. Raw replay tokens must never be stored.';

comment on table app.account_deletion_saga_checkpoints is
  'Append-only self-service account deletion saga checkpoint evidence. Phase 4A checkpoints are non-destructive.';

revoke all on app.account_deletion_self_service_idempotency from anon, authenticated;
revoke all on app.account_deletion_replay_tokens from anon, authenticated;
revoke all on app.account_deletion_saga_checkpoints from anon, authenticated;
grant select, insert, update on app.account_deletion_self_service_idempotency to service_role;
grant select, insert, update on app.account_deletion_replay_tokens to service_role;
grant select, insert on app.account_deletion_saga_checkpoints to service_role;
