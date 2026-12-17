create table if not exists app.gathering_recordings (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  lifecycle_state text not null default 'start_requested',
  authority_version bigint not null default 1,
  current_attempt_id uuid,
  accepted_segment_id uuid,
  accepted_start_evidence_decision_id uuid,
  accepted_terminal_evidence_decision_id uuid,
  accepted_output_descriptor_id uuid,
  artifact_handoff_id uuid,
  started_by_subject_id uuid not null,
  start_request_id text not null,
  start_request_fingerprint text not null,
  reason_code text,
  start_requested_at timestamptz not null default now(),
  active_at timestamptz,
  stop_requested_at timestamptz,
  finalizing_at timestamptz,
  reconciliation_required_at timestamptz,
  completed_at timestamptz,
  failed_at timestamptz,
  cancelled_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recordings_pkey primary key (id),
  constraint gathering_recordings_gathering_key unique (gathering_id),
  constraint gathering_recordings_id_gathering_key unique (id, gathering_id),
  constraint gathering_recordings_gathering_fkey
    foreign key (gathering_id) references app.gatherings (id) on delete restrict,
  constraint gathering_recordings_started_by_fkey
    foreign key (started_by_subject_id)
    references app.auth_subjects (user_id) on delete restrict,
  constraint gathering_recordings_state_check
    check (lifecycle_state in (
      'start_requested',
      'active',
      'stop_requested',
      'finalizing',
      'reconciliation_required',
      'completed',
      'failed',
      'cancelled'
    )),
  constraint gathering_recordings_version_check check (authority_version >= 1),
  constraint gathering_recordings_request_id_check
    check (btrim(start_request_id) <> '' and length(start_request_id) <= 128),
  constraint gathering_recordings_request_fingerprint_check
    check (start_request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recordings_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recordings_segment_shape_check
    check (
      lifecycle_state not in ('active', 'finalizing', 'completed')
      or accepted_segment_id is not null
    ),
  constraint gathering_recordings_finalizing_shape_check
    check (
      lifecycle_state not in ('finalizing', 'completed')
      or accepted_terminal_evidence_decision_id is not null
    ),
  constraint gathering_recordings_completed_shape_check
    check (
      lifecycle_state <> 'completed'
      or (
        accepted_start_evidence_decision_id is not null
        and accepted_terminal_evidence_decision_id is not null
        and accepted_output_descriptor_id is not null
        and artifact_handoff_id is not null
        and completed_at is not null
      )
    ),
  constraint gathering_recordings_failed_shape_check
    check (lifecycle_state <> 'failed' or failed_at is not null),
  constraint gathering_recordings_cancelled_shape_check
    check (
      lifecycle_state <> 'cancelled'
      or (cancelled_at is not null and accepted_segment_id is null)
    )
);

create table if not exists app.gathering_recording_attempts (
  id uuid not null default gen_random_uuid(),
  recording_id uuid not null,
  gathering_id uuid not null,
  attempt_number integer not null,
  attempt_state text not null default 'open',
  provider_name text not null,
  provider_room_mapping_id uuid not null,
  provider_egress_reference text,
  provider_egress_reference_hash text,
  request_id text not null,
  request_fingerprint text not null,
  requested_by_subject_id uuid not null,
  accepted_active_at timestamptz,
  closed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_attempts_pkey primary key (id),
  constraint gathering_recording_attempts_id_recording_gathering_key
    unique (id, recording_id, gathering_id),
  constraint gathering_recording_attempts_recording_number_key
    unique (recording_id, attempt_number),
  constraint gathering_recording_attempts_recording_fkey
    foreign key (recording_id, gathering_id)
    references app.gathering_recordings (id, gathering_id) on delete restrict,
  constraint gathering_recording_attempts_room_mapping_fkey
    foreign key (provider_room_mapping_id)
    references app.provider_room_mappings (id) on delete restrict,
  constraint gathering_recording_attempts_actor_fkey
    foreign key (requested_by_subject_id)
    references app.auth_subjects (user_id) on delete restrict,
  constraint gathering_recording_attempts_number_check check (attempt_number >= 1),
  constraint gathering_recording_attempts_state_check
    check (attempt_state in (
      'open',
      'closed_never_active',
      'closed_terminal_success',
      'closed_terminal_failure',
      'reconciliation_required'
    )),
  constraint gathering_recording_attempts_provider_check
    check (btrim(provider_name) <> ''),
  constraint gathering_recording_attempts_egress_reference_check
    check (
      provider_egress_reference is null
      or (btrim(provider_egress_reference) <> '' and provider_egress_reference !~* '^https?://')
    ),
  constraint gathering_recording_attempts_egress_hash_check
    check (
      (provider_egress_reference is null and provider_egress_reference_hash is null)
      or (
        provider_egress_reference is not null
        and provider_egress_reference_hash ~ '^[0-9a-f]{64}$'
      )
    ),
  constraint gathering_recording_attempts_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint gathering_recording_attempts_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_attempts_closed_shape_check
    check (
      (attempt_state in ('open', 'reconciliation_required') and closed_at is null)
      or (attempt_state not in ('open', 'reconciliation_required') and closed_at is not null)
    ),
  constraint gathering_recording_attempts_never_active_check
    check (attempt_state <> 'closed_never_active' or accepted_active_at is null)
);

create unique index if not exists gathering_recording_attempts_one_unresolved_idx
  on app.gathering_recording_attempts (recording_id)
  where attempt_state in ('open', 'reconciliation_required');

create unique index if not exists gathering_recording_attempts_egress_key
  on app.gathering_recording_attempts (provider_name, provider_egress_reference_hash)
  where provider_egress_reference_hash is not null;

create table if not exists app.gathering_recording_segments (
  id uuid not null default gen_random_uuid(),
  recording_id uuid not null,
  gathering_id uuid not null,
  attempt_id uuid not null,
  accepted_start_evidence_decision_id uuid not null,
  accepted_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_segments_pkey primary key (id),
  constraint gathering_recording_segments_id_recording_gathering_key
    unique (id, recording_id, gathering_id),
  constraint gathering_recording_segments_recording_key unique (recording_id),
  constraint gathering_recording_segments_attempt_key unique (attempt_id),
  constraint gathering_recording_segments_start_decision_key
    unique (accepted_start_evidence_decision_id),
  constraint gathering_recording_segments_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_segments_recording_fkey
    foreign key (recording_id, gathering_id)
    references app.gathering_recordings (id, gathering_id) on delete restrict
);

create table if not exists app.gathering_recording_closure_obligations (
  id uuid not null default gen_random_uuid(),
  recording_id uuid not null,
  gathering_id uuid not null,
  attempt_id uuid not null,
  obligation_kind text not null,
  target_state text not null,
  obligation_state text not null default 'open',
  request_id text not null,
  request_fingerprint text not null,
  requested_by_subject_id uuid,
  accepted_recording_version bigint not null,
  satisfied_at timestamptz,
  reason_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_closure_obligations_pkey primary key (id),
  constraint gathering_recording_closure_obligations_id_recording_key
    unique (id, recording_id),
  constraint gathering_recording_closure_obligations_attempt_key unique (attempt_id),
  constraint gathering_recording_closure_obligations_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_closure_obligations_actor_fkey
    foreign key (requested_by_subject_id)
    references app.auth_subjects (user_id) on delete restrict,
  constraint gathering_recording_closure_obligations_kind_check
    check (obligation_kind in (
      'teacher_stop',
      'pending_start_cancellation',
      'end_live_stop',
      'end_live_reconciliation'
    )),
  constraint gathering_recording_closure_obligations_target_check
    check (target_state in ('cancelled', 'stop_requested', 'reconciliation_required')),
  constraint gathering_recording_closure_obligations_state_check
    check (obligation_state in ('open', 'satisfied', 'reconciliation_required')),
  constraint gathering_recording_closure_obligations_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint gathering_recording_closure_obligations_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_closure_obligations_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_closure_obligations_satisfied_check
    check (obligation_state <> 'satisfied' or satisfied_at is not null)
);

create table if not exists app.recording_provider_commands (
  id uuid not null default gen_random_uuid(),
  recording_id uuid not null,
  gathering_id uuid not null,
  attempt_id uuid not null,
  closure_obligation_id uuid,
  command_kind text not null,
  command_state text not null default 'pending',
  provider_name text not null,
  provider_room_mapping_id uuid not null,
  output_slot_id uuid,
  accepted_recording_version bigint not null,
  claimed_recording_version bigint,
  claim_token uuid,
  request_id text not null,
  request_fingerprint text not null,
  provider_reference_id text,
  reason_code text,
  claimed_at timestamptz,
  closed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint recording_provider_commands_pkey primary key (id),
  constraint recording_provider_commands_id_attempt_recording_key
    unique (id, attempt_id, recording_id),
  constraint recording_provider_commands_attempt_kind_key
    unique (attempt_id, command_kind),
  constraint recording_provider_commands_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_provider_commands_obligation_fkey
    foreign key (closure_obligation_id, recording_id)
    references app.gathering_recording_closure_obligations (id, recording_id)
    on delete restrict,
  constraint recording_provider_commands_room_mapping_fkey
    foreign key (provider_room_mapping_id)
    references app.provider_room_mappings (id) on delete restrict,
  constraint recording_provider_commands_kind_check
    check (command_kind in ('start', 'stop')),
  constraint recording_provider_commands_state_check
    check (command_state in (
      'pending',
      'claimed',
      'awaiting_evidence',
      'retryable',
      'acknowledged',
      'rejected',
      'unknown',
      'closed',
      'stale'
    )),
  constraint recording_provider_commands_output_slot_check
    check (
      (command_kind = 'start' and output_slot_id is not null and closure_obligation_id is null)
      or (command_kind = 'stop' and output_slot_id is null and closure_obligation_id is not null)
    ),
  constraint recording_provider_commands_provider_check check (btrim(provider_name) <> ''),
  constraint recording_provider_commands_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint recording_provider_commands_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint recording_provider_commands_provider_reference_check
    check (
      provider_reference_id is null
      or (btrim(provider_reference_id) <> '' and provider_reference_id !~* '^https?://')
    ),
  constraint recording_provider_commands_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint recording_provider_commands_claim_shape_check
    check (
      (command_state = 'claimed' and claim_token is not null and claimed_at is not null)
      or command_state <> 'claimed'
    )
);

create unique index if not exists recording_provider_commands_output_slot_key
  on app.recording_provider_commands (output_slot_id)
  where output_slot_id is not null;

create table if not exists app.recording_provider_command_dispatch_events (
  id uuid not null default gen_random_uuid(),
  command_id uuid not null,
  attempt_id uuid not null,
  recording_id uuid not null,
  dispatch_sequence integer not null,
  dispatch_result text not null,
  provider_reference_id text,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint recording_provider_command_dispatch_events_pkey primary key (id),
  constraint recording_provider_command_dispatch_events_command_sequence_key
    unique (command_id, dispatch_sequence),
  constraint recording_provider_command_dispatch_events_command_fkey
    foreign key (command_id, attempt_id, recording_id)
    references app.recording_provider_commands (id, attempt_id, recording_id)
    on delete restrict,
  constraint recording_provider_command_dispatch_events_sequence_check
    check (dispatch_sequence >= 1),
  constraint recording_provider_command_dispatch_events_result_check
    check (dispatch_result in (
      'claimed',
      'stale_not_dispatched',
      'dispatched',
      'acknowledged',
      'rejected',
      'timeout',
      'transport_error',
      'unknown'
    )),
  constraint recording_provider_command_dispatch_events_reference_check
    check (
      provider_reference_id is null
      or (btrim(provider_reference_id) <> '' and provider_reference_id !~* '^https?://')
    ),
  constraint recording_provider_command_dispatch_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint recording_provider_command_dispatch_events_metadata_check
    check (jsonb_typeof(safe_metadata) = 'object')
);

create table if not exists app.recording_provider_event_identities (
  id uuid not null default gen_random_uuid(),
  provider_name text not null,
  provider_scope_hash text not null,
  provider_event_id text not null,
  created_at timestamptz not null default now(),

  constraint recording_provider_event_identities_pkey primary key (id),
  constraint recording_provider_event_identities_provider_key
    unique (provider_name, provider_scope_hash, provider_event_id),
  constraint recording_provider_event_identities_provider_check
    check (btrim(provider_name) <> ''),
  constraint recording_provider_event_identities_scope_hash_check
    check (provider_scope_hash ~ '^[0-9a-f]{64}$'),
  constraint recording_provider_event_identities_event_id_check
    check (btrim(provider_event_id) <> '' and length(provider_event_id) <= 512)
);

create table if not exists app.recording_provider_evidence_receipts (
  id uuid not null default gen_random_uuid(),
  event_identity_id uuid not null,
  payload_hash text not null,
  event_class text not null,
  signature_status text not null,
  receipt_disposition text not null,
  received_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint recording_provider_evidence_receipts_pkey primary key (id),
  constraint recording_provider_evidence_receipts_identity_payload_key
    unique (event_identity_id, payload_hash),
  constraint recording_provider_evidence_receipts_identity_fkey
    foreign key (event_identity_id)
    references app.recording_provider_event_identities (id) on delete restrict,
  constraint recording_provider_evidence_receipts_payload_hash_check
    check (payload_hash ~ '^[0-9a-f]{64}$'),
  constraint recording_provider_evidence_receipts_event_class_check
    check (event_class in ('egress_started', 'egress_updated', 'egress_ended')),
  constraint recording_provider_evidence_receipts_signature_check
    check (signature_status in ('verified', 'missing', 'invalid', 'unsupported', 'stale', 'ambiguous')),
  constraint recording_provider_evidence_receipts_disposition_check
    check (receipt_disposition in (
      'accepted',
      'duplicate',
      'conflicting_replay',
      'rejected',
      'unsupported',
      'malformed'
    ))
);

create table if not exists app.recording_provider_evidence_queue (
  id uuid not null default gen_random_uuid(),
  event_identity_id uuid not null,
  receipt_id uuid not null,
  provider_name text not null,
  evidence_schema_version text not null,
  classifier_profile text not null,
  normalized_status text not null,
  terminal_outcome_class text not null,
  provider_reported_at timestamptz,
  provider_room_mapping_id uuid,
  provider_egress_reference text,
  provider_egress_reference_hash text,
  command_output_slot_id uuid,
  gathering_id uuid,
  recording_id uuid,
  attempt_id uuid,
  command_id uuid,
  segment_id uuid,
  correlation_status text not null,
  queue_status text not null default 'queued',
  attempts integer not null default 0,
  max_attempts integer not null default 5,
  next_attempt_at timestamptz,
  locked_at timestamptz,
  processed_at timestamptz,
  last_error_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint recording_provider_evidence_queue_pkey primary key (id),
  constraint recording_provider_evidence_queue_receipt_key unique (receipt_id),
  constraint recording_provider_evidence_queue_identity_fkey
    foreign key (event_identity_id)
    references app.recording_provider_event_identities (id) on delete restrict,
  constraint recording_provider_evidence_queue_receipt_fkey
    foreign key (receipt_id)
    references app.recording_provider_evidence_receipts (id) on delete restrict,
  constraint recording_provider_evidence_queue_room_mapping_fkey
    foreign key (provider_room_mapping_id)
    references app.provider_room_mappings (id) on delete restrict,
  constraint recording_provider_evidence_queue_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_provider_evidence_queue_command_fkey
    foreign key (command_id, attempt_id, recording_id)
    references app.recording_provider_commands (id, attempt_id, recording_id)
    on delete restrict,
  constraint recording_provider_evidence_queue_segment_fkey
    foreign key (segment_id, recording_id, gathering_id)
    references app.gathering_recording_segments (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_provider_evidence_queue_provider_check check (btrim(provider_name) <> ''),
  constraint recording_provider_evidence_queue_schema_check
    check (btrim(evidence_schema_version) <> ''),
  constraint recording_provider_evidence_queue_classifier_check
    check (classifier_profile = 'recording_livekit_egress_evidence_profile_v1'),
  constraint recording_provider_evidence_queue_normalized_status_check
    check (normalized_status in (
      'egress_starting',
      'egress_active',
      'egress_ending',
      'egress_complete',
      'egress_failed',
      'egress_aborted',
      'egress_limit_reached',
      'indeterminate'
    )),
  constraint recording_provider_evidence_queue_terminal_class_check
    check (terminal_outcome_class in ('nonterminal', 'success', 'failure', 'indeterminate')),
  constraint recording_provider_evidence_queue_correlation_check
    check (correlation_status in (
      'exact', 'stale', 'unresolved', 'conflicting', 'ambiguous', 'unsupported'
    )),
  constraint recording_provider_evidence_queue_status_check
    check (queue_status in (
      'queued',
      'processing',
      'retry_wait',
      'succeeded',
      'dead_lettered',
      'reconciliation_required'
    )),
  constraint recording_provider_evidence_queue_attempts_check
    check (attempts >= 0 and max_attempts >= 1 and attempts <= max_attempts),
  constraint recording_provider_evidence_queue_egress_reference_check
    check (
      provider_egress_reference is null
      or (btrim(provider_egress_reference) <> '' and provider_egress_reference !~* '^https?://')
    ),
  constraint recording_provider_evidence_queue_egress_hash_check
    check (
      provider_egress_reference_hash is null
      or provider_egress_reference_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint recording_provider_evidence_queue_lineage_shape_check
    check (
      (correlation_status = 'exact'
        and gathering_id is not null
        and recording_id is not null
        and attempt_id is not null
        and command_id is not null)
      or correlation_status <> 'exact'
    ),
  constraint recording_provider_evidence_queue_error_check
    check (last_error_code is null or last_error_code ~ '^[a-z0-9_.:-]+$'),
  constraint recording_provider_evidence_queue_processed_check
    check (queue_status <> 'succeeded' or processed_at is not null)
);

create index if not exists recording_provider_evidence_queue_claim_idx
  on app.recording_provider_evidence_queue (provider_name, queue_status, next_attempt_at, created_at);

create table if not exists app.recording_provider_output_evidence (
  id uuid not null default gen_random_uuid(),
  evidence_id uuid not null,
  output_ordinal integer not null,
  output_slot_id uuid,
  provider_object_identity text,
  storage_namespace text,
  storage_object_key text,
  storage_object_version text,
  container_hint text,
  size_hint_bytes bigint,
  checksum_algorithm_hint text,
  checksum_value_hint text,
  duration_hint_ms bigint,
  source_created_at_hint timestamptz,
  source_expires_at_hint timestamptz,
  source_retention_hint text,
  created_at timestamptz not null default now(),

  constraint recording_provider_output_evidence_pkey primary key (id),
  constraint recording_provider_output_evidence_id_evidence_key unique (id, evidence_id),
  constraint recording_provider_output_evidence_ordinal_key unique (evidence_id, output_ordinal),
  constraint recording_provider_output_evidence_evidence_fkey
    foreign key (evidence_id)
    references app.recording_provider_evidence_queue (id) on delete restrict,
  constraint recording_provider_output_evidence_ordinal_check check (output_ordinal >= 1),
  constraint recording_provider_output_evidence_provider_object_check
    check (
      provider_object_identity is null
      or (btrim(provider_object_identity) <> '' and provider_object_identity !~* '^https?://')
    ),
  constraint recording_provider_output_evidence_namespace_check
    check (storage_namespace is null or (btrim(storage_namespace) <> '' and storage_namespace !~* '^https?://')),
  constraint recording_provider_output_evidence_object_key_check
    check (storage_object_key is null or (btrim(storage_object_key) <> '' and storage_object_key !~* '^https?://')),
  constraint recording_provider_output_evidence_version_check
    check (storage_object_version is null or btrim(storage_object_version) <> ''),
  constraint recording_provider_output_evidence_size_check
    check (size_hint_bytes is null or size_hint_bytes >= 0),
  constraint recording_provider_output_evidence_duration_check
    check (duration_hint_ms is null or duration_hint_ms >= 0)
);

create table if not exists app.gathering_recording_evidence_decisions (
  id uuid not null default gen_random_uuid(),
  evidence_id uuid not null,
  recording_id uuid not null,
  gathering_id uuid not null,
  attempt_id uuid not null,
  segment_id uuid,
  decision_version integer not null,
  decision_status text not null,
  observed_recording_version bigint not null,
  resulting_recording_version bigint,
  reason_code text not null,
  decided_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_evidence_decisions_pkey primary key (id),
  constraint gathering_recording_evidence_decisions_id_recording_gathering_key
    unique (id, recording_id, gathering_id),
  constraint gathering_recording_evidence_decisions_evidence_version_key
    unique (evidence_id, decision_version),
  constraint gathering_recording_evidence_decisions_evidence_fkey
    foreign key (evidence_id)
    references app.recording_provider_evidence_queue (id) on delete restrict,
  constraint gathering_recording_evidence_decisions_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_evidence_decisions_segment_fkey
    foreign key (segment_id, recording_id, gathering_id)
    references app.gathering_recording_segments (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_evidence_decisions_version_check check (decision_version >= 1),
  constraint gathering_recording_evidence_decisions_status_check
    check (decision_status in (
      'accepted_start',
      'accepted_terminal_success',
      'accepted_terminal_failure',
      'rejected',
      'duplicate',
      'stale',
      'deferred',
      'reconciliation_required'
    )),
  constraint gathering_recording_evidence_decisions_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$')
);

create unique index if not exists gathering_recording_evidence_decisions_one_acceptance_idx
  on app.gathering_recording_evidence_decisions (evidence_id)
  where decision_status in (
    'accepted_start',
    'accepted_terminal_success',
    'accepted_terminal_failure'
  );

create unique index if not exists gathering_recording_evidence_decisions_one_start_idx
  on app.gathering_recording_evidence_decisions (recording_id)
  where decision_status = 'accepted_start';

create unique index if not exists gathering_recording_evidence_decisions_one_terminal_idx
  on app.gathering_recording_evidence_decisions (recording_id)
  where decision_status in ('accepted_terminal_success', 'accepted_terminal_failure');

create table if not exists app.recording_output_descriptors (
  id uuid not null default gen_random_uuid(),
  resolution_version integer not null default 1,
  resolution_policy_version text not null,
  provider_name text not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  precompletion_recording_version bigint not null,
  attempt_id uuid not null,
  segment_id uuid not null,
  start_evidence_decision_id uuid not null,
  terminal_evidence_decision_id uuid not null,
  output_evidence_id uuid not null,
  evidence_id uuid not null,
  output_slot_id uuid not null,
  provider_room_mapping_id uuid not null,
  provider_egress_reference text not null,
  provider_object_identity text not null,
  storage_namespace text,
  storage_object_key text,
  storage_object_version text,
  container_hint text,
  size_hint_bytes bigint,
  checksum_algorithm_hint text,
  checksum_value_hint text,
  duration_hint_ms bigint,
  source_evidence_status text not null default 'present',
  source_created_at_hint timestamptz,
  source_terminal_at_hint timestamptz,
  source_expires_at_hint timestamptz,
  source_retention_hint text,
  created_at timestamptz not null default now(),

  constraint recording_output_descriptors_pkey primary key (id),
  constraint recording_output_descriptors_id_recording_gathering_key
    unique (id, recording_id, gathering_id),
  constraint recording_output_descriptors_recording_key unique (recording_id),
  constraint recording_output_descriptors_output_evidence_key unique (output_evidence_id),
  constraint recording_output_descriptors_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_output_descriptors_segment_fkey
    foreign key (segment_id, recording_id, gathering_id)
    references app.gathering_recording_segments (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_output_descriptors_start_decision_fkey
    foreign key (start_evidence_decision_id, recording_id, gathering_id)
    references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_output_descriptors_terminal_decision_fkey
    foreign key (terminal_evidence_decision_id, recording_id, gathering_id)
    references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
    on delete restrict,
  constraint recording_output_descriptors_output_evidence_fkey
    foreign key (output_evidence_id, evidence_id)
    references app.recording_provider_output_evidence (id, evidence_id)
    on delete restrict,
  constraint recording_output_descriptors_room_mapping_fkey
    foreign key (provider_room_mapping_id)
    references app.provider_room_mappings (id) on delete restrict,
  constraint recording_output_descriptors_resolution_version_check check (resolution_version >= 1),
  constraint recording_output_descriptors_resolution_policy_check
    check (btrim(resolution_policy_version) <> ''),
  constraint recording_output_descriptors_provider_check check (btrim(provider_name) <> ''),
  constraint recording_output_descriptors_source_status_check
    check (source_evidence_status in ('present', 'missing', 'ambiguous', 'expired', 'deleted', 'conflicting')),
  constraint recording_output_descriptors_provider_egress_check
    check (btrim(provider_egress_reference) <> '' and provider_egress_reference !~* '^https?://'),
  constraint recording_output_descriptors_provider_object_check
    check (btrim(provider_object_identity) <> '' and provider_object_identity !~* '^https?://'),
  constraint recording_output_descriptors_namespace_check
    check (storage_namespace is null or (btrim(storage_namespace) <> '' and storage_namespace !~* '^https?://')),
  constraint recording_output_descriptors_object_key_check
    check (storage_object_key is null or (btrim(storage_object_key) <> '' and storage_object_key !~* '^https?://')),
  constraint recording_output_descriptors_size_check check (size_hint_bytes is null or size_hint_bytes >= 0),
  constraint recording_output_descriptors_duration_check check (duration_hint_ms is null or duration_hint_ms >= 0)
);

create table if not exists app.gathering_recording_artifact_handoffs (
  id uuid not null default gen_random_uuid(),
  recording_id uuid not null,
  gathering_id uuid not null,
  completed_recording_version bigint not null,
  attempt_id uuid not null,
  segment_id uuid not null,
  start_evidence_decision_id uuid not null,
  terminal_evidence_decision_id uuid not null,
  output_descriptor_id uuid not null,
  payload_fingerprint text not null,
  delivery_state text not null default 'pending',
  delivery_attempts integer not null default 0,
  next_attempt_at timestamptz,
  locked_at timestamptz,
  last_error_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_artifact_handoffs_pkey primary key (id),
  constraint gathering_recording_artifact_handoffs_id_recording_gathering_key
    unique (id, recording_id, gathering_id),
  constraint gathering_recording_artifact_handoffs_recording_key unique (recording_id),
  constraint gathering_recording_artifact_handoffs_completed_version_key
    unique (recording_id, completed_recording_version),
  constraint gathering_recording_artifact_handoffs_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_handoffs_segment_fkey
    foreign key (segment_id, recording_id, gathering_id)
    references app.gathering_recording_segments (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_handoffs_start_decision_fkey
    foreign key (start_evidence_decision_id, recording_id, gathering_id)
    references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_handoffs_terminal_decision_fkey
    foreign key (terminal_evidence_decision_id, recording_id, gathering_id)
    references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_handoffs_descriptor_fkey
    foreign key (output_descriptor_id, recording_id, gathering_id)
    references app.recording_output_descriptors (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_handoffs_version_check
    check (completed_recording_version >= 2),
  constraint gathering_recording_artifact_handoffs_fingerprint_check
    check (payload_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifact_handoffs_delivery_state_check
    check (delivery_state in (
      'pending',
      'processing',
      'retry_wait',
      'delivered',
      'receiver_accepted',
      'receiver_rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifact_handoffs_attempts_check
    check (delivery_attempts >= 0),
  constraint gathering_recording_artifact_handoffs_error_check
    check (last_error_code is null or last_error_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.gathering_recording_artifact_handoff_events (
  id uuid not null default gen_random_uuid(),
  handoff_id uuid not null,
  recording_id uuid not null,
  gathering_id uuid not null,
  delivery_sequence integer not null,
  event_type text not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_artifact_handoff_events_pkey primary key (id),
  constraint gathering_recording_artifact_handoff_events_sequence_key
    unique (handoff_id, delivery_sequence),
  constraint gathering_recording_artifact_handoff_events_handoff_fkey
    foreign key (handoff_id, recording_id, gathering_id)
    references app.gathering_recording_artifact_handoffs (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_handoff_events_sequence_check
    check (delivery_sequence >= 1),
  constraint gathering_recording_artifact_handoff_events_type_check
    check (event_type in (
      'created',
      'claimed',
      'delivered',
      'retry_scheduled',
      'receiver_accepted',
      'receiver_rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifact_handoff_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_artifact_handoff_events_metadata_check
    check (jsonb_typeof(safe_metadata) = 'object')
);

create table if not exists app.gathering_recording_lifecycle_events (
  id uuid not null default gen_random_uuid(),
  recording_id uuid not null,
  gathering_id uuid not null,
  event_sequence bigint generated always as identity,
  recording_event_sequence bigint not null,
  observed_recording_version bigint not null,
  resulting_recording_version bigint,
  event_type text not null,
  previous_state text,
  next_state text,
  actor_class text not null,
  actor_subject_id uuid,
  request_id text,
  request_fingerprint text,
  attempt_id uuid,
  command_id uuid,
  closure_obligation_id uuid,
  evidence_decision_id uuid,
  handoff_id uuid,
  reason_code text not null,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_lifecycle_events_pkey primary key (id),
  constraint gathering_recording_lifecycle_events_global_sequence_key unique (event_sequence),
  constraint gathering_recording_lifecycle_events_recording_sequence_key
    unique (recording_id, recording_event_sequence),
  constraint gathering_recording_lifecycle_events_result_version_key
    unique (recording_id, resulting_recording_version),
  constraint gathering_recording_lifecycle_events_recording_fkey
    foreign key (recording_id, gathering_id)
    references app.gathering_recordings (id, gathering_id) on delete restrict,
  constraint gathering_recording_lifecycle_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id) on delete restrict,
  constraint gathering_recording_lifecycle_events_attempt_fkey
    foreign key (attempt_id, recording_id, gathering_id)
    references app.gathering_recording_attempts (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_lifecycle_events_command_fkey
    foreign key (command_id, attempt_id, recording_id)
    references app.recording_provider_commands (id, attempt_id, recording_id)
    on delete restrict,
  constraint gathering_recording_lifecycle_events_obligation_fkey
    foreign key (closure_obligation_id, recording_id)
    references app.gathering_recording_closure_obligations (id, recording_id)
    on delete restrict,
  constraint gathering_recording_lifecycle_events_decision_fkey
    foreign key (evidence_decision_id, recording_id, gathering_id)
    references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_lifecycle_events_handoff_fkey
    foreign key (handoff_id, recording_id, gathering_id)
    references app.gathering_recording_artifact_handoffs (id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_lifecycle_events_sequence_check check (recording_event_sequence >= 1),
  constraint gathering_recording_lifecycle_events_event_type_check
    check (event_type in (
      'recording_created',
      'retry_attempt_created',
      'closure_obligation_accepted',
      'provider_evidence_accepted_start',
      'provider_evidence_accepted_terminal',
      'provider_evidence_rejected',
      'provider_evidence_deferred',
      'provider_evidence_stale',
      'provider_evidence_duplicate',
      'reconciliation_required',
      'reconciliation_resolved',
      'recording_completed',
      'recording_failed',
      'recording_cancelled',
      'artifact_handoff_created'
    )),
  constraint gathering_recording_lifecycle_events_state_check
    check (
      (previous_state is null or previous_state in (
        'start_requested', 'active', 'stop_requested', 'finalizing',
        'reconciliation_required', 'completed', 'failed', 'cancelled'
      ))
      and
      (next_state is null or next_state in (
        'start_requested', 'active', 'stop_requested', 'finalizing',
        'reconciliation_required', 'completed', 'failed', 'cancelled'
      ))
    ),
  constraint gathering_recording_lifecycle_events_actor_class_check
    check (actor_class in ('teacher', 'system', 'operator', 'recording_evidence_consumer')),
  constraint gathering_recording_lifecycle_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),
  constraint gathering_recording_lifecycle_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_lifecycle_events_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_lifecycle_events_metadata_check
    check (jsonb_typeof(safe_metadata) = 'object')
);

create table if not exists app.recording_provider_evidence_queue_events (
  id uuid not null default gen_random_uuid(),
  evidence_id uuid not null,
  queue_event_sequence integer not null,
  previous_status text,
  next_status text not null,
  attempt_number integer not null,
  reason_code text,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint recording_provider_evidence_queue_events_pkey primary key (id),
  constraint recording_provider_evidence_queue_events_sequence_key
    unique (evidence_id, queue_event_sequence),
  constraint recording_provider_evidence_queue_events_evidence_fkey
    foreign key (evidence_id)
    references app.recording_provider_evidence_queue (id) on delete restrict,
  constraint recording_provider_evidence_queue_events_sequence_check check (queue_event_sequence >= 1),
  constraint recording_provider_evidence_queue_events_status_check
    check (
      (previous_status is null or previous_status in (
        'queued', 'processing', 'retry_wait', 'succeeded',
        'dead_lettered', 'reconciliation_required'
      ))
      and next_status in (
        'queued', 'processing', 'retry_wait', 'succeeded',
        'dead_lettered', 'reconciliation_required'
      )
    ),
  constraint recording_provider_evidence_queue_events_attempt_check check (attempt_number >= 0),
  constraint recording_provider_evidence_queue_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$')
);

alter table app.gathering_recordings
  add constraint gathering_recordings_current_attempt_fkey
  foreign key (current_attempt_id, id, gathering_id)
  references app.gathering_recording_attempts (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

alter table app.gathering_recordings
  add constraint gathering_recordings_segment_fkey
  foreign key (accepted_segment_id, id, gathering_id)
  references app.gathering_recording_segments (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

alter table app.gathering_recordings
  add constraint gathering_recordings_start_decision_fkey
  foreign key (accepted_start_evidence_decision_id, id, gathering_id)
  references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

alter table app.gathering_recordings
  add constraint gathering_recordings_terminal_decision_fkey
  foreign key (accepted_terminal_evidence_decision_id, id, gathering_id)
  references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

alter table app.gathering_recordings
  add constraint gathering_recordings_descriptor_fkey
  foreign key (accepted_output_descriptor_id, id, gathering_id)
  references app.recording_output_descriptors (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

alter table app.gathering_recordings
  add constraint gathering_recordings_handoff_fkey
  foreign key (artifact_handoff_id, id, gathering_id)
  references app.gathering_recording_artifact_handoffs (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

alter table app.gathering_recording_segments
  add constraint gathering_recording_segments_start_decision_fkey
  foreign key (accepted_start_evidence_decision_id, recording_id, gathering_id)
  references app.gathering_recording_evidence_decisions (id, recording_id, gathering_id)
  on delete restrict deferrable initially deferred;

create or replace function app.guard_canonical_gathering_recording_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id <> new.id
     or old.gathering_id <> new.gathering_id
     or old.started_by_subject_id <> new.started_by_subject_id
     or old.start_request_id <> new.start_request_id
     or old.start_request_fingerprint <> new.start_request_fingerprint
  then
    raise exception 'canonical Recording identity and first-Start lineage are immutable';
  end if;

  if old.lifecycle_state in ('completed', 'failed', 'cancelled') then
    raise exception 'terminal canonical Recording is write-once';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'canonical Recording authority_version must increase by exactly one';
  end if;

  if old.accepted_segment_id is not null
     and new.accepted_segment_id is distinct from old.accepted_segment_id
  then
    raise exception 'accepted Recording segment is immutable';
  end if;

  if old.accepted_start_evidence_decision_id is not null
     and new.accepted_start_evidence_decision_id is distinct from old.accepted_start_evidence_decision_id
  then
    raise exception 'accepted Recording start evidence is immutable';
  end if;

  if old.accepted_terminal_evidence_decision_id is not null
     and new.accepted_terminal_evidence_decision_id is distinct from old.accepted_terminal_evidence_decision_id
  then
    raise exception 'accepted Recording terminal evidence is immutable';
  end if;

  if old.accepted_output_descriptor_id is not null
     and new.accepted_output_descriptor_id is distinct from old.accepted_output_descriptor_id
  then
    raise exception 'accepted Recording output descriptor is immutable';
  end if;

  if old.artifact_handoff_id is not null
     and new.artifact_handoff_id is distinct from old.artifact_handoff_id
  then
    raise exception 'Recording Artifact handoff obligation is immutable';
  end if;

  if new.lifecycle_state <> old.lifecycle_state and not (
    (old.lifecycle_state = 'start_requested' and new.lifecycle_state in (
      'active', 'stop_requested', 'failed', 'cancelled', 'reconciliation_required'
    ))
    or (old.lifecycle_state = 'active' and new.lifecycle_state in (
      'stop_requested', 'finalizing', 'reconciliation_required'
    ))
    or (old.lifecycle_state = 'stop_requested' and new.lifecycle_state in (
      'finalizing', 'failed', 'cancelled', 'reconciliation_required'
    ))
    or (old.lifecycle_state = 'finalizing' and new.lifecycle_state in (
      'completed', 'failed', 'reconciliation_required'
    ))
    or (old.lifecycle_state = 'reconciliation_required' and new.lifecycle_state in (
      'start_requested', 'active', 'stop_requested', 'finalizing', 'failed', 'cancelled'
    ))
  ) then
    raise exception 'illegal canonical Recording lifecycle transition: % -> %',
      old.lifecycle_state, new.lifecycle_state;
  end if;

  if new.lifecycle_state = 'active' and new.active_at is null then
    new.active_at := clock_timestamp();
  elsif new.lifecycle_state = 'stop_requested' and new.stop_requested_at is null then
    new.stop_requested_at := clock_timestamp();
  elsif new.lifecycle_state = 'finalizing' and new.finalizing_at is null then
    new.finalizing_at := clock_timestamp();
  elsif new.lifecycle_state = 'reconciliation_required' then
    new.reconciliation_required_at := clock_timestamp();
  elsif new.lifecycle_state = 'completed' and new.completed_at is null then
    new.completed_at := clock_timestamp();
  elsif new.lifecycle_state = 'failed' and new.failed_at is null then
    new.failed_at := clock_timestamp();
  elsif new.lifecycle_state = 'cancelled' and new.cancelled_at is null then
    new.cancelled_at := clock_timestamp();
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recordings_guard_update
before update on app.gathering_recordings
for each row execute function app.guard_canonical_gathering_recording_update();

create or replace function app.guard_recording_lineage_current_row_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_table_name = 'gathering_recording_attempts' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id
       or old.attempt_number <> new.attempt_number
       or old.provider_name <> new.provider_name
       or old.provider_room_mapping_id <> new.provider_room_mapping_id
       or old.request_id <> new.request_id
       or old.request_fingerprint <> new.request_fingerprint
    then raise exception 'Recording attempt identity and correlation are immutable'; end if;
    if old.closed_at is not null then raise exception 'closed Recording attempt is immutable'; end if;
    if old.provider_egress_reference is not null
       and new.provider_egress_reference is distinct from old.provider_egress_reference
    then raise exception 'Recording attempt provider egress mapping is immutable'; end if;
  elsif tg_table_name = 'gathering_recording_closure_obligations' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id or old.attempt_id <> new.attempt_id
       or old.request_id <> new.request_id or old.request_fingerprint <> new.request_fingerprint
    then raise exception 'Recording closure obligation identity is immutable'; end if;
  elsif tg_table_name = 'recording_provider_commands' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id or old.attempt_id <> new.attempt_id
       or old.command_kind <> new.command_kind
       or old.output_slot_id is distinct from new.output_slot_id
       or old.provider_room_mapping_id <> new.provider_room_mapping_id
       or old.request_id <> new.request_id or old.request_fingerprint <> new.request_fingerprint
    then raise exception 'semantic Recording provider command identity is immutable'; end if;
  elsif tg_table_name = 'recording_provider_evidence_queue' then
    if old.id <> new.id or old.event_identity_id <> new.event_identity_id
       or old.receipt_id <> new.receipt_id or old.provider_name <> new.provider_name
       or old.classifier_profile <> new.classifier_profile
       or old.normalized_status <> new.normalized_status
       or old.terminal_outcome_class <> new.terminal_outcome_class
       or old.gathering_id is distinct from new.gathering_id
       or old.recording_id is distinct from new.recording_id
       or old.attempt_id is distinct from new.attempt_id
       or old.command_id is distinct from new.command_id
       or old.segment_id is distinct from new.segment_id
    then raise exception 'normalized Recording provider evidence is immutable'; end if;
  elsif tg_table_name = 'gathering_recording_artifact_handoffs' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id
       or old.completed_recording_version <> new.completed_recording_version
       or old.attempt_id <> new.attempt_id or old.segment_id <> new.segment_id
       or old.output_descriptor_id <> new.output_descriptor_id
       or old.payload_fingerprint <> new.payload_fingerprint
    then raise exception 'Recording Artifact handoff lineage is immutable'; end if;
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_attempts_guard_update
before update on app.gathering_recording_attempts
for each row execute function app.guard_recording_lineage_current_row_update();

create trigger gathering_recording_closure_obligations_guard_update
before update on app.gathering_recording_closure_obligations
for each row execute function app.guard_recording_lineage_current_row_update();

create trigger recording_provider_commands_guard_update
before update on app.recording_provider_commands
for each row execute function app.guard_recording_lineage_current_row_update();

create trigger recording_provider_evidence_queue_guard_update
before update on app.recording_provider_evidence_queue
for each row execute function app.guard_recording_lineage_current_row_update();

create trigger gathering_recording_artifact_handoffs_guard_update
before update on app.gathering_recording_artifact_handoffs
for each row execute function app.guard_recording_lineage_current_row_update();

create or replace function app.reject_canonical_recording_append_only_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% is append-only canonical Recording evidence', tg_table_name;
end;
$$;

create trigger gathering_recording_segments_append_only
before update or delete on app.gathering_recording_segments
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger recording_provider_command_dispatch_events_append_only
before update or delete on app.recording_provider_command_dispatch_events
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger recording_provider_event_identities_append_only
before update or delete on app.recording_provider_event_identities
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger recording_provider_evidence_receipts_append_only
before update or delete on app.recording_provider_evidence_receipts
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger recording_provider_output_evidence_append_only
before update or delete on app.recording_provider_output_evidence
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger gathering_recording_evidence_decisions_append_only
before update or delete on app.gathering_recording_evidence_decisions
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger recording_output_descriptors_append_only
before update or delete on app.recording_output_descriptors
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger gathering_recording_artifact_handoff_events_append_only
before update or delete on app.gathering_recording_artifact_handoff_events
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger gathering_recording_lifecycle_events_append_only
before update or delete on app.gathering_recording_lifecycle_events
for each row execute function app.reject_canonical_recording_append_only_mutation();

create trigger recording_provider_evidence_queue_events_append_only
before update or delete on app.recording_provider_evidence_queue_events
for each row execute function app.reject_canonical_recording_append_only_mutation();

create index if not exists gathering_recordings_state_updated_idx
  on app.gathering_recordings (lifecycle_state, updated_at, id);

create index if not exists recording_provider_commands_claim_idx
  on app.recording_provider_commands (provider_name, command_state, created_at, id);

create index if not exists gathering_recording_artifact_handoffs_claim_idx
  on app.gathering_recording_artifact_handoffs (delivery_state, next_attempt_at, created_at, id);

comment on table app.gathering_recordings is
  'Canonical Backend Gathering Recording Authority current state. Exactly one identity may exist per Gathering. No Classroom, provider, Artifact, Media, Replay, or frontend identity owns this row.';

comment on table app.gathering_recording_lifecycle_events is
  'Append-only canonical Recording decision history. Safe metadata must not contain raw provider payloads, tokens, URLs, storage coordinates, media bytes, private content, or learner identity.';

comment on table app.recording_provider_commands is
  'Semantic Recording Start/Stop command obligations. Command acknowledgement is subordinate evidence and never establishes Recording state.';

comment on table app.recording_provider_evidence_queue is
  'Isolated Recording-only normalized egress evidence queue. Queue and worker state never establish canonical Recording truth.';

comment on table app.recording_provider_evidence_receipts is
  'Minimized signed egress receipt evidence. Raw provider payloads are never persisted in this partition.';

comment on table app.recording_output_descriptors is
  'Protected opaque provider/source descriptor. It contains no signed URL and owns no Artifact validation, Media, Replay, publication, playback, or byte-delivery truth.';

comment on table app.gathering_recording_artifact_handoffs is
  'One semantic outbound Artifact handoff obligation per completed Recording version. This relation never contains or creates Artifact identity.';

comment on column app.recording_provider_output_evidence.storage_object_key is
  'Protected backend resolver coordinate only. It must never be logged or exposed to frontend and is not a signed URL.';
