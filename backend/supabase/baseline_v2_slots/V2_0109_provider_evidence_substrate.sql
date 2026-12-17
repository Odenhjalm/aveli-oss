create table if not exists app.provider_room_mappings (
  id uuid not null default gen_random_uuid(),
  provider_name text not null,
  classroom_id uuid not null,
  backend_live_activity_key text not null,
  provider_room_id text not null,
  provider_room_name text,
  mapping_status text not null default 'active',
  idempotency_key text not null,
  evidence_metadata jsonb not null default '{}'::jsonb,
  accepted_at timestamptz not null default now(),
  ended_at timestamptz,
  cleaned_up_at timestamptz,
  updated_at timestamptz not null default now(),

  constraint provider_room_mappings_pkey primary key (id),

  constraint provider_room_mappings_provider_key
    unique (provider_name, idempotency_key),

  constraint provider_room_mappings_provider_room_key
    unique (provider_name, provider_room_id),

  constraint provider_room_mappings_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint provider_room_mappings_provider_not_blank_check
    check (btrim(provider_name) <> ''),

  constraint provider_room_mappings_activity_key_check
    check (btrim(backend_live_activity_key) <> ''),

  constraint provider_room_mappings_room_id_check
    check (btrim(provider_room_id) <> ''),

  constraint provider_room_mappings_room_name_check
    check (provider_room_name is null or btrim(provider_room_name) <> ''),

  constraint provider_room_mappings_idempotency_key_check
    check (btrim(idempotency_key) <> ''),

  constraint provider_room_mappings_status_check
    check (
      mapping_status in (
        'active',
        'ending',
        'ended',
        'failed',
        'invalidated',
        'cleanup_eligible',
        'cleaned_up'
      )
    ),

  constraint provider_room_mappings_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object'),

  constraint provider_room_mappings_end_time_check
    check (
      (mapping_status in ('ending', 'ended') and ended_at is not null)
      or (mapping_status not in ('ending', 'ended'))
    ),

  constraint provider_room_mappings_cleanup_time_check
    check (
      (mapping_status = 'cleaned_up' and cleaned_up_at is not null)
      or (mapping_status <> 'cleaned_up')
    )
);

create table if not exists app.provider_token_evidence (
  id uuid not null default gen_random_uuid(),
  room_mapping_id uuid,
  provider_name text not null,
  classroom_id uuid not null,
  subject_id uuid,
  token_event_type text not null,
  token_result text not null,
  role_claim text,
  token_expires_at timestamptz,
  token_fingerprint_hash text,
  authority_sources jsonb not null default '[]'::jsonb,
  failure_reason_code text,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_token_evidence_pkey primary key (id),

  constraint provider_token_evidence_room_mapping_id_fkey
    foreign key (room_mapping_id)
    references app.provider_room_mappings (id)
    on delete restrict,

  constraint provider_token_evidence_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint provider_token_evidence_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete set null,

  constraint provider_token_evidence_provider_not_blank_check
    check (btrim(provider_name) <> ''),

  constraint provider_token_evidence_event_type_check
    check (
      token_event_type in (
        'issued',
        'denied',
        'expired',
        'revoked',
        'failed_closed'
      )
    ),

  constraint provider_token_evidence_result_check
    check (token_result in ('allowed', 'denied', 'expired', 'revoked', 'failed_closed')),

  constraint provider_token_evidence_role_claim_check
    check (role_claim is null or btrim(role_claim) <> ''),

  constraint provider_token_evidence_fingerprint_check
    check (token_fingerprint_hash is null or btrim(token_fingerprint_hash) <> ''),

  constraint provider_token_evidence_authority_sources_check
    check (jsonb_typeof(authority_sources) = 'array'),

  constraint provider_token_evidence_failure_reason_check
    check (
      failure_reason_code is null
      or failure_reason_code ~ '^[a-z0-9_.:-]+$'
    )
);

