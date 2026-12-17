create table if not exists app.communication_delivery_evidence (
  id uuid not null default gen_random_uuid(),
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_intent_id uuid not null,
  communication_provider_adapter_handoff_id uuid,
  provider_adapter_ref text,
  channel_ref text not null,
  evidence_state text not null,
  evidence_source_kind text not null,
  evidence_source_ref text not null,
  evidence_signal_kind text not null,
  evidence_reason text not null,
  provider_message_ref text,
  source_product_ref text,
  policy_ref text not null default 'default_delivery_evidence_policy',
  failure_code text,
  failure_detail text,
  evidence_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  normalized_by_subject_id uuid,
  normalized_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_delivery_evidence_pkey primary key (id),

  constraint communication_delivery_evidence_request_source_key
    unique (
      communication_delivery_request_id,
      evidence_state,
      evidence_source_kind,
      evidence_source_ref
    ),

  constraint communication_delivery_evidence_delivery_request_key
    unique (communication_delivery_id, request_id),

  constraint communication_delivery_evidence_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_delivery_evidence_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_delivery_evidence_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_delivery_evidence_handoff_id_fkey
    foreign key (communication_provider_adapter_handoff_id)
    references app.communication_provider_adapter_handoffs (id)
    on delete set null,

  constraint communication_delivery_evidence_normalized_by_subject_id_fkey
    foreign key (normalized_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_delivery_evidence_adapter_ref_check
    check (
      provider_adapter_ref is null
      or (btrim(provider_adapter_ref) <> '' and length(provider_adapter_ref) <= 160)
    ),

  constraint communication_delivery_evidence_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_delivery_evidence_state_check
    check (
      evidence_state in (
        'delivered',
        'seen',
        'acknowledged',
        'completed',
        'failed',
        'recovered'
      )
    ),

  constraint communication_delivery_evidence_source_kind_check
    check (
      evidence_source_kind in (
        'provider_signal',
        'channel_signal',
        'source_completion',
        'source_recovery',
        'provider_adapter_handoff',
        'backend_policy'
      )
    ),

  constraint communication_delivery_evidence_source_ref_check
    check (btrim(evidence_source_ref) <> '' and length(evidence_source_ref) <= 240),

  constraint communication_delivery_evidence_signal_kind_check
    check (
      evidence_signal_kind in (
        'provider_delivered',
        'channel_delivered',
        'user_seen',
        'user_acknowledged',
        'source_completed',
        'delivery_failed',
        'source_recovered'
      )
    ),

  constraint communication_delivery_evidence_signal_state_check
    check (
      (
        evidence_signal_kind in ('provider_delivered', 'channel_delivered')
        and evidence_state = 'delivered'
      )
      or (evidence_signal_kind = 'user_seen' and evidence_state = 'seen')
      or (
        evidence_signal_kind = 'user_acknowledged'
        and evidence_state = 'acknowledged'
      )
      or (
        evidence_signal_kind = 'source_completed'
        and evidence_state = 'completed'
      )
      or (evidence_signal_kind = 'delivery_failed' and evidence_state = 'failed')
      or (
        evidence_signal_kind = 'source_recovered'
        and evidence_state = 'recovered'
      )
    ),

  constraint communication_delivery_evidence_handoff_source_check
    check (
      evidence_source_kind <> 'provider_adapter_handoff'
      or evidence_state = 'failed'
    ),

  constraint communication_delivery_evidence_source_completion_check
    check (
      evidence_source_kind <> 'source_completion'
      or evidence_state = 'completed'
    ),

  constraint communication_delivery_evidence_source_recovery_check
    check (
      evidence_source_kind <> 'source_recovery'
      or evidence_state = 'recovered'
    ),

  constraint communication_delivery_evidence_reason_check
    check (
      evidence_reason ~ '^[a-z0-9_.:-]+$'
      and length(evidence_reason) <= 160
    ),

  constraint communication_delivery_evidence_provider_message_ref_check
    check (
      provider_message_ref is null
      or (
        btrim(provider_message_ref) <> ''
        and length(provider_message_ref) <= 240
      )
    ),

  constraint communication_delivery_evidence_source_product_ref_check
    check (
      source_product_ref is null
      or (
        btrim(source_product_ref) <> ''
        and length(source_product_ref) <= 160
      )
    ),

  constraint communication_delivery_evidence_policy_ref_check
    check (btrim(policy_ref) <> '' and length(policy_ref) <= 160),

  constraint communication_delivery_evidence_failure_code_check
    check (
      failure_code is null
      or (failure_code ~ '^[a-z0-9_.:-]+$' and length(failure_code) <= 160)
    ),

  constraint communication_delivery_evidence_failure_detail_check
    check (failure_detail is null or length(failure_detail) <= 2000),

  constraint communication_delivery_evidence_failure_state_check
    check (
      (
        evidence_state = 'failed'
        and failure_code is not null
      )
      or (
        evidence_state <> 'failed'
        and failure_code is null
        and failure_detail is null
      )
    ),

  constraint communication_delivery_evidence_metadata_check
    check (jsonb_typeof(evidence_metadata) = 'object'),

  constraint communication_delivery_evidence_no_downstream_truth_check
    check (
      not evidence_metadata ?| array[
        'apns_token',
        'communication_history',
        'delivery_truth',
        'email_address',
        'fcm_token',
        'history',
        'projection',
        'provider_response',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recipient_resolution',
        'recovery',
        'recovery_action',
        'retry',
        'routing_truth',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result'
      ]
    ),

  constraint communication_delivery_evidence_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_delivery_evidence_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_delivery_failures (
  id uuid not null default gen_random_uuid(),
  communication_delivery_evidence_id uuid not null,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_intent_id uuid not null,
  failure_temporality text not null,
  failure_code text not null,
  failure_reason text not null,
  failure_source_kind text not null,
  failure_source_ref text not null,
  policy_ref text not null default 'default_delivery_evidence_policy',
  failure_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  classified_by_subject_id uuid,
  classified_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_delivery_failures_pkey primary key (id),

  constraint communication_delivery_failures_evidence_key
    unique (communication_delivery_evidence_id),

  constraint communication_delivery_failures_request_key
    unique (communication_delivery_request_id, failure_code, failure_source_ref),

  constraint communication_delivery_failures_evidence_id_fkey
    foreign key (communication_delivery_evidence_id)
    references app.communication_delivery_evidence (id)
    on delete cascade,

  constraint communication_delivery_failures_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_delivery_failures_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_delivery_failures_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_delivery_failures_classified_by_subject_id_fkey
    foreign key (classified_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_delivery_failures_temporality_check
    check (failure_temporality in ('temporary', 'terminal', 'unknown')),

  constraint communication_delivery_failures_code_check
    check (failure_code ~ '^[a-z0-9_.:-]+$' and length(failure_code) <= 160),

  constraint communication_delivery_failures_reason_check
    check (
      failure_reason ~ '^[a-z0-9_.:-]+$'
      and length(failure_reason) <= 180
    ),

  constraint communication_delivery_failures_source_kind_check
    check (
      failure_source_kind in (
        'provider_signal',
        'channel_signal',
        'source_completion',
        'source_recovery',
        'provider_adapter_handoff',
        'backend_policy'
      )
    ),

  constraint communication_delivery_failures_source_ref_check
    check (
      btrim(failure_source_ref) <> ''
      and length(failure_source_ref) <= 240
    ),

  constraint communication_delivery_failures_policy_ref_check
    check (btrim(policy_ref) <> '' and length(policy_ref) <= 160),

  constraint communication_delivery_failures_metadata_check
    check (jsonb_typeof(failure_metadata) = 'object'),

  constraint communication_delivery_failures_no_recovery_truth_check
    check (
      not failure_metadata ?| array[
        'communication_history',
        'history',
        'projection',
        'provider_response',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recovery',
        'recovery_action',
        'retry',
        'source_product_truth',
        'source_truth',
        'transport_result'
      ]
    ),

  constraint communication_delivery_failures_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_delivery_failures_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_delivery_evidence_events (
  id uuid not null default gen_random_uuid(),
  communication_delivery_evidence_id uuid not null,
  communication_delivery_failure_id uuid,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_intent_id uuid not null,
  event_sequence bigint generated always as identity,
  evidence_event_sequence bigint not null,
  event_type text not null,
  evidence_state text not null,
  failure_temporality text,
  actor_subject_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_delivery_evidence_events_pkey primary key (id),

  constraint communication_delivery_evidence_events_sequence_key
    unique (event_sequence),

  constraint communication_delivery_evidence_events_delivery_sequence_key
    unique (communication_delivery_id, evidence_event_sequence),

  constraint communication_delivery_evidence_events_request_key
    unique (communication_intent_id, request_id),

  constraint communication_delivery_evidence_events_evidence_id_fkey
    foreign key (communication_delivery_evidence_id)
    references app.communication_delivery_evidence (id)
    on delete cascade,

  constraint communication_delivery_evidence_events_failure_id_fkey
    foreign key (communication_delivery_failure_id)
    references app.communication_delivery_failures (id)
    on delete cascade,

  constraint communication_delivery_evidence_events_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_delivery_evidence_events_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_delivery_evidence_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_delivery_evidence_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_delivery_evidence_events_type_check
    check (event_type in ('evidence_normalized', 'failure_classified')),

  constraint communication_delivery_evidence_events_state_check
    check (
      evidence_state in (
        'delivered',
        'seen',
        'acknowledged',
        'completed',
        'failed',
        'recovered'
      )
    ),

  constraint communication_delivery_evidence_events_failure_temporality_check
    check (
      failure_temporality is null
      or failure_temporality in ('temporary', 'terminal', 'unknown')
    ),

  constraint communication_delivery_evidence_events_failure_type_check
    check (
      (
        event_type = 'failure_classified'
        and evidence_state = 'failed'
        and failure_temporality is not null
        and communication_delivery_failure_id is not null
      )
      or (
        event_type = 'evidence_normalized'
        and evidence_state <> 'failed'
        and failure_temporality is null
        and communication_delivery_failure_id is null
      )
    ),

  constraint communication_delivery_evidence_events_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_delivery_evidence_events_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_delivery_evidence_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_delivery_evidence_events_no_history_recovery_check
    check (
      not audit_metadata ?| array[
        'communication_history',
        'history',
        'projection',
        'provider_response',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recovery',
        'recovery_action',
        'retry',
        'source_product_truth',
        'source_truth',
        'transport_result'
      ]
    )
);

create index if not exists communication_delivery_evidence_delivery_idx
  on app.communication_delivery_evidence (
    communication_delivery_id,
    evidence_state,
    normalized_at desc,
    id
  );

create index if not exists communication_delivery_evidence_intent_idx
  on app.communication_delivery_evidence (
    communication_intent_id,
    evidence_state,
    normalized_at desc,
    id
  );

create index if not exists communication_delivery_evidence_handoff_idx
  on app.communication_delivery_evidence (
    communication_provider_adapter_handoff_id,
    evidence_state
  )
  where communication_provider_adapter_handoff_id is not null;

create index if not exists communication_delivery_failures_delivery_idx
  on app.communication_delivery_failures (
    communication_delivery_id,
    failure_temporality,
    classified_at desc,
    id
  );

create index if not exists communication_delivery_failures_intent_idx
  on app.communication_delivery_failures (
    communication_intent_id,
    failure_temporality,
    classified_at desc,
    id
  );

create index if not exists communication_delivery_evidence_events_delivery_idx
  on app.communication_delivery_evidence_events (
    communication_delivery_id,
    event_sequence
  );

create index if not exists communication_delivery_evidence_events_evidence_idx
  on app.communication_delivery_evidence_events (
    communication_delivery_evidence_id,
    event_sequence
  );

create or replace function app.prevent_communication_delivery_evidence_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'communication delivery evidence and failure rows are append-only';
end;
$$;

drop trigger if exists communication_delivery_evidence_append_only
  on app.communication_delivery_evidence;

create trigger communication_delivery_evidence_append_only
before update or delete
on app.communication_delivery_evidence
for each row
execute function app.prevent_communication_delivery_evidence_mutation();

drop trigger if exists communication_delivery_failures_append_only
  on app.communication_delivery_failures;

create trigger communication_delivery_failures_append_only
before update or delete
on app.communication_delivery_failures
for each row
execute function app.prevent_communication_delivery_evidence_mutation();

drop trigger if exists communication_delivery_evidence_events_append_only
  on app.communication_delivery_evidence_events;

create trigger communication_delivery_evidence_events_append_only
before update or delete
on app.communication_delivery_evidence_events
for each row
execute function app.prevent_communication_delivery_evidence_mutation();

comment on table app.communication_delivery_evidence is
  'CP.10 canonical Delivery Evidence ledger. Owns product-normalized Delivered, Seen, Acknowledged, Completed, Failed, and Recovered evidence only; provider and source signals remain subordinate inputs.';

comment on table app.communication_delivery_failures is
  'CP.10 Delivery Failure classification ledger. Classifies product failures from Delivery Evidence and policy without executing Retry, Recovery, History, Projection, transport, or frontend behavior.';

comment on table app.communication_delivery_evidence_events is
  'CP.10 Delivery Evidence and Failure audit events. Events prove evidence normalization and failure classification without becoming Communication History.';