create table if not exists app.provider_webhook_event_identities (
  id uuid not null default gen_random_uuid(),
  provider_name text not null,
  idempotency_key text not null,
  provider_event_id text,
  first_payload_hash text,
  identity_status text not null default 'observed',
  first_seen_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),

  constraint provider_webhook_event_identities_pkey primary key (id),

  constraint provider_webhook_event_identities_key
    unique (provider_name, idempotency_key),

  constraint provider_webhook_identities_provider_check
    check (btrim(provider_name) <> ''),

  constraint provider_webhook_identities_idempotency_check
    check (btrim(idempotency_key) <> ''),

  constraint provider_webhook_identities_event_id_check
    check (provider_event_id is null or btrim(provider_event_id) <> ''),

  constraint provider_webhook_identities_payload_hash_check
    check (first_payload_hash is null or btrim(first_payload_hash) <> ''),

  constraint provider_webhook_identities_status_check
    check (
      identity_status in (
        'observed',
        'accepted',
        'rejected',
        'duplicate',
        'replay_detected',
        'conflicting_replay',
        'stale',
        'unsupported',
        'failed_closed'
      )
    ),

  constraint provider_webhook_identities_seen_order_check
    check (first_seen_at <= last_seen_at)
);

create table if not exists app.provider_webhook_event_evidence (
  id uuid not null default gen_random_uuid(),
  webhook_identity_id uuid not null,
  provider_name text not null,
  provider_event_id text,
  event_type text not null,
  signature_status text not null,
  acceptance_status text not null,
  replay_status text not null default 'not_replay',
  payload_hash text,
  evidence_metadata jsonb not null default '{}'::jsonb,
  received_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_webhook_event_evidence_pkey primary key (id),

  constraint provider_webhook_event_evidence_identity_id_fkey
    foreign key (webhook_identity_id)
    references app.provider_webhook_event_identities (id)
    on delete restrict,

  constraint provider_webhook_event_evidence_provider_check
    check (btrim(provider_name) <> ''),

  constraint provider_webhook_event_evidence_event_id_check
    check (provider_event_id is null or btrim(provider_event_id) <> ''),

  constraint provider_webhook_event_evidence_event_type_check
    check (btrim(event_type) <> ''),

  constraint provider_webhook_event_evidence_signature_check
    check (
      signature_status in (
        'verified',
        'missing',
        'invalid',
        'unsupported',
        'stale',
        'ambiguous'
      )
    ),

  constraint provider_webhook_event_evidence_acceptance_check
    check (
      acceptance_status in (
        'accepted',
        'rejected',
        'ignored',
        'duplicate',
        'replay_detected',
        'conflicting_replay',
        'stale',
        'unsupported',
        'failed_closed'
      )
    ),

  constraint provider_webhook_event_evidence_replay_check
    check (
      replay_status in (
        'not_replay',
        'exact_replay',
        'duplicate',
        'conflicting_replay',
        'stale_after_backend_change',
        'unsupported_event'
      )
    ),

  constraint provider_webhook_event_evidence_payload_hash_check
    check (payload_hash is null or btrim(payload_hash) <> ''),

  constraint provider_webhook_event_evidence_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object')
);

create table if not exists app.provider_runtime_evidence (
  id uuid not null default gen_random_uuid(),
  room_mapping_id uuid,
  provider_name text not null,
  evidence_kind text not null,
  evidence_status text not null,
  provider_reference_id text,
  evidence_hash text,
  evidence_metadata jsonb not null default '{}'::jsonb,
  observed_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_runtime_evidence_pkey primary key (id),

  constraint provider_runtime_evidence_room_mapping_id_fkey
    foreign key (room_mapping_id)
    references app.provider_room_mappings (id)
    on delete restrict,

  constraint provider_runtime_evidence_provider_check
    check (btrim(provider_name) <> ''),

  constraint provider_runtime_evidence_kind_check
    check (
      evidence_kind in (
        'connectivity',
        'transport',
        'recording',
        'timing',
        'error',
        'health'
      )
    ),

  constraint provider_runtime_evidence_status_check
    check (
      evidence_status in (
        'observed',
        'accepted',
        'rejected',
        'failed_closed',
        'cleanup_eligible',
        'cleaned_up'
      )
    ),

  constraint provider_runtime_evidence_reference_check
    check (provider_reference_id is null or btrim(provider_reference_id) <> ''),

  constraint provider_runtime_evidence_hash_check
    check (evidence_hash is null or btrim(evidence_hash) <> ''),

  constraint provider_runtime_evidence_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object')
);

create table if not exists app.provider_evidence_queue (
  id uuid not null default gen_random_uuid(),
  webhook_event_evidence_id uuid,
  runtime_evidence_id uuid,
  queue_status text not null default 'queued',
  attempts integer not null default 0,
  max_attempts integer not null default 5,
  next_attempt_at timestamptz,
  locked_at timestamptz,
  processed_at timestamptz,
  last_error_code text,
  cleaned_up_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint provider_evidence_queue_pkey primary key (id),

  constraint provider_evidence_queue_webhook_event_id_fkey
    foreign key (webhook_event_evidence_id)
    references app.provider_webhook_event_evidence (id)
    on delete restrict,

  constraint provider_evidence_queue_runtime_evidence_id_fkey
    foreign key (runtime_evidence_id)
    references app.provider_runtime_evidence (id)
    on delete restrict,

  constraint provider_evidence_queue_source_check
    check (
      (webhook_event_evidence_id is not null and runtime_evidence_id is null)
      or (webhook_event_evidence_id is null and runtime_evidence_id is not null)
    ),

  constraint provider_evidence_queue_status_check
    check (
      queue_status in (
        'queued',
        'processing',
        'succeeded',
        'failed',
        'retry_scheduled',
        'dead_lettered',
        'unresolved',
        'cleanup_eligible',
        'cleaned_up'
      )
    ),

  constraint provider_evidence_queue_attempts_check
    check (attempts >= 0 and max_attempts >= 0 and attempts <= max_attempts),

  constraint provider_evidence_queue_error_code_check
    check (last_error_code is null or last_error_code ~ '^[a-z0-9_.:-]+$'),

  constraint provider_evidence_queue_processed_time_check
    check (
      (queue_status = 'succeeded' and processed_at is not null)
      or (queue_status <> 'succeeded')
    ),

  constraint provider_evidence_queue_cleanup_time_check
    check (
      (queue_status = 'cleaned_up' and cleaned_up_at is not null)
      or (queue_status <> 'cleaned_up')
    )
);

create table if not exists app.provider_failure_evidence (
  id uuid not null default gen_random_uuid(),
  room_mapping_id uuid,
  queue_id uuid,
  provider_name text not null,
  failure_scope text not null,
  failure_status text not null default 'observed',
  failure_code text not null,
  evidence_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_failure_evidence_pkey primary key (id),

  constraint provider_failure_evidence_room_mapping_id_fkey
    foreign key (room_mapping_id)
    references app.provider_room_mappings (id)
    on delete restrict,

  constraint provider_failure_evidence_queue_id_fkey
    foreign key (queue_id)
    references app.provider_evidence_queue (id)
    on delete restrict,

  constraint provider_failure_evidence_provider_check
    check (btrim(provider_name) <> ''),

  constraint provider_failure_evidence_scope_check
    check (
      failure_scope in (
        'configuration',
        'room_mapping',
        'token',
        'webhook',
        'worker',
        'queue',
        'cleanup',
        'transport',
        'connectivity',
        'recording',
        'handoff'
      )
    ),

  constraint provider_failure_evidence_status_check
    check (
      failure_status in (
        'observed',
        'retryable',
        'failed_closed',
        'resolved',
        'cleanup_eligible',
        'cleaned_up'
      )
    ),

  constraint provider_failure_evidence_code_check
    check (failure_code ~ '^[a-z0-9_.:-]+$'),

  constraint provider_failure_evidence_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object')
);

create table if not exists app.provider_cleanup_evidence (
  id uuid not null default gen_random_uuid(),
  room_mapping_id uuid,
  queue_id uuid,
  failure_evidence_id uuid,
  provider_name text not null,
  cleanup_scope text not null,
  cleanup_status text not null default 'eligible',
  reason_code text,
  evidence_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_cleanup_evidence_pkey primary key (id),

  constraint provider_cleanup_evidence_room_mapping_id_fkey
    foreign key (room_mapping_id)
    references app.provider_room_mappings (id)
    on delete restrict,

  constraint provider_cleanup_evidence_queue_id_fkey
    foreign key (queue_id)
    references app.provider_evidence_queue (id)
    on delete restrict,

  constraint provider_cleanup_evidence_failure_id_fkey
    foreign key (failure_evidence_id)
    references app.provider_failure_evidence (id)
    on delete restrict,

  constraint provider_cleanup_evidence_provider_check
    check (btrim(provider_name) <> ''),

  constraint provider_cleanup_evidence_scope_check
    check (
      cleanup_scope in (
        'room_mapping',
        'token',
        'webhook',
        'queue',
        'failure',
        'transport',
        'recording',
        'evidence',
        'handoff'
      )
    ),

  constraint provider_cleanup_evidence_status_check
    check (cleanup_status in ('eligible', 'cleaned_up', 'skipped', 'failed_closed')),

  constraint provider_cleanup_evidence_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint provider_cleanup_evidence_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object')
);

create table if not exists app.provider_downstream_handoff_evidence (
  id uuid not null default gen_random_uuid(),
  queue_id uuid,
  runtime_evidence_id uuid,
  consumer_surface text not null,
  handoff_status text not null default 'blocked_no_consumer_gate',
  reason_code text,
  evidence_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_downstream_handoff_evidence_pkey primary key (id),

  constraint provider_downstream_handoff_evidence_queue_id_fkey
    foreign key (queue_id)
    references app.provider_evidence_queue (id)
    on delete restrict,

  constraint provider_downstream_handoff_evidence_runtime_id_fkey
    foreign key (runtime_evidence_id)
    references app.provider_runtime_evidence (id)
    on delete restrict,

  constraint provider_downstream_handoff_source_check
    check (
      (queue_id is not null and runtime_evidence_id is null)
      or (queue_id is null and runtime_evidence_id is not null)
    ),

  constraint provider_downstream_handoff_consumer_check
    check (
      consumer_surface in (
        'live_projection',
        'replay',
        'presence',
        'attendance',
        'notification',
        'conversation',
        'recording_artifact'
      )
    ),

  constraint provider_downstream_handoff_status_check
    check (
      handoff_status in (
        'blocked_no_consumer_gate',
        'eligible',
        'handed_off',
        'accepted',
        'rejected',
        'failed_closed',
        'cleaned_up'
      )
    ),

  constraint provider_downstream_handoff_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint provider_downstream_handoff_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object')
);

create table if not exists app.provider_evidence_audit_events (
  id uuid not null default gen_random_uuid(),
  provider_name text not null,
  audit_event_type text not null,
  room_mapping_id uuid,
  token_evidence_id uuid,
  webhook_event_evidence_id uuid,
  runtime_evidence_id uuid,
  queue_id uuid,
  failure_evidence_id uuid,
  cleanup_evidence_id uuid,
  handoff_evidence_id uuid,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint provider_evidence_audit_events_pkey primary key (id),

  constraint provider_evidence_audit_events_room_mapping_id_fkey
    foreign key (room_mapping_id)
    references app.provider_room_mappings (id)
    on delete restrict,

  constraint provider_evidence_audit_events_token_id_fkey
    foreign key (token_evidence_id)
    references app.provider_token_evidence (id)
    on delete restrict,

  constraint provider_evidence_audit_events_webhook_id_fkey
    foreign key (webhook_event_evidence_id)
    references app.provider_webhook_event_evidence (id)
    on delete restrict,

  constraint provider_evidence_audit_events_runtime_id_fkey
    foreign key (runtime_evidence_id)
    references app.provider_runtime_evidence (id)
    on delete restrict,

  constraint provider_evidence_audit_events_queue_id_fkey
    foreign key (queue_id)
    references app.provider_evidence_queue (id)
    on delete restrict,

  constraint provider_evidence_audit_events_failure_id_fkey
    foreign key (failure_evidence_id)
    references app.provider_failure_evidence (id)
    on delete restrict,

  constraint provider_evidence_audit_events_cleanup_id_fkey
    foreign key (cleanup_evidence_id)
    references app.provider_cleanup_evidence (id)
    on delete restrict,

  constraint provider_evidence_audit_events_handoff_id_fkey
    foreign key (handoff_evidence_id)
    references app.provider_downstream_handoff_evidence (id)
    on delete restrict,

  constraint provider_evidence_audit_events_provider_check
    check (btrim(provider_name) <> ''),

  constraint provider_evidence_audit_events_type_check
    check (
      audit_event_type in (
        'provider_evidence_persisted',
        'room_mapping_state_changed',
        'token_evidence_recorded',
        'webhook_evidence_recorded',
        'queue_state_changed',
        'retry_state_changed',
        'failure_state_changed',
        'cleanup_state_changed',
        'handoff_evidence_recorded'
      )
    ),

  constraint provider_evidence_audit_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object')
);

create index if not exists provider_room_mappings_classroom_status_idx
  on app.provider_room_mappings (classroom_id, mapping_status, updated_at desc);

create index if not exists provider_room_mappings_activity_idx
  on app.provider_room_mappings (backend_live_activity_key, provider_name);

create index if not exists provider_token_evidence_classroom_idx
  on app.provider_token_evidence (classroom_id, occurred_at desc);

create index if not exists provider_token_evidence_subject_idx
  on app.provider_token_evidence (subject_id, occurred_at desc)
  where subject_id is not null;

create index if not exists provider_webhook_identities_event_idx
  on app.provider_webhook_event_identities (provider_name, provider_event_id)
  where provider_event_id is not null;

create index if not exists provider_webhook_evidence_identity_idx
  on app.provider_webhook_event_evidence (webhook_identity_id, received_at desc);

create index if not exists provider_webhook_evidence_status_idx
  on app.provider_webhook_event_evidence (
    provider_name,
    acceptance_status,
    received_at desc
  );

create index if not exists provider_runtime_evidence_kind_status_idx
  on app.provider_runtime_evidence (provider_name, evidence_kind, evidence_status, observed_at desc);

create index if not exists provider_evidence_queue_status_idx
  on app.provider_evidence_queue (queue_status, next_attempt_at, created_at);

create index if not exists provider_failure_evidence_scope_status_idx
  on app.provider_failure_evidence (provider_name, failure_scope, failure_status, occurred_at desc);

create index if not exists provider_cleanup_evidence_scope_status_idx
  on app.provider_cleanup_evidence (provider_name, cleanup_scope, cleanup_status, occurred_at desc);

create index if not exists provider_downstream_handoff_status_idx
  on app.provider_downstream_handoff_evidence (consumer_surface, handoff_status, occurred_at desc);

create index if not exists provider_evidence_audit_events_provider_idx
  on app.provider_evidence_audit_events (provider_name, audit_event_type, occurred_at desc);

create or replace function app.prevent_provider_evidence_append_only_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'provider evidence ledger tables are append-only evidence';
end;
$$;

create trigger provider_token_evidence_append_only
before update or delete on app.provider_token_evidence
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

create trigger provider_webhook_event_evidence_append_only
before update or delete on app.provider_webhook_event_evidence
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

create trigger provider_runtime_evidence_append_only
before update or delete on app.provider_runtime_evidence
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

create trigger provider_failure_evidence_append_only
before update or delete on app.provider_failure_evidence
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

create trigger provider_cleanup_evidence_append_only
before update or delete on app.provider_cleanup_evidence
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

create trigger provider_downstream_handoff_evidence_append_only
before update or delete on app.provider_downstream_handoff_evidence
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

create trigger provider_evidence_audit_events_append_only
before update or delete on app.provider_evidence_audit_events
for each row
execute function app.prevent_provider_evidence_append_only_mutation();

comment on table app.provider_room_mappings is
  'Provider room mapping evidence. Backend authority decides mapping; provider room ids are transport mechanics and never Classroom, Live Projection, Replay, Conversation, attendance, presence, notification, or product truth.';

comment on table app.provider_token_evidence is
  'Provider token evidence. Stores minimized issuance, denial, expiry, revocation, and fail-closed evidence only; no raw provider tokens, provider secrets, access truth, identity truth, attendance, presence, Replay, Conversation, or Product Authority.';

comment on table app.provider_webhook_event_identities is
  'Provider webhook idempotency identity evidence. Provider event ids and idempotency keys are evidence inputs, not Aveli product ids.';

comment on table app.provider_webhook_event_evidence is
  'Append-only provider webhook receipt and verification evidence. Raw payloads are not product text and provider timestamps do not order Classroom, Conversation, Replay, attendance, presence, or notification truth.';

comment on table app.provider_runtime_evidence is
  'Append-only provider runtime evidence for connectivity, transport, recording, timing, error, and health signals. It is evidence only and never provider activation or product truth.';

comment on table app.provider_evidence_queue is
  'Provider evidence processing queue state. Queue status, retries, failures, and cleanup are runtime processing evidence only and never Live, Replay, attendance, presence, notification, Conversation, access, or Classroom lifecycle truth.';

comment on table app.provider_failure_evidence is
  'Append-only provider failure evidence. Provider failure is operational evidence only; backend authority decides fail-closed behavior and product-facing consequences.';

comment on table app.provider_cleanup_evidence is
  'Append-only provider cleanup evidence. Cleanup is runtime hygiene only and never product deletion, Replay deletion, Conversation deletion, attendance correction, or Classroom lifecycle mutation.';

comment on table app.provider_downstream_handoff_evidence is
  'Append-only downstream handoff evidence. Provider evidence remains inert until the relevant consumer gate accepts interpretation.';

comment on table app.provider_evidence_audit_events is
  'Append-only provider evidence audit events. Audit evidence must not contain raw tokens, provider secrets, raw provider payloads, raw recording URLs, or Product Authority.';
